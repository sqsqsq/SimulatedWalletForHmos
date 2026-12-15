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
        for rel, sha in deps.items():
            self.assertIn(f"`{rel}` (sha256:{sha})", task_txt)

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
        _, nxt, _ = _run_cli(self.root, "next", "--feature", fid)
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
        c_rev_nxt, r_rev_nxt, _ = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "review --prepare"), (c_rev_nxt, r_rev_nxt["stage"], r_rev_nxt["next"]), r_rev_nxt)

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

        # 合法：同一原件重读可用（再准备一次不重派），且首次全文独审任务直交第 1 章完整原文、完整 YAML 判据与中性定位，不泄露后章/材料/gap/图名/答案
        rep = story_review("s03-story-1")
        initial_sr = [r for r in json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))["reviews"] if r.get("kind") == "story_review"][-1]
        initial_sr_task_text = (self.root / initial_sr["task"]).read_text(encoding="utf-8")
        self.assertIn("`mode`: initial", initial_sr_task_text)
        self.assertIn("只凭现在这章，讲清谁原来遇到什么困难", initial_sr_task_text)
        self.assertIn("单日消费限额保护账户安全。", initial_sr_task_text)
        self.assertIn("阅读质量读法", initial_sr_task_text)
        self.assertIn("阻断发现", initial_sr_task_text)
        self.assertIn("AR/story-src/materials.json", initial_sr_task_text)
        self.assertIn("AR/story-src/state.json#answers", initial_sr_task_text)
        self.assertNotIn("采用前置校验拦截超限请求", initial_sr_task_text)
        self.assertNotIn("materials.json#notes", initial_sr_task_text)
        self.assertNotIn("gap-settle-rule", initial_sr_task_text)
        self.assertNotIn("单日消费门限 5/10/20/30 元", initial_sr_task_text)
        self.assertNotIn("勾选协议后立即生效", initial_sr_task_text)
        self.assertNotIn("confirm_scope", initial_sr_task_text)
        self.assertNotIn("leak-secret-owner", initial_sr_task_text)
        self.assertNotIn("SECRET_UNLOCK_DO_NOT_LEAK", initial_sr_task_text)
        _export_b01r2("r4-reader-task-initial.md", initial_sr_task_text)
        c, r, raw = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, True), (c, r.get("deliverable")), raw)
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

        # R4: blind first-read (full Ch1 + full YAML rules + neutral locators, zero answer/material/gap/figure/chapter2-10 leaks), zero 12KB tail truncation
        latest_sr = [r for r in json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))["reviews"] if r.get("kind") == "story_review"][-1]
        sr_task_text = (self.root / latest_sr["task"]).read_text(encoding="utf-8")
        self.assertIn("盲读优先", sr_task_text)
        self.assertIn("第三步（首答与第 2–4 章冻结后再查）后续章节与中性依据定位", sr_task_text)
        self.assertIn("单日消费限额保护账户安全。", sr_task_text)
        self.assertIn("阅读质量读法", sr_task_text)
        self.assertNotIn("confirm_scope", sr_task_text)
        self.assertNotIn("gap-settle-rule", sr_task_text)
        self.assertNotIn("leak-secret-owner", sr_task_text)
        self.assertNotIn("SECRET_UNLOCK_DO_NOT_LEAK", sr_task_text)
        self.assertNotIn("local:prd.md@v2", sr_task_text)
        self.assertNotIn("materials.json#notes", sr_task_text)
        self.assertNotIn("单日消费门限 5/10/20/30 元", sr_task_text)
        self.assertIn("state.json#answers", sr_task_text)
        _export_b01r2("r4-reader-task.md", sr_task_text)

        # 纯未采用库存新增（同源再 import prd v3 或新库存）不得使已审 textKey 失鲜
        key_before_inv = latest_sr["textKey"]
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

        # S03: full YAML criteria + full Chapter 1 verbatim + neutral locators without 12KB tail truncation or secret leaks
        task_mod_uri = (DEV_EXT / "base" / "hooks" / "shared" / "reader-review-task.mjs").resolve().as_uri()
        long_mats = [{"id": f"local:extra/item-{i:03d}.md", "kind": "SR", "version": 1,
                      "sourcePath": f"doc/features/{fid}/inbox/extra/item-{i:03d}.md", "sourceSha16": f"{i:016x}",
                      "readingPath": f"doc/features/{fid}/SR/item-{i:03d}.md"} for i in range(90)]
        long_ch1 = story_file.read_text(encoding="utf-8").replace(
            "单日消费限额保护账户安全。",
            "单日消费限额保护账户安全。\n\n" + "\n".join(f"- 首章业务明细第 {i:03d} 项：校验账户单日限额与余额边界。" for i in range(200)),
        )
        long_task = _run_node(
            self.root,
            "const [modUri, root, fid, storyText, matsJson] = process.argv.slice(1);"
            "const { storyReviewTaskV1 } = await import(modUri);"
            "const body = storyReviewTaskV1({"
            "  projectRoot: root, feature: fid, featRel: `doc/features/${fid}`,"
            "  textKey: 'tk-long', contentKey: 'tk-long', reportRel: `doc/features/${fid}/AR/story-src/reviews/text/tk/reply.md`,"
            "  storyBytes: storyText, blueprintRev: 1, blueprintSha: 'sha256:00',"
            "  materials: JSON.parse(matsJson).slice(0, 2), inventoryMaterials: JSON.parse(matsJson).slice(2),"
            "  adoptedPrototypes: [{ path: `doc/features/${fid}/assets/ux/adopted_cand.png`, owner: 'local:adopted_cand.png', version: 1, caption: '已用图业务说明不得提前泄露' }],"
            "  availablePrototypes: [{ path: `doc/features/${fid}/assets/ux/unused_cand.png`, owner: 'local:unused_cand.png', version: 1, caption: '连续 3 次扣款失败后自动停用并需重新签约' }],"
            "  answers: [{ id: 'Q-secret', choice: 'confirm_scope', basis16: '0123456789abcdef', reply: 'SECRET_ANSWER_DO_NOT_LEAK' }],"
            "  openDecisions: [{ gap_id: 'GAP-99', owner: 'billing-owner', unlock_condition: 'signed SLA' }],"
            "});"
            "process.stdout.write(JSON.stringify({ len: Buffer.byteLength(body, 'utf8'), body }));",
            task_mod_uri, str(self.root), fid, long_ch1, json.dumps(long_mats),
        )
        long_data = json.loads(long_task)
        self.assertGreater(long_data["len"], 12288)
        self.assertNotIn("12 KB 裁剪点", long_data["body"])
        self.assertIn("首章业务明细第 199 项", long_data["body"])
        self.assertIn("合法重现豁免", long_data["body"])
        self.assertNotIn("SECRET_ANSWER_DO_NOT_LEAK", long_data["body"])
        self.assertNotIn("item-089.md", long_data["body"])
        self.assertNotIn("assets/ux/adopted_cand.png", long_data["body"])
        self.assertNotIn("assets/ux/unused_cand.png", long_data["body"])
        self.assertNotIn("materials.json#notes", long_data["body"])
        self.assertNotIn("已用图业务说明不得提前泄露", long_data["body"])
        self.assertNotIn("连续 3 次扣款失败后自动停用并需重新签约", long_data["body"])
        self.assertNotIn("GAP-99", long_data["body"])
        self.assertNotIn("billing-owner", long_data["body"])
        self.assertNotIn("signed SLA", long_data["body"])
        for rel_p in ("skills/story/phases/story-write.md", "skills/story/phases/update.md", "rules/story-reader-rules.yaml"):
            txt = (DEV_EXT / "base" / rel_p).read_text(encoding="utf-8")
            self.assertNotIn("写作设计", txt, rel_p)
            self.assertNotIn("回看清单", txt, rel_p)

        # S03: --reason invalidation on pass (post-hoc + rejected on fail + no fallback + skip in previous_report) & 2x fail -> 3rd recheck
        c_pr_inv, pr_inv, raw_pr_inv = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--new")
        self.assertEqual(0, c_pr_inv, raw_pr_inv)
        rep_inv = self.root / pr_inv["report"]
        rep_inv.parent.mkdir(parents=True, exist_ok=True)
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

        # Replacing the invalidated round picks previous valid report (NOT invalidated rep_inv) and then two fails advance previous_report cleanly
        c_p_f1, p_f1, raw_p_f1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task")
        self.assertEqual(0, c_p_f1, raw_p_f1)
        self.assertNotEqual(pr_inv["report"], p_f1.get("previous_report"), p_f1)
        rep_f1 = self.root / p_f1["report"]
        rep_f1.parent.mkdir(parents=True, exist_ok=True)
        rep_f1.write_text(f"content_key: {p_f1['contentKey']}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答\n\n缺结果判定。\n", encoding="utf-8")
        # --reason MUST reject erasing a fail conclusion
        self.assertEqual(1, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_f1["task"],
            "--completion", json.dumps({"invocation": "s03-fail-1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_f1.name, "sha256": hashlib.sha256(rep_f1.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "offline-s03-story-reader", "--reason", "不得抹掉真实否决",
        )[0])
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p_f1["task"],
            "--completion", json.dumps({"invocation": "s03-fail-1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep_f1.name, "sha256": hashlib.sha256(rep_f1.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "offline-s03-story-reader",
        )[0])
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
        # 3rd recheck sees 2nd fail report as previous_report
        c_p_f3, p_f3, _ = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--new")
        self.assertEqual(0, c_p_f3)
        self.assertEqual(p_f2["report"], p_f3.get("previous_report"), p_f3)
        self.assertIn(p_f2["report"], (self.root / p_f3["task"]).read_text(encoding="utf-8"))

        # projectAppendix hand-edit guard: when new projection rows become empty, hand-edited zone MUST fail instead of silent delete
        bp_empty_cfg = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp_empty_cfg["story_details"] = []
        bp_file.write_text(yaml.safe_dump(bp_empty_cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
        story_mod_text = story_file.read_text(encoding="utf-8").replace("wallet.limit.dailyCap", "HAND_EDITED_SECRET_ZONE")
        story_file.write_text(story_mod_text, encoding="utf-8")
        self.assertEqual(1, _run_cli(self.root, "project", "--feature", fid)[0], "手改过的机器区在新投影为空时不能静默删掉")

    def test_r7_real_maison_blueprints_ch1_and_recovery_leads(self) -> None:
        import design_fixture  # noqa: PLC0415

        review_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "review.mjs").resolve().as_uri()
        driver_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "next-driver.mjs").resolve().as_uri()

        bp_a = {
            "schema_version": "component-blueprint@1",
            "blueprint_id": "FT-R7-A",
            "component_id": "wallet-main",
            "review_summary": {
                "title": "自动周期充值开关",
                "summary": {"prose": "支持用户按阈值开启自动充值并随时停用", "meaning": "自动充值能力"},
                "background": "余额不足时用户需手动跳出付款页补足金额",
                "problem": "手动充值导致夜间自动扣费频繁失败",
                "goals": ["设置低余额阈值后自动触发单次补款"],
                "in_scope": "阈值配置与单次自动补款",
                "non_goals": "不支持跨币种透支",
            },
            "design_views": [{
                "view_id": "runtime",
                "title": "自动补款主视图",
                "nodes": [{
                    "node_id": "auto-topup-trigger",
                    "title": "补款触发器",
                    "acceptance": {
                        "criteria": [{"ac_id": "AC-A1", "expected_behavior": "余额低于阈值时仅发起一次补款"}],
                        "boundaries": ["单日最多自动补款两次"],
                    },
                }],
                "runtime_data_flows": [{
                    "flow_id": "flow-topup",
                    "title": "余额不足触发补款流",
                    "trigger": "余额低于预设阈值",
                    "failure_recovery": {"condition": "渠道超时未决", "owner": "WalletMain", "action": "保留原单号等待查证，禁止二次发起"},
                    "mutations": [{
                        "mutation_id": "mut-topup-state",
                        "operation_outcomes": {
                            "unknown": {"known_by": "WalletMain", "user_action": "等待通知", "prohibited_actions": ["重复自动补款"]},
                        },
                    }],
                }],
            }],
            "contracts": [{
                "contract_id": "ct-topup",
                "operation": "executeAutoTopup",
                "operation_outcomes": {
                    "rejected": {"known_by": "客户端", "user_action": "改绑卡后重试"},
                    "unknown": {"known_by": "对账任务", "recovery_action": "按原单号轮询终态"},
                },
            }],
            "providers": [{"provider_id": "BankChannel", "role": "扣款渠道"}],
            "relations": [{"from": "WalletMain", "to": "BankChannel", "kind": "calls"}],
            "decisions_and_gaps": {
                "decisions": [{"decision_id": "DEC-A1", "summary": "仅支持借记卡自动补款"}],
                "gaps": [],
            },
            "story_details": [{"detail_id": "SD-A1", "summary": "关闭开关后在途单照常核对终态"}],
            "discovery": {
                "facts": [{"fact_id": "F-A1", "summary": "现有扣款通道返回异步受理号"}],
                "inputs": {"current_scope_items": [{"item_id": "SI-A1", "summary": "自动补款阈值与开关"}]},
                "requirement_traceability": [{"req_id": "REQ-A1", "summary": "自动补款可追踪闭环"}],
            },
        }
        bp_b = {
            "schema_version": "component-blueprint@1",
            "blueprint_id": "FT-R7-B",
            "component_id": "wallet-card",
            "review_summary": {
                "title": "副卡单笔消费锁",
                "summary": "主卡持卡人可即时锁定与解锁副卡消费权限",
                "background": "副卡持有人线下消费后主卡只能次日查看账单",
                "problem": "异常消费发生时主卡无法当场止损",
                "goals": ["主卡一键冻结副卡并即时拦截新增交易"],
                "in_scope": "副卡即时冻结与解冻",
            },
            "design_views": [{
                "view_id": "runtime",
                "nodes": [{"node_id": "lock-node", "acceptance": {"boundaries": ["已入账清算交易不回滚"]}}],
                "runtime_data_flows": [{"flow_id": "flow-lock", "title": "即时锁卡流"}],
            }],
            "contracts": [{"contract_id": "ct-lock", "operation": "freezeSubCard", "operation_outcomes": {"succeeded": "页面立即显示已冻结"}}],
        }
        bp_a_mut = copy.deepcopy(bp_a)
        bp_a_mut["design_views"][0]["runtime_data_flows"][0]["failure_recovery"] = {
            "condition": "连续两次网关超时且渠道对账窗口未关闭",
            "owner": "WalletOps",
            "action": "转人工核销单并锁定自动触发器 15 分钟",
        }

        probe_js = (
            "const [root, reviewUri, driverUri, aJson, bJson, mutJson] = process.argv.slice(1);"
            "const { summarizeAuthoringInputs } = await import(reviewUri);"
            "const { resolveProjectPaths } = await import(driverUri);"
            "const a = summarizeAuthoringInputs(resolveProjectPaths(root, 'FT-R7-A'), { schema: 1, feature: 'FT-R7-A', answers: [] }, JSON.parse(aJson), { status: 'ok', blueprint: JSON.parse(aJson) });"
            "const b = summarizeAuthoringInputs(resolveProjectPaths(root, 'FT-R7-B'), { schema: 1, feature: 'FT-R7-B', answers: [] }, JSON.parse(bJson), { status: 'ok', blueprint: JSON.parse(bJson) });"
            "const am = summarizeAuthoringInputs(resolveProjectPaths(root, 'FT-R7-A'), { schema: 1, feature: 'FT-R7-A', answers: [] }, JSON.parse(mutJson), { status: 'ok', blueprint: JSON.parse(mutJson) });"
            "console.log(JSON.stringify({ a, b, am }));"
        )
        out = json.loads(_run_node(self.root, probe_js, self.root.as_posix(), review_uri, driver_uri,
                                   json.dumps(bp_a, ensure_ascii=False), json.dumps(bp_b, ensure_ascii=False), json.dumps(bp_a_mut, ensure_ascii=False)))
        res_a, res_b, res_am = out["a"], out["b"], out["am"]
        for payload in (res_a, res_b, res_am):
            self.assertNotIn("[object Object]", json.dumps(payload, ensure_ascii=False))
            self.assertNotIn("[object Object]", "\n".join(payload["cardLines"]))

        ch1_a = res_a["chapterGuidance"][0]["ch1_leads"]
        ch1_b = res_b["chapterGuidance"][0]["ch1_leads"]
        self.assertNotEqual(ch1_a, ch1_b)
        self.assertIn("夜间自动扣费频繁失败", "\n".join(ch1_a))
        self.assertIn("单日最多自动补款两次", "\n".join(ch1_a))
        self.assertIn("异常消费发生时主卡无法当场止损", "\n".join(ch1_b))
        self.assertIn("首章旧困境/改动与目标依据起点：" + "；".join(ch1_a), res_a["cardLines"])

        ch7_a = next(ch for ch in res_a["chapterGuidance"] if ch["id"] == "07-exceptions")["leads"]
        ch7_am = next(ch for ch in res_am["chapterGuidance"] if ch["id"] == "07-exceptions")["leads"]
        self.assertNotEqual(ch7_a, ch7_am)
        self.assertIn("转人工核销单并锁定自动触发器", "\n".join(ch7_am))
        self.assertTrue(any("转人工核销单并锁定自动触发器" in ln for ln in res_am["cardLines"]), res_am["cardLines"])

        # CLI parity: real admitted blueprint -> project JSON, project text, and next card consume identical extracted leads & reflect recovery mutation
        fid = "FT-R7-CLI"
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        feat_r7 = self.root / "doc" / "features" / fid
        (feat_r7 / "inbox" / "prd.md").write_text("# 自动补款需求\n\n当余额低于阈值时按约定单次补款。\n", encoding="utf-8")
        (feat_r7 / "inbox" / ".classify.json").write_text(json.dumps({"prd.md": "RR"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, nxt_w, _ = _run_cli(self.root, "next", "--feature", fid)
        ans_r7 = feat_r7 / "AR" / "story-src" / "ans.json"
        ans_r7.write_text(json.dumps({"id": nxt_w["question"], "basis": nxt_w["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_r7))[0])
        c_s3, m_res, raw_s3 = _run_cli(self.root, "status", "--feature", fid)
        self.assertEqual((0, "S3"), (c_s3, m_res.get("stage")), raw_s3)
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
            } for k in ("success", "rejected", "partial_side_effect", "unknown_timeout")],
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

        c_pj, pj_json, raw_pj = _run_cli(self.root, "project", "--feature", fid, json_flag=True)
        self.assertEqual(0, c_pj, raw_pj)
        c_pt, _, raw_pt = _run_cli(self.root, "project", "--feature", fid, json_flag=False)
        self.assertEqual(0, c_pt, raw_pt)
        c_nt, _, raw_nt = _run_cli(self.root, "next", "--feature", fid, json_flag=False)
        self.assertEqual(0, c_nt, raw_nt)
        ai1 = pj_json["authoring_inputs"]
        self.assertTrue(ai1["chapterGuidance"][0]["ch1_leads"], ai1)
        for line in ai1["cardLines"]:
            self.assertNotIn("[object Object]", line)
            self.assertIn(line, raw_pt)
        self.assertIn(ai1["chapterGuidance"][0]["ch1_leads"][0], raw_nt)
        self.assertIn("WalletRecoveryV1", raw_nt)

        # Mutate recovery owner in v2 candidate -> re-admit -> verify downstream Ch7 lead changes identically in JSON + text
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
        self.assertIn("WalletRecoveryV2-Escalated", "\n".join(ch7_2["leads"]))
        self.assertIn("WalletRecoveryV2-Escalated", raw_pt2)
        self.assertIn("WalletRecoveryV2-Escalated", raw_nt2)

    def test_r8_initial_blind_story_review_task_excludes_ch5_figures_and_knowledge_files(self) -> None:
        k_dir = self.root / "doc" / "extensions" / "devops" / "knowledge"
        for sub, fname in (
            ("facts", "wallet-secret-fact.md"),
            ("constraints", "wallet-secret-rule.md"),
            ("patterns", "wallet-secret-pattern.md"),
        ):
            p = k_dir / sub / fname
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"---\nname: {fname}\nkind: {sub}\nform: prose\napplies_when: always\n---\n\n内容。\n", encoding="utf-8")
        (k_dir / "manifest.yaml").write_text(
            "entries:\n"
            "  - {path: facts/wallet-secret-fact.md, enabled: true}\n"
            "  - {path: constraints/wallet-secret-rule.md, enabled: true}\n"
            "  - {path: patterns/wallet-secret-pattern.md, enabled: true}\n",
            encoding="utf-8",
        )

        fid = "FT-R8"
        feat = self.root / "doc" / "features" / fid
        (feat / "AR" / "figures").mkdir(parents=True, exist_ok=True)
        (feat / "AR" / "figures" / "fig-ch5-secret-flow.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60"><rect width="100" height="40"/></svg>',
            encoding="utf-8",
        )
        ch_lines = ["# FT-R8 盲审防泄测试", ""]
        for ch in CONTRACT["chapters"]:
            cid, title = ch["id"], ch["title"]
            ch_lines.append(f"<!-- story-build:chapter {cid} -->")
            ch_lines.append(f"## {title}")
            ch_lines.append("")
            if cid == "01-background":
                ch_lines.append("独一无二首章可见内容：账户冻结后用户无法发起自动续费。")
            elif cid == "05-interfaces-and-contracts" or title in ("业务流程", "功能说明"):
                ch_lines.extend([
                    "<!-- story-figure:fig-ch5-secret-flow:begin -->",
                    "```mermaid",
                    "flowchart TD",
                    "  A[触发] --> B[隐藏后章图]",
                    "```",
                    "<!-- story-figure:fig-ch5-secret-flow:end -->",
                ])
            else:
                ch_lines.append(f"{title}正文动作。")
            ch_lines.append("")
        story_bytes = "\n".join(ch_lines)

        task_mod_uri = (DEV_EXT / "base" / "hooks" / "shared" / "reader-review-task.mjs").resolve().as_uri()
        out = json.loads(_run_node(
            self.root,
            "const [root, modUri, fid, bytes] = process.argv.slice(1);"
            "const { storyReviewTaskV1, figureReviewTaskV1 } = await import(modUri);"
            "const task = storyReviewTaskV1({"
            "  projectRoot: root, feature: fid, featRel: `doc/features/${fid}`,"
            "  textKey: 't'.repeat(64), contentKey: 't'.repeat(64),"
            "  reportRel: `doc/features/${fid}/AR/story-src/reviews/text/t/r1/reply.md`,"
            "  mode: 'initial', storyBytes: bytes, blueprintRev: 1, blueprintSha: 'b'.repeat(64)"
            "});"
            "const figTask = figureReviewTaskV1({"
            "  feature: fid, featRel: `doc/features/${fid}`, figureId: 'fig-ch5-secret-flow',"
            "  textKey: 't'.repeat(64), assetSha256: 'a'.repeat(64), contentKey: 'f'.repeat(64),"
            "  reportRel: `doc/features/${fid}/AR/story-src/reviews/figures/fig-ch5-secret-flow/r1/reply.md`"
            "});"
            "console.log(JSON.stringify({ task, figTask }));",
            self.root.as_posix(), task_mod_uri, fid, story_bytes,
        ))
        task_txt, fig_task_txt = out["task"], out["figTask"]

        for leaked in (
            "fig-ch5-secret-flow",
            "svg=present",
            "svg=absent",
            "facts:wallet-secret-fact.md",
            "constraints:wallet-secret-rule.md",
            "patterns:wallet-secret-pattern.md",
            "wallet-secret-fact.md",
            "wallet-secret-rule.md",
            "wallet-secret-pattern.md",
        ):
            self.assertNotIn(leaked, task_txt)

        for kept in (
            "独一无二首章可见内容",
            "第 2 章（L",
            "第 10 章（L",
            "doc/extensions/devops/knowledge/manifest.yaml",
            "story-figure:<ID>:begin",
            "不得只凭源码断定普通渲染清楚",
            "禁止读完全篇后用第 5–10 章或附录替第 2–4 章补答充当“当章读清”",
        ):
            self.assertIn(kept, task_txt)

        self.assertIn("fig-ch5-secret-flow", fig_task_txt)
        self.assertIn("visual_verification", fig_task_txt)

    def test_r6_canonical_chapter_ids_outcomes_shuffled_invariance_and_guidance_sentences(self) -> None:
        """R6：十章严格按 story-chapters.json 真 ID 迭代（无错位键/下标兜底），Ch1 仅取 success 或分组不混入 unknown_timeout，Ch7 全量保四态，乱序章与乱序分支结果不变。"""
        review_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "review.mjs").resolve().as_uri()
        driver_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "next-driver.mjs").resolve().as_uri()

        ch1_guidance_sentence = "沿同一条主路径找到用户第一次能看到的变化，再找到能确认目标达成的依据。两者不同就写清中间还要等什么。若实际一次完成，写出这一次结果。"
        writing_formula = "从读者要做的动作写起。用图画出交接和回流，条件及精确值进表，并列项用列表，短句交代理由。把每个长段和长单元格拆回相应的动作，保全例外、否定与权限。沿正式图走一遍，若读者会在交叉处跟错人、条件或去向，按同一关系重排为同 ID SVG。"

        def _full_outcomes(op_id: str, auth_ref: str, succ_vis: str, unk_vis: str) -> dict:
            return {
                "operation_id": op_id,
                "authority_ref": auth_ref,
                "source_refs": ["doc/features/FT-MAISON/SR/design.md#4"],
                "outcomes": [
                    {
                        "kind": "unknown_timeout",
                        "applicability": "applies",
                        "visible_result": unk_vis,
                        "allowed_actions": ["用同一幂等键重试", "返回管理页重拉"],
                        "forbidden_actions": ["直接宣告成功", "换新幂等键重发"],
                        "recovery_owner": "车云与车主",
                        "authority_source": auth_ref,
                    },
                    {
                        "kind": "partial_side_effect",
                        "applicability": "applies",
                        "visible_result": f"{op_id}部分生效待补发凭据",
                        "allowed_actions": ["重拉关系状态"],
                        "forbidden_actions": ["忽略待下发状态"],
                        "recovery_owner": "车云协调者",
                        "authority_source": auth_ref,
                    },
                    {
                        "kind": "rejected",
                        "applicability": "applies",
                        "visible_result": f"{op_id}被车云明确拒绝并提示原因",
                        "allowed_actions": ["修正参数重新发起"],
                        "forbidden_actions": ["继续创建本地共享卡片"],
                        "recovery_owner": "车主端",
                        "authority_source": auth_ref,
                    },
                    {
                        "kind": "success",
                        "applicability": "applies",
                        "visible_result": succ_vis,
                        "allowed_actions": ["查看列表"],
                        "forbidden_actions": ["用同一草稿再发一条"],
                        "recovery_owner": "业务页面",
                        "authority_source": auth_ref,
                    },
                ],
            }

        bp_car = {
            "schema_version": "component-blueprint@1",
            "blueprint_id": "FT-CAR-R6",
            "component_id": "wallet-main",
            "review_summary": {
                "title": "数字车钥匙分享",
                "background": "一辆车全家用而实体钥匙不足。",
                "problem": "车主缺少把已有车钥匙临时授予家人的端侧闭环。",
                "goals": [{"goal_id": "G1", "statement": "三月内分享发起率 >= 15%", "success_measures": ["分子=发起至少一次分享用户数"]}],
                "in_scope": ["分享设置页与管理页", "接受页与共享钥匙卡片"],
                "non_goals": ["被分享人再分享给第三人"],
                "positioning": "钱包端分享交互设计",
            },
            "data_domains": [{"data_domain_id": "key-sharing", "label": "车钥匙分享关系", "usage": "关系与草稿", "retention": "草稿最多保留 7 天", "isolation": "按账号隔离"}],
            "relations": [{"relation_id": "rel-share", "from": "WalletMain", "to": "VehicleCloud", "relation_type": "calls", "owner": "WalletMain"}],
            "contracts": [{
                "contract_id": "ct-query-quota",
                "owner": "车云",
                "operation": {"operation_id": "queryQuota", "direction": "request", "source_ref": "se.yaml#/quota"},
                "response_dto": {"fields": [{"field_id": "shareStatus", "type": "enum"}]},
                "errors": [{"code_source": "沿用车云错误码"}],
                "idempotency": {"rule": "读接口天然幂等"},
                "nfr": {"notes": "进入页面各调用一次"},
                "operation_outcomes": [_full_outcomes("queryQuota", "contract:ct-query-quota", "显示最新剩余配额数字", "配额响应超时暂显示待刷新")],
            }],
            "design_views": [
                {
                    "view_id": "scenarios",
                    "nodes": [{"node_id": "sc-share", "label": "车主发起分享", "journey_steps": [{"step": "选对象与有效期"}], "runtime_refs": ["view:runtime/flow:share-write"]}],
                },
                {
                    "view_id": "logical",
                    "purpose": "表达分享关系与草稿边界",
                    "current_state": "无分享能力",
                    "target_state": "支持发起接受与撤销",
                    "nodes": [{"node_id": "owner-key", "label": "车主钥匙", "must": [{"constraint_id": "K-PRIV-01"}], "verification_refs": ["AC-SHARE-1"]}],
                },
                {
                    "view_id": "runtime",
                    "runtime_data_flows": [{
                        "flow_id": "share-write",
                        "title": "分享写链",
                        "source_of_truth": "车云分享关系表",
                        "state_owner": "VehicleCloud",
                        "triggers": [{"event": "点击发出分享"}],
                        "mutations": [
                            {
                                "mutation_id": "mut-create",
                                "operation_outcomes": [_full_outcomes("createKeySharing", "contract:ct-create", "管理页出现该条待接受分享，剩余名额减一", "创建结果未知，暂不显示成功")],
                            },
                            {
                                "mutation_id": "mut-accept",
                                "operation_outcomes": [_full_outcomes("acceptKeySharing", "contract:ct-accept", "共享钥匙进入钱包卡包", "接受结果未知，保持待接受")],
                            },
                        ],
                    }],
                },
                {
                    "view_id": "development",
                    "nodes": [{
                        "node_id": "share-page",
                        "label": "分享设置页",
                        "module": "WalletMain",
                        "acceptance": {
                            "criteria": [{"id": "AC-SHARE-1", "description": "发出成功", "expected_result": "管理页出现待接受条目"}],
                            "boundaries": [{"id": "BD-SHARE-1", "description": "凭据下发失败", "expected_result": "关系保持待接受"}],
                        },
                    }],
                },
                {
                    "view_id": "deployment",
                    "rollout": [{"order": 1, "unit": "WalletMain", "depends_on": [], "note": "先落页面与模拟仓储"}],
                    "coordination": [{"counterpart": "车云", "relation": "关系与配额真源"}],
                    "nodes": [{"node_id": "dep-wallet", "failure_impact": "关闭开关后入口隐藏"}],
                },
            ],
            "app_lens": {"feature_flags": {"summary": "SHARE_ENABLED 默认 false；关闭后已有分享在途不受影响"}},
            "decisions_and_gaps": {
                "decisions": [{
                    "decision_id": "dec-draft-pref",
                    "kind": "rollback_switch",
                    "owner": "WalletMain",
                    "target_ref": "view:development/node:share-page",
                    "rationale": "开关关闭回退时保在途撤销可读",
                    "operation_outcomes": [_full_outcomes("saveShareDraft", "decision:dec-draft-pref", "草稿页下次打开恢复原选字段", "本地写入结果未确认，保留输入表单")],
                }],
                "gaps": [{"gap_id": "gap-gateway", "owner": "车云工程", "unlock_condition": "提供网关域名与错误码表"}],
            },
            "generated_graphs": [{"graph_id": "graph:sequence-create", "path": "doc/features/FT-CAR-R6/blueprint/graphs/seq-create.mmd"}],
            "discovery": {"requirement_traceability": [{"item_id": "req-share", "source_ref": "RR/prd.md", "blueprint_refs": ["view:runtime/flow:share-write"]}]},
        }

        bp_topup_obj = {
            "schema_version": "component-blueprint@1",
            "blueprint_id": "FT-TOPUP-OBJ",
            "component_id": "wallet-main",
            "review_summary": {
                "title": "交通卡自动充值",
                "problem": "钱包端缺少自动充值签约入口",
                "goals": ["签约后云侧按门限扣款"],
                "in_scope": ["签约页与管理页"],
                "non_goals": ["端侧不直接发起自动扣款"],
            },
            "design_views": {
                "scenarios": {"nodes": [{"node_id": "sc-signup", "label": "交通卡签约"}]},
                "runtime": {
                    "runtime_data_flows": [{
                        "flow_id": "flow-signup",
                        "title": "免密签约流",
                        "mutations": [{
                            "mutation_id": "mut-pending",
                            "operation_outcomes": [{
                                "operation_id": "createAutoTopupContract",
                                "authority_ref": "decision:dec-wait",
                                "outcomes": [
                                    {"kind": "unknown_timeout", "applicability": "applies", "visible_result": "显示签约结果待确认", "allowed_actions": ["稍后刷新"], "forbidden_actions": ["宣称已开启"], "recovery_owner": "交通卡云"},
                                    {"kind": "success", "applicability": "not_applicable", "inapplicable_reason": "需等待免密回执再确认"},
                                    {"kind": "rejected", "applicability": "applies", "visible_result": "停留签约页", "allowed_actions": ["重选档位"], "forbidden_actions": ["写入已签约"], "recovery_owner": "端侧"},
                                    {"kind": "partial_side_effect", "applicability": "not_applicable", "inapplicable_reason": "单步建约"},
                                ],
                            }],
                        }],
                    }],
                },
                "deployment": {"rollout": [{"order": 1, "unit": "WalletMain"}], "coordination": [{"counterpart": "交通卡云", "relation": "签约裁决"}]},
            },
            "decisions_and_gaps": {"decisions": [{"decision_id": "dec-wait", "target_ref": "view:runtime/node:n1", "rationale": "未知时不自动重试"}], "gaps": []},
        }

        # Build shuffled outcomes & reversed chapter order copies
        bp_car_shuffled = copy.deepcopy(bp_car)
        bp_car_shuffled["contracts"][0]["operation_outcomes"][0]["outcomes"] = list(reversed(bp_car["contracts"][0]["operation_outcomes"][0]["outcomes"]))
        for m in bp_car_shuffled["design_views"][2]["runtime_data_flows"][0]["mutations"]:
            m["operation_outcomes"][0]["outcomes"] = list(reversed(m["operation_outcomes"][0]["outcomes"]))
        bp_car_shuffled["decisions_and_gaps"]["decisions"][0]["operation_outcomes"][0]["outcomes"] = list(
            reversed(bp_car["decisions_and_gaps"]["decisions"][0]["operation_outcomes"][0]["outcomes"])
        )
        shuffled_chapters = list(reversed(copy.deepcopy(CONTRACT["chapters"])))

        out = json.loads(_run_node(
            self.root,
            "const [root, revUri, drvUri, carJ, carShufJ, topupJ, shufChJ] = process.argv.slice(1);"
            "const { summarizeAuthoringInputs } = await import(revUri);"
            "const { resolveProjectPaths } = await import(drvUri);"
            "const st = { schema: 1, feature: 'FT-CAR-R6', answers: [] };"
            "const a = summarizeAuthoringInputs(resolveProjectPaths(root, 'FT-CAR-R6'), st, JSON.parse(carJ), { status: 'ok', blueprint: JSON.parse(carJ) });"
            "const aShuf = summarizeAuthoringInputs(resolveProjectPaths(root, 'FT-CAR-R6'), st, JSON.parse(carShufJ), { status: 'ok', blueprint: JSON.parse(carShufJ) }, { contractChapters: JSON.parse(shufChJ) });"
            "const b = summarizeAuthoringInputs(resolveProjectPaths(root, 'FT-TOPUP-OBJ'), { schema: 1, feature: 'FT-TOPUP-OBJ', answers: [] }, JSON.parse(topupJ), { status: 'ok', blueprint: JSON.parse(topupJ) });"
            "console.log(JSON.stringify({ a, aShuf, b }));",
            self.root.as_posix(), review_uri, driver_uri,
            json.dumps(bp_car, ensure_ascii=False), json.dumps(bp_car_shuffled, ensure_ascii=False),
            json.dumps(bp_topup_obj, ensure_ascii=False), json.dumps(shuffled_chapters, ensure_ascii=False),
        ))
        res_a, res_shuf, res_b = out["a"], out["aShuf"], out["b"]

        expected_ids = [c["id"] for c in CONTRACT["chapters"]]
        self.assertEqual(expected_ids, [c["id"] for c in res_a["chapterGuidance"]])
        self.assertNotIn("02-users-and-scope", json.dumps(res_a, ensure_ascii=False))
        self.assertNotIn("[object Object]", json.dumps(res_a, ensure_ascii=False) + json.dumps(res_b, ensure_ascii=False))

        # Both guidance sentences in BOTH JSON and cardLines
        self.assertEqual(ch1_guidance_sentence, res_a["author_guidance"]["ch1_first_feedback"])
        self.assertEqual(writing_formula, res_a["author_guidance"]["authoring_formula"])
        ch1_a = next(c for c in res_a["chapterGuidance"] if c["id"] == "01-background")
        self.assertEqual(ch1_guidance_sentence, ch1_a["guidance"])
        cards_joined = "\n".join(res_a["cardLines"])
        self.assertIn(ch1_guidance_sentence, cards_joined)
        self.assertIn(writing_formula, cards_joined)

        # Ch1 earliest visible feedback uses success ONLY and NEVER unknown_timeout
        ch1_text = "\n".join(ch1_a["leads"])
        self.assertIn("管理页出现该条待接受分享，剩余名额减一", ch1_text)
        self.assertNotIn("unknown_timeout", ch1_text)
        self.assertNotIn("创建结果未知", ch1_text)
        self.assertNotIn("配额响应超时", ch1_text)
        self.assertIn("BD-SHARE-1", ch1_text)

        # Ch1 on auto-topup (object design_views, no applicable success) provides grouped locators without unknown_timeout leak
        ch1_b = next(c for c in res_b["chapterGuidance"] if c["id"] == "01-background")
        ch1_b_text = "\n".join(ch1_b["leads"])
        self.assertIn("view:scenarios/node:sc-signup", ch1_b_text)
        self.assertIn("view:runtime/flow:flow-signup", ch1_b_text)
        self.assertNotIn("unknown_timeout", ch1_b_text)
        self.assertNotIn("显示签约结果待确认", ch1_b_text)

        # Ch7 preserves ALL 4 outcomes verbatim across ALL 4 canonical-mount operations without truncating to 3 or sorting unknown first
        ch7_a = next(c for c in res_a["chapterGuidance"] if c["id"] == "07-exceptions")
        ch7_joined = "\n".join(ch7_a["leads"])
        for needle in (
            "queryQuota", "createKeySharing", "acceptKeySharing", "saveShareDraft",
            "success(applies)", "rejected(applies)", "partial_side_effect(applies)", "unknown_timeout(applies)",
            "管理页出现该条待接受分享", "创建结果未知，暂不显示成功", "saveShareDraft部分生效待补发凭据",
        ):
            self.assertIn(needle, ch7_joined)
        # Canonical order: success before unknown_timeout within the operation group
        first_op_line = next(ln for ln in ch7_a["leads"] if "createKeySharing" in ln)
        self.assertLess(first_op_line.index("success("), first_op_line.index("unknown_timeout("))

        # Check domain-appropriate chapter leads (no legacy shifted leads)
        by_id_a = {c["id"]: c for c in res_a["chapterGuidance"]}
        self.assertIn("key-sharing", "\n".join(by_id_a["02-terms"]["leads"]))
        self.assertIn("gap-gateway", "\n".join(by_id_a["03-scope"]["leads"]))
        self.assertIn("被分享人再分享给第三人", "\n".join(by_id_a["03-scope"]["leads"]))
        self.assertIn("车云分享关系表", "\n".join(by_id_a["04-solution"]["leads"]))
        self.assertIn("graph:sequence-create", "\n".join(by_id_a["05-flow"]["leads"]))
        self.assertIn("SHARE_ENABLED", "\n".join(by_id_a["06-features"]["leads"]))
        self.assertIn("AC-SHARE-1", "\n".join(by_id_a["08-acceptance"]["leads"]))
        self.assertIn("WalletMain", "\n".join(by_id_a["09-rollout"]["leads"]))
        self.assertIn("附录区定位", "\n".join(by_id_a["10-appendix"]["leads"]))

        # Invariance under shuffled story-chapters.json order AND shuffled outcome array order
        by_id_shuf = {c["id"]: c for c in res_shuf["chapterGuidance"]}
        self.assertEqual([c["id"] for c in shuffled_chapters], [c["id"] for c in res_shuf["chapterGuidance"]])
        for cid in expected_ids:
            self.assertEqual(by_id_a[cid]["leads"], by_id_shuf[cid]["leads"], f"chapter {cid} changed under shuffle")
            self.assertEqual(by_id_a[cid].get("ch1_leads"), by_id_shuf[cid].get("ch1_leads"))
            self.assertEqual(by_id_a[cid].get("guidance"), by_id_shuf[cid].get("guidance"))
        self.assertEqual(sorted(res_a["cardLines"]), sorted(res_shuf["cardLines"]))

    def test_r7_four_row_review_lifecycle_withdrawn_and_blocking_details(self) -> None:
        """R7 / S03 §3 四行表：首答不计终稿、对象改后普通 prepare 拒覆写并指核调用、--target story --new 显式撤回保留旧文件与历史 fail、withdrawn invocation 跨轮禁重用、checkStoryReview 过滤 withdrawn 并报准确缺失与挂起轮次。"""
        import design_fixture  # noqa: PLC0415

        fid = "FT-R7-STATE"
        feat = self.root / "doc" / "features" / fid
        (feat / "inbox").mkdir(parents=True, exist_ok=True)
        (feat / "inbox" / "prd.md").write_text("# 限额提示需求\n\n支持单笔超限提示与恢复。\n", encoding="utf-8")
        (feat / "inbox" / ".classify.json").write_text(json.dumps({"prd.md": "RR"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", fid)[0])
        _, q, _ = _run_cli(self.root, "next", "--feature", fid)
        ans = feat / "AR" / "story-src" / "ans.json"
        ans.write_text(json.dumps({"id": q["question"], "basis": q["basis"], "choice": "confirm_scope", "reply": "确认"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))[0])
        bp_file = design_fixture.install_blueprint(self.root, fid, ACCESS, consume=True, projection=True)
        bp_obj = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        c_bp, prep_bp, raw_bp = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(bp_file), "--provider", "off-s3")
        self.assertEqual(0, c_bp, raw_bp)
        bp_rep = self.root / prep_bp["reply"]
        bp_rep.parent.mkdir(parents=True, exist_ok=True)
        bp_rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in bp_obj["review_summary"]["questioning"]["items"]]}, ensure_ascii=False, default=str), encoding="utf-8")
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", prep_bp["task"],
            "--completion", json.dumps({"invocation": "inv-r7-s3", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": bp_rep.name, "sha256": hashlib.sha256(bp_rep.read_bytes()).hexdigest(), "blocker_count": 0}),
            "--provider", "off-s3",
        )[0])
        self.assertEqual(0, _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", prep_bp["candidate"])[0])
        self.assertEqual(0, _run_cli(self.root, "project", "--feature", fid)[0])

        story_file = feat / "AR" / "story.md"
        story_txt = story_file.read_text(encoding="utf-8")
        idx = story_txt.index("<!-- story-build:chapter 10-appendix -->")
        mat_doc = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        mat_rows = [
            f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 已采用 |"
            for it in mat_doc["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
        ]
        head_part = re.sub(r"<!--\s*待写[^>]*-->", "已填正式业务动作与边界说明。", story_txt[:idx]).replace("{{待写}}", "已补充正文动作")
        tail_part = (re.sub(r"<!--\s*待写[^>]*-->\s*", "", story_txt[idx:])
                     .replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n沿用已有接口。\n")
                     .replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用已有字段。\n")
                     .replace("### 10.2 规约\n", "### 10.2 规约\n\n已核无额外规约。\n")
                     .replace("### 10.3 埋点\n", "### 10.3 埋点\n\n无新增埋点。\n")
                     .replace("### 10.4 材料清单", "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows])))
        story_file.write_text(head_part + tail_part, encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "project", "--feature", fid)[0])

        # Prepare round 1
        c_p1, p1, raw_p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--target", "story", "--reader", "task")
        self.assertEqual((0, False), (c_p1, p1.get("reused")), raw_p1)
        r1_task_abs = self.root / p1["task"]
        r1_rep_abs = self.root / p1["report"]
        r1_task_bytes = r1_task_abs.read_bytes()

        # Row 2: partial Ch1 first-answer without conclusion is NOT receivable; same-target prepare reuses without overwriting
        r1_rep_abs.parent.mkdir(parents=True, exist_ok=True)
        first_answer = f"content_key: {p1['contentKey']}\n\n## 第一章首答\n\n只看首章看到超限提示，但还不知道恢复入口。\n"
        r1_rep_abs.write_text(first_answer, encoding="utf-8")
        c_re1, re1, raw_re1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--target", "story", "--reader", "task")
        self.assertEqual((0, True, False, "first_answer_only"), (c_re1, re1.get("reused"), re1.get("report_receivable"), re1.get("report_status")), raw_re1)
        self.assertEqual(r1_task_bytes, r1_task_abs.read_bytes())
        self.assertEqual(first_answer, r1_rep_abs.read_text(encoding="utf-8"))

        # Row 4 guard: cannot fall back to --reader unavailable while a pending story_review exists
        c_unav, unav_res, raw_unav = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--target", "story", "--reader", "unavailable", "--reason", "try fallback")
        self.assertEqual((0, "blocked", "rereview_pending"), (c_unav, unav_res.get("status"), unav_res.get("result")), raw_unav)

        # Row 2: target changed while r1 is pending -> plain prepare REFUSES silent overwrite and gives pending task + verification instructions
        story_file.write_text(story_file.read_text(encoding="utf-8").replace("已填正式业务动作与边界说明。", "已填正式业务动作与超限恢复说明。"), encoding="utf-8")
        c_chk_blk, chk_blk, _ = _run_cli(self.root, "review", "--check", "--feature", fid)
        self.assertEqual((0, False), (c_chk_blk, chk_blk.get("deliverable")), chk_blk)
        self.assertIsNone(chk_blk.get("pending_story_review"))
        self.assertEqual(p1["task"], chk_blk.get("stale_pending_story_review", {}).get("task"))
        self.assertTrue(chk_blk.get("missing_artifacts"), chk_blk)

        c_plain_chg, plain_chg, raw_plain_chg = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--target", "story", "--reader", "task")
        self.assertEqual(1, c_plain_chg, raw_plain_chg)
        self.assertIn(p1["task"], raw_plain_chg)
        self.assertIn("--new", raw_plain_chg)
        self.assertEqual(first_answer, r1_rep_abs.read_text(encoding="utf-8"))

        # Row 3: explicit --target story --new --task ... --completion ... --reason ... withdraws r1, preserves r1 files & withdrawn provenance, opens r2
        c_p2, p2, raw_p2 = _run_cli(
            self.root, "review", "--feature", fid, "--target", "story", "--prepare", "--new",
            "--task", p1["task"],
            "--completion", json.dumps({"invocation": "inv-wd-r1", "state": "cancelled"}),
            "--reason", "reader stopped after ch1 first-answer and story updated",
        )
        self.assertEqual((0, False), (c_p2, p2.get("reused")), raw_p2)
        self.assertEqual(first_answer, r1_rep_abs.read_text(encoding="utf-8"))

        # Reused withdrawn invocation rejected in BOTH receive and subsequent --new withdrawal
        r2_rep_abs = self.root / p2["report"]
        r2_rep_abs.parent.mkdir(parents=True, exist_ok=True)
        r2_fail_body = f"content_key: {p2['contentKey']}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答与问题\n\n首章缺少恢复依据。\n"
        r2_rep_abs.write_text(r2_fail_body, encoding="utf-8")
        c_replay_rx, _, raw_replay_rx = _run_cli(
            self.root, "review", "--feature", fid, "--target", "story", "--receive",
            "--task", p2["task"],
            "--completion", json.dumps({"invocation": "inv-wd-r1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": r2_rep_abs.name, "sha256": hashlib.sha256(r2_rep_abs.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "reader-2",
        )
        self.assertEqual(1, c_replay_rx, raw_replay_rx)

        # Row 1: substantive fail report on disk blocks --new replacement until received
        c_row1_blk, _, raw_row1_blk = _run_cli(
            self.root, "review", "--feature", fid, "--target", "story", "--prepare", "--new",
            "--task", p2["task"],
            "--completion", json.dumps({"invocation": "inv-wd-r2-illegal", "state": "cancelled"}),
            "--reason", "try skip fail report",
        )
        self.assertEqual(1, c_row1_blk, raw_row1_blk)
        self.assertIn("已存在", raw_row1_blk)

        # Receive r2 fail cleanly -> verify fail verdict & checkStoryReview details
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--target", "story", "--receive",
            "--task", p2["task"],
            "--completion", json.dumps({"invocation": "inv-r2-fail", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": r2_rep_abs.name, "sha256": hashlib.sha256(r2_rep_abs.read_bytes()).hexdigest(), "blocker_count": 1}),
            "--executor", "reader-2",
        )[0])

        # Edit story & prepare r3 -> verify prior r2 fail verdict is preserved (NOT overwritten with superseded=true) and previous_report == p2["report"]
        story_file.write_text(story_file.read_text(encoding="utf-8").replace("已填正式业务动作与超限恢复说明。", "首章直写超限后本地拦截并回查状态。"), encoding="utf-8")
        c_p3, p3, raw_p3 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--target", "story", "--reader", "task")
        self.assertEqual((0, False, p2["report"]), (c_p3, p3.get("reused"), p3.get("previous_report")), raw_p3)
        st_doc = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        r1_state = next(r for r in st_doc["reviews"] if r.get("task") == p1["task"])
        r2_state = next(r for r in st_doc["reviews"] if r.get("task") == p2["task"])
        self.assertEqual("withdrawn", r1_state.get("disposition"))
        self.assertEqual("fail", r2_state.get("received", {}).get("conclusion"))
        self.assertFalse(bool(r2_state.get("superseded")), "adding r3 must NOT wipe prior fail verdict via blind superseded=true")


if __name__ == "__main__":
    unittest.main()
