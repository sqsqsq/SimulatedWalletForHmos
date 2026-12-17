# -*- coding: utf-8 -*-
"""S04 独立审查收件、单图增强复核、正式登记、三方归档/恢复与交付终点全链回归。"""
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

import design_fixture  # noqa: E402
import end_target  # noqa: E402
from ext_workspace import DEV_EXT, link_framework  # noqa: E402

CLI = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
FIXTURE_ADAPTERS = REPO_ROOT / "test" / "fixtures" / "demo-extension" / "adapters"
CONTRACT = json.loads((DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _export_b01r2(name: str, payload: object) -> None:
    out = os.environ.get("STORY_B01R2_EVIDENCE_DIR")
    if not out:
        return
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    text = payload if isinstance(payload, str) else (json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    (out_dir / name).write_text(text, encoding="utf-8")


def _run_cli(root: Path, *args: str, env: dict[str, str] | None = None) -> tuple[int, dict, str]:
    cmd = ["node", str(CLI), *args, "--project-root", str(root), "--json"]
    p = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, env=env)
    raw = (p.stdout or "") + (p.stderr or "")
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
    try:
        return p.returncode, json.loads(lines[-1] if lines else p.stdout), raw
    except json.JSONDecodeError:
        return p.returncode, {}, raw


class S04ReviewAndPublishTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("需要 node")
        self._tmp = tempfile.TemporaryDirectory(prefix="s04-test-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        self.system_dir = Path(self._tmp.name) / "system"
        self.root.mkdir(parents=True)
        self.system_dir.mkdir(parents=True)
        (self.root / "framework.config.json").write_text(json.dumps({
            "schema_version": "2.0", "project_name": "WalletDemo",
            "project_profile": {"name": "hmos-app"},
            "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
        }, indent=2) + "\n", encoding="utf-8")
        link_framework(self.root)
        (self.root / "doc" / "extensions" / "manifest.yaml").parent.mkdir(parents=True, exist_ok=True)
        (self.root / "doc" / "extensions" / "manifest.yaml").write_text(
            'schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n', encoding="utf-8"
        )
        devops_dir = self.root / "doc" / "extensions" / "devops"
        shutil.copytree(DEV_EXT / "base", devops_dir / "base", dirs_exist_ok=True)
        shutil.copytree(FIXTURE_ADAPTERS, devops_dir / "adapters", dirs_exist_ok=True)
        shutil.copy2(DEV_EXT / "manifest.yaml", devops_dir / "manifest.yaml")
        k_dir = devops_dir / "knowledge"
        (k_dir / "facts").mkdir(parents=True, exist_ok=True)
        (k_dir / "facts" / "wallet-facts.md").write_text(
            "---\nname: wallet-facts\nkind: facts\nform: facets\napplies_when: 单日消费限额与 WalletMain 规则\n---\n\n# WalletMain\n\n## 1. 基础职责\n\nWalletMain 模块负责余额展示与限额校验。\n",
            encoding="utf-8",
        )
        (k_dir / "manifest.yaml").write_text(
            "entries:\n  - {path: facts/wallet-facts.md, enabled: true}\n",
            encoding="utf-8",
        )
        self.env = {**os.environ, "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system_dir)}

    def _adapter(self, *args: str) -> tuple[int, dict, str]:
        script = self.root / "doc" / "extensions" / "devops" / "adapters" / "scripts" / "story.js"
        p = subprocess.run(
            ["node", str(script), *args, "--project-root", str(self.root)],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=self.env,
        )
        raw = (p.stdout or "") + (p.stderr or "")
        lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
        try:
            return p.returncode, json.loads(lines[-1] if lines else p.stdout), raw
        except json.JSONDecodeError:
            return p.returncode, {}, raw

    def _seed_system_ticket(self, fid: str, body: str, *, design_ref_required: bool = False, absent_body: bool = False) -> Path:
        sr_id, rr_id = f"SR-{fid}", f"RR-{fid}"
        for tid, ttype, title, fname, tbody in (
            (rr_id, "RR", "产品需求", "prd.md", "# 产品需求\n\n单日消费超限时拦截并清晰提示原因。\n"),
            (sr_id, "SR", "系统设计", "design.md", "# 系统设计\n\n采用前置限额核验与异常查询。\n"),
        ):
            td = self.system_dir / tid
            td.mkdir(parents=True, exist_ok=True)
            (td / "detail.json").write_text(json.dumps({"reqNo": tid, "type": ttype, "title": title}, ensure_ascii=False), encoding="utf-8")
            (td / fname).write_text(tbody, encoding="utf-8")
        t = self.system_dir / fid
        (t / "attachments").mkdir(parents=True, exist_ok=True)
        (t / "detail.json").write_text(json.dumps({
            "reqNo": fid, "type": "AR", "parentNo": sr_id, "rrNo": rr_id,
            "title": "单日消费限额", "design_reference_required": design_ref_required,
        }, ensure_ascii=False), encoding="utf-8")
        if not absent_body:
            (t / "design.md").write_bytes(body.encode("utf-8"))
        return t

    def _prepare_authored_story(self, fid: str, *, system: bool = True, remote_body: str | None = "# 远端旧版方案\n\n旧版消费规则。\n",
                                absent_remote: bool = False, with_figure_diagram: bool = True) -> Path:
        feat = self.root / "doc" / "features" / fid
        c0, _, r0 = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual(0, c0, r0)
        if system:
            self._seed_system_ticket(fid, remote_body or "", absent_body=absent_remote)
            c_f, f_out, f_raw = self._adapter("fetch", fid, "tok-s04", "--out", str(feat / "inbox" / "fetch-init"))
            self.assertEqual((0, True), (c_f, f_out.get("success")), f_raw)
        else:
            inbox = feat / "inbox"
            inbox.mkdir(parents=True, exist_ok=True)
            (inbox / "prd.md").write_text("# 产品需求\n\n单日消费超限时拦截并清晰提示原因。\n", encoding="utf-8")
            (inbox / ".classify.json").write_text(json.dumps({"prd.md": "RR"}), encoding="utf-8")
        (feat / "inbox" / "shot.png").write_bytes(PNG_1X1)
        cls_file = feat / "inbox" / ".classify.json"
        cur_cls = json.loads(cls_file.read_text(encoding="utf-8")) if cls_file.is_file() else {}
        cur_cls["shot.png"] = "UX"
        cls_file.write_text(json.dumps(cur_cls, ensure_ascii=False), encoding="utf-8")

        c_imp, r_imp, raw_imp = _run_cli(self.root, "import", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_imp, r_imp.get("ok")), raw_imp)
        design_fixture.write_gaps(feat / "AR" / "story-src")
        _, q1, _ = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        ans = feat / "AR" / "story-src" / "ans-s2.json"
        ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认材料"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans), env=self.env)[0])

        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        rr_item = next(it for it in mat["items"] if it["class"] == "RR")
        rr_orig, rr_read = rr_item["source"]["path"], rr_item["reading"]["path"]
        shot_rel = next(a["path"] for it in mat["items"] for a in it.get("assets", []))
        if system:
            sc_file = feat / "scope.json"
            sc_file.write_text(json.dumps([{
                "item_id": "req-limit", "kind": "requirement", "source": rr_read,
                "authority": {"owner": "产品负责人", "formality": "formal_requirement"},
            }], ensure_ascii=False), encoding="utf-8")
            c_sc, r_sc, raw_sc = _run_cli(self.root, "import", "--feature", fid, "--scope", str(sc_file), "--component", "WalletMain", env=self.env)
            self.assertEqual((0, True), (c_sc, r_sc.get("ok")), raw_sc)

        # S3 蓝图经真实 review --prepare/--receive/--admit 准入
        design_fixture.install_blueprint(self.root, fid, ACCESS, judgements=[], exact=False, consume=True, projection=False)
        bp_file = feat / "blueprint" / "component-blueprint.yaml"
        bp = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(self.root, ACCESS)
        cand = feat / "blueprint" / "cand-s04.yaml"
        cand.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_bp, prep_bp, raw_bp = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand), "--provider", "offline-s04-bp-reviewer", env=self.env)
        self.assertEqual(0, c_bp, raw_bp)
        bp_rep = self.root / prep_bp["reply"]
        bp_rep.parent.mkdir(parents=True, exist_ok=True)
        bp_rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in bp["review_summary"]["questioning"]["items"]]}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        bp_sha = _sha256_bytes(bp_rep.read_bytes())
        c_br, _, raw_br = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", prep_bp["task"],
            "--completion", json.dumps({"invocation": f"inv-bp-{fid}", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": bp_sha, "blocker_count": 0}),
            "--provider", "offline-s04-bp-reviewer", env=self.env,
        )
        self.assertEqual(0, c_br, raw_br)
        c_ba, _, raw_ba = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", prep_bp["candidate"], env=self.env)
        self.assertEqual(0, c_ba, raw_ba)
        self.assertFalse((feat / "AR" / "story-src" / "story-flow.json").exists())

        # S4 生成 10 章骨架并写全正文
        c_pr, r_pr, raw_pr = _run_cli(self.root, "project", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_pr, r_pr.get("created")), raw_pr)
        story_file = feat / "AR" / "story.md"
        story_txt = story_file.read_text(encoding="utf-8")
        mmd = "```mermaid\nflowchart TD\n  A[提交消费] --> B{未超限}\n  B -->|是| C[扣款成功]\n  B -->|否| D[提示超限]\n```\n\n" if with_figure_diagram else ""
        body_map = {
            "背景": "单日消费限额保护账户安全，超限即拒绝。",
            "术语": "单日限额指自然日累计支付上限，就近一句话说明即可。",
            "范围": "本需求覆盖单日限额校验与超限提示，不涉及年度限额。",
            "业务方案": "### 方案规则\n\n采用前置校验拦截超限请求，保障资金安全。",
            "业务流程": f"### 消费与限额流转\n\n消费请求先核限额再扣款：\n\n{mmd}结果未知时按原单号查询终态，不重发支付。\n\n![消费限额页](../{shot_rel})",
            "功能说明": "### 限额校验\n\n超出日限额时拒绝支付并展示具体差额。",
            "异常与恢复": "查询无回应时保留原请求号等待查询确认，禁止重发扣款。",
            "验收": "### 验收条目\n\n| 编号 | 场景与前置 | 触发动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-1 | 设置日限额 100 元 | 提交 120 元消费 | 页面提示超出日限额且账户余额未扣减 | 提示超出日限额且未扣款 | 消费结果页与余额 | 钱包客户端与服务端 |",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 限额功能说明 | 评审人 | 核对业务行为与验收 |",
        }
        app_start = story_txt.index("<!-- story-build:chapter 10-appendix -->")
        chunks = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{body_map[ch['title']]}\n"
                  for ch in CONTRACT["chapters"] if ch["id"] != "10-appendix"]
        app_tail = story_txt[app_start:]
        app_tail = app_tail.replace("<!-- 待写：附录 -->\n\n", "")
        app_tail = app_tail.replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用既有消费鉴权接口。\n")
        app_tail = app_tail.replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用账户日限额本地字段。\n")
        app_tail = app_tail.replace("### 10.2 规约\n", "### 10.2 规约\n\n无新增激活规约义务。\n")
        app_tail = app_tail.replace("### 10.3 埋点\n", "### 10.3 埋点\n\n不涉及新增埋点事件。\n")
        mat_rows = [
            f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 采用日限额校验规则 |"
            for it in mat["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
        ]
        app_tail = app_tail.replace("### 10.4 材料清单", "\n".join([
            "### 10.4 材料清单", "",
            "| 材料 | 来源 | 贡献 |", "|---|---|---|",
            *mat_rows,
        ]))
        story_file.write_text(f"# {fid} 单日消费限额\n\n" + "\n".join(chunks) + "\n" + app_tail, encoding="utf-8")
        c_p2, _, raw_p2 = _run_cli(self.root, "project", "--feature", fid, env=self.env)
        self.assertEqual(0, c_p2, raw_p2)
        c_chk, r_chk, raw_chk = _run_cli(self.root, "check", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_chk, r_chk.get("ok")), raw_chk)
        return feat

    def _receive_story_review(self, fid: str, prep: dict, *, invocation: str, extra_body: str = "") -> tuple[int, dict, str]:
        rep = self.root / prep["report"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        body = (
            f"content_key: {prep['contentKey']}\n"
            "conclusion: pass\n"
            "enhance_figures: none\n\n"
            "## 第一章首答\n\n首章说明了单日消费限额保护账户安全与超限拦截口径。\n\n"
            f"## 审查发现\n\n{extra_body or '- 逻辑与边界完整。'}\n"
        )
        rep.write_text(body, encoding="utf-8")
        sha = _sha256_bytes(rep.read_bytes())
        return _run_cli(
            self.root, "review", "--feature", fid, "--receive",
            "--task", prep["task"],
            "--completion", json.dumps({"invocation": invocation, "state": "completed"}),
            "--receipt", json.dumps({
                "status": "ok",
                "report_path": Path(prep["report"]).name,
                "sha256": sha,
                "blocker_count": 0,
                "notes": "padded-" + ("x" * 240),
            }),
            "--executor", "offline-s04-story-reader", env=self.env,
        )

    def test_s04_system_publish_conflict_partial_retry_restore_and_end_targets(self) -> None:
        """系统单全链：E!=B 冲突决策 -> 首次归档写正文留备份 -> 需求方加设设计参考附件后局部续传 -> 半途失败后同一回执重试只补缺项 -> 远端改后恢复冲突确认 -> 恢复清 published 与终态核验；另核无原稿拒恢复、preflight 后外部竞争停写保护与授权覆盖。"""
        fid = "AR90402"
        remote_v0 = "# 需求系统原有方案\n\n初始人工草稿。\n"
        feat = self._prepare_authored_story(fid, system=True, remote_body=remote_v0, with_figure_diagram=True)

        # 完成 S4 审查与正式登记
        _, sp, _ = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(0, self._receive_story_review(fid, sp, invocation="inv-sys-rev")[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])

        # S04: 登记后不弹出 delivery-target 菜单，直接经 S6 分流；--delivery 已退场被拒，第一次显式 publish --archive 前远端原件未改且无归档动作
        self.assertEqual(1, _run_cli(self.root, "next", "--delivery", "submit", "--feature", fid, env=self.env)[0])
        c_dlv_nxt, dlv_nxt, raw_dlv_nxt = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        c_dlv_st, dlv_st, raw_dlv_st = _run_cli(self.root, "status", "--feature", fid, env=self.env)
        self.assertEqual((0, "S6", True), (c_dlv_nxt, dlv_nxt.get("stage"), dlv_nxt.get("work_remaining")), raw_dlv_nxt)
        self.assertEqual((0, "S6", "action", True), (c_dlv_st, dlv_st.get("stage"), dlv_st.get("outcome"), dlv_st.get("work_remaining")), raw_dlv_st)
        self.assertNotEqual("delivery-target", dlv_nxt.get("question"))
        self.assertIn("/story init 发起本单开发。", dlv_nxt.get("card", ""))
        self.assertIsNone(dlv_nxt.get("publish_state"), raw_dlv_nxt)
        self.assertIsNone(dlv_st.get("publish_state"), raw_dlv_st)
        self.assertFalse(str(dlv_nxt.get("next", "")).startswith("publish --archive"), raw_dlv_nxt)
        self.assertEqual(remote_v0, (self.system_dir / fid / "design.md").read_text(encoding="utf-8"), "未显式归档前远端原件不得被改写")
        self.assertFalse((feat / "AR" / "story-src" / "publish.json").exists(), "未显式归档前不应生成 publish.json")
        self.assertFalse((feat / ".backups" / "cloud").exists(), "未显式归档前不应生成云端备份")
        self.assertIsNone(json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8")).get("pending_question"))

        # 1. 远端已有 remote_v0（E != B 且 E != L）-> publish --archive --prepare 触发 archive-overwrite 待答问题
        c_conf, conf, raw_conf = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid, env=self.env)
        conf_p = conf.get("publish", {})
        self.assertEqual((1, True, False), (c_conf, conf_p.get("conflict"), conf_p.get("publishable")), raw_conf)
        c_na, na, raw_na = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S5", "wait", "human_question", "archive-overwrite"), (c_na, na.get("stage"), na.get("outcome"), na.get("kind"), na.get("question")), raw_na)
        self.assertIs(True, na.get("work_remaining"), raw_na)
        na_card = na["card"]
        for tok in ("AR-design.md", "overwrite", "abort", "publish --archive"):
            self.assertIn(tok, na_card)
        self.assertNotIn("submit / design_handoff", na_card)
        ans_arc = feat / "AR" / "story-src" / "ans-arc.json"
        ans_arc.write_text(json.dumps({"id": "archive-overwrite", "basis": conf_p["basis"], "choice": "overwrite", "reply": "已核对远端草稿，确认覆盖。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_arc), env=self.env)[0])

        c_prep1, prep1_wrap, raw_prep1 = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid, env=self.env)
        prep1 = prep1_wrap.get("publish", {})
        self.assertEqual((0, True, ["AR-design.md"]), (c_prep1, prep1.get("publishable"), prep1.get("selected")), raw_prep1)
        c_fin1, fin1_wrap, raw_fin1 = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid, env=self.env)
        fin1 = fin1_wrap.get("finalized", {})
        self.assertEqual((0, "submitted"), (c_fin1, fin1.get("publish_state", {}).get("status")), raw_fin1)
        self.assertEqual((0, "submitted"), (_run_cli(self.root, "status", "--feature", fid, env=self.env)[0], _run_cli(self.root, "status", "--feature", fid, env=self.env)[1].get("publish_state", {}).get("status")))
        self.assertEqual((True, []), end_target.story_delivery(self.root, "doc/features", fid, "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"))
        self.assertEqual([], end_target.story_submitted(self.root, "doc/features", fid, self.system_dir))

        backup_rel = fin1["items"]["AR-design.md"]["before"]["path"]
        self.assertEqual(remote_v0, (feat / backup_rel).read_text(encoding="utf-8"))

        # 2. 系统新增 design_reference_required -> fetch 后 submitted 检出缺件 -> 再归档只补写设计参考附件并模拟半途失败续传
        det = self.system_dir / fid / "detail.json"
        det.write_text(json.dumps({**json.loads(det.read_text(encoding="utf-8")), "design_reference_required": True}), encoding="utf-8")
        self.assertEqual(0, self._adapter("fetch", fid, "tok-s04", "--out", str(feat / "inbox" / "fetch-req-ref"))[0])
        sub_missing = end_target.story_submitted(self.root, "doc/features", fid, self.system_dir)
        self.assertTrue(any("设计参考" in m or "design-review" in m for m in sub_missing), sub_missing)

        c_prep2, prep2_wrap, raw_prep2 = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid, env=self.env)
        prep2 = prep2_wrap.get("publish", {})
        self.assertEqual((0, True, ["AR-design.md", "design-review.md"]), (c_prep2, prep2.get("publishable"), prep2.get("selected")), raw_prep2)
        pub_path = feat / "AR" / "story-src" / "publish.json"
        # 真实制造半途失败：将系统 attachments 目录替换为同名普通文件，令 AR-design.md 读回落账、design-review.md 真实失败
        att_dir = self.system_dir / fid / "attachments"
        shutil.rmtree(att_dir)
        att_dir.write_bytes(b"block-attachments-write")
        c_part_fail, part_wrap, raw_part = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid, env=self.env)
        self.assertEqual(1, c_part_fail, raw_part)
        self.assertFalse(part_wrap.get("finalized", {}).get("ok"), raw_part)
        self.assertEqual(["AR-design.md"], list(part_wrap.get("finalized", {}).get("verified_items", {})))
        self.assertEqual(["design-review.md"], part_wrap.get("finalized", {}).get("missing_items"), raw_part)
        pub_mid = json.loads(pub_path.read_text(encoding="utf-8"))
        self.assertIsNotNone(pub_mid["archive"]["items"]["AR-design.md"].get("readback"))
        self.assertTrue(pub_mid["archive"]["items"]["design-review.md"].get("error"))
        # 已写项留存：半途失败不改远端已提交正文，本次归档也没有宣告完成
        self.assertEqual((feat / "AR" / "story.md").read_bytes(), (self.system_dir / fid / "design.md").read_bytes())
        self.assertIsNone(pub_mid["archive"].get("completed_at"))
        att_dir.unlink()
        att_dir.mkdir(parents=True, exist_ok=True)

        # 同一回执重试只补缺项：续接同一次归档，已写正文只核读回、不重写、不换新备份
        cloud_dir = feat / ".backups" / "cloud"
        cloud_before = sorted(p.name for p in cloud_dir.iterdir())
        c_res, res_wrap, raw_res = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid, env=self.env)
        res_out = res_wrap.get("publish", {})
        self.assertEqual((0, True, pub_mid["archive"]["id"]), (c_res, res_out.get("resumed"), res_out.get("archive_id")), raw_res)
        plan = json.loads(pub_path.read_text(encoding="utf-8"))["archive"]["items"]
        self.assertEqual(("verify_readback", "write"), (plan["AR-design.md"]["mode"], plan["design-review.md"]["mode"]), plan)
        c_fin2, fin2_wrap, raw_fin2 = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_fin2, fin2_wrap.get("ok")), raw_fin2)
        done = json.loads(pub_path.read_text(encoding="utf-8"))["archive"]["items"]
        self.assertNotIn("written_at", done["AR-design.md"], "已写正文被重写")
        self.assertNotIn("before", done["AR-design.md"], "已写正文被换了新备份")
        self.assertTrue(done["design-review.md"].get("written_at"), "缺项没有补写")
        self.assertEqual(cloud_before, sorted(p.name for p in cloud_dir.iterdir()), "重试换了新备份")
        self.assertEqual([], end_target.story_submitted(self.root, "doc/features", fid, self.system_dir))

        # 3. 远端被人改写 -> restore --prepare 冲突拦停 -> decide 确认覆盖 -> restore 完成并撤销 .backups/published
        remote_edited = "# 评审人线上改过的正文\n\n他人补充。\n"
        (self.system_dir / fid / "design.md").write_bytes(remote_edited.encode("utf-8"))
        self.assertEqual(0, self._adapter("fetch", fid, "tok-s04", "--out", str(feat / "inbox" / "fetch-edited"))[0])

        c_rc, rc_wrap, raw_rc = _run_cli(self.root, "publish", "--restore", "--prepare", "--feature", fid, env=self.env)
        rc_out = rc_wrap.get("prepare", {})
        self.assertEqual((1, True, False), (c_rc, rc_out.get("conflict"), rc_out.get("restorable")), raw_rc)
        # S06 Rev18 R9: --reply bypass MUST be rejected on publish --archive and publish --restore!
        c_rep_rej, _, raw_rep_rej = _run_cli(
            self.root, "publish", "--archive", "--prepare", "--feature", fid,
            "--reply", json.dumps({"basis": rc_out["basis"], "choice": "overwrite", "reply": "绕过"}),
            env=self.env,
        )
        self.assertEqual(1, c_rep_rej, f"publish --archive 不得再接受 --reply 旁路：{raw_rep_rej}")
        self.assertIn("decide", raw_rep_rej)
        c_rst_rep_rej, _, raw_rst_rep_rej = _run_cli(
            self.root, "publish", "--restore", "--prepare", "--feature", fid,
            "--reply", json.dumps({"basis": rc_out["basis"], "choice": "overwrite", "reply": "绕过"}),
            env=self.env,
        )
        self.assertEqual(1, c_rst_rep_rej, f"publish --restore 不得再接受 --reply 旁路：{raw_rst_rep_rej}")
        self.assertIn("decide", raw_rst_rep_rej)

        c_nr, nr, raw_nr = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S5", "wait", "human_question", "restore-overwrite"), (c_nr, nr.get("stage"), nr.get("outcome"), nr.get("kind"), nr.get("question")), raw_nr)
        nr_card = nr["card"]
        src_arch_id = rc_out.get("question", {}).get("source_archive_id")
        self.assertTrue(src_arch_id, rc_out)
        for tok in ("AR-design.md", "overwrite", "abort", f"publish --restore --archive-id {src_arch_id}"):
            self.assertIn(tok, nr_card)
        self.assertNotIn("submit / pause / implement", nr_card)
        ans_rst = feat / "AR" / "story-src" / "ans-rst.json"
        ans_rst.write_text(json.dumps({"id": "restore-overwrite", "basis": rc_out["basis"], "choice": "overwrite", "reply": "确认用覆盖前原备份还原。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_rst), env=self.env)[0])

        c_rp, rp_wrap, raw_rp = _run_cli(self.root, "publish", "--restore", "--prepare", "--feature", fid, env=self.env)
        rp_out = rp_wrap.get("prepare", {})
        self.assertEqual((0, True), (c_rp, rp_out.get("restorable")), raw_rp)
        c_rf, rf_wrap, raw_rf = _run_cli(self.root, "publish", "--restore", "--token", "tok-s04", "--feature", fid, env=self.env)
        st_after_rst = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertNotIn("publish_state", st_after_rst, "state.json 不再落盘 publish_state 投影")
        c_st_rst, st_cli_rst, raw_st_rst = _run_cli(self.root, "status", "--feature", fid, env=self.env)
        self.assertEqual(
            (0, "restored", True, 0, "restored"),
            (
                c_rf,
                rf_wrap.get("finalized", {}).get("publish_state", {}).get("status"),
                rf_wrap.get("finalized", {}).get("ok"),
                c_st_rst,
                st_cli_rst.get("publish_state", {}).get("status"),
            ),
            raw_rf + "\n" + raw_st_rst,
        )
        self.assertEqual(remote_v0.encode("utf-8"), (self.system_dir / fid / "design.md").read_bytes())
        self.assertFalse((feat / ".backups" / "published" / "story.md").exists())
        self.assertFalse((feat / ".backups" / "published" / "design-review.md").exists())
        self.assertNotEqual([], end_target.story_submitted(self.root, "doc/features", fid, self.system_dir))

        # S06 §12.3: 首次恢复后 .backups/published/story.md 已撤销，但归档与恢复时序完整——再 fetch 与第二次恢复准备都不误报缺失副本
        self.assertEqual(0, self._adapter("fetch", fid, "tok-s04", "--out", str(feat / "inbox" / "fetch-after-rst1"))[0])
        fetched_after_rst1 = json.loads((feat / "AR" / "story-src" / "fetched.json").read_text(encoding="utf-8"))
        self.assertNotIn("delivery_return", fetched_after_rst1)
        c_rp2, rp2_wrap, raw_rp2 = _run_cli(self.root, "publish", "--restore", "--prepare", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_rp2, rp2_wrap.get("prepare", {}).get("restorable")), raw_rp2)
        c_rf2, rf2_wrap, raw_rf2 = _run_cli(self.root, "publish", "--restore", "--token", "tok-s04", "--feature", fid, env=self.env)
        self.assertEqual((0, True, "restored"), (c_rf2, rf2_wrap.get("ok"), rf2_wrap.get("finalized", {}).get("publish_state", {}).get("status")), raw_rf2)

        # S06 §10.2: 恢复后远端等于本端最新已核读回（E == B，无外部冲突），直接进入归档准备；
        # 模拟 PUT 已落远端但读回前断线 -> 续传只做零 PUT verify_readback 且保留原 written_at 与 before 备份
        c_pa_ok, pa_ok_wrap, raw_pa_ok = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid, env=self.env)
        self.assertEqual((0, True, "write"), (c_pa_ok, pa_ok_wrap.get("publish", {}).get("publishable"), pa_ok_wrap.get("publish", {}).get("items", {}).get("AR-design.md", {}).get("mode")), raw_pa_ok)
        # 模拟 PUT 已写入远端并记录 written_at + before，但在读回前断线（无 readback、无 completed_at）
        story_reg_bytes = (feat / "AR" / "story.md").read_bytes()
        (self.system_dir / fid / "design.md").write_bytes(story_reg_bytes)
        pub_disc = json.loads(pub_path.read_text(encoding="utf-8"))
        orig_written_at = "2026-12-16T01:02:03.000Z"
        pub_disc["archive"]["items"]["AR-design.md"]["written_at"] = orig_written_at
        pub_disc["archive"]["items"]["AR-design.md"]["before"] = {"path": backup_rel, "sha256": fin1["items"]["AR-design.md"]["before"]["sha256"]}
        pub_path.write_text(json.dumps(pub_disc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.assertEqual(0, self._adapter("fetch", fid, "tok-s04", "--out", str(feat / "inbox" / "fetch-disc"))[0])
        c_res_disc, res_disc_wrap, raw_res_disc = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_res_disc, res_disc_wrap.get("publish", {}).get("resumed")), raw_res_disc)
        pub_disc_plan = json.loads(pub_path.read_text(encoding="utf-8"))["archive"]["items"]["AR-design.md"]
        self.assertEqual(("verify_readback", orig_written_at, backup_rel),
                         (pub_disc_plan.get("mode"), pub_disc_plan.get("written_at"), pub_disc_plan.get("before", {}).get("path")),
                         pub_disc_plan)
        mtime_before = (self.system_dir / fid / "design.md").stat().st_mtime_ns
        c_fin_disc, fin_disc_wrap, raw_fin_disc = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_fin_disc, fin_disc_wrap.get("ok")), raw_fin_disc)
        self.assertEqual(mtime_before, (self.system_dir / fid / "design.md").stat().st_mtime_ns, "断线续传 verify_readback 不得重发 PUT")
        pub_disc_done = json.loads(pub_path.read_text(encoding="utf-8"))["archive"]["items"]["AR-design.md"]
        self.assertEqual((orig_written_at, backup_rel), (pub_disc_done.get("written_at"), pub_disc_done.get("before", {}).get("path")), pub_disc_done)

        # 4. 归档前远端原为 absent 时，无原备份可供恢复（拒绝制造空备份）；登记后不自动归档，仅用户主动调用 publish --archive 执行远端归档
        fid_abs = "AR90403"
        feat_abs = self._prepare_authored_story(fid_abs, system=True, remote_body=None, absent_remote=True, with_figure_diagram=True)
        _, sp_a, _ = _run_cli(self.root, "review", "--feature", fid_abs, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(0, self._receive_story_review(fid_abs, sp_a, invocation="inv-abs-rev")[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid_abs, env=self.env)[0])
        c_nd, nd_out, raw_nd = _run_cli(self.root, "next", "--feature", fid_abs, env=self.env)
        self.assertEqual((0, "S6"), (c_nd, nd_out.get("stage")), raw_nd)
        self.assertEqual(1, _run_cli(self.root, "next", "--delivery", "submit", "--feature", fid_abs, env=self.env)[0])
        self.assertIsNone(nd_out.get("publish_state"), raw_nd)
        self.assertFalse(str(nd_out.get("next", "")).startswith("publish --archive"), raw_nd)
        self.assertFalse((self.system_dir / fid_abs / "design.md").exists(), "未显式归档前 absent 远端不得写入")
        self.assertFalse((feat_abs / "AR" / "story-src" / "publish.json").exists())
        c_a2, _, raw_a2 = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid_abs, env=self.env)
        self.assertEqual(0, c_a2, raw_a2)
        c_no_bk, _, raw_no_bk = _run_cli(self.root, "publish", "--restore", "--prepare", "--feature", fid_abs, env=self.env)
        self.assertEqual(1, c_no_bk)
        self.assertIn("无备份", raw_no_bk)

        # 5. preflight 之后远端被人改写：归档停写保护，一件都不写，保留本地正文与他人改动；
        #    重新取材后按当次摘要确认覆盖才续上，他人那一版先留备份
        pub_abs_path = feat_abs / "AR" / "story-src" / "publish.json"
        cloud_abs = feat_abs / ".backups" / "cloud"
        self.assertEqual(0, self._adapter("fetch", fid_abs, "tok-s04", "--out", str(feat_abs / "inbox" / "fetch-preflight"))[0])
        c_pre_c, pre_c_wrap, raw_pre_c = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_abs, env=self.env)
        pre_c = pre_c_wrap.get("publish", {})
        self.assertEqual((0, True, ["AR-design.md"]), (c_pre_c, pre_c.get("publishable"), pre_c.get("selected")), raw_pre_c)
        pub_pre = json.loads(pub_abs_path.read_text(encoding="utf-8"))
        self.assertEqual("verify_readback", pub_pre["archive"]["items"]["AR-design.md"]["mode"], pub_pre)
        cloud_abs_before = sorted(p.name for p in cloud_abs.iterdir()) if cloud_abs.is_dir() else []
        other_body = "# 归档准备之后他人改过的正文\n\n他人补充。\n"
        (self.system_dir / fid_abs / "design.md").write_bytes(other_body.encode("utf-8"))
        local_abs = (feat_abs / "AR" / "story.md").read_bytes()
        c_stop, stop_wrap, raw_stop = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid_abs, env=self.env)
        self.assertEqual(1, c_stop, raw_stop)
        self.assertIn("停写保护", json.dumps(stop_wrap.get("archive"), ensure_ascii=False), raw_stop)
        self.assertEqual(other_body.encode("utf-8"), (self.system_dir / fid_abs / "design.md").read_bytes(), "他人改动被覆盖")
        self.assertEqual(local_abs, (feat_abs / "AR" / "story.md").read_bytes(), "本地正文被改")
        pub_stop = json.loads(pub_abs_path.read_text(encoding="utf-8"))
        self.assertEqual(pub_pre["archive"]["id"], pub_stop["archive"]["id"])
        self.assertIsNone(pub_stop["archive"].get("completed_at"))
        for key in ("written_at", "readback", "before"):
            self.assertNotIn(key, pub_stop["archive"]["items"]["AR-design.md"], f"停写后仍写了 {key}")
        self.assertEqual(cloud_abs_before, sorted(p.name for p in cloud_abs.iterdir()) if cloud_abs.is_dir() else [], "停写却写了备份")
        self.assertNotEqual([], end_target.story_submitted(self.root, "doc/features", fid_abs, self.system_dir))

        self.assertEqual(0, self._adapter("fetch", fid_abs, "tok-s04", "--out", str(feat_abs / "inbox" / "fetch-after-stop"))[0])
        c_cf, cf_wrap, raw_cf = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_abs, env=self.env)
        self.assertEqual((1, True), (c_cf, cf_wrap.get("publish", {}).get("conflict")), raw_cf)
        c_nq, nq, raw_nq = _run_cli(self.root, "next", "--feature", fid_abs, env=self.env)
        self.assertEqual((0, "S5", "wait", "archive-overwrite"), (c_nq, nq.get("stage"), nq.get("outcome"), nq.get("question")), raw_nq)
        ans_cf = feat_abs / "AR" / "story-src" / "ans-cf.json"
        ans_cf.write_text(json.dumps({"id": "archive-overwrite", "basis": cf_wrap["publish"]["basis"], "choice": "overwrite", "reply": "已核对他人改动，确认覆盖。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid_abs, "--input", str(ans_cf), env=self.env)[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_abs, env=self.env)[0])
        c_ok_abs, ok_abs, raw_ok_abs = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid_abs, env=self.env)
        self.assertEqual((0, True), (c_ok_abs, ok_abs.get("ok")), raw_ok_abs)
        new_backups = sorted(p.name for p in cloud_abs.iterdir()) if cloud_abs.is_dir() else []
        self.assertEqual(len(cloud_abs_before) + 1, len(new_backups), "覆盖他人改动前没有留备份")
        self.assertEqual(other_body.encode("utf-8"), (cloud_abs / (set(new_backups) - set(cloud_abs_before)).pop()).read_bytes())
        self.assertEqual([], end_target.story_submitted(self.root, "doc/features", fid_abs, self.system_dir))

        # 6. R4 续传远端覆盖冲突 + 二件归档后仅正文改配再准备仍可经 publish-history 恢复
        fid_res = "AR90404"
        v0_res = "# 远端原版 R4\n\n原始正文。\n"
        feat_res = self._prepare_authored_story(fid_res, system=True, remote_body=v0_res, with_figure_diagram=True)
        det_res = self.system_dir / fid_res / "detail.json"
        det_res.write_text(json.dumps({**json.loads(det_res.read_text(encoding="utf-8")), "design_reference_required": True}), encoding="utf-8")
        self.assertEqual(0, self._adapter("fetch", fid_res, "tok-s04", "--out", str(feat_res / "inbox" / "fetch-r4-a"))[0])
        _, sp_r4, _ = _run_cli(self.root, "review", "--feature", fid_res, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(0, self._receive_story_review(fid_res, sp_r4, invocation="inv-r4-rev")[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid_res, env=self.env)[0])
        _, q_c0, _ = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_res, env=self.env)
        a_c0 = feat_res / "AR" / "story-src" / "ans-c0.json"
        a_c0.write_text(json.dumps({"id": "archive-overwrite", "basis": q_c0["publish"]["basis"], "choice": "overwrite", "reply": "确认首次覆盖。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid_res, "--input", str(a_c0), env=self.env)[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_res, env=self.env)[0])
        att_res = self.system_dir / fid_res / "attachments"
        shutil.rmtree(att_res)
        att_res.write_bytes(b"block-r4")
        self.assertEqual(1, _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid_res, env=self.env)[0])
        first_arch_id = json.loads((feat_res / "AR" / "story-src" / "publish.json").read_text(encoding="utf-8"))["archive"]["id"]
        # 半途期间远端 design.md 被他人改写 -> fetch 后归档必须报 archive-overwrite 冲突；
        # 确认后因已写件需重新 PUT，必须先归档前次记录再发新 ID（不继承旧 before，备份本次外改稿），且旧 ID 仍可经 publish-history 恢复
        mid_other = "# 半途他人修改\n"
        (self.system_dir / fid_res / "design.md").write_bytes(mid_other.encode("utf-8"))
        self.assertEqual(0, self._adapter("fetch", fid_res, "tok-s04", "--out", str(feat_res / "inbox" / "fetch-r4-mid"))[0])
        c_rcf, rcf, _ = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_res, env=self.env)
        self.assertEqual((1, True), (c_rcf, rcf.get("publish", {}).get("conflict")), rcf)
        a_c1 = feat_res / "AR" / "story-src" / "ans-c1.json"
        a_c1.write_text(json.dumps({"id": "archive-overwrite", "basis": rcf["publish"]["basis"], "choice": "overwrite", "reply": "确认续传覆盖半途远端修改。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid_res, "--input", str(a_c1), env=self.env)[0])
        att_res.unlink()
        att_res.mkdir(parents=True, exist_ok=True)
        c_res2, res2, _ = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_res, env=self.env)
        second_arch_id = res2.get("publish", {}).get("archive_id")
        self.assertEqual((0, False), (c_res2, res2.get("publish", {}).get("resumed")), res2)
        self.assertNotEqual(first_arch_id, second_arch_id, res2)
        self.assertEqual(0, _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid_res, env=self.env)[0])
        second_before = json.loads((feat_res / "AR" / "story-src" / "publish.json").read_text(encoding="utf-8"))["archive"]["items"]["AR-design.md"]["before"]
        self.assertEqual(mid_other.encode("utf-8"), (feat_res / second_before["path"]).read_bytes(), "新归档必须备份本轮外改稿而非继承首次 before")

        # 去掉 design_reference_required 后仅正文 --archive --prepare：
        # 默认 restore 指向最近一次实际覆盖（second_arch_id -> mid_other），指定 --archive-id first_arch_id 仍可经 publish-history 恢复最初 v0_res
        det_res.write_text(json.dumps({**json.loads(det_res.read_text(encoding="utf-8")), "design_reference_required": False}), encoding="utf-8")
        self.assertEqual(0, self._adapter("fetch", fid_res, "tok-s04", "--out", str(feat_res / "inbox" / "fetch-r4-b"))[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_res, env=self.env)[0])
        c_rdef, rdef, raw_rdef = _run_cli(self.root, "publish", "--restore", "--prepare", "--feature", fid_res, env=self.env)
        self.assertEqual((0, True, second_arch_id), (c_rdef, rdef.get("prepare", {}).get("restorable"), rdef.get("prepare", {}).get("source_archive_id")), raw_rdef)
        c_rhist, rhist, raw_rhist = _run_cli(self.root, "publish", "--restore", "--prepare", "--archive-id", first_arch_id, "--feature", fid_res, env=self.env)
        self.assertEqual((0, True, first_arch_id), (c_rhist, rhist.get("prepare", {}).get("restorable"), rhist.get("prepare", {}).get("source_archive_id")), raw_rhist)
        self.assertEqual(0, _run_cli(self.root, "publish", "--restore", "--archive-id", first_arch_id, "--token", "tok-s04", "--feature", fid_res, env=self.env)[0])
        self.assertEqual(v0_res.encode("utf-8"), (self.system_dir / fid_res / "design.md").read_bytes())

        # 7. S06 Rev18 R9 对照：
        # (a) 已确认 written_at 的件在半途时远端 E 退回到原 before -> 确认覆盖后仍必须换新 archive ID 并归档旧记录，旧 ID 仍可恢复；
        # (b) 登记原件在盘上缺失时 derivePublishState 不得报 submitted（单次资格计算一致给出 missing_items 与 matches_current_registration=False）；
        # (c) finalizeRestore 必须核对 observed_remote_sha256 与 backup.path
        fid_r9 = "AR90409"
        v0_r9 = "# 远端原版 R9\n\n初始远端内容。\n"
        feat_r9 = self._prepare_authored_story(fid_r9, system=True, remote_body=v0_r9, with_figure_diagram=True)
        det_r9 = self.system_dir / fid_r9 / "detail.json"
        det_r9.write_text(json.dumps({**json.loads(det_r9.read_text(encoding="utf-8")), "design_reference_required": True}), encoding="utf-8")
        self.assertEqual(0, self._adapter("fetch", fid_r9, "tok-s04", "--out", str(feat_r9 / "inbox" / "fetch-r9-0"))[0])
        _, sp_r9, _ = _run_cli(self.root, "review", "--feature", fid_r9, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(0, self._receive_story_review(fid_r9, sp_r9, invocation="inv-r9-rev")[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid_r9, env=self.env)[0])
        _, q_r9_0, _ = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_r9, env=self.env)
        a_r9_0 = feat_r9 / "AR" / "story-src" / "ans-r9-0.json"
        a_r9_0.write_text(json.dumps({"id": "archive-overwrite", "basis": q_r9_0["publish"]["basis"], "choice": "overwrite", "reply": "确认首写"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid_r9, "--input", str(a_r9_0), env=self.env)[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_r9, env=self.env)[0])
        # 阻断附件让正文 PUT 成功（记 written_at + before）后半途失败
        att_r9 = self.system_dir / fid_r9 / "attachments"
        shutil.rmtree(att_r9)
        att_r9.write_bytes(b"block-r9")
        self.assertEqual(1, _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid_r9, env=self.env)[0])
        pub_r9_path = feat_r9 / "AR" / "story-src" / "publish.json"
        pub_r9_1 = json.loads(pub_r9_path.read_text(encoding="utf-8"))
        id_r9_1 = pub_r9_1["archive"]["id"]
        # 删掉 readback 模拟 PUT 已确认但读回断联，且远端被外部退回原 v0_r9（E == before）
        pub_r9_1["archive"]["items"]["AR-design.md"].pop("readback", None)
        pub_r9_path.write_text(json.dumps(pub_r9_1, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.system_dir / fid_r9 / "design.md").write_bytes(v0_r9.encode("utf-8"))
        att_r9.unlink()
        att_r9.mkdir(parents=True, exist_ok=True)
        self.assertEqual(0, self._adapter("fetch", fid_r9, "tok-s04", "--out", str(feat_r9 / "inbox" / "fetch-r9-back"))[0])
        c_r9_cf, r9_cf, raw_r9_cf = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_r9, env=self.env)
        self.assertEqual((1, True), (c_r9_cf, r9_cf.get("publish", {}).get("conflict")), raw_r9_cf)
        a_r9_1 = feat_r9 / "AR" / "story-src" / "ans-r9-1.json"
        a_r9_1.write_text(json.dumps({"id": "archive-overwrite", "basis": r9_cf["publish"]["basis"], "choice": "overwrite", "reply": "确认重发"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid_r9, "--input", str(a_r9_1), env=self.env)[0])
        c_r9_p2, r9_p2, raw_r9_p2 = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_r9, env=self.env)
        self.assertEqual((0, False), (c_r9_p2, r9_p2.get("publish", {}).get("resumed")), f"E 退回 before 且旧件有 written_at 时必须换新 ID：{raw_r9_p2}")
        self.assertNotEqual(id_r9_1, r9_p2.get("publish", {}).get("archive_id"), raw_r9_p2)
        self.assertTrue(list((feat_r9 / "AR" / "story-src" / "publish-history").glob("*.json")), "换新 ID 前必须把旧记录归档到 publish-history")
        # 旧 ID 仍可经 publish-history 定位恢复前像，且完成新 ID 归档后验证缺失登记原件不再报 submitted
        self.assertEqual(0, _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid_r9, env=self.env)[0])
        _, st_r9_ok, raw_r9_ok = _run_cli(self.root, "status", "--feature", fid_r9, env=self.env)
        self.assertEqual("submitted", (st_r9_ok.get("publish_state") or {}).get("status"), raw_r9_ok)
        reg_story_orig = self.root / json.loads((feat_r9 / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))["story"]["baseline"]["path"] / "story.md"
        reg_story_saved = reg_story_orig.read_bytes()
        try:
            reg_story_orig.unlink()
            _, st_r9_miss, raw_r9_miss = _run_cli(self.root, "status", "--feature", fid_r9, env=self.env)
            ps_miss = st_r9_miss.get("publish_state") or {}
            self.assertNotEqual("submitted", ps_miss.get("status"), f"登记原件缺失不得仍报 submitted：{raw_r9_miss}")
            self.assertIn("AR-design.md", ps_miss.get("missing_items") or [], ps_miss)
            self.assertFalse((ps_miss.get("per_item", {}).get("AR-design.md") or {}).get("matches_current_registration"), ps_miss)
        finally:
            reg_story_orig.write_bytes(reg_story_saved)

        # (c) finalizeRestore 核验 observed_remote_sha256：准备后 publish.json 中 observed_remote_sha256 被改则拒签
        self.assertEqual(0, self._adapter("fetch", fid_r9, "tok-s04", "--out", str(feat_r9 / "inbox" / "fetch-r9-rst"))[0])
        c_rst_p, rst_p, raw_rst_p = _run_cli(self.root, "publish", "--restore", "--prepare", "--archive-id", id_r9_1, "--feature", fid_r9, env=self.env)
        self.assertEqual((0, True), (c_rst_p, rst_p.get("prepare", {}).get("restorable")), raw_rst_p)
        pub_mod = (self.root / "doc/extensions/devops/base/skills/story/scripts/core/publish.mjs").resolve().as_uri()
        p_obs_chk = subprocess.run(
            ["node", "--input-type=module", "-e",
             f"const m = await import({json.dumps(pub_mod)});"
             "const [root, feat, prepJson] = process.argv.slice(1);"
             "const prep = JSON.parse(prepJson);"
             "prep.observed_remote_sha256 = '0'.repeat(64);"
             "try { m.finalizeRestore(root, feat, { prepared: prep }); process.exit(2); }"
             "catch (e) { process.stdout.write(e.message); }",
             str(self.root), fid_r9, json.dumps(rst_p["prepare"], ensure_ascii=False)],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(0, p_obs_chk.returncode, p_obs_chk.stdout + p_obs_chk.stderr)
        self.assertIn("observed_remote_sha256", p_obs_chk.stdout)

        # (d) G2：同一秒对不同 source_archive_id 的两次恢复保持各自独立（不按同秒合并），publish-history 单支不互夹，且附件真实状态独立保留
        id_r9_2 = r9_p2["publish"]["archive_id"]
        same_sec_env = {**self.env, "USAGE_NOW_ISO": "2026-12-17T08:00:00Z"}
        self.assertEqual(0, _run_cli(self.root, "publish", "--restore", "--archive-id", id_r9_1, "--token", "tok-s04", "--feature", fid_r9, env=same_sec_env)[0])
        self.assertEqual(0, self._adapter("fetch", fid_r9, "tok-s04", "--out", str(feat_r9 / "inbox" / "fetch-r9-after-rst1"))[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--restore", "--archive-id", id_r9_2, "--token", "tok-s04", "--feature", fid_r9, env=same_sec_env)[0])
        hist_files = sorted((feat_r9 / "AR" / "story-src" / "publish-history").glob("*.json"))
        self.assertGreaterEqual(len(hist_files), 2, hist_files)
        for hf in hist_files:
            hdoc = json.loads(hf.read_text(encoding="utf-8"))
            self.assertFalse("archive" in hdoc and "restore" in hdoc, f"G2 历史文件只记单支操作，不得整包双支复制：{hf.name} -> {hdoc}")
        hist_read = json.loads(subprocess.run(
            ["node", "--input-type=module", "-e",
             f"const m = await import({json.dumps(pub_mod)});"
             f"const d = await import({json.dumps((self.root / 'doc/extensions/devops/base/skills/story/scripts/core/next-driver.mjs').resolve().as_uri())});"
             "const h = m.readPublishHistory(d.resolveProjectPaths(process.argv[1], process.argv[2]));"
             "process.stdout.write(JSON.stringify({ restores: h.restores.map(r => ({ id: r.id, src: r.source_archive_id, done: Boolean(r.completed_at) })), ref_latest: h.per_item['design-review.md'].latest_readback?.kind ?? null }));",
             str(self.root), fid_r9],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
        ).stdout)
        done_restores = [r for r in hist_read["restores"] if r["done"]]
        self.assertEqual(2, len(done_restores), f"同秒内两次不同源已完成恢复不得合并：{hist_read}")
        self.assertEqual(len(hist_read["restores"]), len({r["id"] for r in hist_read["restores"]}), hist_read)
        self.assertEqual({id_r9_1, id_r9_2}, {r["src"] for r in done_restores}, hist_read)
        self.assertEqual("archive", hist_read["ref_latest"], "正文恢复后附件独立归档状态须保留")

        # (e) G1：已有远端存在证据后远端被外部删除（GET absent）必须触发冲突拦截，不得按首次空白直接 PUT；批准重建后方可归档
        (self.system_dir / fid_r9 / "design.md").unlink()
        self.assertEqual(0, self._adapter("fetch", fid_r9, "tok-s04", "--out", str(feat_r9 / "inbox" / "fetch-r9-deleted"))[0])
        c_del_cf, del_cf, raw_del_cf = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_r9, env=self.env)
        self.assertEqual((1, True), (c_del_cf, del_cf.get("publish", {}).get("conflict")), f"G1 远端外部删除必须触发冲突问人：{raw_del_cf}")
        del_conflicts = del_cf.get("publish", {}).get("conflicts") or []
        self.assertTrue(any(c.get("name") == "AR-design.md" and c.get("E") is None and c.get("external_deletion") for c in del_conflicts), del_cf)
        a_r9_del = feat_r9 / "AR" / "story-src" / "ans-r9-del.json"
        a_r9_del.write_text(json.dumps({"id": "archive-overwrite", "basis": del_cf["publish"]["basis"], "choice": "overwrite", "reply": "确认重建远端正文"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid_r9, "--input", str(a_r9_del), env=self.env)[0])
        c_del_ok, del_ok, raw_del_ok = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid_r9, env=self.env)
        self.assertEqual((0, True), (c_del_ok, del_ok.get("ok")), raw_del_ok)
        self.assertTrue((self.system_dir / fid_r9 / "design.md").is_file())

    def test_f4_dual_figure_asset_dep_change_routes_bare_next_only_invalidated_figure(self) -> None:
        """F4：双图均已过单图复核后仅改其一外引依赖，裸 `next` 须先指回被改图复核而不误放 publish --register；未改图与全篇复用，复核收件后才进登记。"""
        fid = "LOCAL-F4-DEPS"
        feat = self._prepare_authored_story(fid, system=False, with_figure_diagram=True)
        story_file = feat / "AR" / "story.md"
        orig_txt = story_file.read_text(encoding="utf-8")
        extra_mmd = "```mermaid\nflowchart LR\n  X[查证请求] --> Y[返回终态]\n```\n\n"
        story_file.write_text(orig_txt.replace("结果未知时按原单号查询终态", extra_mmd + "结果未知时按原单号查询终态"), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "project", "--feature", fid, env=self.env)[0])
        c_chk, r_chk, raw_chk = _run_cli(self.root, "check", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_chk, r_chk.get("ok")), raw_chk)

        figs = _run_cli(self.root, "view", "--status", "--feature", fid, env=self.env)[1]["figures"]
        self.assertEqual(2, len(figs), figs)
        fig1, fig2 = figs[0]["id"], figs[1]["id"]

        figs_dir = feat / "AR" / "figures"
        (figs_dir / "styles").mkdir(parents=True, exist_ok=True)
        dep_css = figs_dir / "styles" / "dep1.css"
        dep_css.write_text("rect { fill: #ffffff; }\n", encoding="utf-8")
        (figs_dir / f"{fig1}.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 120"><style>@import "styles/dep1.css";</style><rect width="200" height="80"/></svg>',
            encoding="utf-8",
        )
        (figs_dir / f"{fig2}.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><rect width="160" height="60"/></svg>',
            encoding="utf-8",
        )

        # Full story review + both initial figure reviews
        _, p_sr, _ = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(0, self._receive_story_review(fid, p_sr, invocation="inv-f4-sr1")[0])

        def send_fig(fig_id: str, inv: str, *, conclusion: str = "pass", blocker_count: int = 0, force_new: bool = False) -> None:
            args = ["review", "--feature", fid, "--prepare", "--reader", "task", "--figure", fig_id, "--creator", "svg-maker"]
            if force_new:
                args.append("--new")
            c_fp, fp, raw_fp = _run_cli(self.root, *args, env=self.env)
            self.assertEqual(0, c_fp, raw_fp)
            rep = self.root / fp["report"]
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(
                f"content_key: {fp['contentKey']}\nfigure_id: {fig_id}\nconclusion: {conclusion}\nvisual_verification: source_only\n\n## 复核说明\n\n{'完整一致。' if conclusion == 'pass' else '存在排布阻断。'}\n",
                encoding="utf-8",
            )
            c_fr, _, raw_fr = _run_cli(
                self.root, "review", "--feature", fid, "--receive", "--task", fp["task"],
                "--completion", json.dumps({"invocation": inv, "state": "completed"}),
                "--receipt", json.dumps({"status": "ok", "report_path": Path(fp["report"]).name, "sha256": _sha256_bytes(rep.read_bytes()), "blocker_count": blocker_count}),
                "--executor", "svg-reviewer", env=self.env,
            )
            self.assertEqual(0, c_fr, raw_fr)

        send_fig(fig1, "inv-f4-fig1-a")
        send_fig(fig2, "inv-f4-fig2-a")
        c_n0, n0, raw_n0 = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "publish --register"), (c_n0, n0.get("stage"), n0.get("next")), raw_n0)

        # 1) A -> B (unreviewed): three entries block (next, review --check, publish --register)
        dep_a_text = "rect { fill: #ffffff; }\n"
        dep_css.write_text("rect { fill: #f5f5f5; stroke: #111111; }\n", encoding="utf-8")
        c_n1, n1, raw_n1 = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", f"review --prepare --figure {fig1}"), (c_n1, n1.get("stage"), n1.get("next")), raw_n1)
        c_chk1, rc1, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, False), (c_chk1, rc1.get("deliverable")), rc1)
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])

        # 2) B reviewed: unaffected story & fig2 remain reusable; B registers cleanly
        self.assertTrue(_run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)[1].get("reused"))
        self.assertTrue(_run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--figure", fig2, "--creator", "svg-maker", env=self.env)[1].get("reused"))
        send_fig(fig1, "inv-f4-fig1-b")
        c_n2, n2, raw_n2 = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "publish --register"), (c_n2, n2.get("stage"), n2.get("next")), raw_n2)
        c_chk2, rc2, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_chk2, rc2.get("deliverable")), rc2)
        c_pub, pub, raw_pub = _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_pub, pub.get("ok")), raw_pub)

        # 3) Revert asset from B back to already-reviewed A: next / review --check / publish --register all reuse A's valid report
        dep_css.write_text(dep_a_text, encoding="utf-8")
        c_n3, n3, raw_n3 = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "publish --register"), (c_n3, n3.get("stage"), n3.get("next")), raw_n3)
        c_chk3, rc3, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_chk3, rc3.get("deliverable")), rc3)
        c_pub3, pub3, raw_pub3 = _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_pub3, pub3.get("ok")), raw_pub3)
        c_del3, del3, _ = _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_del3, del3.get("deliverable")), del3)

        # 3c) R5 + R6：原生 CU 接收 + 真实 r6->r7 纯技术升版（仅 revision 与 derived_results supersession + 原生投影重建）
        #     验证：1) 坏投影立刻阻断五入口并报 rebuildCommand，重渲恢复；2) 假 execution_bindings 被拒；
        #     3) 原生 CU 短请求 prepareCuRequirement 放行；4) r7 下仅改 fig1 CSS -> 派收/check/重登/幂等与 fig2 复用
        mod_cat = REPO_ROOT / "demo" / "doc" / "module-catalog.yaml"
        shutil.copy2(mod_cat, self.root / "doc" / "module-catalog.yaml")
        code_basis = self.root / "02-Feature" / "WalletMain" / "src" / "main" / "ets" / "data" / "repository" / "HomeRepository.ets"
        code_basis.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "demo" / "02-Feature" / "WalletMain" / "src" / "main" / "ets" / "data" / "repository" / "HomeRepository.ets", code_basis)

        bp_file = feat / "blueprint" / "component-blueprint.yaml"
        bp_r6 = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp_sha6 = "sha256:" + _sha256_bytes(bp_file.read_bytes())
        dev_node = next(v for v in bp_r6["design_views"] if v["view_id"] == "development")["nodes"][0]
        log_node = next(v for v in bp_r6["design_views"] if v["view_id"] == "logical")["nodes"][0]
        rel_id = bp_r6["relations"][0]["relation_id"]
        dec_id = bp_r6["decisions_and_gaps"]["decisions"][0]["decision_id"]

        def _bp_ref(target: dict) -> dict:
            return {
                "artifact": "component-blueprint@1",
                "component_id": bp_r6["component_id"],
                "blueprint_id": fid,
                "revision": int(bp_r6["revision"]),
                "source_fingerprint": bp_r6["source_fingerprint"],
                "artifact_sha256": bp_sha6,
                "target": target,
            }

        cu_id_val = f"cu-{fid.lower()}"
        cu_candidate = {
            "providerId": "local-architect",
            "artifact": {
                "artifact": "change-unit@1",
                "component_id": bp_r6["component_id"],
                "blueprint_id": fid,
                "change_unit_id": cu_id_val,
                "revision": int(bp_r6["revision"]),
                "priority": 1,
                "component_blueprint_ref": _bp_ref({"kind": "blueprint", "id": fid}),
                "provenance": {**copy.deepcopy(bp_r6["provenance"]), "extraction_method": f"{bp_r6['provenance'].get('extraction_method', 'story')} via local-architect"},
                "purpose": "单日限额本地模块实施",
                "preconditions": [],
                "requires": [],
                "provides": [{"provide_id": "limit-guard-behavior", "description": "Limit guard"}],
                "design_refs": [
                    _bp_ref({"kind": "node", "id": dev_node["node_id"], "view_id": "development"}),
                    _bp_ref({"kind": "node", "id": log_node["node_id"], "view_id": "logical"}),
                    _bp_ref({"kind": "relation", "id": rel_id}),
                    _bp_ref({"kind": "decision", "id": dec_id}),
                ],
                "touches": [
                    {
                        "owner": dev_node.get("owner", "wallet-team"),
                        "design_ref": _bp_ref({"kind": "node", "id": dev_node["node_id"], "view_id": "development"}),
                        "write_refs": ["02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets"],
                    },
                ],
                "preserved_invariants": [
                    {"invariant_id": "inv-keep", "description": "Keep home repository surface", "evidence_refs": ["02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets"]},
                ],
                "target_predicates": [
                    {"predicate_id": "limit-guarded", "role": "behavior", "description": "Limit guard enforced before confirm.", "provide_ids": ["limit-guard-behavior"], "verification_refs": ["AC-001"]},
                ],
                "verification_refs": ["verify:limit-guarded"],
                "safe_intermediate_state": {
                    "description": "Builds with daily limit guard isolated behind module seam.",
                    "build_validation_refs": ["verify:build"],
                    "compatibility_refs": ["verify:compat"],
                    "recovery_refs": ["verify:recovery"],
                },
                "blockers": [],
            },
        }
        cand_cu_path = feat / "blueprint" / "change-unit-candidates.json"
        cand_cu_path.write_text(json.dumps([cu_candidate], ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        p_acc = subprocess.run(
            ["node", "-r", "ts-node/register/transpile-only", str(self.root / "framework" / "harness" / "scripts" / "check-change-unit.ts"),
             "--project-root", str(self.root), "--blueprint", fid, "--accept-candidates", str(cand_cu_path.relative_to(self.root).as_posix()), "--json"],
            cwd=str(self.root / "framework" / "harness"), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
        self.assertEqual(0, p_acc.returncode, p_acc.stdout + p_acc.stderr)
        import base64  # noqa: PLC0415
        cu_fid = "cu-" + base64.urlsafe_b64encode(f"{fid}\0{cu_id_val}".encode()).decode().rstrip("=")

        # R5 连续状态转换验证：已登记 Story 下直接以独立候选派发 S3 蓝图质询（旧 canonical 与投影保持不变）
        # 验证：status / next / review --check / publish --register / check --deliver / prepareCuRequirement 五口一致拒放并回退 S3；
        # 完成 --receive 与 --admit 后五口同步恢复，且后续 r6 -> r7 纯工程复用不受破坏
        bp_indep = copy.deepcopy(yaml.safe_load(bp_file.read_text(encoding="utf-8")))
        bp_indep["updated_at"] = "2026-12-12T11:30:00Z"
        cand_indep = feat / "blueprint" / "cand-r5-indep.yaml"
        cand_indep.write_text(yaml.safe_dump(bp_indep, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_bp_p, bp_p, raw_bp_p = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand_indep), "--provider", "offline-r5-reviewer", env=self.env)
        self.assertEqual(0, c_bp_p, raw_bp_p)
        st_pend_bp = _run_cli(self.root, "status", "--feature", fid, env=self.env)[1]
        nxt_pend_bp = _run_cli(self.root, "next", "--feature", fid, env=self.env)[1]
        c_rchk_bp, _, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        c_pub_bp, _, _ = _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)
        del_pend_bp = _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[1]
        kt_uri = (DEV_EXT / "base" / "hooks" / "shared" / "knowledge-task.mjs").resolve().as_uri()
        p_kt_pend = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const [root, cuFid, sFid, ktUri] = process.argv.slice(1);"
             "const { prepareCuRequirement } = await import(ktUri);"
             "process.stdout.write(JSON.stringify(prepareCuRequirement(root, cuFid, { storyFeature: sFid })));",
             str(self.root), cu_fid, fid, kt_uri],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(("S3", "review --prepare", "wait_or_dispatch"), (st_pend_bp.get("stage"), st_pend_bp.get("next"), st_pend_bp.get("q_action")), st_pend_bp)
        self.assertEqual(("S3", "review --prepare", "wait_or_dispatch"), (nxt_pend_bp.get("stage"), nxt_pend_bp.get("next"), nxt_pend_bp.get("q_action")), nxt_pend_bp)
        self.assertEqual((1, 1, False), (c_rchk_bp, c_pub_bp, del_pend_bp.get("deliverable")), del_pend_bp)
        self.assertNotEqual(0, p_kt_pend.returncode, p_kt_pend.stdout + p_kt_pend.stderr)

        bp_indep_rep = self.root / bp_p["reply"]
        bp_indep_rep.parent.mkdir(parents=True, exist_ok=True)
        bp_indep_items = [{**it, "disposition": "answered_with_evidence"} for it in bp_indep.get("review_summary", {}).get("questioning", {}).get("items", [])]
        bp_indep_rep.write_text(json.dumps({"items": bp_indep_items}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        st_pend_ready = _run_cli(self.root, "status", "--feature", fid, env=self.env)[1]
        self.assertEqual(("S3", "review --receive"), (st_pend_ready.get("stage"), st_pend_ready.get("next")), st_pend_ready)
        self.assertEqual(0, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", bp_p["task"],
            "--completion", json.dumps({"invocation": "inv-r5-bp", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha256_bytes(bp_indep_rep.read_bytes()), "blocker_count": 0}),
            "--provider", "offline-r5-reviewer", env=self.env,
        )[0])
        st_pre_adm = _run_cli(self.root, "status", "--feature", fid, env=self.env)[1]
        self.assertEqual(("S3", "review --admit"), (st_pre_adm.get("stage"), st_pre_adm.get("next")), st_pre_adm)
        c_ind_adm, ind_adm, raw_ind_adm = _run_cli(self.root, "review", "--feature", fid, "--admit", "--candidate", bp_p["candidate"], env=self.env)
        self.assertEqual((0, True), (c_ind_adm, ind_adm.get("ok")), raw_ind_adm)
        st_post_adm = _run_cli(self.root, "status", "--feature", fid, env=self.env)[1]
        self.assertEqual("S4", st_post_adm.get("stage"), st_post_adm)
        # 经过新 S3 质询准入的新版蓝图，完成本轮 Story 复核与重新登记后五口全绿恢复，再接后续 r6 -> r7 纯工程升版
        self.assertEqual(0, _run_cli(self.root, "project", "--feature", fid, env=self.env)[0])
        _, p_sr_ind, _ = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(0, self._receive_story_review(fid, p_sr_ind, invocation="inv-f4-sr-r5", extra_body="- 已逐项核销前报，通过。")[0])
        send_fig(fig1, "inv-f4-fig1-r5")
        send_fig(fig2, "inv-f4-fig2-r5")
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])

        sync_cu_js = (
            "import * as fs from 'node:fs'; import * as crypto from 'node:crypto';"
            "const [root, bpPath, cuPath, accessUri] = process.argv.slice(1);"
            "const n = (await import(accessUri)).loadNative(root); const YAML = n.require('yaml');"
            "const b = YAML.parse(fs.readFileSync(bpPath, 'utf8'));"
            "const newSha = 'sha256:' + crypto.createHash('sha256').update(fs.readFileSync(bpPath)).digest('hex');"
            "const cu = YAML.parse(fs.readFileSync(cuPath, 'utf8'));"
            "const upd = r => { if (r && typeof r === 'object') { r.revision = b.revision; r.artifact_sha256 = newSha; } };"
            "upd(cu.component_blueprint_ref); (cu.design_refs || []).forEach(upd); (cu.touches || []).forEach(t => upd(t?.design_ref));"
            "fs.writeFileSync(cuPath, YAML.stringify(cu), 'utf8');"
        )
        self.assertEqual(0, subprocess.run(
            ["node", "--input-type=module", "-e", sync_cu_js, str(self.root), str(bp_file), str(feat / cu_id_val / "change-unit.yaml"), ACCESS.resolve().as_uri()],
            cwd=str(self.root), capture_output=True, text=True, timeout=120,
        ).returncode)
        p_kt_rec = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const [root, cuFid, sFid, ktUri] = process.argv.slice(1);"
             "const { prepareCuRequirement } = await import(ktUri);"
             "process.stdout.write(JSON.stringify(prepareCuRequirement(root, cuFid, { storyFeature: sFid })));",
             str(self.root), cu_fid, fid, kt_uri],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, p_kt_rec.returncode, p_kt_rec.stdout + p_kt_rec.stderr)

        # Apply authentic r6 -> r7 metadata bump (revision + derived_results supersession) + sync CU refs & native materializeBlueprintReview
        r7_js = (
            "import * as fs from 'node:fs'; import * as path from 'node:path'; import * as crypto from 'node:crypto';"
            "const [root, bpPath, cuPath, fid, accessUri] = process.argv.slice(1);"
            "const { loadNative } = await import(accessUri);"
            "const n = loadNative(root); const YAML = n.require('yaml');"
            "const b = YAML.parse(fs.readFileSync(bpPath, 'utf8'));"
            "b.revision = Number(b.revision || 1) + 1;"
            "b.updated_at = '2026-12-12T12:00:00Z';"
            "b.derived_results = n.module('scripts/utils/blueprint-reconciliation.ts').reconcileP1DerivedResults(b.derived_results || [], b.revision, String(b.source_fingerprint), String(b.decision_fingerprint));"
            "fs.writeFileSync(bpPath, YAML.stringify(b), 'utf8');"
            "const newSha = 'sha256:' + crypto.createHash('sha256').update(fs.readFileSync(bpPath)).digest('hex');"
            "const cu = YAML.parse(fs.readFileSync(cuPath, 'utf8'));"
            "const upd = r => { if (r && typeof r === 'object') { r.revision = b.revision; r.artifact_sha256 = newSha; } };"
            "upd(cu.component_blueprint_ref); (cu.design_refs || []).forEach(upd); (cu.touches || []).forEach(t => upd(t?.design_ref));"
            "fs.writeFileSync(cuPath, YAML.stringify(cu), 'utf8');"
            "const m = n.module('scripts/utils/blueprint-review-materialization.ts').materializeBlueprintReview(root, fid);"
            "if (!['written', 'refreshed', 'current'].includes(m?.status)) throw new Error(JSON.stringify(m));"
        )
        cu_yaml_path = feat / cu_id_val / "change-unit.yaml"
        p_r7 = subprocess.run(
            ["node", "--input-type=module", "-e", r7_js, str(self.root), str(bp_file), str(cu_yaml_path), fid, ACCESS.resolve().as_uri()],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, p_r7.returncode, p_r7.stdout + p_r7.stderr)

        # All entrypoints + real CU prepareCuRequirement pass on r7
        self.assertEqual("S6", _run_cli(self.root, "status", "--feature", fid, env=self.env)[1].get("stage"))
        c_chk_r7, rc_r7, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, True, True), (c_chk_r7, rc_r7.get("deliverable"), rc_r7.get("blueprint_reused")), rc_r7)
        c_pub_r7, pub_r7, _ = _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)
        self.assertEqual((0, True, True), (c_pub_r7, pub_r7.get("ok"), pub_r7.get("idempotent")), pub_r7)
        c_del_r7, del_r7, _ = _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)
        self.assertEqual((0, True, True), (c_del_r7, del_r7.get("deliverable"), del_r7.get("registration_current")), del_r7)
        kt_uri = (DEV_EXT / "base" / "hooks" / "shared" / "knowledge-task.mjs").resolve().as_uri()
        p_kt = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const [root, cuFid, sFid, ktUri] = process.argv.slice(1);"
             "const { prepareCuRequirement } = await import(ktUri);"
             "const out = prepareCuRequirement(root, cuFid, { storyFeature: sFid });"
             "process.stdout.write(JSON.stringify(out));",
             str(self.root), cu_fid, fid, kt_uri],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, p_kt.returncode, p_kt.stdout + p_kt.stderr)

        # Tampering 1 sentence of component-blueprint.review.md MUST fail all entrypoints and emit rebuildCommand
        proj_path = feat / "blueprint" / "component-blueprint.review.md"
        proj_orig = proj_path.read_bytes()
        proj_path.write_text(proj_orig.decode("utf-8") + "\n篡改一句话。\n", encoding="utf-8")
        st_bad_proj = _run_cli(self.root, "status", "--feature", fid, env=self.env)[1]
        self.assertEqual("S3", st_bad_proj.get("stage"), st_bad_proj)
        self.assertIn("--write-review", str(st_bad_proj.get("rebuild_command", "")))
        c_chk_bp, _, raw_chk_bp = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual(1, c_chk_bp, raw_chk_bp)
        self.assertFalse(_run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[1].get("deliverable"))
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])
        proj_path.write_bytes(proj_orig)

        # Fabricated execution_bindings MUST be rejected (not whitelisted)
        r7_bytes = bp_file.read_bytes()
        r7_fake = yaml.safe_load(r7_bytes.decode("utf-8"))
        r7_fake["execution_bindings"] = [{"change_unit_id": cu_id_val, "canonical_path": "framework.config.json", "updated_at": "2026-12-12T00:00:00Z"}]
        bp_file.write_text(yaml.safe_dump(r7_fake, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.assertNotEqual("S5", _run_cli(self.root, "status", "--feature", fid, env=self.env)[1].get("stage"))
        self.assertEqual(1, _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[0])

        # Semantic diff (provenance.source_revision) MUST be rejected; tampered baseline MUST also reject
        r7_sem = yaml.safe_load(r7_bytes.decode("utf-8"))
        r7_sem["provenance"]["source_revision"] = "rev-semantic-bump"
        bp_file.write_text(yaml.safe_dump(r7_sem, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.assertNotEqual("S5", _run_cli(self.root, "status", "--feature", fid, env=self.env)[1].get("stage"))
        self.assertEqual(1, _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[0])
        bp_file.write_bytes(r7_bytes)

        st_cur = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        reg_bp_file = self.root / st_cur["story"]["baseline"]["path"] / "blueprint.yaml"
        reg_bp_orig = reg_bp_file.read_bytes()
        reg_bp_file.write_text(reg_bp_orig.decode("utf-8") + "\n# tampered-baseline\n", encoding="utf-8")
        self.assertNotEqual("S5", _run_cli(self.root, "status", "--feature", fid, env=self.env)[1].get("stage"))
        self.assertEqual(1, _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[0])
        self.assertFalse(_run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[1].get("deliverable"))
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])
        reg_bp_file.write_bytes(reg_bp_orig)

        # 4) R6 无死循环动作恢复：
        #    4a) 单图 fail -> next 给可运行命令 `next` + edit_target（带 failed_report 与修订指引，不再把非 CLI 命令写进 next 槽），
        #        普通重入 --prepare 仍保原件返回 reused=true，改图后 next 仅重派受影响图，收件 pass 后重登恢复 S6
        send_fig(fig1, "inv-f4-fig1-a-fail", conclusion="fail", blocker_count=1, force_new=True)
        c_n4, n4, raw_n4 = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "next", f"AR/figures/{fig1}.svg"), (c_n4, n4.get("stage"), n4.get("next"), n4.get("edit_target")), raw_n4)
        self.assertTrue(n4.get("failed_report"), n4)
        self.assertIn(n4["failed_report"], n4.get("card", ""))
        self.assertIn(f"AR/figures/{fig1}.svg", n4.get("card", ""))
        self.assertIn("--new", n4.get("card", ""))
        c_re_fail, re_fail, raw_re_fail = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--figure", fig1, "--creator", "svg-maker", env=self.env)
        self.assertEqual((0, True, "fail"), (c_re_fail, re_fail.get("reused"), re_fail.get("received", {}).get("conclusion")), raw_re_fail)
        c_chk4, rc4, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, False), (c_chk4, rc4.get("deliverable")), rc4)
        self.assertTrue(rc4.get("failed_figure_reviews", {}).get(fig1), rc4)
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])

        # Fix SVG -> next routes cleanly back to `review --prepare --figure fig1`, receive pass -> register -> S6
        (figs_dir / f"{fig1}.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 260 120"><style>@import "styles/dep1.css";</style><rect width="220" height="80"/></svg>',
            encoding="utf-8",
        )
        c_fixed_nxt, fixed_nxt, raw_fixed_nxt = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", f"review --prepare --figure {fig1}"), (c_fixed_nxt, fixed_nxt.get("stage"), fixed_nxt.get("next")), raw_fixed_nxt)
        send_fig(fig1, "inv-f4-fig1-fixed")
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])
        self.assertEqual("S6", _run_cli(self.root, "status", "--feature", fid, env=self.env)[1].get("stage"))
        self.assertTrue(_run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[1].get("registration_current"))

        _export_b01r2("r5-continuous-transition.json", {
            "feature": fid,
            "pending_questioning_status": st_pend_bp,
            "pending_questioning_next": nxt_pend_bp,
            "pending_review_check_rc": c_rchk_bp,
            "pending_register_rc": c_pub_bp,
            "pending_deliver": del_pend_bp,
            "pending_cu_rc": p_kt_pend.returncode,
            "pre_admit_status": st_pre_adm,
            "admitted": ind_adm,
            "recovered_cu_rc": p_kt_rec.returncode,
            "r7_reuse_review_check": rc_r7,
        })
        _export_b01r2("r6-recovery-flow.json", {
            "feature": fid,
            "failed_figure_next": n4,
            "failed_figure_prepare_reused": re_fail,
            "fixed_figure_next": fixed_nxt,
        })


if __name__ == "__main__":
    unittest.main()
