"""`/story update` 的文件侧支持：先检测再决定要不要模型读，以及只读取材。

这一组锁住的是**确定性的那一半**——变化意味着什么归模型（方法在 `phases/update.md`），
这里只核脚本有没有把事实说准：

  ① 四种去向各走各的：真没变就退出、上一轮开着就不另起、基准缺席不冒充无变化、有变化才往下；
  ② 无变化那一趟**不留任何痕迹**，也不碰历史备份；
  ③ 启动前有人手改过的交付件必须被检出来——判定只看人和上游会动的八项，中间真源不算；
  ④ 读不到的来源单列成缺口，不当成「这份被删了」；
  ⑤ 输入阶段先停在材料关卡问补料，人答了、料登记进本轮才比；
  ⑥ `fetch` 只往本单 inbox 写正文，回执不进 inbox，一个业务文件都不碰；缺席与故障分开。

测不了的是「这次变化该怎么改」——那要读原文，归模型与真实运行。
"""
from __future__ import annotations

import atexit
import hashlib
import inspect
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

import yaml
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_story_build import (  # noqa: E402
    FEATURE, FIXTURE, REPO_ROOT, StoryBuildCase, ensure_flow_state,
)
from test_requirement_system import AR, RR, SR, STORY_JS, _env  # noqa: E402
from flow_steps import answer, write_gaps  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import end_target  # noqa: E402
import design_kit  # noqa: E402
import shared_state  # noqa: E402
from ext_workspace import DEV_EXT, link_framework

STORY_SCRIPTS = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
FLOW = STORY_SCRIPTS / "story_flow.py"
IMPORT_SOURCES = STORY_SCRIPTS / "import_sources.py"

if str(STORY_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(STORY_SCRIPTS))
import import_sources as import_sources_cli  # noqa: E402
import story_flow as story_flow_cli  # noqa: E402
from flow import state as flow_state  # noqa: E402


#: 一份能收口的 update-notes：四段里至少有「不变项与理由」表
NOTES = ("## 当前依据\n读过了。\n\n## 不变项与理由\n\n| 不变项 | 为什么不用改 |\n|---|---|\n"
         "| 验收口径 | 这一轮没有动到它 |\n")


#: 交给设计之后那份工作区的键：夹具、开发版扩展、造状态的脚本与 Framework 版本
WALKED = shared_state.digest(FIXTURE, *shared_state.COMMON, Path(__file__).with_name("flow_steps.py"),
                             FEATURE, shared_state.framework_version())


def _run_py_cli(main_fn, prog: str, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """进程内等价调用 story_flow.py / import_sources.py 等 Python CLI 入口。"""
    if str(STORY_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(STORY_SCRIPTS))
    argv = [prog, *args]
    old_argv, old_out, old_err = sys.argv, sys.stdout, sys.stderr
    old_cwd = os.getcwd()
    prev_view_owner = os.environ.get("STORY_VIEW_OWNER")
    out_buf, err_buf = io.StringIO(), io.StringIO()
    flow_state.TAMPER_NOTES.clear()
    code = 0
    try:
        if cwd is not None:
            os.chdir(cwd)
        sys.argv = argv
        sys.stdout = out_buf
        sys.stderr = err_buf
        try:
            code = int(main_fn() or 0)
        except SystemExit as exc:
            code = int(exc.code) if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    finally:
        sys.argv = old_argv
        sys.stdout = old_out
        sys.stderr = old_err
        if os.getcwd() != old_cwd:
            os.chdir(old_cwd)
        if prev_view_owner is None:
            os.environ.pop("STORY_VIEW_OWNER", None)
        else:
            os.environ["STORY_VIEW_OWNER"] = prev_view_owner
        flow_state.TAMPER_NOTES.clear()
    return subprocess.CompletedProcess(argv, code, out_buf.getvalue(), err_buf.getvalue())


def import_into(root: Path, feature_root: Path, files: dict[str, tuple[bytes, str]]) -> None:
    """往来源收件箱放件、写归类，经真实导入命令导成材料版本。"""
    inbox = feature_root / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    classify = {}
    for rel, (body, cls) in files.items():
        (inbox / rel).parent.mkdir(parents=True, exist_ok=True)
        (inbox / rel).write_bytes(body)
        classify[rel] = cls
    (inbox / ".classify.json").write_text(json.dumps(classify, ensure_ascii=False), encoding="utf-8")
    proc = _run_py_cli(import_sources_cli.main, str(IMPORT_SOURCES), "--feature", FEATURE, "--project-root", str(root))
    assert proc.returncode == 0, proc.stdout + proc.stderr


def cite_latest_prd(feature_root: Path) -> None:
    """材料表里产品需求那一行指当前阅读稿 `RR/prd.md`：它就是最新登记的那一版，作者不用改链接。"""


def revise_prd(root: Path, feature_root: Path, extra: str) -> None:
    """上游产品需求出了新版：直接给的原文 RR/prd.md 被改，导入把它登记成新版本。"""
    prd = feature_root / "RR" / "prd.md"
    prd.write_bytes(prd.read_bytes() + extra.encode("utf-8"))
    import_into(root, feature_root, {})


class UpdateCase(unittest.TestCase):
    """每个用例一份新工作区：update 会往需求目录里写镜像。

    走完交给设计的状态（夹具 → `before_init` → 真实流程命令走完 S1–S3 并提交提取稿）整轮只造一次（shared_state），各用例复制；
    改写了 `before_init` 的类按它自己的源码另造一份。
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        own = type(self).before_init is not UpdateCase.before_init
        name, key = ("update-walked", WALKED) if not own else (
            f"update-walked-{type(self).__name__}", shared_state.digest(WALKED, Path(inspect.getfile(type(self)))))
        shared_state.copy_tree(shared_state.shared_tree(name, key, self._walk), self.root)
        link_framework(self.root)
        self.feature_root = self.root / "doc" / "features" / FEATURE
        self.src = self.feature_root / "AR" / "story-src"
        self.updates = self.src / "updates"

    def _walk(self, base: Path) -> None:
        shutil.copytree(FIXTURE, base)
        link_framework(base)                 # 使用记录按原生身份认需求：init 之前的 begin 也要接上 Framework
        own = self.root, getattr(self, "feature_root", None)
        self.root, self.feature_root = base, base / "doc" / "features" / FEATURE     # 钩子按 self.root 操作：指向在造的这一份
        try:
            self.before_init()
        finally:
            self.root, self.feature_root = own
        ensure_flow_state(base, FEATURE, base / "doc" / "features" / FEATURE / "AR" / "story-src")

    def before_init(self) -> None:
        """夹具走 story init 之前的一步：多数用例什么也不做。"""

    def update(self, *extra: str) -> dict:
        """不写 `--action` 就是 prepare：多数用例测的是比较本身，输入阶段另有一组。"""
        if "--action" not in extra:
            extra = ("--action", "prepare", *extra)
        if "prepare" in extra and "--result" not in extra:
            extra = (*extra, "--result", "documents")
        return self.flow("update", *extra)

    def flow(self, mode: str, *extra: str) -> dict:
        proc = _run_py_cli(
            story_flow_cli.main, str(FLOW), mode, "--feature", FEATURE,
            "--project-root", str(self.root), *extra,
        )
        rows = [l for l in proc.stdout.splitlines() if l.strip().startswith("{")]
        self.assertTrue(rows, f"stdout 里没有结果 JSON：{proc.stdout}\n{proc.stderr}")
        return json.loads(rows[-1])

    def ask_questions(self, *items: dict) -> dict:
        """按本轮必要问题写问法文件，经真实 `status --questions-file` 生成一次集中 ask。"""
        path = self.root / ".questions.json"
        path.write_text(json.dumps({"items": list(items)}, ensure_ascii=False), encoding="utf-8")
        out = self.flow("status", "--questions-file", str(path))
        self.assertTrue(out.get("success", True), out)
        return out["ask"]

    def business_question(self, item_id: str, question: str | None = None,
                          options: list[str] | None = None) -> dict:
        return {"item_id": item_id, "question": question or f"{item_id}：要定的是哪一件？",
                "options": options if options is not None else [],
                "recommend": "", "reason": "阻断当前切片，当前用户有权决定",
                "source_ref": "AR/story.md"}

    def answer_question(self, ask: dict, item_id: str, reply: str) -> dict:
        return self.flow("decide", "--ask", ask["ask_id"], "--item", item_id, "--reply", reply)

    def rounds(self) -> list[str]:
        """盘上有几轮 —— 只数轮次目录。"""
        return sorted(d.name for d in self.updates.iterdir()
                      if d.is_dir() and not d.name.startswith("."))

    def close_latest(self) -> str:
        """把最后一轮标成 closed——正常由 C2 的 `close` 做，这里只为构造「上次已处理的版本」。"""
        latest = self.updates / self.rounds()[-1]
        rec = json.loads((latest / "record.json").read_text(encoding="utf-8"))
        rec["status"] = "closed"
        (latest / "record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
        return latest.name


class TheFirstRunHasNoBaseline(UpdateCase):
    def test_no_previous_version_is_incomplete_not_unchanged(self) -> None:
        """首次没有可比的版本：说清「说不出原来怎么写」，**不许报无变化**；镜像只留本扩展拥有文件，排除保护对象与报告/备份。"""
        for rel in ("spec/reports/verifier.material." + "a" * 64 + ".json",
                    ".backups/local/prd-20260920.md", "spec/revalidation.json"):
            target = self.feature_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("{}", encoding="utf-8")
        out = self.update()
        self.assertEqual("incomplete", out["comparison"], out)
        self.assertFalse(out["baseline"])
        self.assertIn("没有上次已处理的版本", out["action"])
        before = self.updates / out["update"] / "before"
        self.assertTrue((before / "AR" / "story.md").is_file(), "镜像里没有 story")
        self.assertFalse((before / "AR" / "design.md").exists(), "受保护的上游原件进了镜像")
        self.assertFalse((before / "spec" / "reports").exists(), "阶段报告进了镜像")
        self.assertFalse((before / ".backups").exists(), "导入备份进了镜像")
        self.assertFalse((before / "spec" / "revalidation.json").exists(), "重验过程件进了镜像")
        rec = json.loads((self.updates / out["update"] / "record.json").read_text(encoding="utf-8"))
        self.assertIn("AR/story.md", rec["owned_before"])
        self.assertNotIn("AR/design.md", rec["owned_before"])
        self.assertEqual("documents", rec["requested_result"])


class OneRoundAtATime(UpdateCase):
    def test_an_open_round_is_resumed_not_restarted(self) -> None:
        """上一轮还开着就接着做：新镜像会把旧的恢复依据盖掉。"""
        first = self.update()["update"]
        again = self.update()
        self.assertEqual("resume", again["comparison"])
        self.assertEqual(first, again["update"])
        self.assertEqual(1, len(self.rounds()), "开着的时候又建了一轮")


class NothingChangedIsAFactNotAnExit(UpdateCase):
    """八项都没变是交给模型的事实：照常开这一轮，要不要改由模型读原文与人的要求判（U44）。"""

    def setUp(self) -> None:
        super().setUp()
        self.update()
        self.closed = self.close_latest()

    def test_an_original_imported_since_the_last_close_is_listed(self) -> None:
        """只取图的原件也是一个来源：上次收口以来新导入的就列出来，带没带来业务变化由模型读原件判。"""
        docx = REPO_ROOT / "test" / "cases" / "auto-topup" / "supplements" / "交通卡自动充值.docx"
        import_into(self.root, self.feature_root, {"改版稿.docx": (docx.read_bytes(), "IMAGES")})
        self.flow("round")
        out = self.update()
        self.assertEqual("changed", out["comparison"], out)
        self.assertEqual([("local:改版稿.docx", "IMAGES")], [(s["source_id"], s["class"]) for s in out["imported"]])
        self.assertIn(f"{out['imported'][0]['dir']}（IMAGES）", out["action"])


class EditsMadeBeforeTheRunAreCaught(UpdateCase):
    #: 人会直接动的交付件。**少盯一份，它的手改就永远检不出来**，
    #: 而且会被报成「无变化」退出——比漏报更糟的是它看起来像结论。
    WATCHED = {
        "AR/story.md": "# 需求故事\n\n首版。\n",
    }
    #: 模型据交付件写出来的中间真源：随交付件的修订而变，是结果不是原因，不进判定。
    DERIVED = {
        "AR/story-src/story-template.md": "# 写作设计\n",
        "contracts.yaml": "contracts: []\n",
    }

    def setUp(self) -> None:
        super().setUp()
        # 基准要在「人动手之前」建好，所以这几份先写进去再跑第一轮。
        for rel, text in {**self.WATCHED, **self.DERIVED}.items():
            target = self.feature_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        self.update()
        self.close_latest()

    def test_every_watched_product_shows_up_when_hand_edited(self) -> None:
        """同一套观察矩阵：中间真源手改不报变化，人手改交付件、新上游版本与删除产品逐项被检出。"""
        for rel in self.DERIVED:
            target = self.feature_root / rel
            target.write_text(target.read_text(encoding="utf-8") + "# 手改\n", encoding="utf-8")
        self.assertEqual("unchanged", self.update()["comparison"])
        self.close_latest()

        for rel in self.WATCHED:
            with self.subTest(rel=rel):
                target = self.feature_root / rel
                target.write_text(target.read_text(encoding="utf-8") + "\n# 人手改的一行\n",
                                  encoding="utf-8")
                out = self.update()
                self.assertEqual("changed", out["comparison"], out)
                self.assertIn(rel, out["changed"], out)
                # 每一轮都要关掉，否则下一份会撞上 resume。
                self.close_latest()

        revise_prd(self.root, self.feature_root, "\n补一句。\n")
        upstream = self.update()
        self.assertEqual("changed", upstream["comparison"], upstream)
        self.assertIn("source:direct:RR/prd.md", upstream["changed"])
        self.close_latest()

        (self.feature_root / "AR" / "story.md").unlink()
        removed = self.update()
        self.assertIn("AR/story.md", removed["changed"], removed)


class UnreadableIsAGapNotADeletion(UpdateCase):
    """在盘上、但读不出来——这是缺口，**不是「它被删了」，更不是「没有变化」**。

    这一条要在进程内跑：让某一份的读取抛 OSError，子进程里没法构造。
    """

    def setUp(self) -> None:
        super().setUp()
        self.update()
        self.close_latest()

    def prepare_with_broken_read(self, broken: str) -> dict:
        core = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core")
        sys.path.insert(0, str(core))
        try:
            from flow import update as update_mod  # noqa: PLC0415
            real = update_mod.registry.file_digest

            def flaky(path):
                if path.name == broken:
                    raise OSError("装作读不出来")
                return real(path)

            with unittest.mock.patch.object(update_mod.registry, "file_digest", flaky):
                return update_mod.cmd_update_prepare(self.feature_root, FEATURE, "documents")
        finally:
            sys.path.remove(str(core))

    def test_it_is_reported_as_a_gap(self) -> None:
        out = self.prepare_with_broken_read("story.md")
        self.assertNotEqual("unchanged", out["comparison"], "读不到却报了无变化")
        self.assertIn("AR/story.md", out["unreadable"], out)
        self.assertIn("这是缺口", out["action"])
        self.assertNotIn("AR/story.md", out["changed"], out)


class StatusReportsFactsNotJudgementCase(UpdateCase):
    """`status` 只报事实：有没有开着的、说明在不在、阶段闭没闭环。"""


class StatusReportsFactsNotJudgement(StatusReportsFactsNotJudgementCase):
    def test_status_gives_local_paths_and_no_adapter_command(self) -> None:
        """core 只报本地位置：取材命令由 SKILL 指导模型调用，core 不认识对接层的路径与参数。
        本工作区没有 `adapters/` 目录，core 照常工作。"""
        self.assertFalse((self.root / "doc" / "extensions" / "skills" / "story" / "scripts" / "adapters").exists())
        for action in ("status", "inputs"):
            with self.subTest(action):
                out = self.update("--action", action)
                inbox = (self.feature_root / "inbox").resolve().as_posix()
                self.assertEqual({"project_root": self.root.resolve().as_posix(),
                                  "feature_root": self.feature_root.resolve().as_posix(), "inbox": inbox,
                                  "review_inbox": (self.feature_root / "inbox" / "review").resolve().as_posix()},
                                 {k: v for k, v in out["paths"].items() if k != "fetch_batch"})
                self.assertTrue(out["paths"]["fetch_batch"].startswith(inbox + "/fetch-"), out["paths"])
                self.assertNotIn("fetch", out)
                text = json.dumps(out, ensure_ascii=False)
                self.assertNotIn("story.js", text)
                self.assertNotIn("adapters", text)

    def test_a_system_requirement_without_a_fetch_stops(self) -> None:
        """AC15：系统需求这一轮没取过上游就不报输入；回执缺时区时报流程错误不崩类型错。"""
        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        ar = self.feature_root.parent / "AR90008"
        shutil.copytree(self.feature_root, ar)
        ar_tz = self.feature_root.parent / "AR90010"
        shutil.copytree(self.feature_root, ar_tz)
        receipt = {"mode": "fetch", "reqNo": "AR90010", "fetchedAt": "2026-09-23T10:00:00", "items": []}
        (ar_tz / "AR" / "story-src" / "fetched.json").write_text(json.dumps(receipt), encoding="utf-8")
        sys.path.insert(0, str(core))
        try:
            from flow import update as update_mod  # noqa: PLC0415
            from flow.state import FlowError  # noqa: PLC0415
            with self.assertRaises(FlowError) as caught:
                update_mod.cmd_update_inputs(ar, "AR90008", self.root)
            self.assertIn("还没取上游", str(caught.exception))
            with self.assertRaises(FlowError) as caught_tz:
                update_mod.cmd_update_inputs(ar_tz, "AR90010", self.root)
            self.assertIn("带时区", str(caught_tz.exception))
        finally:
            sys.path.remove(str(core))


class ClosingBindsTheNotes(UpdateCase):
    def setUp(self) -> None:
        super().setUp()
        self.rid = self.update()["update"]

    def notes(self, text: str = NOTES) -> None:
        (self.updates / self.rid / "update-notes.md").write_text(text, encoding="utf-8")

    def test_no_notes_no_close(self) -> None:
        """没有说明、空白或缺少不变项与理由表就不收口——防的是优化一处、损坏另一处。"""
        out = self.update("--action", "close")
        self.assertIn("update-notes", out.get("error", ""))
        rec = json.loads((self.updates / self.rid / "record.json").read_text(encoding="utf-8"))
        self.assertEqual("open", rec["status"], "没收口成却把记录改了")
        self.notes("   \n\n")
        self.assertIn("update-notes", self.update("--action", "close").get("error", ""))
        self.notes("## 当前依据\n读过了。\n\n## 变化与影响\n改了上限。\n")
        out_missing_tbl = self.update("--action", "close")
        self.assertIn("不变项与理由", out_missing_tbl.get("error", ""), out_missing_tbl)

    def test_closing_keeps_text_for_the_next_comparison(self) -> None:
        self.notes()
        out = self.update("--action", "close")
        self.assertEqual("closed", out.get("status"), out)
        self.assertTrue((self.updates / self.rid / "after").is_dir())
        keep = self.updates / self.rid / "before" / "AR" / "story.md"
        was_before = keep.read_bytes()
        # 1) 有 after/ 时改正文能算出差异，且上一轮 before 镜像不被改写
        story = self.feature_root / "AR" / "story.md"
        story.write_text(story.read_text(encoding="utf-8") + "\n新加的一行\n", encoding="utf-8")
        nxt = self.update()
        self.assertEqual(was_before, keep.read_bytes(), "上一轮的镜像被这一趟改了")
        self.assertGreaterEqual(nxt["diffs"], 1, "有了比较正文却没算出差异")
        # 2) 无 after/（上一轮仅标记 closed）时无新改动仍开新轮且报 unchanged
        self.close_latest()
        unchanged = self.update()
        self.assertEqual("unchanged", unchanged["comparison"], unchanged)
        self.assertEqual(was_before, keep.read_bytes(), "上一轮的镜像被这一趟改了")


class RestoreFollowsTheTruthTable(UpdateCase):
    """恢复只动本扩展拥有的文件，逐份按开轮时、本轮完成点与现在的指纹判；受保护件与流程契约的其余字段一个字节不动。"""

    def setUp(self) -> None:
        super().setUp()
        self.rid = self.update()["update"]
        self.story = self.feature_root / "AR" / "story.md"
        self.was = self.story.read_bytes()

    def complete_point(self) -> None:
        """本轮完成点（story 登记或收口）记下的指纹：真实流程里由 `story` 登记与 `close` 写。"""
        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        sys.path.insert(0, str(core))
        try:
            from flow.update import record_owned_after  # noqa: PLC0415
            self.assertEqual(self.rid, record_owned_after(self.feature_root))
        finally:
            sys.path.remove(str(core))

    def test_protected_bytes_are_never_touched(self) -> None:
        changed = {}
        for rel in ("AR/design.md", "blueprint/component-blueprint.yaml"):
            target = self.feature_root / rel
            changed[rel] = target.read_bytes() + "开轮之后被改的字节\n".encode("utf-8")
            target.write_bytes(changed[rel])
        unit = self.feature_root / "balance-refresh" / "spec" / "spec.md"
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text("# 施工单位的 Spec（本轮原生写下）\n", encoding="utf-8")
        changed[unit.relative_to(self.feature_root).as_posix()] = unit.read_bytes()

        frozen = self.feature_root / "blueprint" / "requirement-source-materialization.json"
        frozen.write_text('{"artifact": "in-round"}\n', encoding="utf-8")
        framework = self.root / "framework"

        def tree(base: Path) -> dict[str, bytes]:
            return {p.relative_to(base).as_posix(): p.read_bytes() for p in base.rglob("*") if p.is_file()} if base.is_dir() else {}

        before = tree(framework)
        self.complete_point()
        out = self.update("--action", "restore")
        for rel, data in changed.items():
            self.assertEqual(data, (self.feature_root / rel).read_bytes(), f"受保护件 {rel} 被还原了")
            self.assertNotIn(rel, [c["file"] for c in out["conflicts"]])
        self.assertEqual('{"artifact": "in-round"}\n', frozen.read_text(encoding="utf-8"), "蓝图侧文件被恢复动了")
        self.assertFalse(any(c["file"].startswith("blueprint/") for c in out["conflicts"]))
        self.assertEqual(before, tree(framework), "恢复改了 Framework 的字节")

class RestoreRefusesWithoutAScene(UpdateCase):
    """还原不了时说清原因，**当前内容一个字节不动**——不能为了「还原」先把现在的丢了。"""

    def test_a_missing_scene_is_refused_and_current_content_kept(self) -> None:
        rid = self.update()["update"]
        spec = self.feature_root / "AR" / "story.md"
        spec.write_text(spec.read_text(encoding="utf-8") + "\n这一轮改的\n", encoding="utf-8")
        was = spec.read_bytes()
        shutil.rmtree(self.updates / rid / "before")
        out = self.update("--action", "restore")
        self.assertIn("没有留下 before/", out.get("error", ""), out)
        self.assertEqual(was, spec.read_bytes(), "还原失败却改了当前内容")


class AHumanDecisionInThisRoundIsRecordedVerbatim(UpdateCase):
    """update 里人定的设计问题沿同一组集中问答记录原话：只存问法、原话与出处，不另立决定账。"""

    def setUp(self) -> None:
        super().setUp()
        self.update()

    def test_it_records_the_asked_question_and_the_actual_words(self) -> None:
        ask = self.ask_questions(self.business_question("D1", "撤销宽限改多少小时？", ["保持 24 小时", "改 36 小时"]))
        out = self.answer_question(ask, "D1", "按 36 小时做")
        self.assertTrue(out.get("success"), out)
        record = json.loads((self.updates / self.rounds()[-1] / "record.json").read_text(encoding="utf-8"))
        row = record["answers"][0]
        self.assertEqual((ask["ask_id"], "D1", "按 36 小时做"),
                         (row["ask_id"], row["item_id"], row["reply"]))
        self.assertEqual("撤销宽限改多少小时？", row["question"])
        self.assertEqual(["保持 24 小时", "改 36 小时"], row["options"])
        self.assertEqual("AR/story.md", row["source_ref"])
        self.assertFalse({"target_ref", "source_revision", "mapped_by"} & set(row),
                         "原话记录带着目标/版本/映射来源")
        self.assertNotIn("答案已批准", json.dumps(out, ensure_ascii=False))
        flow = json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))
        self.assertNotIn("answers", flow["rounds"][-1], "开着的 update 把原话又抄进材料轮")
        # 导出原件同步带有问题、候选、原话与出处，且不写「所选」
        [exported_row] = [d for d in self.exported()["records"] if d.get("item_id") == "D1"]
        self.assertEqual(("撤销宽限改多少小时？", "按 36 小时做"), (exported_row["question"], exported_row["reply"]))
        self.assertEqual(["保持 24 小时", "改 36 小时"], exported_row["options"])
        self.assertNotIn("chosen", exported_row)
        self.assertFalse({"target_ref", "source_revision", "mapped_by"} & set(exported_row))
        text = next(p for p in (self.src / "answers").glob("人工答复-v*.md")
                    if "按 36 小时做" in p.read_text(encoding="utf-8"))
        self.assertNotIn("当前有效", text.read_text(encoding="utf-8"))

    def exported(self) -> dict:
        """最新导出的人答记录（answers.json）。"""
        index = json.loads((self.src / "materials.json").read_text(encoding="utf-8"))
        answers = next(s for s in index["sources"] if s["kind"] == "answer")
        return json.loads((self.feature_root / answers["versions"][-1]["original"]["path"]).read_text(encoding="utf-8"))

    def test_words_stay_across_close_and_restore_and_new_round_asks_again(self) -> None:
        """收口与还原都不撤销人的原话；新一次操作不拿上一轮同名题抵扣。"""
        ask = self.ask_questions(self.business_question("D1"))
        self.answer_question(ask, "D1", "按 36 小时做")
        (self.updates / self.rounds()[-1] / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertEqual("closed", self.update("--action", "close").get("status"))
        record = json.loads((self.updates / self.rounds()[-1] / "record.json").read_text(encoding="utf-8"))
        self.assertEqual(["按 36 小时做"], [a["reply"] for a in record["answers"]])
        self.assertNotIn("decisions", json.loads((self.src / "story-flow.json").read_text(encoding="utf-8")).get("update") or {},
                         "update 又存了一份决定账")
        self.assertIn("按 36 小时做", json.dumps(self.exported(), ensure_ascii=False))

        self.update()
        again = self.ask_questions(self.business_question("D1"))
        self.assertEqual(["D1"], again["pending"], "新一次操作把上一轮的同名题当成已答")
        self.assertTrue(self.answer_question(again, "D1", "还是 36 小时").get("success"))
        self.assertEqual("restored", self.update("--action", "restore").get("status"))
        restored_rec = json.loads((self.updates / self.rounds()[-1] / "record.json").read_text(encoding="utf-8"))
        self.assertEqual(["还是 36 小时"], [a["reply"] for a in restored_rec["answers"]])
        self.assertEqual(["按 36 小时做", "还是 36 小时"],
                         [d["reply"] for d in self.exported()["records"] if d.get("item_id") == "D1"])


class TheInputsStageAsksFirst(UpdateCase):
    """一次 update 先报输入、在材料关卡问一次要不要补料，人答了才比（D21）。

    关卡、侧车、人签、登记全是 init 第一级那一套；答的那一笔记在当前轮，不开新轮。
    """

    def setUp(self) -> None:
        super().setUp()
        self.update()
        self.close_latest()

    def contract(self) -> dict:
        return json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))

    def next_of(self) -> str:
        return self.flow("status")["next"]

    def answer(self, chosen: str = "confirm_scope", reply: str = "") -> dict:
        """答材料关卡：明确说编号（1=请人放料、2=材料就是全部），与真实人答同一协议。"""
        write_gaps(self.src)
        text = reply if reply.strip() in ("1", "2") else ("1" if chosen == "supplied" else "2")
        return answer(self.flow, "material_scope", text)

    def test_inputs_gate_ignores_earlier_timestamps_and_stays_in_one_round(self) -> None:
        """inputs 阶段不建新轮、不因早期关卡时间戳在未来而跳过；答复记进本轮，开轮后材料只确认一次。"""
        was = self.rounds()
        flow = self.contract()
        for gate in flow["rounds"][-1]["gates"]:
            gate["at"] = "2999-01-01T00:00:00+00:00"
        (self.src / "story-flow.json").write_text(json.dumps(flow, ensure_ascii=False), encoding="utf-8")
        out = self.update("--action", "inputs")
        self.assertEqual(("inputs", "inputs", "inventory_materials", was),
                         (out["stage"], self.contract()["update"]["stage"], self.next_of(), self.rounds()))
        self.assertEqual((self.feature_root / "inbox").resolve().as_posix(), out["paths"]["inbox"])
        write_gaps(self.src)
        self.assertEqual("await_gate:material_scope", self.next_of())

        rounds = len(self.contract()["rounds"])
        ans = self.answer()
        self.assertEqual("accepted", ans["outcome"], ans)
        self.assertEqual(rounds, len(self.contract()["rounds"]), "答补料开了新轮")
        gates = [g for g in self.contract()["rounds"][-1]["gates"] if g["gate"] == "material_scope"]
        self.assertEqual(2, len(gates), "这一笔没追加到本轮")
        self.assertEqual("update_prepare", self.next_of())
        prep = self.update()
        self.assertEqual("unchanged", prep["comparison"], prep)
        self.assertNotIn("stage", self.contract()["update"])

        revise_prd(self.root, self.feature_root, "\n单日上限 300。\n")
        self.assertEqual("refresh_round", self.next_of())
        self.flow("round")
        self.assertEqual(rounds, len(self.contract()["rounds"]), "update 期间开了新轮")
        blocked = self.flow("decide", "--gate", "material_scope", "--ask", "x", "--reply", "1")
        self.assertIn("本轮材料已经确认过了", blocked.get("error", ""))
        self.assertEqual(rounds, len(self.contract()["rounds"]))


class ConstructionFactsComeFromTheUnits(unittest.TestCase):
    """施工事实按需求关联的蓝图逐个施工单位读：身份与目录由原生读蓝图时给出，阶段读 harness 自己写的 summary。"""

    @classmethod
    def setUpClass(cls) -> None:
        from test_knowledge_task import BLUEPRINT, make_project  # noqa: PLC0415 —— 真实蓝图与施工单位的工程
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = make_project(root=Path(cls._tmp.name) / "p")
        cls.unit = cls.root / "doc" / "features" / BLUEPRINT / "balance-refresh"
        # 需求与蓝图同根：需求目录就是蓝图所在的那一个
        feature_root = cls.root / "doc" / "features" / BLUEPRINT
        (feature_root / "AR" / "story-src").mkdir(parents=True)
        cls.feature = BLUEPRINT
        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        sys.path.insert(0, str(core))
        try:
            from flow.state import save  # noqa: PLC0415
            save(feature_root, {"schema": 7, "status": "gathering", "rounds": []})
        finally:
            sys.path.remove(str(core))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def status(self) -> dict:
        proc = _run_py_cli(story_flow_cli.main, str(FLOW), "update", "--feature", self.feature,
                           "--project-root", str(self.root), "--action", "status")
        return json.loads([l for l in proc.stdout.splitlines() if l.strip().startswith("{")][-1])

    def summary(self, text: str) -> None:
        reports = self.unit / "spec" / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / "summary.json").write_text(text, encoding="utf-8")

    def test_a_closed_phase_without_fresh_evidence_is_listed_as_stale(self) -> None:
        """summary 写着闭环而原生证据不新鲜或仍有阻断：历史闭环照列，同时列入 stale_units 并给出阻断动作。"""
        self.summary(json.dumps({"verdict": "PASS", "closure_status": "closed"}))
        out = self.status()
        [unit] = out["units"]
        [phase] = unit["phases"]
        self.assertEqual("closed", phase["closure"], "历史闭环被抹掉了")
        self.assertNotEqual("fresh", phase["evidence"])
        self.assertFalse(phase["current"])
        self.assertIs(False, unit["disposition"]["completion_eligible"])
        blocking = phase["blocking"]
        self.assertTrue(blocking, "原生的当前必修没有落到这个阶段")
        self.assertTrue(all(b["action"] in ("repair", "verify", "wait") for b in blocking), blocking)
        [stale] = out["stale_units"]
        self.assertEqual(("balance-refresh", "spec"), (stale["change_unit_id"], stale["from"]))
        self.assertEqual(blocking, stale["phases"][0]["blocking"])

    def test_unit_level_dispositions_are_disclosed_apart_from_phases(self) -> None:
        """阶段都闭环且新鲜，原生处置还有单位级的事：完成阻断、只限发布、可披露、读不出各有输出，不编造从哪个阶段重做。"""
        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        sys.path.insert(0, str(core))
        try:
            from flow.update import stale_text, stale_units  # noqa: PLC0415
        finally:
            sys.path.remove(str(core))

        def unit(disposition: dict, current: bool = True) -> dict:
            return {"change_unit_id": "a", "feature_id": "cu-a", "disposition": disposition, "phases": [
                {"phase": "spec", "readable": True, "closure": "closed", "evidence": "fresh", "current": current, "blocking": []}]}

        def ok(**over) -> dict:
            return {"status": "ok", "completion_eligible": True, "release_ready": True,
                    "completion_blocking": [], "release_blocking": [], "disclosed": [], **over}

        cases = {
            "单位完成阻断": (ok(completion_eligible=False, release_ready=False, completion_blocking=[
                {"id": "goal_run_identity_intact", "phase": "*", "owner": "harness", "action": "repair", "detail": "运行身份断了"}]),
                "completion_blocking", ["单位完成受阻：goal_run_identity_intact（repair，负责方 harness）", "不重做没受影响的业务阶段"]),
            "只限制发布": (ok(release_ready=False, release_blocking=[
                {"id": "release_gate", "phase": "spec", "owner": "spec", "action": "verify", "detail": "发布前要复核"}]),
                "release_blocking", ["只限制发布：release_gate（verify，负责方 spec）", "普通完成照原生结论"]),
            "可披露": (ok(disclosed=[{"id": "known_residual", "phase": "*", "owner": None, "action": "disclose", "detail": "已知残差"}]),
                     "disclosed", ["交付时要披露：known_residual（disclose）", "不当作缺陷"]),
        }
        for name, (disposition, key, pieces) in cases.items():
            with self.subTest(case=name):
                [stale] = stale_units([unit(disposition)])
                self.assertEqual([], stale["phases"])
                self.assertNotIn("from", stale)
                self.assertEqual([key], list(stale["unit"]))
                text = stale_text([stale])
                for piece in pieces:
                    self.assertIn(piece, text)
                self.assertNotIn("最早未完成的阶段", text)
        with self.subTest(case="处置读不出"):
            [stale] = stale_units([unit({"status": "unknown", "why": "原生读取失败"}, current=False)])
            self.assertEqual(([], "原生读取失败"), (stale["phases"], stale["disposition_unknown"]))
            self.assertNotIn("from", stale)
            text = stale_text([stale])
            self.assertIn("当前处置读不出（原生读取失败）", text)
            self.assertIn("不据此重做阶段", text)
            self.assertNotIn("最早未完成的阶段", text)
        self.assertEqual([], stale_units([unit(ok())]), "没有要交代的事却被列出")


class TheRequestedResultDecidesTheClose(UpdateCase):
    """本轮终点照人的请求记：只取材与澄清是 materials，要同步人读件是 documents；终点不为收口降级。"""

    def open_round(self, result: str) -> str:
        rid = self.update("--result", result)["update"]
        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        return rid

    def test_the_result_can_grow_but_not_shrink(self) -> None:
        self.assertIn("--result", self.flow("update", "--action", "prepare").get("error", ""))
        self.assertFalse(self.updates.exists() and self.rounds(), "没记终点却开了轮")
        rid = self.open_round("materials")
        story = self.feature_root / "AR" / "story.md"
        story.write_text(story.read_text(encoding="utf-8") + "\n改了一段\n", encoding="utf-8")
        out = self.update("--action", "close")
        self.assertIn("documents", out.get("error", ""), out)
        self.assertEqual("documents", self.update("--result", "documents")["requested_result"])
        refused = self.update("--result", "materials")
        self.assertIn("只能从 materials 改为 documents", refused.get("error", ""), refused)
        rec = json.loads((self.updates / rid / "record.json").read_text(encoding="utf-8"))
        self.assertEqual("documents", rec["requested_result"])


class SameNamedOriginalSteps:
    """V01 的真实入口步骤：update inputs、材料关卡、import_sources、prepare、round、设计同步、restore、close。
    同一位置放入改过的原件导入后就是同一来源的新版本，旧版本留着；设计同步后需求条目采用各来源最新的版本。
    不手改材料索引或蓝图条目。混入 UpdateCase 一族使用。"""

    NOTES = ("## 当前依据\n读过了。\n\n## 不变项与理由\n\n| 不变项 | 为什么不用改 |\n|---|---|\n"
             "| 验收口径 | 没动 |\n")
    NAME = "甲需求.md"

    def setUp(self) -> None:
        super().setUp()
        self.inbox = self.feature_root / "inbox"
        self.inbox.mkdir(parents=True, exist_ok=True)
        #: 作者据新材料改写的可改件：撤回按它的指纹判冲突
        self.basis = self.src / "doc-refresh.md"

    def index(self) -> dict:
        return json.loads((self.src / "materials.json").read_text(encoding="utf-8"))

    def versions(self) -> list[dict]:
        """这份原件这个来源的全部版本。"""
        return next((s["versions"] for s in self.index()["sources"] if s["source_id"] == f"local:{self.NAME}"), [])

    def canonical(self) -> Path:
        return self.feature_root / "blueprint" / "component-blueprint.yaml"

    def adopted(self) -> int | None:
        """蓝图需求条目采用的是这个来源的第几版；没采用为 None。"""
        text = self.canonical().read_text(encoding="utf-8")
        # 留存按内容起名：改回旧内容的新版本与旧版本共用一份文件，引用那个文件就是采用了用它的最新一版
        by_path: dict[str, int] = {}
        for r in self.index()["files"]:
            if r["source_id"] == f"local:{self.NAME}":
                by_path[r["path"]] = max(by_path.get(r["path"], 0), r["version"])
        hits = {v for path, v in by_path.items() if f"doc/features/{FEATURE}/{path}" in text}
        self.assertLessEqual(len(hits), 1, f"同一来源采用了不止一版：{hits}")
        return next(iter(hits), None)

    def original(self, version: int) -> bytes:
        """这个来源第 `version` 版的原件字节（材料版本导入后不改）。"""
        v = next(v for v in self.versions() if v["version"] == version)
        return (self.feature_root / v["original"]["path"]).read_bytes()

    def adopt(self, data: bytes, basis: str) -> str:
        """一次采用：材料关卡答补料 → 导入 → 开轮 → 登记本轮 → 作者写下依据 → 设计同步，需求条目采用新版本；返回本轮 id。"""
        (self.inbox / self.NAME).write_bytes(data)
        self.assertIn(f"inbox/{self.NAME}", self.update("--action", "inputs")["pending"])
        write_gaps(self.src)
        self.assertEqual("accepted", answer(self.flow, "material_scope", "1")["outcome"])
        (self.inbox / ".classify.json").write_text(json.dumps({self.NAME: "RR"}, ensure_ascii=False), encoding="utf-8")
        proc = _run_py_cli(import_sources_cli.main, str(IMPORT_SOURCES), "--feature", FEATURE,
                           "--project-root", str(self.root))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        rid = self.update()["update"]
        self.assertIsNone(self.flow("round").get("error"))
        self.basis.write_text(f"# 当前依据\n\n{basis}\n", encoding="utf-8")
        design_kit.install_blueprint(self.root, FEATURE, design_kit.ACCESS)
        self.assertEqual(self.versions()[-1]["version"], self.adopted(), "设计同步后没采用新版本")
        return rid

    def close(self, rid: str) -> None:
        (self.updates / rid / "update-notes.md").write_text(self.NOTES, encoding="utf-8")
        out = self.update("--action", "close")
        self.assertEqual("closed", out.get("status"), out)

    def resolve_conflicts(self, out: dict) -> None:
        """人按冲突给的开轮版本定回去（开轮时没有的那份就删掉）。"""
        for c in out["conflicts"]:
            if c.get("before"):
                (self.feature_root / c["file"]).write_bytes((self.feature_root / c["before"]).read_bytes())
            else:
                (self.feature_root / c["file"]).unlink()


class TheAdoptedOriginalIsTracedThroughRetirement(SameNamedOriginalSteps, UpdateCase):
    """设计采用的那一版原件按材料版本的路径与摘要核：同一位置导入新版、登记本轮之后，审查对象仍列着采用的那一版；
    那一版的原件不在了就报缺口，不拿同一来源的新版本顶替。"""

    OBJECT = """
import { pathToFileURL } from 'node:url';
const [mod, root, feature] = process.argv.slice(1);
const { reviewObject } = await import(pathToFileURL(mod).href);
const o = reviewObject(root, feature, { withTask: false });
process.stdout.write(JSON.stringify({ rows: o.rows.map(r => [r.path, r.label]), problems: o.problems }));
"""

    def review_object(self) -> dict:
        mod = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "review-object.mjs"
        proc = subprocess.run(["node", "--input-type=module", "-e", self.OBJECT, str(mod), str(self.root), FEATURE],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    NAME = "甲需求.docx"
    DOCX = REPO_ROOT / "test" / "cases" / "auto-topup"

    def test_the_adopted_version_is_traced_and_a_lost_one_is_named(self) -> None:
        v1 = (self.DOCX / "supplements" / "交通卡自动充值.docx").read_bytes()
        self.close(self.adopt(v1, "按甲需求第一版。"))
        first = self.versions()[0]
        (self.inbox / self.NAME).write_bytes((self.DOCX / "update-inputs" / "交通卡自动充值-v2.docx").read_bytes())
        self.update("--action", "inputs")
        write_gaps(self.src)
        answer(self.flow, "material_scope", "1")
        (self.inbox / ".classify.json").write_text(json.dumps({self.NAME: "RR"}, ensure_ascii=False), encoding="utf-8")
        done = _run_py_cli(import_sources_cli.main, str(IMPORT_SOURCES), "--feature", FEATURE,
                           "--project-root", str(self.root))
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.update()
        self.assertIsNone(self.flow("round").get("error"))
        self.assertEqual(1, self.adopted(), "设计没同步，采用版应仍是第一版")
        self.assertEqual([1, 2], [v["version"] for v in self.versions()])

        got = self.review_object()
        original = first["original"]["path"]
        traced = [label for rel, label in got["rows"] if rel.endswith(original)]
        self.assertEqual(1, len(traced), got["rows"])
        self.assertIn(f"设计采用版本的原件 {original}", traced[0])
        self.assertIn(f"设计采用的阅读稿 {first['readable']['path']}", [label for _, label in got["rows"]])
        self.assertFalse([p for p in got["problems"] if "设计采用的" in p], got["problems"])

        (self.feature_root / original).unlink()
        lost = [p for p in self.review_object()["problems"] if original in p]
        self.assertTrue(lost, "采用的那一版原件不在了却没报")


class FetchOnlyWritesToTheInbox(unittest.TestCase):
    """只读取材：三份正文放本单来源收件箱的取材批次，与人补的料走同一条导入链；业务文件一个字节都不碰。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.system, self.project = root / "system", root / "project"
        self.feature = self.project / "doc" / "features" / AR
        for no, detail in ((RR, {"reqNo": RR, "type": "RR", "title": "产品需求"}),
                           (SR, {"reqNo": SR, "type": "SR", "title": "系统设计", "rrNo": RR}),
                           (AR, {"reqNo": AR, "type": "AR", "title": "开发需求",
                                 "parentNo": SR, "rrNo": RR})):
            (self.system / no).mkdir(parents=True)
            (self.system / no / "detail.json").write_text(
                json.dumps(detail, ensure_ascii=False), encoding="utf-8")
        (self.system / RR / "prd.md").write_text("# 产品需求\n\n单日上限 200。\n", encoding="utf-8")
        (self.system / SR / "design.md").write_text("# 系统设计\n\n三方分工。\n", encoding="utf-8")
        (self.system / AR / "design.md").write_text("# 开发需求\n\n上游先填了一版。\n",
                                                    encoding="utf-8")
        (self.feature / "AR").mkdir(parents=True)
        self.review = self.feature / "AR" / "review.md"
        self.review.write_text("# 评审记录\n\n人已经写过的意见。\n", encoding="utf-8")
        self.out = self.feature / "inbox" / "fetch-1"
        self.src = self.feature / "AR" / "story-src"

    def fetch(self, ar: str = AR, *extra: str) -> tuple[int, dict]:
        proc = subprocess.run(
            ["node", str(STORY_JS), "fetch", ar, "token", "--project-root", str(self.project),
             *extra],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            env={**_env(), "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system)})
        rows = [l for l in proc.stdout.splitlines() if l.strip().startswith("{")]
        self.assertTrue(rows, f"stdout 里没有回执：{proc.stdout}\n{proc.stderr}")
        return proc.returncode, json.loads(rows[-1])

    def test_a_published_story_comes_back_as_a_review_input(self) -> None:
        """发布过 Story 之后，系统上的本单正文是交付回流表面：进评审用途区，不带 role 进材料批次。"""
        self.src.mkdir(parents=True, exist_ok=True)
        (self.src / "story-flow.json").write_text(json.dumps({"archived": {"at": "2099-01-01T00:00:00+00:00"}}),
                                                  encoding="utf-8")
        backup = self.feature / ".backups" / "published" / "story.md"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text("# 已发布\n", encoding="utf-8")
        code, receipt = self.fetch(AR, "--out", str(self.out))
        self.assertEqual(0, code, receipt)
        self.assertTrue((self.feature / "inbox" / "review" / "fetch-1" / "AR-design.md").is_file(),
                        "交付回流件没进评审用途区")
        self.assertTrue((self.feature / "inbox" / "review" / "fetch-1" / ".receipt.json").is_file(),
                        "评审批次没有自己的回执")
        self.assertFalse((self.out / "AR-design.md").exists(), "回流件进了材料批次")
        batch = json.loads((self.out / ".receipt.json").read_text(encoding="utf-8"))
        self.assertNotIn("AR-design.md", [i["name"] for i in batch["items"]],
                         "回流件带着 role 进了材料批次回执")
        fetched = json.loads((self.src / "fetched.json").read_text(encoding="utf-8"))
        self.assertEqual("fetched", {i["name"]: i["status"] for i in fetched["items"]}["AR-design.md"])


if __name__ == "__main__":
    unittest.main()


class TheStoryRegistrationLeavesTheFirstBaseline(UpdateCase):
    """成文登记即留基准：第一次 update 也比得出「原来怎么写」，不再永远是 incomplete。"""

    def test_the_first_update_compares_against_the_registered_story(self) -> None:
        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        sys.path.insert(0, str(core))
        try:
            from flow.update import record_baseline  # noqa: PLC0415
            first = record_baseline(self.feature_root)
            self.assertTrue(first)
            # reopen 后再登记：只有成文基准、没有 update 记录时，基准换成这一次登记的
            (self.src / "updates" / first).rename(self.src / "updates" / "20000101-000000-story")
            second = record_baseline(self.feature_root)
            self.assertTrue(second)
            self.assertEqual([second], sorted(p.name for p in (self.src / "updates").iterdir()),
                             "旧的成文基准没换掉")
        finally:
            sys.path.remove(str(core))
        story = self.feature_root / "AR" / "story.md"
        story.write_text(story.read_text(encoding="utf-8") + "\n登记之后改的一行\n", encoding="utf-8")
        out = self.update()
        self.assertTrue(out["baseline"], out)
        self.assertIn("AR/story.md", out["changed"])


#: 登记好的那份工作区里，造它时那一次登记的原样输出
FIRST_REGISTRATION = ".first-registration.json"
REGISTERED = shared_state.digest(WALKED, "registered")


def _registered(base: Path) -> None:
    """走完交给设计的工作区装上审查机制，按正常一轮定稿、夹具审查者通过、接收、登记；记下那次登记的输出。"""
    shared_state.copy_tree(shared_state.shared_tree("update-walked", WALKED, UpdateCase()._walk), base)
    link_framework(base)
    design_kit.install_review_mechanism(base, DEV_EXT)
    build = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-build.mjs"

    def run(*args: str) -> subprocess.CompletedProcess:
        proc = subprocess.run(list(args), capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=180, cwd=str(base))
        if proc.returncode:
            raise RuntimeError(f"{args[:3]}：{proc.stdout}{proc.stderr}")
        return proc

    run("node", str(build), "review", "--action", "prepare", "--reader", "task", "--feature", FEATURE, "--project-root", str(base))
    design_kit.write_review(base, FEATURE, "pass")
    run("node", str(build), "review", "--action", "prepare", "--reader", "task", "--feature", FEATURE, "--project-root", str(base))
    proc = _run_py_cli(story_flow_cli.main, str(FLOW), "story", "--feature", FEATURE, "--project-root", str(base), cwd=base)
    if proc.returncode:
        raise RuntimeError(f"{(sys.executable, str(FLOW), 'story')}：{proc.stdout}{proc.stderr}")
    out = json.loads([line for line in proc.stdout.splitlines() if line.strip().startswith("{")][-1])
    if not out.get("success"):
        raise RuntimeError(f"登记没成：{out}")
    (base / FIRST_REGISTRATION).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


class StoryIsRegisteredAgainAfterChangesCase(UpdateCase):
    """story 登记之后要改：改完重跑 `story` 就是重新登记，不退状态、不碰流程契约（U39）。

    spec 阶段返修、update 轮内修订、归档后重拍范围三种情形走同一条链；
    09-26 实跑里 update 段卡在 reopen → complete → story 的死路上，模型手改了四次契约。
    """

    BUILD = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-build.mjs"
    #: 起手就是登记好的工作区：整轮只造一次（shared_state），本用例第一次 register() 交出造它时那次真实登记的原样结果
    START_REGISTERED = False

    def setUp(self) -> None:
        self.outputs: list[str] = []
        self._first: dict | None = None
        if not self.START_REGISTERED:
            super().setUp()
            # 登记前要经独立审查：审查对象里的章节合同与判据取工程里装的扩展
            design_kit.install_review_mechanism(self.root, DEV_EXT)
            return
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        shared_state.copy_tree(shared_state.shared_tree("update-registered", REGISTERED, _registered), self.root)
        link_framework(self.root)
        self.feature_root = self.root / "doc" / "features" / FEATURE
        self.src = self.feature_root / "AR" / "story-src"
        self.updates = self.src / "updates"
        self._first = json.loads((self.root / FIRST_REGISTRATION).read_text(encoding="utf-8"))

    def run_cmd(self, *args: str) -> subprocess.CompletedProcess:
        proc = subprocess.run(list(args), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=120, cwd=str(self.root))
        self.outputs.append(proc.stdout + proc.stderr)
        return proc

    def register(self) -> dict:
        """定稿并准备审查，夹具审查者给出通过的回复，重跑 prepare 接收，再登记。"""
        if getattr(self, "_first", None) is not None:      # 别的类借用这个方法时没有预登记
            out, self._first = self._first, None
            self.outputs.append(json.dumps(out, ensure_ascii=False))
            return out
        prepared = self.run_cmd("node", str(self.BUILD), "review", "--action", "prepare", "--reader", "task", "--feature", FEATURE,
                                "--project-root", str(self.root))
        self.assertEqual(0, prepared.returncode, prepared.stdout + prepared.stderr)
        design_kit.write_review(self.root, FEATURE, "pass")
        received = self.run_cmd("node", str(self.BUILD), "review", "--action", "prepare", "--reader", "task", "--feature", FEATURE,
                                "--project-root", str(self.root))
        self.assertEqual(0, received.returncode, received.stdout + received.stderr)
        out = self.flow("story")
        self.outputs.append(json.dumps(out, ensure_ascii=False))
        return out

    def rewrite_background(self, text: str) -> None:
        story_path = self.feature_root / "AR" / "story.md"
        story = story_path.read_text(encoding="utf-8")
        m = re.search(r"(?m)^(## (?:\d+\.\s*)?背景\n)(.*?)(?=\n(?:<!-- story-build:chapter |^## )|\Z)", story, re.S)
        self.assertIsNotNone(m, "AR/story.md 中未找到背景章")
        updated = story[:m.start()] + m.group(1) + "\n" + text.strip() + "\n" + story[m.end():]
        story_path.write_text(updated, encoding="utf-8")
        proc = self.run_cmd("node", str(self.BUILD), "check", "--draft", "--feature", FEATURE,
                            "--project-root", str(self.root))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def contract(self) -> dict:
        return json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))

    def design_syncs(self) -> None:
        """设计按当前材料同步：设计职责在 component-design 里让需求条目采用各来源最新的版本并重新准入。"""
        design_kit.install_blueprint(self.root, FEATURE, design_kit.ACCESS)

    def mark_archived(self) -> None:
        """归档由数据对接层执行、`archived` 登记要过交付门；这里经契约的读写函数记下标记。"""
        sys.path.insert(0, str(FLOW.parent))
        from flow.state import load, save  # noqa: PLC0415
        contract = load(self.feature_root)
        contract["archived"] = {"at": "2026-09-26T00:00:00+00:00"}
        save(self.feature_root, contract)

    def assert_no_hand_edit(self) -> None:
        for out in self.outputs:
            self.assertNotIn("手改", out)



class TheRegistrationSaysWhatRan(StoryIsRegisteredAgainAfterChangesCase):
    """登记链（全篇检查 → 审查结果 → 成文依据，一个 story-build 进程里按序跑）哪一步没成：说清做完了什么、哪几步没跑、
    归谁处理，已有登记原样保留；同内容重新登记不换登记时刻。故障注入只换那一个子进程，其余照真跑。"""

    START_REGISTERED = True

    CORE = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"

    def modules(self):
        sys.path.insert(0, str(self.CORE))
        self.addCleanup(lambda: str(self.CORE) in sys.path and sys.path.remove(str(self.CORE)))
        from flow import lifecycle, publish  # noqa: PLC0415
        from flow.state import FlowError  # noqa: PLC0415
        return lifecycle, publish, FlowError

    def registration_returning(self, outcome) -> tuple[str, list]:
        """在本进程里跑登记，登记前核的那个 story-build 子进程换成 outcome（异常就抛；
        `(退出码, stdout)` 就照它返回），其余子进程照真跑。返回报错与登记前核被调了几次。"""
        lifecycle, _, FlowError = self.modules()
        real, calls = subprocess.run, []

        def run(cmd, *args, **kwargs):
            if "registration-check" not in cmd:
                return real(cmd, *args, **kwargs)
            calls.append(cmd)
            if isinstance(outcome, Exception):
                raise outcome
            code, stdout = outcome
            return subprocess.CompletedProcess(cmd, code, stdout, "")

        with unittest.mock.patch.object(lifecycle.subprocess, "run", run), self.assertRaises(FlowError) as caught:
            lifecycle.cmd_story(self.feature_root, self.root)
        return str(caught.exception), calls

    def test_a_failed_first_step_says_nothing_else_ran(self) -> None:
        """第一步全篇检查没过：已完成无、后两步没跑，原输出带出来；已有登记原样保留，修好后重新审过即可登记。"""
        self.assertTrue(self.register().get("registered"), self.outputs[-1])
        registered = self.contract()
        story = self.feature_root / "AR" / "story.md"
        good = story.read_text(encoding="utf-8")
        head, rest = good.split("\n## ", 1)
        first, others = rest.split("\n## ", 1)
        story.write_text(f"{head}\n## {first}\n<!-- 待写：背景 -->\n\n## {others}", encoding="utf-8")
        out = self.flow("story")
        error = out.get("error", "")
        self.assertIn("story-build check 没通过", error, out)
        self.assertIn("已有的登记原样保留", error)
        self.assertIn("已完成：无", error)
        self.assertIn("没跑：review --action check、basis", error)
        self.assertIn("story_flow.py story --feature", error, "没给重新登记的入口")
        self.assertEqual((registered["status"], registered["story_basis"]),
                         (self.contract()["status"], self.contract()["story_basis"]), "没登记成却改了已有登记")
        story.write_text(good, encoding="utf-8")
        self.assertEqual("story_written", self.contract()["status"])
        self.assertFalse(self.flow("story").get("registered"), "改回原样后应与已有登记一致")

    def test_a_check_process_that_cannot_start_is_an_environment_matter(self) -> None:
        """登记前核进程起不来、脚本异常、被中断及缺少 node：按阶段与责任方如实归因，不让作者改稿。"""
        self.register()
        with self.subTest("cannot_start"):
            error, calls = self.registration_returning(FileNotFoundError("node 不见了"))
            self.assertIn("story-build registration-check 没能启动", error)
            self.assertIn("已完成：无", error)
            self.assertIn("运行环境问题，业务稿与派生件都不用改", error)
            self.assertEqual(1, len(calls))

        with self.subTest("internal_error"):
            steps = [{"name": "check", "status": "passed", "detail": ""}, {"name": "review", "status": "passed", "detail": ""},
                     {"name": "basis", "status": "error", "detail": "[story-build] 脚本自身异常：注入的故障"}]
            error, _calls = self.registration_returning((2, json.dumps({"ok": False, "steps": steps, "review": {"result": "pass"}})))
            self.assertIn("story-build basis 没有正常结束", error)
            self.assertIn("已完成：全篇检查通过；独立审查结果可消费", error)
            self.assertIn("不要为它改真源或正文", error)
            self.assertIn("扩展维护者", error)
            self.assertNotIn("按下面的报告处理", error)
            self.assertIn("注入的故障", error, "原始输出没带出来")

        with self.subTest("interrupted"):
            error, _calls = self.registration_returning((137, ""))
            self.assertIn("story-build registration-check 没有正常结束（退出码 137）", error)
            self.assertIn("进程被中断或运行环境出错", error)
            self.assertNotIn("扩展维护者", error)

        with self.subTest("without_node"):
            lifecycle, _, FlowError = self.modules()
            with unittest.mock.patch.object(lifecycle.shutil, "which", lambda _name: None), \
                    unittest.mock.patch.object(lifecycle.subprocess, "run") as run, self.assertRaises(FlowError) as caught:
                lifecycle.cmd_story(self.feature_root, self.root)
            run.assert_not_called()
            self.assertIn("找不到 node，story-build 一步都没启动", str(caught.exception))
            self.assertIn("运行环境问题", str(caught.exception))

    def archived_with(self, outcome, *, node: bool = True) -> str:
        """需求系统已写入之后的本地归档登记：交付门子进程换成 outcome（异常就抛，整数是退出码）。返回报错。"""
        _, publish, FlowError = self.modules()

        def run(cmd, *args, **kwargs):
            if isinstance(outcome, Exception):
                raise outcome
            return subprocess.CompletedProcess(cmd, outcome, "", "[story-build] 交付门的原始输出")

        which = (lambda _n: "node") if node else (lambda _n: None)
        with unittest.mock.patch.object(publish.subprocess, "run", run), \
                unittest.mock.patch.object(publish.shutil, "which", which), self.assertRaises(FlowError) as caught:
            publish.cmd_archived(self.feature_root, self.root)
        return str(caught.exception)

    def test_a_failed_local_archive_registration_never_asks_for_another_upload(self) -> None:
        """远端已写入后本地登记失败：哪一类失败都只补登记、不重新上传，也不断言远端那一份不合格。"""
        self.assertTrue(self.register().get("registered"), self.outputs[-1])
        cases = {"自身异常": (2, True, "扩展维护者"), "进程起不来": (FileNotFoundError("node 不见了"), True, "运行环境问题"),
                 "没有 node": (0, False, "装好 node"), "被中断": (137, True, "进程被中断"),
                 "交付门没过": (1, True, "不是需求系统里那一份")}
        for name, (outcome, node, why) in cases.items():
            with self.subTest(name):
                error = self.archived_with(outcome, node=node)
                self.assertIn(why, error)
                self.assertIn("只补登记：`python ", error)
                self.assertIn("doc/extensions/devops/base/skills/story/scripts/core/story_flow.py archived", error)
                self.assertIn("不要重新上传", error)
                self.assertNotIn("重新归档", error)
                self.assertNotIn("不合格", error)
                self.assertNotIn("archived", self.contract(), "没登记成却记了归档态")

class _ARegisteredStoryEntriesBase(SameNamedOriginalSteps, StoryIsRegisteredAgainAfterChangesCase):
    """V01（已登记起点）：v1 走真实审查与 `story` 登记并收口后，新一轮同名换版或只改表达，再撤回。"""

    def deliver(self) -> subprocess.CompletedProcess:
        return self.run_cmd("node", str(self.BUILD), "check", "--deliver", "--feature", FEATURE, "--project-root", str(self.root))

    def registered_v1(self) -> None:
        """v1 原件经材料关卡导入，设计同步采用它，材料清单改列原件（作者的事），审查通过后登记并收口。"""
        rid = self.adopt("# 甲需求\n\n单日上限 200。\n".encode("utf-8"), "单日上限 200，按甲需求。")
        story = self.feature_root / "AR" / "story.md"
        row = "| 甲需求 PRD [prd.md](../RR/prd.md) | [prd.md](../RR/prd.md) |"
        text = story.read_bytes().decode("utf-8")
        self.assertIn(row, text)
        story.write_bytes(text.replace(row, f"| 甲需求 [甲需求.md](../inbox/{self.NAME}) | [甲需求.md](../inbox/{self.NAME}) | 单日上限。 |\n" + row)
                          .encode("utf-8"))
        (self.updates / rid / "update-notes.md").write_text(self.NOTES, encoding="utf-8")
        self.assertTrue(self.register().get("success"), self.outputs[-1])
        self.close(rid)
        self.mark_archived()
        self.assertEqual("story_written", self.contract()["status"])

    def kept(self) -> dict:
        """撤回不该回写的：蓝图、关卡记录（含人的原话）、归档标记。"""
        contract = self.contract()
        return {"blueprint": self.canonical().read_bytes(),
                "gates": contract["rounds"][-1]["gates"], "archived": contract.get("archived")}


class ARegisteredStoryGoesThroughTheRealEntries(_ARegisteredStoryEntriesBase):
    def test_a_new_version_withdrawn_leaves_the_registration_to_sync(self) -> None:
        self.registered_v1()
        self.adopt("# 甲需求\n\n单日上限 300。\n".encode("utf-8"), "单日上限 300，按甲需求新版。")
        self.assertEqual(("story_written", "register_story"), (self.contract()["status"], self.flow("status")["next"]),
                         "设计采用了新版本，登记仍算成立")
        before = self.kept()
        out = self.update("--action", "restore")
        self.assertEqual("restore_conflicted", out["status"], out)
        self.resolve_conflicts(out)
        out = self.update("--action", "restore")
        self.assertEqual(("restored", []), (out["status"], out["conflicts"]), out)
        self.assertEqual(before, self.kept(), "撤回回写了蓝图、关卡记录或归档标记")
        self.assertEqual(2, self.adopted())
        self.assertIn("单日上限 200", self.original(1).decode("utf-8"), "v1 被动了")
        self.assertIn("单日上限 300", self.original(2).decode("utf-8"), "v2 被动了")
        self.assertEqual(("story_written", "register_story"), (self.contract()["status"], self.flow("status")["next"]),
                         "撤回之后把旧登记当成了现在的")
        self.assertNotEqual(0, self.deliver().returncode, "设计采用的来源换了而稿没重新登记，交付门却放行了")


class StoryIsRegisteredAgainAfterChanges(StoryIsRegisteredAgainAfterChangesCase):
    START_REGISTERED = True

    def test_update_round_change_is_registered_before_close(self) -> None:
        self.assertTrue(self.register().get("success"), self.outputs[-1])
        self.mark_archived()
        rid = self.update()["update"]
        self.rewrite_background("支付提交后用户要能看到回执状态，以服务端为准。")
        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        refused = self.update("--action", "close")
        self.assertIn("重新登记", refused.get("error", ""), refused)
        # 1) 改正式稿并获新稿 PASS 且图就绪后，未登记前 status/close 只指回 story 登记，不再要求重跑 prepare 全文独审
        prep = self.run_cmd("node", str(self.BUILD), "review", "--action", "prepare", "--reader", "task",
                            "--feature", FEATURE, "--project-root", str(self.root))
        self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
        design_kit.write_review(self.root, FEATURE, "pass")
        recv = self.run_cmd("node", str(self.BUILD), "review", "--action", "prepare", "--reader", "task",
                            "--feature", FEATURE, "--project-root", str(self.root))
        self.assertEqual(0, recv.returncode, recv.stdout + recv.stderr)
        st_ready = self.flow("status")
        self.assertEqual("register_story", st_ready.get("next"), st_ready)
        self.assertIn("story_flow.py story", st_ready.get("action", ""))
        self.assertNotIn("review --action prepare", st_ready.get("action", ""))
        close_ready = self.update("--action", "close")
        self.assertFalse(close_ready.get("success", True), close_ready)
        self.assertIn("story_flow.py story", close_ready.get("error", ""))
        self.assertNotIn("review --action prepare", close_ready.get("error", ""))
        # 2) 已接收原件被改坏 → status 与 close 同步拦截并指回 prepare 复核
        prep_meta = json.loads((self.src / "review" / "prepared.json").read_text(encoding="utf-8"))
        rep_path = self.root / prep_meta["last_received"]["report_file"]
        kept_rep = rep_path.read_bytes()
        rep_path.write_bytes(kept_rep + b"\n<!-- tampered -->\n")
        st_bad = self.flow("status")
        self.assertEqual("register_story", st_bad.get("next"), st_bad)
        self.assertIn("review --action prepare", st_bad.get("action", ""))
        close_bad = self.update("--action", "close")
        self.assertFalse(close_bad.get("success", True), close_bad)
        self.assertIn("review --action prepare", close_bad.get("error", ""))
        rep_path.write_bytes(kept_rep)

        self.assertTrue(self.register().get("success"), self.outputs[-1])
        closed = self.update("--action", "close")
        self.assertEqual("closed", closed.get("status"), closed)
        self.assertTrue(self.contract().get("archived"), "重新登记把归档标记弄丢了")
        status = self.flow("status")
        self.assertEqual("done", status["next"])
        self.assertIn("回写需求系统等人确认", status["action"], "收口之后没说本地已更新、回写待人确认")
        self.assert_no_hand_edit()


class RegisteredCase(UpdateCase):
    """已按蓝图成文登记的工程。"""

    def setUp(self) -> None:
        self.outputs: list[str] = []
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        key = shared_state.digest(WALKED, Path(__file__), Path(__file__).with_name("design_kit.py"))
        shared_state.copy_tree(shared_state.shared_tree("update-registered", key, self._build_registered), self.root)
        link_framework(self.root)
        self.feature_root = self.root / "doc" / "features" / FEATURE
        self.src = self.feature_root / "AR" / "story-src"
        self.updates = self.src / "updates"

    def _build_registered(self, base: Path) -> None:
        shared_state.copy_tree(shared_state.shared_tree("update-walked", WALKED, self._walk), base)
        link_framework(base)
        own = (getattr(self, "root", None), getattr(self, "feature_root", None),
               getattr(self, "src", None), getattr(self, "updates", None))
        self.root = base
        self.feature_root = base / "doc" / "features" / FEATURE
        self.src = self.feature_root / "AR" / "story-src"
        self.updates = self.src / "updates"
        try:
            design_kit.install_review_mechanism(base, DEV_EXT)
            self.assertTrue(StoryIsRegisteredAgainAfterChanges.register(self).get("success"), self.outputs[-1])
        finally:
            self.root, self.feature_root, self.src, self.updates = own

    run_cmd = StoryIsRegisteredAgainAfterChanges.run_cmd
    BUILD = StoryIsRegisteredAgainAfterChanges.BUILD


class PublishChecksTheExternalVersion(RegisteredCase):
    """发布前按交付门核资格，用取材回执逐件核 Story 正文、Review 附件与设计参考附件（蓝图的原生评审投影原字节）：
    E=L 跳过，E=B 可写，其余交人；三件都有这一版登记之后的读回才登记归档。本地单没有远端动作。
    需求系统单由编号决定，这里在进程内把本单当作系统单。"""

    #: 回执里的名字 → 本地来源（相对需求目录）
    NAMES = {"AR-design.md": "AR/story.md", "design-review.md": "blueprint/component-blueprint.review.md"}
    #: 发布前核对的交付门结果。这一组核的是外部版本、基线与授权的政策，交付门本身另有用例：默认把门的结论
    #: 换成「通过」，不为每个政策例重跑一次完整 deliver 检查；`None` 时跑真实的交付门（门的接线用例用它）
    GATE: tuple[bool, dict] | None = (True, {"ok": True, "notes": [], "problems": []})

    def call(self, name: str, *args, system: bool = True):
        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        sys.path.insert(0, str(core))
        try:
            from flow import publish  # noqa: PLC0415
            gate = self.GATE
            with unittest.mock.patch.object(publish, "system_requirement", lambda _: system), \
                    unittest.mock.patch.object(publish, "_gate", (lambda *_: gate) if gate is not None else publish._gate):
                return getattr(publish, name)(self.feature_root, *args)
        finally:
            sys.path.remove(str(core))

    @staticmethod
    def digest(body: bytes) -> str:
        return "sha256:" + hashlib.sha256(body).hexdigest()[:16]

    def local(self, name: str) -> bytes:
        return (self.feature_root / self.NAMES[name]).read_bytes()

    def system_body(self) -> bytes:
        """系统上原来那份开发需求正文：取材导入的开发需求来源第一版。"""
        return (self.feature_root / "AR" / "design.md").read_bytes()

    #: 对接层给出的系统交付要求：这一组用例的系统要求设计参考附件（三件）；两件的组合在专门的用例里改
    DESIGN_REQUIRED = True

    def receipt(self, body: bytes | None, when: str = "2099-01-01T00:00:00+00:00", status: str = "fetched",
                attachments: dict | None = None, checked: str | None = None, design_required: bool | None = None) -> None:
        """取材回执：正文给 body（None 是系统上没有），设计参考附件默认系统上没有；`checked` 给出时两件都记成上传读回；
        交付要求照对接层写（`design_required`，缺省取本组的系统要求）。"""
        items = []
        for name, value in (("AR-design.md", body), ("design-review.md", (attachments or {}).get("design-review.md"))):
            item = {"name": name, "status": (status if name == "AR-design.md" else "fetched") if value is not None else "absent"}
            if value is not None:
                item["digest"] = self.digest(value)
            if checked:
                item["checkedAt"] = checked
            items.append(item)
        required = self.DESIGN_REQUIRED if design_required is None else design_required
        (self.src / "fetched.json").write_text(json.dumps({"fetchedAt": when, "delivery_requirements": {"design_reference": required},
                                                           "items": items}), encoding="utf-8")

    def readback(self, checked: str, **digests: bytes) -> None:
        """对接层逐件写入并读回之后的回执：给出的各件记成读回的这一份与读回时刻，交付集合等其余字段原样。"""
        path = self.src / "fetched.json"
        receipt = json.loads(path.read_text(encoding="utf-8"))
        for item in receipt["items"]:
            name = item["name"].replace("-", "_").replace(".", "_")
            if name in digests:
                item.update(status="fetched", digest=self.digest(digests[name]), checkedAt=checked)
        path.write_text(json.dumps(receipt), encoding="utf-8")

    def uploaded(self, checked: str = "2099-01-01T00:00:00+00:00") -> None:
        """两件都已上传并读回：发布前核对（真实生产者）记下交付集合，回执里每件是本地当前这一份。"""
        self.receipt(self.local("AR-design.md"), attachments={"design-review.md": self.local("design-review.md")})
        self.publish()
        self.readback(checked, AR_design_md=self.local("AR-design.md"),
                      design_review_md=self.local("design-review.md"))

    def publish(self, reply=None, with_design: bool = False) -> dict:
        return self.call("cmd_publish", self.root, reply, with_design)

    def actions(self, out: dict) -> dict:
        return {r["item"]: r["action"] for r in out["items"]}

    def error(self, fn, *args) -> str:
        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        sys.path.insert(0, str(core))
        try:
            from flow.state import FlowError  # noqa: PLC0415
            with self.assertRaises(FlowError) as caught:
                fn(*args)
            return str(caught.exception)
        finally:
            sys.path.remove(str(core))

    def contract(self) -> dict:
        return json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))

    def test_an_external_edit_goes_to_a_person_and_the_grant_covers_only_that_change(self) -> None:
        self.receipt(self.system_body(), attachments={"design-review.md": "别人的附件\n".encode("utf-8")})
        att_out = self.publish()
        self.assertFalse(att_out["publishable"], att_out)
        self.assertEqual("conflict", self.actions(att_out)["design-review.md"])

        external = "别人在需求系统上改过的正文\n".encode("utf-8")
        self.receipt(external)
        out = self.publish()
        self.assertFalse(out["publishable"], out)
        self.assertIn("不直接覆盖", out["action"])
        confirmed = self.publish("看过了，按本地这一版覆盖")
        self.assertTrue(confirmed["publishable"], confirmed)
        grant = self.contract()["publish_overrides"][-1]
        self.assertEqual(("AR-design.md", self.digest(external), self.digest(self.local("AR-design.md")), "看过了，按本地这一版覆盖"),
                         (grant["item"], grant["external"], grant["local"], grant["reply"]))
        self.assertTrue(self.publish()["publishable"], "同一处改动、同一份本地件，授权该沿用")
        self.receipt("别人又改了一次\n".encode("utf-8"))
        self.assertFalse(self.publish()["publishable"], "外部又变了，旧授权被泛化沿用")

    def test_archived_needs_the_readbacks_of_this_version(self) -> None:
        self.receipt(self.system_body())
        self.assertIn("上传读回不全", self.error(lambda: self.call("cmd_archived", self.root)))
        self.uploaded(checked="2000-01-01T00:00:00+00:00")
        self.assertIn("早于这一版的登记", self.error(lambda: self.call("cmd_archived", self.root)), "旧读回放行了这一版")
        self.uploaded()
        receipt = json.loads((self.src / "fetched.json").read_text(encoding="utf-8"))
        receipt["items"][1] = {**receipt["items"][1], "status": "failed", "note": "本次发布读回尚未完成"}
        (self.src / "fetched.json").write_text(json.dumps(receipt), encoding="utf-8")
        self.assertIn("design-review.md", self.error(lambda: self.call("cmd_archived", self.root)))
        self.assertNotIn("archived", self.contract())
        self.uploaded()
        # 交付集合缺少系统要求的设计参考附件时，读回核对不成立、不登记
        f_path = self.src / "fetched.json"
        saved_fetched = f_path.read_bytes()
        r_omit = json.loads(saved_fetched.decode("utf-8"))
        r_omit["delivery"]["items"] = [i for i in r_omit["delivery"]["items"] if i["name"] != "design-review.md"]
        f_path.write_text(json.dumps(r_omit), encoding="utf-8")
        self.assertIn("缺系统要求的设计参考附件", self.error(lambda: self.call("cmd_archived", self.root)))
        f_path.write_bytes(saved_fetched)

        out = self.call("cmd_archived", self.root)
        self.assertTrue(out["archived"])
        archived = self.contract()["archived"]
        self.assertEqual(self.digest(self.local("design-review.md")), archived["design_review_digest"])
        self.assertEqual(self.contract()["story_basis"]["blueprint_ref"], archived["design_blueprint_ref"])
        for name, published in (("AR-design.md", "story.md"), ("design-review.md", "design-review.md")):
            self.assertEqual(self.local(name), (self.feature_root / ".backups" / "published" / published).read_bytes())

    def overwrite_the_system_body(self) -> bytes:
        """一次覆盖了系统正文的归档：发布前核对记下集合，对接层留下覆盖前正文的备份并逐件读回，再登记。返回那份备份。"""
        older = self.system_body()
        self.receipt(older)
        self.assertTrue(self.publish("系统上那份正文看过了，按本地这一版覆盖")["publishable"])
        backup = self.feature_root / ".backups" / "cloud" / "design-20990101000000.md"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(older)
        path = self.src / "fetched.json"
        receipt = json.loads(path.read_text(encoding="utf-8"))
        # 对接层真写了正文：覆盖关联记在回执顶层（取材与发布前核对都保留它），含覆盖前原件完整摘要
        receipt["body_write"] = {"target_digest": self.digest(self.local("AR-design.md")),
                                 "backup": ".backups/cloud/design-20990101000000.md",
                                 "backup_sha256": f"sha256:{hashlib.sha256(older).hexdigest()}",
                                 "written_at": "2099-01-01T00:00:00+00:00", "verified_at": "2099-01-01T00:00:00+00:00"}
        path.write_text(json.dumps(receipt), encoding="utf-8")
        self.readback("2099-01-01T00:00:00+00:00", AR_design_md=self.local("AR-design.md"),
                      design_review_md=self.local("design-review.md"))
        self.assertTrue(self.call("cmd_archived", self.root)["archived"])
        self.assertEqual(".backups/cloud/design-20990101000000.md", self.contract()["archived"]["body_backup"])
        return older

    def restored(self, prepare: bool = False, reply: str | None = None):
        return self.call("cmd_restored", prepare, reply)

    def test_a_body_written_before_an_attachment_failed_keeps_its_backup_for_restore_and_registration(self) -> None:
        """正文已真实覆盖、附件没写成、还没登记归档：重新取材之后，恢复准备取这次覆盖前的原件；
        同版续传读回齐了再登记，归档记的也是这次覆盖的备份。两条分支从同一个前态出发。"""
        older, story = self.system_body(), self.local("AR-design.md")
        self.receipt(older)
        self.assertTrue(self.publish("系统上那份正文看过了，按本地这一版覆盖")["publishable"])
        # 对接层：覆盖前备份、写正文并读回，记下覆盖关联；之后的附件写失败，没有登记归档
        rel = ".backups/cloud/design-20990101000000.md"
        (self.feature_root / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.feature_root / rel).write_bytes(older)
        written = {"target_digest": self.digest(story), "backup": rel,
                   "backup_sha256": f"sha256:{hashlib.sha256(older).hexdigest()}",
                   "written_at": "2099-01-01T00:00:00+00:00", "verified_at": "2099-01-01T00:00:01+00:00"}
        # 重新取材：外部正文已是本地这一份；对接层取材时原样带着覆盖关联（对接层的保留在 test_requirement_system 核）
        self.receipt(story, status="same", when="2099-01-02T00:00:00+00:00")
        path = self.src / "fetched.json"
        receipt = json.loads(path.read_text(encoding="utf-8"))
        receipt["body_write"] = written
        path.write_text(json.dumps(receipt), encoding="utf-8")
        self.assertNotIn("archived", self.contract())
        before = path.read_bytes()

        prepared = self.restored(True)
        self.assertEqual((rel, "write", self.digest(older)),
                         (prepared["restore"]["local"], prepared["restore"]["action"], prepared["restore"]["digest"]), prepared)

        path.write_bytes(before)
        out = self.publish()
        self.assertTrue(out["publishable"], out)
        self.assertEqual("skip", self.actions(out)["AR-design.md"], "正文已是本地这一份还要再写")
        self.assertEqual(written, json.loads(path.read_text(encoding="utf-8"))["body_write"], "发布前核对把覆盖关联丢了")
        self.readback("2099-01-03T00:00:00+00:00", AR_design_md=story,
                      design_review_md=self.local("design-review.md"))
        self.assertTrue(self.call("cmd_archived", self.root)["archived"])
        self.assertEqual(rel, self.contract()["archived"]["body_backup"], "登记没记这次覆盖的备份")

    def test_a_later_edit_on_the_system_is_not_restored_over_without_a_decision(self) -> None:
        """归档之后有人在系统上改了正文：恢复准备报冲突、不写准备项；人看过仍要恢复，原话只授权这一次的这一处。
        系统上已是恢复目标时只读回。"""
        older = self.overwrite_the_system_body()
        edited = "评审人后来改过的正文\n".encode("utf-8")
        self.receipt(edited, when="2099-01-02T00:00:00+00:00")
        out = self.restored(True)
        self.assertEqual((False, "conflict"), (out["restorable"], out["restore"]["action"]), out)
        self.assertNotIn("restore", json.loads((self.src / "fetched.json").read_text(encoding="utf-8")))
        out = self.restored(True, "看过了，按备份恢复")
        self.assertEqual("authorized", out["restore"]["action"], out)
        self.assertEqual(self.digest(edited), self.contract()["restore_overrides"][-1]["external"])
        self.receipt(older, when="2099-01-03T00:00:00+00:00")
        self.assertEqual("skip", self.restored(True)["restore"]["action"], "系统上已是恢复目标还要写")


class TheDeliveryChainRunsThroughTheAdapter(RegisteredCase):
    """发布、上传、登记与恢复串成一条真实交接：生产者写下的交付集合与恢复准备由对接层（本地替身系统上的真实函数）消费，
    对接层写下的读回由登记消费，测试不代填。核心侧在进程内把本单当系统单；对接层替身只认 AR 单号的命令行入口不经过，
    直接调它导出的函数。系统先不要求设计参考附件（两件）；之后系统要求它，再交付带上它（三件），送审终点据系统上的三件核到。"""

    # 只借发布用例的辅助（进程内调核心、摘要、本地来源），不继承它的用例
    NAMES = PublishChecksTheExternalVersion.NAMES
    #: 这条链真跑交付门
    GATE = None
    digest = staticmethod(PublishChecksTheExternalVersion.digest)
    call, local, system_body, publish, actions, contract = (
        PublishChecksTheExternalVersion.call, PublishChecksTheExternalVersion.local,
        PublishChecksTheExternalVersion.system_body, PublishChecksTheExternalVersion.publish,
        PublishChecksTheExternalVersion.actions, PublishChecksTheExternalVersion.contract)
    ADAPTERS = DEV_EXT / "adapters" / "scripts"
    CALL = """
const [dir, fn, reqNo, out] = process.argv.slice(1, 5);
const mod = require(require('path').join(dir, fn === 'fetchUpstream' ? 'fetch.js' : fn === 'archiveOne' ? 'archive.js' : 'restore.js'));
mod[fn](reqNo, 'token', ...(out ? [{ outDir: out }] : []))
  .then(r => process.stdout.write(JSON.stringify(r)), e => { process.stdout.write(JSON.stringify({ error: e.message })); process.exitCode = 1; });
"""

    def setUp(self) -> None:
        super().setUp()
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.system = Path(holder.name) / "system"
        ticket = self.system / FEATURE
        (ticket / "attachments").mkdir(parents=True)
        (ticket / "detail.json").write_text(json.dumps({"reqNo": FEATURE, "type": "AR", "title": "余额刷新"}), encoding="utf-8")
        (ticket / "design.md").write_bytes(self.system_body())

    def adapter(self, fn: str, out: str | None = None) -> dict:
        proc = subprocess.run(["node", "-e", self.CALL, str(self.ADAPTERS), fn, FEATURE, *([out] if out else []),
                               "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                              env={**_env(), "STORY_REQUIREMENT_SYSTEM_DIR": str(self.system)})
        return json.loads(proc.stdout or "{}")

    def fetch(self) -> None:
        got = self.adapter("fetchUpstream", str(self.feature_root / "inbox" / "fetch-chain"))
        self.assertNotIn("error", got, got)

    def remote(self, rel: str) -> bytes | None:
        f = self.system / FEATURE / rel
        return f.read_bytes() if f.is_file() else None

    def submitted(self) -> list[str]:
        """送审终点没到的原因（空表是到了）；与核心侧同口径在进程内把本夹具单当系统单。"""
        with unittest.mock.patch.object(end_target, "system_requirement", lambda _: True):
            return end_target.story_submitted(self.root, "doc/features", FEATURE, self.system)

    def test_publish_archive_register_redeliver_and_restore(self) -> None:
        self.fetch()
        # 对接层缺少 delivery_requirements 时应报对接层缺口而非静默放行
        f_path = self.src / "fetched.json"
        saved_f = f_path.read_bytes()
        r_no_req = json.loads(saved_f.decode("utf-8"))
        r_no_req.pop("delivery_requirements", None)
        f_path.write_text(json.dumps(r_no_req), encoding="utf-8")
        self.assertIn("对接层", PublishChecksTheExternalVersion.error(self, self.publish))
        f_path.write_bytes(saved_f)

        self.assertEqual({"AR-design.md"}, set(self.actions(self.publish("系统上那份正文看过了，按本地这一版覆盖"))))
        self.assertNotIn("error", self.adapter("archiveOne"))
        self.assertTrue(self.call("cmd_archived", self.root)["archived"])
        self.assertEqual((self.local("AR-design.md"), None),
                         (self.remote("design.md"), self.remote("attachments/design-review.md")))
        archived = self.contract()["archived"]
        self.assertEqual(["AR-design.md"], archived["items"])
        self.assertEqual(self.system_body(), (self.feature_root / archived["body_backup"]).read_bytes(), "覆盖前的正文没留住")
        self.assertEqual([], self.submitted())

        # 系统改为要求设计参考附件：取材带回这条要求，两件的交付就不算送到；再交付一次，正文与 Review 判相同、只写设计参考附件
        detail = self.system / FEATURE / "detail.json"
        detail.write_text(json.dumps({**json.loads(detail.read_text(encoding="utf-8")), "design_reference_required": True}), encoding="utf-8")
        self.fetch()
        self.assertTrue(any("要求设计参考附件" in m for m in self.submitted()), self.submitted())
        out = self.publish()
        self.assertEqual({"AR-design.md": "skip", "design-review.md": "write"}, self.actions(out))
        self.assertNotIn("error", self.adapter("archiveOne"))
        self.assertTrue(self.call("cmd_archived", self.root)["archived"])
        self.assertEqual(self.local("design-review.md"), self.remote("attachments/design-review.md"))
        self.assertEqual(["AR-design.md", "design-review.md"], self.contract()["archived"]["items"])
        self.assertEqual([], self.submitted())

        # 评审人之后在系统上改了正文：再发布被拦，对接层不被调用
        (self.system / FEATURE / "design.md").write_text("评审人改过的正文\n", encoding="utf-8")
        self.fetch()
        self.assertFalse(self.publish()["publishable"])

        # 远端恢复：准备看到他人改动报冲突、不写；改回之后准备可写，对接层只照准备写正文并读回，登记据读回
        out = self.call("cmd_restored", True, None)
        self.assertEqual("conflict", out["restore"]["action"], out)
        (self.system / FEATURE / "design.md").write_bytes(self.local("AR-design.md"))
        self.fetch()
        self.assertEqual("write", self.call("cmd_restored", True, None)["restore"]["action"])
        self.assertNotIn("error", self.adapter("restoreOne"))
        self.assertEqual(self.system_body(), self.remote("design.md"))
        self.assertIsNone(self.remote("attachments/review.md"), "恢复动了不存在的历史附件")
        restored = self.call("cmd_restored", False, None)
        self.assertEqual(self.digest(self.system_body()), restored["external"])


class DesignFeedbackGoesToTheBlueprintOwner(RegisteredCase):
    """设计反馈只作为原生 blueprint-review-feedback@1 传输件：候选资格由原生判，这里不记第二套决定状态。"""

    TARGET = "view:logical/node:wallet-balance"
    contract = PublishChecksTheExternalVersion.contract

    def setUp(self) -> None:
        super().setUp()
        self.update()
        self.rid = self.contract()["update"]["open"]
        blueprint = yaml.safe_load((self.feature_root / "blueprint" / "component-blueprint.yaml").read_text(encoding="utf-8"))
        self.blueprint_id = blueprint["blueprint_id"]
        self.component_id = blueprint["component_id"]
        self.reviewed = self.contract()["story_basis"]["blueprint_ref"]["revision"]

    def item(self, fid: str = "f1", **kw) -> dict:
        base = {"feedback_id": fid, "kind": "opinion", "source_revision": self.reviewed,
                "target_ref": self.TARGET, "body": "余额刷新要在回到首页时发生，材料没写切账号之后怎样。"}
        return {**base, **kw}

    def write(self, items: list[dict], *, batch: dict | None = None) -> None:
        doc = {"artifact": "blueprint-review-feedback@1", "blueprint_id": self.blueprint_id,
               "component_id": self.component_id, "source_revision": self.reviewed, "items": items, **(batch or {})}
        path = self.updates / self.rid / "design-feedback.json"
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def feedback(self) -> dict:
        return self.update("--action", "feedback")

    def test_invalid_feedback_candidates_are_refused(self) -> None:
        """缺证据、无权限裁决、旧版本修订、目标越界、引用不到真原件、非裁决夹带 decision 均不可成为候选。"""
        cases = {
            "缺证据": (self.item("fact-1", kind="fact_supplement", body="材料里写了回到首页刷新。"), {},
                      "native_issues", "review_feedback_fact_without_evidence"),
            "无权限裁决": (self.item("ruling-1", kind="authoritative_ruling"), {},
                       "native_issues", "review_feedback_authority_insufficient"),
            "旧修订版本": (self.item(source_revision=self.reviewed + 1), {"batch": {"source_revision": self.reviewed + 1}},
                       "native_issues", "review_feedback_stale_source_revision"),
            "目标不在蓝图": (self.item(target_ref="view:logical/node:no-such-node"), {},
                         "native_issues", "review_feedback_target_unresolvable"),
            "原件不存在": (self.item("fact-2", kind="fact_supplement", body="材料里写了回到首页刷新。",
                                   evidence_refs=["inbox/review/no-such-batch/AR-design.md"]), {},
                        "problems", "读不到"),
            "意见夹带决定": (self.item(kind="opinion", decision={"verdict": "accept", "rationale": "我同意"}), {},
                         "native_issues", "review_feedback_non_ruling_carries_decision"),
        }
        for name, (item, extra, field, needle) in cases.items():
            with self.subTest(case=name):
                self.write([item], **extra)
                out = self.feedback()
                self.assertFalse(out.get("eligible"), out)
                if field == "native_issues":
                    self.assertIn(needle, [i.get("id") for i in out["native_issues"]], out)
                else:
                    self.assertIn(needle, "；".join(out["problems"]), out)


class ReviewInputFailuresAndMissingOriginalsAreReported(RegisteredCase):
    """评审输入按当次取材回执的逐件结果核：取得、失败、回执有件而原件缺失、摘要不符各说各的，
    历史批次不重复当成本轮输入，本地评审件按原件列。"""

    def inputs(self) -> dict:
        out = self.flow("update", "--action", "inputs")
        self.assertEqual("inputs", out["stage"], out)
        return out

    def deliver(self, batch: str, items: list[dict], when: str = "2099-02-02T00:00:00+00:00") -> Path:
        folder = self.feature_root / "inbox" / "review" / batch
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ".receipt.json").write_text(json.dumps({"fetchedAt": when, "items": items}, ensure_ascii=False),
                                              encoding="utf-8")
        (self.src / "fetched.json").write_text(json.dumps({
            "fetchedAt": when, "delivery_requirements": {"design_reference": True},
            "review_out": f"inbox/review/{batch}", "items": items}, ensure_ascii=False), encoding="utf-8")
        return folder

    @staticmethod
    def row(name: str, body: bytes | None, *, saved: str | None = None, sha: str | None = None,
            status: str = "fetched", digest: str | None = None) -> dict:
        out = {"name": name, "status": status}
        if body is not None:
            out["sha256"] = hashlib.sha256(body).hexdigest()
            out["digest"] = f"sha256:{out['sha256'][:16]}"
        if saved:
            out["saved"] = saved
        if sha:
            out["sha256"] = sha
        return out

    def test_each_item_state_says_what_actually_happened(self) -> None:
        body = "评审人改过的正文\n".encode("utf-8")
        batch = "fetch-mixed"
        folder = self.feature_root / "inbox" / "review" / batch
        (folder / "AR-design.md").parent.mkdir(parents=True, exist_ok=True)
        (folder / "AR-design.md").write_bytes(body)
        design = "系统上的设计参考\n".encode("utf-8")
        (folder / "design-review.md").write_bytes(design)
        items = [
            self.row("AR-design.md", body, saved=f"inbox/review/{batch}/AR-design.md"),
            self.row("review-feedback.md", None, status="failed"),
            self.row("review.md", b"x", saved=f"inbox/review/{batch}/review.md"),
            self.row("design-review.md", design, saved=f"inbox/review/{batch}/design-review.md",
                     sha="0" * 64),
        ]
        self.deliver(batch, items)
        out = self.inputs()
        states = {e["system_item"]: e for e in out["review_inputs"]}
        self.assertEqual("已取得", states["AR-design.md"]["state"])
        self.assertEqual("失败", states["review-feedback.md"]["state"])
        self.assertEqual("缺原件", states["review.md"]["state"])
        self.assertEqual("摘要或身份不符", states["design-review.md"]["state"])
        self.assertIn("缺原件", out["action"])
        self.assertIn("不符", out["action"])

    def review_inputs(self) -> list[dict]:
        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        sys.path.insert(0, str(core))
        try:
            from flow import update as update_mod  # noqa: PLC0415
            return update_mod._review_inputs(self.feature_root)
        finally:
            sys.path.remove(str(core))

    def test_a_broken_historical_receipt_is_listed_without_blocking_the_current_batch(self) -> None:
        old = self.feature_root / "inbox" / "review" / "fetch-old"
        old.mkdir(parents=True, exist_ok=True)
        (old / ".receipt.json").write_text("{ 坏", encoding="utf-8")
        (old / "旧意见.md").write_text("上一批的本地文件\n", encoding="utf-8")
        body = "这一批的正文\n".encode("utf-8")
        folder = self.deliver("fetch-now", [self.row("AR-design.md", body,
                                                     saved="inbox/review/fetch-now/AR-design.md")])
        (folder / "AR-design.md").write_bytes(body)
        rows = self.review_inputs()
        self.assertEqual("fetched", next(r for r in rows if r.get("system_item") == "AR-design.md")["status"])
        self.assertEqual("unclear", next(r for r in rows if r.get("path") == "inbox/review/fetch-old/旧意见.md")["status"])
        self.assertEqual("batch_unreadable", next(r for r in rows if r["status"] == "batch_unreadable")["status"])


class FirstFeedbackNeedsTheQuestioningCandidate(RegisteredCase):
    """首次反馈（还没有成文登记）评的是质询当时那一版候选：由调用方带第 7 块的候选路径，
    读候选只在一处（同轮目录身份、task/reply、YAML 蓝图与版本），不能靠目录排序或只凭盘上一份 draft；
    授权裁决要先有可追到人的可读原话，独立读者的建议不能代替人的答复。"""

    TARGET = "view:logical/node:wallet-balance"
    contract = PublishChecksTheExternalVersion.contract

    def setUp(self) -> None:
        super().setUp()
        contract = self.contract()
        self.reviewed = contract["story_basis"]["blueprint_ref"]["revision"]
        contract.pop("story_basis", None)          # 还没有成文登记：首次问答
        (self.src / "story-flow.json").write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8")
        self.blueprint = yaml.safe_load(
            (self.feature_root / "blueprint" / "component-blueprint.yaml").read_text(encoding="utf-8"))
        self.round = self.candidate(self.reviewed)

    def candidate(self, revision: int, *, quoted: bool = False, reply: bool = True, task: bool = True) -> Path:
        quote = '"' if quoted else ''
        body = (f"artifact: component-blueprint@1\nblueprint_id: {quote}{self.blueprint['blueprint_id']}{quote}\n"
                f"component_id: {quote}{self.blueprint['component_id']}{quote}\nrevision: {revision}\n")
        sha = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
        folder = self.feature_root / "blueprint" / "questioning" / sha
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "candidate.yaml").write_bytes(body.encode("utf-8"))
        if task:
            (folder / "task.md").write_text("质询任务原件\n", encoding="utf-8")
        if reply:
            (folder / "reply.md").write_text("本轮仅允许人工受理，最终规则待定。\n", encoding="utf-8")
        return folder

    def path_of(self, folder: Path) -> str:
        return (folder / "candidate.yaml").relative_to(self.root).as_posix()

    def human_words(self, text: str = "本轮仅允许人工受理，最终规则待定。") -> str:
        """已导出的人答原件：走真实 `status` 生成问法、`decide` 记原话，由产品导出，不手写。"""
        if getattr(self, "_human_ref", None):
            return self._human_ref
        ask = self.ask_questions(self.business_question(
            "owner-answer", "本轮允许的处理方式？", [text, "按原规则"]))
        out = self.answer_question(ask, "owner-answer", text)
        self.assertTrue(out.get("success", True), out)
        path = sorted((self.src / "answers").glob("人工答复-v*.md"))[-1]
        self._human_ref = path.relative_to(self.feature_root).as_posix()
        return self._human_ref

    def write(self, *, revision: int | None = None, kind: str = "authoritative_ruling",
              refs: list[str] | None = None) -> None:
        item = {"feedback_id": "f1", "kind": kind, "source_revision": revision or self.reviewed,
                "target_ref": self.TARGET, "body": "本轮仅允许人工受理，最终规则待定。"}
        if kind == "authoritative_ruling":
            item["authority"] = {"owner": "需求负责人", "role": "需求负责人"}
            item["decision"] = {"verdict": "amend", "rationale": "按原话限定本轮范围"}
        item["evidence_refs"] = refs if refs is not None else [self.human_words()]
        doc = {"artifact": "blueprint-review-feedback@1", "blueprint_id": self.blueprint["blueprint_id"],
               "component_id": self.blueprint["component_id"], "source_revision": revision or self.reviewed,
               "items": [item]}
        answers = self.src / "answers"
        answers.mkdir(parents=True, exist_ok=True)
        (answers / "design-feedback.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def feedback(self, candidate: Path | None = None) -> dict:
        extra = ["--questioning-candidate", self.path_of(candidate or self.round)] if candidate or self.round else []
        return self.flow("update", "--action", "feedback", *extra)

    def test_a_ruling_with_its_words_is_checked_against_the_questioned_candidate(self) -> None:
        self.write()
        missing = self.flow("update", "--action", "feedback")
        self.assertFalse(missing.get("success", True), missing)
        self.assertIn("第 7 块", missing.get("error", ""), missing)
        self.assertIn("--questioning-candidate", missing.get("error", ""), missing)

        out = self.feedback()
        self.assertTrue(out.get("eligible"), out)
        self.assertRegex(self._human_ref, r"^AR/story-src/answers/人工答复-v\d+\.md$",
                         "出处不是产品导出的人答原件")
        self.assertEqual((self.round.name, self.reviewed),
                         (out["questioning"]["round"], out["questioning"]["revision"]))
        self.assertEqual(self.path_of(self.round), out["questioning"]["candidate"])
        self.assertTrue(out["candidates"], "够格却没有给出原生候选")
        self.assertIn("质询原件", out["action"], "init 成功提示没有指本轮质询原件")
        self.assertNotIn("本轮 update-notes", out["action"], "init 成功提示指错了落点")

    def test_non_person_and_invalid_ruling_originals_are_rejected(self) -> None:
        """作者自草计划、假冒answers文件、质询回复本身、跨需求引用、无引用及旧修订均不得承担授权裁决（进程内直调 cmd_update_feedback）。"""
        self.human_words()
        draft = self.src / "作者计划.md"
        draft.write_text("# 作者计划\n\n本轮只允许人工受理。\n", encoding="utf-8")
        fake = self.src / "answers" / "人工答复-伪造.md"
        fake.parent.mkdir(parents=True, exist_ok=True)
        fake.write_text("# 人工答复\n\n本轮只允许人工受理。\n", encoding="utf-8")
        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        sys.path.insert(0, str(core))
        try:
            from flow.update import cmd_update_feedback  # noqa: PLC0415
            cases = {
                "空白": ({"refs": [""]}, "是空白"),
                "原生地址": ({"refs": ["evidence:somewhere"]}, "不是可读原件"),
                "缺失": ({"refs": ["AR/story-src/answers/不存在.md"]}, "读不到"),
                "作者草稿": ({"refs": ["AR/story-src/作者计划.md"]}, "不能代替人的答复"),
                "未登记伪answers": ({"refs": ["AR/story-src/answers/人工答复-伪造.md"]}, "不能代替人的答复"),
                "质询回复": ({"refs": [f"blueprint/questioning/{self.round.name}/reply.md"]}, "不能代替人的答复"),
                "跨需求路径": ({"refs": ["framework.config.json"]}, "越出本需求的来源集合"),
                "无原件引用": ({"refs": []}, "有权裁决却没有引用"),
                "旧蓝图版本": ({"revision": self.reviewed + 1}, "被评的蓝图版本"),
            }
            for name, (kw, needle) in cases.items():
                with self.subTest(case=name):
                    self.write(**kw)
                    out = cmd_update_feedback(self.feature_root, self.root, self.path_of(self.round))
                    self.assertFalse(out.get("eligible"), out)
                    self.assertIn(needle, "；".join(out["problems"]), out)
                    if "revision" not in kw:
                        self.assertIsNone(out["candidates"], f"{name}：阻断反馈却给了可提交候选")
        finally:
            sys.path.remove(str(core))

    def test_a_fixed_candidate_is_rechecked_after_an_ineligible_attempt(self) -> None:
        """缺 task 或缺 reply 均不是合法质询候选；补上 reply 后重跑要重新核这份原件。"""
        no_task = self.candidate(self.reviewed + 1, task=False)
        self.write()
        out_nt = self.feedback(no_task)
        self.assertFalse(out_nt.get("eligible"), out_nt)
        self.assertIn("质询原件", "；".join(i.get("message", "") for i in out_nt["native_issues"]), out_nt)

        folder = self.candidate(self.reviewed, quoted=True, reply=False)
        self.write()
        first = self.feedback(folder)
        self.assertFalse(first.get("eligible"), first)
        (folder / "reply.md").write_text("本轮仅允许人工受理，最终规则待定。\n", encoding="utf-8")
        again = self.feedback(folder)
        self.assertTrue(again.get("eligible"), again)


class RulingSourceCase(RegisteredCase):
    """R2 裁决出处与评审输入的共享建场基座（不含 test_*，供三类平级独立继承）。"""

    TARGET = DesignFeedbackGoesToTheBlueprintOwner.TARGET
    contract = DesignFeedbackGoesToTheBlueprintOwner.contract
    ANNOTATION = "inbox/review/本轮批注.md"

    def before_prepare(self) -> None:
        """prepare 之前的输入替身（子类往这里放系统回流的评审输入）。"""

    def setUp(self) -> None:
        super().setUp()
        blueprint = yaml.safe_load((self.feature_root / "blueprint" / "component-blueprint.yaml")
                                   .read_text(encoding="utf-8"))
        self.blueprint_id = blueprint["blueprint_id"]
        self.component_id = blueprint["component_id"]
        self.annotation = self.feature_root / self.ANNOTATION
        self.annotation.parent.mkdir(parents=True, exist_ok=True)
        self.annotation.write_text("本轮同意：只允许人工受理，仅本轮。\n", encoding="utf-8")
        self.before_prepare()
        # 评审输入由本轮 prepare 固定：批注/系统件在这之前就位才算这一轮的原件
        self.update()
        self.rid = self.contract()["update"]["open"]
        self.reviewed = self.contract()["story_basis"]["blueprint_ref"]["revision"]

    def human_answer(self, text: str = "本轮同意：只允许人工受理，仅本轮。") -> str:
        """真实 `status`→`decide` 导出的人答原件；不手写产品应导出的证据。"""
        if getattr(self, "_human_ref_update", None):
            return self._human_ref_update
        ask = self.ask_questions(self.business_question(
            "owner-answer", "本轮允许的处理方式？", [text, "按原规则"]))
        out = self.answer_question(ask, "owner-answer", text)
        self.assertTrue(out.get("success", True), out)
        path = sorted((self.src / "answers").glob("人工答复-v*.md"))[-1]
        self._human_ref_update = path.relative_to(self.feature_root).as_posix()
        return self._human_ref_update

    def write(self, refs: list[str], *, kind: str = "authoritative_ruling", body: str | None = None) -> None:
        item = {"feedback_id": "f1", "kind": kind, "source_revision": self.reviewed,
                "target_ref": self.TARGET, "body": body or "本轮仅允许人工受理，最终规则待定。",
                "evidence_refs": refs}
        if kind == "authoritative_ruling":
            item["authority"] = {"owner": "需求负责人", "role": "需求负责人"}
            item["decision"] = {"verdict": "amend", "rationale": "按原话限定本轮范围"}
        doc = {"artifact": "blueprint-review-feedback@1", "blueprint_id": self.blueprint_id,
               "component_id": self.component_id, "source_revision": self.reviewed, "items": [item]}
        (self.updates / self.rid / "design-feedback.json").write_text(
            json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def feedback(self) -> dict:
        return self.flow("update", "--action", "feedback")

    def alias_row(self, rel: str = "RR/prd.md") -> dict:
        """材料索引里会换版的当前位置那一行（带 reference 指稳定版本）。"""
        manifest = json.loads((self.src / "materials.json").read_text(encoding="utf-8"))
        return next(r for r in manifest["files"] if r["path"] == rel and r.get("reference"))


class ASystemReviewInputIsCheckedAgainstItsBatchReceipt(RulingSourceCase):
    """R2：系统回流的评审输入同时核实际批次回执；prepare 固定的原件与完整 SHA 才是本轮证据。"""

    BATCH = "fetch-s15"
    SYSTEM_INPUT = f"inbox/review/{BATCH}/AR-design.md"

    def before_prepare(self) -> None:
        folder = self.feature_root / "inbox" / "review" / self.BATCH
        folder.mkdir(parents=True, exist_ok=True)
        body = "评审人回流的开发需求正文（系统件）\n".encode("utf-8")
        (folder / "AR-design.md").write_bytes(body)
        sha = hashlib.sha256(body).hexdigest()
        items = [{"name": "AR-design.md", "status": "fetched", "origin": f"{FEATURE}/design.md",
                  "saved": self.SYSTEM_INPUT, "sha256": sha, "digest": f"sha256:{sha[:16]}"}]
        when = "2099-02-02T00:00:00+00:00"
        (folder / ".receipt.json").write_text(json.dumps({"fetchedAt": when, "items": items},
                                                         ensure_ascii=False), encoding="utf-8")
        (self.src / "fetched.json").write_text(json.dumps({
            "fetchedAt": when, "delivery_requirements": {"design_reference": False},
            "review_out": f"inbox/review/{self.BATCH}", "items": items}, ensure_ascii=False),
            encoding="utf-8")

    def feedback_record(self) -> dict:
        return json.loads((self.updates / self.rid / "record.json").read_text(encoding="utf-8"))

    def test_the_batch_receipt_backs_the_system_input(self) -> None:
        record = self.feedback_record()
        row = next(e for e in record["review_inputs"] if e["path"] == self.SYSTEM_INPUT)
        self.assertEqual(("fetched", "AR-design.md"), (row["status"], row["system_item"]),
                         "系统评审输入没有按批次回执登记")
        self.write([self.SYSTEM_INPUT])
        out = self.feedback()
        self.assertTrue(out.get("eligible"), out)
        # 反馈记录同时写下本轮 before/ 里实际核到的稳定落点，owner 可按它复查
        after_record = self.feedback_record()
        item = after_record["design_feedback"]["items"][0]
        place = (item.get("evidence_resolved") or [{}])[0]
        mirror = after_record["mirror"]["path"]
        self.assertEqual((self.SYSTEM_INPUT, f"{mirror}/{self.SYSTEM_INPUT}"),
                         (place.get("ref"), place.get("path")), "反馈记录没有给可复查的稳定落点")
        self.assertTrue((self.feature_root / place["path"]).is_file())
        self.assertEqual(place["sha256"], hashlib.sha256(
            (self.feature_root / place["path"]).read_bytes()).hexdigest())


class AnAggregateDraftIsCheckedAgainstItsRegisteredOriginals(RulingSourceCase):
    """R2：聚合成当前阅读稿的 component 按**该版本登记的实际原件**核。

    同版登记里还有阅读件这类其它文件；拿其中任一在盘文件通过，会让阅读件代替原件，
    原件被移走或漂移也看不出来。这里用真实导入生成聚合当前阅读稿，再只动 component 的原件。
    """

    DRAFT = "SR/design.md"
    SOURCE = "SR/系统设计.md"

    def setUp(self) -> None:
        super().setUp()
        # 一份本地系统设计经真实导入生成聚合成当前阅读稿的稳定版本与 component
        import_into(self.root, self.feature_root, {self.SOURCE: ("# 系统设计\n\n分工。\n".encode("utf-8"), "SR")})

    def component_and_original(self) -> tuple[str, dict]:
        manifest = json.loads((self.src / "materials.json").read_text(encoding="utf-8"))
        draft = manifest["drafts"][self.DRAFT]["versions"][-1]
        component = draft["components"][0]
        source_id, _, version = component.rpartition("@")
        source = next(s for s in manifest["sources"] if s["source_id"] == source_id)
        original = next(v for v in source["versions"] if str(v["version"]) == version)["original"]
        return component, original

    def test_a_component_whose_registered_original_is_gone_does_not_qualify(self) -> None:
        self.write([self.DRAFT])
        first = self.feedback()
        self.assertTrue(first.get("eligible"), first)
        component, original = self.component_and_original()
        self.assertEqual("local:SR/系统设计.md@1", component)
        path = self.feature_root / original["path"]
        self.assertTrue(path.is_file())
        saved = path.read_bytes()
        path.rename(path.with_suffix(".unavailable"))
        # 同版阅读件还在盘上：旧实现会拿它代签这一版的原件
        manifest = json.loads((self.src / "materials.json").read_text(encoding="utf-8"))
        still = [r for r in manifest["files"]
                 if r.get("source_id") == "local:SR/系统设计.md" and r["path"] != original["path"]]
        self.assertTrue(still, "夹具里没有同版其它文件，测不出代签")
        self.write([self.DRAFT], body="聚合稿出处补一句新说明")
        out = self.feedback()
        self.assertFalse(out.get("eligible"), out)
        self.assertIn("追不到该版本登记的原件", "；".join(out["problems"]), out)
        self.assertIsNone(out["candidates"], "component 原件缺失仍给出了可提交候选")
        # 放回原件但改字节（原件漂移）：同版其它文件仍不得掩盖
        path.with_suffix(".unavailable").rename(path)
        path.write_bytes(saved + "原件被改。\n".encode("utf-8"))
        self.write([self.DRAFT], body="聚合稿出处再补一句")
        drift_out = self.feedback()
        self.assertFalse(drift_out.get("eligible"), drift_out)
        self.assertIn("追不到该版本登记的原件", "；".join(drift_out["problems"]), drift_out)


class _ClaimedExternalVersionCase(RegisteredCase):
    """最近一次非撤回的 documents 轮已按当前 Story 承接的外部版本成为逐件发布基线：
    同一外部变化不再需要 `--reply`，承接之后又被改仍冲突；未完成、materials-only、更晚恢复都不放进基线。
    承接记录、before 原件与回执、投影登记都由真实 `update prepare/close` 产生，不手写产品基线字段。"""

    NAMES = PublishChecksTheExternalVersion.NAMES
    DESIGN_REQUIRED = True
    GATE = (True, {"ok": True, "notes": [], "problems": []})
    digest = staticmethod(PublishChecksTheExternalVersion.digest)
    call = PublishChecksTheExternalVersion.call
    local = PublishChecksTheExternalVersion.local
    system_body = PublishChecksTheExternalVersion.system_body
    publish = PublishChecksTheExternalVersion.publish
    actions = PublishChecksTheExternalVersion.actions
    contract = PublishChecksTheExternalVersion.contract
    receipt = PublishChecksTheExternalVersion.receipt
    readback = PublishChecksTheExternalVersion.readback
    overwrite_the_system_body = PublishChecksTheExternalVersion.overwrite_the_system_body
    BUILD = StoryIsRegisteredAgainAfterChanges.BUILD
    run_cmd = StoryIsRegisteredAgainAfterChanges.run_cmd
    register = StoryIsRegisteredAgainAfterChanges.register

    def setUp(self) -> None:
        self.outputs: list[str] = []
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        key = shared_state.digest(WALKED, Path(__file__), Path(__file__).with_name("design_kit.py"),
                                 "claimed-external-v1")
        shared_state.copy_tree(shared_state.shared_tree("update-claimed-external", key, self._build_claimed), self.root)
        link_framework(self.root)
        self.feature_root = self.root / "doc" / "features" / FEATURE
        self.src = self.feature_root / "AR" / "story-src"
        self.updates = self.src / "updates"

    def _build_claimed(self, base: Path) -> None:
        shared_state.copy_tree(shared_state.shared_tree("update-registered", shared_state.digest(
            WALKED, Path(__file__), Path(__file__).with_name("design_kit.py")), self._build_registered), base)
        link_framework(base)
        own = (getattr(self, "root", None), getattr(self, "feature_root", None),
               getattr(self, "src", None), getattr(self, "updates", None))
        self.root = base
        self.feature_root = base / "doc" / "features" / FEATURE
        self.src = self.feature_root / "AR" / "story-src"
        self.updates = self.src / "updates"
        try:
            self.overwrite_the_system_body()          # 一次真实归档：发布记录与覆盖前备份都由产品命令写下
            # 归档是更早发生的外部事件：把它的时刻放在本轮收口之前，免得同一秒内比先后
            contract = self.contract()
            contract["archived"]["at"] = "2000-01-01T00:00:00+00:00"
            (self.src / "story-flow.json").write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8")
        finally:
            self.root, self.feature_root, self.src, self.updates = own

    def deliver(self, external: bytes, *, design: bytes | None = None,
                when: str = "2099-02-02T00:00:00+00:00", batch: str = "fetch-review") -> str:
        """外部服务的替身：把评审人在线上改过的正文/附件取回到 one 评审批次并写现状回执。

        这只是外部输入；本轮记录、before 快照与承接关系都由真实 prepare/close 产生。
        """
        folder = self.feature_root / "inbox" / "review" / batch
        folder.mkdir(parents=True, exist_ok=True)
        items = []

        def put(name: str, body: bytes) -> None:
            (folder / name).write_bytes(body)
            sha = hashlib.sha256(body).hexdigest()
            items.append({"name": name, "status": "fetched", "origin": f"{FEATURE}/{'attachments/' if name != 'AR-design.md' else ''}"
                          + ("design-review.md" if name != "AR-design.md" else "design.md"),
                          "saved": f"inbox/review/{batch}/{name}", "digest": self.digest(body), "sha256": sha})

        put("AR-design.md", external)
        if design is not None:
            put("design-review.md", design)
        (folder / ".receipt.json").write_text(json.dumps({"fetchedAt": when, "items": items}, ensure_ascii=False),
                                              encoding="utf-8")
        (self.src / "fetched.json").write_text(json.dumps({
            "fetchedAt": when, "delivery_requirements": {"design_reference": design is not None},
            "review_out": f"inbox/review/{batch}", "items": items}, ensure_ascii=False), encoding="utf-8")
        return folder.name

    def process(self, external: bytes, *, design: bytes | None = None,
                when: str = "2099-02-02T00:00:00+00:00", result: str = "documents",
                close: bool = True, batch: str = "fetch-review") -> dict:
        """一轮真实的 update：取材 → 输入关卡 → prepare → 说明 → 收口；返回 close 结果或开着的轮次记录。"""
        self.deliver(external, design=design, when=when, batch=batch)
        self.assertEqual("inputs", self.flow("update", "--action", "inputs")["stage"])
        write_gaps(self.src)
        self.assertEqual("accepted", answer(self.flow, "material_scope", "2")["outcome"])
        out = self.flow("update", "--action", "prepare", "--result", result)
        rid = out["update"]
        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        if not close:
            return {"update": rid, "record": json.loads((self.updates / rid / "record.json").read_text(encoding="utf-8"))}
        if result == "documents":
            # 本轮的输入与原话改变了成文依据：按当前材料重新定稿、审查并登记，收口核的才是当前这一版
            self.assertTrue(self.register().get("success"), self.outputs[-1])
        closed = self.flow("update", "--action", "close")
        self.assertEqual("closed", closed.get("status"), closed)
        return closed


class AClaimedExternalVersionBecomesTheReleaseBaselinePart3(_ClaimedExternalVersionCase):
    def test_a_processed_design_attachment_becomes_its_own_baseline(self) -> None:
        # 2) 带设计参考附件一并承接：形成附件各自基线，换成未承接附件仍冲突
        other = "系统上另一份设计参考\n".encode("utf-8")
        external = "本轮已承接的正文\n".encode("utf-8")
        design = "系统上这一轮已承接的设计参考\n".encode("utf-8")
        closed = self.process(external, design=design)
        entry = next(e for e in closed["review_inputs"] if e["system_item"] == "design-review.md")
        self.assertIn("projection", entry, "承接的设计附件没有随成文登记只读投影摘要")
        self.receipt(external, attachments={"design-review.md": design})
        out = self.publish()
        self.assertTrue(out["publishable"], out)
        self.assertEqual({"AR-design.md": "write", "design-review.md": "write"}, self.actions(out))

        self.receipt(external, attachments={"design-review.md": other})
        mismatch = self.publish()
        self.assertFalse(mismatch["publishable"], mismatch)
        actions = self.actions(mismatch)
        self.assertEqual("write", actions["AR-design.md"])
        self.assertEqual("conflict", actions["design-review.md"], "正文处理了不能顺带放行未处理的设计附件")

        projection = self.feature_root / "blueprint" / "component-blueprint.review.md"
        projection.write_bytes(projection.read_bytes() + b"\n<!-- \xe6\x9c\xac\xe5\x9c\xb0\xe6\x94\xb9\xe4\xba\x86 -->\n")
        self.receipt(external, attachments={"design-review.md": design})
        changed_proj = self.publish()
        self.assertEqual("conflict", self.actions(changed_proj)["design-review.md"],
                         "当前投影不是登记的那一份却仍按承接基线放行")


#: 审查对象与材料键的机器事实：与 prepare/check 内部同一组函数（reviewObject/withTaskRow/materialKey）。
#: 逐文件 SHA 一并取出，收口前后比的是完整对象，不只看材料键。
REVIEW_OBJECT_FACTS = """
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import { pathToFileURL } from 'node:url';
const [mod, root, feature] = process.argv.slice(1);
const m = await import(pathToFileURL(mod).href);
const base = m.reviewObject(root, feature, { withTask: false });
const full = m.withTaskRow(root, feature, base);
const sha = rel => crypto.createHash('sha256').update(fs.readFileSync(`${root}/${rel}`)).digest('hex');
process.stdout.write(JSON.stringify({ rows: full.rows.map(row => ({ ...row, sha256: sha(row.path) })),
  problems: full.problems, comparison: full.comparison,
  key: full.problems.length ? null : m.materialKey(root, full.rows) }));
"""

#: 阶段审查（Plan 的必审输入）与 Story 读者取同一份比较依据结论：缺口按同一组函数 `reviewInputs` 取，
#: 评审输入的实际路径也取出，核 Story 对象与阶段必审取的是同一件。
REVIEW_INPUT_FACTS = """
import { pathToFileURL } from 'node:url';
const [mod, root, feature, purpose] = process.argv.slice(1);
const m = await import(pathToFileURL(mod).href);
const r = m.reviewInputs(root, feature, purpose);
process.stdout.write(JSON.stringify({ update: r.update, gaps: r.gaps, inputs: r.inputs.map(x => x.path) }));
"""


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ReviewLifecycleCase(RegisteredCase):
    """已登记工程上的一次真实 update 审查：开轮、改稿、准备审查、读者报告、接收、登记、收口都走实际入口。"""

    def rewrite(self, text: str) -> None:
        """直接在 AR/story.md 改背景章正文并跑 `check --draft`：被审的是盘上实际这一份。"""
        story_path = self.feature_root / "AR" / "story.md"
        story = story_path.read_text(encoding="utf-8")
        m = re.search(r"(?m)^(## (?:\d+\.\s*)?背景\n)(.*?)(?=\n(?:<!-- story-build:chapter |^## )|\Z)", story, re.S)
        self.assertIsNotNone(m, "AR/story.md 中未找到背景章")
        updated = story[:m.start()] + m.group(1) + "\n" + text.strip() + "\n" + story[m.end():]
        story_path.write_text(updated, encoding="utf-8")
        proc = self.run_cmd("node", str(self.BUILD), "check", "--draft", "--feature", FEATURE,
                            "--project-root", str(self.root))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def review_prepare(self) -> dict:
        proc = self.run_cmd("node", str(self.BUILD), "review", "--action", "prepare", "--reader", "task",
                            "--feature", FEATURE, "--project-root", str(self.root))
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return json.loads([line for line in proc.stdout.splitlines() if line.startswith("{")][-1])

    def review_check(self) -> dict:
        proc = self.run_cmd("node", str(self.BUILD), "review", "--action", "check",
                            "--feature", FEATURE, "--project-root", str(self.root))
        return json.loads([line for line in proc.stdout.splitlines() if line.startswith("{")][-1])

    def review_prepare_proc(self) -> subprocess.CompletedProcess:
        """不替作者断言成功的 prepare：比较依据残缺时它必须停下，不派出新材料键。"""
        return self.run_cmd("node", str(self.BUILD), "review", "--action", "prepare", "--reader", "task",
                            "--feature", FEATURE, "--project-root", str(self.root))

    def input_gaps(self) -> dict:
        """阶段审查这一侧对同一份比较依据的结论（`reviewInputs` 的 gaps 与本轮 update）。"""
        mod = DEV_EXT / "base" / "hooks" / "shared" / "review-inputs.mjs"
        proc = subprocess.run(["node", "--input-type=module", "-e", REVIEW_INPUT_FACTS,
                               str(mod), str(self.root), FEATURE, "plan"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def object_facts(self) -> dict:
        mod = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "review-object.mjs"
        proc = subprocess.run(["node", "--input-type=module", "-e", REVIEW_OBJECT_FACTS,
                               str(mod), str(self.root), FEATURE],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def local_review_input(self, text: str) -> str:
        """本机放进评审用途区的一份意见：prepare 把它固定进本轮 before/ 与 review_inputs。"""
        path = self.feature_root / "inbox" / "review" / "本地意见.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path.relative_to(self.feature_root).as_posix()

    def open_round(self, change: str | None = None) -> tuple[str, dict]:
        """开这一轮、写说明、准备审查、读者交报告、再准备接收；返回轮次与第一次准备的结果。"""
        rid = self.update()["update"]
        if change:
            self.rewrite(change)
        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        first = self.review_prepare()
        self.assertFalse(first["reused"], first)
        design_kit.write_review(self.root, FEATURE, "pass")
        received = self.review_prepare()
        self.assertEqual((first["material_key"], first["report_file"]),
                         (received["material_key"], received["report_file"]), received)
        self.assertIn("last_received", json.loads((self.src / "review" / "prepared.json").read_text(encoding="utf-8")))
        return rid, first

    def register_round(self) -> dict:
        """本轮改动按当前内容重新独立审查后登记；登记本身核过可消费的审查结果。"""
        out = StoryIsRegisteredAgainAfterChanges.register(self)
        self.assertTrue(out.get("success"), self.outputs[-1])
        return out

    def review_snapshot(self) -> dict:
        """收口前后要比的全部审查事实：逐文件 SHA 的对象行、任务与载体字节、报告位置与复用、人答版本。"""
        prepared = json.loads((self.src / "review" / "prepared.json").read_text(encoding="utf-8"))
        report_dir = self.root / prepared["report_dir"]
        return {
            "object": self.object_facts(),
            "task": file_digest(self.src / "review" / "task.md"),
            "dispatch": file_digest(self.src / "review" / "dispatch.md"),
            "prepared": {key: prepared.get(key)
                         for key in ("material_key", "report_dir", "report_file", "reused", "last_received")},
            "reports": sorted(path.name for path in report_dir.glob("*")),
            "answers": [[path.name, file_digest(path)] for path in sorted((self.src / "answers").glob("*"))],
        }


class _FixedBeforeOriginalCase(ReviewLifecycleCase):
    """R3（S18）：比较依据取这一轮 record 固定下来的清单与摘要，逐件核 before/ 里的实际文件；不按目录非空判存在。

    「当前 Story 合法修改」照常派新审；固定 before 的一件丢失或字节改变、已收口轮的 update-notes 丢失时，
    prepare 停在残缺集上、check 沿 input_invalid 报位置与恢复来源；恢复同一份字节后对象回到原样、已接收的报告仍可消费。
    还开着的一轮可以还没写 update-notes，那不是缺件。
    """

    def fixed(self, rid: str) -> dict:
        return dict(json.loads((self.updates / rid / "record.json").read_text(encoding="utf-8"))["owned_before"])

    def closed_round(self, change: str = "支付提交后用户要能看到回执状态，以服务端为准。") -> str:
        rid, _ = self.open_round(change)
        self.register_round()
        self.assertEqual("closed", self.update("--action", "close").get("status"))
        return rid

    def before_original(self, rid: str, rel: str = "AR/story.md") -> Path:
        return self.updates / rid / "before" / Path(rel)

class AFixedBeforeOriginalIsCheckedNotInferred(_FixedBeforeOriginalCase):
    """同组场景拆分（S02 loadscope 调度平衡）：固定前像丢失/改写与未收口轮次边界。"""

    def test_a_lost_or_tampered_fixed_original_or_notes_holds_review_until_restored(self) -> None:
        """已收口轮的固定 before 原件丢失/改字节，或已收口 notes 丢失，均按 input_invalid 阻断并在恢复原字节后复用前报。"""
        rid = self.closed_round()
        self.assertIn("AR/story.md", self.fixed(rid), "这一轮 record 没固定动手前的 Story")
        before = self.review_prepare()
        self.assertTrue(before["reused"], before)

        path = self.before_original(rid)
        kept = path.read_bytes()
        rel = path.relative_to(self.feature_root).as_posix()
        # 1) 固定 before 原件丢失
        path.unlink()
        out_lost = self.review_check()
        self.assertEqual("input_invalid", out_lost.get("result"), out_lost)
        for needle in (rel, rid, "恢复"):
            self.assertIn(needle, out_lost.get("detail", ""), out_lost)
        proc_lost = self.review_prepare_proc()
        self.assertNotEqual(0, proc_lost.returncode, "固定 before 缺了一件仍派出了新审")
        self.assertIn(rel, proc_lost.stdout + proc_lost.stderr)
        path.write_bytes(kept)
        again = self.review_prepare()
        self.assertTrue(again["reused"], again)
        self.assertEqual(before["material_key"], self.object_facts()["key"])
        self.assertEqual("pass", self.review_check().get("result"))

        # 2) 固定 before 原件字节被改写
        path.write_bytes(kept + "\n审查之后又改的一句话。\n".encode("utf-8"))
        out_mod = self.review_check()
        self.assertEqual("input_invalid", out_mod.get("result"), out_mod)
        self.assertIn(rel, out_mod.get("detail", ""))
        self.assertIn("字节", out_mod.get("detail", ""))
        self.assertNotEqual(0, self.review_prepare_proc().returncode, "动手前那一版被改过仍派了新审")
        path.write_bytes(kept)
        self.assertTrue(self.review_prepare()["reused"])
        self.assertEqual("pass", self.review_check().get("result"))

        # 3) 已收口轮的 update-notes.md 丢失
        notes = self.updates / rid / "update-notes.md"
        kept_notes = notes.read_text(encoding="utf-8")
        notes.unlink()
        out_notes = self.review_check()
        self.assertEqual("input_invalid", out_notes.get("result"), out_notes)
        self.assertIn(f"updates/{rid}/update-notes.md", out_notes.get("detail", ""))
        self.assertIn("已收口", out_notes.get("detail", ""))
        self.assertNotEqual(0, self.review_prepare_proc().returncode, "已收口轮的 notes 丢了仍派了新审")
        notes.write_text(kept_notes, encoding="utf-8")
        self.assertTrue(self.review_prepare()["reused"])
        self.assertEqual(before["material_key"], self.object_facts()["key"])
        self.assertEqual("pass", self.review_check().get("result"))


class AFixedBeforeOriginalIsCheckedNotInferredPart2(_FixedBeforeOriginalCase):
    """同组场景拆分（S02 loadscope 调度平衡）：合法改稿、外部评审固定前像、对象失败保载体与阶段复核一致。"""

    def test_an_external_review_input_is_pinned_to_the_rounds_before_copy(self) -> None:
        """R3（S20）：同轮外部评审输入按 before/ 固定件送审，Story 任务与阶段读者用同一件。

        第一版固定 → 第二版到达当前收件箱 → 固定件移走 → 恢复：核实际任务列的路径与字节、check、prepare、
        阶段必审输入，以及失败时旧载体（task／dispatch／prepared）的字节。
        """
        rel = self.local_review_input("第一版意见：回执以服务端为准。\n")
        rid, first = self.open_round("支付提交后用户要能看到回执状态，以服务端为准。")
        fixed = self.updates / rid / "before" / rel
        fixed_rel = f"doc/features/{FEATURE}/AR/story-src/updates/{rid}/before/{rel}"
        first_bytes = fixed.read_bytes()
        row = next(r for r in self.object_facts()["rows"] if r["path"].endswith(rel))
        self.assertEqual(fixed_rel, row["path"], "对象没有指向本轮固定的 before 件")
        self.assertEqual(file_digest(fixed), row["sha256"], "对象读到的不是第一版字节")
        stage = self.input_gaps()
        self.assertIn(fixed_rel, stage["inputs"], "阶段必审输入没有取同一件固定件")
        self.assertEqual([], [gap for gap in stage["gaps"] if rel in gap], stage["gaps"])
        # 第二版到达当前收件箱：本轮的固定件与对象不动，prepare 复用；新版本归下一次 update
        (self.feature_root / rel).write_text("第二版，与本轮授权相反。\n", encoding="utf-8")
        again = self.review_prepare()
        self.assertTrue(again["reused"], again)
        self.assertEqual((first["material_key"], first["report_file"]),
                         (again["material_key"], again["report_file"]), "收件箱第二版换了这一轮的审查对象")
        self.assertEqual(first_bytes, fixed.read_bytes(), "当前收件箱的第二版改写了本轮固定件")
        # 固定件移走：prepare 失败、check 按轮次报恢复，旧载体一字不改
        task = self.src / "review" / "task.md"
        dispatch = self.src / "review" / "dispatch.md"
        prepared = self.src / "review" / "prepared.json"
        carriers = {path: path.read_bytes() for path in (task, dispatch, prepared)}
        fixed.unlink()
        out = self.review_check()
        self.assertEqual("input_invalid", out.get("result"), out)
        for needle in (f"updates/{rid}/before/{rel}", rid, "恢复"):
            self.assertIn(needle, out.get("detail", ""), out)
        proc = self.review_prepare_proc()
        self.assertNotEqual(0, proc.returncode, "固定件移走仍派出了新审")
        self.assertIn(f"updates/{rid}/before/{rel}", proc.stdout + proc.stderr)
        for path, kept in carriers.items():
            self.assertEqual(kept, path.read_bytes(), f"prepare 失败时改写了旧载体 {path.name}")
        # 恢复同一份字节：对象回到原样，已接收的报告仍可消费
        fixed.write_bytes(first_bytes)
        again = self.review_prepare()
        self.assertTrue(again["reused"], again)
        self.assertEqual(first["material_key"], self.object_facts()["key"])
        self.assertEqual("pass", self.review_check()["result"])


class AFixedBeforeOriginalIsCheckedNotInferredPart3(_FixedBeforeOriginalCase):
    def test_the_stage_review_checks_open_update_and_drops_closed_update(self) -> None:
        rid, _ = self.open_round()
        path = self.before_original(rid)
        rel = path.relative_to(self.feature_root).as_posix()
        saved = path.read_bytes()
        path.unlink()
        got_open = self.input_gaps()
        self.assertEqual(rid, got_open["update"])
        self.assertTrue([gap for gap in got_open["gaps"] if rel in gap and "恢复" in gap], got_open["gaps"])
        path.write_bytes(saved)
        self.register_round()
        self.assertEqual("closed", self.update("--action", "close").get("status"))
        got_closed = self.input_gaps()
        self.assertIsNone(got_closed["update"])


class S09AndS03ReviewLifecycleSplitTests(_FixedBeforeOriginalCase):
    """拆类均衡 loadscope：2.0.9 S12 figure_pending 全生命周期三态路由验证。"""

    def test_s12_figure_pending_routes_consistently_across_all_lifecycle_states(self) -> None:
        """2.0.9 S12 R5：未完成首次登记前、update 进行中及已登记后仅改 SVG 三态的 figure_pending 在 status/story/close/交付门均走单图恢复；真实改稿则要求全篇复核。"""
        build_js = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-build.mjs"
        run_build = lambda *a: subprocess.run(
            ["node", str(build_js), *a, "--feature", FEATURE, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
        )
        figs = json.loads(run_build("view", "--mode", "status").stdout).get("figures") or []
        if not figs:
            st = self.feature_root / "AR" / "story.md"
            st.write_text(st.read_text(encoding="utf-8").replace("## 5. 业务流程\n", "## 5. 业务流程\n\n```mermaid\nflowchart TD\n  A[发起] --> B[完成]\n```\n\n", 1), encoding="utf-8")
            self.assertEqual(0, run_build("view", "--mode", "prepare").returncode)
            figs = json.loads(run_build("view", "--mode", "status").stdout)["figures"]
        fid = figs[0]["id"]
        rid = self.update()["update"]
        self.rewrite("同图待审路由验证。")
        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        prep = self.review_prepare()
        rep = self.root / prep["report_file"]
        rep.parent.mkdir(parents=True, exist_ok=True)
        rep.write_text(
            f"material_key: {prep['material_key']}\nconclusion: pass\nenhance_figures: {fid}\n\n"
            f"## 第一章首答\n\n首读清晰。\n\n## 发现\n\n- {fid} 排布可增强。\n",
            encoding="utf-8",
        )
        self.review_prepare()
        self.assertEqual("figure_pending", self.review_check().get("result"))

        # 1) update_open 中已改稿但全文复核已过、仅欠点名图：status 与 close 同指 finish_reading
        st_open = self.flow("status")
        self.assertEqual("finish_reading", st_open.get("next"), st_open)
        self.assertIn("仅完成点名图 SVG 与独立图审", st_open.get("action", ""))
        self.assertIn(fid, st_open.get("action", ""))
        close_open = self.update("--action", "close")
        self.assertFalse(close_open.get("success", True), close_open)
        self.assertIn("figure_pending", close_open.get("error", ""))

        # 2) 未登记态（status != story_written）：story_stage_step 同样先指 finish_reading，story 登记门拒收
        flow_file = self.feature_root / "AR" / "story-src" / "story-flow.json"
        saved_flow = json.loads(flow_file.read_text(encoding="utf-8"))
        no_reg = {**saved_flow, "status": "design_ready"}
        flow_file.write_text(json.dumps(no_reg, ensure_ascii=False, indent=2), encoding="utf-8")
        st_prereg = self.flow("status")
        self.assertEqual("finish_reading", st_prereg.get("next"), st_prereg)
        self.assertIn("仅完成点名图 SVG 与独立图审", st_prereg.get("action", ""))
        flow_file.write_text(json.dumps(saved_flow, ensure_ascii=False, indent=2), encoding="utf-8")

        # 3) 完成单图制作、独立图审、story 登记并 close update 后，仅重改 SVG：status/交付门均只指单图，不要求重审全文
        svg_path = self.feature_root / "AR" / "figures" / f"{fid}.svg"
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 120"><text x="10" y="50">{fid}</text></svg>\n', encoding="utf-8")
        self.assertEqual(0, run_build("view", "--mode", "review-request", "--id", fid, "--creator", "creator-s12").returncode)
        req = json.loads((self.feature_root / "AR" / "story-src" / "figures" / f"{fid}.reading" / "request.json").read_text(encoding="utf-8"))
        (self.feature_root / "AR" / "story-src" / "figures" / f"{fid}.reading" / "report.json").write_text(json.dumps({
            "request_id": req["request_id"], "executor": "reviewer-s12",
            "checks": [{"id": c, "verdict": "PASS", "evidence": "一致"} for c in req["checks"]],
            "blocking_findings": [], "advisories": [], "unreviewed": [],
        }, ensure_ascii=False), encoding="utf-8")
        story_reg = _run_py_cli(
            story_flow_cli.main,
            str(DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story_flow.py"),
            "story", "--feature", FEATURE, "--project-root", str(self.root),
        )
        self.assertEqual(0, story_reg.returncode, story_reg.stdout + story_reg.stderr)
        close_ok = self.update("--action", "close")
        self.assertTrue(close_ok.get("success", False), close_ok)

        svg_path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 120"><text x="10" y="50">{fid}-v2</text></svg>\n', encoding="utf-8")
        self.assertEqual("figure_pending", self.review_check().get("result"))
        st_svg = self.flow("status")
        self.assertEqual("finish_reading", st_svg.get("next"), st_svg)
        self.assertIn("不重审全文", st_svg.get("action", ""))
        deliv = run_build("check", "--deliver")
        self.assertNotEqual(0, deliv.returncode)
        self.assertIn("figure_pending", deliv.stdout + deliv.stderr)

        # 4) 真正改了 Story 正文且尚未新审：status 回到全篇复核 register_story
        self.rewrite("未新审的正文改动。")
        st_drift = self.flow("status")
        self.assertEqual("register_story", st_drift.get("next"), st_drift)
        self.assertIn("交独立读者按当前正式全文复核", st_drift.get("action", ""))


class _ThreeWayBaseCase(_ClaimedExternalVersionCase):
    """S09 R8 共享辅助基座（不含 test_*）。"""

    def _init_b1_d1(self):
        sys.path.insert(0, str(DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"))
        from flow import publish as pub_mod
        story_path = self.feature_root / "AR" / "story.md"
        b1_bytes = story_path.read_bytes()
        b1_sha = hashlib.sha256(b1_bytes).hexdigest()
        self.receipt(b1_bytes, attachments={"design-review.md": self.local("design-review.md")})
        pub1 = self.publish()
        self.assertTrue(pub1.get("publishable"), pub1)
        rec1 = pub_mod.publication_record(self.feature_root, None, None)
        b1_fixed_rel = rec1["fixed_copies"]["AR-design.md"]["path"]
        self.assertEqual(b1_sha, rec1["fixed_copies"]["AR-design.md"]["sha256"])
        story_path.write_bytes(b1_bytes + "\n第二版追加一句。\n".encode("utf-8"))
        rec2 = pub_mod.publication_record(self.feature_root, None, rec1)
        self.assertEqual(b1_bytes, (self.feature_root / b1_fixed_rel).read_bytes(), "二次发布覆盖了不可变 B1 副本")
        self.assertNotEqual(rec1["fixed_copies"]["AR-design.md"]["path"], rec2["fixed_copies"]["AR-design.md"]["path"])
        story_path.write_bytes(b1_bytes)
        contract = json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))
        contract["archived"] = rec1
        (self.src / "story-flow.json").write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8")
        return b1_bytes, b1_sha

    def _deliver_with_meta(self, body: bytes, *, batch: str, when: str, cred: str | None = None, base_sha: str | None = None) -> None:
        folder = self.feature_root / "inbox" / "review" / batch
        folder.mkdir(parents=True, exist_ok=True)
        saved = folder / "AR-design.md"
        saved.write_bytes(body)
        item = {
            "name": "AR-design.md", "status": "fetched",
            "digest": hashlib.sha256(body).hexdigest()[:16],
            "sha256": hashlib.sha256(body).hexdigest(),
            "saved": saved.relative_to(self.feature_root).as_posix(),
            "origin": "system:AR",
            **({"review_credential": cred} if cred else {}),
            **({"base_sha256": base_sha} if base_sha else {}),
        }
        (folder / ".receipt.json").write_text(json.dumps({"fetchedAt": when, "items": [item]}, ensure_ascii=False), encoding="utf-8")
        (self.src / "fetched.json").write_text(json.dumps({
            "fetchedAt": when, "delivery_requirements": {"design_reference": False},
            "delivery_return": True, "review_out": f"inbox/review/{batch}", "items": [item],
        }, ensure_ascii=False), encoding="utf-8")


class ThreeWayBaseAndSameByteClosureTests(_ThreeWayBaseCase):
    """S09 R8：不可变发布副本 B、三方 B/L/H 绑定、无变化复用与 D1/D2/D3 连续轮分流。"""

    def test_s09_immutable_b_three_way_binding_and_same_byte_d1_d2_d3(self) -> None:
        from flow import update as upd_mod
        b1_bytes, b1_sha = self._init_b1_d1()

        self._deliver_with_meta(b1_bytes, batch="fetch-d1", when="2099-02-02T00:00:00+00:00", cred="ret-001", base_sha=b1_sha)
        self.assertEqual("inputs", self.flow("update", "--action", "inputs")["stage"])
        write_gaps(self.src)
        answer(self.flow, "material_scope", "2")
        d1_prep = self.flow("update", "--action", "prepare", "--result", "documents")
        d1_id = d1_prep["update"]
        self.assertTrue(any(b.get("status") == "resolved" and b.get("base_sha256") == b1_sha
                            for b in d1_prep.get("comparison_bases") or []), d1_prep)
        (self.updates / d1_id / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertFalse(self.flow("update", "--action", "close").get("success", True))
        self.assertTrue(self.register().get("success"), self.outputs[-1])
        task_md = (self.src / "review" / "task.md").read_text(encoding="utf-8")
        self.assertIn("ret-001", task_md)
        self.assertIn("共同底稿 B", task_md)
        d1_key = json.loads((self.updates / d1_id / "record.json").read_text(encoding="utf-8"))["registered_material_key"]
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))

        # D2 materials 轮 + D3 documents 无变化复用
        self._deliver_with_meta(b1_bytes, batch="fetch-d2", when="2099-02-03T00:00:00+00:00", cred="ret-001", base_sha=b1_sha)
        d2_id = self.flow("update", "--action", "prepare", "--result", "materials")["update"]
        (self.updates / d2_id / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))
        self.assertEqual(d2_id, json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))["update"]["last_closed"])

        self._deliver_with_meta(b1_bytes, batch="fetch-d3", when="2099-02-04T00:00:00+00:00", cred="ret-001", base_sha=b1_sha)
        d3_id = self.flow("update", "--action", "prepare", "--result", "documents")["update"]
        (self.updates / d3_id / "update-notes.md").write_text(NOTES, encoding="utf-8")
        # 合法无变化复用轮在 status 放行（update_in_progress），改坏前轮原件或报告时 status 与 close 同步拦截
        self.assertEqual("update_in_progress", self.flow("status").get("next"))
        d1_before_story = self.updates / d1_id / "before" / "AR" / "story.md"
        kept_d1_story = d1_before_story.read_bytes()
        d1_before_story.write_bytes(kept_d1_story + b"\n<!-- tampered before -->\n")
        self.assertEqual("register_story", self.flow("status").get("next"))
        self.assertFalse(self.flow("update", "--action", "close").get("success", True))
        d1_before_story.write_bytes(kept_d1_story)
        d1_rep = self.root / json.loads((self.src / "review" / "prepared.json").read_text(encoding="utf-8"))["last_received"]["report_file"]
        kept_d1_rep = d1_rep.read_bytes()
        d1_rep.write_bytes(kept_d1_rep + b"\n<!-- tampered report -->\n")
        self.assertEqual("register_story", self.flow("status").get("next"))
        self.assertFalse(self.flow("update", "--action", "close").get("success", True))
        d1_rep.write_bytes(kept_d1_rep)
        self.assertEqual("update_in_progress", self.flow("status").get("next"))

        d3_close = self.flow("update", "--action", "close")
        self.assertEqual("closed", d3_close.get("status"), d3_close)
        self.assertTrue(d3_close.get("no_change_reused"), d3_close)
        self.assertEqual(d1_key, json.loads((self.updates / d3_id / "record.json").read_text(encoding="utf-8"))["reused_material_key"])
        self.assertEqual(d2_id, json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))["update"]["last_closed"],
                         "无变化复用轮 D3 不得覆盖 last_closed=D2")
        self.assertEqual(d2_id, upd_mod._last_valid_closed(upd_mod._records(self.feature_root)))
        carried = upd_mod.carried_external(self.feature_root, "AR-design.md")
        self.assertIsNotNone(carried)
        self.assertIn(d1_id, carried[1])
        d1_receipt = self.updates / d1_id / "before" / "inbox" / "review" / "fetch-d1" / ".receipt.json"
        d1_receipt.write_text(json.dumps({"fetchedAt": "2099-02-02T00:00:00+00:00", "items": []}), encoding="utf-8")
        self.assertIsNone(upd_mod.carried_external(self.feature_root, "AR-design.md"))


class ThreeWayBaseCredentialSwitchTests(_ThreeWayBaseCase):
    """拆类均衡 loadscope：同字节回稿换新凭据 ret-002 改变材料键并阻断未重登 close。"""

    def test_s09_same_byte_new_credential_changes_material_key(self) -> None:
        b1_bytes, b1_sha = self._init_b1_d1()
        self._deliver_with_meta(b1_bytes, batch="fetch-d1", when="2099-02-02T00:00:00+00:00", cred="ret-001", base_sha=b1_sha)
        self.assertEqual("inputs", self.flow("update", "--action", "inputs")["stage"])
        write_gaps(self.src)
        answer(self.flow, "material_scope", "2")
        d1_id = self.flow("update", "--action", "prepare", "--result", "documents")["update"]
        (self.updates / d1_id / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertTrue(self.register().get("success"), self.outputs[-1])
        d1_key = json.loads((self.updates / d1_id / "record.json").read_text(encoding="utf-8"))["registered_material_key"]
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))

        self._deliver_with_meta(b1_bytes, batch="fetch-d4", when="2099-02-05T00:00:00+00:00", cred="ret-002", base_sha=b1_sha)
        d4_id = self.flow("update", "--action", "prepare", "--result", "documents")["update"]
        (self.updates / d4_id / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertFalse(self.flow("update", "--action", "close").get("success", True))
        self.assertTrue(self.register().get("success"), self.outputs[-1])
        d4_key = json.loads((self.updates / d4_id / "record.json").read_text(encoding="utf-8"))["registered_material_key"]
        self.assertNotEqual(d1_key, d4_key, "新签发同字节回稿凭据必须改变材料键")
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))


class _S17LineageCase(_ClaimedExternalVersionCase):
    """S17/S20 共享回稿批次写入基座（不含 test_*）。"""

    def _deliver_batch(self, body: bytes, *, batch: str, when: str,
                       item_name: str = "AR-design.md", cred: str | None = None,
                       mate_cred: str | None = None, base_sha: str | None = None,
                       base_path: str | None = None) -> dict:
        folder = self.feature_root / "inbox" / "review" / batch
        folder.mkdir(parents=True, exist_ok=True)
        saved = folder / item_name
        saved.write_bytes(body)
        sha = hashlib.sha256(body).hexdigest()
        base = {
            "name": item_name, "status": "fetched", "digest": f"sha256:{sha[:16]}",
            "sha256": sha, "saved": saved.relative_to(self.feature_root).as_posix(),
            "origin": f"{FEATURE}/{'design.md' if item_name == 'AR-design.md' else 'attachments/' + item_name}",
            **({"base_sha256": base_sha} if base_sha else {}),
            **({"base_path": base_path} if base_path else {}),
        }
        top_item = {**base, **({"review_credential": cred} if cred else {})}
        batch_item = {**base, **({"review_credential": mate_cred if mate_cred is not None else cred} if (mate_cred or cred) else {})}
        (folder / ".receipt.json").write_text(json.dumps({"fetchedAt": when, "items": [batch_item]}, ensure_ascii=False), encoding="utf-8")
        (self.src / "fetched.json").write_text(json.dumps({
            "fetchedAt": when, "delivery_requirements": {"design_reference": False},
            "delivery_return": True, "review_out": f"inbox/review/{batch}", "items": [top_item],
        }, ensure_ascii=False), encoding="utf-8")
        return top_item


class _S20ReworkLineageBase(_S17LineageCase):
    """2.0.8 S20（03 批第二轮返修 R2/R4）："""

    def _ordinary_review_check(self) -> dict:
        import sys
        sys.path.insert(0, str(DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"))
        from flow import update as upd_mod
        return upd_mod._current_review(self.feature_root, self.root, previous_valid=False)

    def _setup_d1_closed(self):
        from flow import publish as pub_mod
        story_path = self.feature_root / "AR" / "story.md"
        b1_bytes = story_path.read_bytes()
        b1_sha = hashlib.sha256(b1_bytes).hexdigest()
        self.receipt(b1_bytes, attachments={"design-review.md": self.local("design-review.md")})
        c_obj = json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))
        c_obj["archived"] = pub_mod.publication_record(self.feature_root, None, None)
        (self.src / "story-flow.json").write_text(json.dumps(c_obj, ensure_ascii=False, indent=2), encoding="utf-8")

        self._deliver_batch(b1_bytes, batch="fetch-s20-d1", when="2099-06-01T00:00:00+00:00", cred="ret-s20-1", base_sha=b1_sha)
        self.flow("update", "--action", "inputs")
        write_gaps(self.src)
        answer(self.flow, "material_scope", "2")
        d1_id = self.flow("update", "--action", "prepare", "--result", "documents")["update"]
        (self.updates / d1_id / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertTrue(self.register().get("success"), self.outputs[-1])
        d1_key = json.loads((self.updates / d1_id / "record.json").read_text(encoding="utf-8"))["registered_material_key"]
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))
        return story_path, b1_bytes, b1_sha, d1_id, d1_key


class S20R2ReceiptConsistencyTests(_S20ReworkLineageBase):
    def test_s20_r2_receipt_tampering_and_d2_substantive_comparison(self) -> None:
        from flow import update as upd_mod
        _, b1_bytes, b1_sha, d1_id, d1_key = self._setup_d1_closed()
        self.assertIsNotNone(upd_mod.carried_external(self.feature_root, "AR-design.md"))
        chk_d1 = self._ordinary_review_check()
        self.assertEqual(("pass", d1_key), (chk_d1.get("result"), chk_d1.get("material_key")), chk_d1)

        d1_receipt = self.updates / d1_id / "before" / "inbox" / "review" / "fetch-s20-d1" / ".receipt.json"
        d1_rec_path = self.updates / d1_id / "record.json"
        orig_rcpt = d1_receipt.read_bytes()
        orig_rec = d1_rec_path.read_bytes()
        try:
            swapped = json.loads(orig_rcpt.decode("utf-8"))
            swapped["items"][0]["review_credential"] = "ret-forged-999"
            d1_receipt.write_text(json.dumps(swapped, ensure_ascii=False), encoding="utf-8")
            self.assertIsNone(upd_mod.carried_external(self.feature_root, "AR-design.md"), "仅换凭据时 carried_external 仍放行")
            self.assertEqual("input_invalid", self._ordinary_review_check().get("result"))

            meta_only = json.loads(orig_rcpt.decode("utf-8"))
            meta_only["fetchedAt"] = "2099-06-01T00:00:09+00:00"
            d1_receipt.write_text(json.dumps(meta_only, ensure_ascii=False), encoding="utf-8")
            self.assertIsNone(upd_mod.carried_external(self.feature_root, "AR-design.md"), "仅改回执元数据时 carried_external 仍放行")
            self.assertEqual("input_invalid", self._ordinary_review_check().get("result"))

            d1_receipt.write_bytes(orig_rcpt)
            rec_empty = json.loads(orig_rec.decode("utf-8"))
            rec_empty["review_inputs"][0]["receipt_sha256"] = ""
            d1_rec_path.write_text(json.dumps(rec_empty, ensure_ascii=False, indent=2), encoding="utf-8")
            self.assertIsNone(upd_mod.carried_external(self.feature_root, "AR-design.md"), "空 receipt_sha256 时 carried_external 仍放行")
            self.assertEqual("input_invalid", self._ordinary_review_check().get("result"))
        finally:
            d1_receipt.write_bytes(orig_rcpt)
            d1_rec_path.write_bytes(orig_rec)

        # D2 含实质新材料比较证据（comparison.modified 非空）→ 普通 review check 报 subject_stale
        self._deliver_batch(b1_bytes, batch="fetch-s20-d2", when="2099-06-02T00:00:00+00:00", cred="ret-s20-1", base_sha=b1_sha)
        d2_id = self.flow("update", "--action", "prepare", "--result", "materials")["update"]
        (self.updates / d2_id / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))
        d2_rec_path = self.updates / d2_id / "record.json"
        d2_changed = json.loads(d2_rec_path.read_text(encoding="utf-8"))
        d2_changed.setdefault("comparison", {})["modified"] = ["RR/prd.md"]
        d2_rec_path.write_text(json.dumps(d2_changed, ensure_ascii=False, indent=2), encoding="utf-8")
        self.assertEqual("subject_stale", self._ordinary_review_check().get("result"))


class S20R4RestoreRollbackTests(_S20ReworkLineageBase):
    def test_s20_r4_restore_rolls_review_round_back_to_valid_d1(self) -> None:
        story_path, b1_bytes, b1_sha, d1_id, d1_key = self._setup_d1_closed()
        self._deliver_batch(b1_bytes, batch="fetch-s20-d4", when="2099-06-04T00:00:00+00:00", cred="ret-s20-2", base_sha=b1_sha)
        d4_id = self.flow("update", "--action", "prepare", "--result", "documents")["update"]
        story_path.write_bytes(b1_bytes + "\n<!-- d4 edit -->\n".encode("utf-8"))
        (self.updates / d4_id / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertTrue(self.register().get("success"), self.outputs[-1])
        c_during_d4 = json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))
        self.assertEqual(d4_id, c_during_d4.get("review_round"))

        restored = self.flow("update", "--action", "restore")
        self.assertEqual("restored", restored.get("status"), restored)
        c_after_restore = json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))
        self.assertNotEqual(d4_id, c_after_restore.get("review_round"), "撤回后 review_round 仍指向已撤回轮 D4")
        self.assertEqual(d1_id, c_after_restore.get("review_round"))
        self.assertEqual(d1_key, c_after_restore.get("review_material_key"))
        self.assertEqual("subject_stale", self._ordinary_review_check().get("result"))


class _S23FullChainCase(_ClaimedExternalVersionCase):
    """S23/S26/S29/S32 共享全链建场与命令辅助基座（不含 test_*）。"""

    def _deliver_batch(self, body: bytes, *, batch: str, when: str,
                       item_name: str = "AR-design.md", cred: str | None = None,
                       base_sha: str | None = None, base_path: str | None = None) -> dict:
        folder = self.feature_root / "inbox" / "review" / batch
        folder.mkdir(parents=True, exist_ok=True)
        saved = folder / item_name
        saved.write_bytes(body)
        sha = hashlib.sha256(body).hexdigest()
        item = {
            "name": item_name, "status": "fetched", "digest": f"sha256:{sha[:16]}",
            "sha256": sha, "saved": saved.relative_to(self.feature_root).as_posix(),
            "origin": f"{FEATURE}/{'design.md' if item_name == 'AR-design.md' else 'attachments/' + item_name}",
            **({"review_credential": cred} if cred else {}),
            **({"base_sha256": base_sha} if base_sha else {}),
            **({"base_path": base_path} if base_path else {}),
        }
        (folder / ".receipt.json").write_text(json.dumps({"fetchedAt": when, "items": [item]}, ensure_ascii=False), encoding="utf-8")
        (self.src / "fetched.json").write_text(json.dumps({
            "fetchedAt": when, "delivery_requirements": {"design_reference": False},
            "delivery_return": True, "review_out": f"inbox/review/{batch}", "items": [item],
        }, ensure_ascii=False), encoding="utf-8")
        return item

    def _record_pub(self, body: bytes, prev: dict | None = None) -> dict:
        import sys
        sys.path.insert(0, str(DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"))
        from flow import publish as pub_mod
        self.receipt(body, attachments={"design-review.md": self.local("design-review.md")})
        f_path = self.src / "fetched.json"
        f_doc = json.loads(f_path.read_text(encoding="utf-8"))
        f_doc["delivery"] = {"items": [
            {"name": "AR-design.md", "local": "AR/story.md"},
            {"name": "design-review.md", "local": "blueprint/component-blueprint.review.md"},
        ]}
        f_path.write_text(json.dumps(f_doc, ensure_ascii=False), encoding="utf-8")
        return pub_mod.publication_record(self.feature_root, None, prev)

    def _run_story_build(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(self.BUILD), *args, "--feature", FEATURE, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        )

    def _review_check(self) -> dict:
        proc = self._run_story_build("review", "--action", "check")
        rows = [l for l in (proc.stdout or "").splitlines() if l.startswith("{")]
        return json.loads(rows[-1]) if rows else {"rc": proc.returncode, "out": proc.stdout + proc.stderr}

    def _deliver_check(self) -> subprocess.CompletedProcess:
        return self._run_story_build("check", "--deliver", "--json")

    def _ask_and_decide(self, item_id: str, question: str, reply: str, source_ref: str) -> dict:
        qf = self.root / f"q-{item_id}.json"
        qf.write_text(json.dumps({"items": [{
            "item_id": item_id, "question": question, "options": [],
            "recommend": "", "reason": "核对评审回稿对应的交付底稿", "source_ref": source_ref,
        }]}, ensure_ascii=False), encoding="utf-8")
        st = self.flow("status", "--questions-file", str(qf))
        ask_id = (st.get("ask") or {}).get("ask_id")
        self.assertTrue(ask_id, st)
        return self.flow("decide", "--ask", ask_id, "--item", item_id, "--reply", reply)


class S23ReworkFullChainVerificationTests(_S23FullChainCase):
    """2.0.8 S23（03 批第三轮返修 R1–R3 全链公开入口验真）：
    - R1：已登记发布副本盘上换字节后仅传路径或传篡改 SHA 均拒；空 archived/restored 下裸 .backups/published/story.md 拒；
          经真实 status --questions-file + decide 入口提交「先 H 后 B」人答正确解析 B1；多 H 冲突与已固定 B1 后追加 B2 保护；
    - R2：7 种回执形态（完整/空/截短 12 位/改字节/同字节换凭据/无凭据生产者/异常 JSON 结构）在 check、prepare、story、close、carried_external 五处完全一致；
    - R3：真实 import_sources.py 产出无实质变化 D2 vs 实质变化 D2、真实人答变化、删正式报告、撤回后失效旧报告，
          经普通 review --action check、story_flow.py status（核 next/state）、story-build check --deliver、下一轮 close 全链一致。
    """

    def test_s23_r1_base_registered_digest_real_decide_reply_and_conflicts(self) -> None:
        import sys
        sys.path.insert(0, str(DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"))
        from flow import update as upd_mod

        story_path = self.feature_root / "AR" / "story.md"
        b1_bytes = story_path.read_bytes()
        b1_sha = hashlib.sha256(b1_bytes).hexdigest()
        rec1 = self._record_pub(b1_bytes, None)
        b1_rel = rec1["fixed_copies"]["AR-design.md"]["path"]

        b2_bytes = b1_bytes + "\n## 第二版已发布 B2\n".encode("utf-8")
        b2_sha = hashlib.sha256(b2_bytes).hexdigest()
        story_path.write_bytes(b2_bytes)
        rec2 = self._record_pub(b2_bytes, rec1)
        b2_rel = rec2["fixed_copies"]["AR-design.md"]["path"]
        story_path.write_bytes(b1_bytes)

        c_obj = json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))
        c_obj["archived"] = rec2
        (self.src / "story-flow.json").write_text(json.dumps(c_obj, ensure_ascii=False, indent=2), encoding="utf-8")

        # 1) 已登记路径盘上换字节：仅传路径（无 want_sha）或传被篡改字节的 SHA，均必须被拒
        b1_disk = self.feature_root / Path(*b1_rel.split("/"))
        tampered = b1_bytes + b"\nTAMPERED\n"
        tampered_sha = hashlib.sha256(tampered).hexdigest()
        b1_disk.write_bytes(tampered)
        try:
            self.assertIsNone(upd_mod._resolve_base(self.feature_root, c_obj, "AR-design.md", "", b1_rel, ""))
            self.assertIsNone(upd_mod._resolve_base(self.feature_root, c_obj, "AR-design.md", tampered_sha, b1_rel, ""))
        finally:
            b1_disk.write_bytes(b1_bytes)

        # 2) 空 archived/restored 下，裸 .backups/published/story.md 即使传路径+自身 SHA 也必须被拒
        pub_bare = self.feature_root / ".backups" / "published" / "story.md"
        self.assertTrue(pub_bare.is_file())
        bare_sha = hashlib.sha256(pub_bare.read_bytes()).hexdigest()
        self.assertIsNone(upd_mod._resolve_base(self.feature_root, {"archived": {}, "restored": {}},
                                                "AR-design.md", bare_sha, ".backups/published/story.md", ""))

        # 3) 两份 H（AR-design.md 与 design-review.md）同时入轮，走真实 status --questions-file + decide 路径：
        #    (a) 真实人答「先 H 后 B」：先写 inbox/review/.../AR-design.md，再写固定发布路径 b1_rel → 正确解析 B1！
        h1_bytes = b1_bytes + "\n人改 AR-design\n".encode("utf-8")
        h2_bytes = self.local("design-review.md") + "\n人改 design-review\n".encode("utf-8")
        folder = self.feature_root / "inbox" / "review" / "fetch-s23-r1"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "AR-design.md").write_bytes(h1_bytes)
        (folder / "design-review.md").write_bytes(h2_bytes)
        items = [
            {"name": "AR-design.md", "status": "fetched", "digest": f"sha256:{hashlib.sha256(h1_bytes).hexdigest()[:16]}",
             "sha256": hashlib.sha256(h1_bytes).hexdigest(), "saved": "inbox/review/fetch-s23-r1/AR-design.md",
             "origin": f"{FEATURE}/design.md"},
            {"name": "design-review.md", "status": "fetched", "digest": f"sha256:{hashlib.sha256(h2_bytes).hexdigest()[:16]}",
             "sha256": hashlib.sha256(h2_bytes).hexdigest(), "saved": "inbox/review/fetch-s23-r1/design-review.md",
             "origin": f"{FEATURE}/attachments/design-review.md"},
        ]
        (folder / ".receipt.json").write_text(json.dumps({"fetchedAt": "2099-07-01T00:00:00+00:00", "items": items}, ensure_ascii=False), encoding="utf-8")
        (self.src / "fetched.json").write_text(json.dumps({
            "fetchedAt": "2099-07-01T00:00:00+00:00", "delivery_requirements": {"design_reference": False},
            "delivery_return": True, "review_out": "inbox/review/fetch-s23-r1", "items": items,
        }, ensure_ascii=False), encoding="utf-8")

        self.flow("update", "--action", "inputs")
        write_gaps(self.src)
        answer(self.flow, "material_scope", "2")
        prep = self.flow("update", "--action", "prepare", "--result", "documents")
        rid = prep["update"]
        self.assertEqual(["unresolved", "unresolved"], [b["status"] for b in prep["comparison_bases"]])

        # 通过公开 status --questions-file + decide 提交「先 H 后 B」答复
        self._ask_and_decide(
            "s23_h1_b1",
            "请确认评审回稿对应的已发布底稿",
            f"inbox/review/fetch-s23-r1/AR-design.md 对应已发布底稿 {b1_rel}",
            "inbox/review/fetch-s23-r1/AR-design.md",
        )
        # 同时通过公开 decide 给 design-review.md 提交冲突答复（同时提两版路径）与对已固定 B1 再提 B2
        dr_rel = rec2["fixed_copies"]["design-review.md"]["path"]
        self._ask_and_decide(
            "s23_h2_conflict",
            "请确认设计参考回稿的底稿",
            f"inbox/review/fetch-s23-r1/design-review.md 可能对应 {dr_rel} 也可能对应 .backups/published/design-review.md",
            "inbox/review/fetch-s23-r1/design-review.md",
        )
        p2 = self.flow("update", "--action", "prepare", "--result", "documents")
        ar_b = next(b for b in p2["comparison_bases"] if b["system_item"] == "AR-design.md")
        dr_b = next(b for b in p2["comparison_bases"] if b["system_item"] == "design-review.md")
        self.assertEqual("resolved", ar_b["status"], ar_b)
        self.assertEqual(b1_sha, ar_b["base_sha256"])
        self.assertEqual(b1_bytes, (self.updates / rid / "before" / ar_b["base_path"]).read_bytes())
        self.assertEqual("unresolved", dr_b["status"], dr_b)
        self.assertIn("冲突", dr_b["provenance"])

        # 已固定 B1 后再经公开 decide 收到 B2 → 保留原 B1 字节不改写且记录 conflict_note
        self._ask_and_decide(
            "s23_h1_b2",
            "补充确认 AR-design.md 底稿",
            f"inbox/review/fetch-s23-r1/AR-design.md 后来又说对应 {b2_rel}",
            "inbox/review/fetch-s23-r1/AR-design.md",
        )
        p3 = self.flow("update", "--action", "prepare", "--result", "documents")
        ar_b3 = next(b for b in p3["comparison_bases"] if b["system_item"] == "AR-design.md")
        self.assertEqual(b1_sha, ar_b3["base_sha256"])
        self.assertEqual(b1_bytes, (self.updates / rid / "before" / ar_b3["base_path"]).read_bytes())
        self.assertIn("冲突", ar_b3.get("conflict_note", ""))
        # 独立审查端 comparisonContext 核对：无 problems（已固定 B1 字节一致，未证实的 design-review 保持 unresolved）
        ro_mod = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "review-object.mjs").resolve().as_uri()
        comp_proc = subprocess.run(
            ["node", "--input-type=module", "-e",
             f"import {{ comparisonContext }} from {json.dumps(ro_mod)}; "
             f"console.log(JSON.stringify(comparisonContext({json.dumps(str(self.root))}, {json.dumps(FEATURE)})));"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        comp = json.loads(comp_proc.stdout)
        self.assertEqual([], comp["problems"], comp)


class S26R2UnifiedShaTests(_S23FullChainCase):
    def test_s26_r2_unified_sha_type_utf8_and_bad_receipt_shapes(self) -> None:
        sys.path.insert(0, str(FLOW.parent))
        from flow import update as flow_update  # noqa: PLC0415

        # 建立一轮已收口且带系统回执与回稿凭据的 documents 轮
        ext_body = "S26 R2 统一回执语法与全末端核验正文\n".encode("utf-8")
        folder = self.feature_root / "inbox" / "review" / "s26-r2-batch"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "AR-design.md").write_bytes(ext_body)
        ext_sha = hashlib.sha256(ext_body).hexdigest()
        item_ok = {
            "name": "AR-design.md", "status": "fetched", "origin": f"{FEATURE}/design.md",
            "saved": "inbox/review/s26-r2-batch/AR-design.md", "digest": self.digest(ext_body),
            "sha256": f"sha256:{ext_sha}", "return_id": "RET-S26-01",
        }
        (folder / ".receipt.json").write_text(
            json.dumps({"fetchedAt": "2099-03-02T00:00:00+00:00", "items": [item_ok]}, ensure_ascii=False),
            encoding="utf-8",
        )
        (self.src / "fetched.json").write_text(json.dumps({
            "fetchedAt": "2099-03-02T00:00:00+00:00",
            "delivery_requirements": {"design_reference": False},
            "review_out": "inbox/review/s26-r2-batch",
            "items": [item_ok],
        }, ensure_ascii=False), encoding="utf-8")
        self.assertEqual("inputs", self.flow("update", "--action", "inputs")["stage"])
        write_gaps(self.src)
        self.assertEqual("accepted", answer(self.flow, "material_scope", "2")["outcome"])
        rid = self.flow("update", "--action", "prepare", "--result", "documents")["update"]
        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertTrue(self.register().get("success"), self.outputs[-1])
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))

        rec_path = self.updates / rid / "record.json"
        rec_orig_bytes = rec_path.read_bytes()
        rec_orig = json.loads(rec_orig_bytes.decode("utf-8"))
        before_receipt = self.feature_root / rec_orig["mirror"]["path"] / "inbox/review/s26-r2-batch/.receipt.json"
        receipt_orig_bytes = before_receipt.read_bytes()
        self.assertEqual("pass", self._review_check().get("result"))

        def mutate_fixed_receipt(mutator) -> bytes:
            raw = mutator(json.loads(receipt_orig_bytes.decode("utf-8")))
            raw_bytes = raw if isinstance(raw, bytes) else json.dumps(raw, ensure_ascii=False).encode("utf-8")
            before_receipt.write_bytes(raw_bytes)
            rec = json.loads(rec_orig_bytes.decode("utf-8"))
            rec["review_inputs"][0]["receipt_sha256"] = hashlib.sha256(raw_bytes).hexdigest()
            rec_path.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
            return raw_bytes

        # 全部 10 种畸形回执：7 种 SHA/类型/UTF-8 畸形 + 3 种异常 JSON 结构
        negatives = [
            ("dup_prefix", lambda d: {**d, "items": [{**d["items"][0], "sha256": f"sha256:sha256:{ext_sha}"}]}),
            ("embedded_prefix", lambda d: {**d, "items": [{**d["items"][0], "sha256": f"{ext_sha[:32]}sha256:{ext_sha[32:]}"}]}),
            ("truncated_12", lambda d: {**d, "items": [{**d["items"][0], "sha256": ext_sha[:12]}]}),
            ("non_string_sha", lambda d: {**d, "items": [{**d["items"][0], "sha256": 123456}]}),
            ("non_string_cred", lambda d: {**d, "items": [{**d["items"][0], "return_id": 9876}]}),
            ("non_string_name", lambda d: {**d, "items": [{**d["items"][0], "name": ["AR-design.md"]}]}),
            ("invalid_utf8", lambda _d: b'{"items":[{"name":"AR-design.md","note":"\xff\xfe"}]}'),
            ("bad_json", lambda _d: b"{not-json"),
            ("items_not_list", lambda _d: b'{"items": "not-a-list"}'),
            ("array_root", lambda _d: b"[]"),
        ]
        try:
            # 1) 进程内全量核 10 种畸形的 _before_evidence 与 carried_external + 单次批处理 Node reviewObject 校验
            b64_cases = []
            import base64
            for label, fn in negatives:
                raw_bytes = mutate_fixed_receipt(fn)
                rec_now = json.loads(rec_path.read_text(encoding="utf-8"))
                self.assertFalse(flow_update._before_evidence(self.feature_root, rec_now, rec_now["review_inputs"][0]),
                                 f"{label}: Python _before_evidence 必须拒绝")
                self.assertIsNone(flow_update.carried_external(self.feature_root, "AR-design.md"),
                                  f"{label}: carried_external 必须拒绝")
                b64_cases.append({"label": label, "rcpt": base64.b64encode(raw_bytes).decode("ascii"),
                                  "rec": rec_path.read_text(encoding="utf-8")})

            ro_mod = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "review-object.mjs").resolve().as_uri()
            cases_file = self.root / "_s26_cases.json"
            cases_file.write_text(json.dumps(b64_cases), encoding="utf-8")
            script = (
                f"import fs from 'node:fs'; import {{ reviewObject }} from {json.dumps(ro_mod)};\n"
                f"const rows = JSON.parse(fs.readFileSync({json.dumps(str(cases_file))}, 'utf8'));\n"
                f"const rcptP = {json.dumps(str(before_receipt))}; const recP = {json.dumps(str(rec_path))};\n"
                "const out = {};\n"
                "for (const c of rows) { fs.writeFileSync(rcptP, Buffer.from(c.rcpt, 'base64')); fs.writeFileSync(recP, c.rec); "
                f"const r = reviewObject({json.dumps(str(self.root))}, {json.dumps(FEATURE)}); out[c.label] = r.problems; }}\n"
                "console.log(JSON.stringify(out));"
            )
            np = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
            node_out = json.loads(np.stdout)
            for label, _ in negatives:
                self.assertTrue(node_out.get(label), f"{label}: JS reviewObject 必须报 problems: {node_out}")

            # 2) 代表反例（dup_prefix）跑齐全部公开消费者末端 + open 轮 close
            mutate_fixed_receipt(negatives[0][1])
            self.assertIn(self._review_check().get("result"), ("input_invalid", "subject_stale"))
            prep_p = self._run_story_build("review", "--action", "prepare", "--reader", "task")
            self.assertNotEqual(0, prep_p.returncode)
            st = self.flow("status")
            self.assertEqual("register_story", st.get("next"), st)
            self.assertNotEqual(0, self._deliver_check().returncode)
            self.assertFalse(self.flow("publish").get("publishable"))
            self.assertFalse(self.flow("archived").get("success", True))

            rec_open = json.loads(rec_path.read_text(encoding="utf-8"))
            rec_open["status"] = "open"
            rec_path.write_text(json.dumps(rec_open, ensure_ascii=False, indent=2), encoding="utf-8")
            contract = self.contract()
            contract["update"] = {**(contract.get("update") or {}), "open": rid}
            (self.src / "story-flow.json").write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8")
            close_res = self.flow("update", "--action", "close")
            self.assertFalse(close_res.get("success", True), f"open 轮重复前缀回执 close 必须拒绝：{close_res}")
        finally:
            before_receipt.write_bytes(receipt_orig_bytes)
            rec_path.write_bytes(rec_orig_bytes)
            contract = self.contract()
            if (contract.get("update") or {}).get("open") == rid:
                contract["update"]["open"] = None
                (self.src / "story-flow.json").write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8")
        self.assertEqual("pass", self._review_check().get("result"))
        self.assertEqual("done", self.flow("status").get("next"))
        self.assertEqual(0, self._deliver_check().returncode)


class S29ReworkFullChainVerificationTests(_S23FullChainCase):
    """S29（S26 第五轮返修）R1–R2：实际写前生产者 archive.js 写 backup_sha256 + 恢复防替换改签 + 首次总/批回执严格收件校验。"""

    def test_s29_r1_real_archive_js_produces_backup_sha256_and_restore_blocks_swapped_backup(self) -> None:
        """从真实 archive.js 生产 body_write.backup_sha256 出发，贯穿 cmd_archived、restore --prepare、restore.js、cmd_restored 与 _resolve_base。"""
        from flow import publish, state, update
        # 使用真实系统单编号（AR 开头），确保走真实远端发布与恢复全链
        sys_feat = "AR29001"
        sys_root = self.root / "doc" / "features" / sys_feat
        shutil.copytree(self.feature_root, sys_root)
        sys_src = sys_root / "AR" / "story-src"
        story_bytes = (sys_root / "AR" / "story.md").read_bytes()
        remote_orig = "# 远端原系统正文\n\n覆盖前真实内容。\n"
        remote_orig_sha = hashlib.sha256(remote_orig.encode("utf-8")).hexdigest()
        remote_orig_short = f"sha256:{remote_orig_sha[:16]}"
        story_short = f"sha256:{hashlib.sha256(story_bytes).hexdigest()[:16]}"

        # 先构造合法取材回执与 delivery（只交 Story，模拟覆盖远端原正文）
        fetched_path = sys_src / "fetched.json"
        fetched_path.write_text(json.dumps({
            "fetchedAt": "2099-01-01T00:00:00Z",
            "delivery": {
                "prepared_at": "2099-01-01T00:00:01Z",
                "items": [{"name": "AR-design.md", "local": "AR/story.md", "digest": story_short}],
            },
            "items": [{
                "name": "AR-design.md", "label": "正文", "ticket": sys_feat,
                "status": "fetched", "digest": remote_orig_short, "checkedAt": "2099-01-01T00:00:00Z",
            }],
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        adapter_src = REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "adapters" / "scripts"
        with tempfile.TemporaryDirectory(prefix="s29-archive-js-") as atd:
            ad = Path(atd)
            for fn in ("archive.js", "restore.js", "dirs.js"):
                shutil.copy2(adapter_src / fn, ad / fn)
            state_file = ad / "remote-state.json"
            state_file.write_text(json.dumps({"body": remote_orig, "puts": 0}, ensure_ascii=False), encoding="utf-8")
            (ad / "mcp.js").write_text(
                "const fs = require('node:fs');\n"
                f"const STATE = {json.dumps(str(state_file))};\n"
                "module.exports = {\n"
                "  REQUIREMENT_URL: 'mock://req', ATTACHMENT_URL: 'mock://att',\n"
                "  async callMcp(_u, op, p) {\n"
                "    const st = JSON.parse(fs.readFileSync(STATE, 'utf8'));\n"
                "    if (op === 'getBody') return st.body;\n"
                "    if (op === 'putBody') { st.body = p.content; st.puts += 1; fs.writeFileSync(STATE, JSON.stringify(st)); return { ok: true }; }\n"
                "    return null;\n"
                "  },\n"
                "};\n",
                encoding="utf-8",
            )
            (self.root / "framework.config.json").write_text(
                json.dumps({"paths": {"features_dir": "doc/features", "extension_dir": "doc/extensions"}}),
                encoding="utf-8",
            )
            node_exe = shutil.which("node")
            self.assertIsNotNone(node_exe)
            arc_proc = subprocess.run(
                [node_exe, "-e",
                 f"const {{ archiveOne }} = require({json.dumps(str(ad / 'archive.js'))}); "
                 f"archiveOne({json.dumps(sys_feat)}, 'tok').then(r => console.log(JSON.stringify(r)));",
                 "--", "--project-root", str(self.root)],
                cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
            )
            self.assertEqual(0, arc_proc.returncode, arc_proc.stdout + arc_proc.stderr)
            receipt_after = json.loads(fetched_path.read_text(encoding="utf-8"))
            bw = receipt_after.get("body_write") or {}
            self.assertEqual(f"sha256:{remote_orig_sha}", bw.get("backup_sha256"), bw)
            backup_rel = bw["backup"]
            backup_file = sys_root / Path(*backup_rel.split("/"))
            self.assertTrue(backup_file.is_file())

            # 2) 登记归档态 → contract.archived.body_backup_sha256 绑定该真实写前摘要
            rec = publish.publication_record(sys_root, None, None)
            self.assertEqual(remote_orig_sha, rec.get("body_backup_sha256"))
            c = json.loads((sys_src / "story-flow.json").read_text(encoding="utf-8"))
            c["archived"] = rec
            (sys_src / "story-flow.json").write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")

            # 3) 备份文件在 restore --prepare 前被替换 → 必须拒绝准备且不写 restore
            swapped = "# 被替换的伪备份\n\n不应被认领为共同底稿。\n"
            backup_file.write_text(swapped, encoding="utf-8")
            with self.assertRaises(state.FlowError) as cm_pre:
                publish.cmd_restored(sys_root, prepare=True)
            self.assertIn("已被替换或改动", str(cm_pre.exception))
            self.assertNotIn("restore", json.loads(fetched_path.read_text(encoding="utf-8")))

            # 4) 恢复合法备份 → prepare=True 通过；若在 prepare 后、实际 restore.js/登记前替换备份 → restore.js 与 cmd_restored 双重拦截，archived 摘要不变，_resolve_base 不认领替换件
            backup_file.write_bytes(remote_orig.encode("utf-8"))
            r_now = json.loads(fetched_path.read_text(encoding="utf-8"))
            r_now["items"][0].update(status="same", digest=story_short, checkedAt="2099-02-01T00:00:00Z")
            fetched_path.write_text(json.dumps(r_now, ensure_ascii=False, indent=2), encoding="utf-8")
            prep = publish.cmd_restored(sys_root, prepare=True)
            self.assertTrue(prep["restorable"], prep)
            self.assertEqual(remote_orig_sha, prep["restore"]["sha256"])

            # 准备之后替换备份 → 真实 restore.js 拒写（puts 仍为 1），cmd_restored 亦拒绝登记
            backup_file.write_text(swapped, encoding="utf-8")
            rst_bad = subprocess.run(
                [node_exe, "-e",
                 f"const {{ restoreOne }} = require({json.dumps(str(ad / 'restore.js'))}); "
                 f"restoreOne({json.dumps(sys_feat)}, 'tok').then(r => console.log(JSON.stringify(r)));",
                 "--", "--project-root", str(self.root)],
                cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
            )
            self.assertNotEqual(0, rst_bad.returncode, "restore.js 必须拒绝准备后被替换的备份")
            self.assertEqual(1, json.loads(state_file.read_text(encoding="utf-8"))["puts"])
            # 即使伪造读回时间与摘要，cmd_restored 登记端仍拒绝改签
            r_fake = json.loads(fetched_path.read_text(encoding="utf-8"))
            r_fake["items"][0].update(status="fetched", digest=f"sha256:{hashlib.sha256(swapped.encode('utf-8')).hexdigest()[:16]}",
                                      checkedAt="2099-03-01T00:00:00Z")
            r_fake["restore"]["sha256"] = hashlib.sha256(swapped.encode("utf-8")).hexdigest()
            r_fake["restore"]["digest"] = r_fake["items"][0]["digest"]
            fetched_path.write_text(json.dumps(r_fake, ensure_ascii=False, indent=2), encoding="utf-8")
            with self.assertRaises(state.FlowError):
                publish.cmd_restored(sys_root, prepare=False)
            c_after = json.loads((sys_src / "story-flow.json").read_text(encoding="utf-8"))
            self.assertEqual(remote_orig_sha, c_after["archived"]["body_backup_sha256"])
            # _resolve_base 绝不把被替换件认作共同底稿
            swapped_sha = hashlib.sha256(swapped.encode("utf-8")).hexdigest()
            base_bad = update._resolve_base(sys_root, c_after, "AR-design.md", swapped_sha, backup_rel, "test")
            self.assertIsNone(base_bad, f"被替换备份不得被 _resolve_base 认领：{base_bad}")

            # 5) 放回真实原备份 → 正常 prepare + 真实 restore.js + cmd_restored 全链通过
            backup_file.write_bytes(remote_orig.encode("utf-8"))
            r_clean = json.loads(fetched_path.read_text(encoding="utf-8"))
            r_clean["items"][0].update(status="same", digest=story_short, checkedAt="2099-04-01T00:00:00Z")
            r_clean.pop("restore", None)
            fetched_path.write_text(json.dumps(r_clean, ensure_ascii=False, indent=2), encoding="utf-8")
            prep_ok = publish.cmd_restored(sys_root, prepare=True)
            self.assertTrue(prep_ok["restorable"])
            rst_ok = subprocess.run(
                [node_exe, "-e",
                 f"const {{ restoreOne }} = require({json.dumps(str(ad / 'restore.js'))}); "
                 f"restoreOne({json.dumps(sys_feat)}, 'tok').then(r => console.log(JSON.stringify(r)));",
                 "--", "--project-root", str(self.root)],
                cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
            )
            self.assertEqual(0, rst_ok.returncode, rst_ok.stdout + rst_ok.stderr)
            self.assertEqual(remote_orig, json.loads(state_file.read_text(encoding="utf-8"))["body"])
            reg_ok = publish.cmd_restored(sys_root, prepare=False)
            self.assertEqual(remote_orig_short, reg_ok["external"])
            self.assertEqual(remote_orig_sha, json.loads((sys_src / "story-flow.json").read_text(encoding="utf-8"))["archived"]["body_backup_sha256"])

    def test_s29_r2_first_intake_strictly_validates_summary_and_batch_receipts_and_isolates_valid_sibling(self) -> None:
        """首次收件 _review_inputs 对仅总回执坏、仅批次回执坏、两边声明不符均拒收（不落入可承接/可建底稿/无变化复用），同批其他合法 H 保持可处理。"""
        from flow import update
        story_bytes = (self.feature_root / "AR" / "story.md").read_bytes()
        story_sha = hashlib.sha256(story_bytes).hexdigest()
        inbox_rel = update.review_inbox(self.feature_root).relative_to(self.feature_root).as_posix()
        batch_rel = f"{inbox_rel}/batch-s29"
        batch_dir = self.feature_root / Path(*batch_rel.split("/"))
        batch_dir.mkdir(parents=True, exist_ok=True)

        h1_rel = f"{batch_rel}/H1.md"
        h2_rel = f"{batch_rel}/H2.md"
        h1_bytes = "# 评审回稿 H1\n\n批注一。\n".encode("utf-8")
        h2_bytes = "# 评审回稿 H2\n\n批注二。\n".encode("utf-8")
        (self.feature_root / Path(*h1_rel.split("/"))).write_bytes(h1_bytes)
        (self.feature_root / Path(*h2_rel.split("/"))).write_bytes(h2_bytes)
        h1_sha = hashlib.sha256(h1_bytes).hexdigest()
        h2_sha = hashlib.sha256(h2_bytes).hexdigest()

        def _base_items() -> tuple[dict, dict]:
            i1 = {
                "name": "H1.md", "saved": h1_rel, "origin": "sys/H1.md", "status": "fetched",
                "sha256": f"sha256:{h1_sha}", "return_id": "RET-H1",
                "base_sha256": f"sha256:{story_sha}", "base_path": "AR/story.md", "base_source": "published",
            }
            i2 = {
                "name": "H2.md", "saved": h2_rel, "origin": "sys/H2.md", "status": "fetched",
                "sha256": f"sha256:{h2_sha}", "return_id": "RET-H2",
                "base_sha256": f"sha256:{story_sha}", "base_path": "AR/story.md", "base_source": "published",
            }
            return i1, i2

        def _write_pair(sum_h1: dict, bat_h1: dict) -> list[dict]:
            _, i2_sum = _base_items()
            _, i2_bat = _base_items()
            (batch_dir / ".receipt.json").write_text(
                json.dumps({"batch": batch_rel, "items": [bat_h1, i2_bat]}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            receipt = {
                "fetchedAt": "2099-01-01T00:00:00Z",
                "review_out": batch_rel,
                "items": [sum_h1, i2_sum],
            }
            (self.src / "fetched.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
            return update._review_inputs(self.feature_root)

        # 1) 合法正例（带凭据 + 无凭据）均通过
        ok1, _ = _base_items()
        ok_res = _write_pair(dict(ok1), dict(ok1))
        by_name = {e["system_item"]: e for e in ok_res}
        self.assertEqual("fetched", by_name["H1.md"]["status"])
        self.assertEqual(h1_sha, by_name["H1.md"]["sha256"])
        self.assertEqual("RET-H1", by_name["H1.md"]["review_credential"])
        self.assertEqual(story_sha, by_name["H1.md"]["base_sha256"])
        self.assertEqual("fetched", by_name["H2.md"]["status"])

        no_cred = {k: v for k, v in ok1.items() if k != "return_id"}
        nc_res = {e["system_item"]: e for e in _write_pair(dict(no_cred), dict(no_cred))}
        self.assertEqual("fetched", nc_res["H1.md"]["status"])
        self.assertEqual("unprovided_by_producer", nc_res["H1.md"]["credential_status"])

        # 2) 五类负例：仅总回执坏（重复前缀件摘要 / 合法 return_id + 数字 revision_id / 重复前缀底稿摘要）、仅批次回执坏、两边声明不符
        b_ok, _ = _base_items()
        s_dup_sha, _ = _base_items()
        s_dup_sha["sha256"] = f"sha256:sha256:{h1_sha}"
        s_num_rev, _ = _base_items()
        s_num_rev["revision_id"] = 42
        s_dup_base, _ = _base_items()
        s_dup_base["base_sha256"] = f"sha256:sha256:{story_sha}"
        b_dup_sha, _ = _base_items()
        b_dup_sha["sha256"] = f"sha256:sha256:{h1_sha}"
        b_mismatch_base, _ = _base_items()
        b_mismatch_base["base_sha256"] = f"sha256:{'a' * 64}"

        neg_cases = [
            ("summary_dup_prefix_sha", s_dup_sha, b_ok),
            ("summary_valid_return_id_plus_numeric_revision_id", s_num_rev, b_ok),
            ("summary_dup_prefix_base_sha", s_dup_base, b_ok),
            ("batch_dup_prefix_sha", b_ok, b_dup_sha),
            ("summary_vs_batch_base_mismatch", b_ok, b_mismatch_base),
        ]
        for label, s_item, b_item in neg_cases:
            res = {e["system_item"]: e for e in _write_pair(dict(s_item), dict(b_item))}
            h1_e, h2_e = res["H1.md"], res["H2.md"]
            self.assertEqual("unreadable", h1_e["status"], f"{label}: H1 必须被首次收件拒收：{h1_e}")
            self.assertIsNone(h1_e.get("base_sha256"), f"{label}: 坏总/批回执不得产出可供底稿选择的 base_sha256")
            self.assertIsNone(h1_e.get("review_credential"), f"{label}: 坏总/批回执不得产出已核凭据")
            self.assertIsNone(h1_e.get("sha256"), f"{label}: 坏总/批回执不得通过 _before_evidence")
            self.assertFalse(update._before_evidence(self.feature_root, {"mirror": {"path": ""}}, h1_e), f"{label}: _before_evidence 必须拒收")
            # 同批合法 H2 保持可处理
            self.assertEqual("fetched", h2_e["status"], f"{label}: 同批合法 H2 必须保持可处理：{h2_e}")
            self.assertEqual(h2_sha, h2_e["sha256"])


class S32ReworkFullChainVerificationTests(_S23FullChainCase):
    """S32（03 批第六次独立评审 R1–R2 定向返修）全链验证：
    R1 真实 restore.js 强制写前合法完整 64 位 sha256（缺/空/非串/截短/双前缀/错摘要/换备份/远端已变均零写入）+ 读回不等 + skip 零写 + 正常恢复与下轮底稿；
    R2 总回执 saved 破损（false/空/错路径/冒指独立本地件）均不让系统原件降级成 local 替身、不抢占独立本地件、不阻断同批合法兄弟件，并核重复拉取无变化与实质变化开轮。
    """

    def test_s32_r1_restore_js_requires_valid_full_sha256_before_any_remote_write(self) -> None:
        from flow import publish, update
        sys_feat = "AR32001"
        sys_root = self.root / "doc" / "features" / sys_feat
        sys_src = sys_root / "AR" / "story-src"
        sys_src.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.feature_root / "AR" / "story.md", sys_root / "AR" / "story.md")
        shutil.copy2(self.src / "story-flow.json", sys_src / "story-flow.json")
        story_bytes = (sys_root / "AR" / "story.md").read_bytes()
        story_short = f"sha256:{hashlib.sha256(story_bytes).hexdigest()[:16]}"

        remote_orig = "# S32 覆盖前远端原正文\n\n原版内容。\n"
        remote_orig_bytes = remote_orig.encode("utf-8")
        remote_orig_sha = hashlib.sha256(remote_orig_bytes).hexdigest()
        remote_orig_short = f"sha256:{remote_orig_sha[:16]}"

        fetched_path = sys_src / "fetched.json"
        fetched_path.write_text(json.dumps({
            "fetchedAt": "2099-01-01T00:00:00Z",
            "delivery": {
                "prepared_at": "2099-01-01T00:00:01Z",
                "items": [{"name": "AR-design.md", "local": "AR/story.md", "digest": story_short}],
            },
            "items": [{
                "name": "AR-design.md", "label": "正文", "ticket": sys_feat,
                "status": "fetched", "digest": remote_orig_short, "checkedAt": "2099-01-01T00:00:00Z",
            }],
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        adapter_src = REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "adapters" / "scripts"
        with tempfile.TemporaryDirectory(prefix="s32-restore-js-") as atd:
            ad = Path(atd)
            for fn in ("archive.js", "restore.js", "dirs.js"):
                shutil.copy2(adapter_src / fn, ad / fn)
            state_file = ad / "remote-state.json"
            state_file.write_text(json.dumps({"body": remote_orig, "puts": 0, "corrupt_readback": False}, ensure_ascii=False), encoding="utf-8")
            (ad / "mcp.js").write_text(
                "const fs = require('node:fs');\n"
                f"const STATE = {json.dumps(str(state_file))};\n"
                "module.exports = {\n"
                "  REQUIREMENT_URL: 'mock://req', ATTACHMENT_URL: 'mock://att',\n"
                "  async callMcp(_u, op, p) {\n"
                "    const st = JSON.parse(fs.readFileSync(STATE, 'utf8'));\n"
                "    if (op === 'getBody') return (st.corrupt_readback && st.puts >= 2) ? (st.body + '\\nCORRUPT') : st.body;\n"
                "    if (op === 'putBody') { st.body = p.content; st.puts += 1; fs.writeFileSync(STATE, JSON.stringify(st)); return { ok: true }; }\n"
                "    return null;\n"
                "  },\n"
                "};\n",
                encoding="utf-8",
            )
            (self.root / "framework.config.json").write_text(
                json.dumps({"paths": {"features_dir": "doc/features", "extension_dir": "doc/extensions"}}),
                encoding="utf-8",
            )
            node_exe = shutil.which("node")
            self.assertIsNotNone(node_exe)

            def _run_restore() -> subprocess.CompletedProcess:
                return subprocess.run(
                    [node_exe, "-e",
                     f"const {{ restoreOne }} = require({json.dumps(str(ad / 'restore.js'))}); "
                     f"restoreOne({json.dumps(sys_feat)}, 'tok').then(r => console.log(JSON.stringify(r)));",
                     "--", "--project-root", str(self.root)],
                    cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                )

            # 1) 真实 archive.js 覆盖并生成 body_write.backup_sha256 + 公开 cmd_restored(prepare=True)
            arc = subprocess.run(
                [node_exe, "-e",
                 f"const {{ archiveOne }} = require({json.dumps(str(ad / 'archive.js'))}); "
                 f"archiveOne({json.dumps(sys_feat)}, 'tok').then(r => console.log(JSON.stringify(r)));",
                 "--", "--project-root", str(self.root)],
                cwd=str(self.root), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
            )
            self.assertEqual(0, arc.returncode, arc.stdout + arc.stderr)
            rec = publish.publication_record(sys_root, None, None)
            c = json.loads((sys_src / "story-flow.json").read_text(encoding="utf-8"))
            c["archived"] = rec
            (sys_src / "story-flow.json").write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")
            r_now = json.loads(fetched_path.read_text(encoding="utf-8"))
            r_now["items"][0].update(status="same", digest=story_short, checkedAt="2099-02-01T00:00:00Z")
            fetched_path.write_text(json.dumps(r_now, ensure_ascii=False, indent=2), encoding="utf-8")
            prep = publish.cmd_restored(sys_root, prepare=True)
            self.assertTrue(prep["restorable"], prep)
            valid_receipt = json.loads(fetched_path.read_text(encoding="utf-8"))
            backup_rel = valid_receipt["restore"]["local"]
            backup_file = sys_root / Path(*backup_rel.split("/"))
            self.assertEqual(1, json.loads(state_file.read_text(encoding="utf-8"))["puts"])

            # 2) 单点污染 restore.sha256（缺字段/空/非字符串/截短/双前缀/合法但不同全摘要）→ 每次必须非零且 putBody 零新增！
            bad_plans = [
                ("missing_sha256", lambda r: r["restore"].pop("sha256", None)),
                ("empty_sha256", lambda r: r["restore"].__setitem__("sha256", "   ")),
                ("non_str_sha256", lambda r: r["restore"].__setitem__("sha256", 123456)),
                ("short_sha256", lambda r: r["restore"].__setitem__("sha256", remote_orig_short)),
                ("dup_prefix_sha256", lambda r: r["restore"].__setitem__("sha256", f"sha256:sha256:{remote_orig_sha}")),
                ("wrong_full_sha256", lambda r: r["restore"].__setitem__("sha256", "b" * 64)),
            ]
            for label, mutate in bad_plans:
                r_bad = json.loads(json.dumps(valid_receipt))
                mutate(r_bad)
                fetched_path.write_text(json.dumps(r_bad, ensure_ascii=False, indent=2), encoding="utf-8")
                proc = _run_restore()
                self.assertNotEqual(0, proc.returncode, f"{label} 必须失败")
                st_after = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertEqual(1, st_after["puts"], f"{label} 绝不得调用 putBody")
                self.assertEqual(story_bytes.decode("utf-8"), st_after["body"])

            # 远端准备后被改过 → 零写入
            fetched_path.write_text(json.dumps(valid_receipt, ensure_ascii=False, indent=2), encoding="utf-8")
            st_chg = json.loads(state_file.read_text(encoding="utf-8"))
            st_chg["body"] = "# 准备后远端被人改过\n"
            state_file.write_text(json.dumps(st_chg, ensure_ascii=False), encoding="utf-8")
            self.assertNotEqual(0, _run_restore().returncode)
            self.assertEqual(1, json.loads(state_file.read_text(encoding="utf-8"))["puts"])

            # 写后读回不一致 → 非零、记录 failed、保持实际写次数 (+1)
            state_file.write_text(json.dumps({"body": story_bytes.decode("utf-8"), "puts": 1, "corrupt_readback": True}, ensure_ascii=False), encoding="utf-8")
            self.assertNotEqual(0, _run_restore().returncode)
            self.assertEqual(2, json.loads(state_file.read_text(encoding="utf-8"))["puts"])
            self.assertEqual("failed", json.loads(fetched_path.read_text(encoding="utf-8"))["items"][0]["status"])

            # 3) 正向恢复（带 sha256: 前缀 + 大写十六进制 + 首尾空白，核 _norm_sha64 同口径）→ 写 1 次、读回匹配、登记保全、下轮共同底稿命中
            state_file.write_text(json.dumps({"body": story_bytes.decode("utf-8"), "puts": 1, "corrupt_readback": False}, ensure_ascii=False), encoding="utf-8")
            r_upper = json.loads(json.dumps(valid_receipt))
            r_upper["restore"]["sha256"] = f"  sha256:{remote_orig_sha.upper()}  "
            fetched_path.write_text(json.dumps(r_upper, ensure_ascii=False, indent=2), encoding="utf-8")
            ok_proc = _run_restore()
            self.assertEqual(0, ok_proc.returncode, ok_proc.stdout + ok_proc.stderr)
            st_ok = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(2, st_ok["puts"])
            self.assertEqual(remote_orig, st_ok["body"])
            reg_ok = publish.cmd_restored(sys_root, prepare=False)
            self.assertEqual(remote_orig_short, reg_ok["external"])
            c_after = json.loads((sys_src / "story-flow.json").read_text(encoding="utf-8"))
            self.assertEqual(remote_orig_sha, c_after["archived"]["body_backup_sha256"])
            base_ok = update._resolve_base(sys_root, c_after, "AR-design.md", remote_orig_sha, backup_rel, "test")
            self.assertIsNotNone(base_ok)

            # 4) 远端已是原件（skip）→ 零新增 putBody、读回成功
            r_skip = json.loads(json.dumps(valid_receipt))
            r_skip["restore"]["action"] = "skip"
            r_skip["restore"]["external"] = remote_orig_short
            fetched_path.write_text(json.dumps(r_skip, ensure_ascii=False, indent=2), encoding="utf-8")
            skip_proc = _run_restore()
            self.assertEqual(0, skip_proc.returncode, skip_proc.stdout + skip_proc.stderr)
            self.assertEqual(2, json.loads(state_file.read_text(encoding="utf-8"))["puts"], "skip 分支不得新增写入")


class _S35CanonicalReviewPathBase(RegisteredCase):
    """S35：统一系统评审原件规范工程相对落点身份，消除等价分隔符绕过，并补齐首轮/重拉无变化/实质变化全末端实证。"""

    register = StoryIsRegisteredAgainAfterChanges.register
    contract = StoryIsRegisteredAgainAfterChanges.contract

    def _run_story_build(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(self.BUILD), *args, "--feature", FEATURE, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        )

    def _review_check(self) -> dict:
        proc = self._run_story_build("review", "--action", "check")
        rows = [l for l in (proc.stdout or "").splitlines() if l.startswith("{")]
        return json.loads(rows[-1]) if rows else {"rc": proc.returncode, "out": proc.stdout + proc.stderr}

    def _deliver_check(self) -> subprocess.CompletedProcess:
        return self._run_story_build("check", "--deliver", "--json")

    def _import_update(self):
        core = str(DEV_EXT / "base" / "skills" / "story" / "scripts" / "core")
        if core not in sys.path:
            sys.path.insert(0, core)
        from flow import update  # noqa: PLC0415
        return update

    def _setup_h1_h2_local(self, batch: str = "fetch-s35-probe") -> dict:
        update = self._import_update()
        story_bytes = (self.feature_root / "AR" / "story.md").read_bytes()
        story_sha = hashlib.sha256(story_bytes).hexdigest()
        inbox_root = update.review_inbox(self.feature_root)
        inbox_rel = inbox_root.relative_to(self.feature_root).as_posix()
        batch_rel = f"{inbox_rel}/{batch}"
        batch_dir = self.feature_root / Path(*batch_rel.split("/"))
        batch_dir.mkdir(parents=True, exist_ok=True)

        h1_rel = f"{batch_rel}/review-feedback.md"
        h2_rel = f"{batch_rel}/design-review.md"
        in_batch_local_rel = f"{batch_rel}/unregistered-in-batch-local.md"
        indep_local_rel = f"{inbox_rel}/independent-local-note.md"

        h1_bytes = "# 评审回稿 H1\n\n核对支付超时边界。\n".encode("utf-8")
        h2_bytes = "# 合法兄弟 H2\n\n接口字段命名对齐。\n".encode("utf-8")
        in_batch_local_bytes = "# 批内未登记真实本地意见\n\n人工顺手放在批目录的备注。\n".encode("utf-8")
        indep_local_bytes = "# 独立本地意见\n\n本地评审会议纪要。\n".encode("utf-8")

        for rel, body in (
            (h1_rel, h1_bytes),
            (h2_rel, h2_bytes),
            (in_batch_local_rel, in_batch_local_bytes),
            (indep_local_rel, indep_local_bytes),
        ):
            (self.feature_root / Path(*rel.split("/"))).write_bytes(body)

        h1_sha = hashlib.sha256(h1_bytes).hexdigest()
        h2_sha = hashlib.sha256(h2_bytes).hexdigest()
        in_batch_sha = hashlib.sha256(in_batch_local_bytes).hexdigest()
        indep_sha = hashlib.sha256(indep_local_bytes).hexdigest()

        base_h1 = {
            "name": "review-feedback.md", "saved": h1_rel, "origin": "sys/review-feedback.md", "status": "fetched",
            "digest": f"sha256:{h1_sha[:16]}", "sha256": f"sha256:{h1_sha}", "return_id": "RET-S35-H1",
            "base_sha256": f"sha256:{story_sha}", "base_path": "AR/story.md", "base_source": "published",
        }
        base_h2 = {
            "name": "design-review.md", "saved": h2_rel, "origin": "sys/design-review.md", "status": "fetched",
            "digest": f"sha256:{h2_sha[:16]}", "sha256": f"sha256:{h2_sha}", "return_id": "RET-S35-H2",
            "base_sha256": f"sha256:{story_sha}", "base_path": "AR/story.md", "base_source": "published",
        }
        return {
            "story_bytes": story_bytes, "story_sha": story_sha,
            "inbox_rel": inbox_rel, "batch_rel": batch_rel, "batch_dir": batch_dir,
            "h1_rel": h1_rel, "h2_rel": h2_rel,
            "in_batch_local_rel": in_batch_local_rel, "indep_local_rel": indep_local_rel,
            "h1_bytes": h1_bytes, "h2_bytes": h2_bytes,
            "h1_sha": h1_sha, "h2_sha": h2_sha, "in_batch_sha": in_batch_sha, "indep_sha": indep_sha,
            "base_h1": base_h1, "base_h2": base_h2,
        }


class S35CanonicalReviewPathIdentityTests(_S35CanonicalReviewPathBase):
    def test_s35_alias_saved_blocked_from_local_and_before_and_dual_alias_single_identity(self) -> None:
        """对照常规路径 + 总回执 false / 批回执等价分隔符 + 双侧等价分隔符：核 inputs 全集、身份、before 快照与保留项。"""
        update = self._import_update()
        ctx = self._setup_h1_h2_local("fetch-s35-probe")
        alias_double_slash = f"{ctx['batch_rel']}//review-feedback.md"
        alias_dot = f"{ctx['batch_rel']}/./review-feedback.md"

        # 1) 对照：常规落点
        (ctx["batch_dir"] / ".receipt.json").write_text(
            json.dumps({"batch": ctx["batch_rel"], "fetchedAt": "2099-03-01T00:00:00Z",
                        "items": [ctx["base_h1"], ctx["base_h2"]]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (self.src / "fetched.json").write_text(
            json.dumps({"fetchedAt": "2099-03-01T00:00:00Z", "review_out": ctx["batch_rel"],
                        "items": [ctx["base_h1"], ctx["base_h2"]]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        ctrl_entries = update._review_inputs(self.feature_root)
        ctrl_h1 = [e for e in ctrl_entries if e.get("system_item") == "review-feedback.md"]
        self.assertEqual(1, len(ctrl_h1))
        self.assertEqual("fetched", ctrl_h1[0]["status"])
        self.assertFalse(any(e.get("status") == "local" and e.get("path") == ctx["h1_rel"] for e in ctrl_entries))
        ctrl_locals = {e["path"] for e in ctrl_entries if e.get("status") == "local"}
        self.assertEqual({ctx["in_batch_local_rel"], ctx["indep_local_rel"]}, ctrl_locals)

        # 2) 总回执 saved 破损（false / 空串 / 错路径 / 错指独立本地件）+ 批回执等价分隔符 → H1 留系统缺口，绝不以 local 进入 inputs / 身份 / before
        for label, batch_alias, bad_saved in (
            ("double_slash", alias_double_slash, False),
            ("dot_segment", alias_dot, False),
            ("saved_empty", ctx["h1_rel"], ""),
            ("saved_wrong_str", ctx["h1_rel"], f"{ctx['batch_rel']}/nonexistent.md"),
            ("saved_points_to_local_note", ctx["h1_rel"], ctx["indep_local_rel"]),
        ):
            b_h1 = {**ctx["base_h1"], "saved": batch_alias}
            s_h1 = {**ctx["base_h1"], "saved": bad_saved}
            (ctx["batch_dir"] / ".receipt.json").write_text(
                json.dumps({"batch": ctx["batch_rel"], "fetchedAt": "2099-03-01T00:00:00Z",
                            "items": [b_h1, ctx["base_h2"]]}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            (self.src / "fetched.json").write_text(
                json.dumps({"fetchedAt": "2099-03-01T00:00:00Z", "review_out": ctx["batch_rel"],
                            "items": [s_h1, ctx["base_h2"]]}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            entries = update._review_inputs(self.feature_root)
            ids = [update._review_identity(e) for e in entries]
            inp_pub = self.flow("update", "--action", "inputs")
            self.assertEqual("inputs", inp_pub["stage"])
            pub_rows = inp_pub.get("review_inputs") or []

            # H1 仅存系统 missing/unreadable，绝不出现 local 项
            self.assertFalse(any(e.get("status") == "local" and (e.get("path") == ctx["h1_rel"] or e.get("sha256") == ctx["h1_sha"]) for e in entries),
                             f"{label}: H1 混入 local: {entries}")
            self.assertFalse(any(t[0] == "local" and (t[1] == ctx["h1_rel"] or t[2] == ctx["h1_sha"]) for t in ids),
                             f"{label}: 身份出现 local H1: {ids}")
            self.assertFalse(any(e.get("status") == "local" and e.get("path") == ctx["h1_rel"] for e in pub_rows),
                             f"{label}: 公开 inputs 出现 local H1: {pub_rows}")
            h1_sys = next(e for e in entries if e.get("system_item") == "review-feedback.md")
            self.assertIn(h1_sys["status"], ("missing", "unreadable"), h1_sys)
            if bad_saved in (False, ""):
                self.assertIsNone(h1_sys.get("path"))
            else:
                self.assertEqual(bad_saved, h1_sys.get("path"))
            self.assertIsNone(h1_sys.get("sha256"))
            # 合法兄弟、独立本地意见、批内未登记真实本地件与原件字节均保全
            h2_sys = next(e for e in entries if e.get("system_item") == "design-review.md")
            self.assertEqual(("fetched", ctx["h2_sha"]), (h2_sys["status"], h2_sys["sha256"]))
            self.assertEqual({ctx["in_batch_local_rel"], ctx["indep_local_rel"]},
                             {e["path"] for e in entries if e.get("status") == "local"})
            self.assertEqual(ctx["h1_bytes"], (self.feature_root / Path(*ctx["h1_rel"].split("/"))).read_bytes())

        # 验证 prepare 的 before 快照在 summary=false + batch=// 场景中绝不收录 H1，仅收录 H2 与真实本地件
        (ctx["batch_dir"] / ".receipt.json").write_text(
            json.dumps({"batch": ctx["batch_rel"], "fetchedAt": "2099-03-01T00:00:00Z",
                        "items": [{**ctx["base_h1"], "saved": alias_double_slash}, ctx["base_h2"]]},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (self.src / "fetched.json").write_text(
            json.dumps({"fetchedAt": "2099-03-01T00:00:00Z", "review_out": ctx["batch_rel"],
                        "items": [{**ctx["base_h1"], "saved": False}, ctx["base_h2"]]},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        write_gaps(self.src)
        self.assertEqual("accepted", answer(self.flow, "material_scope", "2")["outcome"])
        prep_bad = self.flow("update", "--action", "prepare", "--result", "documents")
        rid_bad = prep_bad["update"]
        before_bad = self.updates / rid_bad / "before"
        self.assertFalse((before_bad / Path(*ctx["h1_rel"].split("/"))).exists(),
                         "坏总回执 + 批回执等价分隔符下，H1 绝不得进入 before 快照")
        self.assertTrue((before_bad / Path(*ctx["h2_rel"].split("/"))).is_file())
        self.assertTrue((before_bad / Path(*ctx["indep_local_rel"].split("/"))).is_file())
        self.assertTrue((before_bad / Path(*ctx["in_batch_local_rel"].split("/"))).is_file())
        rec_bad = json.loads((self.updates / rid_bad / "record.json").read_text(encoding="utf-8"))
        self.assertFalse(any(e.get("status") == "local" and e.get("sha256") == ctx["h1_sha"] for e in rec_bad.get("review_inputs") or []))
        # 关掉这轮以便同工程续测双侧等价落点
        (self.updates / rid_bad / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertTrue(self.register().get("success"))
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))

        # 3) 双侧等价分隔符（总回执与批回执都写 //）→ 同一原件 H1 至多一条可用身份（系统身份），无重复 local 项
        both_h1 = {**ctx["base_h1"], "saved": alias_double_slash}
        (ctx["batch_dir"] / ".receipt.json").write_text(
            json.dumps({"batch": ctx["batch_rel"], "fetchedAt": "2099-03-01T00:00:00Z",
                        "items": [both_h1, ctx["base_h2"]]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (self.src / "fetched.json").write_text(
            json.dumps({"fetchedAt": "2099-03-01T00:00:00Z", "review_out": ctx["batch_rel"],
                        "items": [both_h1, ctx["base_h2"]]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        dual_entries = update._review_inputs(self.feature_root)
        dual_ids = [update._review_identity(e) for e in dual_entries]
        h1_matches = [e for e in dual_entries if e.get("sha256") == ctx["h1_sha"]]
        self.assertEqual(1, len(h1_matches), f"双侧等价落点下同一 H1 至多一条身份：{dual_entries}")
        self.assertEqual(("review-feedback.md", "fetched"), (h1_matches[0].get("system_item"), h1_matches[0].get("status")))
        self.assertEqual(1, sum(1 for t in dual_ids if ctx["h1_sha"] in t), dual_ids)
        self.assertFalse(any(e.get("status") == "local" and e.get("path") == ctx["h1_rel"] for e in dual_entries))
        prep_dual = self.flow("update", "--action", "prepare", "--result", "documents")
        rid_dual = prep_dual["update"]
        before_dual = self.updates / rid_dual / "before"
        self.assertTrue((before_dual / Path(*ctx["h1_rel"].split("/"))).is_file())
        rec_dual = json.loads((self.updates / rid_dual / "record.json").read_text(encoding="utf-8"))
        self.assertEqual(1, sum(1 for e in rec_dual.get("review_inputs") or [] if e.get("sha256") == ctx["h1_sha"]))


class S35FullTerminalChainTests(_S35CanonicalReviewPathBase):
    def test_s35_full_terminal_chain_substantive_change(self) -> None:
        """从已登记基线直接出发：通过真实 import_sources.py 导入新材料形成实质变化 → 历史对象立刻 subject_stale 且不得签发 → 同步重登得新键通过全末端。"""
        d1_key = self.contract()["review_material_key"]
        self.assertTrue(d1_key)
        self.assertEqual(("pass", d1_key), (self._review_check().get("result"), self._review_check().get("material_key")))

        inbox_new = self.feature_root / "inbox" / "补充业务约束-s35.md"
        inbox_new.parent.mkdir(parents=True, exist_ok=True)
        inbox_new.write_text("# 补充业务约束\n\n新增高额风控二次确认阈值。\n", encoding="utf-8")
        cf = self.feature_root / "inbox" / ".classify.json"
        classify = json.loads(cf.read_text(encoding="utf-8")) if cf.is_file() else {}
        classify["补充业务约束-s35.md"] = "RR"
        cf.write_text(json.dumps(classify, ensure_ascii=False), encoding="utf-8")
        imp = _run_py_cli(
            import_sources_cli.main,
            str(DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "import_sources.py"),
            "--feature", FEATURE, "--project-root", str(self.root),
        )
        self.assertEqual(0, imp.returncode, imp.stdout + imp.stderr)
        self.flow("round")
        rid3_mat = self.flow("update", "--action", "prepare", "--result", "materials")["update"]
        (self.updates / rid3_mat / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))

        self.assertEqual("subject_stale", self._review_check().get("result"))
        st_stale = self.flow("status")
        self.assertEqual(("register_story", "needs_sync"), (st_stale.get("next"), st_stale.get("state")), st_stale)
        self.assertNotEqual(0, self._deliver_check().returncode)
        rid3_doc = self.flow("update", "--action", "prepare", "--result", "documents")["update"]
        (self.updates / rid3_doc / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertFalse(self.flow("update", "--action", "close").get("success", True),
                         "实质材料变化后未按新对象重登不得直接收口")

        story_path = self.feature_root / "AR" / "story.md"
        st_txt = story_path.read_text(encoding="utf-8")
        idx = st_txt.find("\n| ", st_txt.find("材料清单"))
        if idx != -1:
            eol_after_rule = st_txt.find("\n", st_txt.find("\n", idx + 1) + 1)
            row = "\n| 补充约束 [补充业务约束-s35.md](../inbox/补充业务约束-s35.md) | [补充业务约束-s35.md](../inbox/补充业务约束-s35.md) | 高额风控二次确认阈值。 |"
            story_path.write_text(st_txt[:eol_after_rule] + row + st_txt[eol_after_rule:], encoding="utf-8")
        self.assertTrue(self.register().get("success"), self.outputs[-1])
        d3_key = json.loads((self.updates / rid3_doc / "record.json").read_text(encoding="utf-8"))["registered_material_key"]
        self.assertNotEqual(d1_key, d3_key, "实质变化后必须形成全新的当前审查对象")
        self.assertEqual("closed", self.flow("update", "--action", "close").get("status"))
        self.assertEqual(("pass", d3_key), (self._review_check().get("result"), self._review_check().get("material_key")))
        self.assertEqual("run_delivery_gate", self.flow("status").get("next"))
        self.assertEqual(0, self._deliver_check().returncode)


class SharedRegisteredStoryMultiCuTests(RegisteredCase):
    """2.0.9 S08：同一已登记 AR/story.md 供同一蓝图下两个真实闭环 CU 消费时的状态分流。

    - 场景 A（共享 AR/story.md 字节未变，仅 cu-a 变动）：`story_flow.py update --action status`
      仅把 cu-a 列入 `stale_units` 并给出接手动作；cu-b 保持 `fresh`、不进 `stale_units`、可继续复用。
    - 场景 B（经更新修改共享 AR/story.md 字节）：cu-b 保留历史 `closure: "closed"`、不被强制抹掉或重开，
      同时因共享绑定原件字节已变被原生判为 `stale`（当前不可沿用，列入 `stale_units`）。
    """

    @staticmethod
    def _author_cu(root: Path, unit_dir: Path, fid: str) -> None:
        import test_blueprint_case_closure as bcc  # noqa: PLC0415

        cu_bytes = (unit_dir / "change-unit.yaml").read_bytes()
        cu = yaml.safe_load(cu_bytes)
        impl = f"planned:{bcc.EXPLORED[0]}#HomeRepository.refreshBalance"
        test = "planned:02-Feature/WalletMain/src/test/HomeRepository.test.ets#refreshBalance"
        contracts = yaml.safe_load((unit_dir / "contracts.yaml").read_text(encoding="utf-8"))
        contracts["change_unit"] = {
            "change_unit_ref": {
                "artifact": "change-unit@1",
                "component_id": cu["component_id"],
                "blueprint_id": cu["blueprint_id"],
                "change_unit_id": cu["change_unit_id"],
                "revision": cu["revision"],
                "artifact_sha256": "sha256:" + hashlib.sha256(cu_bytes).hexdigest(),
            },
            "predicate_mappings": [
                {"predicate_id": x["predicate_id"], "implementation_refs": [impl], "test_refs": [test]}
                for x in cu.get("target_predicates") or []
            ],
            "provide_mappings": [
                {"provide_id": x["provide_id"], "implementation_refs": [impl], "test_refs": [test]}
                for x in cu.get("provides") or []
            ],
            "design_ref_mappings": [
                {"design_ref": ref, "implementation_refs": [impl], "verification_refs": [test]}
                for ref in cu["design_refs"]
            ],
        }
        (unit_dir / "contracts.yaml").write_text(
            yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False), encoding="utf-8",
        )

    @staticmethod
    def _write_facts(root: Path, unit_dir: Path, fid: str, phase: str) -> None:
        import test_blueprint_case_closure as bcc  # noqa: PLC0415

        fp = subprocess.run(
            ["node", "--input-type=module", "-e", bcc.FINGERPRINT, str(root), str(unit_dir / "execution-scope.json")],
            capture_output=True, text=True, encoding="utf-8", timeout=300,
        )
        assert fp.returncode == 0, fp.stderr
        rows = "".join(f"| {r} | 读过 {r.rsplit('/', 1)[-1]} 的现有结构 | 刷新入口按它落 |\n" for r in bcc.EXPLORED)
        (unit_dir / "context").mkdir(exist_ok=True)
        (unit_dir / "context" / "facts.md").write_text(
            f'---\nschema_version: "1.1"\nfeature: "{fid}"\nphase: "{phase}"\nestablished_by: "spec"\n'
            f'frozen_scope_fingerprint: "{fp.stdout.strip()}"\nready_to_produce: true\nhas_blocker_coverage_risk: false\n'
            'key_inputs_read:\n  - "paths.module_catalog — 已读"\n  - "doc/extensions/devops/base/hooks/plan/author.md — 已读"\n'
            '  - "build-profile.json5 — 已读"\n  - "module.json5 — 已读"\nsource_code_paths:\n'
            + "".join(f"  - {r}\n" for r in bcc.EXPLORED)
            + 'exploration_mode: "sequential"\nchange_intent: "feature"\nestimated_loc_delta: 20\ntouches_layers: ["02-Feature"]\n'
            'adds_new_exports: false\nsingle_function_scope: true\ndecisions_unlocked:\n  - "HomeRepository.refreshBalance 承接返回首页刷新"\n'
            'subagents_used: ""\nsearches_performed_estimate: 12\nfiles_inspected_count: 12\n---\n\n## Code Facts\n\n'
            '| 路径 | 发现的事实 | 对本阶段产出的影响 |\n|------|-----------|------------------|\n' + rows,
            encoding="utf-8",
        )

    def _close_cu_plan(self, unit_name: str, fid: str, story_rel: str) -> Path:
        import test_blueprint_case_closure as bcc  # noqa: PLC0415

        unit_dir = self.feature_root / unit_name
        for phase in ("spec", "plan"):
            prep = bcc.native_cli(
                self.root, "scripts/prepare-blueprint-design.ts",
                "--feature", fid, "--phase", phase,
                "--project-root", str(self.root), "--framework-root", str(self.root / "framework"),
            )
            self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
        self._author_cu(self.root, unit_dir, fid)
        init_script = (
            "import * as fs from 'node:fs'; import * as path from 'node:path'; import { pathToFileURL } from 'node:url';\n"
            "const [root, accessJs, fid, storyRel] = process.argv.slice(1);\n"
            "const { loadNative } = await import(pathToFileURL(accessJs).href);\n"
            "const native = loadNative(root);\n"
            "const cfg = native.module('config.ts').loadFrameworkConfig(native.root);\n"
            "const featuresDirRel = (cfg.paths?.features_dir ?? 'doc/features').replace(/\\\\/g, '/');\n"
            "const reqText = fs.readFileSync(path.join(native.root, storyRel), 'utf8').replace(/^\\uFEFF/, '').trim();\n"
            "native.module('scripts/utils/goal-preflight.ts').initializeFidelityRouting({\n"
            "  projectRoot: native.root, frameworkRoot: native.frameworkRoot, feature: fid,\n"
            "  requirement: reqText, featuresDirRel, executionIdentity: `phase:${fid}:spec`,\n"
            "  adapter: cfg.agent_adapter, profileDir: native.module('profile-loader.ts').loadResolvedProfile(native.root, cfg).profileDir,\n"
            "  requirementProvenance: 'explicit_cli', requirementSourceFiles: [storyRel],\n"
            "});\n"
        )
        init_f = subprocess.run(
            ["node", "--input-type=module", "-e", init_script, str(self.root), str(design_kit.ACCESS), fid, story_rel],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, init_f.returncode, init_f.stdout + init_f.stderr)
        scope = bcc.native_cli(
            self.root, "scripts/goal-mode-entry.ts",
            "--project-root", str(self.root), "--framework-root", str(self.root / "framework"),
            "--feature", fid, "--prepare-scope", "--completion-target", "request",
            "--requested-results", "spec.md",
            "--requested-results", f"完成 {unit_name} 的 Plan",
            "--requested-phases", "spec,plan",
            "--requirement-file", story_rel,
        )
        self.assertEqual(0, scope.returncode, scope.stdout + scope.stderr)
        fr = subprocess.run(
            ["node", "--input-type=module", "-e", bcc.FREEZE, str(self.root), fid],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, fr.returncode, fr.stderr)

        (unit_dir / "spec").mkdir(parents=True, exist_ok=True)
        (unit_dir / "spec" / "spec.md").write_text(
            f"# {unit_name} Spec\n\n"
            "## 0. 术语映射表\n\n"
            "| 原始术语 | 权威模块 | 所属层 | 置信度 | 易混项 | 用户确认 |\n"
            "|---|---|---|---|---|---|\n\n"
            "## 1. 功能概述\n\n"
            f"绑定共享已登记 Story：{story_rel}。\n\n"
            "## Scope 声明\n\n"
            "### Scope 结构化字段\n\n"
            "```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\nrationale: 仅在 WalletMain 内部实现。\n```\n\n"
            "### Visual Handoff\n\n"
            "```yaml\nui_change: none\n```\n\n"
            "## 2. 目标用户与使用场景\n\n"
            "| 场景编号 | 场景名称 | 场景描述 | 前置条件 |\n"
            "|---|---|---|---|\n"
            "| S1 | 返回首页 | 用户返回首页查看最新余额 | 首页可见 |\n\n"
            "## 3. 功能清单\n\n"
            "| 编号 | 功能名称 | 优先级 | 描述 | 关联场景 |\n"
            "|---|---|---|---|---|\n"
            f"| F1 | {unit_name} | P0 | 承接共享 Story 对应能力。 | S1 |\n\n"
            "## 4. 页面/界面描述\n\n沿用首页既有布局。\n\n"
            "## 5. 业务流程图\n\n"
            "```mermaid\nflowchart TD\n  开始 --> 完成\n```\n\n"
            "## 6. 异常/边界场景处理\n\n网络异常时保留原有展示。\n\n"
            "## 7. 非功能性需求\n\n刷新不阻塞首帧渲染。\n\n"
            "## 8. 验收标准\n\n"
            "- [ ] **AC-1** (F1): 返回首页时余额刷新。\n",
            encoding="utf-8",
        )
        self._write_facts(self.root, unit_dir, fid, "spec")
        for phase in ("spec", "plan"):
            extra_args = ("--requirement-file", story_rel) if phase == "spec" else ()
            harness = bcc.native_cli(
                self.root, "harness-runner.ts", "--project-root", str(self.root),
                "--phase", phase, "--feature", fid, *extra_args,
            )
            summary_path = unit_dir / phase / "reports" / "summary.json"
            self.assertTrue(summary_path.is_file(), f"{phase} harness rc={harness.returncode}\nSTDOUT:\n{harness.stdout[-2000:]}\nSTDERR:\n{harness.stderr[-1500:]}")
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertTrue(summary.get("verifier_request"), harness.stdout[-2000:])
            req = json.loads((self.root / summary["verifier_request"]).read_text(encoding="utf-8"))
            prompt = (self.root / req["prompt_path"]).read_text(encoding="utf-8")
            (self.root / summary["verifier_report"]).write_text(
                bcc.APlanClosesThroughTheNativeRequest.stand_in(prompt, req["subject_id"], phase=phase),
                encoding="utf-8",
            )
            rec = bcc.native_cli(
                self.root, "scripts/check-receipt.ts", "--project-root", str(self.root), "--feature", fid, "--phase", phase,
            )
            self.assertEqual(0, rec.returncode, rec.stdout[-1500:] + rec.stderr[-600:])
            after = json.loads(summary_path.read_text(encoding="utf-8"))
            self.assertEqual(("closed", "PASS"), (after.get("closure_status"), after.get("verdict")), after)
        return unit_dir

    def test_s08_shared_registered_story_across_two_closed_cus_splits_stale_from_fresh(self) -> None:
        """双 CU 共享已登记 AR/story.md：仅 cu-a 变更保 Story 字节时仅 cu-a 进 stale_units、cu-b 保持 fresh；共享 AR/story.md 经更新改字节后 cu-b 保留 closed 且判当前不可沿用。"""
        import test_blueprint_case_closure as bcc  # noqa: PLC0415
        import test_knowledge_task as kt  # noqa: PLC0415
        from ext_workspace import copy_host_entries  # noqa: PLC0415

        bcc.private_harness_state(self.root)
        copy_host_entries(REPO_ROOT / "demo", self.root)
        shutil.copytree(DEV_EXT / "base", self.root / "doc" / "extensions" / "devops" / "base", dirs_exist_ok=True)
        shutil.copy2(DEV_EXT / "manifest.yaml", self.root / "doc" / "extensions" / "devops" / "manifest.yaml")
        shutil.copy2(REPO_ROOT / "demo" / "doc" / "extensions" / "manifest.yaml", self.root / "doc" / "extensions" / "manifest.yaml")
        for rel in bcc.EXPLORED:
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / "demo" / rel, self.root / rel)
        (self.root / "framework.local.json").write_text(
            json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8",
        )

        # 补充面向两 CU 各自承诺的共享已登记 Story 章节并重新走过原生登记
        story_path = self.feature_root / "AR" / "story.md"
        story_text = story_path.read_text(encoding="utf-8")
        updated_story, n_sub = re.subn(
            r"(?m)^## (?:\d+\.\s*)?异常与恢复\b",
            "- 余额刷新承诺（cu-a）：首页可见时触发余额刷新，展示最新余额。\n"
            "- 运行态观测承诺（cu-b）：保持运行态通道与既有展示布局稳定。\n\n\\g<0>",
            story_text,
            count=1,
        )
        self.assertEqual(1, n_sub, "AR/story.md 中未找到异常与恢复章")
        story_path.write_text(updated_story, encoding="utf-8")
        self.assertTrue(StoryIsRegisteredAgainAfterChanges.register(self).get("success"), self.outputs[-1])
        story_rel = f"doc/features/{FEATURE}/AR/story.md"
        story_sha = hashlib.sha256(story_path.read_bytes()).hexdigest()

        # 读取同一蓝图 ref，经原生 accept-candidates 接受两个真实 CU：cu-a (balance-refresh) 与 cu-b (balance-runtime)
        access_js = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
        bp_proc = subprocess.run(
            ["node", str(access_js), "--project-root", str(self.root),
             "--action", "blueprint", "--blueprint", FEATURE, "--purpose", "draft", "--summary"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=120,
        )
        bp_ref = json.loads(bp_proc.stdout)["blueprint_ref"]

        tpl_yaml = (kt.FIXTURE / "doc" / "features" / kt.BLUEPRINT / "balance-refresh" / "change-unit.yaml").read_text(encoding="utf-8")
        cu_a_doc = yaml.safe_load(tpl_yaml.replace(kt.BLUEPRINT, FEATURE))
        cu_a_doc["component_id"] = bp_ref["component_id"]
        for ref_obj in [cu_a_doc.get("component_blueprint_ref"), *(cu_a_doc.get("design_refs") or []),
                        *(t.get("design_ref") for t in cu_a_doc.get("touches") or [])]:
            if isinstance(ref_obj, dict):
                ref_obj["blueprint_id"] = FEATURE
                ref_obj["component_id"] = bp_ref["component_id"]
                ref_obj["revision"] = bp_ref["revision"]
                ref_obj["source_fingerprint"] = bp_ref["source_fingerprint"]
                ref_obj["artifact_sha256"] = bp_ref["artifact_sha256"]
        cu_a_doc["provenance"]["source_ref"] = f"doc/features/{FEATURE}/blueprint/component-blueprint.yaml#blueprint:{FEATURE}"

        cu_b_doc = json.loads(json.dumps(cu_a_doc, default=lambda v: v.isoformat()))
        cu_b_doc["change_unit_id"] = "balance-runtime"
        cu_b_doc["priority"] = 2
        cu_b_doc["purpose"] = "Keep runtime observation path stable."
        cu_b_doc["provides"] = [{"provide_id": "balance-runtime-behavior", "description": "Runtime stability."}]
        cu_b_doc["target_predicates"] = [{
            "predicate_id": "balance-runtime-observed",
            "role": "behavior",
            "description": "Runtime path stays stable.",
            "provide_ids": ["balance-runtime-behavior"],
            "verification_refs": ["AC-001"],
        }]
        cu_b_doc["design_refs"] = [
            *cu_b_doc["design_refs"],
            {**bp_ref, "target": {"kind": "view", "id": "runtime"}},
        ]

        candidates_path = self.feature_root / "blueprint" / "change-unit-candidates.json"
        candidates_path.write_text(json.dumps([
            {"providerId": cu_a_doc["provenance"]["extraction_method"], "artifact": cu_a_doc},
            {"providerId": cu_b_doc["provenance"]["extraction_method"], "artifact": cu_b_doc},
        ], ensure_ascii=False, default=lambda v: v.isoformat()), encoding="utf-8")
        acc = bcc.native_cli(
            self.root, "scripts/check-change-unit.ts",
            "--project-root", str(self.root), "--blueprint", FEATURE,
            "--accept-candidates", candidates_path.relative_to(self.root).as_posix(), "--json",
        )
        self.assertEqual(0, acc.returncode, acc.stdout[-1500:] + acc.stderr[-800:])
        design_kit.render_projection(self.root, FEATURE, design_kit.ACCESS)

        cu_a_id = kt.cu_id(FEATURE, "balance-refresh")
        cu_b_id = kt.cu_id(FEATURE, "balance-runtime")
        cu_a_dir = self._close_cu_plan("balance-refresh", cu_a_id, story_rel)
        cu_b_dir = self._close_cu_plan("balance-runtime", cu_b_id, story_rel)

        # 确认两 CU 证据清单均绑定同一登记版 AR/story.md，且基线状态全 fresh、无 stale_units
        for cu_dir in (cu_a_dir, cu_b_dir):
            ev_man = json.loads((cu_dir / "spec" / "reports" / "phase-evidence-manifest.json").read_text(encoding="utf-8"))
            story_entries = [e for e in ev_man["inputs"] if e["path"] == story_rel]
            self.assertEqual(1, len(story_entries), ev_man["inputs"])
            self.assertEqual(story_sha, story_entries[0]["sha256"])

        base_status = self.update("--action", "status")
        self.assertEqual([], base_status["stale_units"], base_status)
        self.assertEqual({"balance-refresh", "balance-runtime"}, {u["change_unit_id"] for u in base_status["units"]})
        for u in base_status["units"]:
            self.assertTrue(u["disposition"]["completion_eligible"], u)
            self.assertEqual([("spec", "closed", "fresh", True), ("plan", "closed", "fresh", True)],
                             [(p["phase"], p["closure"], p["evidence"], p["current"]) for p in u["phases"]])

        # 场景 A：保持共享 AR/story.md 字节不变，仅修改 cu-a 的阶段工件 contracts.yaml 承诺映射
        cu_a_contracts = cu_a_dir / "contracts.yaml"
        orig_cu_a_contracts = cu_a_contracts.read_bytes()
        cu_a_contracts.write_text(
            orig_cu_a_contracts.decode("utf-8").replace("HomeRepository.refreshBalance", "HomeRepository.refreshBalanceV2"),
            encoding="utf-8",
        )
        self.assertEqual(story_sha, hashlib.sha256(story_path.read_bytes()).hexdigest())

        core = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
        sys.path.insert(0, str(core))
        try:
            from flow.update import stale_text  # noqa: PLC0415
        finally:
            sys.path.remove(str(core))

        st_a = self.update("--action", "status")
        self.assertEqual(["balance-refresh"], [s["change_unit_id"] for s in st_a["stale_units"]], st_a["stale_units"])
        [stale_a] = st_a["stale_units"]
        self.assertEqual("plan", stale_a["from"])
        self.assertEqual("stale", stale_a["phases"][0]["evidence"])
        self.assertTrue(stale_a["phases"][0]["blocking"], stale_a)
        a_msg = stale_text(st_a["stale_units"])
        self.assertIn("balance-refresh", a_msg)
        self.assertIn("接手", a_msg)

        unit_b_a = next(u for u in st_a["units"] if u["change_unit_id"] == "balance-runtime")
        self.assertEqual([("spec", "closed", "fresh", True), ("plan", "closed", "fresh", True)],
                         [(p["phase"], p["closure"], p["evidence"], p["current"]) for p in unit_b_a["phases"]])
        self.assertTrue(unit_b_a["disposition"]["completion_eligible"], unit_b_a)

        # 还原 cu-a 工件回到全 fresh，单独检验场景 B 的共享 AR/story.md 变更传导
        cu_a_contracts.write_bytes(orig_cu_a_contracts)
        self.assertEqual([], self.update("--action", "status")["stale_units"])

        # 场景 B：经 update 修改共享 AR/story.md（仅调整 cu-a 业务承诺段落），并重登收口
        prep = self.update("--action", "prepare", "--result", "documents")
        rid = prep["update"]
        story_b_text = story_path.read_text(encoding="utf-8")
        self.assertIn("首页可见时触发余额刷新，展示最新余额。", story_b_text)
        story_path.write_text(
            story_b_text.replace(
                "首页可见时触发余额刷新，展示最新余额。",
                "首页可见且距上次成功超过 5 分钟时触发余额刷新。",
            ),
            encoding="utf-8",
        )
        self.assertNotEqual(story_sha, hashlib.sha256(story_path.read_bytes()).hexdigest())
        (self.updates / rid / "update-notes.md").write_text(NOTES, encoding="utf-8")
        self.assertTrue(StoryIsRegisteredAgainAfterChanges.register(self).get("success"), self.outputs[-1])
        closed_out = self.update("--action", "close")
        self.assertEqual("closed", closed_out.get("status"), closed_out)
        self.assertIn("不沿用旧 Plan", closed_out.get("action", ""))

        st_b = self.update("--action", "status")
        unit_b_b = next(u for u in st_b["units"] if u["change_unit_id"] == "balance-runtime")
        # cu-b 保留历史 closure: "closed"（磁盘 summary 与 status 投影均不被强制抹掉或重开）
        for ph in ("spec", "plan"):
            cu_b_summary = json.loads((cu_b_dir / ph / "reports" / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual("closed", cu_b_summary["closure_status"])
        spec_b = next(p for p in unit_b_b["phases"] if p["phase"] == "spec")
        self.assertEqual(("closed", "stale", False), (spec_b["closure"], spec_b["evidence"], spec_b["current"]))
        self.assertFalse(unit_b_b["disposition"]["completion_eligible"])

        stale_b = next((s for s in st_b["stale_units"] if s["change_unit_id"] == "balance-runtime"), None)
        self.assertIsNotNone(stale_b, st_b["stale_units"])
        self.assertEqual("spec", stale_b["from"])
        self.assertEqual(("closed", "stale"), (stale_b["phases"][0]["closure"], stale_b["phases"][0]["evidence"]))
        b_msg = stale_text(st_b["stale_units"])
        self.assertIn("balance-runtime", b_msg)
        self.assertIn("不沿用旧 Plan", b_msg)



