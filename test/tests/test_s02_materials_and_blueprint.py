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
import re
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
    b01r2 = os.environ.get("STORY_B01R2_EVIDENCE_DIR")
    if b01r2:
        p = Path(b01r2)
        p.mkdir(parents=True, exist_ok=True)
        (p / f"{name}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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

    def _record_inventory(self, feat: Path, basis: str, *, missing: list[str] | None = None, why: str = "", extra: dict | None = None) -> None:
        doc = {"basis": basis, "missing": list(missing or []), "why": why, **(extra or {})}
        (feat / "AR" / "story-src" / ".material-gaps.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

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
        self._record_inventory(feat, imp["material_basis"])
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
        self.assertEqual(1, _run_cli(self.root, "import", "--feature", fid, "--caption-image", f"doc/features/{fid}/{ui_asset}", "--caption", "主页面截图")[0])
        self.assertEqual(1, _run_cli(self.root, "import", "--feature", fid, "--caption-image", f"doc/features/{fid}/{ui_asset}", "--unused", "本期仅做后端")[0])
        self.assertEqual(1, _run_cli(self.root, "import", "--feature", fid, "--caption-image", f"doc/features/{fid}/{ui_asset}", "--used")[0])
        c_ret, ret = _run_cli(self.root, "import", "--feature", fid, "--retire", "b/note.md")
        self.assertEqual((0, True), (c_ret, ret["ok"]), ret)

        c_inv0, inv0 = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S2", "inventory"), (c_inv0, inv0.get("stage"), inv0.get("next")), inv0)
        self._record_inventory(feat, inv0["basis"])
        c3, nxt = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "wait", "human_question"), (c3, nxt.get("outcome"), nxt.get("kind")), nxt)
        st_file = feat / "AR" / "story-src" / "state.json"
        st_wait = json.loads(st_file.read_text(encoding="utf-8"))
        self.assertEqual(nxt["question"], (st_wait.get("pending_question") or {}).get("id"), st_wait)
        s1_code, s1 = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual(0, s1_code)
        ans_path = feat / "AR" / "story-src" / "answer.json"
        ans_payload = {"id": s1["question"], "basis": s1["basis"], "choice": "confirm_scope", "reply": "确认按本批材料进入蓝图。"}
        ans_path.write_text(json.dumps(ans_payload, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))[0])
        st_done = json.loads(st_file.read_text(encoding="utf-8"))
        self.assertIsNone(st_done.get("pending_question"), st_done)
        self.assertTrue(any(a.get("id") == s1["question"] and a.get("choice") == "confirm_scope" for a in st_done.get("answers", [])), st_done)
        self.assertEqual("confirm_scope", (st_done.get("gate") or {}).get("decision"), st_done)
        self.assertEqual((0, True), _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))[::1][:1] + (_run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_path))[1].get("idempotent"),))

        # S02 §2：材料确认后若存在未读会议 v1，先引导 read-meeting 写入 doc-refresh.md（稳定版本 + 出处），再进入定界
        _, after_conf = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "read-meeting"), (after_conf["stage"], after_conf["next"]), after_conf)
        self.assertTrue(any(m.get("stable_ref") == "meeting:meeting1.docx@v1" for m in after_conf.get("pending_meetings") or []), after_conf)
        self.assertIn("先打开这次新增或换版的会议", after_conf.get("card", ""))
        doc_refresh = feat / "AR" / "story-src" / "doc-refresh.md"
        # D2 反例1：仅写版本号/路径而无 raw/evidence 行界出处，不得放行
        doc_refresh.write_text(
            "### 第一版会议\n\n备货前允许取消。\n\n待核：meeting:meeting1.docx@v1，仍未读取新版，不得沿用旧决定。\n",
            encoding="utf-8",
        )
        _, still_unread = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "read-meeting"), (still_unread["stage"], still_unread["next"]),
                         f"缺行界出处的未读笔记不得通过 read-meeting：{still_unread}")
        # D2 反例2：行界越界不得放行
        doc_refresh.write_text(
            "### M1 越界测试\n\n- 来源：`meeting:meeting1.docx@v1`（raw L1-L999）\n- 本端行动：限额上限保持 5000 元。\n",
            encoding="utf-8",
        )
        _, oob_meet = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "read-meeting"), (oob_meet["stage"], oob_meet["next"]),
                         f"行界越界不得通过 read-meeting：{oob_meet}")
        doc_refresh.write_text(
            "### M1 限额会议判断\n\n"
            "- 来源：`meeting:meeting1.docx@v1`（raw L1–L2）\n"
            "- 本端行动：限额上限保持 5000 元。\n"
            "- 已排除：本期不纳入跨币种换算。\n"
            "- 外方负责但仍约束本端：风控服务执行拦截，本端展示原因。\n"
            "- 尚未定：对账导出周期由运营负责人确认。\n",
            encoding="utf-8",
        )
        _, after_meet1 = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "import --scope"), (after_meet1["stage"], after_meet1["next"]), after_meet1)

        # S02 §2：替换已确认原件先进入 S2 inventory 报出 changed_sources；主会话核实仅属同义补充（missing=[] 且有 why）后保留原确认直达 import --scope
        (inbox / "a" / "note.md").write_text("来自 A 组 v3 补充。\n", encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_imp_inv = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "inventory"), (after_imp_inv["stage"], after_imp_inv["next"]), after_imp_inv)
        self.assertTrue(any(c.get("id") == "local:a/note.md" and c.get("change") == "replaced" for c in after_imp_inv.get("changed_sources") or []), after_imp_inv)
        self._record_inventory(feat, after_imp_inv["basis"], why="核对 a/note.md v3 与原件语义一致，未改变业务承诺", extra={"same_business_commitment": True, "confirmed_basis": s1["basis"]})
        _, after_imp = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "import --scope"), (after_imp["stage"], after_imp["next"]), after_imp)

        # S02 §2：新增 UX 不再按类免盘点，未读新条件须先入 inventory；核实同义后可复用原答
        (inbox / "ui-new.png").write_bytes(PNG_1X1 + b"\n<!-- new-ux-cancel-rule -->")
        cls_doc = json.loads((inbox / ".classify.json").read_text(encoding="utf-8"))
        cls_doc["ui-new.png"] = "UX"
        (inbox / ".classify.json").write_text(json.dumps(cls_doc, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_ux_inv = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "inventory"), (after_ux_inv["stage"], after_ux_inv["next"]), after_ux_inv)
        self.assertTrue(any(c.get("id") == "local:ui-new.png" and c.get("change") == "added" for c in after_ux_inv.get("changed_sources") or []), after_ux_inv)
        self._record_inventory(feat, after_ux_inv["basis"], why="核对 ui-new.png 仅属视觉参考图，未改变既有业务承诺", extra={"same_business_commitment": True, "confirmed_basis": s1["basis"]})
        _, after_ux = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "import --scope"), (after_ux["stage"], after_ux["next"]), after_ux)

        # S02 §2：同路径会议换版（meeting1.docx v2）先报 inventory 变化，确认后再触发 read-meeting（v1 记录不得蒙混 v2）
        _make_docx(inbox / "meeting1.docx", ["发言人A：限额上限调整为 8000 元，备货后可取消且等待退款期间禁止重发。"], image_name="board.png")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_m2_inv = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "inventory"), (after_m2_inv["stage"], after_m2_inv["next"]), after_m2_inv)
        self.assertTrue(any(c.get("id") == "meeting:meeting1.docx" and c.get("change") == "replaced" and c.get("current_version") == 2 for c in after_m2_inv.get("changed_sources") or []), after_m2_inv)
        self._record_inventory(feat, after_m2_inv["basis"], why="会议 v2 已导入，上限与取消口径变化需重新确认范围")
        _, q_m2 = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("wait", "human_question"), (q_m2.get("outcome"), q_m2.get("kind")), q_m2)
        # D1：等待材料确认期间，直接调用 import --scope 与 review --prepare 均须阻断且零写入
        probe_scope = feat / "probe-blocked-scope.json"
        probe_scope.write_text(json.dumps([
            {"item_id": "req-blocked", "kind": "requirement", "source": ids["system:RR:RR1"]["reading"]["path"],
             "authority": {"owner": "需求负责人", "formality": "formal_requirement"}},
        ], ensure_ascii=False), encoding="utf-8")
        st_before_block = st_file.read_bytes()
        c_bl_sc, bl_sc = _run_cli(self.root, "import", "--feature", fid, "--scope", str(probe_scope), "--component", "WalletMain")
        self.assertEqual(1, c_bl_sc, f"等待材料答复时直调 import --scope 必须被拒：{bl_sc}")
        self.assertFalse((feat / "blueprint" / "requirement-source-materialization.json").exists(), "被拒后不得落盘 materialization")
        c_bl_pr, bl_pr = _run_cli(self.root, "review", "--feature", fid, "--target", "blueprint", "--prepare", "--provider", "blocked-prov")
        self.assertEqual(1, c_bl_pr, f"等待材料答复时直调 review --prepare 必须被拒：{bl_pr}")
        self.assertEqual(st_before_block, st_file.read_bytes(), "材料未确认阻断直调时 state.json 必须零写入")
        ans_m2 = feat / "AR" / "story-src" / "answer-m2.json"
        ans_m2.write_text(json.dumps({"id": q_m2["question"], "basis": q_m2["basis"], "choice": "confirm_scope", "reply": "确认采用会议 v2 口径。"}, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_m2))[0])
        _, after_m2_conf = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "read-meeting"), (after_m2_conf["stage"], after_m2_conf["next"]), after_m2_conf)
        self.assertTrue(any(m.get("stable_ref") == "meeting:meeting1.docx@v2" for m in after_m2_conf.get("pending_meetings") or []), after_m2_conf)

        # R1：同话题多源禁止跨会议借用行号出处（同题借证 / 分题 / 两份各有原段三向对照）
        _make_docx(inbox / "meeting2.docx", ["发言人B：补充退款通知模板约束。", "发言人B：需保留失败原因透传。"])
        cls_doc2 = json.loads((inbox / ".classify.json").read_text(encoding="utf-8"))
        cls_doc2["meeting2.docx"] = "MEETING"
        (inbox / ".classify.json").write_text(json.dumps(cls_doc2, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_m3_inv = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "inventory"), (after_m3_inv["stage"], after_m3_inv["next"]), after_m3_inv)
        self._record_inventory(feat, after_m3_inv["basis"], why="新增第二场会议 meeting2.docx，同题对照读会出处绑定", extra={"same_business_commitment": True, "confirmed_basis": q_m2["basis"]})
        base_refresh = doc_refresh.read_text(encoding="utf-8")
        # 1) 同题借证：同一话题仅提及 meeting1@v2，只有 meeting2@v1 有 raw.md:L1-L2 -> meeting1@v2 仍须待读
        doc_refresh.write_text(
            base_refresh
            + "\n### M2 跨会同题\n\n"
            + "- `meeting:meeting1.docx@v2` 被提及\n"
            + "- `meeting:meeting2.docx@v1` 讨论判断 raw.md:L1-L2\n",
            encoding="utf-8",
        )
        _, borrow_res = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "read-meeting"), (borrow_res["stage"], borrow_res["next"]), borrow_res)
        self.assertEqual(["meeting:meeting1.docx@v2"], [m["stable_ref"] for m in borrow_res.get("pending_meetings") or []],
                         f"同题多源不得借用 meeting2 行号放行 meeting1@v2：{borrow_res}")
        # 2) 分题：两场会拆开写，meeting1@v2 仍缺行号 -> 仅待 meeting1@v2
        doc_refresh.write_text(
            base_refresh
            + "\n### M2 话题甲\n\n- `meeting:meeting1.docx@v2` 被提及\n"
            + "\n### M2 话题乙\n\n- `meeting:meeting2.docx@v1`\n- 讨论判断 raw.md:L1-L2\n",
            encoding="utf-8",
        )
        _, split_res = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "read-meeting"), (split_res["stage"], split_res["next"]), split_res)
        self.assertEqual(["meeting:meeting1.docx@v2"], [m["stable_ref"] for m in split_res.get("pending_meetings") or []], split_res)
        # 3) 两份各有原段：同一话题下逐项绑定各自出处 -> 两份均放行
        doc_refresh.write_text(
            base_refresh
            + "\n### M2 跨会同题\n\n"
            + "- `meeting:meeting1.docx@v2` 限额上限更新为 8000 元，等待退款期间禁止重发（raw.md:L1）\n"
            + "- `meeting:meeting2.docx@v1` 补充退款通知模板与失败原因透传（raw.md:L1-L2）\n",
            encoding="utf-8",
        )
        _, after_m2_read = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "import --scope"), (after_m2_read["stage"], after_m2_read["next"]), after_m2_read)

        scope_file = feat / "scope.json"
        # D2 反向校验：同时物化聚合稿（draft:RR/prd.md@vN）不得被误报为 retired_or_removed
        mat_now_d2 = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        draft_rr_path = (mat_now_d2.get("drafts") or {}).get("RR/prd.md", {}).get("versions", [{}])[-1].get("readable", {}).get("path")
        scope_payload = [
            {"item_id": "req-main", "kind": "requirement", "source": ids["system:RR:RR1"]["reading"]["path"],
             "authority": {"owner": "需求负责人", "formality": "formal_requirement"}},
        ]
        if draft_rr_path:
            scope_payload.append({
                "item_id": "req-draft", "kind": "requirement", "source": draft_rr_path,
                "authority": {"owner": "需求负责人", "formality": "formal_requirement"},
            })
        scope_file.write_text(json.dumps(scope_payload, ensure_ascii=False), encoding="utf-8")
        c_sc, sc = _run_cli(self.root, "import", "--feature", fid, "--scope", str(scope_file), "--component", "WalletMain")
        self.assertEqual((0, True), (c_sc, sc["ok"]), sc)
        self.assertTrue((feat / "blueprint" / "requirement-source-materialization.json").is_file())
        _, after_sc = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual("S3", after_sc["stage"], f"有效聚合稿不得误报 retired_or_removed：{after_sc}")

        # S02 §2：已物化来源升版后旧物化不得直接进 S3，须回到 import --scope 重做受影响条目
        (batch / "RR-main.md").write_text("# 钱包限额需求 v2\n\n支持设置日限额并支持备货后取消。\n", encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_rr2_inv = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "inventory"), (after_rr2_inv["stage"], after_rr2_inv["next"]), after_rr2_inv)
        self._record_inventory(feat, after_rr2_inv["basis"], why="RR-main.md v2 仅细化说明，复用材料确认并重做物化", extra={"same_business_commitment": True, "confirmed_basis": q_m2["basis"]})
        _, after_rr2_stale = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "import --scope"), (after_rr2_stale["stage"], after_rr2_stale["next"]), after_rr2_stale)
        self.assertTrue(any(x.get("item_id") == "req-main" and x.get("current_version") == 2 for x in after_rr2_stale.get("stale_scope_items") or []), after_rr2_stale)
        mat_v2 = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        rr_v2 = next(it for it in mat_v2["items"] if it["id"] == "system:RR:RR1")
        scope_file.write_text(json.dumps([
            {"item_id": "req-main", "kind": "requirement", "source": rr_v2["reading"]["path"],
             "authority": {"owner": "需求负责人", "formality": "formal_requirement"}},
        ], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid, "--scope", str(scope_file), "--component", "WalletMain")[0])
        _, after_sc2 = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual("S3", after_sc2["stage"], after_sc2)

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
        same_ux_bytes = PNG_1X1 + b"\n<!-- same-bytes-ux -->"
        (inbox / "ux-active.png").write_bytes(same_ux_bytes)
        (inbox / "ux-ref.png").write_bytes(PNG_1X1 + b"\n<!-- ux-ref -->")
        (inbox / "ux-unused.png").write_bytes(same_ux_bytes)
        (inbox / ".classify.json").write_text('{"RR/prd.md":"RR","team-a/spec.md":"SR","team-b/spec.md":"SR","ux-active.png":"UX","ux-ref.png":"UX","ux-unused.png":"UX"}', encoding="utf-8")

        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        mat_path = feat / "AR" / "story-src" / "materials.json"
        mat_init = json.loads(mat_path.read_text(encoding="utf-8"))
        active_it = next(it for it in mat_init["items"] if it.get("id") == "local:ux-active.png")
        active_src = active_it["source"]["path"]
        active_asset = active_it["assets"][0]["path"]
        ref_asset = next(it["assets"][0]["path"] for it in mat_init["items"] if it.get("id") == "local:ux-ref.png")
        unused_it = next(it for it in mat_init["items"] if it.get("id") == "local:ux-unused.png")
        unused_asset = unused_it["assets"][0]["path"]
        # 注入旧版按 SHA 的 notes[sha].unused 与假图注，同时按新规程只在 doc-refresh.md 按出处+叶子路径排除 ux-unused.png（绝不生成 meeting-notes.json）
        mat_init["notes"] = {active_it["assets"][0]["sha256"]: {"unused": True, "caption": "旧摘要污染"}}
        mat_path.write_text(json.dumps(mat_init, ensure_ascii=False, indent=2), encoding="utf-8")
        (feat / "AR" / "story-src" / "doc-refresh.md").write_text(
            "### M1/T1 限额页面与同字节图采用决定\n\n"
            f"- 已决采用：`local:ux-active.png@v1`（`{active_asset}`）用于限额主页面设置。\n"
            f"- 已决排除：`{unused_it['id']}@v1` 叶子路径 `{unused_asset}`（产品确认本期不纳入）；\n"
            "- 他方建设约束：风控服务负责日累计拦截，但本端必须展示明确超限原因并禁止重复提交。\n"
            "- 未决项：第三方结算对账周期待运营负责人书面确认。\n",
            encoding="utf-8",
        )
        _, inv1 = _run_cli(self.root, "next", "--feature", fid)
        self._record_inventory(feat, inv1["basis"])
        _, q1 = _run_cli(self.root, "next", "--feature", fid)
        # First reply requests supplement, then second reply confirms after updated material
        a1 = feat / "AR" / "story-src" / "a1.json"
        a1.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "supplied", "reply": "先补充 A 组限额修订版。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(a1))[0])
        (inbox / "team-a" / "spec.md").write_text("# A组限额规约 v2\n\n单笔限额 8000。\n", encoding="utf-8")
        _, imp_v2 = _run_cli(self.root, "import", "--feature", fid)
        self._record_inventory(feat, imp_v2["material_basis"])
        _, q2 = _run_cli(self.root, "next", "--feature", fid)
        a2 = feat / "AR" / "story-src" / "a2.json"
        a2.write_text(json.dumps({"id": q2["question"], "basis": q2["basis"], "choice": "confirm_scope", "reply": "按 v2 确认全部来源，冻结范围。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(a2))[0])

        canonical = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        bp = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        base_prov = copy.deepcopy(bp["discovery"]["inputs"]["current_scope_items"][0]["provenance"])
        first_node_id = bp["design_views"][0]["nodes"][0]["node_id"]
        bp["discovery"]["inputs"]["current_scope_items"].append({
            "item_id": "item-ux-active",
            "kind": "requirement",
            "summary": "限额设置页主卡：提交前核验单日累计上限",
            "source_ref": f"doc/features/{fid}/{active_src}",
            "source_sha256": f"sha256:{active_it['source']['sha256']}",
            "provenance": {
                **base_prov,
                "source_ref": f"doc/features/{fid}/{active_src}",
                "source_revision": f"{active_it['id']}@v{active_it.get('version', 1)}",
            },
        })
        bp["discovery"]["requirement_traceability"].append({
            "item_id": "item-ux-active",
            "blueprint_refs": [f"view:logical/node:{first_node_id}"],
        })
        canonical.write_text(_dump_yaml(bp), encoding="utf-8")
        proj = feat / "blueprint" / "component-blueprint.review.md"
        old_c_sha, old_p_sha = _sha(canonical), _sha(proj)

        # R1.a: Reject direct admit when no prepare/receive occurred
        c_no_prep, no_prep = _run_cli(self.root, "review", "--feature", fid, "--admit")
        self.assertEqual(1, c_no_prep, no_prep)
        self.assertEqual((old_c_sha, old_p_sha), (_sha(canonical), _sha(proj)))

        # Prepare Round 1 using canonical candidate; inspect R7 task.md locators
        c_p1, p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "offline-test-reviewer-stub-r1")
        self.assertEqual(0, c_p1, p1)
        self.assertEqual(1, p1["round_id"], p1)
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
        self.assertIn("设计采用图（local:ux-active.png@v1）", task1_txt)
        self.assertNotIn("可查附图/参考图", task1_txt)
        self.assertNotIn("local:ux-ref.png", task1_txt)
        self.assertNotIn(ref_asset, task1_txt)
        self.assertNotIn("local:ux-unused.png", task1_txt)
        self.assertTrue(active_src in task1_txt or active_asset in task1_txt, task1_txt)
        self.assertIn("doc-refresh.md", task1_txt)
        self.assertFalse((feat / "AR" / "story-src" / "meeting-notes.json").exists())
        # 验证同字节两出处分流：notes[sha].unused 不遮蔽已采用的 ux-active.png，且图注仅随自身出处不跨 SHA 投到 ux-unused.png
        mat_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "materials.mjs").resolve().as_uri()
        mat_res = subprocess.run(
            ["node", "--input-type=module", "-e",
             f"const {{ resolveAdoptedMaterials }} = await import({json.dumps(mat_uri)});"
             "const { readBlueprint } = await import(process.argv[3]);"
             "const dr = readBlueprint(process.argv[1], process.argv[2], 'author');"
             "console.log(JSON.stringify(resolveAdoptedMaterials(process.argv[1], process.argv[2], { designRead: dr })));",
             str(self.root), fid, ACCESS.resolve().as_uri()],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        self.assertEqual(0, mat_res.returncode, mat_res.stderr)
        resolved_mat = json.loads(mat_res.stdout)
        adopted_active = next(p for p in resolved_mat["adoptedPrototypes"] if p["relPath"] == active_asset)
        avail_excluded = next(p for p in resolved_mat["availablePrototypes"] if p["relPath"] == unused_asset)
        self.assertEqual("限额设置页主卡：提交前核验单日累计上限", adopted_active["caption"])
        self.assertNotIn("旧摘要污染", adopted_active["caption"])
        self.assertEqual("", avail_excluded["caption"])

        # S02 §4: 报告未落盘时待执行轮次 next 给原任务与核查原调用指引（不默认给必败 receive），嵌套 review.md 相对链接全部可解析
        _, nx_wait = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S3", "review --prepare", "wait_or_dispatch", 1, False, False), (
            nx_wait.get("stage"), nx_wait.get("next"), nx_wait.get("q_action"),
            nx_wait.get("q_round"), nx_wait.get("q_report_present"), nx_wait.get("q_report_receivable"),
        ), nx_wait)
        self.assertIn(p1["task"], nx_wait.get("card", ""))
        self.assertTrue(nx_wait.get("invocation_check_guidance"), nx_wait)
        self.assertNotIn("`story-cli review", nx_wait.get("card", ""))
        p1_rev_rel = p1.get("review") or ""
        self.assertTrue(p1_rev_rel.startswith(f"doc/features/{fid}/blueprint/questioning/") and p1_rev_rel.endswith("/review.md"), p1)
        p1_rev_abs = self.root / p1_rev_rel
        for rel_target in re.findall(r"\]\(([^)#\s]+\.(?:md|png|jpg|jpeg|webp|yaml))\)", p1_rev_abs.read_text(encoding="utf-8")):
            self.assertTrue((p1_rev_abs.parent / rel_target).is_file(), f"嵌套 review.md 相对链接失效：{rel_target}")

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

        # Receive Round 1 blocker -> status/next route to S3 review --prepare (questioning_blocked=True), --admit MUST refuse & keep old canonical + projection
        c_r1, r1 = _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p1["task"], "--completion", comp1, "--receipt", rec1, "--provider", "offline-test-reviewer-stub-r1")
        self.assertEqual((0, 1), (c_r1, r1["blocker_count"]), r1)
        _, nx_blk = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S3", "review --prepare", True), (nx_blk.get("stage"), nx_blk.get("next"), nx_blk.get("questioning_blocked")), nx_blk)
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

        # Prepare Round 2 (same feature revision candidate with explicit fix target; auto cumulative merged-questioning binding)
        bp_v2 = copy.deepcopy(bp)
        next(v for v in bp_v2["design_views"] if v["view_id"] == "logical")["nodes"][0]["target_state"] = "refreshed balance with limit guard"
        cand_v2 = feat / "blueprint" / "cand-r2.yaml"
        cand_v2.write_text(_dump_yaml(bp_v2), encoding="utf-8")
        c_p2, p2 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_v2), "--before", p1["candidate"], "--provider", "offline-test-reviewer-stub-r2")
        self.assertEqual((0, 2), (c_p2, p2["round_id"]), p2)
        task2_txt = (self.root / p2["task"]).read_text(encoding="utf-8")
        self.assertIn(p1["reply"], task2_txt)
        self.assertIn(r1_sha, task2_txt)
        self.assertIn("previous_merged_path:", task2_txt)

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
        self.assertFalse((feat / "blueprint" / ".backups").exists(), "S02 升版不应继续写 .backups/component-blueprint.rN.yaml")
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
        c_reuse, p_reuse = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_v2), "--before", p1["candidate"], "--provider", "offline-test-reviewer-stub-r2")
        self.assertEqual((0, True, p2["task"]), (c_reuse, p_reuse.get("reused"), p_reuse.get("task")), p_reuse)
        c_new, p_new = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--new", "--candidate", str(cand_v2), "--before", p1["candidate"], "--provider", "offline-test-reviewer-stub-r2")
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
        c_new_ok, p_new_ok = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--new", "--candidate", str(cand_v2), "--before", p1["candidate"], "--provider", "offline-test-reviewer-stub-r2")
        self.assertEqual(0, c_new_ok, p_new_ok)
        reply_new_ok = self.root / p_new_ok["reply"]
        reply_new_ok.write_text(self._build_reply(bp_v2, p_new_ok["selected_scopes"], blocker_first=False), encoding="utf-8")
        rec_new = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(reply_new_ok), "blocker_count": 0})
        self.assertEqual(1, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p_new_ok["task"], "--completion", comp2, "--receipt", rec_new, "--provider", "offline-test-reviewer-stub-r2")[0])
        # R1: 必须核 --provider 对齐与幂等重收时 blocker_count 一致性
        self.assertEqual(1, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p_new_ok["task"], "--completion", json.dumps({"invocation": "inv-r2-new", "state": "completed"}), "--receipt", rec_new, "--provider", "wrong-provider")[0])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p_new_ok["task"], "--completion", json.dumps({"invocation": "inv-r2-new", "state": "completed"}), "--receipt", rec_new, "--provider", "offline-test-reviewer-stub-r2")[0])
        rec_new_mismatch = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(reply_new_ok), "blocker_count": 2})
        self.assertEqual(1, _run_cli(self.root, "review", "--feature", fid, "--receive", "--task", p_new_ok["task"], "--completion", json.dumps({"invocation": "inv-r2-new", "state": "completed"}), "--receipt", rec_new_mismatch, "--provider", "offline-test-reviewer-stub-r2")[0])
        self.assertEqual(("S3", "review --admit"), (_run_cli(self.root, "status", "--feature", fid)[1]["stage"], _run_cli(self.root, "status", "--feature", fid)[1]["next"]))
        self.assertEqual(("S3", "review --admit"), (_run_cli(self.root, "next", "--feature", fid)[1]["stage"], _run_cli(self.root, "next", "--feature", fid)[1]["next"]))
        # R1 破除 next -> admit -> reject -> next 死循环：0-blocker 收件后改盘面工作稿，status/next 立即退回 S3 review --prepare
        kept_cand_bytes = cand_v2.read_bytes()
        bp_v2_edited = copy.deepcopy(bp_v2)
        next(v for v in bp_v2_edited["design_views"] if v["view_id"] == "logical")["nodes"][0]["target_state"] = "edited after pass receive"
        cand_v2.write_text(_dump_yaml(bp_v2_edited), encoding="utf-8")
        self.assertEqual(("S3", "review --prepare"), (_run_cli(self.root, "status", "--feature", fid)[1]["stage"], _run_cli(self.root, "status", "--feature", fid)[1]["next"]))
        self.assertEqual(("S3", "review --prepare"), (_run_cli(self.root, "next", "--feature", fid)[1]["stage"], _run_cli(self.root, "next", "--feature", fid)[1]["next"]))
        cand_v2.write_bytes(kept_cand_bytes)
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
        self._record_inventory(lfeat, l_imp["material_basis"])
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
        _, l_imp2 = _run_cli(self.root, "import", "--feature", loc)
        self._record_inventory(lfeat, l_imp2["material_basis"])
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

        # R1 doc & card contract check: --scope on import, 4-field decide schema, no mandatory .positioning.json, topic-as-locator
        skill_md = (DEV_EXT / "base" / "skills" / "story" / "SKILL.md").read_text(encoding="utf-8")
        inbox_md = (DEV_EXT / "base" / "skills" / "story" / "rules" / "inbox_import.md").read_text(encoding="utf-8")
        meeting_md = (DEV_EXT / "base" / "skills" / "story" / "phases" / "meeting-read.md").read_text(encoding="utf-8")
        self.assertIn("story-cli import --scope", skill_md)
        self.assertNotIn("story-cli decide` 记录材料确认与人答，并按 `--scope`", skill_md)
        self.assertIn('"reply"', inbox_md)
        self.assertNotIn("写入 `AR/story-src/.positioning.json`", inbox_md)
        self.assertIn("不再生成或维护 `meeting-notes.json`", meeting_md)
        self.assertIn("若本场原件相对已读版本没有变化，不重做读会", meeting_md)
        self.assertIn("已拍板排除项", meeting_md)
        self.assertIn("外部建设对本端的约束", meeting_md)

        # System gate confirmation requires --scope -> then S3
        _, s_inv = _run_cli(self.root, "next", "--feature", sys_id)
        self._record_inventory(sfeat, s_inv["basis"])
        _, s_q1 = _run_cli(self.root, "next", "--feature", sys_id)
        for fld in ('"id"', '"basis"', '"choice"', '"reply"'):
            self.assertIn(fld, s_q1["card"], s_q1["card"])
        s_ans = sfeat / "AR" / "story-src" / "sans.json"
        s_ans.write_text(json.dumps({"id": s_q1["question"], "basis": s_q1["basis"], "choice": "confirm_scope", "reply": "确认系统取材"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", sys_id, "--input", str(s_ans))[0])
        _, s_need_meet = _run_cli(self.root, "next", "--feature", sys_id)
        self.assertEqual(("S2", "read-meeting"), (s_need_meet["stage"], s_need_meet["next"]), s_need_meet)
        self.assertEqual(3, len(s_need_meet.get("pending_meetings") or []), s_need_meet)
        pending_lines = "\n".join(f"- 来源：`{m['stable_ref']}`（{m['reading_path']}:L1）" for m in (s_need_meet.get("pending_meetings") or []))
        (sfeat / "AR" / "story-src" / "doc-refresh.md").write_text(
            f"### M1 组会结论\n\n{pending_lines}\n- 本端行动：三组会议无冲突。\n",
            encoding="utf-8",
        )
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

        # R1：doc-refresh.md 引用 evidence.md 行界时，核验 evidence.md 真实 SHA-256、corrections_sha256 与 evidence.md 自身行数
        doc_refresh_file = sfeat / "AR" / "story-src" / "doc-refresh.md"
        kept_refresh = doc_refresh_file.read_bytes() if doc_refresh_file.exists() else None
        ev_line_cnt = len(ev_path.read_text(encoding="utf-8").splitlines())
        other_meet_secs = "\n".join(
            f"### 其他会议-{idx}\n- 依据：{it['id']}@v{it['version']}（{it['reading']['path']}:L1）\n- 本端行动：保留现行口径。\n"
            for idx, it in enumerate(mat1["items"])
            if it.get("class") == "MEETING" and it["id"] != m1["id"]
        )
        doc_refresh_file.write_text(
            f"# 读会记录\n\n### 限额复核\n- 依据：{m1['id']}@v{m1['version']}（{m1['evidence']['path']}:L1-L{ev_line_cnt}）\n- 本端行动：按纠偏后限额执行。\n\n{other_meet_secs}\n",
            encoding="utf-8",
        )
        c_ev_ok, st_ev_ok = _run_cli(self.root, "status", "--feature", sys_id)
        self.assertEqual(0, c_ev_ok, st_ev_ok)
        self.assertNotEqual("read-meeting", st_ev_ok.get("next"), f"合法 evidence 引用应放行：{st_ev_ok}")
        # 手改盘面 evidence.md（绕过 --meeting-corrections）→ 立即阻断回 read-meeting
        ev_path.write_text(ev_path.read_text(encoding="utf-8") + "\n篡改未登记行\n", encoding="utf-8")
        c_ev_tamp, st_ev_tamp = _run_cli(self.root, "status", "--feature", sys_id)
        self.assertEqual((0, "read-meeting"), (c_ev_tamp, st_ev_tamp.get("next")), f"盘面 evidence.md 被篡改时必须拦截：{st_ev_tamp}")
        self.assertTrue(any("摘要不符" in str(m.get("reason", "")) for m in (st_ev_tamp.get("pending_meetings") or [])), st_ev_tamp)
        ev_path.write_bytes(saved_ev_bytes)
        if kept_refresh is None:
            doc_refresh_file.unlink(missing_ok=True)
        else:
            doc_refresh_file.write_bytes(kept_refresh)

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

        # Adopted basis reaches the reader via locator (blind first-read: no inline correction reason or answer text before Ch.1 freeze)
        corr_path.write_text(json.dumps([{"line": target_idx, "original": raw_lines[target_idx - 1], "corrected": raw_lines[target_idx - 1].replace("修订", "复核"), "basis": "参会纪要第1项确认"}], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", sys_id, "--meeting-corrections", "--meeting", "a/weekly.docx")[0])
        c_p1, p1 = _run_cli(self.root, "review", "--feature", sys_id, "--prepare", "--reader", "task")
        self.assertEqual((0, False), (c_p1, p1.get("reused")), p1)
        t1_txt = (self.root / p1["task"]).read_text(encoding="utf-8")
        self.assertIn("AR/story-src/materials.json", t1_txt)
        self.assertIn("AR/story-src/state.json#answers", t1_txt)
        self.assertNotIn(f"{m_item['dir']}/raw.md", t1_txt)
        self.assertNotIn("参会纪要第1项确认", t1_txt)
        self.assertNotIn("确认系统取材", t1_txt)
        self.assertNotIn("corrections.json", t1_txt)
        # An un-imported corrections draft does not stale the reader task identity
        corr_path.write_text('{"draft": "not yet imported"}', encoding="utf-8")
        c_p2, p2 = _run_cli(self.root, "review", "--feature", sys_id, "--prepare", "--reader", "task")
        self.assertEqual((0, True, p1["task"]), (c_p2, p2.get("reused"), p2.get("task")), p2)
        # Adopting a new basis while p1 is pending: plain prepare refuses silent overwrite; explicit --target story --new withdrawal opens p3 preserving blind locator format
        corr_path.write_text(json.dumps([{"line": target_idx, "original": raw_lines[target_idx - 1], "corrected": raw_lines[target_idx - 1].replace("修订", "复核"), "basis": "参会纪要第2版复核"}], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", sys_id, "--meeting-corrections", "--meeting", "a/weekly.docx")[0])
        c_blk, blk = _run_cli(self.root, "review", "--feature", sys_id, "--prepare", "--reader", "task")
        self.assertEqual(1, c_blk, blk)
        self.assertIn(p1["task"], str(blk))
        c_p3, p3 = _run_cli(
            self.root, "review", "--feature", sys_id, "--target", "story", "--prepare", "--new",
            "--task", p1["task"],
            "--completion", json.dumps({"invocation": "inv-r4-meeting-withdraw", "state": "cancelled"}),
            "--reason", "meeting corrections updated reading basis",
        )
        self.assertEqual((0, False), (c_p3, p3.get("reused")), p3)
        self.assertNotEqual(p1["textKey"], p3["textKey"])
        t3_txt = (self.root / p3["task"]).read_text(encoding="utf-8")
        self.assertIn("AR/story-src/materials.json", t3_txt)
        self.assertNotIn("参会纪要第2版复核", t3_txt)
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

        # 1) S3 next 卡自带 hooks/blueprint/reviewer.md 与写操作四态；S3 决策落蓝图 decisions_and_gaps.decisions，不使用 pending_question / decide
        c_nxt, nxt = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S3", "review --prepare"), (c_nxt, nxt.get("stage"), nxt.get("next")), nxt)
        st_s3 = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertIsNone(st_s3.get("pending_question"), st_s3)
        s3_bad_dec = feat / "AR" / "story-src" / "s3-bad-decide.json"
        s3_bad_dec.write_text(json.dumps({"id": "s3-design-q", "basis": "s3", "choice": "confirm_scope", "reply": "尝试用 decide 越权回答 S3"}), encoding="utf-8")
        self.assertEqual(1, _run_cli(self.root, "decide", "--feature", fid, "--input", str(s3_bad_dec))[0])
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

        # 3) 派审进行中（报告尚未落盘）：正常公共命令按 wait_or_dispatch 复用原任务并提示核查原调用，不重派、不发必败 receive
        _, st_in = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual(("S3", "review --prepare", "wait_or_dispatch", False), (st_in["stage"], st_in["next"], st_in.get("q_action"), st_in.get("q_report_receivable")), st_in)
        c_nx, nx_in = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S3", "review --prepare", "wait_or_dispatch", False), (c_nx, nx_in.get("stage"), nx_in.get("next"), nx_in.get("q_action"), nx_in.get("q_report_receivable")), nx_in)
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
        self.assertTrue((pub1.get("decisions_and_gaps") or {}).get("decisions"), pub1)
        self.assertIsNone(json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8")).get("pending_question"))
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

        # 5) 第二次局部修订：再改同一节点的另一处局部状态 → 仍只复核受影响范围；派单与收件两端沿用同一份已收累计真源 previous_merged_path
        bp_rev3 = copy.deepcopy(pub2)
        next(v for v in bp_rev3["design_views"] if v["view_id"] == "logical")["nodes"][0]["current_state"] = "static balance with stale cache"
        canonical.write_text(_dump_yaml(bp_rev3), encoding="utf-8")
        c_p3, p3 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "offline-rc8-bp-r1")
        self.assertEqual((0, 3), (c_p3, p3.get("round_id")), p3)
        t3 = (self.root / p3["task"]).read_text(encoding="utf-8")
        prev_reply_rel = next(ln for ln in t3.splitlines() if ln.startswith("- previous_reply_path:")).split("`")[1]
        self.assertEqual(p2["reply"], prev_reply_rel)
        prev_merged_rel = next(ln for ln in t3.splitlines() if ln.startswith("- previous_merged_path:")).split("`")[1]
        self.assertTrue(prev_merged_rel.endswith("merged-questioning.json"), prev_merged_rel)
        prev_items = {it["scope_ref"] for it in json.loads((self.root / prev_merged_rel).read_text(encoding="utf-8"))["items"]}
        outside = set(p1["selected_scopes"]) - set(p2["selected_scopes"])
        self.assertEqual(set(), outside - prev_items,
                         f"第三轮派单沿用的前轮依据不是已收累计依据，缺 {sorted(outside - prev_items)}")
        self.assertEqual(set(p2["selected_scopes"]), set(p3["selected_scopes"]), (p2["selected_scopes"], p3["selected_scopes"]))

        rep3 = self.root / p3["reply"]
        rep3.write_text(self._build_reply(bp_rev3, p3["selected_scopes"], blocker_first=False), encoding="utf-8")
        # 200 字节机械限制退场：携带合法额外空白使回执 > 200 UTF-8 字节仍应正常收件
        rec3_padded = json.dumps({
            "status": "ok",
            "report_path": "reply.md",
            "sha256": _sha(rep3),
            "blocker_count": 0,
        }, indent=2) + (" " * 140)
        self.assertGreater(len(rec3_padded.encode("utf-8")), 200)
        c_r3, r3 = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p3["task"],
            "--completion", json.dumps({"invocation": "inv-rc8-r1-c", "state": "completed"}),
            "--receipt", rec3_padded,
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

        # 6) R2 + R3 合流反例与合法边界（同一已登记节点收口）：
        #    6a) 坏 provenance / 陈旧 reader_guide 一次报阻断且零写 task.md / state.json
        bad_bp = copy.deepcopy(pub3)
        bad_bp["artifact"] = "wrong-artifact@0"
        bad_bp["review_summary"]["reader_guide"] = {
            "source_digest": "sha256:" + ("0" * 64),
            "sections": [{"section": "overview", "title": "旧导引", "prose": "stale", "source_refs": ["/blueprint_id"]}],
        }
        bad_cand = feat / "blueprint" / "bad-cand.yaml"
        bad_cand.write_text(_dump_yaml(bad_bp), encoding="utf-8")
        st_file = feat / "AR" / "story-src" / "state.json"
        st_before = st_file.read_bytes()
        q_count_before = len(list((feat / "blueprint" / "questioning").rglob("task.md")))
        c_bad, bad_res = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(bad_cand), "--provider", "offline-precheck")
        self.assertEqual(1, c_bad, bad_res)
        err_msg = str(bad_res.get("error", {}).get("observed", ""))
        self.assertIn("component_blueprint_artifact_invalid", err_msg)
        self.assertIn("blueprint_reader_guide_stale", err_msg)
        self.assertEqual(st_before, st_file.read_bytes(), "预检阻断不应改写 state.json")
        self.assertEqual(q_count_before, len(list((feat / "blueprint" / "questioning").rglob("task.md"))))

        #    6b) R3：Bad ref + valid gap -> MUST STILL reject (not masked by gap); Mixed local + gap without 统计点 -> reject；
        #        纯外部 gap 统计明细无本端点位表时放行派审；无损标题降级仅告警不阻断（预检必须在无待收轮次前态下运行）
        gap_id = "gap-external-settle"
        base_r3 = copy.deepcopy(pub3)
        base_r3.setdefault("decisions_and_gaps", {}).setdefault("gaps", []).append({
            "gap_id": gap_id, "label": "外部平台结算回执字段", "owner": "third-party-billing",
            "needed_by": "before_release", "unlock_condition": "第三方提供结算字段契约",
            "status": "open_decision", "provenance": copy.deepcopy(base_r3["provenance"]),
        })
        ext_only = copy.deepcopy(base_r3)
        ext_only["story_details"] = [{
            "id": "detail-ext-stat", "kind": "event", "title": "外部结算打点",
            "body": "本端仅观察请求发起，结算点位归第三方待定。", "evidence_refs": [f"gap:{gap_id}"],
        }]
        bad_gap = copy.deepcopy(ext_only)
        bad_gap["review_summary"].pop("reader_guide", None)
        bad_gap["story_details"][0]["evidence_refs"] = [f"gap:{gap_id}", "view:logical/node:missing-node"]
        cand_bad_gap = feat / "blueprint" / "cand-bad-gap.yaml"
        cand_bad_gap.write_text(_dump_yaml(bad_gap), encoding="utf-8")
        c_bg, bg_res = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_bad_gap), "--provider", "offline-r3-bg")
        self.assertEqual(1, c_bg, bg_res)
        self.assertIn("evidence_refs 含无法解析", str(bg_res))

        mixed_gap = copy.deepcopy(ext_only)
        mixed_gap["review_summary"].pop("reader_guide", None)
        mixed_gap["story_details"][0]["evidence_refs"] = ["view:logical/node:wallet-balance", f"gap:{gap_id}"]
        mixed_gap["story_details"][0]["body"] = "   "
        cand_mix = feat / "blueprint" / "cand-mix-gap.yaml"
        cand_mix.write_text(_dump_yaml(mixed_gap), encoding="utf-8")
        c_mix, mix_res = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_mix), "--provider", "offline-r3-mix")
        self.assertEqual(1, c_mix, mix_res)
        self.assertIn("正文为空", str(mix_res))
        self.assertNotIn("reader_guide", str(mix_res))

        # S04b: empty flow in review projection blocks before dispatch; constraintsFact oneOf reports concrete branch error
        contracts_dir = feat / "blueprint" / "contracts"
        contracts_dir.mkdir(parents=True, exist_ok=True)
        se_rel = f"doc/features/{fid}/blueprint/contracts/se-interfaces.yaml"
        map_rel = f"doc/features/{fid}/blueprint/contracts/mappings.yaml"
        ef_prov = copy.deepcopy(base_r3["provenance"])
        (contracts_dir / "se-interfaces.yaml").write_text(_dump_yaml({
            "version": 1, "material": "se",
            "operations": {"opEmptyFlow": {
                "operation_id": "opEmptyFlow", "direction": "request_response", "version": "1.0", "provenance": ef_prov,
            }},
            "dtos": {
                "EmptyReq": {
                    "dto_id": "EmptyReq", "provenance": ef_prov,
                    "fields": [{"field_id": "id", "type": "string", "required": True, "nullable": False, "semantics": "id"}],
                },
                "EmptyResp": {
                    "dto_id": "EmptyResp", "provenance": ef_prov,
                    "fields": [{"field_id": "ok", "type": "boolean", "required": True, "nullable": False, "semantics": "ok"}],
                },
            },
            "errors": {"err": {"items": [{"code": "err-0", "semantics": "ok"}], "provenance": ef_prov}},
            "idempotency": {"op": {"rule": "idempotent"}},
            "nfr": {"ver": {"requirements": ["1.0"]}},
        }), encoding="utf-8")
        (contracts_dir / "mappings.yaml").write_text(_dump_yaml({
            "mappings": {"opEmptyFlow": [
                {"mapping_id": "map-id", "kind": "direct", "source_fields": ["id"],
                 "target_field": "EmptyReq.id", "rule": "direct", "provenance": ef_prov},
                {"mapping_id": "map-ok", "kind": "direct", "source_fields": ["ok"],
                 "target_field": "EmptyResp.ok", "rule": "direct", "provenance": ef_prov},
            ]}
        }), encoding="utf-8")
        empty_flow_bp = copy.deepcopy(base_r3)
        empty_flow_bp["review_summary"].pop("reader_guide", None)
        empty_flow_bp.setdefault("data_domains", []).append({
            "data_domain_id": "dd-empty-flow", "usage": "余额缓存", "retention": "会话",
            "isolation": "用户", "cleanup": "登出", "security": "无敏感字段",
        })
        empty_flow_bp.setdefault("contracts", []).append({
            "contract_id": "ct-empty-flow",
            "provenance": ef_prov,
            "operation": {
                "operation_id": "opEmptyFlow", "direction": "request_response", "version": "1.0",
                "source_ref": f"{se_rel}#/operations/opEmptyFlow",
                "verification_refs": ["AC-001"],
            },
            "request_dto": {
                "dto_id": "EmptyReq", "source_ref": f"{se_rel}#/dtos/EmptyReq",
                "verification_refs": ["AC-001"],
                "fields": [{"field_id": "id", "type": "string", "required": True, "nullable": False,
                            "semantics": "id", "source_ref": f"{se_rel}#/dtos/EmptyReq/fields/0",
                            "verification_refs": ["AC-001"], "provenance": ef_prov}],
            },
            "response_dto": {
                "dto_id": "EmptyResp", "source_ref": f"{se_rel}#/dtos/EmptyResp",
                "verification_refs": ["AC-001"],
                "fields": [{"field_id": "ok", "type": "boolean", "required": True, "nullable": False,
                            "semantics": "ok", "source_ref": f"{se_rel}#/dtos/EmptyResp/fields/0",
                            "verification_refs": ["AC-001"], "provenance": ef_prov}],
            },
            "mappings": [
                {"mapping_id": "map-id", "kind": "direct", "source_fields": ["id"], "target_field": "EmptyReq.id",
                 "rule": "direct", "source_ref": f"{map_rel}#/mappings/opEmptyFlow/0",
                 "verification_refs": ["AC-001"], "provenance": ef_prov},
                {"mapping_id": "map-ok", "kind": "direct", "source_fields": ["ok"], "target_field": "EmptyResp.ok",
                 "rule": "direct", "source_ref": f"{map_rel}#/mappings/opEmptyFlow/1",
                 "verification_refs": ["AC-001"], "provenance": ef_prov},
            ],
            "errors": {"source_ref": f"{se_rel}#/errors/err",
                       "verification_refs": ["AC-001"], "items": [{"code": "err-0", "semantics": "ok"}]},
            "idempotency": {"source_ref": f"{se_rel}#/idempotency/op",
                            "verification_refs": ["AC-001"], "rule": "idempotent"},
            "nfr": {"source_ref": f"{se_rel}#/nfr/ver",
                    "verification_refs": ["AC-001"], "requirements": ["1.0"]},
            "owner": "wallet-team",
            "needed_by": f"{fid}:wallet-main-module",
        })
        rt_view = next(v for v in empty_flow_bp["design_views"] if v.get("view_id") == "runtime")
        rt_view["evolution_impact"] = "changed"
        rt_view.pop("unchanged_evidence", None)
        rt_view["delta"] = "add empty flow"
        rt_view["nodes"] = [{
            "node_id": "rt-balance-node", "owner": "wallet-team",
            "current_state": "static", "target_state": "flow",
            "provenance": ef_prov, "verification_refs": ["AC-001"],
            "design_basis_refs": ["view:logical/node:wallet-balance", "view:runtime/flow:flow-empty-test"],
        }]
        rt_view.setdefault("runtime_data_flows", []).append({
            "flow_id": "flow-empty-test",
            "name": "空流程测试",
            "provenance": ef_prov,
            "data_domain_refs": ["dd-empty-flow"],
            "external_contract_refs": ["contract:ct-empty-flow"],
            "source_of_truth": {
                "authority": "view:logical/node:wallet-balance",
                "persistence": "view:development/node:wallet-main-module",
                "projections_and_caches": ["view:logical/node:wallet-balance"],
                "reconciliation": "云侧覆盖缓存",
            },
            "triggers": [{"kind": "user_entry", "timing": "进入首页", "idempotency": "每次重查"}],
            "initial_load": {
                "initial_load_id": "load-empty", "strategy": "先缓存后远端",
                "owner": "wallet-main", "data_scope": "当前账号", "freshness": "每次重查",
            },
            "state_owner": {"ref": "view:development/node:wallet-main-module", "states": ["idle", "loaded"]},
            "mutations": [],
            "publications": [],
            "subscriptions": [],
            "consumers": [{
                "consumer_id": "cons-empty",
                "ref": "view:development/node:wallet-main-module",
                "initial_load_ref": "initial-load:load-empty",
            }],
            "failure_recovery": {"recovery_id": "rec-empty", "handling": "保留缓存", "retry": "重进重试"},
            "decisions_and_gaps": [],
            "evidence_refs": ["02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets"],
            "verification_refs": ["AC-001"],
            "logical_contract_refs": ["contract:ct-empty-flow"],
            "development_owner_ref": "view:development/node:wallet-main-module",
            "lifecycle_coverage": {},
        })
        empty_flow_bp.setdefault("app_lens", {})["runtime_flow_trigger_assessment"] = {
            k: {"applies": k != "background_system_external_scheduled_write",
                "evidence_refs": ["view:runtime/flow:flow-empty-test"]}
            for k in (
                "persistent_or_remote_ui", "multiple_consumers",
                "background_system_external_scheduled_write", "cold_start_resume_mount_account_switch",
                "user_mutation_refreshes_other_consumers", "cache_sync_freshness_consistency_process_recreation",
            )
        }
        cand_empty_flow = feat / "blueprint" / "cand-empty-flow.yaml"
        cand_empty_flow.write_text(_dump_yaml(empty_flow_bp), encoding="utf-8")
        c_ef, ef_res = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_empty_flow), "--provider", "offline-empty-flow")
        self.assertEqual(1, c_ef, ef_res)
        self.assertIn("review_projection", str(ef_res))

        # 重名空流程投影按标题/版本报告而不猜 flows[k]
        dup_bp = copy.deepcopy(empty_flow_bp)
        dup_rt = next(v for v in dup_bp["design_views"] if v.get("view_id") == "runtime")
        dup_f2 = copy.deepcopy(dup_rt["runtime_data_flows"][0])
        dup_f2["flow_id"] = "flow-empty-dup"
        dup_rt["runtime_data_flows"].append(dup_f2)
        dup_rt["nodes"][0]["design_basis_refs"].append("view:runtime/flow:flow-empty-dup")
        dup_cand = feat / "blueprint" / "cand-dup.yaml"
        dup_cand.write_text(_dump_yaml(dup_bp), encoding="utf-8")
        c_dup, dup_res = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(dup_cand), "--provider", "offline-dup")
        self.assertEqual(1, c_dup, dup_res)
        self.assertIn("未唯一匹配 flow_id", str(dup_res))
        self.assertNotIn("view:runtime/flow:flow-empty-test", str(dup_res))

        # 已证实外部操作 opEmptyFlow 错挂到 mutation 时指回 contracts[0].operation_outcomes
        filled_bp = copy.deepcopy(empty_flow_bp)
        filled_bp["decisions_and_gaps"]["decisions"].append({
            "decision_id": "dec-auth-only", "topic": "本地写策略", "decision": "仅保存本地偏好",
            "status": "decided_with_authority", "owner": "wallet-team", "verification_refs": ["AC-001"],
            "target_ref": "view:logical/node:wallet-balance", "provenance": ef_prov,
        })
        f_rt = next(v for v in filled_bp["design_views"] if v.get("view_id") == "runtime")
        f_rt["runtime_data_flows"][0]["ordered_steps"] = ["用户触发余额刷新并写入本地偏好"]
        f_rt["runtime_data_flows"][0]["publications"] = [{"publication_id": "pub-empty", "timing": "写入后", "semantics": "更新状态", "payload": ["ok"]}]
        f_rt["runtime_data_flows"][0]["consumers"] = [{"consumer_id": "cons-empty", "ref": "view:development/node:wallet-main-module", "initial_load_ref": "initial-load:load-empty", "update_ref": "publication:pub-empty", "consumption": "更新页面"}]
        f_rt["runtime_data_flows"][0]["mutations"] = [{
            "mutation_id": "mut-ext-wrong", "kind": "local",
            "persistence_ref": "view:development/node:wallet-main-module",
            "publication_ref": "publication:pub-empty", "recovery_ref": "recovery:rec-empty",
            "operation_outcomes": [{
                "operation_id": "opEmptyFlow", "authority_ref": "decision:dec-auth-only", "source_refs": ["contract:ct-empty-flow"],
                "outcomes": [{"kind": k, "applicability": "applies", "visible_result": "显示", "allowed_actions": ["ok"], "forbidden_actions": ["retry"], "recovery_owner": "wallet-team", "authority_source": "contract:ct-empty-flow"} for k in ("success", "rejected", "partial_side_effect", "unknown_timeout")],
            }],
        }]
        xm_cand = feat / "blueprint" / "cand-ext-mut.yaml"
        xm_cand.write_text(_dump_yaml(filled_bp), encoding="utf-8")
        c_xm, xm_res = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(xm_cand), "--provider", "offline-xm")
        self.assertEqual(1, c_xm, xm_res)
        self.assertIn("contracts[0].operation_outcomes", str(xm_res))

        km_path = self.root / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
        probe_path = self.root / "doc" / "extensions" / "devops" / "knowledge" / "constraints" / "oneof-probe.md"
        probe_path.parent.mkdir(parents=True, exist_ok=True)
        probe_path.write_text(
            "---\nname: oneof-probe\nkind: constraints\nform: entries\napplies_when: 所有需求\n---\n\n"
            "# OneOf Probe\n\n## 条目\n\n"
            "| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |\n"
            "|---|---|---|---|---|---|---|\n"
            "| PR-01 | 互斥验证探测规则 | 基线 | 所有 | 仅用于结构检查 | 模型：核对 | 无 |\n",
            encoding="utf-8",
        )
        orig_km = km_path.read_text(encoding="utf-8")
        try:
            km_path.write_text("entries:\n  - {path: constraints/oneof-probe.md, enabled: true}\n", encoding="utf-8")
            bad_oneof_bp = copy.deepcopy(base_r3)
            bad_oneof_bp["review_summary"].pop("reader_guide", None)
            bad_oneof_bp["discovery"]["facts"].append({
                "fact_id": "knowledge-oneof-bad",
                "subject": "doc/extensions/devops/knowledge/constraints/oneof-probe.md",
                "value": {"knowledge_kind": "constraints", "outcome": "not_applicable", "rationale": "x", "items": []},
                "provenance": {**copy.deepcopy(base_r3["provenance"]), "source_kind": "knowledge",
                               "source_ref": "doc/extensions/devops/knowledge/constraints/oneof-probe.md"},
            })
            cand_oneof = feat / "blueprint" / "cand-bad-oneof.yaml"
            cand_oneof.write_text(_dump_yaml(bad_oneof_bp), encoding="utf-8")
            c_oo, oo_res = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_oneof), "--provider", "offline-oneof")
            self.assertEqual(1, c_oo, oo_res)
            self.assertIn("分支1", str(oo_res))
            self.assertIn("分支2", str(oo_res))
        finally:
            km_path.write_text(orig_km, encoding="utf-8")

        guide_mod = _run_node(
            self.root,
            f"import * as fs from 'node:fs'; import {{ createRequire }} from 'node:module'; import * as path from 'node:path';"
            f"const [root, raw] = process.argv.slice(1);"
            f"const mod = (await import({json.dumps(ACCESS.resolve().as_uri())})).loadNative(root).module('scripts/utils/blueprint-reader-guide.ts');"
            f"const YAML = createRequire(path.join(root, 'framework/harness/package.json'))('yaml');"
            f"const doc = YAML.parse(raw);"
            f"const d = mod.computeBlueprintReaderGuideSourceDigest(doc);"
            f"console.log(JSON.stringify({{ digest: d }}));",
            str(self.root), _dump_yaml(ext_only),
        )["digest"]
        ext_only["review_summary"]["reader_guide"] = {
            "source_digest": guide_mod,
            "sections": [{"section": "summary", "title": "导读", "prose": "### 无损降级小标题\n\n正文字段说明。", "source_refs": ["/blueprint_id"]}],
        }
        cand_ext = feat / "blueprint" / "cand-ext-gap.yaml"
        cand_ext.write_text(_dump_yaml(ext_only), encoding="utf-8")
        c_ext, p_ext = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_ext), "--provider", "offline-r3-ext")
        self.assertEqual((0, True), (c_ext, p_ext.get("ok")), p_ext)
        self.assertTrue(any("blueprint_reader_guide_heading_demoted" in w for w in p_ext.get("warnings", [])), p_ext)
        # D3：首签尚无报告时动作应为 wait_or_dispatch，不发 receive_command；给出原派词与替代命令
        self.assertEqual("wait_or_dispatch", p_ext.get("pending_action"), p_ext)
        self.assertTrue(p_ext.get("dispatch_prompt"))
        self.assertIsNone(p_ext.get("receive_command"), f"首签无回件不得要求先收件：{p_ext}")
        self.assertIn(p_ext["task"], p_ext.get("replace_command", ""))
        c_pf1, pf1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_bad_gap), "--new", "--full", "--provider", "offline-r3-ext")
        self.assertEqual((0, True, True, p_ext["task"], "wait_or_dispatch"),
                         (c_pf1, pf1.get("reused"), pf1.get("reused_pending"), pf1.get("task"), pf1.get("pending_action")), pf1)
        self.assertTrue(pf1.get("dispatch_prompt"), pf1)
        self.assertIsNone(pf1.get("receive_command"), pf1)

        # R3 事实口径核验：仅挂 gap 的明细不机械推断“纯外部/无端侧义务”，只报事实缺口与责任/解锁信息
        stat_uri = (DEV_EXT / "base" / "hooks" / "shared" / "stat-points.mjs").resolve().as_uri()
        stat_diag = _run_node(
            self.root,
            "import * as fs from 'node:fs';"
            "const [statUri, root, extYaml, badYaml, mixYaml] = process.argv.slice(1);"
            "const { loadNative } = await import(process.argv[6]);"
            "const YAML = loadNative(root).require('yaml');"
            "const sp = await import(statUri);"
            "const runOne = (yml) => {"
            "  const bp = YAML.parse(fs.readFileSync(yml, 'utf8'));"
            "  const res = sp.designStatPoints({ blueprint: bp, scope: new Set(['view:logical/node:wallet-balance']) });"
            "  return { state: res.state, why: res.why, problems: res.problems, lines: sp.statDelivery({ blueprint: bp, scope: new Set(['view:logical/node:wallet-balance']) }, {}) };"
            "};"
            "process.stdout.write(JSON.stringify({ ext: runOne(extYaml), bad: runOne(badYaml), mix: runOne(mixYaml) }));",
            stat_uri, str(self.root), str(cand_ext), str(cand_bad_gap), str(cand_mix), ACCESS.resolve().as_uri(),
        )
        ext_text = stat_diag["ext"]["why"] + "\n" + "\n".join(stat_diag["ext"]["lines"])
        self.assertIn(f"gap:{gap_id}", ext_text)
        self.assertIn("third-party-billing", ext_text)
        self.assertIn("第三方提供结算字段契约", ext_text)
        self.assertNotIn("纯外部", stat_diag["ext"]["why"])
        self.assertNotIn("本施工单位无端侧埋点义务", stat_diag["ext"]["why"])
        self.assertNotIn("不派生本施工单位", ext_text)
        _export_evidence("r3-stat-points-evidence", {"ext": stat_diag["ext"], "bad": stat_diag["bad"], "mix": stat_diag["mix"], "bad_cli": bg_res, "mix_cli": mix_res})

        #    6c) R2：--before 误指当前候选退回全范围并给 scope_fallback_reason；篡改已绑定 previous_merged_path 拒收；
        #        已收轮 merged-questioning.json 被破坏后，同候选重入不返缓存 reused=True 且保留原件重建新轮，也不跨回更早轮
        ext_rep = self.root / p_ext["reply"]
        ext_rep.parent.mkdir(parents=True, exist_ok=True)
        ext_rep.write_text(self._build_reply(ext_only, p_ext["selected_scopes"], blocker_first=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_ext["task"],
            "--completion", json.dumps({"invocation": "inv-ext-1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(ext_rep), "blocker_count": 0}),
            "--provider", "offline-r3-ext",
        )[0])

        bp_r2b = copy.deepcopy(ext_only)
        bp_r2b["review_summary"].pop("reader_guide", None)
        next(v for v in bp_r2b["design_views"] if v["view_id"] == "logical")["nodes"][0]["target_state"] = "r2b mismatched before target"
        cand_r2b = feat / "blueprint" / "cand-r2b.yaml"
        cand_r2b.write_text(_dump_yaml(bp_r2b), encoding="utf-8")
        c_self_bf, p_self_bf = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_r2b), "--before", str(cand_r2b), "--provider", "offline-r3-ext")
        self.assertEqual((0, set(p_ext["selected_scopes"])), (c_self_bf, set(p_self_bf["selected_scopes"])), p_self_bf)
        self.assertIn("scope_fallback_reason", p_self_bf)

        # Tampering p_self_bf's bound previous_merged (Wait: create real bound round then tamper)
        bp_r2c = copy.deepcopy(bp_r2b)
        rep_r2b = self.root / p_self_bf["reply"]
        rep_r2b.write_text(self._build_reply(bp_r2b, p_self_bf["selected_scopes"], blocker_first=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_self_bf["task"],
            "--completion", json.dumps({"invocation": "inv-r2b-ok", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(rep_r2b), "blocker_count": 0}),
            "--provider", "offline-r3-ext",
        )[0])
        merged_r2b_path = self.root / (Path(p_self_bf["task"]).parent / "merged-questioning.json")
        merged_r2b_orig = merged_r2b_path.read_bytes()
        rep_r2b_sha = _sha(rep_r2b)

        # Same-candidate re-entry & idempotent receive on corrupted active round p_self_bf:
        # MUST NOT return cached reused=True or idempotent=True; preserves originals and rebuilds cleanly
        merged_r2b_path.write_text('{"items":[]}\n', encoding="utf-8")
        c_idem_bad, idem_bad = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_self_bf["task"],
            "--completion", json.dumps({"invocation": "inv-r2b-ok", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": rep_r2b_sha, "blocker_count": 0}),
            "--provider", "offline-r3-ext",
        )
        self.assertEqual(1, c_idem_bad, idem_bad)
        merged_r2b_path.write_text('not-json', encoding="utf-8")
        c_re_bad, re_bad = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_r2b), "--provider", "offline-r3-ext")
        self.assertEqual((0, False), (c_re_bad, re_bad.get("reused")), re_bad)
        self.assertIn("rebuild_reason", re_bad)
        self.assertTrue((self.root / p_self_bf["reply"]).is_file(), "重建时应保留受损原件")
        merged_r2b_path.write_bytes(merged_r2b_orig)

        # Explicitly close unreceived rebuild round re_bad while preparing cand_r2d -> binds p_self_bf; then tamper merged_r2b before receive -> reject
        bp_r2d = copy.deepcopy(bp_r2b)
        next(v for v in bp_r2d["design_views"] if v["view_id"] == "logical")["nodes"][0]["target_state"] = "r2d bound delta"
        cand_r2d = feat / "blueprint" / "cand-r2d.yaml"
        cand_r2d.write_text(_dump_yaml(bp_r2d), encoding="utf-8")
        c_p2d_ok, p_p2d = _run_cli(
            self.root, "review", "--feature", fid, "--target", "blueprint", "--prepare", "--new",
            "--candidate", str(cand_r2d), "--task", re_bad["task"],
            "--completion", json.dumps({"invocation": "inv-rebad-close", "state": "cancelled"}),
            "--reason", "结束损坏重建测试轮", "--provider", "offline-r3-ext",
        )
        self.assertEqual(0, c_p2d_ok, p_p2d)
        self.assertTrue(p_p2d.get("previous_merged_path"))
        merged_r2b_path.write_text('{"items":[]}\n', encoding="utf-8")
        rep_r2d = self.root / p_p2d["reply"]
        rep_r2d.write_text(self._build_reply(bp_r2d, p_p2d["selected_scopes"], blocker_first=False), encoding="utf-8")
        c_tamper_r, tamper_r = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_p2d["task"],
            "--completion", json.dumps({"invocation": "inv-r2d-tamper", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(rep_r2d), "blocker_count": 0}),
            "--provider", "offline-r3-ext",
        )
        self.assertEqual(1, c_tamper_r, tamper_r)
        self.assertIn("累计质询真源", str(tamper_r))

        # 前置依赖完整且磁盘已有可收 reply.md 时，拒绝撤回；前置已破坏时无需删 reply.md 即可显式撤回重派且保留磁盘报告原件
        merged_r2b_path.write_bytes(merged_r2b_orig)
        c_wd_blk, wd_blk = _run_cli(
            self.root, "review", "--feature", fid, "--target", "blueprint", "--prepare", "--new",
            "--task", p_p2d["task"], "--completion", json.dumps({"invocation": "inv-r2d-wd-blk", "state": "cancelled"}),
            "--reason", "尝试带有效报告撤回",
        )
        self.assertEqual(1, c_wd_blk, wd_blk)
        self.assertIn("禁止借撤回跳过收件", str(wd_blk))
        merged_r2b_path.write_text('{"items":[]}\n', encoding="utf-8")
        bp_r2e = copy.deepcopy(bp_r2d)
        next(v for v in bp_r2e["design_views"] if v["view_id"] == "logical")["nodes"][0]["target_state"] = "r2e delta"
        cand_r2e = feat / "blueprint" / "cand-r2e.yaml"
        cand_r2e.write_text(_dump_yaml(bp_r2e), encoding="utf-8")
        c_fb, p_fb = _run_cli(
            self.root, "review", "--feature", fid, "--target", "blueprint", "--prepare", "--new",
            "--candidate", str(cand_r2e), "--task", p_p2d["task"],
            "--completion", json.dumps({"invocation": "inv-r2d-wd-ok", "state": "cancelled"}),
            "--reason", "依赖真源损坏后明确撤回重派", "--provider", "offline-r3-ext",
        )
        self.assertTrue(rep_r2d.is_file(), "依赖损坏撤回后仍须保留磁盘报告原件")
        self.assertEqual((0, set(p_ext["selected_scopes"])), (c_fb, set(p_fb["selected_scopes"])), p_fb)
        self.assertIn("scope_fallback_reason", p_fb)
        self.assertNotIn("previous_merged_path", p_fb)
        merged_r2b_path.write_bytes(merged_r2b_orig)

        # 正例：flow 带 external_contract_refs 时本地 mutation 与仅 authority_ref 不误判；
        # 且无 --provider 不放开通配（默认 independent-reviewer）、改 --provider 复用同轮、错 --provider 拒收、质询期间工作稿变更四处一致路由到 review --prepare
        ok_bp = copy.deepcopy(filled_bp)
        ok_rt = next(v for v in ok_bp["design_views"] if v.get("view_id") == "runtime")
        ok_rt["runtime_data_flows"][0]["mutations"][0]["operation_outcomes"][0]["operation_id"] = "opLocalCacheSave"
        ok_rt["runtime_data_flows"][0]["mutations"][0]["operation_outcomes"][0]["source_refs"] = [se_rel]
        ok_bp["decisions_and_gaps"]["decisions"][-1]["operation_outcomes"] = [{
            "operation_id": "opPrefWrite", "source_refs": [se_rel], "authority_ref": "decision:dec-auth-only",
            "outcomes": [{"kind": k, "applicability": "applies", "visible_result": "显示", "allowed_actions": ["ok"], "forbidden_actions": ["dup"], "recovery_owner": "wallet-team", "authority_source": "decision:dec-auth-only"} for k in ("success", "rejected", "partial_side_effect", "unknown_timeout")],
        }]
        ok_cand = feat / "blueprint" / "cand-ok-mut.yaml"
        ok_cand.write_text(_dump_yaml(ok_bp), encoding="utf-8")
        c_om, om_res = _run_cli(
            self.root, "review", "--feature", fid, "--target", "blueprint", "--prepare", "--new",
            "--task", p_fb["task"],
            "--completion", json.dumps({"invocation": "inv-r2e-wd-ok", "state": "cancelled"}),
            "--reason", "核验合法本地 mutation、默认 provider 与工作稿变更分流",
            "--candidate", str(ok_cand),
        )
        self.assertEqual((0, "independent-reviewer"), (c_om, om_res.get("provider")), om_res)
        c_om_re, om_re = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "other-provider")
        self.assertEqual((0, True, om_res["task"]), (c_om_re, om_re.get("reused"), om_re.get("task")), om_re)

        ok_rep = self.root / om_res["reply"]
        ok_rep.parent.mkdir(parents=True, exist_ok=True)
        ok_rep.write_text(self._build_reply(ok_bp, om_res["selected_scopes"], blocker_first=False), encoding="utf-8")
        ok_rec = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(ok_rep), "blocker_count": 0})
        self.assertEqual(1, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", om_res["task"],
            "--completion", json.dumps({"invocation": "inv-om-wrong-prov", "state": "completed"}),
            "--receipt", ok_rec, "--provider", "wrong-prov",
        )[0])
        ok_bp["updated_at"] = "2026-12-13T02:00:00Z"
        ok_cand.write_text(_dump_yaml(ok_bp), encoding="utf-8")
        c_om_rx1, om_rx1 = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", om_res["task"],
            "--completion", json.dumps({"invocation": "inv-om-draft-edit", "state": "completed"}),
            "--receipt", ok_rec, "--provider", "independent-reviewer",
        )
        self.assertEqual((0, False, "prepare"), (c_om_rx1, om_rx1.get("admissible"), om_rx1.get("next_action")), om_rx1)
        self.assertIn("--prepare", om_rx1.get("next_command", ""))
        c_om_rx2, om_rx2 = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", om_res["task"],
            "--completion", json.dumps({"invocation": "inv-om-draft-edit", "state": "completed"}),
            "--receipt", ok_rec, "--provider", "independent-reviewer",
        )
        self.assertEqual((0, True, False, "prepare"), (c_om_rx2, om_rx2.get("idempotent"), om_rx2.get("admissible"), om_rx2.get("next_action")), om_rx2)
        self.assertEqual(("S3", "review --prepare"), (_run_cli(self.root, "next", "--feature", fid)[1].get("stage"), _run_cli(self.root, "next", "--feature", fid)[1].get("next")))
        txt_rx = subprocess.run(
            ["node", str(CLI), "review", "--feature", fid, "--receive", "--task", om_res["task"],
             "--completion", json.dumps({"invocation": "inv-om-draft-edit", "state": "completed"}), "--receipt", ok_rec,
             "--provider", "independent-reviewer", "--project-root", str(self.root)],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, txt_rx.returncode, txt_rx.stderr)
        self.assertIn("admissible=false", txt_rx.stdout)
        self.assertIn("next_action=prepare", txt_rx.stdout)
        self.assertIn("--prepare", txt_rx.stdout)

    def test_s02_collect_reader_sources_strict_matching_traceability_and_gaps(self) -> None:
        """S02：strict blueprintId 匹配无 [0] 兜底、坏 materials.json 显式报缺口、discovery.requirement_traceability 引图入单且不扫未采用图、错/未写候选零落盘且只读 status 不变。"""
        fid = "LOCAL-S02-STRICT"
        feat = self.root / "doc" / "features" / fid
        inbox = feat / "inbox"
        (inbox / "RR").mkdir(parents=True, exist_ok=True)
        (inbox / "RR" / "prd.md").write_text("# 严格匹配需求\n\n核对图与来源索引。\n", encoding="utf-8")
        (inbox / "ux-trace.png").write_bytes(PNG_1X1 + b"\n<!-- trace -->")
        (inbox / "ux-unadopted.png").write_bytes(PNG_1X1 + b"\n<!-- unadopted -->")
        (inbox / ".classify.json").write_text('{"RR/prd.md":"RR","ux-trace.png":"UX","ux-unadopted.png":"UX"}', encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        mat_path = feat / "AR" / "story-src" / "materials.json"
        mat_doc = json.loads(mat_path.read_text(encoding="utf-8"))
        trace_it = next(it for it in mat_doc["items"] if it.get("id") == "local:ux-trace.png")
        unadopted_it = next(it for it in mat_doc["items"] if it.get("id") == "local:ux-unadopted.png")
        trace_src = trace_it["source"]["path"]
        trace_asset = trace_it["assets"][0]["path"]
        unadopted_asset = unadopted_it["assets"][0]["path"]

        # R3 Rev15: 未写 .material-gaps.json 时 next 必须返回 S2 inventory（含本轮 basis 与盘点路径，零签发确认题）
        c_inv, inv_card = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S2", "action", "inventory"), (c_inv, inv_card.get("stage"), inv_card.get("outcome"), inv_card.get("next")), inv_card)
        self.assertTrue(inv_card.get("basis"), inv_card)
        self.assertIn(".material-gaps.json", inv_card.get("card", ""))
        self.assertIn(inv_card["basis"], inv_card.get("card", ""))
        self.assertIsNone(json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8")).get("pending_question"))
        # 写入匹配本轮 basis 的盘点记录后，next 才签发真实材料确认题
        (feat / "AR" / "story-src" / ".material-gaps.json").write_text(
            json.dumps({"basis": inv_card["basis"], "missing": [], "why": ""}, ensure_ascii=False), encoding="utf-8"
        )
        _, q1 = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "wait"), (q1.get("stage"), q1.get("outcome")), q1)
        self.assertTrue(q1.get("card"), q1)
        for opt in (q1.get("options") or []):
            key = opt if isinstance(opt, str) else (opt.get("key") or opt.get("choice") or opt.get("value") or "")
            if key:
                self.assertIn(key, q1["card"], f"S2 普通 card 输出必须包含可选 choice key {key}：{q1['card']}")
        if q1.get("prompt"):
            self.assertIn(q1["prompt"], q1["card"], f"S2 普通 card 输出必须包含本轮原题：{q1['card']}")
        ans = feat / "AR" / "story-src" / "ans.json"
        ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))[0])

        # S02 §2: 按“新增未采用图 → 新增含取消条件的会议 → 新 RR”逐次调用 import 和 next，区分三个动作；
        # ① 新增视觉库存图不再按类豁免，先入 S2 inventory；主会话核实未改业务承诺（same_business_commitment + why）后保留原确认直达 S3（不重复问用户）
        (inbox / "extra-unused-inv.png").write_bytes(PNG_1X1 + b"unused")
        (inbox / ".classify.json").write_text(
            '{"RR/prd.md":"RR","ux-trace.png":"UX","ux-unadopted.png":"UX","extra-unused-inv.png":"UX"}', encoding="utf-8"
        )
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_unused_inv = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "action", "inventory"), (after_unused_inv.get("stage"), after_unused_inv.get("outcome"), after_unused_inv.get("next")),
                         f"新增 UX 须先经盘点不得按类跳过：{after_unused_inv}")
        self.assertTrue(any(c.get("id") == "local:extra-unused-inv.png" and c.get("change") == "added" for c in (after_unused_inv.get("changed_sources") or [])), after_unused_inv)
        (feat / "AR" / "story-src" / ".material-gaps.json").write_text(
            json.dumps({
                "basis": after_unused_inv["basis"], "missing": [],
                "same_business_commitment": True, "confirmed_basis": q1["basis"],
                "why": "extra-unused-inv.png 经核实仅属备用视觉库存，未改变既有业务承诺",
            }, ensure_ascii=False), encoding="utf-8"
        )
        _, after_unused = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual("S3", after_unused.get("stage"), f"核实同义未采用库存后应保留原确认回到 S3：{after_unused}")

        # ② 新增含取消条件的会议 -> 先入 S2 inventory 确认材料，材料确认后再触发 S2 read-meeting（写入稳定版本 meeting:cancel-meeting.docx@v1 后才进 S3）
        _make_docx(inbox / "cancel-meeting.docx", ["评审会议纪要", "取消条件：支付已扣款后禁止前端静默取消，须走退款确认。"])
        (inbox / ".classify.json").write_text(
            '{"RR/prd.md":"RR","ux-trace.png":"UX","ux-unadopted.png":"UX","extra-unused-inv.png":"UX","cancel-meeting.docx":"MEETING"}',
            encoding="utf-8",
        )
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_meeting_inv = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "action", "inventory"), (after_meeting_inv.get("stage"), after_meeting_inv.get("outcome"), after_meeting_inv.get("next")),
                         f"新增业务会议须先经盘点确认：{after_meeting_inv}")
        self.assertTrue(any(c.get("id") == "meeting:cancel-meeting.docx" and c.get("change") == "added" for c in (after_meeting_inv.get("changed_sources") or [])), after_meeting_inv)
        (feat / "AR" / "story-src" / ".material-gaps.json").write_text(
            json.dumps({"basis": after_meeting_inv["basis"], "missing": [], "why": "新增取消条件会议，需确认纳入范围"}, ensure_ascii=False), encoding="utf-8"
        )
        _, q_meet = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "wait"), (q_meet.get("stage"), q_meet.get("outcome")), q_meet)
        ans.write_text(json.dumps({"id": q_meet["question"], "basis": q_meet["basis"], "choice": "confirm_scope", "reply": "确认会议取消条件"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))[0])
        _, after_meeting = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "action", "read-meeting"), (after_meeting.get("stage"), after_meeting.get("outcome"), after_meeting.get("next")),
                         f"材料确认后未读会议须进入 read-meeting：{after_meeting}")
        self.assertTrue(any(m.get("stable_ref") == "meeting:cancel-meeting.docx@v1" for m in (after_meeting.get("pending_meetings") or [])), after_meeting)
        self.assertIn("doc-refresh.md", after_meeting.get("card", ""))
        self.assertIn("meeting-read.md", after_meeting.get("card", ""))
        (feat / "AR" / "story-src" / "doc-refresh.md").write_text(
            "# 会议纪要整理\n\n"
            "### M1/T1 取消条件与同一话题三分法\n\n"
            "- 取消条件：支付已扣款后须走退款确认（来源 `meeting:cancel-meeting.docx@v1`，raw L1–L2）。\n"
            "- 已决排除：不开放批量导出（产品授权依据：prd.md#L3）。\n"
            "- 他方约束：风控审核外部执行，本端禁止失败直接重试并显示等待中。\n"
            "- 未决项：合作方回调超时间隔待运营补充。\n",
            encoding="utf-8",
        )
        self.assertFalse((feat / "AR" / "story-src" / "meeting-notes.json").exists())
        _, after_meet_done = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual("S3", after_meet_done.get("stage"), after_meet_done)

        # ③ 新增业务原件 RR -> 必须回 S2 inventory（带 change=added，不得直接进 S3）
        (inbox / "extra-rr.md").write_text("# 补充需求\n\n退款失败后允许 24 小时内人工申诉。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text(
            '{"RR/prd.md":"RR","ux-trace.png":"UX","ux-unadopted.png":"UX","extra-unused-inv.png":"UX","cancel-meeting.docx":"MEETING","extra-rr.md":"RR"}',
            encoding="utf-8",
        )
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_rr_add = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "action", "inventory"), (after_rr_add.get("stage"), after_rr_add.get("outcome"), after_rr_add.get("next")),
                         f"新增 RR 业务原件不得直接进 S3：{after_rr_add}")
        self.assertTrue(any(c.get("id") == "local:extra-rr.md" and c.get("change") == "added" for c in (after_rr_add.get("changed_sources") or [])), after_rr_add)
        (feat / "AR" / "story-src" / ".material-gaps.json").write_text(
            json.dumps({"basis": after_rr_add["basis"], "missing": [], "why": ""}, ensure_ascii=False), encoding="utf-8"
        )
        _, q_rr_add = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "wait"), (q_rr_add.get("stage"), q_rr_add.get("outcome")), q_rr_add)
        ans.write_text(json.dumps({"id": q_rr_add["question"], "basis": q_rr_add["basis"], "choice": "confirm_scope", "reply": "确认新增 RR"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))[0])

        # ④ 修改已确认 PRD 业务承诺 -> 重入 S2 inventory（change=replaced）
        (inbox / "RR" / "prd.md").write_text("# 需求\n\n出货前显示取消按钮并撤回订单。\n", encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, after_prd_chg = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "inventory"), (after_prd_chg.get("stage"), after_prd_chg.get("next")),
                         f"已确认 PRD 业务承诺变更后不得直接进 S3：{after_prd_chg}")
        self.assertTrue(any(c.get("id") == "local:RR/prd.md" and c.get("change") == "replaced" for c in (after_prd_chg.get("changed_sources") or [])), after_prd_chg)
        (feat / "AR" / "story-src" / ".material-gaps.json").write_text(
            json.dumps({"basis": after_prd_chg["basis"], "missing": [], "why": ""}, ensure_ascii=False), encoding="utf-8"
        )
        _, q1b = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "wait"), (q1b.get("stage"), q1b.get("outcome")), q1b)
        ans.write_text(json.dumps({"id": q1b["question"], "basis": q1b["basis"], "choice": "confirm_scope", "reply": "确认变更后 PRD"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))[0])

        # R3 Rev15: 同路径普通 .docx 与 MEETING 互换归类走同一预检阻断
        _make_docx(inbox / "reclass-check.docx", ["会议或普通文档"])
        (inbox / ".classify.json").write_text(
            '{"RR/prd.md":"RR","ux-trace.png":"UX","ux-unadopted.png":"UX","extra-unused-inv.png":"UX","cancel-meeting.docx":"MEETING","extra-rr.md":"RR","reclass-check.docx":"RR"}', encoding="utf-8"
        )
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        (inbox / ".classify.json").write_text(
            '{"RR/prd.md":"RR","ux-trace.png":"UX","ux-unadopted.png":"UX","extra-unused-inv.png":"UX","cancel-meeting.docx":"MEETING","extra-rr.md":"RR","reclass-check.docx":"MEETING"}', encoding="utf-8"
        )
        c_recls, recls_out = _run_cli(self.root, "import", "--feature", fid)
        self.assertEqual(1, c_recls, f"同路径 RR->MEETING 改类必须被统一预检阻断：{recls_out}")
        self.assertIn("不可直接改归为 MEETING", str(recls_out))
        (inbox / ".classify.json").write_text(
            '{"RR/prd.md":"RR","ux-trace.png":"UX","ux-unadopted.png":"UX","extra-unused-inv.png":"UX","cancel-meeting.docx":"MEETING","extra-rr.md":"RR","reclass-check.docx":"RR"}', encoding="utf-8"
        )
        # 核实 reclass-check.docx 导入后走一次盘点与确认（使后续 S3 蓝图质询处于已确认基线）
        _, after_recls_inv = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "inventory"), (after_recls_inv.get("stage"), after_recls_inv.get("next")), after_recls_inv)
        (feat / "AR" / "story-src" / ".material-gaps.json").write_text(
            json.dumps({
                "basis": after_recls_inv["basis"], "missing": [],
                "why": "reclass-check.docx 仅作归类回归核对，未改变既有业务承诺",
                "same_business_commitment": True, "confirmed_basis": q1b["basis"],
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        mat_doc = json.loads(mat_path.read_text(encoding="utf-8"))

        canonical = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        bp = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        # Image cited ONLY via discovery.requirement_traceability (not current_scope_items)
        bp["discovery"]["requirement_traceability"][0]["source_ref"] = f"doc/features/{fid}/{trace_src}"
        cand = feat / "blueprint" / "cand-trace.yaml"
        cand.write_text(_dump_yaml(bp), encoding="utf-8")

        # Negative 2: invalid candidate fails with zero write and read-only status unchanged (tested before opening pending round)
        st_before = (feat / "AR" / "story-src" / "state.json").read_bytes()
        c_st_before, st_ro_before = _run_cli(self.root, "status", "--feature", fid)
        bad_cand = feat / "blueprint" / "cand-bad.yaml"
        bad_cand.write_text(":::\n  [unclosed", encoding="utf-8")
        c_bad, bad_out = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(bad_cand), "--provider", "off-bad")
        self.assertEqual(1, c_bad, bad_out)
        self.assertEqual(st_before, (feat / "AR" / "story-src" / "state.json").read_bytes())
        c_st_after, st_ro_after = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual((c_st_before, st_ro_before.get("stage"), st_ro_before.get("next")),
                         (c_st_after, st_ro_after.get("stage"), st_ro_after.get("next")))

        cancel_meeting_it = next(it for it in mat_doc["items"] if it.get("id") == "meeting:cancel-meeting.docx")
        c_p1, p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand), "--provider", "off-strict-1")
        self.assertEqual(0, c_p1, p1)
        t1 = (self.root / p1["task"]).read_text(encoding="utf-8")
        self.assertIn("设计采用图", t1)
        self.assertIn(trace_asset, t1)
        self.assertIn("doc-refresh.md", t1)
        self.assertNotIn("meeting-notes.json", t1)
        self.assertIn(cancel_meeting_it["source"]["path"], t1)
        self.assertIn(cancel_meeting_it["reading"]["path"], t1)
        self.assertNotIn("local:ux-unadopted.png", t1)
        self.assertNotIn(unadopted_asset, t1)
        self.assertNotIn("可查附图/参考图", t1)

        # Negative 1: swapped adopted version (item points to v99 while inventory only has v1) -> zero-write rejection before task creation
        cand_swap = feat / "blueprint" / "cand-swap.yaml"
        bp_swap = copy.deepcopy(bp)
        bp_swap["discovery"]["requirement_traceability"][0]["source_ref"] = f"doc/features/{fid}/{unadopted_it['source']['path']}@v99"
        cand_swap.write_text(_dump_yaml(bp_swap), encoding="utf-8")
        st_before_swap = (feat / "AR" / "story-src" / "state.json").read_bytes()
        q_files_before_swap = sorted(p.relative_to(feat).as_posix() for p in (feat / "blueprint" / "questioning").rglob("*") if p.is_file())
        c_p2, p2 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--new", "--task", p1["task"],
                            "--completion", json.dumps({"invocation": "inv-s02-wd-1", "state": "cancelled"}),
                            "--reason", "switch to swap check", "--candidate", str(cand_swap), "--provider", "off-strict-2")
        self.assertEqual(1, c_p2, f"错版 @v99 必须在派单前零写阻断：{p2}")
        self.assertIn("@v99", str(p2))
        self.assertEqual(st_before_swap, (feat / "AR" / "story-src" / "state.json").read_bytes(), "错版阻断不得改写 state.json")
        self.assertEqual(q_files_before_swap, sorted(p.relative_to(feat).as_posix() for p in (feat / "blueprint" / "questioning").rglob("*") if p.is_file()),
                         "错版阻断不得生成新 task.md")

        # Negative 1b: same stable path with declared wrong material version in provenance -> zero-write rejection
        cand_same_path_badver = feat / "blueprint" / "cand-same-path-badver.yaml"
        bp_sp_bad = copy.deepcopy(bp)
        bp_sp_bad["discovery"]["requirement_traceability"][0]["provenance"] = {
            **(bp_sp_bad["discovery"]["requirement_traceability"][0].get("provenance") or {}),
            "source_revision": "local:ux-trace.png@v99",
        }
        cand_same_path_badver.write_text(_dump_yaml(bp_sp_bad), encoding="utf-8")
        c_sp_bad, sp_bad = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new", "--task", p1["task"],
            "--completion", json.dumps({"invocation": "inv-s02-wd-1b", "state": "cancelled"}),
            "--reason", "same path wrong material version", "--candidate", str(cand_same_path_badver), "--provider", "off-strict-2b",
        )
        self.assertEqual(1, c_sp_bad, f"同稳定路径声明错材料版号必须在派单前零写阻断：{sp_bad}")
        self.assertIn("v99", str(sp_bad))
        self.assertEqual(st_before_swap, (feat / "AR" / "story-src" / "state.json").read_bytes())

        # Negative 3: corrupt materials.json -> zero-write rejection before task creation; recover valid manifest -> dispatch succeeds
        orig_mat_bytes = mat_path.read_bytes()
        try:
            mat_path.write_text("{corrupt-json", encoding="utf-8")
            c_p3, p3 = _run_cli(
                self.root, "review", "--feature", fid, "--prepare", "--new",
                "--task", p1["task"],
                "--completion", json.dumps({"invocation": "inv-s02-wd-2", "state": "cancelled"}),
                "--reason", "test corrupt materials gap", "--candidate", str(cand), "--provider", "off-strict-3",
            )
            self.assertEqual(1, c_p3, f"损坏 materials.json 必须在派单前零写阻断：{p3}")
            self.assertTrue("materials.json" in str(p3) or "材料索引" in str(p3), p3)
            self.assertEqual(st_before_swap, (feat / "AR" / "story-src" / "state.json").read_bytes())
            self.assertEqual(q_files_before_swap, sorted(p.relative_to(feat).as_posix() for p in (feat / "blueprint" / "questioning").rglob("*") if p.is_file()))
        finally:
            mat_path.write_bytes(orig_mat_bytes)

        # Positive contrast: external revision string (not material version) on same stable path + two distinct objects referencing same physical image
        cand_ext_rev = feat / "blueprint" / "cand-ext-rev-and-two-actions.yaml"
        bp_ext = copy.deepcopy(bp)
        bp_ext["discovery"]["requirement_traceability"][0]["provenance"] = {
            **(bp_ext["discovery"]["requirement_traceability"][0].get("provenance") or {}),
            "source_revision": "ext-rev-2026-12",
        }
        bp_ext["discovery"]["facts"].append({
            "fact_id": "fact-img-action-one",
            "subject": "action-one",
            "value": "同一原型图用于动作一入口状态",
            "provenance": {
                **(bp_ext["discovery"]["facts"][0]["provenance"]),
                "source_kind": "product_requirement",
                "source_ref": f"doc/features/{fid}/{trace_src}",
                "source_revision": "ext-rev-2026-12",
            },
        })
        bp_ext["discovery"]["facts"].append({
            "fact_id": "fact-img-action-two",
            "subject": "action-two",
            "value": "同一原型图用于动作二确认态",
            "provenance": {
                **(bp_ext["discovery"]["facts"][0]["provenance"]),
                "source_kind": "product_requirement",
                "source_ref": f"doc/features/{fid}/{trace_src}",
                "source_revision": "ext-rev-2026-12",
            },
        })
        cand_ext_rev.write_text(_dump_yaml(bp_ext), encoding="utf-8")
        c_ext, ext_res = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", p1["task"],
            "--completion", json.dumps({"invocation": "inv-s02-wd-ext", "state": "cancelled"}),
            "--reason", "recover valid source with external revision and two action refs",
            "--candidate", str(cand_ext_rev), "--provider", "off-strict-3b",
        )
        self.assertEqual(0, c_ext, f"恢复有效源、合法外部修订号与同图两动作应可派发：{ext_res}")
        t_ext = (self.root / ext_res["task"]).read_text(encoding="utf-8")
        self.assertIn(trace_asset, t_ext)
        self.assertIn("fact-img-action-one", t_ext, "同一物理图的动作一对象出处不得丢失")
        self.assertIn("fact-img-action-two", t_ext, "同一物理图的动作二对象出处不得被合并丢失")

        # 冲突图单独出现不自动升格为设计采用图；同一物理图既有采用又有冲突时两条用途同时保留
        prd_it = next(it for it in mat_doc["items"] if it.get("id") == "local:RR/prd.md")
        prd_reading = prd_it["reading"]["path"]
        conflict_cand = feat / "blueprint" / "cand-conflict-only.yaml"
        bp_conf = copy.deepcopy(bp)
        bp_conf["discovery"]["requirement_traceability"][0]["source_ref"] = f"doc/features/{fid}/{prd_reading}"
        bp_conf["discovery"]["conflicts"] = [{
            "conflict_id": "conf-img-1",
            "topic": "未采用界面稿冲突",
            "owner": "wallet-team",
            "sources": [
                {"source_ref": f"doc/features/{fid}/{prd_reading}"},
                {"source_ref": f"doc/features/{fid}/{unadopted_it['source']['path']}"},
            ],
            "resolution": "以主稿为准",
        }]
        conflict_cand.write_text(_dump_yaml(bp_conf), encoding="utf-8")
        c_cf, cf_res = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", ext_res["task"],
            "--completion", json.dumps({"invocation": "inv-s02-wd-3", "state": "cancelled"}),
            "--reason", "verify conflict-only image does not become adopted",
            "--candidate", str(conflict_cand), "--provider", "off-strict-4",
        )
        self.assertEqual(0, c_cf, cf_res)
        t_cf = (self.root / cf_res["task"]).read_text(encoding="utf-8")
        self.assertIn("冲突核源", t_cf)
        self.assertIn(unadopted_asset, t_cf)
        self.assertFalse(any("设计采用图" in ln and unadopted_asset in ln for ln in t_cf.splitlines()),
                         f"冲突图单独出现不得升格为设计采用图：\n{t_cf}")

        dual_cand = feat / "blueprint" / "cand-dual-img.yaml"
        bp_dual = copy.deepcopy(bp)
        bp_dual["discovery"]["conflicts"] = [{
            "conflict_id": "conf-img-dual",
            "topic": "已采用原型局部文案冲突",
            "owner": "wallet-team",
            "sources": [
                {"source_ref": f"doc/features/{fid}/{prd_reading}"},
                {"source_ref": f"doc/features/{fid}/{trace_src}"},
            ],
            "resolution": "保留双用途核源",
        }]
        dual_cand.write_text(_dump_yaml(bp_dual), encoding="utf-8")
        c_du, du_res = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", cf_res["task"],
            "--completion", json.dumps({"invocation": "inv-s02-wd-4", "state": "cancelled"}),
            "--reason", "verify dual-use image keeps both adopted and conflict refs",
            "--candidate", str(dual_cand), "--provider", "off-strict-5",
        )
        self.assertEqual(0, c_du, du_res)
        t_du = (self.root / du_res["task"]).read_text(encoding="utf-8")
        self.assertTrue(any("设计采用图" in ln and trace_asset in ln for ln in t_du.splitlines()), t_du)
        self.assertTrue(any("冲突核源" in ln and trace_asset in ln for ln in t_du.splitlines()), t_du)

        # 准入前补验 S02 §4：统一消费 resolveBlueprintQuestioningState + inspectQuestioningReportReceivability：
        # ① 完整否决报告存在且 task.md 完好 -> next 给 receive，--prepare --new 拒跳收件；
        # ② 坏报告（非法 disposition）违反原生合同 -> status/next/prepare 统一返回 recover_or_replace（q_report_receivable=False），receive 拒收，--prepare --new 不死锁；
        # ③ 同一 task.md 损坏 -> next/status 与 prepare 统一返回 recover_or_replace（绝不给必败 receive），receive 拒收；
        # ④ 恢复 task.md 原字节 -> next 回到 receive；再次损坏 -> --prepare --new 显式替代打通并正常 receive/admit。
        rep_du = self.root / du_res["reply"]
        # ② 坏报告（非法 disposition）：浅校验曾误判可收导致 receive 拒收 + --new 拒替代死锁；现与原生合同一致，给出 recover_or_replace 并可替代
        bad_rep_items = json.loads(self._build_reply(bp_dual, du_res["selected_scopes"], blocker_first=False))
        bad_rep_items["items"][0]["disposition"] = "invalid_custom_disposition"
        rep_du.write_text(json.dumps(bad_rep_items, ensure_ascii=False, indent=2), encoding="utf-8")
        c_nx_badrep, nx_badrep = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S3", "review --prepare --new", "recover_or_replace", False),
                         (c_nx_badrep, nx_badrep.get("stage"), nx_badrep.get("next"), nx_badrep.get("q_action"), nx_badrep.get("q_report_receivable")),
                         f"非法 disposition 报告不得判为可收：{nx_badrep}")
        c_rec_badrep, rec_badrep = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", du_res["task"],
            "--completion", json.dumps({"invocation": "inv-s02-du-badrep", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(rep_du), "blocker_count": 0}),
            "--provider", "off-strict-5",
        )
        self.assertEqual(1, c_rec_badrep, f"非法 disposition 报告必须拒收：{rec_badrep}")
        c_wd_badrep, wd_badrep = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new", "--task", du_res["task"],
            "--completion", json.dumps({"invocation": "inv-s02-du-wd-badrep", "state": "failed"}),
            "--reason", "原报告含非法 disposition 违反原生合同，原调用已终止", "--candidate", str(dual_cand), "--provider", "off-strict-5-fixed",
        )
        self.assertEqual(0, c_wd_badrep, f"非法报告导致无法收件时显式 --new 替代不得死锁：{wd_badrep}")
        du_res = wd_badrep
        rep_du = self.root / du_res["reply"]
        # ① 完整否决报告存在且 task.md 完好 -> next 给 receive，--prepare --new 拒跳收件
        rep_du.write_text(self._build_reply(bp_dual, du_res["selected_scopes"], blocker_first=True), encoding="utf-8")
        c_nx_blk, nx_blk = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S3", "review --receive", "receive", True, True),
                         (c_nx_blk, nx_blk.get("stage"), nx_blk.get("next"), nx_blk.get("q_action"),
                          nx_blk.get("q_integrity_ok"), nx_blk.get("q_report_receivable")), nx_blk)
        c_wd_blk, wd_blk = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new", "--task", du_res["task"],
            "--completion", json.dumps({"invocation": "inv-s02-du-skip-blocker", "state": "cancelled"}),
            "--reason", "企图跳过完整否决报告", "--candidate", str(dual_cand), "--provider", "off-strict-5-skip",
        )
        self.assertEqual(1, c_wd_blk, f"完好任务配完整否决报告不得借撤回跳过收件：{wd_blk}")
        rep_du.write_text(self._build_reply(bp_dual, du_res["selected_scopes"], blocker_first=False), encoding="utf-8")
        task_du_abs = self.root / du_res["task"]
        orig_task_du = task_du_abs.read_bytes()
        try:
            task_du_abs.write_bytes(orig_task_du + b"\n<!-- corrupted -->\n")
            c_nx_cor, nx_cor = _run_cli(self.root, "next", "--feature", fid)
            self.assertEqual((0, "S3", "review --prepare --new", "recover_or_replace", False),
                             (c_nx_cor, nx_cor.get("stage"), nx_cor.get("next"), nx_cor.get("q_action"), nx_cor.get("q_integrity_ok")),
                             f"task.md 损坏时 next 不得继续给必败 receive：{nx_cor}")
            self.assertIn("--prepare --new", nx_cor.get("card", ""))
            c_rec_bad, rec_bad = _run_cli(
                self.root, "review", "--feature", fid, "--receive", "--task", du_res["task"],
                "--completion", json.dumps({"invocation": "inv-s02-du-corrupt", "state": "completed"}),
                "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(rep_du), "blocker_count": 0}),
                "--provider", "off-strict-5-fixed",
            )
            self.assertEqual(1, c_rec_bad, f"task.md 损坏时 receive 必须拒收：{rec_bad}")
            c_re_cor, re_cor = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(dual_cand), "--provider", "off-strict-5-fixed")
            self.assertEqual((0, "recover_or_replace", False), (c_re_cor, re_cor.get("pending_action"), re_cor.get("integrity_ok")), re_cor)
            self.assertIsNone(re_cor.get("receive_command"), "task.md 损坏时不得继续下发必败的 receive 命令")
            # D3：普通文本回件与 JSON 保持同参数恢复指令
            txt_cor = subprocess.run(
                ["node", str(CLI), "review", "--project-root", str(self.root), "--feature", fid, "--prepare", "--candidate", str(dual_cand), "--provider", "off-strict-5-fixed"],
                cwd=str(self.root), capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(0, txt_cor.returncode, txt_cor.stderr)
            self.assertIn("pending_action=recover_or_replace", txt_cor.stdout)
            self.assertIn("replace_command:", txt_cor.stdout)
            # 恢复 task.md 后，D4：只篡改签发 review.md 投影也必须拦截复读与收件，恢复原字节后回到 receive
            task_du_abs.write_bytes(orig_task_du)
            rev_du_abs = self.root / du_res["review"]
            orig_rev_du = rev_du_abs.read_bytes()
            rev_du_abs.write_bytes(orig_rev_du + b"\n<!-- altered-projection -->\n")
            c_rev_bad, rev_bad = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(dual_cand), "--provider", "off-strict-5-fixed")
            self.assertEqual((0, "recover_or_replace", False), (c_rev_bad, rev_bad.get("pending_action"), rev_bad.get("integrity_ok")),
                             f"只改签发 review.md 后不得仍报完整：{rev_bad}")
            rev_du_abs.write_bytes(orig_rev_du)
            # R2：无当轮投影摘要（review_projection_sha256 缺失）时不得凭文件存在宣称同件完整
            st_path_du = feat / "AR" / "story-src" / "state.json"
            orig_st_du = st_path_du.read_bytes()
            st_no_sha = json.loads(orig_st_du.decode("utf-8"))
            for rv in st_no_sha.get("reviews") or []:
                if rv.get("task") == du_res["task"]:
                    rv.pop("review_projection_sha256", None)
            st_path_du.write_text(json.dumps(st_no_sha, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                c_nosha, nosha_res = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(dual_cand), "--provider", "off-strict-5-fixed")
                self.assertEqual((0, "recover_or_replace", False), (c_nosha, nosha_res.get("pending_action"), nosha_res.get("integrity_ok")),
                                 f"缺 review_projection_sha256 时不得凭文件存在报完整：{nosha_res}")
                txt_nosha = subprocess.run(
                    ["node", str(CLI), "review", "--project-root", str(self.root), "--feature", fid, "--prepare", "--candidate", str(dual_cand), "--provider", "off-strict-5-fixed"],
                    cwd=str(self.root), capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(0, txt_nosha.returncode, txt_nosha.stderr)
                self.assertIn("pending_action=recover_or_replace", txt_nosha.stdout)
                self.assertIn(du_res["task"], txt_nosha.stdout)
            finally:
                st_path_du.write_bytes(orig_st_du)
            c_nx_recov, nx_recov = _run_cli(self.root, "next", "--feature", fid)
            self.assertEqual((0, "S3", "review --receive", "receive", True, True),
                             (c_nx_recov, nx_recov.get("stage"), nx_recov.get("next"), nx_recov.get("q_action"),
                              nx_recov.get("q_integrity_ok"), nx_recov.get("q_report_receivable")),
                             f"原字节恢复后 next 须回到 receive：{nx_recov}")
            # 再次损坏 -> 显式替代损坏任务（保留原任务、原投影与报告），D4：同候选第二轮独立 review.md 不覆写旧轮
            task_du_abs.write_bytes(orig_task_du + b"\n<!-- corrupted -->\n")
            c_wd_cor, wd_cor = _run_cli(
                self.root, "review", "--feature", fid, "--prepare", "--new", "--task", du_res["task"],
                "--completion", json.dumps({"invocation": "inv-s02-du-wd-corrupt", "state": "failed"}),
                "--reason", "原任务文件盘面损坏无法收件", "--candidate", str(dual_cand), "--provider", "off-strict-5b",
            )
            self.assertEqual(0, c_wd_cor, f"task.md 损坏时显式替代必须成功打通：{wd_cor}")
            self.assertNotEqual(du_res["review"], wd_cor["review"], f"同候选第二轮须有独立 review.md：{wd_cor}")
            self.assertEqual(orig_rev_du, rev_du_abs.read_bytes(), "同候选第二轮不得覆写旧轮 review.md")
            du_res = wd_cor
            rep_du = self.root / du_res["reply"]
            rep_du.write_text(self._build_reply(bp_dual, du_res["selected_scopes"], blocker_first=False), encoding="utf-8")
        finally:
            if task_du_abs.exists():
                task_du_abs.write_bytes(orig_task_du)
        # R1：旧轮已签发后新增影响当期决定的会议 -> 原轮合法回件仍可收，但直调 admit 必须阻断且零正式写入；补齐确认与读会后才可准入
        late_inbox = feat / "inbox"
        late_inbox.mkdir(parents=True, exist_ok=True)
        _make_docx(late_inbox / "late-meeting.docx", ["发言人C：补充异常恢复超时口径。", "发言人C：超时后保留原单等待人工确认。"])
        cls_late = late_inbox / ".classify.json"
        cls_late_doc = json.loads(cls_late.read_text(encoding="utf-8")) if cls_late.is_file() else {}
        cls_late_doc["late-meeting.docx"] = "MEETING"
        cls_late.write_text(json.dumps(cls_late_doc, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", du_res["task"],
            "--completion", json.dumps({"invocation": "inv-s02-du-ok", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(rep_du), "blocker_count": 0}),
            "--provider", "off-strict-5b",
        )[0], "新增会议不影响接收已签发旧轮的合法报告")
        canon_bp_abs = feat / "blueprint" / "component-blueprint.yaml"
        proj_bp_abs = feat / "blueprint" / "component-blueprint.review.md"
        canon_before_late = canon_bp_abs.read_bytes() if canon_bp_abs.is_file() else None
        proj_before_late = proj_bp_abs.read_bytes() if proj_bp_abs.is_file() else None
        c_adm_blk, adm_blk = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", du_res["candidate"])
        self.assertEqual(1, c_adm_blk, f"存在未确认/未读新会议时直调 admit 必须阻断：{adm_blk}")
        self.assertEqual(canon_before_late, canon_bp_abs.read_bytes() if canon_bp_abs.is_file() else None, "admit 被新会议阻断时不得改写正式蓝图")
        self.assertEqual(proj_before_late, proj_bp_abs.read_bytes() if proj_bp_abs.is_file() else None, "admit 被新会议阻断时不得改写正式投影")
        # 处理新会议依据（确认 + 读会）后，admit 才允许正式写入
        _, nx_late_inv = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "inventory"), (nx_late_inv["stage"], nx_late_inv["next"]), nx_late_inv)
        st_late_cur = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        prev_gate_basis = (st_late_cur.get("gate") or {}).get("basis")
        self._record_inventory(feat, nx_late_inv["basis"], why="新增迟到会议 late-meeting.docx 补充超时恢复口径，沿用原确认基线进入读会", extra={"same_business_commitment": True, "confirmed_basis": prev_gate_basis})
        _, nx_late_rm = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(("S2", "read-meeting"), (nx_late_rm["stage"], nx_late_rm["next"]), nx_late_rm)
        c_adm_rm, adm_rm = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", du_res["candidate"])
        self.assertEqual(1, c_adm_rm, f"会议尚未读会时直调 admit 仍必须阻断：{adm_rm}")
        doc_ref_late = feat / "AR" / "story-src" / "doc-refresh.md"
        prev_ref_txt = doc_ref_late.read_text(encoding="utf-8") if doc_ref_late.is_file() else ""
        doc_ref_late.write_text(
            prev_ref_txt + "\n### M-Late 超时恢复口径\n\n- 来源：`meeting:late-meeting.docx@v1`（raw.md:L1-L2）\n- 本端行动：超时后保留原单等待人工确认。\n",
            encoding="utf-8",
        )
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", du_res["candidate"])[0])
        adopted_abs = feat / trace_asset
        saved_img_bytes = adopted_abs.read_bytes()
        try:
            adopted_abs.unlink()
            files_before = sorted(p.relative_to(feat).as_posix() for p in feat.rglob("*") if p.is_file())
            c_nx_bad, nx_bad = _run_cli(self.root, "next", "--feature", fid)
            self.assertEqual((0, "S4", "blocked"), (c_nx_bad, nx_bad.get("stage"), nx_bad.get("outcome")), nx_bad)
            self.assertTrue(nx_bad.get("adopted_gaps"), nx_bad)
            c_pr_bad, pr_bad = _run_cli(self.root, "project", "--feature", fid)
            self.assertEqual(1, c_pr_bad, pr_bad)
            self.assertIn("missing_adopted_file", str(pr_bad))
            self.assertFalse((feat / "AR" / "story.md").exists(), "坏源阻断 project 时不得先落盘 AR/story.md")
            self.assertEqual(files_before, sorted(p.relative_to(feat).as_posix() for p in feat.rglob("*") if p.is_file()),
                             "坏源阻断 next/project 时工作区文件集合必须保持零变化")
        finally:
            adopted_abs.write_bytes(saved_img_bytes)

        # Strict resolveAdoptedMaterials: missing own feature row (even with another feature present) & corrupt materials.json
        # must report adopted_gaps and retain inventoryMaterials instead of falling back to requirements[0] or pretending empty materials
        mat_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "materials.mjs").resolve().as_uri()
        probe = subprocess.run(
            ["node", "--input-type=module", "-e",
             "import * as fs from 'node:fs'; import * as path from 'node:path';"
             "const [root, fid, matUri] = process.argv.slice(1);"
             "const { resolveAdoptedMaterials } = await import(matUri);"
             "const multiRead = { status: 'ok', source_index: { requirements: [{ requirement: 'OTHER-FEATURE', files: [{ source_id: 'local:prd.md', version: 1, role: 'text' }] }], sources: [] } };"
             "const missingOwn = resolveAdoptedMaterials(root, fid, { designRead: multiRead });"
             "const matFile = path.join(root, 'doc', 'features', fid, 'AR', 'story-src', 'materials.json');"
             "const orig = fs.readFileSync(matFile);"
             "fs.writeFileSync(matFile, '{broken', 'utf8');"
             "let broken = null; try { broken = resolveAdoptedMaterials(root, fid, { designRead: multiRead }); } finally { fs.writeFileSync(matFile, orig); }"
             "console.log(JSON.stringify({ missingOwn, broken }));",
             self.root.as_posix(), fid, mat_uri],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", check=True,
        )
        res_doc = json.loads(probe.stdout.strip().splitlines()[-1])
        mo = res_doc["missingOwn"]
        self.assertEqual([], mo["adoptedMaterials"])
        self.assertTrue(mo["inventoryMaterials"], "缺失本单行时仍须保留原盘库存")
        self.assertTrue(any(g["kind"] == "missing_requirement_row" for g in mo.get("adopted_gaps", [])), mo)
        self.assertEqual("manifest_error", res_doc["broken"].get("adopted_gaps", [{}])[0].get("kind"), res_doc["broken"])


if __name__ == "__main__":
    unittest.main()
