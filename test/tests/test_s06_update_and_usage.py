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
        fid = "AR96001"
        t0 = datetime(2026, 11, 1, 9, 0, 0, tzinfo=timezone.utc)
        feat = self._register_baseline_story(fid, system=True, clock=t0.isoformat().replace("+00:00", "Z"))
        recs = sorted((feat / "AR" / "story-src" / "updates").glob("*/record.json"))
        self.assertEqual(1, len(recs), "登记基线未生成 story_baseline")
        self.assertEqual("story_baseline", json.loads(recs[0].read_text(encoding="utf-8"))["kind"])
        st_before = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        init_gate_before = st_before.get("gate")

        # R3：未 fetch 与未 inputs->decide 时直接 prepare 必须拒收
        env_u = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=120)).isoformat().replace("+00:00", "Z")}
        self.assertNotEqual(0, _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=env_u)[0])

        # 远端无改动重新取材（same）后跑 update inputs -> decide -> prepare --result materials -> close
        c_f, _, raw_f = self._adapter("fetch", fid, "tok-s06", "--out", str(feat / "inbox" / "fetch-r2"))
        self.assertEqual(0, c_f, raw_f)
        self._confirm_update_inputs(fid, env=env_u)
        self.assertEqual(init_gate_before, json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8")).get("gate"))

        _, r_pr, raw_pr = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=env_u)
        self.assertTrue(r_pr.get("ok"), raw_pr)
        rid = r_pr["update"]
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

    def test_blh_three_way_merge_unresolved_base_answer_and_restore_protection(self) -> None:
        fid = "AR96002"
        feat = self._register_baseline_story(fid, system=True)
        # 归档形成 B（.backups/published/story.md）：首次覆盖远端初始草稿经 prepare->overwrite 回复放行
        _, prep_arch, _ = _cli(self.root, "publish", "--feature", fid, "--archive", "--prepare", env=self.env)
        basis_arch = prep_arch["publish"]["basis"]
        c_arch, arch_out, arch_raw = _cli(
            self.root, "publish", "--feature", fid, "--archive", "--token", "tok-s06",
            "--reply", json.dumps({"basis": basis_arch, "choice": "overwrite", "reply": "确认用登记正式稿覆盖初始草稿"}),
            env=self.env,
        )
        self.assertEqual((0, True), (c_arch, arch_out.get("ok")), arch_raw)
        pub_b = feat / ".backups" / "published" / "story.md"
        b_sha = _sha(pub_b.read_bytes())

        # 本地 L 有合理微调，同时远端收到 H（AR-design.md 在 review batch 里，带与不带 base_sha256 两件）
        rev_dir = feat / "inbox" / "review" / "batch-r1"
        rev_dir.mkdir(parents=True, exist_ok=True)
        h_bytes = b"# \xe8\xbf\x9c\xe7\xab\xaf\xe5\xae\xa1\xe6\xa0\xb8\xe6\x94\xb9\xe7\xa8\xbf H\n"
        (rev_dir / "AR-design.md").write_bytes(h_bytes)
        note_bytes = b"# \xe5\xae\xa1\xe6\xa0\xb8\xe6\x89\xb9\xe6\xb3\xa8 N\n"
        (rev_dir / "note.md").write_bytes(note_bytes)
        (rev_dir / ".receipt.json").write_text(json.dumps({
            "items": [
                {"name": "AR-design.md", "saved": "inbox/review/batch-r1/AR-design.md", "sha256": _sha(h_bytes), "base_sha256": b_sha},
                {"name": "design-review.md", "saved": "inbox/review/batch-r1/note.md", "sha256": _sha(note_bytes)},
            ],
        }, ensure_ascii=False), encoding="utf-8")
        (feat / "AR" / "story-src" / "fetched.json").write_text(json.dumps({
            "mode": "fetch", "reqNo": fid, "parentNo": f"SR-{fid}", "rrNo": f"RR-{fid}",
            "fetchedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "delivery_requirements": {"design_reference": False},
            "review_batch": "inbox/review/batch-r1",
            "review_out": [
                {"name": "AR-design.md", "saved": "inbox/review/batch-r1/AR-design.md", "sha256": _sha(h_bytes), "base_sha256": b_sha, "status": "fetched"},
                {"name": "design-review.md", "saved": "inbox/review/batch-r1/note.md", "sha256": _sha(note_bytes), "status": "fetched"},
            ],
            "items": [],
        }, ensure_ascii=False), encoding="utf-8")

        self._confirm_update_inputs(fid, env=self.env)
        _, prep, raw_p = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "documents", env=self.env)
        self.assertTrue(prep.get("ok"), raw_p)
        rid = prep["update"]
        bases = prep["comparison_bases"]
        self.assertEqual("resolved", next(b for b in bases if b["system_item"] == "AR-design.md")["status"])
        self.assertEqual("unresolved", next(b for b in bases if b["system_item"] == "design-review.md")["status"])

        # 开轮后人答补证 design-review.md 的共同底稿 B，prepare 重入补固定到 before/.base/
        st_path = feat / "AR" / "story-src" / "state.json"
        st_doc = json.loads(st_path.read_text(encoding="utf-8"))
        st_doc.setdefault("answers", []).append({
            "ask_id": "u-q1", "item_id": "i1", "system_item": "design-review.md",
            "base_sha256": b_sha, "base_path": ".backups/published/story.md", "reply": "共同底稿在发布副本",
        })
        st_path.write_text(json.dumps(st_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        _, prep2, _ = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "documents", env=self.env)
        self.assertEqual("resolved", next(b for b in prep2["comparison_bases"] if b["system_item"] == "design-review.md")["status"])

        # 修订正文、重新审查登记并收口
        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        self._write_and_register_story(fid, mat, custom_line="保留本地结构并吸纳审稿 H 对超限提示的细化要求。", invocation="sr-2")
        (feat / "AR" / "story-src" / "updates" / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertEqual(0, _cli(self.root, "update", "--feature", fid, "--action", "close", env=self.env)[0])

        # 再起一轮开轮改写，验证 restore 对「闭环后人再手动编辑」保护（冲突保留 + closed_rounds 不抹除）
        c_f2, _, raw_f2 = self._adapter("fetch", fid, "tok-s06", "--out", str(feat / "inbox" / "fetch-r2"))
        self.assertEqual(0, c_f2, raw_f2)
        self._confirm_update_inputs(fid, env=self.env)
        _, prep3, _ = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=self.env)
        rid3 = prep3["update"]
        story_md = feat / "AR" / "story.md"
        human_edit = story_md.read_text(encoding="utf-8") + "\n<!-- 人工后改保留 -->\n"
        story_md.write_text(human_edit, encoding="utf-8")
        c_rst, r_rst, _ = _cli(self.root, "update", "--feature", fid, "--action", "restore", env=self.env)
        self.assertEqual((0, "restore_conflicted"), (c_rst, r_rst.get("status")))
        self.assertEqual("AR/story.md", r_rst["conflicts"][0]["file"])
        self.assertEqual(human_edit, story_md.read_text(encoding="utf-8"))
        # 人工决定退回 before 后重跑 restore 成功闭合，且先前 closed_rounds 保留
        story_md.write_bytes((feat / "AR" / "story-src" / "updates" / rid3 / "before" / "AR" / "story.md").read_bytes())
        c_rst2, r_rst2, _ = _cli(self.root, "update", "--feature", fid, "--action", "restore", env=self.env)
        self.assertEqual((0, "restored"), (c_rst2, r_rst2.get("status")))
        st_after = json.loads(st_path.read_text(encoding="utf-8"))
        self.assertIsNone(st_after["update"]["open"])
        self.assertEqual([rid], [x["id"] for x in st_after["update"]["closed_rounds"]])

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

    def test_usage_prepare_only_zero_begin_and_stats_readonly(self) -> None:
        fid = "LOCAL96004"
        feat = self._register_baseline_story(fid, system=False)
        # 为 dispatch 准备一个 CU 与绑定短请求（沿 S05 标准流程，验证 --prepare-only 不写 usage、正常 dispatch 写 begin）
        cu = "cu-s06-u1"
        cu_dir = self.root / "doc" / "features" / cu
        (cu_dir / "spec" / "reports").mkdir(parents=True, exist_ok=True)
        bp_file = feat / "blueprint" / "component-blueprint.yaml"
        bp = yaml.safe_load(bp_file.read_text(encoding="utf-8"))
        bp["change_units"] = [{
            "id": cu, "feature_id": cu, "title": "消费校验单元",
            "design_refs": ["view:logical/node:n1"], "touches": [{"path": "entry/src/main/ets/WalletMain.ets", "kind": "modify"}],
        }]
        bp_file.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        # status 与 dispatch --prepare-only 严格只读，不修改 doc/usage.json；正式 dispatch 写入 spec begin
        before_bytes = (self.root / "doc" / "usage.json").read_bytes()
        self.assertEqual(0, _cli(self.root, "status", "--feature", fid, env=self.env)[0])
        self.assertEqual(before_bytes, (self.root / "doc" / "usage.json").read_bytes())
        from test_knowledge_task import CU, make_project  # noqa: PLC0415
        cu_proj = make_project(root=self.root / "cu_proj")
        usage_cu = cu_proj / "doc" / "usage.json"
        c_po, r_po, raw_po = _cli(cu_proj, "dispatch", "--feature", CU, "--phase", "spec", "--prepare-only", env=self.env)
        self.assertEqual((0, True), (c_po, r_po.get("prepared")), raw_po)
        self.assertFalse(usage_cu.exists(), "dispatch --prepare-only 不得写入 doc/usage.json")
        c_dp, r_dp, raw_dp = _cli(cu_proj, "dispatch", "--feature", CU, "--phase", "spec", env=self.env)
        self.assertEqual((0, True), (c_dp, r_dp.get("prepared")), raw_dp)
        u_after_dp = json.loads(usage_cu.read_text(encoding="utf-8"))
        req_key = next(k for k in u_after_dp["requirements"] if k.startswith(f"{CU}-"))
        st_cu = json.loads((cu_proj / "doc" / "features" / ".usage-state.json").read_text(encoding="utf-8"))
        self.assertIn("spec", st_cu[req_key]["starts"], st_cu)

        # 用 standalone Git 仓测 8 步骤 usage.mjs + timing_gap + stats.py 只读性
        repo = self.root / "gitrepo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@x"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], check=True, env=self.env)
        link_framework(repo)
        (repo / "doc" / "extensions" / "devops" / "manifest.yaml").parent.mkdir(parents=True, exist_ok=True)
        (repo / "framework.config.json").write_text('{"project_name":"W","paths":{"features_dir":"doc/features"}}\n', encoding="utf-8")
        shutil.copy2(DEV_EXT / "manifest.yaml", repo / "doc" / "extensions" / "devops" / "manifest.yaml")
        (repo / ".gitignore").write_text("framework/\ndoc/features/\n", encoding="utf-8")

        t0 = datetime(2026, 11, 2, 10, 0, 0, tzinfo=timezone.utc)
        for idx, ph in enumerate(("spec", "plan", "coding", "review", "ut", "testing")):
            eb = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=idx * 20)).isoformat().replace("+00:00", "Z")}
            subprocess.run(["node", str(USAGE), "--project-root", str(repo), "--feature", "AR77", "--begin", "--step", ph], check=True, env=eb, capture_output=True)
            rep = repo / "doc" / "features" / "AR77" / ph / "reports"
            rep.mkdir(parents=True, exist_ok=True)
            rcp = repo / "doc" / "features" / "AR77" / ph / "receipt.json"
            rcp.write_text('{"ok":true}', encoding="utf-8")
            (rep / "summary.json").write_text(json.dumps({
                "verdict": "PASS", "closure_status": "closed", "gate_fingerprint": "3.1.0:s06",
                "closure_commit": {"schema_version": "1.0", "committed_at": (t0 + timedelta(seconds=idx * 20 + 5)).isoformat().replace("+00:00", "Z"),
                                   "receipt_path": f"doc/features/AR77/{ph}/receipt.json"},
            }), encoding="utf-8")
            design_kit.write_native_evidence(repo, "AR77", list(("spec", "plan", "coding", "review", "ut", "testing")[:idx + 1]), ACCESS)
            ef = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=idx * 20 + 10)).isoformat().replace("+00:00", "Z")}
            out = json.loads(subprocess.run(
                ["node", str(USAGE), "--project-root", str(repo), "--feature", "AR77", "--finalize", "--phase", ph],
                check=True, env=ef, capture_output=True, text=True,
            ).stdout)
            self.assertEqual((ph, False), (out["phase"], out["timing_gap"]))

        # 无起点 begin 的 timing_gap 披露（不写 spent: 0）
        subprocess.run(["node", str(USAGE), "--project-root", str(repo), "--feature", "AR88", "--begin", "--step", "story"], check=True, env=self.env, capture_output=True)
        rep88 = repo / "doc" / "features" / "AR88" / "spec" / "reports"
        rep88.mkdir(parents=True, exist_ok=True)
        (rep88 / "summary.json").write_text(json.dumps({
            "verdict": "PASS", "closure_status": "closed", "gate_fingerprint": "3.1.0:s06",
            "closure_commit": {"schema_version": "1.0", "committed_at": t0.isoformat().replace("+00:00", "Z")},
        }), encoding="utf-8")
        design_kit.write_native_evidence(repo, "AR88", ["spec"], ACCESS)
        gap_out = json.loads(subprocess.run(
            ["node", str(USAGE), "--project-root", str(repo), "--feature", "AR88", "--finalize", "--phase", "spec"],
            check=True, env=self.env, capture_output=True, text=True,
        ).stdout)
        self.assertTrue(gap_out["timing_gap"])
        self.assertEqual({}, gap_out["recorded"])

        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "usage-s06"], check=True, env=self.env)
        before_repo_usage = (repo / "doc" / "usage.json").read_bytes()
        st_proc = subprocess.run([sys.executable, str(STATS), "collect", "--project-root", str(repo)],
                                 capture_output=True, text=True, encoding="utf-8", check=True, env=self.env)
        st_res = json.loads(st_proc.stdout)
        self.assertTrue(st_res["ok"], st_res)
        self.assertEqual(before_repo_usage, (repo / "doc" / "usage.json").read_bytes())
        facts = json.loads(Path(st_res["facts"]).read_text(encoding="utf-8"))
        self.assertEqual(2, len(facts["requirements"]))

    def test_r4_real_fetch_review_out_dir_h_self_as_b_rejection_unproven_b_and_not_carried(self) -> None:
        """R4 专项：真实 fetch.js 字符串 review_out 目录分类、publish.json 自动解析 B、禁 H 自指为 B 与非发布备份凑 B、
        rulingEvidenceProblems 按 snapshot 字节核对、以及 close 输出 review_inputs_not_carried。"""
        fid = "AR96005"
        feat = self._register_baseline_story(fid, system=True)
        _, prep_arch, _ = _cli(self.root, "publish", "--feature", fid, "--archive", "--prepare", env=self.env)
        c_arch, arch_out, arch_raw = _cli(
            self.root, "publish", "--feature", fid, "--archive", "--token", "tok-s06",
            "--reply", json.dumps({"basis": prep_arch["publish"]["basis"], "choice": "overwrite", "reply": "覆盖远端初始草稿建立正式副本 B"}),
            env=self.env,
        )
        self.assertEqual((0, True), (c_arch, arch_out.get("ok")), arch_raw)
        b_sha = _sha((feat / ".backups" / "published" / "story.md").read_bytes())

        # 构造非发布局部备份 .backups/local/fake.md 与真实 fetch.js 形态的 fetched.json（review_out 为字符串目录，items 在顶层数组）
        fake_local = feat / ".backups" / "local" / "fake.md"
        fake_local.parent.mkdir(parents=True, exist_ok=True)
        fake_local.write_text("# 局部草稿不得冒充 B\n", encoding="utf-8")
        rev_dir = feat / "inbox" / "review" / "fetch-blh"
        rev_dir.mkdir(parents=True, exist_ok=True)
        ar_h = "# 审稿改稿 H（未带 base_sha256）\n".encode("utf-8")
        self_h = "# 自指作弊稿\n".encode("utf-8")
        fb_h = "# 局部备份作弊稿\n".encode("utf-8")
        (rev_dir / "AR-design.md").write_bytes(ar_h)
        (rev_dir / "review.md").write_bytes(self_h)
        (rev_dir / "review-feedback.md").write_bytes(fb_h)
        (rev_dir / ".receipt.json").write_text(json.dumps({
            "items": [
                {"name": "AR-design.md", "saved": "inbox/review/fetch-blh/AR-design.md", "sha256": _sha(ar_h), "origin": "remote-review"},
                {"name": "design-review.md", "saved": "inbox/review/fetch-blh/review.md", "sha256": _sha(self_h), "base_sha256": _sha(self_h), "base_path": "inbox/review/fetch-blh/review.md"},
                {"name": "review-feedback.md", "saved": "inbox/review/fetch-blh/review-feedback.md", "sha256": _sha(fb_h), "base_sha256": _sha(fake_local.read_bytes()), "base_path": ".backups/local/fake.md"},
                {"name": "review-extra.md", "saved": "inbox/review/fetch-blh/missing-item.md", "status": "failed", "note": "远端读取超时"},
            ],
        }, ensure_ascii=False), encoding="utf-8")
        (feat / "AR" / "story-src" / "fetched.json").write_text(json.dumps({
            "mode": "fetch", "reqNo": fid, "parentNo": f"SR-{fid}", "rrNo": f"RR-{fid}",
            "fetchedAt": (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat().replace("+00:00", "Z"),
            "delivery_return": True,
            "review_out": "inbox/review/fetch-blh",
            "items": [
                {"name": "AR-design.md", "saved": "inbox/review/fetch-blh/AR-design.md", "sha256": _sha(ar_h), "origin": "remote-review", "status": "fetched"},
                {"name": "design-review.md", "saved": "inbox/review/fetch-blh/review.md", "sha256": _sha(self_h), "base_sha256": _sha(self_h), "base_path": "inbox/review/fetch-blh/review.md", "status": "fetched"},
                {"name": "review-feedback.md", "saved": "inbox/review/fetch-blh/review-feedback.md", "sha256": _sha(fb_h), "base_sha256": _sha(fake_local.read_bytes()), "base_path": ".backups/local/fake.md", "status": "fetched"},
                {"name": "review-extra.md", "saved": "inbox/review/fetch-blh/missing-item.md", "status": "failed", "note": "远端读取超时"},
            ],
        }, ensure_ascii=False), encoding="utf-8")

        r_in = self._confirm_update_inputs(fid, env=self.env)
        ar_in = next(x for x in r_in["review_inputs"] if x.get("system_item") == "AR-design.md")
        self.assertEqual(("fetched", "remote-review"), (ar_in["status"], ar_in["origin"]), ar_in)

        c_pr, prep, raw_p = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "materials", env=self.env)
        self.assertEqual((0, True), (c_pr, prep.get("ok")), raw_p)
        rid = prep["update"]
        bases = prep["comparison_bases"]
        b_ar = next(b for b in bases if b["system_item"] == "AR-design.md")
        self.assertEqual(("resolved", b_sha), (b_ar["status"], b_ar["base_sha256"]), b_ar)
        b_self = next(b for b in bases if b["system_item"] == "design-review.md")
        self.assertEqual("unresolved", b_self["status"], "禁止将 H（inbox/）自指或误判为 B")
        b_fake = next(b for b in bases if b["system_item"] == "review-feedback.md")
        self.assertEqual("unresolved", b_fake["status"], "禁止使用非发布备份 .backups/local/ 编造 B")

        # feedback 引 review_inputs 时核对快照字节（篡改 inbox 工作副本即拒）
        fb_file = feat / "AR" / "story-src" / "updates" / rid / "design-feedback.json"
        st_rev = json.loads((feat / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))["blueprint"]["revision"]
        fb_file.write_text(json.dumps({
            "artifact": "blueprint-review-feedback@1", "blueprint_id": fid, "component_id": "WalletMain", "source_revision": st_rev,
            "items": [{
                "feedback_id": "fb-r4", "kind": "authoritative_ruling", "source_revision": st_rev,
                "target_ref": f"blueprint:{fid}", "body": "采纳远端审稿裁决",
                "authority": {"owner": "架构师", "role": "reviewer"},
                "decision": {"verdict": "accept", "rationale": "同意"},
                "evidence_refs": ["inbox/review/fetch-blh/AR-design.md"],
            }],
        }, ensure_ascii=False), encoding="utf-8")
        (rev_dir / "AR-design.md").write_text("# prepare 后被外部覆盖\n", encoding="utf-8")
        _, r_fb_bad, _ = _cli(self.root, "update", "--feature", fid, "--action", "feedback", env=self.env)
        self.assertTrue(any("摘要漂移" in p for p in r_fb_bad.get("problems", [])), r_fb_bad)
        (rev_dir / "AR-design.md").write_bytes(ar_h)

        # prepare 后新到的评审稿与 prepare 时失败件都应进 review_inputs_not_carried
        (rev_dir / "late-note.md").write_text("# prepare 后晚到批注\n", encoding="utf-8")
        (feat / "AR" / "story-src" / "updates" / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        c_cl, r_cl, raw_cl = _cli(self.root, "update", "--feature", fid, "--action", "close", env=self.env)
        self.assertEqual((0, "closed"), (c_cl, r_cl.get("status")), raw_cl)
        not_carried = r_cl.get("review_inputs_not_carried") or []
        nc_paths = {(x.get("system_item"), x.get("path")) for x in not_carried}
        self.assertIn(("review-extra.md", "inbox/review/fetch-blh/missing-item.md"), nc_paths, not_carried)
        failed_nc = next(x for x in not_carried if x.get("system_item") == "review-extra.md")
        self.assertEqual("failed", failed_nc.get("status"), failed_nc)
        self.assertTrue(any((x.get("path") or "").endswith("late-note.md") or (x.get("path") or "").endswith("AR-design.md") for x in not_carried), not_carried)

    def test_r5_closure_moment_clock_idempotent_and_kt_readonly(self) -> None:
        """R5 专项：闭环耗时按 summary closure_commit.committed_at 结算（120s 而非 finalize 600s）、重入幂等，且 knowledge-task CLI 零写入 usage。"""
        kt_script = DEV_EXT / "base" / "hooks" / "shared" / "knowledge-task.mjs"
        before_u = (self.root / "doc" / "usage.json").read_bytes() if (self.root / "doc" / "usage.json").exists() else None
        p_kt = subprocess.run(
            ["node", str(kt_script), "--project-root", str(self.root), "--blueprint", "wallet-balance-refresh", "--action", "design", "--audience", "author"],
            cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", timeout=120, env=self.env,
        )
        # 无论 blueprint 是否在空 work 中存在，不得写 usage.json / .usage-state.json
        after_u = (self.root / "doc" / "usage.json").read_bytes() if (self.root / "doc" / "usage.json").exists() else None
        self.assertEqual(before_u, after_u)
        self.assertNotEqual(999, p_kt.returncode)

        repo = self.root / "r5repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@x"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], check=True, env=self.env)
        link_framework(repo)
        (repo / "doc" / "extensions" / "devops" / "manifest.yaml").parent.mkdir(parents=True, exist_ok=True)
        (repo / "framework.config.json").write_text('{"project_name":"W","paths":{"features_dir":"doc/features"}}\n', encoding="utf-8")
        shutil.copy2(DEV_EXT / "manifest.yaml", repo / "doc" / "extensions" / "devops" / "manifest.yaml")
        (repo / ".gitignore").write_text("framework/\ndoc/features/\n", encoding="utf-8")
        t0 = datetime(2026, 11, 5, 10, 0, 0, tzinfo=timezone.utc)
        eb = {**self.env, "USAGE_NOW_ISO": t0.isoformat().replace("+00:00", "Z")}
        subprocess.run(["node", str(USAGE), "--project-root", str(repo), "--feature", "AR55", "--begin", "--step", "spec"], check=True, env=eb, capture_output=True)
        rep = repo / "doc" / "features" / "AR55" / "spec" / "reports"
        rep.mkdir(parents=True, exist_ok=True)
        rcp = repo / "doc" / "features" / "AR55" / "spec" / "receipt.json"
        rcp.write_text('{"ok":true}', encoding="utf-8")
        (rep / "summary.json").write_text(json.dumps({
            "verdict": "PASS", "closure_status": "closed", "gate_fingerprint": "3.1.0:r5",
            "closure_commit": {"schema_version": "1.0", "committed_at": (t0 + timedelta(seconds=120)).isoformat().replace("+00:00", "Z"), "receipt_path": "doc/features/AR55/spec/receipt.json"},
        }), encoding="utf-8")
        design_kit.write_native_evidence(repo, "AR55", ["spec"], ACCESS)
        ef600 = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=600)).isoformat().replace("+00:00", "Z")}
        fin1 = json.loads(subprocess.run(["node", str(USAGE), "--project-root", str(repo), "--feature", "AR55", "--finalize", "--phase", "spec"], check=True, env=ef600, capture_output=True, text=True).stdout)
        self.assertEqual(120, fin1["recorded"]["spent"])
        ef900 = {**self.env, "USAGE_NOW_ISO": (t0 + timedelta(seconds=900)).isoformat().replace("+00:00", "Z")}
        fin2 = json.loads(subprocess.run(["node", str(USAGE), "--project-root", str(repo), "--feature", "AR55", "--finalize", "--phase", "spec"], check=True, env=ef900, capture_output=True, text=True).stdout)
        self.assertEqual(120, fin2["recorded"]["spent"])

    def test_r2_unregistered_published_copy_rejected_q4a_gitkeep_and_q4b_rejected_prepare_zero_usage(self) -> None:
        """S07 R2 + 整版评审 Q4a/Q4b：
        1) .backups/published/ 下未正式登记的 H 副本不得自证为共同底稿 B（保留 unresolved 与 L/H）；
        2) inbox/.gitkeep 不在 update --inputs 中报 pending；
        3) 被拒的 update --action prepare / inputs 前后对 doc/usage.json 零写入 starts，成功开轮才写真实起点。"""
        fid = "AR96009"
        feat = self._register_baseline_story(fid, system=True)
        # Q4b: prepare BEFORE fetch rejects (exit=1) and MUST write zero starts in .usage-state.json / doc/usage.json
        u_path = self.root / "doc" / "usage.json"
        u_state_path = self.root / "doc" / "features" / ".usage-state.json"

        def _update_starts() -> dict[str, str]:
            if not u_state_path.exists():
                return {}
            st = json.loads(u_state_path.read_text(encoding="utf-8"))
            return {
                k: v["starts"]["story update"]
                for k, v in st.items()
                if isinstance(v, dict) and k.startswith(f"{fid}-") and "story update" in (v.get("starts") or {})
            }

        before_u = json.loads(u_path.read_text(encoding="utf-8")) if u_path.exists() else {}
        before_starts = _update_starts()
        e_0901 = {**self.env, "USAGE_NOW_ISO": "2026-11-01T09:01:00Z"}
        c_rej, r_rej, _ = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "documents", env=e_0901)
        self.assertEqual(1, c_rej, r_rej)
        after_rej_u = json.loads(u_path.read_text(encoding="utf-8")) if u_path.exists() else {}
        self.assertEqual(before_u, after_rej_u)
        self.assertEqual(before_starts, _update_starts())

        # Q4a: inbox/.gitkeep ignored by import AND by update --action inputs
        (feat / "inbox" / ".gitkeep").write_text("", encoding="utf-8")
        # Fetch review H without prior archive/publish registration -> no official B exists; plant unregistered copy in .backups/published/
        rev_dir = feat / "inbox" / "review" / "fetch-unreg"
        rev_dir.mkdir(parents=True, exist_ok=True)
        h_bytes = "# 远端独立改稿 H（无正式登记底稿）\n".encode("utf-8")
        h_sha = _sha(h_bytes)
        (rev_dir / "AR-design.md").write_bytes(h_bytes)
        fake_pub = feat / ".backups" / "published" / "local-copy-of-H.md"
        fake_pub.parent.mkdir(parents=True, exist_ok=True)
        fake_pub.write_bytes(h_bytes)
        (rev_dir / ".receipt.json").write_text(json.dumps({
            "items": [{
                "name": "AR-design.md", "saved": "inbox/review/fetch-unreg/AR-design.md",
                "sha256": h_sha, "base_sha256": h_sha,
                "base_path": ".backups/published/local-copy-of-H.md",
                "base_source": "unregistered local copy of H",
            }],
        }, ensure_ascii=False), encoding="utf-8")
        (feat / "AR" / "story-src" / "fetched.json").write_text(json.dumps({
            "mode": "fetch", "reqNo": fid, "parentNo": f"SR-{fid}", "rrNo": f"RR-{fid}",
            "fetchedAt": (datetime.now(timezone.utc) + timedelta(seconds=10)).isoformat().replace("+00:00", "Z"),
            "delivery_return": True,
            "review_out": "inbox/review/fetch-unreg",
        }, ensure_ascii=False), encoding="utf-8")

        e_0905 = {**self.env, "USAGE_NOW_ISO": "2026-11-01T09:05:00Z"}
        # Q4b second check: prepare BEFORE inputs (without confirmation) also rejects cleanly with zero usage start
        c_rej2, _, _ = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "documents", env=e_0901)
        self.assertEqual(1, c_rej2)
        after_rej2_u = json.loads(u_path.read_text(encoding="utf-8")) if u_path.exists() else {}
        self.assertEqual(before_u, after_rej2_u)
        self.assertEqual(before_starts, _update_starts())

        # Now legitimate inputs succeeds -> Q4a: pending is [] despite .gitkeep; Q4b: start timestamp recorded as 09:05:00Z (not 09:01:00Z)
        r_in = self._confirm_update_inputs(fid, env=e_0905)
        self.assertEqual([], r_in["pending"], r_in)
        starts_after_in = _update_starts()
        self.assertEqual(["2026-11-01T09:05:00.000Z"], list(starts_after_in.values()), starts_after_in)

        c_pr, prep, raw_pr = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "documents", env=e_0905)
        self.assertEqual((0, True), (c_pr, prep.get("ok")), raw_pr)
        b_entry = next(b for b in prep["comparison_bases"] if b["system_item"] == "AR-design.md")
        self.assertEqual(("unresolved", None), (b_entry["status"], b_entry["base_sha256"]), b_entry)
        self.assertIn("保留 L 与 H 原件", b_entry["provenance"])

    def test_rc8_r5_open_update_resume_card_and_obsolete_refs_cleaned(self) -> None:
        """rc.8 整版 R5：
        1) 开轮（comparison_bases 含 unresolved 且尚无 update-notes.md）时 `next` 指向 `update --status`（不盲推 `update --close`），
           且卡片引向 `phases/update.md`、`record.json`、`before/`；
        2) 补齐 `update-notes.md` 但 `requested_result=documents` 下 `AR/story.md` 已改尚未重审登记时，仍推 `update --status` 提示重审登记；
        3) 重审并 `publish --register` 后，`next` 推进到 `update --close` 且可执行收口；
        4) `phases/update.md` 与 `next-driver.mjs` 已清退 `更新」⓪`、`更新」②`、`update/SKILL`。"""
        fid = "AR96010"
        feat = self._register_baseline_story(fid, system=True)
        rev_dir = feat / "inbox" / "review" / "fetch-r5-open"
        rev_dir.mkdir(parents=True, exist_ok=True)
        h_bytes = "# 远端审稿修改 H\n\n需合并处理。\n".encode("utf-8")
        h_sha = _sha(h_bytes)
        (rev_dir / "AR-design.md").write_bytes(h_bytes)
        (rev_dir / ".receipt.json").write_text(json.dumps({
            "items": [{"name": "AR-design.md", "saved": "inbox/review/fetch-r5-open/AR-design.md", "sha256": h_sha, "base_sha256": h_sha}],
        }, ensure_ascii=False), encoding="utf-8")
        (feat / "AR" / "story-src" / "fetched.json").write_text(json.dumps({
            "mode": "fetch", "reqNo": fid, "parentNo": f"SR-{fid}", "rrNo": f"RR-{fid}",
            "fetchedAt": (datetime.now(timezone.utc) + timedelta(seconds=15)).isoformat().replace("+00:00", "Z"),
            "delivery_return": True, "review_out": "inbox/review/fetch-r5-open",
        }, ensure_ascii=False), encoding="utf-8")
        self._confirm_update_inputs(fid, env=self.env)

        c_pr, prep, raw_pr = _cli(self.root, "update", "--feature", fid, "--action", "prepare", "--result", "documents", env=self.env)
        self.assertEqual((0, True), (c_pr, prep.get("ok")), raw_pr)
        rid = prep["update"]

        # 1) Open update before notes: MUST NOT recommend update --close
        c_n1, n1, raw_n1 = _cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "update", "update --status"), (c_n1, n1.get("stage"), n1.get("next")), raw_n1)
        card1 = n1["card"]
        for tok in ("phases/update.md", f"updates/{rid}/record.json", f"updates/{rid}/before/", "unresolved", "update-notes.md"):
            self.assertIn(tok, card1)
        self.assertNotIn("update/SKILL", card1)

        # 2) Write update-notes.md, but edit AR/story.md without re-review/register yet -> still NOT update --close
        notes_p = feat / "AR" / "story-src" / "updates" / rid / "update-notes.md"
        notes_p.write_text(NOTES, encoding="utf-8")
        story_p = feat / "AR" / "story.md"
        story_p.write_text(story_p.read_text(encoding="utf-8").replace("保护账户安全，超限即拒绝。", "保护资金与账户安全，超限即拒绝。"), encoding="utf-8")
        c_n2, n2, raw_n2 = _cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "update", "update --status"), (c_n2, n2.get("stage"), n2.get("next")), raw_n2)
        card2 = n2["card"]
        self.assertIn("publish --register", card2)

        # 3) Re-project + check --draft + continue story_review + publish --register -> next now recommends update --close, and close succeeds
        mat = json.loads((feat / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        self._write_and_register_story(fid, mat, custom_line="采用前置校验拦截超限请求，保障资金与账户安全。", invocation="sr-r5-2", env=self.env)

        c_n3, n3, raw_n3 = _cli(self.root, "next", "--feature", fid, env=self.env)
        self.assertEqual((0, "update", "update --close"), (c_n3, n3.get("stage"), n3.get("next")), raw_n3)
        c_cl, r_cl, raw_cl = _cli(self.root, "update", "--feature", fid, "--action", "close", env=self.env)
        self.assertEqual((0, "closed"), (c_cl, r_cl.get("status")), raw_cl)

        # 4) Obsolete update refs cleaned across update.md and next-driver.mjs
        upd_md = (DEV_EXT / "base" / "skills" / "story" / "phases" / "update.md").read_text(encoding="utf-8")
        nd_js = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "next-driver.mjs").read_text(encoding="utf-8")
        for bad in ("更新」⓪", "更新」②", "update/SKILL"):
            self.assertNotIn(bad, upd_md)
            self.assertNotIn(bad, nd_js)
        self.assertIn("story.js fetch", upd_md)
        self.assertIn("paths.fetch_batch", upd_md)
        self.assertIn("paths.inbox", upd_md)


if __name__ == "__main__":
    unittest.main()
