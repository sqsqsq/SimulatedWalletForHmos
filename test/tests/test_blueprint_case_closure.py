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
    design_fixture.write_gaps(bp_dir / "AR" / "story-src")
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
        seen = {i for i, _ in native}
        ext = []
        if "semantic_checks:" in prompt:
            cur_cid = None
            for ln in prompt.split("semantic_checks:", 1)[1].splitlines():
                if ln and not ln[0].isspace():
                    break
                m_id = re.match(r"^  ([a-z][a-z0-9_]*):\s*$", ln)
                if m_id:
                    cur_cid = m_id.group(1)
                elif cur_cid:
                    m_sev = re.match(r"^    severity:\s*['\"]?(BLOCKER|MAJOR|MINOR)['\"]?\s*$", ln)
                    if m_sev:
                        if cur_cid not in seen:
                            ext.append((cur_cid, m_sev.group(1)))
                            seen.add(cur_cid)
                        cur_cid = None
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

        # 1) 切到 SVG 阅读视图：交付门明确标示 SVG 阅读视图且引导走 next，不直接发可执行 goal-mode-entry.ts
        self.assertEqual(0, self.run_node("view", "--mode", "svg").returncode)
        svg_deliver = self.check("--deliver")
        self.assertEqual(0, svg_deliver.returncode, svg_deliver.stdout + svg_deliver.stderr)
        self.assertIn("当前处于 SVG 阅读视图", svg_deliver.stdout)
        self.assertIn("story-cli next", svg_deliver.stdout)
        self.assertNotIn("goal-mode-entry.ts", svg_deliver.stdout)

        # 2) 切回 Mermaid：磁盘物理字节 SHA-256 与登记摘要一致，交付门不再标示 SVG 阅读视图
        self.assertEqual(0, self.run_node("view", "--mode", "mermaid").returncode)
        disk_sha = hashlib.sha256(self.story.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        self.assertEqual(reg_sha, disk_sha)
        ok_deliver = self.check("--deliver")
        self.assertEqual(0, ok_deliver.returncode, ok_deliver.stdout + ok_deliver.stderr)
        self.assertIn("当前 Story 交付资格通过", ok_deliver.stdout)
        self.assertNotIn("SVG 阅读视图", ok_deliver.stdout)
        self.assertIn("story-cli next", ok_deliver.stdout)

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
            "## 6. 异常/边界场景处理\n\n"
            "| 编号 | 异常场景 | 处理方式 |\n|---|---|---|\n"
            "| E1 | 余额查询失败 | 保留最近一次成功余额并提示状态 |\n"
            "| E2 | 查询超时 | 保留最近一次成功余额，返回首页可再次触发查询 |\n"
            "| E3 | 响应无有效余额 | 继续展示最近一次成功余额并提示状态 |\n\n"
            "## 7. 非功能性需求\n\n- 日志与埋点输出遵循脱敏规范，刷新日志含原始账户标识的比例为 0%（本夹具约束）。\n\n"
            "## 8. 验收标准\n\n"
            "- **AC-1** (F1): 返回首页触发余额刷新，账户卡片展示最新余额；失败时保留上次值。\n\n"
            "## 宿主扩展治理项\n\n"
            "### 技术约定\n\n- WalletMain 复用首页卡片与 HomeRepository 查询入口，仅更新卡片余额。\n\n"
            "### 规约\n\n- 查询失败与无效结果保留上次成功值，日志不记录原始账户标识。\n\n"
            "### 设计模式\n\n- 刷新依现有首页返回与数据仓协作，保持页面展示与数据查询分别负责。\n",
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

        self.assertEqual((0, 0), (self.spec_receipt.returncode, self.plan_receipt.returncode))   # 双稿都经原生 check-receipt 正确签收
        usage_before = APlanClosesThroughTheNativeRequest.usage_files(self.root, self.unit)
        ok = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                     start_phase="story")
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

        # S06：从同一 Feature 的真实 check-receipt 与两份 subject 跟到前台逐件结果（next / dispatch / phase-closure）
        cli_path = self.root / STORY_BUILD
        def run_cli(*args: str) -> tuple[int, dict]:
            p = subprocess.run(["node", str(cli_path), *args, "--project-root", str(self.root), "--json"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
            lines = [ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
            return p.returncode, (json.loads(lines[-1]) if lines else {"raw": p.stdout + p.stderr})

        c_nxt, nxt_ok = run_cli("next", "--feature", BLUEPRINT)
        self.assertEqual((0, "S6", "complete", "done"), (c_nxt, nxt_ok.get("stage"), nxt_ok.get("outcome"), nxt_ok.get("next")), nxt_ok)
        self.assertTrue(nxt_ok.get("request_scope_only"), f"独立 request 不得冒签全开发完成：{nxt_ok}")
        self.assertEqual("request", nxt_ok.get("completion_target"), nxt_ok)
        self.assertNotIn("全部 1 个活动 CU 已完成施工、验证与收尾", nxt_ok.get("reason", ""), nxt_ok)
        spec_rel = f"doc/features/{BLUEPRINT}/{UNIT}/spec/spec.md"
        plan_rel = f"doc/features/{BLUEPRINT}/{UNIT}/plan/plan.md"
        self.assertIn(spec_rel, nxt_ok.get("openable_artifacts") or [], nxt_ok)
        self.assertIn(plan_rel, nxt_ok.get("openable_artifacts") or [], nxt_ok)
        self.assertNotIn("pending_receipt_projections", nxt_ok, nxt_ok)
        closures = (nxt_ok.get("phase_closures") or {}).get(CU) or {}
        spec_cl, plan_cl = closures.get("spec") or {}, closures.get("plan") or {}
        for ph_name, cl in (("spec", spec_cl), ("plan", plan_cl)):
            self.assertTrue(cl.get("closed"), (ph_name, cl))
            self.assertEqual(("feature", None, None), (cl.get("owner"), cl.get("run_id"), cl.get("attempt_id")), cl)
            self.assertTrue(cl.get("scope_fingerprint") and cl.get("committed_at"), cl)
            self.assertEqual("3.1.0", cl.get("framework_version"), f"framework_version 须取真实框架版本而非 harness 1.0.0：{cl}")
            sum_sha = hashlib.sha256((self.unit / ph_name / "reports" / "summary.json").read_bytes()).hexdigest()
            self.assertEqual(sum_sha, cl.get("closure_fingerprint"), cl)
            self.assertEqual("passed", cl.get("receipt_status"), cl)
            self.assertEqual(("matched", True), (cl.get("receipt_check", {}).get("status"), cl.get("receipt_check", {}).get("matches_closure")), cl)
        self.assertNotEqual(spec_cl["verifier"]["subject_id"], plan_cl["verifier"]["subject_id"])

        c_dsp, dsp_ok = run_cli("dispatch", "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-only")
        self.assertEqual((0, True, True), (c_dsp, dsp_ok.get("ok"), dsp_ok.get("already_satisfied")), dsp_ok)
        self.assertEqual(sorted([spec_rel, plan_rel]), sorted(dsp_ok.get("openable_artifacts") or []), dsp_ok)

        # S06 / R8：phaseActionState 不再输出无消费者的 closure_committed；verifyCuDeliverables 只对明确项目路径或原生产物报欠，
        # 非登记自然语言/无结构绑定短语（含 "请交付 评审说明.md"、"请交付评审说明.md"、"导出格式支持.csv"、"v1.2"）一律归 unclassified_results 交原主会话核意；
        # 且 4 个前台出口（status / next / card / dispatch）在存在 unclassified_results 时一律不得答复 complete/done/already_satisfied=True
        s06_probe = subprocess.run([
            "node", "--input-type=module", "-e",
            "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
            "const [root, cu, bp, unit] = process.argv.slice(1);"
            "const fa = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
            "const st = fa.phaseActionState(root, cu, 'spec');"
            "const cross = fa.verifyCuDeliverables(root, cu, { requestedResults: [`doc/features/${bp}/other-unit/spec/spec.md`, 'spec.md', 'contracts.yaml', '支持新增/编辑', '展示金额（元/笔）', 'v1.2', '请交付 评审说明.md', '请交付评审说明.md', '导出格式支持.csv'], completionTarget: 'request', phaseChain: [] });"
            "const nullReq = fa.verifyCuDeliverables(root, cu, { completionTarget: 'request', phaseChain: [], reusedPhases: ['plan'], requiredOutputsByPhase: { plan: null }, phaseProducers: { plan: { run_id: null } }, goalRunId: 'fake-run-should-not-override' });"
            "const emptyReq = fa.verifyCuDeliverables(root, cu, { completionTarget: 'request', phaseChain: [], reusedPhases: ['plan'], requiredOutputsByPhase: { plan: [] }, phaseProducers: { plan: { run_id: null } }, goalRunId: 'fake-run-should-not-override' });"
            "process.stdout.write(JSON.stringify({ st, cross, nullReq, emptyReq }));",
            str(self.root), CU, BLUEPRINT, UNIT,
        ], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, s06_probe.returncode, s06_probe.stderr)
        s06_data = json.loads(s06_probe.stdout)
        self.assertNotIn("closure_committed", s06_data["st"], s06_data["st"])
        self.assertFalse(s06_data["cross"]["ok"], s06_data["cross"])
        self.assertIn(spec_rel, s06_data["cross"]["openable_artifacts"], s06_data["cross"])
        self.assertTrue(any("other-unit/spec/spec.md" in d["path"] for d in s06_data["cross"]["deficits"]), s06_data["cross"])
        uncls_reqs = [u["request"] for u in s06_data["cross"].get("unclassified_results", [])]
        for nl_tok in ("v1.2", "支持新增/编辑", "展示金额（元/笔）", "请交付 评审说明.md", "请交付评审说明.md", "导出格式支持.csv"):
            self.assertIn(nl_tok, uncls_reqs, f"未登记自然语言短语须统一归入 unclassified_results：{s06_data['cross']}")
            self.assertFalse(any(d["request"] == nl_tok for d in s06_data["cross"]["deficits"]), s06_data["cross"])
        self.assertTrue(s06_data["cross"].get("needs_owner_intent_check"), s06_data["cross"])
        self.assertFalse(s06_data["nullReq"]["ok"], f"required_outputs=null 不得视作空要求放行：{s06_data['nullReq']}")
        self.assertTrue(s06_data["emptyReq"]["ok"], f"required_outputs=[] 明确空数组应放行：{s06_data['emptyReq']}")
        plan_cl_runless = s06_data["emptyReq"]["phase_closures"]["plan"]
        self.assertEqual(("feature", "explicit_runless", None), (plan_cl_runless.get("owner"), plan_cl_runless.get("producer_run_state"), plan_cl_runless.get("run_id")), plan_cl_runless)

        # R8 四出口端到端核验：经原生 --prepare-scope 与 freezeFeatureExecutionScope 冻结含自然语言项 "请交付 评审说明.md" 的空链范围，
        # status / next / card / dispatch 四出口一律不得返回 complete/done/already_satisfied=True
        fscope_file = self.unit / "execution-scope.json"
        fyaml_file = self.unit / "feature.yaml"
        kept_fscope = fscope_file.read_bytes()
        kept_fyaml = fyaml_file.read_bytes()
        try:
            story_rel_u = f"doc/features/{BLUEPRINT}/{UNIT}/cu-requirement.md"
            prep_u = native_cli(self.root, "scripts/goal-mode-entry.ts", "--project-root", str(self.root),
                                "--framework-root", str(self.root / "framework"), "--feature", CU,
                                "--prepare-scope", "--overwrite", "--completion-target", "request",
                                "--requested-phases", "spec,plan",
                                "--requested-results", "spec.md", "--requested-results", "plan.md",
                                "--requested-results", "请交付 评审说明.md",
                                "--requirement-file", story_rel_u)
            self.assertEqual(0, prep_u.returncode, prep_u.stdout[-1200:] + prep_u.stderr[-600:])
            fscope_file.unlink()
            fr_u = subprocess.run([
                "node", "--input-type=module", "-e",
                "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, cu] = process.argv.slice(1);"
                "const fa = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "const n = fa.loadNative(root);"
                "const { resolveFeatureExecutionScope, featureScopeCandidateFingerprint } = n.module('scripts/utils/feature-track.ts');"
                "const { resolveWorkflowSpec } = n.module('workflow-loader.ts');"
                "const { freezeFeatureExecutionScope } = n.module('scripts/utils/feature-execution-scope.ts');"
                "const wf = resolveWorkflowSpec(n.root, { frameworkRoot: n.frameworkRoot });"
                "const scope = resolveFeatureExecutionScope(n.root, cu, wf, n.frameworkRoot);"
                "freezeFeatureExecutionScope({ projectRoot: n.root, feature: cu, scope, candidateFingerprint: featureScopeCandidateFingerprint(n.root, cu) });",
                str(self.root), CU,
            ], capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(0, fr_u.returncode, fr_u.stdout + fr_u.stderr)
            c_st_u, st_u = run_cli("status", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "action", "review-results", True, True),
                             (c_st_u, st_u.get("stage"), st_u.get("outcome"), st_u.get("next"), st_u.get("work_remaining"), st_u.get("needs_owner_intent_check")), st_u)
            self.assertTrue(any(u.get("request") == "请交付 评审说明.md" for u in (st_u.get("unclassified_results") or [])), st_u)
            c_nx_u, nx_u = run_cli("next", "--feature", BLUEPRINT)
            self.assertEqual((0, "action", "review-results", True, True),
                             (c_nx_u, nx_u.get("outcome"), nx_u.get("next"), nx_u.get("work_remaining"), nx_u.get("needs_owner_intent_check")), nx_u)
            self.assertIn("请交付 评审说明.md", nx_u.get("card", ""), nx_u)
            self.assertIn("未核实前不答复已完成", nx_u.get("card", ""), nx_u)
            c_dp_u, dp_u = run_cli("dispatch", "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-only")
            self.assertEqual((0, False, False, True),
                             (c_dp_u, dp_u.get("prepared"), dp_u.get("already_satisfied"), dp_u.get("needs_owner_intent_check")), dp_u)
            self.assertIsNone(dp_u.get("next_public_command"), dp_u)
            self.assertTrue(any(u.get("request") == "请交付 评审说明.md" for u in (dp_u.get("unclassified_results") or [])), dp_u)
        finally:
            fyaml_file.write_bytes(kept_fyaml)
            fscope_file.write_bytes(kept_fscope)

        # S06：原生拒绝未经授权扩阶段（--requested-phases spec,plan,coding）且保留原有双稿不动
        spec_md = self.unit / "spec" / "spec.md"
        plan_md = self.unit / "plan" / "plan.md"
        kept = spec_md.read_bytes()
        kept_plan = plan_md.read_bytes()
        c_exp, exp_blk = run_cli("dispatch", "--feature", CU, "--story-feature", BLUEPRINT, "--requested-phases", "spec,plan,coding", "--prepare-only")
        self.assertEqual((1, True, True), (c_exp, exp_blk.get("blocked"), exp_blk.get("explicit_change_mismatch")), exp_blk)
        self.assertEqual((kept, kept_plan), (spec_md.read_bytes(), plan_md.read_bytes()))

        # S06：仅去掉人读回执（或遇旧格式回执）→ 保持正式闭环与 committed_at，不撤双稿，并向 S11 报回执投影待补
        spec_receipt_file = self.root / spec_cl["receipt_path"]
        kept_receipt = spec_receipt_file.read_bytes()
        try:
            spec_receipt_file.unlink()
            c_nr, nxt_nr = run_cli("next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "complete", "done"), (c_nr, nxt_nr.get("stage"), nxt_nr.get("outcome"), nxt_nr.get("next")), nxt_nr)
            self.assertEqual(sorted([spec_rel, plan_rel]), sorted(nxt_nr.get("openable_artifacts") or []), nxt_nr)
            nr_spec = nxt_nr["phase_closures"][CU]["spec"]
            self.assertTrue(nr_spec["closed"], nr_spec)
            self.assertEqual((spec_cl["committed_at"], spec_cl["closure_fingerprint"]), (nr_spec["committed_at"], nr_spec["closure_fingerprint"]))
            self.assertEqual("missing", nr_spec["receipt_check"]["status"], nr_spec)
            self.assertTrue(any(p["phase"] == "spec" and p["status"] == "missing" for p in (nxt_nr.get("pending_receipt_projections") or [])), nxt_nr)
            c_dnr, dsp_nr = run_cli("dispatch", "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-only")
            self.assertEqual((0, True), (c_dnr, dsp_nr.get("already_satisfied")), dsp_nr)
            self.assertTrue(any(p["phase"] == "spec" for p in (dsp_nr.get("pending_receipt_projections") or [])), dsp_nr)
            # 旧格式回执受固定版保护（不覆盖、保闭环、交缺证）
            spec_receipt_file.write_text("# legacy receipt without 2.x header\n", encoding="utf-8")
            c_leg, nxt_leg = run_cli("next", "--feature", BLUEPRINT)
            self.assertEqual((0, "complete", "done"), (c_leg, nxt_leg.get("outcome"), nxt_leg.get("next")), nxt_leg)
            leg_rc = nxt_leg["phase_closures"][CU]["spec"]["receipt_check"]
            self.assertEqual(("legacy_protected", True), (leg_rc.get("status"), leg_rc.get("legacy_protected")), leg_rc)
        finally:
            spec_receipt_file.write_bytes(kept_receipt)

        # 续改旧稿：闭环后改写 spec/spec.md → 立即检测到材料与物证失效，前台仅将 spec 标为待补，已结束的 Plan 照旧保留在 openable_artifacts
        try:
            spec_md.write_text(kept.decode("utf-8") + "\n<!-- drift -->\n", encoding="utf-8")
            c_dr, nxt_dr = run_cli("next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "blocked", "fix", "spec"), (c_dr, nxt_dr.get("stage"), nxt_dr.get("outcome"), nxt_dr.get("next"), nxt_dr.get("current_phase")), nxt_dr)
            self.assertIsNone(nxt_dr.get("next_public_command"), f"verifyCuDeliverables 已撤自派重跑命令：{nxt_dr}")
            self.assertEqual([plan_rel], nxt_dr.get("openable_artifacts"), nxt_dr)
            self.assertTrue(any(d.get("phase") == "spec" and d.get("path") == spec_rel for d in (nxt_dr.get("deficits") or [])), nxt_dr)
            self.assertFalse(nxt_dr["phase_closures"][CU]["spec"]["closed"])
            self.assertTrue(nxt_dr["phase_closures"][CU]["plan"]["closed"])
            bad = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                          start_phase="story")
            self.assertFalse(bad["reached"])
            self.assertFalse(bad["units"][0]["phases"]["spec"]["native"]["verifier"]["ok"])
            self.assertEqual(("open", "closed"),
                             (bad["units"][0]["phases"]["spec"]["state"], bad["units"][0]["phases"]["plan"]["state"]))
            self.assertTrue(any("spec" in m and "不再新鲜" in m for m in bad["missing"]), bad["missing"])
        finally:
            spec_md.write_bytes(kept)

        # 负例：略去 Spec 正文 → 两个阶段的机器回执都还是 PASS，整单仍不到，并点名缺的是 spec.md（前台保 plan.md 有效）
        try:
            spec_md.unlink()
            c_gn, nxt_gn = run_cli("next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "blocked", "fix", "spec"), (c_gn, nxt_gn.get("stage"), nxt_gn.get("outcome"), nxt_gn.get("next"), nxt_gn.get("current_phase")), nxt_gn)
            self.assertEqual([plan_rel], nxt_gn.get("openable_artifacts"), nxt_gn)
            self.assertTrue(any(d.get("phase") == "spec" and d.get("path") == spec_rel for d in (nxt_gn.get("deficits") or [])), nxt_gn)
            gone = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                           start_phase="story")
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

        # 点名稿 plan/plan.md 签后被改、缺失或缺少独立签名报告 → 整单仍不到，仅 plan 判 open（Spec 仍 closed）
        try:
            plan_md.write_text(kept_plan.decode("utf-8") + "\n<!-- drift -->\n", encoding="utf-8")
            p_drift = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                              start_phase="story")
            self.assertFalse(p_drift["reached"])
            self.assertFalse(p_drift["units"][0]["phases"]["plan"]["native"]["verifier"]["ok"])
            self.assertEqual(("closed", "open"),
                             (p_drift["units"][0]["phases"]["spec"]["state"], p_drift["units"][0]["phases"]["plan"]["state"]))
            self.assertTrue(any("plan" in m and "不再新鲜" in m for m in p_drift["missing"]), p_drift["missing"])
        finally:
            plan_md.write_bytes(kept_plan)

        try:
            plan_md.unlink()
            p_gone = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                             start_phase="story")
            self.assertFalse(p_gone["reached"])
            sp_pg, pl_pg = p_gone["units"][0]["phases"]["spec"], p_gone["units"][0]["phases"]["plan"]
            self.assertEqual((False, False), (pl_pg["native"]["expected_artifacts"]["plan.md"]["exists"],
                                              pl_pg["native"]["expected_artifacts"]["plan.md"]["non_empty"]))
            self.assertEqual(("closed", "open"), (sp_pg["state"], pl_pg["state"]))
            self.assertTrue(any("plan 产物" in m and "plan.md" in m and "缺失或为空" in m for m in p_gone["missing"]),
                            p_gone["missing"])
        finally:
            plan_md.write_bytes(kept_plan)

        plan_report = self.root / plan_row["native"]["verifier"]["report"]
        kept_plan_report = plan_report.read_bytes()
        try:
            plan_report.unlink()
            p_nosig = observe(self.root, {"kind": "phase", "phase": "plan"}, feature=BLUEPRINT, blueprint=BLUEPRINT,
                              start_phase="story")
            self.assertFalse(p_nosig["reached"])
            sp_ns, pl_ns = p_nosig["units"][0]["phases"]["spec"], p_nosig["units"][0]["phases"]["plan"]
            self.assertTrue(pl_ns["native"]["expected_artifacts"]["plan.md"]["exists"], pl_ns)
            self.assertFalse(pl_ns["native"]["verifier"]["ok"], pl_ns)
            self.assertEqual(("closed", "open"), (sp_ns["state"], pl_ns["state"]))
        finally:
            plan_report.write_bytes(kept_plan_report)

if __name__ == "__main__":
    unittest.main()
