"""本地需求系统替身：一个目录就是一套需求系统，一个子目录就是一张单。

外网 demo 用 `story.js` 屏蔽内网需求系统。它读一个真实存在的目录：取材把上游正文写进来源收件箱下的
取材批次，查无此单会停住。这里只判取材。归档、续写与恢复见 `test_s08_archive_operations.py`。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test/fixtures/demo-extension/adapters/scripts"
STORY_JS = SCRIPTS / "story.js"

AR = "AR70001"
SR = "SR70001"
RR = "RR70001"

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


class SystemCase(unittest.TestCase):
    """每个用例一套独立的需求系统与工作区。"""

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


class TestFetch(SystemCase):
    """KM-1：按单号取上游正文，写进来源收件箱下的一个取材批次。"""

    def fetch_into(self, ticket: str = AR, system: Path | None = None, out: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(STORY_JS), "fetch", ticket, "--out", str(out or self.batch()),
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
            ["node", str(installed / "story.js"), "fetch", AR, "--out", f"doc/features/{AR}/inbox/fetch-default"],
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
            ["node", str(installed / "story.js"), "fetch", AR, "--out", f"doc/features/{AR}/inbox/fetch-no-cfg"],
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


if __name__ == "__main__":
    unittest.main()
