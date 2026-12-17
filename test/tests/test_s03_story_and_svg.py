# -*- coding: utf-8 -*-
"""S03 回归：直接十章 AR/story.md（无映射卡）、story-cli project/check/view、docx-svg --check-svg、M10/P10 护栏与 SVG 零写盘不可变性。"""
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

from ext_workspace import DEV_EXT, link_framework  # noqa: E402

CLI = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
DOCX_SVG = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "docx-svg.py"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
FIGURES = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "figures.mjs"
KA_SCHEMA = DEV_EXT / "base" / "skills" / "story" / "contracts" / "knowledge-application.schema.json"
CONTRACT = json.loads((DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _export_b01r2(name: str, payload: object) -> None:
    out = os.environ.get("STORY_B01R2_EVIDENCE_DIR")
    if not out:
        return
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    text = payload if isinstance(payload, str) else (json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    (out_dir / name).write_text(text, encoding="utf-8")


def _make_docx(dest: Path, paragraphs: list[str], *, image_name: str = "pic1.png") -> None:
    """一份真实可解析的 .docx：正文段落加一张内嵌图（drawing → rels → word/media）。"""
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


def _blueprint_reply(bp: dict, scopes: list[str]) -> str:
    """独立质询者按本轮范围写的回件：只交回实际复核的范围，未选中的旧结论不重写。"""
    existing = {it["scope_ref"]: it for it in bp["review_summary"]["questioning"]["items"]}
    items = []
    for ref in scopes:
        row = copy.deepcopy(existing[ref])
        row["disposition"] = "answered_with_evidence"
        items.append(row)
    return json.dumps({"items": items}, ensure_ascii=False, indent=2, default=str)


def _run_cli(root: Path, *args: str, json_flag: bool = True) -> tuple[int, dict, str]:
    cmd = ["node", str(CLI), *args, "--project-root", str(root)] + (["--json"] if json_flag else [])
    p = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    out_raw = (p.stdout or "") + (p.stderr or "")
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
    try:
        return p.returncode, json.loads(lines[-1] if lines else p.stdout), out_raw
    except json.JSONDecodeError:
        return p.returncode, {}, out_raw


def _run_node(root: Path, script: str, *argv: str) -> str:
    p = subprocess.run(
        ["node", "--input-type=module", "-e", script, *argv],
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
    )
    if p.returncode != 0:
        raise RuntimeError(f"node failed ({p.returncode}): {p.stdout}\n{p.stderr}")
    return p.stdout


class S03DirectStoryAndSvgTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("需要 node")
        self._tmp = tempfile.TemporaryDirectory(prefix="s03-test-")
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

    def test_docx_svg_check_svg_nested_deps_and_exit_codes(self) -> None:
        """B3：DOCX 内嵌图与 SVG 嵌套依赖都经 story-cli 真实入口送达消费者；坏输入被点名拒绝且不派单；退出码与 lite JSON 按真实入口核。"""
        import design_fixture  # noqa: PLC0415
        fid = "LOCAL-SVG-01"
        feat = self.root / "doc" / "features" / fid
        inbox = feat / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "prd.md").write_text("# 余额刷新\n\n返回首页刷新余额。\n", encoding="utf-8")
        docx = inbox / "arch.docx"
        _make_docx(docx, ["系统设计章节", "接口说明"])
        (inbox / ".classify.json").write_text(json.dumps({"prd.md": "RR", "arch.docx": "SR"}), encoding="utf-8")

        # 1) DOCX 预览走真实入口：正文与内嵌图清单可读；坏文件与不存在路径被点名拒绝
        c_pv, pv, raw_pv = _run_cli(self.root, "import", "--preview", str(docx))
        self.assertEqual((0, True, "docx", ["pic1.png"]), (c_pv, pv.get("ok"), pv.get("kind"), pv.get("images")), raw_pv)
        self.assertIn("系统设计章节", pv["text"])
        bad_inputs = self.root / "bad-preview"
        bad_inputs.mkdir()
        (bad_inputs / "broken.docx").write_bytes(b"not a zip")
        for path, needle in ((bad_inputs / "broken.docx", str(bad_inputs / "broken.docx")), (bad_inputs / "missing.docx", "不存在")):
            c_bad, bad, raw_bad = _run_cli(self.root, "import", "--preview", str(path))
            self.assertEqual(1, c_bad, raw_bad)
            self.assertEqual("preview_failed", bad["error"]["rule"], bad)
            self.assertIn(needle, bad["error"]["observed"], bad)

        # 2) 导入：原件字节保全，阅读稿里的内嵌图引用能解析到盘上资产
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        c_imp, imp, raw_imp = _run_cli(self.root, "import", "--feature", fid)
        self.assertEqual((0, True), (c_imp, imp.get("ok")), raw_imp)
        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        item = next(it for it in mat["items"] if it["id"] == "local:arch.docx")
        self.assertEqual(docx.read_bytes(), (feat / item["source"]["path"]).read_bytes())
        reading = feat / item["reading"]["path"]
        reading_text = reading.read_text(encoding="utf-8")
        self.assertIn("系统设计章节", reading_text)
        self.assertEqual(1, len(item["assets"]))
        asset = feat / item["assets"][0]["path"]
        self.assertEqual(PNG_1X1, asset.read_bytes())
        self.assertEqual(hashlib.sha256(PNG_1X1).hexdigest(), item["assets"][0]["sha256"])
        link = re.search(r"!\[[^\]]*\]\(([^)]+)\)", reading_text)
        self.assertIsNotNone(link, reading_text)
        self.assertEqual(asset.resolve(), (reading.parent / link.group(1)).resolve())

        # 3) 过材料门 → 真实 S3 派审/收件/准入 → 投影十章骨架
        design_fixture.write_gaps(feat / "AR" / "story-src")
        _, nxt, _ = _run_cli(self.root, "next", "--feature", fid)
        ans = feat / "AR" / "story-src" / "ans.json"
        ans.write_text(json.dumps({"id": nxt["question"], "basis": nxt["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))[0])
        bp_file = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        bp = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        c_p, prep, raw_p = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "offline-s03-bp")
        self.assertEqual(0, c_p, raw_p)
        rep = self.root / prep["reply"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep.write_text(_blueprint_reply(bp, prep["selected_scopes"]), encoding="utf-8")
        c_r, _, raw_r = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", prep["task"],
            "--completion", json.dumps({"invocation": "inv-s03-bp", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": hashlib.sha256(rep.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--provider", "offline-s03-bp",
        )
        self.assertEqual(0, c_r, raw_r)
        c_a, adm, raw_a = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", prep["candidate"])
        self.assertEqual((0, True), (c_a, adm.get("ok")), raw_a)
        self.assertEqual(0, _run_cli(self.root, "project", "--feature", fid)[0])

        # 4) 作者在正文写一张正式图并同步图源；同 ID 增强 SVG 的嵌套依赖（样式→字体、嵌套 SVG→图片）经真实派单送达独立读者
        story_file = feat / "AR" / "story.md"
        flow_title = next(ch["title"] for ch in CONTRACT["chapters"] if ch["title"] == "业务流程")
        story_txt = story_file.read_text(encoding="utf-8")
        mermaid = "### 消费与限额流转\n\n```mermaid\nflowchart TD\n  A[发起消费] --> B{未超限}\n  B -->|是| C[扣款成功]\n  B -->|否| D[提示超限]\n```\n"
        pending = f"<!-- {CONTRACT['pending_mark']}：{flow_title} -->"
        self.assertIn(pending, story_txt)
        story_file.write_text(story_txt.replace(pending, mermaid, 1), encoding="utf-8")
        c_p2, r_p2, raw_p2 = _run_cli(self.root, "project", "--feature", fid)
        self.assertEqual((0, 1), (c_p2, r_p2.get("figures")), raw_p2)
        fig_id = _run_cli(self.root, "view", "--status", "--feature", fid)[1]["figures"][0]["id"]
        figs = feat / "AR" / "figures"
        (figs / "styles").mkdir(parents=True)
        (figs / "fonts").mkdir(parents=True)
        (figs / "icon.png").write_bytes(PNG_1X1)
        (figs / "fonts" / "ui.woff2").write_bytes(b"WOFF2")
        (figs / "styles" / "theme.css").write_text("@font-face { src: url('../fonts/ui.woff2'); }\n", encoding="utf-8")
        (figs / "sub.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><image href="icon.png"/></svg>', encoding="utf-8")
        good = figs / f"{fig_id}.svg"
        good.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
            '<style>@import "styles/theme.css";</style>'
            '<image href="sub.svg"/></svg>',
            encoding="utf-8",
        )
        r_ok = subprocess.run([sys.executable, str(DOCX_SVG), "--check-svg", str(good), "--id", fig_id, "--json"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, r_ok.returncode, r_ok.stdout + r_ok.stderr)
        d_ok = json.loads(r_ok.stdout)
        self.assertEqual((True, []), (d_ok["ok"], d_ok["problems"]), d_ok)
        self.assertEqual(sorted(["figures/styles/theme.css", "figures/fonts/ui.woff2", "figures/sub.svg", "figures/icon.png"]), sorted(d_ok["deps"]))
        deps = {f"AR/figures/{n}": hashlib.sha256((figs / n).read_bytes()).hexdigest()
                for n in ("styles/theme.css", "fonts/ui.woff2", "sub.svg", "icon.png")}
        c_req, req, raw_req = _run_cli(self.root, "review", "--prepare", "--figure", fig_id, "--creator", "Author-1", "--feature", fid)
        self.assertEqual(0, c_req, raw_req)
        self.assertEqual(deps, {d["path"]: d["sha256"] for d in req["asset_deps"]}, req)
        task_txt = (self.root / req["task"]).read_text(encoding="utf-8")
        snap_dir = req.get("snapshot", {}).get("dir", "")
        self.assertTrue(snap_dir, req)
        for rel, sha in deps.items():
            self.assertIn(f"`{snap_dir}/{rel}` (sha256:{sha})", task_txt)

        # 5) 坏 SVG（viewBox 宽为 0、引用逃出 AR/、嵌套 SVG 不是合法 XML）：真实派单入口拒绝并点名，不改状态、不派新单
        state_file = feat / "AR" / "story-src" / "state.json"
        state_before = state_file.read_bytes()
        (figs / "sub.svg").write_text("<svg><image href=", encoding="utf-8")
        good.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 0 50">'
            '<image href="../../secret.png"/><image href="sub.svg"/></svg>',
            encoding="utf-8",
        )
        r_bad = subprocess.run([sys.executable, str(DOCX_SVG), "--check-svg", str(good), "--id", fig_id, "--json"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(1, r_bad.returncode)
        d_bad = json.loads(r_bad.stdout)
        self.assertFalse(d_bad["ok"])
        for needle in ("viewBox", "逃出了 AR/ 目录", "不是合法 XML"):
            self.assertIn(needle, "\n".join(d_bad["problems"]), d_bad)
        c_bad, bad_req, raw_bad = _run_cli(self.root, "review", "--prepare", "--figure", fig_id, "--creator", "Author-1", "--feature", fid)
        self.assertEqual(1, c_bad, raw_bad)
        for needle in ("viewBox", "逃出了 AR/ 目录", "不是合法 XML"):
            self.assertIn(needle, bad_req["error"]["observed"], bad_req)
        self.assertEqual(state_before, state_file.read_bytes(), "坏图被拒时不应登记新派单或改状态")

        # 6) 同一脚本的退出码：读不到退 2，无参数打印帮助退 2
        r_miss = subprocess.run([sys.executable, str(DOCX_SVG), "--check-svg", str(figs / "missing.svg"), "--id", "missing", "--json"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(2, r_miss.returncode)
        self.assertFalse(json.loads(r_miss.stdout)["ok"])
        self.assertIn("读不到", json.loads(r_miss.stdout)["error"])
        r_none = subprocess.run([sys.executable, str(DOCX_SVG)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(2, r_none.returncode)
        self.assertIn("--check-svg", r_none.stdout)

        # 7) lite JSON 合同在同一流程里核：原生校验器审计扩展合同零不支持关键字；合法蓝图放行，坏 operation_outcomes 经正式 review --prepare 点名（check --outcomes 已退场）
        audit_js = (
            "import fs from 'node:fs';"
            "const { loadNative } = await import(process.argv[1]);"
            "const lite = loadNative(process.argv[2]).module('scripts/utils/lite-json-schema.ts');"
            "const schema = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));"
            "process.stdout.write(JSON.stringify(lite.auditSchemaSupport(schema)));"
        )
        self.assertEqual([], json.loads(_run_node(self.root, audit_js, ACCESS.resolve().as_uri(), str(self.root), str(KA_SCHEMA))))
        bp_bad = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp_bad["contracts"] = [{"contract_id": "ctr-svg", "owner": "wallet-team", "needed_by": "plan", "operation_outcomes": [{
            "operation_id": "op-svg", "source_refs": ["doc/requirements/wallet-balance-refresh.md#REQ-WALLET-BALANCE-REFRESH"],
            "authority_ref": "decision:balance-refresh-policy",
            "outcomes": [{"kind": "done", "applicability": "applies"}]}]}]
        bp_bad["design_views"][0]["operation_outcomes"] = []
        cand_bad = feat / "blueprint" / "cand-bad-outcomes.yaml"
        cand_bad.write_text(yaml.safe_dump(bp_bad, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_ob, r_ob, raw_ob = _run_cli(
            self.root, "review", "--prepare", "--feature", fid, "--target", "blueprint",
            "--candidate", str(cand_bad), "--provider", "offline-outcomes",
        )
        self.assertEqual(1, c_ob, raw_ob)
        joined = r_ob.get("error", {}).get("observed", "") if isinstance(r_ob.get("error"), dict) else str(r_ob)
        self.assertIn("非法挂载位置", joined)
        self.assertIn("contracts[0].operation_outcomes", joined)
        self.assertIn("kind", joined)

    def test_direct_10_chapter_project_check_and_svg_view_parity(self) -> None:
        """无映射卡直出十章 AR/story.md：project、check --draft / check（M10/P10）、view 切换与 Mermaid-only SHA 不变性。"""
        import design_fixture  # noqa: PLC0415
        fid = "LOCAL-LIMIT-01"
        feat = self.root / "doc" / "features" / fid
        inbox = feat / "inbox"
        inbox.mkdir(parents=True)
        # 导入 v1 + UX 原型（1 枚设计选用 + 1 枚未选用库存）+ IMAGES 文档（仅用其中图，不采用文档正文），再将 prd.md 升版至 v2 保留 v1 历史
        (inbox / "prd.md").write_text("# 日限额设置 v1\n\n单日超出消费上限时拒绝支付并提示原因，用户可修改限额或稍后查询。\n", encoding="utf-8")
        (inbox / "shot.png").write_bytes(PNG_1X1)
        (inbox / "unused_proto.png").write_bytes(PNG_1X1 + b"u1")
        _make_docx(inbox / "ux_screens.docx", ["图片包说明正文（不应整本进入已采用材料）。"], image_name="ux-flow.png")
        (inbox / ".classify.json").write_text(json.dumps({"prd.md": "RR", "shot.png": "UX", "unused_proto.png": "UX", "ux_screens.docx": "IMAGES"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        c_imp, r_imp, raw_imp = _run_cli(self.root, "import", "--feature", fid)
        self.assertEqual(0, c_imp, f"{r_imp}\n{raw_imp}")
        mat_v1 = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        prd_v1_item = next(it for it in mat_v1["items"] if it["id"] == "local:prd.md")
        v1_read = prd_v1_item["reading"]["path"]
        v1_orig = prd_v1_item["source"]["path"]
        shot_rel = next(it for it in mat_v1["items"] if it["id"] == "local:shot.png")["assets"][0]["path"]
        unused_rel = next(it for it in mat_v1["items"] if it["id"] == "local:unused_proto.png")["assets"][0]["path"]
        ux_docx_item = next(it for it in mat_v1["items"] if it["id"] == "local:ux_screens.docx")
        ux_img_rel = ux_docx_item["assets"][0]["path"]
        ux_orig_rel = ux_docx_item["source"]["path"]

        # prd.md 升版至 v2，但蓝图只采用 v1（v2 留库存）
        (inbox / "prd.md").write_text("# 日限额设置 v2\n\n未采用的新增修订（库存 v2）。\n", encoding="utf-8")
        c_imp2, r_imp2, raw_imp2 = _run_cli(self.root, "import", "--feature", fid)
        self.assertEqual(0, c_imp2, f"{r_imp2}\n{raw_imp2}")
        design_fixture.write_gaps(feat / "AR" / "story-src")
        c_nxt, nxt, raw_nxt = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S2", "wait", True), (c_nxt, nxt.get("stage"), nxt.get("outcome"), nxt.get("work_remaining")), raw_nxt)
        c_st_w, st_w, raw_st_w = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual((0, "S2", "wait", True), (c_st_w, st_w.get("stage"), st_w.get("outcome"), st_w.get("work_remaining")), raw_st_w)
        ans = feat / "AR" / "story-src" / "ans.json"
        ans.write_text(json.dumps({"id": nxt["question"], "basis": nxt["basis"], "choice": "confirm_scope", "reply": "确认"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))[0])

        # Write valid blueprint adopting ONLY v1 + shot.png + ux_screens image leaf (NOT ux_screens.docx text, NOT v2),
        # attaching the UI business conditions to shot.png's blueprint provenance fact (NOT materials.json notes[sha]), plus gap with owner/unlock
        v1_scope_items = [
            {k: v for k, v in entry.items() if k != "authority"}
            for entry in design_fixture.fill_scope_items(
                feat, self.root,
                [{"item_id": "request-main", "kind": "requirement", "source": v1_read, "authority": {"owner": "需求负责人", "formality": "formal_requirement"}}],
            )
        ]
        bp_file = design_fixture.install_blueprint(
            self.root, fid, ACCESS, judgements=[], exact=False, consume=False, projection=False,
            items=v1_scope_items, support=[f"doc/features/{fid}/{shot_rel}", f"doc/features/{fid}/{ux_img_rel}"],
        )
        bp = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        for fct in bp.get("discovery", {}).get("facts", []):
            if str((fct.get("provenance") or {}).get("source_ref", "")).endswith(shot_rel):
                fct["value"] = "单日消费门限 5/10/20/30 元、面额 20/50/100 元、勾选协议后立即生效"
        bp["story_details"] = [{"id": "cfg-1", "kind": "configuration", "title": "日限额开关", "body": "使用配置键 `wallet.limit.dailyEnabled`。", "evidence_refs": ["view:logical/node:wallet-balance"]}]
        bp.setdefault("decisions_and_gaps", {}).setdefault("gaps", []).append({
            "gap_id": "gap-settle-rule", "label": "外部限额对账口径", "owner": "leak-secret-owner",
            "needed_by": "before_release", "unlock_condition": "SECRET_UNLOCK_DO_NOT_LEAK",
            "status": "open_decision", "provenance": copy.deepcopy(bp["provenance"]),
        })
        cand_file = feat / "blueprint" / "cand-s03.yaml"
        cand_file.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_p, prep, raw_p = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_file), "--provider", "offline-s03-reviewer")
        self.assertEqual(0, c_p, raw_p)
        rep = self.root / prep["reply"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep_items = [{**it, "disposition": "answered_with_evidence"} for it in bp.get("review_summary", {}).get("questioning", {}).get("items", [])]
        rep.write_text(json.dumps({"items": rep_items}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        rep_sha = hashlib.sha256(rep.read_bytes()).hexdigest()
        c_r, _, raw_r = _run_cli(
            self.root, "review", "--feature", fid, "--receive",
            "--task", prep["task"], "--completion", json.dumps({"invocation": "inv-s03", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": rep_sha, "blocker_count": 0}),
            "--provider", "offline-s03-reviewer",
        )
        self.assertEqual(0, c_r, raw_r)
        c_a, adm, raw_a = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", prep["candidate"])
        self.assertEqual((0, True), (c_a, adm.get("ok")), raw_a)
        # Ensure clean schema:1 environment (no story-flow.json)
        (feat / "AR" / "story-src" / "story-flow.json").unlink(missing_ok=True)

        # S4 next card points straight to AR/story.md & story-cli project, with clean R4 split
        # Plant a leftover unreferenced .mmd in AR/story-src/figures/ to prove R4 formalFigures excludes retired/unused files on disk
        figs_src_dir = feat / "AR" / "story-src" / "figures"
        figs_src_dir.mkdir(parents=True, exist_ok=True)
        (figs_src_dir / "fig-stale-leftover.mmd").write_text("flowchart TD\n  X-->Y\n", encoding="utf-8")
        c_s4, r_s4, _ = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(0, c_s4)
        self.assertEqual("S4", r_s4["stage"])
        self.assertIn("project", r_s4["card"])
        self.assertIn(v1_read, r_s4["card"])
        self.assertNotIn("prd-聚合-v1.md", r_s4["card"])
        self.assertNotIn("fig-stale-leftover.mmd", r_s4["card"])
        self.assertIn("单日消费门限 5/10/20/30 元", r_s4["card"])
        self.assertIn("勾选协议后立即生效", r_s4["card"])
        self.assertNotIn("project 后生成 .mmd", r_s4["card"])
        _export_b01r2("r4-s4-author-card.md", r_s4["card"])

        # story-cli project creates 10-chapter AR/story.md + projects cfg-1 & authoring_inputs into receipt
        c_pr, r_pr, _ = _run_cli(self.root, "project", "--feature", fid)
        self.assertEqual((0, True), (c_pr, r_pr.get("created")), r_pr)
        pr_inputs = r_pr.get("authoring_inputs", {})
        adopted_ids_vers = [(m["id"], m["version"]) for m in pr_inputs.get("adoptedMaterials", [])]
        inv_ids_vers = [(m["id"], m["version"]) for m in pr_inputs.get("inventoryMaterials", [])]
        self.assertIn(("local:prd.md", 1), adopted_ids_vers, pr_inputs)
        self.assertNotIn(("local:prd.md", 2), adopted_ids_vers, pr_inputs)
        self.assertIn(("local:prd.md", 2), inv_ids_vers, pr_inputs)
        self.assertIn(("local:ux_screens.docx", 1), inv_ids_vers, pr_inputs)
        self.assertNotIn(("local:ux_screens.docx", 1), adopted_ids_vers, pr_inputs)
        adopted_proto_paths = [u["path"] for u in pr_inputs.get("adoptedPrototypes", [])]
        avail_proto_paths = [u["path"] for u in pr_inputs.get("availablePrototypes", [])]
        self.assertTrue(any(shot_rel in p and "单日消费门限 5/10/20/30 元" in u.get("caption", "") for u, p in zip(pr_inputs.get("adoptedPrototypes", []), adopted_proto_paths)), pr_inputs)
        self.assertTrue(any(ux_img_rel in p and u.get("imageOnly") for u, p in zip(pr_inputs.get("adoptedPrototypes", []), adopted_proto_paths)), pr_inputs)
        self.assertTrue(any(unused_rel in p for p in avail_proto_paths), pr_inputs)
        self.assertFalse(any(p.endswith(".docx") for p in avail_proto_paths), pr_inputs)
        self.assertEqual([], pr_inputs.get("figureSources"), pr_inputs)
        self.assertIn("state.json#answers", pr_inputs.get("answersLocator", ""))
        self.assertTrue(pr_inputs.get("pendingChapters"), pr_inputs)
        story_file = feat / "AR" / "story.md"
        story_txt = story_file.read_text(encoding="utf-8")
        self.assertIn("wallet.limit.dailyEnabled", story_txt)
        self.assertEqual(10, len([l for l in story_txt.splitlines() if l.startswith("## ")]))

        # Empty 10-chapter scaffold: next stays on S4 -> check with enriched concrete authoring inputs
        c_empty_nxt, r_empty_nxt, _ = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "check"), (c_empty_nxt, r_empty_nxt["stage"], r_empty_nxt["next"]), r_empty_nxt)
        self.assertIn("AR/story.md", r_empty_nxt["card"])
        self.assertIn("story-write.md", r_empty_nxt["card"])
        self.assertIn("采用材料：", r_empty_nxt["card"])
        self.assertIn("local:prd.md@v1", r_empty_nxt["card"])
        self.assertIn("已采用原型图（设计/正文已用）：", r_empty_nxt["card"])
        self.assertIn("单日消费门限 5/10/20/30 元", r_empty_nxt["card"])
        self.assertIn("可用原型库存（未采用，按需选用）：", r_empty_nxt["card"])
        self.assertIn("蓝图关系图定位：", r_empty_nxt["card"])
        self.assertIn("当前稿已有正式图：", r_empty_nxt["card"])
        self.assertNotIn("project 后生成 .mmd", r_empty_nxt["card"])
        self.assertIn("state.json#answers", r_empty_nxt["card"])
        self.assertIn("待写章节：", r_empty_nxt["card"])

        # check --draft passes on fresh scaffold with pending marks
        c_cd, r_cd, _ = _run_cli(self.root, "check", "--draft", "--feature", fid)
        self.assertEqual((0, True), (c_cd, r_cd.get("ok")), r_cd)

        # Author all 10 chapters cleanly with 1 mermaid + 1 registered image + §10.4 covering v1/v2 & ux_screens.docx
        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        rr_item = next(it for it in mat["items"] if it["class"] == "RR")
        rr_orig = rr_item["source"]["path"]
        mmd = "```mermaid\nflowchart TD\n  A[发起消费] --> B{未超限}\n  B -->|是| C[扣款成功]\n  B -->|否| D[提示超限]\n```"
        body_map = {
            "背景": "单日消费限额保护账户安全。",
            "术语": "单日限额指自然日累计支付上限，就近一句话说明即可。",
            "范围": "本需求覆盖单日限额校验与超限提示，不涉及年度限额。",
            "业务方案": "### 方案规则\n\n采用前置校验拦截超限请求，保障资金安全。",
            "业务流程": f"### 消费与限额流转\n\n消费请求先核限额再扣款，去向如下：\n\n{mmd}\n\n结果未知时按原单号查询终态，不重发支付。\n\n![消费限额页](../{shot_rel})",
            "功能说明": "### 限额校验\n\n超出日限额时拒绝支付并展示具体差额。\n\n### 1 元面额\n\n小额面额按普通上限放行。\n\n### 20 元面额\n\n常规面额按单日累计限额核验。",
            "异常与恢复": "查询无回应时保留原请求号等待查询确认，禁止重发扣款。",
            "验收": "### 验收条目\n\n| 编号 | 场景与前置 | 触发动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-1 | 设置日限额 100 元 | 提交 120 元消费 | 页面明确提示超出日限额且账户余额未扣减 | 提示超出日限额且未扣款 | 消费结果页与余额 | 钱包客户端与服务端 |",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 限额功能说明 | 评审人 | 核对业务行为与验收 |",
        }
        sections_txt = []
        app_start = story_txt.index("<!-- story-build:chapter 10-appendix -->")
        head_title = f"# {fid} 单日限额设置"
        for ch in CONTRACT["chapters"]:
            if ch["id"] == "10-appendix":
                continue
            sections_txt.append(f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{body_map[ch['title']]}\n")
        app_tail = story_txt[app_start:]
        app_tail = app_tail.replace("<!-- 待写：附录 -->\n\n", "")
        app_tail = app_tail.replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图采用既有消费鉴权接口。\n")
        app_tail = app_tail.replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n本需求沿用账户日限额本地字段。\n")
        app_tail = app_tail.replace("### 10.3 埋点\n", "### 10.3 埋点\n\n本需求不涉及新增埋点事件。\n")
        app_tail = app_tail.replace("### 10.2 规约\n", "### 10.2 规约\n\n本需求无新增激活规约义务。\n")
        mat_table = "\n".join([
            "### 10.4 材料清单", "",
            "| 材料 | 来源 | 贡献 |",
            "|---|---|---|",
            f"| [需求原稿 v1](<../{v1_read}>) | [v1 原件](<../{v1_orig}>) | 采用 v1 日限额校验规则；v2 留未采用库存 |",
            f"| [图片包说明](<../{ux_orig_rel}>) | [图片包原件](<../{ux_orig_rel}>) | 仅引提取图 {ux_img_rel}，文档正文未采用 |",
        ])
        app_tail = app_tail.replace("### 10.4 材料清单", mat_table)
        story_file.write_text(f"{head_title}\n\n" + "\n".join(sections_txt) + "\n" + app_tail, encoding="utf-8")

        # Sync project (.mmd generation + numbering preserving 20 元面额) & pass check -> next points to review --prepare
        c_p2, r_p2, _ = _run_cli(self.root, "project", "--feature", fid)
        self.assertEqual((0, 1), (c_p2, r_p2.get("figures")), r_p2)
        self.assertEqual([], r_p2.get("authoring_inputs", {}).get("pendingChapters"), r_p2)
        self.assertTrue(r_p2.get("authoring_inputs", {}).get("figureSources"), r_p2)
        _export_b01r2("r4-project-initial-and-continue.json", {
            "feature": fid,
            "initial_authoring_inputs": pr_inputs,
            "continue_authoring_inputs": r_p2.get("authoring_inputs"),
        })
        numbered_story = story_file.read_text(encoding="utf-8")
        self.assertIn("### 6.2 1 元面额", numbered_story)
        self.assertIn("### 6.3 20 元面额", numbered_story)
        self.assertNotIn("### 6.2 元面额", numbered_story)
        # S03: 不再要求对未引用的库存图执行 --caption-image --unused；check 直接放行
        c_chk, r_chk, _ = _run_cli(self.root, "check", "--feature", fid)
        self.assertEqual((0, True), (c_chk, r_chk.get("ok")), r_chk)
        c_rev_nxt, r_rev_nxt, raw_rev_nxt = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "review --prepare", True), (c_rev_nxt, r_rev_nxt.get("stage"), r_rev_nxt.get("next"), r_rev_nxt.get("work_remaining")), raw_rev_nxt)
        c_rev_st, r_rev_st, raw_rev_st = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual((0, "S4", "action", True), (c_rev_st, r_rev_st.get("stage"), r_rev_st.get("outcome"), r_rev_st.get("work_remaining")), raw_rev_st)

        # S03: 已退出按驼峰/下划线词形禁用的检查；保留只留表头空表、仓内路径红线与重复图片检查
        cur_ok = story_file.read_text(encoding="utf-8")
        story_file.write_text(cur_ok.replace("超出日限额时拒绝支付并展示具体差额。", "调用 `checkDailyLimitFoo()` 核验限额。"), encoding="utf-8")
        c_id_ok, r_id_ok, _ = _run_cli(self.root, "check", "--feature", fid)
        self.assertEqual((0, True), (c_id_ok, r_id_ok.get("ok")), r_id_ok)

        story_file.write_text(cur_ok.replace("超出日限额时拒绝支付并展示具体差额。", "超出日限额时拒绝支付。\n\n| 空列甲 | 空列乙 |\n|---|---|"), encoding="utf-8")
        c_empty_tbl, r_empty_tbl, _ = _run_cli(self.root, "check", "--feature", fid)
        self.assertEqual(1, c_empty_tbl)
        self.assertTrue(any("只写了表头" in p and "没有数据行" in p for p in r_empty_tbl.get("problems", [])), r_empty_tbl)

        story_file.write_text(cur_ok.replace("超出日限额时拒绝支付并展示具体差额。", f"超出日限额时见 doc/features/{fid}/AR/other.md。"), encoding="utf-8")
        c_path, r_path, _ = _run_cli(self.root, "check", "--feature", fid)
        self.assertEqual(1, c_path)
        self.assertTrue(any("含仓内路径" in p for p in r_path.get("problems", [])), r_path)

        story_file.write_text(cur_ok.replace("超出日限额时拒绝支付并展示具体差额。", f"超出日限额时见 ![图 2 · 重复图](../{shot_rel})。"), encoding="utf-8")
        c_p10, r_p10, _ = _run_cli(self.root, "check", "--feature", fid)
        self.assertEqual(1, c_p10)
        self.assertTrue(any("被引用了不止一次" in p for p in r_p10.get("problems", [])), r_p10)
        story_file.write_text(cur_ok, encoding="utf-8")

        # SVG reading view + Mermaid-only canonical SHA invariance + zero-write read
        st0 = _run_cli(self.root, "view", "--status", "--feature", fid)[1]
        self.assertEqual(1, len(st0["figures"]), st0)
        fig_id = st0["figures"][0]["id"]
        canon_before = _run_node(
            self.root,
            f"import crypto from 'node:crypto'; const {{ canonicalStoryBytes }} = await import({json.dumps(FIGURES.resolve().as_uri())});"
            "const c = canonicalStoryBytes(process.argv[1]);"
            "console.log(JSON.stringify({ sha: crypto.createHash('sha256').update(c.bytes).digest('hex'), problems: c.problems }));",
            str(feat),
        )
        canon_sha_before = json.loads(canon_before)["sha"]

        for legacy in ("review-request", "review-check"):
            self.assertEqual(1, _run_cli(self.root, "view", "--mode", legacy, "--id", fig_id, "--feature", fid)[0])
        svg_path = feat / "AR" / "figures" / f"{fig_id}.svg"
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><text x="10" y="20">限额流转</text></svg>\n', encoding="utf-8")
        c_req, r_req, raw_req = _run_cli(self.root, "review", "--prepare", "--figure", fig_id, "--creator", "Author-1", "--feature", fid)
        self.assertEqual(0, c_req, raw_req)
        fig_task_txt = (self.root / r_req["task"]).read_text(encoding="utf-8")
        self.assertIn(fig_id, fig_task_txt)
        self.assertIn("visual_verification", fig_task_txt)
        rep_path = self.root / r_req["report"]
        rep_path.parent.mkdir(parents=True, exist_ok=True)
        rep_path.write_text(
            f"content_key: {r_req['contentKey']}\nfigure_id: {fig_id}\nconclusion: pass\n"
            f"visual_verification: rendered_view\nviewed_artifact: AR/figures/{fig_id}.svg\n\n"
            "## 图审说明\n\n- 主线清晰，与 mmd 一致。\n",
            encoding="utf-8",
        )
        c_rec, _, raw_rec = _run_cli(
            self.root, "review", "--receive", "--feature", fid, "--task", r_req["task"],
            "--completion", json.dumps({"invocation": "s03-fig-1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_path.name, "sha256": hashlib.sha256(rep_path.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "Reviewer-2",
        )
        self.assertEqual(0, c_rec, raw_rec)
        self.assertEqual(0, _run_cli(self.root, "view", "--mode", "svg", "--feature", fid)[0])
        self.assertIn(f"![{fig_id}](figures/{fig_id}.svg)", story_file.read_text(encoding="utf-8"))

        svg_disk_bytes = story_file.read_bytes()
        mtime_ns = story_file.stat().st_mtime_ns
        c_chk_svg, r_chk_svg, _ = _run_cli(self.root, "check", "--feature", fid)
        self.assertEqual((0, True), (c_chk_svg, r_chk_svg.get("ok")), r_chk_svg)
        self.assertEqual(svg_disk_bytes, story_file.read_bytes())
        self.assertEqual(mtime_ns, story_file.stat().st_mtime_ns)
        canon_after = json.loads(_run_node(
            self.root,
            f"import crypto from 'node:crypto'; const {{ canonicalStoryBytes }} = await import({json.dumps(FIGURES.resolve().as_uri())});"
            "const c = canonicalStoryBytes(process.argv[1]);"
            "console.log(JSON.stringify({ sha: crypto.createHash('sha256').update(c.bytes).digest('hex'), problems: c.problems }));",
            str(feat),
        ))["sha"]
        self.assertEqual(canon_sha_before, canon_after, "SVG 视图不应改变正式 Mermaid canonical SHA-256")

        # ① 全篇独审登记与失鲜：与 s04 同一组真实入口 review --prepare / --receive / --check；报告是模型给的外部输入，这里只签收件与身份
        def story_review(invocation: str, *, force_new: bool = False, conclusion: str = "pass", reason: str = "") -> Path:
            args = ["review", "--feature", fid, "--prepare", "--reader", "task"]
            if force_new:
                args.append("--new")
            c_p, prep, raw_p = _run_cli(self.root, *args)
            self.assertEqual(0, c_p, raw_p)
            rep = self.root / prep["report"]
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(
                f"content_key: {prep['contentKey']}\nconclusion: {conclusion}\nenhance_figures: none\n\n"
                "## 第一章首答\n\n首章说明单日消费限额保护账户安全与超限拦截口径。\n",
                encoding="utf-8")
            rec_args = [
                "review", "--feature", fid, "--receive", "--task", prep["task"],
                "--completion", json.dumps({"invocation": invocation, "state": "completed"}),
                "--receipt", json.dumps({"status": "ok", "report_path": rep.name,
                                         "sha256": hashlib.sha256(rep.read_bytes()).hexdigest(), "blocker_count": 1 if conclusion == "fail" else 0}),
                "--executor", "offline-s03-story-reader",
            ]
            if reason:
                rec_args.extend(["--reason", reason])
            c_r, _, raw_r = _run_cli(self.root, *rec_args)
            self.assertEqual(0, c_r, raw_r)
            return rep

        # 合法：同一原件重读可用（再准备一次不重派），且首次全文独审任务直交第 1 章完整原文、完整 YAML 判据定位、盲读顺序与中性定位，不泄露后章/图/知识/材料/gap/答案
        rep = story_review("s03-story-1")
        initial_sr = [r for r in json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))["reviews"] if r.get("kind") == "story_review"][-1]
        initial_sr_task_text = (self.root / initial_sr["task"]).read_text(encoding="utf-8")
        for kept in (
            "`mode`: initial",
            "盲读优先",
            "只凭现在这章，说清谁原来遇到什么困难",
            "单日消费限额保护账户安全。",
            "第三步（首答与第 2–4 章冻结后再查）后续章节与中性依据定位",
            "第 2 章（L",
            "第 10 章（L",
            "rules/story-reader-rules.yaml",
            "skills/story/contracts/story-chapters.json",
            "doc/extensions/devops/knowledge/manifest.yaml",
            "story-figure:<ID>:begin",
            "不得只凭源码断定普通渲染清楚",
            "每读完一章只记录当章理解（当章明文、合理推断与当章尚不明白之处）",
            "禁止先看第 5–10 章或用后文替第 2–4 章补答",
            "AR/story-src/materials.json",
            "AR/story-src/state.json#answers",
        ):
            self.assertIn(kept, initial_sr_task_text)
        for leaked in (
            "阅读质量读法",
            "采用前置校验拦截超限请求",
            "materials.json#notes",
            "gap-settle-rule",
            "单日消费门限 5/10/20/30 元",
            "勾选协议后立即生效",
            "confirm_scope",
            "leak-secret-owner",
            "SECRET_UNLOCK_DO_NOT_LEAK",
            "local:prd.md@v2",
            fig_id,
            "svg=present",
            "svg=absent",
        ):
            self.assertNotIn(leaked, initial_sr_task_text)
        _export_b01r2("r4-reader-task-initial.md", initial_sr_task_text)
        c, r, raw = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, True), (c, r.get("deliverable")), raw)
        self.assertNotIn("blocking_details", r, "S03 已退出 blocking_details 镜像")
        c_re, prep_re, raw_re = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task")
        self.assertEqual(0, c_re, raw_re)
        self.assertTrue(prep_re.get("reused"), prep_re)
        # 坏件：固定正文只改已收到的独立报告 → 原签不再有效，登记被挡
        rep.write_text(rep.read_text(encoding="utf-8") + "\n## 事后追加\n\n改过的报告。\n", encoding="utf-8")
        c, r, raw = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False), (c, r.get("deliverable")), raw)
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid)[0])
        # 真实重新收件后恢复
        story_review("s03-story-2", force_new=True)
        c, r, raw = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, True), (c, r.get("deliverable")), raw)
        self.assertNotIn("blocking_details", r, "S03 已退出 blocking_details 镜像")
        # 坏件：实际设计原件经真实修订准入后变了，§10 机器区还是旧投影 → 旧稿不能继续冒当前投影
        bp_now = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        detail = next(d for d in bp_now["story_details"] if d["id"] == "cfg-1")
        detail["body"] = detail["body"].replace("wallet.limit.dailyEnabled", "wallet.limit.dailyCap")
        rev_file = feat / "blueprint" / "cand-s03-rev.yaml"
        rev_file.write_text(yaml.safe_dump(bp_now, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_p, prep2, raw_p = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(rev_file),
                                     "--provider", "offline-s03-reviewer")
        self.assertEqual(0, c_p, raw_p)
        rep2 = self.root / prep2["reply"]
        rep2.parent.mkdir(parents=True, exist_ok=True)
        rep2.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"}
                                              for it in bp_now.get("review_summary", {}).get("questioning", {}).get("items", [])]},
                                   ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        c_r2, _, raw_r2 = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", prep2["task"],
            "--completion", json.dumps({"invocation": "inv-s03-rev", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md",
                                     "sha256": hashlib.sha256(rep2.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--provider", "offline-s03-reviewer")
        self.assertEqual(0, c_r2, raw_r2)
        c_a2, adm2, raw_a2 = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", prep2["candidate"])
        self.assertEqual((0, True), (c_a2, adm2.get("ok")), raw_a2)
        # 旧稿的 §10 机器区还是旧键：check 必须指向附录配置区与真源的差异（不是任意非零），旧审也不可交付
        stale_story = story_file.read_text(encoding="utf-8")
        self.assertIn("wallet.limit.dailyEnabled", stale_story)
        self.assertNotIn("wallet.limit.dailyCap", stale_story)
        c_chk_d, r_chk_d, raw_chk_d = _run_cli(self.root, "check", "--feature", fid)
        problems_d = "\n".join(r_chk_d.get("problems") or [])
        self.assertEqual(1, c_chk_d, raw_chk_d)
        self.assertIn("的机器区与", problems_d, problems_d)
        self.assertIn("盘上是", problems_d, problems_d)
        self.assertIn("wallet.limit.dailyEnabled", problems_d, problems_d)
        self.assertIn("wallet.limit.dailyCap", problems_d, problems_d)
        c, r, raw = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False), (c, r.get("deliverable")), raw)
        # 正式重投影：机器区跟上设计，人工段保留；重新收件后恢复
        c_p3, _, raw_p3 = _run_cli(self.root, "project", "--feature", fid)
        self.assertEqual(0, c_p3, raw_p3)
        reprojected = story_file.read_text(encoding="utf-8")
        self.assertIn("wallet.limit.dailyCap", reprojected)
        self.assertNotIn("wallet.limit.dailyEnabled", reprojected)
        self.assertIn("超出日限额时拒绝支付并展示具体差额。", reprojected)
        # 重投影后图的资产变了：先按当前资产重新单图复核，再收全篇报告
        c_fq, r_fq, raw_fq = _run_cli(self.root, "review", "--prepare", "--figure", fig_id, "--creator", "Author-1", "--feature", fid)
        self.assertEqual(0, c_fq, raw_fq)
        fq_rep = self.root / r_fq["report"]
        fq_rep.parent.mkdir(parents=True, exist_ok=True)
        fq_rep.write_text(
            f"content_key: {r_fq['contentKey']}\nfigure_id: {fig_id}\nconclusion: pass\n"
            "visual_verification: source_only\n\n## 图审说明\n\n- 与当前 mmd 一致。\n", encoding="utf-8")
        c_fr, _, raw_fr = _run_cli(
            self.root, "review", "--receive", "--feature", fid, "--task", r_fq["task"],
            "--completion", json.dumps({"invocation": "s03-fig-2", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": fq_rep.name,
                                     "sha256": hashlib.sha256(fq_rep.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "Reviewer-2")
        self.assertEqual(0, c_fr, raw_fr)
        story_review("s03-story-3", force_new=True)
        c, r, raw = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, True), (c, r.get("deliverable")), raw)
        self.assertNotIn("blocking_details", r, "S03 已退出 blocking_details 镜像")

        # S03 / R8: full Ch1 verbatim (>12KB, one-step vs accept-then-complete), missing 01-background rejected, Ch5+ figure & enabled knowledge excluded
        task_mod_uri = (DEV_EXT / "base" / "hooks" / "shared" / "reader-review-task.mjs").resolve().as_uri()
        k_dir = self.root / "doc" / "extensions" / "devops" / "knowledge"
        k_manifest = k_dir / "manifest.yaml"
        k_manifest_orig = k_manifest.read_text(encoding="utf-8")
        created_k_files = []
        try:
            for sub, fname in (
                ("facts", "wallet-secret-fact.md"),
                ("constraints", "wallet-secret-rule.md"),
                ("patterns", "wallet-secret-pattern.md"),
            ):
                kp = k_dir / sub / fname
                kp.parent.mkdir(parents=True, exist_ok=True)
                kp.write_text(f"---\nname: {fname}\nkind: {sub}\nform: prose\napplies_when: always\n---\n\n内容。\n", encoding="utf-8")
                created_k_files.append(kp)
            k_manifest.write_text(
                "entries:\n"
                "  - {path: facts/wallet-secret-fact.md, enabled: true}\n"
                "  - {path: constraints/wallet-secret-rule.md, enabled: true}\n"
                "  - {path: patterns/wallet-secret-pattern.md, enabled: true}\n",
                encoding="utf-8",
            )
            long_mats = [{"id": f"local:extra/item-{i:03d}.md", "kind": "SR", "version": 1,
                          "sourcePath": f"doc/features/{fid}/inbox/extra/item-{i:03d}.md", "sourceSha16": f"{i:016x}",
                          "readingPath": f"doc/features/{fid}/SR/item-{i:03d}.md"} for i in range(90)]
            story_cur_bytes = story_file.read_text(encoding="utf-8")
            long_bullets = "\n".join(f"- 首章业务明细第 {i:03d} 项：校验账户单日限额与余额边界。" for i in range(200))
            long_ch1 = story_cur_bytes.replace(
                "单日消费限额保护账户安全。",
                "单日消费限额保护账户安全；点击提交后仅受理，需待云侧回执才算完成。\n\n" + long_bullets,
            )
            one_step_story = story_cur_bytes.replace(
                "单日消费限额保护账户安全。",
                "单日消费限额保护账户安全；点击冻结按钮后立即生效，无需额外回查。\n\n" + long_bullets,
            )
            broken_story = "# 无可靠章界正文\n\n## 其他无关标题\n\n没有背景章节。\n"
            long_task = _run_node(
                self.root,
                "const [modUri, root, fid, storyText, oneStep, broken, matsJson] = process.argv.slice(1);"
                "const { storyReviewTaskV1 } = await import(modUri);"
                "const mats = JSON.parse(matsJson);"
                "const args = {"
                "  projectRoot: root, feature: fid, featRel: `doc/features/${fid}`,"
                "  textKey: 'tk-long', contentKey: 'tk-long', reportRel: `doc/features/${fid}/AR/story-src/reviews/text/tk/reply.md`,"
                "  blueprintRev: 1, blueprintSha: 'sha256:00',"
                "  materials: mats.slice(0, 2), inventoryMaterials: mats.slice(2),"
                "  adoptedPrototypes: [{ path: `doc/features/${fid}/assets/ux/adopted_cand.png`, owner: 'local:adopted_cand.png', version: 1, caption: '已用图业务说明不得提前泄露' }],"
                "  availablePrototypes: [{ path: `doc/features/${fid}/assets/ux/unused_cand.png`, owner: 'local:unused_cand.png', version: 1, caption: '连续 3 次扣款失败后自动停用并需重新签约' }],"
                "  answers: [{ id: 'Q-secret', choice: 'confirm_scope', basis16: '0123456789abcdef', reply: 'SECRET_ANSWER_DO_NOT_LEAK' }],"
                "  openDecisions: [{ gap_id: 'GAP-99', owner: 'billing-owner', unlock_condition: 'signed SLA' }],"
                "};"
                "const body = storyReviewTaskV1({ ...args, storyBytes: storyText });"
                "const bodyOne = storyReviewTaskV1({ ...args, storyBytes: oneStep });"
                "let brokenErr = '';"
                "try { storyReviewTaskV1({ ...args, storyBytes: broken }); } catch (e) { brokenErr = String(e.message || e); }"
                "process.stdout.write(JSON.stringify({ len: Buffer.byteLength(body, 'utf8'), body, bodyOne, brokenErr }));",
                task_mod_uri, str(self.root), fid, long_ch1, one_step_story, broken_story, json.dumps(long_mats),
            )
            long_data = json.loads(long_task)
        finally:
            k_manifest.write_text(k_manifest_orig, encoding="utf-8")
            for kp in created_k_files:
                kp.unlink(missing_ok=True)
        self.assertGreater(long_data["len"], 12288)
        self.assertNotIn("12 KB 裁剪点", long_data["body"])
        self.assertIn("首章业务明细第 199 项", long_data["body"])
        self.assertIn("仅受理，需待云侧回执才算完成", long_data["body"])
        self.assertIn("点击冻结按钮后立即生效，无需额外回查。", long_data["bodyOne"])
        self.assertIn("01-background", long_data["brokenErr"], "缺少可靠首章边界时须直接报结构错误，不得截取前 200 行")
        self.assertNotIn("合法重现豁免", long_data["body"], "首送任务不得预抄完整 YAML 规则细则")
        for kept in (
            "rules/story-reader-rules.yaml",
            "skills/story/contracts/story-chapters.json",
            "doc/extensions/devops/knowledge/manifest.yaml",
            "第 2 章（L",
            "第 10 章（L",
            "story-figure:<ID>:begin",
            "不得只凭源码断定普通渲染清楚",
            "每读完一章只记录当章理解（当章明文、合理推断与当章尚不明白之处）",
            "禁止先看第 5–10 章或用后文替第 2–4 章补答",
        ):
            self.assertIn(kept, long_data["body"])
        for leaked in (
            "SECRET_ANSWER_DO_NOT_LEAK",
            "item-089.md",
            "assets/ux/adopted_cand.png",
            "assets/ux/unused_cand.png",
            "materials.json#notes",
            "已用图业务说明不得提前泄露",
            "连续 3 次扣款失败后自动停用并需重新签约",
            "GAP-99",
            "billing-owner",
            "signed SLA",
            fig_id,
            "svg=present",
            "svg=absent",
            "facts:wallet-secret-fact.md",
            "constraints:wallet-secret-rule.md",
            "patterns:wallet-secret-pattern.md",
            "wallet-secret-fact.md",
            "wallet-secret-rule.md",
            "wallet-secret-pattern.md",
        ):
            self.assertNotIn(leaked, long_data["body"])
        for rel_p in ("skills/story/phases/story-write.md", "skills/story/phases/update.md", "rules/story-reader-rules.yaml"):
            txt = (DEV_EXT / "base" / rel_p).read_text(encoding="utf-8")
            self.assertNotIn("写作设计", txt, rel_p)
            self.assertNotIn("回看清单", txt, rel_p)

        # S03 + R2/R9: missing/partial first-answer guards, --reader unavailable guard, concrete receive_command/cards, stale-pending/withdrawn/process-invalid/tamper recovery, --reason invalidation & 2x fail -> 3rd recheck
        c_pr_inv, pr_inv, raw_pr_inv = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--new")
        self.assertEqual(0, c_pr_inv, raw_pr_inv)
        self.assertIn(pr_inv["task"], pr_inv.get("receive_command", ""))
        self.assertIn("--executor", pr_inv.get("receive_command", ""))
        self.assertNotIn("<任务md路径>", pr_inv.get("receive_command", ""))
        # 报告缺失前 status/next 不得发必败 review --receive；--reader unavailable 与无参 --new 均阻断
        c_sp0, st_p0, raw_sp0 = _run_cli(self.root, "status", "--feature", fid)
        c_np0, nx_p0, raw_np0 = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "action", True, "review --prepare", pr_inv["task"], False, "missing"),
                         (c_sp0, st_p0.get("stage"), st_p0.get("outcome"), st_p0.get("work_remaining"), st_p0.get("next"), st_p0.get("review_task"), st_p0.get("report_receivable"), st_p0.get("report_status")), raw_sp0)
        self.assertEqual((0, "S4", "action", True, "review --prepare", pr_inv["task"], False, "missing"),
                         (c_np0, nx_p0.get("stage"), nx_p0.get("outcome"), nx_p0.get("work_remaining"), nx_p0.get("next"), nx_p0.get("review_task"), nx_p0.get("report_receivable"), nx_p0.get("report_status")), raw_np0)
        self.assertIn(pr_inv["task"], nx_p0.get("card", ""))
        self.assertTrue(nx_p0.get("invocation_check_guidance"), raw_np0)
        c_unav, unav_res, raw_unav = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--target", "story", "--reader", "unavailable", "--reason", "try fallback")
        self.assertEqual((0, "blocked", "rereview_pending"), (c_unav, unav_res.get("status"), unav_res.get("result")), raw_unav)
        c_new_blk, _, raw_new_blk = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--new")
        self.assertEqual(1, c_new_blk, raw_new_blk)
        self.assertIn(f"--feature {fid}", raw_new_blk)
        self.assertIn("--new --task", raw_new_blk)
        self.assertNotIn("review --receive", raw_new_blk)

        # 仅有第一章首答（缺 conclusion）不可收件，普通 prepare 复用不改盘，next 保持 review --prepare，receive 拒收；
        # 续办引导要求原调用只读自己既有答案追加缺项，且 task.md 保全首章与延迟后章行界但不泄露后文答案
        rep_inv = self.root / pr_inv["report"]
        rep_inv.parent.mkdir(parents=True, exist_ok=True)
        partial_ch1 = f"content_key: {pr_inv['contentKey']}\n\n## 第一章首答\n只看到了单日限额入口，尚未写完通篇结论。\n"
        rep_inv.write_text(partial_ch1, encoding="utf-8")
        c_re_part, p_re_part, raw_re_part = _run_cli(self.root, "review", "--feature", fid, "--prepare")
        self.assertEqual((0, True, pr_inv["task"], False, "first_answer_only"),
                         (c_re_part, p_re_part.get("reused"), p_re_part.get("task"), p_re_part.get("report_receivable"), p_re_part.get("report_status")), raw_re_part)
        self.assertIn("只读自己的既有答案", p_re_part.get("invocation_check_guidance", ""), p_re_part)
        self.assertIn("追加缺项", p_re_part.get("invocation_check_guidance", ""), p_re_part)
        self.assertNotIn("receive_command", p_re_part, p_re_part)
        pr_inv_task_txt = (self.root / pr_inv["task"]).read_text(encoding="utf-8")
        self.assertIn("单日消费限额保护账户安全。", pr_inv_task_txt)
        self.assertIn("只读自己的既有答案", pr_inv_task_txt)
        self.assertIn("第 2 章（L", pr_inv_task_txt)
        self.assertNotIn("采用前置校验拦截超限请求", pr_inv_task_txt)
        self.assertEqual(partial_ch1, rep_inv.read_text(encoding="utf-8"))
        c_nx_part, nx_part, raw_nx_part = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "review --prepare", False, "first_answer_only"),
                         (c_nx_part, nx_part.get("stage"), nx_part.get("next"), nx_part.get("report_receivable"), nx_part.get("report_status")), raw_nx_part)
        c_rx_part, _, raw_rx_part = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", pr_inv["task"],
            "--completion", json.dumps({"invocation": "inv-partial-blk", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_inv.name, "sha256": hashlib.sha256(rep_inv.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "reader-partial",
        )
        self.assertEqual(1, c_rx_part, raw_rx_part)

        rep_inv.write_text(
            f"content_key: {pr_inv['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n## 第一章首答\n\n越序提前看了后章。\n",
            encoding="utf-8",
        )
        inv_rec = json.dumps({"status": "ok", "report_path": rep_inv.name, "sha256": hashlib.sha256(rep_inv.read_bytes()).hexdigest(), "blocker_count": 0})
        inv_comp = json.dumps({"invocation": "s03-inval-pass", "state": "completed"})
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", pr_inv["task"],
            "--completion", inv_comp, "--receipt", inv_rec, "--executor", "offline-s03-story-reader",
        )[0])
        c_inv2, r_inv2, raw_inv2 = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", pr_inv["task"],
            "--completion", inv_comp, "--receipt", inv_rec, "--executor", "offline-s03-story-reader",
            "--reason", "首答前提前读取第 5 章内容，首读资格失效",
        )
        self.assertEqual((0, True, True), (c_inv2, r_inv2.get("invalidated"), r_inv2.get("superseded")), raw_inv2)
        # Re-receiving an invalidated round cannot restore qualification
        self.assertEqual(1, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", pr_inv["task"],
            "--completion", inv_comp, "--receipt", inv_rec, "--executor", "offline-s03-story-reader",
        )[0])
        c_chk_inv, r_chk_inv, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False, "blocked"), (c_chk_inv, r_chk_inv.get("deliverable"), r_chk_inv.get("status")), r_chk_inv)
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid)[0])

        # Replacing the invalidated round picks previous valid report (NOT invalidated rep_inv); full receivable fail report flips status/next to --receive & blocks --new/missing --executor
        c_p_f1, p_f1, raw_p_f1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task")
        self.assertEqual(0, c_p_f1, raw_p_f1)
        self.assertNotEqual(pr_inv["report"], p_f1.get("previous_report"), p_f1)
        rep_f1 = self.root / p_f1["report"]
        rep_f1.parent.mkdir(parents=True, exist_ok=True)
        rep_f1.write_text(f"content_key: {p_f1['contentKey']}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答\n\n缺结果判定。\n", encoding="utf-8")
        sha_f1 = hashlib.sha256(rep_f1.read_bytes()).hexdigest()
        c_sp_rdy, st_rdy, raw_sp_rdy = _run_cli(self.root, "status", "--feature", fid)
        c_np_rdy, nx_rdy, raw_np_rdy = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "action", True, "review --receive", p_f1["task"], True),
                         (c_sp_rdy, st_rdy.get("stage"), st_rdy.get("outcome"), st_rdy.get("work_remaining"), st_rdy.get("next"), st_rdy.get("review_task"), st_rdy.get("report_receivable")), raw_sp_rdy)
        self.assertEqual((0, "S4", "action", True, "review --receive", p_f1["task"], True),
                         (c_np_rdy, nx_rdy.get("stage"), nx_rdy.get("outcome"), nx_rdy.get("work_remaining"), nx_rdy.get("next"), nx_rdy.get("review_task"), nx_rdy.get("report_receivable")), raw_np_rdy)
        for cmd_val in (st_rdy.get("next_public_command", ""), nx_rdy.get("next_public_command", ""), nx_rdy.get("card", "")):
            self.assertIn(p_f1["task"], cmd_val)
            self.assertIn("--executor", cmd_val)
            self.assertNotIn("<任务md路径>", cmd_val)
        c_wd_cli_blk, _, raw_wd_cli_blk = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", p_f1["task"], "--completion", json.dumps({"invocation": "wd-f1-skip", "state": "cancelled"}),
            "--reason", "aborted",
        )
        self.assertEqual(1, c_wd_cli_blk, raw_wd_cli_blk)
        self.assertIn("存在可收件的待收任务", raw_wd_cli_blk)
        self.assertIn("禁止用 --new 跳过收件", raw_wd_cli_blk)
        c_no_exec, _, raw_no_exec = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_f1["task"],
            "--completion", json.dumps({"invocation": "inv-f1-noexec", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_f1.name, "sha256": sha_f1, "blocker_count": 1}),
        )
        self.assertEqual(1, c_no_exec, raw_no_exec)
        self.assertIn("--executor", raw_no_exec)
        # --reason MUST reject erasing a fail conclusion
        self.assertEqual(1, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_f1["task"],
            "--completion", json.dumps({"invocation": "s03-fail-1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_f1.name, "sha256": sha_f1, "blocker_count": 1}),
            "--executor", "offline-s03-story-reader", "--reason", "不得抹掉真实否决",
        )[0])
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_f1["task"],
            "--completion", json.dumps({"invocation": "s03-fail-1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_f1.name, "sha256": sha_f1, "blocker_count": 1}),
            "--executor", "offline-s03-story-reader",
        )[0])
        # R3: 当前版否决与改稿后未处理否决，在修稿者首次决定前通过 review --check 给出原报告路径、阻断和归责（蓝图 vs 正文）
        c_chk_f1, chk_f1, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False), (c_chk_f1, chk_f1.get("deliverable")), chk_f1)
        fsr1 = chk_f1.get("failed_story_review") or {}
        self.assertEqual(p_f1["report"], fsr1.get("report"), chk_f1)
        self.assertTrue(any("缺结果判定" in b for b in fsr1.get("blockers", [])), fsr1)
        self.assertIn("component-blueprint.yaml", fsr1.get("attribution", ""), fsr1)
        self.assertIn("AR/story.md", fsr1.get("attribution", ""), fsr1)
        # 2nd fail
        c_p_f2, p_f2, _ = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--new")
        self.assertEqual(p_f1["report"], p_f2.get("previous_report"), p_f2)
        rep_f2 = self.root / p_f2["report"]
        rep_f2.parent.mkdir(parents=True, exist_ok=True)
        rep_f2.write_text(f"content_key: {p_f2['contentKey']}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答\n\n仍缺终端反馈区分。\n", encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_f2["task"],
            "--completion", json.dumps({"invocation": "s03-fail-2", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_f2.name, "sha256": hashlib.sha256(rep_f2.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "offline-s03-story-reader",
        )[0])
        # 3rd recheck sees 2nd fail report as previous_report; editing story while p_f3 pending triggers stale_pending & explicit --new withdrawal without --target story
        c_p_f3, p_f3, _ = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--new")
        self.assertEqual(0, c_p_f3)
        self.assertEqual(p_f2["report"], p_f3.get("previous_report"), p_f3)
        p_f3_task_txt = (self.root / p_f3["task"]).read_text(encoding="utf-8")
        self.assertIn(p_f2["report"], p_f3_task_txt)
        # 首次盲读者首读段不得接收前报内容或整改答案（只给路径到第三步）
        p_f3_step1 = p_f3_task_txt.split("## 本轮唯一首读原文")[0]
        self.assertIn("暂不开第 2–10 章、规则细则、人答、会议、材料、前报或蓝图", p_f3_step1)
        self.assertNotIn("仍缺终端反馈区分", p_f3_task_txt)
        rep_f3 = self.root / p_f3["report"]
        rep_f3.parent.mkdir(parents=True, exist_ok=True)
        partial2 = "## 第一章首答\n未及完成即取消，保留首答原文件。\n"
        rep_f3.write_text(partial2, encoding="utf-8")
        p_f3_task_bytes = (self.root / p_f3["task"]).read_bytes()
        story_file.write_text(
            story_file.read_text(encoding="utf-8").replace("超出日限额时拒绝支付并展示具体差额。", "超出日限额时拒绝支付并展示差额与清晰恢复指引。"),
            encoding="utf-8",
        )
        c_chk_st, chk_st, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False, p_f3["task"]), (c_chk_st, chk_st.get("deliverable"), chk_st.get("stale_pending_story_review", {}).get("task")), chk_st)
        c_st_chg, st_chg, raw_st_chg = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual((0, "S4", "review --prepare", False), (c_st_chg, st_chg.get("stage"), st_chg.get("next"), st_chg.get("report_receivable")), raw_st_chg)
        c_nx_chg, nx_chg, raw_nx_chg = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "review --prepare", False), (c_nx_chg, nx_chg.get("stage"), nx_chg.get("next"), nx_chg.get("report_receivable")), raw_nx_chg)
        c_plain_chg, _, raw_plain_chg = _run_cli(self.root, "review", "--feature", fid, "--prepare")
        self.assertEqual(1, c_plain_chg, raw_plain_chg)
        self.assertIn(p_f3["task"], raw_plain_chg)
        self.assertEqual(partial2, rep_f3.read_text(encoding="utf-8"))
        self.assertEqual(p_f3_task_bytes, (self.root / p_f3["task"]).read_bytes())

        c_no_new, _, raw_no_new = _run_cli(
            self.root, "review", "--feature", fid, "--prepare",
            "--task", p_f3["task"], "--completion", json.dumps({"invocation": "wd-s03-bad", "state": "cancelled"}),
            "--reason", "missing --new",
        )
        self.assertEqual(1, c_no_new, raw_no_new)
        self.assertIn("--new", raw_no_new)
        # 没有原终止凭据（缺失 --completion）只能报未证，不得撤回或覆盖首答
        c_no_comp, _, raw_no_comp = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", p_f3["task"], "--reason", "missing completion credential",
        )
        self.assertEqual(1, c_no_comp, raw_no_comp)
        self.assertIn("终止", raw_no_comp)
        self.assertEqual(partial2, rep_f3.read_text(encoding="utf-8"))
        c_wd_ok, r3, raw_wd_ok = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", p_f3["task"], "--completion", json.dumps({"invocation": "wd-s03-r2-ok", "state": "cancelled"}),
            "--reason", "reader cancelled after ch1 first-answer",
        )
        self.assertEqual((0, False, p_f2["report"]), (c_wd_ok, r3.get("reused"), r3.get("previous_report")), raw_wd_ok)
        self.assertEqual(partial2, rep_f3.read_text(encoding="utf-8"), "撤回后原部分首答报告不得被覆盖")
        self.assertEqual(p_f3_task_bytes, (self.root / p_f3["task"]).read_bytes(), "撤回后旧待收任务原件必须完整保留")
        c_r3_re, r3_re, raw_r3_re = _run_cli(self.root, "review", "--feature", fid, "--prepare")
        self.assertEqual((0, True, r3["task"], p_f2["report"]), (c_r3_re, r3_re.get("reused"), r3_re.get("task"), r3_re.get("previous_report")), raw_r3_re)
        st_after_wd = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        pf2_rec = next(r for r in st_after_wd["reviews"] if r.get("task") == p_f2["task"])
        pf3_rec = next(r for r in st_after_wd["reviews"] if r.get("task") == p_f3["task"])
        self.assertEqual("fail", pf2_rec.get("received", {}).get("conclusion"), "先前的实质 fail 不得被擦除")
        self.assertFalse(bool(pf2_rec.get("superseded")))
        self.assertEqual("withdrawn", pf3_rec.get("disposition"))

        # 过程失效（blocker_count=0）可随 --reason 作废且保留原 fail 报告，但不代替实质阻断
        rep_r3 = self.root / r3["report"]
        rep_r3.parent.mkdir(parents=True, exist_ok=True)
        rep_r3_txt = f"content_key: {r3['contentKey']}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答\n因提前看到第五章，过程失效无实质稿件阻断。\n"
        rep_r3.write_text(rep_r3_txt, encoding="utf-8")
        c_dup_inv, _, raw_dup_inv = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r3["task"],
            "--completion", json.dumps({"invocation": "wd-s03-r2-ok", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_r3.name, "sha256": hashlib.sha256(rep_r3.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "reader-dup",
        )
        self.assertEqual(1, c_dup_inv, raw_dup_inv)
        self.assertIn("wd-s03-r2-ok", raw_dup_inv)
        c_sub_inv, _, raw_sub_inv = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r3["task"],
            "--completion", json.dumps({"invocation": "inv-s03-r3-proc", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_r3.name, "sha256": hashlib.sha256(rep_r3.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "reader-proc", "--reason", "不得用 reason 抹掉实质否决",
        )
        self.assertEqual(1, c_sub_inv, raw_sub_inv)
        c_proc_inv, r_proc_inv, raw_proc_inv = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r3["task"],
            "--completion", json.dumps({"invocation": "inv-s03-r3-proc", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_r3.name, "sha256": hashlib.sha256(rep_r3.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "reader-proc", "--reason", "提前读到后章导致首读过程失效（无实质否决）",
        )
        self.assertEqual((0, True, "fail"), (c_proc_inv, r_proc_inv.get("invalidated"), r_proc_inv.get("conclusion")), raw_proc_inv)
        self.assertEqual(rep_r3_txt, rep_r3.read_text(encoding="utf-8"))
        c_chk_proc, chk_proc, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False), (c_chk_proc, chk_proc.get("deliverable")), chk_proc)

        # F组：原轮已有完整否决/通过且终止凭据齐全、随后改稿或原稿损坏 -> --new 不可跳过收件，原轮可收，旧 pass 不得授当前通过
        c_hf, r_hf, raw_hf = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task")
        self.assertEqual(0, c_hf, raw_hf)
        rep_hf = self.root / r_hf["report"]
        rep_hf.parent.mkdir(parents=True, exist_ok=True)
        rep_hf.write_text(
            f"content_key: {r_hf['contentKey']}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答\n\n历史完整否决。\n",
            encoding="utf-8",
        )
        orig_story_before_f = story_file.read_text(encoding="utf-8")
        story_file.write_text(orig_story_before_f + "\n<!-- f-hist-edit-1 -->\n", encoding="utf-8")
        c_hf_skip, _, raw_hf_skip = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", r_hf["task"], "--completion", json.dumps({"invocation": "wd-hf-skip", "state": "completed"}),
            "--reason", "企图跳过改稿前完整否决",
        )
        self.assertEqual(1, c_hf_skip, f"改稿前已有完整否决时 --new 不得跳过收件：{raw_hf_skip}")
        c_nx_hf, nx_hf, _ = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "review --receive", True),
                         (c_nx_hf, nx_hf.get("stage"), nx_hf.get("next"), nx_hf.get("report_receivable")), nx_hf)
        c_rec_hf, rec_hf, raw_rec_hf = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r_hf["task"],
            "--completion", json.dumps({"invocation": "inv-f-hist-fail", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_hf.name, "sha256": hashlib.sha256(rep_hf.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "reader-hist-fail",
        )
        self.assertEqual((0, True, False, "fail"), (c_rec_hf, rec_hf.get("historical_round"), rec_hf.get("applies_to_current"), rec_hf.get("conclusion")), raw_rec_hf)
        # 历史 fail 收件后，当前新稿尚未复核过，review --check 须在修稿者首次决定前给出未处理原报告路径、阻断和归责
        c_chk_hf, chk_hf, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False), (c_chk_hf, chk_hf.get("deliverable")), chk_hf)
        unres_hf = chk_hf.get("unresolved_failed_story_review") or {}
        self.assertEqual((r_hf["report"], True, 1), (unres_hf.get("report"), unres_hf.get("historical"), unres_hf.get("blocker_count")), chk_hf)
        self.assertTrue(any("历史完整否决" in b for b in unres_hf.get("blockers", [])), unres_hf)
        self.assertIn("component-blueprint.yaml", unres_hf.get("attribution", ""), unres_hf)
        self.assertIn("AR/story.md", unres_hf.get("attribution", ""), unres_hf)
        self.assertTrue(any(r_hf["report"] in p and "component-blueprint.yaml" in p for p in chk_hf.get("problems", [])), chk_hf)
        # 历史 pass 后改稿：收件成功但不改写新稿状态区，当前稿仍不可交付
        c_hp, r_hp, raw_hp = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task")
        self.assertEqual(0, c_hp, raw_hp)
        rep_hp = self.root / r_hp["report"]
        rep_hp.parent.mkdir(parents=True, exist_ok=True)
        rep_hp.write_text(
            f"content_key: {r_hp['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n## 第一章首答\n\n历史完整通过。\n",
            encoding="utf-8",
        )
        status_zone_marker = (
            "\n<!-- story-build:begin 审查状态 · 来自 state.json -->\n"
            "- 审查结论：`rereview_pending`（新稿待独立复核）\n"
            "<!-- story-build:end -->\n"
        )
        story_after_hp = orig_story_before_f.replace(
            "<!-- story-build:chapter 10-appendix -->",
            status_zone_marker + "\n<!-- story-build:chapter 10-appendix -->",
        ) + "\n<!-- f-hist-edit-2 -->\n"
        story_file.write_text(story_after_hp, encoding="utf-8")
        c_rec_hp, rec_hp, raw_rec_hp = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r_hp["task"],
            "--completion", json.dumps({"invocation": "inv-f-hist-pass", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_hp.name, "sha256": hashlib.sha256(rep_hp.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "reader-hist-pass",
        )
        self.assertEqual((0, True, False, "pass"), (c_rec_hp, rec_hp.get("historical_round"), rec_hp.get("applies_to_current"), rec_hp.get("conclusion")), raw_rec_hp)
        self.assertEqual(story_after_hp, story_file.read_text(encoding="utf-8"), "收历史 pass 不得改写或清空新稿状态区")
        self.assertIn("rereview_pending", story_file.read_text(encoding="utf-8"))
        c_chk_hp, chk_hp, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False), (c_chk_hp, chk_hp.get("deliverable")), f"历史 pass 不得给新稿授通过：{chk_hp}")
        story_file.write_text(orig_story_before_f + "\n<!-- f-hist-edit-2 -->\n", encoding="utf-8")
        # 原稿随后损坏时仍可保存原轮合法回件且当前稿资格明确 unverified
        c_hd, r_hd, raw_hd = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task")
        self.assertEqual(0, c_hd, raw_hd)
        rep_hd = self.root / r_hd["report"]
        rep_hd.parent.mkdir(parents=True, exist_ok=True)
        rep_hd.write_text(
            f"content_key: {r_hd['contentKey']}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答\n\n坏稿前完整否决。\n",
            encoding="utf-8",
        )
        story_file.unlink()
        try:
            c_rec_hd, rec_hd, raw_rec_hd = _run_cli(
                self.root, "review", "--feature", fid, "--receive", "--task", r_hd["task"],
                "--completion", json.dumps({"invocation": "inv-f-hist-damaged", "state": "completed"}),
                "--receipt", json.dumps({"status": "ok", "report_path": rep_hd.name, "sha256": hashlib.sha256(rep_hd.read_bytes()).hexdigest(), "blocker_count": 1}),
                "--executor", "reader-hist-damaged",
            )
            self.assertEqual((0, True, False, "unverified"),
                             (c_rec_hd, rec_hd.get("historical_round"), rec_hd.get("applies_to_current"), rec_hd.get("current_qualification")),
                             raw_rec_hd)
        finally:
            story_file.write_text(orig_story_before_f, encoding="utf-8")

        # r4: creator 隔离、task 规则、不可收复用不发 receive_command、单动作卡、task.md 篡改恢复闭环与 S6 收尾
        c_r4, r4, raw_r4 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--creator", "story-author-r4")
        self.assertEqual((0, False, r_hd["report"]), (c_r4, r4.get("reused"), r4.get("previous_report")), raw_r4)
        r4_task_txt = (self.root / r4["task"]).read_text(encoding="utf-8")
        self.assertNotIn("当章明文 / 合理推断 / 后续章节才澄清", r4_task_txt)
        self.assertIn("blocker_count=0", r4_task_txt)
        self.assertIn("保留已经写下的判断，从第一项尚未完成的阅读继续。只在原报告追加。", r4_task_txt)
        c_r4_re, r4_re, raw_r4_re = _run_cli(self.root, "review", "--feature", fid, "--prepare")
        self.assertEqual((0, True, False), (c_r4_re, r4_re.get("reused"), r4_re.get("report_receivable")), raw_r4_re)
        self.assertNotIn("receive_command", r4_re, f"未取得可收终稿时 prepare 复用不得返回 receive_command：{r4_re}")
        self.assertIn(f"--feature {fid}", r4_re.get("invocation_check_guidance", ""))
        self.assertNotIn('"state":"cancelled"', r4_re.get("invocation_check_guidance", ""))
        c_nx_r4, nx_r4, raw_nx_r4 = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", False), (c_nx_r4, nx_r4.get("stage"), nx_r4.get("report_receivable")), raw_nx_r4)
        r4_card = nx_r4.get("card", "")
        for bad_tok in ("写全正文", "publish --register", "--reader unavailable", '"state":"cancelled"'):
            self.assertNotIn(bad_tok, r4_card, f"S4 待处置卡不得混入 {bad_tok}：\n{r4_card}")
        self.assertIn(f"--feature {fid}", r4_card)
        c_chk_pend, chk_pend, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False), (c_chk_pend, chk_pend.get("deliverable")), chk_pend)
        self.assertTrue(chk_pend.get("missing_artifacts"), chk_pend)

        r4_rep_abs = self.root / r4["report"]
        r4_rep_abs.parent.mkdir(parents=True, exist_ok=True)
        r4_rep_abs.write_text(
            f"content_key: {r4['contentKey']}\nconclusion: pass\nenhance_figures: {fig_id}\n\n## 第一章首答\n\n已核。\n\n## 通篇复核\n\n闭合。\n",
            encoding="utf-8",
        )
        r4_sha = hashlib.sha256(r4_rep_abs.read_bytes()).hexdigest()
        c_same_id, _, raw_same_id = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r4["task"],
            "--completion", json.dumps({"invocation": "inv-s03-r4-same", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": r4_rep_abs.name, "sha256": r4_sha, "blocker_count": 0}),
            "--executor", "story-author-r4",
        )
        self.assertEqual(1, c_same_id, f"全文审查同身份 creator===executor 必须拒收：{raw_same_id}")
        self.assertIn("独立隔离", raw_same_id)

        r4_task_abs_pre = self.root / r4["task"]
        r4_task_orig_pre = r4_task_abs_pre.read_bytes()
        try:
            r4_task_abs_pre.write_bytes(r4_task_orig_pre + b"\n<!-- corrupted-task -->\n")
            c_st_t, st_t, raw_st_t = _run_cli(self.root, "status", "--feature", fid)
            c_nx_t, nx_t, raw_nx_t = _run_cli(self.root, "next", "--feature", fid)
            self.assertEqual((0, "S4", "review --prepare", False, "task_tampered_with_report"),
                             (c_st_t, st_t.get("stage"), st_t.get("next"), st_t.get("report_receivable"), st_t.get("report_status")), raw_st_t)
            self.assertEqual((0, "S4", "review --prepare", False, "task_tampered_with_report"),
                             (c_nx_t, nx_t.get("stage"), nx_t.get("next"), nx_t.get("report_receivable"), nx_t.get("report_status")), raw_nx_t)
            c_rx_t, _, raw_rx_t = _run_cli(
                self.root, "review", "--feature", fid, "--receive", "--task", r4["task"],
                "--completion", json.dumps({"invocation": "inv-s03-r4-tamp", "state": "completed"}),
                "--receipt", json.dumps({"status": "ok", "report_path": r4_rep_abs.name, "sha256": r4_sha, "blocker_count": 0}),
                "--executor", "reader-s03-tamp",
            )
            self.assertEqual(1, c_rx_t, f"task.md 篡改时 receive 必须拒收：{raw_rx_t}")
            c_wd_t, wd_t, raw_wd_t = _run_cli(
                self.root, "review", "--feature", fid, "--prepare", "--creator", "story-author-r4-wd", "--new",
                "--task", r4["task"],
                "--completion", json.dumps({"invocation": "inv-s03-r4-wd", "state": "aborted"}),
                "--reason", "task.md 原件损坏须撤回重派",
            )
            self.assertEqual((0, False), (c_wd_t, wd_t.get("reused")), raw_wd_t)
            r4 = wd_t
        finally:
            r4_task_abs_pre.write_bytes(r4_task_orig_pre)
        r4_new_task = self.root / r4["task"]
        r4_new_orig = r4_new_task.read_bytes()
        r4_new_rep = self.root / r4["report"]
        r4_new_rep.parent.mkdir(parents=True, exist_ok=True)
        r4_new_rep.write_text(
            f"content_key: {r4['contentKey']}\nconclusion: pass\nenhance_figures: {fig_id}\n\n## 第一章首答\n\n已核。\n\n## 通篇复核\n\n闭合。\n",
            encoding="utf-8",
        )
        r4_new_task.write_bytes(r4_new_orig + b"\n<!-- tmp-corrupt -->\n")
        self.assertEqual(False, _run_cli(self.root, "status", "--feature", fid)[1].get("report_receivable"))
        r4_new_task.write_bytes(r4_new_orig)
        self.assertEqual(True, _run_cli(self.root, "status", "--feature", fid)[1].get("report_receivable"))
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r4["task"],
            "--completion", json.dumps({"invocation": "inv-s03-r4-ok", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": r4_new_rep.name, "sha256": hashlib.sha256(r4_new_rep.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "reader-s03-r4",
        )[0])
        try:
            r4_new_task.write_bytes(r4_new_orig + b"\n<!-- tamper -->\n")
            _, chk_st_tamp, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
            self.assertFalse(chk_st_tamp.get("deliverable"), chk_st_tamp)
            self.assertIn("任务原件", str(chk_st_tamp.get("problems")))
        finally:
            r4_new_task.write_bytes(r4_new_orig)

        # 新正文版重核单图 -> 登记 -> check --deliver 放行 -> S6 corrupt blueprint 报 blocked + work_remaining=True
        c_fq3, r_fq3, raw_fq3 = _run_cli(self.root, "review", "--prepare", "--figure", fig_id, "--creator", "Author-1", "--feature", fid)
        self.assertEqual(0, c_fq3, raw_fq3)
        fq3_rep = self.root / r_fq3["report"]
        fq3_rep.parent.mkdir(parents=True, exist_ok=True)
        fq3_rep.write_text(
            f"content_key: {r_fq3['contentKey']}\nfigure_id: {fig_id}\nconclusion: pass\n"
            "visual_verification: source_only\n\n## 图审说明\n\n- 与当前 mmd 一致。\n", encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--receive", "--feature", fid, "--task", r_fq3["task"],
            "--completion", json.dumps({"invocation": "s03-fig-3", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": fq3_rep.name, "sha256": hashlib.sha256(fq3_rep.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--executor", "Reviewer-2",
        )[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid)[0])
        c_dlv_txt, _, raw_dlv_txt = _run_cli(self.root, "check", "--deliver", "--feature", fid, json_flag=False)
        self.assertEqual(0, c_dlv_txt, raw_dlv_txt)
        self.assertNotIn("goal-mode-entry.ts --prepare-scope", raw_dlv_txt)
        st_path = feat / "AR" / "story-src" / "state.json"
        st_orig_bytes = st_path.read_bytes()
        try:
            st_blk = json.loads(st_orig_bytes.decode("utf-8"))
            st_blk["blueprint"]["blueprint_id"] = "MISSING-BP-FOR-BLOCKED"
            st_path.write_text(json.dumps(st_blk, ensure_ascii=False, indent=2), encoding="utf-8")
            c_s6_blk, s6_blk, raw_s6_blk = _run_cli(self.root, "status", "--feature", fid)
            self.assertEqual((0, "S6", "blocked", True), (c_s6_blk, s6_blk.get("stage"), s6_blk.get("outcome"), s6_blk.get("work_remaining")), raw_s6_blk)
        finally:
            st_path.write_bytes(st_orig_bytes)

        # 纯未采用库存新增（同源再 import prd v3 或新库存）不得使已审 textKey 失鲜
        c_pre_inv, r_pre_inv, raw_pre_inv = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, True), (c_pre_inv, r_pre_inv.get("deliverable")), raw_pre_inv)
        key_before_inv = r_pre_inv["textKey"]
        (inbox / "extra_inventory.md").write_text("# 未采用补充库\n\n纯库存记录。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text(json.dumps({
            "prd.md": "RR", "shot.png": "UX", "unused_proto.png": "UX", "ux_screens.docx": "IMAGES", "extra_inventory.md": "SR",
        }), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        c_inv_re, p_inv_re, raw_inv_re = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task")
        self.assertEqual((0, True, key_before_inv), (c_inv_re, p_inv_re.get("reused"), p_inv_re.get("contentKey")), raw_inv_re)
        c_inv_chk, r_inv_chk, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, True), (c_inv_chk, r_inv_chk.get("deliverable")), r_inv_chk)
        _export_b01r2("r4-materials-and-adoption.json", {
            "feature": fid,
            "adopted_materials": pr_inputs.get("adoptedMaterials"),
            "inventory_materials": pr_inputs.get("inventoryMaterials"),
            "adopted_prototypes": pr_inputs.get("adoptedPrototypes"),
            "available_prototypes": pr_inputs.get("availablePrototypes"),
            "blueprint_graphs": pr_inputs.get("blueprintGraphs"),
            "textKey_before_inventory_add": key_before_inv,
            "prepare_after_inventory_add": p_inv_re,
        })

        # projectAppendix hand-edit guard: when new projection rows become empty, hand-edited zone MUST fail instead of silent delete
        bp_empty_cfg = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp_empty_cfg["story_details"] = []
        bp_file.write_text(yaml.safe_dump(bp_empty_cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
        story_mod_text = story_file.read_text(encoding="utf-8").replace("wallet.limit.dailyCap", "HAND_EDITED_SECRET_ZONE")
        story_file.write_text(story_mod_text, encoding="utf-8")
        self.assertEqual(1, _run_cli(self.root, "project", "--feature", fid)[0], "手改过的机器区在新投影为空时不能静默删掉")

    def test_r7_real_maison_blueprints_ch1_and_recovery_leads(self) -> None:
        """S03 §1：真实十章 project/next 共用单次原生投影导航，保十章真 ID、合同 relation 与四态原文；验一次完成、先受理后完成、仅异常记录与两独立 success 互不先后。"""
        import design_fixture  # noqa: PLC0415

        review_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "review.mjs").resolve().as_uri()
        driver_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "next-driver.mjs").resolve().as_uri()

        # 1) CLI parity: real admitted Maison blueprint -> project JSON, project text, and next card share projection headings + chapterGuidance + Ch7 recovery mutation
        fid = "FT-R7-CLI"
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        feat_r7 = self.root / "doc" / "features" / fid
        (feat_r7 / "inbox" / "prd.md").write_text("# 自动补款需求\n\n当余额低于阈值时按约定单次补款。\n", encoding="utf-8")
        (feat_r7 / "inbox" / ".classify.json").write_text(json.dumps({"prd.md": "RR"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        design_fixture.write_gaps(feat_r7 / "AR" / "story-src")
        _, nxt_w, _ = _run_cli(self.root, "next", "--feature", fid)
        ans_r7 = feat_r7 / "AR" / "story-src" / "ans.json"
        ans_r7.write_text(json.dumps({"id": nxt_w["question"], "basis": nxt_w["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_r7))[0])
        self.assertEqual((0, "S3"), (_run_cli(self.root, "status", "--feature", fid)[0], _run_cli(self.root, "status", "--feature", fid)[1].get("stage")))
        bp_file = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        bp_cli = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        mat_r7 = json.loads((feat_r7 / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        rr_ref = mat_r7["items"][0]["reading"]["path"]
        base_dec = copy.deepcopy(bp_cli["decisions_and_gaps"]["decisions"][0])
        base_dec["decision_id"] = "dec-r7-recovery"
        v0 = bp_cli["design_views"][0]
        base_dec["target_ref"] = f"view:{v0['view_id']}/node:{v0['nodes'][0]['node_id']}"
        base_dec["operation_outcomes"] = [{
            "operation_id": "opAutoTopup",
            "authority_ref": "decision:dec-r7-recovery",
            "source_refs": [f"doc/features/{fid}/{rr_ref}"],
            "outcomes": [{
                "kind": k,
                "applicability": "applies",
                "visible_result": "显示核对中状态",
                "allowed_actions": ["等待定时对账"],
                "forbidden_actions": ["重复自动补款"],
                "recovery_owner": "WalletRecoveryV1",
                "authority_source": "decision:dec-r7-recovery",
            } for k in ("unknown_timeout", "partial_side_effect", "rejected", "success")],
        }]
        bp_cli["decisions_and_gaps"]["decisions"].append(base_dec)
        bp_file.write_text(yaml.safe_dump(bp_cli, allow_unicode=True, sort_keys=False), encoding="utf-8")

        def _r7_reply(bp_obj: dict, scopes: list[str]) -> str:
            qs = {it["scope_ref"]: it for it in bp_obj["review_summary"]["questioning"]["items"]}
            tmpl = copy.deepcopy(next(iter(qs.values())))
            items = []
            for ref in scopes:
                row = copy.deepcopy(qs.get(ref, tmpl))
                row["scope_ref"] = ref
                row["disposition"] = "answered_with_evidence"
                items.append(row)
            return json.dumps({"items": items}, ensure_ascii=False, indent=2, default=str)

        c_p1, prep1, raw_p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(bp_file), "--provider", "off-r7")
        self.assertEqual(0, c_p1, raw_p1)
        rep1 = self.root / prep1["reply"]
        rep1.parent.mkdir(parents=True, exist_ok=True)
        rep1.write_text(_r7_reply(bp_cli, prep1["selected_scopes"]), encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive",
            "--task", prep1["task"],
            "--completion", json.dumps({"invocation": "inv-r7-1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep1.name, "sha256": hashlib.sha256(rep1.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--provider", "off-r7",
        )[0])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", prep1["candidate"])[0])

        def _resolve_blueprint_anchor(locator_str: str) -> object:
            file_rel, anchor = locator_str.split("#", 1)
            bp_disk = yaml.safe_load((self.root / file_rel).read_text(encoding="utf-8"))
            cur: object = bp_disk
            tokens = [t for t in anchor.split(".") if t]
            for i_tok, tok in enumerate(tokens):
                m_arr = re.fullmatch(r"([A-Za-z0-9_]+)\[(.*)\]", tok)
                if not m_arr:
                    self.assertIsInstance(cur, dict, f"{locator_str} @ {tok}")
                    self.assertIn(tok, cur, f"{locator_str} missing {tok}")
                    cur = cur[tok]
                    continue
                key, idx_raw = m_arr.group(1), m_arr.group(2)
                self.assertIsInstance(cur, dict, f"{locator_str} @ {tok}")
                self.assertIn(key, cur, f"{locator_str} missing {key}")
                cur = cur[key]
                if idx_raw == "":
                    # e.g. goals[].statement
                    rest = tokens[i_tok + 1:]
                    self.assertIsInstance(cur, list, f"{locator_str} @ {tok}")
                    out_items = []
                    for elem in cur:
                        sub = elem
                        for rt in rest:
                            self.assertIsInstance(sub, dict, f"{locator_str} @ {rt}")
                            sub = sub[rt]
                        out_items.append(sub)
                    return out_items
                if idx_raw.isdigit():
                    idx = int(idx_raw)
                    self.assertIsInstance(cur, list, f"{locator_str} @ {tok}")
                    self.assertLess(idx, len(cur), f"{locator_str} index {idx} out of range")
                    cur = cur[idx]
                else:
                    if isinstance(cur, dict):
                        self.assertIn(idx_raw, cur, f"{locator_str} missing view {idx_raw}")
                        cur = cur[idx_raw]
                    elif isinstance(cur, list):
                        cur = next(v for v in cur if isinstance(v, dict) and v.get("view_id") == idx_raw)
                    else:
                        self.fail(f"{locator_str} unexpected container for {tok}: {type(cur)}")
            return cur

        def _extract_bp_locators(text: str) -> list[str]:
            return re.findall(r"doc/features/[^\s（），；、)》]+?component-blueprint\.yaml#[A-Za-z0-9_.\[\]]+", text)

        c_pj, pj_json, raw_pj = _run_cli(self.root, "project", "--feature", fid, json_flag=True)
        self.assertEqual(0, c_pj, raw_pj)
        c_pt, _, raw_pt = _run_cli(self.root, "project", "--feature", fid, json_flag=False)
        self.assertEqual(0, c_pt, raw_pt)
        c_nt, _, raw_nt = _run_cli(self.root, "next", "--feature", fid, json_flag=False)
        self.assertEqual(0, c_nt, raw_nt)
        ai1 = pj_json["authoring_inputs"]
        self.assertEqual([c["id"] for c in CONTRACT["chapters"]], [c["id"] for c in ai1["chapterGuidance"]])
        for ch_idx, ch_item in enumerate(ai1["chapterGuidance"]):
            self.assertEqual(CONTRACT["chapters"][ch_idx]["questions"], ch_item.get("questions"), ch_item)
            self.assertIn(f"#chapters[{ch_idx}].questions", ch_item.get("question_locator", ""))
        self.assertNotIn("ch1_leads", ai1["chapterGuidance"][0])
        self.assertNotIn("projection_navigation", ai1, "E2 退去按投影标题解析的影子导航")
        self.assertNotIn("summary_facts", ai1["chapterGuidance"][0], "E2 退去 Ch1 影子事实副本")
        self.assertTrue(isinstance(ai1["author_guidance"]["ch1_first_feedback"], str) and ai1["author_guidance"]["ch1_first_feedback"].strip())
        self.assertTrue(isinstance(ai1["author_guidance"]["authoring_formula"], str) and ai1["author_guidance"]["authoring_formula"].strip())
        self.assertTrue((ai1.get("shared_locators") or {}).get("blueprint", "").endswith("component-blueprint.yaml"), ai1)
        self.assertTrue((ai1.get("shared_locators") or {}).get("review_projection", "").endswith("component-blueprint.review.md"), ai1)
        self.assertTrue((ai1.get("shared_locators") or {}).get("chapters_contract", "").endswith("story-chapters.json"), ai1)
        for line in ai1["cardLines"]:
            self.assertNotIn("[object Object]", line)
            self.assertIn(line, raw_pt)
            self.assertIn(line, raw_nt, "project 返回与 next 卡须共用同一组定位")
        self.assertIn(ai1["author_guidance"]["ch1_first_feedback"], raw_nt)
        # R14: 退出二次业务值转储，不得在卡或定位内联展开 recovery_owner/outcomes 值；改沿返回定位打开蓝图原件核对
        self.assertNotIn("WalletRecoveryV1", raw_nt)
        self.assertNotIn("WalletRecoveryV1", raw_pt)
        ch7_1 = next(ch for ch in ai1["chapterGuidance"] if ch["id"] == "07-exceptions")
        self.assertNotIn("leads", ch7_1, "S03 已退出 ch7 leads 摘录链")
        self.assertNotIn("operation_mounts", ch7_1, "E2 退去 Ch7 影子数组副本，改由 canonical_locators 直指真源")
        self.assertNotIn("failure_recoveries", ch7_1, "E2 退去 Ch7 影子数组副本")
        ch7_1_txt = "\n".join(ch7_1["canonical_locators"])
        self.assertIn("opAutoTopup", ch7_1_txt)
        self.assertIn("decision:dec-r7-recovery", ch7_1_txt)
        self.assertNotIn("WalletRecoveryV1", ch7_1_txt)
        self.assertNotIn('"outcomes":', ch7_1_txt)
        locs_v1 = _extract_bp_locators(ch7_1_txt)
        self.assertTrue(locs_v1, ch7_1_txt)
        op_v1_obj = next(_resolve_blueprint_anchor(loc) for loc in locs_v1 if "operation_outcomes" in loc)
        self.assertEqual("opAutoTopup", op_v1_obj["operation_id"])
        self.assertTrue(all(o["recovery_owner"] == "WalletRecoveryV1" for o in op_v1_obj["outcomes"]), op_v1_obj)

        # Mutate recovery owner in v2 candidate -> re-admit -> verify locator still resolves to updated blueprint value on disk without dumping values into card
        bp_cli2 = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp_cli2["revision"] = int(bp_cli2.get("revision", 1)) + 1
        for o in bp_cli2["decisions_and_gaps"]["decisions"][-1]["operation_outcomes"][0]["outcomes"]:
            o["recovery_owner"] = "WalletRecoveryV2-Escalated"
        cand2 = bp_file.parent / "cand-r7-v2.yaml"
        cand2.write_text(yaml.safe_dump(bp_cli2, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_p2, prep2, raw_p2 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand2), "--provider", "off-r7")
        self.assertEqual(0, c_p2, raw_p2)
        rep2 = self.root / prep2["reply"]
        rep2.parent.mkdir(parents=True, exist_ok=True)
        rep2.write_text(_r7_reply(bp_cli2, prep2["selected_scopes"]), encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive",
            "--task", prep2["task"],
            "--completion", json.dumps({"invocation": "inv-r7-2", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep2.name, "sha256": hashlib.sha256(rep2.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--provider", "off-r7",
        )[0])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", prep2["candidate"])[0])
        c_pj2, pj2_json, raw_pj2 = _run_cli(self.root, "project", "--feature", fid, json_flag=True)
        self.assertEqual(0, c_pj2, raw_pj2)
        c_pt2, _, raw_pt2 = _run_cli(self.root, "project", "--feature", fid, json_flag=False)
        self.assertEqual(0, c_pt2, raw_pt2)
        c_nt2, _, raw_nt2 = _run_cli(self.root, "next", "--feature", fid, json_flag=False)
        self.assertEqual(0, c_nt2, raw_nt2)
        ch7_2 = next(ch for ch in pj2_json["authoring_inputs"]["chapterGuidance"] if ch["id"] == "07-exceptions")
        ch7_2_txt = "\n".join(ch7_2["canonical_locators"])
        self.assertNotIn("WalletRecoveryV2-Escalated", ch7_2_txt)
        self.assertNotIn("WalletRecoveryV2-Escalated", raw_pt2)
        self.assertNotIn("WalletRecoveryV2-Escalated", raw_nt2)
        locs_v2 = _extract_bp_locators(ch7_2_txt)
        op_v2_obj = next(_resolve_blueprint_anchor(loc) for loc in locs_v2 if "operation_outcomes" in loc)
        self.assertTrue(all(o["recovery_owner"] == "WalletRecoveryV2-Escalated" for o in op_v2_obj["outcomes"]), op_v2_obj)

        # 2) 多形态蓝图原件定位验证：沿返回的实际文件路径、对象和锚点定位打开蓝图原件，核对多操作、对象形态、failure_recovery、门限与末项；缺失投影时回同版 canonical YAML 精确锚点
        def _op(op_id: str, owner: str, succ: str | None, unk: str) -> dict:
            return {
                "operation_id": op_id,
                "authority_ref": owner,
                "outcomes": [
                    {"kind": "unknown_timeout", "applicability": "applies", "visible_result": unk,
                     "recovery_owner": {"team": "cloud-recon", "action": "poll_ledger"},
                     "authority_source": {"system": "ledger", "field": "tx_status"},
                     "forbidden_actions": [{"action": "resubmit_new_order", "why": "prevent double charge"}]},
                    {"kind": "partial_side_effect", "applicability": "not_applicable", "inapplicable_reason": "单步写入"},
                    {"kind": "rejected", "applicability": "applies", "visible_result": f"{op_id}被拒绝", "recovery_owner": "端侧"},
                    ({"kind": "success", "applicability": "applies", "visible_result": succ, "recovery_owner": "页面"}
                     if succ else {"kind": "success", "applicability": "not_applicable", "inapplicable_reason": "仅异常待回查"}),
                ],
            }

        bp_variants = {
            "one_step": {
                "review_summary": {"problem": "无法即时冻结副卡", "goals": [{"statement": "点击后即时冻结"}], "in_scope": ["副卡冻结"]},
                "contracts": [{"contract_id": "ct-freeze", "operation_outcomes": [_op("freezeCard", "contract:ct-freeze", "立即显示已冻结", "冻结超时待查")]}],
            },
            "accept_then_complete": {
                "review_summary": {"problem": "分享状态无法跟踪", "goals": [{"statement": "发起后可见待接受并支持接受入卡包"}], "in_scope": ["分享发起与接受"]},
                "design_views": [{"view_id": "runtime", "runtime_data_flows": [{
                    "flow_id": "share-flow", "title": "分享写链",
                    "failure_recovery": {"strategy": "idempotent_poll", "owner": {"service": "share-cloud", "retry_after_sec": 30}},
                    "mutations": [
                        {"mutation_id": "m-create", "operation_outcomes": [_op("createShare", "view:runtime/flow:share-flow#m-create", "列表出现待接受条目", "发起超时待核")]},
                        {"mutation_id": "m-accept", "operation_outcomes": [_op("acceptShare", "view:runtime/flow:share-flow#m-accept", "共享钥匙入卡包", "接受超时待核")]},
                    ],
                }]}],
            },
            "exception_only": {
                "review_summary": {"problem": "签约回调可能延迟", "goals": ["等待免密签约回执"], "in_scope": ["签约页"]},
                "design_views": {"scenarios": {"nodes": [{"node_id": "sc-sign", "label": "免密签约", "acceptance": {"boundaries": [
                    {"id": "AC-SIGN-BOUND-1", "threshold": "100元/笔"},
                    {"id": "AC-SIGN-LAST", "threshold": "单日累计上限500元"},
                ]}}]},
                                 "runtime": {"runtime_data_flows": [{"flow_id": "flow-sign", "mutations": [
                                     {"mutation_id": "m-sign", "operation_outcomes": [_op("createContract", "decision:d-wait", None, "签约结果待确认")]},
                                 ]}]}},
            },
            "two_independent_success": {
                "review_summary": {"problem": "双开关独立生效", "goals": ["分别控制提醒与额度"], "in_scope": ["提醒开关", "额度开关"]},
                "contracts": [
                    {"contract_id": "ct-alert", "operation_outcomes": [_op("toggleAlert", "contract:ct-alert", "提醒开关更新", "提醒超时")]},
                    {"contract_id": "ct-cap", "operation_outcomes": [
                        _op("updateCap", "contract:ct-cap", "额度生效", "额度超时"),
                        _op("confirmCapTail", "contract:ct-cap", "末项额度确认生效", "末项超时待查"),
                    ]},
                ],
            },
        }
        for k, bp_obj in bp_variants.items():
            var_bp_path = self.root / "doc" / "features" / f"FT-VAR-{k}" / "blueprint" / "component-blueprint.yaml"
            var_bp_path.parent.mkdir(parents=True, exist_ok=True)
            var_bp_path.write_text(yaml.safe_dump(bp_obj, allow_unicode=True, sort_keys=False), encoding="utf-8")

        probe = json.loads(_run_node(
            self.root,
            "const [root, revUri, drvUri, varsJson] = process.argv.slice(1);"
            "const { summarizeAuthoringInputs } = await import(revUri);"
            "const { resolveProjectPaths } = await import(drvUri);"
            "const vars = JSON.parse(varsJson), out = {};"
            "for (const [k, bp] of Object.entries(vars)) {"
            "  out[k] = summarizeAuthoringInputs(resolveProjectPaths(root, `FT-VAR-${k}`), { schema: 1, feature: `FT-VAR-${k}`, answers: [] }, null, { status: 'ok', blueprint: null });"
            "}"
            "console.log(JSON.stringify(out));",
            self.root.as_posix(), review_uri, driver_uri, json.dumps(bp_variants, ensure_ascii=False),
        ))
        for k, res in probe.items():
            self.assertNotIn("projection_navigation", res, k)
            self.assertIsNone(res["shared_locators"]["review_projection"], k)
            self.assertIn("component-blueprint.yaml", res["shared_locators"]["blueprint"])
            ch1 = next(c for c in res["chapterGuidance"] if c["id"] == "01-background")
            ch7 = next(c for c in res["chapterGuidance"] if c["id"] == "07-exceptions")
            ch1_txt = "\n".join(ch1["canonical_locators"])
            ch7_txt = "\n".join(ch7["canonical_locators"])
            card_txt = "\n".join(res["cardLines"])
            # R14: 作者卡与定位中绝不转储问题/目标/范围/outcomes/failure_recovery 值副本
            self.assertNotIn("unknown_timeout", ch1_txt, k)
            self.assertNotIn("最早可见反馈：", ch1_txt)
            self.assertNotIn('"team":"cloud-recon"', ch7_txt, k)
            self.assertNotIn('"action":"poll_ledger"', ch7_txt, k)
            self.assertNotIn('"system":"ledger"', ch7_txt, k)
            self.assertNotIn('"action":"resubmit_new_order"', ch7_txt, k)
            self.assertNotIn("idempotent_poll", ch7_txt, k)
            self.assertNotIn(bp_variants[k]["review_summary"]["problem"], card_txt, k)
            self.assertNotIn(bp_variants[k]["review_summary"]["in_scope"][0], card_txt, k)
            self.assertNotIn("[object Object]", ch7_txt, k)
            self.assertTrue(ch7["canonical_locators"], k)
            # 缺投影时仍给精确 #... 锚点（不能只剩文件名），且沿返回定位打开磁盘原件可核对对象形态与末项
            ch1_locs = _extract_bp_locators(ch1_txt)
            ch7_locs = _extract_bp_locators(ch7_txt)
            self.assertTrue(any("#review_summary.problem" in l for l in ch1_locs), ch1_locs)
            self.assertTrue(any("#review_summary.goals" in l for l in ch1_locs), ch1_locs)
            self.assertTrue(any("#review_summary.in_scope" in l for l in ch1_locs), ch1_locs)
            self.assertEqual(bp_variants[k]["review_summary"]["problem"], _resolve_blueprint_anchor(next(l for l in ch1_locs if "#review_summary.problem" in l)))
            self.assertEqual(bp_variants[k]["review_summary"]["in_scope"], _resolve_blueprint_anchor(next(l for l in ch1_locs if "#review_summary.in_scope" in l)))
            op_locs = [l for l in ch7_locs if "operation_outcomes" in l]
            self.assertTrue(op_locs, ch7_locs)
            for ol in op_locs:
                resolved_op = _resolve_blueprint_anchor(ol)
                self.assertEqual("cloud-recon", resolved_op["outcomes"][0]["recovery_owner"]["team"], resolved_op)
                self.assertEqual("ledger", resolved_op["outcomes"][0]["authority_source"]["system"], resolved_op)
                self.assertEqual("resubmit_new_order", resolved_op["outcomes"][0]["forbidden_actions"][0]["action"], resolved_op)
                self.assertIn(resolved_op["outcomes"][-1]["kind"], ("success",), resolved_op)

        # 流恢复定位打开实际 failure_recovery 对象；多操作保留全部操作且不转储值
        acc_ch7_txt = "\n".join(next(c for c in probe["accept_then_complete"]["chapterGuidance"] if c["id"] == "07-exceptions")["canonical_locators"])
        fr_loc = next(l for l in _extract_bp_locators(acc_ch7_txt) if l.endswith(".failure_recovery"))
        self.assertEqual({"strategy": "idempotent_poll", "owner": {"service": "share-cloud", "retry_after_sec": 30}}, _resolve_blueprint_anchor(fr_loc))

        # Exception-only：保留视图/流与门限验收末项定位，打开原件可核阈值与末项；未知结果不泄露到 Ch1
        exc_ch1 = "\n".join(next(c for c in probe["exception_only"]["chapterGuidance"] if c["id"] == "01-background")["canonical_locators"])
        self.assertIn("view:scenarios/node:sc-sign", exc_ch1)
        self.assertIn("view:runtime/flow:flow-sign", exc_ch1)
        self.assertNotIn("签约结果待确认", exc_ch1)
        exc_ac_locs = [l for l in _extract_bp_locators(exc_ch1) if ".acceptance." in l]
        self.assertEqual(2, len(exc_ac_locs), exc_ac_locs)
        self.assertEqual({"id": "AC-SIGN-LAST", "threshold": "单日累计上限500元"}, _resolve_blueprint_anchor(exc_ac_locs[-1]))

        # Two independent success + 末项操作：全部 operation_id/owner 与末项均可沿定位直达蓝图原件且不预设先后
        two_locs_txt = "\n".join(next(c for c in probe["two_independent_success"]["chapterGuidance"] if c["id"] == "07-exceptions")["canonical_locators"])
        for expected_op in ("toggleAlert", "updateCap", "confirmCapTail"):
            self.assertIn(expected_op, two_locs_txt)
        two_op_locs = [l for l in _extract_bp_locators(two_locs_txt) if "operation_outcomes" in l]
        self.assertEqual(["toggleAlert", "updateCap", "confirmCapTail"], [_resolve_blueprint_anchor(l)["operation_id"] for l in two_op_locs])
        self.assertEqual("末项额度确认生效", _resolve_blueprint_anchor(two_op_locs[-1])["outcomes"][-1]["visible_result"])


if __name__ == "__main__":
    unittest.main()
