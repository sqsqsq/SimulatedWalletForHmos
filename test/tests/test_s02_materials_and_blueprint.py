# -*- coding: utf-8 -*-
"""S02 取材确认、写操作四态与 Maison 交互式蓝图质询/准入回归：
1) story-cli import（系统批次 + inbox 同名异目录 + DOCX/IMAGES/MEETING + 替换保留旧版 + 图片注记 + retire）与 docx-svg SVG 安检；
2) decide 人答门禁（严格 id/basis/reply、幂等重放、材料变动选择性重开保留旧答、status human_question）与 Maison materialization 校验；
3) 写操作四态 operation_outcomes（三类合法挂载、lite-json-schema 检查、冲突/重复/跨位置/验收矛盾拒收）；
4) Maison 3.1.0 交互式质询/准入与反馈信封（首轮全域、修订局部与全局回扩、候选防串换、blocker 拒收保旧 canonical/projection、通过发布刷新）。
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import design_fixture  # noqa: E402
from ext_workspace import DEV_EXT, link_framework  # noqa: E402

CLI = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
DOCX_SVG = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "docx-svg.py"
KA_SCHEMA = DEV_EXT / "base" / "skills" / "story" / "contracts" / "knowledge-application.schema.json"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _make_docx(dest: Path, paragraphs: list[str], *, image_name: str = "pic1.png") -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc_paras = "".join(
        f'<w:p><w:r><w:t>{p}</w:t></w:r></w:p>' for p in paragraphs
    )
    drawing = (
        '<w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>'
        if image_name else ""
    )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f'<w:body>{doc_paras}{drawing}</w:body></w:document>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + (f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/{image_name}"/>' if image_name else "")
        + "</Relationships>"
    )
    with zipfile.ZipFile(dest, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/_rels/document.xml.rels", rels_xml)
        if image_name:
            zf.writestr(f"word/media/{image_name}", PNG_1X1)


def _run_cli(root: Path, *args: str) -> tuple[int, dict]:
    p = subprocess.run(
        ["node", str(CLI), *args, "--project-root", str(root), "--json"],
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
    )
    try:
        return p.returncode, json.loads(p.stdout)
    except json.JSONDecodeError:
        return p.returncode, {"raw_stdout": p.stdout, "raw_stderr": p.stderr}


class S02MaterialsAndBlueprintTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("需要 node")
        self._tmp = tempfile.TemporaryDirectory(prefix="s02-test-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "framework.config.json").write_text(json.dumps({
            "schema_version": "2.0", "project_name": "WalletDemo",
            "project_profile": {"name": "hmos-app"},
            "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
        }, indent=2) + "\n", encoding="utf-8")
        link_framework(self.root)
        # Seed empty knowledge manifest + host manifest so framework-access/knowledge-application resolve cleanly
        for rel, body in (
            ("doc/extensions/manifest.yaml", 'schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n'),
            ("doc/extensions/devops/manifest.yaml", (DEV_EXT / "manifest.yaml").read_text(encoding="utf-8")),
            ("doc/extensions/devops/knowledge/manifest.yaml", "entries: []\n"),
        ):
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")

    def test_import_gate_decide_and_materialization_flow(self) -> None:
        fid = "AR90101"
        feat = self.root / "doc" / "features" / fid
        c1, d1 = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, True), (c1, d1["ok"]), d1)

        inbox = feat / "inbox"
        # System batch + same-name files in different directories + DOCX + IMAGES + MEETING + UX image
        batch = inbox / "fetch-1"
        batch.mkdir(parents=True, exist_ok=True)
        (batch / "RR-main.md").write_text("# 钱包限额需求\n\n支持设置日限额。\n", encoding="utf-8")
        (batch / ".receipt.json").write_text(json.dumps({
            "reqNo": fid, "parentNo": "SR1", "rrNo": "RR1", "fetchedAt": "2026-12-08T00:00:00Z",
            "items": [{"status": "fetched", "role": "RR", "ticket": "RR1", "name": "RR-main.md", "title": "产品需求"}],
        }, ensure_ascii=False), encoding="utf-8")
        for sub, txt in (("a", "来自 A 组补充。\n"), ("b", "来自 B 组补充。\n")):
            (inbox / sub).mkdir(parents=True, exist_ok=True)
            (inbox / sub / "note.md").write_text(txt, encoding="utf-8")
        _make_docx(inbox / "arch.docx", ["系统设计章节", "接口说明"])
        _make_docx(inbox / "shots.docx", ["仅图文档"], image_name="flow.png")
        _make_docx(inbox / "meeting1.docx", ["发言人A：限额上限保持 5000 元。"], image_name="board.png")
        (inbox / "ui.png").write_bytes(PNG_1X1)
        (inbox / ".classify.json").write_text(json.dumps({
            "a/note.md": "SR", "b/note.md": "SR", "arch.docx": "AR",
            "shots.docx": "IMAGES", "meeting1.docx": "MEETING", "ui.png": "UX",
        }, ensure_ascii=False), encoding="utf-8")

        c2, imp = _run_cli(self.root, "import", "--feature", fid)
        self.assertEqual((0, True), (c2, imp["ok"]), imp)
        self.assertIn("a/note.md", imp["imported"])
        self.assertIn("b/note.md", imp["imported"])
        self.assertIn("meeting1.docx", imp["imported"])
        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        self.assertEqual(1, mat["schema"])
        ids = {it["id"]: it for it in mat["items"]}
        self.assertIn("system:RR:RR1", ids)
        self.assertIn("local:a/note.md", ids)
        self.assertIn("local:b/note.md", ids)
        self.assertIsNone(ids["local:shots.docx"]["reading"])
        self.assertTrue(ids["local:shots.docx"]["assets"])

        # Preview & replacement keeps version history
        pv = subprocess.run([sys.executable, str(DOCX_SVG), "--preview", str(inbox / "arch.docx")], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, pv.returncode, pv.stderr)
        self.assertIn("系统设计章节", json.loads(pv.stdout)["text"])
        (inbox / "a" / "note.md").write_text("来自 A 组 v2 补充。\n", encoding="utf-8")
        c2b, imp2 = _run_cli(self.root, "import", "--feature", fid)
        self.assertEqual(0, c2b, imp2)
        mat2 = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        item_a = next(it for it in mat2["items"] if it["id"] == "local:a/note.md")
        self.assertEqual(2, item_a["version"])
        self.assertEqual(1, len(item_a["history"]))

        # Caption & unused & used & retire
        ui_asset = next(it["assets"][0]["path"] for it in mat2["items"] if it["id"] == "local:ui.png")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid, "--caption-image", f"doc/features/{fid}/{ui_asset}", "--caption", "主页面截图")[0])
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid, "--caption-image", f"doc/features/{fid}/{ui_asset}", "--unused", "本期仅做后端")[0])
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid, "--caption-image", f"doc/features/{fid}/{ui_asset}", "--used")[0])
        c_ret, ret = _run_cli(self.root, "import", "--feature", fid, "--retire", "b/note.md")
        self.assertEqual((0, True), (c_ret, ret["ok"]), ret)
        self.assertFalse((inbox / "b" / "note.md").exists())
        self.assertTrue((feat / ret["backup"]).is_file())

        # next triggers S2 human_question; status twice is readonly & consistent
        c3, nxt = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "wait", "human_question"), (c3, nxt.get("outcome"), nxt.get("kind")), nxt)
        snap = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())
        s1_code, s1 = _run_cli(self.root, "status", "--feature", fid)
        s2_code, s2 = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual((0, 0, s1, "human_question"), (s1_code, s2_code, s2, s1.get("kind")))
        self.assertEqual(snap, sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()))

        # decide strict validation + idempotent replay
        ans_path = feat / "AR" / "story-src" / "answer.json"
        ans_payload = {"id": s1["question"], "basis": s1["basis"], "choice": "confirm_scope", "reply": "确认按本批材料进入蓝图。"}
        ans_path.write_text(json.dumps(ans_payload, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))[0])
        c_rep, rep = _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))
        self.assertEqual((0, True), (c_rep, rep.get("idempotent")), rep)

        # Material change selectively reopens S2 while preserving answers[]
        (inbox / "a" / "note.md").write_text("来自 A 组 v3 补充。\n", encoding="utf-8")
        _run_cli(self.root, "import", "--feature", fid)
        _, reopened = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual(("S2", "decide"), (reopened["stage"], reopened["next"]), reopened)
        st_doc = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(1, len(st_doc["answers"]))
        # Reject stale basis decide
        c_stale, _ = _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))
        self.assertEqual(1, c_stale)
        # Re-confirm with latest basis
        _, nxt2 = _run_cli(self.root, "next", "--feature", fid)
        ans_payload["basis"] = nxt2["basis"]
        ans_path.write_text(json.dumps(ans_payload, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))[0])

        # Materialize scope validated by real Maison validateRequirementSourceMaterialization
        scope_file = feat / "scope.json"
        rr_reading = ids["system:RR:RR1"]["reading"]["path"]
        scope_file.write_text(json.dumps([
            {"item_id": "req-main", "kind": "requirement", "source": rr_reading,
             "authority": {"owner": "需求负责人", "formality": "formal_requirement"}},
        ], ensure_ascii=False), encoding="utf-8")
        c_sc, sc = _run_cli(self.root, "import", "--feature", fid, "--scope", str(scope_file), "--component", "WalletMain")
        self.assertEqual((0, True), (c_sc, sc["ok"]), sc)
        self.assertTrue((feat / "blueprint" / "requirement-source-materialization.json").is_file())

    def test_docx_svg_check_and_lite_json_schema_audit(self) -> None:
        # 1. Verify KA schema passes Maison auditSchemaSupport cleanly
        audit_js = (
            "import fs from 'node:fs'; import { pathToFileURL } from 'node:url';"
            "const { loadNative } = await import(process.argv[1]);"
            "const lite = loadNative(process.argv[2]).module('scripts/utils/lite-json-schema.ts');"
            "const schema = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));"
            "process.stdout.write(JSON.stringify(lite.auditSchemaSupport(schema)));"
        )
        p = subprocess.run(
            ["node", "--input-type=module", "-e", audit_js, ACCESS.resolve().as_uri(), str(self.root), str(KA_SCHEMA)],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        self.assertEqual([], json.loads(p.stdout), f"schema 含不支持的关键字: {p.stdout}")

        # 2. Verify docx-svg --check-svg positive and negative cases
        ar_fig = self.root / "doc" / "features" / "LOCAL-1" / "AR" / "figures"
        ar_fig.mkdir(parents=True, exist_ok=True)
        good_svg = ar_fig / "fig-1.svg"
        good_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"><rect width="10" height="10"/></svg>', encoding="utf-8")
        self.assertEqual(0, subprocess.run([sys.executable, str(DOCX_SVG), "--check-svg", str(good_svg), "--id", "fig-1"]).returncode)
        bad_svg = ar_fig / "bad.svg"
        bad_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 0 50"><image href="../../secret.png"/></svg>', encoding="utf-8")
        self.assertEqual(1, subprocess.run([sys.executable, str(DOCX_SVG), "--check-svg", str(bad_svg), "--id", "other"], capture_output=True).returncode)

    def _base_outcomes(self, op_id: str) -> list[dict]:
        return [{
            "operation_id": op_id,
            "source_refs": ["RR/prd.md#L1"],
            "authority_ref": "decision:balance-refresh-policy",
            "outcomes": [
                {"kind": "success", "applicability": "applies", "visible_result": "显示已保存", "allowed_actions": ["back"], "forbidden_actions": ["resubmit"], "recovery_owner": "wallet-service", "authority_source": "SR#L5"},
                {"kind": "rejected", "applicability": "applies", "visible_result": "提示拒绝原因", "allowed_actions": ["retry_edit"], "forbidden_actions": ["confirm_done"], "recovery_owner": "wallet-ui", "authority_source": "SR#L6"},
                {"kind": "partial_side_effect", "applicability": "not_applicable", "rationale": "单次原子提交无部分落盘"},
                {"kind": "unknown_timeout", "applicability": "applies", "visible_result": "提示结果待查询", "allowed_actions": ["query_original"], "forbidden_actions": ["submit_new"], "recovery_owner": "wallet-service", "authority_source": "SR#L7"},
            ],
        }]

    def test_operation_outcomes_three_owners_and_interactive_blueprint_admission(self) -> None:
        fid = "LOCAL-202"
        feat = self.root / "doc" / "features" / fid
        (feat / "inbox" / "RR").mkdir(parents=True, exist_ok=True)
        (feat / "inbox" / "RR" / "prd.md").write_text("# 产品需求\n\n支持修改限额与查询。\n", encoding="utf-8")
        (feat / "inbox" / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
        _run_cli(self.root, "next", "--feature", fid)
        _run_cli(self.root, "import", "--feature", fid)
        _, st = _run_cli(self.root, "next", "--feature", fid)
        ans = feat / "AR" / "story-src" / "ans.json"
        ans.write_text(json.dumps({"id": st["question"], "basis": st["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
        _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))

        # Install realistic blueprint via design_fixture and inject all 3 legal operation_outcomes owners
        canonical = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        bp = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        bp_out = copy.deepcopy(bp)
        bp_out["contracts"] = [{"contract_id": "ctr-limit", "operation_outcomes": self._base_outcomes("op-contract-save")}]
        rt_view = next(v for v in bp_out["design_views"] if v.get("view_id") == "runtime")
        rt_view["runtime_data_flows"] = [{"flow_id": "flow-save", "mutations": [{"mutation_id": "mut-1", "operation_outcomes": self._base_outcomes("op-flow-mutate")}]}]
        bp_out["decisions_and_gaps"]["decisions"].append({
            "decision_id": "dec-local-persist", "status": "decided_with_authority", "owner": "wallet-team",
            "target_ref": "view:logical/node:wallet-balance",
            "provenance": bp_out["provenance"], "verification_refs": ["verify:local-pref"],
            "operation_outcomes": self._base_outcomes("op-local-pref"),
        })
        canonical.write_text(yaml.safe_dump(bp_out, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_out, out_res = _run_cli(self.root, "check", "--feature", fid, "--outcomes")
        self.assertEqual((0, True, []), (c_out, out_res.get("ok"), out_res.get("problems")), out_res)

        # Negative cases for operation_outcomes (misplaced owner + allowed/forbidden overlap + non-node target_ref + acceptance contradiction)
        bad_bp2 = copy.deepcopy(bp_out)
        bad_bp2["design_views"][0]["operation_outcomes"] = self._base_outcomes("op-bad-place")
        bad_bp2["contracts"][0]["operation_outcomes"][0]["outcomes"][0]["allowed_actions"].append("resubmit")
        bad_bp2["decisions_and_gaps"]["decisions"][-1]["target_ref"] = "view:logical"
        dev_view = next(v for v in bad_bp2["design_views"] if v.get("view_id") == "development")
        dev_view["nodes"][0]["acceptance"]["criteria"][0].update({"operation_id": "op-flow-mutate", "outcome_kind": "unknown_timeout", "required_action": "submit_new"})
        canonical.write_text(yaml.safe_dump(bad_bp2, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_bad, bad_res = _run_cli(self.root, "check", "--feature", fid, "--outcomes")
        self.assertEqual(1, c_bad, bad_res)
        joined = "\n".join(bad_res["problems"])
        self.assertIn("非法挂载位置", joined)
        self.assertIn("resubmit", joined)
        self.assertIn("target_ref", joined)
        self.assertIn("submit_new", joined)

        # Restore valid Maison blueprint + projection for full interactive questioning & admission flow
        canonical.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        design_fixture.render_projection(self.root, fid, ACCESS)
        old_canon_bytes = canonical.read_bytes()
        proj_path = feat / "blueprint" / "component-blueprint.review.md"
        old_proj_bytes = proj_path.read_bytes()

        # Prepare first-round questioning
        c_p1, p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare")
        self.assertEqual((0, True), (c_p1, p1.get("ok")), p1)
        self.assertTrue((self.root / p1["review"]).is_file())
        self.assertTrue((self.root / p1["task"]).is_file())
        self.assertEqual(old_canon_bytes, canonical.read_bytes())
        self.assertEqual(old_proj_bytes, proj_path.read_bytes())

        # Helper to craft valid Maison questioning items from fixture items (keeping unchanged view evidence_refs & provenance)
        existing_by_ref = {it["scope_ref"]: it for it in bp["review_summary"]["questioning"]["items"]}

        def build_reply(scopes: list[str], blocker_first: bool = False) -> str:
            items = []
            for idx, ref in enumerate(scopes):
                base_it = copy.deepcopy(existing_by_ref[ref])
                base_it["disposition"] = "blocker" if (blocker_first and idx == 0) else "answered_with_evidence"
                items.append(base_it)
            return json.dumps({"items": items}, ensure_ascii=False, indent=2, default=lambda o: o.isoformat() if hasattr(o, "isoformat") else str(o))

        # Blocker rejection preserves old canonical & old official projection byte-for-byte
        reply_file = self.root / p1["reply"]
        blocker_txt = build_reply(p1["selected_scopes"], blocker_first=True)
        reply_file.write_text(blocker_txt, encoding="utf-8")
        r_sha = hashlib.sha256(reply_file.read_bytes()).hexdigest()
        receipt = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r_sha, "blocker_count": 1})
        comp = json.dumps({"invocation": "inv-1", "state": "completed"})
        c_r1, r1 = _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p1["task"], "--completion", comp, "--receipt", receipt, "--provider", "independent-reviewer")
        self.assertEqual((0, 1), (c_r1, r1.get("blocker_count")), r1)
        c_ad_fail, _ = _run_cli(self.root, "review", "--feature", fid, "--admit")
        self.assertEqual(1, c_ad_fail)
        self.assertEqual(old_canon_bytes, canonical.read_bytes())
        self.assertEqual(old_proj_bytes, proj_path.read_bytes())

        # Swapped candidate file rejection preserves old canonical
        cand_backup = (self.root / p1["candidate"]).read_bytes()
        (self.root / p1["candidate"]).write_bytes(cand_backup + b"\n# tampered\n")
        c_swap, _ = _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p1["task"], "--completion", comp, "--receipt", receipt, "--provider", "independent-reviewer")
        self.assertEqual(1, c_swap)
        (self.root / p1["candidate"]).write_bytes(cand_backup)

        # Pass round -> admit & publish refreshes canonical revision + official projection
        pass_txt = build_reply(p1["selected_scopes"], blocker_first=False)
        reply_file.write_text(pass_txt, encoding="utf-8")
        r2_sha = hashlib.sha256(reply_file.read_bytes()).hexdigest()
        receipt2 = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r2_sha, "blocker_count": 0})
        c_r2, r2 = _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p1["task"], "--completion", comp, "--receipt", receipt2, "--provider", "independent-reviewer")
        self.assertEqual((0, 0), (c_r2, r2.get("blocker_count")), r2)
        cand_ready = feat / "blueprint" / "cand-ready.yaml"
        bp_ready = copy.deepcopy(bp)
        bp_ready["review_summary"] = {**(bp_ready.get("review_summary") or {}), "questioning": r2["questioning"]}
        cand_ready.write_text(yaml.safe_dump(bp_ready, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_adm, adm = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", str(cand_ready))
        self.assertEqual((0, True), (c_adm, adm.get("ok")), adm)
        self.assertEqual("pass", adm["admission"]["status"])
        self.assertNotEqual(old_canon_bytes, canonical.read_bytes())

        # Feedback envelope validation (positive + stale revision rejection)
        fb_good = feat / "fb-good.json"
        fb_good.write_text(json.dumps([{"feedback_id": "fb-1", "kind": "opinion", "target_ref": "view:logical/node:wallet-balance", "body": "建议保留现行说明"}], ensure_ascii=False), encoding="utf-8")
        c_fb, fb = _run_cli(self.root, "review", "--feature", fid, "--feedback", str(fb_good))
        self.assertEqual((0, True), (c_fb, fb.get("ok")), fb)
        fb_stale = feat / "fb-stale.json"
        fb_stale.write_text(json.dumps([{"feedback_id": "fb-2", "kind": "opinion", "source_revision": 999, "target_ref": "view:logical/node:wallet-balance", "body": "过期反馈"}], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(1, _run_cli(self.root, "review", "--feature", fid, "--feedback", str(fb_stale))[0])

        # Incremental prepare vs global prepare using real selectQuestioningScopes
        bp_r1 = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        bp_local = copy.deepcopy(bp_r1)
        next(v for v in bp_local["design_views"] if v["view_id"] == "development")["nodes"][0]["target_state"] = "refresh trigger v2"
        cand_local = feat / "blueprint" / "cand-local.yaml"
        cand_local.write_text(yaml.safe_dump(bp_local, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_inc, p_inc = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_local), "--before", str(canonical), "--previous-reply", str(reply_file))
        self.assertEqual(0, c_inc, p_inc)
        self.assertLess(len(p_inc["selected_scopes"]), len(p1["selected_scopes"]))

        bp_global = copy.deepcopy(bp_r1)
        bp_global["discovery"]["facts"][0]["value"] = "全局职责调整"
        cand_global = feat / "blueprint" / "cand-global.yaml"
        cand_global.write_text(yaml.safe_dump(bp_global, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_glob, p_glob = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_global), "--before", str(canonical), "--previous-reply", str(reply_file), "--full")
        self.assertEqual(0, c_glob, p_glob)
        self.assertEqual(len(p1["selected_scopes"]), len(p_glob["selected_scopes"]))


if __name__ == "__main__":
    unittest.main()
