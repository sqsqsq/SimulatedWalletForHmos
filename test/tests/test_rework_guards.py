"""人的原话只认整句选择；旧版本的流程契约不读。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from ext_workspace import DEV_EXT

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(DEV_EXT / "base" / "skills/story/scripts/core"))
from flow import asks, state  # noqa: E402

OPTIONS = [{"no": 1, "key": "plan", "label": "材料够了，往下走"},
           {"no": 2, "key": "more", "label": "还要补料"},
           {"no": 3, "key": "wait", "label": "保持待定"}]

FLOW_CLI = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story_flow.py"


class AReplyPointsOnlyByNumberFormOrLabel(unittest.TestCase):
    def picked(self, reply: str) -> int:
        return asks.pick_explicit(OPTIONS, reply)["no"]

    def refused(self, reply: str) -> str:
        with self.assertRaises(state.FlowError, msg=f"「{reply}」被当成了选择") as got:
            asks.pick_explicit(OPTIONS, reply)
        return str(got.exception)

    def test_an_unpointed_reply_is_refused_instead_of_picked_for_the_person(self) -> None:
        message = self.refused("不用补，1 份 PRD 够了")
        self.assertIn("没有明确选到任何一项", message)
        self.assertIn("再问人", message)
        # 模型替人挑一项的旧入口已经退出：选哪一项只由人的原话决定。
        self.assertFalse(hasattr(asks, "map_reply"))
        self.assertNotIn("--chosen", FLOW_CLI.read_text(encoding="utf-8"))

        for reply in ("不用补，1 份 PRD 够了", "我再等 1 天", "10 月前要交付的那份", "按 plan 走，保持待定",
                      "第 2 份材料还没到，请先等等。", "等第 2 次会议开完再说。",
                      "2.5 个月后交付，先按第 2 次评审意见改。"):
            with self.subTest(everyday=reply):
                self.refused(reply)

        for reply, want in (("1", 1), ("第2项", 2), ("选 3", 3), ("2.", 2), ("1）就这样", 1),
                            ("2）就这样吧", 2), ("材料够了，往下走", 1), ("材料够了，往下走。", 1),
                            ("选 2，还要补料", 2), ("2，还要补料", 2)):
            with self.subTest(picked=reply):
                self.assertEqual(want, self.picked(reply))

        for reply in ("选2？", "选2？我还没有决定，材料还没齐。", "1）要等材料到了才这样",
                      "材料够了，往下走？", "材料够了，往下走，但先别动"):
            with self.subTest(question=reply):
                self.refused(reply)

        self.assertEqual(2, self.picked("不选 1，选 2"))
        self.assertIn("同时指到了几项", self.refused("选 1，选 2"))
        self.refused("不选 1")
        self.assertIn("同时被肯定又否定", self.refused("选 2，不选 2"))

        for reply in ("不选 1，选 1，选 2", "选 1，不选 1，选 2", "选 2，不选 1，选 1", "不选1，选1，选2"):
            with self.subTest(contradiction=reply):
                self.assertIn("同时被肯定又否定", self.refused(reply))
        self.assertIn("同时指到了几项", self.refused("不选 3，选 1，选 2"))

    def test_s39_legacy_schema_refuses_to_continue_and_preserves_bytes(self) -> None:
        """S39/S43 改判 #155：经公开 CLI `story_flow.py status` 验证旧 schema 拒绝接续并指回原版，不迁移、不改写原件字节。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            froot = root / "doc" / "features" / "REQ-OLD"
            cpath = froot / "AR" / "story-src" / "story-flow.json"
            cpath.parent.mkdir(parents=True, exist_ok=True)
            raw = json.dumps({"schema": state.SCHEMA - 1, "reqNo": "REQ-OLD", "status": "init"}, ensure_ascii=False).encode("utf-8")
            cpath.write_bytes(raw)
            proc = subprocess.run(
                [sys.executable, str(FLOW_CLI), "status", "--feature", "REQ-OLD", "--project-root", str(root)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
            self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
            msg = proc.stdout + proc.stderr
            self.assertIn("不是当前版本的流程契约", msg)
            self.assertIn("留在原版", msg)
            self.assertEqual(raw, cpath.read_bytes(), "旧 schema 拒接路径改写了原件字节")


if __name__ == "__main__":
    unittest.main()