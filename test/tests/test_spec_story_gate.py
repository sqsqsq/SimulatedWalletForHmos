"""流程契约的材料关卡取值读自章节合同：读不到要出声，合法记录照判，每条记录是完整的人签；
设计问答的原话记录只存证据，旧 schema 与旧范围/会议裁决记录明确不接续。"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from ext_workspace import DEV_EXT

REPO_ROOT = Path(__file__).resolve().parents[2]
FEATURE = "AR90001"

MINIMAL_FLOW = {
    "schema": 7,
    "feature": FEATURE,
    "status": "gathering",
    "rounds": [{"round": 1, "gates": []}],
}


class TestTheGateChoicesComeFromTheContract(unittest.TestCase):
    """第一级关卡的值域读自章节合同：**读不到要出声**，不退化成空集。

    退化成空集的话，每一条合法的 `material_scope` 记录都会被判成「chosen 非法」，
    作者拿着一份合法契约去改它，而坏掉的是合同的读取路径。
    """

    EXT = DEV_EXT / "base" / "skills" / "story"

    def setUp(self) -> None:
        self.node = shutil.which("node")
        if self.node is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # 按机制自己的相对定位复制一份：gates 从它自己的位置找 contracts/ 与 hooks/
        self.base = Path(self._tmp.name) / "base"
        self.skill = self.base / "skills" / "story"
        shutil.copytree(self.EXT / "scripts", self.skill / "scripts")
        shutil.copytree(self.EXT / "contracts", self.skill / "contracts")
        shutil.copytree(DEV_EXT / "base" / "hooks", self.base / "hooks")
        self.feature_root = Path(self._tmp.name) / "doc" / "features" / FEATURE
        (self.feature_root / "AR" / "story-src").mkdir(parents=True)
        flow = dict(MINIMAL_FLOW)
        flow["rounds"] = [{
            "round": 1, "materials": {"digest": "d1"},
            "positioning": {"scope_text": "本 AR 承载提交与回执", "sr_related_ars": []},
            "gates": [{"gate": "material_scope", "chosen": "confirm_scope",
                       "options": [{"key": "confirm_scope"}], "outcome": "accepted",
                       "at": "2026-09-12T00:00:00", "by": "human", "ask_id": "a1", "reply": "1"}],
        }]
        (self.feature_root / "AR" / "story-src" / "story-flow.json").write_text(
            json.dumps(flow, ensure_ascii=False, indent=2), encoding="utf-8")

    def problems(self) -> list[str]:
        script = (
            "import {pathToFileURL} from 'node:url';"
            "const m=await import(pathToFileURL(process.argv[1]).href);"
            "console.log(JSON.stringify(m.flowProblems(process.argv[2])));")
        proc = subprocess.run(
            [self.node, "--input-type=module", "-e", script, "--",
             str(self.skill / "scripts" / "core" / "gates.mjs"), str(self.feature_root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_a_legal_contract_judges_the_choice(self) -> None:
        self.assertEqual([], self.problems())

    def test_a_broken_contract_is_reported_not_swallowed(self) -> None:
        (self.skill / "contracts" / "story-chapters.json").write_text("{ 坏了", encoding="utf-8")
        problems = self.problems()
        self.assertTrue(any("章节合同" in p for p in problems), problems)
        self.assertFalse(any("chosen 非法" in p for p in problems),
                         f"合同读不到却去说人的选择非法：{problems}")

    def flow_path(self) -> Path:
        return self.feature_root / "AR" / "story-src" / "story-flow.json"

    def edit_flow(self, mutate) -> None:
        data = json.loads(self.flow_path().read_text(encoding="utf-8"))
        mutate(data)
        self.flow_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")



    def test_every_gate_record_is_a_full_human_sign(self) -> None:
        """人签缺问法编号、原话或写成模型签的，门禁点名——关卡记录只由 decide 在问过之后写。"""
        for field, value in (("by", "ai"), ("ask_id", ""), ("reply", "")):
            with self.subTest(field=field):
                def mutate(data, field=field, value=value):
                    data["rounds"][0]["gates"][0][field] = value
                self.setUp()
                self.edit_flow(mutate)
                self.assertTrue(any("不是一笔完整的人签" in p for p in self.problems()))

    def test_a_choice_outside_the_options_is_still_caught(self) -> None:
        """改了 chosen 而没改 options——这一条决定后续流程，手改也要抓。"""
        def mutate(data):
            data["rounds"][0]["gates"][0]["chosen"] = "by_screen"
        self.edit_flow(mutate)
        problems = self.problems()
        self.assertTrue(any("不在 options 里" in p for p in problems), problems)



    def test_an_answer_record_is_evidence_only(self) -> None:
        """设计问答原话记录：必要的问法、题号、问题、原话、时刻与出处缺一不可，带目标/版本字段要报。"""
        answer = {"ask_id": "b1", "item_id": "Q1", "question": "要不要重试？",
                  "options": ["允许", "保持待定"], "reply": "允许", "at": "2026-09-12T00:00:00",
                  "source_ref": "RR/prd.md#3"}

        def mutate(data):
            data["rounds"][0]["answers"] = [dict(answer)]
        self.edit_flow(mutate)
        self.assertEqual([], self.problems())

        def drop_source(data):
            data["rounds"][0]["answers"][0].pop("source_ref")
        self.edit_flow(drop_source)
        self.assertTrue(any("source_ref" in p for p in self.problems()))

        def add_target(data):
            data["rounds"][0]["answers"][0]["target_ref"] = "view:logical/node:x"
        self.edit_flow(add_target)
        self.assertTrue(any("target_ref" in p for p in self.problems()))

    def test_s03_followup_round_with_empty_gates_reuses_accepted_confirmation(self) -> None:
        """S03 AC01：首轮已 accepted，次轮补证后 gates 为空（[accepted], []）时与 Python state.material_confirmed 一致放行；
        若次轮重新盘出缺口并记 rejected 则阻断。"""
        def add_empty_round(data):
            data["rounds"].append({
                "round": 2, "materials": {"digest": "d2"},
                "positioning": {"scope_text": "本 AR 承载提交与回执", "sr_related_ars": []},
                "gates": [],
            })
        self.edit_flow(add_empty_round)
        self.assertEqual([], self.problems())

        def reopen_rejected(data):
            data["rounds"][1]["gates"].append({
                "gate": "material_scope", "chosen": "supplied",
                "options": [{"key": "supplied"}], "outcome": "rejected",
                "at": "2026-09-13T00:00:00", "by": "human", "ask_id": "a2", "reply": "补一份图",
            })
        self.edit_flow(reopen_rejected)
        problems = self.problems()
        self.assertTrue(any("本轮材料还没确认" in p for p in problems), problems)

    def test_s03_broken_materials_status_is_reported_not_assumed_confirmed(self) -> None:
        """S03：显式传入带错误的材料事实响应时，如实报故障，不假定已确认。"""
        script = (
            "import {pathToFileURL} from 'node:url';"
            "const m=await import(pathToFileURL(process.argv[1]).href);"
            "console.log(JSON.stringify(m.flowProblems(process.argv[2], {data: null, error: 'python status 失败'})));")
        proc = subprocess.run(
            [self.node, "--input-type=module", "-e", script, "--",
             str(self.skill / "scripts" / "core" / "gates.mjs"), str(self.feature_root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        problems = json.loads(proc.stdout)
        self.assertTrue(any("python status 失败" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
