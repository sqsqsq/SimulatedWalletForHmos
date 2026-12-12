"""测试进程内的 node 宿主（`node_host.mjs` + `node_host_bridge.py`）与命令行同语义：同一个脚本经宿主与经真实进程，
退出码、stdout、stderr 一致；argv、cwd、env 每条请求各自设好、互不留存；每条请求的扩展模块状态从零开始；
只转约定的那几种形态，其余照原样起进程。"""
from __future__ import annotations

import codecs
import hashlib
import json
import locale
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import node_host_bridge as bridge  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DOCX_SVG = REPO / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "docx-svg.py"


def write(root: Path, name: str, body: str) -> Path:
    path = root / name
    path.write_text(textwrap.dedent(body).lstrip(), encoding="utf-8")
    return path


class TheHostRunsAScriptLikeTheCommandLine(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        if not bridge.ENABLED:
            self.skipTest("宿主关着（STORY_TEST_NODE_HOST=0）：这组比的就是宿主与命令行")

    def both(self, args: list[str], **kwargs) -> tuple[subprocess.CompletedProcess, subprocess.CompletedProcess]:
        """同一条命令经宿主与经真实进程各跑一次。"""
        before = bridge.jobs
        host = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", **kwargs)
        self.assertEqual(before + 1, bridge.jobs, "这条命令没交给宿主")
        real = bridge._real_run(args, capture_output=True, text=True, encoding="utf-8", **kwargs)
        return host, real

    def same(self, args: list[str], **kwargs) -> subprocess.CompletedProcess:
        host, real = self.both(args, **kwargs)
        self.assertEqual((real.returncode, real.stdout, real.stderr), (host.returncode, host.stdout, host.stderr))
        return host

    def test_exit_stops_where_called_and_inline_module_keeps_args(self) -> None:
        """`process.exit(n)` 当场结束：它后面的动作不再发生；内联 ESM 原样传递参数；
        真实异步失败与找不到入口不被报绿——退出码与 stderr 里的错误同真实 Node 一致。"""
        log = self.root / "exit.log"
        script = write(self.root, "exit.mjs", """
            import * as fs from 'node:fs';
            process.stdout.write('前\\n');
            fs.appendFileSync(process.argv[2], '前\\n');
            Promise.resolve()
              .then(() => { process.exit(3); process.stdout.write('后\\n'); fs.appendFileSync(process.argv[2], '后\\n'); })
              .then(() => { fs.appendFileSync(process.argv[2], '后二\\n'); });
            """)
        got = self.same(["node", str(script), str(log)])
        self.assertEqual((3, "前\n", ""), (got.returncode, got.stdout, got.stderr))
        self.assertEqual(["前", "前"], log.read_text(encoding="utf-8").splitlines(), "退出之后的动作还是发生了")
        source = "console.log(JSON.stringify(process.argv.slice(1)));"
        self.assertEqual('["x","y"]\n', self.same(["node", "--input-type=module", "-e", source, "--", "x", "y"]).stdout)
        self.assertEqual('["x"]\n', self.same(["node", "--input-type=module", "-e", source, "x"]).stdout)

        code = write(self.root, "code.mjs", "process.exitCode = 4; console.log('设了退出码');\n")
        coded = self.same(["node", str(code)])
        self.assertEqual((4, "设了退出码\n"), (coded.returncode, coded.stdout))
        boom = write(self.root, "boom.mjs", "setTimeout(() => { throw new Error('异步里炸了'); }, 1);\n")
        async_host, async_real = self.both(["node", str(boom)])
        self.assertEqual((1, 1), (async_real.returncode, async_host.returncode))
        self.assertEqual("", async_host.stdout)
        self.assertIn("异步里炸了", async_host.stderr)
        self.assertIn("异步里炸了", async_real.stderr)
        named = write(self.root, "named.mjs", """
            class KnowledgeError extends Error {}
            throw new KnowledgeError('不合协议', { cause: new Error('底层') });
            """)
        named_host, named_real = self.both(["node", str(named)])
        for line in ("KnowledgeError: 不合协议", "[cause]: Error: 底层"):
            self.assertIn(line, named_real.stderr)
            self.assertIn(line, named_host.stderr, "未捕获异常的写法与命令行不同")
        missing_host, missing_real = self.both(["node", str(self.root / "没有这个.mjs")])
        self.assertNotEqual(0, missing_host.returncode)
        self.assertEqual(missing_real.returncode, missing_host.returncode)
        self.assertIn("没有这个.mjs", missing_host.stderr)
        # 显式退出与抛错是两种结果：退出码不同、stderr 不同，都不被当成成功
        self.assertNotEqual(got.returncode, async_host.returncode)
        self.assertNotEqual(got.stderr, async_host.stderr)
        self.assertNotEqual(0, named_host.returncode)

    def test_module_state_starts_over_for_every_request(self) -> None:
        """同一个宿主进程连着做几条请求：被导入的扩展模块里的模块级状态每条从零开始；argv、cwd、env 只归这一条请求，
        下一条不带就不留；请求做完之后、宿主重启之后，用例切进去的临时目录都删得掉。"""
        write(self.root, "state.mjs", "export const seen = [];\n")
        script = write(self.root, "use.mjs", """
            import * as fs from 'node:fs';
            import * as path from 'node:path';
            import { seen } from './state.mjs';
            seen.push(process.argv[2] ?? '无');
            fs.appendFileSync(new URL('./ran.log', import.meta.url), process.pid + '\\n');
            console.log(JSON.stringify([seen.length, process.argv.slice(2), path.basename(process.cwd()),
                                        process.env.STORY_HOST_PROBE ?? null]));
            """)
        ran = self.root / "ran.log"
        here = self.root / "here"
        here.mkdir()
        env = {**os.environ, "STORY_HOST_PROBE": "甲"}

        def pids() -> list[int]:
            """`same` 跑过的每条命令所在的进程：偶数位是宿主，奇数位是真实进程。"""
            return [int(p) for p in ran.read_text(encoding="utf-8").splitlines()]

        first = json.loads(self.same(["node", str(script), "a", "b c"], cwd=here, env=env).stdout)
        self.assertEqual([1, ["a", "b c"], "here", "甲"], first)
        second = json.loads(self.same(["node", str(script)]).stdout)
        self.assertEqual([1, [], Path.cwd().name, None], second, "上一条请求的 argv、cwd、env 留到了这一条")
        third = json.loads(self.same(["node", str(script), "a", "b c"], cwd=here, env=env).stdout)
        self.assertEqual(first, third, "模块级状态在同一个宿主进程里攒了下来")
        hosts, reals = pids()[0::2], pids()[1::2]
        self.assertEqual(3, len(hosts))
        self.assertEqual(1, len(set(hosts)), "这几条请求不在同一个宿主进程里")
        self.assertEqual(3, len(set(reals)), "真实进程没有各起一次")
        self.assertNotIn(hosts[0], reals)
        shutil.rmtree(here)                      # 请求做完，宿主已回到自己的目录：这个临时目录删得掉
        self.assertFalse(here.exists())

        again = self.root / "again"
        again.mkdir()
        bridge._host.stop()                      # 宿主在用例切进 again 之后重启
        os.chdir(again)
        try:
            restarted = json.loads(self.same(["node", str(script), "重启后"], cwd=again).stdout)
        finally:
            os.chdir(REPO)
        self.assertEqual([1, ["重启后"], "again", None], restarted)
        shutil.rmtree(again)                     # 重启后的宿主没把 again 当成自己的 cwd
        self.assertFalse(again.exists())
        self.assertNotEqual(hosts[0], pids()[6], "宿主没有重启")
        self.assertNotIn(pids()[6], reals)

    def test_a_strict_non_utf8_text_request_runs_as_a_real_process(self) -> None:
        """没给 encoding（本机区域编码）且 errors 为 strict 的文本请求解不开输出：执行前就交真实进程，
        抛给调用方的解码异常与真实子进程逐项相同；每次请求恰好执行一次，末次执行的身份是新的子进程而不是宿主。
        对照：字节模式与解得开的文本请求仍进同一个宿主，字节、输出与真实进程一致。"""
        if codecs.lookup(locale.getencoding()).name == "utf-8" or sys.flags.utf8_mode:
            self.skipTest("本机区域编码就是 UTF-8：没有解不开的形态")
        ran = self.root / "ran.jsonl"
        script = write(self.root, "zh.mjs", """
            import * as fs from 'node:fs';
            fs.appendFileSync(process.argv[2], JSON.stringify({pid: process.pid, argv: process.argv.slice(2)}) + '\\n');
            process.stdout.write('中文输出\\r\\n第二行\\n');
            process.stderr.write('ok\\n');
            """)
        cmd = ["node", str(script), str(ran)]

        def marks() -> list[dict]:
            return [json.loads(line) for line in ran.read_text(encoding="utf-8").splitlines()]

        # 先跑一条解得开的请求：它进宿主，宿主进程的身份由此记下
        before = bridge.jobs
        host = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(before + 1, bridge.jobs)
        self.assertEqual((0, "中文输出\n第二行\n", "ok\n"), (host.returncode, host.stdout, host.stderr))
        self.assertEqual([str(ran)], marks()[-1]["argv"])
        host_pid = marks()[-1]["pid"]

        def rejected(**kwargs) -> None:
            """严格非 UTF-8 的文本请求：单路 PIPE 把解码异常抛给调用方，双路 PIPE 那一路为 None；
            四次调用各执行一次，末次执行都是新的子进程。"""
            before, seen = bridge.jobs, len(marks())
            with self.assertRaises(UnicodeDecodeError) as via_bridge:
                subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kwargs)
            with self.assertRaises(UnicodeDecodeError) as via_real:
                bridge._real_run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kwargs)
            fields = ("encoding", "object", "start", "end", "reason")
            self.assertEqual([getattr(via_real.exception, f) for f in fields],
                             [getattr(via_bridge.exception, f) for f in fields], "桥接抛出的解码异常与真实子进程不是同一个")
            both_host = subprocess.run(cmd, capture_output=True, **kwargs)
            both_real = bridge._real_run(cmd, capture_output=True, **kwargs)
            self.assertEqual(before, bridge.jobs, "解不开的文本请求进了宿主")
            self.assertEqual((both_real.returncode, both_real.stdout, both_real.stderr),
                             (both_host.returncode, both_host.stdout, both_host.stderr))
            self.assertEqual((0, None, "ok\n"), (both_host.returncode, both_host.stdout, both_host.stderr))
            executed = [mark["pid"] for mark in marks()[seen:]]
            self.assertEqual(4, len(executed), "一次请求执行了不止一次")
            self.assertEqual(4, len(set(executed)), "末次执行不是新的子进程")
            self.assertNotIn(host_pid, executed, "末次执行是宿主")

        rejected(text=True)
        rejected(universal_newlines=True)

        def stays(**kwargs) -> subprocess.CompletedProcess:
            """解得开的请求：进同一个宿主，与真实进程逐项相同。"""
            before, seen = bridge.jobs, len(marks())
            host, real = subprocess.run(cmd, **kwargs), bridge._real_run(cmd, **kwargs)
            self.assertEqual(before + 1, bridge.jobs)
            self.assertEqual((real.returncode, real.stdout, real.stderr), (host.returncode, host.stdout, host.stderr))
            fresh = [mark["pid"] for mark in marks()[seen:]]
            self.assertEqual(2, len(fresh), "一次请求执行了不止一次")
            self.assertEqual(host_pid, fresh[0], "执行的进程不是宿主")
            self.assertNotIn(fresh[1], [host_pid, *[mark["pid"] for mark in marks()[:seen]]], "对照的真实进程不是新的")
            return host

        self.assertEqual("中文输出\r\n第二行\n".encode("utf-8"), stays(capture_output=True).stdout, "字节模式改了字节或换行")
        stays(capture_output=True, text=True, errors="replace")
        stays(capture_output=True, encoding="UTF8", errors="strict")

    def test_ts_script_preserves_explicit_preload_resolution_from_cwd(self) -> None:
        """`-r` 预载按这次请求的真实 cwd 解析：harness 脚本在装着 ts-node 的真实 harness 目录下由宿主跑通，
        换到解析不到预载的目录就以同一退出码、同一诊断失败；非 harness 脚本带绝对路径预载照常退回真实 node，结果相等。
        每次执行写下的进程身份分辨出是谁在跑。"""
        ran = self.root / "ran.log"
        probe = "import * as fs from 'node:fs';\nfs.appendFileSync(process.argv[2], process.pid + '\\n');\nconsole.log(42);\n"
        harness_entry = self.root / "framework" / "harness" / "scripts" / "probe.ts"
        harness_entry.parent.mkdir(parents=True)
        harness_entry.write_text(probe, encoding="utf-8")
        non_harness = write(self.root, "entry.ts", probe)
        write(self.root, "tsconfig.json", '{"compilerOptions":{"module":"commonjs"}}\n')
        bare = self.root / "bare"
        bare.mkdir()
        harness_cwd = REPO / "demo" / "framework" / "harness"          # 真实 harness 目录：预载从这里解析
        abs_preload = str((harness_cwd / "node_modules" / "ts-node" / "register" / "transpile-only").resolve())

        def pids() -> list[int]:
            return [int(p) for p in ran.read_text(encoding="utf-8").splitlines()]

        def diagnostic(stderr: str) -> tuple[str, str]:
            """与真实 node 相同的两行诊断：找不到的模块与错误码。"""
            lines = [line.strip().rstrip(",") for line in stderr.splitlines()]
            found = [line for line in lines if line.startswith(("Error: Cannot find module", "code: "))]
            self.assertEqual(2, len(found), stderr)
            return found[0], found[1]

        # 预载能从 cwd 解析：宿主执行，输出与真实 node 相同
        ok = self.same(["node", "-r", "ts-node/register/transpile-only", str(harness_entry), str(ran)], cwd=harness_cwd)
        self.assertEqual((0, "42\n", ""), (ok.returncode, ok.stdout, ok.stderr), ok.stderr)
        host_pid, real_pid = pids()
        self.assertNotEqual(host_pid, real_pid)

        # 同一命令换到解析不到预载的目录：宿主与真实 node 同一退出码、同一诊断，入口没有被执行
        h_fail, r_fail = self.both(["node", "-r", "ts-node/register/transpile-only", str(harness_entry), str(ran)], cwd=bare)
        self.assertNotEqual(0, h_fail.returncode)
        self.assertEqual(r_fail.returncode, h_fail.returncode)
        self.assertEqual(("Error: Cannot find module 'ts-node/register/transpile-only'", "code: 'MODULE_NOT_FOUND'"), diagnostic(h_fail.stderr))
        self.assertEqual(diagnostic(r_fail.stderr), diagnostic(h_fail.stderr))
        self.assertEqual(2, len(pids()), "入口在预载失败后还是执行了")

        # 绝对路径预载与 cwd 无关：仍是宿主执行
        ok = self.same(["node", "-r", abs_preload, str(harness_entry), str(ran)], cwd=self.root)
        self.assertEqual((0, "42\n"), (ok.returncode, ok.stdout), ok.stderr)
        self.assertEqual(host_pid, pids()[-2], "执行的进程不是宿主")
        self.assertNotIn(pids()[-1], pids()[:-1], "对照的真实进程不是新的")

        def falls_back(cwd: Path) -> None:
            """不支持的形态：非 harness 脚本带绝对路径预载，退回真实 node，结果相等。"""
            before, seen = bridge.jobs, len(pids())
            cmd = ["node", "-r", abs_preload, str(non_harness), str(ran)]
            host = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
            real = bridge._real_run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(before, bridge.jobs, "非 harness 脚本被交给了宿主")
            self.assertEqual((real.returncode, real.stdout, real.stderr), (host.returncode, host.stdout, host.stderr))
            self.assertEqual((0, "42\n"), (host.returncode, host.stdout), host.stderr)
            fresh = pids()[seen:]
            self.assertEqual(2, len(set(fresh)), "退回的调用没有各起一个真实进程")
            self.assertNotIn(host_pid, fresh)

        falls_back(self.root)
        falls_back(harness_cwd)


class PythonCommandsKeepTheRealProcess(unittest.TestCase):
    """Python 命令一律起真实解释器：外层 timeout 照样截断，输出与同环境的真实解释器逐字节相同，脚本里再起的 node 也不进宿主。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "extensions" / "skills" / "probe"     # 与产品脚本同样的目录形状
        self.dir.mkdir(parents=True)

    def test_python_commands_stay_real_with_timeouts_and_nested_node(self) -> None:
        """Python 命令一律起真实解释器：外层 timeout 照样截断，脚本里再起的 node 也不进宿主。"""
        slow = write(self.dir, "slow.py", "import time\ntime.sleep(5)\n")
        before = bridge.jobs
        with self.assertRaises(subprocess.TimeoutExpired):
            subprocess.run([sys.executable, str(slow)], capture_output=True, timeout=0.5)
        self.assertEqual(before, bridge.jobs)

        help_args = [sys.executable, str(DOCX_SVG), "--help"]
        before = bridge.jobs
        mine = subprocess.run(help_args, capture_output=True)
        real = bridge._real_run(help_args, capture_output=True)
        self.assertEqual(before, bridge.jobs)
        self.assertEqual((real.returncode, real.stdout, real.stderr), (mine.returncode, mine.stdout, mine.stderr))
        mjs = write(self.dir, "x.mjs", "console.log('来自 node');\n")
        script = write(self.dir, "calls_node.py", f"""
            import subprocess, sys
            r = subprocess.run(["node", {str(mjs)!r}], capture_output=True, text=True, encoding="utf-8")
            print(r.stdout, end="")
            sys.exit(r.returncode)
            """)
        before = bridge.jobs
        got = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((0, "来自 node\n"), (got.returncode, got.stdout))
        self.assertEqual(before, bridge.jobs, "Python 脚本里的 node 命令进了测试进程的宿主")


class OnlyTheAgreedFormsGoToTheHost(unittest.TestCase):
    def test_other_forms_start_a_real_process(self) -> None:
        """只有约定的形态进宿主。不支持的形态（别的 node 参数、要 stdin、换了预载、非 ESM 内联、不是 node、非主线程）
        照常起真实子进程：jobs 不增，输出与写下的状态都来自那个新的进程；约定的形态仍由同一个宿主执行；
        宿主关着时同一个入口 jobs 不增、node 真实成功。"""
        if not bridge.ENABLED:
            self.skipTest("宿主关着（STORY_TEST_NODE_HOST=0）：这一条比的就是宿主开着时哪些形态进宿主")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ran = root / "ran.log"
            script = write(root, "x.mjs", """
                import * as fs from 'node:fs';
                fs.appendFileSync(process.argv[2], process.pid + '\\n');
                console.log('ok');
                """)

            def pids() -> list[int]:
                return [int(p) for p in ran.read_text(encoding="utf-8").splitlines()] if ran.exists() else []

            # 约定的形态：进宿主，宿主进程的身份由此记下
            before = bridge.jobs
            first = subprocess.run(["node", str(script), str(ran)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(before + 1, bridge.jobs, "约定的形态没进宿主")
            self.assertEqual((0, "ok\n"), (first.returncode, first.stdout), first.stderr)
            host_pid = pids()[-1]

            def assert_real(before: int, seen: list[int], proc: subprocess.CompletedProcess) -> None:
                self.assertEqual(before, bridge.jobs, "不该交给宿主的形态被转了")
                self.assertEqual((0, "ok\n"), (proc.returncode, proc.stdout), proc.stderr)
                fresh = pids()[len(seen):]
                self.assertEqual(1, len(fresh), "一次请求执行了不止一次")
                self.assertNotIn(fresh[0], [host_pid, *seen], "末次执行不是新的子进程")

            def real_child(args: list[str], **kwargs) -> None:
                before, seen = bridge.jobs, pids()
                assert_real(before, seen, subprocess.run(args, capture_output=True, text=True, encoding="utf-8", **kwargs))

            real_child(["node", "-e", "require('fs').appendFileSync(process.argv[1], process.pid + '\\n'); console.log('ok')", str(ran)])   # 不是 ESM 内联
            real_child(["node", str(script), str(ran)], input="")                                    # 要 stdin
            real_child(["node", str(script), str(ran)], env={**os.environ, "NODE_OPTIONS": ""})       # 换了预载
            real_child(["node", "--trace-warnings", str(script), str(ran)])                           # 带别的 node 参数
            real_child([sys.executable, "-c", "import os, sys; open(sys.argv[1], 'a', encoding='utf-8').write(str(os.getpid()) + '\\n'); print('ok')", str(ran)])   # 不是 node

            # 非主线程：宿主一次只执行一条请求，线程里的调用起真实子进程
            box: dict = {}
            before, seen = bridge.jobs, pids()
            thread = threading.Thread(target=lambda: box.update(
                proc=subprocess.run(["node", str(script), str(ran)], capture_output=True, text=True, encoding="utf-8")))
            thread.start()
            thread.join()
            assert_real(before, seen, box["proc"])

            # 宿主关着（进程边界见证）：同一入口 jobs 不增，node 真实成功
            saved, bridge.real_cli = bridge.real_cli, True
            try:
                real_child(["node", str(script), str(ran)])
            finally:
                bridge.real_cli = saved

            # 宿主重新开着：约定的形态回到同一个宿主
            before = bridge.jobs
            again = subprocess.run(["node", str(script), str(ran)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(before + 1, bridge.jobs, "宿主关过一次之后约定的形态没回到宿主")
            self.assertEqual((0, "ok\n"), (again.returncode, again.stdout), again.stderr)
            self.assertEqual(host_pid, pids()[-1], "约定的形态不是同一个宿主执行的")


if __name__ == "__main__":
    unittest.main()
