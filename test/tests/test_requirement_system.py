"""本地需求系统替身：一个目录就是一套需求系统，一个子目录就是一张单。

外网 demo 用 `story.js` 屏蔽内网需求系统。它读一个真实存在的目录：取材把上游正文写进来源收件箱下的
取材批次、查无此单会停住、归档覆盖系统正文之前把系统上那一版备份到需求目录的 `.backups/cloud/`、
restore 用那份备份恢复系统正文。这里判的就是这几件事（KM-1…KM-4），因为它们是被测模型在实跑里
唯一能观察到的「系统行为」。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml
from ext_workspace import DEV_EXT, link_framework

import design_fixture  # ext_workspace 导入时已把 test/scripts 放进 sys.path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = DEV_EXT / "adapters" / "scripts"
STORY_JS = SCRIPTS / "story.js"

AR = "AR70001"
SR = "SR70001"
RR = "RR70001"
TOKEN = "token"

PRD_TEXT = "# 产品需求正文\n\n用户要的是这一段。\n"
SR_TEXT = "# 系统设计正文\n\n分工写在这一段。\n"
AR_TEXT = "# 系统预填的开发需求\n\n上游先填了一版。\n"
DESIGN_REVIEW_TEXT = "# 蓝图评审投影\n\n完整技术契约在这一份。\n"
CHAPTERS = json.loads((DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
    b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tree(root: Path) -> dict[str, bytes]:
    """目录里此刻的全部文件（相对路径 → 字节）；目录不存在即空。"""
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def receipt_of(proc: subprocess.CompletedProcess) -> dict:
    """命令 stdout 最后一行 JSON；没有 JSON 行即空字典。"""
    line = [l for l in proc.stdout.splitlines() if l.strip().startswith("{")]
    return json.loads(line[-1]) if line else {}


class SystemCase(unittest.TestCase):
    """每个用例一套独立的需求系统与工作区——系统状态会被 archive 改写。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.system = root / "system"
        self.project = root / "project"
        self.feature = self.project / "doc" / "features" / AR
        for no, detail in (
            (RR, {"reqNo": RR, "type": "RR", "title": "产品需求"}),
            (SR, {"reqNo": SR, "type": "SR", "title": "系统设计", "rrNo": RR}),
            (AR, {"reqNo": AR, "type": "AR", "title": "开发需求",
                  "parentNo": SR, "rrNo": RR}),
        ):
            (self.system / no).mkdir(parents=True)
            (self.system / no / "detail.json").write_text(
                json.dumps(detail, ensure_ascii=False), encoding="utf-8")
        (self.system / RR / "prd.md").write_text(PRD_TEXT, encoding="utf-8")
        (self.system / SR / "design.md").write_text(SR_TEXT, encoding="utf-8")
        (self.system / AR / "design.md").write_text(AR_TEXT, encoding="utf-8")

    def receipt(self, proc: subprocess.CompletedProcess) -> dict:
        line = [l for l in proc.stdout.splitlines() if l.strip().startswith("{")]
        self.assertTrue(line, f"stdout 里没有回执 JSON：{proc.stdout}\n{proc.stderr}")
        return json.loads(line[-1])

    def batch(self) -> Path:
        return self.feature / "inbox" / "fetch-test"

    def receipt_file(self) -> dict:
        return json.loads((self.feature / "AR" / "story-src" / "fetched.json").read_text(encoding="utf-8"))


def _env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items()
            if k != "STORY_REQUIREMENT_SYSTEM_DIR"}


def _must(code: int, raw: str, what: str) -> None:
    if code != 0:
        raise AssertionError(f"{what}没有成立（退出码 {code}）：{raw}")


class PublishedSystem:
    """一份真实发布链的建场：装好扩展的临时消费工程、本地需求系统替身，以及经真实前台正式登记的 Story。

    归档与恢复的授权（`AR/story-src/publish.json`）由产品自己写：这里只走真实入口——取材、登记、冲突提问、人答、
    准备与归档/恢复；测试不手写交付清单，也不替产品判定该发哪几件。
    """

    def __init__(self, tmp: Path, *, design_reference: bool) -> None:
        self.root = tmp / "work"
        self.system = tmp / "system"
        self.env = {**_env(), "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system)}
        devops = self.root / "doc" / "extensions" / "devops"
        self.cli_script = devops / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
        self.access = devops / "base" / "hooks" / "shared" / "framework-access.mjs"
        self.adapter_script = devops / "adapters" / "scripts" / "story.js"
        self.feature = self.root / "doc" / "features" / AR
        self.story = self.feature / "AR" / "story.md"
        self.projection = self.feature / "blueprint" / "component-blueprint.review.md"
        self.manifest = self.feature / "AR" / "story-src" / "publish.json"
        self.fetched = self.feature / "AR" / "story-src" / "fetched.json"
        self.remote_draft = self.system / AR / "design.md"
        self._install()
        self._seed_system(design_reference)
        self._register()

    def _install(self) -> None:
        """按消费工程的布局装好开发源机制包与 demo 的对接脚本，并接入被测 Framework。"""
        self.root.mkdir(parents=True)
        (self.root / "framework.config.json").write_text(json.dumps({
            "schema_version": "2.0", "project_name": "WalletDemo",
            "project_profile": {"name": "hmos-app"},
            "paths": {"extension_dir": "doc/extensions", "features_dir": "doc/features"},
        }, indent=2) + "\n", encoding="utf-8")
        link_framework(self.root)
        ext = self.root / "doc" / "extensions"
        ext.mkdir(parents=True, exist_ok=True)
        (ext / "manifest.yaml").write_text(
            'schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n', encoding="utf-8")
        devops = ext / "devops"
        shutil.copytree(DEV_EXT / "base", devops / "base", dirs_exist_ok=True)
        shutil.copytree(DEV_EXT / "adapters", devops / "adapters", dirs_exist_ok=True)
        shutil.copy2(DEV_EXT / "manifest.yaml", devops / "manifest.yaml")
        knowledge = devops / "knowledge"
        (knowledge / "facts").mkdir(parents=True, exist_ok=True)
        (knowledge / "facts" / "wallet-facts.md").write_text(
            "---\nname: wallet-facts\nkind: facts\nform: facets\napplies_when: 单日消费限额与 WalletMain 规则\n---\n\n"
            "# WalletMain\n\n## 1. 基础职责\n\nWalletMain 模块负责余额展示与限额校验。\n", encoding="utf-8")
        (knowledge / "manifest.yaml").write_text(
            "entries:\n  - {path: facts/wallet-facts.md, enabled: true}\n", encoding="utf-8")

    def _seed_system(self, design_reference: bool) -> None:
        """本地需求系统替身：三张单与各自正文；系统合同决定要不要设计参考附件。"""
        for no, detail in (
            (RR, {"reqNo": RR, "type": "RR", "title": "产品需求"}),
            (SR, {"reqNo": SR, "type": "SR", "title": "系统设计", "rrNo": RR}),
            (AR, {"reqNo": AR, "type": "AR", "title": "开发需求", "parentNo": SR, "rrNo": RR,
                  "design_reference_required": design_reference}),
        ):
            (self.system / no).mkdir(parents=True)
            (self.system / no / "detail.json").write_text(json.dumps(detail, ensure_ascii=False), encoding="utf-8")
        (self.system / RR / "prd.md").write_text(PRD_TEXT, encoding="utf-8")
        (self.system / SR / "design.md").write_text(SR_TEXT, encoding="utf-8")
        (self.system / AR / "design.md").write_text(AR_TEXT, encoding="utf-8")

    def cli(self, *args: str) -> tuple[int, dict, str]:
        proc = subprocess.run(
            ["node", str(self.cli_script), *args, "--project-root", str(self.root), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
            cwd=str(self.root), env=self.env)
        raw = (proc.stdout or "") + (proc.stderr or "")
        lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
        try:
            return proc.returncode, json.loads(lines[-1] if lines else proc.stdout), raw
        except json.JSONDecodeError:
            return proc.returncode, {}, raw

    def adapter(self, *args: str) -> subprocess.CompletedProcess:
        """直接请求对接脚本：真实进程、真实参数。"""
        return subprocess.run(
            ["node", str(self.adapter_script), *args, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            cwd=str(self.root), env=self.env)

    def fetch(self, batch: str) -> subprocess.CompletedProcess:
        return self.adapter("fetch", AR, TOKEN, "--out", str(self.feature / "inbox" / batch))

    def manifest_doc(self) -> dict:
        return json.loads(self.manifest.read_text(encoding="utf-8"))

    def fetched_doc(self) -> dict:
        return json.loads(self.fetched.read_text(encoding="utf-8"))

    def authorize_archive(self) -> dict:
        """真实授权：前台准备交付清单；远端与基线不同时由产品提问，人答确认覆盖后再准备。"""
        code, out, raw = self.cli("publish", "--feature", AR, "--archive", "--prepare")
        prepared = out.get("publish", {})
        if prepared.get("conflict"):
            answer = self.feature / "AR" / "story-src" / "ans-archive.json"
            answer.write_text(json.dumps({"id": "archive-overwrite", "basis": prepared["basis"],
                                          "choice": "overwrite", "reply": "已核对远端草稿，确认覆盖。"},
                                         ensure_ascii=False), encoding="utf-8")
            code, _, raw = self.cli("decide", "--feature", AR, "--input", str(answer))
            _must(code, raw, "覆盖授权的人答")
            code, out, raw = self.cli("publish", "--feature", AR, "--archive", "--prepare")
            prepared = out.get("publish", {})
        if code != 0 or not prepared.get("publishable"):
            raise AssertionError(f"发布准备没有成立：{raw}")
        return prepared

    def _register(self) -> None:
        """用真实前台走完取材、导入、范围确认、蓝图准入、成文、独立审查与正式登记。"""
        code, _, raw = self.cli("next", "--feature", AR)
        _must(code, raw, "初始化")
        proc = self.fetch("fetch-init")
        _must(proc.returncode, proc.stdout + proc.stderr, "取材")
        inbox = self.feature / "inbox"
        (inbox / "shot.png").write_bytes(PNG_1X1)
        classify = inbox / ".classify.json"
        classes = json.loads(classify.read_text(encoding="utf-8")) if classify.is_file() else {}
        classes["shot.png"] = "UX"
        classify.write_text(json.dumps(classes, ensure_ascii=False), encoding="utf-8")
        code, _, raw = self.cli("import", "--feature", AR)
        _must(code, raw, "导入")
        design_fixture.write_gaps(self.feature / "AR" / "story-src")
        code, ask, raw = self.cli("next", "--feature", AR)
        _must(code, raw, "材料关卡")
        answer = self.feature / "AR" / "story-src" / "ans-materials.json"
        answer.write_text(json.dumps({"id": ask["question"], "basis": ask["basis"], "choice": "confirm_scope",
                                      "reply": "确认材料"}, ensure_ascii=False), encoding="utf-8")
        code, _, raw = self.cli("decide", "--feature", AR, "--input", str(answer))
        _must(code, raw, "范围确认")
        materials = json.loads((self.feature / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        reading = next(it["reading"]["path"] for it in materials["items"] if it["class"] == "RR")
        shot = next(a["path"] for it in materials["items"] for a in it.get("assets", []))
        scope = self.feature / "scope.json"
        scope.write_text(json.dumps([{"item_id": "req-limit", "kind": "requirement", "source": reading,
                                      "authority": {"owner": "产品负责人", "formality": "formal_requirement"}}],
                                    ensure_ascii=False), encoding="utf-8")
        code, _, raw = self.cli("import", "--feature", AR, "--scope", str(scope), "--component", "WalletMain")
        _must(code, raw, "范围条目")

        design_fixture.install_blueprint(self.root, AR, self.access, judgements=[], exact=False, consume=True, projection=False)
        blueprint = self.feature / "blueprint" / "component-blueprint.yaml"
        doc = yaml.safe_load(blueprint.read_text(encoding="utf-8"))
        doc["discovery"]["inputs"]["knowledge_context"] = design_fixture.knowledge_context(self.root, self.access)
        candidate = self.feature / "blueprint" / "cand.yaml"
        candidate.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        code, prepared, raw = self.cli("review", "--feature", AR, "--prepare", "--candidate", str(candidate),
                                       "--provider", "blueprint-reader")
        _must(code, raw, "蓝图质询准备")
        reply = self.root / prepared["reply"]
        reply.parent.mkdir(parents=True, exist_ok=True)
        reply.write_text(json.dumps({"items": [{**it, "disposition": "answered_with_evidence"}
                                               for it in doc["review_summary"]["questioning"]["items"]]},
                                    ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        code, _, raw = self.cli("review", "--feature", AR, "--receive", "--task", prepared["task"],
                                "--completion", json.dumps({"invocation": "inv-blueprint", "state": "completed"}),
                                "--receipt", json.dumps({"status": "ok", "report_path": "reply.md",
                                                         "sha256": sha256_hex(reply.read_bytes()), "blocker_count": 0}),
                                "--provider", "blueprint-reader")
        _must(code, raw, "蓝图质询回执")
        code, _, raw = self.cli("review", "--feature", AR, "--admit", "--candidate", prepared["candidate"])
        _must(code, raw, "蓝图准入")

        code, _, raw = self.cli("project", "--feature", AR)
        _must(code, raw, "十章骨架")
        self._write_story(materials, shot)
        code, _, raw = self.cli("project", "--feature", AR)
        _must(code, raw, "成文同步")
        code, _, raw = self.cli("check", "--feature", AR)
        _must(code, raw, "成文检查")
        code, task, raw = self.cli("review", "--feature", AR, "--prepare", "--reader", "task")
        _must(code, raw, "独立审查准备")
        report = self.root / task["report"]
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(f"content_key: {task['contentKey']}\nconclusion: pass\nenhance_figures: none\n\n"
                          "## 第一章首答\n\n首章界定了单日消费限额与超限拦截。\n\n## 审查发现\n\n- 逻辑完整。\n",
                          encoding="utf-8")
        code, _, raw = self.cli("review", "--feature", AR, "--receive", "--task", task["task"],
                                "--completion", json.dumps({"invocation": "inv-story", "state": "completed"}),
                                "--receipt", json.dumps({"status": "ok", "report_path": report.name,
                                                         "sha256": sha256_hex(report.read_bytes()), "blocker_count": 0}),
                                "--executor", "offline-story-reader")
        _must(code, raw, "独立审查回执")
        code, _, raw = self.cli("publish", "--feature", AR, "--register")
        _must(code, raw, "正式登记")

    def _write_story(self, materials: dict, shot: str) -> None:
        """按十章合同写全正文：正式图用 Mermaid，界面图引用导入后的那张原件。"""
        story = self.story.read_text(encoding="utf-8")
        diagram = "```mermaid\nflowchart TD\n  A[提交消费] --> B{未超限}\n  B -->|是| C[扣款成功]\n  B -->|否| D[提示超限]\n```\n\n"
        body = {
            "背景": "单日消费限额保护账户安全，超限即拒绝。",
            "术语": "单日限额指自然日累计支付上限，就近一句话说明即可。",
            "范围": "本需求覆盖单日限额校验与超限提示，不涉及年度限额。",
            "业务方案": "### 方案规则\n\n采用前置校验拦截超限请求，保障资金安全。",
            "业务流程": f"### 消费与限额流转\n\n消费请求先核限额再扣款：\n\n{diagram}结果未知时按原单号查询终态，不重发支付。\n\n![消费限额页](../{shot})",
            "功能说明": "### 限额校验\n\n超出日限额时拒绝支付并展示具体差额。",
            "异常与恢复": "查询无回应时保留原请求号等待查询确认，禁止重发扣款。",
            "验收": "### 验收条目\n\n| 编号 | 场景与前置 | 触发动作 | 通过条件 | 预期结果 | 观察对象 | 负责方 |\n|---|---|---|---|---|---|---|\n| AC-1 | 设置日限额 100 元 | 提交 120 元消费 | 页面提示超出日限额且账户余额未扣减 | 提示超出日限额且未扣款 | 消费结果页与余额 | 钱包客户端与服务端 |",
            "交付与上线": "### 交付物\n\n| 交付物 | 给谁 | 做什么用 |\n|---|---|---|\n| 限额功能说明 | 评审人 | 核对业务行为与验收 |",
        }
        appendix = story[story.index("<!-- story-build:chapter 10-appendix -->"):]
        chapters = [f"<!-- story-build:chapter {ch['id']} -->\n## {ch['title']}\n\n{body[ch['title']]}\n"
                    for ch in CHAPTERS["chapters"] if ch["id"] != "10-appendix"]
        appendix = appendix.replace("<!-- 待写：附录 -->\n\n", "")
        appendix = appendix.replace("#### 10.1.1 端云接口\n", "#### 10.1.1 端云接口\n\n按蓝图沿用既有消费鉴权接口。\n")
        appendix = appendix.replace("#### 10.1.2 数据与存储\n", "#### 10.1.2 数据与存储\n\n沿用账户日限额本地字段。\n")
        appendix = appendix.replace("### 10.2 规约\n", "### 10.2 规约\n\n无新增激活规约义务。\n")
        appendix = appendix.replace("### 10.3 埋点\n", "### 10.3 埋点\n\n不涉及新增埋点事件。\n")
        rows = [f"| [{it.get('title') or it['id']}](<../{it['reading']['path']}>) | [原件](<../{it['source']['path']}>) | 采用日限额校验规则 |"
                for it in materials["items"] if (it.get("reading") or {}).get("path") and (it.get("source") or {}).get("path")]
        appendix = appendix.replace("### 10.4 材料清单", "\n".join([
            "### 10.4 材料清单", "", "| 材料 | 来源 | 贡献 |", "|---|---|---|", *rows]))
        self.story.write_text(f"# {AR} 单日消费限额\n\n" + "\n".join(chapters) + "\n" + appendix, encoding="utf-8")


def published_system(test: unittest.TestCase, *, design_reference: bool) -> PublishedSystem:
    """给一条用例建一份独立的真实发布链（随用例清理）。"""
    tmp = tempfile.TemporaryDirectory(prefix="requirement-system-")
    test.addCleanup(tmp.cleanup)
    return PublishedSystem(Path(tmp.name), design_reference=design_reference)


class TestFetch(SystemCase):
    """KM-1：按单号取上游正文，写进来源收件箱下的一个取材批次。"""

    def fetch_into(self, ticket: str = AR, system: Path | None = None, out: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(STORY_JS), "fetch", ticket, "token", "--out", str(out or self.batch()),
             "--project-root", str(self.project)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            env={**_env(), "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system if system is None else system)})

    def test_pulls_three_documents_into_one_batch(self) -> None:
        """A1/A2：一批落三种原文字节与对应票据；默认根从子目录推导且不重复嵌套 doc；外部确缺源不伪造文件、不沿用旧正文。"""
        (self.feature / "AR").mkdir(parents=True)
        (self.feature / "AR" / "story.md").write_text("# 我自己写的\n", encoding="utf-8")
        proc = self.fetch_into()
        self.assertEqual(0, proc.returncode, proc.stderr)
        receipt = self.receipt(proc)
        self.assertEqual(("fetch", AR, SR, RR, True),
                         (receipt["mode"], receipt["reqNo"], receipt["parentNo"], receipt["rrNo"], receipt["success"]))
        self.assertEqual(PRD_TEXT, (self.batch() / "RR-prd.md").read_text("utf-8"))
        self.assertEqual(SR_TEXT, (self.batch() / "SR-design.md").read_text("utf-8"))
        self.assertEqual(AR_TEXT, (self.batch() / "AR-design.md").read_text("utf-8"))
        batch = json.loads((self.batch() / ".receipt.json").read_text(encoding="utf-8"))
        self.assertEqual({("AR", AR, "开发需求"), ("SR", SR, "系统设计"), ("RR", RR, "产品需求")},
                         {(i["role"], i["ticket"], i["title"]) for i in batch["items"]})
        self.assertEqual({name: sha256_hex((self.batch() / name).read_bytes()) for name in
                          ("AR-design.md", "SR-design.md", "RR-prd.md")},
                         {i["name"]: i["sha256"] for i in batch["items"]}, "批次票据记的摘要与消费者读到的字节不是同一份")
        # 系统上没有附件：不建评审批次，也不造占位文件
        self.assertNotIn("review_out", self.receipt_file())
        self.assertFalse((self.feature / "inbox" / "review").exists())
        # 系统只支持 md，不吐出任何图片；取材只写批次与回执，不改动已有业务文件
        images = [p for p in self.feature.rglob("*")
                  if p.is_file() and p.suffix.lower() in
                  {".png", ".jpg", ".jpeg", ".svg", ".webp", ".bmp"}]
        self.assertEqual([], images)
        self.assertEqual("# 我自己写的\n", (self.feature / "AR" / "story.md").read_text("utf-8"))
        written = {p.relative_to(self.feature).as_posix() for p in self.feature.rglob("*") if p.is_file()}
        self.assertEqual(set(), {w for w in written - {"AR/story.md"}
                                 if not w.startswith(("inbox/fetch-test/", "AR/story-src/"))})

        # 默认入口：从子目录起跑，脚本自己上溯到工程根；材料落在本工程的需求目录，不多不少嵌套一层 doc
        installed = self.project / "doc" / "extensions" / "adapters" / "scripts"
        installed.mkdir(parents=True)
        for source in SCRIPTS.glob("*.js"):
            (installed / source.name).write_bytes(source.read_bytes())
        (self.project / "framework.config.json").write_text('{"paths": {"features_dir": "doc/features"}}\n', encoding="utf-8")
        default = subprocess.run(
            ["node", str(installed / "story.js"), "fetch", AR, "token", "--out", f"doc/features/{AR}/inbox/fetch-default"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, cwd=installed,
            env={**_env(), "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system)})
        self.assertEqual(0, default.returncode, default.stderr)
        self.assertEqual(PRD_TEXT, (self.feature / "inbox" / "fetch-default" / "RR-prd.md").read_text("utf-8"))
        self.assertTrue((self.feature / "AR" / "story-src" / "fetched.json").is_file(), "回执没落在本工程的需求目录")
        self.assertFalse((self.project / "doc" / "doc").exists(),
                         "默认根少算一级：材料落进了 doc/ 底下的第二层 doc/features/")
        self.assertFalse((self.project / "doc" / "extensions" / "doc").exists(),
                         "默认根多算一级：材料落进了扩展目录底下")
        # 缺配置：报出上溯起点与配置文件名，一个字不写
        (self.project / "framework.config.json").unlink()
        before = tree(self.project)
        no_cfg = subprocess.run(
            ["node", str(installed / "story.js"), "fetch", AR, "token", "--out", f"doc/features/{AR}/inbox/fetch-no-cfg"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, cwd=installed,
            env={**_env(), "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system)})
        self.assertNotEqual(0, no_cfg.returncode, no_cfg.stdout + no_cfg.stderr)
        message = no_cfg.stderr + no_cfg.stdout
        self.assertIn("framework.config.json", message)
        self.assertIn(str(installed), message)
        self.assertEqual(before, tree(self.project))

        # 去掉一个有效源：后续批没有空文件，也不沿用旧正文
        (self.system / RR / "prd.md").unlink()
        later = self.feature / "inbox" / "fetch-test-2"
        proc2 = self.fetch_into(out=later)
        self.assertEqual(0, proc2.returncode, proc2.stderr)
        rows = {i["name"]: i for i in self.receipt(proc2)["items"]}
        self.assertEqual("absent", rows["RR-prd.md"]["status"])
        self.assertEqual({"AR-design.md", "SR-design.md", ".receipt.json"}, {p.name for p in later.iterdir()})
        self.assertEqual(AR_TEXT, (later / "AR-design.md").read_text("utf-8"))
        self.assertEqual(SR_TEXT, (later / "SR-design.md").read_text("utf-8"))
        self.assertEqual(PRD_TEXT, (self.batch() / "RR-prd.md").read_text("utf-8"), "旧批次里的原件被后续批改写了")
        self.assertEqual([], [p.name for p in self.feature.rglob("*") if p.is_file() and p.stat().st_size == 0])

    def test_review_attachments_are_inputs_in_their_own_batch(self) -> None:
        """A3/C5：评审附件按独立批供产品接收并保留原字节；单项读失败写 failed、不借旧文件，整个批回执失败。"""
        sources = {"review.md": self.system / AR / "attachments" / "review.md",
                   "design-review.md": self.system / AR / "attachments" / "design-review.md",
                   "review-feedback.md": self.system / AR / "review-feedback.md"}
        sources["review.md"].parent.mkdir(parents=True)
        sources["review.md"].write_text("评审记录\n", encoding="utf-8")
        sources["design-review.md"].write_text(DESIGN_REVIEW_TEXT, encoding="utf-8")
        sources["review-feedback.md"].write_text("评审回稿\n", encoding="utf-8")
        proc = self.fetch_into()
        self.assertEqual(0, proc.returncode, proc.stderr)
        receipt = json.loads((self.feature / "AR" / "story-src" / "fetched.json").read_text(encoding="utf-8"))
        self.assertEqual("inbox/review/fetch-test", receipt["review_out"])
        review = self.feature / "inbox" / "review" / "fetch-test"
        rows = {i["name"]: i for i in json.loads((review / ".receipt.json").read_text(encoding="utf-8"))["items"]}
        self.assertEqual(set(sources), set(rows), "未发布的本单正文仍是材料原件，不进评审批次")
        self.assertEqual(("fetched", "inbox/review/fetch-test/review.md"),
                         (rows["review.md"]["status"], rows["review.md"]["saved"]))
        self.assertEqual(sources["review.md"].read_bytes(), (review / "review.md").read_bytes(),
                         "评审批次里的附件不是系统上的原字节")
        self.assertEqual(sha256_hex(sources["review.md"].read_bytes()), rows["review.md"]["sha256"])
        self.assertEqual(("fetched", "inbox/review/fetch-test/design-review.md"),
                         (rows["design-review.md"]["status"], rows["design-review.md"]["saved"]))
        self.assertEqual(sources["design-review.md"].read_bytes(), (review / "design-review.md").read_bytes(),
                         "评审批次里的附件不是系统上的原字节")
        self.assertEqual(sha256_hex(sources["design-review.md"].read_bytes()), rows["design-review.md"]["sha256"])
        self.assertEqual(("fetched", "inbox/review/fetch-test/review-feedback.md"),
                         (rows["review-feedback.md"]["status"], rows["review-feedback.md"]["saved"]))
        self.assertEqual(sources["review-feedback.md"].read_bytes(), (review / "review-feedback.md").read_bytes(),
                         "评审批次里的附件不是系统上的原字节")
        self.assertEqual(sha256_hex(sources["review-feedback.md"].read_bytes()), rows["review-feedback.md"]["sha256"])
        self.assertEqual({"AR-design.md", "SR-design.md", "RR-prd.md", ".receipt.json"}, {p.name for p in self.batch().iterdir()})
        self.assertFalse((self.feature / "AR" / "story-src" / "fetched-design-review.md").exists(),
                         "设计参考又写了一份不在评审批次里的副本")

        # 对照：同一批里有一件读不出来——失败项记 failed 且没有落点，旧批次不被借作新写
        bad = sources["design-review.md"]
        original = bad.read_bytes()
        bad.unlink()
        bad.mkdir()                                   # 同名目录：读取附件失败
        later = self.feature / "inbox" / "fetch-test-2"
        proc2 = self.fetch_into(out=later)
        self.assertEqual(1, proc2.returncode, proc2.stderr)
        self.assertFalse(self.receipt(proc2)["success"])
        review2 = self.feature / "inbox" / "review" / "fetch-test-2"
        rows2 = {i["name"]: i for i in json.loads((review2 / ".receipt.json").read_text(encoding="utf-8"))["items"]}
        self.assertEqual("failed", rows2["design-review.md"]["status"])
        self.assertNotIn("saved", rows2["design-review.md"])
        self.assertTrue(rows2["design-review.md"]["note"])
        self.assertEqual({"review.md", "review-feedback.md", ".receipt.json"}, {p.name for p in review2.iterdir()})
        self.assertEqual(sources["review.md"].read_bytes(), (review2 / "review.md").read_bytes())
        self.assertEqual(original, (review / "design-review.md").read_bytes(), "失败项借旧文件改写了上一批")
        self.assertEqual("failed", {i["name"]: i for i in self.receipt_file()["items"]}["design-review.md"]["status"])

class TestArchive(SystemCase):
    """归档是往系统上写 Story 正文与（系统要求时的）设计参考附件（蓝图原生评审投影的原字节），逐件写入并读回；
    本地只多一份系统正文的备份，回执记读回。"""

    def test_the_delivery_is_written_and_read_back(self) -> None:
        """F2/B1：普通发布完成即按同一交付包读回 Story、原件与附件摘要，附件从远端稿旁实际打开；移走被引用附件不得报已核。"""
        ws = published_system(self, design_reference=True)
        original = ws.remote_draft.read_bytes()
        ws.authorize_archive()
        story_bytes = ws.story.read_bytes()
        projection_bytes = ws.projection.read_bytes()
        fetched_before = ws.fetched.read_bytes()
        business = {rel: (ws.feature / rel).read_bytes() for rel in (
            "AR/story.md", "AR/story-src/materials.json", "AR/story-src/fetched.json",
            "blueprint/component-blueprint.yaml", "blueprint/component-blueprint.review.md")}

        # 本地登记阶段不得误写远端系统，仅显式归档才写远端并产出读回
        self.assertEqual(original, ws.remote_draft.read_bytes())

        code, out, raw = ws.cli("publish", "--feature", AR, "--archive", "--token", TOKEN)
        self.assertEqual((0, True), (code, out["ok"]), raw)
        archive = out["archive"]
        self.assertEqual((True, True, True), (archive["archived"], archive["verified"], archive["success"]))
        finalized = out["finalized"]
        manifest_arch = ws.manifest_doc()["archive"]
        self.assertEqual(AR, finalized["feature"])
        self.assertEqual(manifest_arch["id"], finalized["archive_id"])
        self.assertEqual(set(manifest_arch["items"]), set(finalized["items"]))
        self.assertEqual("submitted", finalized["publish_state"]["status"])
        self.assertEqual(manifest_arch["id"], finalized["publish_state"]["archive_id"])
        self.assertEqual(manifest_arch["registered_story_sha256"], finalized["publish_state"]["story_sha256"])
        self.assertNotIn("delivery", finalized)
        items = manifest_arch["items"]
        self.assertEqual({"AR-design.md", "design-review.md"}, set(items))

        # 同一交付包：远端读回的字节、登记原件与发布副本是同一个摘要；不再写 item.published / design-review 副本 / .backups/versions / state.publish_state
        self.assertEqual(story_bytes, ws.remote_draft.read_bytes())
        body = items["AR-design.md"]
        self.assertTrue(body["local_path"].startswith("AR/story-src/baselines/registered-") and body["local_path"].endswith("/story.md"), body)
        self.assertEqual((sha256_hex(story_bytes),) * 2, (body["readback"]["sha256"], body["local_sha256"]))
        self.assertNotIn("published", body)
        self.assertEqual(story_bytes, (ws.feature / ".backups" / "published" / "story.md").read_bytes())
        self.assertFalse((ws.feature / ".backups" / "published" / "design-review.md").exists())
        self.assertFalse((ws.feature / ".backups" / "versions").exists())
        self.assertNotIn("publish_state", json.loads((ws.feature / "AR" / "story-src" / "state.json").read_text(encoding="utf-8")))
        # 附件按远端稿旁的相对位置实际打开
        attachment = ws.remote_draft.parent / "attachments" / items["design-review.md"]["remote_path"]
        self.assertEqual(projection_bytes, attachment.read_bytes())
        reference = items["design-review.md"]
        self.assertTrue(reference["local_path"].startswith("AR/story-src/baselines/registered-") and reference["local_path"].endswith("/blueprint-review.md"), reference)
        self.assertEqual((sha256_hex(projection_bytes),) * 2, (reference["readback"]["sha256"], reference["local_sha256"]))
        self.assertNotIn("published", reference)
        # 覆盖前的系统正文留了一份备份
        self.assertEqual(archive["backupPath"], body["before"]["path"])
        self.assertEqual(original, (ws.feature / archive["backupPath"]).read_bytes())
        # 归档只写交付与回执：不改取材回执，也不改业务文件；系统上只多了正文与附件
        self.assertEqual(fetched_before, ws.fetched.read_bytes())
        self.assertEqual(business, {rel: (ws.feature / rel).read_bytes() for rel in business})
        self.assertEqual({".json", ".md"}, {p.suffix.lower() for p in (ws.system / AR).rglob("*") if p.is_file()})

        # 对照：单变量移走被引用附件后，同一交付包不得报已核（finalize 仍运行并报告 verified_items / missing_items，但不掩盖失败退出码）
        proc = ws.fetch("fetch-observe")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        attachment.unlink()
        code, again, raw = ws.cli("publish", "--feature", AR, "--archive", "--token", TOKEN)
        self.assertEqual((1, False, "archive"), (code, again["ok"], again["step"]), raw)
        self.assertIn("design-review.md", again["archive"]["error"])
        self.assertIn("停写保护", again["archive"]["error"])
        self.assertFalse(again["finalized"]["ok"])
        self.assertIn("design-review.md", again["finalized"]["missing_items"])
        self.assertNotIn("readback", ws.manifest_doc()["archive"]["items"]["design-review.md"])
        self.assertFalse(attachment.exists())
        self.assertEqual(story_bytes, ws.remote_draft.read_bytes())

    def test_local_change_missing_delivery_set_and_local_ticket_stop_without_writing(self) -> None:
        """F1/F3：缺交付清单、本地稿改动、声明附件缺盘与纯本地单各自点名拒绝，全部早于远端写；原样时照常写入。"""
        ws = published_system(self, design_reference=True)
        system_before = tree(ws.system)

        # 缺交付清单：还没经前台准备就请求归档
        proc = ws.adapter("archive", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        receipt = receipt_of(proc)
        self.assertFalse(receipt["success"])
        self.assertIn("AR/story-src/publish.json", receipt["error"])
        self.assertIn("publish --archive", receipt["error"])
        self.assertEqual(system_before, tree(ws.system))
        self.assertFalse((ws.feature / ".backups" / "cloud").exists())

        # 本地保留 CRLF：归档准备直接读取登记原件，不切本地阅读视图、不改本地 AR/story.md 字节
        crlf_local = b"\xef\xbb\xbf" + ws.story.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        ws.story.write_bytes(crlf_local)

        # 真实授权：产品按系统合同选定两件，并记下此刻的远端现状；local_path 指向已登记原件
        prepared = ws.authorize_archive()
        self.assertEqual(crlf_local, ws.story.read_bytes(), "归档准备不得改写本地 AR/story.md 字节/BOM/CRLF")
        self.assertEqual(["AR-design.md", "design-review.md"], prepared["selected"])
        items = ws.manifest_doc()["archive"]["items"]
        body_local_rel = items["AR-design.md"]["local_path"]
        ref_local_rel = items["design-review.md"]["local_path"]
        body_local = ws.feature / body_local_rel
        ref_local = ws.feature / ref_local_rel
        self.assertTrue(body_local_rel.startswith("AR/story-src/baselines/registered-") and body_local_rel.endswith("/story.md"), items)
        self.assertEqual(sha256_hex(body_local.read_bytes()), items["AR-design.md"]["local_sha256"])
        self.assertEqual(sha256_hex(system_before[f"{AR}/design.md"]), items["AR-design.md"]["expected_remote_sha256"])
        self.assertTrue(ref_local_rel.startswith("AR/story-src/baselines/registered-") and ref_local_rel.endswith("/blueprint-review.md"), items)
        self.assertEqual((sha256_hex(ref_local.read_bytes()), None),
                         (items["design-review.md"]["local_sha256"], items["design-review.md"]["expected_remote_sha256"]))

        # 登记原件在准备之后被改动
        kept = body_local.read_bytes()
        body_local.write_bytes(kept + "核对之后补的一句\n".encode("utf-8"))
        proc = ws.adapter("archive", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        error = receipt_of(proc)["error"]
        self.assertIn(body_local_rel, error)
        self.assertIn("在发布准备后已被修改", error)
        self.assertEqual(system_before, tree(ws.system))
        body_local.write_bytes(kept)

        # 清单列到的登记投影附件此刻缺盘
        kept_projection = ref_local.read_bytes()
        ref_local.unlink()
        proc = ws.adapter("archive", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        error = receipt_of(proc)["error"]
        self.assertIn(ref_local_rel, error)
        self.assertIn("缺少本地交付源", error)
        self.assertEqual(system_before, tree(ws.system))
        ref_local.write_bytes(kept_projection)

        # 票属本地：只有 AR 开头的单挂在需求系统上，连系统都不访问
        local = ws.root / "doc" / "features" / "ISSUE-70002"
        (local / "AR").mkdir(parents=True)
        (local / "AR" / "story.md").write_text("# 叙事件\n", encoding="utf-8")
        local_before = tree(local)
        proc = ws.adapter("archive", "ISSUE-70002", TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual({}, receipt_of(proc), "本地单不应产生系统回执")
        self.assertIn("本地需求", proc.stderr)
        self.assertIn("不访问系统", proc.stderr)
        self.assertEqual(system_before, tree(ws.system))
        self.assertEqual(local_before, tree(local))

        # 合法变体：清单与登记原件原样时，同一条请求照常写入并读回，本地 CRLF/BOM 仍原样
        proc = ws.adapter("archive", AR, TOKEN)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        receipt = receipt_of(proc)
        self.assertEqual((True, True), (receipt["archived"], receipt["verified"]))
        self.assertEqual(kept, ws.remote_draft.read_bytes())
        self.assertEqual(kept_projection, (ws.remote_draft.parent / "attachments" / "design-review.md").read_bytes())
        self.assertEqual(crlf_local, ws.story.read_bytes(), "归档执行不得改写本地 AR/story.md 字节/BOM/CRLF")


class TestRestore(SystemCase):
    """restore 照发布清单里的恢复准备把那次覆盖前的备份写回系统正文并读回；附件与本地业务文件不动。
    远端在准备之后又变了一字不写；远端已是目标只读回；写不进去记 failed，恢复未确认。"""

    def test_restore_returns_the_previous_body_and_leaves_the_attachments(self) -> None:
        """F4：真还原读回旧正文，保留当前本地稿与远端附件；真实主体写失败先留错误行、不报已还原，再恢复。"""
        ws = published_system(self, design_reference=True)
        original = ws.remote_draft.read_bytes()
        ws.authorize_archive()
        code, out, raw = ws.cli("publish", "--feature", AR, "--archive", "--token", TOKEN)
        self.assertEqual((0, True), (code, out["ok"]), raw)
        story_bytes = ws.story.read_bytes()
        attachment = ws.remote_draft.parent / "attachments" / "design-review.md"
        attachment_bytes = attachment.read_bytes()
        published_copy = ws.feature / ".backups" / "published" / "story.md"
        proc = ws.fetch("fetch-observe")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        code, prepared, raw = ws.cli("publish", "--feature", AR, "--restore", "--prepare")
        self.assertEqual((0, True), (code, prepared["prepare"]["restorable"]), raw)

        # 真实主体写失败：系统正文只读，写不进去
        ws.remote_draft.chmod(stat.S_IREAD)
        self.addCleanup(ws.remote_draft.chmod, stat.S_IREAD | stat.S_IWRITE)
        code, failed, raw = ws.cli("publish", "--feature", AR, "--restore", "--token", TOKEN)
        self.assertEqual((1, False, "restore"), (code, failed["ok"], failed["step"]), raw)
        self.assertIn("正文恢复未确认", failed["restore"]["error"])
        self.assertNotIn("restored", failed["restore"])
        self.assertFalse(failed["finalized"]["ok"])
        item = ws.manifest_doc()["restore"]["items"]["AR-design.md"]
        self.assertIn("error", item)
        self.assertNotIn("readback", item)
        self.assertEqual(story_bytes, ws.remote_draft.read_bytes(), "写失败却改了远端正文")
        self.assertTrue(published_copy.exists(), "恢复没确认就撤销了发布身份")

        # 解除后按产品提示重新观察并恢复：远端读回旧正文，本地稿与远端附件原样
        ws.remote_draft.chmod(stat.S_IREAD | stat.S_IWRITE)
        proc = ws.fetch("fetch-retry")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        code, out, raw = ws.cli("publish", "--feature", AR, "--restore", "--token", TOKEN)
        self.assertEqual((0, True), (code, out["ok"]), raw)
        self.assertEqual((True, True), (out["restore"]["restored"], out["restore"]["verified"]))
        self.assertEqual(original, ws.remote_draft.read_bytes())
        self.assertEqual(story_bytes, ws.story.read_bytes())
        self.assertEqual(attachment_bytes, attachment.read_bytes())
        item = ws.manifest_doc()["restore"]["items"]["AR-design.md"]
        self.assertEqual(item["backup"]["sha256"], item["readback"]["sha256"])
        self.assertEqual(original, (ws.feature / item["backup"]["path"]).read_bytes())
        self.assertIn("completed_at", ws.manifest_doc()["restore"])
        self.assertFalse(published_copy.exists())
        self.assertEqual(1, len(list((ws.feature / ".backups" / "cloud").glob("design-*.md"))), "restore 不该再备份一份")

    def test_restore_guards_missing_prep_remote_change_and_already_at_target(self) -> None:
        """F4：缺恢复准备与外部并发改动都拒写；目标已在时保持字节并给正常回执。"""
        ws = published_system(self, design_reference=True)
        original = ws.remote_draft.read_bytes()
        ws.authorize_archive()
        code, out, raw = ws.cli("publish", "--feature", AR, "--archive", "--token", TOKEN)
        self.assertEqual((0, True), (code, out["ok"]), raw)
        published = ws.remote_draft.read_bytes()

        # 缺恢复准备
        proc = ws.adapter("restore", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        receipt = receipt_of(proc)
        self.assertFalse(receipt["success"])
        self.assertIn("恢复准备", receipt["error"])
        self.assertEqual(published, ws.remote_draft.read_bytes())
        self.assertNotIn("restore", ws.manifest_doc())

        # 真实准备之后，外部在系统上又改了正文
        proc = ws.fetch("fetch-observe")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        code, prepared, raw = ws.cli("publish", "--feature", AR, "--restore", "--prepare")
        self.assertEqual((0, True), (code, prepared["prepare"]["restorable"]), raw)
        ws.remote_draft.write_text("评审人后来改的正文\n", encoding="utf-8")
        proc = ws.adapter("restore", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        error = receipt_of(proc)["error"]
        self.assertIn("于恢复准备后已变动", error)
        self.assertIn("一个字都未写", error)
        self.assertEqual("评审人后来改的正文\n", ws.remote_draft.read_text("utf-8"))
        item = ws.manifest_doc()["restore"]["items"]["AR-design.md"]
        self.assertNotIn("written_at", item)
        self.assertNotIn("readback", item)
        # 前台重新观察后，外部改动须取得当次决定才谈得上恢复
        proc = ws.fetch("fetch-external")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        code, blocked, raw = ws.cli("publish", "--feature", AR, "--restore", "--prepare")
        self.assertEqual((1, False), (code, blocked["prepare"]["restorable"]), raw)
        self.assertEqual((True, "restore-overwrite"),
                         (blocked["prepare"]["conflict"], blocked["prepare"]["question"]["id"]))

        # 目标已在：远端已是覆盖前那份正文，只读验、不重写
        ws.remote_draft.write_bytes(original)
        proc = ws.fetch("fetch-at-target")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        code, prepared, raw = ws.cli("publish", "--feature", AR, "--restore", "--prepare")
        self.assertEqual((0, True), (code, prepared["prepare"]["restorable"]), raw)
        before = ws.remote_draft.stat().st_mtime_ns
        proc = ws.adapter("restore", AR, TOKEN)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        receipt = receipt_of(proc)
        self.assertEqual((True, True), (receipt["restored"], receipt["verified"]))
        self.assertEqual(before, ws.remote_draft.stat().st_mtime_ns, "已是目标还重写了一次")
        self.assertEqual(original, ws.remote_draft.read_bytes())
        item = ws.manifest_doc()["restore"]["items"]["AR-design.md"]
        self.assertEqual(item["backup"]["sha256"], item["readback"]["sha256"])
        self.assertNotIn("written_at", item)


class TestPublishIdentityAndReceiptRecovery(SystemCase):
    """S39：发布身份与取材回执写前保护——未发布、已发布、契约损坏、备份缺失/冲突、坏回执、部分发布与恢复后再取。"""

    def fetch_into(self, batch_name: str = "fetch-s39") -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(STORY_JS), "fetch", AR, "token", "--out", str(self.feature / "inbox" / batch_name),
             "--project-root", str(self.project)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            env={**_env(), "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system)})

    def test_seven_states_identity_protection_and_recovery(self) -> None:
        """A3/F2/F4：同一张外部票走初拉、部分写与重观察、有效发布、无法验证的痕迹与恢复后的身份还原。"""
        ws = published_system(self, design_reference=True)
        original = ws.remote_draft.read_bytes()

        # 初拉：本单正文是上游原件
        proc = ws.fetch("fetch-initial")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        first = next(i for i in receipt_of(proc)["items"] if i["name"] == "AR-design.md")
        self.assertEqual("AR", first["role"])
        self.assertNotIn("delivery_return", ws.fetched_doc())
        self.assertNotIn("review_out", ws.fetched_doc())

        # 部分写：正文已写并读回，附件写不进去
        ws.authorize_archive()
        blocked = ws.system / AR / "attachments"
        blocked.write_bytes(b"attachments-not-a-directory")
        code, partial, raw = ws.cli("publish", "--feature", AR, "--archive", "--token", TOKEN)
        self.assertEqual((1, False, "archive"), (code, partial["ok"], partial["step"]), raw)
        self.assertFalse(partial["finalized"]["ok"])
        self.assertEqual(["AR-design.md"], list(partial["finalized"]["verified_items"]))
        self.assertEqual(["design-review.md"], partial["finalized"]["missing_items"])
        story_bytes = ws.story.read_bytes()
        self.assertEqual(story_bytes, ws.remote_draft.read_bytes())
        items = ws.manifest_doc()["archive"]["items"]
        self.assertEqual(sha256_hex(story_bytes), items["AR-design.md"]["readback"]["sha256"])
        self.assertIn("error", items["design-review.md"])
        self.assertNotIn("readback", items["design-review.md"])
        self.assertNotIn("completed_at", ws.manifest_doc()["archive"])
        self.assertFalse((ws.feature / ".backups" / "published").exists())

        # 重观察：身份保留，不冒充初次 AR；失败的那一件仍记 failed
        proc = ws.fetch("fetch-partial")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        observed = next(i for i in receipt_of(proc)["items"] if i["name"] == "AR-design.md")
        self.assertNotIn("role", observed)
        self.assertEqual("inbox/review/fetch-partial/AR-design.md", observed["saved"])
        self.assertTrue(ws.fetched_doc()["delivery_return"])
        review = {i["name"]: i for i in json.loads(
            (ws.feature / "inbox" / "review" / "fetch-partial" / ".receipt.json").read_text(encoding="utf-8"))["items"]}
        self.assertEqual(("absent", False), (review["design-review.md"]["status"], "saved" in review["design-review.md"]),
                         "写失败的附件此刻不在系统上，重观察不得把它报成已取回")

        # 有效发布：续传只补没写成的附件，正文不再重写
        blocked.unlink()
        blocked.mkdir()
        code, out, raw = ws.cli("publish", "--feature", AR, "--archive", "--token", TOKEN)
        self.assertEqual((0, True, True), (code, out["ok"], out["publish"]["resumed"]), raw)
        self.assertIn("completed_at", ws.manifest_doc()["archive"])
        published_copy = ws.feature / ".backups" / "published" / "story.md"
        self.assertEqual(story_bytes, published_copy.read_bytes())
        proc = ws.fetch("fetch-published")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        published = next(i for i in receipt_of(proc)["items"] if i["name"] == "AR-design.md")
        self.assertNotIn("role", published)
        self.assertEqual("inbox/review/fetch-published/AR-design.md", published["saved"])

        # 无法验证的痕迹一：台账说已完成归档，发布副本却不在——不得读成新采用
        kept_copy = published_copy.read_bytes()
        published_copy.unlink()
        before, fetched_before = tree(ws.feature), ws.fetched.read_bytes()
        proc = ws.fetch("fetch-lost-copy")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(".backups/published/story.md", receipt_of(proc)["error"])
        self.assertEqual(before, tree(ws.feature))
        self.assertEqual(fetched_before, ws.fetched.read_bytes())
        published_copy.write_bytes(kept_copy)

        # 无法验证的痕迹二：发布台账读不出来——不得按任何身份取材
        kept_manifest = ws.manifest.read_bytes()
        ws.manifest.write_text('{"schema": 1, "archive": ', encoding="utf-8")
        before = tree(ws.feature)
        proc = ws.fetch("fetch-bad-ledger")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("AR/story-src/publish.json", receipt_of(proc)["error"])
        self.assertEqual(before, tree(ws.feature))
        self.assertEqual('{"schema": 1, "archive": ', ws.manifest.read_text("utf-8"))
        ws.manifest.write_bytes(kept_manifest)

        # 恢复后身份还原：远端回到覆盖前的正文，再取材是上游原件而不是交付回流
        code, out, raw = ws.cli("publish", "--feature", AR, "--restore", "--token", TOKEN)
        self.assertEqual((0, True), (code, out["ok"]), raw)
        self.assertEqual(original, ws.remote_draft.read_bytes())
        self.assertFalse(published_copy.exists())
        proc = ws.fetch("fetch-restored")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        restored = next(i for i in receipt_of(proc)["items"] if i["name"] == "AR-design.md")
        self.assertEqual("AR", restored["role"])
        self.assertNotIn("delivery_return", ws.fetched_doc())

if __name__ == "__main__":
    unittest.main()
