"""需求来源：本项目只有 AR 开头的需求挂在需求系统上，其余编号都是本地需求。

锁住：
  ① 对接层三条命令对本地需求在访问系统之前失败，名字不限 local——问题单、自定义名、
     中间含 AR 的编号都算本地；AR 开头而系统上查无此单仍是故障，不降级成本地；
  ② 对接层只有 fetch / archive / restore，流程帮助归 `/story help`；
  ③ 建骨架的来源标记按编号，需求目录里留着 `AR/detail.json` 也照编号判；core（status / next）与
     对接层在公开入口对同一组编号的识别一致，显式 AR 编号照常走真实需求系统；
  ④ core 与对接层互不认识对方：core 的代码里没有对接层的路径或程序名，对接层的代码里没有 core 的命令。
     注释与文档字符串里描述另一层的职责不算。
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from ext_workspace import DEV_EXT

REPO = Path(__file__).resolve().parents[2]
STORY = DEV_EXT / "base" / "skills" / "story"
STORY_JS = DEV_EXT / "adapters" / "scripts" / "story.js"
CORE = STORY / "scripts" / "core"

LOCAL = ["ISSUE-206", "local-demo", "myreq", "XAR1", "ar90001"]
SYSTEM = ["AR90006", "AR-not-exist"]


def run_story(*args: str, system: Path) -> tuple[int, dict | None, str]:
    """退出码、stdout 末行 JSON（参数错时没有，为 None）、stderr。"""
    proc = subprocess.run(["node", str(STORY_JS), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60,
                          env={**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(system)})
    rows = [l for l in proc.stdout.splitlines() if l.strip().startswith("{")]
    return proc.returncode, (json.loads(rows[-1]) if rows else None), proc.stderr


class BothSidesOfCoreJudgeTheSame(unittest.TestCase):
    def test_a_leftover_detail_file_does_not_make_a_local_requirement_remote(self) -> None:
        """A1：需求目录里留着真实的本地单登记（`AR/detail.json`）仍是本地需求，显式 AR 编号照常走真实需求系统。

        起点都是真实生产者：car-key-sharing Case 放进需求目录的本地单登记、仓内真实的需求系统目录、对接层自己的
        `token.js`。断言落在两侧公开入口的实际结果与副作用上——core 的 `story-cli`（next / status）与对接层的
        `story.js`（fetch）：本地票不发取材动作、零取材回执、需求系统逐字节未动；系统票把系统原件逐字节取回。
        """
        cli = CORE / "story-cli.mjs"
        local_ticket = REPO / "test" / "cases" / "car-key-sharing" / "workspace" / "AR" / "detail.json"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            system = root / "requirement-system"
            shutil.copytree(REPO / "test" / "requirement-system", system)

            def snapshot(base: Path) -> dict[str, bytes]:
                return {p.relative_to(base).as_posix(): p.read_bytes() for p in sorted(base.rglob("*")) if p.is_file()}

            def core(*args: str) -> tuple[int, dict, str]:
                p = subprocess.run(["node", str(cli), *args, "--project-root", str(root), "--json"],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
                return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else {}), p.stderr

            feat = root / "doc" / "features" / "ISSUE-206"
            (feat / "AR").mkdir(parents=True)
            shutil.copy2(local_ticket, feat / "AR" / "detail.json")
            leftover = (feat / "AR" / "detail.json").read_bytes()
            self.assertEqual("ISSUE-206", json.loads(leftover)["reqNo"])
            system_before = snapshot(system)
            tok = subprocess.run(["node", str(STORY_JS.with_name("token.js"))], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(0, tok.returncode, tok.stderr)
            mcp_token = tok.stdout.strip()
            self.assertTrue(mcp_token)

            # 1) core 侧：遗留登记不改来源，story-cli init 走离线本地取材即止，不创建 state.json / blueprint / fetched.json
            code, init_out, err = core("init", "ISSUE-206")
            self.assertEqual(0, code, err)
            self.assertEqual("local", init_out["mode"])
            self.assertIsNone(init_out["remote_baseline"])
            self.assertFalse((feat / "AR" / "story-src" / "state.json").exists(), "init 不得创建 state.json")
            self.assertFalse((feat / "blueprint").exists(), "init 不得创建 blueprint 目录")
            self.assertEqual(leftover, (feat / "AR" / "detail.json").read_bytes(), "遗留登记被改写")
            self.assertFalse((feat / "AR" / "story-src" / "fetched.json").exists(), "本地需求不该有取材回执")

            # 2) 对接层侧：系统可达时也在访问系统之前拒绝本地票，批次目录与取材回执都不产生
            for cmd in ("fetch", "archive", "restore"):
                code, out, err = run_story(cmd, "ISSUE-206", mcp_token, "--out", "doc/features/ISSUE-206/inbox/fetch-local",
                                           "--project-root", str(root), system=system)
                self.assertNotEqual(0, code, cmd)
                self.assertIsNone(out, cmd)
                self.assertIn("本地需求", err)
                self.assertNotIn("查无此单", err)
                self.assertNotIn("需求系统不可达", err)
            self.assertFalse((feat / "inbox" / "fetch-local").exists())
            self.assertFalse((feat / "AR" / "story-src" / "fetched.json").exists())
            self.assertEqual(system_before, snapshot(system), "拒绝本地票时动了需求系统")

            # 3) 显式 AR 编号照常走真实系统：只读 status 判系统且零写盘，已退出的 next 明拒，真实 fetch 把系统原件逐字节取回
            before_status = snapshot(root)
            code, st, err = core("status", "--feature", "AR90006")
            self.assertEqual(0, code, err)
            self.assertEqual("system", st["source"])
            self.assertEqual(before_status, snapshot(root), "只读 status 写了盘")
            code, retired_next, _ = core("next", "--feature", "AR90006")
            self.assertEqual(1, code)
            self.assertEqual("retired_command", retired_next["error"]["rule"])
            code, out, err = run_story("fetch", "AR90006", mcp_token, "--out", "doc/features/AR90006/inbox/fetch-1",
                                       "--project-root", str(root), system=system)
            self.assertEqual(0, code, err)
            self.assertEqual((True, 3, 0, "SR90006", "RR90006"),
                             (out["success"], out["fetched"], out["failed"], out["parentNo"], out["rrNo"]))
            batch = root / "doc" / "features" / "AR90006" / "inbox" / "fetch-1"
            for name, origin in (("AR-design.md", "AR90006/design.md"), ("SR-design.md", "SR90006/design.md"),
                                 ("RR-prd.md", "RR90006/prd.md")):
                self.assertEqual((system / origin).read_bytes(), (batch / name).read_bytes(), name)
            receipt = json.loads((batch / ".receipt.json").read_text(encoding="utf-8"))
            self.assertEqual(("AR90006", "SR90006", "RR90006"), (receipt["reqNo"], receipt["parentNo"], receipt["rrNo"]))
            fetched = json.loads((root / "doc" / "features" / "AR90006" / "AR" / "story-src" / "fetched.json")
                                 .read_text(encoding="utf-8"))
            self.assertIsInstance(fetched["delivery_requirements"]["design_reference"], bool)
            self.assertEqual(leftover, (feat / "AR" / "detail.json").read_bytes())
            self.assertFalse((feat / "AR" / "story-src" / "fetched.json").exists())

            # 4) 系统上查无此单的 AR 编号仍是系统票的失败，不降级成本地
            code, out, err = run_story("fetch", "AR-not-exist", mcp_token, "--out", "doc/features/AR-not-exist/inbox/fetch-1",
                                       "--project-root", str(root), system=system)
            self.assertNotEqual(0, code)
            self.assertFalse(out["success"])
            self.assertIn("查无此单", out["error"])
            self.assertNotIn("本地需求", out["error"])

            # 5) 两侧公开入口对整组编号的识别一致（遗留登记在场）：core 判来源，对接层对每个本地票都在访问系统前拒绝
            ids = LOCAL + SYSTEM
            self.assertEqual(["local"] * len(LOCAL) + ["system"] * len(SYSTEM),
                             [core("status", "--feature", fid)[1]["source"] for fid in ids])
            adapter_refused = []
            for fid in LOCAL:
                code, out, err = run_story("fetch", fid, mcp_token, "--out", f"doc/features/{fid}/inbox/fetch-probe",
                                           "--project-root", str(root), system=system)
                adapter_refused.append(code != 0 and out is None and "本地需求" in err)
            self.assertEqual([True] * len(LOCAL), adapter_refused)
            self.assertEqual([], sorted(p.relative_to(root).as_posix() for p in root.rglob("fetch-probe")))
            self.assertEqual(system_before, snapshot(system))


if __name__ == "__main__":
    unittest.main()
