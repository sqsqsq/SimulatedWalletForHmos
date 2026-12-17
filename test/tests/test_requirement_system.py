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
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from ext_workspace import DEV_EXT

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

    def init_adapter_project(self) -> None:
        self.project.mkdir(parents=True, exist_ok=True)
        (self.project / "framework.config.json").write_text(
            '{"schema_version":"2.0","paths":{"features_dir":"doc/features"}}\n', encoding="utf-8")

    def adapter(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(STORY_JS), *args, "--project-root", str(self.project)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            env={**_env(), "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system)})

    @property
    def remote_draft(self) -> Path:
        return self.system / AR / "design.md"

    @property
    def manifest(self) -> Path:
        return self.feature / "AR" / "story-src" / "publish.json"

    def manifest_doc(self) -> dict:
        return json.loads(self.manifest.read_text(encoding="utf-8"))

    def write_manifest(self, doc: dict) -> None:
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        self.manifest.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items()
            if k != "STORY_REQUIREMENT_SYSTEM_DIR"}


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
    """KM-2：对接脚本 archive 照已准备的 `publish.json` 逐件写入并读回；覆盖前把系统正文备份到 `.backups/cloud/`。"""

    def _seed_registered_delivery(self, *, body_bytes: bytes, proj_bytes: bytes,
                                  expected_body_sha: str | None, expected_proj_sha: str | None) -> tuple[str, str]:
        self.init_adapter_project()
        body_rel = "AR/story-src/baselines/registered-1/story.md"
        proj_rel = "AR/story-src/baselines/registered-1/blueprint-review.md"
        (self.feature / body_rel).parent.mkdir(parents=True, exist_ok=True)
        (self.feature / body_rel).write_bytes(body_bytes)
        (self.feature / proj_rel).write_bytes(proj_bytes)
        self.write_manifest({
            "schema": 1,
            "feature": AR,
            "archive": {
                "id": "pub-adapter-1",
                "prepared_at": "2026-12-01T00:00:00.000Z",
                "items": {
                    "AR-design.md": {
                        "local_path": body_rel,
                        "local_sha256": sha256_hex(body_bytes),
                        "remote_path": "design.md",
                        "expected_remote_sha256": expected_body_sha,
                        "mode": "write",
                    },
                    "design-review.md": {
                        "local_path": proj_rel,
                        "local_sha256": sha256_hex(proj_bytes),
                        "remote_path": "design-review.md",
                        "expected_remote_sha256": expected_proj_sha,
                        "mode": "write",
                    },
                },
            },
        })
        return body_rel, proj_rel

    def test_the_delivery_is_written_and_read_back(self) -> None:
        """F2/B1：对接归档按同一交付包写入并读回正文与附件摘要，留存覆盖前备份；远端预期失配（含附件缺失）即停写保护。"""
        original = self.remote_draft.read_bytes()
        story_bytes = b"# Registered Story\n\nBody.\n"
        projection_bytes = DESIGN_REVIEW_TEXT.encode("utf-8")
        self._seed_registered_delivery(
            body_bytes=story_bytes, proj_bytes=projection_bytes,
            expected_body_sha=sha256_hex(original), expected_proj_sha=None,
        )
        (self.feature / "AR" / "story.md").write_bytes(b"# Local Reading Draft\n")
        (self.feature / "AR" / "story-src" / "fetched.json").write_text('{"mode":"fetch","reqNo":"AR70001"}\n', encoding="utf-8")
        (self.feature / "AR" / "story-src" / "materials.json").write_text('{"schema":1,"items":[]}\n', encoding="utf-8")
        (self.feature / "blueprint").mkdir(parents=True, exist_ok=True)
        (self.feature / "blueprint" / "component-blueprint.yaml").write_text(f"blueprint_id: {AR}\n", encoding="utf-8")
        fetched_before = (self.feature / "AR" / "story-src" / "fetched.json").read_bytes()
        business = {rel: (self.feature / rel).read_bytes() for rel in (
            "AR/story.md", "AR/story-src/materials.json", "AR/story-src/fetched.json", "blueprint/component-blueprint.yaml")}

        proc = self.adapter("archive", AR, TOKEN)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        archive = receipt_of(proc)
        self.assertEqual((True, True, True), (archive["archived"], archive["verified"], archive["success"]))
        self.assertEqual(story_bytes, self.remote_draft.read_bytes())
        attachment = self.remote_draft.parent / "attachments" / "design-review.md"
        self.assertEqual(projection_bytes, attachment.read_bytes())
        items = self.manifest_doc()["archive"]["items"]
        self.assertEqual({"AR-design.md", "design-review.md"}, set(items))
        self.assertEqual(sha256_hex(story_bytes), items["AR-design.md"]["readback"]["sha256"])
        self.assertTrue(items["AR-design.md"]["written_at"])
        self.assertEqual(sha256_hex(projection_bytes), items["design-review.md"]["readback"]["sha256"])
        self.assertEqual(archive["backupPath"], items["AR-design.md"]["before"]["path"])
        self.assertEqual(original, (self.feature / archive["backupPath"]).read_bytes())
        # 归档只写交付与回执：不改取材回执与业务文件；系统上只多了正文与附件
        self.assertEqual(fetched_before, (self.feature / "AR" / "story-src" / "fetched.json").read_bytes())
        self.assertEqual(business, {rel: (self.feature / rel).read_bytes() for rel in business})
        self.assertEqual({".json", ".md"}, {p.suffix.lower() for p in (self.system / AR).rglob("*") if p.is_file()})

        # 对照：单变量移走远端附件后按预期读回重试，停写保护拒签且不得写 readback
        attachment.unlink()
        retry_doc = self.manifest_doc()
        for k, expected in (("AR-design.md", story_bytes), ("design-review.md", projection_bytes)):
            retry_doc["archive"]["items"][k]["mode"] = "verify_readback"
            retry_doc["archive"]["items"][k]["expected_remote_sha256"] = sha256_hex(expected)
        retry_doc["archive"]["items"]["design-review.md"].pop("readback", None)
        self.write_manifest(retry_doc)
        again = self.adapter("archive", AR, TOKEN)
        self.assertEqual(1, again.returncode, again.stdout + again.stderr)
        err = receipt_of(again).get("error", "")
        self.assertIn("design-review.md", err)
        self.assertIn("停写保护", err)
        self.assertNotIn("readback", self.manifest_doc()["archive"]["items"]["design-review.md"])
        self.assertFalse(attachment.exists())
        self.assertEqual(story_bytes, self.remote_draft.read_bytes())

    def test_local_change_missing_delivery_set_and_local_ticket_stop_without_writing(self) -> None:
        """F1/F3：缺交付清单、登记原件改动、声明附件缺盘与纯本地单各自点名拒绝，全部早于远端写；原样时照常写入并保本地 CRLF/BOM。"""
        self.init_adapter_project()
        system_before = tree(self.system)

        # 缺交付清单
        proc = self.adapter("archive", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        receipt = receipt_of(proc)
        self.assertFalse(receipt["success"])
        self.assertIn("AR/story-src/publish.json", receipt["error"])
        self.assertIn("publish --archive", receipt["error"])
        self.assertEqual(system_before, tree(self.system))
        self.assertFalse((self.feature / ".backups" / "cloud").exists())

        story_bytes = b"# Registered Story\n\nBody.\n"
        proj_bytes = DESIGN_REVIEW_TEXT.encode("utf-8")
        body_rel, ref_rel = self._seed_registered_delivery(
            body_bytes=story_bytes, proj_bytes=proj_bytes,
            expected_body_sha=sha256_hex(system_before[f"{AR}/design.md"]), expected_proj_sha=None,
        )
        story_local = self.feature / "AR" / "story.md"
        crlf_local = b"\xef\xbb\xbf" + story_bytes.replace(b"\n", b"\r\n")
        story_local.write_bytes(crlf_local)
        body_local = self.feature / body_rel
        ref_local = self.feature / ref_rel

        # 登记原件在准备之后被改动
        body_local.write_bytes(story_bytes + "核对之后补的一句\n".encode("utf-8"))
        proc = self.adapter("archive", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        error = receipt_of(proc)["error"]
        self.assertIn(body_rel, error)
        self.assertIn("在发布准备后已被修改", error)
        self.assertEqual(system_before, tree(self.system))
        body_local.write_bytes(story_bytes)

        # 清单列到的登记投影附件此刻缺盘
        ref_local.unlink()
        proc = self.adapter("archive", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        error = receipt_of(proc)["error"]
        self.assertIn(ref_rel, error)
        self.assertIn("缺少本地交付源", error)
        self.assertEqual(system_before, tree(self.system))
        ref_local.write_bytes(proj_bytes)

        # 票属本地：只有 AR 开头的单挂在需求系统上，连系统都不访问
        local = self.project / "doc" / "features" / "ISSUE-70002"
        (local / "AR").mkdir(parents=True)
        (local / "AR" / "story.md").write_text("# 叙事件\n", encoding="utf-8")
        local_before = tree(local)
        proc = self.adapter("archive", "ISSUE-70002", TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertEqual({}, receipt_of(proc), "本地单不应产生系统回执")
        self.assertIn("本地需求", proc.stderr)
        self.assertIn("不访问系统", proc.stderr)
        self.assertEqual(system_before, tree(self.system))
        self.assertEqual(local_before, tree(local))

        # 合法变体：清单与登记原件原样时，同一条请求照常写入并读回，本地 CRLF/BOM 仍原样
        proc = self.adapter("archive", AR, TOKEN)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        receipt = receipt_of(proc)
        self.assertEqual((True, True), (receipt["archived"], receipt["verified"]))
        self.assertEqual(story_bytes, self.remote_draft.read_bytes())
        self.assertEqual(proj_bytes, (self.remote_draft.parent / "attachments" / "design-review.md").read_bytes())
        self.assertEqual(crlf_local, story_local.read_bytes(), "归档执行不得改写本地 AR/story.md 字节/BOM/CRLF")


class TestRestore(SystemCase):
    """KM-3：对接脚本 restore 照 `publish.json` 的恢复准备把覆盖前备份写回系统正文并读回；附件与本地业务文件不动。
    远端在准备之后又变了一字不写；远端已是目标只读回；写不进去记 failed，恢复未确认。"""

    def _seed_restorable_state(
        self,
        *,
        published_bytes: bytes,
        with_restore_prep: bool = True,
        original_bytes: bytes | None = None,
    ) -> Path:
        self.init_adapter_project()
        original = self.remote_draft.read_bytes() if original_bytes is None else original_bytes
        self.remote_draft.write_bytes(published_bytes)
        backup_rel = ".backups/cloud/design-20261201000000.md"
        backup_abs = self.feature / backup_rel
        backup_abs.parent.mkdir(parents=True, exist_ok=True)
        backup_abs.write_bytes(original)
        doc: dict = {
            "schema": 1,
            "feature": AR,
            "archive": {
                "id": "pub-adapter-1",
                "prepared_at": "2026-12-01T00:00:00.000Z",
                "completed_at": "2026-12-01T00:01:00.000Z",
                "items": {
                    "AR-design.md": {
                        "local_path": "AR/story-src/baselines/registered-1/story.md",
                        "local_sha256": sha256_hex(published_bytes),
                        "remote_path": "design.md",
                        "before": {"path": backup_rel, "sha256": sha256_hex(original)},
                        "written_at": "2026-12-01T00:00:30.000Z",
                        "readback": {"sha256": sha256_hex(published_bytes), "at": "2026-12-01T00:00:31.000Z"},
                    },
                },
            },
        }
        if with_restore_prep:
            doc["restore"] = {
                "archive_id": "pub-adapter-1",
                "source_archive_id": "pub-adapter-1",
                "prepared_at": "2026-12-01T00:02:00.000Z",
                "items": {
                    "AR-design.md": {
                        "backup": {"path": backup_rel, "sha256": sha256_hex(original)},
                        "observed_remote_sha256": sha256_hex(published_bytes),
                    },
                },
            }
        self.write_manifest(doc)
        return backup_abs

    def test_restore_returns_the_previous_body_and_leaves_the_attachments(self) -> None:
        """F4：对接真还原读回旧正文，保留当前本地稿与远端附件；真实主体写失败先留错误行、不报已还原，解除后恢复。"""
        original = self.remote_draft.read_bytes()
        published_bytes = b"# Published Story\n\nBody.\n"
        attachment_bytes = DESIGN_REVIEW_TEXT.encode("utf-8")
        attachment = self.remote_draft.parent / "attachments" / "design-review.md"
        attachment.parent.mkdir(parents=True, exist_ok=True)
        attachment.write_bytes(attachment_bytes)
        (self.feature / "AR").mkdir(parents=True, exist_ok=True)
        (self.feature / "AR" / "story.md").write_bytes(published_bytes)
        published_copy = self.feature / ".backups" / "published" / "story.md"
        published_copy.parent.mkdir(parents=True, exist_ok=True)
        published_copy.write_bytes(published_bytes)
        self._seed_restorable_state(published_bytes=published_bytes, with_restore_prep=True)

        # 真实主体写失败：系统正文只读，写不进去
        self.remote_draft.chmod(stat.S_IREAD)
        self.addCleanup(self.remote_draft.chmod, stat.S_IREAD | stat.S_IWRITE)
        proc_fail = self.adapter("restore", AR, TOKEN)
        self.assertEqual(1, proc_fail.returncode, proc_fail.stdout + proc_fail.stderr)
        fail_rec = receipt_of(proc_fail)
        self.assertFalse(fail_rec["success"])
        self.assertIn("正文恢复未确认", fail_rec["error"])
        self.assertNotIn("restored", fail_rec)
        item = self.manifest_doc()["restore"]["items"]["AR-design.md"]
        self.assertIn("error", item)
        self.assertNotIn("readback", item)
        self.assertEqual(published_bytes, self.remote_draft.read_bytes(), "写失败却改了远端正文")
        self.assertTrue(published_copy.exists(), "对接 restore 不得擅删发布身份副本")

        # 解除后再次恢复：远端读回旧正文，本地稿、远端附件与云备份原样
        self.remote_draft.chmod(stat.S_IREAD | stat.S_IWRITE)
        proc_ok = self.adapter("restore", AR, TOKEN)
        self.assertEqual(0, proc_ok.returncode, proc_ok.stdout + proc_ok.stderr)
        ok_rec = receipt_of(proc_ok)
        self.assertEqual((True, True), (ok_rec["restored"], ok_rec["verified"]))
        self.assertEqual(original, self.remote_draft.read_bytes())
        self.assertEqual(published_bytes, (self.feature / "AR" / "story.md").read_bytes())
        self.assertEqual(attachment_bytes, attachment.read_bytes())
        item = self.manifest_doc()["restore"]["items"]["AR-design.md"]
        self.assertEqual(item["backup"]["sha256"], item["readback"]["sha256"])
        self.assertEqual(original, (self.feature / item["backup"]["path"]).read_bytes())
        self.assertEqual(1, len(list((self.feature / ".backups" / "cloud").glob("design-*.md"))), "restore 不该再备份一份")

    def test_restore_guards_missing_prep_remote_change_and_already_at_target(self) -> None:
        """F4：缺恢复准备与外部并发改动都拒写；目标已在时只读验不重写并给正常回执。"""
        original = self.remote_draft.read_bytes()
        published = b"# Published Story\n\nBody.\n"
        self._seed_restorable_state(published_bytes=published, with_restore_prep=False)

        # 缺恢复准备
        proc = self.adapter("restore", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        receipt = receipt_of(proc)
        self.assertFalse(receipt["success"])
        self.assertIn("恢复准备", receipt["error"])
        self.assertEqual(published, self.remote_draft.read_bytes())
        self.assertNotIn("restore", self.manifest_doc())

        # 有恢复准备后，外部在系统上又改了正文
        self._seed_restorable_state(published_bytes=published, with_restore_prep=True, original_bytes=original)
        self.remote_draft.write_text("评审人后来改的正文\n", encoding="utf-8")
        proc = self.adapter("restore", AR, TOKEN)
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        error = receipt_of(proc)["error"]
        self.assertIn("于恢复准备后已变动", error)
        self.assertIn("一个字都未写", error)
        self.assertEqual("评审人后来改的正文\n", self.remote_draft.read_text("utf-8"))
        item = self.manifest_doc()["restore"]["items"]["AR-design.md"]
        self.assertNotIn("written_at", item)
        self.assertNotIn("readback", item)

        # 目标已在：远端已是覆盖前那份正文，只读验、不重写
        self.remote_draft.write_bytes(original)
        doc = self.manifest_doc()
        doc["restore"]["items"]["AR-design.md"]["observed_remote_sha256"] = sha256_hex(original)
        self.write_manifest(doc)
        before = self.remote_draft.stat().st_mtime_ns
        proc = self.adapter("restore", AR, TOKEN)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        receipt = receipt_of(proc)
        self.assertEqual((True, True), (receipt["restored"], receipt["verified"]))
        self.assertEqual(before, self.remote_draft.stat().st_mtime_ns, "已是目标还重写了一次")
        self.assertEqual(original, self.remote_draft.read_bytes())
        item = self.manifest_doc()["restore"]["items"]["AR-design.md"]
        self.assertEqual(item["backup"]["sha256"], item["readback"]["sha256"])
        self.assertNotIn("written_at", item)


class TestPublishIdentityAndReceiptRecovery(SystemCase):
    """S39：发布身份与取材回执写前保护——未发布、部分发布、已发布、无法验证的痕迹与恢复后的身份还原。"""

    def fetch_into(self, batch_name: str = "fetch-s39") -> subprocess.CompletedProcess:
        return self.adapter("fetch", AR, TOKEN, "--out", str(self.feature / "inbox" / batch_name))

    def test_seven_states_identity_protection_and_recovery(self) -> None:
        """A3/F2/F4：同一张外部票走初拉、部分写与重观察、有效发布、无法验证的痕迹与恢复后的身份还原。"""
        self.init_adapter_project()
        original = self.remote_draft.read_bytes()
        story_bytes = b"# Published Story\n\nBody.\n"
        proj_bytes = DESIGN_REVIEW_TEXT.encode("utf-8")

        # 初拉：本单正文是上游原件
        proc = self.fetch_into("fetch-initial")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        first = next(i for i in receipt_of(proc)["items"] if i["name"] == "AR-design.md")
        self.assertEqual("AR", first["role"])
        self.assertNotIn("delivery_return", self.receipt_file())
        self.assertNotIn("review_out", self.receipt_file())

        # 部分写：正文已写并读回，附件失败（尚未完成归档，无发布副本）
        self.remote_draft.write_bytes(story_bytes)
        self.write_manifest({
            "schema": 1,
            "feature": AR,
            "archive": {
                "id": "pub-s39-1",
                "prepared_at": "2026-12-01T00:00:00.000Z",
                "items": {
                    "AR-design.md": {
                        "local_path": "AR/story-src/baselines/registered-1/story.md",
                        "local_sha256": sha256_hex(story_bytes),
                        "remote_path": "design.md",
                        "written_at": "2026-12-01T00:00:30.000Z",
                        "readback": {"sha256": sha256_hex(story_bytes), "at": "2026-12-01T00:00:31.000Z"},
                    },
                    "design-review.md": {
                        "local_path": "AR/story-src/baselines/registered-1/blueprint-review.md",
                        "local_sha256": sha256_hex(proj_bytes),
                        "remote_path": "design-review.md",
                        "error": "attachments blocked",
                    },
                },
            },
        })
        proc = self.fetch_into("fetch-partial")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        observed = next(i for i in receipt_of(proc)["items"] if i["name"] == "AR-design.md")
        self.assertNotIn("role", observed)
        self.assertEqual("inbox/review/fetch-partial/AR-design.md", observed["saved"])
        self.assertTrue(self.receipt_file()["delivery_return"])
        review = {i["name"]: i for i in json.loads(
            (self.feature / "inbox" / "review" / "fetch-partial" / ".receipt.json").read_text(encoding="utf-8"))["items"]}
        self.assertEqual(("absent", False), (review["design-review.md"]["status"], "saved" in review["design-review.md"]),
                         "写失败的附件此刻不在系统上，重观察不得把它报成已取回")

        # 有效发布：归档已完成且发布副本存在
        att = self.remote_draft.parent / "attachments" / "design-review.md"
        att.parent.mkdir(parents=True, exist_ok=True)
        att.write_bytes(proj_bytes)
        published_doc = self.manifest_doc()
        published_doc["archive"]["completed_at"] = "2026-12-01T00:01:00.000Z"
        published_doc["archive"]["items"]["design-review.md"] = {
            "local_path": "AR/story-src/baselines/registered-1/blueprint-review.md",
            "local_sha256": sha256_hex(proj_bytes),
            "remote_path": "design-review.md",
            "written_at": "2026-12-01T00:00:50.000Z",
            "readback": {"sha256": sha256_hex(proj_bytes), "at": "2026-12-01T00:00:51.000Z"},
        }
        self.write_manifest(published_doc)
        published_copy = self.feature / ".backups" / "published" / "story.md"
        published_copy.parent.mkdir(parents=True, exist_ok=True)
        published_copy.write_bytes(story_bytes)

        proc = self.fetch_into("fetch-published")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        published = next(i for i in receipt_of(proc)["items"] if i["name"] == "AR-design.md")
        self.assertNotIn("role", published)
        self.assertEqual("inbox/review/fetch-published/AR-design.md", published["saved"])

        # 无法验证的痕迹一：台账说已完成归档，发布副本却不在——不得读成新采用
        published_copy.unlink()
        before, fetched_before = tree(self.feature), (self.feature / "AR" / "story-src" / "fetched.json").read_bytes()
        proc = self.fetch_into("fetch-lost-copy")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn(".backups/published/story.md", receipt_of(proc)["error"])
        self.assertEqual(before, tree(self.feature))
        self.assertEqual(fetched_before, (self.feature / "AR" / "story-src" / "fetched.json").read_bytes())
        published_copy.write_bytes(story_bytes)

        # 无法验证的痕迹二：发布台账读不出来——不得按任何身份取材
        kept_manifest = self.manifest.read_bytes()
        self.manifest.write_text('{"schema": 1, "archive": ', encoding="utf-8")
        before = tree(self.feature)
        proc = self.fetch_into("fetch-bad-ledger")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("AR/story-src/publish.json", receipt_of(proc)["error"])
        self.assertEqual(before, tree(self.feature))
        self.assertEqual('{"schema": 1, "archive": ', self.manifest.read_text("utf-8"))
        self.manifest.write_bytes(kept_manifest)

        # 恢复后身份还原：远端回到覆盖前的正文、撤销发布副本并记已完成恢复，再取材是上游原件而不是交付回流
        self.remote_draft.write_bytes(original)
        published_copy.unlink()
        restored_doc = self.manifest_doc()
        restored_doc["restore"] = {
            "archive_id": "pub-s39-1",
            "source_archive_id": "pub-s39-1",
            "prepared_at": "2026-12-01T00:02:00.000Z",
            "completed_at": "2026-12-01T00:02:10.000Z",
            "items": {
                "AR-design.md": {
                    "backup": {"path": ".backups/cloud/design-20261201000000.md", "sha256": sha256_hex(original)},
                    "written_at": "2026-12-01T00:02:05.000Z",
                    "readback": {"sha256": sha256_hex(original), "at": "2026-12-01T00:02:06.000Z"},
                },
            },
        }
        self.write_manifest(restored_doc)
        proc = self.fetch_into("fetch-restored")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        restored = next(i for i in receipt_of(proc)["items"] if i["name"] == "AR-design.md")
        self.assertEqual("AR", restored["role"])
        self.assertNotIn("delivery_return", self.receipt_file())

if __name__ == "__main__":
    unittest.main()
