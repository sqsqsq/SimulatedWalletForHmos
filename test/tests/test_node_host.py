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
        """`process.exit(n)` 当场结束且不执行后续回调，内联 ESM 原样传递参数。"""
        script = write(self.root, "exit.mjs", """
            process.stdout.write('前\\n');
            Promise.resolve().then(() => { process.exit(3); process.stdout.write('后\\n'); });
            """)
        got = self.same(["node", str(script)])
        self.assertEqual((3, "前\n"), (got.returncode, got.stdout))
        source = "console.log(JSON.stringify(process.argv.slice(1)));"
        self.assertEqual('["x","y"]\n', self.same(["node", "--input-type=module", "-e", source, "--", "x", "y"]).stdout)
        self.assertEqual('["x"]\n', self.same(["node", "--input-type=module", "-e", source, "x"]).stdout)

    def test_exit_code_without_exit_and_a_thrown_error(self) -> None:
        code = write(self.root, "code.mjs", "process.exitCode = 4; console.log('设了退出码');\n")
        self.assertEqual(4, self.same(["node", str(code)]).returncode)
        boom = write(self.root, "boom.mjs", "setTimeout(() => { throw new Error('异步里炸了'); }, 1);\n")
        host, real = self.both(["node", str(boom)])
        self.assertEqual((1, 1), (real.returncode, host.returncode))
        self.assertIn("异步里炸了", host.stderr)
        named = write(self.root, "named.mjs", """
            class KnowledgeError extends Error {}
            throw new KnowledgeError('不合协议', { cause: new Error('底层') });
            """)
        host, real = self.both(["node", str(named)])
        for line in ("KnowledgeError: 不合协议", "[cause]: Error: 底层"):
            self.assertIn(line, real.stderr)
            self.assertIn(line, host.stderr, "未捕获异常的写法与命令行不同")
        missing_host, missing_real = self.both(["node", str(self.root / "没有这个.mjs")])
        self.assertNotEqual(0, missing_host.returncode)
        self.assertEqual(missing_real.returncode, missing_host.returncode)
        self.assertIn("没有这个.mjs", missing_host.stderr)

    def test_argv_cwd_and_env_belong_to_the_request(self) -> None:
        script = write(self.root, "who.mjs", """
            import * as path from 'node:path';
            console.log(JSON.stringify([process.argv.slice(2), path.basename(process.cwd()), process.env.STORY_HOST_PROBE ?? null]));
            """)
        here = self.root / "here"
        here.mkdir()
        env = {**os.environ, "STORY_HOST_PROBE": "甲"}
        self.assertEqual('[["a","b c"],"here","甲"]\n', self.same(["node", str(script), "a", "b c"], cwd=here, env=env).stdout)
        # 下一条请求不带那个变量、不给 cwd：上一条的设置不留下
        self.assertNotIn("甲", self.same(["node", str(script)]).stdout)

    def test_module_state_starts_over_for_every_request(self) -> None:
        """被导入的扩展模块里的模块级缓存每条请求从零开始，与每条命令一个进程时一样。"""
        write(self.root, "state.mjs", "export const seen = []; \n")
        script = write(self.root, "use.mjs", """
            import { seen } from './state.mjs';
            seen.push(1);
            console.log(seen.length);
            """)
        for _ in range(3):
            self.assertEqual("1\n", self.same(["node", str(script)]).stdout)

    def test_bytes_mode_and_newlines_match_subprocess(self) -> None:
        script = write(self.root, "crlf.mjs", "process.stdout.write('一\\r\\n二\\n');\n")
        host = subprocess.run(["node", str(script)], capture_output=True)
        real = bridge._real_run(["node", str(script)], capture_output=True)
        self.assertEqual(real.stdout, host.stdout, "字节模式不能转换换行")
        self.same(["node", str(script)])          # 文本模式按 subprocess 的通用换行

    def test_a_strict_non_utf8_text_request_runs_as_a_real_process(self) -> None:
        """没给 encoding（本机区域编码）且 errors 为 strict 的文本请求解中文会失败：执行前就交真实进程，
        返回值与错误通道都是真实的——单路 PIPE 抛给调用方，双路 PIPE 在读取线程里报错、那一路为 None。"""
        if codecs.lookup(locale.getencoding()).name == "utf-8" or sys.flags.utf8_mode:
            self.skipTest("本机区域编码就是 UTF-8：没有解不开的形态")
        script = write(self.root, "zh.mjs", "process.stdout.write('中文输出\\n'); process.stderr.write('ok\\n');\n")
        for kwargs in ({"text": True}, {"universal_newlines": True}):
            with self.subTest(**kwargs):
                before = bridge.jobs
                with self.assertRaises(UnicodeDecodeError):
                    subprocess.run(["node", str(script)], stdout=subprocess.PIPE, **kwargs)
                with self.assertRaises(UnicodeDecodeError):
                    bridge._real_run(["node", str(script)], stdout=subprocess.PIPE, **kwargs)
                host = subprocess.run(["node", str(script)], capture_output=True, **kwargs)
                real = bridge._real_run(["node", str(script)], capture_output=True, **kwargs)
                self.assertEqual(before, bridge.jobs, "解不开的文本请求进了宿主")
                self.assertEqual((real.returncode, real.stdout, real.stderr), (host.returncode, host.stdout, host.stderr))

    def test_text_that_always_decodes_stays_in_the_host_and_matches(self) -> None:
        """给了不报错的 errors 或 UTF-8：宿主承担，按同一份字节解码，与真实进程逐项相同（包括乱码本身）。"""
        script = write(self.root, "zh.mjs", "process.stdout.write('中文输出\\n'); process.stderr.write('ok\\n');\n")
        for kwargs in ({"text": True, "errors": "replace"}, {"encoding": "utf-8"}, {"encoding": "UTF8", "errors": "strict"}):
            with self.subTest(**kwargs):
                before = bridge.jobs
                host = subprocess.run(["node", str(script)], capture_output=True, **kwargs)
                self.assertEqual(before + 1, bridge.jobs)
                real = bridge._real_run(["node", str(script)], capture_output=True, **kwargs)
                self.assertEqual((real.returncode, real.stdout, real.stderr), (host.returncode, host.stdout, host.stderr))

    def test_commands_from_another_thread_start_real_processes(self) -> None:
        """宿主一次只执行一条请求：用例自己开线程起的命令照常起真实进程。"""
        script = write(self.root, "t.mjs", "console.log('ok');\n")
        before, box = bridge.jobs, {}
        t = threading.Thread(target=lambda: box.setdefault("p", subprocess.run(["node", str(script)], capture_output=True, text=True)))
        t.start()
        t.join()
        self.assertEqual((before, "ok\n"), (bridge.jobs, box["p"].stdout))

    def test_a_restarted_host_does_not_hold_the_directory_the_test_was_in(self) -> None:
        """宿主在请求之间重启时不继承用例那时所在的 cwd——否则 Windows 上那个目录删不掉。"""
        here = self.root / "here"
        here.mkdir()
        script = write(self.root, "y.mjs", "console.log('ok');\n")
        bridge._host.stop()
        os.chdir(here)
        try:
            self.assertEqual("ok\n", self.same(["node", str(script)]).stdout)
        finally:
            os.chdir(REPO)
        shutil.rmtree(here)

    def test_non_harness_ts_script_with_abs_preload_falls_back_and_matches_real_node(self) -> None:
        """非 framework/harness 下的 TS 脚本即便带了绝对路径 -r preload，也必须退回真实进程且结果一致。"""
        entry = write(self.root, "entry.ts", "console.log(42);\n")
        write(self.root, "tsconfig.json", '{"compilerOptions":{"module":"commonjs"}}\n')
        other = self.root / "other"
        other.mkdir()
        write(other, "tsconfig.json", '{"compilerOptions":{"module":"commonjs"}}\n')
        abs_preload = str((REPO / "demo" / "framework" / "harness" / "node_modules" / "ts-node" / "register" / "transpile-only").resolve())
        for cwd in (other, self.root):
            cmd = ["node", "-r", abs_preload, str(entry)]
            self.assertIsNone(bridge._request(cmd, {"cwd": str(cwd)}))
            before = bridge.jobs
            host = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
            real = bridge._real_run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(before, bridge.jobs)
            self.assertEqual((0, "42\n"), (host.returncode, host.stdout), host.stderr)
            self.assertEqual((real.returncode, real.stdout), (host.returncode, host.stdout))

    def test_ts_script_preserves_explicit_preload_resolution_from_cwd(self) -> None:
        """-r preload 严格按调用 cwd 解析：非 harness 脚本不拦截；harness 脚本保留 preload 并在 cwd 不可解析时同码失败。"""
        non_harness = write(self.root, "entry.ts", "console.log(42);\n")
        write(self.root, "tsconfig.json", '{"compilerOptions":{"module":"commonjs"}}\n')
        rel_cmd = ["node", "-r", "ts-node/register/transpile-only", str(non_harness)]
        self.assertIsNone(bridge._request(rel_cmd, {"cwd": str(self.root)}))
        before = bridge.jobs
        host = subprocess.run(rel_cmd, cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        real = bridge._real_run(rel_cmd, cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(before, bridge.jobs)
        self.assertNotEqual(0, host.returncode)
        self.assertEqual(real.returncode, host.returncode)
        self.assertIn("Cannot find module", host.stderr)

        harness_entry = self.root / "framework" / "harness" / "scripts" / "probe.ts"
        harness_entry.parent.mkdir(parents=True)
        harness_entry.write_text("console.log(42);\n", encoding="utf-8")

        harness_rel = ["node", "-r", "ts-node/register/transpile-only", str(harness_entry)]
        req_rel = bridge._request(harness_rel, {"cwd": str(self.root)})
        self.assertIsNotNone(req_rel)
        self.assertEqual("ts-node/register/transpile-only", req_rel["preload"])
        h_fail, r_fail = self.both(harness_rel, cwd=self.root)
        self.assertNotEqual(0, h_fail.returncode)
        self.assertEqual(r_fail.returncode, h_fail.returncode)
        self.assertIn("Cannot find module", h_fail.stderr)

        abs_preload = str((REPO / "demo" / "framework" / "harness" / "node_modules" / "ts-node" / "register" / "transpile-only").resolve())
        harness_abs = ["node", "-r", abs_preload, str(harness_entry)]
        req_abs = bridge._request(harness_abs, {"cwd": str(self.root)})
        self.assertIsNotNone(req_abs)
        self.assertEqual(abs_preload, req_abs["preload"])
        h_ok, r_ok = self.both(harness_abs, cwd=self.root)
        self.assertEqual((0, "42\n"), (h_ok.returncode, h_ok.stdout), h_ok.stderr)
        self.assertEqual((r_ok.returncode, r_ok.stdout), (h_ok.returncode, h_ok.stdout))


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


class TheComparisonRecordKeepsTheWholeCall(unittest.TestCase):
    """`STORY_TEST_NODE_HOST_LOG` 的每条记录能唯一认出是哪一次调用，原始输出原样留着；归一只换临时根与仓根。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        log = tempfile.TemporaryDirectory()
        self.addCleanup(log.cleanup)
        self.log = Path(log.name)
        saved = bridge.LOG_DIR
        bridge.LOG_DIR = str(self.log)
        self.addCleanup(setattr, bridge, "LOG_DIR", saved)

    def records(self) -> list[dict]:
        return [json.loads(line) for f in self.log.glob("*.jsonl") for line in f.read_text(encoding="utf-8").splitlines()]

    def test_two_calls_of_one_script_and_an_inline_module_are_told_apart(self) -> None:
        script = write(self.root, "echo.mjs", "console.log(process.argv.slice(2).join('|'));\n")
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other, True)
        subprocess.run(["node", str(script), "a", "b", "c", "第四个", str(other / "f.txt")], capture_output=True, encoding="utf-8")
        subprocess.run(["node", str(script), "a"], capture_output=True, encoding="utf-8", timeout=60)
        source = "console.log('内联');"
        subprocess.run(["node", "--input-type=module", "-e", source, "--", "x"], capture_output=True, encoding="utf-8",
                       env={**os.environ, "STORY_HOST_PROBE": str(self.root / "p")})
        first, second, inline = self.records()[-3:]
        self.assertEqual(["a", "b", "c", "第四个", "<TMP2>\\f.txt"], first["argv"], "参数没记全或两个临时根没分开")
        self.assertEqual(["a"], second["argv"])
        self.assertEqual(first["entry"], second["entry"])
        self.assertEqual("sha256:" + hashlib.sha256(script.read_bytes()).hexdigest(), first["entry_bytes"])
        self.assertEqual({"timeout": 60, "encoding": "utf-8", "capture_output": True}, second["options"])
        self.assertTrue(first["raw"]["stdout"].startswith("a|b|c|第四个|" + str(other)), "原始输出被改了")
        self.assertEqual(second["i"], first["i"] + 1)
        self.assertEqual("call", first["phase"])
        self.assertEqual("eval:sha256:" + hashlib.sha256(source.encode("utf-8")).hexdigest(), inline["entry"])
        digest = inline["entry_bytes"].removeprefix("sha256:")
        self.assertEqual(source, (self.log / "eval" / f"{digest}.mjs").read_text(encoding="utf-8"))
        self.assertEqual({"STORY_HOST_PROBE": "<TMP1>\\p"}, inline["env"])

        fail = write(self.root, "fail.mjs", "console.error('坏了'); process.exit(2);\n")
        with self.assertRaises(subprocess.CalledProcessError):
            subprocess.run(["node", str(fail)], capture_output=True, encoding="utf-8", check=True)
        rec = self.records()[-1]
        self.assertEqual((2, "坏了\n"), (rec["rc"], rec["raw"]["stderr"]))


class OnlyTheAgreedFormsGoToTheHost(unittest.TestCase):
    def test_other_forms_start_a_real_process(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = write(Path(tmp), "x.mjs", "console.log('ok');\n")
            forms = [
                (["node", "-e", "console.log('ok')"], {}),                                   # 不是 ESM 内联
                (["node", str(script)], {"input": ""}),                                        # 要 stdin
                (["node", str(script)], {"env": {**os.environ, "NODE_OPTIONS": ""}}),          # 换了预载
                (["node", "--trace-warnings", str(script)], {}),                               # 带别的 node 参数
                ([sys.executable, "-c", "print('ok')"], {}),                                   # 不是 node
            ]
            for args, kwargs in forms:
                with self.subTest(args=args[:2], kwargs=list(kwargs)):
                    before = bridge.jobs
                    proc = subprocess.run(args, capture_output=True, text=True, **kwargs)
                    self.assertEqual(before, bridge.jobs, "不该交给宿主的形态被转了")
                    self.assertEqual(0, proc.returncode, proc.stderr)


class AProcessBoundaryWitnessUsesTheRealCommandLine(unittest.TestCase):
    """声明 `REAL_CLI = True` 的用例照常起真实进程。"""
    REAL_CLI = True

    def test_nothing_goes_to_the_host(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = write(Path(tmp), "x.mjs", "console.log('ok');\n")
            before = bridge.jobs
            self.assertEqual("ok\n", subprocess.run(["node", str(script)], capture_output=True, text=True).stdout)
            self.assertEqual(before, bridge.jobs)


if __name__ == "__main__":
    unittest.main()
