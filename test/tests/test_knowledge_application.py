"""设计里的知识应用：形态按 knowledge-application.schema.json（原生 lite-json-schema 校验），知识输入身份、来源、
相关域逐条、稳定地址、实体上的义务与模式角色按实际对象核（hooks/shared/knowledge-application.mjs）。

用例在一份已交给设计、蓝图已准入的工程上改蓝图对象，看核对结论；夹具的准入本身已经过原生完整校验。
夹具的判断：样例规约域里 SMP-01 适用（落在设计对象上，那里写着出自它的 must）、SMP-02 不适用（同一域两种结果），
样例模式没有候选信号、不判。
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from ext_workspace import DEV_EXT, REPO_ROOT
import design_kit
from designed_fixture import designed_copy

FIXTURE = REPO_ROOT / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good"
MODULE = (DEV_EXT / "base" / "hooks" / "shared" / "knowledge-application.mjs").resolve().as_uri()
ACCESS = (DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs").resolve().as_uri()
#: 读准入蓝图，按 argv 里的 JS 片段数组逐例克隆蓝图并核对问题列表
SCRIPT = """
const [module, access, root, blueprintId, mutatesJson] = process.argv.slice(1);
const { blueprintKnowledge } = await import(module);
const { readBlueprint } = await import(access);
const base = readBlueprint(root, blueprintId, 'draft').blueprint;
const mutates = JSON.parse(mutatesJson);
const out = mutates.map(mutate => {
  const bp = structuredClone(base);
  const rules = bp.discovery.facts.find(f => String(f.provenance?.source_ref).endsWith('constraints/sample-domain.md'));
  const node = bp.design_views.flatMap(v => v.nodes ?? []).find(n => n.node_id === 'wallet-balance');
  const other = bp.design_views.flatMap(v => v.nodes ?? []).find(n => n.node_id === 'wallet-main-module');
  new Function('bp', 'rules', 'node', 'other', mutate)(bp, rules, node, other);
  return blueprintKnowledge(root, bp).problems;
});
process.stdout.write(JSON.stringify(out));
"""
RULES = "doc/extensions/devops/knowledge/constraints/sample-domain.md"
PATTERN = "doc/extensions/devops/knowledge/design-patterns/sample-pattern.md"
NODE = "view:logical/node:wallet-balance"
OTHER = "view:development/node:wallet-main-module"


class KnowledgeApplicationsAreCheckedAgainstTheRealObjects(unittest.TestCase):

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        designed_copy(FIXTURE, "REQ-DEMO", self.root)

    def problems_batch(self, mutates: list[str]) -> list[list[str]]:
        proc = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, MODULE, ACCESS, str(self.root),
                               design_kit.blueprint_of(self.root, "REQ-DEMO"), json.dumps(mutates)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def problems(self, mutate: str = "") -> list[str]:
        return self.problems_batch([mutate])[0]

    def test_domain_scope_pending_target_and_active_source_rules(self) -> None:
        results = self.problems_batch([
            "rules.value = {knowledge_kind: 'constraints', outcome: 'not_applicable',"
            " rationale: '本需求没有新增入口，也没有上报动作'}; node.must = [];"
            " other.acceptance.criteria = other.acceptance.criteria.filter(c => !c.knowledge_refs);",
            f"rules.value.items[1] = {{unit: 'SMP-02', outcome: 'pending', rationale: '上报要不要做等运营定',"
            f" target_refs: ['{NODE}']}};",
            "bp.decisions_and_gaps.decisions.push({decision_id: 'report-or-not', kind: 'open_question', status: 'open_decision',"
            " owner: '需求负责人', rationale: '上报要不要做等运营定', provenance: rules.provenance, verification_refs: []});"
            "rules.value.items[1] = {unit: 'SMP-02', outcome: 'pending', rationale: '上报要不要做等运营定',"
            " target_refs: ['decision:report-or-not']};",
            "rules.provenance = {...rules.provenance, source_ref: 'doc/extensions/devops/knowledge/constraints/retired.md'};",
        ])
        self.assertEqual([], results[0])
        self.assertTrue(any("待定" in p and "decision / gap" in p for p in results[1]), results[1])
        self.assertEqual([], results[2])
        self.assertTrue(any("不是这一轮激活的知识文件" in p for p in results[3]), results[3])

    def test_a_project_fact_cites_its_file_and_a_shared_acceptance_may_cover_several_entries(self) -> None:
        fact = ("bp.discovery.facts.push({fact_id: 'f-from-knowledge', subject: 'module:WalletMain', value: {observation: '钱包主模块'},"
                " provenance: {source_kind: 'knowledge', source_ref: 'doc/extensions/devops/knowledge/facts/sample-facts.md#UNIT',"
                " observed_at: '2026-10-02T00:00:00Z', evidence_strength: 'observed', extraction_method: 'read'}});")
        shared = (f"rules.value.items[1] = {{unit: 'SMP-02', outcome: 'applied', rationale: '上报失败降级为本地日志',"
                  f" target_refs: ['{OTHER}']}};"
                  f"other.must = [{{text: '上报失败只记本地日志', source_ref: '{RULES}#SMP-02', verify: 'review'}}];"
                  f"other.acceptance.criteria[1].knowledge_refs = ['{RULES}#SMP-01', '{RULES}#SMP-02'];")
        bad, ok_fact, ok_shared = self.problems_batch([fact.replace("UNIT", "没有这一面"), fact.replace("#UNIT", ""), shared])
        self.assertTrue(any("f-from-knowledge" in p and "没有这一面" in p for p in bad), bad)
        self.assertEqual([], ok_fact)
        self.assertEqual([], ok_shared)

    def test_a_selected_pattern_needs_declared_roles_on_real_objects(self) -> None:
        select = (f"bp.discovery.facts.push({{fact_id: 'k-pattern', subject: 'knowledge:sample-pattern',"
                  " value: {knowledge_kind: 'patterns', outcome: 'selected', rationale: '刷新有多个分支'},"
                  f" provenance: {{...rules.provenance, source_ref: '{PATTERN}'}}}});")
        no_roles = self.problems(select)
        self.assertTrue(any("k-pattern" in p and "节点表、上下文 没有实体承担" in p for p in no_roles), no_roles)
        one = self.problems(select + f"node.pattern_roles = [{{pattern_ref: '{PATTERN}', role: '节点表'}}];")
        self.assertTrue(any("必需角色 上下文 没有实体承担" in p for p in one), one)
        both = (f"node.pattern_roles = [{{pattern_ref: '{PATTERN}', role: '节点表'}}];"
                f"other.pattern_roles = [{{pattern_ref: '{PATTERN}', role: '上下文'}}];")
        self.assertEqual([], self.problems(select + both))
        on_view = self.problems(select + f"node.pattern_roles = [{{pattern_ref: '{PATTERN}', role: '节点表'}}];"
                                f"bp.design_views.find(v => v.view_id === 'logical').pattern_roles = [{{pattern_ref: '{PATTERN}', role: '上下文'}}];")
        self.assertTrue(any("view:logical" in p and "整个视图" in p for p in on_view), on_view)
        undeclared = self.problems(select + f"node.pattern_roles = [{{pattern_ref: '{PATTERN}', role: '编排器'}}];")
        self.assertTrue(any("编排器" in p and "声明的角色" in p for p in undeclared), undeclared)
        unselected = self.problems(f"node.pattern_roles = [{{pattern_ref: '{PATTERN}', role: '节点表'}}];")
        self.assertTrue(any("没有选中的适用性事实" in p for p in unselected), unselected)

    def test_an_applied_entry_has_its_must_on_each_bearer(self) -> None:
        """适用条目与承担它的对象双向对上：落点上要有出自它的 must，must 挂的对象要在落点里，落点是具体设计对象。"""
        dropped = self.problems("node.must = [];")
        self.assertTrue(any("SMP-01 适用、落在 " + NODE in p and "没有出自它的 must" in p for p in dropped), dropped)
        stray = self.problems(f"other.must = [{{text: '模块里也生成编号', source_ref: '{RULES}#SMP-01', verify: 'review'}}];")
        self.assertTrue(any(OTHER in p and "落点" in p and "没有 " + OTHER in p for p in stray), stray)
        both = (f"rules.value.items[0].target_refs = ['{NODE}', '{OTHER}'];"
                f"other.must = [{{text: '模块透传编号', source_ref: '{RULES}#SMP-01', verify: 'review'}}];")
        self.assertEqual([], self.problems(both))
        view = self.problems("rules.value.items[0].target_refs = ['view:logical'];"
                             f"bp.design_views.find(v => v.view_id === 'logical').must = [{{text: 'x', source_ref: '{RULES}#SMP-01', verify: 'review'}}];")
        self.assertTrue(any("view:logical" in p and "整个视图" in p for p in view), view)
        only_decision = self.problems("bp.decisions_and_gaps.decisions.push({decision_id: 'who-numbers', kind: 'open_question',"
                                      " status: 'open_decision', owner: '需求负责人', rationale: '编号由谁生成待定',"
                                      " provenance: rules.provenance, verification_refs: []});"
                                      "rules.value.items[0].target_refs = ['decision:who-numbers']; node.must = [];")
        self.assertTrue(any("SMP-01 适用，却没有承担它的设计对象" in p for p in only_decision), only_decision)

    def test_acceptance_refs_name_active_applied_entries_and_typed_errors_stay_native(self) -> None:
        """未知/未激活引用、非适用引用分别报对象与条目；原生 typed 内容/来源错误原样保留，不当成空集合成功。"""
        stray = "doc/extensions/devops/knowledge/constraints/retired.md#SMP-99"
        unknown = self.problems(f"other.acceptance.criteria[1].knowledge_refs = ['{stray}'];")
        self.assertTrue(any("view:development/node:wallet-main-module" in p and stray in p and "不是这一轮激活规约的条目" in p
                            for p in unknown), unknown)
        idle = self.problems(f"other.acceptance.criteria[1].knowledge_refs = ['{RULES}#SMP-02'];")
        self.assertTrue(any(f"{RULES}#SMP-02" in p and "不是适用的施工规约条目" in p for p in idle), idle)
        prose = self.problems("other.acceptance = '刷新失败时要能看见';")
        self.assertTrue(any("authority_content_not_machine_structure" in p and "view:development/node:wallet-main-module" in p
                            for p in prose), prose)
        unapproved = self.problems("other.provenance = {...other.provenance, evidence_strength: 'observed'};")
        self.assertTrue(any("authority_target_provenance_missing" in p and "view:development/node:wallet-main-module" in p
                            for p in unapproved), unapproved)

    def test_s06_q3_group_exclusion_units_schema_and_expansion(self) -> None:
        """S06 Q3 & 知识应用现行合同：同一域两种结果与零模式判断、逐条判断、一份知识一条事实、有效落点/must/共同验收、本轮上下文，
        以及组排除 units（省略或空 target_refs、固定 not_applicable）的合法展开与全部非法形态拒收。"""
        cases: list[tuple[str, str]] = [
            # 现行应用合同基线与各边界变体
            ("two_outcomes_no_pattern",
             "if (rules.value.items.map(i => i.outcome).join() !== 'applied,not_applicable')"
             " throw new Error('夹具变了');"
             "if (bp.discovery.facts.some(f => String(f.provenance?.source_ref).includes('design-patterns')))"
             " throw new Error('夹具不该判模式');"),
            ("missing_entry", "rules.value.items = rules.value.items.filter(i => i.unit === 'SMP-01');"),
            ("dup_entry", "rules.value.items.push({...rules.value.items[1]});"),
            ("alien_entry", "rules.value.items[1].unit = 'SMP-99';"),
            ("dup_fact", "bp.discovery.facts.push({...structuredClone(rules), fact_id: 'dup'});"),
            ("empty_target_refs", "rules.value.items[0].target_refs = [];"),
            ("nowhere_target_refs", "rules.value.items[0].target_refs = ['view:logical/node:nowhere'];"),
            ("must_applied_ok", f"node.must = [{{text: '入口生成受理单编号', source_ref: '{RULES}#SMP-01', verify: 'review'}}];"),
            ("must_not_applied", f"node.must = [{{text: '失败降级', source_ref: '{RULES}#SMP-02', verify: 'review'}}];"),
            ("must_unknown", f"node.must = [{{text: 'x', source_ref: '{RULES}#SMP-99', verify: 'review'}}];"),
            ("missing_knowledge_context", "delete bp.discovery.inputs.knowledge_context;"),
            ("dropped_common_acceptance", "other.acceptance.criteria = other.acceptance.criteria.filter(c => !c.knowledge_refs);"),
            # S06 Q3 组排除 units 合法与非法形态
            ("group_omit_refs",
             "rules.value.items = [rules.value.items[0],"
             "{units: ['SMP-02'], outcome: 'not_applicable', rationale: '本需求无上报动作'}];"),
            ("group_empty_refs",
             "rules.value.items = [rules.value.items[0],"
             "{units: ['SMP-02'], outcome: 'not_applicable', rationale: '本需求无上报动作', target_refs: []}];"),
            ("group_mixed",
             "rules.value.items = [rules.value.items[0],"
             "{unit: 'SMP-02', units: ['SMP-02'], outcome: 'not_applicable', rationale: '混写', target_refs: []}];"),
            ("group_non_empty_refs",
             "rules.value.items = [rules.value.items[0],"
             f"{{units: ['SMP-02'], outcome: 'not_applicable', rationale: '无上报', target_refs: ['{NODE}']}}];"),
            ("group_applied", "rules.value.items = [rules.value.items[0], {units: ['SMP-02'], outcome: 'applied', rationale: '错用'}];"),
            ("group_empty", "rules.value.items = [rules.value.items[0], {units: [], outcome: 'not_applicable', rationale: '空组'}];"),
            ("group_dup", "rules.value.items = [rules.value.items[0], {units: ['SMP-02', 'SMP-02'], outcome: 'not_applicable', rationale: '组内重复'}];"),
            ("group_overlap",
             "rules.value.items = [rules.value.items[0],"
             "{units: ['SMP-01', 'SMP-02'], outcome: 'not_applicable', rationale: '覆盖适用项'}];"),
            ("group_unknown",
             "rules.value.items = [rules.value.items[0],"
             "{units: ['SMP-02', 'SMP-99'], outcome: 'not_applicable', rationale: '含未知项'}];"),
        ]
        results = dict(zip([name for name, _ in cases], self.problems_batch([mut for _, mut in cases])))

        self.assertEqual([], results["two_outcomes_no_pattern"])
        self.assertTrue(any("没有逐条判断 SMP-02" in p for p in results["missing_entry"]), results["missing_entry"])
        self.assertTrue(any("SMP-02 写了两次" in p for p in results["dup_entry"]), results["dup_entry"])
        self.assertTrue(any("SMP-99 不在" in p for p in results["alien_entry"]), results["alien_entry"])
        self.assertTrue(any("dup" in p and "一份知识一条适用性事实" in p for p in results["dup_fact"]), results["dup_fact"])
        self.assertTrue(any("形态不合" in p for p in results["empty_target_refs"]), results["empty_target_refs"])
        self.assertTrue(any("view:logical/node:nowhere" in p for p in results["nowhere_target_refs"]), results["nowhere_target_refs"])
        self.assertEqual([], results["must_applied_ok"])
        self.assertTrue(any("SMP-02" in p and "not_applicable" in p for p in results["must_not_applied"]), results["must_not_applied"])
        self.assertTrue(any("SMP-99" in p for p in results["must_unknown"]), results["must_unknown"])
        self.assertTrue(any("knowledge_context" in p for p in results["missing_knowledge_context"]), results["missing_knowledge_context"])

        dropped = results["dropped_common_acceptance"]
        self.assertEqual(1, len(dropped), dropped)
        for needle in ("适用条目 SMP-01", f"落在 {NODE}", "蓝图里没有共同验收承接它",
                       f"knowledge_refs 列 {RULES}#SMP-01", "由设计作者处理"):
            self.assertIn(needle, dropped[0])

        self.assertEqual([], results["group_omit_refs"])
        self.assertEqual([], results["group_empty_refs"])
        for bad_name in ("group_mixed", "group_non_empty_refs", "group_applied", "group_empty", "group_dup"):
            with self.subTest(bad=bad_name):
                self.assertTrue(any("形态不合" in p for p in results[bad_name]), (bad_name, results[bad_name]))
        self.assertTrue(any("SMP-01 写了两次" in p for p in results["group_overlap"]), results["group_overlap"])
        self.assertTrue(any("SMP-99 不在" in p for p in results["group_unknown"]), results["group_unknown"])

        # 同轮知识原文变化必须使 knowledge_context 失效
        rules = self.root / RULES
        rules.write_bytes(rules.read_bytes() + "\n补一条附注。\n".encode("utf-8"))
        changed = self.problems()
        self.assertTrue(any("原文变了" in p and RULES in p for p in changed), changed)

    def test_cu_unit_duties_without_projection_distinguish_zero_duties_and_unresolved_facts(self) -> None:
        """无独立评审投影时，unitDuties / featureKnowledge 仍按真源区分确无义务与未解析阻塞依据。"""
        proj = self.root / "doc/features" / design_kit.blueprint_of(self.root, "REQ-DEMO") / "blueprint/component-blueprint.review.md"
        proj.unlink(missing_ok=True)
        bp_path = self.root / "doc/features" / design_kit.blueprint_of(self.root, "REQ-DEMO") / "blueprint/component-blueprint.yaml"
        # 1) 删除 SMP-01 的适用判断改为整域 not_applicable，确认 unitDuties 确无义务且无 problems
        import yaml  # noqa: PLC0415
        bp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        for f in bp["discovery"]["facts"]:
            if str(f.get("provenance", {}).get("source_ref", "")).endswith("constraints/sample-domain.md"):
                f["value"] = {"knowledge_kind": "constraints", "outcome": "not_applicable", "rationale": "本需求不涉及"}
        for v in bp["design_views"]:
            for n in v.get("nodes") or []:
                n.pop("must", None)
                if "acceptance" in n and "criteria" in n["acceptance"]:
                    n["acceptance"]["criteria"] = [c for c in n["acceptance"]["criteria"] if not c.get("knowledge_refs")]
        bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        zero = self.problems_batch([""])[0]
        self.assertEqual([], zero)

        # 2) 删除 knowledge_context → 产生未解析阻塞问题，不被当成确无义务放行
        unresolved = self.problems("delete bp.discovery.inputs.knowledge_context;")
        self.assertTrue(any("knowledge_context" in p for p in unresolved), unresolved)


class S09FailureMode20ActivationAndFallbackRetirement(unittest.TestCase):
    """S09：2.0 业务知识清单激活派生恢复 M01/M17 真实检出，且 knowledge.mjs 已完整退场 1.1 回退分支。"""

    def test_m01_and_m17_derive_non_empty_20_names_and_catch_injected_violations(self) -> None:
        import importlib.util  # noqa: PLC0415
        import sys  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        from ext_workspace import REPO_ROOT  # noqa: PLC0415

        cfm_path = REPO_ROOT / "test" / "scripts" / "check_failure_modes.py"
        spec = importlib.util.spec_from_file_location("check_failure_modes_s09", cfm_path)
        cfm = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cfm
        spec.loader.exec_module(cfm)

        # 1) 对真实开发源 extensions/，零 provides.knowledge 残留，且从 demo 2.0 业务清单真实派生非空条目/前缀/文件/完整路径集
        stale_hits = [
            str(p.relative_to(REPO_ROOT))
            for p in (REPO_ROOT / "extensions").rglob("*")
            if p.is_file() and "provides.knowledge" in p.read_text(encoding="utf-8", errors="ignore")
        ]
        self.assertEqual([], stale_hits, f"extensions/ 仍残留旧 1.1 provides.knowledge 引用：{stale_hits}")
        names = cfm.activation_names(REPO_ROOT / "extensions")
        self.assertTrue(names["derived"], names)
        self.assertTrue(names["entries"] and names["prefixes"] and names["slugs"] and names["paths"], names)
        sample_entry = sorted(names["entries"])[0]
        sample_prefix = sample_entry.split("-")[0]
        dangling_entry = f"{sample_prefix}-99"
        self.assertNotIn(dangling_entry, names["entries"])
        sample_path = next(p for p in sorted(names["paths"]) if "/" in p)
        same_name_wrong_dir = f"wrong-dir/{sample_path.rsplit('/', 1)[-1]}"
        self.assertNotIn(same_name_wrong_dir, names["paths"])

        # 2) 向临时 2.0 机制树注入真实条目（M01）、悬空编号（M17）与同名异目录显式路径（M17），必须全部 FAIL；合法在册完整路径 PASS
        with tempfile.TemporaryDirectory() as td:
            tmp_ext = Path(td) / "ext"
            (tmp_ext / "devops" / "base" / "hooks" / "spec").mkdir(parents=True)
            (tmp_ext / "devops" / "manifest.yaml").write_text(
                'schema_version: "2.0"\nkind: plugin\nname: devops\nversion: "2.0.9"\n',
                encoding="utf-8",
            )
            bad_md = tmp_ext / "devops" / "base" / "hooks" / "spec" / "bad.md"
            bad_md.write_text(
                f"机制硬编码 {sample_entry} 且引用悬空 {dangling_entry}。\n",
                encoding="utf-8",
            )
            ctx = cfm.Ctx(project_root=REPO_ROOT / "demo")
            o_m01 = cfm.m01_hardcoded_domain_prefix(tmp_ext, ctx)
            o_m17 = cfm.m17_dangling_knowledge_reference(tmp_ext, ctx)
            self.assertFalse(o_m01.ok, f"M01 应抓出注入的 {sample_entry}：{o_m01}")
            self.assertIn(sample_entry, o_m01.evidence)
            self.assertFalse(o_m17.ok, f"M17 应抓出注入的 {dangling_entry}：{o_m17}")
            self.assertIn(dangling_entry, o_m17.evidence)

            # 同名不同目录的显式知识路径必须被 M17 拦截，已登记完整路径则通过
            bad_md.write_text(f"参考 `devops/knowledge/{same_name_wrong_dir}`。\n", encoding="utf-8")
            o_wrong_dir = cfm.m17_dangling_knowledge_reference(tmp_ext, ctx)
            self.assertFalse(o_wrong_dir.ok, f"M17 应拦截同名不同目录路径 {same_name_wrong_dir}：{o_wrong_dir}")
            self.assertIn(same_name_wrong_dir, o_wrong_dir.evidence)

            bad_md.write_text(f"参考 `devops/knowledge/{sample_path}`。\n", encoding="utf-8")
            o_exact = cfm.m17_dangling_knowledge_reference(tmp_ext, ctx)
            self.assertTrue(o_exact.ok, f"M17 应放行在册完整路径 {sample_path}：{o_exact}")

        # 3) knowledge.mjs 拒绝历史 1.1 provides.knowledge 清单（不再静默回退）
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / "framework.config.json").write_text('{"paths": {"extension_dir": "doc/extensions"}}', encoding="utf-8")
            ext = proj / "doc" / "extensions"
            ext.mkdir(parents=True)
            (ext / "manifest.yaml").write_text('schema_version: "1.1"\nprovides:\n  knowledge: []\n', encoding="utf-8")
            know_mjs = (DEV_EXT / "base" / "hooks" / "shared" / "knowledge.mjs").resolve().as_uri()
            proc = subprocess.run(
                ["node", "--input-type=module", "-e",
                 f"const k = await import({json.dumps(know_mjs)}); k.knowledgeRegistrations(process.argv[1]);",
                 str(proj)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
            self.assertNotEqual(0, proc.returncode, "1.1 旧清单不应再被 knowledge.mjs 静默放行")
            self.assertIn("devops/knowledge/manifest.yaml", proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
