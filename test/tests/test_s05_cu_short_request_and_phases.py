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

            # R3 零 CU / 消费根直跑 check-change-unit.ts 校验（不再依赖消费根不存在的 npm run check:change-unit）
            chk_cu_cli = subprocess.run(
                ["npx", "ts-node", "framework/harness/scripts/check-change-unit.ts", "--project-root", ".", "--blueprint", BLUEPRINT, "--readiness", "--json"],
                cwd=str(root), shell=(os.name == "nt"), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
            )
            self.assertEqual(0, chk_cu_cli.returncode, chk_cu_cli.stdout + chk_cu_cli.stderr)
            self.assertIn(CU, chk_cu_cli.stdout)

            # R3 S6 原生 CU 推进全链：登记后直接进 S6（不再弹窗选 delivery-target，next --delivery 被拒）；
            # CU1 已冻结 plan -> next/dispatch 产出 harness-runner.ts；CU2 未冻结 -> 默认 feature+非空阶段，显式 --completion-target request --requested-phases plan 时按请求制备
            self.assertEqual(1, _cli(root, "next", "--delivery", "spec_plan", "--feature", BLUEPRINT)[0])
            c_s6, s6_1, raw_s6 = _cli(root, "next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", CU, "plan"), (c_s6, s6_1.get("stage"), s6_1.get("current_cu"), s6_1.get("current_phase")), raw_s6)
            self.assertNotIn("delivery-target", str(s6_1))
            self.assertIn("/story init 发起本单开发。", s6_1.get("card", ""))
            self.assertNotIn("0 CU", s6_1.get("card", ""))
            self.assertIn(CU, s6_1.get("card", ""))
            self.assertIn(cu2, s6_1.get("card", ""))
            self.assertIn("framework/harness/harness-runner.ts --phase plan", s6_1.get("next_public_command", ""))
            self.assertNotIn("--freeze-scope", s6_1.get("card", ""))
            c_d1, d1, raw_d1 = _cli(root, "dispatch", "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-only")
            self.assertEqual((0, "plan"), (c_d1, d1.get("phase")), raw_d1)
            self.assertIn("framework/harness/harness-runner.ts --phase plan", d1.get("next_public_command", ""))
            c_d2_def, d2_def, raw_d2_def = _cli(root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT, "--prepare-only")
            self.assertEqual(0, c_d2_def, raw_d2_def)
            def_cmd = d2_def.get("next_public_command", "")
            self.assertIn("--completion-target feature", def_cmd)
            self.assertIn("--requested-phases ", def_cmd)
            self.assertIn('--requested-results "', def_cmd)
            import shlex  # noqa: PLC0415
            def_tokens = shlex.split(def_cmd)
            def_results = [def_tokens[i + 1] for i, tok in enumerate(def_tokens) if tok == "--requested-results" and i + 1 < len(def_tokens)]
            self.assertTrue(def_results, def_cmd)
            for bare in ("spec", "plan", "coding", "review", "ut", "testing"):
                self.assertNotIn(bare, def_results, def_results)
            c_d2, d2, raw_d2 = _cli(root, "dispatch", "--feature", cu2, "--story-feature", BLUEPRINT, "--completion-target", "request", "--requested-phases", "plan", "--prepare-only")
            self.assertEqual((0, "plan"), (c_d2, d2.get("phase")), raw_d2)
            prep_cmd_cu2 = d2.get("next_public_command", "")
            self.assertIn("framework/harness/scripts/goal-mode-entry.ts --prepare-scope", prep_cmd_cu2)
            self.assertIn('--requested-results "contracts.yaml"', prep_cmd_cu2)
            self.assertNotIn('--requested-results "plan"', prep_cmd_cu2)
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
                # verifier PASS 后，next 精确转入 --sync-closure（不再猜测 --execute-verifier 或重复 harness）
                _, n_exec, raw_exec = _cli(root, "next", "--feature", BLUEPRINT)
                self.assertIn("harness-runner.ts --execute-verifier --phase plan", n_exec.get("next_public_command", ""), raw_exec)
                (root / summ_p["verifier_report"]).write_text(_stand_in_reply((root / vreq_p["prompt_path"]).read_text(encoding="utf-8"), vreq_p["subject_id"]), encoding="utf-8")
                _, n_close, raw_close = _cli(root, "next", "--feature", BLUEPRINT)
                self.assertIn("harness-runner.ts --sync-closure --phase plan", n_close.get("next_public_command", ""), raw_close)
                self.assertEqual(0, _ts(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", unit_fid, "--phase", "plan").returncode)
                cl_p = _ts(root, "harness-runner.ts", "--project-root", str(root), "--sync-closure", "--phase", "plan", "--feature", unit_fid)
                self.assertEqual(0, cl_p.returncode, cl_p.stdout[-1500:] + cl_p.stderr[-600:])

            # 闭合 CU1 -> next 自动推进到 CU2（dispatch）
            _complete_plan_for_cu(CU, "balance-refresh", "refreshBalance")
            c_after_cu1, s6_cu2_disp, raw_cu2_disp = _cli(root, "next", "--feature", BLUEPRINT)
            self.assertEqual((0, "S6", "dispatch", cu2), (c_after_cu1, s6_cu2_disp.get("stage"), s6_cu2_disp.get("next"), s6_cu2_disp.get("current_cu")), raw_cu2_disp)

            # 执行 CU2 --prepare-scope 写出 feature.yaml 后：next 与 dispatch 均转入 --freeze-scope，绝不死循环回 prepare
            import shlex  # noqa: PLC0415
            prep_tokens = shlex.split(prep_cmd_cu2)[3:]
            p_prep2 = _ts(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"), *prep_tokens)
            self.assertEqual(0, p_prep2.returncode, p_prep2.stdout + p_prep2.stderr)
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

            # R1：同一次产品产物与逐 CU 证据接正式观察（不依赖已退场的 delivery-target / authorized_outcome）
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

            # 空链复用显式 requested_results=[plan.md] 时若缺 plan/plan.md 签名闭环必须拦截；正常 plan 不强迫写 plan.md
            es_path = bp_dir / "other-unit" / "execution-scope.json"
            fy_path = bp_dir / "other-unit" / "feature.yaml"
            es_orig = es_path.read_bytes()
            fy_orig = fy_path.read_bytes() if fy_path.exists() else None
            try:
                es_path.unlink(missing_ok=True)
                fy_path.unlink(missing_ok=True)
                re_prep = _ts(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"), *prep_tokens)
                self.assertEqual(0, re_prep.returncode, re_prep.stdout + re_prep.stderr)
                ok_check = _node(
                    root,
                    "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                    "const [root, cu2] = process.argv.slice(1);"
                    "const fa = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                    "const n = fa.loadNative(root);"
                    "const { resolveWorkflowSpec } = n.module('workflow-loader.ts');"
                    "const { featureScopeCandidateFingerprint, resolveFeatureExecutionScope } = n.module('scripts/utils/feature-track.ts');"
                    "const { freezeFeatureExecutionScope } = n.module('scripts/utils/feature-execution-scope.ts');"
                    "const wf = resolveWorkflowSpec(n.root, { frameworkRoot: n.frameworkRoot });"
                    "const scope = resolveFeatureExecutionScope(n.root, cu2, wf, n.frameworkRoot);"
                    "const candidateFingerprint = featureScopeCandidateFingerprint(n.root, cu2);"
                    "freezeFeatureExecutionScope({ projectRoot: n.root, feature: cu2, scope, candidateFingerprint });"
                    "process.stdout.write(JSON.stringify(fa.verifyReusedScope(root, cu2)));",
                    str(root), cu2,
                )
                self.assertEqual(0, ok_check.returncode, ok_check.stderr)
                ok_doc = json.loads(ok_check.stdout)
                self.assertTrue(ok_doc["complete"], ok_doc)
                self.assertEqual([], ok_doc["phase_chain"], ok_doc)

                es_cur = json.loads(es_path.read_text(encoding="utf-8"))
                es_cur["execution_scope"]["requested_results"] = ["plan.md"]
                es_path.write_text(json.dumps(es_cur, ensure_ascii=False, indent=2), encoding="utf-8")
                bad_check = _node(
                    root,
                    "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                    "const [root, cu2] = process.argv.slice(1);"
                    "const fa = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                    "process.stdout.write(JSON.stringify(fa.verifyReusedScope(root, cu2)));",
                    str(root), cu2,
                )
                self.assertEqual(0, bad_check.returncode, bad_check.stderr)
                bad_doc = json.loads(bad_check.stdout)
                self.assertFalse(bad_doc["complete"], bad_doc)
                self.assertTrue(any("plan/plan.md" in r for r in bad_doc["reasons"]), bad_doc)
            finally:
                es_path.write_bytes(es_orig)
                if fy_orig is not None:
                    fy_path.write_bytes(fy_orig)
                else:
                    fy_path.unlink(missing_ok=True)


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


class S05R1Q2Q3AuthorAndAttributionTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境缺少 node")

    def test_r1_bare_b7_versioned_binding_r07_attribution_q2_ac_and_q3_author_guidance(self) -> None:
        """S07 联合复评 R1 + 整版评审 R07/Q2/Q3，全部从真实入口读回消费者实际拿到的东西：
        1) 裸原生 B7（签发前无 cu-requirement.md）：只读义务读法不写盘；公开 dispatch 在本状态可达的阶段返回的义务卡
           逐块点名本次返回的短请求路径，短请求不造 Story 身份；
        2) 同一独立 CU 再次签发（本次请求显式多给一张原型）走升版路径并保留原路径，裸原生读法仍认原生绑定原件；
        3) 物化 spec 投影后 --read-obligations / --write-obligations 指出绑定原件而非虚构路径，并完整送达原生 AC 的非空字段；
        4) 共享蓝图存在 AR/story.md 时，显式非 Story 需求与默认 dispatch 都不被劫持，显式 --story-feature 被拒；
        5) 缺 fidelity SSOT 时真实 spec 门禁点名负责者并给出可执行的 initializer；按它真实初始化后阶段闭环，
           实际作者提示里是当前原生需求路径与同一字节指纹；
        6) 同一外部绑定下两个 design_refs 不同的 CU：各自专属图 + 共享图按对象归属、不串图，--ux "" 不屏蔽、
           显式 --ux 去重叠加，只绑无写操作节点的 CU 零四态义务；Plan-only 与双稿两个冻结范围下，作者实际收到的
           requested_results 按请求区分，双稿时 Spec 作者被告知本阶段不在 phase_chain 但须先交付获准产物。"""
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

            dispatched: dict[str, dict] = {}
            for ph in ("spec", "plan", "review", "ut", "testing"):
                c_d, d_d, raw_d = _cli(root, "dispatch", "--feature", CU, "--phase", ph, "--requirement-file", REQUIREMENT, "--ux", "")
                self.assertEqual((0, True), (c_d, d_d.get("prepared")), raw_d)
                req_rel = d_d["cu_requirement"]["path"]
                self.assertLessEqual(d_d["cu_requirement"]["bytes"], 3000, d_d["cu_requirement"])
                req_txt = (root / req_rel).read_text(encoding="utf-8")
                self.assertIn("story_binding: none", req_txt)
                self.assertNotIn("story_sha256:", req_txt)
                self.assertIn("ux_prototypes: none", req_txt)
                self.assertIn("blueprint_revision:", req_txt)
                self.assertIn("ux_probe:", req_txt)
                for f_info in d_d["files"]:
                    card = (root / f_info["path"]).read_text(encoding="utf-8")
                    self.assertIn(f"- 必读原件：`{req_rel}`", card, f_info["path"])
                    self.assertLessEqual(len(card.encode("utf-8")), 4096, f_info["path"])
                    self.assertNotIn("outside_authority", card, f_info["path"])
                    for line in card.splitlines():
                        self.assertLessEqual(len(line), 160, line)
                    self.assertTrue(any("## 核心义务" in l for l in card.splitlines()[:50]), f_info["path"])
                dispatched[ph] = d_d

            # 2) 同一独立 CU 再次签发（显式多给一张原型）：走升版路径并保留原路径；裸原生读法仍认原生绑定原件，不被更新的版本劫持
            extra_png = f"doc/features/{BLUEPRINT}/ux-extra.png"
            (root / extra_png).write_bytes(PNG_1X1 + b"\n<!-- ux-extra -->")
            c_v, d_v, raw_v = _cli(root, "dispatch", "--feature", CU, "--phase", "spec", "--requirement-file", REQUIREMENT, "--ux", extra_png)
            self.assertEqual((0, True), (c_v, d_v.get("prepared")), raw_v)
            v_req = d_v["cu_requirement"]
            self.assertTrue(v_req.get("versioned"), v_req)
            self.assertEqual(dispatched["spec"]["cu_requirement"]["path"], v_req.get("preserved_path"), v_req)
            self.assertRegex(v_req["path"], rf"^doc/features/{BLUEPRINT}/balance-refresh/context/[0-9a-f]{{64}}/cu-requirement\.md$")
            self.assertIn(f"- 必读原件：`{v_req['path']}`", (root / d_v["files"][0]["path"]).read_text(encoding="utf-8"))
            ro1 = read_obligations("spec")
            self.assertEqual(0, ro1.returncode, ro1.stdout + ro1.stderr)
            ro1_text = json.loads(ro1.stdout)["text"]
            self.assertIn(f"- 必读原件：`{REQUIREMENT}`", ro1_text)
            self.assertNotIn(v_req["path"], ro1_text)

            # 3) 物化 spec 投影后：两种义务读法都指出绑定原件而非虚构路径，并完整送达原生 AC 的非空字段
            self.assertEqual(0, _ts(
                root, "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--phase", "spec",
            ).returncode)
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
            disp_req_txt = (root / disp_payload["cu_requirement"]["path"]).read_text(encoding="utf-8")
            self.assertIn("story_binding: none", disp_req_txt)
            self.assertIn(f"source_origin: {REQUIREMENT}", disp_req_txt)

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

            # 6) Q2：同一外部绑定下两个 design_refs 不同的 CU，UX 上下文按对象归属、显式覆盖去重叠加；Q3：作者实收按 requested_results 区分
            root3 = _private_project(Path(td) / "multi")
            bp3 = root3 / "doc" / "features" / BLUEPRINT
            inbox = bp3 / "inbox"
            (inbox / "RR").mkdir(parents=True, exist_ok=True)
            (inbox / "RR" / "prd.md").write_text("# 钱包双单元需求\n\n支持首页余额刷新与消费限额拦截。\n", encoding="utf-8")
            for idx, img_name in enumerate(("ux-cu1.png", "ux-cu2.png", "ux-shared.png", "ux-unused.png"), 1):
                (inbox / img_name).write_bytes(PNG_1X1 + f"\n<!-- {img_name}:{idx} -->".encode("ascii"))
            (bp3 / "ux-extra.png").write_bytes(PNG_1X1 + b"\n<!-- ux-extra -->")
            (inbox / ".classify.json").write_text(json.dumps({
                "RR/prd.md": "RR", "ux-cu1.png": "UX", "ux-cu2.png": "UX", "ux-shared.png": "UX", "ux-unused.png": "UX",
            }), encoding="utf-8")
            self.assertEqual(0, _cli(root3, "next", "--feature", BLUEPRINT)[0])
            self.assertEqual(0, _cli(root3, "import", "--feature", BLUEPRINT)[0])
            mat_doc = json.loads((bp3 / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
            by_src = {Path(it["source"].get("inbox_path") or it["source"]["path"]).name: it for it in mat_doc["items"]}
            unused_asset = by_src["ux-unused.png"]["assets"][0]["path"]
            self.assertEqual(1, _cli(root3, "import", "--feature", BLUEPRINT, "--caption-image", f"doc/features/{BLUEPRINT}/{unused_asset}", "--unused", "与本次双单元无关")[0])
            self.assertFalse(unused_asset in json.dumps(mat_doc.get("notes", {})))
            _, q1, _ = _cli(root3, "next", "--feature", BLUEPRINT)
            ans = bp3 / "AR" / "story-src" / "ans.json"
            ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
            self.assertEqual(0, _cli(root3, "decide", "--feature", BLUEPRINT, "--input", str(ans))[0])

            bp_path = bp3 / "blueprint" / "component-blueprint.yaml"
            items = design_fixture.handed_items(root3, BLUEPRINT, ACCESS)
            bp_doc = yaml.safe_load(design_fixture.consume_items(bp_path.read_text(encoding="utf-8"), items))
            bp_doc["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(root3, ACCESS)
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
            _sync_bp_and_cu(root3, bp_path, cu1_path, cu2_path, cu3_path)

            # 两个 CU 都省略 --ux，沿同一外部绑定从公开制备走到原生请求解析：各得专属 + 共享图，不串图
            cu2 = cu_id(BLUEPRINT, "limit-guard")
            c1, r1_doc, raw1 = _cli(root3, "dispatch", "--feature", CU, "--phase", "spec", "--requirement-file", REQUIREMENT)
            c2, r2_doc, raw2 = _cli(root3, "dispatch", "--feature", cu2, "--phase", "spec", "--requirement-file", REQUIREMENT)
            self.assertEqual((0, 0), (c1, c2), raw1 + raw2)
            d1, d2 = r1_doc["cu_requirement"], r2_doc["cu_requirement"]
            t1, t2 = (root3 / d1["path"]).read_text(encoding="utf-8"), (root3 / d2["path"]).read_text(encoding="utf-8")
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
            self.assertIn("首页卡片余额刷新", t1)
            self.assertIn("cache_balance", t1)
            self.assertNotIn("record_limit_block", t1)
            self.assertNotIn("AC-201", t1)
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

            # 空 --ux "" 不屏蔽已定归属；显式 --ux 去重叠加
            r2_empty = subprocess.run(
                ["node", str(root3 / KT), "--project-root", str(root3), "--feature", cu2, "--prepare-cu-request", "--requirement-file", REQUIREMENT, "--ux", ""],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, r2_empty.returncode, r2_empty.stderr)
            self.assertEqual(sorted(u2_paths), sorted(u["path"] for u in json.loads(r2_empty.stdout)["ux_images"]))
            extra_rel = f"doc/features/{BLUEPRINT}/ux-extra.png"
            r2_ext = subprocess.run(
                ["node", str(root3 / KT), "--project-root", str(root3), "--feature", cu2, "--prepare-cu-request", "--requirement-file", REQUIREMENT, "--ux", extra_rel],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, r2_ext.returncode, r2_ext.stdout + r2_ext.stderr)
            d2_ext = json.loads(r2_ext.stdout)
            self.assertEqual(3, len(d2_ext["ux_images"]), d2_ext["ux_images"])
            self.assertEqual(3, len({u["path"] for u in d2_ext["ux_images"]}), d2_ext["ux_images"])
            self.assertLessEqual(d2_ext["bytes"], 3000)

            # Q3：同一外部绑定下 Plan-only 与双稿两个冻结范围，作者实际收到的 phase_chain / requested_results 按请求区分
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
            dual_spec = subprocess.run(["node", str(root3 / KT), "--project-root", str(root3), "--feature", cu2, "--action", "spec", "--audience", "author"],
                                       cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(0, dual_spec.returncode, dual_spec.stderr)
            dual_front = dual_spec.stdout.split("## 2.", 1)[0]
            self.assertIn("`phase_chain`：`plan`；冻结请求 `requested_results`：`spec.md`、`plan.md`", dual_front)
            self.assertIn("本阶段（`spec`）不在 `phase_chain` 但须交付获准产物（`spec/spec.md`、`acceptance.yaml`）", dual_front)
            self.assertIn("- 请求产物：`spec/spec.md`、`acceptance.yaml`", dual_front)

            # R3: empty-refs-unit 支持无 --overwrite 的 plan 请求；准备前 dispatch 推导阶段与可核交付物（不含裸阶段名、不含 --freeze-scope），准备后转入 --freeze-scope
            cli_js = str(root3 / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs")
            disp_pre = subprocess.run(
                ["node", cli_js, "dispatch", "--feature", empty_cu_id, "--phase", "plan", "--requirement-file", REQUIREMENT, "--prepare-only", "--json"],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, disp_pre.returncode, disp_pre.stdout + disp_pre.stderr)
            disp_pre_doc = json.loads(disp_pre.stdout)
            pre_cmd = disp_pre_doc.get("next_public_command", "")
            self.assertIn("framework/harness/scripts/goal-mode-entry.ts", pre_cmd, disp_pre_doc)
            self.assertNotIn("--freeze-scope", pre_cmd, disp_pre_doc)
            self.assertIn('--requested-results "', pre_cmd, disp_pre_doc)
            sp_prep = _ts(
                root3, "scripts/goal-mode-entry.ts", "--project-root", str(root3), "--framework-root", str(root3 / "framework"),
                "--feature", empty_cu_id, "--prepare-scope", "--completion-target", "request", "--requested-phases", "plan",
                "--requested-results", "contracts.yaml", "--requirement-file", REQUIREMENT,
            )
            self.assertEqual(0, sp_prep.returncode, sp_prep.stdout + sp_prep.stderr)
            self.assertIn("design-context:candidate", sp_prep.stdout)
            disp_plan = subprocess.run(
                ["node", cli_js, "dispatch", "--feature", empty_cu_id, "--phase", "plan", "--requirement-file", REQUIREMENT, "--prepare-only", "--json"],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, disp_plan.returncode, disp_plan.stdout + disp_plan.stderr)
            disp_doc = json.loads(disp_plan.stdout)
            self.assertIn("knowledge-task.mjs", disp_doc.get("next_public_command", ""), disp_doc)
            self.assertIn("--freeze-scope", disp_doc.get("next_public_command", ""), disp_doc)
            self.assertNotIn("--prepare-scope", disp_doc.get("next_public_command", ""), disp_doc)
            # 独立路径传冲突 --requirement-file（R07 拒绝侧挂覆盖）及冲突 --requested-phases（候选授权不匹配）均阻断并拒绝继续冻结
            alt_req_rel = "doc/requirements/alt-rev.md"
            (root3 / alt_req_rel).write_text("# 冲突需求修订稿\n\n改了授权需求文件。\n", encoding="utf-8")
            disp_alt = subprocess.run(
                ["node", cli_js, "dispatch", "--feature", empty_cu_id, "--phase", "plan", "--requirement-file", alt_req_rel, "--prepare-only", "--json"],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, disp_alt.returncode, disp_alt.stdout + disp_alt.stderr)
            alt_doc = json.loads(disp_alt.stdout)
            self.assertFalse(alt_doc.get("ok"), alt_doc)
            self.assertIn("拒绝用侧挂材料", (alt_doc.get("error") or {}).get("observed", ""), alt_doc)
            disp_mismatch = subprocess.run(
                ["node", cli_js, "dispatch", "--feature", empty_cu_id, "--phase", "spec", "--requested-phases", "spec", "--requirement-file", REQUIREMENT, "--prepare-only", "--json"],
                cwd=str(root3), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertNotEqual(0, disp_mismatch.returncode, disp_mismatch.stdout + disp_mismatch.stderr)
            mismatch_doc = json.loads(disp_mismatch.stdout)
            self.assertTrue(mismatch_doc.get("blocked"), mismatch_doc)
            self.assertIsNone(mismatch_doc.get("next_public_command"), mismatch_doc)

    def test_s04_full_capture_multi_chunk_and_ux_behavior_merge(self) -> None:
        """S04：全量边界/非目标/9+来源进 detail 无前置切片与 3000B 硬拒；义务卡 >2 续块全枚举；resolveCuUxImages 忽略 notes/unused 并合并双操作动作。"""
        with tempfile.TemporaryDirectory(prefix="s05-s04cap-") as td:
            root = _private_project(Path(td) / "cap")
            bp_dir = root / "doc" / "features" / BLUEPRINT
            inbox = bp_dir / "inbox"
            (inbox / "RR").mkdir(parents=True, exist_ok=True)
            (inbox / "RR" / "prd.md").write_text("# 多来源全量捕获测试\n\n支持超限校验与多页操作。\n", encoding="utf-8")
            (inbox / "ui-shared.png").write_bytes(PNG_1X1 + b"\n<!-- ui-shared -->")
            (inbox / "ui-legacy-unused.png").write_bytes(PNG_1X1 + b"\n<!-- ui-legacy -->")
            cls_map = {"RR/prd.md": "RR", "ui-shared.png": "UX", "ui-legacy-unused.png": "UX"}
            for i in range(1, 10):
                fname = f"RR/extra-{i:02d}.md"
                (inbox / fname).write_text(f"# 补充来源 {i}\n\n第 {i} 份需求补充。\n", encoding="utf-8")
                cls_map[fname] = "RR"
            (inbox / ".classify.json").write_text(json.dumps(cls_map), encoding="utf-8")
            self.assertEqual(0, _cli(root, "next", "--feature", BLUEPRINT)[0])
            self.assertEqual(0, _cli(root, "import", "--feature", BLUEPRINT)[0])
            mat_path = bp_dir / "AR" / "story-src" / "materials.json"
            mat_doc = json.loads(mat_path.read_text(encoding="utf-8"))
            shared_it = next(it for it in mat_doc["items"] if Path(it["source"].get("inbox_path") or it["source"]["path"]).name == "ui-shared.png")
            legacy_it = next(it for it in mat_doc["items"] if Path(it["source"].get("inbox_path") or it["source"]["path"]).name == "ui-legacy-unused.png")
            # Even if stale unused/caption fields exist on disk, resolveCuUxImages ignores them completely
            shared_it["unused"] = "旧失效标记"
            shared_it["title"] = "旧标题不得当动作"
            mat_path.write_text(json.dumps(mat_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            _, q1, _ = _cli(root, "next", "--feature", BLUEPRINT)
            ans = bp_dir / "AR" / "story-src" / "ans.json"
            ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
            self.assertEqual(0, _cli(root, "decide", "--feature", BLUEPRINT, "--input", str(ans))[0])

            items = design_fixture.handed_items(root, BLUEPRINT, ACCESS)
            existing_srcs = {it.get("source_ref") for it in items}
            extra_wanted = [
                {"item_id": f"extra-{idx:02d}", "kind": "requirement", "source": it["reading"]["path"],
                 "authority": {"owner": "需求负责人", "formality": "formal_requirement"}}
                for idx, it in enumerate(mat_doc["items"], 1)
                if "extra-" in (it.get("source", {}).get("inbox_path") or "")
                and f"doc/features/{BLUEPRINT}/{it['reading']['path']}" not in existing_srcs
            ]
            if extra_wanted:
                extra_filled = design_fixture.fill_scope_items(bp_dir, root, extra_wanted)
                items.extend([{k: v for k, v in entry.items() if k != "authority"} for entry in extra_filled])
            bp_path = bp_dir / "blueprint" / "component-blueprint.yaml"
            bp_doc = yaml.safe_load(design_fixture.consume_items(bp_path.read_text(encoding="utf-8"), items))
            dev_view = next(v for v in bp_doc["design_views"] if v["view_id"] == "development")
            n1 = dev_view["nodes"][0]
            shared_ref = f"doc/features/{BLUEPRINT}/{shared_it['source']['path']}"
            n1["provenance"] = {**n1["provenance"], "source_ref": shared_ref}
            n1["responsibility"] = "入口卡片点击触发余额查询并展示实时金额，超过七十字的长行为描述必须完整保留不可截断"
            n2 = copy.deepcopy(n1)
            n2["node_id"] = "wallet-confirm-op"
            n2["name"] = "二次确认弹窗"
            n2["responsibility"] = "弹窗二次确认扣款并在结果未知时保留查询等待状态"
            n2["acceptance"] = {"criteria": [], "boundaries": []}
            dev_view["nodes"].append(n2)
            # Make boundary & non_goal exceed old 50/60 char caps and include 10+ sources
            n1.setdefault("acceptance", {"criteria": [], "boundaries": []}).setdefault("boundaries", []).append({
                "id": "BD-LONG-1", "priority": "P1", "scenario": "跨日切换边界",
                "boundary": "BOUNDARY_HEAD_" + ("长边界说明" * 16) + "_TAIL_PRESERVED_999",
                "handling": "按新自然日重新累计", "expected_behavior": "跨日后不沿用昨日已用额度",
                "ut_layer": "unit", "ut_focus": "cross-day reset",
            })
            bp_path.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            cu_yaml = bp_dir / "balance-refresh" / "change-unit.yaml"
            cu_obj = yaml.safe_load(cu_yaml.read_text(encoding="utf-8"))
            cu_obj["non_goals"] = ["NONGOAL_HEAD_" + ("长非目标约束" * 16) + "_NONGOAL_TAIL_888"]
            new_ref = copy.deepcopy(cu_obj["design_refs"][0])
            new_ref["target"] = {"kind": "node", "id": "wallet-confirm-op", "view_id": "development"}
            cu_obj["design_refs"].append(new_ref)
            cu_yaml.write_text(yaml.safe_dump(cu_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, bp_path, cu_yaml)

            # Force > 2 chunks of continuation in writeCuObligationCard by adding many long acceptance criteria onto frozen scope or direct contracts
            # First test prepareCuRequirement full capture & UX behavior merge + multi-ux without 3000B stop
            prep_p = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request", "--requirement-file", REQUIREMENT],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, prep_p.returncode, prep_p.stdout + prep_p.stderr)
            prep_res = json.loads(prep_p.stdout)
            detail_path = prep_res.get("detail_path")
            combined_txt = ((root / detail_path).read_text(encoding="utf-8") if detail_path else "") + "\n" + (root / prep_res["path"]).read_text(encoding="utf-8")
            self.assertIn("TAIL_PRESERVED_999", combined_txt)
            self.assertIn("NONGOAL_TAIL_888", combined_txt)
            self.assertIn("extra-09-v1.md", combined_txt)
            ux_imgs = prep_res.get("ux_images", [])
            self.assertTrue(any(shared_it["source"]["path"] in u["path"] for u in ux_imgs), ux_imgs)
            self.assertFalse(any(legacy_it["source"]["path"] in u["path"] for u in ux_imgs), ux_imgs)
            merged_beh = next(u["behavior"] for u in ux_imgs if shared_it["source"]["path"] in u["path"])
            self.assertIn("超过七十字的长行为描述必须完整保留不可截断", merged_beh)
            self.assertIn("弹窗二次确认扣款并在结果未知时保留查询等待状态", merged_beh)
            self.assertNotIn("旧标题不得当动作", merged_beh)

            # Enumerate >2 chunks without collapsing after chunk 2
            unit_dir = bp_dir / "balance-refresh"
            many_acs = [{"id": f"AC-MANY-{k:02d}", "priority": "P1",
                         "description": f"多续块全枚举验收第 {k:02d} 项：" + ("详细前置与可见反馈校验" * 8),
                         "expected_result": "按序保留全部枚举续块索引"} for k in range(1, 35)]
            (unit_dir / "acceptance.yaml").write_text(yaml.safe_dump({"criteria": many_acs, "boundaries": []}, allow_unicode=True, sort_keys=False), encoding="utf-8")
            card_p = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--write-obligations", "--action", "spec"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, card_p.returncode, card_p.stdout + card_p.stderr)
            card_res = json.loads(card_p.stdout)
            self.assertGreater(card_res["partCount"], 3, card_res)
            main_card_txt = (root / card_res["files"][0]["path"]).read_text(encoding="utf-8")
            for p_idx in range(2, card_res["partCount"] + 1):
                self.assertIn(f"-part{p_idx}.md", main_card_txt)

    def test_r10_s05_action_selector_deliverable_gates_and_multi_cu_priority(self) -> None:
        """R10 + S05 Step 1/2/5：
        1) dispatch 可重复 --requested-results 解析，无 6 阶段硬编码，空推导依据拒绝产出假命令，无 device_focus/UX 省略 testing；
        2) completion_target=feature 统一转入 --prepare-run 建 run 冻结（不含 --freeze-scope），request 保留 --freeze-scope；已有有效候选接续不覆盖；
        3) 空链/缺 manifest/outputs 漏录/summary 未闭合绝不进入 openable_artifacts 或 satisfied；
        4) 多 CU 混合阻断：A 受阻且 B 独立就绪时选 B 并保留 A 原因；B 依赖 A 时两者均受阻。"""
        import shlex  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s05-r10-") as td:
            root = _private_project(Path(td))
            bp_dir = root / "doc" / "features" / BLUEPRINT
            (bp_dir / "inbox" / "RR").mkdir(parents=True, exist_ok=True)
            (bp_dir / "inbox" / "RR" / "prd.md").write_text("# R10/S05 选择器验证\n\n验证推导、双路径与逐项交付校验。\n", encoding="utf-8")
            (bp_dir / "inbox" / ".classify.json").write_text(json.dumps({"RR/prd.md": "RR"}), encoding="utf-8")
            self.assertEqual(0, _cli(root, "next", "--feature", BLUEPRINT)[0])
            self.assertEqual(0, _cli(root, "import", "--feature", BLUEPRINT)[0])
            _, q1, _ = _cli(root, "next", "--feature", BLUEPRINT)
            ans = bp_dir / "AR" / "story-src" / "ans.json"
            ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认"}), encoding="utf-8")
            self.assertEqual(0, _cli(root, "decide", "--feature", BLUEPRINT, "--input", str(ans))[0])

            bp_path = bp_dir / "blueprint" / "component-blueprint.yaml"
            items = design_fixture.handed_items(root, BLUEPRINT, ACCESS)
            bp_doc = yaml.safe_load(design_fixture.consume_items(bp_path.read_text(encoding="utf-8"), items))
            bp_doc["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(root, ACCESS)
            # Put unit-only-node in development view without device_focus / UX so real phase derivation omits 'testing'
            dev_view = next(v for v in bp_doc["design_views"] if v["view_id"] == "development")
            unit_node = copy.deepcopy(dev_view["nodes"][0])
            unit_node["node_id"] = "unit-only-node"
            unit_node["responsibility"] = "后台本地持久化清理"
            unit_node["acceptance"] = {
                "criteria": [{"id": "AC-202", "priority": "P0", "description": "单元测试验证本地清理", "testable": True,
                              "verification_steps": ["执行单元测试"], "expected_result": "清理完成", "ut_layer": "unit", "ut_focus": "后台缓存清理校验"}],
                "boundaries": [],
            }
            dev_view["nodes"].append(unit_node)
            cand_edit = bp_dir / "blueprint" / "cand-r10.yaml"
            cand_edit.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

            cu_a_path = bp_dir / "balance-refresh" / "change-unit.yaml"
            cu_a_obj = yaml.safe_load(cu_a_path.read_text(encoding="utf-8"))

            cu_b_dir = bp_dir / "unit-only-cleanup"
            cu_b_dir.mkdir(parents=True, exist_ok=True)
            cu_b_obj = copy.deepcopy(cu_a_obj)
            cu_b_obj["change_unit_id"] = "unit-only-cleanup"
            cu_b_obj["priority"] = 2
            cu_b_obj["purpose"] = "无真机 UX 的纯后台单元清理"
            unit_ref = {**copy.deepcopy(cu_a_obj["touches"][0]["design_ref"]), "target": {"kind": "node", "view_id": "development", "id": "unit-only-node"}}
            cu_b_obj["design_refs"] = [unit_ref, *[r for r in cu_a_obj["design_refs"] if r.get("target", {}).get("id") != "wallet-main-module"]]
            cu_b_obj["touches"] = [{**copy.deepcopy(cu_a_obj["touches"][0]), "design_ref": copy.deepcopy(unit_ref)}]
            cu_b_obj["target_predicates"] = [{"predicate_id": "cleanup-done", "role": "behavior", "description": "后台清理完成", "provide_ids": ["balance-refresh-behavior"], "verification_refs": ["AC-202"]}]
            cu_b_path = cu_b_dir / "change-unit.yaml"
            cu_b_path.write_text(yaml.safe_dump(cu_b_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")

            # CU C depends on CU A (requires schema: {require_id, from_change_unit_id, provide_id})
            cu_c_dir = bp_dir / "dependent-on-a"
            cu_c_dir.mkdir(parents=True, exist_ok=True)
            cu_c_obj = copy.deepcopy(cu_b_obj)
            cu_c_obj["change_unit_id"] = "dependent-on-a"
            cu_c_obj["priority"] = 3
            cu_c_obj["purpose"] = "依赖 balance-refresh 的下游 CU"
            cu_c_obj["provides"] = [{"provide_id": "dependent-on-a-behavior", "description": "下游依赖单元行为"}]
            cu_c_obj["target_predicates"] = [{"predicate_id": "dep-done", "role": "behavior", "description": "下游完成", "provide_ids": ["dependent-on-a-behavior"], "verification_refs": ["AC-202"]}]
            cu_c_obj["requires"] = [{"require_id": "req-balance-refresh", "from_change_unit_id": "balance-refresh", "provide_id": "balance-refresh-behavior"}]
            cu_c_path = cu_c_dir / "change-unit.yaml"
            cu_c_path.write_text(yaml.safe_dump(cu_c_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")

            _sync_bp_and_cu(root, cand_edit, cu_a_path, cu_b_path, cu_c_path)
            # Standalone empty/un-derivable CU check (without polluting Story S3 blueprint admission)
            with tempfile.TemporaryDirectory(prefix="s05-r10-empty-") as td_emp:
                emp_root = _private_project(Path(td_emp))
                emp_bp_dir = emp_root / "doc" / "features" / BLUEPRINT
                emp_bp_path = emp_bp_dir / "blueprint" / "component-blueprint.yaml"
                emp_bp_doc = yaml.safe_load(emp_bp_path.read_text(encoding="utf-8"))
                emp_bp_doc.setdefault("discovery", {}).setdefault("inputs", {})["knowledge_context"] = design_fixture.knowledge_context(emp_root, ACCESS)
                emp_bp_path.write_text(yaml.safe_dump(emp_bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
                emp_cu_path = emp_bp_dir / "balance-refresh" / "change-unit.yaml"
                emp_cu_obj = yaml.safe_load(emp_cu_path.read_text(encoding="utf-8"))
                emp_cu_obj["purpose"] = ""
                emp_cu_obj["design_refs"] = []
                emp_cu_obj["touches"] = []
                emp_cu_obj["provides"] = []
                emp_cu_obj["target_predicates"] = []
                emp_cu_obj["verification_refs"] = []
                emp_cu_path.write_text(yaml.safe_dump(emp_cu_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")
                _sync_bp_and_cu(emp_root, emp_bp_path, emp_cu_path)
                c_emp, d_emp, raw_emp = _cli(emp_root, "dispatch", "--feature", CU, "--requirement-file", REQUIREMENT, "--prepare-only")
                self.assertNotEqual(0, c_emp, raw_emp)
                self.assertIsNone(d_emp.get("next_public_command"), raw_emp)
                self.assertTrue(d_emp.get("missing"), raw_emp)

            c_p, prep, r_p = _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--candidate", str(cand_edit), "--provider", "offline-r10-rev")
            self.assertEqual(0, c_p, r_p)
            rep = root / prep["reply"]
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in bp_doc["review_summary"]["questioning"]["items"]]}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            self.assertEqual(0, _cli(
                root, "review", "--feature", BLUEPRINT, "--receive", "--task", prep["task"],
                "--completion", json.dumps({"invocation": "inv-r10", "state": "completed"}),
                "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": hashlib.sha256(rep.read_bytes()).hexdigest(), "blocker_count": 0}),
                "--provider", "offline-r10-rev",
            )[0])
            c_adm_r10, _, r_adm_r10 = _cli(root, "review", "--feature", BLUEPRINT, "--admit", "--candidate", prep["candidate"])
            self.assertEqual(0, c_adm_r10, r_adm_r10)
            self.assertEqual(0, _cli(root, "project", "--feature", BLUEPRINT)[0])
            contract = json.loads((root / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json").read_text(encoding="utf-8"))
            sf = bp_dir / "AR" / "story.md"
            stxt = sf.read_text(encoding="utf-8")
            bmap = {
                "背景": "验证多 CU 与衍生阶段。", "术语": "CU 为施工单位。", "范围": "覆盖单元清理。",
                "业务方案": "执行后台清理。", "业务流程": "```mermaid\nflowchart TD\n  A[触发] --> B[清理]\n```",
                "功能说明": "仅清理过期缓存。", "异常与恢复": "异常保留记录。",
                "验收": "| 编号 | 条件 | 动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-202 | 后台 | 清理 | 清理完成 | 缓存清理 | 仓库 | WalletMain |",
                "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 契约 | 研发 | 对齐接口 |",
            }
            ap = stxt.index("<!-- story-build:chapter 10-appendix -->")
            chs = [f"<!-- story-build:chapter {c['id']} -->\n## {c['title']}\n\n{bmap[c['title']]}\n" for c in contract["chapters"] if c["id"] != "10-appendix"]
            mat_r10 = json.loads((bp_dir / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
            mat_rows_r10 = [
                f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 单元清理与刷新需求 |"
                for it in mat_r10["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
            ]
            tail = (
                stxt[ap:]
                .replace("<!-- 待写：附录 -->\n\n", "")
                .replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用余额查询接口。\n")
                .replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用本地缓存余额字段。\n")
                .replace("### 10.2 规约\n", "### 10.2 规约\n\n无新增激活规约义务。\n")
                .replace("### 10.3 埋点\n", "### 10.3 埋点\n\n不涉及新增埋点事件。\n")
                .replace("### 10.4 材料清单", "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows_r10]))
            )
            sf.write_text(f"# {BLUEPRINT} 多单元验证\n\n" + "\n".join(chs) + "\n" + tail, encoding="utf-8")
            self.assertEqual(0, _cli(root, "project", "--feature", BLUEPRINT)[0])
            self.assertEqual(0, _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--reader", "unavailable", "--reason", "offline stub")[0])
            c_reg_r10, r_reg_r10, raw_reg_r10 = _cli(root, "publish", "--feature", BLUEPRINT, "--register")
            self.assertEqual((0, True), (c_reg_r10, r_reg_r10.get("ok")), raw_reg_r10)

            cu_b = cu_id(BLUEPRINT, "unit-only-cleanup")
            cu_c = cu_id(BLUEPRINT, "dependent-on-a")

            # 1b) Unit-only CU derives ['spec','plan','coding','review','ut'] (omitting 'testing') and repeatable quoted results
            c_b, d_b, raw_b = _cli(root, "dispatch", "--feature", cu_b, "--story-feature", BLUEPRINT, "--prepare-only")
            self.assertEqual(0, c_b, raw_b)
            b_cmd = d_b.get("next_public_command", "")
            self.assertIn("--requested-phases spec,plan,coding,review,ut", b_cmd, b_cmd)
            self.assertNotIn(",testing", b_cmd, b_cmd)
            # Repeatable --requested-results parsing keeps multiple distinct values
            c_rep, d_rep, raw_rep = _cli(
                root, "dispatch", "--feature", cu_b, "--story-feature", BLUEPRINT,
                "--requested-phases", "spec,plan",
                "--requested-results", "acceptance.yaml", "--requested-results", "contracts.yaml",
                "--prepare-only",
            )
            self.assertEqual(0, c_rep, raw_rep)
            rep_toks = shlex.split(d_rep["next_public_command"])
            rep_vals = [rep_toks[i + 1] for i, t in enumerate(rep_toks) if t == "--requested-results" and i + 1 < len(rep_toks)]
            self.assertEqual(["acceptance.yaml", "contracts.yaml"], rep_vals)

            # 2) Prepare feature candidate for cu_b -> BOTH next & dispatch route to --prepare-run (zero --freeze-scope)
            b_prep_toks = shlex.split(b_cmd)[3:] + [
                "--impact-behavior-change", "false",
                "--impact-reason", "纯后台缓存清理，无用户可见界面变化",
                "--impact-basis", IMPACT_BASIS,
            ]
            p_b_prep = _ts(root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"), *b_prep_toks)
            self.assertEqual(0, p_b_prep.returncode, p_b_prep.stdout + p_b_prep.stderr)
            c_d_feat, d_feat, raw_d_feat = _cli(root, "dispatch", "--feature", cu_b, "--story-feature", BLUEPRINT, "--prepare-only")
            self.assertEqual(0, c_d_feat, raw_d_feat)
            self.assertIn("goal-mode-entry.ts --prepare-run --run-mode attended", d_feat.get("next_public_command", ""), raw_d_feat)
            self.assertNotIn("--freeze-scope", d_feat.get("next_public_command", ""), raw_d_feat)

            # 3) Multi-CU mixed state: A blocked (requirement modified after prepare-scope -> candidate mismatch/stale) + B ready -> next selects B while keeping A's reason
            wrong_alt = root / "doc/requirements/wrong-alt.md"
            wrong_alt.write_text("# 错需求\n\n触发阻断。\n", encoding="utf-8")
            self.assertEqual(0, _ts(
                root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                "--feature", CU, "--prepare-scope", "--completion-target", "feature",
                "--requested-phases", "plan", "--requested-results", "contracts.yaml",
                "--requirement-file", "doc/requirements/wrong-alt.md",
            ).returncode)
            wrong_alt.write_text("# 错需求\n\n准备后改写触发阻断。\n", encoding="utf-8")
            _, s_mix, raw_mix = _cli(root, "status", "--feature", BLUEPRINT)
            self.assertEqual(("action", "prepare-run", cu_b), (s_mix.get("outcome"), s_mix.get("next"), s_mix.get("current_cu")), raw_mix)
            blocked_ids = {b.get("feature_id"): b.get("reason", "") for b in (s_mix.get("blocked_cus") or [])}
            self.assertIn(CU, blocked_ids, raw_mix)
            self.assertIn(cu_c, blocked_ids, raw_mix)
            self.assertIn("balance-refresh", blocked_ids[cu_c], blocked_ids)

            # 4) verifyCuDeliverables rejects empty-chain / unclosed / incomplete-manifest deliverables;
            #    when cu_b becomes blocked too (fake unclosed deliverables), ALL CUs are blocked -> outcome='blocked'
            cu_b_dir.joinpath("feature.yaml").unlink(missing_ok=True)
            cu_b_dir.joinpath("scope-candidate.json").unlink(missing_ok=True)
            es_fake = {
                "schema_version": "1.0", "scope_source": "feature", "frozen_at": "2026-12-15T00:00:00Z",
                "candidate_fingerprint": "a" * 64, "policy_fingerprint": "b" * 64,
                "execution_scope": {
                    "schema_version": "1.0", "completion_target": "request",
                    "requested_results": ["contracts.yaml"], "phase_chain": [], "reused_phases": ["plan"],
                    "obligations": [], "unresolved": [], "policy_fingerprint": "b" * 64,
                }, "revisions": [],
            }
            (cu_b_dir / "execution-scope.json").write_text(json.dumps(es_fake), encoding="utf-8")
            (cu_b_dir / "contracts.yaml").write_text("schema_version: '1.0'\ncomponents: []\n", encoding="utf-8")
            (cu_b_dir / "plan" / "reports").mkdir(parents=True, exist_ok=True)
            (cu_b_dir / "plan" / "reports" / "summary.json").write_text(json.dumps({"verdict": "PASS", "closure_status": "open"}), encoding="utf-8")
            _, s_all_blk, raw_all_blk = _cli(root, "status", "--feature", BLUEPRINT)
            self.assertEqual("blocked", s_all_blk.get("outcome"), raw_all_blk)
            self.assertFalse(s_all_blk.get("openable_artifacts"), raw_all_blk)

    def test_r11_ux_scoping_version_anchors_missing_action_and_fidelity_parity(self) -> None:
        """R11：UX 原型版本绑定（不扫 history / it.id 不跨版本）、#anchor 区分、禁止 title/name/全局 facts 兜底、
        缺动作不造假返回 missing_action 缺口、非 OCR 扩展名诊断、同图多动作独立保留与 resolveRequirementReferenceImages 对齐。"""
        with tempfile.TemporaryDirectory(prefix="s05-r11-") as td:
            root = _private_project(Path(td))
            bp_dir = root / "doc" / "features" / BLUEPRINT
            inbox = bp_dir / "inbox"
            (inbox / "RR").mkdir(parents=True, exist_ok=True)
            (inbox / "RR" / "prd.md").write_text("# R11 UX 对齐测试\n\n验证版本、锚点、动作缺口与原生捕获一致。\n", encoding="utf-8")
            for name in ("ux-v1.png", "ux-noact.png", "ux-multi.png", "ux-other.png"):
                (inbox / name).write_bytes(PNG_1X1 + f"\n<!-- {name} -->".encode("ascii"))
            (bp_dir / "ux-legacy.gif").write_bytes(b"GIF89a\x01\x00\x01\x00\x00\x00\x00;")
            (bp_dir / "trunc (dir)" / "sub").mkdir(parents=True, exist_ok=True)
            (bp_dir / "trunc (dir)" / "sub" / "ux-in-dir.png").write_bytes(PNG_1X1 + b"\n<!-- draft -->")
            (inbox / ".classify.json").write_text(json.dumps({
                "RR/prd.md": "RR", "ux-v1.png": "UX", "ux-noact.png": "UX", "ux-multi.png": "UX", "ux-other.png": "UX",
            }), encoding="utf-8")
            self.assertEqual(0, _cli(root, "next", "--feature", BLUEPRINT)[0])
            self.assertEqual(0, _cli(root, "import", "--feature", BLUEPRINT)[0])

            # Add v2 update to ux-v1.png item so history holds v1 and active holds v2
            mat_p = bp_dir / "AR" / "story-src" / "materials.json"
            mat_d = json.loads(mat_p.read_text(encoding="utf-8"))
            v1_item = next(it for it in mat_d["items"] if Path(it["source"].get("inbox_path") or it["source"]["path"]).name == "ux-v1.png")
            v2_rel = "AR/UX/ux-v2-active.png"
            v2_bytes = PNG_1X1 + b"\n<!-- v2 -->"
            v2_sha = hashlib.sha256(v2_bytes).hexdigest()
            (bp_dir / v2_rel).parent.mkdir(parents=True, exist_ok=True)
            (bp_dir / v2_rel).write_bytes(v2_bytes)
            old_snapshot = copy.deepcopy(v1_item)
            old_snapshot.pop("history", None)
            v1_item["history"] = [old_snapshot]
            v1_item["version"] = 2
            v1_item["sha256"] = v2_sha
            v1_item["source"] = {"path": v2_rel, "inbox_path": "ux-v2-active.png", "sha256": v2_sha}
            v1_item["assets"] = [{"path": v2_rel, "kind": "image", "sha256": v2_sha}]
            noact_item = next(it for it in mat_d["items"] if Path(it["source"].get("inbox_path") or it["source"]["path"]).name == "ux-noact.png")
            multi_item = next(it for it in mat_d["items"] if Path(it["source"].get("inbox_path") or it["source"]["path"]).name == "ux-multi.png")
            other_item = next(it for it in mat_d["items"] if Path(it["source"].get("inbox_path") or it["source"]["path"]).name == "ux-other.png")
            mat_p.write_text(json.dumps(mat_d, ensure_ascii=False, indent=2), encoding="utf-8")

            _, q1, _ = _cli(root, "next", "--feature", BLUEPRINT)
            ans = bp_dir / "AR" / "story-src" / "ans.json"
            ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认"}), encoding="utf-8")
            self.assertEqual(0, _cli(root, "decide", "--feature", BLUEPRINT, "--input", str(ans))[0])

            bp_path = bp_dir / "blueprint" / "component-blueprint.yaml"
            items = design_fixture.handed_items(root, BLUEPRINT, ACCESS)
            bp_doc = yaml.safe_load(design_fixture.consume_items(bp_path.read_text(encoding="utf-8"), items))
            bp_doc["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(root, ACCESS)
            # Global discovery.facts referencing unrelated CU image & different anchor MUST NOT bleed
            bp_doc["discovery"]["facts"].append({
                "fact_id": "fact-other-cu", "subject": "OtherModule.Card", "value": "跨 CU 全局事实不得串入",
                "provenance": {**bp_doc["discovery"]["facts"][0]["provenance"], "source_ref": f"doc/features/{BLUEPRINT}/{other_item['source']['path']}"},
            })
            bp_doc["discovery"]["facts"].append({
                "fact_id": "fact-other-anchor", "subject": "OtherAnchor", "value": "不同锚点事实不得串入",
                "provenance": {**bp_doc["discovery"]["facts"][0]["provenance"], "source_ref": f"doc/features/{BLUEPRINT}/{noact_item['source']['path']}#other_panel"},
            })
            dev_view = next(v for v in bp_doc["design_views"] if v["view_id"] == "development")
            dev_nodes = dev_view["nodes"]
            n1 = dev_nodes[0]
            # N1: multi-occurrence #tab1
            n1["provenance"] = {**n1["provenance"], "source_ref": f"doc/features/{BLUEPRINT}/{multi_item['source']['path']}#tab1"}
            n1["responsibility"] = "点击首页余额卡片触发刷新"
            # N2: same multi image #modal2 with distinct behavior
            n2 = copy.deepcopy(n1)
            n2["node_id"] = "wallet-modal"
            n2["name"] = "二次弹窗标题不得作动作"
            n2["provenance"] = {**n1["provenance"], "source_ref": f"doc/features/{BLUEPRINT}/{multi_item['source']['path']}#modal2"}
            n2["responsibility"] = "弹窗确认后展示实时余额"
            n2["acceptance"] = {"criteria": [], "boundaries": []}
            # N3: versioned @v2 item id ref
            n3 = copy.deepcopy(n2)
            n3["node_id"] = "wallet-v2-node"
            n3["provenance"] = {**n1["provenance"], "source_ref": f"{v1_item['id']}@v2#hero"}
            n3["responsibility"] = "采用 v2 新图渲染首页卡片"
            # N4: missing action node (valid blueprint node schema with ONLY name/title, ZERO responsibility/user_action/behavior/summary/description!)
            n4 = copy.deepcopy(n2)
            for k in ("responsibility", "user_action", "behavior", "summary", "description"):
                n4.pop(k, None)
            n4["node_id"] = "wallet-no-action"
            n4["title"] = "仅有标题不是动作"
            n4["name"] = "仅有名称不是动作"
            n4["provenance"] = {**n1["provenance"], "source_ref": f"doc/features/{BLUEPRINT}/{noact_item['source']['path']}#btn"}
            dev_nodes.extend([n2, n3, n4])
            cand_r11 = bp_dir / "blueprint" / "cand-r11.yaml"
            cand_r11.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")

            cu_yaml = bp_dir / "balance-refresh" / "change-unit.yaml"
            cu_obj = yaml.safe_load(cu_yaml.read_text(encoding="utf-8"))
            base_ref = copy.deepcopy(cu_obj["touches"][0]["design_ref"])
            for nid in ("wallet-modal", "wallet-v2-node", "wallet-no-action"):
                cu_obj["design_refs"].append({**copy.deepcopy(base_ref), "target": {"kind": "node", "view_id": "development", "id": nid}})
            cu_yaml.write_text(yaml.safe_dump(cu_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")
            _sync_bp_and_cu(root, cand_r11, cu_yaml)
            c_p, prep_bp, r_p = _cli(root, "review", "--feature", BLUEPRINT, "--prepare", "--candidate", str(cand_r11), "--provider", "offline-r11-rev")
            self.assertEqual(0, c_p, r_p)
            rep = root / prep_bp["reply"]
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in bp_doc["review_summary"]["questioning"]["items"]]}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            self.assertEqual(0, _cli(
                root, "review", "--feature", BLUEPRINT, "--receive", "--task", prep_bp["task"],
                "--completion", json.dumps({"invocation": "inv-r11", "state": "completed"}),
                "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": hashlib.sha256(rep.read_bytes()).hexdigest(), "blocker_count": 0}),
                "--provider", "offline-r11-rev",
            )[0])
            c_adm, _, r_adm = _cli(root, "review", "--feature", BLUEPRINT, "--admit", "--candidate", prep_bp["candidate"])
            self.assertEqual(0, c_adm, r_adm)

            # Run prepareCuRequirement directly (with explicit .gif and clean images)
            prep = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", f"doc/features/{BLUEPRINT}/ux-legacy.gif"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
            res = json.loads(prep.stdout)
            req_txt = (root / res["path"]).read_text(encoding="utf-8")

            # Retired v1 and unrelated other CU images NEVER pulled
            ux_paths = [u["path"] for u in res["ux_images"]]
            self.assertTrue(any(v2_rel in p for p in ux_paths), ux_paths)
            self.assertFalse(any("ux-v1" in p for p in ux_paths), ux_paths)
            self.assertFalse(any("ux-other" in p for p in ux_paths), ux_paths)
            self.assertNotIn("ux-other", req_txt)

            # Same image two anchors/actions: 1 transport entry, both distinct actions preserved
            multi_entries = [u for u in res["ux_images"] if "ux-multi" in u["path"]]
            self.assertEqual(1, len(multi_entries), multi_entries)
            self.assertEqual(2, len(multi_entries[0]["actions"]), multi_entries[0])
            self.assertIn("点击首页余额卡片触发刷新", multi_entries[0]["actions"])
            self.assertIn("弹窗确认后展示实时余额", multi_entries[0]["actions"])

            # Missing action image NEVER invents fake/title/name text; emits missing_action gap
            noact_entry = next(u for u in res["ux_images"] if "ux-noact" in u["path"])
            self.assertTrue(noact_entry["missing_action"], noact_entry)
            self.assertEqual("", noact_entry["behavior"])
            self.assertNotIn("仅有标题不是动作", req_txt)
            self.assertNotIn("仅有名称不是动作", req_txt)
            self.assertNotIn("不同锚点事实不得串入", req_txt)
            self.assertTrue(any(g["kind"] == "missing_action" and "ux-noact" in g["path"] for g in res["ux_gaps"]), res["ux_gaps"])
            self.assertTrue(any(g["kind"] == "unsupported_extension" and ".gif" in g["ext"] for g in res["ux_gaps"]), res["ux_gaps"])

            # Parity check against Maison resolveRequirementReferenceImages (actual == expected, zero extra siblings)
            parity_p = _node(
                root,
                "import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                "const [root, cu, reqRel] = process.argv.slice(1);"
                "const fs = await import('node:fs');"
                "const fa = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                "const n = fa.loadNative(root);"
                "const { resolveRequirementReferenceImages } = n.module('scripts/utils/fidelity-shared.ts');"
                "const txt = fs.readFileSync(path.join(root, reqRel), 'utf8');"
                "process.stdout.write(JSON.stringify(resolveRequirementReferenceImages(n.root, cu, txt, { requirementSourceFiles: [] })));",
                str(root), CU, res["path"],
            )
            self.assertEqual(0, parity_p.returncode, parity_p.stderr)
            actual_rel = sorted(Path(p).resolve().relative_to(root.resolve()).as_posix() for p in json.loads(parity_p.stdout))
            expected_rel = sorted(u["path"] for u in res["ux_images"])
            self.assertEqual(expected_rel, actual_rel)
            self.assertEqual([], res["ux_parity"]["missing"], res["ux_parity"])
            self.assertEqual([], res["ux_parity"]["extra"], res["ux_parity"])

            # Boundary truncation hazard on directory with parens/spaces is surfaced in ux_parity.missing
            prep_trunc = subprocess.run(
                ["node", str(root / KT), "--project-root", str(root), "--feature", CU, "--prepare-cu-request",
                 "--requirement-file", REQUIREMENT, "--ux", f"doc/features/{BLUEPRINT}/trunc (dir)/sub/ux-in-dir.png"],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", timeout=180,
            )
            self.assertEqual(0, prep_trunc.returncode, prep_trunc.stdout + prep_trunc.stderr)
            trunc_res = json.loads(prep_trunc.stdout)
            self.assertTrue(any("ux-in-dir.png" in m for m in trunc_res["ux_parity"]["missing"]), trunc_res["ux_parity"])


if __name__ == "__main__":
    unittest.main()
