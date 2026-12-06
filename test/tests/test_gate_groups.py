"""spec / plan 的扩展门禁一轮报全：判据按数据前置分组，能判的组一次全判，缺前置的组说明缺什么。

上一轮实跑里，作者修完一类才看得见下一类——缺章就 return、判断不成立就 return、契约读失败整体 return，
同一个 check id 洋葱式 FAIL 八轮。这里锁的是：互不依赖的问题同轮同现；
真有依赖的（契约读不出时不核义务）以 skipped 写明前置，而不是让别的组陪着沉默。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

import test_knowledge_protocol as kp
import test_knowledge_task as kt
import test_cu_knowledge_chain as cu_chain


class _GateCase(kp.ProtocolCase):
    """支持冻结原生 execution-scope.json 与跑真实原生 check-<phase> 的 gate 分组基类。"""

    def freeze_flat(self, *, phases: tuple[str, ...] = ("spec", "plan"),
                    requested_results: tuple[str, ...] = ("spec.md", "plan.md")) -> None:
        req = self.root / "doc" / "requirements" / "NK90001.md"
        req.parent.mkdir(parents=True, exist_ok=True)
        req_text = "# NK90001\n新增中性出口。\n"
        req.write_bytes(req_text.encode("utf-8"))
        mod_url = (self.ext / "devops" / "base" / "hooks" / "shared" / "framework-access.mjs").resolve().as_uri()
        js = (
            "const [modUrl, root, phasesJson, resultsJson, reqText] = process.argv.slice(1);"
            "const fa = await import(modUrl);"
            "const n = fa.loadNative(root);"
            "n.module('scripts/utils/feature-track.ts').prepareFeatureScopeCandidate({"
            "  projectRoot: n.root, frameworkRoot: n.frameworkRoot, feature: 'NK90001',"
            "  completionTarget: 'feature', requestedPhases: JSON.parse(phasesJson),"
            "  requestedResults: JSON.parse(resultsJson),"
            "  requirement: reqText, requirementSourceFiles: ['doc/requirements/NK90001.md'], overwrite: true"
            "});"
            "const fr = n.module('scripts/utils/feature-execution-scope.ts').ensureFeatureExecutionScopeFrozen("
            "  { projectRoot: n.root, frameworkRoot: n.frameworkRoot, feature: 'NK90001' });"
            "if (!['frozen', 'reused'].includes(fr.status)) { console.error(JSON.stringify(fr)); process.exit(1); }"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", js, mod_url, str(self.root),
             json.dumps(list(phases)), json.dumps(list(requested_results)), req_text],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def native_check_phase(self, root: Path, feature: str, phase: str) -> dict:
        """在真实原生 harness 入口跑 check-<phase>，返回原生检查结果。"""
        mod_url = (root / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "framework-access.mjs").resolve().as_uri()
        js = (
            "const [modUrl, root, feature, phase] = process.argv.slice(1);"
            "const path = await import('node:path');"
            "const { loadNative } = await import(modUrl);"
            "const n = loadNative(root);"
            "const cfg = n.module('config.ts');"
            "const fw = cfg.loadFrameworkConfig(root);"
            "const wf = n.module('workflow-loader.ts').resolveWorkflowSpec(root, { config: fw, frameworkRoot: n.frameworkRoot });"
            "const profile = n.module('profile-loader.ts').loadResolvedProfile(root, fw, n.frameworkRoot);"
            "const loader = new (n.module('scripts/utils/spec-loader.ts').SpecLoader)(root, undefined, undefined, n.frameworkRoot);"
            "const phaseRule = n.module('profile-loader.ts').loadPhaseRuleWithOverlays(phase, loader.loadPhaseRule(phase), profile);"
            "const capInput = n.module('scripts/utils/capability-resolution-entry-input.ts')"
            "  .resolveFeaturePhaseCapabilityInput({ frameworkRoot: n.frameworkRoot, projectRoot: root, feature, phase, featuresDir: cfg.relFeaturesDir(root, n.frameworkRoot) }, wf);"
            "const res = n.module('scripts/utils/capability-resolution.ts').resolveCapabilityInputs({"
            "  frameworkRoot: n.frameworkRoot, projectRoot: root, feature, phase,"
            "  track: n.module('scripts/utils/runtime-policy.ts').resolveFeatureTrack(n.module('scripts/utils/feature-track.ts').loadFeatureTrackDecl(root, feature)),"
            "  ...capInput });"
            "const checks = await n.module(`scripts/check-${phase}.ts`).default.check({"
            "  resolvedInputs: res.inputs, factsContext: capInput.factsContext, phase, feature, projectRoot: root,"
            "  phaseRule, featureSpec: loader.loadFeatureSpec(feature, res.inputs), frameworkRoot: n.frameworkRoot,"
            "  frameworkRel: path.relative(root, n.frameworkRoot).replace(/\\\\/g, '/'),"
            "  harnessRoot: path.join(n.frameworkRoot, 'harness'), layoutKind: cfg.resolvePaths(root).layoutKind, resolvedProfile: profile"
            "});"
            "process.stdout.write(JSON.stringify(checks));"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", js, mod_url, str(root), feature, phase],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return {"checks": json.loads(proc.stdout)}


class SpecProblemsShowUpTogether(_GateCase):
    """spec：设计里的知识判断、验收承接、宿主扩展章三组各按自己的前置判；阶段阻断权归 Maison（不写 severityOverride）。"""

    def _cu_project(self, *, requested_results: tuple[str, ...] | None = ("返回首页余额刷新", "spec.md"),
                    materialize: bool = True, inject_design_gap: bool = False) -> Path:
        tmp = tempfile.mkdtemp(prefix="story-gate-spec-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = kt.make_project(root=Path(tmp) / "p")
        cu_chain.design(root, True, pattern="selected")
        if inject_design_gap:
            bp_path = root / "doc/features" / kt.BLUEPRINT / "blueprint/component-blueprint.yaml"
            bp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
            fact = next(f for f in bp["discovery"]["facts"] if "observability.md" in str(f.get("provenance", {}).get("source_ref")))
            fact["value"]["items"].append({"unit": "OBS-99", "outcome": "not_applicable", "rationale": "不存在的条目", "target_refs": []})
            bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
            cu_yaml = root / "doc/features" / kt.BLUEPRINT / "balance-refresh/change-unit.yaml"
            old_cu = yaml.safe_load(cu_yaml.read_text(encoding="utf-8"))["component_blueprint_ref"]
            fp_cmd = subprocess.run(
                ["node", "--input-type=module", "-e", kt._REFRESH_BP_FP, str(root), str(bp_path)],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(0, fp_cmd.returncode, fp_cmd.stdout + fp_cmd.stderr)
            new_fp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))["source_fingerprint"]
            new_sha = f"sha256:{hashlib.sha256(bp_path.read_bytes()).hexdigest()}"
            cu_yaml.write_text(
                cu_yaml.read_text(encoding="utf-8").replace(old_cu["source_fingerprint"], new_fp).replace(old_cu["artifact_sha256"], new_sha),
                encoding="utf-8",
            )
        if materialize:
            kt.prepare(root, "materialize")
        if requested_results is not None:
            kt.prepare(root, "freeze", requested_results=requested_results)
        return root

    def _run_spec_hook(self, root: Path, feature: str = kt.CU) -> dict:
        js = (
            "const [url, root, feature] = process.argv.slice(1);"
            "const fn = (await import(url)).default;"
            "process.stdout.write(JSON.stringify(await fn({ phase: 'spec', feature, projectRoot: root })));"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", js,
             (root / "doc/extensions/devops/base/hooks/spec/post_check.mjs").resolve().as_uri(),
             str(root), feature],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def test_three_independent_problems_are_named_in_one_run(self) -> None:
        """双篇冻结：条目不在册（判断组）、桥指向不适用的条目（承接组）、缺宿主扩展章（宿主扩展章组）——一次全出，且不覆盖原生 severityOverride。"""
        root = self._cu_project(requested_results=("返回首页余额刷新", "spec.md", "plan.md"), inject_design_gap=True)
        unit = root / "doc/features" / kt.BLUEPRINT / "balance-refresh"
        acc = yaml.safe_load((unit / "acceptance.yaml").read_text(encoding="utf-8"))
        acc["criteria"].append({"id": "AC-901", "description": "错桥", "knowledge_refs": [cu_chain.ELSEWHERE_QUIET]})
        (unit / "acceptance.yaml").write_text(yaml.safe_dump(acc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        (unit / "spec").mkdir(parents=True, exist_ok=True)
        (unit / "spec" / "spec.md").write_text("# 规格\n\n## 1. 概述\n\n无宿主章。\n", encoding="utf-8")

        result = self._run_spec_hook(root)
        self.assertFalse(result.get("ok"), result)
        self.assertNotIn("severityOverride", result, "S32：阶段阻断级别归 Maison，扩展不覆盖 severityOverride")
        message = result["message"]
        self.assertIn("【设计里的知识判断】", message)
        self.assertIn("【验收承接适用规约】", message)
        self.assertIn("【宿主扩展章】", message)
        self.assertIn("OBS-99 不在", message)
        self.assertIn("不是本施工单位承接的适用规约条目", message, "承接问题没有与判断问题同轮出现")
        self.assertIn("宿主扩展治理项", message, "宿主扩展章问题没有同轮出现")
        self.assertIn("OBS-99 不在", self.fragments(result), "知识缺口未送入 promptFragments 供原生 verifier 消费")

    def test_a_design_gap_does_not_hide_the_bridge(self) -> None:
        """相关域漏判一条是设计缺口，交设计负责方；它不挡住验收承接那一组；未冻结时输出事实未取得报前置。"""
        self.judged()
        self.facts[0]["value"]["items"] = [i for i in self.facts[0]["value"]["items"] if i["unit"] != "NEU-04"]
        self.write_contracts()
        (self.feature_root / "acceptance.yaml").write_text("criteria:\n  - id: AC-1\n    description: x\n", encoding="utf-8")
        res = self.hook_result("spec")
        message = res["message"]
        self.assertIn("相关域没有逐条判断 NEU-04", message)
        self.assertIn("判定适用的 NEU-02（devops/knowledge/constraints/neutral-domain.md）由本施工单位承接，没有验收条目承接", message,
                      "设计缺口屏蔽了承接组")
        self.assertIn("输出事实未取得", message.split("未能执行")[-1])
        self.assertIn("宿主扩展治理项", message.split("未能执行")[-1])

    def test_a_clean_spec_passes_and_covers_output_fact_branches(self) -> None:
        """输出事实分支覆盖：未取得（未冻结）→ 报前置；typed-only 有旧缺章 spec.md → 跳过不纳入；单篇要求 spec.md 缺件 → 报原生缺件，补齐后通过。"""
        # 1) 未冻结：输出事实未取得，fragments 如实列出前置与未执行项
        r_unfrozen = self._cu_project(requested_results=None)
        unfrozen = self._run_spec_hook(r_unfrozen)
        self.assertTrue(unfrozen.get("ok"), unfrozen)
        self.assertIn("输出事实未取得", self.fragments(unfrozen))
        self.assertIn("执行范围未冻结", self.fragments(unfrozen))

        # 2) typed-only 冻结且盘上有缺章的旧 spec/spec.md：跳过宿主章检查、不纳入旧正文
        r_typed = self._cu_project(requested_results=("返回首页余额刷新",))
        spec_old = r_typed / "doc/features" / kt.BLUEPRINT / "balance-refresh/spec/spec.md"
        spec_old.parent.mkdir(parents=True, exist_ok=True)
        spec_old.write_text("# 旧草稿\n\n无宿主章\n", encoding="utf-8")
        typed_only = self._run_spec_hook(r_typed)
        self.assertTrue(typed_only.get("ok"), typed_only)
        self.assertIn("原生 required_outputs 未要求生成 spec.md", self.fragments(typed_only))

        # 3) 单篇要求 spec.md 但文件缺失 → 扩展门禁报原生缺件 + 宿主章未执行，真实原生 check-spec 亦拒绝缺失
        r_single = self._cu_project(requested_results=("返回首页余额刷新", "spec.md"))
        missing = self._run_spec_hook(r_single)
        self.assertFalse(missing.get("ok"), missing)
        self.assertIn("【宿主扩展章】", missing["message"])
        self.assertIn("spec/spec.md，但文件缺失", missing["message"])
        self.assertIn("宿主扩展治理项（doc/features/wallet-balance-refresh/balance-refresh/spec/spec.md 缺失，宿主扩展章未执行）", missing["message"])
        native_fail = [c for c in self.native_check_phase(r_single, kt.CU, "spec")["checks"] if c.get("status") == "FAIL"]
        self.assertTrue(native_fail, "单篇要求 spec.md 缺失时原生 check-spec 应拒绝")

        # 补齐合法 spec.md 后扩展 gate 放行
        spec_file = r_single / "doc/features" / kt.BLUEPRINT / "balance-refresh/spec/spec.md"
        spec_file.parent.mkdir(parents=True, exist_ok=True)
        spec_file.write_text(
            "# 规格\n\n## 宿主扩展治理项\n\n### 规约\n\n" + cu_chain.RULES + "\n### 设计模式\n\n节点表由 HomeRepository 承担。\n",
            encoding="utf-8",
        )
        passed = self._run_spec_hook(r_single)
        self.assertTrue(passed.get("ok"), passed)


class PlanProblemsShowUpTogether(_GateCase):
    """plan：契约与挂位、设计判断、每条 must、判断与义务一致、模式角色、验收知识归属与宿主扩展章各组一次判完。"""

    def plan_md(self, body: str) -> None:
        (self.feature_root / "plan").mkdir(parents=True, exist_ok=True)
        (self.feature_root / "plan" / "plan.md").write_text(body, encoding="utf-8")

    def _fresh_plan_workspace(self) -> None:
        self.setUp()
        self.judged()
        self.write_contracts(kp.contracts())
        (self.feature_root / "acceptance.yaml").write_text(
            "criteria:\n  - id: AC-1\n    knowledge_refs: [" + f"{kp.REF}#NEU-01, {kp.REF}#NEU-02, {kp.REF}#NEU-03" + "]\n    description: 桥\n",
            encoding="utf-8")

    def test_placement_obligation_and_consistency_are_named_together(self) -> None:
        self.judged()
        self.write_contracts("data_models:\n  - name: 出口记录\n    must:\n" + kp.landing("NEU-01", "x", "review", indent=6)
                             + kp.contracts().replace(f"{kp.REF}#NEU-03", f"{kp.REF}#NEU-04"))
        result = self.hook_result("plan")
        self.assertFalse(result.get("ok"), result)
        self.assertNotIn("severityOverride", result, "S32：阶段阻断级别归 Maison，扩展不覆盖 severityOverride")
        message = result["message"]
        self.assertIn("【契约可读与 must 挂位】", message)
        self.assertIn("【每条 must 自身】", message)
        self.assertIn("【判断与义务一致】", message)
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

    def test_a_clean_plan_passes_and_covers_output_fact_branches(self) -> None:
        """覆盖 Plan 输出事实四态（未取得、typed-only 有旧正文、要求 plan.md 缺件与原生拒绝、要求 plan.md 补齐后通过）。"""
        # 1) 未冻结：输出事实未取得，门禁不把本地 plan/plan.md 当必查，报告前置与未执行
        self._fresh_plan_workspace()
        unfrozen = self.hook_result("plan")
        self.assertTrue(unfrozen.get("ok"), unfrozen)
        self.assertIn("输出事实未取得", self.fragments(unfrozen))

        # 2) typed-only 冻结且盘上有缺章旧 plan/plan.md：跳过宿主章与逐点表、不纳入旧文件
        self.plan_md("# 旧计划\n\n无宿主章\n")
        self.freeze_flat(phases=("plan",), requested_results=("仅交付契约",))
        typed_only = self.hook_result("plan")
        self.assertTrue(typed_only.get("ok"), typed_only)
        self.assertIn("原生 required_outputs 未要求生成 plan.md", self.fragments(typed_only))

        # 3) 独立新工作区双篇冻结要求 plan.md 但文件缺失 → 报原生缺件 + 宿主章与统计未执行；真实原生 check-plan 拒绝缺失
        self._fresh_plan_workspace()
        self.freeze_flat(phases=("spec", "plan"), requested_results=("spec.md", "plan.md"))
        missing = self.hook_result("plan")
        self.assertFalse(missing.get("ok"), missing)
        self.assertIn("【宿主扩展章】", missing["message"])
        self.assertIn("plan/plan.md，但文件缺失", missing["message"])
        self.assertIn("宿主扩展（可选）（doc/features/NK90001/plan/plan.md 缺失，宿主扩展章未执行）", missing["message"])
        native_fail = [c for c in self.native_check_phase(self.root, "NK90001", "plan")["checks"] if c.get("status") == "FAIL"]
        self.assertTrue(native_fail, "要求 plan.md 缺失时原生 check-plan 应拒绝")

        # 4) 写入缺章 plan.md 阻断宿主扩展章，补齐合法宿主扩展章后通过
        self.plan_md("# 计划\n\n## 实现\n\n- 完成。\n")
        no_host = self.hook_result("plan")
        self.assertFalse(no_host.get("ok"), no_host)
        self.assertIn("【宿主扩展章】", no_host["message"])
        self.plan_md("# 计划\n\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n| 编号 | 落点 |\n|---|---|\n| NEU-01 | 中性出口接口.emitWithTrace |\n")
        passed = self.hook_result("plan")
        self.assertTrue(passed.get("ok"), passed)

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
