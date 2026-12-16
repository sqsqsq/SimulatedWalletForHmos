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
            "--receipt", json.dumps({
                "status": "ok",
                "report_path": Path(prep["report"]).name,
                "sha256": sha,
                "blocker_count": blocker_count,
                "notes": "padded-" + ("x" * 240),
            }),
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

        # S04: 登记后不弹出 delivery-target 菜单，直接经 S6 分流；--delivery 已退场被拒，远端归档由用户主动调用 publish --archive
        self.assertEqual(1, _run_cli(self.root, "next", "--delivery", "submit", "--feature", fid, env=self.env)[0])
        c_dlv_nxt, dlv_nxt, raw_dlv_nxt = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S6"), (c_dlv_nxt, dlv_nxt.get("stage")), raw_dlv_nxt)
        self.assertIs(True, dlv_nxt.get("work_remaining"), raw_dlv_nxt)
        self.assertNotEqual("delivery-target", dlv_nxt.get("question"))
        self.assertIn("/story init 发起本单开发。", dlv_nxt.get("card", ""))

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
        self.assertIn("禁止先看第 5–10 章或用后文替第 2–4 章补答", sr_task_txt)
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

        # 3b) R6：--new --mode replace 建新未收件任务 -> 立刻阻断 review --check / deliver / register，且报告未落盘前 next/status 给原任务核实指引而非必败 receive
        c_repl, p_repl, raw_repl = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--new", "--mode", "replace", env=self.env)
        self.assertEqual((0, False), (c_repl, p_repl.get("reused")), raw_repl)
        st_repl = _run_cli(self.root, "status", "--feature", fid, env=self.env)[1]
        nx_repl = _run_cli(self.root, "next", "--feature", fid, env=self.env)[1]
        self.assertEqual(("S4", "review --prepare", p_repl["task"], False), (st_repl.get("stage"), st_repl.get("next"), st_repl.get("review_task"), st_repl.get("report_receivable")), st_repl)
        self.assertEqual(("S4", "review --prepare", p_repl["task"], False), (nx_repl.get("stage"), nx_repl.get("next"), nx_repl.get("review_task"), nx_repl.get("report_receivable")), nx_repl)
        self.assertFalse(_run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[1].get("deliverable"))
        self.assertFalse(_run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[1].get("deliverable"))
        self.assertEqual(1, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])
        self.assertEqual(0, self._receive_story_review(fid, p_repl, invocation="inv-f4-sr-repl", extra_body="- 已逐项核销前报，通过。") [0])
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])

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
        self.assertEqual(("S3", "review --receive"), (st_pend_bp.get("stage"), st_pend_bp.get("next")), st_pend_bp)
        self.assertEqual(("S3", "review --receive"), (nxt_pend_bp.get("stage"), nxt_pend_bp.get("next")), nxt_pend_bp)
        self.assertEqual((1, 1, False), (c_rchk_bp, c_pub_bp, del_pend_bp.get("deliverable")), del_pend_bp)
        self.assertNotEqual(0, p_kt_pend.returncode, p_kt_pend.stdout + p_kt_pend.stderr)

        bp_indep_rep = self.root / bp_p["reply"]
        bp_indep_rep.parent.mkdir(parents=True, exist_ok=True)
        bp_indep_items = [{**it, "disposition": "answered_with_evidence"} for it in bp_indep.get("review_summary", {}).get("questioning", {}).get("items", [])]
        bp_indep_rep.write_text(json.dumps({"items": bp_indep_items}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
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
        self.assertEqual((0, True, True), (_run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[0],
                                          _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[1].get("deliverable"),
                                          _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[1].get("blueprint_reused")))
        self.assertEqual((0, True, True), (_run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0],
                                          _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[1].get("ok"),
                                          _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[1].get("idempotent")))
        self.assertEqual((0, True, True), (_run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[0],
                                          _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[1].get("deliverable"),
                                          _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[1].get("registration_current")))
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

        # R6 continuation under reused r7: change ONLY fig1 CSS -> prepare/receive fig1 -> review --check -> publish --register -> idempotent re-register (fig2 & story untouched)
        dep_css.write_text("rect { fill: #e0f2fe; stroke: #0284c7; }\n", encoding="utf-8")
        self.assertEqual(("S4", f"review --prepare --figure {fig1}"), (_run_cli(self.root, "next", "--feature", fid, env=self.env)[1].get("stage"), _run_cli(self.root, "next", "--feature", fid, env=self.env)[1].get("next")))
        self.assertTrue(_run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--figure", fig2, "--creator", "svg-maker", env=self.env)[1].get("reused"))
        send_fig(fig1, "inv-f4-fig1-r7")
        rc_r7_fig = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)[1]
        self.assertEqual((True, True), (rc_r7_fig.get("deliverable"), rc_r7_fig.get("blueprint_reused")), rc_r7_fig)
        c_pub_r7, pub_r7, raw_pub_r7 = _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)
        self.assertEqual((0, True, False), (c_pub_r7, pub_r7.get("ok"), pub_r7.get("idempotent")), raw_pub_r7)
        c_pub_r7_2, pub_r7_2, raw_pub_r7_2 = _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)
        self.assertEqual((0, True, True), (c_pub_r7_2, pub_r7_2.get("ok"), pub_r7_2.get("idempotent")), raw_pub_r7_2)
        self.assertEqual("S6", _run_cli(self.root, "status", "--feature", fid, env=self.env)[1].get("stage"))
        self.assertEqual((0, True, True), (_run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[0],
                                          _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[1].get("deliverable"),
                                          _run_cli(self.root, "check", "--deliver", "--feature", fid, env=self.env)[1].get("registration_current")))

        # S04: 本地单已登记后直接经 S6 分流；--delivery 已退场；无候选时裸 dispatch 不填默认六阶段且零写，给显式动作与结果后才出 --prepare-scope
        self.assertEqual(1, _run_cli(self.root, "next", "--delivery", "implement", "--feature", fid, env=self.env)[0])
        self.assertEqual(1, _run_cli(self.root, "next", "--delivery", "submit", "--feature", fid, env=self.env)[0])
        self.assertEqual(1, _run_cli(self.root, "next", "--delivery", "spec_plan", "--feature", fid, env=self.env)[0])
        c_sp, n_sp, raw_sp = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S6"), (c_sp, n_sp.get("stage")), raw_sp)
        self.assertNotIn("delivery-target", str(n_sp))
        self.assertEqual("prepare-scope-input", n_sp.get("next"), raw_sp)
        c_bare, r_bare, raw_bare = _run_cli(self.root, "dispatch", "--feature", cu_fid, "--story-feature", fid, "--prepare-only", env=self.env)
        self.assertEqual((1, True), (c_bare, r_bare.get("needs_decision")), raw_bare)
        self.assertIsNone(r_bare.get("next_public_command"))
        c_dsp, r_dsp, raw_dsp = _run_cli(
            self.root, "dispatch", "--feature", cu_fid, "--story-feature", fid,
            "--requested-phases", "spec,plan,coding", "--requested-results", "日限额校验生效",
            "--prepare-only", env=self.env,
        )
        self.assertEqual(0, c_dsp, raw_dsp)
        prep_cmd = r_dsp.get("next_public_command", "")
        self.assertIn("framework/harness/scripts/goal-mode-entry.ts", prep_cmd)
        self.assertIn("--prepare-scope", prep_cmd)
        self.assertIn("--completion-target feature", prep_cmd)
        self.assertIn("--requested-phases spec,plan,coding", prep_cmd)
        self.assertIn("--requested-results", prep_cmd)
        self.assertNotIn("--freeze-scope", prep_cmd)

        # 4) R6 无死循环动作恢复：
        #    4a) 单图 fail -> next 给可运行命令 `next` + edit_target（带 failed_report 与修订指引，不再把非 CLI 命令写进 next 槽），
        #        普通重入 --prepare 仍保原件返回 reused=true，改图后 next 仅重派受影响图，收件 pass 后重登恢复 S5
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

        # Fix SVG -> next routes cleanly back to `review --prepare --figure fig1`, receive pass -> register -> S5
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

        # 4b) 待收件 story_review 期间正文改动 -> 旧任务保留原件，普通 prepare 拒静默覆盖并提示核实原调用；显式 CLI --new 撤回才可开新轮
        c_pend_sr, p_pend_sr, raw_pend_sr = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--new", "--mode", "replace", env=self.env)
        self.assertEqual((0, False), (c_pend_sr, p_pend_sr.get("reused")), raw_pend_sr)
        old_task_path = self.root / p_pend_sr["task"]
        old_task_sha = _sha256_bytes(old_task_path.read_bytes())
        story_before = story_file.read_text(encoding="utf-8")
        self.assertIn("保障资金安全", story_before)
        story_cur = story_before.replace("保障资金安全", "保护用户资金与限额安全")
        story_file.write_text(story_cur, encoding="utf-8")
        c_edited_nxt, edited_nxt, raw_edited_nxt = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "review --prepare"), (c_edited_nxt, edited_nxt.get("stage"), edited_nxt.get("next")), raw_edited_nxt)
        c_edited_st, edited_st, _ = _run_cli(self.root, "status", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "review --prepare"), (c_edited_st, edited_st.get("stage"), edited_st.get("next")), edited_st)
        c_chk_edited, r_chk_edited, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, False), (c_chk_edited, r_chk_edited.get("deliverable")), r_chk_edited)
        self.assertIsNone(r_chk_edited.get("pending_story_review"))
        self.assertEqual(0, _run_cli(self.root, "project", "--feature", fid, env=self.env)[0])
        c_plain_blocked, _, raw_plain_blocked = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(1, c_plain_blocked, raw_plain_blocked)
        self.assertIn(p_pend_sr["task"], raw_plain_blocked)
        self.assertEqual(old_task_sha, _sha256_bytes(old_task_path.read_bytes()), "普通 prepare 拒覆盖期间旧待收任务原件必须完整保留")
        c_new_sr, p_new_sr, raw_new_sr = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", p_pend_sr["task"], "--completion", json.dumps({"invocation": "inv-f4-wd-sr", "state": "cancelled"}),
            "--reason", "正文已变更且旧任务中止", env=self.env,
        )
        self.assertEqual((0, False), (c_new_sr, p_new_sr.get("reused")), raw_new_sr)
        self.assertNotEqual(p_pend_sr["task"], p_new_sr["task"])
        self.assertEqual(old_task_sha, _sha256_bytes(old_task_path.read_bytes()), "显式 --new 撤回后旧待收任务原件必须完整保留")

        # 未登记新改稿时 dispatch 拒入施工；重登后 next 直接进 S6（不再弹窗选 pause/delivery-target）
        self.assertEqual(1, _run_cli(self.root, "dispatch", "--feature", cu_fid, "--story-feature", fid, env=self.env)[0])
        self.assertEqual(0, self._receive_story_review(fid, p_new_sr, invocation="inv-f4-sr-recheck")[0])
        send_fig(fig1, "inv-f4-fig1-recheck")
        send_fig(fig2, "inv-f4-fig2-recheck")
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])
        c_inval, n_inval, raw_inval = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S6"), (c_inval, n_inval.get("stage")), raw_inval)
        c_dsp_after, _, raw_dsp_after = _run_cli(
            self.root, "dispatch", "--feature", cu_fid, "--story-feature", fid,
            "--requested-phases", "spec,plan,coding", "--requested-results", "spec.md", "--requested-results", "contracts.yaml",
            "--prepare-only", env=self.env,
        )
        self.assertEqual(0, c_dsp_after, raw_dsp_after)

        # R1：无 --provider 派单不放开通配；改 --provider 复用同轮；质询期间工作稿变更时首收/幂等重收/next/文本四处一致路由到 review --prepare
        bp_r1_draft = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp_r1_draft["updated_at"] = "2026-12-13T01:00:00Z"
        bp_file.write_text(yaml.safe_dump(bp_r1_draft, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_r1_p1, r1_p1, raw_r1_p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", env=self.env)
        self.assertEqual((0, "independent-reviewer"), (c_r1_p1, r1_p1.get("provider")), raw_r1_p1)
        c_r1_p2, r1_p2, raw_r1_p2 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--provider", "other-provider", env=self.env)
        self.assertEqual((0, True, r1_p1["task"]), (c_r1_p2, r1_p2.get("reused"), r1_p2.get("task")), raw_r1_p2)
        r1_rep = self.root / r1_p1["reply"]
        r1_rep.parent.mkdir(parents=True, exist_ok=True)
        r1_items = [{**it, "disposition": "answered_with_evidence"} for it in bp_r1_draft.get("review_summary", {}).get("questioning", {}).get("items", [])]
        r1_rep.write_text(json.dumps({"items": r1_items}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        r1_rec = json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha256_bytes(r1_rep.read_bytes()), "blocker_count": 0})
        self.assertEqual(1, _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r1_p1["task"],
            "--completion", json.dumps({"invocation": "inv-r1-wrong", "state": "completed"}),
            "--receipt", r1_rec, "--provider", "wrong-prov", env=self.env,
        )[0])
        bp_r1_draft["updated_at"] = "2026-12-13T02:00:00Z"
        bp_file.write_text(yaml.safe_dump(bp_r1_draft, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_r1_rx1, r1_rx1, raw_r1_rx1 = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r1_p1["task"],
            "--completion", json.dumps({"invocation": "inv-r1-draft-edit", "state": "completed"}),
            "--receipt", r1_rec, "--provider", "independent-reviewer", env=self.env,
        )
        self.assertEqual((0, False, "prepare"), (c_r1_rx1, r1_rx1.get("admissible"), r1_rx1.get("next_action")), raw_r1_rx1)
        self.assertIn("review --feature", r1_rx1.get("next_command", ""))
        self.assertIn("--prepare", r1_rx1.get("next_command", ""))
        c_r1_rx2, r1_rx2, raw_r1_rx2 = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r1_p1["task"],
            "--completion", json.dumps({"invocation": "inv-r1-draft-edit", "state": "completed"}),
            "--receipt", r1_rec, "--provider", "independent-reviewer", env=self.env,
        )
        self.assertEqual((0, True, False, "prepare"), (c_r1_rx2, r1_rx2.get("idempotent"), r1_rx2.get("admissible"), r1_rx2.get("next_action")), raw_r1_rx2)
        self.assertEqual(("S3", "review --prepare"), (_run_cli(self.root, "next", "--feature", fid, env=self.env)[1].get("stage"), _run_cli(self.root, "next", "--feature", fid, env=self.env)[1].get("next")))
        txt_rx = subprocess.run(
            ["node", str(CLI), "review", "--feature", fid, "--receive", "--task", r1_p1["task"],
             "--completion", json.dumps({"invocation": "inv-r1-draft-edit", "state": "completed"}), "--receipt", r1_rec, "--provider", "independent-reviewer", "--project-root", str(self.root)],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", env=self.env, timeout=120,
        )
        self.assertEqual(0, txt_rx.returncode, txt_rx.stderr)
        self.assertIn("admissible=false", txt_rx.stdout)
        self.assertIn("next_action=prepare", txt_rx.stdout)
        self.assertIn("--prepare", txt_rx.stdout)

        # 5) 行为对照：双判据说明与盲审约束存在于对应规则与阶段指导（不锁死单字排版）
        sw_txt = (DEV_EXT / "base" / "skills" / "story" / "phases" / "story-write.md").read_text(encoding="utf-8")
        rules_txt = (DEV_EXT / "base" / "rules" / "story-reader-rules.yaml").read_text(encoding="utf-8")
        self.assertIn("enhance_figures", sw_txt)
        self.assertIn("enhance_figures", rules_txt)
        self.assertIn("2–4 章", rules_txt)
        self.assertNotIn("corrections.json", rules_txt)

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
            "r7_reuse_review_check": rc_r7_fig,
        })
        _export_b01r2("r6-recovery-flow.json", {
            "feature": fid,
            "failed_figure_next": n4,
            "failed_figure_prepare_reused": re_fail,
            "fixed_figure_next": fixed_nxt,
            "stale_pending_story_edited_next": edited_nxt,
            "stale_pending_story_check": r_chk_edited,
            "reprepared_story_task": p_new_sr["task"],
            "preserved_old_task": p_pend_sr["task"],
        })

    def test_r2_r8_r9_work_remaining_blind_task_and_review_guards(self) -> None:
        fid = "LOCAL-R2-R9"
        feat = self._prepare_authored_story(fid, system=False, with_figure_diagram=True)
        fig1 = sorted((feat / "AR" / "story-src" / "figures").glob("*.mmd"))[0].stem
        review_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "review.mjs").resolve().as_uri()
        driver_uri = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "next-driver.mjs").resolve().as_uri()

        # 1) R2 + R9 before pending review: action -> work_remaining=True
        c_s0, s0, raw_s0 = _run_cli(self.root, "status", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "action", True), (c_s0, s0.get("stage"), s0.get("outcome"), s0.get("work_remaining")), raw_s0)

        # 2) R8 + R9: prepare story_review -> concrete receive_command & blind task without Ch5+ figure/knowledge leaks
        c_p1, p1, raw_p1 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual(0, c_p1, raw_p1)
        self.assertIn(p1["task"], p1.get("receive_command", ""))
        self.assertIn("--executor", p1.get("receive_command", ""))
        self.assertNotIn("<任务md路径>", p1.get("receive_command", ""))

        task_txt = (self.root / p1["task"]).read_text(encoding="utf-8")
        for leaked in (fig1, "svg=present", "svg=absent", "facts:wallet-facts.md", "wallet-facts.md"):
            self.assertNotIn(leaked, task_txt)
        self.assertIn("doc/extensions/devops/knowledge/manifest.yaml", task_txt)

        # S4 pending story_review BEFORE report exists -> status & next do NOT emit doomed `review --receive`; they report review_task + report_receivable=False + invocation_check_guidance
        c_sp, st_p, raw_sp = _run_cli(self.root, "status", "--feature", fid, env=self.env)
        c_np, nx_p, raw_np = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "action", True, "review --prepare", p1["task"], False, "missing"),
                         (c_sp, st_p.get("stage"), st_p.get("outcome"), st_p.get("work_remaining"), st_p.get("next"), st_p.get("review_task"), st_p.get("report_receivable"), st_p.get("report_status")), raw_sp)
        self.assertEqual((0, "S4", "action", True, "review --prepare", p1["task"], False, "missing"),
                         (c_np, nx_p.get("stage"), nx_p.get("outcome"), nx_p.get("work_remaining"), nx_p.get("next"), nx_p.get("review_task"), nx_p.get("report_receivable"), nx_p.get("report_status")), raw_np)
        self.assertIn(p1["task"], nx_p.get("card", ""))
        self.assertTrue(nx_p.get("invocation_check_guidance"), raw_np)

        # Row 4 guard: cannot fall back to --reader unavailable while a pending story_review exists
        c_unav, unav_res, raw_unav = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--target", "story", "--reader", "unavailable", "--reason", "try fallback", env=self.env)
        self.assertEqual((0, "blocked", "rereview_pending"), (c_unav, unav_res.get("status"), unav_res.get("result")), raw_unav)

        # 3) R9 + R7: --new without withdrawal args blocks cleanly when an active unreceived round exists
        c_new_blk, _, raw_new_blk = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", "--new", env=self.env)
        self.assertEqual(1, c_new_blk, raw_new_blk)
        self.assertIn(f"--feature {fid}", raw_new_blk)
        self.assertIn("--new --task", raw_new_blk)
        self.assertNotIn("review --receive", raw_new_blk)

        # 3b) R7: partial Ch1 first-answer without `conclusion` MUST NOT be treated as receivable/complete,
        #     ordinary prepare reuses without touching disk, status/next still do NOT issue doomed `review --receive`!
        rep1 = self.root / p1["report"]
        rep1.parent.mkdir(parents=True, exist_ok=True)
        partial_text = f"content_key: {p1['contentKey']}\n\n## 第一章首答\n只看到了新增余额卡片，尚未写完通篇结论。\n"
        rep1.write_text(partial_text, encoding="utf-8")
        c_re_partial, p_re_partial, raw_re_partial = _run_cli(self.root, "review", "--feature", fid, "--prepare", env=self.env)
        self.assertEqual((0, True, p1["task"], False, "first_answer_only"),
                         (c_re_partial, p_re_partial.get("reused"), p_re_partial.get("task"), p_re_partial.get("report_receivable"), p_re_partial.get("report_status")), raw_re_partial)
        self.assertEqual(partial_text, rep1.read_text(encoding="utf-8"))
        c_np_part, nx_part, raw_np_part = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "review --prepare", False, "first_answer_only"),
                         (c_np_part, nx_part.get("stage"), nx_part.get("next"), nx_part.get("report_receivable"), nx_part.get("report_status")), raw_np_part)
        c_rx_partial, _, raw_rx_partial = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p1["task"],
            "--completion", json.dumps({"invocation": "inv-r9-partial", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep1.name, "sha256": _sha256_bytes(rep1.read_bytes()), "blocker_count": 0}),
            "--executor", "reader-partial", env=self.env,
        )
        self.assertEqual(1, c_rx_partial, raw_rx_partial)

        # Now write a complete receivable fail report on disk -> status & next flip to `review --receive` with concrete command, AND explicit CLI --prepare --new refuses!
        rep1.write_text(f"content_key: {p1['contentKey']}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答\n发现阻塞项。\n", encoding="utf-8")
        sha1 = _sha256_bytes(rep1.read_bytes())
        c_sp_rdy, st_rdy, raw_sp_rdy = _run_cli(self.root, "status", "--feature", fid, env=self.env)
        c_np_rdy, nx_rdy, raw_np_rdy = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "action", True, "review --receive", p1["task"], True),
                         (c_sp_rdy, st_rdy.get("stage"), st_rdy.get("outcome"), st_rdy.get("work_remaining"), st_rdy.get("next"), st_rdy.get("review_task"), st_rdy.get("report_receivable")), raw_sp_rdy)
        self.assertEqual((0, "S4", "action", True, "review --receive", p1["task"], True),
                         (c_np_rdy, nx_rdy.get("stage"), nx_rdy.get("outcome"), nx_rdy.get("work_remaining"), nx_rdy.get("next"), nx_rdy.get("review_task"), nx_rdy.get("report_receivable")), raw_np_rdy)
        for cmd_val in (st_rdy.get("next_public_command", ""), nx_rdy.get("next_public_command", ""), nx_rdy.get("card", "")):
            self.assertIn(p1["task"], cmd_val)
            self.assertIn("--executor", cmd_val)
            self.assertNotIn("<任务md路径>", cmd_val)

        c_wd_cli_blk, _, raw_wd_cli_blk = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", p1["task"], "--completion", json.dumps({"invocation": "wd-1", "state": "cancelled"}),
            "--reason", "aborted", env=self.env,
        )
        self.assertEqual(1, c_wd_cli_blk, raw_wd_cli_blk)
        self.assertIn("存在可收件的待收任务", raw_wd_cli_blk)
        self.assertIn("禁止用 --new 跳过收件", raw_wd_cli_blk)

        c_no_exec, _, raw_no_exec = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", p1["task"],
            "--completion", json.dumps({"invocation": "inv-r9-noexec", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep1.name, "sha256": sha1, "blocker_count": 1}),
            env=self.env,
        )
        self.assertEqual(1, c_no_exec, raw_no_exec)
        self.assertIn("--executor", raw_no_exec)

        # Receive r1 fail cleanly with --executor, edit story slightly to prepare r2 (write Ch1 partial only, no conclusion), then verify real CLI --new withdrawal without --target story
        c_r1, _, raw_r1 = self._receive_story_review(fid, p1, invocation="inv-r9-r1", conclusion="fail", blocker_count=1, executor="reader-r9-1")
        self.assertEqual(0, c_r1, raw_r1)
        story_p = feat / "AR" / "story.md"
        story_p.write_text(story_p.read_text(encoding="utf-8").replace("超出日限额时拒绝支付并展示具体差额。", "超出日限额时拒绝支付并展示差额与恢复提示。"), encoding="utf-8")
        c_p2, p2, raw_p2 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--reader", "task", env=self.env)
        self.assertEqual((0, False, p1["report"]), (c_p2, p2.get("reused"), p2.get("previous_report")), raw_p2)
        rep2 = self.root / p2["report"]
        rep2.parent.mkdir(parents=True, exist_ok=True)
        partial2 = "## 第一章首答\n未及完成即取消，保留首答原文件。\n"
        rep2.write_text(partial2, encoding="utf-8")

        # Edit story while r2 has only Ch1 first-answer -> stale_pending_story_review blocks plain prepare and preserves partial2!
        story_p.write_text(story_p.read_text(encoding="utf-8").replace("展示差额与恢复提示。", "展示差额与清晰恢复指引。"), encoding="utf-8")
        c_chk_st, chk_st, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, False, p2["task"]), (c_chk_st, chk_st.get("deliverable"), chk_st.get("stale_pending_story_review", {}).get("task")), chk_st)
        c_plain_chg, _, raw_plain_chg = _run_cli(self.root, "review", "--feature", fid, "--prepare", env=self.env)
        self.assertEqual(1, c_plain_chg, raw_plain_chg)
        self.assertIn(p2["task"], raw_plain_chg)
        self.assertEqual(partial2, rep2.read_text(encoding="utf-8"))

        # Withdrawal args without --new rejected; explicit CLI --prepare --new (WITHOUT --target story) withdraws r2 cleanly, keeps partial2 + p1 fail, and blocks reusing wd invocation in receive!
        c_no_new, _, raw_no_new = _run_cli(
            self.root, "review", "--feature", fid, "--prepare",
            "--task", p2["task"], "--completion", json.dumps({"invocation": "wd-r2-bad", "state": "cancelled"}),
            "--reason", "missing --new", env=self.env,
        )
        self.assertEqual(1, c_no_new, raw_no_new)
        self.assertIn("--new", raw_no_new)
        c_wd_ok, r3, raw_wd_ok = _run_cli(
            self.root, "review", "--feature", fid, "--prepare", "--new",
            "--task", p2["task"], "--completion", json.dumps({"invocation": "wd-r2-ok", "state": "cancelled"}),
            "--reason", "reader cancelled after ch1 first-answer", env=self.env,
        )
        self.assertEqual((0, False, p1["report"]), (c_wd_ok, r3.get("reused"), r3.get("previous_report")), raw_wd_ok)
        self.assertEqual(partial2, rep2.read_text(encoding="utf-8"), "撤回后原部分首答报告不得被覆盖")
        c_r3_reused, r3_reused, raw_r3_reused = _run_cli(self.root, "review", "--feature", fid, "--prepare", env=self.env)
        self.assertEqual((0, True, r3["task"], p1["report"]), (c_r3_reused, r3_reused.get("reused"), r3_reused.get("task"), r3_reused.get("previous_report")), raw_r3_reused)
        st_after_wd = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        r1_rec = next(r for r in st_after_wd["reviews"] if r.get("task") == p1["task"])
        r2_rec = next(r for r in st_after_wd["reviews"] if r.get("task") == p2["task"])
        self.assertEqual("fail", r1_rec.get("received", {}).get("conclusion"), "先前的实质 fail 不得被擦除")
        self.assertFalse(bool(r1_rec.get("superseded")))
        self.assertEqual("withdrawn", r2_rec.get("disposition"))
        # Process-invalid fail (blocker_count=0) CAN be invalidated with --reason preserving original fail report, while NOT turning into pass or replacing p1 as previous_report
        rep3 = self.root / r3["report"]
        rep3.parent.mkdir(parents=True, exist_ok=True)
        rep3_proc_fail = f"content_key: {r3['contentKey']}\nconclusion: fail\nenhance_figures: none\n\n## 第一章首答\n因提前看到第五章，过程失效无实质稿件阻断。\n"
        rep3.write_text(rep3_proc_fail, encoding="utf-8")
        # Reusing wd-r2-ok invocation in receiveStoryReview MUST fail (R7)
        c_dup_inv, _, raw_dup_inv = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r3["task"],
            "--completion", json.dumps({"invocation": "wd-r2-ok", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep3.name, "sha256": _sha256_bytes(rep3.read_bytes()), "blocker_count": 0}),
            "--executor", "reader-r9-dup", env=self.env,
        )
        self.assertEqual(1, c_dup_inv, raw_dup_inv)
        self.assertIn("wd-r2-ok", raw_dup_inv)
        # Substantive fail (blocker_count=1) with --reason MUST be rejected
        c_sub_inv, _, raw_sub_inv = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r3["task"],
            "--completion", json.dumps({"invocation": "inv-r9-r3-proc", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep3.name, "sha256": _sha256_bytes(rep3.read_bytes()), "blocker_count": 1}),
            "--executor", "reader-r9-proc", "--reason", "不得用 reason 抹掉实质否决", env=self.env,
        )
        self.assertEqual(1, c_sub_inv, raw_sub_inv)
        # Process-invalid fail (blocker_count=0) with --reason succeeds, keeps original conclusion=fail & report untouched, stays blocked, and next round keeps p1 as previous_report!
        c_proc_inv, r_proc_inv, raw_proc_inv = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", r3["task"],
            "--completion", json.dumps({"invocation": "inv-r9-r3-proc", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep3.name, "sha256": _sha256_bytes(rep3.read_bytes()), "blocker_count": 0}),
            "--executor", "reader-r9-proc", "--reason", "提前读到后章导致首读过程失效（无实质否决）", env=self.env,
        )
        self.assertEqual((0, True, "fail"), (c_proc_inv, r_proc_inv.get("invalidated"), r_proc_inv.get("conclusion")), raw_proc_inv)
        self.assertEqual(rep3_proc_fail, rep3.read_text(encoding="utf-8"))
        c_chk_proc, chk_proc, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, False), (c_chk_proc, chk_proc.get("deliverable")), chk_proc)
        c_r4, r4, raw_r4 = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--creator", "story-author-r4", env=self.env)
        self.assertEqual((0, False, p1["report"]), (c_r4, r4.get("reused"), r4.get("previous_report")), raw_r4)
        # S03 Rev14: reader task Ch2-4 does not demand later-chapter clarification and includes process-invalid blocker_count=0 rule
        r4_task_txt = (self.root / r4["task"]).read_text(encoding="utf-8")
        self.assertNotIn("当章明文 / 合理推断 / 后续章节才澄清", r4_task_txt)
        self.assertIn("blocker_count=0", r4_task_txt)
        # S03 Rev14: prepare reuse on non-receivable pending story review must NOT emit receive_command
        c_r4_re, r4_re, raw_r4_re = _run_cli(self.root, "review", "--feature", fid, "--prepare", env=self.env)
        self.assertEqual((0, True, False), (c_r4_re, r4_re.get("reused"), r4_re.get("report_receivable")), raw_r4_re)
        self.assertNotIn("receive_command", r4_re, f"未取得可收终稿时 prepare 复用不得返回 receive_command：{r4_re}")
        self.assertIn(f"--feature {fid}", r4_re.get("invocation_check_guidance", ""))
        self.assertNotIn('"state":"cancelled"', r4_re.get("invocation_check_guidance", ""))
        # S03 Rev14: S4 next card while pending story review is not receivable must be single-action (no write-10-ch / register / unreviewed exemption / hardcoded cancelled)
        c_nx_r4, nx_r4, raw_nx_r4 = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", False), (c_nx_r4, nx_r4.get("stage"), nx_r4.get("report_receivable")), raw_nx_r4)
        r4_card = nx_r4.get("card", "")
        for bad_tok in ("写全正文", "publish --register", "--reader unavailable", '"state":"cancelled"'):
            self.assertNotIn(bad_tok, r4_card, f"S4 待处置卡不得混入 {bad_tok}：\n{r4_card}")
        self.assertIn(f"--feature {fid}", r4_card)
        c_chk_pend, chk_pend, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
        self.assertEqual((0, False), (c_chk_pend, chk_pend.get("deliverable")), chk_pend)
        self.assertTrue(chk_pend.get("blocking_details") or chk_pend.get("missing_artifacts"), chk_pend)

        # S03 Rev14: full story review rejects creator === executor (same identity)
        c_same_id, _, raw_same_id = self._receive_story_review(fid, r4, invocation="inv-r9-r4-same", conclusion="pass", enhance_figures=fig1, executor="story-author-r4")
        self.assertEqual(1, c_same_id, f"全文审查同身份 creator===executor 必须拒收：{raw_same_id}")
        self.assertIn("独立隔离", raw_same_id)

        # R2 Rev15: 待收全文审查已有完整终稿但 task.md 被篡改 -> 前台 status/next 不得建议 doomed receive、receive 拒收、恢复原字节后可正常收件，且 --new 可显式撤回
        r4_rep_abs = self.root / r4["report"]
        r4_rep_abs.parent.mkdir(parents=True, exist_ok=True)
        r4_rep_abs.write_text(
            f"content_key: {r4['contentKey']}\nconclusion: pass\nenhance_figures: {fig1}\n\n## 第一章首答\n\n已核。\n\n## 通篇复核\n\n闭合。\n",
            encoding="utf-8",
        )
        r4_task_abs_pre = self.root / r4["task"]
        r4_task_orig_pre = r4_task_abs_pre.read_bytes()
        try:
            r4_task_abs_pre.write_bytes(r4_task_orig_pre + b"\n<!-- corrupted-task -->\n")
            c_st_t, st_t, raw_st_t = _run_cli(self.root, "status", "--feature", fid, env=self.env)
            c_nx_t, nx_t, raw_nx_t = _run_cli(self.root, "next", "--feature", fid, env=self.env)
            self.assertEqual((0, "S4", "review --prepare", False, "task_tampered_with_report"),
                             (c_st_t, st_t.get("stage"), st_t.get("next"), st_t.get("report_receivable"), st_t.get("report_status")), raw_st_t)
            self.assertEqual((0, "S4", "review --prepare", False, "task_tampered_with_report"),
                             (c_nx_t, nx_t.get("stage"), nx_t.get("next"), nx_t.get("report_receivable"), nx_t.get("report_status")), raw_nx_t)
            c_rx_t, _, raw_rx_t = self._receive_story_review(fid, r4, invocation="inv-r9-r4-tamp", conclusion="pass", enhance_figures=fig1, executor="reader-r9-tamp")
            self.assertEqual(1, c_rx_t, f"task.md 篡改时 receive 必须拒收：{raw_rx_t}")
            # 也验证 --new 在 task.md 损坏且终稿在盘时允许显式撤回重派（不卡死）
            c_wd_t, wd_t, raw_wd_t = _run_cli(
                self.root, "review", "--feature", fid, "--prepare", "--creator", "story-author-r4-wd", "--new",
                "--task", r4["task"],
                "--completion", json.dumps({"invocation": "inv-r9-r4-wd", "state": "aborted"}),
                "--reason", "task.md 原件损坏须撤回重派", env=self.env,
            )
            self.assertEqual((0, False), (c_wd_t, wd_t.get("reused")), raw_wd_t)
            r4 = wd_t
        finally:
            r4_task_abs_pre.write_bytes(r4_task_orig_pre)
        # 另验证恢复未受损原字节后 receive 放行（对新轮 r4 做一次篡改->恢复->收件闭环）
        r4_new_task = self.root / r4["task"]
        r4_new_orig = r4_new_task.read_bytes()
        r4_new_rep = self.root / r4["report"]
        r4_new_rep.parent.mkdir(parents=True, exist_ok=True)
        r4_new_rep.write_text(
            f"content_key: {r4['contentKey']}\nconclusion: pass\nenhance_figures: {fig1}\n\n## 第一章首答\n\n已核。\n\n## 通篇复核\n\n闭合。\n",
            encoding="utf-8",
        )
        r4_new_task.write_bytes(r4_new_orig + b"\n<!-- tmp-corrupt -->\n")
        self.assertEqual(False, _run_cli(self.root, "status", "--feature", fid, env=self.env)[1].get("report_receivable"))
        r4_new_task.write_bytes(r4_new_orig)
        self.assertEqual(True, _run_cli(self.root, "status", "--feature", fid, env=self.env)[1].get("report_receivable"))

        # 5) R9 pending figure_review next/status card: before report -> review --prepare --figure (report_receivable=False); after report -> review --receive (report_receivable=True)
        c_r4_rx, _, raw_r4_rx = self._receive_story_review(fid, r4, invocation="inv-r9-r4", conclusion="pass", enhance_figures=fig1, executor="reader-r9-2")
        self.assertEqual(0, c_r4_rx, raw_r4_rx)
        # S03 Rev14: tampering story_review task.md on same-key path invalidates checkStoryReview
        r4_task_abs = self.root / r4["task"]
        r4_task_orig = r4_task_abs.read_bytes()
        try:
            r4_task_abs.write_bytes(r4_task_orig + b"\n<!-- tamper -->\n")
            _, chk_st_tamp, _ = _run_cli(self.root, "review", "--check", "--feature", fid, env=self.env)
            self.assertFalse(chk_st_tamp.get("deliverable"), chk_st_tamp)
            self.assertIn("任务原件", str(chk_st_tamp.get("problems")))
        finally:
            r4_task_abs.write_bytes(r4_task_orig)
        figs_dir = feat / "AR" / "figures"
        figs_dir.mkdir(parents=True, exist_ok=True)
        (figs_dir / f"{fig1}.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><rect width="160" height="60"/></svg>', encoding="utf-8")
        c_fp, fp, raw_fp = _run_cli(self.root, "review", "--feature", fid, "--prepare", "--figure", fig1, "--creator", "svg-author", env=self.env)
        self.assertEqual(0, c_fp, raw_fp)
        c_sf0, st_f0, raw_sf0 = _run_cli(self.root, "status", "--feature", fid, env=self.env)
        c_nf0, nx_f0, raw_nf0 = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "action", True, f"review --prepare --figure {fig1}", fig1, fp["task"], False),
                         (c_sf0, st_f0.get("stage"), st_f0.get("outcome"), st_f0.get("work_remaining"), st_f0.get("next"), st_f0.get("figure_id"), st_f0.get("review_task"), st_f0.get("report_receivable")), raw_sf0)
        self.assertEqual((0, "S4", "action", True, f"review --prepare --figure {fig1}", fig1, fp["task"], False),
                         (c_nf0, nx_f0.get("stage"), nx_f0.get("outcome"), nx_f0.get("work_remaining"), nx_f0.get("next"), nx_f0.get("figure_id"), nx_f0.get("review_task"), nx_f0.get("report_receivable")), raw_nf0)
        fig_rep = self.root / fp["report"]
        fig_rep.parent.mkdir(parents=True, exist_ok=True)
        fig_rep.write_text(
            f"content_key: {fp['contentKey']}\nfigure_id: {fig1}\nconclusion: pass\n"
            f"visual_verification: rendered_view\nviewed_artifact: doc/features/{fid}/AR/figures/{fig1}.svg\n\n布局清晰。\n",
            encoding="utf-8",
        )
        c_sf, st_f, raw_sf = _run_cli(self.root, "status", "--feature", fid, env=self.env)
        c_nf, nx_f, raw_nf = _run_cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "S4", "action", True, "review --receive", fig1, fp["task"], True),
                         (c_sf, st_f.get("stage"), st_f.get("outcome"), st_f.get("work_remaining"), st_f.get("next"), st_f.get("figure_id"), st_f.get("review_task"), st_f.get("report_receivable")), raw_sf)
        self.assertEqual((0, "S4", "action", True, "review --receive", fig1, fp["task"], True),
                         (c_nf, nx_f.get("stage"), nx_f.get("outcome"), nx_f.get("work_remaining"), nx_f.get("next"), nx_f.get("figure_id"), nx_f.get("review_task"), nx_f.get("report_receivable")), raw_nf)
        for cmd_val in (st_f.get("next_public_command", ""), nx_f.get("next_public_command", ""), nx_f.get("card", "")):
            self.assertIn(fp["task"], cmd_val)
            self.assertIn("--executor", cmd_val)
            self.assertNotIn("<任务md路径>", cmd_val)

        # 6) R2 real wait (S2 pending_question via import + next) and blocked (S6 corrupt blueprint) -> work_remaining=True
        self.assertEqual(0, _run_cli(self.root, "next", "--feature", "LOCAL-WAIT", env=self.env)[0])
        wait_inbox = self.root / "doc" / "features" / "LOCAL-WAIT" / "inbox"
        (wait_inbox / "prd.md").write_text("# 限额需求\n\n说明。\n", encoding="utf-8")
        (wait_inbox / ".classify.json").write_text(json.dumps({"prd.md": "RR"}), encoding="utf-8")
        self.assertEqual(0, _run_cli(self.root, "import", "--feature", "LOCAL-WAIT", env=self.env)[0])
        design_fixture.write_gaps(self.root / "doc" / "features" / "LOCAL-WAIT" / "AR" / "story-src")
        c_w0, nx_w0, raw_w0 = _run_cli(self.root, "next", "--feature", "LOCAL-WAIT", env=self.env)
        self.assertEqual((0, "S2", "wait", True), (c_w0, nx_w0.get("stage"), nx_w0.get("outcome"), nx_w0.get("work_remaining")), raw_w0)
        c_sw0, st_w0, raw_sw0 = _run_cli(self.root, "status", "--feature", "LOCAL-WAIT", env=self.env)
        self.assertEqual((0, "S2", "wait", True), (c_sw0, st_w0.get("stage"), st_w0.get("outcome"), st_w0.get("work_remaining")), raw_sw0)

        # Complete figure_review & register -> S6 action (work_remaining=True), then S6 blocked -> work_remaining=True
        c_fr, _, raw_fr = _run_cli(
            self.root, "review", "--feature", fid, "--receive", "--task", fp["task"],
            "--completion", json.dumps({"invocation": "inv-r9-fig1", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": fig_rep.name, "sha256": _sha256_bytes(fig_rep.read_bytes()), "blocker_count": 0}),
            "--executor", "fig-reader-r9", env=self.env,
        )
        self.assertEqual(0, c_fr, raw_fr)
        # S03 Rev14: deleting an optional self-chosen SVG while its figure_review is pending must NOT drop the pending review
        # (Use a second figure if present, or verify pending figure_review on fig1 stays tracked even if SVG removed before withdrawal)
        self.assertEqual(0, _run_cli(self.root, "publish", "--register", "--feature", fid, env=self.env)[0])
        p_deliv_txt = subprocess.run(
            ["node", str(CLI), "check", "--deliver", "--feature", fid, "--project-root", str(self.root)],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, env=self.env,
        )
        self.assertEqual(0, p_deliv_txt.returncode, p_deliv_txt.stdout + p_deliv_txt.stderr)
        self.assertNotIn("goal-mode-entry.ts --prepare-scope", p_deliv_txt.stdout)

        st_path = feat / "AR" / "story-src" / "state.json"
        st_blk = json.loads(st_path.read_text(encoding="utf-8"))
        st_blk["blueprint"]["blueprint_id"] = "MISSING-BP-FOR-BLOCKED"
        st_path.write_text(json.dumps(st_blk, ensure_ascii=False, indent=2), encoding="utf-8")
        wr_blk = json.loads(subprocess.run(
            ["node", "--input-type=module", "-e",
             "const [root, fid, drvUri] = process.argv.slice(1);"
             "const { readStatus } = await import(drvUri);"
             "console.log(JSON.stringify(readStatus(root, fid)));",
             self.root.as_posix(), fid, driver_uri],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout.strip().splitlines()[-1])
        self.assertEqual(("S6", "blocked", True), (wr_blk.get("stage"), wr_blk.get("outcome"), wr_blk.get("work_remaining")), wr_blk)


if __name__ == "__main__":
    unittest.main()
