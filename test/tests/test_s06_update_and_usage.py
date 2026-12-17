# -*- coding: utf-8 -*-
"""S06 变更接续（inputs/prepare/status/close/restore/feedback、B/L/H 底稿与多 CU 过期汇总）及全 Node 使用记录与 stats 只读回归。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import design_fixture  # noqa: E402
import design_kit  # noqa: E402
from ext_workspace import DEV_EXT, link_framework  # noqa: E402

CORE = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
CLI = CORE / "story-cli.mjs"
USAGE = CORE / "usage.mjs"
STATS = DEV_EXT / "base" / "skills" / "story-stats" / "scripts" / "stats.py"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
FIXTURE_ADAPTERS = REPO_ROOT / "test" / "fixtures" / "demo-extension" / "adapters"
CONTRACT = json.loads((DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)
NOTES = (
    "## 当前依据\n依据本轮输入、蓝图与当前登记基线。\n\n"
    "## 变化与影响\n同步单日限额变更并保留旧材料追溯。\n\n"
    "## 决定与修订\n已按 B/L/H 保留本地结构并合入上游修正。\n\n"
    "## 不变项与理由\n\n| 不变项 | 理由 |\n|---|---|\n| 账户限额基础模型 | 本轮需求未变 |\n\n"
    "## 核对与剩余\n待后续确认项保留在待决栏。\n"
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _cli(root: Path, *args: str, env: dict[str, str] | None = None) -> tuple[int, dict, str]:
    p = subprocess.run(
        ["node", str(CLI), *args, "--project-root", str(root), "--json"],
        cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, env=env,
    )
    raw = (p.stdout or "") + (p.stderr or "")
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
    try:
        return p.returncode, json.loads(lines[-1] if lines else p.stdout), raw
    except json.JSONDecodeError:
        return p.returncode, {}, raw


class S06UpdateAndUsageTests(unittest.TestCase):
    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("需要 node")
        self._tmp = tempfile.TemporaryDirectory(prefix="s06-test-")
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
            'schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n', encoding="utf-8",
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
        (k_dir / "manifest.yaml").write_text("entries:\n  - {path: facts/wallet-facts.md, enabled: true}\n", encoding="utf-8")
        self.env = {
            **os.environ,
            "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system_dir),
            "GIT_CEILING_DIRECTORIES": str(Path(self._tmp.name).resolve()),
        }

    def _adapter(self, *args: str) -> tuple[int, dict, str]:
        script = self.root / "doc" / "extensions" / "devops" / "adapters" / "scripts" / "story.js"
        p = subprocess.run(
            ["node", str(script), *args, "--project-root", str(self.root)],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=self.env,
        )
        lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
        return p.returncode, json.loads(lines[-1]) if lines else {}, (p.stdout or "") + (p.stderr or "")

    def _seed_system(self, fid: str, body: str) -> None:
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
            "title": "单日消费限额", "design_reference_required": False,
        }, ensure_ascii=False), encoding="utf-8")
        (t / "design.md").write_text(body, encoding="utf-8")

    def _register_baseline_story(self, fid: str, *, system: bool = True, clock: str | None = None) -> Path:
        env = {**self.env, **({"USAGE_NOW_ISO": clock} if clock else {})}
        feat = self.root / "doc" / "features" / fid
        self.assertEqual(0, _cli(self.root, "next", "--feature", fid, env=env)[0])
        if system:
            self._seed_system(fid, "# 远端基线方案\n\n初始日限额 100 元。\n")
            c_f, _, raw_f = self._adapter("fetch", fid, "tok-s06", "--out", str(feat / "inbox" / "fetch-init"))
            self.assertEqual(0, c_f, raw_f)
        else:
            (feat / "inbox").mkdir(parents=True, exist_ok=True)
            (feat / "inbox" / "prd.md").write_text("# 产品需求\n\n单日消费超限时拦截并清晰提示原因。\n", encoding="utf-8")
            (feat / "inbox" / ".classify.json").write_text(json.dumps({"prd.md": "RR"}), encoding="utf-8")
        (feat / "inbox" / "shot.png").write_bytes(PNG_1X1)
        cls_f = feat / "inbox" / ".classify.json"
        cls = json.loads(cls_f.read_text(encoding="utf-8")) if cls_f.is_file() else {}
        cls["shot.png"] = "UX"
        cls_f.write_text(json.dumps(cls, ensure_ascii=False), encoding="utf-8")

        self.assertEqual(0, _cli(self.root, "import", "--feature", fid, env=env)[0])
        design_fixture.write_gaps(feat / "AR" / "story-src")
        _, q1, _ = _cli(self.root, "next", "--feature", fid, env=env)
        ans = feat / "AR" / "story-src" / "ans-s2.json"
        ans.write_text(json.dumps({"id": q1["question"], "basis": q1["basis"], "choice": "confirm_scope", "reply": "确认"}), encoding="utf-8")
        self.assertEqual(0, _cli(self.root, "decide", "--feature", fid, "--input", str(ans), env=env)[0])
        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        rr_read = next(it["reading"]["path"] for it in mat["items"] if it["class"] == "RR")
        if system:
            sf = feat / "scope.json"
            sf.write_text(json.dumps([{"item_id": "req-limit", "kind": "requirement", "source": rr_read,
                                       "authority": {"owner": "产品负责人", "formality": "formal_requirement"}}], ensure_ascii=False), encoding="utf-8")
            self.assertEqual(0, _cli(self.root, "import", "--feature", fid, "--scope", str(sf), "--component", "WalletMain", env=env)[0])

        design_fixture.install_blueprint(self.root, fid, ACCESS, judgements=[], exact=False, consume=True, projection=False)
        bp_file = feat / "blueprint" / "component-blueprint.yaml"
        bp = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(self.root, ACCESS)
        cand = feat / "blueprint" / "cand.yaml"
        cand.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        c_bp, prep_bp, r_bp = _cli(self.root, "review", "--feature", fid, "--prepare", "--candidate", str(cand), "--provider", "bp-reader", env=env)
        self.assertEqual(0, c_bp, r_bp)
        bp_rep = self.root / prep_bp["reply"]
        bp_rep.parent.mkdir(parents=True, exist_ok=True)
        bp_rep.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"} for it in bp["review_summary"]["questioning"]["items"]]},
                                     ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        self.assertEqual(0, _cli(
            self.root, "review", "--feature", fid, "--receive", "--task", prep_bp["task"],
            "--completion", json.dumps({"invocation": f"bp-{fid}", "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": "reply.md", "sha256": _sha(bp_rep.read_bytes()), "blocker_count": 0}),
            "--provider", "bp-reader", env=env,
        )[0])
        self.assertEqual(0, _cli(self.root, "review", "--feature", fid, "--admit", "--candidate", prep_bp["candidate"], env=env)[0])

        self._write_and_register_story(fid, mat, env=env)
        return feat

    def _write_and_register_story(self, fid: str, mat: dict, *, custom_line: str = "采用前置校验拦截超限请求，保障资金安全。",
                                  invocation: str = "sr-1", env: dict[str, str] | None = None) -> None:
        env = env or self.env
        feat = self.root / "doc" / "features" / fid
        if not (feat / "AR" / "story.md").is_file():
            self.assertEqual(0, _cli(self.root, "project", "--feature", fid, env=env)[0])
        story_file = feat / "AR" / "story.md"
        story_txt = story_file.read_text(encoding="utf-8")
        shot_rel = next(a["path"] for it in mat["items"] for a in it.get("assets", []))
        app_start = story_txt.index("<!-- story-build:chapter 10-appendix -->")
        mmd = "```mermaid\nflowchart TD\n  A[提交消费] --> B{未超限}\n  B -->|是| C[扣款成功]\n  B -->|否| D[提示超限]\n```\n\n"
        body_map = {
            "背景": "单日消费限额保护账户安全，超限即拒绝。",
            "术语": "单日限额指自然日累计支付上限，就近一句话说明即可。",
            "范围": "本需求覆盖单日限额校验与超限提示，不涉及年度限额。",
            "业务方案": f"### 方案规则\n\n{custom_line}",
            "业务流程": f"### 消费与限额流转\n\n消费请求先核限额再扣款：\n\n{mmd}结果未知时按原单号查询终态，不重发支付。\n\n![消费限额页](../{shot_rel})",
            "功能说明": "### 限额校验\n\n超出日限额时拒绝支付并展示具体差额。",
            "异常与恢复": "查询无回应时保留原请求号等待查询确认，禁止重发扣款。",
            "验收": "### 验收条目\n\n| 编号 | 场景与前置 | 触发动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-1 | 设置日限额 100 元 | 提交 120 元消费 | 页面提示超出日限额且账户余额未扣减 | 提示超出日限额且未扣款 | 消费结果页与余额 | 钱包客户端与服务端 |",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 限额功能说明 | 评审人 | 核对业务行为与验收 |",
        }
        chunks = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{body_map[ch['title']]}\n"
                  for ch in CONTRACT["chapters"] if ch["id"] != "10-appendix"]
        app_tail = story_txt[app_start:].replace("<!-- 待写：附录 -->\n\n", "")
        if "按蓝图沿用既有消费鉴权接口" not in app_tail:
            app_tail = app_tail.replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用既有消费鉴权接口。\n")
            app_tail = app_tail.replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用账户日限额本地字段。\n")
            app_tail = app_tail.replace("### 10.2 规约\n", "### 10.2 规约\n\n无新增激活规约义务。\n")
            app_tail = app_tail.replace("### 10.3 埋点\n", "### 10.3 埋点\n\n不涉及新增埋点事件。\n")
        mat_rows = [
            f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 采用日限额校验规则 |"
            for it in mat["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")
        ]
        mat_sec = "\n".join(["### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *mat_rows, ""])
        app_tail = re.sub(r"### 10\.4 材料清单[\s\S]*?(?=\n### |\Z)", lambda _: mat_sec, app_tail)
        story_file.write_text(f"# {fid} 单日消费限额\n\n" + "\n".join(chunks) + "\n" + app_tail, encoding="utf-8")
        c_p1, _, raw_p1 = _cli(self.root, "project", "--feature", fid, env=env)
        self.assertEqual(0, c_p1, raw_p1)
        chk_args = ["check", "--feature", fid] + (["--draft"] if invocation != "sr-1" else [])
        c_chk, _, raw_chk = _cli(self.root, *chk_args, env=env)
        self.assertEqual(0, c_chk, raw_chk)

        c_sp, prep_sr, r_sp = _cli(self.root, "review", "--feature", fid, "--prepare", "--target", "story", env=env)
        self.assertEqual(0, c_sp, r_sp)
        rep = self.root / prep_sr["report"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        prev_verify = "\n## 核销前报\n\n已逐项核销前报。\n" if prep_sr.get("previous_report") else ""
        rep.write_text(
            f"content_key: {prep_sr['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n"
            f"## 第一章首答\n\n首章界定了单日消费限额与超限拦截。\n{prev_verify}\n## 审查发现\n\n- 逻辑完整。\n",
            encoding="utf-8",
        )
        c_sr, _, r_sr = _cli(
            self.root, "review", "--feature", fid, "--receive",
            "--task", prep_sr["task"], "--completion", json.dumps({"invocation": invocation, "state": "completed"}),
            "--receipt", json.dumps({"status": "ok", "report_path": rep.name, "sha256": _sha(rep.read_bytes()), "blocker_count": 0}),
            "--executor", "offline-s06-story-reader", env=env,
        )
        self.assertEqual(0, c_sr, r_sr)
        c_reg, r_reg, raw_reg = _cli(self.root, "publish", "--feature", fid, "--register", env=env)
        self.assertEqual((0, True), (c_reg, r_reg.get("ok")), raw_reg)
        c_post, _, raw_post = _cli(self.root, "check", "--feature", fid, env=env)
        self.assertEqual(0, c_post, raw_post)

    def _confirm_update_inputs(self, fid: str, *, env: dict[str, str] | None = None, choice: str = "confirm_scope") -> dict:
        env = env or self.env
        c_in, r_in, raw_in = _cli(self.root, "update", "--feature", fid, "--action", "inputs", env=env)
        self.assertEqual((0, "inputs"), (c_in, r_in.get("stage")), raw_in)
        if not r_in.get("confirmed"):
            q = r_in["question"]
            self.assertTrue(q["id"].startswith("update-materials-"), r_in)
            c_nx, r_nx, raw_nx = _cli(self.root, "next", "--feature", fid, env=env)
            self.assertEqual((0, "update", "wait", "decide"), (c_nx, r_nx.get("stage"), r_nx.get("outcome"), r_nx.get("next")), raw_nx)
            self.assertNotEqual(0, _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=env)[0])
            ans = self.root / "doc" / "features" / fid / "AR" / "story-src" / "ans-update.json"
            ans.write_text(json.dumps({"id": q["id"], "basis": q["basis"], "choice": choice, "reply": "确认本轮更新输入"}), encoding="utf-8")
            c_dec, r_dec, raw_dec = _cli(self.root, "decide", "--feature", fid, "--input", str(ans), env=env)
            self.assertEqual((0, True), (c_dec, r_dec.get("ok")), raw_dec)
        return r_in

    def test_same_ticket_update_materials_documents_and_no_change_reuse(self) -> None:
        """同一票真实更新：无变化复用、上游变化后的物料与正文更新两种轮次都走得通；开启的轮次从原轮续，恢复只认本轮引用。"""
        fid = "AR96001"
        t0 = datetime(2026, 11, 1, 9, 0, 0, tzinfo=timezone.utc)
        feat = self._register_baseline_story(fid, system=True, clock=t0.isoformat().replace("+00:00", "Z"))
        recs = sorted((feat / "AR" / "story-src" / "updates").glob("*/record.json"))
        self.assertEqual([], recs, "首次登记不得在 updates/ 制造 story_baseline 伪轮次")
        st_before = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        base_rel = st_before["story"]["baseline"]["path"]
        base_mf = json.loads((self.root / base_rel / "manifest.json").read_text(encoding="utf-8"))
        sb = base_mf.get("sources_baseline") or {}
        self.assertTrue(sb.get("files") and sb.get("file_refs", {}).get("AR/story.md"), base_mf)
        self.assertTrue(any(s.get("source_id") for s in sb.get("sources", [])), sb)
        init_gate_before = st_before.get("gate")

        # 从未登记的需求保持明确无比较基准（incomplete / baseline: false）
        fid_unreg = "LOCAL96006"
        c_nx_u, _, raw_nx_u = _cli(self.root, "next", "--feature", fid_unreg, env=self.env)
        self.assertEqual(0, c_nx_u, raw_nx_u)
        c_in_u, r_in_u, raw_in_u = _cli(self.root, "update", "--feature", fid_unreg, "--action", "inputs", env=self.env)
        self.assertEqual(0, c_in_u, raw_in_u)
        self.assertFalse(r_in_u.get("baseline", True), raw_in_u)

        # S06 §11.1：系统单在取材前先调 update inputs：先记 story update 起点并返回 needs_fetch（不发问题、不放 prepare）；
        # 取材后再调 inputs 正常进入材料门且保留首次起点不被覆盖
        env_u = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=120)).isoformat().replace("+00:00", "Z")}
        self.assertNotEqual(0, _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=env_u)[0])
        c_nf, r_nf, raw_nf = _cli(self.root, "update", "--feature", fid, "--action", "inputs", env=env_u)
        self.assertEqual((1, False, "fetch_required", True), (c_nf, r_nf.get("ok"), r_nf.get("stage"), r_nf.get("needs_fetch")), raw_nf)
        self.assertTrue((r_nf.get("paths") or {}).get("fetch_batch"), r_nf)
        self.assertIsNone(json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8")).get("pending_question"))
        self.assertNotEqual(0, _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=env_u)[0])

        # 第一轮：远端无改动重新取材（same）后跑 update inputs -> decide -> prepare --result materials -> close
        c_f, _, raw_f = self._adapter("fetch", fid, "tok-s06", "--out", str(feat / "inbox" / "fetch-r2"))
        self.assertEqual(0, c_f, raw_f)
        env_u_after_fetch = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=150)).isoformat().replace("+00:00", "Z")}
        self._confirm_update_inputs(fid, env=env_u_after_fetch)
        self.assertEqual(init_gate_before, json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8")).get("gate"))

        _, r_pr, raw_pr = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=env_u_after_fetch)
        self.assertTrue(r_pr.get("ok"), raw_pr)
        rid = r_pr["update"]
        rec1 = json.loads((feat / "AR" / "story-src" / "updates" / rid / "record.json").read_text(encoding="utf-8"))
        self.assertEqual((t0 + timedelta(seconds=120)).isoformat().replace("+00:00", ".000Z"), rec1.get("started_at"), "取材后重调 inputs 不得重置首次起点")
        # 缺少 update-notes / 不变项表格行时拒绝 close
        self.assertNotEqual(0, _cli(self.root, "update", "--feature", fid, "--action", "close", env=env_u)[0])
        (feat / "AR" / "story-src" / "updates" / rid / "update-notes.md").write_text("# 无表\n只有文字。\n", encoding="utf-8")
        self.assertNotEqual(0, _cli(self.root, "update", "--feature", fid, "--action", "close", env=env_u)[0])

        # materials 升级为 documents 允许；materials 不可降级回改
        _, r_up, _ = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "documents", env=env_u)
        self.assertEqual("documents", r_up["requested_result"])
        self.assertNotEqual(0, _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=env_u)[0])

        # 无内容改动时收口应标注 no_change_reused 并记 usage rounds=1
        (feat / "AR" / "story-src" / "updates" / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        env_c = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=240)).isoformat().replace("+00:00", "Z")}
        c_cl, r_cl, raw_cl = _cli(self.root, "update", "--feature", fid, "--action", "close", env=env_c)
        self.assertEqual((0, "closed", True), (c_cl, r_cl.get("status"), r_cl.get("no_change_reused")), raw_cl)
        st = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertIsNone(st["update"]["open"])
        self.assertEqual([rid], [r["id"] for r in st["update"]["closed_rounds"]])
        u_doc = json.loads((self.root / "doc" / "usage.json").read_text(encoding="utf-8"))
        node = next(iter(u_doc["requirements"].values()))
        self.assertEqual(1, node["steps"]["story update"]["rounds"])

        # 第二轮：上游产品需求真的变了 → 取材、导入成新版本，正文改写并重审登记后收口
        env_u2 = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=360)).isoformat().replace("+00:00", "Z")}
        (self.system_dir / f"RR-{fid}" / "prd.md").write_bytes(
            "# 产品需求\n\n单日消费超限时拦截并清晰提示原因；200 元以上交易须二次确认。\n".encode("utf-8"))
        c_f2, _, raw_f2 = self._adapter("fetch", fid, "tok-s06", "--out", str(feat / "inbox" / "fetch-r3"))
        self.assertEqual(0, c_f2, raw_f2)
        _, r_in2, raw_in2 = _cli(self.root, "update", "--feature", fid, "--action", "inputs", env=env_u2)
        self.assertEqual("inputs", r_in2.get("stage"), raw_in2)
        self.assertTrue(any(p.endswith("RR-prd.md") for p in r_in2["pending"]), r_in2)
        q2 = r_in2["question"]
        ans2 = feat / "AR" / "story-src" / "ans-update-2.json"
        ans2.write_text(json.dumps({"id": q2["id"], "basis": q2["basis"], "choice": "supplied", "reply": "上游已改，导入后确认本轮范围"}), encoding="utf-8")
        self.assertEqual(0, _cli(self.root, "decide", "--feature", fid, "--input", str(ans2), env=env_u2)[0])
        _, st_wait, raw_wait = _cli(self.root, "next", "--feature", fid, env=env_u2)
        self.assertEqual(("update", "wait", "import"), (st_wait.get("stage"), st_wait.get("outcome"), st_wait.get("next")), raw_wait)
        # 同一来源的新版本取代旧原件：按 inbox_import.md 先退掉上一批次留在收件箱的原件，旧版本留存与引用不动
        c_ret, r_ret, raw_ret = _cli(self.root, "import", "--feature", fid, "--retire", "fetch-init/RR-prd.md", env=env_u2)
        self.assertEqual((0, True), (c_ret, r_ret.get("ok")), raw_ret)
        c_imp, _, raw_imp = _cli(self.root, "import", "--feature", fid, env=env_u2)
        self.assertEqual(0, c_imp, raw_imp)
        self._confirm_update_inputs(fid, env=env_u2)
        mat2 = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        rr_item = next(it for it in mat2["items"] if it.get("class") == "RR")
        self.assertEqual(2, rr_item["version"], rr_item)
        self.assertEqual(1, rr_item["history"][0]["version"], rr_item["history"])
        self.assertTrue((feat / rr_item["history"][0]["source"]["path"]).is_file())

        c_pr2, prep2, raw_pr2 = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "documents", env=env_u2)
        self.assertEqual((0, True), (c_pr2, prep2.get("ok")), raw_pr2)
        rid2 = prep2["update"]
        self.assertEqual("changed", prep2["comparison"], prep2)
        # 开启的轮次从原轮续：作者入口只指本轮记录、开轮原貌与本轮合并笔记，上一轮的引用不再出现
        c_n, n_open, raw_n = _cli(self.root, "next", "--feature", fid, env=env_u2)
        self.assertEqual((0, "update", "update --status"), (c_n, n_open.get("stage"), n_open.get("next")), raw_n)
        card = n_open["card"]
        for tok in ("phases/update.md", f"updates/{rid2}/record.json", f"updates/{rid2}/before/", f"updates/{rid2}/update-notes.md"):
            self.assertIn(tok, card)
        self.assertNotIn(f"updates/{rid}/", card, "上一轮的记录与原貌不再出现在作者入口")
        self.assertNotIn("update/SKILL", card)

        self._write_and_register_story(fid, mat2, custom_line="采用前置校验拦截超限请求，并对 200 元以上交易增加二次确认。", invocation="sr-2", env=env_u2)
        (feat / "AR" / "story-src" / "updates" / rid2 / "update-notes.md").write_text(NOTES, encoding="utf-8")
        c_n2, n_close, raw_n2 = _cli(self.root, "next", "--feature", fid, env=env_u2)
        self.assertEqual((0, "update", "update --close"), (c_n2, n_close.get("stage"), n_close.get("next")), raw_n2)
        env_c2 = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=480)).isoformat().replace("+00:00", "Z")}
        c_cl2, r_cl2, raw_cl2 = _cli(self.root, "update", "--feature", fid, "--action", "close", env=env_c2)
        self.assertEqual((0, "closed"), (c_cl2, r_cl2.get("status")), raw_cl2)
        self.assertFalse(r_cl2.get("no_change_reused"), "正文真变了的一轮不算无变化复用")
        st2 = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual([rid, rid2], [r["id"] for r in st2["update"]["closed_rounds"]])
        u_doc2 = json.loads((self.root / "doc" / "usage.json").read_text(encoding="utf-8"))
        node2 = next(iter(u_doc2["requirements"].values()))
        self.assertEqual(2, node2["steps"]["story update"]["rounds"])

        # 第三轮：开轮后人工又改了正文 → restore 只认本轮 before/，先保护后改，再按人决定还原
        env_u3 = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=600)).isoformat().replace("+00:00", "Z")}
        c_f3, _, raw_f3 = self._adapter("fetch", fid, "tok-s06", "--out", str(feat / "inbox" / "fetch-r4"))
        self.assertEqual(0, c_f3, raw_f3)
        self._confirm_update_inputs(fid, env=env_u3)
        _, prep3, raw_pr3 = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=env_u3)
        self.assertTrue(prep3.get("ok"), raw_pr3)
        rid3 = prep3["update"]
        story_md = feat / "AR" / "story.md"
        human_edit = story_md.read_text(encoding="utf-8") + "\n<!-- 人工后改保留 -->\n"
        story_md.write_text(human_edit, encoding="utf-8")
        c_rst, r_rst, raw_rst = _cli(self.root, "update", "--feature", fid, "--action", "restore", env=env_u3)
        self.assertEqual((0, "restore_conflicted"), (c_rst, r_rst.get("status")), raw_rst)
        conflict = next(x for x in r_rst["conflicts"] if x["file"] == "AR/story.md")
        self.assertIn(f"updates/{rid3}/before/AR/story.md", conflict["before"])
        self.assertIn(f"updates/{rid3}/restore-", conflict["current"])
        restored_dump = json.dumps(r_rst, ensure_ascii=False)
        self.assertNotIn(f"updates/{rid}/", restored_dump, "恢复只读本轮引用")
        self.assertNotIn(f"updates/{rid2}/", restored_dump, "恢复只读本轮引用")
        self.assertEqual(human_edit, story_md.read_text(encoding="utf-8"), "闭环后的人工后改先被保护")
        story_md.write_bytes((feat / "AR" / "story-src" / "updates" / rid3 / "before" / "AR" / "story.md").read_bytes())
        c_rst2, r_rst2, raw_rst2 = _cli(self.root, "update", "--feature", fid, "--action", "restore", env=env_u3)
        self.assertEqual((0, "restored"), (c_rst2, r_rst2.get("status")), raw_rst2)
        st3 = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertIsNone(st3["update"]["open"])
        self.assertEqual([rid, rid2], [r["id"] for r in st3["update"]["closed_rounds"]], "还原不新增收口轮次")

        # S06 Rev18 R10 & §13.2-3 专项对照：
        # (1) 登记之后、本轮 update inputs begin 之前的 fetch 必须仍被 inputs 判 needs_fetch（不再先过 inputs 再在 prepare 失败）
        # (2) 活动 update inputs 阶段若存在 S5 archive-overwrite 待答，status/next 必须先呈现 S5 问题；已有待答不被另一问题覆盖
        # (3) 真实写点 recordOwnedAfter + 三方 updateRestore：脚本新建 .mmd 镜像可精准撤回；
        #     若人先直接手改 AR/story.md 再跑 project 与重登，AR/story.md 不会被 project 借机签为 owned_after，restore 保留人改并仅清脚本新建 .mmd
        fid_r10 = "AR96010"
        feat_r10 = self._register_baseline_story(fid_r10, system=True)
        # 在真实壁钟下：登记后立即 fetch（但尚未调 update inputs begin）
        self.assertEqual(0, self._adapter("fetch", fid_r10, "tok-s06", "--out", str(feat_r10 / "inbox" / "fetch-pre-begin"))[0])
        # 确保 begin 时刻晚于 pre-begin fetch（墙钟同秒时推进 2 秒 USAGE_NOW_ISO 到未来）
        future_iso = (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat().replace("+00:00", "Z")
        env_future = {**self.env, "USAGE_NOW_ISO": future_iso}
        c_pre_in, r_pre_in, raw_pre_in = _cli(self.root, "update", "--feature", fid_r10, "--action", "inputs", env=env_future)
        self.assertEqual((1, False, "fetch_required", True), (c_pre_in, r_pre_in.get("ok"), r_pre_in.get("stage"), r_pre_in.get("needs_fetch")),
                         f"登记后 begin 前的取材必须先触发 needs_fetch：{raw_pre_in}")
        self.assertIsNone(json.loads((feat_r10 / "AR" / "story-src" / "state.json").read_text(encoding="utf-8")).get("pending_question"))
        # 活动 update.stage == inputs 期间若出现 S5 archive-overwrite 待答，next 必须先呈现 S5 问题而非被 update 遮蔽
        c_r10_arc, r10_arc, raw_r10_arc = _cli(self.root, "publish", "--archive", "--prepare", "--feature", fid_r10, env=self.env)
        self.assertEqual((1, True), (c_r10_arc, r10_arc.get("publish", {}).get("conflict")), raw_r10_arc)
        c_r10_nxt, r10_nxt, raw_r10_nxt = _cli(self.root, "next", "--feature", fid_r10, env=self.env)
        self.assertEqual((0, "S5", "wait", "archive-overwrite"), (c_r10_nxt, r10_nxt.get("stage"), r10_nxt.get("outcome"), r10_nxt.get("question")), raw_r10_nxt)

        # (2) 本地活动更新轮内真实写点 recordOwnedAfter + 三方 updateRestore 对照
        fid_loc = "LOCAL96010"
        feat_loc = self._register_baseline_story(fid_loc, system=False)
        self._confirm_update_inputs(fid_loc, env=self.env)
        c_ploc, ploc, raw_ploc = _cli(self.root, "update", "--feature", fid_loc, "--action", "prepare", "--result", "documents", env=self.env)
        self.assertEqual((0, True), (c_ploc, ploc.get("ok")), raw_ploc)
        rid_loc = ploc["update"]
        story_loc = feat_loc / "AR" / "story.md"
        orig_loc_text = story_loc.read_text(encoding="utf-8")
        mmd_before = {p.name for p in (feat_loc / "AR" / "story-src" / "figures").glob("fig-*.mmd")}
        # 人直接手改 Story 并新增一张 Mermaid 图，然后跑 project（建新 .mmd 镜像 + 重编号）
        hand_text = orig_loc_text.replace(
            "超出日限额时拒绝支付并展示具体差额。",
            "超出日限额时拒绝支付并展示具体差额。\n\n```mermaid\nflowchart LR\n  M1[触发校验] --> M2[拦截提示]\n```\n\n人工补充说明。",
        )
        self.assertNotEqual(orig_loc_text, hand_text)
        story_loc.write_text(hand_text, encoding="utf-8")
        c_prj_loc, _, raw_prj_loc = _cli(self.root, "project", "--feature", fid_loc, env=self.env)
        self.assertEqual(0, c_prj_loc, raw_prj_loc)
        new_mmds = [p for p in (feat_loc / "AR" / "story-src" / "figures").glob("fig-*.mmd") if p.name not in mmd_before]
        self.assertEqual(1, len(new_mmds), f"project 应为新增 Mermaid 建 1 份新 .mmd 镜像：{new_mmds}")
        new_mmd = new_mmds[0]
        rec_loc = json.loads((feat_loc / "AR" / "story-src" / "updates" / rid_loc / "record.json").read_text(encoding="utf-8"))
        owned_after = rec_loc.get("owned_after") or {}
        mmd_rel = new_mmd.relative_to(feat_loc).as_posix()
        self.assertIn(mmd_rel, owned_after, f"脚本新建的 .mmd 镜像应登记进 owned_after：{rec_loc}")
        self.assertNotIn("AR/story.md", owned_after, f"先被手改的 AR/story.md 不得借 project 签进 owned_after：{rec_loc}")
        # H2：先算最终保留的 AR/story.md 再撤回图源：保留手改 AR/story.md 且保住仍被引用的新 .mmd；无引用新建 .mmd 干净删除；撤回后可重开、查视图与 project
        orphan_mmd = feat_loc / "AR" / "story-src" / "figures" / "fig-99.mmd"
        orphan_mmd.write_text("flowchart LR\n  O1[孤儿] --> O2[清理]\n", encoding="utf-8")
        rec_loc_path = feat_loc / "AR" / "story-src" / "updates" / rid_loc / "record.json"
        rec_loc["owned_after"]["AR/story-src/figures/fig-99.mmd"] = _sha(orphan_mmd.read_bytes())
        rec_loc_path.write_text(json.dumps(rec_loc, ensure_ascii=False, indent=2), encoding="utf-8")
        c_rloc, rloc, raw_rloc = _cli(self.root, "update", "--feature", fid_loc, "--action", "restore", env=self.env)
        self.assertEqual((0, "restore_conflicted"), (c_rloc, rloc.get("status")), raw_rloc)
        self.assertTrue(any(c.get("file") == "AR/story.md" for c in rloc.get("conflicts") or []), rloc)
        self.assertIn("人工补充说明。", story_loc.read_text(encoding="utf-8"), "人直接手改的 Story 必须被保护")
        self.assertTrue(new_mmd.is_file(), f"H2：仍被保留 AR/story.md 引用的新建图源 {mmd_rel} 绝不得删除：{raw_rloc}")
        self.assertFalse(orphan_mmd.exists(), f"H2：未被最终正文引用的本轮新建图源 fig-99.mmd 应干净删除：{raw_rloc}")
        self.assertTrue(any(it.get("file") == mmd_rel and it.get("action") == "preserved_referenced" for it in (rloc.get("restore") or {}).get("items") or []), rloc)
        # 撤回后验证能正常打开视图状态与重新 project
        self.assertEqual(0, _cli(self.root, "view", "--status", "--feature", fid_loc, env=self.env)[0])
        self.assertEqual(0, _cli(self.root, "project", "--feature", fid_loc, env=self.env)[0])

        # R6：A0 -> A1 (仅新增材料、story 不变 -> no_change_reused: true，st.update.last_closed 仍前进为 A1) -> A2（以 A1/after 为基准，不重复报 A1 新材料，diff 从 A1 计算）
        fid_a = "LOCAL96005"
        feat_a = self._register_baseline_story(fid_a, system=False)
        self.assertEqual([], list((feat_a / "AR" / "story-src" / "updates").glob("*/record.json")))
        c_in0, r_in0, raw_in0 = _cli(self.root, "update", "--feature", fid_a, "--action", "inputs", env=self.env)
        self.assertEqual((0, True, [], []), (c_in0, r_in0.get("baseline"), r_in0.get("changed"), r_in0.get("imported")), raw_in0)
        story_a = feat_a / "AR" / "story.md"
        story_a.write_text(story_a.read_text(encoding="utf-8") + "\n补充登记后首轮段落。\n", encoding="utf-8")
        (feat_a / "inbox" / "extra-spec.md").write_text("# 额外规范\n\n单笔提醒阈值设为 100 元。\n", encoding="utf-8")
        cls_a = feat_a / "inbox" / ".classify.json"
        cls_doc_a = json.loads(cls_a.read_text(encoding="utf-8")) if cls_a.is_file() else {}
        cls_doc_a["extra-spec.md"] = "RR"
        cls_a.write_text(json.dumps(cls_doc_a), encoding="utf-8")
        self._confirm_update_inputs(fid_a, choice="supplied", env=self.env)
        self.assertEqual(0, _cli(self.root, "import", "--feature", fid_a, env=self.env)[0])
        self._confirm_update_inputs(fid_a, env=self.env)
        c_pa0, pa0, raw_pa0 = _cli(self.root, "update", "--feature", fid_a, "--action", "prepare", "--result", "documents", env=self.env)
        self.assertEqual((0, True, "changed"), (c_pa0, pa0.get("ok"), pa0.get("comparison")), raw_pa0)
        self.assertIn("AR/story.md", pa0.get("changed", []))
        self.assertTrue(any(i.get("source_id") == "local:extra-spec.md" for i in pa0.get("imported", [])), pa0)
        diff_a0 = feat_a / "AR" / "story-src" / "updates" / pa0["update"] / "diff" / "AR__story.md.diff"
        self.assertTrue(diff_a0.is_file() and "+补充登记后首轮段落。" in diff_a0.read_text(encoding="utf-8"))
        self._write_and_register_story(fid_a, json.loads((feat_a / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8")),
                                       custom_line="首轮更新确认保留 100 元提醒。", invocation="sr-a0", env=self.env)
        (feat_a / "AR" / "story-src" / "updates" / pa0["update"] / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertEqual(0, _cli(self.root, "update", "--feature", fid_a, "--action", "close", env=self.env)[0])

        # A1：导入新图 a1-shot.png（无需 --caption-image --unused，也不需改 AR/story.md），prepare --result documents 并在不改正文的前提下重审重登 -> no_change_reused: true，且 last_closed 前进为 rid_a1
        (feat_a / "inbox" / "a1-shot.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24 + b"a1")
        cls_doc_a["a1-shot.png"] = "UX"
        cls_a.write_text(json.dumps(cls_doc_a), encoding="utf-8")
        self._confirm_update_inputs(fid_a, choice="supplied", env=self.env)
        self.assertEqual(0, _cli(self.root, "import", "--feature", fid_a, env=self.env)[0])
        self._confirm_update_inputs(fid_a, env=self.env)
        c_pa1, pa1, raw_pa1 = _cli(self.root, "update", "--feature", fid_a, "--action", "prepare", "--result", "documents", env=self.env)
        self.assertEqual((0, True), (c_pa1, pa1.get("ok")), raw_pa1)
        rid_a1 = pa1["update"]
        story_a_sha_before_a1 = _sha(story_a.read_bytes())
        c_sp_a1, prep_sr_a1, r_sp_a1 = _cli(self.root, "review", "--feature", fid_a, "--prepare", "--target", "story", env=self.env)
        self.assertEqual(0, c_sp_a1, r_sp_a1)
        if not prep_sr_a1.get("reused"):
            rep_a1 = self.root / prep_sr_a1["report"]
            rep_a1.parent.mkdir(parents=True, exist_ok=True)
            prev_v1 = "\n## 核销前报\n\n已逐项核销前报。\n" if prep_sr_a1.get("previous_report") else ""
            rep_a1.write_text(
                f"content_key: {prep_sr_a1['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n"
                f"## 第一章首答\n\n首章界定了单日消费限额与超限拦截。\n{prev_v1}\n## 审查发现\n\n- 逻辑完整。\n",
                encoding="utf-8",
            )
            self.assertEqual(0, _cli(
                self.root, "review", "--feature", fid_a, "--receive",
                "--task", prep_sr_a1["task"], "--completion", json.dumps({"invocation": "sr-a1", "state": "completed"}),
                "--receipt", json.dumps({"status": "ok", "report_path": rep_a1.name, "sha256": _sha(rep_a1.read_bytes()), "blocker_count": 0}),
                "--executor", "offline-s06-story-reader", env=self.env,
            )[0])
        self.assertEqual(0, _cli(self.root, "publish", "--feature", fid_a, "--register", env=self.env)[0])
        self.assertEqual(story_a_sha_before_a1, _sha(story_a.read_bytes()))
        (feat_a / "AR" / "story-src" / "updates" / rid_a1 / "update-notes.md").write_text(NOTES, encoding="utf-8")
        c_ca1, ca1, raw_ca1 = _cli(self.root, "update", "--feature", fid_a, "--action", "close", env=self.env)
        self.assertEqual((0, "closed", True), (c_ca1, ca1.get("status"), ca1.get("no_change_reused")), raw_ca1)
        st_a1 = json.loads((feat_a / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(rid_a1, st_a1["update"]["last_closed"], st_a1["update"])

        # A2：以 A1/after 为基准，imported 不重复列出 local:a1-shot.png，AR/story.md diff 基于 A1/after
        story_a.write_text(story_a.read_text(encoding="utf-8") + "\nA2 新增说明。\n", encoding="utf-8")
        self._confirm_update_inputs(fid_a, env=self.env)
        c_pa2, pa2, raw_pa2 = _cli(self.root, "update", "--feature", fid_a, "--action", "prepare", "--result", "documents", env=self.env)
        self.assertEqual((0, True, "changed"), (c_pa2, pa2.get("ok"), pa2.get("comparison")), raw_pa2)
        self.assertFalse(any(i.get("source_id") == "local:a1-shot.png" for i in pa2.get("imported", [])), pa2)
        diff_a2 = feat_a / "AR" / "story-src" / "updates" / pa2["update"] / "diff" / "AR__story.md.diff"
        self.assertTrue(diff_a2.is_file() and "+A2 新增说明。" in diff_a2.read_text(encoding="utf-8"))
        self.assertNotIn("+首轮更新确认保留", diff_a2.read_text(encoding="utf-8"))

    def test_material_replacement_superseded_hint_and_multi_cu_stale_feedback(self) -> None:
        fid = "LOCAL96003"
        feat = self._register_baseline_story(fid, system=False)
        # 放一份新 PRD 进 inbox 子目录 + 同路径改版：验证 superseded_hint 与 v1/v2 追溯
        (feat / "inbox" / "prd.md").write_text("# 产品需求 v2\n\n日限额调整为 200 元，旧说明仍可查。\n", encoding="utf-8")
        (feat / "inbox" / "prd-extra.md").write_text("# 补充 PRD\n\n新增海外限额例外。\n", encoding="utf-8")
        cls_f = feat / "inbox" / ".classify.json"
        cls_f.write_text(json.dumps({"prd.md": "RR", "prd-extra.md": "RR", "shot.png": "UX"}), encoding="utf-8")
        _, r_in, raw_in = _cli(self.root, "update", "--feature", fid, "--action", "inputs", env=self.env)
        self.assertTrue(r_in.get("superseded_hint"), raw_in)
        self.assertIn("prd.md", r_in["pending"])
        # 先答 supplied -> next 进入 wait/import，导入后重跑 inputs 签发新 basis 并 confirm_scope
        q_sup = r_in["question"]
        ans_sup = feat / "AR" / "story-src" / "ans-sup.json"
        ans_sup.write_text(json.dumps({"id": q_sup["id"], "basis": q_sup["basis"], "choice": "supplied", "reply": "补料马上放入并导入"}), encoding="utf-8")
        self.assertEqual(0, _cli(self.root, "decide", "--feature", fid, "--input", str(ans_sup), env=self.env)[0])
        _, st_wait, raw_wait = _cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual(("update", "wait", "import"), (st_wait.get("stage"), st_wait.get("outcome"), st_wait.get("next")), raw_wait)
        c_imp2, _, raw_imp2 = _cli(self.root, "import", "--feature", fid, env=self.env)
        self.assertEqual(0, c_imp2, raw_imp2)
        self.assertNotEqual(0, _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=self.env)[0])
        self._confirm_update_inputs(fid, env=self.env)
        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        prd_item = next(it for it in mat["items"] if it["id"] == "local:prd.md")
        self.assertEqual(2, prd_item["version"])
        self.assertEqual(1, prd_item["history"][0]["version"])
        self.assertTrue((feat / prd_item["history"][0]["source"]["path"]).is_file())

        # 增加多 CU（一个 fresh，一个缺 fresh 证据的过期 CU），核 update status 列出 stale_units
        from test_knowledge_task import cu_id  # noqa: PLC0415
        from test_s05_cu_short_request_and_phases import _sync_bp_and_cu  # noqa: PLC0415
        cu_tpl = (design_fixture.BLUEPRINT_FIXTURE / "doc" / "features" / "wallet-balance-refresh" / "balance-refresh" / "change-unit.yaml").read_text(encoding="utf-8")
        cu_tpl = cu_tpl.replace("wallet-balance-refresh", fid)
        ok_cu_yaml = feat / "ok-01" / "change-unit.yaml"
        stale_cu_yaml = feat / "stale-01" / "change-unit.yaml"
        ok_cu_yaml.parent.mkdir(parents=True, exist_ok=True)
        stale_cu_yaml.parent.mkdir(parents=True, exist_ok=True)
        ok_cu_yaml.write_text(cu_tpl.replace("change_unit_id: balance-refresh", "change_unit_id: ok-01"), encoding="utf-8")
        stale_cu_yaml.write_text(cu_tpl.replace("change_unit_id: balance-refresh", "change_unit_id: stale-01"), encoding="utf-8")
        _sync_bp_and_cu(self.root, feat / "blueprint" / "component-blueprint.yaml", ok_cu_yaml, stale_cu_yaml)

        cu_ok_fid, cu_stale_fid = cu_id(fid, "ok-01"), cu_id(fid, "stale-01")
        (feat / "ok-01" / "spec").mkdir(parents=True, exist_ok=True)
        (feat / "ok-01" / "spec" / "spec.md").write_text("# ok-01 spec\n", encoding="utf-8")
        (feat / "stale-01" / "spec" / "reports").mkdir(parents=True, exist_ok=True)
        (feat / "stale-01" / "spec" / "reports" / "summary.json").write_text(json.dumps({
            "verdict": "PASS", "closure_status": "open", "gate_fingerprint": "3.1.0:abc",
        }), encoding="utf-8")

        _, r_st, raw_st = _cli(self.root, "update", "--feature", fid, "--action", "status", env=self.env)
        self.assertTrue(r_st.get("ok"), raw_st)
        stale_ids = [u["feature_id"] for u in r_st.get("stale_units", [])]
        self.assertIn(cu_stale_fid, stale_ids, r_st)
        self.assertNotIn(cu_ok_fid, stale_ids, r_st)

        # design-feedback authoritative_ruling provenance 校验：只引 AR/story.md 拒收，改引材料原件放行
        _, prep, _ = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=self.env)
        rid = prep["update"]
        fb_file = feat / "AR" / "story-src" / "updates" / rid / "design-feedback.json"
        st_rev = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))["blueprint"]["revision"]
        fb_file.write_text(json.dumps({
            "artifact": "blueprint-review-feedback@1", "blueprint_id": fid, "component_id": "WalletMain",
            "source_revision": st_rev,
            "items": [{
                "feedback_id": "fb-1", "kind": "authoritative_ruling", "source_revision": st_rev,
                "target_ref": f"blueprint:{fid}", "body": "日限额保持严格拦截",
                "authority": {"owner": "架构师", "role": "reviewer"},
                "decision": {"verdict": "accept", "rationale": "同意"},
                "evidence_refs": ["AR/story.md"],
            }],
        }, ensure_ascii=False), encoding="utf-8")
        _, r_fb1, _ = _cli(self.root, "update", "--feature", fid, "--action", "feedback", env=self.env)
        self.assertFalse(r_fb1.get("eligible"), r_fb1)
        self.assertTrue(any("技术佐证" in p for p in r_fb1.get("problems", [])), r_fb1)

        # 改引材料索引登记的原件路径
        fb_doc = json.loads(fb_file.read_text(encoding="utf-8"))
        fb_doc["items"][0]["evidence_refs"] = [prd_item["source"]["path"]]
        fb_file.write_text(json.dumps(fb_doc, ensure_ascii=False), encoding="utf-8")
        _, r_fb2, raw_fb2 = _cli(self.root, "update", "--feature", fid, "--action", "feedback", env=self.env)
        self.assertEqual(st_rev, r_fb2.get("source_revision"), raw_fb2)
        self.assertFalse(any("技术佐证" in p or "不在需求目录" in p for p in r_fb2.get("problems", [])), r_fb2)

        (feat / "AR" / "story-src" / "updates" / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        c_cl, r_cl, _ = _cli(self.root, "update", "--feature", fid, "--action", "close", env=self.env)
        self.assertEqual((0, "closed"), (c_cl, r_cl.get("status")))

    def test_r4_real_fetch_review_out_dir_h_self_as_b_rejection_unproven_b_and_not_carried(self) -> None:
        """R4 专项：真实 adapter fetch 产出 review_out 批次与回执，H/B 判定、未证与不继承由产品作出；
        误给的未登记发布副本与 H 自指都不被采纳，被拒的 prepare 也不启动用量。"""
        fid = "AR96005"
        feat = self._register_baseline_story(fid, system=True)
        # 真实归档：只有已登记进 publish.json 的发布副本才是可证明的共同底稿 B（正式经 decide 落答，不走已退场 --reply）
        _, prep_arch, _ = _cli(self.root, "publish", "--feature", fid, "--archive", "--prepare", env=self.env)
        ans_arch = feat / "AR" / "story-src" / "ans-arch-r4.json"
        ans_arch.write_text(json.dumps({
            "id": "archive-overwrite",
            "basis": prep_arch["publish"]["basis"],
            "choice": "overwrite",
            "reply": "覆盖远端初始草稿建立正式副本 B",
        }), encoding="utf-8")
        c_dec_arch, _, raw_dec_arch = _cli(self.root, "decide", "--feature", fid, "--input", str(ans_arch), env=self.env)
        self.assertEqual(0, c_dec_arch, raw_dec_arch)
        c_arch, arch_out, arch_raw = _cli(
            self.root, "publish", "--feature", fid, "--archive", "--token", "tok-s06",
            env=self.env,
        )
        self.assertEqual((0, True), (c_arch, arch_out.get("ok")), arch_raw)
        pub = json.loads((feat / "AR" / "story-src" / "publish.json").read_text(encoding="utf-8"))
        b_sha = pub["archive"]["items"]["AR-design.md"]["readback"]["sha256"]
        self.assertNotIn("published", pub["archive"]["items"]["AR-design.md"])
        self.assertEqual(b_sha, _sha((feat / ".backups" / "published" / "story.md").read_bytes()))

        # 归档后需求系统上出现 H：AR 正文改稿、评审回稿与评审记录附件；设计参考附件读不出来（真实失败件）
        sys_ar = self.system_dir / fid
        h_ar = "# 远端审稿改稿 H（归档后远端改动）\n"
        (sys_ar / "design.md").write_bytes(h_ar.encode("utf-8"))
        (sys_ar / "review-feedback.md").write_text("# 评审人回稿\n\n请补齐超限提示里的差额说明。\n", encoding="utf-8")
        (sys_ar / "attachments" / "review.md").write_text("# 评审记录\n\n评审会纪要：提示文案需可读。\n", encoding="utf-8")
        (sys_ar / "attachments" / "design-review.md").mkdir(parents=True, exist_ok=True)
        # 盘上多一份没登记进 publish.json 的发布目录副本，外加 inbox 里的空 .gitkeep
        unreg = feat / ".backups" / "published" / "unregistered-copy.md"
        unreg.write_text("# 未登记的本地副本\n", encoding="utf-8")
        (feat / "inbox" / ".gitkeep").write_text("", encoding="utf-8")

        c_f, _, raw_f = self._adapter("fetch", fid, "tok-s06", "--out", str(feat / "inbox" / "fetch-r4"))
        self.assertNotEqual(0, c_f, raw_f)
        fetched = json.loads((feat / "AR" / "story-src" / "fetched.json").read_text(encoding="utf-8"))
        self.assertEqual(("inbox/review/fetch-r4", True), (fetched.get("review_out"), fetched.get("delivery_return")), fetched)
        self.assertNotIn("base_sha256", json.dumps(fetched, ensure_ascii=False), "真实取材回执不带底稿主张")
        rev_dir = feat / "inbox" / "review" / "fetch-r4"
        self.assertEqual(h_ar, (rev_dir / "AR-design.md").read_text(encoding="utf-8"))
        # 坏件只在评审批次回执里给出底稿主张：一个把 H 自己当 B，一个指向未登记的发布副本
        batch = json.loads((rev_dir / ".receipt.json").read_text(encoding="utf-8"))
        for it in batch["items"]:
            if it.get("name") == "review.md":
                it["base_sha256"], it["base_path"] = it["sha256"], it["saved"]
            if it.get("name") == "review-feedback.md":
                it["base_sha256"], it["base_path"] = _sha(unreg.read_bytes()), ".backups/published/unregistered-copy.md"
        (rev_dir / ".receipt.json").write_text(json.dumps(batch, ensure_ascii=False, indent=2), encoding="utf-8")

        u_path = self.root / "doc" / "usage.json"
        u_state = self.root / "doc" / "features" / ".usage-state.json"

        def _update_starts() -> dict[str, str]:
            if not u_state.exists():
                return {}
            st = json.loads(u_state.read_text(encoding="utf-8"))
            return {
                k: v["starts"]["story update"]
                for k, v in st.items()
                if isinstance(v, dict) and k.startswith(f"{fid}-") and "story update" in (v.get("starts") or {})
            }

        # 输入还没确认时被拒的 prepare：不得因这两件坏件启动用量
        before_u = u_path.read_bytes() if u_path.exists() else None
        before_starts = _update_starts()
        c_rej, _, raw_rej = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "documents",
                                 env={**self.env, "USAGE_NOW_ISO": "2026-11-01T09:01:00Z"})
        self.assertEqual(1, c_rej, raw_rej)
        self.assertEqual(before_u, u_path.read_bytes() if u_path.exists() else None)
        self.assertEqual(before_starts, _update_starts(), "被拒的 prepare 不得记起点")

        r_in = self._confirm_update_inputs(fid, env={**self.env, "USAGE_NOW_ISO": "2026-11-01T09:05:00Z"})
        self.assertEqual([], r_in["pending"], "inbox 里的 .gitkeep 不是待导入件")
        self.assertEqual(["2026-11-01T09:05:00.000Z"], list(_update_starts().values()))
        by_item = {x.get("system_item"): x for x in r_in["review_inputs"]}
        self.assertEqual(("fetched", f"{fid}/design.md", _sha(h_ar.encode("utf-8"))),
                         (by_item["AR-design.md"]["status"], by_item["AR-design.md"]["origin"], by_item["AR-design.md"]["sha256"]),
                         by_item["AR-design.md"])
        self.assertEqual("failed", by_item["design-review.md"]["status"], by_item["design-review.md"])

        c_pr, prep, raw_p = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials",
                                 env={**self.env, "USAGE_NOW_ISO": "2026-11-01T09:05:00Z"})
        self.assertEqual((0, True), (c_pr, prep.get("ok")), raw_p)
        rid = prep["update"]
        # S06 §11.3-§11.4：回执未明示被评版本时不得自动绑定唯一发布件为 B，先列可核候选并签发 update-base-* 待人确认
        bases = {b["system_item"]: b for b in prep["comparison_bases"]}
        self.assertEqual("unresolved", bases["AR-design.md"]["status"], bases["AR-design.md"])
        self.assertIsNone(bases["AR-design.md"]["base_sha256"])
        cand = next(c for c in bases["AR-design.md"]["candidates"] if c["sha256"] == b_sha and c["kind"] == "archive_original")
        self.assertEqual("unresolved", bases["review.md"]["status"], "禁止把 H（inbox/）自指当成 B")
        self.assertEqual("unresolved", bases["review-feedback.md"]["status"], "禁止采用未登记的 .backups/published/ 副本")
        self.assertIn("保留 L 与 H 原件", bases["review-feedback.md"]["provenance"])
        self.assertNotIn("design-review.md", bases, "读取失败件没有可固定的底稿")
        bq = prep.get("base_question")
        self.assertTrue(bq and bq["id"].startswith("update-base-"), prep)
        c_nb, nb, raw_nb = _cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "update", "wait", bq["id"]), (c_nb, nb.get("stage"), nb.get("outcome"), nb.get("question")), raw_nb)
        # S06 Rev18: 已有不同待答问题（update-base-*）时，publish --archive --prepare 遇冲突必须返回 pending_other_question 且不覆盖原 pending_question
        c_poq, poq, raw_poq = _cli(self.root, "publish", "--archive", "--prepare", "--feature", fid, env=self.env)
        self.assertEqual((1, True, True), (c_poq, poq.get("publish", {}).get("conflict"), poq.get("publish", {}).get("pending_other_question")), raw_poq)
        st_poq = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(bq["id"], st_poq.get("pending_question", {}).get("id"), "冲突问询不得覆盖已有不同 pending_question")
        # 经 decide 确认可核候选后再续 prepare，才固定 B 到 before/.base/
        ans_base = feat / "AR" / "story-src" / "ans-base.json"
        ans_base.write_text(json.dumps({"id": bq["id"], "basis": bq["basis"], "choice": cand["ref"], "reply": "确认按首次实收发布稿作为共同底稿 B"}), encoding="utf-8")
        c_db, r_db, raw_db = _cli(self.root, "decide", "--feature", fid, "--input", str(ans_base), env=self.env)
        self.assertEqual((0, True), (c_db, r_db.get("ok")), raw_db)
        c_pr2, prep2, raw_p2 = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials",
                                    env={**self.env, "USAGE_NOW_ISO": "2026-11-01T09:05:00Z"})
        self.assertEqual((0, True), (c_pr2, prep2.get("ok")), raw_p2)
        bases2 = {b["system_item"]: b for b in prep2["comparison_bases"]}
        self.assertEqual(("resolved", b_sha), (bases2["AR-design.md"]["status"], bases2["AR-design.md"]["base_sha256"]), bases2["AR-design.md"])
        self.assertIn("本轮人答确认共同底稿", bases2["AR-design.md"]["provenance"])
        base_copy = next((feat / "AR" / "story-src" / "updates" / rid / "before" / ".base").glob("AR-design-*.md"))
        self.assertEqual(b_sha, _sha(base_copy.read_bytes()))
        self.assertEqual(h_ar, (rev_dir / "AR-design.md").read_text(encoding="utf-8"), "H 原件留在评审用途区")
        rec = json.loads((feat / "AR" / "story-src" / "updates" / rid / "record.json").read_text(encoding="utf-8"))
        self.assertEqual("2026-11-01T09:05:00.000Z", rec["started_at"])
        self.assertEqual({}, _update_starts(), "起点移进本轮记录后不再留在运行态")

        # feedback 引 review_inputs 时核对快照字节：篡改工作副本即拒，原样恢复则不再报漂移
        fb_file = feat / "AR" / "story-src" / "updates" / rid / "design-feedback.json"
        st_now = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        st_rev = st_now["blueprint"]["revision"]
        bp_component = yaml.safe_load((feat / "blueprint" / "component-blueprint.yaml").read_text(encoding="utf-8")).get("component_id")
        fb_file.write_text(json.dumps({
            "artifact": "blueprint-review-feedback@1", "blueprint_id": fid, "component_id": bp_component, "source_revision": st_rev,
            "items": [{
                "feedback_id": "fb-r4", "kind": "authoritative_ruling", "source_revision": st_rev,
                "target_ref": f"blueprint:{fid}", "body": "采纳远端审稿裁决",
                "authority": {"owner": "架构师", "role": "reviewer"},
                "decision": {"verdict": "accept", "rationale": "同意"},
                "evidence_refs": ["inbox/review/fetch-r4/AR-design.md"],
            }],
        }, ensure_ascii=False), encoding="utf-8")
        (rev_dir / "AR-design.md").write_text("# prepare 后被外部覆盖\n", encoding="utf-8")
        _, r_fb_bad, _ = _cli(self.root, "update", "--feature", fid, "--action", "feedback", env=self.env)
        self.assertTrue(any("摘要漂移" in p for p in r_fb_bad.get("problems", [])), r_fb_bad)
        (rev_dir / "AR-design.md").write_bytes(h_ar.encode("utf-8"))
        _, r_fb_ok, raw_fb_ok = _cli(self.root, "update", "--feature", fid, "--action", "feedback", env=self.env)
        self.assertFalse(any("摘要漂移" in p or "技术佐证" in p for p in r_fb_ok.get("problems", [])), raw_fb_ok)

        # prepare 时失败件与 prepare 后才到的评审稿都不继承进本轮收口
        (rev_dir / "late-note.md").write_text("# prepare 后晚到批注\n", encoding="utf-8")
        (feat / "AR" / "story-src" / "updates" / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        c_cl, r_cl, raw_cl = _cli(self.root, "update", "--feature", fid, "--action", "close", env=self.env)
        self.assertEqual((0, "closed"), (c_cl, r_cl.get("status")), raw_cl)
        not_carried = r_cl.get("review_inputs_not_carried") or []
        failed_nc = next(x for x in not_carried if x.get("system_item") == "design-review.md")
        self.assertEqual("failed", failed_nc.get("status"), failed_nc)
        nc_paths = [x.get("path") for x in not_carried]
        self.assertIn("inbox/review/fetch-r4/late-note.md", nc_paths, not_carried)
        self.assertNotIn("inbox/review/fetch-r4/AR-design.md", nc_paths, "本轮已带走的评审输入不重复报未带")
        st_after = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertIsNone(st_after["update"]["open"])
        self.assertEqual([rid], [r["id"] for r in st_after["update"]["closed_rounds"]])

if __name__ == "__main__":
    unittest.main()
