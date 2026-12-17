# -*- coding: utf-8 -*-
"""S05：短 CU 请求（<=3000 B）与溢出明细、只读动态义务与 pre_verifier 3072 B 溢出、
无 Story B7 直入、返修后 Story->CU 组合链、蓝图升版与 scope revision、以及 W01/C08 回归验证。
"""
from __future__ import annotations

import copy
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

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import design_fixture  # noqa: E402
from ext_workspace import DEV_EXT  # noqa: E402
from test_knowledge_task import BLUEPRINT, CU, IMPACT_BASIS, REQUIREMENT, cu_id, make_project  # noqa: E402

KT = "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
STORY_CLI = "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
OBSERVE = REPO_ROOT / "test" / "scripts" / "observe_target.mjs"

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _private_project(td: Path) -> Path:
    root = make_project(root=td / "p")
    fw_src = design_fixture.framework_under_test()
    fw = root / "framework"
    if fw.is_symlink() or design_fixture._is_junction(fw):
        os.rmdir(fw)
    elif fw.exists():
        shutil.rmtree(fw)
    shutil.copytree(
        fw_src, fw,
        ignore=lambda d, names: ({"node_modules", "state", "reports"} if Path(d) == fw_src / "harness" else {".git", "__pycache__"}).intersection(names),
    )
    design_fixture._link_dir(fw_src / "harness" / "node_modules", fw / "harness" / "node_modules")
    for d in ("state", "reports"):
        (fw / "harness" / d).mkdir(parents=True, exist_ok=True)
    local_cfg: dict = {"schema_version": "1.0", "agent_adapter": "codex"}
    demo_local = REPO_ROOT / "demo" / "framework.local.json"
    if demo_local.is_file():
        demo_local_data = json.loads(demo_local.read_text(encoding="utf-8"))
        if isinstance(demo_local_data.get("toolchain"), dict):
            local_cfg["toolchain"] = demo_local_data["toolchain"]
    (root / "framework.local.json").write_text(json.dumps(local_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return root


def _sync_bp_and_cu(root: Path, bp_path: Path, *cu_paths: Path) -> dict:
    p = _node(
        root,
        "import * as fs from 'node:fs'; import * as path from 'node:path'; import * as crypto from 'node:crypto'; import { pathToFileURL } from 'node:url';"
        "const [root, bpPath, ...cuPaths] = process.argv.slice(1);"
        "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
        "const n = loadNative(root);"
        "const YAML = n.require('yaml');"
        "const d = YAML.parse(fs.readFileSync(bpPath, 'utf8'));"
        "const { refreshBlueprintFingerprints } = n.module('scripts/utils/design-repair-unattended.ts');"
        "refreshBlueprintFingerprints(d);"
        "fs.writeFileSync(bpPath, YAML.stringify(d));"
        "const bpSha = 'sha256:' + crypto.createHash('sha256').update(fs.readFileSync(bpPath)).digest('hex');"
        "for (const cuPath of cuPaths) {"
        " if (cuPath && fs.existsSync(cuPath)) {"
        "  const cu = YAML.parse(fs.readFileSync(cuPath, 'utf8'));"
        "  const syncRef = r => { if (r && typeof r === 'object') { r.revision = d.revision; r.source_fingerprint = d.source_fingerprint; r.artifact_sha256 = bpSha; } };"
        "  syncRef(cu.component_blueprint_ref);"
        "  for (const r of cu.design_refs ?? []) syncRef(r);"
        "  for (const t of cu.touches ?? []) syncRef(t?.design_ref);"
        "  fs.writeFileSync(cuPath, YAML.stringify(cu));"
        " }"
        "}"
        "process.stdout.write(JSON.stringify({ revision: d.revision, sha256: bpSha, source_fingerprint: d.source_fingerprint }));",
        str(root), str(bp_path), *[str(cp) for cp in cu_paths],
    )
    assert p.returncode == 0, p.stdout + p.stderr
    return json.loads(p.stdout)


def _node(root: Path, script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["node", "--input-type=module", "-e", script, *args],
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )


def _clean_isolated_codex_env(codex_home: Path) -> dict[str, str]:
    strip_keys = {
        "MAISON_OPENCODE_SESSION_ID", "MAISON_OPENCODE_CALL_ID", "OPENCODE_PID",
        "DSH_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID",
        "MAISON_GOAL_RUN_ID", "NODE_OPTIONS",
    }
    env = {k: v for k, v in os.environ.items() if k not in strip_keys}
    env["CODEX_HOME"] = str(codex_home)
    return env


def _run_emitted_goal_entry(root: Path, emitted_argv: list[str], *, env: dict[str, str]) -> tuple[int, dict, str]:
    """Execute next_public_argv emitted by story-cli dispatch VERBATIM from project root (no added CLI flags)."""
    expected_prefix = ["npx", "ts-node", "--transpile-only", "--project", "framework/harness/tsconfig.json", "framework/harness/scripts/goal-mode-entry.ts"]
    assert emitted_argv[:6] == expected_prefix, emitted_argv
    ts_bin = str(root / "framework" / "harness" / "node_modules" / "ts-node" / "dist" / "bin.js")
    cmd = ["node", ts_bin, *emitted_argv[2:]]
    p = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, env=env)
    raw = (p.stdout or "") + (p.stderr or "")
    out_s = (p.stdout or "").strip()
    start_idx = out_s.find("{")
    if start_idx >= 0:
        try:
            return p.returncode, json.loads(out_s[start_idx:]), raw
        except json.JSONDecodeError:
            pass
    for line in reversed(raw.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                return p.returncode, json.loads(s), raw
            except json.JSONDecodeError:
                pass
    return p.returncode, {}, raw


def _ts(root: Path, script_rel: str, *args: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    harness = root / "framework" / "harness"
    use_plain = "harness-runner" in script_rel
    run_env = env if env is not None else ({k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"} if use_plain else None)
    cmd = (
        ["node", "node_modules/ts-node/dist/bin.js", "--transpile-only", str(harness / script_rel), *args]
        if use_plain else
        ["node", "-r", "ts-node/register/transpile-only", str(harness / script_rel), *args]
    )
    return subprocess.run(
        cmd, cwd=str(cwd or harness), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, env=run_env,
    )


def _cli(root: Path, *args: str) -> tuple[int, dict, str]:
    p = subprocess.run(
        ["node", str(root / STORY_CLI), *args, "--project-root", str(root), "--json"],
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    raw = (p.stdout or "") + (p.stderr or "")
    out_s = (p.stdout or "").strip()
    start_idx = out_s.find("{")
    if start_idx >= 0:
        try:
            return p.returncode, json.loads(out_s[start_idx:]), raw
        except json.JSONDecodeError:
            pass
    for line in reversed(raw.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                return p.returncode, json.loads(s), raw
            except json.JSONDecodeError:
                pass
    return p.returncode, {}, raw


def _write_facts_11(root: Path, unit_dir: Path, feature: str, phase: str, *, established_by: str, scope_fp: str) -> None:
    src_rel = IMPACT_BASIS
    ctx = unit_dir / "context"
    ctx.mkdir(parents=True, exist_ok=True)
    header = (
        f'---\nschema_version: "1.1"\nfeature: "{feature}"\nphase: "{phase}"\n'
        f'established_by: "{established_by}"\nfrozen_scope_fingerprint: "{scope_fp}"\n'
        'ready_to_produce: true\nhas_blocker_coverage_risk: false\n'
        f'key_inputs_read:\n  - "{src_rel} — 已读"\n'
        f'source_code_paths:\n  - {src_rel}\n'
        'exploration_mode: "sequential"\nchange_intent: "feature"\nestimated_loc_delta: 20\n'
        'touches_layers: ["02-Feature"]\nadds_new_exports: false\nsingle_function_scope: true\n'
        'decisions_unlocked:\n  - "HomeRepository.refreshBalance 承接返回首页刷新"\n'
        'subagents_used: ""\nsearches_performed_estimate: 6\nfiles_inspected_count: 6\n---\n\n'
    )
    delta = f"\n## phase_delta: {phase}\n\n- 按本阶段边界落实。\n" if established_by != phase else ""
    (ctx / "facts.md").write_text(
        header + f"## Code Facts\n\n| 路径 | 发现的事实 | 对本阶段产出的影响 |\n|---|---|---|\n"
        f"| {src_rel} | `HomeRepository.refreshBalance()` 已封装余额查询与本地缓存写入 | 直接复用该方法触发首页返回刷新 |\n"
        f"| {src_rel} | 查询超时或异常时返回失败状态但不清空既有缓存余额 | 异常处理须保留上次缓存并提示重试 |\n"
        f"| doc/module-catalog.yaml | `WalletMain` 属于 `02-Feature` 层并声明首页账户卡片承载区 | 变更范围限定在 `WalletMain` 模块内 |{delta}\n",
        encoding="utf-8",
    )


def _stand_in_reply(prompt: str, subject: str) -> str:
    native = re.findall(r"^\| ([a-z_]+) \| (BLOCKER|MAJOR|MINOR) \|$",
                        prompt.split("## 七、输出格式", 1)[1].split("### 7.1", 1)[0], re.M) if "## 七、输出格式" in prompt else []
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
            *[f"| {i} | PASS | {sev} | 离线测试替身：已核对应文件与原文 |" for i, sev in native + ext]]
    return (
        "离线测试替身回复：仅核确定性消费，不代表真实宿主业务裁决。\n\n"
        + "\n".join(rows)
        + f"\n\n<!-- maison-verifier-result:v1 -->\nverifier_subject_id: {subject}\nverdict: PASS\nblocker_count: 0\n"
        + "<!-- /maison-verifier-result:v1 -->\n"
    )


def _scope_fingerprint(root: Path, unit_dir: Path) -> str:
    p = _node(
        root,
        "import * as fs from 'node:fs'; import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
        "const [root, scopeFile] = process.argv.slice(1);"
        "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
        "const n = loadNative(root);"
        "const eff = n.module('scripts/utils/feature-execution-scope.ts').featureEffectiveScope(JSON.parse(fs.readFileSync(scopeFile, 'utf8')));"
        "const fp = n.module('scripts/utils/execution-scope.ts').executionScopeFingerprint(eff);"
        "process.stdout.write(fp);",
        str(root), str(unit_dir / "execution-scope.json"),
    )
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


class S05StoryToCuCombinedChainTests(unittest.TestCase):
    _shared_tmp: tempfile.TemporaryDirectory | None = None
    _shared_root: Path | None = None
    _shared_adm: dict | None = None

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        if shutil.which("node") is None:
            return
        cls._shared_tmp = tempfile.TemporaryDirectory(prefix="s05-story-cu-base-")
        root = _private_project(Path(cls._shared_tmp.name))
        bp_dir = root / "doc" / "features" / BLUEPRINT
        inbox = bp_dir / "inbox"
        (inbox / "RR").mkdir(parents=True, exist_ok=True)
        (inbox / "RR" / "prd.md").write_text("# 余额刷新需求\n\n支持返回首页展示最新余额及超限提示。\n", encoding="utf-8")
        (inbox / "ux.png").write_bytes(PNG_1X1)
        (inbox / ".classify.json").write_text('{"RR/prd.md":"RR","ux.png":"UX"}', encoding="utf-8")

        c_n0, _, r_n0 = _cli(root, "next", "--feature", BLUEPRINT)
        assert c_n0 == 0, r_n0
        c_imp, _, r_imp = _cli(root, "import", "--feature", BLUEPRINT)
        assert c_imp == 0, r_imp
        design_fixture.write_gaps(bp_dir / "AR" / "story-src")
        c_q1, q1, r_q1 = _cli(root, "next", "--feature", BLUEPRINT)
        assert c_q1 == 0, r_q1
        ans = bp_dir / "AR" / "story-src" / "ans.json"
        ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认全部材料"}), encoding="utf-8")
        c_dec, _, r_dec = _cli(root, "decide", "--feature", BLUEPRINT, "--input", str(ans))
        assert c_dec == 0, r_dec

        cand_src = bp_dir / "blueprint" / "component-blueprint.yaml"
        items = design_fixture.handed_items(root, BLUEPRINT, ACCESS)
        assert items
        bp_init = yaml.safe_load(design_fixture.consume_items(cand_src.read_text(encoding="utf-8"), items))
        bp_init["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(root, ACCESS)
        first_node = f"view:logical/node:{bp_init['design_views'][0]['nodes'][0]['node_id']}"
        mat_s05 = json.loads((bp_dir / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        ux_it = next(it for it in mat_s05["items"] if it.get("class") == "UX" or (it.get("source") or {}).get("inbox_path") == "ux.png")
        bp_init["discovery"]["inputs"]["current_scope_items"].append({
            "item_id": "item-ux-s05",
            "kind": "requirement",
            "source_ref": f"doc/features/{BLUEPRINT}/{ux_it['source']['path']}",
            "source_sha256": f"sha256:{ux_it['sha256']}",
            "provenance": {
                **bp_init["discovery"]["inputs"]["current_scope_items"][0]["provenance"],
                "source_ref": f"doc/features/{BLUEPRINT}/{ux_it['source']['path']}",
                "source_revision": f"{ux_it['id']}@v{ux_it.get('version', 1)}",
            },
        })
        bp_init["discovery"]["requirement_traceability"].append({"item_id": "item-ux-s05", "blueprint_refs": [first_node]})
        other_node = copy.deepcopy(bp_init["design_views"][0]["nodes"][0])
        other_node["node_id"] = "other-node"
        other_node["current_state"] = "expired cache entries remain until restart"
        other_node["target_state"] = "expired cache entries evicted in background"
        other_node["verification_refs"] = ["verify:other-node"]
        bp_init["design_views"][0]["nodes"].append(other_node)
        dev_view_init = next(v for v in bp_init["design_views"] if v["view_id"] == "development")
        other_dev_node = copy.deepcopy(dev_view_init["nodes"][0])
        other_dev_node["node_id"] = "cache-cleanup-module"
        other_dev_node["current_state"] = "no background cache eviction"
        other_dev_node["target_state"] = "background cache eviction in WalletMain"
        other_dev_node["design_basis_refs"] = ["view:logical/node:other-node"]
        other_dev_node["verification_refs"] = ["verify:cache-cleanup-module"]
        other_dev_node["acceptance"] = {
            "criteria": [{
                "id": "AC-002", "prd_function": None, "priority": "P1",
                "description": "后台定时清理过期本地缓存，不影响有效缓存且仅做后台处理",
                "testable": True,
                "verification_steps": ["触发后台缓存清理任务并校验缓存表条目"],
                "expected_result": "过期缓存条目被移除且有效缓存保留",
                "ut_layer": "unit", "ut_focus": "expired cache eviction",
            }],
            "boundaries": [],
        }
        dev_view_init["nodes"].append(other_dev_node)
        bp_init.setdefault("relations", []).append({
            "relation_id": "other-implemented-by-cleanup",
            "from": "view:logical/node:other-node",
            "to": "view:development/node:cache-cleanup-module",
            "relation_type": "implemented_by",
            "owner": "wallet-team",
            "provenance": copy.deepcopy(bp_init["relations"][0]["provenance"]),
            "verification_refs": ["verify:other-cleanup-relation"],
        })
        bp_init["review_summary"]["questioning"]["items"].append({
            "question_id": "q-relation-other-implemented-by-cleanup",
            "scope_kind": "relation",
            "scope_ref": "relation:other-implemented-by-cleanup",
            "question": "Is relation:other-implemented-by-cleanup closed?",
            "frontier_fingerprint": "ff-relation:other-implemented-by-cleanup",
            "owner": "architecture-owner",
            "disposition": "answered_with_evidence",
            "answer": "Evidence-backed.",
            "evidence_refs": [IMPACT_BASIS],
            "verification_refs": ["verify:other-cleanup-relation"],
            "provenance": copy.deepcopy(bp_init["review_summary"]["questioning"]["items"][0]["provenance"]),
        })
        cand_edit = bp_dir / "blueprint" / "cand-s05.yaml"
        cand_edit.write_text(yaml.safe_dump(bp_init, allow_unicode=True, sort_keys=False), encoding="utf-8")
        cu2_dir = bp_dir / "other-unit"
        cu2_dir.mkdir(parents=True, exist_ok=True)
        cu1_yaml = yaml.safe_load((bp_dir / "balance-refresh" / "change-unit.yaml").read_text(encoding="utf-8"))
        cu1_yaml["change_unit_id"] = "other-unit"
        cu1_yaml["priority"] = 2
        cu1_yaml["purpose"] = "独立后台缓存清理单元"
        cu1_yaml["provides"] = [{"provide_id": "cache-cleanup-behavior", "description": "Expired local cache entries are evicted in background."}]
        dev_ref = copy.deepcopy(cu1_yaml["touches"][0]["design_ref"])
        dev_ref["target"] = {"kind": "node", "view_id": "development", "id": "cache-cleanup-module"}
        other_ref = {**copy.deepcopy(dev_ref), "target": {"kind": "node", "view_id": "logical", "id": "other-node"}}
        rel_ref = {**copy.deepcopy(dev_ref), "target": {"kind": "relation", "id": "other-implemented-by-cleanup"}}
        dec_ref = {**copy.deepcopy(dev_ref), "target": {"kind": "decision", "id": "balance-refresh-policy"}}
        cu1_yaml["design_refs"] = [dev_ref, other_ref, rel_ref, dec_ref]
        cu1_yaml["touches"] = [{**copy.deepcopy(cu1_yaml["touches"][0]), "design_ref": copy.deepcopy(dev_ref)}]
        cu1_yaml["target_predicates"] = [{
            "predicate_id": "expired-cache-evicted", "role": "behavior",
            "description": "Expired cache entries evicted in background.",
            "provide_ids": ["cache-cleanup-behavior"], "verification_refs": ["AC-002"],
        }]
        cu1_yaml["verification_refs"] = ["AC-002"]
        (cu2_dir / "change-unit.yaml").write_text(yaml.safe_dump(cu1_yaml, allow_unicode=True, sort_keys=False), encoding="utf-8")
        _sync_bp_and_cu(root, cand_edit, bp_dir / "balance-refresh" / "change-unit.yaml", cu2_dir / "change-unit.yaml")
        c_p, prep, r_p = _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--candidate", str(cand_edit), "--provider", "offline-s05-bp-rev")
        assert c_p == 0, r_p
        bp_obj = yaml.safe_load(cand_edit.read_text(encoding="utf-8"))
        rep = root / prep["reply"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in bp_obj["review_summary"]["questioning"]["items"]]}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        c_r, _, r_r = _cli(
            root, "review", "--feature", BLUEPRINT, "--receive", "--task", prep["task"],
            "--completion", json.dumps({"invocation": "inv-bp-s05", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": hashlib.sha256(rep.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--provider", "offline-s05-bp-rev",
        )
        assert c_r == 0, r_r
        c_adm, adm, r_adm = _cli(root, "review", "--feature", BLUEPRINT, "--admit", "--candidate", prep["candidate"])
        assert (c_adm, adm.get("ok")) == (0, True), r_adm
        _sync_bp_and_cu(root, bp_dir / "blueprint" / "component-blueprint.yaml", bp_dir / "balance-refresh" / "change-unit.yaml", cu2_dir / "change-unit.yaml")

        c_prj, _, r_prj = _cli(root, "project", "--feature", BLUEPRINT)
        assert c_prj == 0, r_prj

        # Unregistered Story MUST block --prepare-cu-request AND direct --requirement-file AR/story.md
        p_unreg = subprocess.run(
            ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-cu-request"],
            cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
        )
        assert p_unreg.returncode != 0
        c_unreg_rf, _, raw_unreg_rf = _cli(
            root, "dispatch", "--feature", CU,
            "--requirement-file", f"doc/features/{BLUEPRINT}/AR/story.md",
            "--requested-phases", "plan", "--requested-results", "contracts.yaml", "--prepare-only",
        )
        assert c_unreg_rf == 1 and "story_not_registered" in raw_unreg_rf, raw_unreg_rf

        mat = json.loads((bp_dir / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        shot_rel = next(a["path"] for it in mat["items"] for a in it.get("assets", []))
        contract = json.loads((root / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json").read_text(encoding="utf-8"))
        story_file = bp_dir / "AR" / "story.md"
        story_txt = story_file.read_text(encoding="utf-8")
        body_map = {
            "背景": "用户返回首页查看最新余额。",
            "术语": "余额指可用人民币账户额度。",
            "范围": "覆盖首页余额刷新，不涉及账单导出。",
            "业务方案": "调用查询接口更新卡片余额。",
            "业务流程": f"```mermaid\nflowchart TD\n  A[进入首页] --> B[刷新余额]\n```\n\n![原型](../{shot_rel})",
            "功能说明": "首页显示当前账户余额与状态。",
            "异常与恢复": "查询超时保留上次缓存余额并提示重试。",
            "验收": "| 编号 | 条件 | 动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-001 | 首页 | 返回 | 余额刷新 | 展示最新余额 | 首页卡片 | WalletMain |",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 说明书 | 研发 | 对齐接口 |",
        }
        app_pos = story_txt.index("<!-- story-build:chapter 10-appendix -->")
        chunks = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{body_map[ch['title']]}\n"
                  for ch in contract["chapters"] if ch["id"] != "10-appendix"]
        app_tail = story_txt[app_pos:].replace("<!-- 待写：附录 -->\n\n", "")
        app_tail = app_tail.replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用余额查询接口。\n")
        app_tail = app_tail.replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用本地缓存余额字段。\n")
        app_tail = app_tail.replace("### 10.2 规约\n", "### 10.2 规约\n\n无新增激活规约义务。\n")
        app_tail = app_tail.replace("### 10.3 埋点\n", "### 10.3 埋点\n\n不涉及新增埋点事件。\n")
        mat_rows = [
            f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 余额刷新需求正文 |"
            for it in mat["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
        ]
        app_tail = app_tail.replace("### 10.4 材料清单", "\n".join([
            "### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows,
        ]))
        story_file.write_text(f"# {BLUEPRINT} 首页余额刷新\n\n" + "\n".join(chunks) + "\n" + app_tail, encoding="utf-8")
        c_proj, _, r_proj = _cli(root, "project", "--feature", BLUEPRINT)
        assert c_proj == 0, r_proj
        assert _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--reader", "unavailable", "--reason", "offline s05 stub")[0] == 0
        c_reg, r_reg, raw_reg = _cli(root, "publish", "--feature", BLUEPRINT, "--register")
        assert (c_reg, r_reg.get("ok")) == (0, True), raw_reg
        cls._shared_root = root
        cls._shared_adm = adm

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._shared_tmp is not None:
            cls._shared_tmp.cleanup()
            cls._shared_tmp = None
            cls._shared_root = None
            cls._shared_adm = None
        super().tearDownClass()

    def setUp(self) -> None:
        if shutil.which("node") is None or self._shared_root is None:
            self.skipTest("环境缺少 node")

    def _clone_registered_workspace(self, dst: Path) -> Path:
        assert self._shared_root is not None
        shutil.copytree(
            self._shared_root, dst,
            ignore=lambda d, names: {"node_modules"} if Path(d) == self._shared_root / "framework" / "harness" else set(),
        )
        design_fixture._link_dir(self._shared_root / "framework" / "harness" / "node_modules", dst / "framework" / "harness" / "node_modules")
        if (REPO_ROOT / "demo" / "build-profile.json5").is_file():
            shutil.copy2(REPO_ROOT / "demo" / "build-profile.json5", dst / "build-profile.json5")
        return dst

    def _make_isolated_codex(self, base: Path) -> tuple[Path, dict[str, str]]:
        codex_home = base / "codex-home"
        codex_home.mkdir(parents=True, exist_ok=True)
        codex_cfg = codex_home / "config.toml"
        codex_cfg.write_text(
            'model = "offline-test-model"\n'
            'model_provider = "offline-test-provider"\n\n'
            '[model_providers.offline-test-provider]\n'
            'name = "offline-test-provider"\n'
            'base_url = "http://127.0.0.1:1/v1"\n',
            encoding="utf-8",
        )
        return codex_cfg, _clean_isolated_codex_env(codex_home)

    def test_repaired_story_to_cu_combined_chain_ux_probe_typed_and_partial(self) -> None:
        """S04 首节点（保留原 ID）：登记后前台有图/无图发现、后台清理单元的正常签发（零预制阶段卡、零提前记工）、work-unit-author 统一作者指令相容审计、
        --read-obligations 全量只读读到最后有效项、audience=reviewer 零作者写指令与同身份重入。"""
        with tempfile.TemporaryDirectory(prefix="s05-story-cu-first-") as td:
            issuance_root = self._clone_registered_workspace(Path(td) / "issuance")
            codex_cfg, iso_env = self._make_isolated_codex(Path(td))
            cu2 = cu_id(BLUEPRINT, "other-unit")

            # Ready CU without candidate -> next returns prepare-scope-input + unit_brief
            c_is0, is0, raw_is0 = _cli(issuance_root, "next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "prepare-scope-input"), (c_is0, is0.get("stage"), is0.get("next")), raw_is0)
            self.assertTrue(is0.get("unit_brief"), is0)
            self.assertIsNone(is0.get("next_public_command"), is0)

            # Bare dispatch without --requested-phases / --requested-results MUST return needs_decision + cu2's own unit_brief with ZERO writes
            c_bare, r_bare, raw_bare = _cli(issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT, "--prepare-only")
            self.assertEqual((1, True), (c_bare, r_bare.get("needs_decision")), raw_bare)
            self.assertEqual(cu2, (r_bare.get("unit_brief") or {}).get("feature_id"), r_bare)
            self.assertFalse((issuance_root / "doc" / "features" / BLUEPRINT / "other-unit" / "cu-requirement.md").exists())

            # Negative UX contrast 1: explicit --requirement-file next to an unadopted sibling PNG -> extra_unadopted_image blocked
            sib_dir = issuance_root / "doc" / "features" / BLUEPRINT / "sibling-check"
            sib_dir.mkdir(parents=True, exist_ok=True)
            (sib_dir / "req.md").write_text("# 后台清理显式原件\n\n仅清理过期缓存，无界面变化。\n", encoding="utf-8")
            (sib_dir / "unadopted-sibling.png").write_bytes(PNG_1X1)
            c_sib, r_sib, raw_sib = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--requirement-file", f"doc/features/{BLUEPRINT}/sibling-check/req.md",
                "--requested-phases", "coding,review,ut", "--requested-results", "缓存清理生效", "--prepare-only",
            )
            self.assertEqual((1, True), (c_sib, r_sib.get("blocked")), raw_sib)
            self.assertIsNone(r_sib.get("next_public_command"), r_sib)
            self.assertTrue(any(g.get("kind") == "extra_unadopted_image" for g in r_sib.get("ux_gaps", [])), r_sib)

            # Negative UX contrast 2 (R6.2 Rev18): explicit --ux pointing to an unadopted PNG MUST be rejected by THIS CU's design relation!
            c_unad_ux, r_unad_ux, raw_unad_ux = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--requirement-file", f"doc/features/{BLUEPRINT}/sibling-check/req.md",
                "--ux", f"doc/features/{BLUEPRINT}/sibling-check/unadopted-sibling.png",
                "--requested-phases", "coding,review,ut", "--requested-results", "缓存清理生效", "--prepare-only",
            )
            self.assertEqual((1, True), (c_unad_ux, r_unad_ux.get("blocked")), raw_unad_ux)
            self.assertTrue(any(g.get("kind") == "unmatched_cu_ux_image" for g in r_unad_ux.get("ux_gaps", [])), r_unad_ux)

            # Negative UX contrast 3 (R6.2 Rev18): background CU (cu2) borrowing sibling frontend CU's adopted UX image MUST fail!
            mat_iss = json.loads((issuance_root / "doc" / "features" / BLUEPRINT / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
            cu1_ux_rel = f"doc/features/{BLUEPRINT}/" + next(
                it["source"]["path"] for it in mat_iss["items"] if it.get("class") == "UX" or (it.get("source") or {}).get("inbox_path") == "ux.png"
            )
            (sib_dir / "req-borrow.md").write_text(f"# 借图测试\n\n![借用兄弟图]({cu1_ux_rel})\n", encoding="utf-8")
            (sib_dir / "unadopted-sibling.png").unlink(missing_ok=True)
            c_bor_rf, r_bor_rf, raw_bor_rf = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--requirement-file", f"doc/features/{BLUEPRINT}/sibling-check/req-borrow.md",
                "--requested-phases", "coding,review,ut", "--requested-results", "缓存清理生效", "--prepare-only",
            )
            self.assertEqual((1, True), (c_bor_rf, r_bor_rf.get("blocked")), f"后台 CU 借用兄弟前台单元已采用图必须拦截：{raw_bor_rf}")
            self.assertTrue(any(g.get("kind") == "extra_unadopted_image" for g in r_bor_rf.get("ux_gaps", [])), r_bor_rf)
            c_bor_ux, r_bor_ux, raw_bor_ux = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--requirement-file", f"doc/features/{BLUEPRINT}/sibling-check/req.md",
                "--ux", cu1_ux_rel,
                "--requested-phases", "coding,review,ut", "--requested-results", "缓存清理生效", "--prepare-only",
            )
            self.assertEqual((1, True), (c_bor_ux, r_bor_ux.get("blocked")), f"后台 CU 显式 --ux 借用兄弟前台图必须拦截：{raw_bor_ux}")
            self.assertTrue(any(g.get("kind") == "unmatched_cu_ux_image" for g in r_bor_ux.get("ux_gaps", [])), r_bor_ux)

            # Negative UX contrast 4 (R6.2 Rev18): frontend CU (CU) passing --requirement-file that OMITS its required UX image (without --ux) MUST fail!
            c_omit_fe, r_omit_fe, raw_omit_fe = _cli(
                issuance_root, "dispatch", "--feature", CU, "--story-feature", BLUEPRINT,
                "--requirement-file", f"doc/features/{BLUEPRINT}/sibling-check/req.md",
                "--requested-phases", "plan", "--requested-results", "plan.md", "--prepare-only",
            )
            self.assertEqual((1, True), (c_omit_fe, r_omit_fe.get("blocked")), f"前台 CU 显式原件漏掉本单元必带图必须拦截：{raw_omit_fe}")
            self.assertTrue(any(g.get("kind") == "missing_discovered_image" for g in r_omit_fe.get("ux_gaps", [])), r_omit_fe)
            shutil.rmtree(sib_dir)

            # Registered frontend CU discovers UX PNG cleanly + native scanner finds 1 authoritative image (sibling cu2 below stays naturally zero-UX)
            adm = self._shared_adm or {}
            p_cu_ux = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root), "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-cu-request"],
                cwd=str(issuance_root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_cu_ux.returncode, p_cu_ux.stdout + p_cu_ux.stderr)
            cu_ux_res = json.loads(p_cu_ux.stdout)
            cu_ux_rel = cu_ux_res["path"]
            cu_ux_txt = (issuance_root / cu_ux_rel).read_text(encoding="utf-8")
            self.assertLessEqual(cu_ux_res["bytes"], 3000)
            self.assertIn("story_binding: registered", cu_ux_txt)
            if adm.get("revision") is not None:
                self.assertIn(f"blueprint_revision: {adm['revision']}", cu_ux_txt)
            self.assertTrue(cu_ux_res["ux_images"])
            self.assertTrue(cu_ux_res["ux_images"][0]["path"].endswith(".png"))
            scan_p = _node(
                issuance_root,
                "import * as fs from 'node:fs'; import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, reqRel] = process.argv.slice(1);"
                "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "const n = loadNative(root);"
                "const imgs = n.module('scripts/utils/multimodal-probe.ts').collectAuthoritativeImagePaths("
                "  root, fs.readFileSync(path.join(root, reqRel), 'utf8'), r => path.resolve(root, r));"
                "process.stdout.write(JSON.stringify(imgs));",
                str(issuance_root), cu_ux_rel,
            )
            self.assertEqual(0, scan_p.returncode, scan_p.stderr)
            self.assertEqual(1, len(json.loads(scan_p.stdout)), scan_p.stdout)

            # Explicit dispatch for other-unit WITHOUT `--ux ""` + comma-containing --requested-results + named plan.md + all-3 impact args
            comma_result = "后台过期缓存清理生效, 且不影响余额卡片"
            usage_file = issuance_root / "doc" / "features" / BLUEPRINT / "other-unit" / "usage.json"
            c_d_iso, d_iso, raw_d_iso = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--requested-phases", "spec,plan,coding,review,ut",
                "--requested-results", "plan.md",
                "--requested-results", comma_result,
                "--impact-behavior-change", "false",
                "--impact-reason", "纯后台缓存清理，无用户可见界面变化",
                "--impact-basis", IMPACT_BASIS,
                "--prepare-only",
            )
            self.assertEqual(0, c_d_iso, raw_d_iso)
            self.assertEqual([], d_iso["cu_requirement"]["ux_images"], d_iso["cu_requirement"])
            self.assertEqual([], d_iso["cu_requirement"]["ux_gaps"], d_iso["cu_requirement"])
            self.assertIn(comma_result, d_iso["next_public_argv"])
            # R6.1: dispatch MUST NOT pre-write cu-obligations-<phase>.md OR record usage begin!
            cu2_ctx_dir = issuance_root / "doc" / "features" / BLUEPRINT / "other-unit" / "context"
            self.assertEqual([], list(cu2_ctx_dir.glob("cu-obligations-*.md")) if cu2_ctx_dir.is_dir() else [],
                             "dispatch 首次制备不得预写 cu-obligations-<phase>.md")
            self.assertFalse(usage_file.exists(), "dispatch 首次制备不得提前记工（begin）")
            cu2_req_abs = issuance_root / d_iso["cu_requirement"]["path"]
            cu2_req_bytes_orig = cu2_req_abs.read_bytes()

            # Execute emitted `--prepare-scope` VERBATIM (no added args!)
            c_ps, ps_out, raw_ps = _run_emitted_goal_entry(issuance_root, d_iso["next_public_argv"], env=iso_env)
            self.assertEqual(0, c_ps, raw_ps)
            self.assertEqual("scope_candidate_prepared", ps_out.get("type"), raw_ps)
            self.assertEqual([], ps_out.get("unresolved"), ps_out.get("explanation") or ps_out)
            cand_yaml = yaml.safe_load((issuance_root / "doc" / "features" / BLUEPRINT / "other-unit" / "feature.yaml").read_text(encoding="utf-8"))
            self.assertEqual(["plan.md", comma_result], cand_yaml["execution_scope"]["request"]["requested_results"], cand_yaml)
            self.assertTrue(ps_out.get("phase_chain"), ps_out)

            # R6.3 candidate expectedResults check on completion_target='feature': asking for a newly named spec.md must NOT reuse plan.md-only candidate!
            c_mismatch_res, _, raw_mm = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--requested-phases", "spec,plan", "--requested-results", "spec.md", "--prepare-only",
            )
            self.assertEqual(1, c_mismatch_res, f"completion_target=feature 下新点名 spec.md 不得静默复用旧候选：{raw_mm}")
            self.assertIn("spec.md", raw_mm)

            # R6.2 Rev16: AFTER candidate exists, unadopted --ux AND newly added sibling PNG next to bound cu-requirement.md MUST STILL be rejected (no bypass!)
            post_unad_png = issuance_root / "doc" / "features" / BLUEPRINT / "other-unit" / "post-cand-unadopted.png"
            post_unad_png.write_bytes(PNG_1X1)
            try:
                c_post_sib, r_post_sib, raw_post_sib = _cli(
                    issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                    "--adapter", "codex",
                    "--adapter-model", "offline-test-model",
                    "--adapter-provider", "offline-test-provider",
                    "--adapter-model-config", str(codex_cfg),
                )
                self.assertEqual((1, True), (c_post_sib, r_post_sib.get("blocked")), f"创建候选后同目录新增未采用旁图仍须阻断：{raw_post_sib}")
                self.assertTrue(any(g.get("kind") == "extra_unadopted_image" for g in r_post_sib.get("ux_gaps", [])), r_post_sib)
                self.assertIsNone(r_post_sib.get("next_public_command"), r_post_sib)

                c_post_ux, r_post_ux, raw_post_ux = _cli(
                    issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                    "--ux", f"doc/features/{BLUEPRINT}/other-unit/post-cand-unadopted.png",
                    "--adapter", "codex",
                    "--adapter-model", "offline-test-model",
                    "--adapter-provider", "offline-test-provider",
                    "--adapter-model-config", str(codex_cfg),
                )
                self.assertEqual((1, True), (c_post_ux, r_post_ux.get("blocked")), f"创建候选后未采用 --ux 仍须阻断：{raw_post_ux}")
                self.assertTrue(any(g.get("kind") == "unmatched_cu_ux_image" for g in r_post_ux.get("ux_gaps", [])), r_post_ux)
                self.assertIsNone(r_post_ux.get("next_public_command"), r_post_ux)
            finally:
                post_unad_png.unlink(missing_ok=True)

            # Second dispatch with real `--adapter codex` + `--adapter-reasoning medium` + isolated config.toml -> does NOT rewrite cu-requirement.md, emits `--prepare-run --run-mode attended`
            c_d_run, d_run, raw_d_run = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--adapter", "codex",
                "--adapter-model", "offline-test-model",
                "--adapter-provider", "offline-test-provider",
                "--adapter-reasoning", "medium",
                "--adapter-model-config", str(codex_cfg),
            )
            self.assertEqual((0, True), (c_d_run, d_run.get("reused_binding")), raw_d_run)
            self.assertEqual(cu2_req_bytes_orig, cu2_req_abs.read_bytes(), "已有候选重入 dispatch 不得重写已绑定 cu-requirement.md")
            self.assertIn("--prepare-run", d_run["next_public_argv"])
            self.assertIn("--run-mode", d_run["next_public_argv"])
            self.assertIn("--adapter-reasoning", d_run["next_public_argv"])
            self.assertNotIn("--adapter-reasoning-effort", d_run["next_public_argv"])

            # Execute emitted `--prepare-run --run-mode attended` VERBATIM -> goal_run_prepared
            c_prun, prun_out, raw_prun = _run_emitted_goal_entry(issuance_root, d_run["next_public_argv"], env=iso_env)
            self.assertEqual(0, c_prun, raw_prun)
            self.assertEqual("goal_run_prepared", prun_out.get("type"), raw_prun)
            run_id_iso = prun_out["run_id"]
            manifest_iso = json.loads(Path(prun_out["manifest"]).read_text(encoding="utf-8"))
            self.assertEqual("codex", manifest_iso.get("adapter"))
            self.assertEqual("offline-test-model", (manifest_iso.get("adapter_model_pin") or {}).get("value"))

            # Re-entry via status & next & dispatch -> references SAME run_id & codex adapter with ZERO rewrite to cu-requirement.md
            c_st_re, st_re, raw_st_re = _cli(issuance_root, "status", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", cu2, "run", run_id_iso, "goal-mode-entry --next"),
                             (c_st_re, st_re.get("stage"), st_re.get("current_cu"), st_re.get("scope_owner"), st_re.get("current_run_id"), st_re.get("next")), raw_st_re)
            self.assertIn(f"--run-id {run_id_iso}", st_re.get("next_public_command", ""))
            self.assertIn("--adapter codex", st_re.get("next_public_command", ""))
            self.assertEqual(cu2_req_bytes_orig, cu2_req_abs.read_bytes())

            # Execute `status`'s emitted `--next` command VERBATIM -> verify phase_execute_request (NOT vision_canary!)
            import shlex  # noqa: PLC0415
            next_argv = shlex.split(st_re["next_public_command"])
            c_nxt_iso, nxt_iso, raw_nxt_iso = _run_emitted_goal_entry(issuance_root, next_argv, env=iso_env)
            self.assertEqual(0, c_nxt_iso, raw_nxt_iso)
            self.assertEqual("phase_execute_request", nxt_iso.get("type"), raw_nxt_iso)
            req_json_path = Path(nxt_iso["request"]["path"])
            self.assertTrue(req_json_path.is_file(), nxt_iso)
            req_payload = json.loads(req_json_path.read_text(encoding="utf-8"))
            self.assertNotEqual("vision_canary", req_payload.get("purpose"), req_payload)
            self.assertNotEqual("vision-canary", req_payload.get("context", {}).get("phase"), req_payload)
            self.assertEqual(cu2, req_payload.get("context", {}).get("feature"), req_payload)
            self.assertEqual(run_id_iso, req_payload.get("context", {}).get("runId"), req_payload)
            self.assertTrue(req_payload.get("context", {}).get("attemptId"), req_payload)
            first_phase = req_payload.get("context", {}).get("factsContext", {}).get("first_phase") or req_payload.get("chain_phase")
            self.assertIn(first_phase, ps_out["phase_chain"], req_payload)
            self.assertIn(req_payload.get("context", {}).get("phase"), ("work-unit-author", *ps_out["phase_chain"]), req_payload)
            self.assertEqual("codex", req_payload.get("context", {}).get("adapter"), req_payload)
            self.assertIn("offline-test-model", str(req_payload.get("context", {}).get("adapterModel") or ""), req_payload)
            instr_txt = req_payload.get("context", {}).get("instruction") or ""
            self.assertIn(comma_result, instr_txt)
            self.assertIn("plan.md", instr_txt)
            self.assertIn(d_iso["cu_requirement"]["path"], instr_txt)
            if nxt_iso["request"].get("sha256"):
                self.assertEqual(nxt_iso["request"]["sha256"], hashlib.sha256(req_json_path.read_bytes()).hexdigest())

            # S04 §1 / S05 item 1-2 / R6.1 Rev16: Audit the FULL issued `work-unit-author` instruction for role compatibility!
            self.assertEqual("work-unit-author", req_payload.get("context", {}).get("phase"), req_payload)
            real_attempt_id = req_payload.get("context", {}).get("attemptId")
            self.assertTrue(real_attempt_id, req_payload)
            self.assertIsNotNone(req_payload.get("write_boundary"), req_payload)
            for forbidden_tok in (
                "cu-obligations-spec.md", "cu-obligations-plan.md", "cu-obligations-coding.md",
                "cu-obligations-review.md", "cu-obligations-ut.md", "cu-obligations-testing.md",
                "story-cli dispatch --feature",
                "review 阶段作者动笔前直读独立审查对照",
                "只产出代码实现",
                "只产出单测用例",
                "只产出实机验收记录",
                "审查报告里须有一节",
                "## 知识义务复核",
                "先修正 spec 再继续 plan",
                "本阶段是最后一道关",
                "在定义文件之外没有任何调用",
                "原生绑定为内联需求时补传",
                "内联需求补传",
                "--adapter-reasoning-effort",
            ):
                self.assertNotIn(forbidden_tok, instr_txt, f"统一 work-unit-author 签发提示不得再包含冲突指令 {forbidden_tok}")
            # Audit all loaded DevOps author.md pages directly for consistent role boundary & preserved semantics
            for ph in ("spec", "plan", "coding", "review", "ut", "testing"):
                ap_txt = (issuance_root / f"doc/extensions/devops/base/hooks/{ph}/author.md").read_text(encoding="utf-8")
                self.assertNotIn(f"cu-obligations-{ph}.md", ap_txt, ph)
                self.assertNotIn("story-cli dispatch --feature", ap_txt, ph)
                self.assertNotIn("--execute-verifier", ap_txt, ph)
                self.assertNotIn("--sync-closure", ap_txt, ph)
                self.assertNotIn("原生绑定为内联需求时补传", ap_txt, ph)
                self.assertNotIn("内联需求补传", ap_txt, ph)
                self.assertIn("--read-obligations", ap_txt, ph)
                self.assertIn("--attempt-id", ap_txt, ph)
                self.assertIn("work-unit-author", ap_txt, ph)

            # Raw verbatim evidence copy for S04 pre-review handback (exact bytes matching sha256!)
            ev_dir_env = os.environ.get("S04_PRE_REVIEW_EVIDENCE_DIR", "").strip()
            if ev_dir_env:
                ev_dir = Path(ev_dir_env)
                ev_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(req_json_path, ev_dir / "phase-execute-request.json")
                (ev_dir / "work-unit-author-instruction.txt").write_text(instr_txt, encoding="utf-8")

            # S04 §3: Author reads back real obligations via --read-obligations --run-id --request (zero writes!)
            cu2_files_before_ro = sorted(p.relative_to(issuance_root).as_posix() for p in (issuance_root / "doc" / "features" / BLUEPRINT / "other-unit").rglob("*") if p.is_file())
            clean_env = {k: v for k, v in os.environ.items() if not k.startswith("MAISON_GOAL_")}
            req_rel_for_ro = req_json_path.relative_to(issuance_root).as_posix()
            ro_p = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", cu2, "--action", "plan", "--read-obligations",
                 "--run-id", run_id_iso, "--request", req_rel_for_ro, "--attempt-id", real_attempt_id, "--json"],
                cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, ro_p.returncode, ro_p.stdout + ro_p.stderr)
            ro_doc = json.loads(ro_p.stdout)
            self.assertEqual((True, "signed_preview", run_id_iso, real_attempt_id, d_iso["cu_requirement"]["path"]),
                             (ro_doc.get("read_only"), ro_doc.get("mode"), ro_doc.get("run_id"), ro_doc.get("attempt_id"), ro_doc.get("requirement_path")), ro_doc)
            ec = ro_doc.get("execution_context") or {}
            self.assertEqual("work-unit-author", ec.get("actor"), ro_doc)
            self.assertEqual("work-unit-author", ec.get("purpose"), f"purpose 须从真实 workInput.material.purpose 读取而非空值：{ro_doc}")
            self.assertEqual("author", ec.get("write_boundary_role"), ro_doc)
            self.assertEqual(req_payload["context"]["chain"], ec.get("applicable_check_families"), ro_doc)
            self.assertTrue((ec.get("request_reference") or {}).get("sha256"), ro_doc)
            self.assertEqual("1.1", (ro_doc.get("facts_subject") or {}).get("schema_version"), ro_doc)
            self.assertEqual({"feature": cu2, "run_id": run_id_iso}, (ro_doc.get("facts_subject") or {}).get("subject"), ro_doc)
            self.assertTrue((ro_doc.get("facts_subject") or {}).get("established_by"), ro_doc)
            self.assertIn("AC-002", ro_doc["text"], "动态只读义务必须读到最后一条有效验收条目")
            self.assertIn('schema_version="1.1"', ro_doc["text"])
            self.assertIn("这是原签发的只读副本。查阅本次依据，不提交、不代办原任务。", ro_doc["text"])
            self.assertNotIn("在本次写界内交付所需成果", ro_doc["text"], "signed_preview 仅给只读副本边界，不得给作者交付/提交动作指令")
            self.assertIn("打开当前原生请求、适用义务和它指向的完整明细", ro_doc["text"])
            self.assertNotIn("--execute-verifier", ro_doc["text"], "只读义务尾导航不得要求作者代跑 verifier/closure")
            self.assertNotIn("--sync-closure", ro_doc["text"])
            self.assertEqual(cu2_files_before_ro,
                             sorted(p.relative_to(issuance_root).as_posix() for p in (issuance_root / "doc" / "features" / BLUEPRINT / "other-unit").rglob("*") if p.is_file()))

            # S04 §3: Out-of-chain --action testing MUST fail closed!
            ro_out_chain = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", cu2, "--action", "testing", "--read-obligations",
                 "--run-id", run_id_iso, "--request", req_rel_for_ro, "--attempt-id", real_attempt_id],
                cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, ro_out_chain.returncode, "超出本次签发职责链的 --action testing 必须拦截")

            # S04 §3: Managed host env (MAISON_GOAL_RUN_ID / MAISON_GOAL_ATTEMPT_PHASE / MAISON_GOAL_ATTEMPT) binds real invocation
            managed_env = {
                **os.environ,
                "MAISON_GOAL_RUN_ID": run_id_iso,
                "MAISON_GOAL_ATTEMPT_PHASE": "work-unit-author",
                "MAISON_GOAL_ATTEMPT": real_attempt_id,
            }
            for signed_act in req_payload["context"]["chain"]:
                ro_mg = subprocess.run(
                    ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                     "--feature", cu2, "--action", signed_act, "--read-obligations", "--json"],
                    cwd=str(issuance_root), env=managed_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertEqual(0, ro_mg.returncode, f"受管环境变量读取链内职责 {signed_act} 应成功：{ro_mg.stdout}{ro_mg.stderr}")
                mg_doc = json.loads(ro_mg.stdout)
                self.assertEqual("managed_author", mg_doc.get("mode"), mg_doc)
                self.assertEqual("work-unit-author", (mg_doc.get("execution_context") or {}).get("purpose"), mg_doc)
            ro_mg_oob = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", cu2, "--action", "testing", "--read-obligations"],
                cwd=str(issuance_root), env=managed_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, ro_mg_oob.returncode, "受管环境下链外 --action testing 必须拦截")
            ro_mg_conflict = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", cu2, "--action", "plan", "--read-obligations", "--attempt-id", "other-attempt"],
                cwd=str(issuance_root), env=managed_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, ro_mg_conflict.returncode, "受管环境下命令行 --attempt-id 与宿主注入冲突必须拦截")

            # S04 §3: Passing --run-id (with OR without --attempt-id) WITHOUT --request or host env returns navigation_only (no events scan!)
            for extra_nav_args in ([], ["--attempt-id", real_attempt_id]):
                ro_nav = subprocess.run(
                    ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                     "--feature", cu2, "--action", "plan", "--read-obligations", "--run-id", run_id_iso, *extra_nav_args, "--json"],
                    cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertEqual(0, ro_nav.returncode, ro_nav.stdout + ro_nav.stderr)
                nav_doc = json.loads(ro_nav.stdout)
                self.assertEqual(("navigation_only", run_id_iso, None, None),
                                 (nav_doc.get("mode"), nav_doc.get("run_id"), nav_doc.get("attempt_id"), nav_doc.get("execution_context")), nav_doc)
                self.assertTrue((nav_doc.get("navigation") or {}).get("status_command"), nav_doc)
                self.assertIn("--request", (nav_doc.get("navigation") or {}).get("read_obligations_command", ""), nav_doc)
                self.assertNotIn("prepare-blueprint-design.ts", nav_doc.get("text", ""), nav_doc)
                self.assertNotIn("--freeze-scope", nav_doc.get("text", ""), nav_doc)

            # S04 §3: SAME run_id + --request with WRONG attempt_id MUST fail closed!
            ro_bad_att = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", cu2, "--action", "plan", "--read-obligations",
                 "--run-id", run_id_iso, "--request", req_rel_for_ro, "--attempt-id", "wrong-attempt-999"],
                cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, ro_bad_att.returncode, "同 run/request 错 attempt_id 必须 fail closed")
            # S04 §3: Managed --run-id + --requirement override MUST fail closed!
            ro_ovr = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", cu2, "--action", "plan", "--read-obligations",
                 "--run-id", run_id_iso, "--requirement", "非法覆盖原需求"],
                cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, ro_ovr.returncode, "受管 --run-id 与 --requirement 混传必须 fail closed")
            self.assertIn("混传", ro_ovr.stderr + ro_ovr.stdout)
            # Wrong run_id MUST fail closed (cannot attach old/wrong conclusion)
            ro_bad = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", cu2, "--action", "plan", "--read-obligations", "--run-id", "wrong-run-id-404"],
                cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, ro_bad.returncode, "错误 run_id 不得静默回退读取旧/默认结论")
            # S04 §2.3: --write-obligations is retired
            ro_wo_ret = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", cu2, "--action", "plan", "--write-obligations"],
                cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, ro_wo_ret.returncode, "--write-obligations 已退场")

            # R5：同一份签发请求在“已收无后继”且“今日材料失鲜”时回读 -> 必须按 acceptedSessionReport 判为 historical_preview，
            # 不读取今日知识/契约/验收，且不受今日 readFeature 失鲜阻断
            run_dir_iso = issuance_root / "doc" / "features" / BLUEPRINT / "other-unit" / "goal-runs" / run_id_iso
            ev_file_iso = run_dir_iso / "events.jsonl"
            ev_backup_iso = ev_file_iso.read_bytes()
            cu_req_abs_iso = issuance_root / d_iso["cu_requirement"]["path"]
            cu_req_backup_iso = cu_req_abs_iso.read_bytes()
            try:
                p_acc = _node(
                    issuance_root,
                    "import * as fs from 'node:fs'; import * as path from 'node:path'; import * as crypto from 'node:crypto'; import { pathToFileURL } from 'node:url';"
                    "const [root, runDir, reqAbs] = process.argv.slice(1);"
                    "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                    "const n = loadNative(root);"
                    "const { readSessionExecution } = n.module('scripts/utils/session-execution-handoff.ts');"
                    "const issued = readSessionExecution(runDir, reqAbs);"
                    "const repRel = path.posix.join(path.posix.dirname(issued.reference.path), 'accepted-report.json');"
                    "const repObj = { report: { status: 'passed', summary: 'done', details: 'ok' }, post_snapshot: null };"
                    "const repBytes = Buffer.from(JSON.stringify(repObj), 'utf8');"
                    "fs.writeFileSync(path.join(runDir, ...repRel.split('/')), repBytes);"
                    "const repSha = crypto.createHash('sha256').update(repBytes).digest('hex');"
                    "const evLine = JSON.stringify({ type: 'agent_invoke_end', ts: new Date().toISOString(), phase: issued.request.context.phase, invoke_id: issued.request.invoke_id, status: 'passed', exit_code: 0, handoff_report: { path: repRel, sha256: repSha, request_sha256: issued.reference.sha256 } });"
                    "fs.appendFileSync(path.join(runDir, 'events.jsonl'), evLine + '\\n', 'utf8');",
                    str(issuance_root), str(run_dir_iso), str(req_json_path),
                )
                self.assertEqual(0, p_acc.returncode, p_acc.stdout + p_acc.stderr)
                # 1) 已收无后继（仍与 latest 同 SHA）-> 必须判 historical_preview，不回填今日 AC-002
                ro_hist1 = subprocess.run(
                    ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                     "--feature", cu2, "--action", "plan", "--read-obligations",
                     "--run-id", run_id_iso, "--request", req_rel_for_ro, "--attempt-id", real_attempt_id, "--json"],
                    cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertEqual(0, ro_hist1.returncode, ro_hist1.stdout + ro_hist1.stderr)
                h1_doc = json.loads(ro_hist1.stdout)
                self.assertEqual("historical_preview", h1_doc.get("mode"), f"已收无后继不得误判为当期 signed_preview：{h1_doc}")
                self.assertIn("历史已收请求不回填当前活跃阶段的知识、契约或验收义务", h1_doc.get("text", ""))
                self.assertNotIn("AC-002", h1_doc.get("text", ""), "已收无后继历史回读不得回填今日验收义务")
                self.assertNotIn("在本次写界内交付所需成果", h1_doc.get("text", ""))
                # 2) 今日需求原件失鲜/缺失 -> 历史已收请求与 navigation_only 仍可读回，不因今日 readFeature 报错阻断
                cu_req_abs_iso.unlink()
                ro_hist_stale = subprocess.run(
                    ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                     "--feature", cu2, "--action", "plan", "--read-obligations",
                     "--run-id", run_id_iso, "--request", req_rel_for_ro, "--attempt-id", real_attempt_id, "--json"],
                    cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertEqual(0, ro_hist_stale.returncode, f"今日材料失鲜不得阻断历史已收请求回读：{ro_hist_stale.stdout}{ro_hist_stale.stderr}")
                self.assertEqual("historical_preview", json.loads(ro_hist_stale.stdout).get("mode"))
                ro_nav_stale = subprocess.run(
                    ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                     "--feature", cu2, "--action", "plan", "--read-obligations", "--run-id", run_id_iso, "--json"],
                    cwd=str(issuance_root), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertEqual(0, ro_nav_stale.returncode, f"今日材料失鲜不得阻断只读运行导航：{ro_nav_stale.stdout}{ro_nav_stale.stderr}")
                self.assertEqual("navigation_only", json.loads(ro_nav_stale.stdout).get("mode"))
            finally:
                ev_file_iso.write_bytes(ev_backup_iso)
                cu_req_abs_iso.write_bytes(cu_req_backup_iso)

            # S04 §1: Re-entering active run WITHOUT explicit change continues SAME run, even if a sibling image is dropped later!
            late_sibling = cu2_req_abs.parent / "late-sibling-after-sign.png"
            late_sibling.write_bytes(PNG_1X1 + b"late")
            try:
                c_re_plain, re_plain, raw_re_plain = _cli(
                    issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT, "--prepare-only",
                )
                self.assertEqual((0, True, "run", run_id_iso),
                                 (c_re_plain, re_plain.get("reused_binding"), re_plain.get("scope_owner"), re_plain.get("run_id")),
                                 f"已签发运行事后新增旁图时无显式变更复读须继续原 run：{raw_re_plain}")
            finally:
                late_sibling.unlink(missing_ok=True)

            # S04 §1: Re-passing --requested-phases on active run whose native manifest does not store requested_phases
            # MUST NOT guess from mutable feature.yaml (sameTarget/sameRes/sameSrc/sameChain removed) -> owner_request_unverifiable + nav!
            c_re_ph, re_ph, raw_re_ph = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--requested-phases", "spec,plan,coding,review,ut",
                "--requested-results", "plan.md",
                "--requested-results", comma_result,
                "--prepare-only",
            )
            self.assertEqual((1, True, True), (c_re_ph, re_ph.get("blocked"), re_ph.get("owner_request_unverifiable")),
                             f"活动运行原生未保存 requested_phases 时重传须报 owner_request_unverifiable（禁止凭候选反推）：{raw_re_ph}")
            self.assertTrue(re_ph.get("status_command") or re_ph.get("navigation_command"), re_ph)

            # S04 §1: Explicitly reversing business impact on owned run MUST block and hand back to owner!
            c_imp_rev, imp_rev, raw_imp_rev = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--impact-behavior-change", "true",
                "--impact-reason", "反转业务影响判断",
                "--impact-basis", d_iso["cu_requirement"]["path"],
                "--prepare-only",
            )
            self.assertEqual((1, True, True), (c_imp_rev, imp_rev.get("blocked"), imp_rev.get("explicit_change_mismatch")),
                             f"显式反转业务影响判断必须交回当前 owner：{raw_imp_rev}")

            # S04 §1: Plain non-CU feature dispatch returns native entry WITHOUT prefilling phase='spec'
            c_plain, plain_res, raw_plain = _cli(issuance_root, "dispatch", "--feature", "PLAIN-NON-CU")
            self.assertEqual((0, "plain_feature", None), (c_plain, plain_res.get("route"), plain_res.get("phase")), raw_plain)

            # R6.3 Rev18: Same bytes copied to a DIFFERENT requirement-file path MUST block!
            dup_req_rel = f"doc/features/{BLUEPRINT}/other-unit/dup-copy-req.md"
            (issuance_root / dup_req_rel).write_bytes(cu2_req_bytes_orig)
            try:
                c_same_txt, same_txt, raw_same_txt = _cli(
                    issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                    "--requirement-file", dup_req_rel, "--prepare-only",
                )
                self.assertEqual((1, True, True), (c_same_txt, same_txt.get("blocked"), same_txt.get("explicit_change_mismatch")),
                                 f"同文异源 --requirement-file 必须拦截：{raw_same_txt}")
            finally:
                (issuance_root / dup_req_rel).unlink(missing_ok=True)

            # R6.3 Rev16: Explicit change (--requested-results) against active/frozen run MUST block instead of silently continuing old run!
            c_act_mm, act_mm, raw_act_mm = _cli(
                issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--requested-results", "新增未声明交付件.md", "--prepare-only",
            )
            self.assertEqual((1, True, True), (c_act_mm, act_mm.get("blocked"), act_mm.get("explicit_change_mismatch")), raw_act_mm)
            self.assertIsNone(act_mm.get("next_public_command"), act_mm)
            # Reviewer audience MUST NOT receive author-only write/freeze/prepare-blueprint-design commands
            rev_p = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", cu2, "--action", "plan", "--audience", "reviewer"],
                cwd=str(issuance_root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, rev_p.returncode, rev_p.stderr)
            for author_only in ("prepare-blueprint-design.ts", "--freeze-scope", "established_by:", "写进契约顶层"):
                self.assertNotIn(author_only, rev_p.stdout, f"reviewer 受众不得收到作者写指令 {author_only}")

            # Adding an unused inventory image does NOT rewrite bound cu-requirement.md or break re-entry
            (issuance_root / "doc" / "features" / BLUEPRINT / "inbox" / "extra-inv.png").write_bytes(PNG_1X1 + b"inv2")
            (issuance_root / "doc" / "features" / BLUEPRINT / "inbox" / ".classify.json").write_text(
                '{"RR/prd.md":"RR","ux.png":"UX","extra-inv.png":"UX"}', encoding="utf-8"
            )
            self.assertEqual(0, _cli(issuance_root, "import", "--feature", BLUEPRINT)[0])
            c_re_after_inv, re_after_inv, raw_re_inv = _cli(issuance_root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT)
            self.assertEqual((0, True, "run", run_id_iso), (c_re_after_inv, re_after_inv.get("reused_binding"), re_after_inv.get("scope_owner"), re_after_inv.get("run_id")), raw_re_inv)
            self.assertEqual(cu2_req_bytes_orig, cu2_req_abs.read_bytes())

            # Long obligation list: read-only --read-obligations returns full untruncated content through real tail item without writing part cards
            cu1_dir = issuance_root / "doc" / "features" / BLUEPRINT / "balance-refresh"
            many_acs = [{"id": f"AC-MANY-{k:02d}", "priority": "P1",
                         "description": f"多条目全量读取验收第 {k:02d} 项：" + ("详细前置与可见反馈校验" * 8),
                         "expected_result": "按序保留全部验收条目至末项"} for k in range(1, 35)]
            (cu1_dir / "acceptance.yaml").write_text(
                yaml.safe_dump({"criteria": many_acs, "boundaries": []}, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            ro_many = subprocess.run(
                ["node", str(issuance_root / KT), "--project-root", str(issuance_root),
                 "--feature", CU, "--action", "spec", "--read-obligations", "--json"],
                cwd=str(issuance_root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, ro_many.returncode, ro_many.stdout + ro_many.stderr)
            ro_many_doc = json.loads(ro_many.stdout)
            ro_many_txt = ro_many_doc["text"]
            self.assertTrue(ro_many_doc.get("read_only"))
            self.assertGreater(len(ro_many_txt.encode("utf-8")), 4096)
            self.assertIn("AC-MANY-01", ro_many_txt)
            self.assertIn("AC-MANY-34", ro_many_txt)
            self.assertIn("## 原生输入与交付边界", ro_many_txt)
            self.assertEqual([], list((cu1_dir / "context").glob("*-part*.md")) if (cu1_dir / "context").is_dir() else [])

    def test_s04_parent_initial_design_run_blocks_cu_preparation(self) -> None:
        """S04 §4 拆分方法：文件来源父运行存在且未建子任务时，status/next/dispatch 只给父单入口；不同需求 B、同文异源与内联改传均拦截。"""
        with tempfile.TemporaryDirectory(prefix="s05-parent-run-") as td:
            root = self._clone_registered_workspace(Path(td) / "parent")
            cu2 = cu_id(BLUEPRINT, "other-unit")
            req_f1_rel = f"doc/features/{BLUEPRINT}/req-parent-src.md"
            req_f2_rel = f"doc/features/{BLUEPRINT}/req-parent-copy.md"
            req_f_txt = "# 文件来源父运行需求\n\n完成首页余额刷新与后台过期缓存清理。\n"
            (root / req_f1_rel).write_text(req_f_txt, encoding="utf-8")
            (root / req_f2_rel).write_text(req_f_txt, encoding="utf-8")
            req_b_rel = f"doc/features/{BLUEPRINT}/req-b-other.md"
            (root / req_b_rel).write_text("# 完全不同的新需求 B\n\n新增离线对账单导出功能，与余额刷新无关。\n", encoding="utf-8")
            parent_run_id = "20261216-parent-file"
            p_born = _node(
                root,
                "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, runId, bpId, reqRel] = process.argv.slice(1);"
                "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "const n = loadNative(root);"
                "const { buildInitialDesignGoalManifest, resolveRequirementInput } = n.module('scripts/utils/goal-manifest.ts');"
                "const inp = resolveRequirementInput({ projectRoot: n.root, requirementFile: reqRel });"
                "const manifest = buildInitialDesignGoalManifest({"
                "  feature: bpId, run_mode: 'attended', adapter: 'codex', requirement: inp.text, requirement_source_files: inp.sources,"
                "  initial_design: { completion_target: 'feature', requested_phases: ['spec', 'plan'], requested_results: ['plan.md'] },"
                "}, { projectRoot: n.root, runId });"
                "const res = n.module('scripts/utils/goal-run-creation.ts').createGoalRun({"
                "  projectRoot: n.root, frameworkRoot: n.frameworkRoot, manifest, chain: [],"
                "});"
                "process.stdout.write(JSON.stringify(res));",
                str(root), parent_run_id, BLUEPRINT, req_f1_rel,
            )
            self.assertEqual(0, p_born.returncode, p_born.stdout + p_born.stderr)
            c_pr_st, pr_st, raw_pr_st = _cli(root, "status", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "initial_design_run", parent_run_id),
                             (c_pr_st, pr_st.get("stage"), pr_st.get("scope_owner"), pr_st.get("current_run_id")), raw_pr_st)
            self.assertIn(f"--feature {BLUEPRINT} --run-id {parent_run_id}", pr_st.get("next_public_command", ""))
            c_pr_dsp, pr_dsp, raw_pr_dsp = _cli(root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT)
            self.assertEqual((0, "initial_design_run", parent_run_id),
                             (c_pr_dsp, pr_dsp.get("scope_owner"), pr_dsp.get("run_id")), raw_pr_dsp)
            c_pf_ok, pf_ok, raw_pf_ok = _cli(root, "dispatch", "--feature", cu2, "--requirement-file", req_f1_rel, "--prepare-only")
            self.assertEqual((0, "initial_design_run", parent_run_id), (c_pf_ok, pf_ok.get("scope_owner"), pf_ok.get("run_id")), raw_pf_ok)
            c_diff, diff_res, raw_diff = _cli(root, "dispatch", "--feature", cu2, "--requirement-file", req_b_rel, "--prepare-only")
            self.assertEqual((1, True, True, "initial_design_run", parent_run_id),
                             (c_diff, diff_res.get("blocked"), diff_res.get("requirement_mismatch"), diff_res.get("owner"), diff_res.get("run_id")),
                             f"不同需求 B 既不得串用父运行 A，也不得绕过父运行 A 另开 CU：{raw_diff}")
            self.assertIsNone(diff_res.get("next_public_command"), raw_diff)
            c_pf_dup, pf_dup, raw_pf_dup = _cli(root, "dispatch", "--feature", cu2, "--requirement-file", req_f2_rel, "--prepare-only")
            self.assertEqual((1, True, True), (c_pf_dup, pf_dup.get("blocked"), pf_dup.get("requirement_mismatch")), f"文件父运行同文异源必须拦截：{raw_pf_dup}")
            c_pf_inl, pf_inl, raw_pf_inl = _cli(root, "dispatch", "--feature", cu2, "--requirement", req_f_txt, "--prepare-only")
            self.assertEqual((1, True, True), (c_pf_inl, pf_inl.get("blocked"), pf_inl.get("requirement_mismatch")), f"文件父运行改传内联文本必须拦截：{raw_pf_inl}")
            c_pf_tgt, pf_tgt, raw_pf_tgt = _cli(root, "dispatch", "--feature", cu2, "--completion-target", "request", "--prepare-only")
            self.assertEqual((1, True, True), (c_pf_tgt, pf_tgt.get("blocked"), pf_tgt.get("requirement_mismatch")), f"父单显式目标变化必须分流：{raw_pf_tgt}")
            # A1：父单存在时显式 --ux 换无关图必须在返回父单前被拦截
            c_pf_ux, pf_ux, raw_pf_ux = _cli(root, "dispatch", "--feature", cu2, "--ux", f"doc/features/{BLUEPRINT}/other-unit/unrelated-parent-ux.png", "--prepare-only")
            self.assertEqual((1, True, True), (c_pf_ux, pf_ux.get("blocked"), pf_ux.get("requirement_mismatch")), f"父单显式换无关图不得静默续旧父单：{raw_pf_ux}")

            # R4：compareExplicitRequest 禁止子串近名误认（design/foo.png.bak 不得匹配 design/foo.png），且缺完成目标时显式 --completion-target 报 unverifiable
            p_r4 = _node(
                root,
                "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root] = process.argv.slice(1);"
                "const { compareExplicitRequest } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "const nearName = compareExplicitRequest(root, 'case', { reqText: '采用 design/foo.png.bak' }, { uxPaths: ['design/foo.png'] });"
                "const missingTarget = compareExplicitRequest(root, 'case', { reqText: 'ok', completionTarget: null }, { completionTarget: 'request' });"
                "process.stdout.write(JSON.stringify({ nearName, missingTarget }));",
                str(root),
            )
            self.assertEqual(0, p_r4.returncode, p_r4.stdout + p_r4.stderr)
            r4_doc = json.loads(p_r4.stdout)
            self.assertTrue(r4_doc["nearName"]["mismatch"], f"近名 .bak 文本不得冒充 design/foo.png：{r4_doc}")
            self.assertEqual((True, True), (r4_doc["missingTarget"]["mismatch"], r4_doc["missingTarget"]["unverifiable"]),
                             f"缺完成目标时显式 --completion-target 不得静默放行：{r4_doc}")

            # R4：同一父单终局（COMPLETED）时，status / next(JSON+card) / dispatch 三个出口全部一致不发续跑命令；后台 transport=process 保只读观察
            parent_run_dir = root / "doc" / "features" / BLUEPRINT / "goal-runs" / parent_run_id
            parent_ev = parent_run_dir / "events.jsonl"
            parent_ev_orig = parent_ev.read_bytes()
            parent_ctrl = parent_run_dir / "control.json"
            parent_ctrl_orig = parent_ctrl.read_bytes() if parent_ctrl.is_file() else None
            try:
                # 1) 后台运行态（owner.kind=process, state=active）-> 不发 --run-mode attended --next
                parent_ctrl.write_text(json.dumps({
                    "schema_version": "1.0", "run_id": parent_run_id, "current_epoch": 1,
                    "owner": {"kind": "process", "owner_id": "bg-1", "epoch": 1, "state": "active"},
                }), encoding="utf-8")
                c_bg_nx, bg_nx, raw_bg_nx = _cli(root, "next", "--feature", BLUEPRINT)
                self.assertEqual((0, "S6", "wait", None), (c_bg_nx, bg_nx.get("stage"), bg_nx.get("outcome"), bg_nx.get("next_public_command")), raw_bg_nx)
                self.assertNotIn("--run-mode attended", bg_nx.get("card", ""), raw_bg_nx)
                c_bg_dsp, bg_dsp, raw_bg_dsp = _cli(root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT, "--prepare-only")
                self.assertEqual((0, True, None), (c_bg_dsp, bg_dsp.get("observing"), bg_dsp.get("next_public_command")), raw_bg_dsp)
                # 2) HALTED 态 -> 三个出口均阻断并交恢复依据，不发续跑命令
                if parent_ctrl_orig is not None:
                    parent_ctrl.write_bytes(parent_ctrl_orig)
                else:
                    parent_ctrl.unlink(missing_ok=True)
                parent_ev.write_bytes(parent_ev_orig + (json.dumps({
                    "type": "run_end", "ts": "2026-12-17T00:01:00Z", "status": "HALTED", "halt_reason": "waiting_user_clarification",
                }) + "\n").encode("utf-8"))
                c_hl_st, hl_st, raw_hl_st = _cli(root, "status", "--feature", BLUEPRINT)
                c_hl_nx, hl_nx, raw_hl_nx = _cli(root, "next", "--feature", BLUEPRINT)
                c_hl_dsp, hl_dsp, raw_hl_dsp = _cli(root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT, "--prepare-only")
                self.assertEqual((0, "blocked", None), (c_hl_st, hl_st.get("outcome"), hl_st.get("next_public_command")), raw_hl_st)
                self.assertEqual((0, "blocked", None), (c_hl_nx, hl_nx.get("outcome"), hl_nx.get("next_public_command")), raw_hl_nx)
                self.assertNotIn("--run-mode attended", hl_nx.get("card", ""), raw_hl_nx)
                self.assertEqual((1, True, True, None), (c_hl_dsp, hl_dsp.get("blocked"), hl_dsp.get("halted"), hl_dsp.get("next_public_command")), raw_hl_dsp)
            finally:
                parent_ev.write_bytes(parent_ev_orig)
                if parent_ctrl_orig is not None:
                    parent_ctrl.write_bytes(parent_ctrl_orig)
                else:
                    parent_ctrl.unlink(missing_ok=True)

    def test_s04_two_cu_independent_freeze_closure_and_empty_chain_guard(self) -> None:
        """S04 §4 拆分方法：双 CU 独立冻结（含首单元 exact_bytes 与登记后篡改 AR/story.md 拦截）、逐单元 plan 收口及 next S6 complete 与 end_target 一致。"""
        with tempfile.TemporaryDirectory(prefix="s05-two-cu-") as td:
            root = self._clone_registered_workspace(Path(td) / "two-cu")
            bp_dir = root / "doc" / "features" / BLUEPRINT
            story_file = bp_dir / "AR" / "story.md"
            orig_story = story_file.read_bytes()
            cu2 = cu_id(BLUEPRINT, "other-unit")

            # Prepare & freeze CU1 (balance-refresh)
            p_cu = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-cu-request"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_cu.returncode, p_cu.stdout + p_cu.stderr)
            req_rel = json.loads(p_cu.stdout)["path"]
            self.assertEqual(0, _ts(
                root, "scripts/goal-mode-entry.ts",
                "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--prepare-scope", "--completion-target", "request",
                "--requested-phases", "plan", "--requested-results", "contracts.yaml", "--requirement-file", req_rel,
            ).returncode)
            self.assertEqual(0, subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            ).returncode)

            # Observe frozen CU1 exact_bytes binding & reject post-registration AR/story.md tamper
            obs = subprocess.run(["node", str(OBSERVE), str(root), BLUEPRINT, "plan", "--story-initiated"],
                                 cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, obs.returncode, obs.stdout + obs.stderr)
            obs_data = json.loads(obs.stdout)
            rb = next(u for u in obs_data["units"] if u["change_unit_id"] == "balance-refresh")["requirement_binding"]
            self.assertTrue(rb["ok"], rb)
            self.assertEqual("exact_bytes", rb.get("proof_level"), rb)
            try:
                story_file.write_bytes(orig_story + b"\n<!-- tampered -->\n")
                obs_bad_p = subprocess.run(
                    ["node", str(OBSERVE), str(root), BLUEPRINT, "plan", "--story-initiated"],
                    cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertEqual(0, obs_bad_p.returncode, obs_bad_p.stdout + obs_bad_p.stderr)
                obs_bad = json.loads(obs_bad_p.stdout)
                rb_bad = next(u for u in obs_bad["units"] if u["change_unit_id"] == "balance-refresh")["requirement_binding"]
                self.assertFalse(rb_bad["ok"])
            finally:
                story_file.write_bytes(orig_story)

            # R3 零 CU / 消费根直跑 check-change-unit.ts 校验
            chk_cu_cli = subprocess.run(
                ["npx", "ts-node", "framework/harness/scripts/check-change-unit.ts", "--project-root", ".", "--blueprint", BLUEPRINT, "--readiness", "--json"],
                cwd=str(root), shell=(os.name == "nt"), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
            )
            self.assertEqual(0, chk_cu_cli.returncode, chk_cu_cli.stdout + chk_cu_cli.stderr)
            self.assertIn(CU, chk_cu_cli.stdout)

            # R3 S6 原生 CU 推进全链
            self.assertEqual(1, _cli(root, "next", "--delivery", "spec_plan", "--feature", BLUEPRINT)[0])
            c_s6, s6_1, raw_s6 = _cli(root, "next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", CU, "plan"), (c_s6, s6_1.get("stage"), s6_1.get("current_cu"), s6_1.get("current_phase")), raw_s6)
            self.assertNotIn("delivery-target", str(s6_1))
            c_d1, d1, raw_d1 = _cli(root, "dispatch", "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-only")
            self.assertEqual((0, "plan"), (c_d1, d1.get("phase")), raw_d1)
            self.assertIn("framework/harness/harness-runner.ts --phase plan", d1.get("next_public_command", ""))
            c_d2_dual, d2_dual, raw_d2_dual = _cli(
                root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--requested-phases", "spec,plan", "--requested-results", "spec.md", "--requested-results", "plan.md",
                "--prepare-only",
            )
            self.assertEqual(0, c_d2_dual, raw_d2_dual)
            self.assertIn("--completion-target feature", d2_dual.get("next_public_command", ""))
            self.assertIn("--requested-phases spec,plan", d2_dual.get("next_public_command", ""))
            self.assertIn("--requested-results spec.md --requested-results plan.md", d2_dual.get("next_public_command", ""))
            c_d2, d2, raw_d2 = _cli(
                root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT,
                "--completion-target", "request", "--requested-phases", "plan", "--requested-results", "contracts.yaml", "--prepare-only",
            )
            self.assertEqual((0, "plan"), (c_d2, d2.get("phase")), raw_d2)
            prep_cmd_cu2 = d2.get("next_public_command", "")
            self.assertIn("framework/harness/scripts/goal-mode-entry.ts", prep_cmd_cu2)
            self.assertIn("--prepare-scope", prep_cmd_cu2)
            self.assertNotIn("--freeze-scope", prep_cmd_cu2)
            self.assertEqual(orig_story, story_file.read_bytes(), "dispatch 不得覆写 AR/story.md")

            def _complete_plan_for_cu(unit_fid: str, unit_slug: str, impl_method: str) -> None:
                u_dir = bp_dir / unit_slug
                self.assertEqual(0, _ts(root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                                        "--feature", unit_fid, "--phase", "plan").returncode)
                _write_facts_11(root, u_dir, unit_fid, "plan", established_by="plan", scope_fp=_scope_fingerprint(root, u_dir))
                c_bytes = (u_dir / "change-unit.yaml").read_bytes()
                c_doc = yaml.safe_load(c_bytes)
                impl_r = f"planned:{IMPACT_BASIS}#{impl_method}"
                test_r = f"planned:02-Feature/WalletMain/src/test/HomeRepository.test.ets#{impl_method}"
                ctr = yaml.safe_load((u_dir / "contracts.yaml").read_text(encoding="utf-8"))
                ctr["change_unit"] = {
                    "change_unit_ref": {"artifact": "change-unit@1", "component_id": c_doc["component_id"], "blueprint_id": c_doc["blueprint_id"],
                                        "change_unit_id": c_doc["change_unit_id"], "revision": c_doc["revision"],
                                        "artifact_sha256": "sha256:" + hashlib.sha256(c_bytes).hexdigest()},
                    "predicate_mappings": [{"predicate_id": x["predicate_id"], "implementation_refs": [impl_r], "test_refs": [test_r]}
                                           for x in c_doc.get("target_predicates") or []],
                    "provide_mappings": [{"provide_id": x["provide_id"], "implementation_refs": [impl_r], "test_refs": [test_r]}
                                         for x in c_doc.get("provides") or []],
                    "design_ref_mappings": [{"design_ref": r, "implementation_refs": [impl_r], "verification_refs": [test_r]}
                                            for r in c_doc.get("design_refs") or []],
                }
                (u_dir / "contracts.yaml").write_text(yaml.safe_dump(ctr, allow_unicode=True, sort_keys=False), encoding="utf-8")
                if (u_dir / "use-cases.yaml").is_file():
                    uc_d = yaml.safe_load((u_dir / "use-cases.yaml").read_text(encoding="utf-8"))
                    uc_d.update({
                        "coordinator": "HomeRepository", "ui_bindings": [{"ui": "HomePage", "role": "owner"}],
                        "use_cases": [{
                            "id": f"uc-{unit_slug}", "name": unit_slug, "description": "CU 方案", "coordinator": "HomeRepository",
                            "ui_bindings": [{"ui": "HomePage", "role": "entry", "user_actions": []}],
                            "state_model": {"phases": ["idle", "ready"]}, "main_flow": [{"step": 1, "action": f"调用 {impl_r}"}],
                            "exceptions": [{"condition": "失败", "recovery": "保留缓存"}],
                            "verified_predicates": [x["predicate_id"] for x in c_doc.get("target_predicates") or []],
                        }],
                    })
                    (u_dir / "use-cases.yaml").write_text(yaml.safe_dump(uc_d, allow_unicode=True, sort_keys=False), encoding="utf-8")
                hr_p = _ts(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", unit_fid)
                summ_p = json.loads((u_dir / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
                self.assertEqual("PASS", summ_p.get("verdict"), hr_p.stdout[-1500:] + hr_p.stderr[-600:])
                vreq_p = json.loads((root / summ_p["verifier_request"]).read_text(encoding="utf-8"))
                _, n_exec, raw_exec = _cli(root, "next", "--feature", BLUEPRINT)
                self.assertIn("harness-runner.ts --execute-verifier --phase plan", n_exec.get("next_public_command", ""), raw_exec)
                (root / summ_p["verifier_report"]).write_text(_stand_in_reply((root / vreq_p["prompt_path"]).read_text(encoding="utf-8"), vreq_p["subject_id"]), encoding="utf-8")
                _, n_close, raw_close = _cli(root, "next", "--feature", BLUEPRINT)
                self.assertIn("harness-runner.ts --sync-closure --phase plan", n_close.get("next_public_command", ""), raw_close)
                self.assertEqual(0, _ts(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", unit_fid, "--phase", "plan").returncode)
                cl_p = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "plan", "--feature", unit_fid)
                self.assertEqual(0, cl_p.returncode, cl_p.stdout[-1500:] + cl_p.stderr[-600:])

            # 闭合 CU1 -> next 自动推进到 CU2（prepare-scope-input，交真实单元信息与决策指引）
            _complete_plan_for_cu(CU, "balance-refresh", "refreshBalance")
            c_after_cu1, s6_cu2_disp, raw_cu2_disp = _cli(root, "next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "prepare-scope-input", cu2), (c_after_cu1, s6_cu2_disp.get("stage"), s6_cu2_disp.get("next"), s6_cu2_disp.get("current_cu")), raw_cu2_disp)

            # 执行 CU2 --prepare-scope 写出 feature.yaml 后：next 与 dispatch 均转入 --freeze-scope
            c_prep2, _, raw_prep2 = _run_emitted_goal_entry(root, d2["next_public_argv"], env=os.environ.copy())
            self.assertEqual(0, c_prep2, raw_prep2)
            c_after_prep2, n_frz2, raw_frz2 = _cli(root, "next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "freeze-scope", cu2), (c_after_prep2, n_frz2.get("stage"), n_frz2.get("next"), n_frz2.get("current_cu")), raw_frz2)
            self.assertIn("knowledge-task.mjs --project-root . --feature", n_frz2.get("next_public_command", ""))
            self.assertIn("--freeze-scope", n_frz2.get("next_public_command", ""))
            self.assertNotIn("--prepare-scope", n_frz2.get("next_public_command", ""))
            c_d2_frz, d2_frz, raw_d2_frz = _cli(root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT, "--prepare-only")
            self.assertEqual(0, c_d2_frz, raw_d2_frz)
            self.assertIn("--freeze-scope", d2_frz.get("next_public_command", ""))
            self.assertNotIn("--prepare-scope", d2_frz.get("next_public_command", ""))

            # 执行只读冻结 --freeze-scope -> next 推进至 harness-runner --phase plan -> 闭合 CU2 -> next 抵达 S6 complete 并附可打开产物
            self.assertEqual(0, subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", cu2, "--freeze-scope"],
                                               cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180).returncode)
            c_frz_nxt, n_hr2, raw_hr2 = _cli(root, "next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "harness-runner", cu2, "plan"), (c_frz_nxt, n_hr2.get("stage"), n_hr2.get("next"), n_hr2.get("current_cu"), n_hr2.get("current_phase")), raw_hr2)
            _complete_plan_for_cu(cu2, "other-unit", "cleanExpiredCache")
            c_done, s6_done, raw_done = _cli(root, "next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "complete", "done"), (c_done, s6_done.get("stage"), s6_done.get("outcome"), s6_done.get("next")), raw_done)
            self.assertTrue(s6_done.get("openable_artifacts"), raw_done)
            for art_rel in s6_done["openable_artifacts"]:
                self.assertTrue((root / art_rel).is_file(), art_rel)
                self.assertIn(art_rel, s6_done.get("card", ""))

            # R1：同一次产品产物与逐 CU 证据接正式观察
            import end_target  # noqa: PLC0415
            observed = end_target.observe(
                root, "doc/features", BLUEPRINT, {"kind": "phase", "phase": "plan"},
                case={"blueprint_id": BLUEPRINT}, story_build=STORY_CLI,
            )
            comparison = {
                "product": {key: s6_done.get(key) for key in ("stage", "outcome", "next", "openable_artifacts")},
                "observer": {key: observed.get(key) for key in ("reached", "missing", "product_status", "publish_state")},
                "phases": [
                    {phase: value.get("state") for phase, value in unit.get("phases", {}).items()}
                    for unit in observed.get("units", [])
                ],
            }
            detail = json.dumps(comparison, ensure_ascii=False)
            self.assertEqual([], observed.get("missing"), detail)
            self.assertTrue(observed.get("reached"), detail)
            self.assertEqual(2, len(comparison["phases"]), detail)
            self.assertEqual([], [p for p in comparison["phases"] if "open" in p.values()], detail)


class S05StandaloneBlueprintRevisionTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境缺少 node")

    def test_closed_standalone_blueprint_revision_preserves_old_short_req_and_revises_scope(self) -> None:
        """R4：standalone spec+plan 经真实 harness/check-receipt/sync-closure 闭合后蓝图升版：
        旧 <cu>/cu-requirement.md 原字节保全，新短请求落 context/<sha>/cu-requirement.md；
        同一 owner 下原生 sync-closure/revision 检查真实运行并回报修订后处置，不退回单调辅助函数。"""
        with tempfile.TemporaryDirectory(prefix="s05-rev-") as td:
            root = _private_project(Path(td))
            unit_dir = root / "doc" / "features" / BLUEPRINT / "balance-refresh"
            bp_init_p = root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml"
            bp_init_d = yaml.safe_load(bp_init_p.read_text(encoding="utf-8"))
            bp_init_d.setdefault("discovery", {}).setdefault("inputs", {})["knowledge_context"] = design_fixture.knowledge_context(root, ACCESS)
            bp_init_p.write_text(yaml.safe_dump(bp_init_d, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, bp_init_p, unit_dir / "change-unit.yaml")
            p_req1 = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", ""],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_req1.returncode, p_req1.stderr)
            old_req_rel = json.loads(p_req1.stdout)["path"]
            old_req_abs = root / old_req_rel
            old_req_bytes = old_req_abs.read_bytes()

            self.assertEqual(0, _ts(root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                                    "--feature", CU, "--phase", "spec").returncode)
            self.assertEqual(0, _ts(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                                    "--feature", CU, "--prepare-scope", "--completion-target", "request", "--requested-phases", "spec,plan",
                                    "--requested-results", "spec", "--requested-results", "plan", "--requirement-file", old_req_rel).returncode)
            self.assertEqual(0, subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                                               cwd=str(root), capture_output=True, timeout=180).returncode)
            self.assertEqual(0, _ts(root, "scripts/fidelity-intent-init.ts", "--project-root", str(root), "--feature", CU, "--requirement-file", str(old_req_abs)).returncode)
            bp_doc = yaml.safe_load((root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml").read_text(encoding="utf-8"))
            catalog = yaml.safe_load((root / "doc" / "module-catalog.yaml").read_text(encoding="utf-8"))
            layer_of = {m.get("name"): m.get("layer", "02-Feature") for m in (catalog.get("modules") or [])}
            term_rows = "".join(
                f"| {t['term']} | {t['canonical_module']} | {layer_of.get(t['canonical_module'], '02-Feature')} | {t['confidence']} | {'、'.join(t.get('easily_confused_with') or ['无'])} | [x] |\n"
                for t in (bp_doc.get("terminology") or [])
            )
            fid_ssot = json.loads((unit_dir / "spec" / "reports" / "fidelity-intent.json").read_text(encoding="utf-8"))
            scope_fp = _scope_fingerprint(root, unit_dir)
            _write_facts_11(root, unit_dir, CU, "spec", established_by="spec", scope_fp=scope_fp)
            (unit_dir / "spec" / "spec.md").write_text(
                f"# 首页余额刷新 Spec\n\n## 0. 术语映射表\n\n| 原始术语 | 权威模块 | 所属层 | 置信度 | 易混项 | 用户确认 |\n|---|---|---|---|---|---|\n{term_rows}\n"
                f"## 1. 功能概述\n\n返回首页时自动刷新账户卡片余额。\n\n## Scope 声明\n\n```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\nrationale: 仅在 WalletMain 内部承接\n```\n\n```yaml\nui_change: none\nfidelity_target: {fid_ssot['selected_fidelity']}\nasset_acquisition_mode: {fid_ssot['asset_acquisition_mode']}\n```\n\n"
                "## 2. 目标用户与使用场景\n\n- S1：返回首页触发刷新。\n\n## 3. 功能清单\n\n| 编号 | 功能名称 | 优先级 | 描述 | 关联场景 |\n|---|---|---|---|---|\n| F1 | 返回首页余额刷新 | P0 | 自动刷新 | S1 |\n\n"
                "## 4. 页面/界面描述\n\n首页余额卡片。\n\n## 5. 业务流程图\n\n```mermaid\nflowchart LR\n  A[首页] --> B[刷新余额]\n```\n\n"
                "## 6. 异常/边界场景处理\n\n| 编号 | 异常场景 | 处理方式 |\n|---|---|---|\n"
                "| E1 | 网络超时 | 保留上次缓存并提示重试 |\n| E2 | 服务异常 | 保留缓存并展示降级文案 |\n| E3 | 并发刷新 | 复用在途请求避免重复请求 |\n\n"
                "## 7. 非功能性需求\n\n- 首页余额刷新耗时 ≤ 1.5 秒，日志遵循脱敏规范。\n\n## 8. 验收标准\n\n- **AC-001** (F1): 返回首页刷新。\n\n"
                "## 宿主扩展治理项\n\n| 项 | 涉及 | 说明 |\n|---|---|---|\n| 规约 | 否 | 确无本单位适用规约 |\n",
                encoding="utf-8",
            )
            hr_s = _ts(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
            summ_s = json.loads((unit_dir / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summ_s.get("verifier_request"), hr_s.stdout[-1500:] + hr_s.stderr[-600:])
            vreq_s = json.loads((root / summ_s["verifier_request"]).read_text(encoding="utf-8"))
            (root / summ_s["verifier_report"]).write_text(_stand_in_reply((root / vreq_s["prompt_path"]).read_text(encoding="utf-8"), vreq_s["subject_id"]), encoding="utf-8")
            rc_s = _ts(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "spec")
            self.assertEqual(0, rc_s.returncode, rc_s.stdout + rc_s.stderr)
            cl_s = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "spec", "--feature", CU)
            self.assertEqual(0, cl_s.returncode, cl_s.stdout[-1500:] + cl_s.stderr[-600:])
            self.assertEqual("closed", json.loads((unit_dir / "spec" / "reports" / "summary.json").read_text(encoding="utf-8")).get("closure_status"))

            self.assertEqual(0, _ts(root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                                    "--feature", CU, "--phase", "plan").returncode)
            cu_bytes = (unit_dir / "change-unit.yaml").read_bytes()
            cu_doc = yaml.safe_load(cu_bytes)
            impl_ref = f"planned:{IMPACT_BASIS}#HomeRepository.refreshBalance"
            test_ref = "planned:02-Feature/WalletMain/src/test/HomeRepository.test.ets#refreshBalance"
            contracts = yaml.safe_load((unit_dir / "contracts.yaml").read_text(encoding="utf-8"))
            contracts["change_unit"] = {
                "change_unit_ref": {"artifact": "change-unit@1", "component_id": cu_doc["component_id"], "blueprint_id": cu_doc["blueprint_id"], "change_unit_id": cu_doc["change_unit_id"], "revision": cu_doc["revision"], "artifact_sha256": "sha256:" + hashlib.sha256(cu_bytes).hexdigest()},
                "predicate_mappings": [{"predicate_id": x["predicate_id"], "implementation_refs": [impl_ref], "test_refs": [test_ref]} for x in cu_doc.get("target_predicates") or []],
                "provide_mappings": [{"provide_id": x["provide_id"], "implementation_refs": [impl_ref], "test_refs": [test_ref]} for x in cu_doc.get("provides") or []],
                "design_ref_mappings": [{"design_ref": r, "implementation_refs": [impl_ref], "verification_refs": [test_ref]} for r in cu_doc.get("design_refs") or []],
            }
            (unit_dir / "contracts.yaml").write_text(yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")
            if (unit_dir / "use-cases.yaml").is_file():
                uc_doc = yaml.safe_load((unit_dir / "use-cases.yaml").read_text(encoding="utf-8"))
                uc_doc.update({
                    "coordinator": "HomeRepository",
                    "ui_bindings": [{"ui": "HomePage", "role": "owner"}],
                    "use_cases": [{
                        "id": "uc-balance-refresh", "name": "余额刷新", "description": "返回首页触发余额刷新",
                        "coordinator": "HomeRepository",
                        "ui_bindings": [{"ui": "HomePage", "role": "entry", "user_actions": []}],
                        "state_model": {"phases": ["idle", "loading", "ready"]},
                        "main_flow": [{"step": 1, "action": f"调用 {impl_ref}"}],
                        "exceptions": [{"condition": "查询失败", "recovery": "保留缓存"}],
                        "verified_predicates": [x["predicate_id"] for x in cu_doc.get("target_predicates") or []],
                    }],
                })
                (unit_dir / "use-cases.yaml").write_text(yaml.safe_dump(uc_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            from test_blueprint_case_closure import TheStoryToPlanTargetAggregatesPlanAndStory  # noqa: PLC0415
            TheStoryToPlanTargetAggregatesPlanAndStory.write_plan_md(unit_dir)
            plan_p = unit_dir / "plan" / "plan.md"
            plan_p.write_text(re.sub(r"(?m)^(\| 返回首页余额刷新 \| P0 \| WalletMain \| HomeRepository\.ets \| )[^|]+(\|)$", r"\1F1 \2",
                                     plan_p.read_text(encoding="utf-8")), encoding="utf-8")
            fp_file = unit_dir / "context" / "facts.md"
            fp_file.write_text(fp_file.read_text(encoding="utf-8") + "\n## phase_delta: plan\n\n- 承接 Spec 基线，补充 Plan 阶段方案核对。\n", encoding="utf-8")
            hr = _ts(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
            summ = json.loads((unit_dir / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summ.get("verifier_request"), hr.stdout[-1500:] + hr.stderr[-600:])
            vreq = json.loads((root / summ["verifier_request"]).read_text(encoding="utf-8"))
            (root / summ["verifier_report"]).write_text(_stand_in_reply((root / vreq["prompt_path"]).read_text(encoding="utf-8"), vreq["subject_id"]), encoding="utf-8")
            rc = _ts(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "plan")
            self.assertEqual(0, rc.returncode, rc.stdout + rc.stderr)
            cl = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "plan", "--feature", CU)
            self.assertEqual(0, cl.returncode, cl.stdout[-1500:] + cl.stderr[-600:])
            self.assertEqual("closed", json.loads((unit_dir / "plan" / "reports" / "summary.json").read_text(encoding="utf-8")).get("closure_status"))

            # Bump blueprint revision + add AC-002 + reconcile CU ref -> old <cu>/cu-requirement.md preserved verbatim
            bp_path = root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml"
            bp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
            bp["revision"] = int(bp.get("revision", 1)) + 1
            dev_node = bp["design_views"][0]["nodes"][0]
            dev_node.setdefault("acceptance", {}).setdefault("criteria", []).append({
                "id": "AC-002", "priority": "P0", "description": "升版新增验收", "testable": True,
                "verification_steps": ["触发余额刷新异常并检查卡片状态"], "expected_result": "保留上次缓存余额并提示重试",
                "ut_layer": "unit", "ut_focus": "异常分支",
            })
            bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, bp_path, unit_dir / "change-unit.yaml")

            # Stale closure fails before re-running affected phases, without empty scope
            sync_stale = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "plan", "--feature", CU)
            self.assertNotEqual(0, sync_stale.returncode)
            stale_out = (sync_stale.stdout or "") + (sync_stale.stderr or "")
            self.assertNotIn("empty scope", stale_out.lower(), stale_out)

            # Clear stale r1 projected files before re-running affected phases (spec -> plan), then re-project spec
            (unit_dir / "acceptance.yaml").unlink(missing_ok=True)
            (unit_dir / "contracts.yaml").unlink(missing_ok=True)
            (unit_dir / "use-cases.yaml").unlink(missing_ok=True)
            prep_s2 = _ts(root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                          "--feature", CU, "--phase", "spec")
            self.assertEqual(0, prep_s2.returncode, prep_s2.stdout + prep_s2.stderr)
            # S04：依赖/蓝图升版后，显式换传异源 --requirement-file 交回 feature 持有者；沿原绑定重入则将失鲜交回真实责任方（owner=design），均保全旧短请求原件
            c_d2_mm, disp2_mm, raw_d2_mm = _cli(
                root, "dispatch", "--feature", CU, "--phase", "spec",
                "--requirement-file", REQUIREMENT, "--ux", "",
            )
            self.assertEqual((1, True, "feature", True), (c_d2_mm, disp2_mm.get("blocked"), disp2_mm.get("owner"), disp2_mm.get("explicit_change_mismatch")), raw_d2_mm)
            c_d2, disp2, raw_d2 = _cli(
                root, "dispatch", "--feature", CU, "--phase", "spec", "--ux", "",
            )
            self.assertEqual((1, True, "design"), (c_d2, disp2.get("blocked"), disp2.get("owner")), raw_d2)
            self.assertEqual(old_req_bytes, old_req_abs.read_bytes(), "依赖变化交回责任方时旧 <cu>/cu-requirement.md 原字节必须保全")

            # 显式重制版本化短请求（knowledge-task --prepare-cu-request）：旧原件保全，新短请求落 context/<sha>/
            p_req2 = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", ""],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_req2.returncode, p_req2.stdout + p_req2.stderr)
            res2 = json.loads(p_req2.stdout)
            self.assertTrue(res2.get("versioned"), res2)
            self.assertEqual(old_req_bytes, old_req_abs.read_bytes(), "旧 <cu>/cu-requirement.md 原字节必须保全")
            self.assertRegex(res2["path"], r"/context/[0-9a-f]{64}/cu-requirement\.md$")
            new_txt = (root / res2["path"]).read_text(encoding="utf-8")
            self.assertLessEqual(res2["bytes"], 3000)
            self.assertIn(f"blueprint_revision: {bp['revision']}", new_txt)
            self.assertIn("AC-002", new_txt)

            # R2: Re-run affected spec + plan under same owner -> sync-closure appends real scope_revised record & restores clean disposition
            _write_facts_11(root, unit_dir, CU, "spec", established_by="spec", scope_fp=_scope_fingerprint(root, unit_dir))
            spec_p = unit_dir / "spec" / "spec.md"
            spec_p.write_text(
                spec_p.read_text(encoding="utf-8").replace(
                    "- **AC-001** (F1): 返回首页刷新。\n",
                    "- **AC-001** (F1): 返回首页刷新。\n- **AC-002** (F1): 刷新异常保留缓存并提示重试。\n",
                ),
                encoding="utf-8",
            )
            hr_s2 = _ts(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
            summ_s2 = json.loads((unit_dir / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summ_s2.get("verifier_request"), hr_s2.stdout[-1500:] + hr_s2.stderr[-600:])
            vreq_s2 = json.loads((root / summ_s2["verifier_request"]).read_text(encoding="utf-8"))
            (root / summ_s2["verifier_report"]).write_text(_stand_in_reply((root / vreq_s2["prompt_path"]).read_text(encoding="utf-8"), vreq_s2["subject_id"]), encoding="utf-8")
            rc_s2 = _ts(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "spec")
            self.assertEqual(0, rc_s2.returncode, rc_s2.stdout + rc_s2.stderr)
            cl_s2 = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "spec", "--feature", CU)
            self.assertEqual(0, cl_s2.returncode, cl_s2.stdout[-1500:] + cl_s2.stderr[-600:])
            # Re-bind spec facts & manifest to the revised scope_fp emitted by cl_s2 before downstream plan phase
            _write_facts_11(root, unit_dir, CU, "spec", established_by="spec", scope_fp=_scope_fingerprint(root, unit_dir))
            hr_s3 = _ts(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
            summ_s3 = json.loads((unit_dir / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summ_s3.get("verifier_request"), hr_s3.stdout[-1500:] + hr_s3.stderr[-600:])
            vreq_s3 = json.loads((root / summ_s3["verifier_request"]).read_text(encoding="utf-8"))
            (root / summ_s3["verifier_report"]).write_text(_stand_in_reply((root / vreq_s3["prompt_path"]).read_text(encoding="utf-8"), vreq_s3["subject_id"]), encoding="utf-8")
            rc_s3 = _ts(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "spec")
            self.assertEqual(0, rc_s3.returncode, rc_s3.stdout + rc_s3.stderr)
            cl_s3 = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "spec", "--feature", CU)
            self.assertEqual(0, cl_s3.returncode, cl_s3.stdout[-1500:] + cl_s3.stderr[-600:])

            # Re-project CU plan artifacts, then plan dispatch also preserves old_req_abs and links the versioned path
            (unit_dir / "contracts.yaml").unlink(missing_ok=True)
            (unit_dir / "use-cases.yaml").unlink(missing_ok=True)
            prep_p2 = _ts(root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                          "--feature", CU, "--phase", "plan")
            self.assertEqual(0, prep_p2.returncode, prep_p2.stdout + prep_p2.stderr)
            cu_bytes2 = (unit_dir / "change-unit.yaml").read_bytes()
            cu_doc2 = yaml.safe_load(cu_bytes2)
            contracts2 = yaml.safe_load((unit_dir / "contracts.yaml").read_text(encoding="utf-8"))
            contracts2["change_unit"] = {
                "change_unit_ref": {"artifact": "change-unit@1", "component_id": cu_doc2["component_id"], "blueprint_id": cu_doc2["blueprint_id"], "change_unit_id": cu_doc2["change_unit_id"], "revision": cu_doc2["revision"], "artifact_sha256": "sha256:" + hashlib.sha256(cu_bytes2).hexdigest()},
                "predicate_mappings": [{"predicate_id": x["predicate_id"], "implementation_refs": [impl_ref], "test_refs": [test_ref]} for x in cu_doc2.get("target_predicates") or []],
                "provide_mappings": [{"provide_id": x["provide_id"], "implementation_refs": [impl_ref], "test_refs": [test_ref]} for x in cu_doc2.get("provides") or []],
                "design_ref_mappings": [{"design_ref": r, "implementation_refs": [impl_ref], "verification_refs": [test_ref]} for r in cu_doc2.get("design_refs") or []],
            }
            (unit_dir / "contracts.yaml").write_text(yaml.safe_dump(contracts2, allow_unicode=True, sort_keys=False), encoding="utf-8")
            if (unit_dir / "use-cases.yaml").is_file():
                uc_doc2 = yaml.safe_load((unit_dir / "use-cases.yaml").read_text(encoding="utf-8"))
                uc_doc2.update({
                    "coordinator": "HomeRepository",
                    "ui_bindings": [{"ui": "HomePage", "role": "owner"}],
                    "use_cases": [{
                        "id": "uc-balance-refresh", "name": "余额刷新", "description": "返回首页触发余额刷新",
                        "coordinator": "HomeRepository",
                        "ui_bindings": [{"ui": "HomePage", "role": "entry", "user_actions": []}],
                        "state_model": {"phases": ["idle", "loading", "ready"]},
                        "main_flow": [{"step": 1, "action": f"调用 {impl_ref}"}],
                        "exceptions": [{"condition": "查询失败", "recovery": "保留缓存"}],
                        "verified_predicates": [x["predicate_id"] for x in cu_doc2.get("target_predicates") or []],
                    }],
                })
                (unit_dir / "use-cases.yaml").write_text(yaml.safe_dump(uc_doc2, allow_unicode=True, sort_keys=False), encoding="utf-8")
            # plan 阶段再走 dispatch 亦不重写已绑定旧短请求原件
            _cli(root, "dispatch", "--feature", CU, "--phase", "plan", "--requirement-file", REQUIREMENT, "--ux", "")
            self.assertEqual(old_req_bytes, old_req_abs.read_bytes())
            fp_file = unit_dir / "context" / "facts.md"
            fp_file.write_text(fp_file.read_text(encoding="utf-8") + "\n## phase_delta: plan\n\n- 承接 Spec 升版基线（AC-002），补充 Plan 方案核对。\n", encoding="utf-8")
            hr_p2 = _ts(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
            summ_p2 = json.loads((unit_dir / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summ_p2.get("verifier_request"), hr_p2.stdout[-1500:] + hr_p2.stderr[-600:])
            vreq_p2 = json.loads((root / summ_p2["verifier_request"]).read_text(encoding="utf-8"))
            (root / summ_p2["verifier_report"]).write_text(_stand_in_reply((root / vreq_p2["prompt_path"]).read_text(encoding="utf-8"), vreq_p2["subject_id"]), encoding="utf-8")
            rc_p2 = _ts(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "plan")
            self.assertEqual(0, rc_p2.returncode, rc_p2.stdout + rc_p2.stderr)
            cl_p2 = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "plan", "--feature", CU)
            self.assertEqual(0, cl_p2.returncode, cl_p2.stdout[-1500:] + cl_p2.stderr[-600:])
            self.assertEqual("closed", json.loads((unit_dir / "plan" / "reports" / "summary.json").read_text(encoding="utf-8")).get("closure_status"))

            scope_after = json.loads((unit_dir / "execution-scope.json").read_text(encoding="utf-8"))
            revs = scope_after.get("revisions") or []
            self.assertGreaterEqual(len(revs), 1, scope_after)
            self.assertEqual("scope_revised", revs[-1].get("type"))
            disp_p = _node(
                root,
                "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, cu] = process.argv.slice(1);"
                "const fa = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "process.stdout.write(JSON.stringify(fa.currentDisposition(root, cu, ['spec', 'plan'])));",
                str(root), CU,
            )
            self.assertEqual(0, disp_p.returncode, disp_p.stderr)
            disp_doc = json.loads(disp_p.stdout)
            self.assertEqual("ok", disp_doc.get("status"), disp_doc)
            self.assertTrue(disp_doc.get("completion_eligible"), disp_doc)


class S05R1Q2Q3AuthorAndAttributionTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境缺少 node")

    def test_r1_bare_b7_versioned_binding_r07_attribution_q2_ac_and_q3_author_guidance(self) -> None:
        """S07 联合复评 R1 + 整版评审 R07/Q2/Q3，全部从真实入口读回消费者实际拿到的东西：
        1) 裸原生 B7（签发前无 cu-requirement.md）：只读义务读法不写盘；公开 dispatch 在本状态可达的阶段不写盘复用既有绑定原件；
        2) 同一独立 CU 再次签发（本次请求参数变化）走升版路径并保留原路径，裸原生读法仍认原生绑定原件；
        3) 物化 spec 投影后 --read-obligations 指出绑定原件而非虚构路径，并完整送达原生 AC 的非空字段；
        4) 共享蓝图存在 AR/story.md 时，显式非 Story 需求与默认 dispatch 都不被劫持，显式 --story-feature 被拒；
        5) 缺 fidelity SSOT 时真实 spec 门禁点名负责者并给出可执行的 initializer；按它真实初始化后阶段闭环，
           实际作者提示里是当前原生需求路径与同一字节指纹；
        6) 同一外部绑定下两个 design_refs 不同的 CU：各自专属图 + 共享图按对象归属、不串图，同图双动作合并并忽略旧 unused/title、
           全量边界/非目标/9+来源进 detail 且 <=3000 B、--ux "" 不屏蔽、显式 --ux 去重叠加，只绑无写操作节点的 CU 零四态义务；
           Plan-only 与双稿两个冻结范围下，作者实际收到的 requested_results 按请求区分，双稿时 Spec 作者被告知本阶段不在 phase_chain 但须先交付获准产物。"""
        with tempfile.TemporaryDirectory(prefix="s05-r1q2q3-") as td:
            root = _private_project(Path(td))
            bp_dir = root / "doc" / "features" / BLUEPRINT
            unit_dir = bp_dir / "balance-refresh"
            bp_init_p = bp_dir / "blueprint" / "component-blueprint.yaml"
            bp_init_d = yaml.safe_load(bp_init_p.read_text(encoding="utf-8"))
            bp_init_d.setdefault("discovery", {}).setdefault("inputs", {})["knowledge_context"] = design_fixture.knowledge_context(root, ACCESS)
            bp_init_p.write_text(yaml.safe_dump(bp_init_d, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, bp_init_p, unit_dir / "change-unit.yaml")

            # Prepare & freeze bare B7 scope from REQUIREMENT WITHOUT creating <cu>/cu-requirement.md
            self.assertEqual(0, _ts(
                root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--prepare-scope", "--completion-target", "request",
                "--requested-phases", "spec,plan", "--requested-results", "spec.md", "--requested-results", "contracts.yaml",
                "--requirement-file", REQUIREMENT,
            ).returncode)
            self.assertEqual(0, subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                                               cwd=str(root), capture_output=True, timeout=180).returncode)
            self.assertFalse((unit_dir / "cu-requirement.md").exists())

            def read_obligations(phase: str) -> subprocess.CompletedProcess:
                return subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--action", phase, "--read-obligations", "--json"],
                                      cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180)

            # 1) 签发前态：裸原生只读义务读法不写盘，指向原生绑定原件；公开 dispatch 返回的卡点名本次返回的短请求路径
            ctx_dir = unit_dir / "context"
            before_files = sorted(p.name for p in ctx_dir.rglob("*")) if ctx_dir.exists() else []
            ro0 = read_obligations("spec")
            self.assertEqual(0, ro0.returncode, ro0.stdout + ro0.stderr)
            ro0_data = json.loads(ro0.stdout)
            self.assertTrue(ro0_data.get("read_only"))
            self.assertIn(f"- 必读原件：`{REQUIREMENT}`", ro0_data["text"])
            self.assertEqual(before_files, sorted(p.name for p in ctx_dir.rglob("*")) if ctx_dir.exists() else [])

            # 已冻结裸 B7 CU 上调用 dispatch：零写盘复用既有绑定原件（绝不新建 cu-requirement.md）
            for ph in ("spec", "plan"):
                c_d, d_d, raw_d = _cli(root, "dispatch", "--feature", CU, "--phase", ph, "--requirement-file", REQUIREMENT, "--ux", "")
                self.assertEqual((0, False, True), (c_d, d_d.get("prepared"), d_d.get("reused_binding")), raw_d)
                self.assertEqual(REQUIREMENT, d_d.get("requirement_path"), raw_d)
                self.assertIn("harness-runner.ts", d_d.get("next_public_command") or "", raw_d)
            self.assertFalse((unit_dir / "cu-requirement.md").exists(), "已冻结裸 B7 上 dispatch 不得新建 cu-requirement.md")
            self.assertEqual(before_files, sorted(p.name for p in ctx_dir.rglob("*")) if ctx_dir.exists() else [])

            # 显式短请求制备：短请求不造 Story 身份且 <=3000 B
            p_b7_req = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", ""],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_b7_req.returncode, p_b7_req.stdout + p_b7_req.stderr)
            first_req = json.loads(p_b7_req.stdout)
            req_rel = first_req["path"]
            self.assertLessEqual(first_req["bytes"], 3000, first_req)
            req_txt = (root / req_rel).read_text(encoding="utf-8")
            self.assertIn("story_binding: none", req_txt)
            self.assertNotIn("story_sha256:", req_txt)
            self.assertIn("ux_prototypes: none", req_txt)
            self.assertIn("blueprint_revision:", req_txt)
            self.assertIn("ux_probe:", req_txt)

            # 2) 显式 --ux 缺动作依据时必报 ux_gaps（不得编造「CU 显式原型」）；合法参数变化走升版路径并保留原路径，裸原生读法仍认原生绑定原件
            extra_png = f"doc/features/{BLUEPRINT}/ux-extra.png"
            (root / extra_png).write_bytes(PNG_1X1 + b"\n<!-- ux-extra -->")
            p_bad_ux = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", extra_png],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_bad_ux.returncode, p_bad_ux.stdout + p_bad_ux.stderr)
            bad_ux_req = json.loads(p_bad_ux.stdout)
            self.assertTrue(any(g.get("kind") in ("unmatched_cu_ux_image", "missing_ux_behavior") for g in bad_ux_req.get("ux_gaps") or []), bad_ux_req)
            self.assertNotIn("CU 显式原型", json.dumps(bad_ux_req.get("ux_images") or [], ensure_ascii=False))

            p_v = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", "", "--adapter", "codex"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_v.returncode, p_v.stdout + p_v.stderr)
            v_req = json.loads(p_v.stdout)
            self.assertTrue(v_req.get("versioned"), v_req)
            self.assertEqual(first_req["path"], v_req.get("preserved_path"), v_req)
            self.assertRegex(v_req["path"], rf"^doc/features/{BLUEPRINT}/balance-refresh/context/[0-9a-f]{{64}}/cu-requirement\.md$")
            ro1 = read_obligations("spec")
            self.assertEqual(0, ro1.returncode, ro1.stdout + ro1.stderr)
            ro1_text = json.loads(ro1.stdout)["text"]
            self.assertIn(f"- 必读原件：`{REQUIREMENT}`", ro1_text)
            self.assertNotIn(v_req["path"], ro1_text)

            # 3) 物化 spec 投影后：只读义务读法指出绑定原件而非虚构路径，并完整送达原生 AC 的非空字段（零写盘）
            self.assertEqual(0, _ts(
                root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--phase", "spec",
            ).returncode)
            native_ac = yaml.safe_load((unit_dir / "acceptance.yaml").read_text(encoding="utf-8"))["criteria"][0]
            p_ro_spec = read_obligations("spec")
            self.assertEqual(0, p_ro_spec.returncode, p_ro_spec.stdout + p_ro_spec.stderr)
            ro_spec_data = json.loads(p_ro_spec.stdout)
            self.assertTrue(ro_spec_data.get("read_only"))
            txt = ro_spec_data["text"]
            self.assertIn(REQUIREMENT, txt)
            self.assertNotIn("balance-refresh/cu-requirement.md", txt)
            self.assertIn("hooks/spec/author.md", txt)
            self.assertIn(native_ac["description"], txt)
            self.assertIn(native_ac["expected_result"], txt)

            # 4) R07：共享蓝图下存在未登记的 AR/story.md 时，显式非 Story 需求与默认 dispatch 都不被劫持，显式 --story-feature 被拒
            (bp_dir / "AR").mkdir(parents=True, exist_ok=True)
            (bp_dir / "AR" / "story.md").write_text("# Unrelated story in shared blueprint\n", encoding="utf-8")
            req_non_story = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", ""],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, req_non_story.returncode, req_non_story.stdout + req_non_story.stderr)
            req_non_story_txt = (root / json.loads(req_non_story.stdout)["path"]).read_text(encoding="utf-8")
            self.assertIn("story_binding: none", req_non_story_txt)
            self.assertIn(f"source_origin: {REQUIREMENT}", req_non_story_txt)

            cli_abs = root / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
            disp_default = subprocess.run(
                ["node", str(cli_abs), "dispatch", "--feature", CU, "--phase", "spec", "--project-root", str(root), "--ux", "", "--json"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, disp_default.returncode, disp_default.stdout + disp_default.stderr)
            disp_payload = json.loads(disp_default.stdout)
            self.assertTrue(disp_payload.get("reused_binding"), disp_payload)
            self.assertEqual(REQUIREMENT, disp_payload.get("requirement_path"), disp_payload)

            disp_explicit_story = subprocess.run(
                ["node", str(cli_abs), "dispatch", "--feature", CU, "--phase", "spec", "--story-feature", BLUEPRINT, "--project-root", str(root), "--ux", "", "--json"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(1, disp_explicit_story.returncode, disp_explicit_story.stdout + disp_explicit_story.stderr)

            # 5) 缺 fidelity SSOT 的真实 spec 门禁 → 按它给的可执行命令真实初始化 → 闭环；实际作者提示里是当前原生需求路径与同一字节指纹
            def write_spec(with_projection: bool) -> None:
                bp_now = yaml.safe_load(bp_init_p.read_text(encoding="utf-8"))
                catalog = yaml.safe_load((root / "doc" / "module-catalog.yaml").read_text(encoding="utf-8"))
                layer_of = {m.get("name"): m.get("layer", "02-Feature") for m in (catalog.get("modules") or [])}
                term_rows = "".join(
                    f"| {t['term']} | {t['canonical_module']} | {layer_of.get(t['canonical_module'], '02-Feature')} "
                    f"| {t['confidence']} | {'、'.join(t.get('easily_confused_with') or ['无'])} | [x] |\n"
                    for t in (bp_now.get("terminology") or [])
                )
                fid_path = unit_dir / "spec" / "reports" / "fidelity-intent.json"
                fid_ssot = json.loads(fid_path.read_text(encoding="utf-8")) if with_projection and fid_path.is_file() else {}
                fid_yaml = (f"fidelity_target: {fid_ssot['selected_fidelity']}\nasset_acquisition_mode: {fid_ssot['asset_acquisition_mode']}\n"
                            if fid_ssot.get("selected_fidelity") else "")
                (unit_dir / "spec").mkdir(parents=True, exist_ok=True)
                (unit_dir / "spec" / "spec.md").write_text(
                    "# 首页余额刷新 Spec\n\n"
                    "## 0. 术语映射表\n\n| 原始术语 | 权威模块 | 所属层 | 置信度 | 易混项 | 用户确认 |\n|---|---|---|---|---|---|\n"
                    f"{term_rows}\n"
                    "## 1. 功能概述\n\n返回首页时自动刷新账户卡片余额。\n\n"
                    "## Scope 声明\n\n```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\n"
                    "rationale: 仅在 WalletMain 内部承接返回首页余额刷新\n```\n\n```yaml\nui_change: none\n"
                    f"{fid_yaml}```\n\n"
                    "## 2. 目标用户与使用场景\n\n- S1：用户返回首页触发卡片余额刷新。\n\n"
                    "## 3. 功能清单\n\n| 编号 | 功能名称 | 优先级 | 描述 | 关联场景 |\n|---|---|---|---|---|\n"
                    "| F1 | 返回首页余额刷新 | P0 | 返回首页自动刷新余额 | S1 |\n\n"
                    "## 4. 页面/界面描述\n\n复用现有首页账户卡片展示区。\n\n"
                    "## 5. 业务流程图\n\n```mermaid\nflowchart LR\n  A[返回首页] --> B[触发刷新 F1]\n  B -->|成功| C[展示最新余额]\n```\n\n"
                    "## 6. 异常/边界场景处理\n\n- F1 刷新失败保留最近一次成功余额并提示重试。\n\n"
                    "## 7. 非功能性需求\n\n- 日志遵循脱敏规范。\n\n"
                    "## 8. 验收标准\n\n- **AC-001** (F1): 返回首页触发余额刷新，账户卡片展示最新余额。\n\n"
                    "## 宿主扩展治理项\n\n| 项 | 涉及 | 说明 |\n|---|---|---|\n| 规约 | 否 | 蓝图确无本单位适用规约 |\n",
                    encoding="utf-8",
                )

            _write_facts_11(root, unit_dir, CU, "spec", established_by="spec", scope_fp=_scope_fingerprint(root, unit_dir))
            write_spec(False)
            miss = _ts(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
            self.assertNotEqual(0, miss.returncode, miss.stdout[-1500:])
            summary_file = unit_dir / "spec" / "reports" / "summary.json"
            miss_sum = json.loads(summary_file.read_text(encoding="utf-8"))
            self.assertEqual("FAIL", miss_sum.get("verdict"), miss_sum)
            pregate = next((b for b in (miss_sum.get("blockers") or []) if b.get("id") == "fidelity_capability_pregate"), None)
            self.assertIsNotNone(pregate, miss_sum)
            self.assertEqual(("BLOCKER", "FAIL"), (pregate.get("severity"), pregate.get("status")), pregate)
            self.assertIn("fidelity-intent.json", pregate.get("details_excerpt") or pregate.get("details") or "", pregate)
            hint = pregate.get("suggestion") or ""
            self.assertIn(f"scripts/fidelity-intent-init.ts --feature {CU}", hint, pregate)
            self.assertIn("phase-driven 由 spec Skill Step 1 执行", hint, pregate)
            self.assertFalse((unit_dir / "spec" / "reports" / "fidelity-intent.json").exists())

            init = _ts(root, "scripts/fidelity-intent-init.ts", "--project-root", str(root), "--feature", CU, "--requirement-file", REQUIREMENT)
            self.assertEqual(0, init.returncode, init.stdout + init.stderr)
            fid_file = unit_dir / "spec" / "reports" / "fidelity-intent.json"
            ssot = json.loads(fid_file.read_text(encoding="utf-8"))
            self.assertEqual(("explicit_cli", f"phase:{CU}:spec", [REQUIREMENT]),
                             (ssot.get("requirement_provenance"), ssot.get("execution_identity"), ssot.get("requirement_source_files")), ssot)

            write_spec(True)
            ok = _ts(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
            ok_sum = json.loads(summary_file.read_text(encoding="utf-8"))
            self.assertEqual("PASS", ok_sum.get("verdict"), ok.stdout[-1500:] + ok.stderr[-800:])
            self.assertTrue(ok_sum.get("verifier_request"), ok.stdout[-1500:] + ok.stderr[-800:])
            author_prompt = (unit_dir / "spec" / "reports" / "ai-prompt.md").read_text(encoding="utf-8")
            self.assertIn(REQUIREMENT, author_prompt)
            self.assertIn(hashlib.sha256((root / REQUIREMENT).read_bytes()).hexdigest(), author_prompt,
                          "实际作者提示里不是当前原生需求原件的字节指纹")
            self.assertIn(hashlib.sha256(fid_file.read_bytes()).hexdigest(), author_prompt,
                          "实际作者提示里没有本次签发的 fidelity SSOT 指纹")
            author_task = subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--action", "spec", "--audience", "author"],
                                         cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, author_task.returncode, author_task.stderr)
            self.assertIn(f"`requirement_path` 为 `{REQUIREMENT}`", author_task.stdout)

            vreq = json.loads((root / ok_sum["verifier_request"]).read_text(encoding="utf-8"))
            (root / ok_sum["verifier_report"]).write_text(
                _stand_in_reply((root / vreq["prompt_path"]).read_text(encoding="utf-8"), vreq["subject_id"]), encoding="utf-8")
            rc = _ts(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "spec")
            self.assertEqual(0, rc.returncode, rc.stdout + rc.stderr)
            cl = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "spec", "--feature", CU)
            self.assertEqual(0, cl.returncode, cl.stdout[-1500:] + cl.stderr[-800:])
            self.assertEqual("closed", json.loads(summary_file.read_text(encoding="utf-8")).get("closure_status"))

            # 6) Q2/Q3 与全量捕获：同一外部绑定下两个 design_refs 不同的 CU，9+来源/长边界/长非目标入 detail 且 <=3000 B、
            #    同图双动作合并且忽略旧 unused/title、UX 按对象归属、显式覆盖去重叠加；作者实收按 requested_results 区分
            root3 = _private_project(Path(td) / "multi")
            bp3 = root3 / "doc" / "features" / BLUEPRINT
            inbox = bp3 / "inbox"
            (inbox / "RR").mkdir(parents=True, exist_ok=True)
            (inbox / "RR" / "prd.md").write_text("# 钱包双单元需求\n\n支持首页余额刷新与消费限额拦截。\n", encoding="utf-8")
            cls_map = {"RR/prd.md": "RR", "ux-cu1.png": "UX", "ux-cu2.png": "UX", "ux-shared.png": "UX", "ux-unused.png": "UX"}
            for i in range(1, 10):
                fname = f"RR/extra-{i:02d}.md"
                (inbox / fname).write_text(f"# 补充来源 {i}\n\n第 {i} 份需求补充。\n", encoding="utf-8")
                cls_map[fname] = "RR"
            for idx, img_name in enumerate(("ux-cu1.png", "ux-cu2.png", "ux-shared.png", "ux-unused.png"), 1):
                (inbox / img_name).write_bytes(PNG_1X1 + f"\n<!-- {img_name}:{idx} -->".encode("ascii"))
            (bp3 / "ux-extra.png").write_bytes(PNG_1X1 + b"\n<!-- ux-extra -->")
            (inbox / ".classify.json").write_text(json.dumps(cls_map), encoding="utf-8")
            self.assertEqual(0, _cli(root3, "next", "--feature", BLUEPRINT)[0])
            self.assertEqual(0, _cli(root3, "import", "--feature", BLUEPRINT)[0])
            mat_path3 = bp3 / "AR" / "story-src" / "materials.json"
            mat_doc = json.loads(mat_path3.read_text(encoding="utf-8"))
            by_src = {Path(it["source"].get("inbox_path") or it["source"]["path"]).name: it for it in mat_doc["items"]}
            unused_asset = by_src["ux-unused.png"]["assets"][0]["path"]
            self.assertEqual(1, _cli(root3, "import", "--feature", BLUEPRINT, "--caption-image", f"doc/features/{BLUEPRINT}/{unused_asset}", "--unused", "与本次双单元无关")[0])
            self.assertFalse(unused_asset in json.dumps(mat_doc.get("notes", {})))
            # Even if stale unused/title fields exist on disk, resolveCuUxImages ignores them completely
            by_src["ux-shared.png"]["unused"] = "旧失效标记"
            by_src["ux-shared.png"]["title"] = "旧标题不得当动作"
            mat_path3.write_text(json.dumps(mat_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            design_fixture.write_gaps(bp3 / "AR" / "story-src")
            _, q1, _ = _cli(root3, "next", "--feature", BLUEPRINT)
            ans = bp3 / "AR" / "story-src" / "ans.json"
            ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
            self.assertEqual(0, _cli(root3, "decide", "--feature", BLUEPRINT, "--input", str(ans))[0])

            bp_path = bp3 / "blueprint" / "component-blueprint.yaml"
            items = design_fixture.handed_items(root3, BLUEPRINT, ACCESS)
            existing_srcs = {it.get("source_ref") for it in items}
            extra_wanted = [
                {"item_id": f"extra-{idx:02d}", "kind": "requirement", "source": it["reading"]["path"],
                 "authority": {"owner": "需求负责人", "formality": "formal_requirement"}}
                for idx, it in enumerate(mat_doc["items"], 1)
                if "extra-" in (it.get("source", {}).get("inbox_path") or "")
                and f"doc/features/{BLUEPRINT}/{it['reading']['path']}" not in existing_srcs
            ]
            if extra_wanted:
                extra_filled = design_fixture.fill_scope_items(bp3, root3, extra_wanted)
                items.extend([{k: v for k, v in entry.items() if k != "authority"} for entry in extra_filled])
            bp_doc = yaml.safe_load(design_fixture.consume_items(bp_path.read_text(encoding="utf-8"), items))
            bp_doc["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(root3, ACCESS)
            dev_view = bp_doc["design_views"][0]
            node1 = dev_view["nodes"][0]
            node1_id = node1["node_id"]
            shared_ref = f"doc/features/{BLUEPRINT}/{by_src['ux-shared.png']['source']['path']}"
            node2 = copy.deepcopy(node1)
            node2["node_id"] = "wallet-limits"
            node2["name"] = "消费限额弹窗节点"
            node2["responsibility"] = "单日消费超限弹窗拦截"
            node2["provenance"] = {**node1["provenance"], "source_ref": f"doc/features/{BLUEPRINT}/{by_src['ux-cu2.png']['source']['path']}"}
            node2["acceptance"] = {
                "criteria": [{"id": "AC-201", "priority": "P0", "description": "限额超标弹窗拦截", "testable": True,
                              "verification_steps": ["触发单日消费超限场景并提交支付"], "expected_result": "阻断支付并弹出超限提醒",
                              "ut_layer": "unit", "ut_focus": "limit check"}],
                "boundaries": [{"id": "BD-201", "priority": "P1", "description": "免密小额查询不触发限额拦截", "scenario": "免密小额查询",
                                "handling": "直接放行查询请求", "expected_behavior": "限额拦截不误杀免密小额查询",
                                "ut_layer": "unit", "ut_focus": "免密小额查询放行"}],
            }
            dev_view["nodes"].append(node2)
            node3 = copy.deepcopy(node1)
            node3["node_id"] = "wallet-noop"
            node3["name"] = "无写操作基线节点"
            node3["responsibility"] = "仅用于验证未声明写操作的 CU 不触发全量兜底"
            node3["acceptance"] = {
                "criteria": [{"id": "AC-301", "priority": "P2", "description": "无写操作基线保持只读", "testable": True,
                              "verification_steps": ["触发只读基准校验"], "expected_result": "不匹配非所属写操作",
                              "ut_layer": "unit", "ut_focus": "cu noop isolation"}],
                "boundaries": [{"id": "BD-301", "priority": "P2", "description": "未关联写操作的节点保持零写入", "scenario": "未关联写操作节点",
                                "handling": "保持零写入操作", "expected_behavior": "不触发全量兜底",
                                "ut_layer": "unit", "ut_focus": "零写入基线"}],
            }
            dev_view["nodes"].append(node3)
            # Modify node1 + add wallet-confirm-op for CU1 ONLY -> same-image multi-action merge + long boundary & 10+ sources
            node1["provenance"] = {**node1["provenance"], "source_ref": shared_ref}
            node1["responsibility"] = "入口卡片点击触发余额查询并展示实时金额，超过七十字的长行为描述必须完整保留不可截断"
            node1.setdefault("acceptance", {"criteria": [], "boundaries": []}).setdefault("boundaries", []).append({
                "id": "BD-901", "priority": "P1", "scenario": "跨日切换边界",
                "description": "BOUNDARY_HEAD_" + ("长边界说明" * 16) + "_TAIL_PRESERVED_999",
                "handling": "按新自然日重新累计", "expected_behavior": "跨日后不沿用昨日已用额度",
                "ut_layer": "unit", "ut_focus": "cross-day reset",
            })
            confirm_node = copy.deepcopy(node1)
            confirm_node["node_id"] = "wallet-confirm-op"
            confirm_node["name"] = "二次确认弹窗"
            confirm_node["responsibility"] = "弹窗二次确认扣款并在结果未知时保留查询等待状态"
            confirm_node["acceptance"] = {"criteria": [], "boundaries": []}
            dev_view["nodes"].append(confirm_node)

            it_shared = by_src["ux-shared.png"]
            it_u1 = by_src["ux-cu1.png"]
            it_u2 = by_src["ux-cu2.png"]
            now_prov = copy.deepcopy(bp_doc["discovery"]["inputs"]["current_scope_items"][0]["provenance"])
            prov_u1 = {**now_prov, "source_ref": f"doc/features/{BLUEPRINT}/{it_u1['source']['path']}", "source_revision": f"{it_u1['id']}@v{it_u1.get('version', 1)}", "extraction_method": "ux-trace"}
            prov_u2 = {**now_prov, "source_ref": f"doc/features/{BLUEPRINT}/{it_u2['source']['path']}", "source_revision": f"{it_u2['id']}@v{it_u2.get('version', 1)}", "extraction_method": "ux-trace"}
            prov_shared = {**now_prov, "source_ref": f"doc/features/{BLUEPRINT}/{it_shared['source']['path']}", "source_revision": f"{it_shared['id']}@v{it_shared.get('version', 1)}", "extraction_method": "ux-trace"}
            bp_doc["discovery"]["inputs"]["current_scope_items"].extend([
                {"item_id": "item-ux1", "kind": "requirement", "source_ref": f"doc/features/{BLUEPRINT}/{it_u1['source']['path']}", "source_sha256": f"sha256:{it_u1['sha256']}", "provenance": prov_u1},
                {"item_id": "item-ux2", "kind": "requirement", "source_ref": f"doc/features/{BLUEPRINT}/{it_u2['source']['path']}", "source_sha256": f"sha256:{it_u2['sha256']}", "provenance": prov_u2},
                {"item_id": "item-ux-shared", "kind": "requirement", "source_ref": f"doc/features/{BLUEPRINT}/{it_shared['source']['path']}", "source_sha256": f"sha256:{it_shared['sha256']}", "provenance": prov_shared},
            ])
            bp_doc["discovery"]["requirement_traceability"].extend([
                {"item_id": "item-ux1", "blueprint_refs": [f"view:logical/node:{node1_id}"]},
                {"item_id": "item-ux2", "blueprint_refs": ["view:logical/node:wallet-limits"]},
                {"item_id": "item-ux-shared", "blueprint_refs": [f"view:logical/node:{node1_id}", "view:logical/node:wallet-limits"]},
            ])
            # 两个节点各带一段四态写操作：按对象归属，不做全蓝图兜底
            dec_tmpl = copy.deepcopy((bp_doc.get("decisions_and_gaps", {}).get("decisions") or [{}])[0])
            dec_prov = copy.deepcopy(dec_tmpl.get("provenance") or {**now_prov, "source_ref": f"doc/features/{BLUEPRINT}/{it_u1['source']['path']}"})
            bp_doc.setdefault("decisions_and_gaps", {}).setdefault("decisions", []).extend([
                {
                    "decision_id": "dec-bal-op", "status": "decided_with_authority",
                    "owner": dec_tmpl.get("owner") or "product-owner", "provenance": dec_prov,
                    "verification_refs": ["verify:cache_balance"], "topic": "余额刷新本端写入", "verdict": "decided",
                    "target_ref": f"view:logical/node:{node1_id}", "rationale": "仅余额节点持久化缓存",
                    "operation_outcomes": [{
                        "operation_id": "cache_balance", "source_refs": ["RR/prd.md"], "authority_ref": "decision:dec-bal-op",
                        "outcomes": [
                            {"kind": "success", "applicability": "applies", "visible_result": "显示新余额", "allowed_actions": ["refresh"], "forbidden_actions": [], "recovery_owner": "WalletMain", "authority_source": "RR/prd.md"},
                            {"kind": "rejected", "applicability": "not_applicable", "rationale": "本节点仅定义成功缓存写入"},
                            {"kind": "partial_side_effect", "applicability": "not_applicable", "rationale": "本节点无部分副作用分支"},
                            {"kind": "unknown_timeout", "applicability": "not_applicable", "rationale": "本节点无超时未知分支"},
                        ],
                    }],
                },
                {
                    "decision_id": "dec-lim-op", "status": "decided_with_authority",
                    "owner": dec_tmpl.get("owner") or "product-owner", "provenance": dec_prov,
                    "verification_refs": ["verify:record_limit_block"], "topic": "消费限额校验写入", "verdict": "decided",
                    "target_ref": "view:logical/node:wallet-limits", "rationale": "仅限额节点记录拦截事件",
                    "operation_outcomes": [{
                        "operation_id": "record_limit_block", "source_refs": ["RR/prd.md"], "authority_ref": "decision:dec-lim-op",
                        "outcomes": [
                            {"kind": "success", "applicability": "not_applicable", "rationale": "本操作聚焦超限拦截态"},
                            {"kind": "rejected", "applicability": "applies", "visible_result": "弹出超限提醒", "allowed_actions": ["dismiss"], "forbidden_actions": ["bypass_limit"], "recovery_owner": "WalletMain", "authority_source": "RR/prd.md"},
                            {"kind": "partial_side_effect", "applicability": "not_applicable", "rationale": "无部分副作用"},
                            {"kind": "unknown_timeout", "applicability": "not_applicable", "rationale": "本地校验无超时"},
                        ],
                    }],
                },
            ])
            bp_doc.setdefault("review_summary", {})["non_goals"] = ["NONGOAL_HEAD_" + ("长非目标约束" * 16) + "_NONGOAL_TAIL_888"]
            bp_path.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

            cu1_path = bp3 / "balance-refresh" / "change-unit.yaml"
            cu1_obj = yaml.safe_load(cu1_path.read_text(encoding="utf-8"))
            cu1_obj["purpose"] = "首页卡片余额刷新"
            cu1_path.write_text(yaml.safe_dump(cu1_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")

            cu2_dir = bp3 / "limit-guard"
            cu2_dir.mkdir(parents=True, exist_ok=True)
            cu2_obj = copy.deepcopy(cu1_obj)
            cu2_obj["change_unit_id"] = "limit-guard"
            cu2_obj["purpose"] = "单日消费超限弹窗拦截"
            dev_ref2 = copy.deepcopy(cu1_obj["touches"][0]["design_ref"])
            limit_ref = {**copy.deepcopy(dev_ref2), "target": {"kind": "node", "view_id": "logical", "id": "wallet-limits"}}
            cu2_obj["design_refs"] = [dev_ref2, limit_ref]
            cu2_obj["touches"] = copy.deepcopy(cu1_obj["touches"])
            cu2_path = cu2_dir / "change-unit.yaml"
            cu2_path.write_text(yaml.safe_dump(cu2_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")

            cu3_dir = bp3 / "empty-refs-unit"
            cu3_dir.mkdir(parents=True, exist_ok=True)
            cu3_obj = copy.deepcopy(cu1_obj)
            cu3_obj["change_unit_id"] = "empty-refs-unit"
            cu3_obj["purpose"] = "无写操作绑定节点回归验证"
            dev_ref3 = copy.deepcopy(cu1_obj["touches"][0]["design_ref"])
            noop_ref = {**copy.deepcopy(dev_ref3), "target": {"kind": "node", "view_id": "logical", "id": "wallet-noop"}}
            cu3_obj["design_refs"] = [dev_ref3, noop_ref]
            cu3_obj["touches"] = copy.deepcopy(cu1_obj["touches"])
            cu3_path = cu3_dir / "change-unit.yaml"
            cu3_path.write_text(yaml.safe_dump(cu3_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")
            confirm_ref = {**copy.deepcopy(cu1_obj["touches"][0]["design_ref"]), "target": {"kind": "node", "id": "wallet-confirm-op", "view_id": "logical"}}
            cu1_obj["design_refs"].append(confirm_ref)
            cu1_path.write_text(yaml.safe_dump(cu1_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root3, bp_path, cu1_path, cu2_path, cu3_path)

            # 两个 CU 都省略 --ux，沿同一外部绑定从公开制备走到原生请求解析：各得专属 + 共享图，不串图；同图双动作合并；溢出入 detail 且短请求 <=3000 B
            cu2 = cu_id(BLUEPRINT, "limit-guard")
            p_cu1 = subprocess.run(
                ["node", str(root3 / KT), "--project-root", str(root3), "--feature", CU, "--prepare-cu-request", "--requirement-file", REQUIREMENT],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            p_cu2 = subprocess.run(
                ["node", str(root3 / KT), "--project-root", str(root3), "--feature", cu2, "--prepare-cu-request", "--requirement-file", REQUIREMENT],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual((0, 0), (p_cu1.returncode, p_cu2.returncode), p_cu1.stderr + p_cu2.stderr)
            d1, d2 = json.loads(p_cu1.stdout), json.loads(p_cu2.stdout)
            t1, t2 = (root3 / d1["path"]).read_text(encoding="utf-8"), (root3 / d2["path"]).read_text(encoding="utf-8")
            t1_full = ((root3 / d1["detail_path"]).read_text(encoding="utf-8") if d1.get("detail_path") else "") + "\n" + t1
            for t in (t1, t2):
                self.assertIn("story_binding: none", t)
                self.assertIn(f"source_origin: {REQUIREMENT}", t)
            self.assertLessEqual(max(d1["bytes"], d2["bytes"]), 3000)
            u1_paths = [u["path"] for u in d1["ux_images"]]
            u2_paths = [u["path"] for u in d2["ux_images"]]
            self.assertTrue(any("ux-cu1" in p for p in u1_paths) and any("ux-shared" in p for p in u1_paths), u1_paths)
            self.assertFalse(any("ux-cu2" in p or "ux-unused" in p for p in u1_paths), u1_paths)
            self.assertTrue(any("ux-cu2" in p for p in u2_paths) and any("ux-shared" in p for p in u2_paths), u2_paths)
            self.assertFalse(any("ux-cu1" in p or "ux-unused" in p for p in u2_paths), u2_paths)
            merged_beh = next(u["behavior"] for u in d1["ux_images"] if by_src["ux-shared.png"]["source"]["path"] in u["path"])
            self.assertIn("超过七十字的长行为描述必须完整保留不可截断", merged_beh)
            self.assertIn("弹窗二次确认扣款并在结果未知时保留查询等待状态", merged_beh)
            self.assertNotIn("旧标题不得当动作", merged_beh)
            self.assertIn("首页卡片余额刷新", t1_full)
            self.assertIn("cache_balance", t1_full)
            self.assertIn("TAIL_PRESERVED_999", t1_full)
            self.assertIn("NONGOAL_TAIL_888", t1_full)
            self.assertIn("extra-09-v1.md", t1_full)
            self.assertNotIn("record_limit_block", t1_full)
            self.assertNotIn("AC-201", t1_full)
            self.assertIn("单日消费超限弹窗拦截", t2)
            self.assertIn("AC-201", t2)
            self.assertIn("BD-201", t2)
            self.assertIn("record_limit_block", t2)
            self.assertNotIn("cache_balance", t2)

            # 只绑无写操作节点的 CU：零四态义务（不做全蓝图兜底）
            empty_cu_id = cu_id(BLUEPRINT, "empty-refs-unit")
            empty_p = subprocess.run(
                ["node", str(root3 / KT), "--project-root", str(root3), "--feature", empty_cu_id, "--prepare-cu-request", "--requirement-file", REQUIREMENT],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, empty_p.returncode, empty_p.stdout + empty_p.stderr)
            empty_md = (root3 / json.loads(empty_p.stdout)["path"]).read_text(encoding="utf-8")
            self.assertNotIn("cache_balance", empty_md)
            self.assertNotIn("record_limit_block", empty_md)

            # 空 --ux "" 不屏蔽已定归属；重复显式已采用图去重；未采用/缺动作的显式 --ux 报 ux_gaps 且不伪造「CU 显式原型」
            r2_empty = subprocess.run(
                ["node", str(root3 / KT), "--project-root", str(root3), "--feature", cu2, "--prepare-cu-request", "--requirement-file", REQUIREMENT, "--ux", ""],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, r2_empty.returncode, r2_empty.stderr)
            self.assertEqual(sorted(u2_paths), sorted(u["path"] for u in json.loads(r2_empty.stdout)["ux_images"]))
            r2_dedup = subprocess.run(
                ["node", str(root3 / KT), "--project-root", str(root3), "--feature", cu2, "--prepare-cu-request", "--requirement-file", REQUIREMENT,
                 "--ux", ",".join([*u2_paths, u2_paths[0]])],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, r2_dedup.returncode, r2_dedup.stdout + r2_dedup.stderr)
            d2_dedup = json.loads(r2_dedup.stdout)
            self.assertEqual(2, len(d2_dedup["ux_images"]), d2_dedup["ux_images"])
            self.assertEqual(2, len({u["path"] for u in d2_dedup["ux_images"]}), d2_dedup["ux_images"])
            self.assertEqual([], d2_dedup.get("ux_gaps"), d2_dedup)
            # Omitting one required UX image in explicit --ux MUST report missing_cu_ux_image!
            r2_omit = subprocess.run(
                ["node", str(root3 / KT), "--project-root", str(root3), "--feature", cu2, "--prepare-cu-request", "--requirement-file", REQUIREMENT, "--ux", u2_paths[0]],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, r2_omit.returncode, r2_omit.stdout + r2_omit.stderr)
            d2_omit = json.loads(r2_omit.stdout)
            self.assertTrue(any(g.get("kind") == "missing_cu_ux_image" for g in d2_omit.get("ux_gaps") or []), d2_omit)
            extra_rel = f"doc/features/{BLUEPRINT}/ux-extra.png"
            r2_ext = subprocess.run(
                ["node", str(root3 / KT), "--project-root", str(root3), "--feature", cu2, "--prepare-cu-request", "--requirement-file", REQUIREMENT, "--ux", extra_rel],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, r2_ext.returncode, r2_ext.stdout + r2_ext.stderr)
            d2_ext = json.loads(r2_ext.stdout)
            self.assertTrue(any(g.get("kind") in ("unmatched_cu_ux_image", "unadopted_ux_image", "missing_ux_behavior") for g in d2_ext.get("ux_gaps") or []), d2_ext)
            self.assertNotIn("CU 显式原型", json.dumps(d2_ext.get("ux_images") or [], ensure_ascii=False))
            self.assertLessEqual(d2_ext["bytes"], 3000)

            # Q3：同一外部绑定下 Plan-only 与双稿两个冻结范围，作者实际收到的 phase_chain / requested_results 按请求区分
            _sync_bp_and_cu(root3, bp_path, cu1_path)
            for fid, phases, results in ((CU, "plan", ("plan.md",)), (cu2, "spec,plan", ("spec.md", "plan.md"))):
                prep = _ts(
                    root3, "scripts/goal-mode-entry.ts", "--project-root", str(root3), "--framework-root", str(root3 / "framework"),
                    "--feature", fid, "--prepare-scope", "--completion-target", "request", "--requested-phases", phases,
                    *[x for r in results for x in ("--requested-results", r)], "--requirement-file", REQUIREMENT,
                )
                self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
                fr = subprocess.run(["node", str(root3 / KT), "--project-root", str(root3), "--feature", fid, "--freeze-scope"],
                                    cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180)
                self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)
            plan_only = subprocess.run(["node", str(root3 / KT), "--project-root", str(root3), "--feature", CU, "--action", "plan", "--audience", "author"],
                                       cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, plan_only.returncode, plan_only.stderr)
            plan_front = plan_only.stdout.split("## 2.", 1)[0]
            self.assertIn("`phase_chain`：`plan`；冻结请求 `requested_results`：`plan.md`", plan_front)
            self.assertIn("- 请求产物：`plan/plan.md`、`contracts.yaml`", plan_front)
            self.assertNotIn("spec/spec.md", plan_front)

            # R4 + R7：空绑定 compareExplicitRequest 必判 unverifiable；嵌套 CU 路径下 path: AppScope/... 不伪造第二张图；
            # readFeature 传 explicitRunId={kind:'runless'} 不受宿主 MAISON_GOAL_RUN_ID 污染
            r4_r7_probe = subprocess.run([
                "node", "--input-type=module", "-e",
                "import * as fs from 'node:fs'; import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, cu, reqRel] = process.argv.slice(1);"
                "const fa = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "const emptyCmp = fa.compareExplicitRequest(root, '冻结特征 test', { sourceFiles: [], fixedReqPath: null, reqText: null }, { expectedRequirementPath: reqRel });"
                "const nestedImg = path.join(root, 'AppScope/resources/base/media/r4_nested_ux.png');"
                "fs.mkdirSync(path.dirname(nestedImg), { recursive: true }); fs.writeFileSync(nestedImg, 'png');"
                "const nestedReq = path.join(root, 'doc/features', 'demo-nested-unit', 'cu-requirement-r4.md');"
                "fs.mkdirSync(path.dirname(nestedReq), { recursive: true });"
                "fs.writeFileSync(nestedReq, '# req\\n- path: AppScope/resources/base/media/r4_nested_ux.png\\n', 'utf8');"
                "const uxCmp = fa.compareExplicitRequest(root, '嵌套CU', { sourceFiles: [], fixedReqPath: path.relative(root, nestedReq).replace(/\\\\/g, '/'), reqText: null }, { uxPaths: ['AppScope/resources/base/media/r4_nested_ux.png'] });"
                "process.env.MAISON_GOAL_RUN_ID = 'bogus-env-run-id-should-not-leak';"
                "const rfRunless = fa.readFeature(root, cu, 'plan', { explicitRunId: { kind: 'runless' }, noCache: true });"
                "process.stdout.write(JSON.stringify({ emptyCmp, uxCmp, rfRunless: { status: rfRunless.status, scope_owner: rfRunless.scope_owner, run_id: rfRunless.run_id } }));",
                str(root3), CU, REQUIREMENT,
            ], capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(0, r4_r7_probe.returncode, r4_r7_probe.stderr)
            r4_r7 = json.loads(r4_r7_probe.stdout)
            self.assertEqual((True, True), (r4_r7["emptyCmp"]["mismatch"], r4_r7["emptyCmp"]["unverifiable"]), r4_r7["emptyCmp"])
            self.assertEqual((False, False), (r4_r7["uxCmp"]["mismatch"], r4_r7["uxCmp"]["unverifiable"]), r4_r7["uxCmp"])
            self.assertEqual(("ok", "feature", None), (r4_r7["rfRunless"]["status"], r4_r7["rfRunless"]["scope_owner"], r4_r7["rfRunless"]["run_id"]), r4_r7["rfRunless"])
            dual_spec = subprocess.run(["node", str(root3 / KT), "--project-root", str(root3), "--feature", cu2, "--action", "spec", "--audience", "author"],
                                       cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, dual_spec.returncode, dual_spec.stderr)
            dual_front = dual_spec.stdout.split("## 2.", 1)[0]
            self.assertIn("`phase_chain`：`plan`；冻结请求 `requested_results`：`spec.md`、`plan.md`", dual_front)
            self.assertIn("- 请求产物：`spec/spec.md`、`acceptance.yaml`", dual_front)
            self.assertIn("依当前执行请求内原生 facts 角色与写界办理", dual_front)
            self.assertNotIn("先独立闭环时以本冻结身份建", dual_front)
            self.assertIn("- 请求产物：`spec/spec.md`、`acceptance.yaml`", dual_front)


if __name__ == "__main__":
    unittest.main()
