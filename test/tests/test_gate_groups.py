"""spec / plan 的扩展门禁一轮报全：判据按数据前置分组，能判的组一次全判，缺前置的组说明缺什么。

上一轮实跑里，作者修完一类才看得见下一类——缺章就 return、判断不成立就 return、契约读失败整体 return，
同一个 check id 洋葱式 FAIL 八轮。这里锁的是：互不依赖的问题同轮同现；
真有依赖的（契约读不出时不核义务）以 skipped 写明前置，而不是让别的组陪着沉默。
"""
from __future__ import annotations

import json
import unittest

import test_knowledge_protocol as kp


class SpecProblemsShowUpTogether(kp.ProtocolCase):
    """spec：设计里的知识判断、验收承接、宿主扩展章三组各按自己的前置判；阶段阻断权归 Maison（不写 severityOverride）。"""

    def acceptance_with(self, *extra: str) -> None:
        """夹具判了 NEU-01/02/03 三条适用：桥三条都有，`extra` 再多桥几条（写中性域的规约编号）。"""
        rules = ["NEU-01", "NEU-02", "NEU-03", *extra]
        rows = "".join(f"  - id: AC-{i + 1}\n    knowledge_refs: [{kp.REF}#{r}]\n"
                       "    description: 桥\n" for i, r in enumerate(rules))
        (self.feature_root / "acceptance.yaml").write_text("criteria:\n" + rows, encoding="utf-8")

    def spec_md(self, body: str = "# 规格\n\n## 验收标准\n\n- AC-1 出口带标识\n") -> None:
        (self.feature_root / "spec").mkdir(parents=True, exist_ok=True)
        (self.feature_root / "spec" / "spec.md").write_text(body, encoding="utf-8")

    def test_three_independent_problems_are_named_in_one_run(self) -> None:
        """条目不在册（判断组）、桥指向不适用的条目（承接组）、缺宿主扩展章（宿主扩展章组）——一次全出，且不覆盖原生 severityOverride。"""
        self.judged()
        self.facts[0]["value"]["items"].append(self.item("NEU-99", "not_applicable", "占位"))
        self.write_contracts()
        self.acceptance_with("NEU-04")
        self.spec_md()
        result = self.hook_result("spec")
        self.assertFalse(result.get("ok"), result)
        self.assertNotIn("severityOverride", result, "S32：阶段阻断级别归 Maison，扩展不覆盖 severityOverride")
        message = result["message"]
        self.assertIn("条目 NEU-99 不在", message)
        self.assertIn(f"{kp.REF}#NEU-04 不是本施工单位承接的适用规约条目", message, "承接问题没有与判断问题同轮出现")
        self.assertIn("宿主扩展治理项", message, "宿主扩展章问题没有同轮出现")
        self.assertIn("【", message, "报错没有按组分节")
        self.assertIn("条目 NEU-99 不在", self.fragments(result), "知识缺口未送入 promptFragments 供原生 verifier 消费")

    def test_a_design_gap_does_not_hide_the_bridge(self) -> None:
        """相关域漏判一条是设计缺口，交设计负责方；它不挡住验收承接那一组。"""
        self.judged()
        self.facts[0]["value"]["items"] = [i for i in self.facts[0]["value"]["items"] if i["unit"] != "NEU-04"]
        self.write_contracts()
        (self.feature_root / "acceptance.yaml").write_text("criteria:\n  - id: AC-1\n    description: x\n", encoding="utf-8")
        message = self.hook("spec")
        self.assertIn("相关域没有逐条判断 NEU-04", message)
        self.assertIn("判定适用的 NEU-02（devops/knowledge/constraints/neutral-domain.md）由本施工单位承接，没有验收条目承接", message,
                      "设计缺口屏蔽了承接组")

    def test_a_clean_spec_passes(self) -> None:
        """合法的普通 Feature 没走 /story、没有 Story：spec 门禁照常通过，不要求 Story。"""
        self.judged()
        self.write_contracts()
        self.acceptance_with()
        self.assertFalse((self.feature_root / "AR").exists(), "这个 Feature 本来就没有 Story")
        result = self.hook_result("spec")
        self.assertTrue(result.get("ok"), result)
        self.assertNotIn("story", json.dumps(result, ensure_ascii=False).lower(), "普通 Feature 被要求了 Story")
        self.assertIn("宿主扩展治理项（这一次没有生成 spec.md；承接在验收条目里）", self.fragments(result))


class PlanProblemsShowUpTogether(kp.ProtocolCase):
    """plan：契约与挂位、设计判断、每条 must、判断与义务一致、模式角色、验收知识归属各组一次判完。"""

    def test_placement_obligation_and_consistency_are_named_together(self) -> None:
        self.judged()
        self.write_contracts("data_models:\n  - name: 出口记录\n    must:\n" + kp.landing("NEU-01", "x", "review", indent=6)
                             + kp.contracts().replace(f"{kp.REF}#NEU-03", f"{kp.REF}#NEU-04"))
        result = self.hook_result("plan")
        self.assertFalse(result.get("ok"), result)
        self.assertNotIn("severityOverride", result, "S32：阶段阻断级别归 Maison，扩展不覆盖 severityOverride")
        message = result["message"]
        self.assertIn("data_models.出口记录 顶层挂了 must", message)
        self.assertIn(f"must 出自 {kp.REF}#NEU-04，它不是本施工单位承接的适用规约条目", message, "义务问题没有与挂位同轮出现")
        self.assertIn("判定适用的 NEU-03（", message, "条目没人扛没有同轮出现")
        self.assertIn("判定适用的 NEU-03（", self.fragments(result), "知识缺口未送入 promptFragments 供原生 verifier 消费")

    def test_an_unreadable_contract_says_what_waits(self) -> None:
        """契约读不出：义务与一致两组写明前置；原生输入问题与不依赖契约的组仍同轮回报且不覆盖 severityOverride。"""
        (self.feature_root / "contracts.yaml").write_text("interfaces: [\n", encoding="utf-8")
        (self.feature_root / "acceptance.yaml").write_text("criteria:\n  - id: AC-1\n    description: x\n", encoding="utf-8")
        result = self.hook_result("plan")
        self.assertFalse(result.get("ok"), result)
        self.assertNotIn("severityOverride", result)
        message = result["message"]
        self.assertIn("解析失败", message)
        self.assertIn("解析失败", message.split("未能执行")[-1], "义务与一致组该以 skipped 写明前置")

    def test_a_clean_plan_passes(self) -> None:
        self.judged()
        self.write_contracts(kp.contracts())
        result = self.hook_result("plan")
        self.assertTrue(result.get("ok"), result)

    def test_generic_use_case_acceptance_refs_are_left_to_maison(self) -> None:
        """S32：通用 use-cases.yaml -> acceptance.yaml 编号存在性归 Maison 原生 check-plan，扩展 plan 钩子不再重复拦截。"""
        self.judged()
        self.write_contracts(kp.contracts())
        (self.feature_root / "acceptance.yaml").write_text(
            "criteria:\n  - id: AC-1\n    knowledge_refs: [" + f"{kp.REF}#NEU-01, {kp.REF}#NEU-02, {kp.REF}#NEU-03" + "]\n    description: 桥\n",
            encoding="utf-8")
        (self.feature_root / "use-cases.yaml").write_text(
            "use_cases:\n  - id: 开户\n    branches:\n      - id: 失败\n        linked_acceptance: [AC-K9]\n", encoding="utf-8")
        result = self.hook_result("plan")
        self.assertTrue(result.get("ok"), result)
        self.assertNotIn("use-cases.yaml 引了验收", json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
