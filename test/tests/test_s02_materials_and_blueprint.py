# -*- coding: utf-8 -*-
"""S02 第 01 批（R1–R7）全链回归与证据导出：
- R1 同候选派单/收件/准入与 status/next 联动（正常、无收件、错候选、过期回件、blocker、同件幂等重试）；
- R2 已绑定 CU 的原生锁、锁忙保旧、可承接升版、依法需重开 skipped/pending 与锁释放；
- R3 系统单/本地单当轮人答与材料推进（未签发拒收、补件等待、换版重问、确认与走出 S2）；
- R4 异目录同名会议 .docx 独立追溯、单路径换版保留历史与原字节幂等；
- R5 派审进行中的公共命令路由与不重派并入 rc.8 R1 节点，不再单独建场；
- R6 三类写操作四态（完整外部契约、runtime_data_flows mutation、本端持久化决策）全程不换原稿过 Maison 原生校验与准入；
- R7 独立读者 task.md 首读顺序、采用原件、有效人答定位、显式 --provider 与历史回件绑定。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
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
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _export_evidence(name: str, payload: dict) -> None:
    if os.environ.get("STORY_EXPORT_REWORK_EVIDENCE") != "1":
        return
    out_dir = REPO_ROOT / "output" / "evidence" / "2.0.9-b01-rework"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{name}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _make_docx(dest: Path, paragraphs: list[str], *, image_name: str = "pic1.png") -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc_paras = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    drawing = '<w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>' if image_name else ""
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f"<w:body>{doc_paras}{drawing}</w:body></w:document>"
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


def _run_cli(root: Path, *args: str, env: dict | None = None) -> tuple[int, dict]:
    p = subprocess.run(
        ["node", str(CLI), *args, "--project-root", str(root), "--json"],
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, env=env,
    )
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
    try:
        return p.returncode, json.loads(lines[-1] if lines else p.stdout)
    except json.JSONDecodeError:
        return p.returncode, {"raw_stdout": p.stdout, "raw_stderr": p.stderr}


def _run_node(root: Path, script: str, *argv: str) -> dict:
    p = subprocess.run(
        ["node", "--input-type=module", "-e", script, *argv],
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    if p.returncode != 0:
        raise RuntimeError(f"node failed ({p.returncode}): {p.stdout}\n{p.stderr}")
    return json.loads(p.stdout)


def _dump_yaml(obj: object) -> str:
    return yaml.safe_dump(obj, allow_unicode=True, sort_keys=False)


def _json_default(o: object) -> str:
    return o.isoformat() if hasattr(o, "isoformat") else str(o)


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
        for rel, body in (
            ("doc/extensions/manifest.yaml", 'schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n'),
            ("doc/extensions/devops/manifest.yaml", (DEV_EXT / "manifest.yaml").read_text(encoding="utf-8")),
            ("doc/extensions/devops/knowledge/manifest.yaml", "entries: []\n"),
        ):
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")

    def _confirm_local(self, fid: str, files: dict[str, tuple[str, str]]) -> dict:
        feat = self.root / "doc" / "features" / fid
        inbox = feat / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        classify = {}
        for rel, (body, cls) in files.items():
            (inbox / rel).parent.mkdir(parents=True, exist_ok=True)
            (inbox / rel).write_text(body, encoding="utf-8")
            classify[rel] = cls
        (inbox / ".classify.json").write_text(json.dumps(classify, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        c_imp, imp = _run_cli(self.root, "import", "--feature", fid)
        self.assertEqual((0, True), (c_imp, imp.get("ok")), imp)
        c_q, nxt = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "human_question"), (c_q, nxt.get("kind")), nxt)
        ans = feat / "AR" / "story-src" / "ans.json"
        ans.write_text(json.dumps({"id": nxt["question"], "basis": nxt["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
        c_dec, dec = _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))
        self.assertEqual((0, True), (c_dec, dec.get("ok")), dec)
        return nxt

    def _build_reply(self, bp: dict, scopes: list[str], *, blocker_first: bool = False) -> str:
        existing = {it["scope_ref"]: it for it in bp["review_summary"]["questioning"]["items"]}
        items = []
        for idx, ref in enumerate(scopes):
            if ref in existing:
                row = copy.deepcopy(existing[ref])
                row["disposition"] = "blocker" if (blocker_first and idx == 0) else "answered_with_evidence"
                items.append(row)
            else:
                kind = ref.split(":", 1)[0]
                items.append({
                    "question_id": f"q-{kind}-{idx + 1}", "scope_kind": kind, "scope_ref": ref,
                    "frontier_fingerprint": f"ff-{ref}", "owner": "architecture-owner",
                    "disposition": "blocker" if (blocker_first and idx == 0) else "answered_with_evidence",
                    "question": f"核对 {ref} 是否闭环？", "answer": f"已按原件与当前设计核实 {ref}。",
                    "evidence_refs": [bp["provenance"]["source_ref"], "02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets"],
                    "verification_refs": [f"verify:{ref}"],
                    "provenance": copy.deepcopy(bp["review_summary"]["questioning"]["items"][0]["provenance"]),
                })
        return json.dumps({"items": items}, ensure_ascii=False, indent=2, default=_json_default)

    def _base_outcomes(self, op_id: str, authority_ref: str = "decision:balance-refresh-policy") -> list[dict]:
        return [{
            "operation_id": op_id,
            "source_refs": ["doc/requirements/wallet-balance-refresh.md#REQ-WALLET-BALANCE-REFRESH"],
            "authority_ref": authority_ref,
            "outcomes": [
                {"kind": "success", "applicability": "applies", "visible_result": "显示已保存", "allowed_actions": ["back"], "forbidden_actions": ["resubmit"], "recovery_owner": "wallet-service", "authority_source": "SR#L5"},
                {"kind": "rejected", "applicability": "applies", "visible_result": "提示拒绝原因", "allowed_actions": ["retry_edit"], "forbidden_actions": ["confirm_done"], "recovery_owner": "wallet-ui", "authority_source": "SR#L6"},
                {"kind": "partial_side_effect", "applicability": "not_applicable", "rationale": "单次原子提交无部分落盘"},
                {"kind": "unknown_timeout", "applicability": "applies", "visible_result": "提示结果待查询", "allowed_actions": ["query_original"], "forbidden_actions": ["submit_new"], "recovery_owner": "wallet-service", "authority_source": "SR#L7"},
            ],
        }]

    def test_import_gate_decide_and_materialization_flow(self) -> None:
        fid = "AR90101"
        feat = self.root / "doc" / "features" / fid
        c1, d1 = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, True), (c1, d1["ok"]), d1)
        inbox = feat / "inbox"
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
        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        ids = {it["id"]: it for it in mat["items"]}
        self.assertIn("system:RR:RR1", ids)
        self.assertIn("local:a/note.md", ids)
        self.assertIn("meeting:meeting1.docx", ids)

        pv = subprocess.run([sys.executable, str(DOCX_SVG), "--preview", str(inbox / "arch.docx")], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, pv.returncode, pv.stderr)
        (inbox / "a" / "note.md").write_text("来自 A 组 v2 补充。\n", encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])

        ui_asset = next(it["assets"][0]["path"] for it in mat["items"] if it["id"] == "local:ui.png")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid, "--caption-image", f"doc/features/{fid}/{ui_asset}", "--caption", "主页面截图")[0])
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid, "--caption-image", f"doc/features/{fid}/{ui_asset}", "--unused", "本期仅做后端")[0])
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid, "--caption-image", f"doc/features/{fid}/{ui_asset}", "--used")[0])
        c_ret, ret = _run_cli(self.root, "import", "--feature", fid, "--retire", "b/note.md")
        self.assertEqual((0, True), (c_ret, ret["ok"]), ret)

        c3, nxt = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "wait", "human_question"), (c3, nxt.get("outcome"), nxt.get("kind")), nxt)
        s1_code, s1 = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual(0, s1_code)
        ans_path = feat / "AR" / "story-src" / "answer.json"
        ans_payload = {"id": s1["question"], "basis": s1["basis"], "choice": "confirm_scope", "reply": "确认按本批材料进入蓝图。"}
        ans_path.write_text(json.dumps(ans_payload, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))[0])
        self.assertEqual((0, True), _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))[::1][:1] + (_run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))[1].get("idempotent"),))

        # Per 07-材料入口与异常保护核查: once initial confirmation is done, ordinary init re-import does NOT reopen S2 material gate
        (inbox / "a" / "note.md").write_text("来自 A 组 v3 补充。\n", encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_imp = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "import --scope"), (after_imp["stage"], after_imp["next"]), after_imp)

        scope_file = feat / "scope.json"
        scope_file.write_text(json.dumps([
            {"item_id": "req-main", "kind": "requirement", "source": ids["system:RR:RR1"]["reading"]["path"],
             "authority": {"owner": "需求负责人", "formality": "formal_requirement"}},
        ], ensure_ascii=False), encoding="utf-8")
        c_sc, sc = _run_cli(self.root, "import", "--feature", fid, "--scope", str(scope_file), "--component", "WalletMain")
        self.assertEqual((0, True), (c_sc, sc["ok"]), sc)
        self.assertTrue((feat / "blueprint" / "requirement-source-materialization.json").is_file())

    def test_r1_and_r7_same_candidate_admission_and_reader_task(self) -> None:
        """R1 + R7：同名材料 + 换版人答进入 task.md；同一派单候选禁止手改 YAML，拦截无收件/错候选/过期回件/blocker，成功发布含 review_original 且重试幂等。"""
        fid = "LOCAL-R1R7"
        feat = self.root / "doc" / "features" / fid
        inbox = feat / "inbox"
        (inbox / "team-a").mkdir(parents=True, exist_ok=True)
        (inbox / "team-b").mkdir(parents=True, exist_ok=True)
        (inbox / "team-a" / "spec.md").write_text("# A组限额规约\n\n单笔限额 5000。\n", encoding="utf-8")
        (inbox / "team-b" / "spec.md").write_text("# B组限额规约\n\n日累计限额 20000。\n", encoding="utf-8")
        (inbox / "RR").mkdir(parents=True, exist_ok=True)
        (inbox / "RR" / "prd.md").write_text("# 产品需求\n\n支持设置余额限额。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text('{"RR/prd.md":"RR","team-a/spec.md":"SR","team-b/spec.md":"SR"}', encoding="utf-8")

        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, q1 = _run_cli(self.root, "next", "--feature", fid)
        # First reply requests supplement, then second reply confirms after updated material
        a1 = feat / "AR" / "story-src" / "a1.json"
        a1.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "supplied", "reply": "先补充 A 组限额修订版。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(a1))[0])
        (inbox / "team-a" / "spec.md").write_text("# A组限额规约 v2\n\n单笔限额 8000。\n", encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, q2 = _run_cli(self.root, "next", "--feature", fid)
        a2 = feat / "AR" / "story-src" / "a2.json"
        a2.write_text(json.dumps({"id": q2["question"], "basis": q2["basis"], "choice": "confirm_scope", "reply": "按 v2 确认全部来源，冻结范围。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(a2))[0])

        canonical = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        bp = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        proj = feat / "blueprint" / "component-blueprint.review.md"
        old_c_sha, old_p_sha = _sha(canonical), _sha(proj)

        # R1.a: Reject direct admit when no prepare/receive occurred
        c_no_prep, no_prep = _run_cli(self.root, "review", "--feature", fid, "--admit")
        self.assertEqual(1, c_no_prep, no_prep)
        self.assertEqual((old_c_sha, old_p_sha), (_sha(canonical), _sha(proj)))

        # Prepare Round 1 using canonical candidate; inspect R7 task.md locators
        c_p1, p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "offline-test-reviewer-stub-r1")
        self.assertEqual((0, 1), (c_p1, p1["round_id"]), p1)
        task1_path = self.root / p1["task"]
        task1_txt = task1_path.read_text(encoding="utf-8")
        self.assertNotIn("问答状态真源", task1_txt)
        self.assertIn("## 首读与定向回查顺序", task1_txt)
        self.assertIn("## 本轮采用原件清单", task1_txt)
        self.assertIn("## 本轮有效人答与变更定位", task1_txt)
        self.assertIn("team-a/spec.md", task1_txt)
        self.assertIn("team-b/spec.md", task1_txt)
        self.assertIn("【当前有效】 `materials-2`", task1_txt)
        self.assertIn("【历史已替换】 `materials-1`", task1_txt)

        # R1.b: Reject --admit before --receive; --reader task in S3 still routes to blueprint questioning (reuses p1)
        c_rtask, rtask = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--provider", "offline-test-reviewer-stub-r1")
        self.assertEqual((0, True, p1["task"]), (c_rtask, rtask.get("reused"), rtask.get("task")), rtask)
        c_no_rec, no_rec = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p1["candidate"])
        self.assertEqual(1, c_no_rec, no_rec)
        self.assertEqual("S3", _run_cli(self.root, "status", "--feature", fid)[1]["stage"])

        # R7: Reject --receive without explicit --provider
        reply1 = self.root / p1["reply"]
        reply1.write_text(self._build_reply(bp, p1["selected_scopes"], blocker_first=True), encoding="utf-8")
        r1_sha = _sha(reply1)
        rec1 = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r1_sha, "blocker_count": 1})
        comp1 = json.dumps({"invocation": "inv-r1", "state": "completed"})
        c_noprov, noprov = _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p1["task"], "--completion", comp1, "--receipt", rec1)
        self.assertEqual(1, c_noprov, noprov)

        # Receive Round 1 blocker -> --admit MUST refuse & keep old canonical + projection + stage S3
        c_r1, r1 = _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p1["task"], "--completion", comp1, "--receipt", rec1, "--provider", "offline-test-reviewer-stub-r1")
        self.assertEqual((0, 1), (c_r1, r1["blocker_count"]), r1)
        c_blk, blk = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p1["candidate"])
        self.assertEqual(1, c_blk, blk)
        self.assertEqual((old_c_sha, old_p_sha), (_sha(canonical), _sha(proj)))
        self.assertEqual("S3", _run_cli(self.root, "status", "--feature", fid)[1]["stage"])

        # R1.c: Reject wrong candidate file on --admit
        wrong_cand = feat / "blueprint" / "wrong-cand.yaml"
        bp_wrong = copy.deepcopy(bp)
        bp_wrong["review_summary"]["summary"] = "Another unreviewed draft"
        wrong_cand.write_text(_dump_yaml(bp_wrong), encoding="utf-8")
        c_wrong, wrong = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", str(wrong_cand))
        self.assertEqual(1, c_wrong, wrong)
        self.assertEqual((old_c_sha, old_p_sha), (_sha(canonical), _sha(proj)))

        # Prepare Round 2 (same feature revision candidate with explicit fix target + previous-reply)
        bp_v2 = copy.deepcopy(bp)
        next(v for v in bp_v2["design_views"] if v["view_id"] == "logical")["nodes"][0]["target_state"] = "refreshed balance with limit guard"
        cand_v2 = feat / "blueprint" / "cand-r2.yaml"
        cand_v2.write_text(_dump_yaml(bp_v2), encoding="utf-8")
        c_p2, p2 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_v2), "--before", p1["candidate"], "--previous-reply", p1["reply"], "--provider", "offline-test-reviewer-stub-r2")
        self.assertEqual((0, 2), (c_p2, p2["round_id"]), p2)
        task2_txt = (self.root / p2["task"]).read_text(encoding="utf-8")
        self.assertIn(p1["reply"], task2_txt)
        self.assertIn(r1_sha, task2_txt)

        # R1.d & R7: Reject stale Round 1 task on --receive after Round 2 prepared
        c_exp, exp = _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p1["task"], "--completion", json.dumps({"invocation": "inv-stale", "state": "completed"}), "--receipt", rec1, "--provider", "offline-test-reviewer-stub-r1")
        self.assertEqual(1, c_exp, exp)

        # Complete Round 2 receive & --admit using SAME p2["candidate"] (ZERO manual YAML editing!)
        reply2 = self.root / p2["reply"]
        reply2.write_text(self._build_reply(bp_v2, p2["selected_scopes"], blocker_first=False), encoding="utf-8")
        r2_sha = _sha(reply2)
        rec2 = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r2_sha, "blocker_count": 0})
        comp2 = json.dumps({"invocation": "inv-r2", "state": "completed"})
        c_r2, r2 = _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p2["task"], "--completion", comp2, "--receipt", rec2, "--provider", "offline-test-reviewer-stub-r2")
        self.assertEqual((0, 0), (c_r2, r2["blocker_count"]), r2)

        c_adm, adm = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p2["candidate"])
        self.assertEqual((0, True, False, "pass"), (c_adm, adm["ok"], adm["idempotent"], adm["admission"]["status"]), adm)
        new_c_sha, new_p_sha = _sha(canonical), _sha(proj)
        self.assertNotEqual(old_c_sha, new_c_sha)
        pub_bp = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        originals = [it.get("review_original") for it in pub_bp["review_summary"]["questioning"]["items"] if it.get("review_original", {}).get("sha256") == r2_sha]
        self.assertTrue(originals, "正式蓝图中未找到本轮 review_original SHA 与路径")
        self.assertTrue(all(o["path"] == p2["reply"] for o in originals))

        # Verify status/next advances past S3 -> S4
        _, st_s4 = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual("S4", st_s4["stage"], st_s4)

        # R1.e: Idempotent retry preserves revision, canonical SHA, and projection SHA byte-for-byte
        c_ret, ret = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p2["candidate"])
        self.assertEqual((0, True, adm["revision"]), (c_ret, ret["ok"], ret["revision"]), ret)
        self.assertTrue(ret["idempotent"])
        self.assertEqual((new_c_sha, new_p_sha), (_sha(canonical), _sha(proj)))

        # Q4: same-candidate repeat prepare WITHOUT --new reuses existing valid dispatch; WITH --new creates isolated r<N>/ and rejects stale invocation/task
        c_reuse, p_reuse = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_v2), "--before", p1["candidate"], "--previous-reply", p1["reply"], "--provider", "offline-test-reviewer-stub-r2")
        self.assertEqual((0, True, p2["task"]), (c_reuse, p_reuse.get("reused"), p_reuse.get("task")), p_reuse)
        c_new, p_new = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--new", "--candidate", str(cand_v2), "--before", p1["candidate"], "--previous-reply", p1["reply"], "--provider", "offline-test-reviewer-stub-r2")
        self.assertEqual((0, False), (c_new, p_new.get("reused")), p_new)
        self.assertIn("/r", p_new["task"])
        self.assertTrue((self.root / p2["reply"]).is_file())
        # Q4: pending blueprint questioning pulls status/next back into S3 & preserves old formal blueprint + projection
        self.assertEqual("S3", _run_cli(self.root, "status", "--feature", fid)[1]["stage"])
        self.assertEqual("S3", _run_cli(self.root, "next", "--feature", fid)[1]["stage"])
        self.assertEqual(1, _run_cli(self.root, "project", "--feature", fid)[0])
        self.assertEqual((new_c_sha, new_p_sha), (_sha(canonical), _sha(proj)))
        # Old task and old accepted invocation MUST both be rejected on new dispatch
        self.assertEqual(1, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p2["task"], "--completion", comp2, "--receipt", rec2, "--provider", "offline-test-reviewer-stub-r2")[0])
        reply_new = self.root / p_new["reply"]
        # Rework 1: blocker on --new round keeps status/next in S3 (review --prepare), blocks project & --admit, preserves old canonical + projection
        reply_new.write_text(self._build_reply(bp_v2, p_new["selected_scopes"], blocker_first=True), encoding="utf-8")
        rec_blk_new = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(reply_new), "blocker_count": 1})
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p_new["task"], "--completion", json.dumps({"invocation": "inv-r2-new-blk", "state": "completed"}), "--receipt", rec_blk_new, "--provider", "offline-test-reviewer-stub-r2")[0])
        self.assertEqual(("S3", "review --prepare"), (_run_cli(self.root, "status", "--feature", fid)[1]["stage"], _run_cli(self.root, "status", "--feature", fid)[1]["next"]))
        self.assertEqual(("S3", "review --prepare"), (_run_cli(self.root, "next", "--feature", fid)[1]["stage"], _run_cli(self.root, "next", "--feature", fid)[1]["next"]))
        self.assertEqual(1, _run_cli(self.root, "project", "--feature", fid)[0])
        self.assertEqual(1, _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p_new["candidate"])[0])
        self.assertEqual((new_c_sha, new_p_sha), (_sha(canonical), _sha(proj)))

        # Re-dispatch clean passing round -> before --admit status/next give S3 + review --admit (project still refused), after --admit enters S4
        c_new_ok, p_new_ok = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--new", "--candidate", str(cand_v2), "--before", p1["candidate"], "--previous-reply", p_new["reply"], "--provider", "offline-test-reviewer-stub-r2")
        self.assertEqual(0, c_new_ok, p_new_ok)
        reply_new_ok = self.root / p_new_ok["reply"]
        reply_new_ok.write_text(self._build_reply(bp_v2, p_new_ok["selected_scopes"], blocker_first=False), encoding="utf-8")
        rec_new = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(reply_new_ok), "blocker_count": 0})
        self.assertEqual(1, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p_new_ok["task"], "--completion", comp2, "--receipt", rec_new, "--provider", "offline-test-reviewer-stub-r2")[0])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p_new_ok["task"], "--completion", json.dumps({"invocation": "inv-r2-new", "state": "completed"}), "--receipt", rec_new, "--provider", "offline-test-reviewer-stub-r2")[0])
        self.assertEqual(("S3", "review --admit"), (_run_cli(self.root, "status", "--feature", fid)[1]["stage"], _run_cli(self.root, "status", "--feature", fid)[1]["next"]))
        self.assertEqual(("S3", "review --admit"), (_run_cli(self.root, "next", "--feature", fid)[1]["stage"], _run_cli(self.root, "next", "--feature", fid)[1]["next"]))
        self.assertEqual(1, _run_cli(self.root, "project", "--feature", fid)[0])
        c_adm_new, adm_new = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p_new_ok["candidate"])
        self.assertEqual((0, True), (c_adm_new, adm_new["ok"]), adm_new)
        self.assertEqual(("S4", "project"), (_run_cli(self.root, "status", "--feature", fid)[1]["stage"], _run_cli(self.root, "status", "--feature", fid)[1]["next"]))

        _export_evidence("r1-r7-replay", {
            "feature": fid,
            "r1_task": p1["task"], "r1_reply": p1["reply"], "r1_reply_sha256": r1_sha,
            "r2_candidate": p2["candidate"], "r2_candidate_sha256": p2["candidate_sha256"],
            "r2_task": p2["task"], "r2_reply": p2["reply"], "r2_reply_sha256": r2_sha,
            "canonical_path": f"doc/features/{fid}/blueprint/component-blueprint.yaml",
            "canonical_before_sha256": old_c_sha, "canonical_after_sha256": new_c_sha,
            "projection_path": f"doc/features/{fid}/blueprint/component-blueprint.review.md",
            "projection_before_sha256": old_p_sha, "projection_after_sha256": new_p_sha,
            "published_review_originals": originals,
            "no_prep": no_prep, "no_receive": no_rec, "blocker": blk, "wrong_candidate": wrong, "expired_receive": exp,
            "admit": adm, "retry": ret, "status_after": st_s4,
            "offline_providers": ["offline-test-reviewer-stub-r1", "offline-test-reviewer-stub-r2"],
        })

    def test_r2_bound_cu_locks_and_reconciliation(self) -> None:
        """R2：bound CU 经 review --admit 发布；覆盖锁忙保旧、候选被拒保旧、可承接升 owner rev=5/bound 及依法需重开 skipped/pending，最后可再次取得原生锁。"""
        fid = "wallet-balance-refresh"
        self._confirm_local(fid, {"RR/prd.md": ("# 余额刷新\n\n返回首页刷新余额。\n", "RR")})
        canonical = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        feat = self.root / "doc" / "features" / fid
        cu_src = design_fixture.BLUEPRINT_FIXTURE / "doc" / "features" / "wallet-balance-refresh" / "balance-refresh" / "change-unit.yaml"
        cu_dest = feat / "balance-refresh" / "change-unit.yaml"
        cu_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cu_src, cu_dest)
        bp0 = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        canon_sha0 = f"sha256:{_sha(canonical)}"
        cu_doc = yaml.safe_load(cu_dest.read_text(encoding="utf-8"))
        def _sync_bp_refs(node):
            if isinstance(node, list):
                for x in node: _sync_bp_refs(x)
            elif isinstance(node, dict):
                if node.get("artifact") == "component-blueprint@1" and "artifact_sha256" in node:
                    node["source_fingerprint"] = bp0["source_fingerprint"]
                    node["artifact_sha256"] = canon_sha0
                for v in node.values(): _sync_bp_refs(v)
        _sync_bp_refs(cu_doc)
        cu_dest.write_text(_dump_yaml(cu_doc), encoding="utf-8")

        read_native = (
            "const { loadNative } = await import(process.argv[1]);"
            "const n = loadNative(process.argv[2]);"
            "const bp = n.module('scripts/check-component-blueprint.ts').checkCanonicalComponentBlueprint(process.argv[2], process.argv[3]);"
            "const inp = n.module('scripts/utils/blueprint-review-inputs.ts').collectBlueprintReviewInputs(process.argv[2], { canonicalPath: bp.canonicalPath, bytes: bp.bytes, artifactSha256: bp.artifactSha256, blueprint: bp.blueprint });"
            "console.log(JSON.stringify({ revision: bp.blueprint.revision, artifactSha: bp.artifactSha256, units: inp.units.map(u => ({ id: u.id, binding: u.binding, owner_rev: u.unit?.component_blueprint_ref?.revision })), sourceGaps: inp.sourceGaps }));"
        )
        before_native = _run_node(self.root, read_native, ACCESS.resolve().as_uri(), str(self.root), fid)
        self.assertEqual(("bound", 4), (before_native["units"][0]["binding"], before_native["units"][0]["owner_rev"]), before_native)

        proj = feat / "blueprint" / "component-blueprint.review.md"
        c_sha0, p_sha0, cu_sha0 = _sha(canonical), _sha(proj), _sha(cu_dest)

        # Prepare valid Round 1 candidate (carry-forward compatible edit)
        bp = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        bp_ok = copy.deepcopy(bp)
        next(v for v in bp_ok["design_views"] if v["view_id"] == "logical")["nodes"][0]["target_state"] = "refreshed balance v2"
        cand1 = feat / "blueprint" / "cand-cu-1.yaml"
        cand1.write_text(_dump_yaml(bp_ok), encoding="utf-8")
        _, p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand1))
        (self.root / p1["reply"]).write_text(self._build_reply(bp_ok, p1["selected_scopes"], blocker_first=False), encoding="utf-8")
        r1_sha = _sha(self.root / p1["reply"])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p1["task"], "--completion", json.dumps({"invocation": "inv-cu-1", "state": "completed"}), "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r1_sha, "blocker_count": 0}), "--provider", "offline-cu-reviewer-1")[0])

        # Lock-busy case: hold native lock while calling --admit -> MUST fail & leave canonical/projection/CU untouched
        hold_js = (
            "import { spawnSync } from 'node:child_process';"
            "const { loadNative } = await import(process.argv[1]);"
            "const prep = loadNative(process.argv[2]).module('scripts/utils/change-unit-design-preparation.ts');"
            "const locks = prep.acquireBlueprintWriteLocks(process.argv[2], process.argv[3], ['balance-refresh']);"
            "if ('busy' in locks) { console.log(JSON.stringify({ error: locks.busy })); process.exit(2); }"
            "const sub = spawnSync('node', [process.argv[4], 'review', '--feature', process.argv[3], '--admit', '--candidate', process.argv[5], '--project-root', process.argv[2], '--json'], { encoding: 'utf8' });"
            "locks.release();"
            "console.log(JSON.stringify({ code: sub.status, out: sub.stdout }));"
        )
        busy_run = _run_node(self.root, hold_js, ACCESS.resolve().as_uri(), str(self.root), fid, str(CLI), p1["candidate"])
        self.assertEqual(1, busy_run["code"], busy_run)
        self.assertEqual((c_sha0, p_sha0, cu_sha0), (_sha(canonical), _sha(proj), _sha(cu_dest)))

        # Candidate-rejected case (mismatched candidate before admit) -> MUST also preserve canonical/projection/CU/binding
        bad_cand = feat / "blueprint" / "cand-cu-rejected.yaml"
        bad_cand.write_text(_dump_yaml(bp_ok) + "\n# tampered candidate\n", encoding="utf-8")
        c_rej, rej_res = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", str(bad_cand))
        self.assertEqual((1, False), (c_rej, rej_res["ok"]), rej_res)
        self.assertEqual((c_sha0, p_sha0, cu_sha0), (_sha(canonical), _sha(proj), _sha(cu_dest)))
        rej_native = _run_node(self.root, read_native, ACCESS.resolve().as_uri(), str(self.root), fid)
        self.assertEqual(("bound", 4), (rej_native["units"][0]["binding"], rej_native["units"][0]["owner_rev"]), rej_native)

        # Carry-forward publish now succeeds -> CU owner_rev bumps to 5 and stays bound
        c_adm1, adm1 = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p1["candidate"])
        self.assertEqual((0, True, 5), (c_adm1, adm1["ok"], adm1["revision"]), adm1)
        self.assertEqual("balance-refresh", adm1["reconciliation"]["bumped"][0]["change_unit_id"])
        after_cf = _run_node(self.root, read_native, ACCESS.resolve().as_uri(), str(self.root), fid)
        self.assertEqual(("bound", 5, []), (after_cf["units"][0]["binding"], after_cf["units"][0]["owner_rev"], after_cf["sourceGaps"]), after_cf)

        # Breaking relation target triggers Maison carry-forward skipped -> owner_rev stays 5, binding becomes pending, sourceGaps non-empty
        bp_brk = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        bp_brk["relations"][0]["relation_id"] = "balance-v2-relation"
        cand2 = feat / "blueprint" / "cand-cu-2.yaml"
        cand2.write_text(_dump_yaml(bp_brk), encoding="utf-8")
        _, p2 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand2))
        (self.root / p2["reply"]).write_text(self._build_reply(bp_brk, p2["selected_scopes"], blocker_first=False), encoding="utf-8")
        r2_sha = _sha(self.root / p2["reply"])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p2["task"], "--completion", json.dumps({"invocation": "inv-cu-2", "state": "completed"}), "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r2_sha, "blocker_count": 0}), "--provider", "offline-cu-reviewer-2")[0])
        c_adm2, adm2 = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p2["candidate"])
        self.assertEqual((0, True, 6), (c_adm2, adm2["ok"], adm2["revision"]), adm2)
        self.assertEqual("balance-refresh", adm2["reconciliation"]["skipped"][0]["change_unit_id"])
        after_brk = _run_node(self.root, read_native, ACCESS.resolve().as_uri(), str(self.root), fid)
        self.assertEqual(("pending", 5), (after_brk["units"][0]["binding"], after_brk["units"][0]["owner_rev"]), after_brk)
        self.assertTrue(after_brk["sourceGaps"], after_brk)

        # Verify lock was cleanly released after publish
        reacq_js = (
            "const { loadNative } = await import(process.argv[1]);"
            "const prep = loadNative(process.argv[2]).module('scripts/utils/change-unit-design-preparation.ts');"
            "const locks = prep.acquireBlueprintWriteLocks(process.argv[2], process.argv[3], ['balance-refresh']);"
            "const ok = !('busy' in locks);"
            "if (ok) locks.release();"
            "console.log(JSON.stringify({ lock_reacquired: ok }));"
        )
        reacq = _run_node(self.root, reacq_js, ACCESS.resolve().as_uri(), str(self.root), fid)
        self.assertTrue(reacq["lock_reacquired"])

        _export_evidence("r2-bound-cu", {
            "feature": fid, "cu_id": "balance-refresh", "before": before_native,
            "busy_result": busy_run, "rejected_candidate": {"code": c_rej, "out": rej_res, "native_after": rej_native},
            "carry_forward": {"admit": adm1, "native_after": after_cf, "cu_sha256": _sha(cu_dest)},
            "reopen_skipped": {"admit": adm2, "native_after": after_brk, "cu_sha256": _sha(cu_dest)},
            "lock_reacquired": reacq,
        })

    def test_r3_and_r4_material_gates_and_duplicate_meetings(self) -> None:
        """R3 + R4：本地/系统双线 S2 门禁、未签发拒收、补件停等、换版重问与走出 S2；
        异目录同名会议独立追溯、换版保旧、原字节复用与新会议分辨；会议纠偏的合法修订、错参数与只读 status，
        以及已采纳依据、原证据与读者任务身份经一次真实会议修订流程送达。"""
        # R3 local line
        loc = "LOCAL-R3"
        lfeat = self.root / "doc" / "features" / loc
        (lfeat / "inbox" / "RR").mkdir(parents=True, exist_ok=True)
        (lfeat / "inbox" / "RR" / "prd.md").write_text("# 本地需求\n\n首版描述。\n", encoding="utf-8")
        (lfeat / "inbox" / ".classify.json").write_text('{"RR/prd.md":"RR"}', encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", loc)[0])
        _, l_imp = _run_cli(self.root, "import", "--feature", loc)
        _, l_q1 = _run_cli(self.root, "next", "--feature", loc)
        # Unissued question ID rejected
        bad_q = lfeat / "AR" / "story-src" / "bad-q.json"
        bad_q.write_text(json.dumps({"id": "materials-never-asked", "basis": l_q1["basis"], "choice": "confirm_scope", "reply": "越权跳过"}), encoding="utf-8")
        c_unissued, unissued = _run_cli(self.root, "decide", "--feature", loc, "--input", str(bad_q))
        self.assertEqual(1, c_unissued, unissued)

        # Answer requesting supplement -> wait import (no next loop)
        sup_q = lfeat / "AR" / "story-src" / "sup.json"
        sup_q.write_text(json.dumps({"id": l_q1["question"], "basis": l_q1["basis"], "choice": "supplied", "reply": "还有一份补充文件稍后放入。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", loc, "--input", str(sup_q))[0])
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", loc)[0])
        _, wait_sup = _run_cli(self.root, "next", "--feature", loc)
        _, wait_st = _run_cli(self.root, "status", "--feature", loc)
        self.assertEqual(("S2", "wait", "import"), (wait_sup["stage"], wait_sup["outcome"], wait_sup["next"]), wait_sup)
        self.assertEqual(("S2", "import"), (wait_st["stage"], wait_st["next"]), wait_st)
        self.assertIn("story-cli.mjs import", wait_sup["card"])

        # Add new material while waiting -> next issues materials-2 with new basis; replay + advance out of S2 -> S3
        (lfeat / "inbox" / "RR" / "extra.md").write_text("# 补充\n\n新增约束。\n", encoding="utf-8")
        (lfeat / "inbox" / ".classify.json").write_text('{"RR/prd.md":"RR","RR/extra.md":"RR"}', encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", loc)[0])
        _, l_q2 = _run_cli(self.root, "next", "--feature", loc)
        self.assertEqual("materials-2", l_q2["question"])
        self.assertNotEqual(l_q1["basis"], l_q2["basis"])
        conf_q = lfeat / "AR" / "story-src" / "conf.json"
        conf_q.write_text(json.dumps({"id": l_q2["question"], "basis": l_q2["basis"], "choice": "confirm_scope", "reply": "材料齐备，进入设计。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", loc, "--input", str(conf_q))[0])
        self.assertTrue(_run_cli(self.root, "decide", "--feature", loc, "--input", str(conf_q))[1]["idempotent"])
        _, l_s3 = _run_cli(self.root, "next", "--feature", loc)
        self.assertEqual("S3", l_s3["stage"], l_s3)

        # R3 system line + R4 duplicate meeting paths
        sys_id = "AR90301"
        sfeat = self.root / "doc" / "features" / sys_id
        batch = sfeat / "inbox" / "fetch-1"
        batch.mkdir(parents=True, exist_ok=True)
        (batch / "RR-main.md").write_text("# 系统PRD\n\n转账支持。\n", encoding="utf-8")
        (batch / "SR-design.md").write_text("# 系统设计\n\n转账接口与幂等键设计。\n", encoding="utf-8")
        (batch / "AR-task.md").write_text("# 开发任务\n\n实现转账与结果查询。\n", encoding="utf-8")
        (batch / ".receipt.json").write_text(json.dumps({"reqNo": sys_id, "parentNo": "SR90", "rrNo": "RR90", "items": [
            {"status": "fetched", "role": "RR", "ticket": "RR90", "name": "RR-main.md", "title": "系统PRD"},
            {"status": "fetched", "role": "SR", "ticket": "SR90", "name": "SR-design.md", "title": "系统设计"},
            {"status": "fetched", "role": "AR", "ticket": sys_id, "name": "AR-task.md", "title": "开发任务"},
        ]}), encoding="utf-8")
        _make_docx(sfeat / "inbox" / "a" / "weekly.docx", ["A组会议：维持幂等键。"], image_name="")
        _make_docx(sfeat / "inbox" / "b" / "weekly.docx", ["B组会议：保留退款提示。"], image_name="")
        (sfeat / "inbox" / ".classify.json").write_text('{"a/weekly.docx":"MEETING","b/weekly.docx":"MEETING"}', encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", sys_id)[0])
        _, sys_imp1 = _run_cli(self.root, "import", "--feature", sys_id)
        materials_path = sfeat / "AR" / "story-src" / "materials.json"
        m_items = {it["id"]: it for it in json.loads(materials_path.read_text(encoding="utf-8"))["items"] if it["kind"] == "meeting"}
        self.assertEqual({"meeting:a/weekly.docx", "meeting:b/weekly.docx"}, set(m_items.keys()))
        self.assertNotEqual(m_items["meeting:a/weekly.docx"]["source"]["path"], m_items["meeting:b/weekly.docx"]["source"]["path"])
        # Replace a/weekly.docx only, verify v2 + v1 history retained & b untouched; then identical byte reimport -> reused
        _make_docx(sfeat / "inbox" / "a" / "weekly.docx", ["A组会议修订：新增超时轮询。"], image_name="")
        _, sys_imp2 = _run_cli(self.root, "import", "--feature", sys_id)
        mat_after = json.loads(materials_path.read_text(encoding="utf-8"))
        ma = next(it for it in mat_after["items"] if it["id"] == "meeting:a/weekly.docx")
        mb = next(it for it in mat_after["items"] if it["id"] == "meeting:b/weekly.docx")
        self.assertEqual((2, 1, 1), (ma["version"], len(ma["history"]), mb["version"]))
        self.assertTrue((sfeat / ma["history"][0]["source"]["path"]).is_file())
        self.assertTrue((sfeat / ma["history"][0]["reading"]["path"]).is_file())
        self.assertIn("维持幂等键", (sfeat / ma["history"][0]["reading"]["path"]).read_text(encoding="utf-8"))
        self.assertIn("新增超时轮询", (sfeat / ma["reading"]["path"]).read_text(encoding="utf-8"))
        self.assertIn("保留退款提示", (sfeat / mb["reading"]["path"]).read_text(encoding="utf-8"))
        _, sys_imp3 = _run_cli(self.root, "import", "--feature", sys_id)
        self.assertEqual([], sys_imp3["imported"])
        self.assertGreaterEqual(len(sys_imp3["reused"]), 3)
        # A third same-named meeting in a new directory is a new identity v1; a and b keep their versions and history
        _make_docx(sfeat / "inbox" / "c" / "weekly.docx", ["C组会议：新增对账口径。"], image_name="")
        (sfeat / "inbox" / ".classify.json").write_text('{"a/weekly.docx":"MEETING","b/weekly.docx":"MEETING","c/weekly.docx":"MEETING"}', encoding="utf-8")
        _, sys_imp4 = _run_cli(self.root, "import", "--feature", sys_id)
        mat_new = json.loads(materials_path.read_text(encoding="utf-8"))
        mc = next(it for it in mat_new["items"] if it["id"] == "meeting:c/weekly.docx")
        ma_new = next(it for it in mat_new["items"] if it["id"] == "meeting:a/weekly.docx")
        mb_new = next(it for it in mat_new["items"] if it["id"] == "meeting:b/weekly.docx")
        self.assertEqual((1, []), (mc["version"], mc["history"]))
        self.assertIn("新增对账口径", (sfeat / mc["reading"]["path"]).read_text(encoding="utf-8"))
        self.assertEqual((2, 1, 1), (ma_new["version"], len(ma_new["history"]), mb_new["version"]))
        self.assertEqual({ma["reading"]["path"], mb["reading"]["path"], mc["reading"]["path"]},
                         {it["reading"]["path"] for it in mat_new["items"] if it["kind"] == "meeting"})

        # System gate confirmation requires --scope -> then S3
        _, s_q1 = _run_cli(self.root, "next", "--feature", sys_id)
        s_ans = sfeat / "AR" / "story-src" / "sans.json"
        s_ans.write_text(json.dumps({"id": s_q1["question"], "basis": s_q1["basis"], "choice": "confirm_scope", "reply": "确认系统取材"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", sys_id, "--input", str(s_ans))[0])
        _, s_need_sc = _run_cli(self.root, "next", "--feature", sys_id)
        self.assertEqual(("S2", "import --scope"), (s_need_sc["stage"], s_need_sc["next"]), s_need_sc)
        self.assertIn("--scope", s_need_sc["card"])
        sc_json = sfeat / "scope.json"
        rr_read = next(it for it in mat_new["items"] if it["id"] == "system:RR:RR90")["reading"]["path"]
        sc_json.write_text(json.dumps([{"item_id": "req-sys", "kind": "requirement", "source": rr_read, "authority": {"owner": "需求负责人", "formality": "formal_requirement"}}]), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", sys_id, "--scope", str(sc_json), "--component", "WalletMain")[0])
        _, s_s3 = _run_cli(self.root, "next", "--feature", sys_id)
        self.assertEqual("S3", s_s3["stage"], s_s3)

        # Meeting corrections on a/weekly.docx: bare file name is ambiguous across the three same-named meetings;
        # status stays read-only while a corrections draft is on disk
        m_item = next(it for it in mat_new["items"] if it["id"] == "meeting:a/weekly.docx")
        m_dir = sfeat / m_item["dir"]
        raw_path, ev_path, corr_path = m_dir / "raw.md", m_dir / "evidence.md", m_dir / "corrections.json"
        raw_text = raw_path.read_text(encoding="utf-8")
        raw_lines = (raw_text[:-1] if raw_text.endswith("\n") else raw_text).split("\n")
        target_idx = next(i + 1 for i, ln in enumerate(raw_lines) if "A组会议" in ln)
        state_path = sfeat / "AR" / "story-src" / "state.json"
        c_amb, amb = _run_cli(self.root, "import", "--feature", sys_id, "--meeting-corrections", "--meeting", "weekly.docx")
        self.assertEqual(1, c_amb, amb)
        for full in ("a/weekly.docx", "b/weekly.docx", "c/weekly.docx"):
            self.assertIn(full, amb["error"]["observed"], amb)
        corr_path.write_text(json.dumps([{"line": target_idx, "original": raw_lines[target_idx - 1], "corrected": raw_lines[target_idx - 1].replace("修订", "复核"), "basis": "参会纪要第1项确认"}], ensure_ascii=False), encoding="utf-8")
        st_bytes = state_path.read_bytes()
        c_st, st_out = _run_cli(self.root, "status", "--feature", sys_id)
        self.assertEqual((0, True), (c_st, st_out.get("ok")), st_out)
        self.assertFalse(ev_path.exists(), "status 不应生成 evidence.md")
        self.assertEqual(st_bytes, state_path.read_bytes())

        # Valid single-line correction -> 1:1 lines, neighbours intact, adopted basis + raw digest registered, raw.md untouched
        c_mc, mc_out = _run_cli(self.root, "import", "--feature", sys_id, "--meeting-corrections", "--meeting", "a/weekly.docx")
        self.assertEqual((0, True), (c_mc, mc_out.get("ok")), mc_out)
        ev_text = ev_path.read_text(encoding="utf-8")
        ev_lines = (ev_text[:-1] if ev_text.endswith("\n") else ev_text).split("\n")
        self.assertEqual(len(raw_lines), len(ev_lines))
        for idx, (rl, el) in enumerate(zip(raw_lines, ev_lines), 1):
            if idx == target_idx:
                self.assertIn("A组会议复核", el)
            else:
                self.assertEqual(rl, el)
        mat1 = json.loads(materials_path.read_text(encoding="utf-8"))
        m1 = next(it for it in mat1["items"] if it["id"] == "meeting:a/weekly.docx")
        self.assertEqual(f"{m_item['dir']}/evidence.md", m1["evidence"]["path"])
        self.assertEqual(_sha(raw_path), m1["evidence"]["raw_sha256"])
        self.assertEqual([{"line": target_idx, "basis": "参会纪要第1项确认"}], m1["evidence"]["adopted_corrections"])
        self.assertEqual(raw_text, raw_path.read_text(encoding="utf-8"), "合法修订不改写原证据 raw.md")
        saved_ev_bytes, saved_mat_bytes = ev_path.read_bytes(), materials_path.read_bytes()

        # Invalid draft: every breach named at once, previous valid evidence.md and materials.json preserved byte-for-byte
        corr_path.write_text(json.dumps([
            {"line": target_idx, "original": "wrong original", "corrected": "ok", "basis": ""},
            {"line": target_idx, "original": raw_lines[target_idx - 1], "corrected": "line1\nline2", "basis": "b2"},
            {"line": 999, "original": "x", "corrected": "y", "basis": "b3"},
        ], ensure_ascii=False), encoding="utf-8")
        c_bad, bad_out = _run_cli(self.root, "import", "--feature", sys_id, "--meeting-corrections", "--meeting", "a/weekly.docx")
        self.assertEqual(1, c_bad, bad_out)
        err_msg = bad_out["error"]["observed"]
        for needle in ("original 与 raw.md 原行不符", "重复纠偏", "越界", "缺少纠偏依据 basis"):
            self.assertIn(needle, err_msg)
        self.assertEqual(saved_ev_bytes, ev_path.read_bytes())
        self.assertEqual(saved_mat_bytes, materials_path.read_bytes())

        # Unknown meeting rejected; empty [] copies raw.md verbatim
        c_unk, unk_out = _run_cli(self.root, "import", "--feature", sys_id, "--meeting-corrections", "--meeting", "nonexistent.docx")
        self.assertEqual(1, c_unk, unk_out)
        self.assertEqual("material_error", unk_out["error"]["rule"], unk_out)
        corr_path.write_text("[]", encoding="utf-8")
        c_empty, empty_out = _run_cli(self.root, "import", "--feature", sys_id, "--meeting-corrections", "--meeting", "a/weekly.docx")
        self.assertEqual((0, True), (c_empty, empty_out.get("ok")), empty_out)
        self.assertEqual(raw_text, ev_path.read_text(encoding="utf-8"))

        # Same-case revision flow reaches the reader: real S3 admission -> projection -> authored story -> independent reader task
        canonical = design_fixture.install_blueprint(self.root, sys_id, ACCESS, consume=True, projection=True)
        bp = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        c_bp, prep_bp = _run_cli(self.root, "review", "--feature", sys_id, "--prepare", "--provider", "offline-r3r4-bp")
        self.assertEqual(0, c_bp, prep_bp)
        bp_rep = self.root / prep_bp["reply"]
        bp_rep.write_text(self._build_reply(bp, prep_bp["selected_scopes"], blocker_first=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", sys_id, "--receive", "--task", prep_bp["task"],
            "--completion", json.dumps({"invocation": "inv-r3r4-bp", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(bp_rep), "blocker_count": 0}),
            "--provider", "offline-r3r4-bp",
        )[0])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", sys_id, "--admit", "--candidate", prep_bp["candidate"])[0])
        self.assertEqual(0, _run_cli(self.root, "project", "--feature", sys_id)[0])

        contract = json.loads((DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))
        story_file = sfeat / "AR" / "story.md"
        story_txt = story_file.read_text(encoding="utf-8")
        app_start = story_txt.index("<!-- story-build:chapter 10-appendix -->")
        body_map = {
            "业务流程": "### 流程总览\n\n```mermaid\nflowchart TD\n  A[请求] --> B{未超限}\n  B -->|是| C[放行]\n  B -->|否| D[拦截]\n```\n",
            "验收": "### 验收条目\n\n| 编号 | 场景 | 通过条件 | 预期结果 |\n|---|---|---|---|\n| AC-1 | 提交限额校验 | 未超限放行、超限拦截 | 展示明确提示 |\n",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 用途 |\n|---|---|---|\n| 限额说明 | 评审人 | 核对业务规则 |\n",
        }
        chunks = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{body_map.get(ch['title'], '已核对日限额与会议结论。')}\n"
                  for ch in contract["chapters"] if ch["id"] != "10-appendix"]
        mat_rows = [
            f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 已采用 |"
            for it in mat1["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
        ]
        app_tail = (story_txt[app_start:]
                    .replace("<!-- 待写：附录 -->\n\n", "")
                    .replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用既有消费鉴权接口。\n")
                    .replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用账户日限额本地字段。\n")
                    .replace("### 10.2 规约\n", "### 10.2 规约\n\n已核无额外激活规约义务。\n")
                    .replace("### 10.3 埋点\n", "### 10.3 埋点\n\n按当前需求无新增埋点事件。\n")
                    .replace("### 10.4 材料清单", "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows])))
        story_file.write_text(f"# {sys_id} 会议纠偏回归\n\n" + "\n".join(chunks) + "\n" + app_tail, encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "project", "--feature", sys_id)[0])
        c_chk, chk_out = _run_cli(self.root, "check", "--feature", sys_id)
        self.assertEqual((0, True), (c_chk, chk_out.get("ok")), chk_out)

        # Adopted basis reaches the reader: task.md cites raw.md, evidence.md and the adopted basis, never corrections.json
        corr_path.write_text(json.dumps([{"line": target_idx, "original": raw_lines[target_idx - 1], "corrected": raw_lines[target_idx - 1].replace("修订", "复核"), "basis": "参会纪要第1项确认"}], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", sys_id, "--meeting-corrections", "--meeting", "a/weekly.docx")[0])
        c_p1, p1 = _run_cli(self.root, "review", "--feature", sys_id, "--prepare", "--reader", "task")
        self.assertEqual((0, False), (c_p1, p1.get("reused")), p1)
        t1_txt = (self.root / p1["task"]).read_text(encoding="utf-8")
        self.assertIn(f"{m_item['dir']}/raw.md", t1_txt)
        self.assertIn(f"{m_item['dir']}/evidence.md", t1_txt)
        self.assertIn(f"L{target_idx}[参会纪要第1项确认]", t1_txt)
        self.assertNotIn("corrections.json", t1_txt)
        # An un-imported corrections draft does not stale the reader task identity
        corr_path.write_text('{"draft": "not yet imported"}', encoding="utf-8")
        c_p2, p2 = _run_cli(self.root, "review", "--feature", sys_id, "--prepare", "--reader", "task")
        self.assertEqual((0, True, p1["task"]), (c_p2, p2.get("reused"), p2.get("task")), p2)
        # Adopting a new basis updates the reader task identity and its cited basis
        corr_path.write_text(json.dumps([{"line": target_idx, "original": raw_lines[target_idx - 1], "corrected": raw_lines[target_idx - 1].replace("修订", "复核"), "basis": "参会纪要第2版复核"}], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", sys_id, "--meeting-corrections", "--meeting", "a/weekly.docx")[0])
        c_p3, p3 = _run_cli(self.root, "review", "--feature", sys_id, "--prepare", "--reader", "task")
        self.assertEqual((0, False), (c_p3, p3.get("reused")), p3)
        self.assertNotEqual(p1["textKey"], p3["textKey"])
        t3_txt = (self.root / p3["task"]).read_text(encoding="utf-8")
        self.assertIn(f"L{target_idx}[参会纪要第2版复核]", t3_txt)
        self.assertNotIn("corrections.json", t3_txt)
        self.assertEqual(raw_text, raw_path.read_text(encoding="utf-8"), "两次合法修订都不改写原证据 raw.md")

        _export_evidence("r3-r4-gates-meetings", {
            "r3_local": {"q1": l_q1, "unissued_rejected": unissued, "wait_supplement": wait_sup, "q2": l_q2, "after_confirm": l_s3},
            "r3_system": {"q1": s_q1, "need_scope": s_need_sc, "after_scope": s_s3},
            "r4_meetings": {"imp1": sys_imp1, "imp2": sys_imp2, "imp3_idempotent": sys_imp3, "imp4_new_meeting": sys_imp4,
                            "meeting_a": ma_new, "meeting_b": mb_new, "meeting_c": mc},
            "r4_corrections": {"ambiguous": amb, "valid": mc_out, "invalid": bad_out, "unknown": unk_out, "empty": empty_out,
                               "evidence": m1["evidence"]},
            "reader_task": {"first": {"task": p1["task"], "textKey": p1["textKey"]}, "draft_reused": p2.get("task"),
                            "second_basis": {"task": p3["task"], "textKey": p3["textKey"]}},
        })

    def test_r6_full_three_owner_outcomes_through_maison_admission(self) -> None:
        """R6：完整外部契约、完整 runtime_data_flows mutation、本端持久化决策三类合法四态，全程不换回原稿走完 check --outcomes -> prepare -> receive -> admit 过 Maison 原生校验并读回正式蓝图。"""
        fid = "LOCAL-202"
        self._confirm_local(fid, {"RR/prd.md": ("# 产品需求\n\n支持修改限额与查询。\n", "RR")})
        canonical = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        bp = yaml.safe_load(canonical.read_text(encoding="utf-8"))

        # Authoritative external contract YAML backed for validateBlueprintContracts
        auth_rel = "doc/requirements/limit-contract-auth.yaml"
        auth_doc = {
            "operation": {"operation_id": "op-contract-save", "direction": "outbound", "version": "1.0.0", "verification_refs": ["verify:op-contract-save"]},
            "request_dto": {"dto_id": "SaveLimitReq", "verification_refs": ["verify:req-dto"], "fields": [{"field_id": "dailyLimit", "type": "number", "semantics": "日限额数值", "provenance": bp["provenance"]}]},
            "response_dto": {"dto_id": "SaveLimitResp", "verification_refs": ["verify:resp-dto"], "fields": [{"field_id": "saved", "type": "boolean", "semantics": "保存结果", "provenance": bp["provenance"]}]},
            "mappings": [{"mapping_id": "map-limit", "kind": "direct", "source_fields": ["dailyLimit", "saved"], "target_field": "wallet.dailyLimit", "rule": "透传保存日限额与结果", "verification_refs": ["verify:map-limit"], "provenance": bp["provenance"]}],
            "errors": {"verification_refs": ["verify:errors"], "codes": ["LIMIT_REJECTED"]},
            "idempotency": {"verification_refs": ["verify:idempotency"], "strategy": "client_request_id"},
            "nfr": {"verification_refs": ["verify:nfr"], "timeout_ms": 3000},
        }
        (self.root / auth_rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / auth_rel).write_text(_dump_yaml(auth_doc), encoding="utf-8")

        bp_full = copy.deepcopy(bp)
        bp_full["contracts"] = [{
            "contract_id": "ctr-limit", "owner": "wallet-team", "needed_by": "plan",
            "provenance": copy.deepcopy(bp_full["provenance"]),
            "operation": {**auth_doc["operation"], "source_ref": f"{auth_rel}#/operation"},
            "request_dto": {"dto_id": "SaveLimitReq", "source_ref": f"{auth_rel}#/request_dto", "verification_refs": ["verify:req-dto"], "fields": [{**auth_doc["request_dto"]["fields"][0], "source_ref": f"{auth_rel}#/request_dto/fields/0"}]},
            "response_dto": {"dto_id": "SaveLimitResp", "source_ref": f"{auth_rel}#/response_dto", "verification_refs": ["verify:resp-dto"], "fields": [{**auth_doc["response_dto"]["fields"][0], "source_ref": f"{auth_rel}#/response_dto/fields/0"}]},
            "mappings": [{**auth_doc["mappings"][0], "source_ref": f"{auth_rel}#/mappings/0"}],
            "errors": {**auth_doc["errors"], "source_ref": f"{auth_rel}#/errors"},
            "idempotency": {**auth_doc["idempotency"], "source_ref": f"{auth_rel}#/idempotency"},
            "nfr": {**auth_doc["nfr"], "source_ref": f"{auth_rel}#/nfr"},
            "operation_outcomes": self._base_outcomes("op-contract-save"),
        }]
        rt_view = next(v for v in bp_full["design_views"] if v.get("view_id") == "runtime")
        rt_view.pop("unchanged_evidence", None)
        rt_view["evolution_impact"] = "changed"
        rt_view["delta"] = "Add persistent balance limit flow"
        rt_view["target_state"] = "HomeRepository persists and publishes limit refresh"
        rt_view["nodes"] = [
            {
                "node_id": "wallet-service", "owner": "wallet-team",
                "current_state": "no limit service", "target_state": "persists daily limit",
                "design_basis_refs": ["view:logical/node:wallet-balance"],
                "provenance": copy.deepcopy(bp_full["provenance"]), "verification_refs": ["verify:rt-service"],
            },
            {
                "node_id": "home-card", "owner": "wallet-team",
                "current_state": "static card", "target_state": "refreshes limit on resume",
                "design_basis_refs": ["view:logical/node:wallet-balance"],
                "provenance": copy.deepcopy(bp_full["provenance"]), "verification_refs": ["verify:rt-card"],
            },
        ]
        bp_full["app_lens"]["runtime_flow_trigger_assessment"] = {
            "persistent_or_remote_ui": {"applies": True, "evidence_refs": ["view:runtime/flow:flow-save"]},
            "multiple_consumers": {"applies": False, "evidence_refs": [bp["provenance"]["source_ref"]]},
            "background_system_external_scheduled_write": {"applies": False, "evidence_refs": [bp["provenance"]["source_ref"]]},
            "cold_start_resume_mount_account_switch": {"applies": False, "evidence_refs": [bp["provenance"]["source_ref"]]},
            "user_mutation_refreshes_other_consumers": {"applies": False, "evidence_refs": [bp["provenance"]["source_ref"]]},
            "cache_sync_freshness_consistency_process_recreation": {"applies": False, "evidence_refs": [bp["provenance"]["source_ref"]]},
        }
        rt_view["runtime_data_flows"] = [{
            "flow_id": "flow-save",
            "data_domain_refs": ["domain:wallet-balance"],
            "external_contract_refs": ["contract:ctr-limit"],
            "logical_contract_refs": ["contract:ctr-limit"],
            "development_owner_ref": "view:development/node:wallet-main-module",
            "provenance": copy.deepcopy(bp_full["provenance"]),
            "source_of_truth": {"authority": "view:runtime/node:wallet-service", "persistence": "local-db", "projections_and_caches": ["view:runtime/node:home-card"], "reconciliation": "refresh on resume"},
            "triggers": [{"kind": "cold_start", "timing": "mount", "idempotency": "by-request-id"}],
            "initial_load": {"initial_load_id": "init-1", "strategy": "read-cache-then-sync", "owner": "wallet-main", "data_scope": "balance-limit", "freshness": "on-visible"},
            "state_owner": {"ref": "view:logical/node:wallet-balance", "states": ["idle", "saving"]},
            "mutations": [{"mutation_id": "mut-1", "kind": "foreground", "publication_ref": "publication:pub-1", "persistence_ref": "local-db", "recovery_ref": "recovery:rec-1", "operation_outcomes": self._base_outcomes("op-flow-mutate")}],
            "publications": [{"publication_id": "pub-1", "topic": "limit-saved"}],
            "consumers": [{"consumer_id": "con-1", "initial_load_ref": "initial-load:init-1", "update_ref": "publication:pub-1"}],
            "subscriptions": [{"subscription_id": "sub-1", "consumer_ref": "consumer:con-1", "attach": "onAttach", "detach": "onDetach", "cleanup": "dispose", "replay_or_snapshot": "replay-latest", "ordering": "seq"}],
            "failure_recovery": {"recovery_id": "rec-1", "strategy": "retry-query"},
            "decisions_and_gaps": ["decision:balance-refresh-policy"],
            "evidence_refs": [bp["provenance"]["source_ref"]],
            "verification_refs": ["verify:flow-save"],
            "lifecycle_coverage": {"cold_start": {"status": "covered", "evidence_refs": [bp["provenance"]["source_ref"]]}},
        }]
        bp_full["decisions_and_gaps"]["decisions"].append({
            "decision_id": "dec-local-persist", "status": "decided_with_authority", "owner": "wallet-team",
            "target_ref": "view:logical/node:wallet-balance", "provenance": copy.deepcopy(bp_full["provenance"]),
            "verification_refs": ["verify:local-pref"], "operation_outcomes": self._base_outcomes("op-local-pref"),
        })

        # Negative outcomes checks before running full candidate admission
        bad_bp = copy.deepcopy(bp_full)
        bad_bp["design_views"][0]["operation_outcomes"] = self._base_outcomes("op-bad-place")
        bad_bp["contracts"][0]["operation_outcomes"][0]["outcomes"][0]["allowed_actions"].append("resubmit")
        bad_bp["decisions_and_gaps"]["decisions"][-1]["target_ref"] = "view:logical"
        next(v for v in bad_bp["design_views"] if v["view_id"] == "development")["nodes"][0]["acceptance"]["criteria"][0].update({"operation_id": "op-flow-mutate", "outcome_kind": "unknown_timeout", "required_action": "submit_new"})
        canonical.write_text(_dump_yaml(bad_bp), encoding="utf-8")
        c_bad, bad_res = _run_cli(self.root, "check", "--feature", fid, "--outcomes")
        self.assertEqual(1, c_bad, bad_res)
        joined = "\n".join(bad_res["problems"])
        for needle in ("非法挂载位置", "resubmit", "target_ref", "submit_new"):
            self.assertIn(needle, joined)

        # Write full 3-owner candidate and push it WITHOUT swapping back through check --outcomes -> prepare -> receive -> admit
        cand_full = self.root / "doc" / "features" / fid / "blueprint" / "cand-full-r6.yaml"
        cand_full.write_text(_dump_yaml(bp_full), encoding="utf-8")
        canonical.write_text(_dump_yaml(bp_full), encoding="utf-8")
        c_out, out_res = _run_cli(self.root, "check", "--feature", fid, "--outcomes")
        self.assertEqual((0, True, []), (c_out, out_res["ok"], out_res["problems"]), out_res)

        c_prep, p_full = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_full))
        self.assertEqual((0, True), (c_prep, p_full["ok"]), p_full)
        self.assertIn("flow:flow-save", p_full["selected_scopes"])
        (self.root / p_full["reply"]).write_text(self._build_reply(bp_full, p_full["selected_scopes"], blocker_first=False), encoding="utf-8")
        r_sha = _sha(self.root / p_full["reply"])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p_full["task"], "--completion", json.dumps({"invocation": "inv-r6", "state": "completed"}), "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": r_sha, "blocker_count": 0}), "--provider", "offline-r6-reviewer")[0])

        c_adm, adm_full = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p_full["candidate"])
        self.assertEqual((0, True, "pass"), (c_adm, adm_full["ok"], adm_full["admission"]["status"]), adm_full)
        native_chk = _run_node(
            self.root,
            "const { loadNative } = await import(process.argv[1]);"
            "const r = loadNative(process.argv[2]).module('scripts/check-component-blueprint.ts').checkCanonicalComponentBlueprint(process.argv[2], process.argv[3]);"
            "console.log(JSON.stringify({ status: r.status, blockers: r.issues.filter(i => i.severity === 'BLOCKER'), warnings: r.issues.filter(i => i.severity === 'WARNING').length }));",
            ACCESS.resolve().as_uri(), str(self.root), fid,
        )
        self.assertEqual([], native_chk["blockers"], native_chk)

        published = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        self.assertEqual("op-contract-save", published["contracts"][0]["operation_outcomes"][0]["operation_id"])
        pub_rt = next(v for v in published["design_views"] if v["view_id"] == "runtime")
        self.assertEqual("op-flow-mutate", pub_rt["runtime_data_flows"][0]["mutations"][0]["operation_outcomes"][0]["operation_id"])
        pub_dec = next(d for d in published["decisions_and_gaps"]["decisions"] if d["decision_id"] == "dec-local-persist")
        self.assertEqual("op-local-pref", pub_dec["operation_outcomes"][0]["operation_id"])

        _export_evidence("r6-operation-outcomes", {
            "feature": fid, "negative": bad_res, "check_outcomes": out_res, "admit": adm_full, "native_check": native_chk,
            "published_owners": {
                "contract": {"owner": "contract:ctr-limit", "operation_id": published["contracts"][0]["operation_outcomes"][0]["operation_id"]},
                "runtime_mutation": {"owner": "view:runtime/flow:flow-save#mut-1", "operation_id": pub_rt["runtime_data_flows"][0]["mutations"][0]["operation_outcomes"][0]["operation_id"]},
                "local_decision": {"owner": "decision:dec-local-persist", "target_ref": pub_dec["target_ref"], "operation_id": pub_dec["operation_outcomes"][0]["operation_id"]},
            },
        })

    def test_rc8_r1_blueprint_review_single_dispatch_incremental_scopes_and_four_states(self) -> None:
        """rc.8 R1：S3 唯一派单 task.md 自带审查规程与写操作四态；首轮全范围后两次局部修订都按受影响范围增量复派；
        派审进行中正常公共命令不重派；未改结论不丢、该重开的才重开；作者规程形态的单 kind/evidence_refs 明细随候选过原生准入。"""
        fid = "LocalRc8R1"
        self._confirm_local(fid, {"RR/prd.md": ("# 余额刷新\n\n返回首页刷新余额。\n", "RR")})
        canonical = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        feat = self.root / "doc" / "features" / fid
        bp = yaml.safe_load(canonical.read_text(encoding="utf-8"))

        # 0) 作者规程的 story_details 示例是单个合法 kind + evidence_refs；按它写一条真实明细进候选，由原生准入核
        guide_lines = (DEV_EXT / "base" / "hooks" / "blueprint" / "author.md").read_text(encoding="utf-8").splitlines()
        g_start = next(i for i, ln in enumerate(guide_lines) if ln.strip() == "```yaml" and guide_lines[i + 1].strip() == "story_details:")
        g_end = next(i for i in range(g_start + 1, len(guide_lines)) if guide_lines[i].strip() == "```")
        example = yaml.safe_load("\n".join(guide_lines[g_start + 1:g_end]))["story_details"][0]
        self.assertEqual({"id", "kind", "title", "body", "evidence_refs"}, set(example))
        detail = {"id": "detail-balance-refresh-policy", "kind": example["kind"], "title": "余额刷新策略",
                  "body": "余额刷新沿用既有刷新入口，不新增缓存。", "evidence_refs": ["view:logical/node:wallet-balance"]}
        bp["story_details"] = [detail]
        canonical.write_text(_dump_yaml(bp), encoding="utf-8")

        # 1) S3 next 卡自带 hooks/blueprint/reviewer.md 与写操作四态
        c_nxt, nxt = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S3", "review --prepare"), (c_nxt, nxt.get("stage"), nxt.get("next")), nxt)
        self.assertIn("hooks/blueprint/reviewer.md", nxt["card"])
        self.assertIn("写操作四态：明确成功/明确拒绝/部分副作用/结果未知", nxt["card"])

        # 2) 首轮裸 review --prepare：task.md 带规程、四态、短回执，无聊天回全文或第二套命令；规程本身写的是四态
        c_p1, p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "offline-rc8-bp-r1")
        self.assertEqual((0, 1), (c_p1, p1.get("round_id")), p1)
        t1 = (self.root / p1["task"]).read_text(encoding="utf-8")
        self.assertIn("reviewer_guide: `doc/extensions/devops/base/hooks/blueprint/reviewer.md`", t1)
        self.assertIn("写操作四态（明确成功 / 明确拒绝 / 部分副作用 / 结果未知与恢复责任）", t1)
        self.assertIn("禁止把完整报告贴入聊天", t1)
        self.assertNotIn("knowledge-task.mjs", t1)
        reviewer_guide = (DEV_EXT / "base" / "hooks" / "blueprint" / "reviewer.md").read_text(encoding="utf-8")
        self.assertIn("写操作四态（明确成功 / 明确拒绝 / 部分副作用 / 结果未知与恢复者）", reviewer_guide)
        self.assertNotIn("写操作三态", reviewer_guide)

        # 3) 派审进行中：正常公共命令按当前有效候选路由，不重派、不换任务
        _, st_in = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual(("S3", "review --receive"), (st_in["stage"], st_in["next"]), st_in)
        c_nx, nx_in = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S3", "review --receive"), (c_nx, nx_in.get("stage"), nx_in.get("next")), nx_in)
        c_again, p_again = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "offline-rc8-bp-r1")
        self.assertEqual((0, True, p1["task"], 1), (c_again, p_again.get("reused"), p_again.get("task"), p_again.get("round_id")), p_again)
        c_reader, p_reader = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--provider", "offline-rc8-bp-r1")
        self.assertEqual((0, True, p1["task"]), (c_reader, p_reader.get("reused"), p_reader.get("task")), p_reader)
        self.assertEqual(1, _run_cli(self.root, "project", "--feature", fid)[0], "有待定轮次时禁止 project")
        self.assertEqual(1, _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p1["candidate"])[0], "未收件不得准入")
        tasks = sorted(p.relative_to(self.root).as_posix() for p in (feat / "blueprint" / "questioning").rglob("task.md"))
        self.assertEqual([p1["task"]], tasks, "进行中的公共命令不应重派第二份任务")

        rep1 = self.root / p1["reply"]
        rep1.write_text(self._build_reply(bp, p1["selected_scopes"], blocker_first=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p1["task"],
            "--completion", json.dumps({"invocation": "inv-rc8-r1-a", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(rep1), "blocker_count": 0}),
            "--provider", "offline-rc8-bp-r1",
        )[0])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p1["candidate"])[0])
        pub1 = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        self.assertEqual([detail], pub1["story_details"], "作者规程形态的明细随原生准入原样生效")
        pub1_items = {it["scope_ref"]: it for it in pub1["review_summary"]["questioning"]["items"]}
        self.assertEqual(set(p1["selected_scopes"]), set(pub1_items))

        # 4) 第一次局部修订：仅改 logical 视图一处局部决定 → 裸 review --prepare 自动增量缩 scope（不传 --before / --previous-reply）
        bp_rev2 = copy.deepcopy(pub1)
        next(v for v in bp_rev2["design_views"] if v["view_id"] == "logical")["nodes"][0]["target_state"] = "refreshed balance local delta"
        canonical.write_text(_dump_yaml(bp_rev2), encoding="utf-8")
        c_p2, p2 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "offline-rc8-bp-r1")
        self.assertEqual((0, 2), (c_p2, p2.get("round_id")), p2)
        self.assertLess(set(p2["selected_scopes"]), set(p1["selected_scopes"]), (p1["selected_scopes"], p2["selected_scopes"]))
        self.assertIn("view:logical", p2["selected_scopes"])
        t2 = (self.root / p2["task"]).read_text(encoding="utf-8")
        self.assertIn(f"before_candidate: `{p1['candidate']}`", t2)
        self.assertIn(f"previous_reply_path: `{p1['reply']}`", t2)

        rep2 = self.root / p2["reply"]
        rep2.write_text(self._build_reply(bp_rev2, p2["selected_scopes"], blocker_first=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p2["task"],
            "--completion", json.dumps({"invocation": "inv-rc8-r1-b", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(rep2), "blocker_count": 0}),
            "--provider", "offline-rc8-bp-r1",
        )[0])
        c_adm2, adm2 = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p2["candidate"])
        self.assertEqual((0, True), (c_adm2, adm2.get("ok")), adm2)
        pub2 = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        self.assertEqual(set(p1["selected_scopes"]), {it["scope_ref"] for it in pub2["review_summary"]["questioning"]["items"]},
                         "第一次局部修订后首轮结论一项不丢")

        # 5) 第二次局部修订：再改同一节点的另一处局部状态 → 仍只复核受影响范围；派单与收件两端沿用同一份已收累计依据
        bp_rev3 = copy.deepcopy(pub2)
        next(v for v in bp_rev3["design_views"] if v["view_id"] == "logical")["nodes"][0]["current_state"] = "static balance with stale cache"
        canonical.write_text(_dump_yaml(bp_rev3), encoding="utf-8")
        c_p3, p3 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "offline-rc8-bp-r1")
        self.assertEqual((0, 3), (c_p3, p3.get("round_id")), p3)
        t3 = (self.root / p3["task"]).read_text(encoding="utf-8")
        prev_rel = next(ln for ln in t3.splitlines() if ln.startswith("- previous_reply_path:")).split("`")[1]
        prev_items = {it["scope_ref"] for it in json.loads((self.root / prev_rel).read_text(encoding="utf-8"))["items"]}
        outside = set(p1["selected_scopes"]) - set(p2["selected_scopes"])
        self.assertEqual(set(), outside - prev_items,
                         f"第三轮派单沿用的前轮依据不是已收累计依据，缺 {sorted(outside - prev_items)}")
        self.assertEqual(set(p2["selected_scopes"]), set(p3["selected_scopes"]), (p2["selected_scopes"], p3["selected_scopes"]))

        rep3 = self.root / p3["reply"]
        rep3.write_text(self._build_reply(bp_rev3, p3["selected_scopes"], blocker_first=False), encoding="utf-8")
        c_r3, r3 = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p3["task"],
            "--completion", json.dumps({"invocation": "inv-rc8-r1-c", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(rep3), "blocker_count": 0}),
            "--provider", "offline-rc8-bp-r1",
        )
        self.assertEqual(0, c_r3, r3)
        c_adm3, adm3 = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", p3["candidate"])
        self.assertEqual((0, True), (c_adm3, adm3.get("ok")), adm3)
        pub3 = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        items3 = {it["scope_ref"]: it for it in pub3["review_summary"]["questioning"]["items"]}
        self.assertEqual(set(p1["selected_scopes"]), set(items3), "两次局部修订后首轮结论一项不丢")
        for ref in set(p1["selected_scopes"]) - set(p3["selected_scopes"]):
            for field in ("question", "answer", "evidence_refs", "verification_refs", "disposition"):
                self.assertEqual(pub1_items[ref][field], items3[ref][field], f"{ref} 的未改结论应原样保留")
        for ref in p3["selected_scopes"]:
            self.assertEqual({"path": p3["reply"], "sha256": _sha(rep3)}, items3[ref]["review_original"], ref)
if __name__ == "__main__":
    unittest.main()
