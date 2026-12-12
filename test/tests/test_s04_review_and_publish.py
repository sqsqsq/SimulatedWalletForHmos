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

    def _receive_story_review(self, fid: str, prep: dict, *, invocation: str, conclusion: str = "pass",
                              blocker_count: int = 0, enhance_figures: str = "none",
                              extra_body: str = "", content_key_override: str | None = None,
                              receipt_sha_override: str | None = None, executor: str = "offline-s04-story-reader") -> tuple[int, dict, str]:
        rep = self.root / prep["report"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        ck = content_key_override if content_key_override is not None else prep["contentKey"]
        body = (
            f"content_key: {ck}\n"
            f"conclusion: {conclusion}\n"
            f"enhance_figures: {enhance_figures}\n\n"
            f"## 第一章首答\n\n首章说明了单日消费限额保护账户安全与超限拦截口径。\n\n"
            f"## 审查发现\n\n{extra_body or '- 逻辑与边界完整。'}\n"
        )
        rep.write_text(body, encoding="utf-8")
        sha = receipt_sha_override if receipt_sha_override is not None else _sha256_bytes(rep.read_bytes())
        return _run_cli(
            self.root, "review", "--feature", fid, "--receive",
            "--task", prep["task"],
            "--completion", json.dumps({"invocation": invocation, "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": Path(prep["report"]).name, "sha256": sha, "blocker_count": blocker_count}),
            "--executor", executor, env=self.env,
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

        # R5：已登记未选交付去向 -> next 弹出 delivery-target；错选被拒，选 submit 后幂等重放仍成立
        c_dlv_q, dlv_q, raw_dlv_q = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S5", "wait", "human_question", "delivery-target"), (c_dlv_q, dlv_q.get("stage"), dlv_q.get("outcome"), dlv_q.get("kind"), dlv_q.get("question")), raw_dlv_q)
        self.assertEqual(["submit", "pause", "implement"], [o["key"] for o in dlv_q["options"]])
        bad_dlv = feat / "AR" / "story-src" / "ans-dlv-bad.json"
        bad_dlv.write_text(json.dumps({"id": "delivery-target", "basis": dlv_q["basis"], "choice": "confirm_scope", "reply": "非法选项。"}), encoding="utf-8")
        self.assertEqual(1, _run_cli(self.root, "decide", "--feature", fid, "--input", str(bad_dlv), env=self.env)[0])
        ok_dlv = feat / "AR" / "story-src" / "ans-dlv-ok.json"
        ok_dlv.write_text(json.dumps({"id": "delivery-target", "basis": dlv_q["basis"], "choice": "submit", "reply": "确认提交需求系统归档。"}), encoding="utf-8")
        c_d1, d1, _ = _run_cli(self.root, "decide", "--feature", fid, "--input", str(ok_dlv), env=self.env)
        c_d2, d2, _ = _run_cli(self.root, "decide", "--feature", fid, "--input", str(ok_dlv), env=self.env)
        self.assertEqual((0, False, "submit", 0, True), (c_d1, d1.get("idempotent"), d1.get("delivery", {}).get("target"), c_d2, d2.get("idempotent")))

        # 1. 远端已有 remote_v0（E != B 且 E != L）-> publish --archive --prepare 触发 archive-overwrite 待答问题
        c_conf, conf, raw_conf = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid, env=self.env)
        conf_p = conf.get("publish", {})
        self.assertEqual((1, True, False), (c_conf, conf_p.get("conflict"), conf_p.get("publishable")), raw_conf)
        c_na, na, raw_na = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S5", "wait", "human_question", "archive-overwrite"), (c_na, na.get("stage"), na.get("outcome"), na.get("kind"), na.get("question")), raw_na)
        na_card = na["card"]
        for tok in ("AR-design.md", "overwrite", "abort", "publish --archive"):
            self.assertIn(tok, na_card)
        self.assertNotIn("submit / pause / implement", na_card)
        ans_arc = feat / "AR" / "story-src" / "ans-arc.json"
        ans_arc.write_text(json.dumps({"id": "archive-overwrite", "basis": conf_p["basis"], "choice": "overwrite", "reply": "已核对远端草稿，确认覆盖。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid, "--input", str(ans_arc), env=self.env)[0])

        c_prep1, prep1_wrap, raw_prep1 = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid, env=self.env)
        prep1 = prep1_wrap.get("publish", {})
        self.assertEqual((0, True, ["AR-design.md"]), (c_prep1, prep1.get("publishable"), prep1.get("selected")), raw_prep1)
        c_fin1, fin1_wrap, raw_fin1 = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid, env=self.env)
        fin1 = fin1_wrap.get("finalized", {})
        self.assertEqual((0, "submit"), (c_fin1, fin1.get("delivery", {}).get("target")), raw_fin1)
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
        c_part_fail, _, raw_part = _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid, env=self.env)
        self.assertEqual(1, c_part_fail, raw_part)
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
        c_nr, nr, raw_nr = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S5", "wait", "human_question", "restore-overwrite"), (c_nr, nr.get("stage"), nr.get("outcome"), nr.get("kind"), nr.get("question")), raw_nr)
        nr_card = nr["card"]
        for tok in ("AR-design.md", "overwrite", "abort", "publish --restore"):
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
        self.assertEqual((0, "restored", True), (c_rf, st_after_rst.get("delivery", {}).get("target"), rf_wrap.get("finalized", {}).get("ok")), raw_rf)
        self.assertEqual(remote_v0.encode("utf-8"), (self.system_dir / fid / "design.md").read_bytes())
        self.assertFalse((feat / ".backups" / "published" / "story.md").exists())
        self.assertFalse((feat / ".backups" / "published" / "design-review.md").exists())
        self.assertNotEqual([], end_target.story_submitted(self.root, "doc/features", fid, self.system_dir))

        # 4. 归档前远端原为 absent 时，无原备份可供恢复（拒绝制造空备份）；测试 next --delivery submit 快捷推进 S5
        fid_abs = "AR90403"
        feat_abs = self._prepare_authored_story(fid_abs, system=True, remote_body=None, absent_remote=True, with_figure_diagram=True)
        _, sp_a, _ = _run_cli(self.root, "review", "--feature", fid_abs, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(0, self._receive_story_review(fid_abs, sp_a, invocation="inv-abs-rev")[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid_abs, env=self.env)[0])
        c_nd, nd_out, raw_nd = _run_cli(self.root, "next", "--delivery", "submit", "--feature", fid_abs, env=self.env)
        self.assertEqual((0, "S5", "publish --archive"), (c_nd, nd_out.get("stage"), nd_out.get("next")), raw_nd)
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
        # 半途期间远端 design.md 被他人改写 -> fetch 后恢复归档必须报 archive-overwrite 冲突
        (self.system_dir / fid_res / "design.md").write_bytes("# 半途他人修改\n".encode("utf-8"))
        self.assertEqual(0, self._adapter("fetch", fid_res, "tok-s04", "--out", str(feat_res / "inbox" / "fetch-r4-mid"))[0])
        c_rcf, rcf, _ = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_res, env=self.env)
        self.assertEqual((1, True), (c_rcf, rcf.get("publish", {}).get("conflict")), rcf)
        a_c1 = feat_res / "AR" / "story-src" / "ans-c1.json"
        a_c1.write_text(json.dumps({"id": "archive-overwrite", "basis": rcf["publish"]["basis"], "choice": "overwrite", "reply": "确认续传覆盖半途远端修改。"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "decide", "--feature", fid_res, "--input", str(a_c1), env=self.env)[0])
        att_res.unlink()
        att_res.mkdir(parents=True, exist_ok=True)
        c_res2, res2, _ = _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_res, env=self.env)
        self.assertEqual((0, True), (c_res2, res2.get("publish", {}).get("resumed")), res2)
        self.assertEqual(0, _run_cli(self.root, "publish", "--archive", "--token", "tok-s04", "--feature", fid_res, env=self.env)[0])

        # 去掉 design_reference_required 后仅正文 --archive --prepare，仍可经 publish-history/*.json 恢复出最初覆盖前备份
        det_res.write_text(json.dumps({**json.loads(det_res.read_text(encoding="utf-8")), "design_reference_required": False}), encoding="utf-8")
        self.assertEqual(0, self._adapter("fetch", fid_res, "tok-s04", "--out", str(feat_res / "inbox" / "fetch-r4-b"))[0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_res, env=self.env)[0])
        c_rhist, rhist, raw_rhist = _run_cli(self.root, "publish", "--restore", "--prepare", "--feature", fid_res, env=self.env)
        self.assertEqual((0, True), (c_rhist, rhist.get("prepare", {}).get("restorable")), raw_rhist)
        self.assertEqual(0, _run_cli(self.root, "publish", "--restore", "--token", "tok-s04", "--feature", fid_res, env=self.env)[0])
        self.assertEqual(v0_res.encode("utf-8"), (self.system_dir / fid_res / "design.md").read_bytes())

    def test_s04_r2_r3_r5_edges_and_author_svg(self) -> None:
        """作者主动交付 SVG 未经图复核禁止登记、>12KB 任务保住尾部报告头合同、未到 S5 禁止 --delivery；
        登记须当前同图作品 + 回执摘要 + 已核 rendered-view：相邻同基 ID 图、同 ID 无同源证明的 PNG、错版本与摘要不符都被拒，
        制作者自审、无执行者、只有头部、结论与阻断数矛盾、超长回执同样被拒；合法 source_only 照常通过但披露 visual_benefit_pending。画面可读性由真实独立读者另证，这里只验收件协议与当前对象。"""
        fid = "LOCAL-R2-EDGE"
        feat = self._prepare_authored_story(fid, system=False, with_figure_diagram=True)
        self.assertEqual(1, _run_cli(self.root, "next", "--delivery", "pause", "--feature", fid, env=self.env)[0])

        # 相邻两张同源 Mermaid：第二张按原生身份排在同基 ID 下（fig-xxxx-2），作者各交付一份 SVG
        story_file = feat / "AR" / "story.md"
        same_mmd = "```mermaid\nflowchart TD\n  A[提交消费] --> B{未超限}\n  B -->|是| C[扣款成功]\n  B -->|否| D[提示超限]\n```\n\n"
        story_file.write_text(
            story_file.read_text(encoding="utf-8").replace("结果未知时按原单号查询终态", same_mmd + "结果未知时按原单号查询终态"),
            encoding="utf-8",
        )
        c_pr, _, raw_pr = _run_cli(self.root, "project", "--feature", fid, env=self.env)
        self.assertEqual(0, c_pr, raw_pr)
        c_chk, r_chk, raw_chk = _run_cli(self.root, "check", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_chk, r_chk.get("ok")), raw_chk)
        figs = _run_cli(self.root, "view", "--status", "--feature", fid, env=self.env)[1]["figures"]
        self.assertEqual(2, len(figs), figs)
        fig1, fig2 = figs[0]["id"], figs[1]["id"]
        self.assertEqual(f"{fig1}-2", fig2, "相邻同源图应按原生身份排在同基 ID 下")
        figs_dir = feat / "AR" / "figures"
        figs_dir.mkdir(parents=True, exist_ok=True)
        svg1, svg2 = figs_dir / f"{fig1}.svg", figs_dir / f"{fig2}.svg"
        svg1.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><rect width="120" height="60"/></svg>\n', encoding="utf-8")
        svg2.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><rect width="140" height="70"/></svg>\n', encoding="utf-8")

        st_path = feat / "AR" / "story-src" / "state.json"
        st_obj = json.loads(st_path.read_text(encoding="utf-8"))
        st_obj.setdefault("answers", []).append({"id": "materials-pad", "basis": "b0", "choice": "confirm_scope", "reply": "长背景说明：" + ("超长细节。" * 1800), "received_at": "2026-12-09T00:00:00Z"})
        st_path.write_text(json.dumps(st_obj, ensure_ascii=False, indent=2), encoding="utf-8")

        c_p, p, raw_p = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(0, c_p, raw_p)
        task_bytes = (self.root / p["task"]).read_bytes()
        self.assertLessEqual(len(task_bytes), 12 * 1024)
        task_txt = task_bytes.decode("utf-8")
        self.assertIn("## 报告头与完成回件", task_txt)
        self.assertIn("conclusion: pass", task_txt)
        self.assertIn("enhance_figures:", task_txt)

        # 成文审查报 enhance_figures: none，但两份作者 SVG 已在盘 -> 登记与交付都阻断，直到每张图都有当前资产的独立复核
        self.assertEqual(0, self._receive_story_review(fid, p, invocation="inv-author-svg", enhance_figures="none")[0])
        c_reg0, _, raw_reg0 = _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)
        self.assertEqual(1, c_reg0, raw_reg0)
        self.assertEqual(1, _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[0])

        def prepare_fig(fig_id: str, *, force_new: bool = False) -> dict:
            args = ["review", "--feature", fid, "--prepare", "--reader", "task", "--figure", fig_id, "--creator", "author-1"]
            if force_new:
                args.append("--new")
            c_fp, fp, raw_fp = _run_cli(self.root, *args, env=self.env)
            self.assertEqual(0, c_fp, raw_fp)
            self.assertEqual(p["contentKey"], fp.get("textKey"), "图派单没有绑在当前全文审查身份上")
            return fp

        def receive_fig(fp: dict, invocation: str, body: str, *, executor: str = "reviewer-2", receipt_sha: str | None = None,
                        blocker_count: int = 0, pad: int = 0) -> tuple[int, dict, str]:
            rep = self.root / fp["report"]
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(body, encoding="utf-8")
            receipt = {"status": "ok", "report_path": Path(fp["report"]).name,
                       "sha256": receipt_sha or _sha256_bytes(rep.read_bytes()), "blocker_count": blocker_count}
            return _run_cli(
                self.root, "review", "--feature", fid, "--receive", "--task", fp["task"],
                "--completion", json.dumps({"invocation": invocation, "state": "completed"}),
                "--receipt", json.dumps({**receipt, **({"pad": "x" * pad} if pad else {})}),
                *(["--executor", executor] if executor else []), env=self.env,
            )

        def head(fp: dict, fig_id: str, verification: str, viewed: str) -> str:
            return (f"content_key: {fp['contentKey']}\nfigure_id: {fig_id}\nconclusion: pass\n"
                    f"visual_verification: {verification}\nviewed_artifact: {viewed}\n\n")

        # 相邻图先过独立复核：它不能替 fig1 履约 —— 登记仍点名 fig1 待复核
        fp2 = prepare_fig(fig2)
        c_f2, _, raw_f2 = receive_fig(fp2, "inv-fig2", head(fp2, fig2, "rendered_view", f"doc/features/{fid}/AR/figures/{fig2}.svg") + "## 视觉复核\n\n按协议核了当前同图作品。\n")
        self.assertEqual(0, c_f2, raw_f2)
        rc2 = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[1]
        self.assertEqual((False, [fig1]), (rc2.get("deliverable"), rc2.get("pending_figures")), rc2)
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])

        fp1 = prepare_fig(fig1)
        current_svg = head(fp1, fig1, "rendered_view", f"doc/features/{fid}/AR/figures/{fig1}.svg")
        # fig1 的坏件（一）：制作者自审、没有执行者标识、只有头部没有正文、结论与阻断数矛盾、超长回执
        c_self, _, raw_self = receive_fig(fp1, "inv-fig1-self", current_svg + "## 视觉复核\n\n制作者自己看的。\n", executor="author-1")
        self.assertEqual(1, c_self, raw_self)
        c_noexec, _, raw_noexec = receive_fig(fp1, "inv-fig1-no-executor", current_svg + "## 视觉复核\n\n没有执行者标识。\n", executor="")
        self.assertEqual(1, c_noexec, raw_noexec)
        c_head, _, raw_head = receive_fig(fp1, "inv-fig1-header-only", current_svg)
        self.assertEqual(1, c_head, raw_head)
        c_contra, _, raw_contra = receive_fig(fp1, "inv-fig1-contradiction", current_svg + "## 视觉复核\n\n结论与阻断数矛盾。\n", blocker_count=1)
        self.assertEqual(1, c_contra, raw_contra)
        c_long, _, raw_long = receive_fig(fp1, "inv-fig1-long-receipt", current_svg + "## 视觉复核\n\n回执超长。\n", pad=200)
        self.assertEqual(1, c_long, raw_long)
        # fig1 的坏件（二）：相邻同基 ID 图的 SVG、同 ID 无同源证明的 PNG、回执摘要不符
        c_nb, _, raw_nb = receive_fig(fp1, "inv-fig1-neighbor", head(fp1, fig1, "rendered_view", f"doc/features/{fid}/AR/figures/{fig2}.svg") + "## 视觉复核\n\n看的是相邻图。\n")
        self.assertEqual(1, c_nb, raw_nb)
        (figs_dir / f"{fig1}.png").write_bytes(PNG_1X1)
        c_png, _, raw_png = receive_fig(fp1, "inv-fig1-png", head(fp1, fig1, "rendered_view", f"doc/features/{fid}/AR/figures/{fig1}.png") + "## 视觉复核\n\n看的是同名 PNG。\n")
        self.assertEqual(1, c_png, raw_png)
        c_sha, _, raw_sha = receive_fig(fp1, "inv-fig1-digest", head(fp1, fig1, "rendered_view", f"doc/features/{fid}/AR/figures/{fig1}.svg") + "## 视觉复核\n\n看的是当前 SVG。\n", receipt_sha="f" * 64)
        self.assertEqual(1, c_sha, raw_sha)
        # 错版本：派单之后作者又改了 SVG，按旧派单身份写的回件不能冒认
        svg1.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><rect width="120" height="90"/></svg>\n', encoding="utf-8")
        c_ver, _, raw_ver = receive_fig(fp1, "inv-fig1-old-version", head(fp1, fig1, "rendered_view", f"doc/features/{fid}/AR/figures/{fig1}.svg") + "## 视觉复核\n\n看的是改之前的版本。\n")
        self.assertEqual(1, c_ver, raw_ver)
        rc_bad = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[1]
        self.assertEqual((False, [fig1]), (rc_bad.get("deliverable"), rc_bad.get("pending_figures")), rc_bad)

        # 合法变体：图面不可达时 source_only 照常通过，但登记与 review --check 都披露像素效果未覆盖
        fp_src = prepare_fig(fig1)
        c_src, _, raw_src = receive_fig(fp_src, "inv-fig1-source", head(fp_src, fig1, "source_only", "none") + "## 复核说明\n\n宿主读图工具拒接 .svg 且无可用渲染 PNG：按源码结构、viewBox 与 Mermaid 语义核对，视觉收益待证。\n")
        self.assertEqual(0, c_src, raw_src)
        rc_src = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[1]
        self.assertEqual((True, True), (rc_src.get("deliverable"), rc_src.get("visual_benefit_pending")), rc_src)
        self.assertEqual("source_only", rc_src["visual_verification"][fig1]["visual_verification"])
        c_reg_src, reg_src, raw_reg_src = _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)
        self.assertEqual((0, "source_only"), (c_reg_src, reg_src["story"]["review"]["visual_verification"][fig1]["visual_verification"]), raw_reg_src)

        # 正例：当前同图作品的 rendered_view 回件 -> 登记与交付门都通过，像素效果不再挂账
        fp_rv = prepare_fig(fig1, force_new=True)
        c_rv, r_rv, raw_rv = receive_fig(fp_rv, "inv-fig1-rendered", head(fp_rv, fig1, "rendered_view", f"doc/features/{fid}/AR/figures/{fig1}.svg") + "## 视觉复核\n\n实看当前 SVG：节点、连线与标注无遮挡（只核协议与当前对象，可读性由真实独立读者另证）。\n", executor="reviewer-3")
        self.assertEqual((0, "rendered_view", f"doc/features/{fid}/AR/figures/{fig1}.svg"), (c_rv, r_rv.get("visual_verification"), r_rv.get("viewed_artifact")), raw_rv)
        rc_rv = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[1]
        self.assertEqual((True, True, None, []), (rc_rv.get("deliverable"), rc_rv.get("enhancement_fulfilled"), rc_rv.get("visual_benefit_pending"), rc_rv.get("pending_figures")), rc_rv)
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])
        c_ok_e, ok_e, raw_ok_e = _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_ok_e, ok_e.get("deliverable")), raw_ok_e)

    def test_f3_changed_story_bare_prepare_defaults_continue_and_receives(self) -> None:
        """F3/B8：已有已收全篇前报后改动正文，裸 `next` -> `review --prepare`（不传 --mode）默认派生 continue 并携带前报核销；
        reader 不可用时明示停止（rereview_pending：阻断登记与交付，不沿用过期前报，也不降级成 unreviewed）；
        恢复后只采当前身份的合法回件，并完成登记与交付。"""
        fid = "LOCAL-F3-CONT"
        feat = self._prepare_authored_story(fid, system=False, with_figure_diagram=True)
        _, p1, raw1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual("initial", p1.get("mode"), raw1)
        self.assertEqual(0, self._receive_story_review(fid, p1, invocation="inv-f3-r1")[0])
        first_report = (self.root / p1["report"]).read_bytes()

        # Edit story body (textKey changes cleanly)
        story_file = feat / "AR" / "story.md"
        story_file.write_text(
            story_file.read_text(encoding="utf-8").replace("保障资金安全。", "保障资金安全与幂等可查。"),
            encoding="utf-8",
        )
        self.assertEqual(0, _run_cli(self.root, "project", "--feature", fid, env=self.env)[0])
        c_chk, r_chk, raw_chk = _run_cli(self.root, "check", "--feature", fid, env=self.env)
        self.assertEqual((0, True), (c_chk, r_chk.get("ok")), raw_chk)

        c_nxt, nxt, raw_nxt = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "review --prepare"), (c_nxt, nxt.get("stage"), nxt.get("next")), raw_nxt)

        # reader 不可用：必须带 --reason 明示停止；改稿后的过期前报不得沿用，也不得降级成 unreviewed
        self.assertEqual(1, _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "unavailable", env=self.env)[0])
        c_un, r_un, raw_un = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "unavailable", "--reason", "宿主无独立子代理工具", env=self.env)
        self.assertEqual((0, "blocked", "rereview_pending"), (c_un, r_un.get("status"), r_un.get("result")), raw_un)
        self.assertIn("textKey 已变更", r_un.get("reason", ""), r_un)
        self.assertIn("审查结论：`rereview_pending`", story_file.read_text(encoding="utf-8"))
        self.assertEqual(first_report, (self.root / p1["report"]).read_bytes(), "前报原件被改写")
        kinds = [r.get("kind") for r in json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8")).get("reviews", [])]
        self.assertNotIn("story_unreviewed", kinds, "改稿后缺读者被降级成未审披露")
        c_rc, rc, raw_rc = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, False, None), (c_rc, rc.get("deliverable"), rc.get("story_review")), raw_rc)
        self.assertEqual(1, _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[0])
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])

        # Bare prepare without --mode MUST default to continue with previous_report
        c_p2, p2, raw2 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual((0, False, "continue", p1["report"]), (c_p2, p2.get("reused"), p2.get("mode"), p2.get("previous_report")), raw2)
        self.assertNotEqual(p1["textKey"], p2["textKey"])
        t2 = (self.root / p2["task"]).read_text(encoding="utf-8")
        self.assertIn("正文/依据变更后全文复核（`continue`）", t2)
        self.assertIn(p1["report"], t2)

        # 恢复只采当前身份：前轮派单已被新派单取代，旧任务的回件不能补签；拿旧身份（前报 content_key）的回件来充数也被拒
        c_old, _, raw_old = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p1["task"],
            "--completion", json.dumps({"invocation": "inv-f3-old-task", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": Path(p1["report"]).name, "sha256": "0" * 64, "blocker_count": 0}),
            "--executor", "offline-s04-story-reader", env=self.env,
        )
        self.assertEqual(1, c_old, raw_old)
        self.assertEqual(first_report, (self.root / p1["report"]).read_bytes(), "前报原件被改写")
        c_stale, _, raw_stale = self._receive_story_review(
            fid, p2, invocation="inv-f3-stale", content_key_override=p1["contentKey"],
            extra_body="- 已逐项核销前报 reply.md 并复核修改后全文。",
        )
        self.assertEqual(1, c_stale, raw_stale)

        c_r2, r2, raw_r2 = self._receive_story_review(
            fid, p2, invocation="inv-f3-r2",
            extra_body="- 已逐项核销前报 reply.md 并复核修改后全文。",
        )
        self.assertEqual((0, "pass"), (c_r2, r2.get("conclusion")), raw_r2)

        # 合法获新回件后照常继续：登记与交付门认的都是当前这一版
        c_reg, reg, raw_reg = _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)
        self.assertEqual((0, "pass", p2["report"]), (c_reg, reg["story"]["review"]["status"], reg["story"]["review"]["report"]), raw_reg)
        c_del, del_out, raw_del = _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)
        self.assertEqual((0, True, True), (c_del, del_out.get("deliverable"), del_out.get("registration_current")), raw_del)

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

        # Full story review + both initial figure reviews (also verify R2/R3 instructions)
        _, p_sr, _ = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        sr_task_txt = (self.root / p_sr["task"]).read_text(encoding="utf-8")
        self.assertIn("禁止读完全篇后用第 5–10 章或附录替第 2–4 章补答充当“当章读清”", sr_task_txt)
        self.assertIn("不得只凭源码断定普通渲染清楚", sr_task_txt)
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
        self.assertEqual(("S4", "publish --register"), (_run_cli(self.root, "next", "--feature", fid, env=self.env)[1]["stage"], _run_cli(self.root, "next", "--feature", fid, env=self.env)[1]["next"]))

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

        # R4 live check: S6 `next --delivery implement` card uses `--phase <phase>` without hardcoded `--phase spec`
        c_s6, n_s6, raw_s6 = _run_cli(self.root, "next", "--delivery", "implement", "--feature", fid, env=self.env)
        self.assertEqual((0, "S6"), (c_s6, n_s6.get("stage")), raw_s6)
        s6_card = n_s6["card"]
        self.assertIn("--phase <phase>", s6_card)
        self.assertNotIn("--phase spec", s6_card)

        # 4) Same identity A receives fail -> MUST NOT fall back to older A pass across all three entries
        send_fig(fig1, "inv-f4-fig1-a-fail", conclusion="fail", blocker_count=1, force_new=True)
        c_n4, n4, raw_n4 = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", f"review --prepare --figure {fig1}"), (c_n4, n4.get("stage"), n4.get("next")), raw_n4)
        c_chk4, rc4, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, False), (c_chk4, rc4.get("deliverable")), rc4)
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])

        # 5) R2/R3 text alignment across story-write.md & story-reader-rules.yaml
        sw_txt = (DEV_EXT / "base" / "skills" / "story" / "phases" / "story-write.md").read_text(encoding="utf-8")
        rules_txt = (DEV_EXT / "base" / "rules" / "story-reader-rules.yaml").read_text(encoding="utf-8")
        self.assertIn("**须**依", sw_txt)
        self.assertIn("不得仅凭 Mermaid 源码断定普通渲染排布清晰", rules_txt)
        self.assertIn("禁止用第 5–10 章或附录替第 2–4 章补答", rules_txt)
        self.assertNotIn("corrections.json", rules_txt)


if __name__ == "__main__":
    unittest.main()
