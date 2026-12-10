# -*- coding: utf-8 -*-
"""S03 回归：直接十章 AR/story.md（无映射卡）、story-cli project/check/view、docx-svg --check-svg、M10/P10 护栏与 SVG 零写盘不可变性。"""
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
CONTRACT = json.loads((DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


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
        """docx-svg.py --check-svg --json 核实嵌套 .css/.svg 依赖、缺失文件退出 2 与报错口径。"""
        with tempfile.TemporaryDirectory() as td:
            ar = Path(td) / "AR"
            figs = ar / "figures"
            (figs / "styles").mkdir(parents=True)
            (figs / "fonts").mkdir(parents=True)
            (figs / "icon.png").write_bytes(PNG_1X1)
            (figs / "fonts" / "ui.woff2").write_bytes(b"WOFF2")
            (figs / "styles" / "theme.css").write_text("@font-face { src: url('../fonts/ui.woff2'); }\n", encoding="utf-8")
            (figs / "sub.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><image href="icon.png"/></svg>', encoding="utf-8")
            good = figs / "fig-ok.svg"
            good.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
                '<style>@import "styles/theme.css";</style>'
                '<image href="sub.svg"/></svg>',
                encoding="utf-8",
            )
            r_ok = subprocess.run([sys.executable, str(DOCX_SVG), "--check-svg", str(good), "--id", "fig-ok", "--json"], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(0, r_ok.returncode, r_ok.stdout + r_ok.stderr)
            d_ok = json.loads(r_ok.stdout)
            self.assertTrue(d_ok["ok"])
            self.assertEqual([], d_ok["problems"])
            self.assertEqual(sorted(["figures/styles/theme.css", "figures/fonts/ui.woff2", "figures/sub.svg", "figures/icon.png"]), sorted(d_ok["deps"]))

            # Missing file exits 2
            r_miss = subprocess.run([sys.executable, str(DOCX_SVG), "--check-svg", str(figs / "missing.svg"), "--id", "missing", "--json"], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(2, r_miss.returncode)

    def test_direct_10_chapter_project_check_and_svg_view_parity(self) -> None:
        """无映射卡直出十章 AR/story.md：project、check --draft / check（M10/P10）、view 切换与 Mermaid-only SHA 不变性。"""
        import design_fixture  # noqa: PLC0415
        fid = "LOCAL-LIMIT-01"
        feat = self.root / "doc" / "features" / fid
        inbox = feat / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "prd.md").write_text("# 日限额设置\n\n单日超出消费上限时拒绝支付并提示原因，用户可修改限额或稍后查询。\n", encoding="utf-8")
        (inbox / "shot.png").write_bytes(PNG_1X1)
        (inbox / ".classify.json").write_text(json.dumps({"prd.md": "RR", "shot.png": "UX"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", fid)[0])
        c_imp, r_imp, raw_imp = _run_cli(self.root, "import", "--feature", fid)
        self.assertEqual(0, c_imp, f"{r_imp}\n{raw_imp}")
        _, nxt, _ = _run_cli(self.root, "next", "--feature", fid)
        ans = feat / "AR" / "story-src" / "ans.json"
        ans.write_text(json.dumps({"id": nxt["question"], "basis": nxt["basis"], "choice": "confirm_scope", "reply": "确认"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans))[0])

        # Write valid blueprint + story_details, then admit via real `story-cli review --prepare/--receive/--admit`
        design_fixture.install_blueprint(self.root, fid, ACCESS, judgements=[], exact=False, consume=True, projection=False)
        bp_file = feat / "blueprint" / "component-blueprint.yaml"
        bp = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp["story_details"] = [{"id": "cfg-1", "kind": "configuration", "title": "日限额开关", "body": "使用配置键 `wallet.limit.dailyEnabled`。", "evidence_refs": ["view:logical/node:wallet-balance"]}]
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
        # Ensure clean schema:1 environment (no story-template.md, no story-flow.json)
        (feat / "AR" / "story-src" / "story-flow.json").unlink(missing_ok=True)
        self.assertFalse((feat / "AR" / "story-src" / "story-template.md").exists())

        # S4 next card points straight to AR/story.md & story-cli project (zero story-template.md)
        c_s4, r_s4, _ = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual(0, c_s4)
        self.assertEqual("S4", r_s4["stage"])
        self.assertNotIn("story-template.md", r_s4["card"])
        self.assertIn("project", r_s4["card"])

        # story-cli project creates 10-chapter AR/story.md + projects cfg-1 into appendix
        c_pr, r_pr, _ = _run_cli(self.root, "project", "--feature", fid)
        self.assertEqual((0, True), (c_pr, r_pr.get("created")), r_pr)
        story_file = feat / "AR" / "story.md"
        story_txt = story_file.read_text(encoding="utf-8")
        self.assertIn("wallet.limit.dailyEnabled", story_txt)
        self.assertEqual(10, len([l for l in story_txt.splitlines() if l.startswith("## ")]))

        # Empty 10-chapter scaffold: next stays on S4 -> check with enriched author card (no story-template.md)
        c_empty_nxt, r_empty_nxt, _ = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "check"), (c_empty_nxt, r_empty_nxt["stage"], r_empty_nxt["next"]), r_empty_nxt)
        self.assertIn("AR/story.md", r_empty_nxt["card"])
        self.assertIn("story-write.md", r_empty_nxt["card"])
        self.assertIn("materials.json", r_empty_nxt["card"])
        self.assertNotIn("story-template.md", r_empty_nxt["card"])

        # check --draft passes on fresh scaffold with pending marks; stray story-template.md is ignored
        stray_tpl = feat / "AR" / "story-src" / "story-template.md"
        stray_tpl.write_text("# legacy template ignored\n", encoding="utf-8")
        c_cd, r_cd, _ = _run_cli(self.root, "check", "--draft", "--feature", fid)
        self.assertEqual((0, True), (c_cd, r_cd.get("ok")), r_cd)
        stray_tpl.unlink()

        # Author all 10 chapters cleanly with 1 mermaid + 1 registered image
        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        shot_rel = next(a["path"] for it in mat["items"] for a in it.get("assets", []))
        rr_item = next(it for it in mat["items"] if it["class"] == "RR")
        rr_orig = rr_item["source"]["path"]
        rr_read = rr_item["reading"]["path"]
        mmd = "```mermaid\nflowchart TD\n  A[发起消费] --> B{未超限}\n  B -->|是| C[扣款成功]\n  B -->|否| D[提示超限]\n```"
        body_map = {
            "背景": "单日消费限额保护账户安全。",
            "术语": "单日限额指自然日累计支付上限，就近一句话说明即可。",
            "范围": "本需求覆盖单日限额校验与超限提示，不涉及年度限额。",
            "业务方案": "### 方案规则\n\n采用前置校验拦截超限请求，保障资金安全。",
            "业务流程": f"### 消费与限额流转\n\n消费请求先核限额再扣款，去向如下：\n\n{mmd}\n\n结果未知时按原单号查询终态，不重发支付。\n\n![消费限额页](../{shot_rel})",
            "功能说明": "### 限额校验\n\n超出日限额时拒绝支付并展示具体差额。",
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
            f"| [需求原稿](<../{rr_read}>) | [原件](<../{rr_orig}>) | 采用日限额校验规则 |",
        ])
        app_tail = app_tail.replace("### 10.4 材料清单", mat_table)
        story_file.write_text(f"{head_title}\n\n" + "\n".join(sections_txt) + "\n" + app_tail, encoding="utf-8")

        # Sync project (.mmd generation + numbering) & pass check -> next points to review --prepare
        c_p2, r_p2, _ = _run_cli(self.root, "project", "--feature", fid)
        self.assertEqual((0, 1), (c_p2, r_p2.get("figures")), r_p2)
        c_chk, r_chk, _ = _run_cli(self.root, "check", "--feature", fid)
        self.assertEqual((0, True), (c_chk, r_chk.get("ok")), r_chk)
        c_rev_nxt, r_rev_nxt, _ = _run_cli(self.root, "next", "--feature", fid)
        self.assertEqual((0, "S4", "review --prepare"), (c_rev_nxt, r_rev_nxt["stage"], r_rev_nxt["next"]), r_rev_nxt)

        # Negative M10 & P10 checks on written story
        cur_ok = story_file.read_text(encoding="utf-8")
        story_file.write_text(cur_ok.replace("超出日限额时拒绝支付并展示具体差额。", "调用 `checkDailyLimitFoo()` 处理。"), encoding="utf-8")
        c_m10, r_m10, _ = _run_cli(self.root, "check", "--feature", fid)
        self.assertEqual(1, c_m10)
        self.assertTrue(any("工程标识" in p for p in r_m10.get("problems", [])), r_m10)

        story_file.write_text(cur_ok + f"\n\n<!-- dup -->\n", encoding="utf-8")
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


if __name__ == "__main__":
    unittest.main()
