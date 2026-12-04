"""人的原话只认整句选择；旧版本的流程契约不读。"""
from __future__ import annotations

import json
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

    def test_everyday_numbers_and_keys_do_not_pick(self) -> None:
        for reply in ("不用补，1 份 PRD 够了", "我再等 1 天", "10 月前要交付的那份", "按 plan 走，保持待定",
                      "第 2 份材料还没到，请先等等。", "等第 2 次会议开完再说。",
                      "2.5 个月后交付，先按第 2 次评审意见改。"):
            with self.subTest(reply=reply):
                self.refused(reply)

    def test_number_forms_and_labels_pick(self) -> None:
        for reply, want in (("1", 1), ("第2项", 2), ("选 3", 3), ("2.", 2), ("1）就这样", 1),
                            ("2）就这样吧", 2), ("材料够了，往下走", 1), ("材料够了，往下走。", 1),
                            ("选 2，还要补料", 2), ("2，还要补料", 2)):
            with self.subTest(reply=reply):
                self.assertEqual(want, self.picked(reply))

    def test_a_question_mark_does_not_become_a_choice(self) -> None:
        """「选2？」还在问这个选项是什么意思，不是「选2」；附言里没有决定也不签认。"""
        for reply in ("选2？", "选2？我还没有决定，材料还没齐。", "1）要等材料到了才这样",
                      "材料够了，往下走？", "材料够了，往下走，但先别动"):
            with self.subTest(reply=reply):
                self.refused(reply)

    def test_a_compound_choice_needs_every_clause_and_one_affirmation(self) -> None:
        self.assertEqual(2, self.picked("不选 1，选 2"))
        message = self.refused("选 1，选 2")
        self.assertIn("同时指到了几项", message)
        self.refused("不选 1")
        message = self.refused("选 2，不选 2")
        self.assertIn("同时被肯定又否定", message)

    def test_contradictory_clauses_are_not_subtracted_into_another_item(self) -> None:
        """「不选1，选1，选2」不能把否定与肯定相减后签下 2：同一项又否又肯定就是原话自相矛盾。

        换序也一样；只把肯定项数出来再减否定项，会把人的冲突答复变成一个确定选择。
        """
        for reply in ("不选 1，选 1，选 2", "选 1，不选 1，选 2", "选 2，不选 1，选 1",
                      "不选1，选1，选2"):
            with self.subTest(reply=reply):
                message = self.refused(reply)
                self.assertIn("同时被肯定又否定", message)
        message = self.refused("不选 3，选 1，选 2")
        self.assertIn("同时指到了几项", message)
        self.assertEqual(2, self.picked("不选 1，选 2"))

    def test_an_unpointed_reply_is_refused_instead_of_picked_for_the_person(self) -> None:
        message = self.refused("不用补，1 份 PRD 够了")
        self.assertIn("没有明确选到任何一项", message)
        self.assertIn("再问人", message)
        # 模型替人挑一项的旧入口已经退出：选哪一项只由人的原话决定。
        self.assertFalse(hasattr(asks, "map_reply"))
        self.assertNotIn("--chosen", FLOW_CLI.read_text(encoding="utf-8"))

    def test_s39_legacy_schema_refuses_to_continue_and_preserves_bytes(self) -> None:
        """S39 改判 #155：旧 schema 流程契约拒绝接续并指回原版，不自动迁移、不改写原件字节。"""
        with tempfile.TemporaryDirectory() as tmp:
            froot = Path(tmp) / "doc" / "features" / "REQ-OLD"
            cpath = froot / "AR" / "story-src" / "story-flow.json"
            cpath.parent.mkdir(parents=True, exist_ok=True)
            raw = json.dumps({"schema": state.SCHEMA - 1, "reqNo": "REQ-OLD", "status": "init"}, ensure_ascii=False).encode("utf-8")
            cpath.write_bytes(raw)
            with self.assertRaises(state.FlowError) as ctx:
                state.load(froot)
            msg = str(ctx.exception)
            self.assertIn("不是当前版本的流程契约", msg)
            self.assertIn("留在原版", msg)
            self.assertEqual(raw, cpath.read_bytes(), "旧 schema 拒接路径改写了原件字节")


if __name__ == "__main__":
    unittest.main()