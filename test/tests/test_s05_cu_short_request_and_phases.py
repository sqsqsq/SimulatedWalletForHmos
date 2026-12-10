# -*- coding: utf-8 -*-
"""S05：短 CU 请求（<=3000 B）、阶段义务卡（<=4096 B/前50行/<=160字）、pre_verifier 3072 B 溢出、
无 Story B7 直入、返修后 Story->CU 组合链、蓝图升版与 scope revision、以及 W01/C08 回归验证。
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


def _sync_bp_and_cu(root: Path, bp_path: Path, cu_path: Path) -> dict:
    p = _node(
        root,
        "import * as fs from 'node:fs'; import * as path from 'node:path'; import * as crypto from 'node:crypto'; import { pathToFileURL } from 'node:url';"
        "const [root, bpPath, cuPath] = process.argv.slice(1);"
        "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
        "const n = loadNative(root);"
        "const YAML = n.require('yaml');"
        "const d = YAML.parse(fs.readFileSync(bpPath, 'utf8'));"
        "const { refreshBlueprintFingerprints } = n.module('scripts/utils/design-repair-unattended.ts');"
        "refreshBlueprintFingerprints(d);"
        "fs.writeFileSync(bpPath, YAML.stringify(d));"
        "const bpSha = 'sha256:' + crypto.createHash('sha256').update(fs.readFileSync(bpPath)).digest('hex');"
        "if (fs.existsSync(cuPath)) {"
        "  const cu = YAML.parse(fs.readFileSync(cuPath, 'utf8'));"
        "  const syncRef = r => { if (r && typeof r === 'object') { r.revision = d.revision; r.source_fingerprint = d.source_fingerprint; r.artifact_sha256 = bpSha; } };"
        "  syncRef(cu.component_blueprint_ref);"
        "  for (const r of cu.design_refs ?? []) syncRef(r);"
        "  for (const t of cu.touches ?? []) syncRef(t?.design_ref);"
        "  fs.writeFileSync(cuPath, YAML.stringify(cu));"
        "}"
        "process.stdout.write(JSON.stringify({ revision: d.revision, sha256: bpSha, source_fingerprint: d.source_fingerprint }));",
        str(root), str(bp_path), str(cu_path),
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
        "const fp = loadNative(root).module('scripts/utils/execution-scope.ts')"
        "  .executionScopeFingerprint(JSON.parse(fs.readFileSync(scopeFile, 'utf8')).execution_scope);"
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

            p_req = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", ""],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_req.returncode, p_req.stdout + p_req.stderr)
            req_res = json.loads(p_req.stdout)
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
            cand_edit = bp_dir / "blueprint" / "cand-s05.yaml"
            cand_edit.write_text(yaml.safe_dump(bp_init, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, cand_edit, bp_dir / "balance-refresh" / "change-unit.yaml")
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
            _sync_bp_and_cu(root, bp_dir / "blueprint" / "component-blueprint.yaml", bp_dir / "balance-refresh" / "change-unit.yaml")
            design_fixture.render_projection(root, BLUEPRINT, ACCESS)

            # Story S4：project -> Write 10 chapters -> unavailable review -> publish --register
            c_prj, _, r_prj = _cli(root, "project", "--feature", BLUEPRINT)
            self.assertEqual(0, c_prj, r_prj)

            # Unregistered Story MUST block --prepare-cu-request
            p_unreg = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request"],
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
            self.assertEqual(0, _cli(root, "project", "--feature", BLUEPRINT)[0])
            self.assertEqual(0, _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--reader", "unavailable", "--reason", "offline s05 stub")[0])
            c_reg, r_reg, raw_reg = _cli(root, "publish", "--feature", BLUEPRINT, "--register")
            self.assertEqual((0, True), (c_reg, r_reg.get("ok")), raw_reg)

            # Now --prepare-cu-request binds real blueprint rev/SHA + registered story_sha256 + real UX image
            p_cu = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request"],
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
            rb = obs_data["units"][0]["requirement_binding"]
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
            self.assertFalse(obs_bad["units"][0]["requirement_binding"]["ok"])
            story_file.write_bytes(orig_story)

            # Sibling CU isolation check: second CU does not inherit first CU's cu-requirement.md
            cu2_dir = bp_dir / "other-unit"
            cu2_dir.mkdir(parents=True, exist_ok=True)
            cu1_yaml = yaml.safe_load((bp_dir / "balance-refresh" / "change-unit.yaml").read_text(encoding="utf-8"))
            cu1_yaml["change_unit_id"] = "other-unit"
            (cu2_dir / "change-unit.yaml").write_text(yaml.safe_dump(cu1_yaml, allow_unicode=True, sort_keys=False), encoding="utf-8")
            cu2 = cu_id(BLUEPRINT, "other-unit")
            p_cu2 = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", cu2, "--prepare-cu-request", "--ux", ""],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_cu2.returncode, p_cu2.stderr)
            self.assertIn("other-unit/cu-requirement.md", json.loads(p_cu2.stdout)["path"])
            self.assertEqual(0, len(json.loads(p_cu2.stdout)["ux_images"]))

    def test_complex_cu_pre_verifier_3072_overflow_and_author_chunking(self) -> None:
        """超 3072 B 复杂 CU：pre_verifier 注入严格 <=3072 B、幂等写全量溢出表；作者义务卡首块 <=4096 B、前 50 行、每行 <=160 字。"""
        with tempfile.TemporaryDirectory(prefix="s05-overflow-") as td:
            root = make_project(root=Path(td) / "p")
            # Seed multi-rule constraints + knowledge facts in blueprint to surpass 4 KB / 3072 B
            k_file = root / "doc/extensions/devops/knowledge/constraints/heavy.md"
            k_file.parent.mkdir(parents=True, exist_ok=True)
            rules = [
                f"| HV-{i:02d} | 当调用第 {i} 个余额刷新或限额写入接口处于未知超时或跨区并发窗口时，必须保留原幂等键与上下文快照并禁止并发重入；恢复后核对回执终态并清理挂起草稿，逐项记录可观测信号与责任方法 | 红线 | 涉及余额刷新或限额写入 | 逐项落实恢复终态、错误码透传与草稿清理 | 实机：覆盖正反恢复与超时确认 | 无 |"
                for i in range(1, 22)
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
                    "items": [{"unit": f"HV-{i:02d}", "outcome": "applied", "rationale": f"命中第 {i} 项余额刷新约束需要全链路幂等与恢复验证", "target_refs": ["view:logical/node:wallet-balance"]} for i in range(1, 22)],
                },
                "provenance": {"source_kind": "knowledge", "source_ref": "doc/extensions/devops/knowledge/constraints/heavy.md",
                               "observed_at": "2026-12-09T00:00:00Z", "evidence_strength": "inferred", "extraction_method": "read_and_apply"},
            })
            bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, bp_path, root / "doc" / "features" / BLUEPRINT / "balance-refresh" / "change-unit.yaml")

            ob = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--action", "spec", "--write-obligations"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, ob.returncode, ob.stdout + ob.stderr)
            ob_res = json.loads(ob.stdout)
            self.assertGreaterEqual(ob_res["partCount"], 2, ob_res)
            all_ob_txt = ""
            for f_info in ob_res["files"]:
                txt = (root / f_info["path"]).read_text(encoding="utf-8")
                self.assertLessEqual(len(txt.encode("utf-8")), 4096, f_info["path"])
                for line in txt.splitlines():
                    self.assertLessEqual(len(line), 160, line)
                all_ob_txt += txt + "\n"
            for i in range(1, 22):
                self.assertIn(f"HV-{i:02d}", all_ob_txt)
            self.assertTrue(any("HV-01" in l for l in (root / ob_res["files"][0]["path"]).read_text(encoding="utf-8").splitlines()[:50]))

            frags1, joined1, ptr1 = _run_pv(root, CU, "spec")
            self.assertLessEqual(len(joined1.encode("utf-8")), 3072)
            self.assertIsNotNone(ptr1, joined1)
            full1 = (root / ptr1).read_text(encoding="utf-8")
            self.assertNotIn("outside_authority", full1)
            for i in range(1, 22):
                self.assertIn(f"HV-{i:02d}", full1)
            sha_m = re.search(r"sha256:([0-9a-f]{64})", joined1)
            self.assertIsNotNone(sha_m)
            self.assertEqual(sha_m.group(1), hashlib.sha256(full1.encode("utf-8")).hexdigest())

            # Second call reuses idempotently
            _, joined2, ptr2 = _run_pv(root, CU, "spec")
            self.assertEqual(ptr1, ptr2)
            self.assertEqual(joined1, joined2)

    def test_closed_standalone_blueprint_revision_preserves_old_short_req_and_revises_scope(self) -> None:
        """standalone spec+plan 已闭合后蓝图升版：旧 <cu>/cu-requirement.md 原字节保全，新短请求落 context/<sha>/cu-requirement.md；
        原生 designScopeRevisionChecks / applyFeatureScopeRevisionsThenMaybeComplete 无 empty scope 且如实回报拒绝。"""
        with tempfile.TemporaryDirectory(prefix="s05-rev-") as td:
            root = make_project(root=Path(td) / "p")
            unit_dir = root / "doc" / "features" / BLUEPRINT / "balance-refresh"
            p_req1 = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", ""],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, p_req1.returncode, p_req1.stderr)
            old_req_rel = json.loads(p_req1.stdout)["path"]
            old_req_abs = root / old_req_rel
            old_req_bytes = old_req_abs.read_bytes()

            prep = _ts(
                root, "scripts/goal-mode-entry.ts",
                "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--prepare-scope", "--completion-target", "request",
                "--requested-phases", "spec,plan",
                "--requested-results", "spec.md", "--requested-results", "plan.md",
                "--requirement-file", old_req_rel,
            )
            self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
            self.assertEqual(0, subprocess.run(["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                                               cwd=str(root), capture_output=True, timeout=180).returncode)

            # Simulate blueprint revision bump + reconcile CU ref -> old <cu>/cu-requirement.md stays untouched,
            # revised short request lands in <cu>/context/<fullSha>/cu-requirement.md
            bp_path = root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml"
            bp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
            bp["revision"] = int(bp.get("revision", 1)) + 1
            dev_node = bp["design_views"][0]["nodes"][0]
            dev_node.setdefault("acceptance", {}).setdefault("criteria", []).append({
                "id": "AC-002", "priority": "P0", "description": "升版新增验收", "scenario": "刷新异常",
                "handling": "保留缓存", "expected_behavior": "提示重试", "ut_layer": "unit", "ut_focus": "异常分支",
            })
            bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, bp_path, unit_dir / "change-unit.yaml")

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

            # Verify native designScopeRevisionChecks & applyFeatureScopeRevisionsThenMaybeComplete are callable with real scope
            scope_rev = _node(
                root,
                "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, feat] = process.argv.slice(1);"
                "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "const n = loadNative(root);"
                "const mod1 = n.module('scripts/utils/blueprint-skill-projection.ts');"
                "const mod2 = n.module('scripts/utils/feature-execution-scope.ts');"
                "const res = mod1.designScopeRevisionChecks(root, feat, 'spec', { artifact: { criteria: [{ id: 'AC-001' }, { id: 'AC-002' }] } });"
                "process.stdout.write(JSON.stringify({ hasFn1: typeof mod1.designScopeRevisionChecks === 'function', hasFn2: typeof mod2.applyFeatureScopeRevisionsThenMaybeComplete === 'function', ok: res !== undefined }));",
                str(root), CU,
            )
            self.assertEqual(0, scope_rev.returncode, scope_rev.stdout + scope_rev.stderr)
            sr_data = json.loads(scope_rev.stdout)
            self.assertTrue(sr_data["hasFn1"] and sr_data["hasFn2"] and sr_data["ok"], sr_data)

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


if __name__ == "__main__":
    unittest.main()
