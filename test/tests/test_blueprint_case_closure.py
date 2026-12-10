"""用例终点在真实工程上的观测：到了就闭合，没到就说清缺在哪（test/scripts/end_target.py）。

用 demo Framework 与夹具蓝图（`wallet-balance-refresh`，一个施工单位）在临时工程里走原生入口：
蓝图终点看准入与评审投影，设计交接看活动施工单位的原生设计判定，阶段终点逐施工单位看原生范围与完成回执；
需求交付终点复用真实的「审查 → 登记 → 交付门」正常链。需求与蓝图异名，只凭需求流程契约的设计关联找蓝图。
多施工单位的汇总只替换原生观测的结果，核扩展这一侧怎么消费：有一个没到，整单就没到。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_knowledge_task import BLUEPRINT, CU, make_project, prepare  # noqa: E402  —— 它把 test/scripts 放进导入路径
import end_target  # noqa: E402
import shared_state  # noqa: E402
from ext_workspace import DEV_EXT, link_framework  # noqa: E402
import design_fixture  # noqa: E402
from test_knowledge_task import IMPACT_BASIS, REPO_ROOT, REQUIREMENT  # noqa: E402
import yaml  # noqa: E402

STORY_BUILD = "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
UNIT = "balance-refresh"


class TheStoryIsReviewedRegisteredAndDeliveredCase(unittest.TestCase):
    """基于已登记基线夹具运行 `story-cli.mjs` 的复用基类（原从已退场的 test_verifier_report_protocol 迁入）。"""

    FIXTURE = REPO_ROOT / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        import designed_fixture  # noqa: PLC0415
        import design_kit  # noqa: PLC0415
        designed_fixture.designed_copy(self.FIXTURE, "REQ-DEMO", self.root)
        design_kit.install_review_mechanism(self.root, DEV_EXT)
        self.flow_path = self.root / "doc" / "features" / "REQ-DEMO" / "AR" / "story-src" / "story-flow.json"
        self.story = self.flow_path.parent.parent / "story.md"

    def run_node(self, *args: str) -> subprocess.CompletedProcess:
        cli = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
        return subprocess.run(["node", str(cli), *args, "--feature", "REQ-DEMO", "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)

    def check(self, *extra: str) -> subprocess.CompletedProcess:
        return self.run_node("check", *extra)

RENDER = """
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, blueprint] = process.argv.slice(1);
const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
const native = loadNative(root);
const r = native.module('scripts/utils/blueprint-review-materialization.ts').materializeBlueprintReview(native.root, blueprint);
if (r.status === 'failed') { process.stderr.write(`评审投影原生物化失败：${r.reason ?? ''}`); process.exit(1); }
"""


LOCAL = {"kind": "story", "delivery": "local"}
SUBMITTED = {"kind": "story", "delivery": "submitted"}


def observe(root: Path, end_at: dict, *, feature: str = "REQ-DESIGN", blueprint: str | None = BLUEPRINT,
            story_build: str = STORY_BUILD, system_dir: Path | None = None, start_phase: str = "story",
            user_choice_evidence: dict | None = None) -> dict:
    return end_target.observe(root, "doc/features", feature, end_at, case={"blueprint_id": blueprint} if blueprint else None,
                              story_build=story_build, start_phase=start_phase, system_dir=system_dir,
                              user_choice_evidence=user_choice_evidence)


#: 原生收口时写阶段物证清单的同一对函数：按本阶段的原生输入与产出落哈希（包括 summary）
MANIFEST = """
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, feature, phase] = process.argv.slice(1);
const access = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
const native = access.loadNative(root);
const m = native.module('scripts/utils/phase-evidence-manifest.ts');
const summary = path.join(access.featureDir(root, feature), phase, 'reports', 'summary.json');
m.writePhaseEvidenceManifest(native.root, m.resolvePhaseEvidenceManifest({ projectRoot: native.root, feature, phase,
  frameworkRoot: native.frameworkRoot, extraOutputs: [summary] }));
"""


def summary(unit_root: Path, where: str, **fields) -> None:
    """阶段收口时 harness 写的 summary（身份、质量结论与收口状态），放在 `where` 阶段目录；`fields` 覆盖默认值造反例。"""
    reports = unit_root / where / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    body = {"feature": CU, "phase": where, "verdict": "PASS", "closure_status": "closed", **fields}
    (reports / "summary.json").write_text(json.dumps(body), encoding="utf-8")


def seal(root: Path, phase: str) -> None:
    """用原生的物证清单函数给这一阶段落证据（真实流程里由 harness 收口时做）。"""
    proc = subprocess.run(["node", "--input-type=module", "-e", MANIFEST, str(root), CU, phase],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert proc.returncode == 0, proc.stderr[-600:]


class DesignEndpointsOnTheRealBlueprint(unittest.TestCase):
    """范围还没冻结的真实蓝图：准入与投影、设计交接、阶段终点的缺口。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = make_project(root=Path(cls._tmp.name) / "p")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_blueprint_needs_its_review_projection(self) -> None:
        before = observe(self.root, {"kind": "blueprint"}, start_phase="spec")
        self.assertFalse(before["reached"])
        self.assertTrue(any("评审投影还没生成" in m for m in before["missing"]), before["missing"])
        self.assertEqual([], before["units"], "蓝图终点不看施工单位")
        proc = subprocess.run(["node", "--input-type=module", "-e", RENDER, str(self.root), BLUEPRINT],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-600:])
        after = observe(self.root, {"kind": "blueprint"}, start_phase="spec")
        self.assertTrue(after["reached"], after["missing"])

    def test_design_handoff_lists_each_unit_with_its_verdict(self) -> None:
        facts = observe(self.root, {"kind": "design_handoff"}, start_phase="spec")
        self.assertTrue(facts["reached"], facts["missing"])
        self.assertEqual([UNIT], [u["change_unit_id"] for u in facts["units"]])
        unit = facts["units"][0]
        self.assertEqual("constructable", unit["design"])
        self.assertEqual(f"doc/features/{BLUEPRINT}/{UNIT}", unit["feature_path"])
        self.assertTrue(unit["feature_id"].startswith("cu-"))

    def test_a_phase_end_before_freezing_names_the_scope(self) -> None:
        facts = observe(self.root, {"kind": "phase", "phase": "plan"}, start_phase="spec")
        self.assertFalse(facts["reached"])
        self.assertEqual([f"施工单位 {UNIT} 的执行范围还没冻结"], facts["missing"])

    def test_the_blueprint_is_found_in_its_requirement(self) -> None:
        """蓝图与需求同根：需求目录下有 canonical 蓝图就是它，没有就说缺，不另按目录名猜一份。"""
        self.assertIn("需求目录下还没有蓝图", observe(self.root, {"kind": "design_handoff"}, blueprint=None, start_phase="spec")["missing"][0])
        facts = observe(self.root, {"kind": "design_handoff"}, feature=BLUEPRINT, blueprint=None, start_phase="spec")
        self.assertEqual(BLUEPRINT, facts["blueprint_id"])
        self.assertTrue(facts["reached"], facts["missing"])

    def test_no_unit_is_a_design_preparation_gap(self) -> None:
        """准入的蓝图还没有施工单位：设计交接没到，缺口是设计准备，不是某个阶段。"""
        copy = Path(self._tmp.name) / "zero"
        shared_state.copy_tree(self.root, copy)       # 跳过 framework junction 再重接，不顺着它复制整个 Framework
        link_framework(copy)
        shutil.rmtree(copy / "doc" / "features" / BLUEPRINT / UNIT)
        facts = observe(copy, {"kind": "design_handoff"}, start_phase="spec")
        self.assertFalse(facts["reached"])
        self.assertEqual([], facts["units"])
        self.assertTrue(any("还没有活动施工单位" in m for m in facts["missing"]), facts["missing"])


class TheStoryDeliveryNeedsTheBlueprintCommonAcceptance(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """零 CU 的 Story 交付门取的是同一份蓝图共同验收：删掉适用条目唯一承接的共同验收，
    `check --deliver` 不放行并点名对象、条目与设计职责；补回后回到正常交付门状态。"""

    def run_node(self, *args: str) -> subprocess.CompletedProcess:
        cli = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
        return subprocess.run(["node", str(cli), *args, "--feature", "REQ-DEMO", "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)

    def blueprint_path(self) -> Path:
        return self.root / "doc" / "features" / "REQ-DEMO" / "blueprint" / "component-blueprint.yaml"

    def drop_criterion(self) -> bytes:
        import design_kit  # noqa: PLC0415
        canonical = self.blueprint_path()
        original = canonical.read_bytes()
        lines = canonical.read_text(encoding="utf-8").splitlines(keepends=True)
        start = next(i for i, line in enumerate(lines) if line.strip() == "- id: AC-G01")
        indent = len(lines[start]) - len(lines[start].lstrip())
        end = start + 1
        while end < len(lines) and len(lines[end]) - len(lines[end].lstrip()) > indent:
            end += 1
        design_kit.change_blueprint(self.root, "REQ-DEMO", design_kit.ACCESS, "".join(lines[start:end]), "")
        return original

    def test_the_delivery_gate_names_the_missing_common_acceptance(self) -> None:
        base = self.check()
        self.assertEqual(0, base.returncode, base.stdout + base.stderr)
        original = self.drop_criterion()
        out = self.check("--deliver")
        text = out.stdout + out.stderr
        self.assertNotEqual(0, out.returncode, f"缺共同验收却到了交付门：{text}")
        self.assertIn("没有共同验收承接它", text)
        self.assertIn("SMP-01", text)
        self.assertIn("view:logical/node:wallet-balance", text)
        self.assertIn("由设计职责在 component-design 里修订", text)
        self.blueprint_path().write_bytes(original)
        import design_kit  # noqa: PLC0415
        design_kit.render_projection(self.root, "REQ-DEMO", design_kit.ACCESS)
        back = self.check("--deliver")
        text = back.stdout + back.stderr
        self.assertIn("尚未完成正式登记", text, "补回共同验收后交付门没回到正常状态")
        self.assertNotIn("没有共同验收承接它", text)


class TheExecutedPhaseNeedsCurrentNativeEvidence(unittest.TestCase):
    """范围冻结后：spec 义务由蓝图派生输入合法承接（复用）；执行链上阶段须有效物证且输入未变。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = make_project(root=Path(cls._tmp.name) / "p")
        prepare(cls.root, "freeze")
        cls.unit = cls.root / "doc" / "features" / BLUEPRINT / UNIT

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    END = {"kind": "phase", "phase": "coding"}

    def test_1_spec_end_is_reached_by_native_reuse(self) -> None:
        """spec 不在执行链上，义务由原生承接证据满足：不跑这个阶段、没有回执也到了；plan 在链上，没有收口证据就没到。"""
        facts = observe(self.root, {"kind": "phase", "phase": "spec"}, start_phase="spec")
        self.assertTrue(facts["reached"], facts["missing"])
        self.assertEqual({"spec": "reused"}, {p: r["state"] for p, r in facts["units"][0]["phases"].items()})
        self.assertEqual("satisfied", facts["units"][0]["phases"]["spec"]["native"]["kind"])
        with mock.patch.dict(os.environ, {"MAISON_GOAL_RUN_ID": "foreign-cu-run-id"}):
            isolated = observe(self.root, {"kind": "phase", "phase": "spec"}, start_phase="spec")
        self.assertTrue(isolated["reached"], "普通无 run 冻结工程不应被全局 MAISON_GOAL_RUN_ID 污染")
        plan = observe(self.root, {"kind": "phase", "phase": "plan"}, start_phase="spec")
        self.assertFalse(plan["reached"])
        self.assertEqual("executed", plan["units"][0]["phases"]["plan"]["native"]["kind"])

    def test_2_evidence_must_be_this_units_closed_current_and_passing(self) -> None:
        # 链上 coding 之前的 plan 已收口、物证在
        summary(self.unit, "plan")
        seal(self.root, "plan")
        # 执行链上的阶段没有完成证据：不因为它不要求新 Markdown 就算复用
        self.assertIn("没有身份相符的原生完成证据", observe(self.root, self.END, start_phase="spec")["missing"][0])
        # 别的 Feature、别的阶段的 summary：身份不符
        for wrong in ({"feature": "cu-other"}, {"phase": "spec"}):
            with self.subTest(wrong=wrong):
                summary(self.unit, "coding", **wrong)
                self.assertIn("没有身份相符的原生完成证据", observe(self.root, self.END, start_phase="spec")["missing"][0])
        summary(self.unit, "coding", verdict="FAIL")
        self.assertIn("质量结论是 FAIL", observe(self.root, self.END, start_phase="spec")["missing"][0])
        # 身份、收口与结论都对，但没有阶段物证：认定到达时核不出新鲜
        summary(self.unit, "coding")
        self.assertIn("不再新鲜", observe(self.root, self.END, start_phase="spec")["missing"][0])
        seal(self.root, "coding")
        facts = observe(self.root, self.END, start_phase="spec")
        self.assertTrue(facts["reached"], facts["missing"])
        self.assertEqual("fresh", facts["units"][0]["phases"]["coding"]["native"]["freshness"]["verdict"])
        # 阶段输入变了（物证清单里记为不存在的 plan.md 出现了）：原生判物证过期，旧结论不能沿用
        plan = self.unit / "plan" / "plan.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text("# 计划\n", encoding="utf-8")
        stale = observe(self.root, self.END, start_phase="spec")
        self.assertFalse(stale["reached"])
        self.assertIn("不再新鲜", stale["missing"][0])
        plan.unlink()
        self.assertTrue(observe(self.root, self.END, start_phase="spec")["reached"], "输入恢复原样，物证又是新鲜的")
        # 复用承接的输入变了（物化出本地验收与契约）：spec 的承接证据失效，不再算复用
        prepare(self.root, "materialize")
        reuse = observe(self.root, {"kind": "phase", "phase": "spec"}, start_phase="spec")
        self.assertFalse(reuse["reached"])
        self.assertIn("input binding stale", reuse["missing"][0])


def native_cli(root: Path, *args: str) -> subprocess.CompletedProcess:
    """在消费工程的 `framework/harness` 下跑原生入口（与 `phases/design.md` 第六节同一组命令）。
    只有 `harness-runner.ts` 会把测试进程的 `NODE_OPTIONS`（转译缓存钩子）当作注入拦截，其余脚本保留它以复用缓存。"""
    env = ({k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
           if any("harness-runner" in a for a in args) else None)
    cmd = (["node", "node_modules/ts-node/dist/bin.js", "--transpile-only", *args]
           if env is not None else ["node", "-r", "ts-node/register/transpile-only", *args])
    return subprocess.run(cmd,
                          cwd=root / "framework" / "harness", capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=600, env=env)


def private_harness_state(root: Path) -> None:
    """跑真实 harness 的工程用自己的 `framework/harness/state` 与 `reports`：原生 harness 把运行状态写在那里，
    整个 framework 接成共享被测副本的链接时会写进共享副本，让别的用例看到它在变。其余部分照旧链接或复制自被测副本。"""
    framework = root / "framework"
    if framework.is_symlink() or design_fixture._is_junction(framework):
        os.rmdir(framework)  # 只去掉链接本身，共享副本不动
    for name in ("state", "reports"):
        (framework / "harness" / name).mkdir(parents=True, exist_ok=True)
    design_fixture.overlay_framework(root)


def last_json(text: str) -> dict:
    """原生入口的 JSON 输出：取最后一个从行首 `{` 开始的完整对象。"""
    return json.loads(text[text.rindex("\n{") + 1 if "\n{" in text else text.index("{"):])


class TheRequestChainFromANewlyAcceptedUnit(unittest.TestCase):
    """实现方案的原生接续（`phases/design.md` 第六节）：施工单位经原生接受新建 → 一次 prepare-scope 声明 request spec,plan →
    按原生派生的阶段链准备与正式 harness → 终点观测消费同一份原生事实。

    夹具蓝图已带完整验收，原生判 Spec 由蓝图依据复用、只执行 Plan。Plan 的作者产物与审查由真实作者与 verifier 完成，
    这里不造：harness 只应报本阶段作者的缺口，终点观测说 Plan 还没收口。宿主用夹具已物化的 codex 跑原生检查，不代表 DSH 运行。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = make_project(root=Path(cls._tmp.name) / "p")
        private_harness_state(root)
        blueprint = root / "doc" / "features" / BLUEPRINT
        cls.unit = blueprint / UNIT
        # 设计准备段：夹具的施工单位改为分解候选，删掉 canonical 后经原生 consumer 接受
        artifact = yaml.safe_load((cls.unit / "change-unit.yaml").read_text(encoding="utf-8"))
        shutil.rmtree(cls.unit)
        candidates = blueprint / "blueprint" / "change-unit-candidates.json"
        candidates.write_text(json.dumps([{"providerId": artifact["provenance"]["extraction_method"], "artifact": artifact}],
                                         ensure_ascii=False, default=lambda value: value.isoformat()), encoding="utf-8")
        cls.accepted = native_cli(root, "scripts/check-change-unit.ts", "--project-root", str(root), "--blueprint", BLUEPRINT,
                                  "--accept-candidates", candidates.relative_to(root).as_posix(), "--json")
        feature = (last_json(cls.accepted.stdout).get("accepted") or [{}])[0].get("feature_id", "") \
            if cls.accepted.returncode == 0 else ""
        cls.feature = feature
        (root / IMPACT_BASIS).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "demo" / IMPACT_BASIS, root / IMPACT_BASIS)
        cls.readiness = native_cli(root, "scripts/check-change-unit.ts", "--project-root", str(root), "--blueprint", BLUEPRINT,
                                   "--readiness", "--json")
        # 只授权一个阶段时按那个阶段请求：只看原生派生，不冻结；每种之前删掉上一份候选
        cls.single = {}
        for phase in ("spec", "plan"):
            (cls.unit / "feature.yaml").unlink(missing_ok=True)
            cls.single[phase] = native_cli(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root",
                                           str(root / "framework"), "--feature", feature, "--prepare-scope", "--completion-target",
                                           "request", "--requested-results", f"只要 {phase}", "--requested-phases", phase,
                                           "--requirement-file", REQUIREMENT)
        (cls.unit / "feature.yaml").unlink(missing_ok=True)
        cls.scope = native_cli(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root",
                               str(root / "framework"), "--feature", feature, "--prepare-scope", "--completion-target", "request",
                               "--requested-results", "spec.md", "--requested-results", "plan.md", "--requested-phases", "spec,plan",
                               "--requirement-file", REQUIREMENT)
        cls.prepared = native_cli(root, "scripts/prepare-blueprint-design.ts", "--feature", feature, "--phase", "plan",
                                  "--project-root", str(root), "--framework-root", str(root / "framework"))
        (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}),
                                                    encoding="utf-8")
        cls.frozen = subprocess.run(["node", "--input-type=module", "-e", FREEZE, str(root), feature],
                                    capture_output=True, text=True, encoding="utf-8", timeout=120)
        cls.plan_checks = subprocess.run(["node", "--input-type=module", "-e", PLAN_CHECK_PROBE, str(root), feature],
                                         capture_output=True, text=True, encoding="utf-8", timeout=120)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_the_unit_identity_comes_from_native_acceptance(self) -> None:
        self.assertEqual(0, self.accepted.returncode, self.accepted.stdout[-1500:] + self.accepted.stderr[-800:])
        self.assertEqual(CU, self.feature, "Feature 标识不是原生接受返回的那一个")
        self.assertTrue((self.unit / "change-unit.yaml").is_file())

        self.assertEqual(0, self.readiness.returncode, self.readiness.stdout[-1500:] + self.readiness.stderr[-800:])
        got = last_json(self.readiness.stdout)
        self.assertEqual([], got["accepted"])
        self.assertEqual([(UNIT, CU)], [(u["change_unit_id"], u["feature_id"]) for u in got["inventory"]])
        self.assertEqual([UNIT], got["ready_ids"])

    def test_a_single_phase_request_goes_by_its_own_phase(self) -> None:
        """授权到哪个阶段就请求哪个阶段，执行链由原生派生：蓝图验收齐时只请求 Spec，f894 起原生复用 Spec 且不追加 Plan（链为空）；
        只请求 Plan 时链为 ['plan'] 与授权一致。"""
        expected = {"spec": [], "plan": ["plan"]}
        for phase, proc in self.single.items():
            with self.subTest(phase=phase):
                self.assertEqual(0, proc.returncode, proc.stdout[-1500:] + proc.stderr[-800:])
                self.assertEqual(expected[phase], last_json(proc.stdout)["phase_chain"])
        self.assertFalse((DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "delivery.mjs").exists())
        kt = self.root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
        req_p = subprocess.run(["node", str(kt), "--project-root", str(self.root), "--feature", CU,
                                "--prepare-cu-request", "--requirement-file", REQUIREMENT, "--ux", ""],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, req_p.returncode, req_p.stdout + req_p.stderr)
        self.assertIn("cu-requirement.md", json.loads(req_p.stdout)["path"])

    def test_one_request_declares_the_chain_prepares_typed_input_and_freezes(self) -> None:
        self.assertEqual(0, self.scope.returncode, self.scope.stdout[-1500:] + self.scope.stderr[-800:])
        scope = last_json(self.scope.stdout)
        self.assertEqual("scope_candidate_prepared", scope["type"])
        self.assertEqual(["plan"], scope["phase_chain"], "蓝图验收完整时 Spec 应由原生依据复用、不进执行链")
        self.assertFalse((self.unit / "spec").exists(), "复用的 Spec 不应产生阶段报告")

        self.assertEqual(0, self.prepared.returncode, self.prepared.stdout[-1500:] + self.prepared.stderr[-800:])
        self.assertTrue((self.unit / "contracts.yaml").is_file())
        self.assertFalse((self.unit / "acceptance.yaml").exists(), "Plan 的阶段准备写了 Spec 的验收")
        frozen = json.loads((self.unit / "execution-scope.json").read_text(encoding="utf-8"))
        self.assertEqual("feature", frozen["scope_source"], "无 run 的 Feature 载体冻结，不经 Goal run")
        self.assertEqual(("request", ["plan"]),
                         (frozen["execution_scope"]["completion_target"], frozen["execution_scope"]["phase_chain"]))

    def test_the_formal_plan_check_and_end_observer_consume_native_facts(self) -> None:
        self.assertEqual(0, self.frozen.returncode, self.frozen.stderr)
        self.assertEqual(0, self.plan_checks.returncode, self.plan_checks.stderr)
        self.assertEqual(["plan_file_exists"], json.loads(self.plan_checks.stdout))
        plan_md = self.unit / "plan" / "plan.md"
        plan_md.parent.mkdir(parents=True, exist_ok=True)
        plan_md.write_text("# 占位方案\n", encoding="utf-8")
        try:
            after = subprocess.run(["node", "--input-type=module", "-e", PLAN_CHECK_PROBE, str(self.root), self.feature],
                                   capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(0, after.returncode, after.stderr)
            failed = json.loads(after.stdout)
            for duty in ("change_unit_contracts_sidecar_missing", "context_exploration_facts_present"):
                self.assertIn(duty, failed)
            for wrong in ("change_unit_missing", "acceptance_yaml_present", "Goal"):
                self.assertNotIn(wrong, failed, f"阶段检查报了不属于 Plan 作者的缺口：{wrong}")
        finally:
            plan_md.unlink(missing_ok=True)

        spec = observe(self.root, {"kind": "phase", "phase": "spec"}, feature=BLUEPRINT, start_phase="spec")
        self.assertTrue(spec["reached"], spec["missing"])
        self.assertEqual("reused", spec["units"][0]["phases"]["spec"]["state"])
        plan = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
        self.assertFalse(plan["reached"])
        self.assertIn("没有身份相符的原生完成证据", plan["missing"][0])


#: 原生 SpecLoader 的冻结范围指纹与 Extension 报告核对：都走真实模块
FINGERPRINT = """
import * as fs from 'node:fs';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, file] = process.argv.slice(1);
const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
process.stdout.write(loadNative(root).module('scripts/utils/execution-scope.ts')
  .executionScopeFingerprint(JSON.parse(fs.readFileSync(file, 'utf8')).execution_scope));
"""
REVIEW_INPUTS = """
import { pathToFileURL } from 'node:url';
const [root, feature] = process.argv.slice(1);
const base = pathToFileURL(root + '/doc/extensions/devops/base/hooks/shared/').href;
const { phaseArtifacts } = await import(base + 'contracts.mjs');
const pv = (await import(base + 'pre_verifier.mjs')).default;
const a = phaseArtifacts(root, feature, 'plan');
const r = await pv({ phase: 'plan', feature, projectRoot: root });
process.stdout.write(JSON.stringify({
  requiredOutputs: a.requiredOutputs ?? [],
  problems: a.problems ?? [],
  hasPlan: Boolean(a.inputs?.plan),
  hasContracts: Boolean(a.contracts),
  pv: (r.promptFragments || []).join('\\n'),
}));
"""
FREEZE = """
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, feature] = process.argv.slice(1);
const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
const n = loadNative(root);
const frozen = n.module('scripts/utils/feature-execution-scope.ts').ensureFeatureExecutionScopeFrozen({ projectRoot: root, frameworkRoot: n.frameworkRoot, feature });
if (!['frozen', 'reused'].includes(frozen.status)) { process.stderr.write(JSON.stringify(frozen)); process.exit(1); }
"""
PLAN_CHECK_PROBE = """
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, feature] = process.argv.slice(1);
const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
const n = loadNative(root);
const cfg = n.module('config.ts');
const fw = cfg.loadFrameworkConfig(root);
const workflowSpec = n.module('workflow-loader.ts').resolveWorkflowSpec(root, { config: fw, frameworkRoot: n.frameworkRoot });
const profile = n.module('profile-loader.ts').loadResolvedProfile(root, fw, n.frameworkRoot);
const loader = new (n.module('scripts/utils/spec-loader.ts').SpecLoader)(root, undefined, undefined, n.frameworkRoot);
const phaseRule = n.module('profile-loader.ts').loadPhaseRuleWithOverlays('plan', loader.loadPhaseRule('plan'), profile);
const capInput = n.module('scripts/utils/capability-resolution-entry-input.ts').resolveFeaturePhaseCapabilityInput(
  { frameworkRoot: n.frameworkRoot, projectRoot: root, feature, phase: 'plan', featuresDir: cfg.relFeaturesDir(root, n.frameworkRoot) }, workflowSpec);
const res = n.module('scripts/utils/capability-resolution.ts').resolveCapabilityInputs(
  { frameworkRoot: n.frameworkRoot, projectRoot: root, feature, phase: 'plan', track: n.module('scripts/utils/runtime-policy.ts').resolveFeatureTrack(n.module('scripts/utils/feature-track.ts').loadFeatureTrackDecl(root, feature)), ...capInput });
const checks = await n.module('scripts/check-plan.ts').default.check({
  resolvedInputs: res.inputs, factsContext: capInput.factsContext, phase: 'plan', feature, projectRoot: root,
  phaseRule, featureSpec: loader.loadFeatureSpec(feature, res.inputs), frameworkRoot: n.frameworkRoot,
  frameworkRel: path.relative(root, n.frameworkRoot).replace(/\\\\/g, '/'), harnessRoot: path.join(n.frameworkRoot, 'harness'),
  layoutKind: cfg.resolvePaths(root).layoutKind, resolvedProfile: profile,
});
process.stdout.write(JSON.stringify(checks.filter(c => c.status === 'FAIL').map(c => c.id)));
"""


class TheCandidatesClaimTheRequiredObligations(unittest.TestCase):
    """施工单位设计准备的认领（`phases/design.md` 第六节第 1 步）：整批候选认领原生派生的必需设计义务。
    缺了必需决定的认领，原生点名要认领的承载、候选留着、不写施工单位；不适用的缺口是事实，不要求认领；
    施工单位承担的决定还是待定时，原生拒绝施工。三种情形各用一份夹具工程，只经原生公开的接受命令。"""

    NOT_APPLICABLE_GAP = ("  gaps:\n"
                          "    - gap_id: refresh-telemetry-later\n"
                          "      status: not_applicable\n"
                          "      owner: product-owner\n"
                          "      needed_by: component-closure\n"
                          "      unlock_condition: 运营确认不需要单独的刷新埋点\n"
                          "      provenance: *a2\n")
    DECIDED = "    - decision_id: balance-refresh-policy\n      status: decided_with_authority\n"

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.unclaimed = cls.accept("unclaimed", without_decision=True)
        cls.not_applicable = cls.accept("not-applicable", revise=("  gaps: []\n", cls.NOT_APPLICABLE_GAP))
        cls.open_decision = cls.accept("open-decision", revise=(cls.DECIDED, cls.DECIDED.replace("decided_with_authority",
                                                                                                    "open_decision")))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @classmethod
    def accept(cls, name: str, *, without_decision: bool = False, revise: tuple[str, str] | None = None) -> dict:
        root = make_project(root=Path(cls._tmp.name) / name)
        private_harness_state(root)
        blueprint = root / "doc" / "features" / BLUEPRINT
        if revise:
            cls.revise(root, *revise)
        artifact = yaml.safe_load((blueprint / UNIT / "change-unit.yaml").read_text(encoding="utf-8"))
        if without_decision:
            artifact["design_refs"] = [ref for ref in artifact["design_refs"] if ref["target"]["kind"] != "decision"]
        shutil.rmtree(blueprint / UNIT)
        candidates = blueprint / "blueprint" / "change-unit-candidates.json"
        candidates.write_text(json.dumps([{"providerId": artifact["provenance"]["extraction_method"], "artifact": artifact}],
                                         ensure_ascii=False, default=lambda value: value.isoformat()), encoding="utf-8")
        proc = native_cli(root, "scripts/check-change-unit.ts", "--project-root", str(root), "--blueprint", BLUEPRINT,
                          "--accept-candidates", candidates.relative_to(root).as_posix(), "--json")
        return {"proc": proc, "result": last_json(proc.stdout), "candidates_kept": candidates.exists(),
                "unit_written": (blueprint / UNIT).exists()}

    @staticmethod
    def revise(root: Path, old: str, new: str) -> None:
        """设计职责修订蓝图：换一段原文，按原生算法重算来源指纹，施工单位的蓝图引用跟着更新（与 `test_cu_knowledge_chain.design` 同一口径）。"""
        import design_kit  # noqa: PLC0415
        canonical = root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml"
        digest = lambda: "sha256:" + hashlib.sha256(canonical.read_bytes()).hexdigest()  # noqa: E731
        stamp = lambda text: text.split("source_fingerprint: ", 1)[1].split("\n", 1)[0]  # noqa: E731
        before, before_text = digest(), canonical.read_text(encoding="utf-8")
        assert before_text.count(old) == 1, old
        canonical.write_bytes(before_text.replace(old, new).encode("utf-8"))
        proc = subprocess.run(["node", "--input-type=module", "-e", design_kit.REFINGERPRINT, str(root), str(design_kit.ACCESS),
                               BLUEPRINT, str(canonical)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=120)
        assert proc.returncode == 0, proc.stderr[-600:]
        unit = root / "doc" / "features" / BLUEPRINT / UNIT / "change-unit.yaml"
        unit.write_bytes(unit.read_bytes().replace(before.encode(), digest().encode())
                         .replace(stamp(before_text).encode(), stamp(canonical.read_text(encoding="utf-8")).encode()))

    def test_an_open_decision_the_unit_carries_refuses_construction(self) -> None:
        with self.subTest("unclaimed_required_decision"):
            got = self.unclaimed
            self.assertNotEqual(0, got["proc"].returncode)
            message = " ".join(issue["message"] for issue in got["result"]["issues"])
            self.assertIn("change_unit_design_closure_incomplete", message)
            self.assertIn("decision:balance-refresh-policy", message, "没点名要认领的承载")
            self.assertTrue(got["candidates_kept"], "被拒的候选要留着，改了再接受")
            self.assertFalse(got["unit_written"], "被拒时写了施工单位")

        with self.subTest("not_applicable_gap"):
            got = self.not_applicable
            self.assertEqual(0, got["proc"].returncode, got["proc"].stdout[-1500:])
            self.assertEqual([UNIT], [unit["change_unit_id"] for unit in got["result"]["accepted"]])
            self.assertEqual([UNIT], got["result"]["ready_ids"])
            self.assertFalse(got["candidates_kept"], "接受成功后原生删除候选")

        with self.subTest("open_decision"):
            got = self.open_decision
            self.assertNotEqual(0, got["proc"].returncode)
            message = " ".join(issue["message"] for issue in got["result"]["issues"])
            self.assertIn("change_unit_current_design_unresolved", message)
            self.assertIn("decision:balance-refresh-policy", message)
            self.assertTrue(got["candidates_kept"])
            self.assertFalse(got["unit_written"])


def expand_pre_verifier(root: Path, text: str) -> str:
    assert len(text.encode("utf-8")) <= 3072, f"pre_verifier 注入超 3072 B：{len(text.encode('utf-8'))}"
    m = re.search(r"完整对照表路径：`([^`]+)`", text)
    if not m:
        return text
    return text + "\n" + (root / m.group(1)).read_text(encoding="utf-8")


def prep_cu_req(root: Path, *, req_file: str | None = None, ux: str | None = None) -> str:
    kt = root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
    cmd = ["node", str(kt), "--project-root", str(root), "--feature", CU, "--prepare-cu-request"]
    if req_file:
        cmd += ["--requirement-file", req_file]
    if ux is not None:
        cmd += ["--ux", ux]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    assert p.returncode == 0, p.stdout + p.stderr
    return json.loads(p.stdout)["path"]


def register_real_story(root: Path, story_feature: str, blueprint_from: str = BLUEPRINT, *, preserve_story: bool = False) -> Path:
    """Walk real S3 blueprint admission + S4 unavailable review + S4 publish --register on blueprint_from,
    then mirror AR/ to heteronymous story_feature (if distinct) so observe_target --feature <story_feature> matches."""
    cli = root / STORY_BUILD
    access = root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
    bp_dir = root / "doc" / "features" / blueprint_from
    (bp_dir / "AR" / "story-src" / "story-flow.json").unlink(missing_ok=True)
    def cli_ok(*args: str) -> dict:
        p = subprocess.run(["node", str(cli), *args, "--project-root", str(root), "--json"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        assert p.returncode == 0, f"{args}: {p.stdout}\n{p.stderr}"
        lines = [ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
        return json.loads(lines[-1]) if lines else {}
    mat_file = bp_dir / "AR" / "story-src" / "materials.json"
    mat_ok = mat_file.exists() and json.loads(mat_file.read_text(encoding="utf-8")).get("schema") == 1
    if not mat_ok:
        mat_file.unlink(missing_ok=True)
        inbox = bp_dir / "inbox"
        if not (inbox / ".classify.json").exists():
            (inbox / "RR").mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / REQUIREMENT, inbox / "RR" / "prd.md")
            (inbox / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
        cli_ok("import", "--feature", blueprint_from)
    cli_ok("next", "--feature", blueprint_from)
    nxt = cli_ok("next", "--feature", blueprint_from)
    if nxt.get("stage") == "S2" and nxt.get("question"):
        ans = bp_dir / "AR" / "story-src" / "_reg-ans.json"
        ans.write_text(json.dumps({"id": nxt["question"], "basis": nxt["basis"], "choice": "confirm_scope", "reply": "确认全部材料"}), encoding="utf-8")
        cli_ok("decide", "--feature", blueprint_from, "--input", str(ans))
    bp_file = bp_dir / "blueprint" / "component-blueprint.yaml"
    bp_doc = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
    inp = bp_doc.setdefault("discovery", {}).setdefault("inputs", {})
    inp["knowledge_context"] = design_fixture.knowledge_context(root, access)
    items = design_fixture.handed_items(root, blueprint_from, access)
    if items:
        inp["current_scope_items"] = items
        bp_doc.setdefault("discovery", {})["requirement_traceability"] = [
            {"item_id": it["item_id"], "blueprint_refs": [f"view:logical/node:{bp_doc['design_views'][0]['nodes'][0]['node_id']}"]}
            for it in items
        ]
    cand_file = bp_dir / "blueprint" / "_cand-reg.yaml"
    cand_file.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    prep = cli_ok("review", "--feature", blueprint_from, "--prepare", "--candidate", str(cand_file), "--provider", "offline-bp-reg")
    q_doc = yaml.safe_load(cand_file.read_text(encoding="utf-8"))
    rep = root / prep["reply"]
    rep.parent.mkdir(parents=True, exist_ok=True)
    rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in (q_doc.get("review_summary", {}).get("questioning", {}).get("items") or [])]}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    cli_ok("review", "--feature", blueprint_from, "--receive", "--task", prep["task"], "--completion", json.dumps({"invocation": f"inv-{blueprint_from}-bp", "state": "completed"}),
           "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": hashlib.sha256(rep.read_bytes()).hexdigest(), "blocker_count": 0}), "--provider", "offline-bp-reg")
    cli_ok("review", "--feature", blueprint_from, "--admit", "--candidate", prep["candidate"])
    cand_file.unlink(missing_ok=True)
    cu_yaml = bp_dir / UNIT / "change-unit.yaml"
    if cu_yaml.exists():
        sync_js = (
            "import * as fs from 'node:fs'; import * as crypto from 'node:crypto'; import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
            "const [root, acc, bpF, cuF] = process.argv.slice(1);"
            "const YAML = (await import(pathToFileURL(acc).href)).loadNative(root).require('yaml');"
            "const bp = YAML.parse(fs.readFileSync(bpF, 'utf8'));"
            "const bpSha = 'sha256:' + crypto.createHash('sha256').update(fs.readFileSync(bpF)).digest('hex');"
            "const cu = YAML.parse(fs.readFileSync(cuF, 'utf8'));"
            "const s = r => { if (r && typeof r === 'object') { r.revision = bp.revision; r.source_fingerprint = bp.source_fingerprint; r.artifact_sha256 = bpSha; } };"
            "s(cu.component_blueprint_ref); (cu.design_refs ?? []).forEach(s); (cu.touches ?? []).forEach(t => s(t?.design_ref));"
            "fs.writeFileSync(cuF, YAML.stringify(cu));"
        )
        p_sy = subprocess.run(["node", "--input-type=module", "-e", sync_js, str(root), str(access), str(bp_file), str(cu_yaml)],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert p_sy.returncode == 0, p_sy.stderr
    mat = json.loads(mat_file.read_text(encoding="utf-8"))
    mat_rows = [f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 需求原件 |"
                for it in mat["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")]
    story_file = bp_dir / "AR" / "story.md"
    if not (preserve_story and story_file.exists()):
        cli_ok("project", "--feature", blueprint_from)
        st_txt = story_file.read_text(encoding="utf-8")
        c_path = root / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json"
        contract = json.loads(c_path.read_text(encoding="utf-8"))
        body_map = {
            "业务流程": "```mermaid\nflowchart TD\n  A[进入首页] --> B[刷新余额]\n```\n",
            "验收": "| 编号 | 条件 | 动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-001 | 首页 | 返回 | 余额刷新 | 展示最新余额 | 首页卡片 | WalletMain |",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 说明书 | 研发 | 对齐接口 |",
        }
        chunks = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{body_map.get(ch['title'], '返回首页刷新余额与边界处理。')}\n"
                  for ch in contract["chapters"] if ch["id"] != "10-appendix"]
        app_pos = st_txt.index("<!-- story-build:chapter 10-appendix -->")
        app_tail = st_txt[app_pos:].replace("<!-- 待写：附录 -->\n\n", "").replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n沿用。\n").replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用。\n").replace("### 10.2 规约\n", "### 10.2 规约\n\n无。\n").replace("### 10.3 埋点\n", "### 10.3 埋点\n\n无。\n")
        app_tail = app_tail.replace("### 10.4 材料清单", "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows]))
        story_file.write_text(f"# {blueprint_from} 首页余额刷新\n\n" + "\n".join(chunks) + "\n" + app_tail, encoding="utf-8")
        cli_ok("project", "--feature", blueprint_from)
    elif "### 10.4 材料清单" in story_file.read_text(encoding="utf-8") or "### 材料清单" in story_file.read_text(encoding="utf-8"):
        # Refresh material table links to schema-1 .backups/ paths without altering story chapters
        cur_txt = story_file.read_text(encoding="utf-8")
        marker = "### 10.4 材料清单" if "### 10.4 材料清单" in cur_txt else "### 材料清单"
        head_only = cur_txt.split(marker, 1)[0]
        story_file.write_text(head_only + "\n".join([marker, "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows]) + "\n", encoding="utf-8")
    cli_ok("review", "--feature", blueprint_from, "--prepare", "--reader", "unavailable", "--reason", "offline fixture s04 registration")
    for svg in sorted((bp_dir / "AR" / "figures").glob("*.svg")):
        fid = svg.stem
        fp = cli_ok("review", "--feature", blueprint_from, "--prepare", "--reader", "task", "--figure", fid, "--creator", "svg-author-1")
        f_rep = root / fp["report"]
        f_rep.parent.mkdir(parents=True, exist_ok=True)
        f_rep.write_text(f"content_key: {fp['contentKey']}\nfigure_id: {fid}\nconclusion: pass\nvisual_verification: rendered_view\nviewed_artifact: doc/features/{blueprint_from}/AR/figures/{fid}.svg\n\n## 视觉复核\n\n已核。\n", encoding="utf-8")
        cli_ok("review", "--feature", blueprint_from, "--receive", "--task", fp["task"], "--completion", json.dumps({"invocation": f"inv-{blueprint_from}-{fid}", "state": "completed"}),
               "--receipt", json.dumps({"status": "ok", "report_path": Path(fp["report"]).name, "sha256": hashlib.sha256(f_rep.read_bytes()).hexdigest(), "blocker_count": 0}), "--executor", "svg-reviewer-1")
    cli_ok("publish", "--feature", blueprint_from, "--register")
    if story_feature != blueprint_from:
        dst_ar = root / "doc" / "features" / story_feature / "AR"
        shutil.copytree(bp_dir / "AR", dst_ar, dirs_exist_ok=True)
        st_path = dst_ar / "story-src" / "state.json"
        st_doc = json.loads(st_path.read_text(encoding="utf-8"))
        st_doc["feature"] = story_feature
        st_path.write_text(json.dumps(st_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return dst_ar / "story.md"
    return story_file


def review_inputs(root: Path) -> dict:
    proc = subprocess.run(["node", "--input-type=module", "-e", REVIEW_INPUTS, str(root), CU], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300)
    assert proc.returncode == 0, proc.stderr[-600:]
    data = json.loads(proc.stdout)
    data["pv"] = expand_pre_verifier(root, data["pv"])
    return data


REPORT_CHECK = """
import { pathToFileURL } from 'node:url';
const [root, feature] = process.argv.slice(1);
const { c08ReportProblems } = await import(pathToFileURL(root + '/doc/extensions/devops/base/hooks/shared/gate.mjs').href);
process.stdout.write(JSON.stringify(c08ReportProblems(root, feature, 'plan')));
"""
#: 夹具作者读过的工程来源：从 demo 复制，是消费工程里本来就有的文件
EXPLORED = ("02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets",
            "02-Feature/WalletMain/src/main/ets/data/repository/CardRepository.ets",
            "02-Feature/WalletMain/src/main/ets/data/model/HomeCardState.ets",
            "02-Feature/WalletMain/src/main/ets/data/model/FinanceEntry.ets",
            "02-Feature/WalletMain/src/main/module.json5", "02-Feature/WalletMain/build-profile.json5", "build-profile.json5")


def _pre_accepted_plan_tree() -> Path:
    """S02 只读前态：蓝图设计完成 + 原生接受施工单位 + EXPLORED 文件就位（严格在任何 prepare-scope/harness/派审/回执之前）。"""
    import test_cu_knowledge_chain as chain  # noqa: PLC0415
    key = shared_state.digest(
        *shared_state.COMMON,
        shared_state.framework_version(),
        REPO_ROOT / "test" / "tests" / "test_cu_knowledge_chain.py",
        "bp-accepted-plan-input-v1",
    )

    def build(work: Path) -> None:
        make_project(root=work)
        private_harness_state(work)
        chain.design(work, True)
        blueprint = work / "doc" / "features" / BLUEPRINT
        unit = blueprint / UNIT
        artifact = yaml.safe_load((unit / "change-unit.yaml").read_text(encoding="utf-8"))
        shutil.rmtree(unit)
        candidates = blueprint / "blueprint" / "change-unit-candidates.json"
        candidates.write_text(
            json.dumps([{"providerId": artifact["provenance"]["extraction_method"], "artifact": artifact}],
                       ensure_ascii=False, default=lambda value: value.isoformat()),
            encoding="utf-8",
        )
        accepted = native_cli(work, "scripts/check-change-unit.ts", "--project-root", str(work), "--blueprint", BLUEPRINT,
                              "--accept-candidates", candidates.relative_to(work).as_posix(), "--json")
        assert accepted.returncode == 0, accepted.stdout[-800:]
        for rel in EXPLORED:
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "demo" / rel, work / rel)
        # 清理共享前态中的 framework 目录，由消费者复制后接自己的 private_harness_state
        fw = work / "framework"
        if fw.exists() or fw.is_symlink():
            for child in list(fw.iterdir()):
                if child.is_symlink() or design_fixture._is_junction(child):
                    os.rmdir(child)
                elif child.is_dir():
                    for sub in list(child.iterdir()):
                        if sub.is_symlink() or design_fixture._is_junction(sub):
                            os.rmdir(sub)
            shutil.rmtree(fw, ignore_errors=True)

    return shared_state.shared_tree("bp-accepted-unit", key, build)


class APlanClosesThroughTheNativeRequest(unittest.TestCase):
    """B01 成功组合：新施工单位经原生接受 → request 只要 Plan → 阶段准备 → 夹具作者补本阶段产物 → 正式 harness 签发审查请求
    → 审查边界用测试替身回复（回显这次的 subject、按任务的必审表写四键）→ 原生 check-receipt 收口 → 终点观测认 phase:plan。

    Spec 由蓝图验收复用、本地没有 spec.md 与 acceptance.yaml：必审集合按原生选中的输入（input_id）与本阶段要交的产物取，
    知识只取同一份审查者任务送了正文的那几份。替身只证明确定性消费，不证明业务审查。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls._tmp.name) / "p"
        shared_state.copy_tree(_pre_accepted_plan_tree(), root)
        private_harness_state(root)
        blueprint = root / "doc" / "features" / BLUEPRINT
        unit = cls.unit = blueprint / UNIT
        scope = native_cli(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                           "--feature", CU, "--prepare-scope", "--completion-target", "request", "--requested-results",
                           "返回首页余额刷新的 Plan", "--requested-phases", "plan", "--requirement-file", REQUIREMENT)
        assert scope.returncode == 0, scope.stdout[-800:]
        prepared = native_cli(root, "scripts/prepare-blueprint-design.ts", "--feature", CU, "--phase", "plan", "--project-root",
                              str(root), "--framework-root", str(root / "framework"))
        assert prepared.returncode == 0, prepared.stdout[-800:]
        (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")
        # 先通过原生范围冻结入口冻结，之后夹具作者按原生 required_outputs 写本阶段产物
        cls.usage_before = cls.usage_files(root, unit)
        fr = subprocess.run(["node", "--input-type=module", "-e", FREEZE, str(root), CU],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        assert fr.returncode == 0, fr.stderr[-800:]
        cls.author(root, unit)
        cls.harness = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        cls.usage_after = cls.usage_files(root, unit)
        summary = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        cls.before = summary
        assert summary.get("verifier_request"), cls.harness.stdout[-2500:]
        request = json.loads((root / summary["verifier_request"]).read_text(encoding="utf-8"))
        cls.prompt = (root / request["prompt_path"]).read_text(encoding="utf-8")
        cls.reply = cls.stand_in(cls.prompt, request["subject_id"])
        cls.report = root / summary["verifier_report"]
        cls.report.write_text(cls.reply, encoding="utf-8")
        cls.problems = cls.check_report(root)
        cls.receipt = native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "plan")
        cls.after = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @staticmethod
    def usage_files(root: Path, unit: Path) -> dict[str, bytes | None]:
        """使用记录的三处：本单位的身份、项目的起点暂存与使用记录；不在的记 None。"""
        files = {"usage-id": unit / ".usage-id", "usage-state": root / "doc" / "features" / ".usage-state.json",
                 "usage": root / "doc" / "usage.json"}
        return {name: path.read_bytes() if path.exists() else None for name, path in files.items()}

    @staticmethod
    def author(root: Path, unit: Path) -> None:
        """夹具作者：本阶段的 change_unit 映射与 context/facts.md（原生 required_outputs 与 facts 合同要求的那几项）。"""
        cu_bytes = (unit / "change-unit.yaml").read_bytes()
        cu = yaml.safe_load(cu_bytes)
        impl = f"planned:{EXPLORED[0]}#HomeRepository.refreshBalance"
        test = "planned:02-Feature/WalletMain/src/test/HomeRepository.test.ets#refreshBalance"
        contracts = yaml.safe_load((unit / "contracts.yaml").read_text(encoding="utf-8"))
        contracts["change_unit"] = {
            "change_unit_ref": {"artifact": "change-unit@1", "component_id": cu["component_id"], "blueprint_id": cu["blueprint_id"],
                                "change_unit_id": cu["change_unit_id"], "revision": cu["revision"],
                                "artifact_sha256": "sha256:" + hashlib.sha256(cu_bytes).hexdigest()},
            "predicate_mappings": [{"predicate_id": x["predicate_id"], "implementation_refs": [impl], "test_refs": [test]}
                                   for x in cu.get("target_predicates") or []],
            "provide_mappings": [{"provide_id": x["provide_id"], "implementation_refs": [impl], "test_refs": [test]}
                                 for x in cu.get("provides") or []],
            "design_ref_mappings": [{"design_ref": ref, "implementation_refs": [impl], "verification_refs": [test]}
                                    for ref in cu["design_refs"]]}
        (unit / "contracts.yaml").write_text(yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")
        fingerprint = subprocess.run(["node", "--input-type=module", "-e", FINGERPRINT, str(root), str(unit / "execution-scope.json")],
                                     capture_output=True, text=True, encoding="utf-8", timeout=300)
        assert fingerprint.returncode == 0, fingerprint.stderr
        rows = "".join(f"| {r} | 读过 {r.rsplit('/', 1)[-1]} 的现有结构 | 刷新入口按它落 |\n" for r in EXPLORED)
        (unit / "context").mkdir(exist_ok=True)
        (unit / "context" / "facts.md").write_text(
            f'---\nschema_version: "1.1"\nfeature: "{CU}"\nphase: "plan"\nestablished_by: "plan"\n'
            f'frozen_scope_fingerprint: "{fingerprint.stdout.strip()}"\nready_to_produce: true\nhas_blocker_coverage_risk: false\n'
            'key_inputs_read:\n  - "paths.module_catalog — 已读"\n  - "doc/extensions/devops/base/hooks/plan/author.md — 已读"\n'
            '  - "build-profile.json5 — 已读"\n  - "module.json5 — 已读"\nsource_code_paths:\n'
            + "".join(f"  - {r}\n" for r in EXPLORED)
            + 'exploration_mode: "sequential"\nchange_intent: "feature"\nestimated_loc_delta: 20\ntouches_layers: ["02-Feature"]\n'
            'adds_new_exports: false\nsingle_function_scope: true\ndecisions_unlocked:\n  - "HomeRepository.refreshBalance 承接返回首页刷新"\n'
            'subagents_used: ""\nsearches_performed_estimate: 12\nfiles_inspected_count: 12\n---\n\n## Code Facts\n\n'
            '| 路径 | 发现的事实 | 对本阶段产出的影响 |\n|------|-----------|------------------|\n' + rows, encoding="utf-8")

    @staticmethod
    def required_keys(prompt: str) -> list[str]:
        if "的必审输入（报告的 examined_inputs 按这张表逐项声明）" not in prompt:
            return []
        table = prompt.split("的必审输入（报告的 examined_inputs 按这张表逐项声明）", 1)[1].split("\n\n上面每一项", 1)[0]
        return re.findall(r"^- (?:原生输入 )?`([^`]+)`", table, re.M)

    @classmethod
    def stand_in(cls, prompt: str, subject: str, keys: list[str] | None = None, phase: str = "plan") -> str:
        """审查边界的测试替身：判据与严重度照这次真实请求的 prompt 列；不代表业务审查。"""
        native = re.findall(r"^\| ([a-z_]+) \| (BLOCKER|MAJOR|MINOR) \|$",
                            prompt.split("## 七、输出格式", 1)[1].split("### 7.1", 1)[0], re.M)
        ext_block = ""
        for marker in ("## 本阶段扩展语义判据", "## 本阶段全部判据（逐条出结论）"):
            if marker in prompt:
                ext_block = prompt.split(marker, 1)[1]
                break
        ext = re.findall(r"^- `([a-z_]+)`（(BLOCKER|MAJOR|MINOR)）", ext_block, re.M) if ext_block else []
        rows = ["| id | status | severity | 证据 |", "|---|---|---|---|",
                *[f"| {i} | PASS | {sev} | 测试替身：只核确定性消费 |" for i, sev in native + ext]]
        listed = cls.required_keys(prompt) if keys is None else keys
        yaml_block = (
            f"```yaml\nverification_result:\n  phase: \"{phase}\"\n  checks:\n    - id: knowledge_obligation_substance\n"
            "      status: PASS\n      severity: BLOCKER\n      details:\n        blocking_findings: []\n        advisories: []\n"
            "        examined_inputs:\n" + "".join(f"          - {k}\n" for k in listed) + "        unreviewed: []\n```\n\n"
            if ext and listed else ""
        )
        return ("测试替身回复：只用于验证原生请求、收口与观测的确定性消费，不是业务审查结论。\n\n" + "\n".join(rows) + "\n\n"
                + yaml_block
                + f"<!-- maison-verifier-result:v1 -->\nverifier_subject_id: {subject}\nverdict: PASS\nblocker_count: 0\n"
                + "<!-- /maison-verifier-result:v1 -->\n")

    @staticmethod
    def check_report(root: Path) -> list[str]:
        proc = subprocess.run(["node", "--input-type=module", "-e", REPORT_CHECK, str(root), CU], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
        assert proc.returncode == 0, proc.stderr[-600:]
        return json.loads(proc.stdout)

    def test_the_formal_run_issues_a_request_and_required_set(self) -> None:
        self.assertEqual(("PASS", "run_verifier_then_receipt"), (self.before["verdict"], self.before["next_action"]),
                         self.harness.stdout[-1500:])
        for id_ in ("acceptance", "contracts"):
            inlined = f"### (resolved input {id_})" in self.prompt
            bound_path = f"绑定输入 {id_}" in self.prompt
            self.assertTrue(inlined or bound_path, f"原生主 prompt 没带选中的 {id_}")

        ri = review_inputs(self.root)
        self.assertIn("contracts.yaml", ri["requiredOutputs"])
        self.assertFalse(any(x.endswith("plan.md") for x in ri["requiredOutputs"]))
        self.assertIn("design_content_consistency", ri["pv"])
        sent = re.findall(r"^- 位置：`(doc/extensions/devops/knowledge/[^`]+)`", ri["pv"], re.M)
        self.assertIn("doc/extensions/devops/knowledge/constraints/observability.md", sent)
        self.assertLess(len(sent), len([e for e in yaml.safe_load((self.root / "doc/extensions/devops/knowledge/manifest.yaml").read_text(encoding="utf-8"))
                                        ["entries"] if e.get("enabled")]), "必审又成了全部激活知识")

    def test_the_extension_report_check_reads_the_same_set(self) -> None:
        self.assertEqual([], self.problems)
        subject = self.before["verifier_subject_id"]
        try:
            self.report.write_text(self.reply.replace("测试替身回复", "篡改后的首报", 1), encoding="utf-8")
            got = self.check_report(self.root)
        finally:
            self.report.write_text(self.reply, encoding="utf-8")
        self.assertTrue(any("C08" in p for p in got), got)

        # S03/S04 2.0 业务清单合同：启用且关联时即使带旧 audience/summary 字段，plan 作者与独审仍按 cuLocateOnly 收到定位与摘要（不内联正文）且收口通过；停用时不发送
        obs_path = "doc/extensions/devops/knowledge/constraints/observability.md"
        manifest = self.root / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
        kept = manifest.read_bytes()
        line = "  - {path: constraints/observability.md, enabled: true}\n"
        self.assertEqual(1, kept.decode("utf-8").count(line), "夹具变了：激活清单里找不到 observability 那一行")

        def fetch_task(role: str) -> str:
            proc = subprocess.run(
                ["node", str(self.root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"),
                 "--project-root", str(self.root), "--feature", CU, "--action", "plan", "--audience", role],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
            )
            self.assertEqual(0, proc.returncode, proc.stderr[-800:])
            return proc.stdout

        try:
            manifest.write_bytes(kept.decode("utf-8").replace(
                line, '  - {path: constraints/observability.md, enabled: true, audience: [spec], summary: "旧摘要"}\n').encode("utf-8"))
            for role in ("author", "reviewer"):
                out = fetch_task(role)
                self.assertIn(f"- 位置：`{obs_path}`", out)
                self.assertIn("有效内容摘要 sha256:", out)
                self.assertIn("OBS-02", out)
                self.assertNotIn("````markdown", out)
                self.assertNotIn("登记与消费者冲突", out)
                self.assertNotIn("旧摘要", out)
            ri_on = review_inputs(self.root)
            self.assertIn(obs_path, ri_on["pv"])
            self.assertNotIn("登记与消费者冲突", ri_on["pv"])
            self.assertEqual([], self.check_report(self.root))

            manifest.write_bytes(kept.decode("utf-8").replace(
                line, '  - {path: constraints/observability.md, enabled: false, audience: [plan], summary: "旧摘要"}\n').encode("utf-8"))
            for role in ("author", "reviewer"):
                out = fetch_task(role)
                self.assertNotIn(f"- 位置：`{obs_path}`", out)
                self.assertNotIn("# 可观测性", out)
                self.assertNotIn("| OBS-02 |", out)
                self.assertNotIn("登记与消费者冲突", out)
            ri_off = review_inputs(self.root)
            self.assertNotIn(f"- 位置：`{obs_path}`", ri_off["pv"])
        finally:
            manifest.write_bytes(kept)

    def test_a_missing_stage_output_is_missing_not_backfilled(self) -> None:
        """本阶段要交的 contracts.yaml 不在：pre_verifier 明报契约拿不到，不拿原生选中的契约输入顶上。"""
        contracts = self.unit / "contracts.yaml"
        kept = contracts.read_bytes()
        contracts.unlink()
        try:
            got = review_inputs(self.root)
        finally:
            contracts.write_bytes(kept)
        self.assertFalse(got["hasContracts"])
        self.assertIn("契约拿不到", got["pv"])

    def test_the_receipt_closes_observer_and_leaves_usage_alone(self) -> None:
        self.assertEqual(0, self.receipt.returncode, self.receipt.stdout[-1500:])
        self.assertEqual(("closed", "phase_closed_wait_user"), (self.after["closure_status"], self.after["next_action"]))
        facts = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
        self.assertTrue(facts["reached"], facts["missing"])

        self.assertTrue(self.before.get("verifier_request"), "第二次正式运行没签发审查请求，不能据此说没有副作用")
        self.assertEqual(self.usage_before, self.usage_after, "正式 harness 改了使用记录")
        text = (self.unit / "plan" / "reports" / "script-report.json").read_text(encoding="utf-8")
        self.assertNotIn('"spent"', text, "统计内容进了阶段报告")


class ARequestedPlanBodyIsAStageOutput(unittest.TestCase):
    """请求结果里单列一项 `plan.md`（phases/design.md 第六节第 2 步）：原生把 plan/plan.md 列进本阶段要交的产物，
    phaseArtifacts 如实列出且标出缺失；只要原生阶段结果的请求不列它（见上面的成功组合）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = make_project(root=Path(cls._tmp.name) / "p")
        scope = native_cli(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                           "--feature", CU, "--prepare-scope", "--completion-target", "request",
                           "--requested-results", "plan.md",
                           "--requested-phases", "plan", "--requirement-file", REQUIREMENT)
        assert scope.returncode == 0, scope.stdout[-800:]
        frozen = subprocess.run(["node", "--input-type=module", "-e", FREEZE, str(root), CU], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=300)
        assert frozen.returncode == 0, frozen.stderr[-600:]
        cls.got = review_inputs(root)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_the_plan_body_is_required_and_named_when_missing(self) -> None:
        self.assertIn("plan/plan.md", self.got["requiredOutputs"])
        self.assertFalse(self.got["hasPlan"])




class TheStoryEndDeliverySubmittedTests(TheStoryIsReviewedRegisteredAndDeliveredCase):
    def test_submitted_needs_the_current_version_in_the_requirement_system(self) -> None:
        """送审终点（schema: 1 state.json + fetched.json + publish.json）：仅对 AR 系统单成立；本地非 AR 单拒判送审但保留 story:local。"""
        import design_kit

        def _cli(proj_root: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
            cli = proj_root / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
            return subprocess.run(["node", str(cli), *args, "--project-root", str(proj_root)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, env=env)

        def _write_schema1_ready(proj_root: Path, feature: str) -> Path:
            from ext_workspace import DEV_EXT as _DEV_EXT  # noqa: PLC0415
            shutil.copytree(_DEV_EXT / "base", proj_root / "doc/extensions/devops/base", dirs_exist_ok=True)
            feat_root = proj_root / "doc" / "features" / feature
            src = feat_root / "AR" / "story-src"
            (src / "story-flow.json").unlink(missing_ok=True)
            (src / "story-template.md").unlink(missing_ok=True)
            (src / "materials.json").unlink(missing_ok=True)
            (src / "state.json").unlink(missing_ok=True)
            shutil.rmtree(feat_root / ".backups", ignore_errors=True)
            (feat_root / "inbox" / "RR").mkdir(parents=True, exist_ok=True)
            (feat_root / "inbox" / "RR" / "prd.md").write_text(f"# {feature} 产品需求\n\n核对送审。\n", encoding="utf-8")
            (feat_root / "inbox" / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
            self.assertEqual(0, _cli(proj_root, "next", "--feature", feature).returncode)
            imp_res = _cli(proj_root, "import", "--feature", feature)
            self.assertEqual(0, imp_res.returncode, imp_res.stdout + imp_res.stderr)
            mat = json.loads((src / "materials.json").read_text(encoding="utf-8"))
            story_p = feat_root / "AR" / "story.md"
            st_raw_txt = story_p.read_text(encoding="utf-8")
            head_tbl = st_raw_txt[:st_raw_txt.rindex("|---|---|---|") + len("|---|---|---|")] + "\n"
            rows_tbl = "".join(
                f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 核对送审 |\n"
                for it in mat["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
            )
            story_p.write_text(head_tbl + rows_tbl, encoding="utf-8")
            _cli(proj_root, "next", "--feature", feature)
            st_out = json.loads(_cli(proj_root, "status", "--feature", feature, "--json").stdout)
            ans = src / "ans.json"
            ans.write_text(json.dumps({"id": st_out["question"], "basis": st_out["basis"], "choice": "confirm_scope", "reply": "确认材料。"}), encoding="utf-8")
            _cli(proj_root, "decide", "--feature", feature, "--input", str(ans))
            design_kit.install_blueprint(proj_root, feature, proj_root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs", consume=True, projection=True)
            bp_yaml = feat_root / "blueprint" / "component-blueprint.yaml"
            bp_rev = feat_root / "blueprint" / "component-blueprint.review.md"
            bp_obj = yaml.safe_load(bp_yaml.read_text(encoding="utf-8"))
            if feature.startswith("AR"):
                sc_file = src / "scope.json"
                sc_src = next(it["reading"]["path"] for it in mat["items"] if (it.get("reading") or {}).get("path"))
                sc_file.write_text(json.dumps([
                    {"item_id": "req-main", "kind": "requirement", "source": sc_src,
                     "authority": {"owner": "需求负责人", "formality": "formal_requirement"}},
                ], ensure_ascii=False), encoding="utf-8")
                sc_res = _cli(proj_root, "import", "--feature", feature, "--scope", str(sc_file), "--component", bp_obj["component_id"])
                self.assertEqual(0, sc_res.returncode, sc_res.stdout + sc_res.stderr)
            st_doc = json.loads((src / "state.json").read_text(encoding="utf-8"))
            st_doc["blueprint"] = {"revision": bp_obj.get("revision", 1), "artifact_sha256": f"sha256:{hashlib.sha256(bp_yaml.read_bytes()).hexdigest()}",
                                   "projection_sha256": hashlib.sha256(bp_rev.read_bytes()).hexdigest(), "admission": {"status": "pass"}}
            (src / "state.json").write_text(json.dumps(st_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            p_res = _cli(proj_root, "project", "--feature", feature)
            self.assertEqual(0, p_res.returncode, p_res.stdout + p_res.stderr)
            prep = json.loads(_cli(proj_root, "review", "--feature", feature, "--prepare", "--reader", "task", "--json").stdout)
            rep = proj_root / prep["report"]
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(f"content_key: {prep['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n## 第一章首答\n已核。\n", encoding="utf-8")
            sha = hashlib.sha256(rep.read_bytes()).hexdigest()
            recv = _cli(proj_root, "review", "--feature", feature, "--receive", "--task", prep["task"],
                        "--completion", json.dumps({"invocation": f"{feature}-c1", "state": "completed"}),
                        "--receipt", json.dumps({"status": "ok", "report_path": rep.name, "sha256": sha, "blocker_count": 0}),
                        "--executor", "iso-reviewer")
            self.assertEqual(0, recv.returncode, recv.stdout + recv.stderr)
            reg = _cli(proj_root, "publish", "--feature", feature, "--register")
            self.assertEqual(0, reg.returncode, reg.stdout + reg.stderr)
            return feat_root

        # 1. 本地非 AR 单（REQ-DEMO）：story:local 通过；story:submitted 拒判
        _write_schema1_ready(self.root, "REQ-DEMO")
        system = self.root.parent / "system"
        local_ok = observe(self.root, LOCAL, feature="REQ-DEMO", blueprint=None, story_build=STORY_BUILD)
        self.assertTrue(local_ok["reached"], local_ok["missing"])
        (system / "REQ-DEMO").mkdir(parents=True)
        (system / "REQ-DEMO" / "design.md").write_bytes(self.story.read_bytes())
        local_sub = observe(self.root, SUBMITTED, feature="REQ-DEMO", blueprint=None,
                            story_build=STORY_BUILD, system_dir=system)
        self.assertFalse(local_sub["reached"])
        self.assertTrue(any("只有 AR 开头" in m for m in local_sub["missing"]), local_sub["missing"])

        # 2. 系统 AR 单（AR-DEMO）：挂载候选 adapters 走真实审查 → 登记 → archive → observe(story:submitted)
        ar_feat = "AR-DEMO"
        ar_root = Path(self._tmp.name) / "ar-work"
        shared_state.copy_tree(self.root, ar_root)
        link_framework(ar_root)
        shutil.copytree(REPO_ROOT / "test" / "fixtures" / "demo-extension" / "adapters",
                        ar_root / "doc" / "extensions" / "devops" / "adapters", dirs_exist_ok=True)
        (ar_root / "doc" / "features" / "REQ-DEMO").rename(ar_root / "doc" / "features" / ar_feat)
        ar_dir = ar_root / "doc" / "features" / ar_feat
        shutil.rmtree(ar_dir / ".backups", ignore_errors=True)
        shutil.rmtree(ar_dir / "inbox", ignore_errors=True)
        (ar_dir / "AR" / "story-src" / "state.json").unlink(missing_ok=True)
        (ar_dir / "AR" / "story-src" / "materials.json").unlink(missing_ok=True)
        for rel in ("AR/story.md",):
            p = ar_dir / rel
            if p.is_file():
                p.write_text(p.read_text(encoding="utf-8").replace("REQ-DEMO", ar_feat), encoding="utf-8")
        (ar_dir / "AR" / "story-src" / "reviews").mkdir(parents=True, exist_ok=True)
        shutil.rmtree(ar_dir / "AR" / "story-src" / "reviews")
        ar_story = ar_dir / "AR" / "story.md"
        ar_src = ar_dir / "AR" / "story-src"
        ar_design = ar_dir / "blueprint" / "component-blueprint.review.md"
        design_kit.install_blueprint(ar_root, ar_feat, ar_root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs", consume=True, projection=True)
        # Keep SR doc referenced cleanly in materials
        (ar_dir / "SR").mkdir(parents=True, exist_ok=True)
        (ar_dir / "SR" / "design.md").write_text("# AR-DEMO 系统设计\n\n本部件承接甲需求。\n", encoding="utf-8")
        ticket = system / ar_feat
        ticket.mkdir(parents=True, exist_ok=True)
        (ticket / "detail.json").write_text(json.dumps({"reqNo": ar_feat, "type": "AR", "title": "甲需求", "design_reference_required": False}), encoding="utf-8")
        (ticket / "design.md").write_text("# 远端旧正文\n", encoding="utf-8")
        ar_env = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(system)}
        story_js = ar_root / "doc" / "extensions" / "devops" / "adapters" / "scripts" / "story.js"
        subprocess.run(["node", str(story_js), "fetch", ar_feat, "tok-demo", "--project-root", str(ar_root), "--out", str(ar_dir / "inbox" / "fetch-init")], check=True, env=ar_env)
        _write_schema1_ready(ar_root, ar_feat)

        def submitted() -> dict:
            return observe(ar_root, SUBMITTED, feature=ar_feat, blueprint=None,
                           story_build=STORY_BUILD, system_dir=system)

        self.assertIn("publish.json", submitted()["missing"][0])

        def check_sub() -> list[str]:
            return end_target.story_submitted(ar_root, "doc/features", ar_feat, system)

        # 2a. design_reference=False，只交 Story 正文 → 通过
        subprocess.run(["node", str(story_js), "fetch", ar_feat, "tok-demo", "--project-root", str(ar_root), "--out", str(ar_dir / "inbox" / "fetch-a")], check=True, env=ar_env)
        arch0 = _cli(ar_root, "publish", "--feature", ar_feat, "--archive", "--token", "tok-demo", "--json", env=ar_env)
        if arch0.returncode != 0:
            arc_q = json.loads(arch0.stdout)["publish"]
            arc_ans = ar_src / "ans-arc.json"
            arc_ans.write_text(json.dumps({"id": "archive-overwrite", "basis": arc_q["basis"], "choice": "overwrite", "reply": "确认覆盖远端旧正文。"}), encoding="utf-8")
            self.assertEqual(0, _cli(ar_root, "decide", "--feature", ar_feat, "--input", str(arc_ans), env=ar_env).returncode)
            arch1 = _cli(ar_root, "publish", "--feature", ar_feat, "--archive", "--token", "tok-demo", "--json", env=ar_env)
        else:
            arch1 = arch0
        self.assertEqual(0, arch1.returncode, arch1.stdout + arch1.stderr)
        opt_not_sent = submitted()
        self.assertTrue(opt_not_sent["reached"], opt_not_sent["missing"])

        # 2b. 系统声明必交（design_reference=True）但 publish.json 不含附件 → 拒判
        fetched_p = ar_src / "fetched.json"
        saved_fetched = fetched_p.read_bytes()
        req_true = json.loads(saved_fetched.decode("utf-8"))
        req_true["delivery_requirements"] = {"design_reference": True}
        fetched_p.write_text(json.dumps(req_true), encoding="utf-8")
        req_missing = check_sub()
        self.assertTrue(any("要求设计参考附件" in m for m in req_missing), req_missing)

        # 2c. 缺/坏/非对象/非布尔 fetched.json → 均拒判
        fetched_p.unlink()
        self.assertTrue(any("fetched.json" in m for m in check_sub()))
        fetched_p.write_text("{bad-json", encoding="utf-8")
        self.assertTrue(any("fetched.json" in m for m in check_sub()))
        for raw_non_obj in ("null", "[]", '"str"', "123"):
            fetched_p.write_text(raw_non_obj, encoding="utf-8")
            self.assertTrue(any("顶层不是 JSON 对象" in m for m in check_sub()))
        for bad_flag in ("true", "false", 1, None):
            d_bad = json.loads(saved_fetched.decode("utf-8"))
            d_bad["delivery_requirements"] = {"design_reference": bad_flag}
            fetched_p.write_text(json.dumps(d_bad), encoding="utf-8")
            self.assertTrue(any("布尔交付要求声明" in m for m in check_sub()))
        fetched_p.write_bytes(saved_fetched)

        # 2d. 要求交付设计参考附件并再归档 → 核远端附件空/旧/匹配与幂等
        (ticket / "detail.json").write_text(json.dumps({"reqNo": ar_feat, "type": "AR", "title": "甲需求", "design_reference_required": True}), encoding="utf-8")
        subprocess.run(["node", str(story_js), "fetch", ar_feat, "tok-demo", "--project-root", str(ar_root), "--out", str(ar_dir / "inbox" / "fetch-b")], check=True, env=ar_env)
        arch2 = _cli(ar_root, "publish", "--feature", ar_feat, "--archive", "--token", "tok-demo", "--json", env=ar_env)
        self.assertEqual(0, arch2.returncode, arch2.stdout + arch2.stderr)
        attachment = ticket / "attachments" / "design-review.md"
        for stale, why in ((b"", "空附件"), ("上一版\n".encode("utf-8"), "旧附件")):
            attachment.write_bytes(stale)
            self.assertTrue(any("设计参考" in m for m in check_sub()), f"{why}被当成送到了")
        attachment.write_bytes(ar_design.read_bytes())

        def ar_snapshot() -> dict[str, bytes]:
            doc_dir = ar_root / "doc"
            return {**{p.relative_to(doc_dir).as_posix(): p.read_bytes() for p in doc_dir.rglob("*") if p.is_file()},
                    **{f"system/{p.relative_to(system).as_posix()}": p.read_bytes() for p in system.rglob("*") if p.is_file()}}

        before = ar_snapshot()
        for _ in range(2):
            reached = submitted()
            self.assertTrue(reached["reached"], reached["missing"])
        self.assertEqual({"ok": True, "kind": "submitted"}, reached["delivery"])
        self.assertEqual(before, ar_snapshot(), "重复观察写了文件")

        # 2e. 远端正文陈旧 / 本地设计参考陈旧 → 拒判
        (ticket / "design.md").write_bytes(ar_story.read_bytes() + "系统上被改过。\n".encode("utf-8"))
        self.assertTrue(check_sub(), "系统上的正文不是当前这一版")
        (ticket / "design.md").write_bytes(ar_story.read_bytes())

        ar_design.write_bytes(ar_design.read_bytes() + "归档之后改的一句。\n".encode("utf-8"))
        attachment.write_bytes(ar_design.read_bytes())
        missing = end_target.story_submitted(ar_root, "doc/features", ar_feat, system)
        self.assertTrue(any("设计参考" in m for m in missing), missing)
        self.assertFalse(any("Story" in m for m in missing), missing)


class TheStoryEndDeliveryObserveTests(TheStoryIsReviewedRegisteredAndDeliveredCase):
    def tree(self) -> dict[str, bytes]:
        doc = self.root / "doc"
        return {p.relative_to(doc).as_posix(): p.read_bytes() for p in doc.rglob("*") if p.is_file()}

    def _schema1_ready(self) -> Path:
        from ext_workspace import DEV_EXT as _DEV_EXT  # noqa: PLC0415
        shutil.copytree(_DEV_EXT / "base", self.root / "doc/extensions/devops/base", dirs_exist_ok=True)
        cli = self.root / STORY_BUILD
        src = self.root / "doc" / "features" / "REQ-DEMO" / "AR" / "story-src"
        (src / "story-flow.json").unlink(missing_ok=True)
        (src / "story-template.md").unlink(missing_ok=True)
        (src / "materials.json").unlink(missing_ok=True)
        (src / "state.json").unlink(missing_ok=True)
        shutil.rmtree(self.root / "doc" / "features" / "REQ-DEMO" / ".backups", ignore_errors=True)
        inbox = self.root / "doc" / "features" / "REQ-DEMO" / "inbox"
        (inbox / "RR").mkdir(parents=True, exist_ok=True)
        (inbox / "RR" / "prd.md").write_text("# PRD\n\n观测测试。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
        for args in (["next"], ["import"], ["next"]):
            subprocess.run(["node", str(cli), *args, "--feature", "REQ-DEMO", "--project-root", str(self.root)], check=True, capture_output=True)
        mat = json.loads((src / "materials.json").read_text(encoding="utf-8"))
        story_p = self.root / "doc" / "features" / "REQ-DEMO" / "AR" / "story.md"
        st_raw_txt = story_p.read_text(encoding="utf-8")
        head_tbl = st_raw_txt[:st_raw_txt.rindex("|---|---|---|") + len("|---|---|---|")] + "\n"
        rows_tbl = "".join(
            f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 观测测试 |\n"
            for it in mat["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
        )
        story_p.write_text(head_tbl + rows_tbl, encoding="utf-8")
        st = json.loads(subprocess.check_output(["node", str(cli), "status", "--feature", "REQ-DEMO", "--project-root", str(self.root), "--json"], text=True))
        (src / "ans.json").write_text(json.dumps({"id": st["question"], "basis": st["basis"], "choice": "confirm_scope", "reply": "确认。"}), encoding="utf-8")
        subprocess.run(["node", str(cli), "decide", "--feature", "REQ-DEMO", "--input", str(src / "ans.json"), "--project-root", str(self.root)], check=True, capture_output=True)
        bp_yaml = self.root / "doc/features/REQ-DEMO/blueprint/component-blueprint.yaml"
        bp_rev = self.root / "doc/features/REQ-DEMO/blueprint/component-blueprint.review.md"
        sd = json.loads((src / "state.json").read_text(encoding="utf-8"))
        sd["blueprint"] = {"revision": yaml.safe_load(bp_yaml.read_text(encoding="utf-8")).get("revision", 1), "artifact_sha256": f"sha256:{hashlib.sha256(bp_yaml.read_bytes()).hexdigest()}",
                           "projection_sha256": hashlib.sha256(bp_rev.read_bytes()).hexdigest(), "admission": {"status": "pass"}}
        (src / "state.json").write_text(json.dumps(sd, ensure_ascii=False, indent=2), encoding="utf-8")
        subprocess.run(["node", str(cli), "project", "--feature", "REQ-DEMO", "--project-root", str(self.root)], check=True, capture_output=True)
        prep = json.loads(subprocess.check_output(["node", str(cli), "review", "--feature", "REQ-DEMO", "--prepare", "--reader", "task", "--project-root", str(self.root), "--json"], text=True))
        rep = self.root / prep["report"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep.write_text(f"content_key: {prep['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n## 第一章首答\n已核。\n", encoding="utf-8")
        sha = hashlib.sha256(rep.read_bytes()).hexdigest()
        subprocess.run(["node", str(cli), "review", "--feature", "REQ-DEMO", "--receive", "--task", prep["task"],
                        "--completion", json.dumps({"invocation": "obs-c1", "state": "completed"}),
                        "--receipt", json.dumps({"status": "ok", "report_path": rep.name, "sha256": sha, "blocker_count": 0}),
                        "--executor", "obs-reviewer", "--project-root", str(self.root)], check=True, capture_output=True)
        subprocess.run(["node", str(cli), "publish", "--feature", "REQ-DEMO", "--register", "--project-root", str(self.root)], check=True, capture_output=True)
        return rep

    def test_observing_writes_nothing(self) -> None:
        """观测只读已验证的审查结论：登记前未交付，登记后前后整棵 doc/ 逐字节不变；改了正文之后只读地说待同步，不重写报告。"""
        unreg = observe(self.root, LOCAL, feature="REQ-DEMO", blueprint=None, story_build=STORY_BUILD)
        self.assertFalse(unreg["reached"])
        self.assertTrue(any("state.json" in m or "登记" in m for m in unreg["missing"]), unreg["missing"])
        self._schema1_ready()
        before = self.tree()
        ok = observe(self.root, LOCAL, feature="REQ-DEMO", blueprint=None, story_build=STORY_BUILD)
        self.assertTrue(ok["reached"], ok["missing"])
        self.assertEqual({"ok": True, "kind": "local"}, ok["delivery"])
        self.assertEqual(before, self.tree(), "终点观测改了被测工程的文件")
        self.story.write_bytes(self.story.read_bytes() + "登记之后改的一句。\n".encode("utf-8"))
        edited = self.tree()
        moved = observe(self.root, LOCAL, feature="REQ-DEMO", blueprint=None, story_build=STORY_BUILD)
        self.assertFalse(moved["reached"])
        self.assertEqual(edited, self.tree(), "正文变了之后观测重写了报告")

    def test_a_reply_broken_after_registration_is_not_delivered(self) -> None:
        """登记之后回复被改：交付门（check --deliver）重算报告摘要，照实拦下，不沿用登记时的通过。"""
        original = self._schema1_ready()
        original.write_text(original.read_text(encoding="utf-8").replace("conclusion: pass", "conclusion: 通过"), encoding="utf-8")
        facts = observe(self.root, LOCAL, feature="REQ-DEMO", blueprint=None, story_build=STORY_BUILD)
        self.assertFalse(facts["reached"])


def physical_framework(root: Path) -> None:
    """物理隔离的 Framework 副本（仅 `harness/node_modules` 接联接，`state`/`reports` 独立）：
    `goal-mode-entry` 内部运行 harness 时会沿脚本真实路径反推工程根，联接 `scripts/` 会跳到共享缓存。"""
    fw = design_fixture.framework_under_test()
    dest = root / "framework"
    if dest.is_symlink() or design_fixture._is_junction(dest):
        os.rmdir(dest)
    elif dest.exists():
        shutil.rmtree(dest)

    def skip(directory: str, names: list[str]) -> set[str]:
        if Path(directory) == fw / "harness":
            return {"node_modules", "state", "reports"}.intersection(names)
        return {".git", "__pycache__"}.intersection(names)

    shutil.copytree(fw, dest, ignore=skip)
    design_fixture._link_dir(fw / "harness" / "node_modules", dest / "harness" / "node_modules")
    for name in ("state", "reports"):
        (dest / "harness" / name).mkdir(parents=True, exist_ok=True)


# S23 C11：已退出纯字面顺序锁死类 TheAuthorPromptDistinguishesThreeFrozenStates（冻结三态与修订转交由下方真实 900c 运行类 TheFrozenRequestRecoversAndObserverTracksPerUnitAuthority 承接）。


#: 原生 900c 修订链与绑定直接反例探针（只读，不修改原现场）
S08_NATIVE_CONTROLS = """
import * as fs from 'node:fs';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, feature, runDir] = process.argv.slice(1);
const access = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
const native = access.loadNative(root);
const { loadScopeRevisions } = native.module('scripts/utils/goal-run-creation.ts');
const { assertRevisionKeepsRequiredObligations } = native.module('scripts/utils/execution-scope.ts');
const cap = native.module('scripts/utils/capability-resolution.ts');
const manifest = JSON.parse(fs.readFileSync(path.join(runDir, 'manifest.json'), 'utf8'));
const events = fs.readFileSync(path.join(runDir, 'events.jsonl'), 'utf8').trim().split(/\\r?\\n/).map(JSON.parse);
const birth = manifest.execution_scope;
const ctx = { projectRoot: root, feature, runId: manifest.run_id, frameworkRoot: native.frameworkRoot };
const revOut = {};
function check(tag, fn) {
  try { revOut[tag] = { ok: true, value: fn() ?? null }; } catch (e) { revOut[tag] = { ok: false, error: String(e?.message ?? e) }; }
}
function variant(mut) {
  const es = structuredClone(events);
  mut(es.find(e => e.type === 'scope_revised'));
  return loadScopeRevisions(es, birth, ctx).length;
}
check('control', () => loadScopeRevisions(events, birth, ctx).length);
check('wrong_previous_fingerprint', () => variant(e => { e.previous_scope_fingerprint = '0'.repeat(64); }));
check('changed_requested_results', () => variant(e => { e.execution_scope.requested_results = ['改成完整实现并发布']; }));
check('lost_required_obligation', () => {
  const next = structuredClone(events.find(e => e.type === 'scope_revised').execution_scope);
  next.obligations = next.obligations.filter(o => o.id !== 'acceptance-context:candidate');
  return assertRevisionKeepsRequiredObligations(birth, next);
});
const scope = events.find(e => e.type === 'scope_revised').execution_scope;
const acc = scope.obligations.find(o => o.kind === 'acceptance-context');
const binding = acc.satisfied_by.find(s => s.input_id);
const opt = { projectRoot: root, frameworkRoot: native.frameworkRoot, feature, phase: acc.owner_phase, track: 'full', goalRunId: manifest.run_id };
const bindOut = {};
function checkBind(tag, b) {
  try { bindOut[tag] = { ok: true, hasValue: cap.readBoundInput(opt, b) != null }; }
  catch (e) { bindOut[tag] = { ok: false, error: String(e?.message ?? e) }; }
}
checkBind('valid', binding);
const prevManifest = JSON.parse(fs.readFileSync(path.join(path.dirname(runDir), manifest.successor_of, 'manifest.json'), 'utf8'));
const oldBinding = prevManifest.execution_scope.obligations.find(o => o.kind === 'acceptance-context').satisfied_by.find(s => s.input_id);
checkBind('obsolete_pre_revision_acceptance', oldBinding);
const foreign = structuredClone(binding); foreign.source = { kind: 'derive', provider_id: 'not-installed-provider' };
checkBind('foreign_provider', foreign);
const unrelated = structuredClone(binding); unrelated.dependencies[0].path = path.join(root, 'doc', 'requirements', 'unrelated-requirement.txt');
checkBind('unrelated_file', unrelated);
process.stdout.write(JSON.stringify({ revisions: revOut, bindings: bindOut }));
"""


def _s08_baseline_tree() -> Path:
    """S08 共享基线工作区：蓝图、CU 与 EXPLORED 就位（含 `.cached_draft`）。"""
    import textwrap  # noqa: PLC0415
    import test_cu_knowledge_chain as chain  # noqa: PLC0415
    base_key = shared_state.digest(
        REPO_ROOT / "demo" / "doc" / "module-catalog.yaml",
        *(REPO_ROOT / "demo" / r for r in EXPLORED),
        *shared_state.COMMON, Path(__file__), shared_state.framework_version(), "bp-s08-baseline",
    )

    def build_baseline(out: Path) -> None:
        r = make_project(root=out)
        u = r / "doc" / "features" / BLUEPRINT / UNIT
        bp = u.parent / "blueprint" / "component-blueprint.yaml"
        cu_path = u / "change-unit.yaml"
        (r / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")
        src = r / REQUIREMENT
        old_src = src.read_bytes()
        old_bp = bp.read_bytes()
        src.write_bytes(old_src + "\n本次交付止于可读实现方案。服务暂不可用时保留最近一次成功的余额，同时显示该次更新时间；不得将它标为新鲜数据。\n".encode("utf-8"))
        sha_fn = lambda b: "sha256:" + hashlib.sha256(b).hexdigest()  # noqa: E731
        old_ref = yaml.safe_load(old_bp.decode("utf-8"))["discovery"]["inputs"]["current_scope_items"][0]["source_sha256"]
        bp.write_bytes(old_bp.decode("utf-8").replace(old_ref, sha_fn(src.read_bytes())).encode("utf-8"))
        cu_path.write_bytes(cu_path.read_bytes().replace(sha_fn(old_bp).encode(), sha_fn(bp.read_bytes()).encode()))
        (r / ".cached_draft").write_text(textwrap.dedent(chain.design(r, True, pattern="none", nested=False)), encoding="utf-8")
        design_fixture.render_projection(r, BLUEPRINT, r / "doc/extensions/devops/base/hooks/shared/framework-access.mjs")
        for rel in EXPLORED:
            (r / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "demo" / rel, r / rel)
        fw = r / "framework"
        if fw.is_symlink() or fw.is_dir():
            try:
                fw.unlink()
            except OSError:
                shutil.rmtree(fw, ignore_errors=True)

    return shared_state.shared_tree("bp-s08-baseline", base_key, build_baseline)


def _revise_s08_design(proj: Path, *, check_readiness: bool = True) -> tuple[subprocess.CompletedProcess, subprocess.CompletedProcess | None]:
    """设计 owner 修订蓝图共同验收、登记质询、重渲投影并修订 CU。"""
    sha = lambda b: "sha256:" + hashlib.sha256(b).hexdigest()  # noqa: E731
    p_unit = proj / "doc" / "features" / BLUEPRINT / UNIT
    p_bp = p_unit.parent / "blueprint" / "component-blueprint.yaml"
    p_cu = p_unit / "change-unit.yaml"
    before_txt = p_bp.read_text(encoding="utf-8")
    bcu = p_cu.read_bytes()
    u_doc = yaml.safe_load(bcu)
    base_rev = u_doc["component_blueprint_ref"]["revision"]
    new_rev = base_rev + 1
    needle = "expected_result: 账户卡片展示最新余额"
    assert before_txt.count(needle) == 1
    p_bp.write_bytes(before_txt.replace(f"revision: {base_rev}", f"revision: {new_rev}", 1)
                     .replace(needle, needle + "；服务暂不可用时保留上次余额并显示其更新时间。").encode("utf-8"))
    changed = yaml.safe_load(p_bp.read_bytes())
    q = next(i for i in changed["review_summary"]["questioning"]["items"] if i["scope_ref"] == "view:logical")
    q.update(question="返回首页但余额服务暂不可用时，本期界面的余额和更新时间有什么依据？",
             answer="原始需求要求保留最后成功的余额并标示该次时间。已补验收；不得把旧值显示为刚刚刷新。",
             evidence_refs=[REQUIREMENT])
    p_bp.write_text(yaml.safe_dump(changed, allow_unicode=True, sort_keys=False), encoding="utf-8")
    if check_readiness:
        bp_check = native_cli(proj, "scripts/check-component-blueprint.ts", "--project-root", str(proj),
                              "--blueprint", BLUEPRINT, "--json")
        assert bp_check.returncode == 0, bp_check.stdout[-800:]
    design_fixture.render_projection(proj, BLUEPRINT, proj / "doc/extensions/devops/base/hooks/shared/framework-access.mjs")
    expected = {k: u_doc[k] for k in ("artifact", "component_id", "blueprint_id", "change_unit_id", "revision")}
    expected["artifact_sha256"] = sha(bcu)
    for ref in [u_doc["component_blueprint_ref"], *u_doc["design_refs"],
                *[m["design_ref"] for m in u_doc.get("touches", []) if "design_ref" in m]]:
        ref.update(revision=new_rev, artifact_sha256=sha(p_bp.read_bytes()))
    rev_proc = subprocess.run(
        ["node", str(proj / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"),
         "--action", "change-unit-revise", "--project-root", str(proj), "--blueprint", BLUEPRINT],
        input=json.dumps([{"expectedRef": expected,
                           "candidate": {"providerId": u_doc["provenance"]["extraction_method"], "artifact": u_doc}}],
                         default=lambda x: x.isoformat()),
        capture_output=True, text=True, encoding="utf-8", timeout=120)
    ready_proc = (native_cli(proj, "scripts/check-change-unit.ts", "--project-root", str(proj),
                             "--blueprint", BLUEPRINT, "--readiness", "--json")
                  if check_readiness else None)
    return rev_proc, ready_proc


class PostRevisionTransferRejectedTests(unittest.TestCase):
    """S08 独立负例：未提前转交、蓝图修订后才事后尝试 `--prepare-run` 转交被原生旧 binding 拒绝（零 harness-runner）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls._tmp.name) / "post_transfer"
        shared_state.copy_tree(_s08_baseline_tree(), root)
        (root / ".cached_draft").unlink(missing_ok=True)
        physical_framework(root)
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(root), "add", "doc/features", "doc/requirements",
                        "framework.config.json", "framework.local.json"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(root), "-c", "user.name=fixture", "-c", "user.email=fixture@local",
                        "commit", "-qm", "design baseline"], check=True, capture_output=True)
        entry = "scripts/goal-mode-entry.ts"
        ad = ["--adapter", "codex", "--run-mode", "attended"]
        req = ["--requirement-file", REQUIREMENT]
        scope = native_cli(root, entry, "--project-root", str(root), "--feature", CU, "--prepare-scope",
                           "--completion-target", "request", "--requested-phases", "spec,plan",
                           "--requested-results", "spec.md", "--requested-results", "plan.md", *req)
        assert scope.returncode == 0, scope.stdout[-800:] + scope.stderr[-400:]
        fr = subprocess.run(["node", "--input-type=module", "-e", FREEZE, str(root), CU],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        assert fr.returncode == 0, fr.stderr[-800:]
        rev_proc, _ = _revise_s08_design(root, check_readiness=False)
        assert rev_proc.returncode == 0, rev_proc.stderr + rev_proc.stdout
        cls.post_transfer = native_cli(root, entry, "--project-root", str(root), "--feature", CU,
                                       "--prepare-run", *ad, *req)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_post_revision_transfer_is_rejected(self) -> None:
        self.assertNotEqual(0, self.post_transfer.returncode, "修订后事后转交不应绕过旧 binding 检查")


class TheFrozenRequestRecoversAndObserverTracksPerUnitAuthority(unittest.TestCase):
    """S08 正式 900c 完整原生恢复组合、受控中断恢复、观察器逐 CU 权威与篡改/绑定反例：
    1. 独立冻结后先转 attended、设计 owner 修订共同验收并过质询/准入/CU 就绪、原授权有 Plan 义务时用 `--supersede`
       取得 `continuation=successor`，执行 Plan 与真实 harness/receipt，消费 1 笔 `scope_revised`；
    2. 在 `scope_revised` 落盘且 `run_end` 未写时受控终止本地桥接进程，新进程沿同一后继 `--next` 恢复到
       `CHAIN_SLICE_COMPLETED`，无重复作者调用、无 Feature completion；
    3. `observe_target.mjs` 不传 `MAISON_GOAL_RUN_ID` 逐 CU 读出 `Spec: reused`、`Plan: closed/fresh`，
       拒绝旧 summary/错 run_id 串用、回执破坏、失效转交身份，也不被全局 `MAISON_GOAL_RUN_ID` 覆盖别的 CU；
    4. 错误前序指纹、改写请求结果、删除必需义务、过期 acceptance 绑定均被原生拒绝（修订后事后转交见 `PostRevisionTransferRejectedTests`）。"""

    @classmethod
    def setUpClass(cls) -> None:
        import time  # noqa: PLC0415
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls._tmp.name) / "p"
        shared_state.copy_tree(_s08_baseline_tree(), root)
        draft_p = root / ".cached_draft"
        draft = draft_p.read_text(encoding="utf-8")
        draft_p.unlink()
        physical_framework(root)
        unit = cls.unit = root / "doc" / "features" / BLUEPRINT / UNIT
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(root), "add", "doc/features", "doc/requirements",
                        "framework.config.json", "framework.local.json"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(root), "-c", "user.name=fixture", "-c", "user.email=fixture@local",
                        "commit", "-qm", "design baseline"], check=True, capture_output=True)

        entry = "scripts/goal-mode-entry.ts"
        ad = ["--adapter", "codex", "--run-mode", "attended"]
        req = ["--requirement-file", REQUIREMENT]
        # 1) 独立冻结
        scope = native_cli(root, entry, "--project-root", str(root), "--feature", CU, "--prepare-scope",
                           "--completion-target", "request", "--requested-phases", "spec,plan",
                           "--requested-results", "spec.md", "--requested-results", "plan.md", *req)
        assert scope.returncode == 0, scope.stdout[-800:] + scope.stderr[-400:]
        fr = subprocess.run(["node", "--input-type=module", "-e", FREEZE, str(root), CU],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        assert fr.returncode == 0, fr.stderr[-800:]
        assert (unit / "execution-scope.json").is_file()

        # 2) 改前转交 attended，保留 source run ID
        birth = native_cli(root, entry, "--project-root", str(root), "--feature", CU, "--prepare-run", *ad, *req)
        assert birth.returncode == 0, birth.stdout[-800:] + birth.stderr[-400:]
        cls.source_run_id = json.loads(birth.stdout)["run_id"]
        cls.birth_manifest = json.loads((unit / "goal-runs" / cls.source_run_id / "manifest.json").read_text(encoding="utf-8"))

        # 3) 设计 owner 修订蓝图、登记质询、校验准入与 CU 修订/就绪
        cls.rev_proc, cls.ready_proc = _revise_s08_design(root, check_readiness=True)
        assert cls.rev_proc.returncode == 0 and cls.ready_proc is not None and cls.ready_proc.returncode == 0, (
            cls.rev_proc.stderr + cls.rev_proc.stdout)

        # 4) 保全旧阶段输入并按新权威重新准备
        for fname in ("acceptance.yaml", "contracts.yaml"):
            asset = unit / fname
            if asset.exists():
                asset.rename(unit / f"before-{fname}")
        for phase in ("spec", "plan"):
            prep = native_cli(root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root),
                              "--framework-root", str(root / "framework"), "--feature", CU, "--phase", phase)
            assert prep.returncode == 0, prep.stdout[-600:]

        # 5) 后继出生（--supersede）
        sup = native_cli(root, entry, "--project-root", str(root), "--feature", CU,
                         "--prepare-run", "--supersede", cls.source_run_id, *ad, *req)
        assert sup.returncode == 0, sup.stdout[-800:] + sup.stderr[-400:]
        cls.supersede_out = json.loads(sup.stdout)
        cls.successor_id = cls.supersede_out["run_id"]
        cls.successor_manifest = json.loads((unit / "goal-runs" / cls.successor_id / "manifest.json").read_text(encoding="utf-8"))

        # 6) 写 Plan 作者产物 + 拿 --next 签发的身份跑 harness / stand-in verifier / check-receipt
        contracts_file = unit / "contracts.yaml"
        if not contracts_file.exists():
            contracts_file.write_text(
                yaml.safe_dump(yaml.safe_load(draft)["contracts"], allow_unicode=True, sort_keys=False),
                encoding="utf-8")
        APlanClosesThroughTheNativeRequest.author(root, unit)
        TheStoryToPlanTargetAggregatesPlanAndStory.write_plan_md(unit)
        facts_md = unit / "context" / "facts.md"
        facts_md.write_text(re.sub(r"(?m)^frozen_scope_fingerprint: [^\n]+$", f"run_id: {cls.successor_id}",
                                   facts_md.read_text(encoding="utf-8")), encoding="utf-8")
        next_args = ["--project-root", str(root), "--feature", CU, *ad, "--run-id", cls.successor_id, "--next"]
        first_next = native_cli(root, entry, *next_args)
        assert first_next.returncode == 0, first_next.stdout[-800:]
        next_doc = json.loads(first_next.stdout)
        req_path = next_doc["request"]["path"]
        ctx = json.loads(Path(req_path).read_text(encoding="utf-8"))["context"]
        owner = ctx["owner"]
        extra = ["--goal-run-id", cls.successor_id, "--goal-attempt-id", ctx["attemptId"],
                 "--goal-owner-id", owner["owner_id"], "--goal-owner-epoch", str(owner["epoch"])]
        h_proc = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--feature", CU, "--phase", "plan", *extra)
        summ = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        assert summ.get("verifier_request"), h_proc.stdout[-1500:] + h_proc.stderr[-600:]
        vreq = json.loads((root / summ["verifier_request"]).read_text(encoding="utf-8"))
        vrep = APlanClosesThroughTheNativeRequest.stand_in((root / vreq["prompt_path"]).read_text(encoding="utf-8"),
                                                           vreq["subject_id"])
        (root / summ["verifier_report"]).write_text(vrep, encoding="utf-8")
        rec_proc = native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "plan", *extra)
        assert rec_proc.returncode == 0, rec_proc.stdout[-1500:]

        # 7) 回报作者结果并在观测到 scope_revised 且 run_end 未写时受控中断桥接进程，随后新进程 --next 恢复
        reply = {"phase": ctx["phase"], "status": "passed",
                 "details": "隔离作者已写入修订后的方案契约；阶段与整项结果由原生 harness、receipt 与 runtime 决定。"}
        journal = unit / "goal-runs" / cls.successor_id / "events.jsonl"
        env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
        report_cmd = ["node", "-r", "ts-node/register/transpile-only", entry,
                      "--project-root", str(root), "--feature", CU, *ad, "--run-id", cls.successor_id,
                      "--request", req_path, "--report-result", json.dumps(reply, ensure_ascii=False)]
        child = subprocess.Popen(report_cmd, cwd=root / "framework" / "harness",
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        killed = False
        start = time.monotonic()
        while child.poll() is None:
            lines = journal.read_bytes().splitlines() if journal.exists() else []
            if any(b'"type":"scope_revised"' in line.replace(b" ", b"") for line in lines):
                if any(b'"type":"run_end"' in line.replace(b" ", b"") for line in lines):
                    break
                child.kill()
                child.wait(timeout=15)
                killed = True
                break
            if time.monotonic() - start > 120:
                child.kill()
                child.wait(timeout=15)
                break
            time.sleep(0.005)
        child.wait(timeout=120)
        if child.stdout:
            child.stdout.close()
        cls.killed_after_revision = killed
        cls.interrupt_exit_code = child.returncode
        cls.interrupt_outcome = "interrupted" if killed else "completed_without_window"
        cls.events_at_interrupt = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines() if line.strip()]
        cls.resume_next = native_cli(root, entry, *next_args)
        assert cls.resume_next.returncode == 0, cls.resume_next.stdout[-800:] + cls.resume_next.stderr[-400:]
        cls.final_events = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines() if line.strip()]
        cls.final_summary = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_successor_rebinds_and_recovers_after_interruption_without_feature_completion(self) -> None:
        self.assertEqual("successor", self.supersede_out.get("continuation"))
        self.assertEqual(self.source_run_id, self.successor_manifest.get("successor_of"))
        birth_scope = self.birth_manifest["execution_scope"]
        succ_scope = self.successor_manifest["execution_scope"]
        self.assertEqual(birth_scope["completion_target"], succ_scope["completion_target"])
        self.assertEqual(birth_scope["requested_results"], succ_scope["requested_results"])
        birth_req = {o["id"] for o in birth_scope["obligations"] if o["applicability"] == "required"}
        succ_req = {o["id"] for o in succ_scope["obligations"] if o["applicability"] == "required"}
        self.assertTrue(birth_req.issubset(succ_req), "后继丢失原必需义务")
        # S30/R3：中断取证无条件核验，普通退出不得签中断恢复
        self.assertEqual("interrupted", self.interrupt_outcome,
                         "原桥接进程正常退出未截到 scope_revised 后、run_end 前窗口，按普通完成计，不得签中断恢复")
        self.assertNotEqual(0, self.interrupt_exit_code, "原桥接进程未被终止")
        self.assertEqual(1, sum(1 for e in self.events_at_interrupt if e.get("type") == "scope_revised"),
                         "中断前 journal 须已有 1 笔 scope_revised")
        self.assertFalse(any(e.get("type") == "run_end" for e in self.events_at_interrupt),
                         "中断前 journal 已出现 run_end，不是中断恢复")
        # 恢复后保留原 journal 前缀、经新进程 resume 收口唯一终局、无重复作者调用或 Feature completion
        self.assertEqual(self.events_at_interrupt, self.final_events[:len(self.events_at_interrupt)],
                         "恢复后 journal 改写了中断前原事件")
        tail_types = [e.get("type") for e in self.final_events[len(self.events_at_interrupt):]]
        self.assertIn("resume", tail_types, "恢复后 journal 缺少 resume 事件")
        self.assertEqual(1, sum(1 for e in self.final_events if e.get("type") == "scope_revised"))
        self.assertEqual(1, sum(1 for e in self.final_events if e.get("type") == "agent_invoke_start"),
                         "中断恢复后重复调用了作者")
        self.assertEqual([("plan", "PASS")], [(e["phase"], e["verdict"]) for e in self.final_events if e.get("type") == "phase_verdict"])
        self.assertEqual([("run_end", "CHAIN_SLICE_COMPLETED")],
                         [(e["type"], e.get("status")) for e in self.final_events if e.get("type") == "run_end"])
        self.assertEqual(("PASS", "closed", self.successor_id, "passed"),
                         (self.final_summary["verdict"], self.final_summary["closure_status"],
                          self.final_summary["run_id"], self.final_summary.get("receipt_status")))
        self.assertEqual([], list(self.unit.glob("*feature-completion*")))

    def test_observer_tracks_transferred_cu_without_env_and_rejects_identity_mismatch(self) -> None:
        # 1) 不带 MAISON_GOAL_RUN_ID：逐 CU 读当前转交权威，Spec reused、Plan closed/fresh
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MAISON_GOAL_RUN_ID", None)
            facts = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
        self.assertTrue(facts["reached"], facts["missing"])
        phases = facts["units"][0]["phases"]
        self.assertEqual("reused", phases["spec"]["state"])
        self.assertEqual("closed", phases["plan"]["state"])
        self.assertEqual("executed", phases["plan"]["native"]["kind"])
        self.assertEqual("fresh", phases["plan"]["native"]["freshness"]["verdict"])

        # 1b) S30/R2：phase-completion-receipt.md 是提交后的尽力人读投影——保留 / 清空 / 移走均判同一已执行 Plan 到达
        receipt_md = self.unit / "plan" / "phase-completion-receipt.md"
        kept_receipt_md = receipt_md.read_bytes()
        try:
            for tag, action in (("清空人读投影", lambda p: p.write_bytes(b"")),
                                ("移走人读投影", lambda p: p.unlink())):
                with self.subTest(tag):
                    action(receipt_md)
                    got = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
                    self.assertTrue(got["reached"], f"{tag} 不应使已正式收口的 Plan 变未到达：{got['missing']}")
                    self.assertEqual(("reused", "closed", "fresh"),
                                     (got["units"][0]["phases"]["spec"]["state"],
                                      got["units"][0]["phases"]["plan"]["state"],
                                      got["units"][0]["phases"]["plan"]["native"]["freshness"]["verdict"]))
                    receipt_md.write_bytes(kept_receipt_md)
        finally:
            receipt_md.write_bytes(kept_receipt_md)

        # 2) 全局 MAISON_GOAL_RUN_ID 指向其他 CU 的 run 时，不覆盖本 CU 自身转交权威
        with mock.patch.dict(os.environ, {"MAISON_GOAL_RUN_ID": "other-cu-run-999"}):
            isolated = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
        self.assertTrue(isolated["reached"], isolated["missing"])

        # 3) 反例：旧 summary / 错 run_id 串用 / 正式收口失败 → 生产 end_target.observe 拒绝到达
        summ_path = self.unit / "plan" / "reports" / "summary.json"
        kept_summ = summ_path.read_bytes()
        try:
            for tag, mutate in (
                ("上一代 run_id 串用", lambda d: d.__setitem__("run_id", self.source_run_id)),
                ("无 run_id 旧 summary 串用", lambda d: d.pop("run_id", None)),
                ("receipt_status 非 passed", lambda d: d.__setitem__("receipt_status", "failed")),
                ("closure_status 非 closed", lambda d: d.__setitem__("closure_status", "open")),
            ):
                with self.subTest(tag):
                    doc = json.loads(kept_summ.decode("utf-8"))
                    mutate(doc)
                    summ_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
                    bad = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
                    self.assertFalse(bad["reached"], f"{tag} 被误判到达")
        finally:
            summ_path.write_bytes(kept_summ)

        # 3b) S30/R2：正式物证过期（context/facts.md 被改或 phase-evidence-manifest.json 缺失）→ 不可到达
        facts_md_path = self.unit / "context" / "facts.md"
        kept_facts_md = facts_md_path.read_bytes()
        manifest_path = self.unit / "plan" / "reports" / "phase-evidence-manifest.json"
        kept_manifest = manifest_path.read_bytes()
        try:
            facts_md_path.write_bytes(kept_facts_md + b"\n- mutated after closure\n")
            stale = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
            self.assertFalse(stale["reached"], "阶段产物变化后物证应过期")
            self.assertTrue(any("不再新鲜" in m for m in stale["missing"]), stale["missing"])
            facts_md_path.write_bytes(kept_facts_md)
            manifest_path.unlink()
            missing_m = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
            self.assertFalse(missing_m["reached"], "正式物证清单缺失后不应判到达")
            self.assertTrue(any("不再新鲜" in m for m in missing_m["missing"]), missing_m["missing"])
        finally:
            facts_md_path.write_bytes(kept_facts_md)
            manifest_path.write_bytes(kept_manifest)

        # 4) 反例：失效转交身份（指向不存在的 run）→ scope 报 invalid，不从目录名猜最新
        scope_path = self.unit / "execution-scope.json"
        kept_scope = scope_path.read_bytes()
        try:
            doc = json.loads(kept_scope.decode("utf-8"))
            doc["transfers"][-1]["run_id"] = "20990101T000000Z-missing"
            scope_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            bad = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
            self.assertFalse(bad["reached"])
            self.assertTrue(any("执行范围读不出" in m for m in bad["missing"]), bad["missing"])
        finally:
            scope_path.write_bytes(kept_scope)

    def test_tampered_revisions_or_bindings_are_rejected(self) -> None:
        # 原生修订链与绑定直接反例
        run_dir = self.unit / "goal-runs" / self.successor_id
        proc = subprocess.run(["node", "--input-type=module", "-e", S08_NATIVE_CONTROLS,
                               str(self.root), CU, str(run_dir)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        got = json.loads(proc.stdout)
        self.assertEqual({"ok": True, "value": 1}, got["revisions"]["control"])
        for neg in ("wrong_previous_fingerprint", "changed_requested_results", "lost_required_obligation"):
            self.assertFalse(got["revisions"][neg]["ok"], f"原生未拒绝修订反例 {neg}: {got['revisions'][neg]}")
        self.assertTrue(got["bindings"]["valid"]["ok"])
        for neg in ("obsolete_pre_revision_acceptance", "foreign_provider", "unrelated_file"):
            self.assertFalse(got["bindings"][neg]["ok"], f"原生未拒绝绑定反例 {neg}: {got['bindings'][neg]}")


class OneUnitShortIsNotTheWholeRequirement(unittest.TestCase):
    """多个施工单位：逐个列身份与结论，有一个没到整单就没到。

    **分支消费用例**：原生观测结果由这里给出（只核扩展这一侧怎么汇总）。
    """

    FROZEN = {"status": "frozen", "source": "feature", "phase_chain": ["coding"]}
    NATIVE = {"blueprint": {"status": "ok", "admitted": True, "projection": "valid", "issues": []}, "problems": [], "units": [
        {"change_unit_id": "a", "feature_id": "cu-a", "feature_path": "doc/features/bp/a", "scope": FROZEN,
         "design": {"verdict": "constructable", "issues": []},
         "phases": {"spec": {"kind": "satisfied", "obligations": ["acceptance-context:candidate"], "unsatisfied": [], "issues": []}}},
        {"change_unit_id": "b", "feature_id": "cu-b", "feature_path": "doc/features/bp/b", "scope": FROZEN,
         "design": {"verdict": "constructable", "issues": []},
         "phases": {"spec": {"kind": "satisfied", "obligations": ["acceptance-context:candidate"], "unsatisfied": [],
                             "issues": ["acceptance-context:candidate: input binding stale doc/features/bp/blueprint/component-blueprint.yaml"]}}}]}

    def test_the_unit_that_is_short_is_named(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(end_target, "observe_native", return_value=self.NATIVE):
            short = end_target.observe(Path(tmp), "doc/features", "REQ", {"kind": "phase", "phase": "spec"},
                                       case={"blueprint_id": "bp"}, story_build=STORY_BUILD, start_phase="spec")
        self.assertFalse(short["reached"])
        self.assertEqual({"a": "reused", "b": "open"}, {u["change_unit_id"]: u["phases"]["spec"]["state"] for u in short["units"]})
        self.assertEqual(1, len(short["missing"]))
        self.assertIn("施工单位 b 的 acceptance-context:candidate: input binding stale", short["missing"][0])
        self.assertEqual(("b", "spec"), end_target.first_open(short))


class TheStoryToPlanTargetAggregatesPlanAndStory(unittest.TestCase):
    """2.0.8 S06/R1：Story 起手到可交开发 Plan（start_phase=story + end_at=phase:plan）的同一聚合终点。

    在原生接受的新施工单位上显式请求 `--requested-results plan.md`，经正式 harness、测试替身报告与
    `check-receipt.ts` 收口，核对：
    1) 正例：Plan 在执行链、requested_results 含 plan.md、plan/plan.md 非空、原生已签 verifier PASS、
       Spec 合法复用且当前 Story 交付门通过 → reached=True；
    2) 反例：只冻结 Spec（plan 不在执行链）、多 CU 仅一项 Plan 未关闭、Plan 当前但 Story 交付门失效、
       plan/plan.md 缺失、已签 verifier 报告 subject 篡改 → 全部 reached=False 且点名缺项；
    3) 对照：直接从 Framework spec 起手且未请求 plan.md 的泛用请求仍走原分支并可到达。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls._tmp.name) / "p"
        shared_state.copy_tree(_pre_accepted_plan_tree(), root)
        private_harness_state(root)
        blueprint = root / "doc" / "features" / BLUEPRINT
        unit = cls.unit = blueprint / UNIT
        register_real_story(root, BLUEPRINT)
        story_rel = prep_cu_req(root, req_file=f"doc/features/{BLUEPRINT}/AR/story.md", ux="")
        scope = native_cli(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                           "--feature", CU, "--prepare-scope", "--completion-target", "request",
                           "--requested-results", "plan.md",
                           "--requested-phases", "spec,plan", "--requirement-file", story_rel)
        assert scope.returncode == 0, scope.stdout[-1200:] + scope.stderr[-600:]
        prepared = native_cli(root, "scripts/prepare-blueprint-design.ts", "--feature", CU, "--phase", "plan",
                              "--project-root", str(root), "--framework-root", str(root / "framework"))
        assert prepared.returncode == 0, prepared.stdout[-1200:] + prepared.stderr[-600:]
        (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")
        # 先冻结范围，再写本阶段产物（含 plan/plan.md）
        fr = subprocess.run(["node", "--input-type=module", "-e", FREEZE, str(root), CU],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        assert fr.returncode == 0, fr.stderr[-800:]
        APlanClosesThroughTheNativeRequest.author(root, unit)
        cls.write_plan_md(unit)
        cls.harness = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        summ = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        assert summ.get("verifier_request"), cls.harness.stdout[-2500:] + cls.harness.stderr[-800:]
        request = json.loads((root / summ["verifier_request"]).read_text(encoding="utf-8"))
        prompt = (root / request["prompt_path"]).read_text(encoding="utf-8")
        cls.reply = APlanClosesThroughTheNativeRequest.stand_in(prompt, request["subject_id"])
        cls.report_path = root / summ["verifier_report"]
        cls.report_path.write_text(cls.reply, encoding="utf-8")
        cls.receipt = native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "plan")
        assert cls.receipt.returncode == 0, cls.receipt.stdout[-1500:] + cls.receipt.stderr[-600:]

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @staticmethod
    def write_plan_md(unit: Path) -> None:
        cu = yaml.safe_load((unit / "change-unit.yaml").read_text(encoding="utf-8"))
        pred_ids = [str(p.get("predicate_id")) for p in (cu.get("target_predicates") or []) if p.get("predicate_id")]
        ac_ref = pred_ids[0] if pred_ids else "无"
        plan_dir = unit / "plan"
        plan_dir.mkdir(parents=True, exist_ok=True)
        (plan_dir / "plan.md").write_text(
            "# 首页余额刷新实现方案\n\n"
            "## 1. Scope 声明与继承\n\n"
            "```yaml\n"
            "in_scope_modules:\n"
            "  - WalletMain\n"
            "out_of_scope_modules: []\n"
            "rationale: 仅在 WalletMain 内部承接返回首页余额刷新\n"
            "```\n\n"
            "### 架构影响声明 (architecture_impact)\n\n"
            "```yaml\n"
            "impact: none\n"
            "summary: 仅在 WalletMain 内部刷新首页余额，不新增跨层边界\n"
            "```\n\n"
            "| 模块 | 所属层 | 格式 | 变更类型 |\n"
            "|---|---|---|---|\n"
            "| WalletMain | 02-Feature | HSP | 修改 |\n\n"
            "## 2. 模块架构图\n\n"
            "```mermaid\n"
            "flowchart LR\n"
            "  HomePage --> HomeRepository\n"
            "  HomeRepository --> CardRepository\n"
            "```\n\n"
            "## 3. 目录/文件结构规划\n\n"
            "### WalletMain\n\n"
            "```text\n"
            "02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets\n"
            "```\n\n"
            "## 4. 数据模型定义\n\n"
            "```ts\n"
            "export interface BalanceRefreshResult {\n"
            "  balanceCents: number;\n"
            "  updatedAt: string;\n"
            "}\n"
            "```\n\n"
            "## 5. 页面组件树\n\n"
            "### HomePage\n\n"
            "```text\n"
            "HomePage\n"
            "  └── BalanceCard\n"
            "```\n\n"
            "## 6. 状态管理方案\n\n"
            "| 状态项 | 数据 | 装饰器/机制 | 说明 |\n"
            "|---|---|---|---|\n"
            "| HomeCardState | `balanceCents: number; updatedAt: string` | `@Observed` / 状态容器 | 保存最近一次成功余额与刷新状态，失败时保留上次值 |\n\n"
            "## 7. 服务层接口定义\n\n"
            "```ts\n"
            "export interface IHomeRepository {\n"
            "  refreshBalance(cardId: string): Promise<BalanceRefreshResult>;\n"
            "}\n"
            "```\n\n"
            "## 8. 路由/导航设计\n\n"
            "| 入口 | 目标页面 | 机制与说明 |\n"
            "|---|---|---|\n"
            "| 返回首页 | `HomePage` | 无新增页面路由，复用首页返回生命周期触发刷新 |\n\n"
            "## 9. spec 功能映射表\n\n"
            "| 功能名称 | 优先级 | 实现模块 | 关键文件 | spec 编号 |\n"
            "|---|---|---|---|---|\n"
            f"| 返回首页余额刷新 | P0 | WalletMain | HomeRepository.ets | {ac_ref} |\n\n"
            "## 10. 宿主扩展（可选）\n\n"
            "### 规约\n\n"
            "- 在 `HomeRepository.refreshBalance` 落实观测与脱敏要求，日志仅输出脱敏摘要。\n\n"
            "### 设计模式\n\n"
            "- 按本单位承接角色在 `HomeRepository.refreshBalance` 与 `HomeCardState` 组织刷新流程。\n\n"
            "### 埋点\n\n"
            "| 统计点 | 责任方法 | 结果分支 | 验收编号 |\n"
            "|---|---|---|---|\n"
            f"| 余额刷新 / 保存结果 | `HomeRepository.refreshBalance` | 成功/失败脱敏上报，上报异常不阻断主流程 | {ac_ref} |\n",
            encoding="utf-8",
        )

    def test_story_to_plan_positive_and_story_or_plan_negatives(self) -> None:
        # 1) Story 交付门通过 + Plan 完整收口 → reached=True
        with mock.patch.object(end_target, "story_delivery", return_value=(True, [])):
            ok = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT, start_phase="story")
        self.assertTrue(ok["reached"], ok["missing"])
        self.assertTrue(ok.get("story_plan_target"))
        self.assertEqual({"ok": True, "kind": "local", "missing": []}, ok.get("delivery"))
        self.assertEqual("reused", ok["units"][0]["phases"]["spec"]["state"])
        self.assertEqual("closed", ok["units"][0]["phases"]["plan"]["state"])
        self.assertTrue(ok["units"][0]["phases"]["plan"]["native"]["verifier"]["ok"])
        self.assertTrue(ok["units"][0]["phases"]["plan"]["native"]["artifact"]["non_empty"])

        # 2) 反例：Plan 全部当前，但 Story 交付门失效（如登记后改坏 Story）→ reached=False
        with mock.patch.object(end_target, "story_delivery", return_value=(False, ["AR/story.md 登记后已修改，未重新审查"])):
            stale_story = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT, start_phase="story")
        self.assertFalse(stale_story["reached"])
        self.assertFalse(stale_story["delivery"]["ok"])
        self.assertTrue(any("当前 Story 交付门未通过" in m and "未重新审查" in m for m in stale_story["missing"]),
                        stale_story["missing"])

        # 3) 反例：删掉 plan/plan.md → 报缺 Plan 正文
        plan_md = self.unit / "plan" / "plan.md"
        kept_plan = plan_md.read_bytes()
        try:
            plan_md.unlink()
            with mock.patch.object(end_target, "story_delivery", return_value=(True, [])):
                no_plan_md = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT, start_phase="story")
            self.assertFalse(no_plan_md["reached"])
            self.assertTrue(any("plan.md" in m and "缺失或为空" in m for m in no_plan_md["missing"]), no_plan_md["missing"])
        finally:
            plan_md.write_bytes(kept_plan)

        # 4) 反例：篡改已签 verifier 报告的 subject_id → 原生 loadVerifierEvidenceForSubject 拒绝
        kept_report = self.report_path.read_bytes()
        try:
            self.report_path.write_text(
                kept_report.decode("utf-8").replace("verifier_subject_id: ", "verifier_subject_id: tampered-"),
                encoding="utf-8",
            )
            with mock.patch.object(end_target, "story_delivery", return_value=(True, [])):
                bad_ver = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT, start_phase="story")
            self.assertFalse(bad_ver["reached"])
            self.assertFalse(bad_ver["units"][0]["phases"]["plan"]["native"]["verifier"]["ok"])
        finally:
            self.report_path.write_bytes(kept_report)

    def test_spec_only_frozen_and_multi_cu_short_are_rejected_for_story_to_plan(self) -> None:
        # 1) 只请求 Spec 后冻结（plan 不在 phase_chain，requested_results 无 plan.md）→ 绝不假绿
        spec_only_native = {
            "blueprint": {"status": "ok", "admitted": True, "projection": "valid", "issues": []},
            "problems": [],
            "units": [{
                "change_unit_id": "u1", "feature_id": "cu-u1", "feature_path": "doc/features/bp/u1",
                "design": {"verdict": "constructable", "issues": []},
                "scope": {"status": "frozen", "source": "feature", "phase_chain": [], "requested_results": ["只要 spec"]},
                "phases": {
                    "spec": {"kind": "satisfied", "obligations": ["acceptance-context:candidate"], "unsatisfied": [], "issues": []},
                    "plan": {"kind": "not_in_scope", "artifact": {"name": "plan.md", "path": "doc/features/bp/u1/plan/plan.md",
                                                                  "exists": False, "non_empty": False}},
                },
            }],
        }
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(end_target, "story_delivery", return_value=(True, [])), \
                mock.patch.object(end_target, "observe_native", return_value=spec_only_native):
            bad = end_target.observe(Path(tmp), "doc/features", "REQ", {"kind": "phase", "phase": "plan"},
                                     case={"blueprint_id": "bp"}, story_build=STORY_BUILD, start_phase="story")
        self.assertFalse(bad["reached"])
        self.assertTrue(any("不在冻结执行链" in m for m in bad["missing"]), bad["missing"])
        self.assertTrue(any("requested_results 未包含 plan.md" in m for m in bad["missing"]), bad["missing"])
        # 对照：直接从 Framework spec 起手的泛用请求（无 plan 义务）仍按原分支判到达
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(end_target, "observe_native", return_value=spec_only_native):
            generic = end_target.observe(Path(tmp), "doc/features", "REQ", {"kind": "phase", "phase": "plan"},
                                         case={"blueprint_id": "bp"}, story_build=STORY_BUILD, start_phase="spec")
        self.assertTrue(generic["reached"], generic["missing"])

        # 2) 多 CU 仅一项 Plan 未关闭 → 整单未达，点名缺口 CU
        multi_cu_native = {
            "blueprint": {"status": "ok", "admitted": True, "projection": "valid", "issues": []},
            "problems": [],
            "units": [
                {
                    "change_unit_id": "u-done", "feature_id": "cu-done", "feature_path": "doc/features/bp/u-done",
                    "design": {"verdict": "constructable", "issues": []},
                    "scope": {"status": "frozen", "source": "feature", "phase_chain": ["plan"], "requested_results": ["plan.md"]},
                    "phases": {
                        "spec": {"kind": "satisfied", "obligations": ["a"], "unsatisfied": [], "issues": []},
                        "plan": {"kind": "executed", "completion": {"summary": True, "closure": True, "verdict": "PASS", "missing": []},
                                 "artifact": {"name": "plan.md", "path": "doc/features/bp/u-done/plan/plan.md", "exists": True, "non_empty": True},
                                 "verifier": {"ok": True, "subject_id": "sub1", "verdict": "PASS", "blocker_count": 0},
                                 "freshness": {"verdict": "fresh", "changed_paths": []}},
                    },
                },
                {
                    "change_unit_id": "u-open", "feature_id": "cu-open", "feature_path": "doc/features/bp/u-open",
                    "design": {"verdict": "constructable", "issues": []},
                    "scope": {"status": "frozen", "source": "feature", "phase_chain": ["plan"], "requested_results": ["plan.md"]},
                    "phases": {
                        "spec": {"kind": "satisfied", "obligations": ["a"], "unsatisfied": [], "issues": []},
                        "plan": {"kind": "executed", "completion": {"summary": True, "closure": False, "verdict": "PASS", "missing": ["closure_status"]},
                                 "artifact": {"name": "plan.md", "path": "doc/features/bp/u-open/plan/plan.md", "exists": True, "non_empty": True},
                                 "verifier": {"ok": False, "code": "report_missing", "message": "report missing"}},
                    },
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(end_target, "story_delivery", return_value=(True, [])), \
                mock.patch.object(end_target, "observe_native", return_value=multi_cu_native):
            short = end_target.observe(Path(tmp), "doc/features", "REQ", {"kind": "phase", "phase": "plan"},
                                       case={"blueprint_id": "bp"}, story_build=STORY_BUILD, start_phase="story")
        self.assertFalse(short["reached"])
        self.assertEqual(("u-open", "plan"), end_target.first_open(short))
        self.assertTrue(any("施工单位 u-open" in m for m in short["missing"]), short["missing"])

    def test_user_choice_evidence_distinguishes_dual_body_submit_missing_spec_and_followup(self) -> None:
        import io  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        gate_prompt = "交付门通过，请选择后续目标：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进"

        def build_evidence_via_command_reply(case_id: str, run_id: str, turns: list[tuple[str, str, str, dict]],
                                             *, initial_prompt: str = f"/story init {BLUEPRINT}", feature: str = BLUEPRINT) -> dict:
            with tempfile.TemporaryDirectory(prefix=f"s22-ev-{case_id}-") as td:
                bundle = Path(td) / "suite"
                run_dir = bundle / "cases" / case_id / run_id
                (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
                (run_dir / "cli-runtime/cr-1/request.json").write_text(
                    json.dumps({"cli": "dsh", "prompt": initial_prompt, "session_id": None}), encoding="utf-8")
                (run_dir / "cli-runtime/cr-1/run.json").write_text(
                    json.dumps({"created_at": "2026-12-06T01:00:00+00:00"}), encoding="utf-8")
                record = {
                    "case": case_id, "feature": feature, "run_id": run_id,
                    "workspace": str(self.root),
                    "status": rmc.WAITING_STATUS,
                }
                suite = {"suite_id": f"suite-{case_id}", "bundle_root": str(bundle),
                         "case_states": {case_id: record}, "events": []}
                with mock.patch.object(rmc, "load_suite", return_value=(bundle, suite)), \
                        mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                        mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True, "delivered": []}, "", "")), \
                        mock.patch("sys.stdout", new_callable=io.StringIO):
                    for turn, prompt, text, kw in turns:
                        record["last_awaiting"] = {"turn": turn, "kind": "story_gate", "prompt": prompt}
                        rc_code = rmc.command_reply(f"suite-{case_id}", case_id, text, run_id=run_id, turn=str(turn), **kw)
                        self.assertEqual(0, rc_code, f"command_reply failed for {case_id} turn {turn}")
                return rc.collect_segment_user_choice_evidence(
                    case_id, run_id=run_id, segment="initial",
                    case_dir=bundle / "cases" / case_id, run_dir=run_dir,
                )

        dual_ev = build_evidence_via_command_reply(
            "C-DUAL", "run-1",
            [("3", gate_prompt, "实现方案。", {"delivery_status": "determined", "delivery_option": "spec_plan"})],
        )
        submit_host_ev = build_evidence_via_command_reply(
            "C-SUB", "run-2",
            [("3", gate_prompt, "送审。", {"delivery_status": "determined", "delivery_option": "submit"})],
            initial_prompt="/story init AR-DESIGN", feature="AR-DESIGN",
        )
        button_copy_submit_ev = build_evidence_via_command_reply(
            "C-BTN-SUB", "run-2b",
            [("3", "本页按钮显示‘送审’还是‘提交’？只确认文案。", "送审。", {})],
        )
        init_spec_plan_ordinary_pause_ev = build_evidence_via_command_reply(
            "C-INIT-PAUSE", "run-2c",
            [("3", "中间字段默认值写什么？", "pause", {})],
            initial_prompt="实现方案",
        )
        followup_ev = build_evidence_via_command_reply(
            "C-FOLLOW", "run-3",
            [("3", gate_prompt, "实现方案。", {"delivery_status": "determined", "delivery_option": "spec_plan"}),
             ("4", "是否直接修改共享组件代码？", "需要改共享代码时记录方案和影响。", {})],
        )
        undecided_ev = build_evidence_via_command_reply(
            "C-UNK", "run-4", [("3", gate_prompt, "spec.md 和 plan.md 是否需要，还没决定", {})])

        with mock.patch.object(end_target, "story_delivery", return_value=(True, [])):
            # 1) 显式裁定「实现方案」→ determined/spec_plan，缺 spec.md 时如实判 open
            dual = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                           start_phase="story", user_choice_evidence=dual_ev)
            self.assertFalse(dual["reached"])
            self.assertEqual("determined", dual["delivery_selection"]["status"])
            self.assertEqual("spec_plan", dual["delivery_selection"]["option_id"])
            self.assertEqual(["spec.md", "plan.md"], dual["delivery_selection"]["expected_results"])
            self.assertEqual("pending", dual["authorized_outcome"]["status"])
            self.assertEqual("open", dual["units"][0]["phases"]["spec"]["state"])
            self.assertTrue(any("spec.md" in m for m in dual["missing"]), dual["missing"])

            # 2) 显式裁定「选送审」：end_at=phase:plan 时即使送审已读回，reached 仍为 False，authorized_outcome=met 且 available_next 非空
            with mock.patch.object(end_target, "story_submitted", return_value=["流程契约里没有发布记录：当前这一版还没送审"]):
                sub_missing = observe(self.root, {"kind": "phase", "phase": "plan"}, feature="AR-DESIGN", blueprint=None,
                                      start_phase="story", user_choice_evidence=submit_host_ev)
            self.assertFalse(sub_missing["reached"])
            self.assertEqual("submit", sub_missing["delivery_selection"]["option_id"])
            self.assertEqual([], sub_missing["delivery_selection"]["expected_results"])
            self.assertFalse(sub_missing["delivery"]["ok"])
            self.assertEqual("pending", sub_missing["authorized_outcome"]["status"])

            with mock.patch.object(end_target, "story_submitted", return_value=[]):
                sub_ok = observe(self.root, {"kind": "phase", "phase": "plan"}, feature="AR-DESIGN", blueprint=None,
                                 start_phase="story", user_choice_evidence=submit_host_ev)
                sub_story_end = observe(self.root, SUBMITTED, feature="AR-DESIGN", blueprint=None,
                                        start_phase="story", user_choice_evidence=submit_host_ev)
            self.assertFalse(sub_ok["reached"])
            self.assertTrue(any("送审" in m and "尚未推进到观察终点 phase:plan" in m for m in sub_ok["missing"]), sub_ok["missing"])
            self.assertEqual("met", sub_ok["authorized_outcome"]["status"])
            self.assertTrue(sub_ok["available_next"])
            self.assertEqual("submit", sub_ok["delivery_selection"]["option_id"])
            self.assertEqual({"ok": True, "kind": "submitted", "missing": []}, sub_ok["delivery"])
            self.assertTrue(sub_story_end["reached"], sub_story_end["missing"])
            self.assertEqual("met", sub_story_end["authorized_outcome"]["status"])
            self.assertEqual([], sub_story_end["available_next"])

            # 2b) 对照「按钮叫送审」：普通问答即使字面只答“送审。”，在 Python 与 Node 两端均返回 undetermined（绝不冒充授权）
            btn_py = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                             start_phase="story", user_choice_evidence=button_copy_submit_ev)
            self.assertFalse(btn_py["reached"])
            self.assertEqual("undetermined", btn_py["delivery_selection"]["status"])
            self.assertEqual("undetermined", btn_py["authorized_outcome"]["status"])
            self.assertEqual("送审。", btn_py["delivery_selection"]["text"])
            self.assertFalse(any(a.get("action") == "conclude_by_host" for a in btn_py["available_next"]), btn_py["available_next"])

            obs_mjs = REPO_ROOT / "test" / "scripts" / "observe_target.mjs"
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
                json.dump(button_copy_submit_ev, tf, ensure_ascii=False)
                btn_ev_path = Path(tf.name)
            try:
                node_btn = subprocess.run(
                    ["node", str(obs_mjs), str(self.root), BLUEPRINT, "plan", "--feature", BLUEPRINT,
                     "--user-choice-evidence", str(btn_ev_path)],
                    capture_output=True, text=True, encoding="utf-8", timeout=120,
                )
                self.assertEqual(0, node_btn.returncode, node_btn.stderr)
                node_btn_sel = json.loads(node_btn.stdout)["delivery_selection"]
                self.assertEqual("undetermined", node_btn_sel["status"])
                self.assertEqual("送审。", node_btn_sel["text"])
            finally:
                btn_ev_path.unlink(missing_ok=True)

            # 2c) 明确初始请求「实现方案」+ 普通问答答「pause」→ 仍按 initial_request 保持 spec_plan，不被普通回复覆盖
            init_keep = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                                start_phase="story", user_choice_evidence=init_spec_plan_ordinary_pause_ev)
            self.assertEqual("determined", init_keep["delivery_selection"]["status"])
            self.assertEqual("spec_plan", init_keep["delivery_selection"]["option_id"])
            self.assertEqual("initial_request", init_keep["delivery_selection"]["source"])

            # 3) 后续无关业务答复保留此前显式双正文授权
            fol = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                          start_phase="story", user_choice_evidence=followup_ev)
            self.assertFalse(fol["reached"])
            self.assertEqual("spec_plan", fol["delivery_selection"]["option_id"])
            self.assertEqual(["spec.md", "plan.md"], fol["delivery_selection"]["expected_results"])

            # 4) 疑问/未决句「spec.md 和 plan.md 是否需要，还没决定」→ undetermined，保留原问实答与未决原因
            unk = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                          start_phase="story", user_choice_evidence=undecided_ev)
            self.assertFalse(unk["reached"])
            self.assertTrue(unk.get("scope_undetermined"))
            self.assertEqual("undetermined", unk["delivery_selection"]["status"])
            self.assertEqual("undetermined", unk["authorized_outcome"]["status"])
            self.assertEqual(gate_prompt, unk["delivery_selection"]["prompt"])
            self.assertEqual("spec.md 和 plan.md 是否需要，还没决定", unk["delivery_selection"]["text"])
            self.assertTrue(bool(unk["delivery_selection"].get("reason")))
            self.assertTrue(bool(unk["missing"]))


class S42NativeProjectionAndQuestioningHandoverTests(unittest.TestCase):
    """S42：原生 /component-design 质询移交与 check-component-blueprint --projection 四态等价实证。"""

    def test_s42_projection_cli_matches_read_blueprint_across_draft_stale_and_broken_cu(self) -> None:
        import design_kit  # noqa: PLC0415
        import yaml  # noqa: PLC0415
        from ext_workspace import installed_package  # noqa: PLC0415

        tmp = Path(tempfile.mkdtemp(prefix="s42-proj-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        root = tmp / "proj"
        shutil.copytree(installed_package(), root, symlinks=True)
        km = root / "doc/extensions/devops/knowledge/manifest.yaml"
        km.parent.mkdir(parents=True, exist_ok=True)
        km.write_text("entries: []\n", encoding="utf-8")
        bp_id = "BP-S42"
        access = root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
        design_kit.install_blueprint(root, bp_id, access, projection=True)
        rev_path = root / f"doc/features/{bp_id}/blueprint/component-blueprint.review.md"
        bp_path = root / f"doc/features/{bp_id}/blueprint/component-blueprint.yaml"
        harness = root / "framework/harness"
        reg = harness / "node_modules/ts-node/register/transpile-only"
        script = harness / "scripts/check-component-blueprint.ts"

        def probe():
            p = subprocess.run(
                ["node", "-r", str(reg), str(script), "--project-root", str(root), "--blueprint", bp_id,
                 "--projection", str(rev_path), "--json"],
                cwd=str(harness), capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            data = json.loads(p.stdout)
            pubs = [i["id"] for i in data.get("issues", []) if str(i.get("id", "")).startswith("publication_")]
            bp = subprocess.run(
                ["node", str(access), "--project-root", str(root), "--action", "blueprint",
                 "--blueprint", bp_id, "--purpose", "draft", "--summary"],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            return p.returncode, pubs, (data.get("review_document") or {}).get("status"), json.loads(bp.stdout)

        # 1) 准入蓝图 + 同版投影
        c1, pub1, doc1, bp1 = probe()
        self.assertEqual((0, [], "current", "valid"), (c1, pub1, doc1, bp1["projection"]["status"]))

        # 2) 篡改投影 → stale
        saved = rev_path.read_text(encoding="utf-8")
        rev_path.write_text(saved + "\n<!-- stale -->\n", encoding="utf-8")
        c2, pub2, doc2, bp2 = probe()
        self.assertEqual(1, c2)
        self.assertIn("publication_projection_content_mismatch", pub2)
        self.assertEqual(("stale", "stale"), (doc2, bp2["projection"]["status"]))
        rev_path.write_text(saved, encoding="utf-8")

        # 3) 草稿整体未准入但可读且投影同版 → 整体退出码 1 不得把投影判失效或挡草稿可读
        bp_doc = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        bp_doc["review_summary"]["admission"] = {"status": "fail", "layers": []}
        bp_path.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        design_kit.render_projection(root, bp_id, access)
        c3, pub3, doc3, bp3 = probe()
        self.assertEqual((1, [], "current", "ok", False, "valid"),
                         (c3, pub3, doc3, bp3["status"], bp3["admitted"], bp3["projection"]["status"]))

        # 4) 损坏 CU 来源 → publication_change_units_unresolved
        cu_dir = root / f"doc/features/{bp_id}/cu-broken"
        cu_dir.mkdir(parents=True, exist_ok=True)
        (cu_dir / "change-unit.yaml").write_text("broken: [yaml\n", encoding="utf-8")
        c4, pub4, doc4, bp4 = probe()
        self.assertEqual(1, c4)
        self.assertIn("publication_change_units_unresolved", pub4)
        self.assertEqual(("stale", "stale"), (doc4, bp4["projection"]["status"]))


class SvgViewGatingAndCanonicalBytesTests(TheStoryIsReviewedRegisteredAndDeliveredCase):
    """S06 ①：登记后 SVG 视图激活时暂缓 `--prepare-scope`，只给 `view --mode mermaid` 前置；
    切回 Mermaid 后物理字节与登记摘要、原生 `requirement_basis` 一致；真实修改触发 stale。"""

    def run_node(self, *args: str) -> subprocess.CompletedProcess:
        cli = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
        return subprocess.run(["node", str(cli), *args, "--feature", "REQ-DEMO", "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)

    def test_svg_view_stalls_prepare_scope_and_mermaid_restore_matches_native_basis(self) -> None:
        from test_figure_view import svg as sample_svg  # noqa: PLC0415
        text = self.story.read_text(encoding="utf-8")
        self.story.write_text(
            text.replace("## 2. 业务流程", "## 2. 业务流程\n\n```mermaid\nflowchart LR\n  A[首页] --> B[刷新余额]\n```\n", 1)
            if "## 2. 业务流程" in text else text + "\n\n```mermaid\nflowchart LR\n  A[首页] --> B[刷新余额]\n```\n",
            encoding="utf-8",
        )
        self.assertEqual(0, self.run_node("view", "--mode", "prepare").returncode)
        mmd = next((self.story.parent / "story-src" / "figures").glob("*.mmd"))
        fid = mmd.stem
        svg_path = self.story.parent / "figures" / f"{fid}.svg"
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(sample_svg(), encoding="utf-8")

        def _cli_json(*args: str) -> dict:
            p = self.run_node(*args, "--json")
            self.assertEqual(0, p.returncode, f"{args}: {p.stdout}\n{p.stderr}")
            return json.loads([ln for ln in p.stdout.splitlines() if ln.strip().startswith("{")][-1])

        # 准入 REQ-DEMO 蓝图 + 完成单图复核与 Story 审查登记
        shutil.copytree(DEV_EXT / "base", self.root / "doc/extensions/devops/base", dirs_exist_ok=True)
        bp_yaml = self.root / "doc/features/REQ-DEMO/blueprint/component-blueprint.yaml"
        cand = self.root / "doc/features/REQ-DEMO/blueprint/_cand-svg.yaml"
        bp_doc = yaml.safe_load(bp_yaml.read_text(encoding="utf-8"))
        bp_doc.setdefault("discovery", {}).setdefault("inputs", {})["knowledge_context"] = design_fixture.knowledge_context(
            self.root, self.root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
        )
        cand.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        bp_prep = _cli_json("review", "--prepare", "--candidate", str(cand), "--provider", "offline-svg-bp")
        q_doc = yaml.safe_load(cand.read_text(encoding="utf-8"))
        bp_rep = self.root / bp_prep["reply"]
        bp_rep.parent.mkdir(parents=True, exist_ok=True)
        bp_rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in (q_doc.get("review_summary", {}).get("questioning", {}).get("items") or [])]},
                                     ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        _cli_json("review", "--receive", "--task", bp_prep["task"], "--completion", json.dumps({"invocation": "bp-svg-1", "state": "completed"}),
                  "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": hashlib.sha256(bp_rep.read_bytes()).hexdigest(), "blocker_count": 0}),
                  "--provider", "offline-svg-bp")
        _cli_json("review", "--admit", "--candidate", bp_prep["candidate"])
        cand.unlink(missing_ok=True)

        f_prep = _cli_json("review", "--prepare", "--figure", fid, "--creator", "subagent-fig")
        f_rep = self.root / f_prep["report"]
        f_rep.parent.mkdir(parents=True, exist_ok=True)
        f_rep.write_text(f"content_key: {f_prep['contentKey']}\nfigure_id: {fid}\nconclusion: pass\nvisual_verification: rendered_view\nviewed_artifact: AR/figures/{fid}.svg\n\n## 图审说明\n\n- semantic_fidelity: PASS\n", encoding="utf-8")
        _cli_json("review", "--receive", "--task", f_prep["task"], "--completion", json.dumps({"invocation": "fig-svg-1", "state": "completed"}),
                  "--receipt", json.dumps({"status": "ok", "report_path": f_rep.name, "sha256": hashlib.sha256(f_rep.read_bytes()).hexdigest(), "blocker_count": 0}),
                  "--executor", "subagent-exec")
        s_prep = _cli_json("review", "--prepare", "--target", "story")
        s_rep = self.root / s_prep["report"]
        s_rep.parent.mkdir(parents=True, exist_ok=True)
        s_rep.write_text(f"content_key: {s_prep['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n## 第一章首答\n\n已核。\n", encoding="utf-8")
        _cli_json("review", "--receive", "--task", s_prep["task"], "--completion", json.dumps({"invocation": "st-svg-1", "state": "completed"}),
                  "--receipt", json.dumps({"status": "ok", "report_path": s_rep.name, "sha256": hashlib.sha256(s_rep.read_bytes()).hexdigest(), "blocker_count": 0}),
                  "--executor", "subagent-story-exec")
        _cli_json("publish", "--register")
        reg_sha = json.loads((self.story.parent / "story-src" / "state.json").read_text(encoding="utf-8"))["story"]["story_sha256"]

        # 1) 切到 SVG 阅读视图：交付门输出只给 view --mode mermaid 前置，暂缓可执行 --prepare-scope 命令
        self.assertEqual(0, self.run_node("view", "--mode", "svg").returncode)
        svg_deliver = self.check("--deliver")
        self.assertEqual(0, svg_deliver.returncode, svg_deliver.stdout + svg_deliver.stderr)
        self.assertIn("story-cli view --mode mermaid", svg_deliver.stdout)
        self.assertNotIn("goal-mode-entry.ts", svg_deliver.stdout)

        # 2) 切回 Mermaid：磁盘物理字节 SHA-256 与登记摘要一致，交付门恢复给出 cu-requirement.md + --prepare-scope 指引
        self.assertEqual(0, self.run_node("view", "--mode", "mermaid").returncode)
        disk_sha = hashlib.sha256(self.story.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        self.assertEqual(reg_sha, disk_sha)
        ok_deliver = self.check("--deliver")
        self.assertEqual(0, ok_deliver.returncode, ok_deliver.stdout + ok_deliver.stderr)
        self.assertIn("cu-requirement.md", ok_deliver.stdout)
        self.assertIn("--prepare-scope", ok_deliver.stdout)

        # 3) 与原生 requirement_basis 摘要一致；真实内容修改触发交付门与原生 binding stale
        tmp2 = Path(self._tmp.name) / "cu_bind"
        make_project(root=tmp2)
        registered_story = register_real_story(tmp2, BLUEPRINT)
        disk_sha = hashlib.sha256(registered_story.read_bytes()).hexdigest()
        cu_req_rel = prep_cu_req(tmp2, ux="")
        self.assertIn(f"story_sha256: sha256:{disk_sha}", (tmp2 / cu_req_rel).read_text(encoding="utf-8"))
        req_sha = hashlib.sha256((tmp2 / cu_req_rel).read_bytes()).hexdigest()
        sc = native_cli(tmp2, "scripts/goal-mode-entry.ts", "--project-root", str(tmp2), "--framework-root", str(tmp2 / "framework"),
                        "--feature", CU, "--prepare-scope", "--completion-target", "request",
                        "--requested-phases", "spec,plan", "--requested-results", "spec.md", "--requested-results", "plan.md",
                        "--requirement-file", cu_req_rel)
        self.assertEqual(0, sc.returncode, sc.stdout + sc.stderr)
        cand = yaml.safe_load((tmp2 / "doc/features" / BLUEPRINT / UNIT / "feature.yaml").read_text(encoding="utf-8"))
        self.assertEqual(req_sha, cand["execution_scope"]["request"]["requirement_basis"]["dependencies"][0]["sha256"])

        self.story.write_text(self.story.read_text(encoding="utf-8") + "\n<!-- real edit -->\n", encoding="utf-8")
        self.assertNotEqual(0, self.check("--deliver").returncode)


class EmptyChainStandaloneDualBodyClosureTests(unittest.TestCase):
    """S06 ③：完整蓝图验收+对齐契约使原生 `--prepare-scope` 返回 `phase_chain: []`（空链）时，
    按独立 `spec`/`plan` 阶段路线（--freeze-scope → S04 Facts 1.1 → harness-runner → stand_in → check-receipt → disposition）
    闭环双正文并通过 `end_target.observe`（及改后失效反例）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls._tmp.name) / "p"
        shared_state.copy_tree(_pre_accepted_plan_tree(), root)
        from ext_workspace import DEV_EXT as _DEV_EXT  # noqa: PLC0415
        shutil.copytree(_DEV_EXT / "base", root / "doc/extensions/devops/base", dirs_exist_ok=True)
        physical_framework(root)
        unit = cls.unit = root / "doc" / "features" / BLUEPRINT / UNIT
        (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")
        register_real_story(root, BLUEPRINT)
        # 准备契约与验收并补齐映射，使 deriveDefinitionContext 无 gap，从而触发原生 phase_chain: [] 空链
        for phase in ("spec", "plan"):
            p = native_cli(root, "scripts/prepare-blueprint-design.ts", "--feature", CU, "--phase", phase,
                           "--project-root", str(root), "--framework-root", str(root / "framework"))
            assert p.returncode == 0, p.stdout + p.stderr
        cu_bytes = (unit / "change-unit.yaml").read_bytes()
        cu = yaml.safe_load(cu_bytes)
        impl = f"planned:{EXPLORED[0]}#HomeRepository.refreshBalance"
        test_ref = "planned:02-Feature/WalletMain/src/test/HomeRepository.test.ets#refreshBalance"
        contracts = yaml.safe_load((unit / "contracts.yaml").read_text(encoding="utf-8"))
        contracts["change_unit"] = {
            "change_unit_ref": {"artifact": "change-unit@1", "component_id": cu["component_id"], "blueprint_id": cu["blueprint_id"],
                                "change_unit_id": cu["change_unit_id"], "revision": cu["revision"],
                                "artifact_sha256": "sha256:" + hashlib.sha256(cu_bytes).hexdigest()},
            "predicate_mappings": [{"predicate_id": x["predicate_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                   for x in cu.get("target_predicates") or []],
            "provide_mappings": [{"provide_id": x["provide_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                 for x in cu.get("provides") or []],
            "design_ref_mappings": [{"design_ref": ref, "implementation_refs": [impl], "verification_refs": [test_ref]}
                                    for ref in cu["design_refs"]]}
        (unit / "contracts.yaml").write_text(yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")

        story_rel = prep_cu_req(root, req_file=f"doc/features/{BLUEPRINT}/AR/story.md", ux="")

        cls.scope_proc = native_cli(root, "scripts/goal-mode-entry.ts", "--project-root", str(root),
                                    "--framework-root", str(root / "framework"), "--feature", CU,
                                    "--prepare-scope", "--completion-target", "request",
                                    "--requested-phases", "spec,plan",
                                    "--requested-results", "spec.md", "--requested-results", "plan.md",
                                    "--requirement-file", story_rel)
        assert cls.scope_proc.returncode == 0, cls.scope_proc.stdout[-1200:] + cls.scope_proc.stderr[-600:]
        cls.scope_json = last_json(cls.scope_proc.stdout)

        kt = str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs")
        fr = subprocess.run(["node", kt, "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        assert fr.returncode == 0, fr.stdout + fr.stderr
        fp_proc = subprocess.run(["node", "--input-type=module", "-e", FINGERPRINT, str(root), str(unit / "execution-scope.json")],
                                 capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert fp_proc.returncode == 0, fp_proc.stderr
        fp = fp_proc.stdout.strip()

        def write_facts(phase: str) -> None:
            rows = "".join(f"| {r} | 已核 {r.rsplit('/', 1)[-1]} | 承接首页余额刷新 |\n" for r in EXPLORED)
            (unit / "context").mkdir(exist_ok=True)
            (unit / "context" / "facts.md").write_text(
                f'---\nschema_version: "1.1"\nfeature: "{CU}"\nphase: "{phase}"\nestablished_by: "spec"\n'
                f'frozen_scope_fingerprint: "{fp}"\nready_to_produce: true\nhas_blocker_coverage_risk: false\n'
                'key_inputs_read:\n  - "paths.module_catalog — 已读"\n  - "build-profile.json5 — 已读"\n'
                '  - "module.json5 — 已读"\nsource_code_paths:\n' + "".join(f"  - {r}\n" for r in EXPLORED)
                + 'exploration_mode: "sequential"\nchange_intent: "feature"\nestimated_loc_delta: 20\n'
                'touches_layers: ["02-Feature"]\nadds_new_exports: false\nsingle_function_scope: true\n'
                'decisions_unlocked:\n  - "HomeRepository.refreshBalance 承接返回首页刷新"\n'
                'subagents_used: ""\nsearches_performed_estimate: 10\nfiles_inspected_count: 10\n---\n\n'
                '## Code Facts\n\n| 路径 | 发现的事实 | 对本阶段产出的影响 |\n|------|-----------|------------------|\n' + rows,
                encoding="utf-8",
            )

        # 1) 独立 Spec 阶段：fidelity-intent-init → 建 Facts 1.1（established_by: spec）→ spec/spec.md → harness-runner → stand_in → check-receipt
        fid_init = native_cli(root, "scripts/fidelity-intent-init.ts", "--project-root", str(root),
                              "--feature", CU, "--requirement-file", story_rel)
        assert fid_init.returncode == 0, fid_init.stdout + fid_init.stderr
        write_facts("spec")
        bp_doc = yaml.safe_load((root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml").read_text(encoding="utf-8"))
        catalog = yaml.safe_load((root / "doc" / "module-catalog.yaml").read_text(encoding="utf-8"))
        layer_of = {m.get("name"): m.get("layer", "02-Feature") for m in (catalog.get("modules") or [])}
        term_rows = "".join(
            f"| {t['term']} | {t['canonical_module']} | {layer_of.get(t['canonical_module'], '02-Feature')} "
            f"| {t['confidence']} | {'、'.join(t.get('easily_confused_with') or ['无'])} | [x] |\n"
            for t in (bp_doc.get("terminology") or [])
        )
        fid_path = unit / "spec" / "reports" / "fidelity-intent.json"
        fid_ssot = json.loads(fid_path.read_text(encoding="utf-8")) if fid_path.is_file() else {}
        fid_yaml = (
            f"fidelity_target: {fid_ssot['selected_fidelity']}\nasset_acquisition_mode: {fid_ssot['asset_acquisition_mode']}\n"
            if fid_ssot.get("selected_fidelity") else ""
        )
        (unit / "spec").mkdir(parents=True, exist_ok=True)
        (unit / "spec" / "spec.md").write_text(
            "# 首页余额刷新 Spec\n\n"
            "## 0. 术语映射表\n\n"
            "| 原始术语 | 权威模块 | 所属层 | 置信度 | 易混项 | 用户确认 |\n"
            "|---|---|---|---|---|---|\n"
            f"{term_rows}\n"
            "## 1. 功能概述\n\n返回首页时自动刷新账户卡片余额。\n\n"
            "## Scope 声明\n\n"
            "```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\nrationale: 仅在 WalletMain 内部承接返回首页余额刷新\n```\n\n"
            f"```yaml\nui_change: none\n{fid_yaml}```\n\n"
            "## 2. 目标用户与使用场景\n\n- S1：用户返回首页触发卡片余额刷新。\n\n"
            "## 3. 功能清单\n\n"
            "| 编号 | 功能名称 | 优先级 | 描述 | 关联场景 |\n"
            "|---|---|---|---|---|\n"
            "| F1 | 返回首页余额刷新 | P0 | 返回首页自动刷新余额 | S1 |\n\n"
            "## 4. 页面/界面描述\n\n复用现有首页账户卡片展示区，无新增页面或视觉改动。\n\n"
            "## 5. 业务流程图\n\n"
            "```mermaid\nflowchart LR\n  A[返回首页] --> B{触发刷新 F1}\n  B -->|成功| C[展示最新余额]\n  B -->|失败| D[保留最近余额]\n```\n\n"
            "## 6. 异常/边界场景处理\n\n- F1 刷新失败时保留最近一次成功余额并提示状态。\n\n"
            "## 7. 非功能性需求\n\n- 日志与埋点输出遵循脱敏规范。\n\n"
            "## 8. 验收标准\n\n"
            "- **AC-1** (F1): 返回首页触发余额刷新，账户卡片展示最新余额；失败时保留上次值。\n",
            encoding="utf-8")
        cls.spec_harness = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
        s_sum = json.loads((unit / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
        assert s_sum.get("verifier_request"), cls.spec_harness.stdout[-2500:] + cls.spec_harness.stderr[-800:]
        s_req = json.loads((root / s_sum["verifier_request"]).read_text(encoding="utf-8"))
        s_rep = APlanClosesThroughTheNativeRequest.stand_in((root / s_req["prompt_path"]).read_text(encoding="utf-8"), s_req["subject_id"], phase="spec")
        (root / s_sum["verifier_report"]).write_text(s_rep, encoding="utf-8")
        cls.spec_receipt = native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "spec")
        assert cls.spec_receipt.returncode == 0, cls.spec_receipt.stdout[-1500:] + cls.spec_receipt.stderr[-600:]

        # 2) 独立 Plan 阶段：保持 Spec 基线仅追加 phase_delta: plan → plan/plan.md → harness-runner → stand_in → check-receipt
        facts_file = unit / "context" / "facts.md"
        facts_file.write_text(facts_file.read_text(encoding="utf-8") + "\n\n## phase_delta: plan\n\n- 承接 Spec 基线，补充 Plan 阶段方案与接口边界核对。\n", encoding="utf-8")
        TheStoryToPlanTargetAggregatesPlanAndStory.write_plan_md(unit)
        plan_p = unit / "plan" / "plan.md"
        plan_p.write_text(re.sub(r"(?m)^(\| 返回首页余额刷新 \| P0 \| WalletMain \| HomeRepository\.ets \| )[^|]+(\|)$", r"\1F1 \2",
                                 plan_p.read_text(encoding="utf-8")), encoding="utf-8")
        cls.plan_harness = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        p_sum = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        assert p_sum.get("verifier_request"), cls.plan_harness.stdout[-2500:] + cls.plan_harness.stderr[-800:]
        p_req = json.loads((root / p_sum["verifier_request"]).read_text(encoding="utf-8"))
        p_rep = APlanClosesThroughTheNativeRequest.stand_in((root / p_req["prompt_path"]).read_text(encoding="utf-8"), p_req["subject_id"])
        (root / p_sum["verifier_report"]).write_text(p_rep, encoding="utf-8")
        cls.plan_receipt = native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "plan")
        assert cls.plan_receipt.returncode == 0, cls.plan_receipt.stdout[-1500:] + cls.plan_receipt.stderr[-600:]

        cls.disp = subprocess.run(["node", str(root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"),
                                   "--project-root", str(root), "--action", "disposition", "--feature", CU, "--phases", "spec,plan"],
                                  capture_output=True, text=True, encoding="utf-8", timeout=120)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_empty_chain_closes_standalone_spec_and_plan_and_detects_post_closure_drift(self) -> None:
        self.assertEqual([], self.scope_json["phase_chain"])
        self.assertEqual(0, self.disp.returncode, self.disp.stderr)
        disp_doc = json.loads(self.disp.stdout)
        self.assertTrue(disp_doc.get("completion_eligible"), disp_doc)
        self.assertEqual([], disp_doc.get("completion_blocking"), disp_doc)

        dual_ev = {
            "case": "C-EMPTY-DUAL", "run_id": "run-empty", "segment": "initial",
            "replies_status": "ok", "initial_request_status": "ok", "evidence_status": "ok",
            "initial_requests": [{"source": "run.json", "text": f"/story init {BLUEPRINT}"}],
            "host_delivery_decision": {
                "status": "determined", "option_id": "spec_plan", "label": "实现方案",
                "phases": ["spec", "plan"], "expected_results": ["spec.md", "plan.md"],
                "source": "host_delivery_decision",
            },
            "replies": [{"run_id": "run-empty", "turn": 3, "segment": "initial",
                         "prompt": "交付选择：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进",
                         "text": "实现方案。", "deliver": []}],
        }
        with mock.patch.object(end_target, "story_delivery", return_value=(True, [])):
            ok = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                         start_phase="story", user_choice_evidence=dual_ev)
            self.assertTrue(ok["reached"], ok["missing"])
            self.assertEqual("closed", ok["units"][0]["phases"]["spec"]["state"])
            self.assertEqual("closed", ok["units"][0]["phases"]["plan"]["state"])
            self.assertEqual("fresh", ok["units"][0]["phases"]["spec"]["native"]["freshness"]["verdict"])
            self.assertEqual("fresh", ok["units"][0]["phases"]["plan"]["native"]["freshness"]["verdict"])

            # 闭环后改写 spec/spec.md → 立即检测到材料与物证失效
            spec_md = self.unit / "spec" / "spec.md"
            kept = spec_md.read_bytes()
            try:
                spec_md.write_text(kept.decode("utf-8") + "\n<!-- drift -->\n", encoding="utf-8")
                bad = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                              start_phase="story", user_choice_evidence=dual_ev)
                self.assertFalse(bad["reached"])
                self.assertFalse(bad["units"][0]["phases"]["spec"]["native"]["verifier"]["ok"])
            finally:
                spec_md.write_bytes(kept)


class S18S19JointRegisteredStoryClosureTests(unittest.TestCase):
    """S18/S19 联合闭环：同一已登记 `AR/story.md`（真实 `story-flow.json` `story_written` + 未 mock `story_delivery`）
    贯通原生 `--prepare-scope --requirement-file AR/story.md`、`--freeze-scope`、双正文收口、
    `AR/story.md` 实字节绑定校验（含篡改字节与错绑独立 PRD 反例），以及 `observe_target.mjs` 原文抉择 CLI 对照。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls._tmp.name) / "p"
        shared_state.copy_tree(_pre_accepted_plan_tree(), root)
        from ext_workspace import DEV_EXT as _DEV_EXT  # noqa: PLC0415
        shutil.copytree(_DEV_EXT / "base", root / "doc/extensions/devops/base", dirs_exist_ok=True)
        physical_framework(root)
        unit = cls.unit = root / "doc" / "features" / BLUEPRINT / UNIT
        (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")

        feat_root = root / "doc" / "features" / BLUEPRINT
        inbox = feat_root / "inbox"
        (inbox / "RR").mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / REQUIREMENT, inbox / "RR" / "prd.md")
        (inbox / ".classify.json").write_text('{"RR/prd.md": "RR"}', encoding="utf-8")
        access = root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
        cli_mjs = root / STORY_BUILD
        def cli(*args: str) -> dict:
            p = subprocess.run(["node", str(cli_mjs), *args, "--feature", BLUEPRINT, "--project-root", str(root), "--json"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            assert p.returncode == 0, f"{args}: {p.stdout}\n{p.stderr}"
            return json.loads([l for l in p.stdout.splitlines() if l.strip().startswith("{")][-1])

        cli("next")
        cli("import")
        cli("next")
        st_q = cli("status")
        src = feat_root / "AR" / "story-src"
        (src / "ans.json").write_text(json.dumps({"id": st_q["question"], "basis": st_q["basis"], "choice": "confirm_scope", "reply": "确认材料。"}), encoding="utf-8")
        cli("decide", "--input", str(src / "ans.json"))

        # 让蓝图采用本需求已导入的材料条目并重算来源指纹，同时保持既有 CU 契约/指纹一致与评审投影最新
        bp_path = feat_root / "blueprint" / "component-blueprint.yaml"
        old_bp_bytes = bp_path.read_bytes()
        old_bp_sha = "sha256:" + hashlib.sha256(old_bp_bytes).hexdigest()
        old_fp = yaml.safe_load(old_bp_bytes.decode("utf-8"))["source_fingerprint"]
        items = design_fixture.handed_items(root, BLUEPRINT, access)
        assert items, "expected handed requirement items"
        bp_text = design_fixture.consume_items(old_bp_bytes.decode("utf-8"), items)
        bp_path.write_bytes(bp_text.encode("utf-8"))
        refp = subprocess.run(["node", "--input-type=module", "-e", design_fixture.REFINGERPRINT,
                               str(root), str(access), BLUEPRINT, str(bp_path)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        assert refp.returncode == 0, refp.stdout + refp.stderr
        new_bp_bytes = bp_path.read_bytes()
        new_bp_sha = "sha256:" + hashlib.sha256(new_bp_bytes).hexdigest()
        new_fp = yaml.safe_load(new_bp_bytes.decode("utf-8"))["source_fingerprint"]
        cu_path = unit / "change-unit.yaml"
        cu_path.write_text(
            cu_path.read_text(encoding="utf-8").replace(old_fp, new_fp).replace(old_bp_sha, new_bp_sha),
            encoding="utf-8",
        )
        design_fixture.render_projection(root, BLUEPRINT, access)
        bp_rev = feat_root / "blueprint" / "component-blueprint.review.md"
        st_doc = json.loads((src / "state.json").read_text(encoding="utf-8"))
        st_doc["blueprint"] = {"revision": yaml.safe_load(new_bp_bytes.decode("utf-8")).get("revision", 1), "artifact_sha256": new_bp_sha, "projection_sha256": hashlib.sha256(bp_rev.read_bytes()).hexdigest(), "admission": {"status": "pass"}}
        (src / "state.json").write_text(json.dumps(st_doc, ensure_ascii=False, indent=2), encoding="utf-8")

        fixture_ar = TheStoryIsReviewedRegisteredAndDeliveredCase.FIXTURE / "doc" / "features" / "REQ-DEMO" / "AR"
        story_text = (fixture_ar / "story.md").read_text(encoding="utf-8").replace("# REQ-DEMO 甲需求", f"# {BLUEPRINT} 首页余额刷新", 1)
        head_part, _, _ = story_text.partition("### 材料清单\n")
        s18_mat = json.loads((src / "materials.json").read_text(encoding="utf-8"))
        s18_rr = next(it for it in s18_mat["items"] if it["class"] == "RR")
        (feat_root / "AR" / "story.md").write_text(
            head_part
            + "### 材料清单\n\n本篇据以写成的材料。\n\n| 材料 | 来源 | 贡献 |\n|---|---|---|\n"
            + f"| [首页余额刷新 PRD](<../{s18_rr['reading']['path']}>) | [原件](<../{s18_rr['source']['path']}>) | 返回首页余额刷新业务诉求与验收。 |\n",
            encoding="utf-8",
        )
        cli("project")
        prep = cli("review", "--prepare", "--reader", "task")
        rep = root / prep["report"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep.write_text(f"content_key: {prep['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n## 第一章首答\n已核。\n", encoding="utf-8")
        sha = hashlib.sha256(rep.read_bytes()).hexdigest()
        cli("review", "--receive", "--task", prep["task"],
            "--completion", json.dumps({"invocation": "s18-c1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep.name, "sha256": sha, "blocker_count": 0}),
            "--executor", "s18-reviewer")
        cli("publish", "--register")
        dlv = cli("check", "--deliver")
        assert dlv["deliverable"] is True, dlv

        # 原生准备 + 绑定短 CU 请求（带已登记 AR/story.md 摘要）+ 冻结范围 + 双正文 Spec/Plan 闭环
        cls.story_rel = f"doc/features/{BLUEPRINT}/AR/story.md"
        cls.cu_req_rel = prep_cu_req(root, ux="")
        for phase in ("spec", "plan"):
            p = native_cli(root, "scripts/prepare-blueprint-design.ts", "--feature", CU, "--phase", phase,
                           "--project-root", str(root), "--framework-root", str(root / "framework"))
            assert p.returncode == 0, p.stdout + p.stderr
        cu_bytes = cu_path.read_bytes()
        cu = yaml.safe_load(cu_bytes)
        impl = f"planned:{EXPLORED[0]}#HomeRepository.refreshBalance"
        test_ref = "planned:02-Feature/WalletMain/src/test/HomeRepository.test.ets#refreshBalance"
        contracts = yaml.safe_load((unit / "contracts.yaml").read_text(encoding="utf-8"))
        contracts["change_unit"] = {
            "change_unit_ref": {"artifact": "change-unit@1", "component_id": cu["component_id"], "blueprint_id": cu["blueprint_id"],
                                "change_unit_id": cu["change_unit_id"], "revision": cu["revision"],
                                "artifact_sha256": "sha256:" + hashlib.sha256(cu_bytes).hexdigest()},
            "predicate_mappings": [{"predicate_id": x["predicate_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                   for x in cu.get("target_predicates") or []],
            "provide_mappings": [{"provide_id": x["provide_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                 for x in cu.get("provides") or []],
            "design_ref_mappings": [{"design_ref": ref, "implementation_refs": [impl], "verification_refs": [test_ref]}
                                    for ref in cu["design_refs"]],
        }
        (unit / "contracts.yaml").write_text(yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")

        scope_proc = native_cli(root, "scripts/goal-mode-entry.ts", "--project-root", str(root),
                                "--framework-root", str(root / "framework"), "--feature", CU,
                                "--prepare-scope", "--completion-target", "request",
                                "--requested-phases", "spec,plan",
                                "--requested-results", "spec.md", "--requested-results", "plan.md",
                                "--requirement-file", cls.cu_req_rel)
        assert scope_proc.returncode == 0, scope_proc.stdout[-1200:] + scope_proc.stderr[-600:]
        kt = str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs")
        fr = subprocess.run(["node", kt, "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        assert fr.returncode == 0, fr.stdout + fr.stderr
        fp_proc = subprocess.run(["node", "--input-type=module", "-e", FINGERPRINT, str(root), str(unit / "execution-scope.json")],
                                 capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert fp_proc.returncode == 0, fp_proc.stderr
        fp = fp_proc.stdout.strip()

        fid_init = native_cli(root, "scripts/fidelity-intent-init.ts", "--project-root", str(root),
                              "--feature", CU, "--requirement-file", cls.cu_req_rel)
        assert fid_init.returncode == 0, fid_init.stdout + fid_init.stderr
        rows = "".join(f"| {r} | 已核 {r.rsplit('/', 1)[-1]} | 承接首页余额刷新 |\n" for r in EXPLORED)
        (unit / "context").mkdir(exist_ok=True)
        (unit / "context" / "facts.md").write_text(
            f'---\nschema_version: "1.1"\nfeature: "{CU}"\nphase: "spec"\nestablished_by: "spec"\n'
            f'frozen_scope_fingerprint: "{fp}"\nready_to_produce: true\nhas_blocker_coverage_risk: false\n'
            'key_inputs_read:\n  - "paths.module_catalog — 已读"\n  - "build-profile.json5 — 已读"\n'
            '  - "module.json5 — 已读"\nsource_code_paths:\n' + "".join(f"  - {r}\n" for r in EXPLORED)
            + 'exploration_mode: "sequential"\nchange_intent: "feature"\nestimated_loc_delta: 20\n'
            'touches_layers: ["02-Feature"]\nadds_new_exports: false\nsingle_function_scope: true\n'
            'decisions_unlocked:\n  - "HomeRepository.refreshBalance 承接返回首页刷新"\n'
            'subagents_used: ""\nsearches_performed_estimate: 10\nfiles_inspected_count: 10\n---\n\n'
            '## Code Facts\n\n| 路径 | 发现的事实 | 对本阶段产出的影响 |\n|------|-----------|------------------|\n' + rows,
            encoding="utf-8",
        )
        bp_doc = yaml.safe_load(new_bp_bytes.decode("utf-8"))
        catalog = yaml.safe_load((root / "doc" / "module-catalog.yaml").read_text(encoding="utf-8"))
        layer_of = {m.get("name"): m.get("layer", "02-Feature") for m in (catalog.get("modules") or [])}
        term_rows = "".join(
            f"| {t['term']} | {t['canonical_module']} | {layer_of.get(t['canonical_module'], '02-Feature')} "
            f"| {t['confidence']} | {'、'.join(t.get('easily_confused_with') or ['无'])} | [x] |\n"
            for t in (bp_doc.get("terminology") or [])
        )
        fid_s18 = json.loads((unit / "spec" / "reports" / "fidelity-intent.json").read_text(encoding="utf-8"))
        (unit / "spec").mkdir(parents=True, exist_ok=True)
        (unit / "spec" / "spec.md").write_text(
            "# 首页余额刷新 Spec\n\n"
            "## 0. 术语映射表\n\n| 原始术语 | 权威模块 | 所属层 | 置信度 | 易混项 | 用户确认 |\n|---|---|---|---|---|---|\n"
            f"{term_rows}\n"
            "## 1. 功能概述\n\n返回首页时自动刷新账户卡片余额。\n\n"
            "## Scope 声明\n\n```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\n"
            f"rationale: 仅在 WalletMain 内部承接返回首页余额刷新\n```\n\n```yaml\nui_change: none\n"
            f"fidelity_target: {fid_s18['selected_fidelity']}\nasset_acquisition_mode: {fid_s18['asset_acquisition_mode']}\n```\n\n"
            "## 2. 目标用户与使用场景\n\n- S1：用户返回首页触发卡片余额刷新。\n\n"
            "## 3. 功能清单\n\n| 编号 | 功能名称 | 优先级 | 描述 | 关联场景 |\n|---|---|---|---|---|\n"
            "| F1 | 返回首页余额刷新 | P0 | 返回首页自动刷新余额 | S1 |\n\n"
            "## 4. 页面/界面描述\n\n复用现有首页账户卡片展示区。\n\n"
            "## 5. 业务流程图\n\n```mermaid\nflowchart LR\n  A[返回首页] --> B{触发刷新 F1}\n  B -->|成功| C[展示最新余额]\n```\n\n"
            "## 6. 异常/边界场景处理\n\n- F1 刷新失败保留最近一次成功余额。\n\n"
            "## 7. 非功能性需求\n\n- 日志遵循脱敏规范。\n\n"
            "## 8. 验收标准\n\n- **AC-1** (F1): 返回首页触发余额刷新，账户卡片展示最新余额。\n",
            encoding="utf-8",
        )
        sh = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
        s_sum = json.loads((unit / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
        assert s_sum.get("verifier_request"), sh.stdout[-2000:] + sh.stderr[-600:]
        s_req = json.loads((root / s_sum["verifier_request"]).read_text(encoding="utf-8"))
        (root / s_sum["verifier_report"]).write_text(
            APlanClosesThroughTheNativeRequest.stand_in((root / s_req["prompt_path"]).read_text(encoding="utf-8"), s_req["subject_id"], phase="spec"),
            encoding="utf-8",
        )
        assert native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "spec").returncode == 0

        (unit / "context" / "facts.md").write_text(
            (unit / "context" / "facts.md").read_text(encoding="utf-8") + "\n\n## phase_delta: plan\n\n- 承接 Spec 基线补充 Plan。\n",
            encoding="utf-8",
        )
        TheStoryToPlanTargetAggregatesPlanAndStory.write_plan_md(unit)
        plan_p = unit / "plan" / "plan.md"
        plan_p.write_text(re.sub(r"(?m)^(\| 返回首页余额刷新 \| P0 \| WalletMain \| HomeRepository\.ets \| )[^|]+(\|)$", r"\1F1 \2",
                                 plan_p.read_text(encoding="utf-8")), encoding="utf-8")
        ph = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        p_sum = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        assert p_sum.get("verifier_request"), ph.stdout[-2000:] + ph.stderr[-600:]
        p_req = json.loads((root / p_sum["verifier_request"]).read_text(encoding="utf-8"))
        (root / p_sum["verifier_report"]).write_text(
            APlanClosesThroughTheNativeRequest.stand_in((root / p_req["prompt_path"]).read_text(encoding="utf-8"), p_req["subject_id"]),
            encoding="utf-8",
        )
        assert native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "plan").returncode == 0

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_joint_registered_story_closure_and_binding_tamper_detection(self) -> None:
        dual_ev = {
            "case": "C-JOINT", "run_id": "run-joint", "segment": "initial",
            "replies_status": "ok", "initial_request_status": "ok", "evidence_status": "ok",
            "initial_requests": [{"source": "run.json", "text": f"/story init {BLUEPRINT}"}],
            "host_delivery_decision": {
                "status": "determined", "option_id": "spec_plan", "label": "实现方案",
                "phases": ["spec", "plan"], "expected_results": ["spec.md", "plan.md"],
                "source": "host_delivery_decision",
            },
            "replies": [{"run_id": "run-joint", "turn": 3, "segment": "initial",
                         "prompt": "交付门通过：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进",
                         "text": "实现方案", "deliver": []}],
        }
        # 未 mock story_delivery 的端到端联合观测
        ok = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                     start_phase="story", user_choice_evidence=dual_ev)
        self.assertTrue(ok["reached"], ok["missing"])
        self.assertTrue(ok["delivery"]["ok"], ok["delivery"])
        self.assertEqual("spec_plan", ok["delivery_selection"]["option_id"])
        binding = ok["units"][0]["requirement_binding"]
        self.assertTrue(binding["ok"], binding)
        self.assertEqual([self.cu_req_rel], binding["bound_paths"])

        # 改 AR/story.md 字节 → 同时触发 CU 绑定摘要失配与真实交付门失败
        story_path = self.root / self.story_rel
        kept_story = story_path.read_bytes()
        try:
            story_path.write_text(kept_story.decode("utf-8") + "\n<!-- byte drift -->\n", encoding="utf-8")
            drifted = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                              start_phase="story", user_choice_evidence=dual_ev)
            self.assertFalse(drifted["reached"])
            self.assertFalse(drifted["units"][0]["requirement_binding"]["ok"])
            self.assertFalse(drifted["delivery"]["ok"])
            self.assertTrue(any("AR/story.md" in m for m in drifted["missing"]), drifted["missing"])
        finally:
            story_path.write_bytes(kept_story)

        # 换绑到独立 PRD 而非已登记 AR/story.md（即使 story_delivery 仍绿）→ 绑定检测仍拒绝
        feat_yaml_path = self.unit / "feature.yaml"
        scope_path = self.unit / "execution-scope.json"
        kept_feat_yaml = feat_yaml_path.read_bytes()
        kept_scope = scope_path.read_bytes()
        try:
            re_prep = native_cli(self.root, "scripts/goal-mode-entry.ts", "--project-root", str(self.root),
                                 "--framework-root", str(self.root / "framework"), "--feature", CU,
                                 "--prepare-scope", "--overwrite", "--completion-target", "request",
                                 "--requested-phases", "spec,plan",
                                 "--requested-results", "spec.md", "--requested-results", "plan.md",
                                 "--requirement-file", REQUIREMENT)
            self.assertEqual(0, re_prep.returncode, re_prep.stdout + re_prep.stderr)
            fp_js = (
                "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, cu] = process.argv.slice(1);"
                "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "const n = loadNative(root);"
                "process.stdout.write(n.module('scripts/utils/feature-track.ts').featureScopeCandidateFingerprint(n.root, cu));"
            )
            new_fp_p = subprocess.run(["node", "--input-type=module", "-e", fp_js, str(self.root), CU],
                                      capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(0, new_fp_p.returncode, new_fp_p.stderr)
            scope_doc = json.loads(kept_scope.decode("utf-8"))
            scope_doc["candidate_fingerprint"] = new_fp_p.stdout.strip()
            scope_path.write_text(json.dumps(scope_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            mismatched = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                                 start_phase="story", user_choice_evidence=dual_ev)
            self.assertFalse(mismatched["reached"])
            self.assertFalse(mismatched["units"][0]["requirement_binding"]["ok"])
            self.assertTrue(any("不是当前 CU 短请求" in issue or "不一致" in issue for issue in mismatched["units"][0]["requirement_binding"]["issues"]),
                            mismatched["units"][0]["requirement_binding"])
        finally:
            feat_yaml_path.write_bytes(kept_feat_yaml)
            scope_path.write_bytes(kept_scope)

    def test_observe_target_cli_exact_vs_undecided_contrast(self) -> None:
        obs = REPO_ROOT / "test" / "scripts" / "observe_target.mjs"
        gate = "交付门通过：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进"
        host_dec = {
            "status": "determined", "option_id": "spec_plan", "label": "实现方案",
            "phases": ["spec", "plan"], "expected_results": ["spec.md", "plan.md"],
            "source": "host_delivery_decision",
        }
        for label, text, hdd, want_status, want_opt in (
            ("host_determined", "实现方案", host_dec, "determined", "spec_plan"),
            ("ordinary_reply_only", "实现方案", None, "undetermined", None),
            ("undecided", "spec.md 和 plan.md 是否需要，还没决定", None, "undetermined", None),
        ):
            ev = {
                "case": f"C-{label}", "run_id": f"r-{label}", "segment": "initial",
                "replies_status": "ok", "initial_request_status": "ok", "evidence_status": "ok",
                "initial_requests": [{"source": "run.json", "text": f"/story init {BLUEPRINT}"}],
                **({"host_delivery_decision": hdd} if hdd is not None else {}),
                "replies": [{"run_id": f"r-{label}", "turn": 3, "segment": "initial", "prompt": gate, "text": text, "deliver": []}],
            }
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
                json.dump(ev, f, ensure_ascii=False)
                ev_path = Path(f.name)
            try:
                proc = subprocess.run(
                    ["node", str(obs), str(self.root), BLUEPRINT, "plan", "--story-plan",
                     "--feature", BLUEPRINT, "--story-initiated", "--user-choice-evidence", str(ev_path)],
                    capture_output=True, text=True, encoding="utf-8", timeout=120,
                )
                self.assertEqual(0, proc.returncode, proc.stderr)
                payload = json.loads(proc.stdout)
                sel = payload["delivery_selection"]
                self.assertEqual(want_status, sel["status"], payload)
                self.assertEqual(want_opt, sel["option_id"], payload)
                if want_status == "undetermined":
                    self.assertEqual(text, sel["text"])
                    self.assertEqual(gate, sel["prompt"])
                    self.assertTrue(bool(sel.get("reason")), sel)
            finally:
                ev_path.unlink(missing_ok=True)


class S22HostDeliveryDecisionAndStrictStoryBindingTests(unittest.TestCase):
    """S22：真实主持裁定链路（exact / spec_only / typed-only / undetermined / follow-up / submit）、
    Story 发起非 Plan 观察及 transferred run 无 trim 逐字节绑定校验。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls._tmp.name) / "p"
        shared_state.copy_tree(_pre_accepted_plan_tree(), root)
        from ext_workspace import DEV_EXT as _DEV_EXT  # noqa: PLC0415
        shutil.copytree(_DEV_EXT / "base", root / "doc/extensions/devops/base", dirs_exist_ok=True)
        physical_framework(root)
        unit = cls.unit = root / "doc" / "features" / BLUEPRINT / UNIT
        (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")

        # 登记无首尾空白的 AR-DESIGN/AR/story.md（保证 goal-mode-entry --prepare-run 冻结原字节与磁盘完全一致）
        cls.feature = BLUEPRINT
        cls.story_rel = f"doc/features/{cls.feature}/AR/story.md"
        register_real_story(root, cls.feature)

        for phase in ("spec", "plan"):
            p = native_cli(root, "scripts/prepare-blueprint-design.ts", "--feature", CU, "--phase", phase,
                           "--project-root", str(root), "--framework-root", str(root / "framework"))
            assert p.returncode == 0, p.stdout + p.stderr
        cu_bytes = (unit / "change-unit.yaml").read_bytes()
        cu = yaml.safe_load(cu_bytes)
        impl = f"planned:{EXPLORED[0]}#HomeRepository.refreshBalance"
        test_ref = "planned:02-Feature/WalletMain/src/test/HomeRepository.test.ets#refreshBalance"
        contracts = yaml.safe_load((unit / "contracts.yaml").read_text(encoding="utf-8"))
        contracts["change_unit"] = {
            "change_unit_ref": {"artifact": "change-unit@1", "component_id": cu["component_id"], "blueprint_id": cu["blueprint_id"],
                                "change_unit_id": cu["change_unit_id"], "revision": cu["revision"],
                                "artifact_sha256": "sha256:" + hashlib.sha256(cu_bytes).hexdigest()},
            "predicate_mappings": [{"predicate_id": x["predicate_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                   for x in cu.get("target_predicates") or []],
            "provide_mappings": [{"provide_id": x["provide_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                 for x in cu.get("provides") or []],
            "design_ref_mappings": [{"design_ref": ref, "implementation_refs": [impl], "verification_refs": [test_ref]}
                                    for ref in cu["design_refs"]],
        }
        (unit / "contracts.yaml").write_text(yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")

        cu_req_s22 = prep_cu_req(root, req_file=cls.story_rel, ux="")
        scope_proc = native_cli(root, "scripts/goal-mode-entry.ts", "--project-root", str(root),
                                "--framework-root", str(root / "framework"), "--feature", CU,
                                "--prepare-scope", "--completion-target", "request",
                                "--requested-phases", "spec,plan",
                                "--requested-results", "spec.md", "--requested-results", "plan.md",
                                "--requirement-file", cu_req_s22)
        assert scope_proc.returncode == 0, scope_proc.stdout[-1200:] + scope_proc.stderr[-600:]
        kt = str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs")
        fr = subprocess.run(["node", kt, "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        assert fr.returncode == 0, fr.stdout + fr.stderr
        fp_proc = subprocess.run(["node", "--input-type=module", "-e", FINGERPRINT, str(root), str(unit / "execution-scope.json")],
                                 capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert fp_proc.returncode == 0, fp_proc.stderr
        fp = fp_proc.stdout.strip()

        fid_init = native_cli(root, "scripts/fidelity-intent-init.ts", "--project-root", str(root),
                              "--feature", CU, "--requirement-file", cu_req_s22)
        assert fid_init.returncode == 0, fid_init.stdout + fid_init.stderr
        rows = "".join(f"| {r} | 已核 {r.rsplit('/', 1)[-1]} | 承接首页余额刷新 |\n" for r in EXPLORED)
        (unit / "context").mkdir(exist_ok=True)
        (unit / "context" / "facts.md").write_text(
            f'---\nschema_version: "1.1"\nfeature: "{CU}"\nphase: "spec"\nestablished_by: "spec"\n'
            f'frozen_scope_fingerprint: "{fp}"\nready_to_produce: true\nhas_blocker_coverage_risk: false\n'
            'key_inputs_read:\n  - "paths.module_catalog — 已读"\n  - "build-profile.json5 — 已读"\n'
            '  - "module.json5 — 已读"\nsource_code_paths:\n' + "".join(f"  - {r}\n" for r in EXPLORED)
            + 'exploration_mode: "sequential"\nchange_intent: "feature"\nestimated_loc_delta: 20\n'
            'touches_layers: ["02-Feature"]\nadds_new_exports: false\nsingle_function_scope: true\n'
            'decisions_unlocked:\n  - "HomeRepository.refreshBalance 承接返回首页刷新"\n'
            'subagents_used: ""\nsearches_performed_estimate: 10\nfiles_inspected_count: 10\n---\n\n'
            '## Code Facts\n\n| 路径 | 发现的事实 | 对本阶段产出的影响 |\n|------|-----------|------------------|\n' + rows,
            encoding="utf-8",
        )
        bp_doc = yaml.safe_load((root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml").read_text(encoding="utf-8"))
        catalog = yaml.safe_load((root / "doc" / "module-catalog.yaml").read_text(encoding="utf-8"))
        layer_of = {m.get("name"): m.get("layer", "02-Feature") for m in (catalog.get("modules") or [])}
        term_rows = "".join(
            f"| {t['term']} | {t['canonical_module']} | {layer_of.get(t['canonical_module'], '02-Feature')} "
            f"| {t['confidence']} | {'、'.join(t.get('easily_confused_with') or ['无'])} | [x] |\n"
            for t in (bp_doc.get("terminology") or [])
        )
        fid_s22 = json.loads((unit / "spec" / "reports" / "fidelity-intent.json").read_text(encoding="utf-8"))
        (unit / "spec").mkdir(parents=True, exist_ok=True)
        (unit / "spec" / "spec.md").write_text(
            "# 首页余额刷新 Spec\n\n"
            "## 0. 术语映射表\n\n| 原始术语 | 权威模块 | 所属层 | 置信度 | 易混项 | 用户确认 |\n|---|---|---|---|---|---|\n"
            f"{term_rows}\n"
            "## 1. 功能概述\n\n返回首页时自动刷新账户卡片余额。\n\n"
            "## Scope 声明\n\n```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\n"
            f"rationale: 仅在 WalletMain 内部承接返回首页余额刷新\n```\n\n```yaml\nui_change: none\n"
            f"fidelity_target: {fid_s22['selected_fidelity']}\nasset_acquisition_mode: {fid_s22['asset_acquisition_mode']}\n```\n\n"
            "## 2. 目标用户与使用场景\n\n- S1：用户返回首页触发卡片余额刷新。\n\n"
            "## 3. 功能清单\n\n| 编号 | 功能名称 | 优先级 | 描述 | 关联场景 |\n|---|---|---|---|---|\n"
            "| F1 | 返回首页余额刷新 | P0 | 返回首页自动刷新余额 | S1 |\n\n"
            "## 4. 页面/界面描述\n\n复用现有首页账户卡片展示区。\n\n"
            "## 5. 业务流程图\n\n```mermaid\nflowchart LR\n  A[返回首页] --> B{触发刷新 F1}\n  B -->|成功| C[展示最新余额]\n```\n\n"
            "## 6. 异常/边界场景处理\n\n- F1 刷新失败保留最近一次成功余额。\n\n"
            "## 7. 非功能性需求\n\n- 日志遵循脱敏规范。\n\n"
            "## 8. 验收标准\n\n- **AC-1** (F1): 返回首页触发余额刷新，账户卡片展示最新余额。\n",
            encoding="utf-8",
        )
        # 仅闭环 Spec（刻意不闭环 Plan、不写 plan.md），验证双正文不合签 Plan 与 spec_only 独立兑现
        sh = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
        s_sum = json.loads((unit / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
        assert s_sum.get("verifier_request"), sh.stdout[-2000:] + sh.stderr[-600:]
        s_req = json.loads((root / s_sum["verifier_request"]).read_text(encoding="utf-8"))
        (root / s_sum["verifier_report"]).write_text(
            APlanClosesThroughTheNativeRequest.stand_in((root / s_req["prompt_path"]).read_text(encoding="utf-8"), s_req["subject_id"], phase="spec"),
            encoding="utf-8",
        )
        assert native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "spec").returncode == 0

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _produce_ev(self, case_id: str, run_id: str, turns: list[tuple[str, str, str, dict]],
                    *, feature: str | None = None) -> dict:
        import io  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        feat = feature or self.feature
        with tempfile.TemporaryDirectory(prefix=f"s22-prod-{case_id}-") as td:
            bundle = Path(td) / "suite"
            run_dir = bundle / "cases" / case_id / run_id
            (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
            (run_dir / "cli-runtime/cr-1/request.json").write_text(
                json.dumps({"cli": "dsh", "prompt": f"/story init {feat}", "session_id": None}), encoding="utf-8")
            (run_dir / "cli-runtime/cr-1/run.json").write_text(
                json.dumps({"created_at": "2026-12-06T03:00:00+00:00"}), encoding="utf-8")
            record = {"case": case_id, "feature": feat, "run_id": run_id,
                      "workspace": str(self.root), "status": rmc.WAITING_STATUS}
            suite = {"suite_id": f"suite-{case_id}", "bundle_root": str(bundle),
                     "case_states": {case_id: record}, "events": []}
            with mock.patch.object(rmc, "load_suite", return_value=(bundle, suite)), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True, "delivered": []}, "", "")), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                for turn, prompt, text, kw in turns:
                    record["last_awaiting"] = {"turn": turn, "kind": "story_gate", "prompt": prompt}
                    self.assertEqual(0, rmc.command_reply(f"suite-{case_id}", case_id, text, run_id=run_id, turn=turn, **kw))
            return rc.collect_segment_user_choice_evidence(
                case_id, run_id=run_id, segment="initial", case_dir=bundle / "cases" / case_id, run_dir=run_dir,
            )

    def test_s22_command_reply_outcomes_spec_only_dual_body_typed_only_and_undetermined(self) -> None:
        gate = "交付门通过，请选择后续目标：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进"
        dual_ev = self._produce_ev("C-DUAL", "r-dual", [
            ("3", gate, "实现方案", {"delivery_status": "determined", "delivery_option": "spec_plan"}),
            ("4", "请确认模块边界是否只改 WalletMain", "只改 WalletMain。", {}),
        ])
        spec_only_ev = self._produce_ev("C-SPEC", "r-spec", [
            ("3", gate, "我只要 Spec 正文", {
                "delivery_status": "determined", "delivery_option": "spec_plan",
                "delivery_phases": ["spec"], "delivery_results": ["spec.md"],
            }),
            ("4", "后续是否保持现有接口名？", "保持不变。", {}),
        ])
        typed_only_ev = self._produce_ev("C-TYPED", "r-typed", [
            ("3", gate, "只要 Spec 机器范围不要正文", {
                "delivery_status": "determined", "delivery_option": "spec_plan",
                "delivery_phases": ["spec"], "delivery_results": [],
            }),
        ])
        unk_ev = self._produce_ev("C-UNK", "r-unk", [
            ("3", gate, "还没决定", {
                "delivery_status": "undetermined", "delivery_reason": "需确认是否需要 Plan",
            }),
        ])

        with mock.patch.object(end_target, "story_delivery", return_value=(True, [])):
            # 1) 双正文仅完成 spec.md 未到 plan.md：绝不合签 Plan
            dual_res = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=self.feature,
                               blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=dual_ev)
            self.assertFalse(dual_res["reached"])
            self.assertEqual("pending", dual_res["authorized_outcome"]["status"])
            self.assertEqual("closed", dual_res["units"][0]["phases"]["spec"]["state"])
            self.assertEqual("open", dual_res["units"][0]["phases"]["plan"]["state"])

            # 2) 主持明示「我只要 Spec 正文」spec_only（且后续普通回复不覆盖）
            spec_at_spec = observe(self.root, {"kind": "phase", "phase": "spec"}, feature=self.feature,
                                   blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=spec_only_ev)
            self.assertTrue(spec_at_spec["reached"], spec_at_spec["missing"])
            self.assertEqual("met", spec_at_spec["authorized_outcome"]["status"])
            self.assertEqual([], spec_at_spec["available_next"])

            spec_at_plan = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=self.feature,
                                   blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=spec_only_ev)
            self.assertFalse(spec_at_plan["reached"])
            self.assertEqual("met", spec_at_plan["authorized_outcome"]["status"])
            self.assertTrue(spec_at_plan["available_next"])
            self.assertTrue(any("尚未覆盖观察终点 phase:plan" in m for m in spec_at_plan["missing"]), spec_at_plan["missing"])

            # 3) typed-only（expected_results=[]）
            typed_res = observe(self.root, {"kind": "phase", "phase": "spec"}, feature=self.feature,
                                blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=typed_only_ev)
            self.assertTrue(typed_res["reached"], typed_res["missing"])
            self.assertEqual([], typed_res["delivery_selection"]["expected_results"])
            self.assertEqual([], typed_res["authorized_outcome"]["expected_results"])

            # 4) 主持明示 undetermined
            unk_res = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=self.feature,
                              blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=unk_ev)
            self.assertFalse(unk_res["reached"])
            self.assertTrue(unk_res.get("scope_undetermined"))
            self.assertEqual("undetermined", unk_res["authorized_outcome"]["status"])
            self.assertEqual("需确认是否需要 Plan", unk_res["delivery_selection"]["reason"])
            self.assertTrue(unk_res["available_next"])

    def test_s22_story_initiated_non_plan_and_unregistered_story_flow_gaps(self) -> None:
        obs = REPO_ROOT / "test" / "scripts" / "observe_target.mjs"
        # 1) --story-initiated 且缺 story-flow.json → phase:spec / phase:plan / design_handoff / submit 全部报缺口
        missing_feat = "AR-MISSING-FLOW"
        gate = "交付门通过，请选择后续目标：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进"
        for idx, (phases_arg, opt_id, ph_list, res_list) in enumerate((
            ("spec", "spec_plan", ["spec"], ["spec.md"]),
            ("spec,plan", "spec_plan", ["spec", "plan"], ["spec.md", "plan.md"]),
            ("", "design_handoff", None, None),
            ("", "submit", None, None),
        ), start=1):
            ev = self._produce_ev(
                f"C-NOFLOW-{idx}", f"r-nf-{idx}",
                [("1", gate, opt_id, {
                    "delivery_status": "determined", "delivery_option": opt_id,
                    **({"delivery_phases": ph_list} if ph_list is not None else {}),
                    **({"delivery_results": res_list} if res_list is not None else {}),
                })],
                feature=missing_feat,
            )
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
                json.dump(ev, f, ensure_ascii=False)
                ev_path = Path(f.name)
            try:
                proc = subprocess.run(
                    ["node", str(obs), str(self.root), BLUEPRINT, phases_arg,
                     "--feature", missing_feat, "--story-initiated", "--user-choice-evidence", str(ev_path)],
                    capture_output=True, text=True, encoding="utf-8", timeout=120,
                )
                self.assertEqual(0, proc.returncode, proc.stderr)
                payload = json.loads(proc.stdout)
                self.assertTrue(any("state.json" in p for p in payload["problems"]), (phases_arg, opt_id, payload))
            finally:
                ev_path.unlink(missing_ok=True)

        # 2) 已登记 Story 下 design_handoff 核统一 AR/story.md 绑定；非 --story-initiated 普通 PRD 入口不受影响
        dh_proc = subprocess.run(
            ["node", str(obs), str(self.root), BLUEPRINT, "", "--feature", self.feature, "--story-initiated"],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(0, dh_proc.returncode, dh_proc.stderr)
        dh_payload = json.loads(dh_proc.stdout)
        self.assertEqual([], dh_payload["problems"])
        self.assertTrue(dh_payload["units"][0]["requirement_binding"]["ok"], dh_payload["units"][0])
        self.assertEqual("exact_bytes", dh_payload["units"][0]["requirement_binding"]["proof_level"])

        prd_proc = subprocess.run(
            ["node", str(obs), str(self.root), BLUEPRINT, "spec"],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(0, prd_proc.returncode, prd_proc.stderr)
        prd_payload = json.loads(prd_proc.stdout)
        self.assertEqual([], prd_payload["problems"])
        self.assertNotIn("requirement_binding", prd_payload["units"][0])

    def test_s22_transferred_run_rejects_trim_only_whitespace_drift_and_checks_identity(self) -> None:
        obs = REPO_ROOT / "test" / "scripts" / "observe_target.mjs"
        copy = Path(self._tmp.name) / "transferred_run_proj"
        shared_state.copy_tree(_pre_accepted_plan_tree(), copy)
        physical_framework(copy)
        (copy / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")
        register_real_story(copy, self.feature)

        cu_req_tr = prep_cu_req(copy, req_file=self.story_rel, ux="")
        prep_scope = native_cli(copy, "scripts/goal-mode-entry.ts", "--project-root", str(copy),
                                "--framework-root", str(copy / "framework"), "--feature", CU,
                                "--prepare-scope", "--completion-target", "request",
                                "--requested-phases", "spec,plan",
                                "--requested-results", "spec.md", "--requested-results", "plan.md",
                                "--requirement-file", cu_req_tr)
        self.assertEqual(0, prep_scope.returncode, prep_scope.stdout[-1200:] + prep_scope.stderr[-600:])
        kt = str(copy / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs")
        fr = subprocess.run(["node", kt, "--project-root", str(copy), "--feature", CU, "--freeze-scope"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)

        prep_run = native_cli(copy, "scripts/goal-mode-entry.ts", "--project-root", str(copy),
                              "--framework-root", str(copy / "framework"), "--feature", CU,
                              "--prepare-run", "--adapter", "codex", "--run-mode", "attended",
                              "--requirement-file", cu_req_tr)
        self.assertEqual(0, prep_run.returncode, prep_run.stdout[-1200:] + prep_run.stderr[-600:])

        def run_obs() -> dict:
            proc = subprocess.run(
                ["node", str(obs), str(copy), BLUEPRINT, "spec,plan", "--feature", self.feature, "--story-initiated"],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(0, proc.returncode, proc.stderr)
            return json.loads(proc.stdout)

        # 1) 逐字节相等 → exact_bytes 且 ok=True
        exact_payload = run_obs()
        u0 = exact_payload["units"][0]
        self.assertEqual("run", u0["scope"]["source"])
        self.assertTrue(u0["requirement_binding"]["ok"], u0["requirement_binding"])
        self.assertEqual("exact_bytes", u0["requirement_binding"]["proof_level"])

        # 2) 仅首尾空白/换行不同（旧 .trim() 会放行）→ 严格拒收并标注 normalized_text_only
        req_abs = copy / cu_req_tr
        orig_req = req_abs.read_bytes()
        try:
            req_abs.write_bytes(orig_req + b"\n")
            ws_payload = run_obs()
            ws_bind = ws_payload["units"][0]["requirement_binding"]
            self.assertFalse(ws_bind["ok"], ws_bind)
            self.assertEqual("normalized_text_only", ws_bind["proof_level"])
            self.assertTrue(any("normalized_text_only" in iss and "严格拒收" in iss for iss in ws_bind["issues"]), ws_bind)

            # 3) 正文实质篡改 → mismatch 且 ok=False
            req_abs.write_bytes(orig_req + b"\n<!-- altered -->")
            bad_payload = run_obs()
            bad_bind = bad_payload["units"][0]["requirement_binding"]
            self.assertFalse(bad_bind["ok"], bad_bind)
            self.assertEqual("mismatch", bad_bind["proof_level"])
        finally:
            req_abs.write_bytes(orig_req)

    def test_s26_followup_question_with_delivery_scope_keyword_preserves_host_decision(self) -> None:
        gate = "交付门通过，请选择后续目标：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进"
        ev = self._produce_ev("C-S26-PRESERVE", "r-s26-preserve", [
            ("3", gate, "只要 Spec 正文", {
                "delivery_status": "determined", "delivery_option": "spec_plan",
                "delivery_phases": ["spec"], "delivery_results": ["spec.md"],
            }),
            ("4", "这个接口请求 body 的交付范围字段怎么命名？", "字段名为 deliveryScope。", {}),
        ])
        hdd = ev.get("host_delivery_decision")
        self.assertIsInstance(hdd, dict, ev)
        self.assertEqual("spec_plan", hdd["option_id"])
        self.assertEqual(["spec"], hdd["phases"])
        self.assertEqual(["spec.md"], hdd["expected_results"])
        self.assertEqual("3", str(hdd["turn"]))
        self.assertEqual("只要 Spec 正文", hdd["text"])

        with mock.patch.object(end_target, "story_delivery", return_value=(True, [])):
            at_spec = observe(self.root, {"kind": "phase", "phase": "spec"}, feature=self.feature,
                              blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=ev)
            at_plan = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=self.feature,
                              blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=ev)
        self.assertTrue(at_spec["reached"], at_spec["missing"])
        self.assertEqual("met", at_spec["authorized_outcome"]["status"])
        self.assertFalse(at_plan["reached"])
        self.assertEqual("met", at_plan["authorized_outcome"]["status"])
        self.assertTrue(any(a.get("action") == "conclude_by_host" for a in at_plan["available_next"]),
                        at_plan["available_next"])


class S26ContractsOnlyTypedDeliveryTests(unittest.TestCase):
    """S26：合法机器产物名称（如 contracts.yaml，不写 plan.md）端到端闭环、篡改与缺失拒判。"""

    def test_s26_contracts_only_delivery_passes_when_verified_and_fails_when_tampered_or_missing(self) -> None:
        import io  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s26-contracts-") as td:
            root = Path(td) / "p"
            shared_state.copy_tree(_pre_accepted_plan_tree(), root)
            physical_framework(root)
            unit = root / "doc" / "features" / BLUEPRINT / UNIT
            (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")

            feature = BLUEPRINT
            story_rel = f"doc/features/{feature}/AR/story.md"
            register_real_story(root, feature)

            prep = native_cli(root, "scripts/prepare-blueprint-design.ts", "--feature", CU, "--phase", "plan",
                            "--project-root", str(root), "--framework-root", str(root / "framework"))
            self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
            cu_bytes = (unit / "change-unit.yaml").read_bytes()
            cu = yaml.safe_load(cu_bytes)
            impl = f"planned:{EXPLORED[0]}#HomeRepository.refreshBalance"
            test_ref = "planned:02-Feature/WalletMain/src/test/HomeRepository.test.ets#refreshBalance"
            contracts = yaml.safe_load((unit / "contracts.yaml").read_text(encoding="utf-8"))
            contracts["change_unit"] = {
                "change_unit_ref": {"artifact": "change-unit@1", "component_id": cu["component_id"], "blueprint_id": cu["blueprint_id"],
                                    "change_unit_id": cu["change_unit_id"], "revision": cu["revision"],
                                    "artifact_sha256": "sha256:" + hashlib.sha256(cu_bytes).hexdigest()},
                "predicate_mappings": [{"predicate_id": x["predicate_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                       for x in cu.get("target_predicates") or []],
                "provide_mappings": [{"provide_id": x["provide_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                     for x in cu.get("provides") or []],
                "design_ref_mappings": [{"design_ref": ref, "implementation_refs": [impl], "verification_refs": [test_ref]}
                                        for ref in cu["design_refs"]],
            }
            contracts_path = unit / "contracts.yaml"
            contracts_path.write_text(yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")
            use_cases_path = unit / "use-cases.yaml"
            use_cases_path.write_text(yaml.safe_dump({
                "schema_version": "use-cases@1",
                "feature": CU,
                "source": contracts.get("source"),
                "coordinator": "HomeRepository",
                "ui_bindings": [{"ui": "HomePage", "role": "owner"}],
                "use_cases": [{
                    "id": "uc-balance-refresh",
                    "name": "返回首页余额刷新",
                    "description": "返回首页时触发余额刷新",
                    "coordinator": "HomeRepository",
                    "ui_bindings": [{"ui": "HomePage", "role": "entry", "user_actions": []}],
                    "state_model": {"phases": ["idle", "loading", "ready"]},
                    "branches": [{
                        "id": "br-refresh-ok",
                        "scenario": "正常返回首页刷新",
                        "expected_phase_seq": ["idle", "loading", "ready"],
                        "linked_acceptance": ["AC-001"],
                    }],
                }],
            }, allow_unicode=True, sort_keys=False), encoding="utf-8")

            cu_req_s26 = prep_cu_req(root, req_file=story_rel, ux="")
            scope_proc = native_cli(root, "scripts/goal-mode-entry.ts", "--project-root", str(root),
                                    "--framework-root", str(root / "framework"), "--feature", CU,
                                    "--prepare-scope", "--completion-target", "request",
                                    "--requested-phases", "plan",
                                    "--requested-results", "contracts.yaml", "--requested-results", "use-cases.yaml",
                                    "--requirement-file", cu_req_s26)
            self.assertEqual(0, scope_proc.returncode, scope_proc.stdout[-1200:] + scope_proc.stderr[-600:])
            kt = str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs")
            fr = subprocess.run(["node", kt, "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
            self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)
            fp_proc = subprocess.run(["node", "--input-type=module", "-e", FINGERPRINT, str(root), str(unit / "execution-scope.json")],
                                     capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(0, fp_proc.returncode, fp_proc.stderr)
            fp = fp_proc.stdout.strip()

            fid_init = native_cli(root, "scripts/fidelity-intent-init.ts", "--project-root", str(root),
                                  "--feature", CU, "--requirement-file", cu_req_s26)
            self.assertEqual(0, fid_init.returncode, fid_init.stdout + fid_init.stderr)
            rows = "".join(f"| {r} | 已核 {r.rsplit('/', 1)[-1]} | 承接首页余额刷新 |\n" for r in EXPLORED)
            (unit / "context").mkdir(exist_ok=True)
            (unit / "context" / "facts.md").write_text(
                f'---\nschema_version: "1.1"\nfeature: "{CU}"\nphase: "plan"\nestablished_by: "plan"\n'
                f'frozen_scope_fingerprint: "{fp}"\nready_to_produce: true\nhas_blocker_coverage_risk: false\n'
                'key_inputs_read:\n  - "paths.module_catalog — 已读"\n  - "build-profile.json5 — 已读"\n'
                '  - "module.json5 — 已读"\nsource_code_paths:\n' + "".join(f"  - {r}\n" for r in EXPLORED)
                + 'exploration_mode: "sequential"\nchange_intent: "feature"\nestimated_loc_delta: 20\n'
                'touches_layers: ["02-Feature"]\nadds_new_exports: false\nsingle_function_scope: true\n'
                'decisions_unlocked:\n  - "HomeRepository.refreshBalance 承接返回首页刷新"\n'
                'subagents_used: ""\nsearches_performed_estimate: 10\nfiles_inspected_count: 10\n---\n\n'
                '## Code Facts\n\n| 路径 | 发现的事实 | 对本阶段产出的影响 |\n|------|-----------|------------------|\n' + rows,
                encoding="utf-8",
            )
            # 刻意不写 plan/plan.md，仅以 contracts.yaml 走完 plan 原生门禁与 check-receipt
            self.assertFalse((unit / "plan" / "plan.md").exists())
            ph = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
            p_sum = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(p_sum.get("verifier_request"), ph.stdout[-2000:] + ph.stderr[-600:])
            p_req = json.loads((root / p_sum["verifier_request"]).read_text(encoding="utf-8"))
            (root / p_sum["verifier_report"]).write_text(
                APlanClosesThroughTheNativeRequest.stand_in((root / p_req["prompt_path"]).read_text(encoding="utf-8"), p_req["subject_id"]),
                encoding="utf-8",
            )
            rcp = native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "plan")
            self.assertEqual(0, rcp.returncode, rcp.stdout[-1500:] + rcp.stderr[-600:])

            bundle = Path(td) / "suite"
            run_dir = bundle / "cases" / "C-CONTRACTS" / "r-contracts"
            (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
            (run_dir / "cli-runtime/cr-1/request.json").write_text(
                json.dumps({"cli": "dsh", "prompt": f"/story init {feature}", "session_id": None}), encoding="utf-8")
            (run_dir / "cli-runtime/cr-1/run.json").write_text(
                json.dumps({"created_at": "2026-12-06T03:00:00+00:00"}), encoding="utf-8")
            record = {"case": "C-CONTRACTS", "feature": feature, "run_id": "r-contracts",
                      "workspace": str(root), "status": rmc.WAITING_STATUS,
                      "last_awaiting": {"turn": "3", "kind": "story_gate", "prompt": "请选择交付范围"}}
            suite = {"suite_id": "suite-s26-c", "bundle_root": str(bundle),
                     "case_states": {"C-CONTRACTS": record}, "events": []}
            with mock.patch.object(rmc, "load_suite", return_value=(bundle, suite)), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True, "delivered": []}, "", "")), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(0, rmc.command_reply(
                    "suite-s26-c", "C-CONTRACTS", "只要 contracts.yaml 机器产物", run_id="r-contracts", turn="3",
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["spec", "plan"], delivery_results=["contracts.yaml"],
                ))
            ev = rc.collect_segment_user_choice_evidence(
                "C-CONTRACTS", run_id="r-contracts", segment="initial",
                case_dir=bundle / "cases" / "C-CONTRACTS", run_dir=run_dir,
            )
            self.assertEqual(["contracts.yaml"], ev["host_delivery_decision"]["expected_results"])

            with mock.patch.object(end_target, "story_delivery", return_value=(True, [])):
                ok = observe(root, {"kind": "phase", "phase": "plan"}, feature=feature,
                             blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=ev)
                self.assertTrue(ok["reached"], ok["missing"])
                self.assertEqual("met", ok["authorized_outcome"]["status"])
                self.assertEqual(["contracts.yaml"], ok["authorized_outcome"]["expected_results"])
                plan_native = ok["units"][0]["phases"]["plan"]["native"]
                self.assertFalse(plan_native["artifact"]["expected"])
                c_art = plan_native["expected_artifacts"]["contracts.yaml"]
                self.assertTrue(c_art["exists"] and c_art["non_empty"])
                self.assertTrue(c_art["manifest_matches"])
                self.assertTrue(plan_native["verifier"]["ok"])

                # 仅授权 plan 阶段（delivery_phases=["plan"]）+ contracts.yaml：
                # authorized_outcome=met（plan+contracts.yaml 成立，不要求 plan.md），reached=False（尚未覆盖 spec）
                ev_plan_only = {
                    **ev,
                    "host_delivery_decision": {**ev["host_delivery_decision"], "phases": ["plan"]},
                }
                plan_only = observe(root, {"kind": "phase", "phase": "plan"}, feature=feature,
                                    blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=ev_plan_only)
                self.assertFalse(plan_only["reached"])
                self.assertEqual("met", plan_only["authorized_outcome"]["status"])
                self.assertTrue(any("缺少 spec" in m for m in plan_only["missing"]), plan_only["missing"])
                self.assertTrue(any(a.get("action") == "conclude_by_host" for a in plan_only["available_next"]))

                # 篡改 contracts.yaml → verifier 材料与物证清单立即拒判
                kept_contracts = contracts_path.read_bytes()
                try:
                    tampered = yaml.safe_load(kept_contracts.decode("utf-8"))
                    tampered["change_unit"]["predicate_mappings"][0]["implementation_refs"] = ["planned:tampered#Bad"]
                    contracts_path.write_text(yaml.safe_dump(tampered, allow_unicode=True, sort_keys=False), encoding="utf-8")
                    bad_tamper = observe(root, {"kind": "phase", "phase": "plan"}, feature=feature,
                                         blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=ev)
                    self.assertFalse(bad_tamper["reached"])
                    self.assertEqual("pending", bad_tamper["authorized_outcome"]["status"])
                    self.assertFalse(bad_tamper["units"][0]["phases"]["plan"]["native"]["verifier"]["ok"])

                    contracts_path.unlink()
                    bad_missing = observe(root, {"kind": "phase", "phase": "plan"}, feature=feature,
                                          blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=ev)
                    self.assertFalse(bad_missing["reached"])
                    self.assertTrue(any("contracts.yaml" in m and "缺失或为空" in m for m in bad_missing["missing"]),
                                    bad_missing["missing"])
                finally:
                    contracts_path.write_bytes(kept_contracts)

                # S30：use-cases.yaml 归属 Plan（command_reply + 独立观察 + 物证/篡改拒绝，与 Maison 固定口径一致）
                uc_ev = {
                    **ev,
                    "host_delivery_decision": {
                        **ev["host_delivery_decision"],
                        "phases": ["plan"],
                        "expected_results": ["use-cases.yaml"],
                    },
                }
                uc_ok = observe(root, {"kind": "phase", "phase": "plan"}, feature=feature,
                                blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=uc_ev)
                self.assertEqual("met", uc_ok["authorized_outcome"]["status"], uc_ok["authorized_outcome"])
                uc_art = uc_ok["units"][0]["phases"]["plan"]["native"]["expected_artifacts"]["use-cases.yaml"]
                self.assertTrue(uc_art["exists"] and uc_art["non_empty"] and uc_art["manifest_matches"], uc_art)
                self.assertTrue(uc_ok["units"][0]["phases"]["plan"]["native"]["verifier"]["ok"])

                kept_uc = use_cases_path.read_bytes()
                try:
                    use_cases_path.write_text(kept_uc.decode("utf-8") + "\n# tampered use-cases\n", encoding="utf-8")
                    uc_tampered = observe(root, {"kind": "phase", "phase": "plan"}, feature=feature,
                                          blueprint=BLUEPRINT, start_phase="story", user_choice_evidence=uc_ev)
                    self.assertEqual("pending", uc_tampered["authorized_outcome"]["status"])
                    self.assertFalse(uc_tampered["units"][0]["phases"]["plan"]["native"]["verifier"]["ok"])
                finally:
                    use_cases_path.write_bytes(kept_uc)


if __name__ == "__main__":
    unittest.main()
