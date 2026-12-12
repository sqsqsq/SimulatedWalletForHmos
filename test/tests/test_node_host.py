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
