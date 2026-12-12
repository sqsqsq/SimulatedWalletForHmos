"""用例终点在真实工程上的观测：到了就闭合，没到就说清缺在哪（test/scripts/end_target.py）。

用 demo Framework 与夹具蓝图（`wallet-balance-refresh`，一个施工单位）在临时工程里走原生入口：
阶段终点逐施工单位看原生范围与完成回执；需求交付终点复用真实的「审查 → 登记 → 交付门」正常链。
多施工单位的汇总只替换原生观测的结果，核扩展这一侧怎么消费：有一个没到，整单就没到。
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


LOCAL = {"kind": "story", "delivery": "local"}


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
        fr = subprocess.run(["node", "--input-type=module", "-e", FREEZE, str(root), CU],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        assert fr.returncode == 0, fr.stderr[-800:]
        cls.author(root, unit)
        cls.harness = native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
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

        # 同一 formal run 的 required set 与扩展报告检查读取值逐项对账：替身按必审表逐项声明，报告检查读的就是这份报告
        declared = re.findall(r"^          - (.+)$", self.reply, re.M)
        self.assertEqual(APlanClosesThroughTheNativeRequest.required_keys(self.prompt), declared)
        self.assertEqual(self.before["verifier_subject_id"], re.search(r"^verifier_subject_id: (\S+)$", self.reply, re.M).group(1))
        self.assertEqual([], self.check_report(self.root))
        kept_report = self.report.read_bytes()
        try:
            self.report.write_text(self.reply.replace("测试替身回复", "篡改后的首报", 1), encoding="utf-8")
            self.assertTrue(any("C08" in p for p in self.check_report(self.root)))
        finally:
            self.report.write_bytes(kept_report)
        self.assertEqual([], self.check_report(self.root))

        # 同一 formal request 上 observer 读到的与原生 facts、报告读取一致：Spec 复用、Plan 已收口且物证新鲜
        facts = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
        self.assertTrue(facts["reached"], facts["missing"])
        self.assertEqual("reused", facts["units"][0]["phases"]["spec"]["state"])
        self.assertEqual("closed", facts["units"][0]["phases"]["plan"]["state"])
        self.assertEqual("fresh", facts["units"][0]["phases"]["plan"]["native"]["freshness"]["verdict"])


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
    4. 修订链断裂与转交指纹失配经同一 observer 拒绝到达（修订后事后转交见 `PostRevisionTransferRejectedTests`）。"""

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
        def doc_tree() -> dict[str, bytes]:
            doc = self.root / "doc"
            return {p.relative_to(doc).as_posix(): p.read_bytes() for p in doc.rglob("*") if p.is_file()}

        # 1) 不带 MAISON_GOAL_RUN_ID：逐 CU 读当前转交权威，Spec reused、Plan closed/fresh
        tree_before = doc_tree()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MAISON_GOAL_RUN_ID", None)
            facts = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
        self.assertTrue(facts["reached"], facts["missing"])
        phases = facts["units"][0]["phases"]
        self.assertEqual("reused", phases["spec"]["state"])
        self.assertEqual("closed", phases["plan"]["state"])
        self.assertEqual("executed", phases["plan"]["native"]["kind"])
        self.assertEqual("fresh", phases["plan"]["native"]["freshness"]["verdict"])
        self.assertEqual(tree_before, doc_tree(), "成功观测回写了被测工程的盘面")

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
            tree_before_bad = doc_tree()
            bad = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
            self.assertFalse(bad["reached"])
            self.assertTrue(any("执行范围读不出" in m for m in bad["missing"]), bad["missing"])
            self.assertEqual(tree_before_bad, doc_tree(), "身份失败的观测回写了被测工程的盘面")
        finally:
            scope_path.write_bytes(kept_scope)

        # 5) 同一身份错误样本经实际 observer 的 revision / binding 进入拒绝路径：修订链断裂与转交指纹失配都不算到达
        journal = self.unit / "goal-runs" / self.successor_id / "events.jsonl"
        kept_journal = journal.read_bytes()
        try:
            raw_lines = kept_journal.decode("utf-8").splitlines(keepends=True)
            idx = next(i for i, line in enumerate(raw_lines) if line.strip() and json.loads(line).get("type") == "scope_revised")
            kept_line = raw_lines[idx]
            raw_lines[idx] = re.sub(r'("previous_scope_fingerprint"\s*:\s*")[^"]*(")', r"\g<1>" + "0" * 64 + r"\g<2>",
                                    raw_lines[idx], count=1)
            self.assertNotEqual(kept_line, raw_lines[idx], "没改到修订事件的前序指纹")
            journal.write_text("".join(raw_lines), encoding="utf-8")
            broken = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
            self.assertFalse(broken["reached"], "修订链断裂被误判到达")
            self.assertTrue(any("执行范围读不出" in m for m in broken["missing"]), broken["missing"])
        finally:
            journal.write_bytes(kept_journal)
        kept_scope = scope_path.read_bytes()
        try:
            doc = json.loads(kept_scope.decode("utf-8"))
            doc["transfers"][-1]["scope_fingerprint"] = "0" * 64
            scope_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            mismatched = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, start_phase="spec")
            self.assertFalse(mismatched["reached"], "转交指纹与出生范围失配被误判到达")
            self.assertTrue(any("执行范围读不出" in m for m in mismatched["missing"]), mismatched["missing"])
        finally:
            scope_path.write_bytes(kept_scope)


class TheStoryToPlanTargetAggregatesPlanAndStory(unittest.TestCase):
    """2.0.8 S06/R1：Story 起手到可交开发 Plan（start_phase=story + end_at=phase:plan）的同一聚合终点。

    在原生接受的新施工单位上显式请求 `--requested-results plan.md`，经正式 harness、测试替身报告与
    `check-receipt.ts` 收口，核对：
    1) 正例：Plan 在执行链、requested_results 含 plan.md、plan/plan.md 非空、原生已签 verifier PASS、
       Spec 合法复用且当前 Story 交付门通过 → reached=True；
    2) 反例：Plan 当前但 Story 交付门失效、plan/plan.md 缺失、已签 verifier 报告 subject 篡改
       → 全部 reached=False 且点名缺项（只冻结 Spec 与多 CU 一短的反例见 `OneUnitShortIsNotTheWholeRequirement`）。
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
        # 1) 正例：同一实际已登记状态，真实 Story 交付门通过 + Plan 完整收口 → reached=True
        ok = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT, start_phase="story")
        self.assertTrue(ok["reached"], ok["missing"])
        self.assertTrue(ok.get("story_plan_target"))
        self.assertEqual({"ok": True, "kind": "local", "missing": []}, ok.get("delivery"))
        self.assertEqual("reused", ok["units"][0]["phases"]["spec"]["state"])
        self.assertEqual("closed", ok["units"][0]["phases"]["plan"]["state"])
        self.assertTrue(ok["units"][0]["phases"]["plan"]["native"]["verifier"]["ok"])
        self.assertTrue(ok["units"][0]["phases"]["plan"]["native"]["artifact"]["non_empty"])

        # 2) 反例：Plan 全部当前，但实际已登记的 AR/story.md 被改 → Story 单独阻断（还原原件，不另搭登记或第二条完成路径）
        story_md = self.root / "doc" / "features" / BLUEPRINT / "AR" / "story.md"
        kept_story = story_md.read_bytes()
        try:
            story_md.write_bytes(kept_story + b"\n<!-- real edit -->\n")
            stale_story = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT, start_phase="story")
            self.assertFalse(stale_story["reached"])
            self.assertFalse(stale_story["delivery"]["ok"])
            self.assertTrue(any("当前 Story 交付门未通过" in m and "在成文登记之后改过" in m for m in stale_story["missing"]),
                            stale_story["missing"])
            self.assertEqual("closed", stale_story["units"][0]["phases"]["plan"]["state"], "Plan 自身没变，不该被 Story 缺口拖成 open")
        finally:
            story_md.write_bytes(kept_story)

        # 3) 反例：删掉 plan/plan.md（Story 交付门照常通过）→ Plan 单独阻断，报缺 Plan 正文
        plan_md = self.unit / "plan" / "plan.md"
        kept_plan = plan_md.read_bytes()
        try:
            plan_md.unlink()
            no_plan_md = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT, start_phase="story")
            self.assertFalse(no_plan_md["reached"])
            self.assertTrue(no_plan_md["delivery"]["ok"], "Story 交付门不该跟着 Plan 缺口一起失败")
            self.assertTrue(any("plan.md" in m and "缺失或为空" in m for m in no_plan_md["missing"]), no_plan_md["missing"])
            pending = review_inputs(self.root)      # 原生必须结果仍列 plan/plan.md，review 输入把它标成待件
            self.assertIn("plan/plan.md", pending["requiredOutputs"])
            self.assertFalse(pending["hasPlan"])
        finally:
            plan_md.write_bytes(kept_plan)

        # 4) 反例：篡改已签 verifier 报告的 subject_id → 原生 loadVerifierEvidenceForSubject 拒绝
        kept_report = self.report_path.read_bytes()
        try:
            self.report_path.write_text(
                kept_report.decode("utf-8").replace("verifier_subject_id: ", "verifier_subject_id: tampered-"),
                encoding="utf-8",
            )
            bad_ver = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT, start_phase="story")
            self.assertFalse(bad_ver["reached"])
            self.assertTrue(bad_ver["delivery"]["ok"], "Story 交付门不该跟着 Plan 签名缺口一起失败")
            self.assertFalse(bad_ver["units"][0]["phases"]["plan"]["native"]["verifier"]["ok"])
        finally:
            self.report_path.write_bytes(kept_report)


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

        def human_doc() -> str:
            return rev_path.read_text(encoding="utf-8")

        def section(title: str) -> str:
            """人读件里的一节（到下一个同级标题之前）：关系表与整体关系图、逻辑视图的设计对象表各是一节。"""
            return human_doc().split(title, 1)[1].split("\n#### ", 1)[0]

        # 1) 准入蓝图 + 同版投影：CLI 放行；人读件的业务图与对应文段都是当前这一版设计
        c1, pub1, doc1, bp1 = probe()
        self.assertEqual((0, [], "current", "valid"), (c1, pub1, doc1, bp1["projection"]["status"]))
        self.assertEqual(bp_id, bp1["blueprint_ref"]["blueprint_id"])
        self.assertEqual((f"doc/features/{bp_id}/blueprint/component-blueprint.yaml",
                          f"doc/features/{bp_id}/blueprint/component-blueprint.review.md"),
                         (bp1["canonical_path"], bp1["projection"]["path"]))
        self.assertIn(f"artifact_sha256: {bp1['blueprint_ref']['artifact_sha256']}", human_doc())
        relations = section("#### 各视图的显式联系")
        self.assertIn("| balance-implemented-by-module | view:logical/node:wallet-balance | view:development/node:wallet-main-module |", relations)
        self.assertIn('n1["wallet-balance（逻辑）"]', relations)
        self.assertIn('n2["wallet-main-module（开发）"]', relations)
        self.assertIn("n1 -->|implemented_by| n2", relations)
        self.assertIn("| wallet-balance | — / wallet-team | static balance | refreshed balance |", section("#### 逻辑视图"))

        # 2) 设计改版（余额节点起了业务名）而投影没重建：CLI 判失鲜并点名来源变化，人读件里还是旧图
        kept_bp = bp_path.read_text(encoding="utf-8")
        bp_path.write_text(kept_bp.replace("      - node_id: wallet-balance\n        owner: wallet-team\n",
                                           "      - node_id: wallet-balance\n        label: 余额卡片\n        owner: wallet-team\n", 1),
                          encoding="utf-8")
        c2, pub2, doc2, bp2 = probe()
        self.assertEqual((1, ["publication_derived_from_mismatch"], "stale", "stale"),
                         (c2, pub2, doc2, bp2["projection"]["status"]))
        self.assertIn('n1["wallet-balance（逻辑）"]', section("#### 各视图的显式联系"))
        self.assertNotIn("余额卡片", human_doc())

        # 2b) 只把文首来源摘要改成新版：图与文段还是旧的，仍判失鲜（旧图不靠改摘要通过）
        kept_rev = human_doc()
        new_sha = "sha256:" + hashlib.sha256(bp_path.read_bytes()).hexdigest()
        rev_path.write_text(kept_rev.replace(f"artifact_sha256: {bp1['blueprint_ref']['artifact_sha256']}",
                                             f"artifact_sha256: {new_sha}"), encoding="utf-8")
        c2b, pub2b, doc2b, bp2b = probe()
        self.assertEqual((1, ["publication_projection_content_mismatch"], "stale", "stale"),
                         (c2b, pub2b, doc2b, bp2b["projection"]["status"]))
        self.assertIn(f"artifact_sha256: {new_sha}", human_doc())
        self.assertIn('n1["wallet-balance（逻辑）"]', section("#### 各视图的显式联系"))

        # 2c) 按当前设计重建：恢复同版，人读件换成新图与对应文段
        design_kit.render_projection(root, bp_id, access)
        c2c, pub2c, doc2c, bp2c = probe()
        self.assertEqual((0, [], "current", "valid"), (c2c, pub2c, doc2c, bp2c["projection"]["status"]))
        self.assertIn(f"artifact_sha256: {new_sha}", human_doc())
        self.assertIn('n1["余额卡片（逻辑）"]', section("#### 各视图的显式联系"))
        self.assertIn("| 余额卡片 | — / wallet-team | static balance | refreshed balance |", section("#### 逻辑视图"))
        self.assertIn("- view:logical/node:wallet-balance：[余额卡片](#design-", human_doc())

        # 3) 篡改投影正文 → stale
        saved = rev_path.read_text(encoding="utf-8")
        rev_path.write_text(saved + "\n<!-- stale -->\n", encoding="utf-8")
        c3, pub3, doc3, bp3 = probe()
        self.assertEqual(1, c3)
        self.assertIn("publication_projection_content_mismatch", pub3)
        self.assertEqual(("stale", "stale"), (doc3, bp3["projection"]["status"]))
        rev_path.write_text(saved, encoding="utf-8")

        # 4) 草稿整体未准入但可读且投影同版 → 整体退出码 1 不得把投影判失效或挡草稿可读
        bp_doc = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        bp_doc["review_summary"]["admission"] = {"status": "fail", "layers": []}
        bp_path.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        design_kit.render_projection(root, bp_id, access)
        c4, pub4, doc4, bp4 = probe()
        self.assertEqual((1, [], "current", "ok", False, "valid"),
                         (c4, pub4, doc4, bp4["status"], bp4["admitted"], bp4["projection"]["status"]))
        self.assertEqual([], bp4["units"], "草稿分支应如实报零 CU")
        self.assertIn("尚未拆分。", human_doc())

        # 5) 损坏 CU 来源 → publication_change_units_unresolved
        cu_dir = root / f"doc/features/{bp_id}/cu-broken"
        cu_dir.mkdir(parents=True, exist_ok=True)
        (cu_dir / "change-unit.yaml").write_text("broken: [yaml\n", encoding="utf-8")
        c5, pub5, doc5, bp5 = probe()
        self.assertEqual(1, c5)
        self.assertIn("publication_change_units_unresolved", pub5)
        self.assertEqual(("stale", "stale"), (doc5, bp5["projection"]["status"]))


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
        cu_req_rel = prep_cu_req(tmp2, req_file=f"doc/features/{BLUEPRINT}/AR/story.md", ux="")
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
        self.assertEqual((0, 0), (self.spec_receipt.returncode, self.plan_receipt.returncode))   # 双稿都经原生 check-receipt 正确签收
        usage_before = APlanClosesThroughTheNativeRequest.usage_files(self.root, self.unit)
        ok = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                     start_phase="story", user_choice_evidence=dual_ev)
        self.assertTrue(ok["reached"], ok["missing"])
        self.assertEqual({"ok": True, "kind": "local", "missing": []}, ok["delivery"])
        self.assertEqual([], ok["available_next"], "已到终点时 observer 应允许停止")
        self.assertEqual(usage_before, APlanClosesThroughTheNativeRequest.usage_files(self.root, self.unit),
                         "观察改了使用记录")
        # 逐份核实际作者产物 SHA 与独立签名：两个已结束阶段各自复用原物证，不重跑
        spec_row, plan_row = ok["units"][0]["phases"]["spec"], ok["units"][0]["phases"]["plan"]
        self.assertEqual(("closed", "closed"), (spec_row["state"], plan_row["state"]))
        self.assertEqual((True, True), (spec_row["native"]["standalone"], plan_row["native"]["standalone"]))
        self.assertEqual(("fresh", "fresh"),
                         (spec_row["native"]["freshness"]["verdict"], plan_row["native"]["freshness"]["verdict"]))
        spec_art = spec_row["native"]["expected_artifacts"]["spec.md"]
        self.assertEqual(hashlib.sha256((self.unit / "spec" / "spec.md").read_bytes()).hexdigest(), spec_art["sha256"])
        self.assertTrue(spec_art["manifest_matches"], "spec 阶段物证清单没绑定当前作者产物")
        self.assertEqual((True, "PASS", 0), (spec_row["native"]["verifier"]["ok"], spec_row["native"]["verifier"]["verdict"],
                                              spec_row["native"]["verifier"]["blocker_count"]))
        plan_art = plan_row["native"]["expected_artifacts"]["plan.md"]
        self.assertEqual(hashlib.sha256((self.unit / "plan" / "plan.md").read_bytes()).hexdigest(), plan_art["sha256"])
        self.assertTrue(plan_art["manifest_matches"], "plan 阶段物证清单没绑定当前作者产物")
        self.assertEqual((True, "PASS", 0), (plan_row["native"]["verifier"]["ok"], plan_row["native"]["verifier"]["verdict"],
                                              plan_row["native"]["verifier"]["blocker_count"]))
        self.assertNotEqual(spec_row["native"]["verifier"]["subject_id"], plan_row["native"]["verifier"]["subject_id"],
                            "两份正文的独立签名必须各是各签发的那一份")

        # 续改旧稿：闭环后改写 spec/spec.md → 立即检测到材料与物证失效，已结束的 Plan 照旧复用
        spec_md = self.unit / "spec" / "spec.md"
        kept = spec_md.read_bytes()
        try:
            spec_md.write_text(kept.decode("utf-8") + "\n<!-- drift -->\n", encoding="utf-8")
            bad = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                          start_phase="story", user_choice_evidence=dual_ev)
            self.assertFalse(bad["reached"])
            self.assertFalse(bad["units"][0]["phases"]["spec"]["native"]["verifier"]["ok"])
            self.assertEqual(("open", "closed"),
                             (bad["units"][0]["phases"]["spec"]["state"], bad["units"][0]["phases"]["plan"]["state"]))
            self.assertTrue(any("spec" in m and "不再新鲜" in m for m in bad["missing"]), bad["missing"])
        finally:
            spec_md.write_bytes(kept)

        # 负例：略去 Spec 正文 → 两个阶段的机器回执都还是 PASS，整单仍不到，并点名缺的是 spec.md
        try:
            spec_md.unlink()
            gone = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                           start_phase="story", user_choice_evidence=dual_ev)
            self.assertFalse(gone["reached"])
            spec_gone, plan_gone = gone["units"][0]["phases"]["spec"], gone["units"][0]["phases"]["plan"]
            self.assertEqual((True, "PASS"), (spec_gone["native"]["completion"]["closure"],
                                              spec_gone["native"]["completion"]["verdict"]))
            self.assertEqual((True, "PASS"), (plan_gone["native"]["completion"]["closure"],
                                              plan_gone["native"]["completion"]["verdict"]))
            self.assertEqual((False, False), (spec_gone["native"]["expected_artifacts"]["spec.md"]["exists"],
                                              spec_gone["native"]["expected_artifacts"]["spec.md"]["non_empty"]))
            self.assertEqual(("open", "closed"), (spec_gone["state"], plan_gone["state"]))
            self.assertTrue(any("spec 产物" in m and "spec.md" in m and "缺失或为空" in m for m in gone["missing"]),
                            gone["missing"])
        finally:
            spec_md.write_bytes(kept)


class S18S19JointRegisteredStoryClosureTests(unittest.TestCase):
    """S18/S19 联合闭环：同一已登记 `AR/story.md`（真实 `story-flow.json` `story_written` + 未 mock `story_delivery`）
    贯通原生 `--prepare-scope --requirement-file AR/story.md`、`--freeze-scope`、双正文收口、
    `AR/story.md` 实字节绑定校验（含篡改字节与错绑独立 PRD 反例）。"""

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
        cls.cu_req_rel = prep_cu_req(root, req_file=cls.story_rel, ux="")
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

class S22HostDeliveryDecisionAndStrictStoryBindingTests(unittest.TestCase):
    """S22：Story 发起非 Plan 观察（缺 story-flow 时各终点报缺口、已登记 Story 的 design_handoff 绑定）
    及 transferred run 无 trim 逐字节绑定校验。"""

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


if __name__ == "__main__":
    unittest.main()
