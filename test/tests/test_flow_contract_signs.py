"""流程契约只有一个写入者，交付门之后只问一件事。

  ① 契约带自身摘要：手改之后任一命令报「契约被手改」并给恢复路径，命令照常执行；
     下一次由脚本写入就重算摘要，提示消失（AC14）；
  ② 登记之后的下一步是交付门：通过后按授权继续，或问一次交付选择（送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进）；
     交付门上的口头评审不再是 update 的入口（AC18）。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ext_workspace import DEV_EXT

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = DEV_EXT / "base" / "skills" / "story"
FLOW = SKILL / "scripts" / "core" / "story_flow.py"
FEATURE = "AR90001"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flow_steps import write_gaps  # noqa: E402


class AHandEditIsReportedNotBlocking(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.fr = self.root / "doc" / "features" / FEATURE
        for part in ("RR", "SR", "AR"):
            (self.fr / part).mkdir(parents=True)
        (self.fr / "RR" / "prd.md").write_text("# 产品需求\n\n背景。\n", encoding="utf-8")
        (self.fr / "SR" / "design.md").write_text("# 系统设计\n\n分工。\n", encoding="utf-8")
        self.contract = self.fr / "AR" / "story-src" / "story-flow.json"

    def flow(self, *args: str) -> dict:
        proc = subprocess.run(
            [sys.executable, str(FLOW), *args, "--feature", FEATURE, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        return json.loads(proc.stdout[proc.stdout.index("{"):])

    def test_a_hand_edit_is_reported_and_the_command_still_runs(self) -> None:
        self.flow("init")
        self.assertNotIn("warning", self.flow("round"))
        data = json.loads(self.contract.read_text(encoding="utf-8"))
        data["rounds"][0]["materials"]["digest"] = "手改的一句范围"
        self.contract.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        out = self.flow("status")
        self.assertTrue(out["success"], out)
        self.assertIn("被手改", out["warning"])
        self.assertIn("status", out["warning"], "没给出恢复路径")

        write_gaps(self.fr / "AR" / "story-src")
        again = self.flow("round")
        self.assertTrue(again["success"], "摘要不符把后续命令挡住了")
        self.assertNotIn("warning", self.flow("status"), "脚本重写之后摘要没重算")


class TheDeliveryGateAsksOneThing(unittest.TestCase):
    """S23 C07：通过真实公开入口 `story_flow.py status` 与 `story-build check --deliver` 验证交付门行为。

    覆盖：① `story_written` 状态路由到 `run_delivery_gate` 并复用已有授权、不将口头评审导回 `update`；
    ② 系统单 `--deliver` 输出五项交付选择、授权优先指引与新改稿/新决定转 `/story update`，且登记后手改 Story 被拦。
    """

    def test_registered_system_story_status_and_deliver_gate_runtime(self) -> None:
        from test_story_update import RegisteredCase  # noqa: PLC0415

        helper = RegisteredCase()
        helper.setUp()
        try:
            st = helper.flow("status")
            self.assertEqual("run_delivery_gate", st.get("next"), st)
            action = str(st.get("action") or "")
            self.assertIn("--deliver", action)
            self.assertIn("已有明确授权", action)
            self.assertNotIn("进入 plan", action)
            for gone in ("交付门上人给的评审意见", "交付门上人的评审意见"):
                self.assertNotIn(gone, action)

            def run_deliver() -> subprocess.CompletedProcess:
                return subprocess.run(
                    ["node", str(helper.BUILD), "check", "--deliver",
                     "--feature", helper.feature_root.name, "--project-root", str(helper.root)],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                )

            ok_proc = run_deliver()
            self.assertEqual(0, ok_proc.returncode, ok_proc.stdout + ok_proc.stderr)
            out = ok_proc.stdout
            self.assertIn("已有明确授权就按其范围继续", out)
            for choice in ("送审", "完整设计交接", "实现方案", "完整实现", "暂不推进"):
                self.assertIn(choice, out, f"系统单 --deliver 缺少交付选项「{choice}」")
            self.assertIn("/story update", out, "缺少新改稿或新业务决定转 /story update 指引")
            self.assertNotIn("进入 plan", out)

            # 登记后直接改写 AR/story.md：交付门必须拦截，要求走 update / 重新登记
            story_path = helper.feature_root / "AR" / "story.md"
            story_path.write_text(story_path.read_text(encoding="utf-8") + "\n新增未登记变更。\n", encoding="utf-8")
            bad_proc = run_deliver()
            self.assertNotEqual(0, bad_proc.returncode, "登记后改稿时交付门未拦截")
        finally:
            helper.doCleanups()


if __name__ == "__main__":
    unittest.main()
