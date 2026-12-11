# -*- coding: utf-8 -*-
"""S05：短 CU 请求（<=3000 B）、阶段义务卡（<=4096 B/前50行/<=160字）、pre_verifier 3072 B 溢出、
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

import check_failure_modes  # noqa: E402
import design_fixture  # noqa: E402
from ext_workspace import DEV_EXT  # noqa: E402
from test_knowledge_task import BLUEPRINT, CU, IMPACT_BASIS, REQUIREMENT, cu_id, make_project  # noqa: E402

KT = "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
PV = "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs"
GATE = "doc/extensions/devops/base/hooks/shared/gate.mjs"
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
    (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")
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


def _ts(root: Path, script_rel: str, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    harness = root / "framework" / "harness"
    use_plain = "harness-runner" in script_rel
    env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"} if use_plain else None
    cmd = (
        ["node", "node_modules/ts-node/dist/bin.js", "--transpile-only", str(harness / script_rel), *args]
        if use_plain else
        ["node", "-r", "ts-node/register/transpile-only", str(harness / script_rel), *args]
    )
    return subprocess.run(
        cmd, cwd=str(cwd or harness), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240, env=env,
    )


def _cli(root: Path, *args: str) -> tuple[int, dict, str]:
    p = subprocess.run(
        ["node", str(root / STORY_CLI), *args, "--project-root", str(root), "--json"],
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    raw = (p.stdout or "") + (p.stderr or "")
    for line in reversed(raw.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                return p.returncode, json.loads(s), raw
            except json.JSONDecodeError:
                pass
    return p.returncode, {}, raw


def _run_pv(root: Path, feature: str, phase: str) -> tuple[list[str], str, str | None]:
    p = _node(
        root,
        "import { pathToFileURL } from 'node:url';"
        "const [mod, feat, phase, root] = process.argv.slice(1);"
        "const fn = (await import(pathToFileURL(mod).href)).default;"
        "process.stdout.write(JSON.stringify(await fn({ projectRoot: root, feature: feat, phase })));",
        str(root / PV), feature, phase, str(root),
    )
    assert p.returncode == 0, p.stdout + p.stderr
    frags = json.loads(p.stdout).get("promptFragments") or []
    joined = "\n".join(frags)
    m = re.search(r"完整对照表路径：`([^`]+)`", joined)
    full = (root / m.group(1)).read_text(encoding="utf-8") if m else joined
    return frags, joined, m.group(1) if m else None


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
    ext_block = ""
    for marker in ("## 本阶段扩展语义判据", "## 本阶段全部判据"):
        if marker in prompt:
            ext_block = prompt.split(marker, 1)[1]
            break
    ext = re.findall(r"^- `([a-z_]+)`（(BLOCKER|MAJOR|MINOR)）", ext_block, re.M)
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


class S05CuShortRequestAndPhasesTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境缺少 node")

    def test_b7_no_story_native_cu_direct_entry_and_obligation_cards(self) -> None:
        """无 Story 原生 CU 直入（B7）：cu-requirement.md <=3000 B 且无假 story_sha256；
        --prepare-scope / --freeze-scope / --write-obligations / fidelity-intent-init / harness / check-receipt / --sync-closure 全通。"""
        with tempfile.TemporaryDirectory(prefix="s05-b7-") as td:
            root = _private_project(Path(td))
            bp_dir = root / "doc" / "features" / BLUEPRINT
            self.assertFalse((bp_dir / "AR" / "story.md").exists())
            self.assertFalse((bp_dir / "AR" / "story-src" / "state.json").exists())

            # R1/Q1: Public `story-cli dispatch --feature <CU> --phase spec` (WITHOUT --prepare-cu) prepares BOTH short req & obligation card
            c_disp, disp_res, raw_disp = _cli(
                root, "dispatch", "--feature", CU, "--phase", "spec",
                "--requirement-file", REQUIREMENT, "--ux", "",
            )
            self.assertEqual((0, True, "cu"), (c_disp, disp_res.get("prepared"), disp_res.get("kind")), raw_disp)
            req_res = disp_res.get("cu_requirement") or {}
            req_rel = req_res["path"]
            req_abs = root / req_rel
            req_bytes = req_abs.read_bytes()
            req_txt = req_bytes.decode("utf-8")
            self.assertLessEqual(len(req_bytes), 3000)
            self.assertIn("story_binding: none", req_txt)
            self.assertNotIn("story_sha256:", req_txt)
            self.assertIn("ux_prototypes: none", req_txt)
            self.assertIn("blueprint_revision:", req_txt)
            self.assertIn("ux_probe:", req_txt)
            self.assertTrue(disp_res.get("files"), disp_res)
            self.assertIn(req_rel, (root / disp_res["files"][0]["path"]).read_text(encoding="utf-8"))

            prep = _ts(
                root, "scripts/goal-mode-entry.ts",
                "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--prepare-scope", "--completion-target", "request",
                "--requested-phases", "spec,plan",
                "--requested-results", "spec.md", "--requested-results", "plan.md",
                "--requirement-file", req_rel,
            )
            self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)

            fr = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)
            self.assertIn(json.loads(fr.stdout)["status"], ("frozen", "reused"))

            unit_dir = bp_dir / "balance-refresh"
            # Q1: bare native B7 --read-obligations is strictly read-only (writes 0 files)
            ctx_dir = unit_dir / "context"
            before_files = sorted(p.name for p in ctx_dir.rglob("*")) if ctx_dir.exists() else []
            ro = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--action", "spec", "--read-obligations", "--json"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, ro.returncode, ro.stdout + ro.stderr)
            ro_data = json.loads(ro.stdout)
            self.assertTrue(ro_data.get("read_only"))
            after_files = sorted(p.name for p in ctx_dir.rglob("*")) if ctx_dir.exists() else []
            self.assertEqual(before_files, after_files)
            for ph in ("spec", "plan"):
                ob = subprocess.run(
                    ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--action", ph, "--write-obligations"],
                    cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertEqual(0, ob.returncode, ob.stdout + ob.stderr)
                ob_res = json.loads(ob.stdout)
                for f_info in ob_res["files"]:
                    fp = root / f_info["path"]
                    txt = fp.read_text(encoding="utf-8")
                    self.assertLessEqual(len(txt.encode("utf-8")), 4096)
                    self.assertNotIn("outside_authority", txt)
                    for line in txt.splitlines():
                        self.assertLessEqual(len(line), 160, line)
                p1_lines = (root / ob_res["files"][0]["path"]).read_text(encoding="utf-8").splitlines()
                self.assertTrue(any("## 核心义务" in l for l in p1_lines[:50]), p1_lines[:50])

            fid_init = _ts(
                root, "scripts/fidelity-intent-init.ts",
                "--project-root", str(root), "--feature", CU, "--requirement-file", str(root / req_rel),
            )
            self.assertEqual(0, fid_init.returncode, fid_init.stdout + fid_init.stderr)
            self.assertTrue((unit_dir / "spec" / "reports" / "fidelity-intent.json").is_file())

            # Prepare blueprint design typed acceptance.yaml & write spec.md + facts.md, run harness-runner + check-receipt + --sync-closure
            pbd = _ts(
                root, "scripts/prepare-blueprint-design.ts",
                "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--phase", "spec",
            )
            self.assertEqual(0, pbd.returncode, pbd.stdout + pbd.stderr)
            scope_fp = _scope_fingerprint(root, unit_dir)
            _write_facts_11(root, unit_dir, CU, "spec", established_by="spec", scope_fp=scope_fp)
            bp_doc = yaml.safe_load((bp_dir / "blueprint" / "component-blueprint.yaml").read_text(encoding="utf-8"))
            catalog = yaml.safe_load((root / "doc" / "module-catalog.yaml").read_text(encoding="utf-8"))
            layer_of = {m.get("name"): m.get("layer", "02-Feature") for m in (catalog.get("modules") or [])}
            term_rows = "".join(
                f"| {t['term']} | {t['canonical_module']} | {layer_of.get(t['canonical_module'], '02-Feature')} "
                f"| {t['confidence']} | {'、'.join(t.get('easily_confused_with') or ['无'])} | [x] |\n"
                for t in (bp_doc.get("terminology") or [])
            )
            fid_ssot = json.loads((unit_dir / "spec" / "reports" / "fidelity-intent.json").read_text(encoding="utf-8"))
            (unit_dir / "spec").mkdir(parents=True, exist_ok=True)
            (unit_dir / "spec" / "spec.md").write_text(
                "# 首页余额刷新 Spec\n\n"
                "## 0. 术语映射表\n\n| 原始术语 | 权威模块 | 所属层 | 置信度 | 易混项 | 用户确认 |\n|---|---|---|---|---|---|\n"
                f"{term_rows}\n"
                "## 1. 功能概述\n\n返回首页时自动刷新账户卡片余额。\n\n"
                "## Scope 声明\n\n```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\n"
                f"rationale: 仅在 WalletMain 内部承接返回首页余额刷新\n```\n\n```yaml\nui_change: none\n"
                f"fidelity_target: {fid_ssot['selected_fidelity']}\nasset_acquisition_mode: {fid_ssot['asset_acquisition_mode']}\n```\n\n"
                "## 2. 目标用户与使用场景\n\n- S1：用户返回首页触发卡片余额刷新。\n\n"
                "## 3. 功能清单\n\n| 编号 | 功能名称 | 优先级 | 描述 | 关联场景 |\n|---|---|---|---|---|\n"
                "| F1 | 返回首页余额刷新 | P0 | 返回首页自动刷新余额 | S1 |\n\n"
                "## 4. 页面/界面描述\n\n复用现有首页账户卡片展示区。\n\n"
                "## 5. 业务流程图\n\n```mermaid\nflowchart LR\n  A[返回首页] --> B{触发刷新 F1}\n  B -->|成功| C[展示最新余额]\n```\n\n"
                "## 6. 异常/边界场景处理\n\n- F1 刷新失败保留最近一次成功余额并提示重试。\n\n"
                "## 7. 非功能性需求\n\n- 日志遵循脱敏规范。\n\n"
                "## 8. 验收标准\n\n- **AC-001** (F1): 返回首页触发余额刷新，账户卡片展示最新余额。\n\n"
                "## 宿主扩展治理项\n\n| 项 | 涉及 | 说明 |\n|---|---|---|\n| 规约 | 否 | 蓝图确无本单位适用规约 |\n",
                encoding="utf-8",
            )
            hr = _ts(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
            summary = json.loads((unit_dir / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summary.get("verifier_request"), hr.stdout[-1500:] + hr.stderr[-800:])
            if summary.get("verifier_request"):
                vreq = json.loads((root / summary["verifier_request"]).read_text(encoding="utf-8"))
                vprompt = (root / vreq["prompt_path"]).read_text(encoding="utf-8")
                (root / summary["verifier_report"]).write_text(_stand_in_reply(vprompt, vreq["subject_id"]), encoding="utf-8")
                rc = _ts(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", CU, "--phase", "spec")
                self.assertEqual(0, rc.returncode, rc.stdout + rc.stderr)
            cl = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "spec", "--feature", CU)
            self.assertEqual(0, cl.returncode, cl.stdout[-1500:] + cl.stderr[-800:])
            closed_sum = json.loads((unit_dir / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual("closed", closed_sum.get("closure_status"), closed_sum)


class S05StoryToCuCombinedChainTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境缺少 node")

    def test_repaired_story_to_cu_combined_chain_ux_probe_typed_and_partial(self) -> None:
        """返修后 Story->CU 组合链：蓝图准入 -> Story 复核登记(含 UX PNG) -> CU 短请求与原生图探测 ->
        observe_target.mjs 正反绑定核验 -> typed-only 与已有 acceptance 缺 spec.md 部分链校验。"""
        with tempfile.TemporaryDirectory(prefix="s05-story-cu-") as td:
            root = _private_project(Path(td))
            bp_dir = root / "doc" / "features" / BLUEPRINT
            inbox = bp_dir / "inbox"
            (inbox / "RR").mkdir(parents=True, exist_ok=True)
            (inbox / "RR" / "prd.md").write_text("# 余额刷新需求\n\n支持返回首页展示最新余额及超限提示。\n", encoding="utf-8")
            (inbox / "ux.png").write_bytes(PNG_1X1)
            (inbox / ".classify.json").write_text('{"RR/prd.md":"RR","ux.png":"UX"}', encoding="utf-8")

            self.assertEqual(0, _cli(root, "next", "--feature", BLUEPRINT)[0])
            self.assertEqual(0, _cli(root, "import", "--feature", BLUEPRINT)[0])
            _, q1, _ = _cli(root, "next", "--feature", BLUEPRINT)
            ans = bp_dir / "AR" / "story-src" / "ans.json"
            ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认全部材料"}), encoding="utf-8")
            self.assertEqual(0, _cli(root, "decide", "--feature", BLUEPRINT, "--input", str(ans))[0])

            # 质询并准入蓝图（注入当前 knowledge_context 与已采用材料来源后送审并准入）
            cand_src = bp_dir / "blueprint" / "component-blueprint.yaml"
            items = design_fixture.handed_items(root, BLUEPRINT, ACCESS)
            self.assertTrue(items)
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
                "provenance": {**bp_init["discovery"]["inputs"]["current_scope_items"][0]["provenance"], "source_ref": f"doc/features/{BLUEPRINT}/{ux_it['source']['path']}"},
            })
            bp_init["discovery"]["requirement_traceability"].append({"item_id": "item-ux-s05", "blueprint_refs": [first_node]})
            other_node = copy.deepcopy(bp_init["design_views"][0]["nodes"][0])
            other_node["node_id"] = "other-node"
            other_node["name"] = "后台清理节点"
            other_node["responsibility"] = "后台静默清理过期缓存"
            other_node["provenance"] = {**bp_init["discovery"]["inputs"]["current_scope_items"][0]["provenance"]}
            bp_init["design_views"][0]["nodes"].append(other_node)
            cand_edit = bp_dir / "blueprint" / "cand-s05.yaml"
            cand_edit.write_text(yaml.safe_dump(bp_init, allow_unicode=True, sort_keys=False), encoding="utf-8")
            cu2_dir = bp_dir / "other-unit"
            cu2_dir.mkdir(parents=True, exist_ok=True)
            cu1_yaml = yaml.safe_load((bp_dir / "balance-refresh" / "change-unit.yaml").read_text(encoding="utf-8"))
            cu1_yaml["change_unit_id"] = "other-unit"
            cu1_yaml["purpose"] = "无 UX 独立后台清理单元"
            dev_ref = copy.deepcopy(cu1_yaml["touches"][0]["design_ref"])
            other_ref = {**copy.deepcopy(dev_ref), "target": {"kind": "node", "view_id": "logical", "id": "other-node"}}
            cu1_yaml["design_refs"] = [dev_ref, other_ref]
            cu1_yaml["touches"] = copy.deepcopy(cu1_yaml["touches"])
            (cu2_dir / "change-unit.yaml").write_text(yaml.safe_dump(cu1_yaml, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, cand_edit, bp_dir / "balance-refresh" / "change-unit.yaml", cu2_dir / "change-unit.yaml")
            c_p, prep, r_p = _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--candidate", str(cand_edit), "--provider", "offline-s05-bp-rev")
            self.assertEqual(0, c_p, r_p)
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
            self.assertEqual(0, c_r, r_r)
            c_adm, adm, r_adm = _cli(root, "review", "--feature", BLUEPRINT, "--admit", "--candidate", prep["candidate"])
            self.assertEqual((0, True), (c_adm, adm.get("ok")), r_adm)

            # Story S4：project -> Write 10 chapters -> unavailable review -> publish --register
            c_prj, _, r_prj = _cli(root, "project", "--feature", BLUEPRINT)
            self.assertEqual(0, c_prj, r_prj)

            # Unregistered Story MUST block --prepare-cu-request when explicitly targeting Story
            p_unreg = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-cu-request"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, p_unreg.returncode)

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
            c_proj, proj_doc, r_proj = _cli(root, "project", "--feature", BLUEPRINT)
            self.assertEqual(0, c_proj, r_proj)
            self.assertEqual(0, _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--reader", "unavailable", "--reason", "offline s05 stub")[0])
            c_reg, r_reg, raw_reg = _cli(root, "publish", "--feature", BLUEPRINT, "--register")
            self.assertEqual((0, True), (c_reg, r_reg.get("ok")), raw_reg)

            # Now --prepare-cu-request binds real blueprint rev/SHA + registered story_sha256 + real UX image
            p_cu = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-cu-request"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_cu.returncode, p_cu.stdout + p_cu.stderr)
            cu_res = json.loads(p_cu.stdout)
            req_rel = cu_res["path"]
            req_txt = (root / req_rel).read_text(encoding="utf-8")
            self.assertLessEqual(cu_res["bytes"], 3000)
            self.assertIn("story_binding: registered", req_txt)
            self.assertIn(f"blueprint_revision: {adm['revision']}", req_txt)
            self.assertTrue(cu_res["ux_images"])
            self.assertTrue(cu_res["ux_images"][0]["path"].endswith(".png"))

            # Verify Maison native image scanner finds the UX PNG inside cu-requirement.md
            scan_p = _node(
                root,
                "import * as fs from 'node:fs'; import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, reqRel] = process.argv.slice(1);"
                "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "const n = loadNative(root);"
                "const imgs = n.module('scripts/utils/multimodal-probe.ts').collectAuthoritativeImagePaths("
                "  root, fs.readFileSync(path.join(root, reqRel), 'utf8'), r => path.resolve(root, r));"
                "process.stdout.write(JSON.stringify(imgs));",
                str(root), req_rel,
            )
            self.assertEqual(0, scan_p.returncode, scan_p.stderr)
            self.assertEqual(1, len(json.loads(scan_p.stdout)), scan_p.stdout)

            # Prepare typed-only scope (contracts.yaml) pointing --requirement-file at cu-requirement.md
            prep = _ts(
                root, "scripts/goal-mode-entry.ts",
                "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--prepare-scope", "--completion-target", "request",
                "--requested-phases", "plan",
                "--requested-results", "contracts.yaml",
                "--requirement-file", req_rel,
            )
            self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
            fr = subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)

            # observe_target.mjs accepts short cu-requirement.md with exact_bytes & registered story_sha256
            obs = subprocess.run(["node", str(OBSERVE), str(root), BLUEPRINT, "plan", "--story-initiated"],
                                 cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, obs.returncode, obs.stdout + obs.stderr)
            obs_data = json.loads(obs.stdout)
            rb = next(u for u in obs_data["units"] if u["change_unit_id"] == "balance-refresh")["requirement_binding"]
            self.assertTrue(rb["ok"], rb)
            self.assertEqual("exact_bytes", rb.get("proof_level"), rb)

            # Tampering AR/story.md after registration fails observe_target binding check!
            orig_story = story_file.read_bytes()
            story_file.write_bytes(orig_story + b"\n<!-- tampered -->\n")
            obs_bad_p = subprocess.run(
                ["node", str(OBSERVE), str(root), BLUEPRINT, "plan", "--story-initiated"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, obs_bad_p.returncode, obs_bad_p.stdout + obs_bad_p.stderr)
            obs_bad = json.loads(obs_bad_p.stdout)
            rb_bad = next(u for u in obs_bad["units"] if u["change_unit_id"] == "balance-refresh")["requirement_binding"]
            self.assertFalse(rb_bad["ok"])
            story_file.write_bytes(orig_story)

            # Sibling CU isolation check: second CU with distinct node & no UX produces empty ux_images
            cu2 = cu_id(BLUEPRINT, "other-unit")
            p_cu2 = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", cu2, "--prepare-cu-request", "--ux", ""],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_cu2.returncode, p_cu2.stderr)
            self.assertIn("other-unit/cu-requirement.md", json.loads(p_cu2.stdout)["path"])
            self.assertEqual(0, len(json.loads(p_cu2.stdout)["ux_images"]))


class S05MultiCuUxAttributionTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境缺少 node")

    def test_q2_multi_cu_ux_attribution_omitting_ux_and_explicit_override(self) -> None:
        """R2/Q2：同一蓝图下两个不同 design_refs 的 CU（各自专属 UX + 1 张共享 UX + 1 张 unused UX）：
        省略 --ux 自动各得专属+共享图且不串图，目标/AC/边界按 CU 隔离；--ux \"\" 不屏蔽已定 UX；显式 --ux 去重叠加。"""
        with tempfile.TemporaryDirectory(prefix="s05-q2-ux-") as td:
            root = _private_project(Path(td))
            bp_dir = root / "doc" / "features" / BLUEPRINT
            inbox = bp_dir / "inbox"
            (inbox / "RR").mkdir(parents=True, exist_ok=True)
            (inbox / "RR" / "prd.md").write_text("# 钱包双单元需求\n\n支持首页余额刷新与消费限额拦截。\n", encoding="utf-8")
            for idx, img_name in enumerate(("ux-cu1.png", "ux-cu2.png", "ux-shared.png", "ux-unused.png"), 1):
                (inbox / img_name).write_bytes(PNG_1X1 + f"\n<!-- {img_name}:{idx} -->".encode("ascii"))
            (bp_dir / "ux-extra.png").write_bytes(PNG_1X1 + b"\n<!-- ux-extra -->")
            (inbox / ".classify.json").write_text(json.dumps({
                "RR/prd.md": "RR", "ux-cu1.png": "UX", "ux-cu2.png": "UX",
                "ux-shared.png": "UX", "ux-unused.png": "UX",
            }), encoding="utf-8")

            self.assertEqual(0, _cli(root, "next", "--feature", BLUEPRINT)[0])
            self.assertEqual(0, _cli(root, "import", "--feature", BLUEPRINT)[0])
            mat_doc = json.loads((bp_dir / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
            by_src = {Path(it["source"].get("inbox_path") or it["source"]["path"]).name: it for it in mat_doc["items"]}
            unused_asset = by_src["ux-unused.png"]["assets"][0]["path"]
            self.assertEqual(0, _cli(root, "import", "--feature", BLUEPRINT, "--caption-image", f"doc/features/{BLUEPRINT}/{unused_asset}", "--unused", "与本次双单元无关")[0])
            mat_doc = json.loads((bp_dir / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
            by_src = {Path(it["source"].get("inbox_path") or it["source"]["path"]).name: it for it in mat_doc["items"]}
            _, q1, _ = _cli(root, "next", "--feature", BLUEPRINT)
            ans = bp_dir / "AR" / "story-src" / "ans.json"
            ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
            self.assertEqual(0, _cli(root, "decide", "--feature", BLUEPRINT, "--input", str(ans))[0])

            bp_path = bp_dir / "blueprint" / "component-blueprint.yaml"
            items = design_fixture.handed_items(root, BLUEPRINT, ACCESS)
            bp_doc = yaml.safe_load(design_fixture.consume_items(bp_path.read_text(encoding="utf-8"), items))
            bp_doc["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(root, ACCESS)
            dev_view = bp_doc["design_views"][0]
            node1 = dev_view["nodes"][0]
            node1_id = node1["node_id"]
            node2 = copy.deepcopy(node1)
            node2["node_id"] = "wallet-limits"
            node2["name"] = "消费限额弹窗节点"
            node2["responsibility"] = "单日消费超限弹窗拦截"
            node2["provenance"] = {**node1["provenance"], "source_ref": f"doc/features/{BLUEPRINT}/{by_src['ux-cu2.png']['source']['path']}"}
            node2["acceptance"] = {
                "criteria": [{"id": "AC-201", "priority": "P0", "description": "限额超标弹窗拦截", "testable": True,
                              "verification_steps": ["触发单日消费超限场景并提交支付"], "expected_result": "阻断支付并弹出超限提醒",
                              "ut_layer": "unit", "ut_focus": "limit check"}],
                "boundaries": [{"id": "BD-201", "scenario": "免密小额查询", "handling": "直接放行查询请求", "expected_behavior": "限额拦截不误杀免密小额查询"}],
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
                "boundaries": [{"id": "BD-301", "scenario": "未关联写操作节点", "handling": "保持零写入操作", "expected_behavior": "不触发全量兜底"}],
            }
            dev_view["nodes"].append(node3)

            it_shared = by_src["ux-shared.png"]
            it_u1 = by_src["ux-cu1.png"]
            it_u2 = by_src["ux-cu2.png"]
            now_prov = copy.deepcopy(bp_doc["discovery"]["inputs"]["current_scope_items"][0]["provenance"])
            prov_u1 = {**now_prov, "source_ref": f"doc/features/{BLUEPRINT}/{it_u1['source']['path']}", "extraction_method": "ux-trace"}
            prov_u2 = {**now_prov, "source_ref": f"doc/features/{BLUEPRINT}/{it_u2['source']['path']}", "extraction_method": "ux-trace"}
            prov_shared = {**now_prov, "source_ref": f"doc/features/{BLUEPRINT}/{it_shared['source']['path']}", "extraction_method": "ux-trace"}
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
            # Add scoped 4-state decisions on two distinct nodes to verify R1/Q2 ops isolation (no match-all)
            dec_tmpl = copy.deepcopy((bp_doc.get("decisions_and_gaps", {}).get("decisions") or [{}])[0])
            dec_prov = copy.deepcopy(dec_tmpl.get("provenance") or {**now_prov, "source_ref": f"doc/features/{BLUEPRINT}/{it_u1['source']['path']}"})
            bp_doc.setdefault("decisions_and_gaps", {}).setdefault("decisions", []).extend([
                {
                    "decision_id": "dec-bal-op",
                    "status": "decided_with_authority",
                    "owner": dec_tmpl.get("owner") or "product-owner",
                    "provenance": dec_prov,
                    "verification_refs": ["verify:cache_balance"],
                    "topic": "余额刷新本端写入",
                    "verdict": "decided",
                    "target_ref": f"view:logical/node:{node1_id}",
                    "rationale": "仅余额节点持久化缓存",
                    "operation_outcomes": [{
                        "operation_id": "cache_balance",
                        "source_refs": ["RR/prd.md"],
                        "authority_ref": "decision:dec-bal-op",
                        "outcomes": [
                            {"kind": "success", "applicability": "applies", "visible_result": "显示新余额", "allowed_actions": ["refresh"], "forbidden_actions": [], "recovery_owner": "WalletMain", "authority_source": "RR/prd.md"},
                            {"kind": "rejected", "applicability": "not_applicable", "rationale": "本节点仅定义成功缓存写入"},
                            {"kind": "partial_side_effect", "applicability": "not_applicable", "rationale": "本节点无部分副作用分支"},
                            {"kind": "unknown_timeout", "applicability": "not_applicable", "rationale": "本节点无超时未知分支"},
                        ],
                    }],
                },
                {
                    "decision_id": "dec-lim-op",
                    "status": "decided_with_authority",
                    "owner": dec_tmpl.get("owner") or "product-owner",
                    "provenance": dec_prov,
                    "verification_refs": ["verify:record_limit_block"],
                    "topic": "消费限额校验写入",
                    "verdict": "decided",
                    "target_ref": "view:logical/node:wallet-limits",
                    "rationale": "仅限额节点记录拦截事件",
                    "operation_outcomes": [{
                        "operation_id": "record_limit_block",
                        "source_refs": ["RR/prd.md"],
                        "authority_ref": "decision:dec-lim-op",
                        "outcomes": [
                            {"kind": "success", "applicability": "not_applicable", "rationale": "本操作聚焦超限拦截态"},
                            {"kind": "rejected", "applicability": "applies", "visible_result": "弹出超限提醒", "allowed_actions": ["dismiss"], "forbidden_actions": ["bypass_limit"], "recovery_owner": "WalletMain", "authority_source": "RR/prd.md"},
                            {"kind": "partial_side_effect", "applicability": "not_applicable", "rationale": "无部分副作用"},
                            {"kind": "unknown_timeout", "applicability": "not_applicable", "rationale": "本地校验无超时"},
                        ],
                    }],
                },
            ])
            cand_edit = bp_dir / "blueprint" / "cand-q2.yaml"
            cand_edit.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

            cu1_path = bp_dir / "balance-refresh" / "change-unit.yaml"
            cu1_obj = yaml.safe_load(cu1_path.read_text(encoding="utf-8"))
            cu1_obj["purpose"] = "首页卡片余额刷新"
            cu1_path.write_text(yaml.safe_dump(cu1_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")

            cu2_dir = bp_dir / "limit-guard"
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

            cu3_dir = bp_dir / "empty-refs-unit"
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

            _sync_bp_and_cu(root, cand_edit, cu1_path, cu2_path, cu3_path)
            c_p, prep, r_p = _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--candidate", str(cand_edit), "--provider", "offline-q2-rev")
            self.assertEqual(0, c_p, r_p)
            bp_loaded = yaml.safe_load(cand_edit.read_text(encoding="utf-8"))
            rep = root / prep["reply"]
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in bp_loaded["review_summary"]["questioning"]["items"]]}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            self.assertEqual(0, _cli(
                root, "review", "--feature", BLUEPRINT, "--receive", "--task", prep["task"],
                "--completion", json.dumps({"invocation": "inv-q2-bp", "state": "completed"}),
                "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": hashlib.sha256(rep.read_bytes()).hexdigest(), "blocker_count": 0}),
                "--provider", "offline-q2-rev",
            )[0])
            c_adm, adm_doc, r_adm = _cli(root, "review", "--feature", BLUEPRINT, "--admit", "--candidate", prep["candidate"])
            self.assertEqual((0, True), (c_adm, adm_doc.get("ok")), r_adm)

            c_proj, proj_doc, r_proj = _cli(root, "project", "--feature", BLUEPRINT)
            self.assertEqual(0, c_proj, r_proj)
            story_file = bp_dir / "AR" / "story.md"
            story_txt = story_file.read_text(encoding="utf-8")
            contract = json.loads((root / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json").read_text(encoding="utf-8"))
            a1 = by_src["ux-cu1.png"]["assets"][0]["path"]
            a2 = by_src["ux-cu2.png"]["assets"][0]["path"]
            ash = by_src["ux-shared.png"]["assets"][0]["path"]
            body_map = {
                "背景": "覆盖首页余额刷新与消费限额拦截两个独立单元。",
                "术语": "余额指可用人民币额度；消费限额指单日累计消费上限。",
                "范围": "涵盖首页余额自动刷新与支付超限拦截弹窗。",
                "业务方案": "首页查询余额并刷新卡片；支付校验消费限额后决定放行或弹窗拦截。",
                "业务流程": f"```mermaid\nflowchart TD\n  A[进入首页] --> B[刷新余额]\n  B --> C[发起消费] --> D[校验限额]\n```\n\n![余额原型](../{a1})\n![限额原型](../{a2})\n![共享原型](../{ash})",
                "功能说明": "分别完成余额显示与单日限额拦截提示。",
                "异常与恢复": "刷新失败保留缓存余额并提示重试；超限拦截阻断支付并给出说明。",
                "验收": "| 编号 | 条件 | 动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-001 | 首页 | 返回 | 余额刷新 | 展示最新余额 | 首页卡片 | WalletMain |\n| AC-201 | 单日消费超限 | 发起支付 | 阻断支付 | 弹出超限提醒 | 收银台弹窗 | WalletMain |",
                "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 说明书 | 研发 | 对齐双单元接口 |",
            }
            chunks = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{body_map[ch['title']]}\n"
                      for ch in contract["chapters"] if ch["id"] != "10-appendix"]
            app_pos = story_txt.index("<!-- story-build:chapter 10-appendix -->")
            app_tail = story_txt[app_pos:].replace("<!-- 待写：附录 -->\n\n", "")
            app_tail = app_tail.replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用。\n").replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n按蓝图沿用。\n").replace("### 10.2 规约\n", "### 10.2 规约\n\n无新增激活规约义务。\n").replace("### 10.3 埋点\n", "### 10.3 埋点\n\n不涉及新增埋点事件。\n")
            mat_rows = [
                f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 材料 |"
                for it in mat_doc["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
            ]
            app_tail = app_tail.replace("### 10.4 材料清单", "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows]))
            story_file.write_text(f"# {BLUEPRINT} 双单元需求\n\n" + "\n".join(chunks) + "\n" + app_tail, encoding="utf-8")
            c_proj, proj_doc, r_proj = _cli(root, "project", "--feature", BLUEPRINT)
            self.assertEqual(0, c_proj, r_proj)
            self.assertEqual(0, _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--reader", "unavailable", "--reason", "offline q2")[0])
            c_reg, r_reg, raw_reg = _cli(root, "publish", "--feature", BLUEPRINT, "--register")
            self.assertEqual((0, True), (c_reg, r_reg.get("ok")), raw_reg)

            # Omit --ux on both CUs via public `story-cli dispatch` (no --prepare-cu)
            cu2 = cu_id(BLUEPRINT, "limit-guard")
            c1, r1_doc, raw1 = _cli(root, "dispatch", "--feature", CU, "--phase", "spec")
            c2, r2_doc, raw2 = _cli(root, "dispatch", "--feature", cu2, "--phase", "spec")
            self.assertEqual(0, c1, raw1)
            self.assertEqual(0, c2, raw2)
            d1, d2 = r1_doc["cu_requirement"], r2_doc["cu_requirement"]
            t1, t2 = (root / d1["path"]).read_text(encoding="utf-8"), (root / d2["path"]).read_text(encoding="utf-8")
            u1_paths = [u["path"] for u in d1["ux_images"]]
            u2_paths = [u["path"] for u in d2["ux_images"]]
            self.assertTrue(any("ux-cu1" in p for p in u1_paths) and any("ux-shared" in p for p in u1_paths), u1_paths)
            self.assertFalse(any("ux-cu2" in p or "ux-unused" in p for p in u1_paths), u1_paths)
            self.assertTrue(any("ux-cu2" in p for p in u2_paths) and any("ux-shared" in p for p in u2_paths), u2_paths)
            self.assertFalse(any("ux-cu1" in p or "ux-unused" in p for p in u2_paths), u2_paths)
            self.assertIn("首页卡片余额刷新", t1)
            self.assertIn("cache_balance", t1)
            self.assertNotIn("record_limit_block", t1)
            self.assertIn("单日消费超限弹窗拦截", t2)
            self.assertIn("AC-201", t2)
            self.assertIn("BD-201", t2)
            self.assertIn("record_limit_block", t2)
            # CU bound only to a no-op node MUST produce zero operations via public prepare-cu-request (no match-all fallback)
            empty_cu_id = cu_id(BLUEPRINT, "empty-refs-unit")
            empty_p = subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", empty_cu_id, "--prepare-cu-request"],
                                     cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, empty_p.returncode, empty_p.stdout + empty_p.stderr)
            empty_req = json.loads(empty_p.stdout)
            empty_md = (root / empty_req["path"]).read_text(encoding="utf-8")
            self.assertNotIn("cache_balance", empty_md)
            self.assertNotIn("record_limit_block", empty_md)

            # Empty --ux "" preserves authoritative discovery
            r2_empty = subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", cu2, "--prepare-cu-request", "--ux", ""],
                                      cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, r2_empty.returncode, r2_empty.stderr)
            self.assertEqual(sorted(u2_paths), sorted(u["path"] for u in json.loads(r2_empty.stdout)["ux_images"]))

            # Explicit --ux merges cleanly and deduplicates
            extra_rel = f"doc/features/{BLUEPRINT}/ux-extra.png"
            r2_ext = subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", cu2, "--prepare-cu-request", "--ux", extra_rel],
                                    cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, r2_ext.returncode, r2_ext.stderr)
            d2_ext = json.loads(r2_ext.stdout)
            self.assertEqual(3, len(d2_ext["ux_images"]), d2_ext["ux_images"])
            self.assertLessEqual(d2_ext["bytes"], 3000)

            # Native scope prep verifies distinct CU projection
            self.assertEqual(0, _ts(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                                    "--feature", cu2, "--prepare-scope", "--completion-target", "request", "--requested-phases", "spec", "--requested-results", "spec.md",
                                    "--requirement-file", d2_ext["path"]).returncode)


class S05ComplexCuPreVerifierTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境缺少 node")

    def test_complex_cu_pre_verifier_3072_overflow_and_author_chunking(self) -> None:
        """超 3072 B 复杂 CU：pre_verifier 注入严格 <=3072 B、幂等写全量溢出表；作者义务卡首块 <=4096 B、前 50 行、每行 <=160 字。"""
        with tempfile.TemporaryDirectory(prefix="s05-overflow-") as td:
            root = make_project(root=Path(td) / "p")
            # Seed multi-rule constraints + knowledge facts in blueprint to surpass 4 KB / 3072 B
            k_file = root / "doc/extensions/devops/knowledge/constraints/heavy.md"
            k_file.parent.mkdir(parents=True, exist_ok=True)
            rules = [
                f"| HV-{i:02d} | 当调用第 {i} 个余额刷新或限额写入接口处于未知超时或跨区并发窗口时，必须保留原幂等键与上下文快照并禁止并发重入；恢复后核对回执终态并清理挂起草稿，逐项记录可观测信号与责任方法 | 红线 | 涉及余额刷新或限额写入 | 逐项落实恢复终态、错误码透传与草稿清理 | 实机：覆盖正反恢复与超时确认 | 无 |"
                for i in range(1, 62)
            ]
            k_file.write_text(
                "---\nname: heavy-constraints\nkind: constraints\nform: entries\napplies_when: always\n---\n\n"
                "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |\n|---|---|---|---|---|---|---|\n" + "\n".join(rules) + "\n",
                encoding="utf-8",
            )
            km = root / "doc/extensions/devops/knowledge/manifest.yaml"
            km_doc = yaml.safe_load(km.read_text(encoding="utf-8"))
            km_doc["entries"].append({"path": "constraints/heavy.md", "enabled": True})
            km.write_text(yaml.safe_dump(km_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

            bp_path = root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml"
            bp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
            bp["discovery"]["facts"].append({
                "fact_id": "knowledge-heavy", "subject": "knowledge:heavy",
                "value": {
                    "knowledge_kind": "constraints",
                    "items": [{"unit": f"HV-{i:02d}", "outcome": "applied", "rationale": f"命中第 {i} 项余额刷新约束需要全链路幂等与恢复验证", "target_refs": ["view:logical/node:wallet-balance"]} for i in range(1, 62)],
                },
                "provenance": {"source_kind": "knowledge", "source_ref": "doc/extensions/devops/knowledge/constraints/heavy.md",
                               "observed_at": "2026-12-09T00:00:00Z", "evidence_strength": "inferred", "extraction_method": "read_and_apply"},
            })
            bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, bp_path, root / "doc" / "features" / BLUEPRINT / "balance-refresh" / "change-unit.yaml")

            # Dispatch from story-cli with no pre-seeded card writes valid <=4096 B parts
            c_disp, ob_res, raw_disp = _cli(root, "dispatch", "--feature", CU, "--phase", "spec", "--prepare-only")
            self.assertEqual((0, True), (c_disp, ob_res.get("prepared")), raw_disp)
            self.assertGreaterEqual(ob_res["partCount"], 3, ob_res)
            all_ob_txt = ""
            for f_info in ob_res["files"]:
                txt = (root / f_info["path"]).read_text(encoding="utf-8")
                self.assertLessEqual(len(txt.encode("utf-8")), 4096, f_info["path"])
                for line in txt.splitlines():
                    self.assertLessEqual(len(line), 160, line)
                all_ob_txt += txt + "\n"
            for i in range(1, 62):
                self.assertIn(f"HV-{i:02d}", all_ob_txt)
            self.assertTrue(any("HV-01" in l for l in (root / ob_res["files"][0]["path"]).read_text(encoding="utf-8").splitlines()[:50]))

            frags1, joined1, ptr1 = _run_pv(root, CU, "spec")
            self.assertLessEqual(len(joined1.encode("utf-8")), 3072)
            self.assertIsNotNone(ptr1, joined1)
            full1 = (root / ptr1).read_text(encoding="utf-8")
            self.assertNotIn("outside_authority", full1)
            for i in range(1, 62):
                self.assertIn(f"HV-{i:02d}", full1)
            sha_m = re.search(r"sha256:([0-9a-f]{64})", joined1)
            self.assertIsNotNone(sha_m)
            self.assertEqual(sha_m.group(1), hashlib.sha256(full1.encode("utf-8")).hexdigest())

            # Second call reuses idempotently
            _, joined2, ptr2 = _run_pv(root, CU, "spec")
            self.assertEqual(ptr1, ptr2)
            self.assertEqual(joined1, joined2)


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
            c_d2, disp2, raw_d2 = _cli(
                root, "dispatch", "--feature", CU, "--phase", "spec",
                "--requirement-file", REQUIREMENT, "--ux", "",
            )
            self.assertEqual((0, True), (c_d2, disp2.get("prepared")), raw_d2)
            res2 = disp2["cu_requirement"]
            self.assertTrue(res2.get("versioned"), res2)
            self.assertEqual(old_req_bytes, old_req_abs.read_bytes(), "旧 <cu>/cu-requirement.md 原字节必须保全")
            self.assertRegex(res2["path"], r"/context/[0-9a-f]{64}/cu-requirement\.md$")
            new_txt = (root / res2["path"]).read_text(encoding="utf-8")
            self.assertLessEqual(res2["bytes"], 3000)
            self.assertIn(f"blueprint_revision: {bp['revision']}", new_txt)
            self.assertIn("AC-002", new_txt)
            spec_card_txt = (root / disp2["files"][0]["path"]).read_text(encoding="utf-8")
            self.assertIn(res2["path"], spec_card_txt)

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
            c_d3, disp3, raw_d3 = _cli(
                root, "dispatch", "--feature", CU, "--phase", "plan",
                "--requirement-file", REQUIREMENT, "--ux", "",
            )
            self.assertEqual((0, True), (c_d3, disp3.get("prepared")), raw_d3)
            self.assertEqual(res2["path"], disp3["cu_requirement"]["path"])
            self.assertEqual(old_req_bytes, old_req_abs.read_bytes())
            self.assertIn(res2["path"], (root / disp3["files"][0]["path"]).read_text(encoding="utf-8"))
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


class S05W01AndC08IntegrityTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境缺少 node")

    def test_w01_state_json_detection_and_c08_first_report_integrity(self) -> None:
        """W01 识别 schema:1 state.json 与干净非 Story 需求零泄漏；C08 gate.mjs 阻断同 subject 首报改签。"""
        with tempfile.TemporaryDirectory(prefix="s05-w01-c08-") as td:
            root = make_project(root=Path(td) / "p")
            demo_root = root / "w01"
            shutil.copytree(REPO_ROOT / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good", demo_root, dirs_exist_ok=True)
            # Reuse workspace devops + framework link
            shutil.rmtree(demo_root / "doc" / "extensions" / "devops", ignore_errors=True)
            shutil.copytree(root / "doc" / "extensions" / "devops", demo_root / "doc" / "extensions" / "devops", dirs_exist_ok=True)
            shutil.rmtree(demo_root / "framework", ignore_errors=True)
            design_fixture_link = root / "framework"
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(demo_root / "framework"), str(design_fixture_link.resolve())],
                               check=True, capture_output=True)
            else:
                (demo_root / "framework").symlink_to(design_fixture_link.resolve(), target_is_directory=True)
            story_src = demo_root / "doc" / "features" / "REQ-DEMO" / "AR" / "story-src"
            spec_dir = demo_root / "doc" / "features" / "REQ-DEMO" / "spec"
            spec_dir.mkdir(parents=True, exist_ok=True)
            (spec_dir / "spec.md").write_text("# REQ-DEMO Spec\n\n## 宿主扩展治理项\n\n| 项 | 涉及 | 说明 |\n|---|---|---|\n| 规约 | 否 | 无 |\n", encoding="utf-8")
            (demo_root / "doc" / "features" / "REQ-DEMO" / "contracts.yaml").write_text("knowledge_facts: []\ninterfaces: []\n", encoding="utf-8")
            # With schema:1 state.json present -> W01 identifies it as /story fixture (not clean non-story)
            (story_src / "story-flow.json").unlink(missing_ok=True)
            (story_src / "state.json").write_text('{"schema":1,"feature":"REQ-DEMO"}', encoding="utf-8")
            ctx = check_failure_modes.Ctx()
            out_story = check_failure_modes.w01_non_story_invisible(demo_root, ctx)
            self.assertFalse(out_story.ok)
            self.assertIn("走了 /story", out_story.evidence)

            # Q1 plain non-CU Feature with NON-EMPTY applicable constraint -> delivers knowledge body to author and passes spec post_check
            k_noncu = demo_root / "doc/extensions/devops/knowledge/constraints/noncu.md"
            k_noncu.parent.mkdir(parents=True, exist_ok=True)
            k_noncu.write_text(
                "---\nname: noncu-rule\nkind: constraints\nform: entries\napplies_when: always\n---\n\n"
                "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |\n|---|---|---|---|---|---|---|\n"
                "| NC-01 | 非 CU 维护请求修改持久化状态前须保留失败重试上下文 | 基线 | 修改本地存储 | 在契约实体挂 must | 模型：审查落实位置 | 无 |\n",
                encoding="utf-8",
            )
            km_noncu = demo_root / "doc/extensions/devops/knowledge/manifest.yaml"
            km_doc_n = yaml.safe_load(km_noncu.read_text(encoding="utf-8"))
            km_doc_n["entries"].append({"path": "constraints/noncu.md", "enabled": True})
            km_noncu.write_text(yaml.safe_dump(km_doc_n, allow_unicode=True, sort_keys=False), encoding="utf-8")
            plain_dir = demo_root / "doc" / "features" / "REQ-NONCU"
            (plain_dir / "spec").mkdir(parents=True, exist_ok=True)
            (plain_dir / "spec" / "spec.md").write_text("# REQ-NONCU Spec\n\n## 宿主扩展治理项\n\n| 项 | 涉及 | 说明 |\n|---|---|---|\n| 规约 | 否 | 复用校验 |\n", encoding="utf-8")
            (plain_dir / "contracts.yaml").write_text("knowledge_facts:\n  - knowledge_ref: devops/knowledge/constraints/noncu.md#NC-01\n    outcome: applied\n    rationale: 非 CU 持久化更新命中\n    target_refs: [interfaces.SyncStore.save]\ninterfaces: []\n", encoding="utf-8")
            # R1 plain non-CU Feature: dispatch routes to plain_feature without writing CU files; knowledge obligation binds to real contract entity & consumed by installed post_check
            c_plain_d, d_plain, raw_plain_d = _cli(demo_root, "dispatch", "--feature", "REQ-NONCU", "--phase", "spec")
            self.assertEqual((0, False, "plain_feature"), (c_plain_d, d_plain.get("prepared"), d_plain.get("route")), raw_plain_d)
            self.assertFalse((plain_dir / "cu-requirement.md").exists())
            self.assertFalse((plain_dir / "context" / "cu-obligations-spec.md").exists())

            (plain_dir / "acceptance.yaml").write_text(
                "schema_version: '1.0'\ncriteria:\n  - id: AC-NC01\n    scenario: 本地存储更新失败\n    expected: 保留失败重试上下文\n"
                "    knowledge_refs: [doc/extensions/devops/knowledge/constraints/noncu.md#NC-01]\n",
                encoding="utf-8",
            )
            (plain_dir / "spec" / "spec.md").write_text(
                "# REQ-NONCU Spec\n\n## 宿主扩展治理项\n\n| 项 | 涉及 | 说明 |\n|---|---|---|\n| 规约 | 是 | 落实 NC-01 |\n\n### 规约\n\n- NC-01：持久化更新失败时保留重试上下文（AC-NC01）。\n",
                encoding="utf-8",
            )
            (plain_dir / "plan").mkdir(parents=True, exist_ok=True)
            (plain_dir / "plan" / "plan.md").write_text(
                "# REQ-NONCU Plan\n\n## 宿主扩展（可选）\n\n| 项 | 涉及 | 说明 |\n|---|---|---|\n| 规约 | 是 | SyncStore.save 承担 NC-01 |\n\n### 规约\n\n- NC-01：由 `interfaces.SyncStore.save` 落实。\n",
                encoding="utf-8",
            )
            (plain_dir / "req.md").write_text("# REQ-NONCU 普通非 CU 持久化维护\n\n本地存储更新失败时保留失败重试上下文。\n", encoding="utf-8")
            kctx_p = _node(
                demo_root,
                "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root] = process.argv.slice(1);"
                "const ka = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/knowledge-application.mjs')).href);"
                "process.stdout.write(JSON.stringify(ka.knowledgeContext(root)));",
                str(demo_root),
            )
            self.assertEqual(0, kctx_p.returncode, kctx_p.stderr)
            kctx_noncu = json.loads(kctx_p.stdout)
            contracts_obj = {
                "knowledge_context": kctx_noncu,
                "knowledge_facts": [{
                    "fact_id": "kf-noncu",
                    "provenance": {
                        "source_kind": "repo_file",
                        "source_ref": "doc/extensions/devops/knowledge/constraints/noncu.md",
                        "observed_at": "2026-12-09T00:00:00Z",
                        "evidence_strength": "observed",
                    },
                    "value": {
                        "knowledge_kind": "constraints",
                        "items": [{
                            "unit": "NC-01",
                            "outcome": "applied",
                            "rationale": "写入持久化状态需保留失败重试上下文",
                            "target_refs": ["interfaces.SyncStore.save"],
                        }],
                    },
                }],
                "interfaces": [{
                    "class": "SyncStore",
                    "file": "02-Feature/WalletMain/SyncStore.ets",
                    "methods": [{
                        "name": "save",
                        "must": [{
                            "text": "写入持久化状态失败时保留重试上下文",
                            "source_ref": "doc/extensions/devops/knowledge/constraints/noncu.md#NC-01",
                            "verify": "review",
                        }],
                    }],
                }],
            }
            (plain_dir / "contracts.yaml").write_text(yaml.safe_dump(contracts_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")
            kt_noncu = subprocess.run(
                ["node", str(demo_root / KT), "--project-root", str(demo_root), "--feature", "REQ-NONCU", "--action", "spec", "--audience", "author", "--requirement-file", "doc/features/REQ-NONCU/req.md"],
                cwd=str(demo_root), capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(0, kt_noncu.returncode, kt_noncu.stdout + kt_noncu.stderr)
            self.assertIn("NC-01", kt_noncu.stdout)
            self.assertIn("非 CU 维护请求修改持久化状态前须保留失败重试上下文", kt_noncu.stdout)
            post_runner = (
                "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, feat, phase] = process.argv.slice(1);"
                "const hook = (await import(pathToFileURL(path.join(root, `doc/extensions/devops/base/hooks/${phase}/post_check.mjs`)).href)).default;"
                "const res = await hook({ projectRoot: root, feature: feat, phase });"
                "process.stdout.write(JSON.stringify(res));"
            )
            pc_spec = _node(demo_root, post_runner, str(demo_root), "REQ-NONCU", "spec")
            self.assertEqual(0, pc_spec.returncode, pc_spec.stderr)
            self.assertTrue(json.loads(pc_spec.stdout)["ok"], pc_spec.stdout)
            pc_plan_ok = _node(demo_root, post_runner, str(demo_root), "REQ-NONCU", "plan")
            self.assertEqual(0, pc_plan_ok.returncode, pc_plan_ok.stderr)
            self.assertTrue(json.loads(pc_plan_ok.stdout)["ok"], pc_plan_ok.stdout)
            contracts_bad = copy.deepcopy(contracts_obj)
            contracts_bad["interfaces"][0]["methods"][0].pop("must")
            (plain_dir / "contracts.yaml").write_text(yaml.safe_dump(contracts_bad, allow_unicode=True, sort_keys=False), encoding="utf-8")
            pc_plan_bad = _node(demo_root, post_runner, str(demo_root), "REQ-NONCU", "plan")
            self.assertEqual(0, pc_plan_bad.returncode, pc_plan_bad.stderr)
            self.assertFalse(json.loads(pc_plan_bad.stdout)["ok"], pc_plan_bad.stdout)

            # C08 gate check
            subj = "c" * 64
            rep_dir = root / "doc" / "features" / "REQ-C08" / "spec" / "reports"
            rep_dir.mkdir(parents=True, exist_ok=True)
            rel = "doc/features/REQ-C08/spec/reports/verifier.report.c.md"
            (rep_dir / "summary.json").write_text(json.dumps({"verifier_report": rel, "verifier_subject_id": subj}), encoding="utf-8")
            (root / rel).write_text(f"结论。\n<!-- maison-verifier-result:v1 -->\nverifier_subject_id: {subj}\nverdict: PASS\n<!-- /maison-verifier-result:v1 -->\n", encoding="utf-8")
            chk = (
                "import { pathToFileURL } from 'node:url';"
                "const { c08ReportProblems } = await import(pathToFileURL(process.argv[1]).href);"
                "process.stdout.write(JSON.stringify(c08ReportProblems(process.argv[2], 'REQ-C08', 'spec')));"
            )
            p1 = _node(root, chk, str(root / GATE), str(root))
            self.assertEqual([], json.loads(p1.stdout), p1.stderr)
            (root / rel).write_text(f"篡改。\n<!-- maison-verifier-result:v1 -->\nverifier_subject_id: {subj}\nverdict: PASS\n<!-- /maison-verifier-result:v1 -->\n", encoding="utf-8")
            p2 = _node(root, chk, str(root / GATE), str(root))
            probs2 = json.loads(p2.stdout)
            self.assertTrue(probs2 and "C08" in probs2[0], probs2)


class S05R1Q2Q3AuthorAndAttributionTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境缺少 node")

    def test_r1_bare_b7_versioned_binding_r07_attribution_q2_ac_and_q3_author_guidance(self) -> None:
        """S07 联合复评 R1 + 整版评审 R07/Q2/Q3：
        1) 裸原生 B7 无 cu-requirement.md 时 --read-obligations/--write-obligations 指出绑定原件而非虚构路径，并防换行断路径；
        2) 双版本目录下 --read-obligations 认原生绑定路径，不被更高 mtime 的另一版本劫持；
        3) 共享蓝图存在 AR/story.md 时，显式传入非 Story --requirement-file 不被劫持成 Story 绑定；
        4) --read-obligations 与 --write-obligations 均完整送达原生 AC description/expected_result 等非空字段；
        5) 六阶段 author.md 指向 dispatch 返回路径，且 plan/author.md 按 requested_results 区分 Plan-only 与双稿。"""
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
            self.assertEqual(0, _ts(
                root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--phase", "spec",
            ).returncode)
            self.assertFalse((unit_dir / "cu-requirement.md").exists())
            native_ac = yaml.safe_load((unit_dir / "acceptance.yaml").read_text(encoding="utf-8"))["criteria"][0]

            for flag in ("--read-obligations", "--write-obligations"):
                p = subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--action", "spec", flag],
                                   cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180)
                self.assertEqual(0, p.returncode, p.stdout + p.stderr)
                txt = (root / json.loads(p.stdout)["files"][0]["path"]).read_text(encoding="utf-8") if flag == "--write-obligations" else p.stdout
                self.assertIn(REQUIREMENT, txt)
                self.assertNotIn("balance-refresh/cu-requirement.md", txt)
                self.assertIn("hooks/spec/author.md", txt)
                self.assertIn(native_ac["description"], txt)
                self.assertIn(native_ac["expected_result"], txt)

            # Versioned directories: bound <sha_old> must win over newer-mtime <sha_new>
            root2 = _private_project(Path(td) / "v")
            bp2_dir = root2 / "doc" / "features" / BLUEPRINT
            unit2_dir = bp2_dir / "balance-refresh"
            bp2_p = bp2_dir / "blueprint" / "component-blueprint.yaml"
            bp2_d = yaml.safe_load(bp2_p.read_text(encoding="utf-8"))
            bp2_d.setdefault("discovery", {}).setdefault("inputs", {})["knowledge_context"] = design_fixture.knowledge_context(root2, ACCESS)
            bp2_p.write_text(yaml.safe_dump(bp2_d, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root2, bp2_p, unit2_dir / "change-unit.yaml")
            sha_old, sha_new = "a" * 64, "b" * 64
            old_req_rel = f"doc/features/{BLUEPRINT}/balance-refresh/context/{sha_old}/cu-requirement.md"
            new_req_rel = f"doc/features/{BLUEPRINT}/balance-refresh/context/{sha_new}/cu-requirement.md"
            (root2 / old_req_rel).parent.mkdir(parents=True, exist_ok=True)
            (root2 / old_req_rel).write_text("# Old bound request\n", encoding="utf-8")
            (root2 / new_req_rel).parent.mkdir(parents=True, exist_ok=True)
            (root2 / new_req_rel).write_text("# Unbound newer mtime request\n", encoding="utf-8")
            os.utime(root2 / old_req_rel, (1700000000, 1700000000))
            os.utime(root2 / new_req_rel, (1800000000, 1800000000))
            p_prep2 = _ts(
                root2, "scripts/goal-mode-entry.ts", "--project-root", str(root2), "--framework-root", str(root2 / "framework"),
                "--feature", CU, "--prepare-scope", "--completion-target", "request",
                "--requested-phases", "spec,plan", "--requested-results", "spec.md", "--requested-results", "contracts.yaml",
                "--requirement-file", old_req_rel,
            )
            self.assertEqual(0, p_prep2.returncode, p_prep2.stdout + p_prep2.stderr)
            self.assertEqual(0, subprocess.run(["node", str(root2 / KT), "--project-root", str(root2), "--feature", CU, "--freeze-scope"],
                                               cwd=str(root2), capture_output=True, timeout=180).returncode)
            ro_ver = subprocess.run(["node", str(root2 / KT), "--project-root", str(root2), "--feature", CU, "--action", "spec", "--read-obligations"],
                                    cwd=str(root2), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, ro_ver.returncode, ro_ver.stdout + ro_ver.stderr)
            self.assertIn(old_req_rel, ro_ver.stdout)
            self.assertNotIn(new_req_rel, ro_ver.stdout)

            # R07: explicit non-Story --requirement-file is NOT hijacked even when bpDir/AR/story.md exists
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

            # F1: frozen Spec/Plan CU with native bound REQUIREMENT + unrelated unregistered bpDir/AR/story.md
            # 1) Default `story-cli dispatch --feature <cuFID> --phase spec` (NO extra --requirement-file) MUST succeed with story_binding: none;
            # 2) Explicit `--story-feature <bp>` against that unregistered Story MUST reject (exit=1);
            # 3) `spec/plan author.md` MUST NOT offer --write-obligations as an alternative dispatch entry.
            cli_abs = root / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
            disp_default = subprocess.run(
                ["node", str(cli_abs), "dispatch", "--feature", CU, "--phase", "spec", "--project-root", str(root), "--ux", "", "--json"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, disp_default.returncode, disp_default.stdout + disp_default.stderr)
            disp_payload = json.loads(disp_default.stdout)
            disp_req_txt = (root / disp_payload["cu_requirement"]["path"]).read_text(encoding="utf-8")
            self.assertIn("story_binding: none", disp_req_txt)
            self.assertIn(f"source_origin: {REQUIREMENT}", disp_req_txt)

            disp_explicit_story = subprocess.run(
                ["node", str(cli_abs), "dispatch", "--feature", CU, "--phase", "spec", "--story-feature", BLUEPRINT, "--project-root", str(root), "--ux", "", "--json"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(1, disp_explicit_story.returncode, disp_explicit_story.stdout + disp_explicit_story.stderr)

            # R1 + Q3 + F1 author.md checks
            for ph in ("spec", "plan", "coding", "review", "ut", "testing"):
                a_txt = (REPO_ROOT / f"extensions/devops/base/hooks/{ph}/author.md").read_text(encoding="utf-8")
                self.assertIn("本次返回的短请求路径", a_txt, ph)
                if ph in ("spec", "plan"):
                    self.assertNotIn("--write-obligations", a_txt, ph)
            plan_txt = (REPO_ROOT / "extensions/devops/base/hooks/plan/author.md").read_text(encoding="utf-8")
            self.assertIn("requested_results", plan_txt)
            self.assertIn("合法仅请求 Plan", plan_txt)

    def test_rc8_f1_r4_native_binding_plan_only_and_four_state_stat_table(self) -> None:
        """rc.8 原 F1 + 整版 R4：
        1) Plan-only frozen CU 以原生 requirement_path 为唯一权威：不传参直接用 REQUIREMENT 成功，
           冲突侧挂 --requirement-file / --story-feature 一律 exit 1 拒绝，且不产出侧挂作者请求卡；
        2) S6 任务卡不含写死 `--phase spec`，改用 `--phase <phase>`；
        3) `hooks/spec/author.md` 四态（明确成功/明确拒绝/部分副作用/结果未知与超时）无三态矛盾；
        4) CU 义务卡与 cu-requirement 完整保留四态 visible_result/authority_source 及多行 `| 统计点 |` 表格（不扁平不 160 字截断）；
        5) 非 Story CU 即使共享蓝图目录存在未绑定的 AR/story.md，knowledge-task 与 pre_verifier 均不回捞 Story。"""
        with tempfile.TemporaryDirectory(prefix="s05-rc8-f1r4-") as td:
            root = _private_project(Path(td))
            bp_dir = root / "doc" / "features" / BLUEPRINT
            unit_dir = bp_dir / "balance-refresh"
            bp_path = bp_dir / "blueprint" / "component-blueprint.yaml"
            bp_doc = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
            bp_doc.setdefault("discovery", {}).setdefault("inputs", {})["knowledge_context"] = design_fixture.knowledge_context(root, ACCESS)
            dec_list = bp_doc.setdefault("decisions_and_gaps", {}).setdefault("decisions", [])
            dec_tmpl = copy.deepcopy(dec_list[0]) if dec_list else {}
            now_prov = copy.deepcopy((bp_doc.get("discovery", {}).get("inputs", {}).get("current_scope_items") or [{}])[0].get("provenance") or {})
            dec_prov = copy.deepcopy(dec_tmpl.get("provenance") or {**now_prov, "source_ref": REQUIREMENT})
            node_ref = "view:logical/node:wallet-balance"
            dec_list.append({
                "decision_id": "dec-sync-op-rc8",
                "status": "decided_with_authority",
                "owner": dec_tmpl.get("owner") or "product-owner",
                "provenance": dec_prov,
                "verification_refs": ["verify:sync_balance_remote"],
                "topic": "同步远端余额并清理待确认标记",
                "verdict": "decided",
                "target_ref": node_ref,
                "rationale": "验证四态 visible_result 与 authority_source 完整落卡",
                "operation_outcomes": [{
                    "operation_id": "sync_balance_remote",
                    "source_refs": ["RR/prd.md"],
                    "authority_ref": "decision:dec-sync-op-rc8",
                    "outcomes": [
                        {
                            "kind": "success", "applicability": "applies",
                            "visible_result": "显示同步后最新余额并清理本地待确认标记",
                            "allowed_actions": ["refresh"], "forbidden_actions": ["resubmit_same_key"],
                            "recovery_owner": "WalletMain", "authority_source": "RR/prd.md#L12",
                        },
                        {
                            "kind": "partial_side_effect", "applicability": "applies",
                            "visible_result": "远端已扣减但首页缓存未更新，提示对账刷新",
                            "allowed_actions": ["reconcile"], "forbidden_actions": ["overwrite_local"],
                            "recovery_owner": "HomeRepository", "authority_source": "RR/prd.md#L18",
                        },
                        {"kind": "rejected", "applicability": "not_applicable", "rationale": "本契约仅演练成功与部分副作用"},
                        {"kind": "unknown_timeout", "applicability": "not_applicable", "rationale": "本契约不定义超时"},
                    ],
                }],
            })
            stat_row_point = "balance_refresh_result_metric_long_identifier"
            stat_row_desc = "在首页返回刷新链路结束后完整记录最终余额状态、同步耗时毫秒数、来源页面标识以及本次降级恢复处理动作摘要字段用于线上排查"
            bp_doc["story_details"] = [{
                "id": "detail-ev-rc8", "kind": "event", "title": "首页余额刷新统计",
                "evidence_refs": [node_ref],
                "body": f"进入首页或后台返回触发余额查询时上报。\n\n| 统计点 | 责任方法 | 触发时机与字段 |\n|---|---|---|\n| {stat_row_point} | HomeRepository.refreshBalance | {stat_row_desc} |\n",
            }]
            bp_path.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, bp_path, unit_dir / "change-unit.yaml")

            # Add unrelated AR/story.md under shared blueprint (unregistered AND not bound to CU)
            (bp_dir / "AR" / "story-src").mkdir(parents=True, exist_ok=True)
            (bp_dir / "AR" / "story.md").write_text("# 共享蓝图下其他 Story\n\n## 功能说明\n不应被 Plan-only CU 回捞。\n", encoding="utf-8")
            (bp_dir / "AR" / "story-src" / "state.json").write_text(
                json.dumps({"schema": 1, "feature": BLUEPRINT, "source": "local", "delivery": {"target": "implement"}}, ensure_ascii=False),
                encoding="utf-8",
            )
            side_req = bp_dir / "AR" / "side-note.md"
            side_req.write_text("# 侧挂补充材料\n不应覆盖原生 REQUIREMENT。\n", encoding="utf-8")

            # Prepare & freeze Plan-only CU bound to REQUIREMENT
            self.assertEqual(0, _ts(
                root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--prepare-scope", "--completion-target", "request",
                "--requested-phases", "plan", "--requested-results", "plan.md",
                "--requirement-file", REQUIREMENT,
            ).returncode)
            self.assertEqual(0, subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                                               cwd=str(root), capture_output=True, timeout=180).returncode)
            self.assertEqual(0, _ts(
                root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--phase", "plan",
            ).returncode)

            # 1) Conflicting side-material or story overrides MUST fail BEFORE producing cu-requirement.md
            req_primary = unit_dir / "cu-requirement.md"
            for bad_args in (
                ("dispatch", "--feature", CU, "--phase", "plan", "--requirement-file", f"doc/features/{BLUEPRINT}/AR/side-note.md", "--ux", ""),
                ("dispatch", "--feature", CU, "--phase", "plan", "--story-feature", BLUEPRINT, "--ux", ""),
            ):
                c_bad, d_bad, r_bad = _cli(root, *bad_args)
                self.assertEqual(1, c_bad, r_bad)
                self.assertFalse(req_primary.exists(), f"冲突覆盖不得生成 cu-requirement.md: {bad_args}")

            # 2) Default Plan-only dispatch & same-source dispatch succeed and preserve visible_result + authority_source + intact table
            c_ok, d_ok, r_ok = _cli(root, "dispatch", "--feature", CU, "--phase", "plan", "--ux", "")
            self.assertEqual((0, True), (c_ok, d_ok.get("prepared")), r_ok)
            cu_req_txt = (root / d_ok["cu_requirement"]["path"]).read_text(encoding="utf-8")
            self.assertIn("story_binding: none", cu_req_txt)
            self.assertIn(f"source_origin: {REQUIREMENT}", cu_req_txt)
            ob_txt = (root / d_ok["files"][0]["path"]).read_text(encoding="utf-8")
            self.assertIn("显示同步后最新余额并清理本地待确认标记", ob_txt)
            self.assertIn("RR/prd.md#L12", ob_txt)
            self.assertIn("RR/prd.md#L18", ob_txt)
            self.assertIn("| 统计点 | 责任方法 | 触发时机与字段 |", ob_txt)
            self.assertIn(stat_row_desc, ob_txt, "超160字符表格行不得截断，也不得被空白折叠")
            self.assertIn("\n| 统计点 |", ob_txt, "统计表须保留多行 Markdown 表结构")

            c_same, d_same, r_same = _cli(root, "dispatch", "--feature", CU, "--phase", "plan", "--requirement-file", REQUIREMENT, "--ux", "")
            self.assertEqual((0, True), (c_same, d_same.get("prepared")), r_same)

            # 3) S6 next card block does NOT hardcode `--phase spec` (live S6 card covered in S04 end-to-end)
            nd_src = (REPO_ROOT / "extensions/devops/base/skills/story/scripts/core/next-driver.mjs").read_text(encoding="utf-8")
            s6_block = nd_src.split("if (s.stage === 'S6')", 1)[1].split("if (s.outcome === 'complete')", 1)[0]
            self.assertIn("--phase <phase>", s6_block)
            self.assertNotIn("--phase spec", s6_block)

            # 4) spec/author.md four-state wording consistency
            spec_author = (REPO_ROOT / "extensions/devops/base/hooks/spec/author.md").read_text(encoding="utf-8")
            self.assertIn("明确成功、明确拒绝、部分副作用、结果未知与超时", spec_author)

            # 5) Neither knowledge-task nor pre_verifier pulls unrelated shared-blueprint Story for non-Story CU
            kt_plan = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--action", "plan", "--audience", "author", "--feature", CU],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, kt_plan.returncode, kt_plan.stdout + kt_plan.stderr)
            self.assertNotIn("§功能说明", kt_plan.stdout)
            self.assertIn("不来自 Story", kt_plan.stdout)
            _, pv_joined, pv_full_rel = _run_pv(root, CU, "plan")
            pv_txt = (root / pv_full_rel).read_text(encoding="utf-8") if pv_full_rel else pv_joined
            self.assertNotIn("§功能说明", pv_txt)


if __name__ == "__main__":
    unittest.main()
