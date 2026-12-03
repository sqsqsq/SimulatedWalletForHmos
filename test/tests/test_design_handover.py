"""需求交给设计：材料确认后直接进原生 component-design，蓝图与需求同根，需求条目引 `sources/` 的材料版本。

这一份锁：材料确认之后路由按原生蓝图派生位置，没有交接命令、不写契约；`import_sources.py --scope` 按材料索引
补齐需求条目的来源——系统来源另写原生物化信封并过原生检查，本地来源不落 provider 文件，引了没登记的文件拒绝且不写盘；
蓝图的需求条目采用了本需求的材料版本才进成文；设计开始之后材料再变只登记进本轮，设计开始之前照常开新轮；
旧 schema 的契约明确拒绝；同一时点只取一份材料事实；成文登记跑真的检查器。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ext_workspace import DEV_EXT, REPO_ROOT
import design_kit
import shared_state
from flow_steps import answer, ensure_framework, write_gaps

STORY_SCRIPTS = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
FLOW = STORY_SCRIPTS / "story_flow.py"
IMPORT = STORY_SCRIPTS / "import_sources.py"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"

sys.path.insert(0, str(STORY_SCRIPTS))
from flow.decisions import cmd_decide  # noqa: E402
from flow.inputs import MATERIAL_REQUEST_KEYS  # noqa: E402
from flow.lifecycle import cmd_status  # noqa: E402
from materials import importer, registry  # noqa: E402

FEATURE = "AR90001"
#: 原件按它在收件箱里的位置引用图（RR/prd.md → assets/flow.svg）；导入后阅读稿改指图的版本位置
PRD = "# 产品需求\n\n## 背景\n\n签约流程见下图：\n\n![签约流程](../assets/flow.svg)\n"
AUTHORITY = {"owner": "需求负责人", "formality": "formal_requirement"}


class HandoverCase(unittest.TestCase):
    """一份接入 demo Framework 的新工程，跑真脚本走到「材料已确认」，再各自测交给设计。"""

    feature = FEATURE

    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lay_out(Path(self._tmp.name))
        #: 还停在默认材料、没有别的改动：第一次 ready() 可以从共享的「范围已定」前态起手
        self._pristine = True

    def lay_out(self, root: Path) -> None:
        """接入 demo Framework 的新工程，默认三份材料经真实导入器导成材料版本。"""
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        ensure_framework(self.root)
        self.feature_root = self.root / "doc" / "features" / self.feature
        (self.feature_root / "AR").mkdir(parents=True)
        self.src = self.feature_root / "AR" / "story-src"
        self.seed({"RR/prd.md": (PRD, "RR"), "assets/flow.svg": ("<svg xmlns='http://www.w3.org/2000/svg'/>\n", "UX"),
                   "SR/design.md": ("# 系统设计\n\n分工。\n", "SR")})

    def seed(self, files: dict[str, tuple[str, str]], receipt: dict | None = None) -> None:
        """经真实导入器导成材料版本，各来源最新版本的原件路径存成属性。给了 `receipt` 时这批件是一次系统取材。"""
        self._pristine = False
        inbox = self.feature_root / "inbox"
        batch = inbox / "fetch-1" if receipt else inbox
        classify = {}
        for rel, (text, cls) in files.items():
            (batch / rel).parent.mkdir(parents=True, exist_ok=True)
            (batch / rel).write_text(text, encoding="utf-8")
            classify[rel] = cls
        if receipt:
            (batch / ".receipt.json").write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
        else:
            (inbox / ".classify.json").write_text(json.dumps(classify), encoding="utf-8")
        importer.cmd_import(self.feature_root, self.root)
        self.note_latest()

    def note_latest(self) -> None:
        latest = {s["source_id"]: s["versions"][-1]["original"]["path"] for s in registry.read(self.feature_root)["sources"]}
        self.prd_rel = latest.get("local:RR/prd.md")
        self.flow_rel = latest.get("local:assets/flow.svg")

    # -- 驱动 ---------------------------------------------------------------

    def flow(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(FLOW), *args, "--feature", self.feature, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, cwd=str(REPO_ROOT))

    def ok(self, *args: str) -> dict:
        proc = self.flow(*args)
        self.assertEqual(0, proc.returncode, f"{args} 失败：{proc.stdout}\n{proc.stderr}")
        return json.loads(proc.stdout[proc.stdout.index("{"):])

    def contract(self) -> dict:
        return json.loads((self.src / "story-flow.json").read_text(encoding="utf-8"))

    def write_analysis(self) -> None:
        self.src.mkdir(parents=True, exist_ok=True)
        (self.src / ".positioning.json").write_text(json.dumps(
            {"scope_source": "user_stated", "scope_text": "本 AR 承载自动充值签约与管理", "sr_related_ars": []},
            ensure_ascii=False), encoding="utf-8")

    def ready(self) -> None:
        """S1–S3 走完、材料确认：停在「交给设计」。

        默认材料上、没有别的改动时，这一段同一组输入只真实跑一次（共享），本例换成那份结果；改过材料或已走过的照常真跑。"""
        if self._pristine:
            self._pristine = False
            key = shared_state.digest(*shared_state.COMMON, Path(__file__), shared_state.framework_version(), self.feature)
            base = shared_state.shared_tree("handover-ready", key, self._walk_default)
            for child in self.root.iterdir():
                if child.name != "framework":
                    shutil.rmtree(child) if child.is_dir() else child.unlink()
            shared_state.copy_tree(base, self.root)
            self.note_latest()
            return
        self.walk()

    def _walk_default(self, base: Path) -> None:
        saved = (self.root, self.feature_root, self.src)
        try:
            self.lay_out(base)
            self.walk()
        finally:
            self.root, self.feature_root, self.src = saved

    def walk(self) -> None:
        self.ok("init")
        self.ok("round")
        write_gaps(self.src)
        answer(self.ok, "material_scope", "2")
        self.write_analysis()
        self.ok("round")

    def answers_rel(self) -> str:
        """人工答复的最新版本里给人读的那份。"""
        answers = next(s for s in registry.read(self.feature_root)["sources"] if s["kind"] == "answer")
        return answers["versions"][-1]["readable"]["path"]

    def scope(self, items: list[dict], *extra: str) -> subprocess.CompletedProcess:
        path = self.root / "scope-items.json"
        path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(IMPORT), "--feature", self.feature, "--project-root", str(self.root), "--scope", str(path), *extra],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)

    def scoped(self, items: list[dict], *extra: str) -> dict:
        proc = self.scope(items, *extra)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def tree(self) -> dict[str, bytes]:
        features = self.root / "doc" / "features"
        return {p.relative_to(features).as_posix(): p.read_bytes() for p in features.rglob("*") if p.is_file()}


def item(source: str, item_id: str = "request-main", kind: str = "requirement") -> dict:
    return {"item_id": item_id, "kind": kind, "source": source, "authority": AUTHORITY}


class MaterialConfirmedGoesStraightToDesign(HandoverCase):
    """材料确认，下一步就是原生 component-design：没有交接命令，契约里不记设计关联与输入。"""

    def test_status_points_at_component_design_and_writes_nothing(self) -> None:
        self.ready()
        before = self.tree()
        status = self.ok("status")
        self.assertEqual(("waiting_for_design", "design_blueprint"), (status["state"], status["next"]))
        self.assertEqual({"blueprint_id": FEATURE, "exists": False}, status["blueprint"])
        for needle in ("component-design", f"`{FEATURE}/blueprint/`", "import_sources.py --scope"):
            self.assertIn(needle, status["action"])
        contract = self.contract()
        self.assertEqual("gathering", contract["status"])
        self.assertFalse({"input", "design_binding"} & set(contract), "契约又记了设计关联或输入")
        self.assertEqual(before, self.tree(), "status 是只读查询，却写了需求目录")

    def test_the_retired_commands_are_gone(self) -> None:
        self.ready()
        for mode in ("bind-design", "complete", "reopen"):
            with self.subTest(mode=mode):
                proc = self.flow(mode)
                self.assertEqual(2, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn("invalid choice", proc.stderr)

    def test_an_old_contract_is_refused_with_its_schema(self) -> None:
        """旧版本的契约不迁移：明确说是哪一版、当前是哪一版。"""
        self.ready()
        old = {**self.contract(), "schema": 5, "status": "complete"}
        (self.src / "story-flow.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        before = (self.src / "story-flow.json").read_bytes()
        proc = self.flow("status")
        self.assertEqual(1, proc.returncode)
        error = json.loads(proc.stdout[proc.stdout.index("{"):])["error"]
        self.assertIn("schema 5", error)
        self.assertIn("当前 7", error)
        self.assertIn("不接续", error)
        self.assertEqual(before, (self.src / "story-flow.json").read_bytes(),
                         "旧现场被自动迁移或改写了字节")


class DesignQuestionsAreBoundToWhatWasAsked(HandoverCase):
    """设计后必要问答：一次集中 ask、内容身份绑定、错绑拒绝；原话只作证据，部分答复只续问未答部分。"""

    def setUp(self) -> None:
        super().setUp()
        self.ready()
        # 只证明设计已开始（同根蓝图在盘上）；本组不核蓝图内容
        (self.feature_root / "blueprint").mkdir(parents=True, exist_ok=True)
        (self.feature_root / "blueprint" / "component-blueprint.yaml").write_text(
            "component_id: wallet-main\n", encoding="utf-8")

    def item(self, item_id: str, question: str, options: list[str] | None = None,
             recommend: str = "", **extra) -> dict:
        return {"item_id": item_id, "question": question,
                "options": options if options is not None else [],
                "recommend": recommend, "reason": "阻断当前切片，当前用户有权决定",
                "source_ref": f"doc/features/{self.feature}/AR/story.md", **extra}

    def questions(self, *items: dict, name: str = "questions.json") -> Path:
        path = self.root / name
        path.write_text(json.dumps({"items": list(items)}, ensure_ascii=False), encoding="utf-8")
        return path

    def ask(self, *items: dict) -> dict:
        path = self.questions(*items)
        out = self.ok("status", "--questions-file", str(path))
        self.assertEqual("await_questions", out["next"], out)
        return out["ask"]

    def test_two_questions_share_one_ask_and_one_display_block(self) -> None:
        """两个符合条件的问题用同一个 ask、同一个展示块；第三方待定的那项仍留在待答集合。"""
        gates_before = [g["gate"] for g in self.contract()["rounds"][-1]["gates"]]
        ask = self.ask(
            self.item("Q1", "失败后是否允许自动重试？", ["允许再试一次", "保持待定"], "允许再试一次"),
            self.item("Q2", "宽限期多长？", ["24 小时", "48 小时"]))
        self.assertEqual(["Q1", "Q2"], ask["pending"])
        self.assertEqual([], ask["answered"])
        self.assertEqual("Q1", ask["items"][0]["item_id"])
        block = ask["block"]
        self.assertIn("【Q1】失败后是否允许自动重试？", block)
        self.assertIn("【Q2】宽限期多长？", block)
        self.assertIn("建议：允许再试一次", block)
        # 出处留在结构字段与导出，不贴进给人的展示块
        self.assertNotIn("出处", block, "展示块又贴了内部出处")
        self.assertNotIn(f"doc/features/{self.feature}", block, "展示块里出现了机器路径")
        self.assertEqual(f"doc/features/{self.feature}/AR/story.md", ask["items"][1]["source_ref"],
                         "出处没有留在结构字段里")
        self.assertEqual(gates_before, [g["gate"] for g in self.contract()["rounds"][-1]["gates"]],
                         "设计问答写进了 material 关卡记录")
        self.assertNotIn("gates", json.dumps(ask, ensure_ascii=False), "问法把 gate 状态带进了展示")
        self.assertEqual([], self.contract()["rounds"][-1].get("answers") or [],
                         "只生成问法就写了答复")

    def test_the_same_question_file_is_idempotent(self) -> None:
        first = self.ask(self.item("Q1", "要不要重试？", ["要", "不要"]))
        second = self.ask(self.item("Q1", "要不要重试？", ["要", "不要"]))
        self.assertEqual(first["ask_id"], second["ask_id"], "同一问法重跑换了身份")
        self.assertEqual([], second.get("replaced_unanswered") or [])

    def test_an_invalid_question_file_writes_nothing(self) -> None:
        """缺必需字段 / 建议不在候选里：一次报全，不生成问法。"""
        bad = self.questions({"item_id": "Q1", "question": "要不要重试？", "options": ["要"], "recommend": "不要"})
        (self.src / ".ask.json").unlink(missing_ok=True)
        proc = self.flow("status", "--questions-file", str(bad))
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        error = json.loads(proc.stdout[proc.stdout.index("{"):])["error"]
        for needle in ("reason", "source_ref", "recommend 不在 options 里"):
            self.assertIn(needle, error, error)
        self.assertFalse((self.src / ".ask.json").exists(), "形状不立住却写了问法")

    def test_a_question_file_before_the_design_is_refused(self) -> None:
        (self.feature_root / "blueprint" / "component-blueprint.yaml").unlink()
        proc = self.flow("status", "--questions-file", str(self.questions(self.item("Q1", "要不要重试？"))))
        self.assertEqual(1, proc.returncode)
        self.assertIn("设计还没开始", json.loads(proc.stdout[proc.stdout.index("{"):])["error"])

    def test_a_partial_answer_keeps_only_the_unanswered_questions(self) -> None:
        ask = self.ask(self.item("Q1", "失败后是否允许自动重试？", ["允许再试一次", "保持待定"]),
                       self.item("Q2", "宽限期多长？", ["24 小时", "48 小时"]))
        out = self.ok("decide", "--ask", ask["ask_id"], "--item", "Q1", "--reply", "保持待定")
        self.assertEqual(["Q2"], out["pending"])
        self.assertEqual("await_questions", out["next"])
        self.assertIn("【Q2】宽限期多长？", out["ask_block"])
        self.assertNotIn("【Q1】", out["ask_block"], "已答的题又被重问一遍")
        self.assertTrue(out["nextAction"].endswith(out["ask_block"]), "action 与 ask_block 不是同一个展示块")
        state = self.ok("status")
        self.assertEqual((ask["ask_id"], ["Q2"], "await_questions"),
                         (state["ask"]["ask_id"], state["ask"]["pending"], state["next"]),
                         "普通 status 没返回同一组未答完的问法")
        self.assertEqual(out["ask_block"], state["ask"]["block"], "部分答复后两个入口给出的展示块不一致")
        self.assertNotIn("【Q1】", state["ask"]["block"], "status 的展示块里仍有已答的题")
        self.assertEqual([], [it for it in state["ask"]["items"] if it["item_id"] == "Q1"],
                         "status 的展示问法里仍有已答的题")
        row = self.contract()["rounds"][-1]["answers"][0]
        self.assertEqual("保持待定", row["reply"], "「保持待定」不是真实答复")
        self.assertNotIn("chosen", row)
        self.assertFalse({"target_ref", "source_revision", "mapped_by"} & set(row))
        export = next(s for s in registry.read(self.feature_root)["sources"] if s["kind"] == "answer")
        text = (self.feature_root / export["versions"][-1]["readable"]["path"]).read_text(encoding="utf-8")
        self.assertIn("保持待定", text)
        self.assertIn("出处：", text, "导出里没留出处")
        self.assertNotIn("人的裁决", text)

    def test_a_path_like_item_id_gets_a_human_number_and_the_record_keeps_the_id(self) -> None:
        """item_id 是原生地址时展示层按本组原顺序给人读序号；记录仍取原 item_id，部分答复后保原序。"""
        first = "view:logical/node:wallet-balance"
        ask = self.ask(self.item(first, "余额刷新在哪触发？", ["回到首页", "切账号"]),
                       self.item("view:logical/node:grace", "宽限期多长？", ["24 小时", "48 小时"]))
        self.assertIn("【第 1 题】余额刷新在哪触发？", ask["block"])
        self.assertIn("【第 2 题】宽限期多长？", ask["block"])
        self.assertNotIn("view:logical", ask["block"], "展示块里出现了原生地址")
        out = self.ok("decide", "--ask", ask["ask_id"], "--item", first, "--reply", "回到首页")
        self.assertIn("【第 2 题】宽限期多长？", out["ask_block"], "部分答复后余题的序号没有按本组原顺序")
        self.assertNotIn("【第 1 题】", out["ask_block"])
        self.assertNotIn("view:logical", out["ask_block"])
        self.assertIn("ask_block", out["nextAction"])
        self.assertNotIn("ask.block", out["nextAction"], "decide 的下一步又指了它没有的字段")
        state = self.ok("status")
        self.assertEqual(out["ask_block"], state["ask"]["block"], "两个入口的展示块不一致")
        self.assertNotIn("view:logical", state["action"], "普通 status 的展示里出现了原生地址")
        row = self.contract()["rounds"][-1]["answers"][0]
        self.assertEqual(first, row["item_id"], "记录把展示序号当成了新的绑定身份")
        self.assertEqual(f"doc/features/{self.feature}/AR/story.md", row["source_ref"],
                         "系统侧查不回原问法的出处")

    def test_a_readable_id_colliding_with_a_generated_number_stays_unique(self) -> None:
        """一组里只要有一题要改人读序号，整组就按原位置编号：`decision:one` 与可读的「第 1 题」不再同名。

        展示唯一、稳定；记录仍取结构化 items 的原 item_id；部分答复只筛余题、序号不重排；零待答照原协议退出。
        """
        first, second = "decision:one", "第 1 题"
        ask = self.ask(self.item(first, "谁负责验收？"), self.item(second, "何时生效？"))
        self.assertIn("【第 1 题】谁负责验收？", ask["block"])
        self.assertIn("【第 2 题】何时生效？", ask["block"])
        self.assertNotIn("decision:one", ask["block"], "展示块里出现了原生地址")
        self.assertEqual(2, len(re.findall(r"【第 \d+ 题】", ask["block"])), "同一题号被两题共用")
        self.assertEqual(2, len(set(re.findall(r"【第 (\d+) 题】", ask["block"]))), "展示题号重名")
        out = self.ok("decide", "--ask", ask["ask_id"], "--item", first, "--reply", "由业务方验收。")
        self.assertEqual([second], out["pending"])
        self.assertIn("【第 2 题】何时生效？", out["ask_block"])
        self.assertNotIn("【第 1 题】", out["ask_block"], "部分答复后余题被重新编号")
        state = self.ok("status")
        self.assertEqual(out["ask_block"], state["ask"]["block"], "两个入口的展示块不一致")
        self.assertEqual([second], state["ask"]["pending"])
        rows = self.contract()["rounds"][-1]["answers"]
        self.assertEqual(first, rows[0]["item_id"], "记录把展示序号当成了新的绑定身份")
        # 第二题的显示号是「第 2 题」，记录仍取原 item_id「第 1 题」
        last = self.ok("decide", "--ask", ask["ask_id"], "--item", second, "--reply", "上线当轮生效。")
        self.assertEqual([], last["pending"])
        self.assertEqual(second, self.contract()["rounds"][-1]["answers"][-1]["item_id"])
        done = self.ok("status")
        self.assertNotIn("ask", done, "零待答还返回了一组问法")
        self.assertNotIn("【", done["action"], "零待答还展示了一份空问卷")

    def test_a_readable_group_keeps_its_original_ids(self) -> None:
        """整组都适合直接展示时保留原号，不为它们另造一套位置号。"""
        ask = self.ask(self.item("Q1", "第一问？"), self.item("Q2", "第二问？"))
        self.assertIn("【Q1】第一问？", ask["block"])
        self.assertIn("【Q2】第二问？", ask["block"])
        self.assertNotIn("【第 1 题】", ask["block"], "全部可读时也改成了位置号")

    def test_a_mixed_group_numbers_every_item_by_original_position(self) -> None:
        """可读 ID 在前、原生地址在后：整组统一按原位置编号，不做「逐题混搭」。"""
        ask = self.ask(self.item("第 1 题", "第一问？"), self.item("view:logical/node:grace", "第二问？"),
                       self.item("Q3", "第三问？"))
        self.assertIn("【第 1 题】第一问？", ask["block"])
        self.assertIn("【第 2 题】第二问？", ask["block"])
        self.assertIn("【第 3 题】第三问？", ask["block"])
        self.assertNotIn("view:logical", ask["block"])
        self.assertNotIn("【Q3】", ask["block"], "整组改编号时还有题目保留原号")
        out = self.ok("decide", "--ask", ask["ask_id"], "--item", "Q3", "--reply", "第三问已定。")
        self.assertIn("【第 1 题】", out["ask_block"], "部分答复后余题序号没有按整组原位置")
        self.assertIn("【第 2 题】", out["ask_block"])
        self.assertNotIn("【第 3 题】", out["ask_block"])

    def test_one_reply_can_answer_two_questions_via_the_file(self) -> None:
        ask = self.ask(self.item("Q1", "失败后是否允许自动重试？"),
                       self.item("Q2", "宽限期多长？"))
        replies = self.root / "replies.json"
        replies.write_text(json.dumps({"items": [
            {"item_id": "Q1", "reply": "按这个方案做"}, {"item_id": "Q2", "reply": "按这个方案做"}]},
            ensure_ascii=False), encoding="utf-8")
        out = self.ok("decide", "--ask", ask["ask_id"], "--replies-file", str(replies))
        self.assertEqual([], out["pending"])
        rows = self.contract()["rounds"][-1]["answers"]
        self.assertEqual([("Q1", "按这个方案做"), ("Q2", "按这个方案做")],
                         [(r["item_id"], r["reply"]) for r in rows], "同一原话没有逐题引用")
        self.assertFalse((self.src / ".ask.json").exists(), "全部答完却还留着临时问法")

    def test_a_replacement_names_the_questions_it_left_unanswered(self) -> None:
        ask = self.ask(self.item("Q1", "失败后是否允许自动重试？"),
                       self.item("Q2", "宽限期多长？"))
        self.ok("decide", "--ask", ask["ask_id"], "--item", "Q1", "--reply", "允许再试一次")
        replacement = self.questions(self.item("Q3", "新发现的边界怎么定？"), name="questions-2.json")
        out = self.ok("status", "--questions-file", str(replacement))
        self.assertEqual(["Q2"], [it["item_id"] for it in out["ask"]["replaced_unanswered"]],
                         "替换掉未答问题时没说被替换的是哪题")
        self.assertEqual("宽限期多长？", out["ask"]["replaced_unanswered"][0]["question"],
                         "被替换的问法只留了题号、没留当时的原问题")
        kept = self.feature_root / out["ask"]["replaced_kept"]
        self.assertTrue(kept.is_file(), "被替换的未答问题没有留下原件")
        self.assertIn("宽限期多长？", kept.read_text(encoding="utf-8"))
        answers = self.contract()["rounds"][-1]["answers"]
        self.assertEqual(["Q1"], [a["item_id"] for a in answers], "替换问法丢了已答的原话")
        self.assertIn("为何失效", out["action"])

    def test_a_retry_with_the_same_file_shows_only_the_unanswered(self) -> None:
        """部分答过之后重试同一文件：停等状态与展示都只含未答的题，不重问已答的 A。"""
        path = self.questions(self.item("A", "第一问？"), self.item("B", "第二问？"))
        ask = self.ok("status", "--questions-file", str(path))["ask"]
        self.ok("decide", "--ask", ask["ask_id"], "--item", "A", "--reply", "答过了")
        again = self.ok("status", "--questions-file", str(path))
        self.assertEqual("await_questions", again["next"])
        self.assertEqual(["B"], again["ask"]["pending"])
        self.assertIn("【B】", again["action"])
        self.assertNotIn("【A】", again["action"], "同一文件重试又把已答的题摆了一遍")
        self.assertEqual(ask["ask_id"], again["ask"]["ask_id"], "同一问法重试换了身份")

    def test_after_every_question_is_answered_the_native_next_step_runs(self) -> None:
        """全部答完后重试同一文件：不再停在 await_questions，按原生下一步续行。"""
        path = self.questions(self.item("A", "第一问？"))
        ask = self.ok("status", "--questions-file", str(path))["ask"]
        self.ok("decide", "--ask", ask["ask_id"], "--item", "A", "--reply", "答完了")
        out = self.ok("status", "--questions-file", str(path))
        self.assertNotEqual("await_questions", out["next"], out)
        self.assertNotIn("ask", out, "零待答还返回了一组问法")
        self.assertNotIn("ask_block", out, "零待答还返回了展示块")
        self.assertNotIn("【", out["action"], "零待答还展示了一份空问卷")
        self.assertFalse((self.src / ".ask.json").exists(), "零待答还留着临时问法")

    def test_a_question_changed_behind_its_ask_id_is_refused(self) -> None:
        ask = self.ask(self.item("Q1", "失败后是否允许自动重试？"))
        sidecar = self.src / ".ask.json"
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        data["items"][0]["question"] = "换了一个问法"
        sidecar.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        proc = self.flow("decide", "--ask", ask["ask_id"], "--item", "Q1", "--reply", "允许再试一次")
        self.assertEqual(1, proc.returncode)
        self.assertIn("ask_id 对不上", json.loads(proc.stdout[proc.stdout.index("{"):])["error"])

    def test_a_wrong_ask_or_item_is_refused(self) -> None:
        ask = self.ask(self.item("Q1", "失败后是否允许自动重试？"))
        for extra, needle in ((("--ask", "deadbeef", "--item", "Q1", "--reply", "允许再试一次"), "不是当前问法"),
                              (("--ask", ask["ask_id"], "--item", "Q9", "--reply", "允许再试一次"), "没有题「Q9」")):
            with self.subTest(needle=needle):
                proc = self.flow("decide", *extra)
                self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
                self.assertIn(needle, json.loads(proc.stdout[proc.stdout.index("{"):])["error"])
        self.assertEqual([], self.contract()["rounds"][-1].get("answers") or [], "拒绝的答复写进了记录")


class ScopeItemsAreFilledFromTheIndex(HandoverCase):
    """需求条目的语义模型写一次，来源路径、摘要与 provenance 由脚本按材料索引补。"""

    def test_a_local_source_gets_native_items_and_no_provider_file(self) -> None:
        self.ready()
        answers = self.answers_rel()
        out = self.scoped([item(self.prd_rel), item(answers, "scope-ruling", "invariant")])
        main, ruling = out["current_scope_items"]
        prd = self.feature_root / self.prd_rel
        self.assertEqual(f"doc/features/{FEATURE}/{self.prd_rel}", main["source_ref"])
        self.assertEqual("sha256:" + hashlib.sha256(prd.read_bytes()).hexdigest(), main["source_sha256"])
        self.assertEqual(("requirement_material", "observed", "imported_file_observation"),
                         (main["provenance"]["source_kind"], main["provenance"]["evidence_strength"],
                          main["provenance"]["extraction_method"]))
        self.assertEqual(main["source_ref"], main["provenance"]["source_ref"])
        self.assertEqual(("human_statement", "observed"),
                         (ruling["provenance"]["source_kind"], ruling["provenance"]["evidence_strength"]),
                         "人工答复只作原话证据，整份 answer 不是 authoritative 授权")
        self.assertEqual(AUTHORITY, main["authority"])
        self.assertNotIn("materialization", out)
        self.assertFalse((self.feature_root / "blueprint").exists(), "本地来源不该落 provider 文件")

    def test_a_fragment_stays_on_the_reference(self) -> None:
        self.ready()
        [main] = self.scoped([item(f"{self.prd_rel}#背景")])["current_scope_items"]
        self.assertTrue(main["source_ref"].endswith(f"{self.prd_rel}#背景"))

    def test_a_file_outside_the_index_is_refused_and_nothing_is_written(self) -> None:
        self.ready()
        before = self.tree()
        proc = self.scope([item("AR/story-src/init-analysis.md"), item(self.prd_rel, "other")])
        self.assertEqual(1, proc.returncode)
        self.assertIn("不是材料索引登记的文件", json.loads(proc.stdout)["error"])
        self.assertEqual(before, self.tree())

    def test_a_bad_shape_is_named_item_by_item(self) -> None:
        self.ready()
        proc = self.scope([{"item_id": "x", "kind": "story", "source": self.prd_rel}])
        error = json.loads(proc.stdout)["error"]
        self.assertIn("kind 取", error)
        self.assertIn("authority 要有 owner 与 formality", error)


class SystemSourcesGetTheNativeEnvelope(HandoverCase):
    """需求系统取得的来源：同一组条目另写成原生来源物化信封，放在需求的 blueprint/ 里并过原生检查。"""

    def seed_system(self) -> str:
        self.seed({"RR-prd.md": ("# 系统上的产品需求\n\n签约。\n", "RR")},
                  receipt={"reqNo": FEATURE, "rrNo": "RR90001",
                           "items": [{"name": "RR-prd.md", "role": "RR", "ticket": "RR90001", "title": "产品需求",
                                      "status": "fetched"}]})
        source = next(s for s in registry.read(self.feature_root)["sources"] if s["kind"] == "system")
        return source["versions"][-1]["original"]["path"]

    def test_the_envelope_is_written_once_and_checked_natively(self) -> None:
        system = self.seed_system()
        self.ready()
        out = self.scoped([item(system)], "--component", "wallet-home")
        envelope = self.feature_root / "blueprint" / "requirement-source-materialization.json"
        self.assertEqual(f"doc/features/{FEATURE}/blueprint/requirement-source-materialization.json", out["materialization"])
        doc = json.loads(envelope.read_text(encoding="utf-8"))
        self.assertEqual(("requirement-source-materialization@1", FEATURE, "wallet-home"),
                         (doc["artifact"], doc["blueprint_id"], doc["component_id"]))
        self.assertEqual(out["current_scope_items"], doc["items"])
        self.assertTrue(doc["items"][0]["provenance"]["source_revision"].startswith("system:RR:RR90001@v"))
        before = envelope.stat().st_mtime_ns
        self.scoped([item(system)], "--component", "wallet-home")
        self.assertEqual(before, envelope.stat().st_mtime_ns, "同一组条目重跑不该重写信封")

    def test_without_a_blueprint_the_component_must_be_given(self) -> None:
        system = self.seed_system()
        self.ready()
        proc = self.scope([item(system)])
        self.assertEqual(1, proc.returncode)
        self.assertIn("--component", json.loads(proc.stdout)["error"])
        self.assertFalse((self.feature_root / "blueprint").exists())

    def test_an_existing_blueprint_decides_the_component(self) -> None:
        system = self.seed_system()
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        doc = self.scoped([item(system)])
        self.assertTrue(doc["materialization"])
        proc = self.scope([item(system)], "--component", "wallet-other")
        self.assertIn(f"归属组件 {design_kit.COMPONENT}", json.loads(proc.stdout)["error"])


class TheDesignAdoptsThisRequirement(HandoverCase):
    """成文按的蓝图要真的采用了本需求的来源：准入、标识对得上还不够，需求条目要指向本需求已导入的材料版本。"""

    SOURCE = """
    const [module, root, feature] = process.argv.slice(1);
    const { designSource } = await import(module);
    const ctx = { projectRoot: root, args: { feature }, featureRoot: `${root}/doc/features/${feature}`,
                  flowPath: `${root}/doc/features/${feature}/AR/story-src/story-flow.json` };
    process.stdout.write(JSON.stringify(designSource(ctx).problems));
    """

    def source_problems(self) -> list[str]:
        module = (STORY_SCRIPTS / "story" / "design-source.mjs").resolve().as_uri()
        proc = subprocess.run(["node", "--input-type=module", "-e", self.SOURCE, module, str(self.root), self.feature],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def test_a_blueprint_adopting_this_requirement_is_ready_to_write(self) -> None:
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        before = self.tree()
        self.assertEqual(("ready_to_write", "story_skeleton"), (self.ok("status")["state"], self.ok("status")["next"]))
        self.assertEqual(before, self.tree(), "status 是只读查询，却写了需求或蓝图")
        self.assertEqual([], self.source_problems())

    def test_an_unadmitted_blueprint_is_written_from_its_draft(self) -> None:
        """准入没过：成文读原生草稿，照样到成文（准入只管施工单位开工）。"""
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        design_kit.change_blueprint(self.root, self.feature, ACCESS,
                                    "  admission:\n    status: pass\n", "  admission:\n    status: blocked\n")
        self.assertEqual("ready_to_write", self.ok("status")["state"])

    def test_a_blueprint_on_another_requirements_sources_waits_for_the_design(self) -> None:
        """蓝图的需求条目还是夹具里另一份需求的来源：等设计同步，不成文。"""
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS, consume=False)
        status = self.ok("status")
        self.assertEqual(("waiting_for_design", "design_blueprint"), (status["state"], status["next"]))
        self.assertIn("没有采用本需求的来源", status["action"])
        [problem] = self.source_problems()
        self.assertIn(f"没有引用需求 {FEATURE} 登记的材料", problem)

    def test_an_overstated_evidence_strength_is_not_adoption(self) -> None:
        """条目把材料文件声明成 authoritative：材料只证明读到了这些字节，人的原话才是权威。"""
        self.ready()
        items = design_kit.handed_items(self.root, self.feature, ACCESS)
        items[0]["provenance"]["evidence_strength"] = "authoritative"
        design_kit.install_blueprint(self.root, self.feature, ACCESS, items=items)
        self.assertEqual("design_blueprint", self.ok("status")["next"])
        self.assertTrue(any("只能证明 observed" in p for p in self.source_problems()))

    def test_an_older_adopted_version_stays_the_basis(self) -> None:
        """设计开始之后产品需求取得了新版本：不开新轮，蓝图仍采用旧版本，照样可以成文——采不采用新版本由设计判断。"""
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        rounds = len(self.contract()["rounds"])
        self.seed({"RR/prd.md": (PRD + "\n新版补了一句。\n", "RR")})
        self.assertEqual("refresh_round", self.ok("status")["next"])
        self.ok("round")
        self.assertEqual(rounds, len(self.contract()["rounds"]), "设计开始之后材料变了却开了新轮")
        self.assertEqual("ready_to_write", self.ok("status")["state"])
        self.assertEqual([], self.source_problems())


class MaterialChangesBeforeTheDesignOpenANewRound(HandoverCase):
    """材料已确认、设计还没开始：材料再变照常开新一轮重新确认，不当作已经交给设计。"""

    def test_a_new_round_opens(self) -> None:
        self.ready()
        rounds = len(self.contract()["rounds"])
        self.seed({"RR/prd.md": (PRD + "\n补充。\n", "RR")})
        self.assertEqual("run_round", self.ok("status")["next"])
        self.assertTrue(self.ok("round")["created"])
        self.assertEqual(rounds + 1, len(self.contract()["rounds"]))


class TheMaterialFactIsTakenOncePerTimepoint(HandoverCase):
    """同一条命令、同一个时点只取一份材料事实：消费者各拿一份「现在的材料」时，谁也说不清读的是哪一份。
    答复生效的那一刻另有一次刷新：把刚生效的人答导出，下一步读到的就是它（刷新里自己的那次计算不算另取）。"""

    def count_material_reads(self) -> tuple[list, list]:
        builds, refreshes = [], []
        real_build, real_refresh = registry.build, registry.refresh
        inside = []

        def counting_build(feature_root, *rest, **kw):
            if not inside:
                builds.append(feature_root)
            return real_build(feature_root, *rest, **kw)

        def counting_refresh(feature_root):
            refreshes.append(feature_root)
            inside.append(True)
            try:
                return real_refresh(feature_root)
            finally:
                inside.pop()

        registry.build, registry.refresh = counting_build, counting_refresh
        self.addCleanup(setattr, registry, "build", real_build)
        self.addCleanup(setattr, registry, "refresh", real_refresh)
        return builds, refreshes

    def test_status_asks_the_disk_once(self) -> None:
        self.ready()
        builds, refreshes = self.count_material_reads()
        cmd_status(self.feature_root)
        self.assertEqual(1, len(builds), f"status 取了 {len(builds)} 次材料事实——路由、提示与输出该共用一份")
        self.assertEqual([], refreshes, "status 只读，不该刷新清单")

    def decide_now(self, gate: str, chosen: str | None = None, reply: str | None = None,
                   item: str | None = None, ask: str | None = None) -> tuple[dict, int]:
        current = json.loads((self.src / ".ask.json").read_text(encoding="utf-8"))
        if reply is None:
            reply = "2" if chosen in (None, "confirm_scope") else "1"
        args = argparse.Namespace(gate=gate, ask=ask or current["ask_id"],
                                  reply=reply, item=item, replies_file=None)
        return cmd_decide(self.feature_root, args)

    def first_gate_ready(self) -> None:
        self.ok("init")
        self.ok("round")
        write_gaps(self.src)
        self.ok("status")

    def test_the_first_gate_asks_the_disk_once(self) -> None:
        self.first_gate_ready()
        builds, refreshes = self.count_material_reads()
        _, code = self.decide_now("material_scope", "confirm_scope")
        self.assertEqual((0, 1, 1), (code, len(builds), len(refreshes)))

    def test_a_rejected_supply_request_asks_the_disk_once(self) -> None:
        """人说「料放进去了」而盘上什么也没有：原地驳回，同样只读一次。"""
        self.first_gate_ready()
        builds, refreshes = self.count_material_reads()
        result, code = self.decide_now("material_scope", MATERIAL_REQUEST_KEYS[0])
        self.assertEqual((2, "rejected", 1, []), (code, result["outcome"], len(builds), refreshes))

    def test_the_design_question_asks_the_disk_once(self) -> None:
        """设计问答记一次原话：材料事实只取一份，答复生效时只刷新一次导出。"""
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        questions = self.root / "questions.json"
        questions.write_text(json.dumps({"items": [{
            "item_id": "Q1", "question": "撤销宽限改多少小时？", "options": ["保持 24 小时", "改 36 小时"],
            "recommend": "改 36 小时", "reason": "阻断当前切片，当前用户有权决定",
            "source_ref": f"doc/features/{self.feature}/AR/story.md"}]}, ensure_ascii=False), encoding="utf-8")
        built = self.ok("status", "--questions-file", str(questions))
        self.assertEqual("await_questions", built["next"])
        builds, refreshes = self.count_material_reads()
        _, code = self.decide_now(None, reply="改 36 小时", item="Q1", ask=built["ask"]["ask_id"])
        self.assertEqual((0, 1, 1), (code, len(builds), len(refreshes)))


class TheEffectiveAnswersReachTheDesign(HandoverCase):
    """人答一生效就导出，设计作者、核源与 Story 审查读到的是同一份人答原件；它独立必读，不取决于需求条目写没写它。"""

    SOURCE = """
    const [module, access, root, feature] = process.argv.slice(1);
    const { designSource, requiredAnswers } = await import(module);
    const { sourcesIdentity } = await import(access);
    const ctx = { projectRoot: root, args: { feature }, featureRoot: `${root}/doc/features/${feature}`,
                  flowPath: `${root}/doc/features/${feature}/AR/story-src/story-flow.json` };
    const src = designSource(ctx);
    process.stdout.write(JSON.stringify({ problems: src.problems, answers: requiredAnswers(ctx),
      versions: src.adopted?.own?.versions ?? [], adopted: (src.adopted?.answers ?? []).map(f => f.path),
      // 成文依据的来源身份（currentBasis 的 sources_sha256）由这几部分算
      identity: src.adopted ? sourcesIdentity([...src.adopted.sources, ...(src.adopted.own?.files ?? []),
        ...src.adopted.projectFiles, ...src.adopted.answers]) : null }));
    """

    def design_view(self) -> dict:
        module = (STORY_SCRIPTS / "story" / "design-source.mjs").resolve().as_uri()
        proc = subprocess.run(["node", "--input-type=module", "-e", self.SOURCE, module, ACCESS.resolve().as_uri(),
                               str(self.root), self.feature],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def exported(self) -> dict:
        answers = next(s for s in registry.read(self.feature_root)["sources"] if s["kind"] == "answer")
        return json.loads((self.feature_root / answers["versions"][-1]["original"]["path"]).read_text(encoding="utf-8"))

    def test_a_material_confirmation_reaches_the_design_without_another_refresh(self) -> None:
        """真实 decide 之后不再刷新：导出里有问法与原话；需求条目只写真实需求，人答照样进设计来源。"""
        self.ready()
        status = json.loads(self.flow("status", "--materials").stdout)
        self.assertTrue(status["required_answers"]["in_sync"], status)
        current = self.exported()["records"]
        self.assertEqual(["material_scope"], [d["gate"] for d in current])
        self.assertEqual("2", current[0]["reply"])
        self.assertTrue(all(d["question"] for d in current), "导出的人答没带问法")
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        scope = [i["item_id"] for i in yaml_scope(self.root, self.feature)]
        self.assertEqual(["request-main"], scope, "夹具不该为人答或支撑材料造需求条目")
        view = self.design_view()
        self.assertEqual([], view["problems"])
        self.assertIn(self.answers_rel(), [p.split(f"{self.feature}/", 1)[1] for p in view["adopted"]])

    def test_a_design_answer_is_exported_as_evidence_only(self) -> None:
        """设计问答的原话导出成证据：问题、原话、出处都在；没有「所选 = 人的裁决」，也不带目标/版本。"""
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        questions = self.root / "questions.json"
        questions.write_text(json.dumps({"items": [{
            "item_id": "Q1", "question": "撤销宽限改多少小时？", "options": ["保持 24 小时", "改 36 小时"],
            "recommend": "改 36 小时", "reason": "阻断当前切片，当前用户有权决定",
            "source_ref": f"doc/features/{self.feature}/AR/story.md"}]}, ensure_ascii=False), encoding="utf-8")
        built = self.ok("status", "--questions-file", str(questions))
        decided = self.ok("decide", "--ask", built["ask"]["ask_id"], "--item", "Q1", "--reply", "改 36 小时")
        self.assertTrue(decided.get("success", True), decided)
        [row] = [d for d in self.exported()["records"] if d.get("item_id") == "Q1"]
        self.assertEqual(("撤销宽限改多少小时？", "改 36 小时", "Q1",
                          f"doc/features/{self.feature}/AR/story.md"),
                         (row["question"], row["reply"], row["item_id"], row["source_ref"]))
        self.assertNotIn("chosen", row)
        self.assertFalse({"target_ref", "source_revision", "mapped_by"} & set(row))
        text = (self.feature_root / self.answers_rel()).read_text(encoding="utf-8")
        self.assertIn("只陈列当时的问法、原话与出处", text)
        self.assertNotIn("当前有效", text, "导出给历史答复贴了当前有效的业务标签")
        self.assertNotIn("人的裁决", text)
        self.assertNotIn("所选", text)

    def test_a_support_source_is_adopted_through_its_fact(self) -> None:
        """系统设计只在事实的 provenance 里引用：它的版本进采用集合，不需要伪造约束条目。"""
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        versions = self.design_view()["versions"]
        self.assertTrue(any(re.fullmatch(r"design(-[0-9a-f]{6})?-v1", v) for v in versions), versions)
        self.assertTrue(any(re.fullmatch(r"prd(-[0-9a-f]{6})?-v1", v) for v in versions), versions)

    def test_a_support_reference_to_an_unregistered_file_is_named(self) -> None:
        """设计依据引了本需求下没登记的文件：报出位置，不静默省略。"""
        self.ready()
        stray = f"doc/features/{self.feature}/.backups/local/SR/design-v9.md"
        design_kit.install_blueprint(self.root, self.feature, ACCESS, support=[stray])
        self.assertTrue(any("discovery.facts" in p and stray in p for p in self.design_view()["problems"]))

    def test_an_export_failure_keeps_the_answer_and_round_retries(self) -> None:
        """导出写失败：答复已经生效、报清楚怎么重试；重跑 round 只补导出，不开新轮、不重问。"""
        from flow.state import FlowError  # noqa: PLC0415
        from materials import answers  # noqa: PLC0415
        self.ok("init")
        self.ok("round")
        write_gaps(self.src)
        self.ok("status")
        ask = json.loads((self.src / ".ask.json").read_text(encoding="utf-8"))
        args = argparse.Namespace(gate="material_scope", ask=ask["ask_id"], reply="2",
                                  item=None, replies_file=None)
        real = answers.export

        def broken(*_a, **_k):
            raise OSError("磁盘写满")

        answers.export = broken
        self.addCleanup(setattr, answers, "export", real)
        with self.assertRaises(FlowError) as got:
            cmd_decide(self.feature_root, args)
        self.assertIn("已经记下并生效", str(got.exception))
        self.assertIn("story_flow.py round", str(got.exception))
        answers.export = real
        rounds = len(self.contract()["rounds"])
        self.assertEqual(["material_scope"], [g["gate"] for g in self.contract()["rounds"][-1]["gates"]])
        self.assertFalse(json.loads(self.flow("status", "--materials").stdout)["required_answers"]["in_sync"])
        self.assertFalse(self.ok("round")["created"])
        self.assertEqual(rounds, len(self.contract()["rounds"]))
        self.assertTrue(json.loads(self.flow("status", "--materials").stdout)["required_answers"]["in_sync"])
        self.assertNotEqual("await_gate:material_scope", self.ok("status")["next"], "导出补上之后又问了一遍")

    def test_a_new_answer_moves_the_basis_but_not_the_materials(self) -> None:
        """设计问答里人又答了一次：材料摘要不动（不开补料轮），成文依据的来源身份（currentBasis 的算法）跟着变。"""
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        before = (registry.read(self.feature_root)["digest"], self.design_view()["identity"])
        questions = self.root / "questions.json"
        questions.write_text(json.dumps({"items": [{
            "item_id": "Q1", "question": "撤销宽限改多少小时？", "options": ["保持 24 小时", "改 36 小时"],
            "recommend": "", "reason": "阻断当前切片，当前用户有权决定",
            "source_ref": f"doc/features/{self.feature}/AR/story.md"}]}, ensure_ascii=False), encoding="utf-8")
        built = self.ok("status", "--questions-file", str(questions))
        self.assertTrue(self.ok("decide", "--ask", built["ask"]["ask_id"], "--item", "Q1",
                                "--reply", "改 36 小时").get("success", True))
        after = (registry.read(self.feature_root)["digest"], self.design_view()["identity"])
        self.assertEqual(before[0], after[0], "答一句话把材料摘要顶动了")
        self.assertNotEqual(before[1], after[1], "新的人答没进成文依据的来源身份")

    def test_a_record_without_its_question_is_a_production_defect(self) -> None:
        """本版生产的人答记录缺问法：明确失败，不补默认值。"""
        from materials import answers  # noqa: PLC0415
        self.ready()
        data = self.contract()
        del data["rounds"][-1]["gates"][-1]["question"]
        (self.src / "story-flow.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(answers.AnswerError) as got:
            answers.collect(self.feature_root)
        self.assertIn("缺 question", str(got.exception))


class SourceIndexCase(HandoverCase):
    """把一个蓝图对象放到同根蓝图的位置，经原生读取取它的来源索引（作者、Story 与审查都消费这一份）。"""

    PROBE = """
    const [access, root, feature, BLUEPRINT] = process.argv.slice(1);
    const fs = await import('node:fs');
    const path = await import('node:path');
    const file = path.join(root, 'doc', 'features', feature, 'blueprint', 'component-blueprint.yaml');
    if (fs.existsSync(file)) throw new Error(`${file} 已有蓝图，探针不覆盖`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, BLUEPRINT);
    const { readBlueprint } = await import(access);
    const read = readBlueprint(root, feature, 'draft', feature);
    fs.rmSync(file);
    if (!fs.readdirSync(path.dirname(file)).length) fs.rmdirSync(path.dirname(file));
    if (read.status !== 'ok') throw new Error(`蓝图读不过：${JSON.stringify(read.issues)}`);
    const out = read.source_index;
    const { sourcesIdentity } = await import(access);
    const own = out.requirements[0] ?? { versions: [], files: [] };
    process.stdout.write(JSON.stringify({ problems: out.problems, versions: own.versions,
      projectFiles: out.projectFiles, authorityFiles: out.authorityFiles, authorityIssues: out.authorityIssues, status: out.status,
      identity: sourcesIdentity([...out.sources, ...own.files, ...out.projectFiles, ...out.authorityFiles]) }));
    """

    def collect(self, blueprint: dict) -> dict:
        proc = subprocess.run(["node", "--input-type=module", "-e", self.PROBE, ACCESS.resolve().as_uri(), str(self.root),
                               self.feature, json.dumps(blueprint, ensure_ascii=False)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def blueprint(self, *, contract_ref: str, conflict_ref: str | None = None) -> dict:
        prov = lambda ref: {"source_kind": "system_design", "source_ref": ref, "observed_at": "2026-10-30T10:00:00+08:00",
                            "evidence_strength": "observed", "extraction_method": "read-source"}
        conflicts = [{"sources": [{"source_ref": conflict_ref}, {"source_ref": contract_ref}], "owner": "需求负责人"}] if conflict_ref else []
        return {"blueprint_id": self.feature, "discovery": {"inputs": {"current_scope_items": []}, "facts": [], "conflicts": conflicts},
                "contracts": [{"contract_id": "c-sign", "provenance": prov(contract_ref)}]}

    def setUp(self) -> None:
        super().setUp()
        self.ready()
        self.base = f"doc/features/{self.feature}"
        self.sr = f"{self.base}/{next(s for s in registry.read(self.feature_root)['sources'] if s['source_id'] == 'local:SR/design.md')['versions'][-1]['original']['path']}"


class TheSupportSourcesAreCollectedNatively(SourceIndexCase):
    """设计依据按原生出处收全：合同对象自身的 provenance 也算；引用带的片段按原生来源解析核；需求目录里没登记的冲突依据报出；
    需求目录以外的工程文件读出摘要进来源身份。"""

    def test_a_contract_level_reference_adopts_its_version(self) -> None:
        got = self.collect(self.blueprint(contract_ref=f"{self.sr}#分工"))
        self.assertEqual([], got["problems"])
        self.assertTrue(any(re.fullmatch(r"design(-[0-9a-f]{6})?-v1", v) for v in got["versions"]), got["versions"])

    def test_a_fragment_that_is_not_in_the_file_is_named(self) -> None:
        got = self.collect(self.blueprint(contract_ref=f"{self.sr}#没有这一节"))
        self.assertTrue(any("contracts[c-sign]" in p and "fragment" in p for p in got["problems"]), got["problems"])

    def test_an_unregistered_conflict_source_is_named(self) -> None:
        stray = f"{self.base}/.backups/local/SR/design-v9.md"
        got = self.collect(self.blueprint(contract_ref=self.sr, conflict_ref=stray))
        self.assertTrue(any("冲突依据" in p and stray in p for p in got["problems"]), got["problems"])

    def test_a_project_file_outside_the_requirement_enters_the_identity(self) -> None:
        doc = self.root / "doc" / "architecture" / "签约边界.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text("# 签约边界\n\n钱包只发起签约。\n", encoding="utf-8")
        bp = self.blueprint(contract_ref=self.sr)
        bp["discovery"]["facts"] = [{"fact_id": "f-boundary", "provenance": {"source_ref": "doc/architecture/签约边界.md#签约边界"}}]
        first = self.collect(bp)
        self.assertEqual([], first["problems"])
        self.assertEqual(["doc/architecture/签约边界.md"], [f["path"] for f in first["projectFiles"]])
        doc.write_text("# 签约边界\n\n钱包发起并确认签约。\n", encoding="utf-8")
        self.assertNotEqual(first["identity"], self.collect(bp)["identity"], "工程文件变了，来源身份没跟着变")

    def test_a_missing_project_file_is_named(self) -> None:
        """需求目录以外的工程相对路径不在：报出来源缺口，不当作非文件出处静默留下。"""
        bp = self.blueprint(contract_ref=self.sr)
        bp["discovery"]["facts"] = [{"fact_id": "f-gone", "provenance": {"source_ref": "doc/missing-project-design.md#边界"}}]
        got = self.collect(bp)
        self.assertTrue(any("discovery.facts[f-gone]" in p and "doc/missing-project-design.md" in p and "不在" in p
                            for p in got["problems"]), got["problems"])
        self.assertEqual([], got["projectFiles"])

    def test_a_non_file_provenance_is_left_to_the_native_contract(self) -> None:
        bp = self.blueprint(contract_ref=self.sr)
        bp["discovery"]["facts"] = [{"fact_id": "f-talk", "provenance": {"source_ref": "interview:2026-10-30-产品"}}]
        got = self.collect(bp)
        self.assertEqual(([], []), (got["problems"], got["projectFiles"]))


class ADesignRecordIsADesignSource(SourceIndexCase):
    """设计实体的出处可以是本蓝图设计目录里的设计记录：读出原字节进来源身份（`design_file`），不算采用了本需求的材料；
    事实来源、需求目录里别处没登记的文件、只有设计自引而没有材料采用，都照旧不放行，来源类别换名不改变结果。"""

    RECORD = "blueprint/local-design.md"

    def setUp(self) -> None:
        super().setUp()
        self.record = self.feature_root / self.RECORD
        self.record.parent.mkdir(parents=True, exist_ok=True)
        self.record.write_text("# 刷新职责\n\n返回首页时由本部件刷新余额，刷新结果只在本部件内使用。\n", encoding="utf-8")
        self.addCleanup(self.record.unlink, missing_ok=True)

    def with_node(self, ref: str, *, kind: str = "component_design", contract_ref: str | None = None) -> dict:
        bp = self.blueprint(contract_ref=contract_ref or self.sr)
        bp["design_views"] = [{"view_id": "logical", "nodes": [{"node_id": "wallet-balance", "provenance": {
            "source_kind": kind, "source_ref": ref, "observed_at": "2026-10-30T10:00:00+08:00",
            "evidence_strength": "observed", "extraction_method": "local-design"}}]}]
        return bp

    def test_a_node_citing_the_design_record_reads_it_as_design(self) -> None:
        control = self.collect(self.blueprint(contract_ref=self.sr))
        got = self.collect(self.with_node(f"{self.base}/{self.RECORD}#刷新职责"))
        self.assertEqual([], got["problems"])
        self.assertEqual([(f"{self.base}/{self.RECORD}", "design_file")], [(f["path"], f["role"]) for f in got["projectFiles"]])
        self.assertEqual(control["versions"], got["versions"], "设计记录被算成了本需求的材料版本")
        self.record.write_text("# 刷新职责\n\n返回首页与下拉时由本部件刷新余额。\n", encoding="utf-8")
        self.assertNotEqual(got["identity"], self.collect(self.with_node(f"{self.base}/{self.RECORD}#刷新职责"))["identity"],
                            "设计记录改了，来源身份没跟着变")

    def test_the_source_kind_name_does_not_decide(self) -> None:
        ref = f"{self.base}/{self.RECORD}"
        self.assertEqual(self.collect(self.with_node(ref))["projectFiles"],
                         self.collect(self.with_node(ref, kind="product_requirement"))["projectFiles"])
        stray = f"{self.base}/inbox/草稿.md"
        (self.feature_root / "inbox").mkdir(exist_ok=True)
        (self.feature_root / "inbox" / "草稿.md").write_text("# 草稿\n", encoding="utf-8")
        self.addCleanup((self.feature_root / "inbox" / "草稿.md").unlink, missing_ok=True)
        for kind in ("component_design", "product_requirement"):
            with self.subTest(kind=kind):
                got = self.collect(self.with_node(stray, kind=kind))
                self.assertTrue(any(stray in p and "不是需求" in p for p in got["problems"]), got["problems"])

    def test_a_missing_record_and_a_bad_fragment_are_named(self) -> None:
        missing = f"{self.base}/blueprint/没有这份.md"
        got = self.collect(self.with_node(missing))
        self.assertTrue(any("设计记录" in p and missing in p for p in got["problems"]), got["problems"])
        got = self.collect(self.with_node(f"{self.base}/{self.RECORD}#没有这一节"))
        self.assertTrue(any("design_views[logical].nodes[wallet-balance]" in p and "fragment" in p for p in got["problems"]),
                        got["problems"])

    def test_a_fact_citing_the_design_record_is_still_a_material_reference(self) -> None:
        bp = self.blueprint(contract_ref=self.sr)
        bp["discovery"]["facts"] = [{"fact_id": "f-local", "provenance": {"source_ref": f"{self.base}/{self.RECORD}"}}]
        got = self.collect(bp)
        self.assertTrue(any("discovery.facts[f-local]" in p and "不是需求" in p for p in got["problems"]), got["problems"])

    def test_design_records_alone_do_not_adopt_the_requirement(self) -> None:
        ref = f"{self.base}/{self.RECORD}"
        got = self.collect(self.with_node(ref, contract_ref=ref))
        self.assertEqual([], got["problems"])
        self.assertEqual([], got["versions"], "只有设计记录，却算出了采用的材料版本")


class ContractSectionsReadTheirAuthority(SourceIndexCase):
    """契约段的 source_ref 是设计转写出的接口契约（JSON Pointer 指到段），放在需求自己的 blueprint/ 下：
    指针与内容由原生契约校验核，不按材料登记、不按文字片段核；依据引用与某段完全相同就是这一段。坏指针、内容不符照原生报，
    同文件里原生没核过的位置单独报出；权威文件的字节进来源身份。"""

    AUTHORITY = "operations:\n  sign:\n    operation:\n      operation_id: sign\n      direction: outbound\n      version: v1\n"

    def setUp(self) -> None:
        super().setUp()
        self.file = f"{self.base}/blueprint/contracts/sign.yaml"
        self.authority = self.root / Path(*self.file.split("/"))
        self.authority.parent.mkdir(parents=True, exist_ok=True)
        self.authority.write_bytes(self.AUTHORITY.encode("utf-8"))

    def with_contract(self, pointer: str, *, version: str = "v1", fact_ref: str | None = None) -> dict:
        bp = self.blueprint(contract_ref=f"{self.sr}#分工")
        bp["contracts"][0]["operation"] = {"operation_id": "sign", "direction": "outbound", "version": version,
                                           "source_ref": f"{self.file}#{pointer}", "verification_refs": ["ut:sign"]}
        if fact_ref:
            bp["discovery"]["facts"] = [{"fact_id": "f-op", "provenance": {"source_kind": "system_design", "source_ref": fact_ref}}]
        return bp

    def test_a_section_pointer_and_an_equal_design_reference_are_the_authority(self) -> None:
        ref = f"{self.file}#/operations/sign/operation"
        got = self.collect(self.with_contract("/operations/sign/operation", fact_ref=ref))
        self.assertEqual(([], "ok", []), (got["problems"], got["status"], got["authorityIssues"]))
        [row] = got["authorityFiles"]
        self.assertEqual((self.file, f"sha256:{hashlib.sha256(self.AUTHORITY.encode('utf-8')).hexdigest()}", "contract_authority"),
                         (row["path"], row["sha256"], row["role"]))
        self.assertEqual({"contracts[c-sign].operation", "discovery.facts[f-op]"}, {r["where"] for r in row["refs"]})
        self.assertTrue(any(re.fullmatch(r"design(-[0-9a-f]{6})?-v1", v) for v in got["versions"]), "合同自身的原始出处没再采用")

    def test_s14_r3_contract_authority_section_cannot_claim_human_or_authoritative(self) -> None:
        """S14/S15 R3：标准拼写与等价相对路径（contracts/../contracts/sign.yaml）指向同一未登记本地合同文件时共享权限结论：
        合法 system_design/observed 均放行；声明 human 或 authoritative 均拒绝。"""
        refs = [
            ("standard", f"{self.file}#/operations/sign/operation"),
            ("equivalent", f"{self.base}/blueprint/contracts/../contracts/sign.yaml#/operations/sign/operation"),
        ]
        for label, ref in refs:
            # 正例：合法本地观察转写通过
            ok_bp = self.with_contract("/operations/sign/operation", fact_ref=ref)
            ok_bp["contracts"][0]["operation"]["source_ref"] = ref
            ok_got = self.collect(ok_bp)
            self.assertEqual(([], "ok"), (ok_got["problems"], ok_got["status"]), f"{label} 合法转写被误拦：{ok_got}")
            # 反例：冒充 human 或 authoritative 均被拦截
            for kind, strength in [("human", "observed"), ("system_design", "authoritative")]:
                with self.subTest(path_style=label, source_kind=kind, evidence_strength=strength):
                    bp = self.with_contract("/operations/sign/operation", fact_ref=ref)
                    bp["contracts"][0]["operation"]["source_ref"] = ref
                    bp["discovery"]["facts"][0]["provenance"] = {
                        "source_kind": kind, "source_ref": ref,
                        "observed_at": "2026-12-02T10:00:00+08:00",
                        "evidence_strength": strength, "extraction_method": "design-note",
                    }
                    got = self.collect(bp)
                    self.assertTrue(any("observed" in p and "sign.yaml" in p for p in got["problems"]), got["problems"])

    def test_a_pointer_the_authority_does_not_have_is_the_native_finding(self) -> None:
        got = self.collect(self.with_contract("/operations/refund/operation"))
        self.assertEqual("incomplete", got["status"])
        self.assertEqual(["blueprint_contract_authority_source_invalid"], [i["id"] for i in got["authorityIssues"]])
        self.assertEqual([None], [f["sha256"] for f in got["authorityFiles"]], "坏的契约权威不能给出可复用的摘要")
        self.assertTrue(any("契约权威" in p and "refund" in p for p in got["problems"]), got["problems"])

    def test_content_that_differs_from_its_authority_is_the_native_finding(self) -> None:
        got = self.collect(self.with_contract("/operations/sign/operation", version="v2"))
        self.assertEqual(["blueprint_contract_authority_mismatch"], [i["id"] for i in got["authorityIssues"]])

    def test_another_place_in_the_authority_file_is_named(self) -> None:
        got = self.collect(self.with_contract("/operations/sign/operation", fact_ref=f"{self.file}#/operations"))
        self.assertEqual("ok", got["status"])
        [problem] = got["problems"]
        self.assertIn("discovery.facts[f-op]", problem)
        self.assertIn("原生核过", problem)

    def test_the_authority_bytes_enter_the_identity(self) -> None:
        bp = self.with_contract("/operations/sign/operation")
        first = self.collect(bp)
        self.authority.write_bytes(("# 签约接口\n" + self.AUTHORITY).encode("utf-8"))
        again = self.collect(bp)
        self.assertEqual(([], []), (first["problems"], again["problems"]))
        self.assertNotEqual(first["identity"], again["identity"], "权威文件换了字节，来源身份没跟着变")

    def test_an_equivalent_path_the_native_loader_accepts_is_the_same_authority(self) -> None:
        """原生 loader 接受 `contracts/../contracts/sign.yaml` 这样的根内等价写法：它与标准写法是同一份权威文件、同一摘要、同一来源身份。"""
        pointer = "/operations/sign/operation"
        standard = self.collect(self.with_contract(pointer))
        bp = self.with_contract(pointer)
        bp["contracts"][0]["operation"]["source_ref"] = f"{self.base}/blueprint/contracts/../contracts/sign.yaml#{pointer}"
        equivalent = self.collect(bp)
        self.assertEqual(([], []), (equivalent["problems"], equivalent["authorityIssues"]))
        self.assertEqual([(self.file, f"sha256:{hashlib.sha256(self.AUTHORITY.encode('utf-8')).hexdigest()}")],
                         [(f["path"], f["sha256"]) for f in equivalent["authorityFiles"]], "等价写法的权威文件没进来源集合")
        self.assertEqual(standard["identity"], equivalent["identity"])

    def test_an_authority_outside_the_project_stays_the_native_finding(self) -> None:
        bp = self.with_contract("/operations/sign/operation")
        bp["contracts"][0]["operation"]["source_ref"] = "../outside/sign.yaml#/operations/sign/operation"
        got = self.collect(bp)
        self.assertEqual("incomplete", got["status"])
        self.assertEqual(["blueprint_contract_authority_source_invalid"], [i["id"] for i in got["authorityIssues"]])
        self.assertEqual([], got["authorityFiles"])

    def test_the_review_object_lists_the_authority_reached_by_an_equivalent_path(self) -> None:
        """独审对象是来源集合的直接读者：等价写法引到的权威文件照样进必读材料。"""
        probe = """
        const [access, review, root, feature, BLUEPRINT] = process.argv.slice(1);
        const fs = await import('node:fs');
        const path = await import('node:path');
        const file = path.join(root, 'doc', 'features', feature, 'blueprint', 'component-blueprint.yaml');
        fs.writeFileSync(file, BLUEPRINT);
        const { reviewObject } = await import(review);
        const object = reviewObject(root, feature, { withTask: false });
        fs.rmSync(file);
        process.stdout.write(JSON.stringify(object.rows.map(r => r.path)));
        """
        bp = self.with_contract("/operations/sign/operation")
        bp["contracts"][0]["operation"]["source_ref"] = f"{self.base}/blueprint/contracts/../contracts/sign.yaml#/operations/sign/operation"
        review = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "review-object.mjs"
        ext = self.root / "doc" / "extensions"
        (ext / "devops" / "knowledge").mkdir(parents=True, exist_ok=True)
        (ext / "manifest.yaml").write_text('schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n', encoding="utf-8")
        (ext / "devops" / "manifest.yaml").write_text('schema_version: "2.0"\nkind: plugin\nname: devops\nversion: "2.0.9"\n', encoding="utf-8")
        (ext / "devops" / "knowledge" / "manifest.yaml").write_text("entries: []\n", encoding="utf-8")   # 审查对象要列激活清单；本例不涉知识
        proc = subprocess.run(["node", "--input-type=module", "-e", probe, ACCESS.resolve().as_uri(), review.resolve().as_uri(),
                               str(self.root), self.feature, json.dumps(bp, ensure_ascii=False)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn(self.file, json.loads(proc.stdout), "独审必读材料里没有等价写法引到的权威文件")

    def test_a_read_after_an_edit_in_the_same_process_sees_the_new_bytes(self) -> None:
        """同一进程里先读、改了权威文件再读：后一次按此刻的字节，不沿用前一次的结果。"""
        probe = """
        const [access, root, feature, file, bp, extra] = process.argv.slice(1);
        const fs = await import('node:fs');
        const path = await import('node:path');
        const canonical = path.join(root, 'doc', 'features', feature, 'blueprint', 'component-blueprint.yaml');
        fs.writeFileSync(canonical, bp);
        const { readBlueprint } = await import(access);
        const sha = () => readBlueprint(root, feature, 'draft', feature).source_index.authorityFiles.map(f => f.sha256);
        const before = sha();
        fs.writeFileSync(path.join(root, ...file.split('/')), extra + fs.readFileSync(path.join(root, ...file.split('/')), 'utf8'));
        process.stdout.write(JSON.stringify({ before, after: sha() }));
        """
        bp = json.dumps(self.with_contract("/operations/sign/operation"), ensure_ascii=False)
        proc = subprocess.run(["node", "--input-type=module", "-e", probe, ACCESS.resolve().as_uri(), str(self.root), self.feature,
                               self.file, bp, "# 签约接口\n"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual([f"sha256:{hashlib.sha256(self.AUTHORITY.encode('utf-8')).hexdigest()}"], got["before"])
        self.assertEqual([f"sha256:{hashlib.sha256(('# 签约接口' + chr(10) + self.AUTHORITY).encode('utf-8')).hexdigest()}"], got["after"])


class ACitedCurrentDraftStaysAtItsVersion(HandoverCase):
    """作者按当前阅读稿 `RR/prd.md#节` 写需求条目：补出的引用指当时那一版聚合稿的稳定副本与它固定的组成；
    之后一份原件换版，当前稿换成新的一版，旧条目与旧支撑引用仍读旧正文、展开旧组成，新条目指新的一版。
    设计引用当前位置不算依据，报出它此刻对应的稳定文件。"""

    PROBE = """
    const [access, root, feature, BLUEPRINT] = process.argv.slice(1);
    const fs = await import('node:fs');
    const path = await import('node:path');
    const file = path.join(root, 'doc', 'features', feature, 'blueprint', 'component-blueprint.yaml');
    if (fs.existsSync(file)) throw new Error(`${file} 已有蓝图，探针不覆盖`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, BLUEPRINT);
    const { readBlueprint } = await import(access);
    const read = readBlueprint(root, feature, 'draft', feature);
    fs.rmSync(file);
    if (!fs.readdirSync(path.dirname(file)).length) fs.rmdirSync(path.dirname(file));
    if (read.status !== 'ok') throw new Error(`蓝图读不过：${JSON.stringify(read.issues)}`);
    const out = read.source_index;
    const own = out.requirements[0] ?? { versions: [], files: [] };
    process.stdout.write(JSON.stringify({ problems: out.problems, versions: own.versions, files: own.files.map(f => f.path) }));
    """

    LIMIT = "# 限额\n\n## 单笔\n\n单笔上限 {} 元。\n"

    def collect(self, items: list[dict], support: str | None = None) -> dict:
        prov = {"source_kind": "requirement_reading", "source_ref": support, "observed_at": "2026-11-02T10:00:00+08:00",
                "evidence_strength": "observed", "extraction_method": "read-source"}
        bp = {"blueprint_id": self.feature, "discovery": {"inputs": {"current_scope_items": items}, "conflicts": [],
                                                          "facts": [{"fact_id": "f-limit", "provenance": prov}] if support else []}}
        proc = subprocess.run(["node", "--input-type=module", "-e", self.PROBE, ACCESS.resolve().as_uri(), str(self.root),
                               self.feature, json.dumps(bp, ensure_ascii=False)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def current(self) -> dict:
        """材料索引里当前稿 `RR/prd.md` 那一行（会换版的当前位置）。"""
        return next(r for r in registry.read(self.feature_root)["files"] if r["path"] == "RR/prd.md")

    def test_the_cited_version_and_its_components_survive_a_new_version(self) -> None:
        self.ready()
        self.seed({"RR/限额.md": (self.LIMIT.format(500), "RR")})
        [old] = self.scoped([item("RR/prd.md#单笔")])["current_scope_items"]
        alias = self.current()
        stable = alias["reference"]["path"]
        self.assertEqual(f"doc/features/{FEATURE}/{stable}#单笔", old["source_ref"], "条目指了会换版的当前稿")
        self.assertEqual(f"draft:RR/prd.md@v{alias['version']}", old["provenance"]["source_revision"])
        self.assertIn("单笔上限 500 元", (self.feature_root / stable).read_text(encoding="utf-8"))
        support = f"doc/features/{FEATURE}/{stable}#背景"
        first = self.collect([old], support)
        self.assertEqual([], first["problems"])
        self.assertIn("限额-v1", first["versions"], "聚合稿的组成没展开")

        self.seed({"RR/限额.md": (self.LIMIT.format(800), "RR")})
        self.assertNotEqual(stable, self.current()["reference"]["path"], "原件换版后当前稿没换成新的一版")
        again = self.collect([old], support)
        self.assertEqual([], again["problems"], "旧引用在材料换版后读不了")
        self.assertEqual(first["versions"], again["versions"], "旧引用展开到了新的组成")
        self.assertIn("单笔上限 500 元", (self.feature_root / stable).read_text(encoding="utf-8"), "旧稳定副本被改了")
        [new] = self.scoped([item("RR/prd.md#单笔")])["current_scope_items"]
        self.assertNotEqual(old["source_ref"], new["source_ref"])
        latest = self.collect([new])
        self.assertIn("限额-v2", latest["versions"])
        self.assertNotIn("限额-v1", latest["versions"])

    def test_a_design_reference_to_the_current_draft_names_its_stable_file(self) -> None:
        self.ready()
        [scoped] = self.scoped([item("RR/prd.md#背景")])["current_scope_items"]
        got = self.collect([scoped], f"doc/features/{FEATURE}/RR/prd.md#背景")
        [problem] = got["problems"]
        self.assertIn("f-limit", problem)
        self.assertIn(self.current()["reference"]["path"], problem, "没指出当前位置对应的稳定文件")


class DirectOriginalsAreCitedAtTheirVersions(HandoverCase):
    """直接写在 RR/SR/AR 的原文：同一批里互相链接时，阅读稿链对方这一批的版本，与先后无关；被链的那份换版，旧版仍读旧正文。
    设计引用的图按用途归集：采用的图进采用，冲突依据直接引或经它的文稿链到的图进冲突核源，不凭空变成采用。"""

    PROBE = """
    const [access, root, feature, BLUEPRINT] = process.argv.slice(1);
    const fs = await import('node:fs');
    const path = await import('node:path');
    const file = path.join(root, 'doc', 'features', feature, 'blueprint', 'component-blueprint.yaml');
    if (fs.existsSync(file)) throw new Error(`${file} 已有蓝图，探针不覆盖`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, BLUEPRINT);
    const { readBlueprint } = await import(access);
    const read = readBlueprint(root, feature, 'draft', feature);
    fs.rmSync(file);
    if (!fs.readdirSync(path.dirname(file)).length) fs.rmdirSync(path.dirname(file));
    if (read.status !== 'ok') throw new Error(`蓝图读不过：${JSON.stringify(read.issues)}`);
    const out = read.source_index;
    const own = out.requirements[0] ?? { files: [], conflictFiles: [] };
    process.stdout.write(JSON.stringify({ problems: out.problems, files: own.files.map(f => f.path),
      conflictFiles: own.conflictFiles.map(f => f.path) }));
    """

    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        ensure_framework(self.root)
        self.feature_root = self.root / "doc" / "features" / self.feature
        (self.feature_root / "inbox").mkdir(parents=True)
        self.src = self.feature_root / "AR" / "story-src"
        self.base = f"doc/features/{self.feature}"

    def give(self, files: dict[str, str | bytes]) -> None:
        """直接写进需求目录（不经收件箱），再经真实导入器登记。"""
        for rel, body in files.items():
            (self.feature_root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.feature_root / rel).write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
        importer.cmd_import(self.feature_root, self.root)

    def latest(self, rel: str) -> dict:
        return next(s for s in registry.read(self.feature_root)["sources"] if s["source_id"] == f"direct:{rel}")["versions"][-1]

    def collect(self, items: list[dict], support: list[str] = (), conflicts: list[str] = ()) -> dict:
        prov = lambda ref: {"source_kind": "requirement_reading", "source_ref": ref, "observed_at": "2026-11-02T10:00:00+08:00",  # noqa: E731
                            "evidence_strength": "observed", "extraction_method": "read-source"}
        bp = {"blueprint_id": self.feature, "discovery": {
            "inputs": {"current_scope_items": items},
            "facts": [{"fact_id": f"f-{i}", "provenance": prov(ref)} for i, ref in enumerate(support)],
            "conflicts": [{"sources": [{"source_ref": ref} for ref in conflicts], "owner": "需求负责人"}] if conflicts else []}}
        proc = subprocess.run(["node", "--input-type=module", "-e", self.PROBE, ACCESS.resolve().as_uri(), str(self.root),
                               self.feature, json.dumps(bp, ensure_ascii=False)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def test_a_link_between_direct_originals_reads_the_linked_version(self) -> None:
        self.give({"RR/prd.md": "# 产品需求\n\n## 背景\n\n分工见[系统设计](../SR/design.md#分工)。\n",
                   "SR/design.md": "# 系统设计\n\n## 分工\n\n钱包发起签约。\n"})
        [old] = self.scoped([item("RR/prd.md#背景")])["current_scope_items"]
        first = self.collect([old])
        self.assertEqual([], first["problems"], "同一批登记的直接原文链到了会换版的当前位置")
        sr_v1 = f"{self.base}/{self.latest('SR/design.md')['readable']['path']}"
        self.assertIn(sr_v1, first["files"], "链到的系统设计没随采用展开")
        self.assertIn("钱包发起签约", (self.root / sr_v1).read_text(encoding="utf-8"))

        self.give({"SR/design.md": "# 系统设计\n\n## 分工\n\n钱包发起并确认签约。\n"})
        sr_v2 = f"{self.base}/{self.latest('SR/design.md')['readable']['path']}"
        self.assertNotEqual(sr_v1, sr_v2)
        again = self.collect([old])
        self.assertEqual([], again["problems"])
        self.assertIn(sr_v1, again["files"], "旧引用展开到了新版本")
        self.assertNotIn(sr_v2, again["files"])
        self.assertIn("钱包发起签约", (self.root / sr_v1).read_text(encoding="utf-8"), "旧版正文被改了")
        [new] = self.scoped([item("RR/prd.md#背景")])["current_scope_items"]
        self.assertNotEqual(old["source_ref"], new["source_ref"], "被链的原文换版，链它的阅读稿没出新版本")
        self.assertIn(sr_v2, self.collect([new])["files"])

    READERS = """
    const [core, root, feature] = process.argv.slice(1);
    const { createContext } = await import(new URL('context.mjs', core));
    const { adoptedUpstreamTexts, upstreamDocs } = await import(new URL('sources.mjs', core));
    const ctx = createContext({ feature, projectRoot: root });
    process.stdout.write(JSON.stringify({ texts: adoptedUpstreamTexts(ctx), docs: upstreamDocs(ctx).map(([, , rel]) => rel) }));
    """

    def test_two_direct_originals_of_the_same_name_stay_apart(self) -> None:
        """SR/design.md 与 AR/design.md 同一批直接给出、主名相同：各是各的来源版本；设计只采用开发需求时，
        Story 读上游正文与上游图的读者都不把系统设计算作采用。"""
        self.give({"SR/design.md": "# 系统设计\n\n## 分工\n\n云侧负责扣款。\n",
                   "AR/design.md": "# 开发需求\n\n## 范围\n\n钱包发起签约。\n"})
        sr, ar = self.latest("SR/design.md"), self.latest("AR/design.md")
        self.assertNotEqual(sr["dir"], ar["dir"], "两份直接原文的版本身份相同")
        [scoped] = self.scoped([item("AR/design.md#范围")])["current_scope_items"]
        design_kit.install_blueprint(self.root, self.feature, ACCESS, items=[scoped], support=[])
        proc = subprocess.run(["node", "--input-type=module", "-e", self.READERS,
                               (STORY_SCRIPTS / "story").resolve().as_uri() + "/", str(self.root), self.feature],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertTrue(any("钱包发起签约" in text for text in got["texts"]), "采用的开发需求没交给上游正文的读者")
        self.assertFalse(any("云侧负责扣款" in text for text in got["texts"]), "没被采用的系统设计算成了采用的上游正文")
        self.assertEqual([], got["docs"], "没被采用的系统设计进了上游图的读者")

    def test_pictures_follow_the_use_they_were_cited_for(self) -> None:
        picture = self.feature_root / "assets" / "ux" / "界面.png"
        picture.parent.mkdir(parents=True, exist_ok=True)
        picture.write_bytes(b"\x89PNG\r\n\x1a\nui")
        self.give({"RR/prd.md": "# 产品需求\n\n## 背景\n\n签约。\n",
                   "AR/design.md": "# 开发需求\n\n## 界面\n\n![界面](../assets/ux/界面.png)\n"})
        [scoped] = self.scoped([item("RR/prd.md#背景")])["current_scope_items"]
        shown = f"{self.base}/{self.latest('AR/design.md')['images'][0]['path']}"
        reading = f"{self.base}/{self.latest('AR/design.md')['readable']['path']}"
        direct = self.collect([scoped], conflicts=[shown])
        self.assertEqual([], direct["problems"])
        self.assertIn(shown, direct["conflictFiles"], "冲突依据直接引的图没进冲突核源")
        self.assertNotIn(shown, direct["files"], "只作冲突依据的图变成了采用")
        linked = self.collect([scoped], conflicts=[reading])
        self.assertEqual([], linked["problems"])
        self.assertTrue({reading, shown} <= set(linked["conflictFiles"]), "冲突文稿链到的图没随冲突核源交出")
        self.assertNotIn(shown, linked["files"])
        used = self.collect([scoped], support=[shown])
        self.assertIn(shown, used["files"], "设计引用的图没进采用")
        self.assertNotIn(reading, used["files"], "引了文稿里的一张图，把整份文稿都算成了采用")


def yaml_scope(root: Path, feature: str) -> list[dict]:
    """蓝图里的原生需求条目（夹具写成单行 JSON）。"""
    text = (root / "doc" / "features" / feature / "blueprint" / "component-blueprint.yaml").read_text(encoding="utf-8")
    line = next(l for l in text.splitlines() if l.strip().startswith("current_scope_items:"))
    return json.loads(line.split(":", 1)[1])


class RegistrationRunsTheRealChecker(HandoverCase):
    """成文态登记的结论，就是 `story-build` 这一次的结论：跑不起来与没通过必须分得开。"""

    def test_the_checker_runs_and_its_own_finding_is_the_verdict(self) -> None:
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        (self.feature_root / "AR" / "story.md").write_text("# 随手写的一行\n", encoding="utf-8")
        proc = self.flow("story")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        error = json.loads(proc.stdout[proc.stdout.index("{"):])["error"]
        self.assertNotIn("Cannot find module", error, "node 找不到 story-build.mjs——公共 CLI 的定位错了")
        self.assertIn("[story-build]", error, "登记没把 story-build 的结论带出来，只报了自己跑不通")
        self.assertEqual("gathering", self.contract()["status"], "检查没通过却记了成文态")


class StoryQuestioningGateAndClarificationGuards(HandoverCase):
    """2.0.9 S02：蓝图独立质询成文门、未登记手写人答拦截、自建设计记录降权与交付分流定句。"""

    def _mutate_blueprint(self, mutate) -> None:
        import yaml  # noqa: PLC0415
        bp_path = self.feature_root / "blueprint" / "component-blueprint.yaml"
        doc = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        mutate(doc)
        bp_path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        design_kit.render_projection(self.root, self.feature, ACCESS)

    def _skeleton(self) -> subprocess.CompletedProcess:
        for rel, body in [
            ("doc/extensions/manifest.yaml", 'schema_version: "2.0"\nkind: host\nplugins: {}\n'),
            ("doc/extensions/devops/manifest.yaml", 'schema_version: "2.0"\nkind: plugin\nname: devops\nversion: "2.0.9"\n'),
            ("doc/extensions/devops/knowledge/manifest.yaml", "entries: []\n"),
        ]:
            p = self.root / rel
            if not p.is_file():
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
        return subprocess.run(
            ["node", str(STORY_SCRIPTS / "story-build.mjs"), "skeleton",
             "--feature", self.feature, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)

    def test_zero_questioning_blueprint_is_blocked_at_status_and_skeleton(self) -> None:
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        self._mutate_blueprint(lambda d: d["review_summary"].pop("questioning", None))
        status = self.ok("status")
        self.assertEqual(("waiting_for_design", "question_blueprint"), (status["state"], status["next"]))
        self.assertIn("独立质询", status["action"])
        proc = self._skeleton()
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("独立质询", proc.stdout + proc.stderr)

    def test_self_asserted_root_questions_complete_with_blocker_is_blocked(self) -> None:
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        def add_blocker(d: dict) -> None:
            d["review_summary"]["admission"]["root_questions_complete"] = True
            d["review_summary"]["questioning"]["items"][0]["disposition"] = "blocker"
            d["review_summary"]["questioning"]["items"][0]["answer"] = "写操作三态混同"
        self._mutate_blueprint(add_blocker)
        status = self.ok("status")
        self.assertEqual(("waiting_for_design", "question_blueprint"), (status["state"], status["next"]))
        self.assertIn("blocker", status["action"])
        proc = self._skeleton()
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("blocker", proc.stdout + proc.stderr)

    def test_questioned_blueprint_with_external_open_decision_passes_to_skeleton(self) -> None:
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        def add_open_decision(d: dict) -> None:
            d["review_summary"]["admission"]["status"] = "blocker"
            d["decisions_and_gaps"]["gaps"].append({
                "gap_id": "gap-ext-push", "title": "外部推送接口待提供", "status": "open_decision",
                "knowledge_state": "unknown", "owner": "cloud-team", "needed_by": "future-release",
                "unlock_condition": "云侧提供正式推送协议",
                "provenance": d["provenance"], "verification_refs": ["verify:gap-ext-push"],
            })
            d["review_summary"]["questioning"]["items"][0]["disposition"] = "open_decision"
        self._mutate_blueprint(add_open_decision)
        status = self.ok("status")
        self.assertEqual(("ready_to_write", "story_skeleton"), (status["state"], status["next"]))
        proc = self._skeleton()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def test_handwritten_answer_file_is_rejected_at_round_status_materials_and_skeleton(self) -> None:
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        # 先经正式 decide 记一笔合法回答并导出 v1，确认合法导出与补导出照常工作
        materials_before = (self.feature_root / "AR" / "story-src" / "materials.json").read_bytes()
        stray = self.feature_root / "AR" / "story-src" / "answers" / "人工答复-v2.md"
        stray.parent.mkdir(parents=True, exist_ok=True)
        stray.write_text("# 私自手写人答\n", encoding="utf-8")
        # R2：round 写入前即拦截，不改写 materials.json
        rnd = self.flow("round")
        self.assertEqual(1, rnd.returncode, rnd.stdout + rnd.stderr)
        self.assertIn("人工答复-v2.md", rnd.stdout + rnd.stderr)
        self.assertEqual(materials_before, (self.feature_root / "AR" / "story-src" / "materials.json").read_bytes())
        # R2：普通 status（不带 --materials）同样拦截，不放行 story_skeleton
        plain = self.ok("status")
        self.assertEqual("fix_material_gaps", plain["next"], plain)
        self.assertIn("人工答复-v2.md", plain["action"])
        mat = self.ok("status", "--materials")
        self.assertFalse(mat["required_answers"]["in_sync"])
        self.assertTrue(any("人工答复-v2.md" in p for p in mat["required_answers"]["problems"]))
        proc = self._skeleton()
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("人工答复-v2.md", proc.stdout + proc.stderr)
        # 移除手写文件后 round 与 status 正常恢复
        stray.unlink()
        self.ok("round")
        recovered = self.ok("status")
        self.assertEqual(("ready_to_write", "story_skeleton"), (recovered["state"], recovered["next"]))

    def test_s14_r1_runtime_changed_not_applicable_passes_and_missing_required_flow_blocks(self) -> None:
        """S14 R1：runtime=changed 时复用原生触发/豁免判断——六项均不适用且有合法 not_applicable 证据放行；触发却缺流阻断。"""
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        triggers = (
            "persistent_or_remote_ui", "multiple_consumers",
            "background_system_external_scheduled_write", "cold_start_resume_mount_account_switch",
            "user_mutation_refreshes_other_consumers", "cache_sync_freshness_consistency_process_recreation",
        )
        # 1) 合法不适用：六项均为 applies=false + 有效 not_applicable disposition → 放行进 story_skeleton
        def make_na(d: dict) -> None:
            src_ref = d["discovery"]["inputs"]["current_scope_items"][0]["source_ref"]
            rt = next(v for v in d["design_views"] if v["view_id"] == "runtime")
            rt["applicability"] = "applicable"
            rt["evolution_impact"] = "changed"
            rt["target_state"] = "HomeRepository loads data on page mount and on visible."
            rt["delta"] = "Trigger refresh when home becomes visible."
            rt.pop("unchanged_evidence", None)
            if not rt.get("nodes"):
                base_node = dict(d["design_views"][0]["nodes"][0])
                base_node["node_id"] = "rt-entry"
                base_node["design_basis_refs"] = ["view:logical/node:wallet-balance"]
                rt["nodes"] = [base_node]
            rt["runtime_data_flows"] = []
            rt["runtime_data_flow_disposition"] = {
                "status": "not_applicable",
                "evidence_refs": [src_ref],
                "retrigger_condition": "新增持久化缓存或跨页共享状态时重评",
            }
            d.setdefault("app_lens", {})["runtime_flow_trigger_assessment"] = {
                k: {"applies": False, "evidence_refs": [src_ref]} for k in triggers
            }
        self._mutate_blueprint(make_na)
        st_ok = self.ok("status")
        self.assertEqual(("ready_to_write", "story_skeleton"), (st_ok["state"], st_ok["next"]), st_ok)
        sk_ok = self._skeleton()
        self.assertEqual(0, sk_ok.returncode, sk_ok.stdout + sk_ok.stderr)

        # 2) 应有流却缺流：一项 applies=true 且 runtime_data_flows 为空 → 原生 runtime_flow_required 阻断
        def make_required_missing(d: dict) -> None:
            d["app_lens"]["runtime_flow_trigger_assessment"]["persistent_or_remote_ui"]["applies"] = True
        self._mutate_blueprint(make_required_missing)
        st_bad = self.ok("status")
        self.assertEqual(("waiting_for_design", "question_blueprint"), (st_bad["state"], st_bad["next"]), st_bad)
        self.assertIn("runtime_flow_required", st_bad["action"])
        sk_bad = self._skeleton()
        self.assertEqual(1, sk_bad.returncode, sk_bad.stdout + sk_bad.stderr)
        self.assertIn("runtime_flow_required", sk_bad.stdout + sk_bad.stderr)

    def test_s15_r2_partial_answer_export_recovers_on_round_and_tampered_blocks(self) -> None:
        """S15 R2：正式 decide 写出 JSON 后写 Markdown 失败中断 → 公开 round 可幂等续写同一版本、不重问不开新轮；篡改字节仍拦。"""
        from unittest import mock  # noqa: PLC0415
        from materials import answers as answers_mod  # noqa: PLC0415
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        # 在 story-flow.json 写入一笔合法设计问答答复（模拟 decide 已记入流程契约、进入导出阶段）
        flow_path = self.feature_root / "AR" / "story-src" / "story-flow.json"
        flow_doc = json.loads(flow_path.read_text(encoding="utf-8"))
        round_before = flow_doc["rounds"][-1]["round"]
        flow_doc["rounds"][-1].setdefault("answers", []).append({
            "ask_id": "ask-q1", "item_id": "q1", "question": "离线撤销宽限期如何处理？",
            "options": ["48小时"], "reply": "采用48小时宽限期", "at": "2026-12-02T10:00:00+08:00",
            "source_ref": "human",
        })
        flow_path.write_text(json.dumps(flow_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        # 模拟 export：第一件 .json 成功写盘，第二件 .md 触发写盘异常，留下未登记的半截官方 .json
        real_write_once = importer.write_once
        calls = {"n": 0}
        def fail_second(root_arg, rel_arg, data_arg):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("模拟磁盘写 Markdown 失败")
            return real_write_once(root_arg, rel_arg, data_arg)
        stored = registry.load(self.feature_root)
        with mock.patch.object(importer, "write_once", side_effect=fail_second):
            with self.assertRaises(OSError):
                answers_mod.export(self.feature_root, stored)
        # 确认盘上存在未登记但字节完全匹配的官方 .json，且无 .md
        ans_dir = self.feature_root / "AR" / "story-src" / "answers"
        jsons = sorted(ans_dir.glob("人工答复-v*.json"))
        self.assertTrue(jsons, "预期首件官方 JSON 已写盘")
        partial_json = jsons[-1]
        partial_md = partial_json.with_suffix(".md")
        self.assertFalse(partial_md.exists())
        # status --materials 应只报导出落后、不误判官方半截 JSON 为手写件
        mat = self.ok("status", "--materials")
        self.assertFalse(mat["required_answers"]["in_sync"])
        self.assertFalse(any("未登记手写人答文件" in p for p in mat["required_answers"]["problems"]), mat["required_answers"])
        # 恢复写盘后跑公开 round：成功补齐同一版本 .md 并登记，不重开轮次
        rnd = self.ok("round")
        self.assertEqual(round_before, rnd["round"])
        self.assertTrue(partial_md.is_file(), "公开 round 应补齐同一版本 .md")
        mat_after = self.ok("status", "--materials")
        self.assertTrue(mat_after["required_answers"]["in_sync"], mat_after["required_answers"])
        # 反例：若在同一目录写入内容篡改/未登记的新文件，round 与 status 仍坚决拦住
        tampered = ans_dir / "人工答复-v99.json"
        tampered.write_text('{"forged": true}\n', encoding="utf-8")
        self.assertEqual(1, self.flow("round").returncode)
        self.assertEqual("fix_material_gaps", self.ok("status")["next"])

    def test_unregistered_design_file_cannot_claim_human_or_authoritative(self) -> None:
        self.ready()
        design_kit.install_blueprint(self.root, self.feature, ACCESS)
        note = self.feature_root / "blueprint" / "decisions" / "ruling.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("# 自建设计笔记\n", encoding="utf-8")
        rels = [
            f"doc/features/{self.feature}/blueprint/decisions/ruling.md",
            f"doc/features/{self.feature}/blueprint/decisions/../decisions/ruling.md",
        ]
        for rel in rels:
            for kind, strength in [("human", "observed"), ("design_note", "authoritative")]:
                with self.subTest(rel=rel, source_kind=kind, evidence_strength=strength):
                    def set_ref(d: dict, r=rel, k=kind, s=strength) -> None:
                        d["decisions_and_gaps"]["decisions"][0]["provenance"] = {
                            "source_kind": k, "source_ref": r,
                            "observed_at": "2026-12-02T10:00:00+08:00",
                            "evidence_strength": s, "extraction_method": "design-note",
                        }
                    self._mutate_blueprint(set_ref)
                    status = self.ok("status")
                    self.assertEqual("design_blueprint", status["next"])
                    self.assertIn("observed", status["action"])
                    sk = self._skeleton()
                    self.assertEqual(1, sk.returncode, sk.stdout + sk.stderr)
                    self.assertIn("observed", sk.stdout + sk.stderr)

    def test_locked_prompt_sentences_and_delivery_output(self) -> None:
        for rel in ["hooks/blueprint/reviewer.md", "hooks/blueprint/author.md"]:
            text = (DEV_EXT / "base" / rel).read_text(encoding="utf-8")
            self.assertIn("质询处置分界", text)
            self.assertIn("open_decision", text)
            self.assertIn("blocker", text)
        design_text = (DEV_EXT / "base" / "skills/story/phases/design.md").read_text(encoding="utf-8")
        self.assertIn("禁止手写 `AR/story-src/answers/` 或拿自建设计笔记冒充人答，统一转入 `/story update`", design_text)
        skill_text = (DEV_EXT / "base" / "skills/story/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("统一转入 `/story update`", skill_text)
        self.assertIn("phases/design.md", skill_text)
        probe = (
            "const [mod, root, feat] = process.argv.slice(1);"
            "const { deliveryNextSteps } = await import(mod);"
            "const path = await import('node:path');"
            "const ctx = { args: { feature: feat }, featureRoot: path.join(root, 'doc', 'features', feat), "
            "flowPath: path.join(root, 'doc', 'features', feat, 'AR', 'story-src', 'story-flow.json') };"
            "process.stdout.write(deliveryNextSteps(ctx));"
        )
        self.ready()
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", probe,
             (STORY_SCRIPTS / "story" / "delivery.mjs").resolve().as_uri(), str(self.root), self.feature],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("转入 /story update", proc.stdout)
        self.assertIn("不手写人答", proc.stdout)


class Batch01PlanClosureAndLockedContracts(unittest.TestCase):
    """2.0.9 S04 与 01 批端到端离线组合回放：
    1) phase-closure.md / plan/author.md 关键定句与机制层零业务过拟合；
    2) 未冻结 CU（含 event 统计点与真实工程事实/埋点上下篇）→ --freeze-scope --out UTF-8 落盘 →
       作者/Verifier 双端同源送达 → 首次 Plan 失败触发原生 run_verifier_for_repair（保留 req1 与共用入口置顶提示）→
       合法共用方法不硬拦 → 阶段内修齐（不重跑 --prepare-run/--overwrite、冻结范围零漂移）→
       重跑 harness 签发新绑定 req2 → 替身 PASS 回件 → check-receipt 收口 closed。
    """

    def test_s04_locked_prompts_and_zero_overfitting(self) -> None:
        closure = (DEV_EXT / "base" / "skills" / "story" / "reference" / "phase-closure.md").read_text(encoding="utf-8")
        for needle in (
            "run_verifier_for_repair",
            "读取当前回执的 `NEXT:`，按其中的请求对当前对象做阶段诊断或复核",
            "完整重跑当前阶段 harness，再按新回执对修订对象派审、核验并收口",
            "初始化时内联文字用 `--requirement`，需求文件用 `--requirement-file`",
            "禁止回调 `--prepare-run` 或以 `--overwrite` 覆写候选",
        ):
            self.assertIn(needle, closure)

        plan_author = (DEV_EXT / "base" / "hooks" / "plan" / "author.md").read_text(encoding="utf-8")
        for needle in (
            "外部能力尚未就绪时，依据当前蓝图、有效验收、项目事实与适用规约，写清本期获准的实现、可用边界、缺口责任方和解锁条件",
            "将本端已承诺且可达的分支落到契约实体和方案：说明触发条件、结果与可验证行为，按实际义务写清恢复、隔离或清理",
            "本 CU 承接统计点时，依激活知识把每种适用结果落实到实际构造、结算责任和验证",
        ):
            self.assertIn(needle, plan_author)
        for forbidden in ("SEC-01", "chartBuilder", "settle<结果>", "ShareDraftStore", "AssetStoreKit"):
            self.assertNotIn(forbidden, plan_author, f"机制层 plan/author.md 不得硬编码示例专名 {forbidden}")

    def test_batch01_cu_freeze_dual_knowledge_first_fail_repair_to_closed(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import yaml  # noqa: PLC0415
        import test_blueprint_case_closure as bcc  # noqa: PLC0415

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "p"
        shared_state.copy_tree(bcc._pre_accepted_plan_tree(), root)
        bcc.private_harness_state(root)
        # 确保 demo 的工程事实（无受保护存储封装等）与埋点上下篇知识存在于消费工程并启用
        demo_know = REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "knowledge"
        target_know = root / "doc" / "extensions" / "devops" / "knowledge"
        shutil.copytree(demo_know, target_know, dirs_exist_ok=True)
        # 将蓝图加上归属本 CU 的 event 统计点明细，并重算原生指纹与 CU 引用 sha256
        bp_path = root / "doc" / "features" / bcc.BLUEPRINT / "blueprint" / "component-blueprint.yaml"
        unit = root / "doc" / "features" / bcc.BLUEPRINT / bcc.UNIT
        cu_path = unit / "change-unit.yaml"
        old_cu_ref = yaml.safe_load(cu_path.read_text(encoding="utf-8"))["component_blueprint_ref"]
        bp_doc = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        bp_doc["story_details"] = [{
            "id": "detail-balance-refresh-event", "kind": "event", "title": "首页余额刷新成功率",
            "evidence_refs": ["view:logical/node:wallet-balance"],
            "body": (
                "定义：余额刷新结果上报统计。\n\n"
                "| 统计点 | 触发动作 | 适用结果 |\n|---|---|---|\n"
                "| 余额刷新 / 发起 | 返回首页触发 | 发起 |\n"
                "| 余额刷新 / 结算 | 服务返回或超时 | 成功、失败 |\n"
            ),
        }]
        bp_path.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        fp_cmd = subprocess.run(
            ["node", "-e",
             "const ts=require('ts-node'); ts.register({transpileOnly:true});"
             "const fs=require('fs'), y=require('yaml');"
             "const u=require('./scripts/utils/design-repair-unattended');"
             "const bp=y.parse(fs.readFileSync(process.argv[1],'utf8'));"
             "u.refreshBlueprintFingerprints(bp);"
             "fs.writeFileSync(process.argv[1], y.stringify(bp), 'utf8');",
             str(bp_path)],
            cwd=str(root / "framework" / "harness"),
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(0, fp_cmd.returncode, fp_cmd.stdout + fp_cmd.stderr)
        new_fp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))["source_fingerprint"]
        new_sha = f"sha256:{hashlib.sha256(bp_path.read_bytes()).hexdigest()}"
        for p in unit.rglob("*"):
            if p.is_file() and p.suffix in (".yaml", ".json"):
                txt = p.read_text(encoding="utf-8")
                updated = txt.replace(old_cu_ref["source_fingerprint"], new_fp).replace(old_cu_ref["artifact_sha256"], new_sha)
                if updated != txt:
                    p.write_text(updated, encoding="utf-8")

        # 准备候选范围与 plan 原生设计输入（不提前冻结）
        scope = bcc.native_cli(
            root, "scripts/goal-mode-entry.ts", "--project-root", str(root),
            "--framework-root", str(root / "framework"), "--feature", bcc.CU,
            "--prepare-scope", "--completion-target", "request",
            "--requested-results", "返回首页余额刷新的 Plan", "--requested-results", "plan.md",
            "--requested-phases", "plan", "--requirement-file", bcc.REQUIREMENT,
        )
        self.assertEqual(0, scope.returncode, scope.stdout[-1200:] + scope.stderr[-600:])
        prep = bcc.native_cli(
            root, "scripts/prepare-blueprint-design.ts", "--feature", bcc.CU, "--phase", "plan",
            "--project-root", str(root), "--framework-root", str(root / "framework"),
        )
        self.assertEqual(0, prep.returncode, prep.stdout[-1200:] + prep.stderr[-600:])
        (root / "framework.local.json").write_text(
            json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8",
        )
        self.assertFalse((unit / "execution-scope.json").exists(), "冻结前不得存在 execution-scope.json")

        # 1) S03：唯一冻结入口 → UTF-8 --out 落盘 → 作者/Verifier 双端送达工程事实与埋点下篇
        kt_script = str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs")
        kt_freeze = subprocess.run(
            ["node", kt_script, "--project-root", str(root), "--feature", bcc.CU, "--freeze-scope"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
        self.assertEqual(0, kt_freeze.returncode, kt_freeze.stdout + kt_freeze.stderr)
        self.assertTrue((unit / "execution-scope.json").is_file(), "--freeze-scope 应创建 execution-scope.json")
        scope_bytes_frozen = (unit / "execution-scope.json").read_bytes()
        kt_rel_out = f"doc/features/{bcc.BLUEPRINT}/{bcc.UNIT}/plan/knowledge-task.md"
        kt_author = subprocess.run(
            ["node", kt_script, "--project-root", str(root), "--feature", bcc.CU,
             "--action", "plan", "--audience", "author", "--out", kt_rel_out],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
        self.assertEqual(0, kt_author.returncode, kt_author.stdout + kt_author.stderr)
        author_text = (root / kt_rel_out).read_text(encoding="utf-8")
        self.assertIn("facts/engineering-capabilities.md", author_text)
        self.assertIn("facts/event-tracking.md", author_text)
        self.assertIn("下篇", author_text)
        kt_rev = subprocess.run(
            ["node", kt_script, "--project-root", str(root), "--feature", bcc.CU,
             "--action", "plan", "--audience", "reviewer"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, kt_rev.returncode, kt_rev.stdout + kt_rev.stderr)
        self.assertIn("facts/engineering-capabilities.md", kt_rev.stdout)
        self.assertIn("facts/event-tracking.md", kt_rev.stdout)

        # 2) 写契约（含共享入口与分结果方法）与首次含显式空「结果」列 + 共用责任方法的 plan.md → 触发 run_verifier_for_repair
        bcc.APlanClosesThroughTheNativeRequest.author(root, unit)
        contracts = yaml.safe_load((unit / "contracts.yaml").read_text(encoding="utf-8"))
        contracts.setdefault("interfaces", []).append({
            "class": "BalanceAnalytics",
            "file": "02-Feature/WalletMain/src/main/ets/analytics/BalanceAnalytics.ets",
            "methods": [
                {"name": "report", "description": "统计事件统一分发入口"},
                {"name": "settleStart", "description": "余额刷新发起统计结算"},
                {"name": "settleResult", "description": "余额刷新结果统计结算"},
            ],
        })
        (unit / "contracts.yaml").write_text(yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")

        cu_doc = yaml.safe_load(cu_path.read_text(encoding="utf-8"))
        ac_ref = next(p["predicate_id"] for p in (cu_doc.get("target_predicates") or []) if p.get("predicate_id"))

        def write_plan(event_table: str) -> None:
            bcc.TheStoryToPlanTargetAggregatesPlanAndStory.write_plan_md(unit)
            p = unit / "plan" / "plan.md"
            head = p.read_text(encoding="utf-8").split("### 埋点", 1)[0]
            p.write_text(f"{head}### 埋点\n\n{event_table}\n", encoding="utf-8")

        write_plan(
            "| 统计点 | 结果 | 责任方法 | 验收编号 |\n|---|---|---|---|\n"
            f"| 余额刷新 / 发起 |  | BalanceAnalytics.report | {ac_ref} |\n"
            f"| 余额刷新 / 结算 | 成功、失败 | BalanceAnalytics.report | {ac_ref} |"
        )
        h1 = bcc.native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", bcc.CU)
        s1 = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual("FAIL", s1.get("verdict"), h1.stdout[-1500:])
        self.assertEqual("run_verifier_for_repair", s1.get("next_action"), s1)
        self.assertTrue(s1.get("verifier_request"), s1)
        req1 = json.loads((root / s1["verifier_request"]).read_text(encoding="utf-8"))
        prompt1 = (root / req1["prompt_path"]).read_text(encoding="utf-8")
        # 核实首次失败门禁报显式结果列为空，且 Verifier prompt 置顶提示多点共用同一责任方法 + 送达双端知识
        self.assertIn("显式「结果」列为空", h1.stdout + h1.stderr)
        self.assertIn("多点共用同一责任方法", prompt1)
        self.assertIn("BalanceAnalytics.report", prompt1)
        self.assertIn("facts/engineering-capabilities.md", prompt1)
        self.assertIn("facts/event-tracking.md", prompt1)
        self.assertEqual(scope_bytes_frozen, (unit / "execution-scope.json").read_bytes())

        # 3) 对照：补齐显式「结果」列但保留合法共用入口 → post_check 不硬拦（仍交 Verifier 核分发）
        write_plan(
            "| 统计点 | 结果 | 责任方法 | 验收编号 |\n|---|---|---|---|\n"
            f"| 余额刷新 / 发起 | 发起 | BalanceAnalytics.report | {ac_ref} |\n"
            f"| 余额刷新 / 结算 | 成功、失败 | BalanceAnalytics.report | {ac_ref} |"
        )
        h_shared = bcc.native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", bcc.CU)
        s_shared = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual("PASS", s_shared.get("verdict"), h_shared.stdout[-1500:])

        # 4) 阶段内修齐（改为逐结果独立结算方法，不调用 --prepare-run / --overwrite）→ 重跑 harness 取新绑定 req2 → 回件 → closed
        write_plan(
            "| 统计点 | 结果 | 责任方法 | 验收编号 |\n|---|---|---|---|\n"
            f"| 余额刷新 / 发起 | 发起 | BalanceAnalytics.settleStart | {ac_ref} |\n"
            f"| 余额刷新 / 结算 | 成功 | BalanceAnalytics.settleResult | {ac_ref} |\n"
            f"| 余额刷新 / 结算 | 失败 | BalanceAnalytics.settleResult | {ac_ref} |"
        )
        h2 = bcc.native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", bcc.CU)
        s2 = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual("PASS", s2.get("verdict"), h2.stdout[-1500:])
        self.assertEqual(0, s2.get("blocker_count"), s2)
        self.assertIn(s2.get("next_action"), ("run_verifier_then_receipt", "review_blocking_skips_then_verifier"), s2)
        req2 = json.loads((root / s2["verifier_request"]).read_text(encoding="utf-8"))
        self.assertNotEqual(req1["subject_id"], req2["subject_id"], "修订后必须签发绑定修订对象的新 verifier request")
        prompt2 = (root / req2["prompt_path"]).read_text(encoding="utf-8")
        self.assertNotIn("多点共用同一责任方法", prompt2)
        reply2 = bcc.APlanClosesThroughTheNativeRequest.stand_in(prompt2, req2["subject_id"])
        (root / s2["verifier_report"]).write_text(reply2, encoding="utf-8")
        receipt = bcc.native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", bcc.CU, "--phase", "plan")
        self.assertEqual(0, receipt.returncode, receipt.stdout[-1500:] + receipt.stderr[-600:])
        s3 = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual("closed", s3.get("closure_status"), s3)
        self.assertEqual("PASS", s3.get("verdict"), s3)
        self.assertEqual(scope_bytes_frozen, (unit / "execution-scope.json").read_bytes(), "阶段内修复全程不得漂移冻结范围")

    def test_s14_r7_carkey_original_blueprint_cu_first_diagnosis_repair_and_closed(self) -> None:
        """S14 R7：车钥匙原需求、原生准入蓝图（ISSUE-206 r1）与活动 CU（cu-wallet-key-sharing）离线全链回放：
        未冻结态 → --prepare-scope → prepare-blueprint-design → --freeze-scope → 双端取包（工程能力事实 + 埋点下篇）→
        首次含缺陷/单桩/虚构 AssetStoreKit Plan 触发原生 run_verifier_for_repair（req1）→
        按首轮 NEXT 对 req1 落盘绑定诊断报告（非跳过首轮诊断）→
        阶段内修齐（内存受限 ShareDraftStore + 四态读取/损坏清理/跨账号隔离 + 四类事件 chartBuilder/settle<结果>，不重跑 --prepare-run/--overwrite、冻结零漂移）→
        重跑 harness 签发新绑定 req2 → 替身 PASS 回件 → check-receipt 收口 closed。
        （说明：测试替身报告仅证明请求运输、双端送达与对象绑定，不代替真实模型独立语义审查。）
        """
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        car_src = (
            REPO_ROOT / "output" / "story" / "story-suite-20261201-233800" / "cases"
            / "car-key-sharing" / "20261201-233912-13760-1806d63f" / "artifact"
        )
        if not car_src.is_dir():
            self.skipTest("缺少归档车案原件（output/story/story-suite-20261201-233800/...）")
        import os  # noqa: PLC0415
        import yaml  # noqa: PLC0415
        import design_fixture  # noqa: PLC0415
        import test_blueprint_case_closure as bcc  # noqa: PLC0415

        fid = "cu-SVNTVUUtMjA2AGN1LXdhbGxldC1rZXktc2hhcmluZw"
        req_rel = "doc/features/ISSUE-206/.backups/local/RR/prd-聚合-v1.md"
        tmp = tempfile.TemporaryDirectory(prefix="story-s14-r7-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "p"
        shutil.copytree(
            REPO_ROOT / "demo", root,
            ignore=lambda d, names: [n for n in names if n in {"build", "oh_modules", ".hvigor", ".preview", "node_modules"}
                                     or (Path(d) == REPO_ROOT / "demo" and n in {"framework", ".git"})
                                     or (Path(d) == REPO_ROOT / "demo" / "doc" and n in {"features", "extensions"})],
        )
        design_fixture.link_framework(root)
        ext_dst = root / "doc" / "extensions"
        shutil.copytree(
            REPO_ROOT / "demo" / "doc" / "extensions", ext_dst,
            ignore=lambda d, names: ["base"] if Path(d) == REPO_ROOT / "demo" / "doc" / "extensions" / "devops" else [],
        )
        shutil.copytree(DEV_EXT / "base", ext_dst / "devops" / "base")
        car_dst = root / "doc" / "features" / "ISSUE-206"
        shutil.copytree(
            car_src, car_dst,
            ignore=lambda d, names: [n for n in names if n in {"execution-scope.json", "feature.yaml", "reports", ".usage-id", "contracts.yaml", "use-cases.yaml"}],
        )
        unit = car_dst / "cu-wallet-key-sharing"
        (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")
        self.assertFalse((unit / "execution-scope.json").exists())

        # 1) 原需求范围准备 + prepare-blueprint-design + 唯一冻结入口 + 双端知识取包
        sc = bcc.native_cli(
            root, "scripts/goal-mode-entry.ts", "--project-root", str(root),
            "--framework-root", str(root / "framework"), "--feature", fid,
            "--prepare-scope", "--completion-target", "request",
            "--requested-results", "可交开发的实现方案", "--requested-results", "plan.md",
            "--requested-phases", "spec,plan", "--requirement-file", req_rel,
        )
        self.assertEqual(0, sc.returncode, sc.stdout[-1200:] + sc.stderr[-600:])
        prep = bcc.native_cli(
            root, "scripts/prepare-blueprint-design.ts", "--feature", fid, "--phase", "plan",
            "--project-root", str(root), "--framework-root", str(root / "framework"),
        )
        self.assertEqual(0, prep.returncode, prep.stdout[-1200:] + prep.stderr[-600:])
        kt_script = str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs")
        fr = subprocess.run(["node", kt_script, "--project-root", str(root), "--feature", fid, "--freeze-scope"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)
        frozen_scope_bytes = (unit / "execution-scope.json").read_bytes()
        fp_proc = subprocess.run(["node", "--input-type=module", "-e", bcc.FINGERPRINT, str(root), str(unit / "execution-scope.json")],
                                 capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, fp_proc.returncode, fp_proc.stderr)
        frozen_fp = fp_proc.stdout.strip()

        kt_out_rel = "doc/features/ISSUE-206/cu-wallet-key-sharing/plan/knowledge-task.md"
        ka = subprocess.run(["node", kt_script, "--project-root", str(root), "--feature", fid,
                             "--action", "plan", "--audience", "author", "--out", kt_out_rel],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, ka.returncode, ka.stdout + ka.stderr)
        kr = subprocess.run(["node", kt_script, "--project-root", str(root), "--feature", fid,
                             "--action", "plan", "--audience", "reviewer"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, kr.returncode, kr.stdout + kr.stderr)
        author_kt = (root / kt_out_rel).read_text(encoding="utf-8")
        for text_side in (author_kt, kr.stdout):
            self.assertIn("facts/engineering-capabilities.md", text_side)
            self.assertIn("facts/event-tracking.md", text_side)
            self.assertIn("WalletHAReportForChartCBuilder", text_side)

        # 绑定无 run facts.md 到当前冻结指纹
        facts_p = unit / "context" / "facts.md"
        ftxt = facts_p.read_text(encoding="utf-8")
        if "frozen_scope_fingerprint:" in ftxt:
            ftxt = re.sub(r"(?m)^frozen_scope_fingerprint:.*$", f'frozen_scope_fingerprint: "{frozen_fp}"', ftxt)
        else:
            ftxt = ftxt.replace("established_by: plan\n", f'established_by: plan\nfrozen_scope_fingerprint: "{frozen_fp}"\n')
        facts_p.write_text(ftxt, encoding="utf-8")

        # 合并原生新准备的 source 头与原车案契约/用例骨架
        fresh_contracts = yaml.safe_load((unit / "contracts.yaml").read_text(encoding="utf-8"))
        orig_contracts = yaml.safe_load((car_src / "cu-wallet-key-sharing" / "contracts.yaml").read_text(encoding="utf-8"))
        base_contracts = {**orig_contracts, "feature": fresh_contracts["feature"], "source": fresh_contracts["source"]}
        fresh_uc = yaml.safe_load((unit / "use-cases.yaml").read_text(encoding="utf-8"))
        orig_uc = yaml.safe_load((car_src / "cu-wallet-key-sharing" / "use-cases.yaml").read_text(encoding="utf-8"))
        (unit / "use-cases.yaml").write_text(
            yaml.safe_dump({**orig_uc, "source": fresh_uc["source"]}, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        orig_plan_text = (car_src / "cu-wallet-key-sharing" / "plan" / "plan.md").read_text(encoding="utf-8")

        # 2) Round 1（反例输入：虚构 AssetStoreKit + 空壳三方法 ShareDraftStore 缺四态清理/账号隔离 + 单桩 report() + 显式结果列留空）
        bad_contracts = json.loads(json.dumps(base_contracts))
        for iface in bad_contracts["interfaces"]:
            if iface.get("class") == "ShareDraftStore":
                iface["methods"][0]["description"] = "直接调用 AssetStoreKit 读写持久化草稿（虚构未引入能力且缺四态损坏清理）"
        (unit / "contracts.yaml").write_text(yaml.safe_dump(bad_contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")
        bad_plan = orig_plan_text.replace(
            "| 分享流程 / 发起 | ShareEventReporter.report | 成功 / 失败 / 未知 |",
            "| 分享流程 / 发起 | ShareEventReporter.report |  |",
        ) + "\n> 反例草稿：拟调用 AssetStoreKit 持久化 ShareDraftStore。\n"
        (unit / "plan" / "plan.md").write_text(bad_plan, encoding="utf-8")

        h1 = bcc.native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", fid)
        s1 = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual("FAIL", s1.get("verdict"), h1.stdout[-1500:])
        self.assertEqual("run_verifier_for_repair", s1.get("next_action"), s1)
        self.assertIn("显式「结果」列为空", h1.stdout + h1.stderr)
        req1 = json.loads((root / s1["verifier_request"]).read_text(encoding="utf-8"))
        prompt1 = (root / req1["prompt_path"]).read_text(encoding="utf-8")
        for needle in ("多点共用同一责任方法", "ShareEventReporter.report", "分享流程 / 发起", "分享流程 / 接受",
                       "分享流程 / 撤销", "分享流程 / 失效", "facts/engineering-capabilities.md", "facts/event-tracking.md"):
            self.assertIn(needle, prompt1)

        # 按首轮 NEXT 对 req1 落盘绑定诊断报告（记录反例问题，不跳过首轮诊断；YAML 语法严格合规）
        diag_findings = [
            "ShareDraftStore 虚构未引入的 AssetStoreKit，违反 SEC-01 与工程事实边界，且缺少四态读取（present/missing/expired/corrupted）、损坏清理与跨账号隔离",
            "ShareEventReporter 四类事件仅塞入单个 report() 空桩且首行显式结果列留空，未按 event-tracking.md 下篇落实 chartBuilder 与逐结果 settle 方法",
        ]
        diag_report = (
            bcc.APlanClosesThroughTheNativeRequest.stand_in(prompt1, req1["subject_id"])
            .replace("| knowledge_obligation_substance | PASS | BLOCKER |", "| knowledge_obligation_substance | FAIL | BLOCKER |", 1)
            .replace("      status: PASS\n", "      status: FAIL\n", 1)
            .replace("blocking_findings: []", f"blocking_findings: {json.dumps(diag_findings, ensure_ascii=False)}", 1)
            .replace("verdict: PASS\nblocker_count: 0", "verdict: FAIL\nblocker_count: 1", 1)
        )
        rep1_path = root / s1["verifier_report"]
        rep1_path.write_text(diag_report, encoding="utf-8")
        # S15 R7：在对象仍为 req1 时调用真实原生消费方（check-receipt.ts 与 disposition），验证原生识别首轮诊断 FAIL 并产出返修处置
        rec1 = bcc.native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", fid, "--phase", "plan")
        self.assertNotEqual(0, rec1.returncode, "首轮诊断为 FAIL，check-receipt 不得放行收口")
        self.assertIn(req1["subject_id"], rec1.stdout + rec1.stderr, "check-receipt 应识别并回显 req1 绑定对象")
        self.assertNotIn("不匹配", rec1.stdout + rec1.stderr)
        disp1_proc = subprocess.run(
            ["node", str(root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"),
             "--project-root", str(root), "--action", "disposition", "--feature", fid, "--phases", "plan"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, disp1_proc.returncode, disp1_proc.stdout + disp1_proc.stderr)
        disp1 = json.loads(disp1_proc.stdout)
        self.assertFalse(disp1.get("completion_eligible"), disp1)
        self.assertTrue(any(b.get("action") == "repair" for b in disp1.get("completion_blocking", [])), disp1)
        # 按 phase-closure.md 在 plan/notes.md 记下首轮诊断报告（subject 前 8 位 + 判据编号）的返修处置
        (unit / "plan" / "notes.md").write_text(
            f"- `knowledge_obligation_substance`（{req1['subject_id'][:8]}）：已按首轮诊断移除虚构 AssetStoreKit，补齐内存受限 ShareDraftStore 四态/清理/跨账号隔离及 ShareEventReporter 逐结果 settle 方法。\n",
            encoding="utf-8",
        )

        # 3) Round 2（S17 R3 复核修齐正例：契约、Plan §2 文件表、§6 接口签名/汇总表、§8 映射表、§10 逐结果 11 行埋点表全篇一致并严格遵循 event-tracking.md §5–§8）
        good_contracts = json.loads(json.dumps(base_contracts))
        # 对齐登记文件：KeyShareChartCodes.ets 替代旧 ShareEventId.ets（与 event-tracking.md §6 及 §10 埋点登记一致）
        good_contracts["files"] = [
            "02-Feature/WalletMain/src/main/ets/shared/constant/KeyShareChartCodes.ets"
            if f.endswith("/ShareEventId.ets") else f
            for f in good_contracts.get("files", [])
        ]
        good_contracts.setdefault("data_models", []).append({
            "name": "ShareDraftReadResult",
            "file": "02-Feature/WalletMain/src/main/ets/data/model/ShareDraft.ets",
            "fields": [
                {"name": "state", "type": "'present' | 'missing' | 'expired' | 'corrupted'", "description": "草稿读取四态"},
                {"name": "draft", "type": "ShareDraft | undefined", "description": "仅 state 为 present 时非空"},
            ],
        })
        draft_must = next(i for i in good_contracts["interfaces"] if i.get("class") == "ShareDraftStore")["methods"][0]["must"]
        event_must = next(i for i in good_contracts["interfaces"] if i.get("class") == "ShareEventReporter")["methods"][0]["must"]
        for iface in good_contracts["interfaces"]:
            if iface.get("class") == "ShareDraftStore":
                iface["methods"] = [
                    {"name": "load", "params": [{"name": "accountScope", "type": "string"}], "return": "ShareDraftReadResult",
                     "description": "本期内存受限实现（无受保护持久化封装，见 facts/engineering-capabilities.md；解锁条件见 gap-draft-persistence），显式返回四态 present/missing/expired/corrupted",
                     "must": draft_must},
                    {"name": "save", "params": [{"name": "draft", "type": "ShareDraft"}, {"name": "accountScope", "type": "string"}], "return": "void",
                     "description": "按 accountScope 隔离写入内存草稿，禁止明文落盘，不编造外部安全存储 API", "must": draft_must},
                    {"name": "clear", "params": [{"name": "accountScope", "type": "string"}], "return": "void",
                     "description": "发送成功、用户取消或明确清空时清除当前账号草稿", "must": draft_must},
                    {"name": "clearCorrupted", "params": [{"name": "accountScope", "type": "string"}], "return": "void",
                     "description": "读取命中 corrupted/expired 态时立即清理坏草稿并回退设置页首步", "must": draft_must},
                    {"name": "clearOnAccountChange", "params": [{"name": "prevAccountScope", "type": "string"}], "return": "void",
                     "description": "退出登录或账号切换时清除旧账号草稿，确保跨账号零串读（稳定账号事件由 gap-account-scope 解锁）", "must": draft_must},
                ]
            elif iface.get("class") == "ShareEventReporter":
                iface["methods"] = [
                    {"name": "chartBuilder", "params": [{"name": "eventId", "type": "WalletHAEventID"}, {"name": "funcId", "type": "string"}, {"name": "subFuncId", "type": "string"}], "return": "WalletHAReportForChartCBuilder",
                     "description": "按 event-tracking.md 下篇构造 Chart 上报构建器，仅填充车型类别/阶段/结果白名单", "must": event_must},
                    {"name": "settleInitiate", "params": [{"name": "attemptId", "type": "string"}, {"name": "result", "type": "string"}, {"name": "extCode", "type": "string | undefined", "optional": True}], "return": "void",
                     "description": "由 ShareRepository.createShare 持有尝试标识并调用，结算「分享流程 / 发起」（成功/失败/结果未知）；仅失败或请求异常拿到外部错误码时传 extCode，成功无外码不传；单次尝试去重且失败隔离", "must": event_must},
                    {"name": "settleAccept", "params": [{"name": "attemptId", "type": "string"}, {"name": "result", "type": "string"}, {"name": "extCode", "type": "string | undefined", "optional": True}], "return": "void",
                     "description": "由 ShareRepository.acceptShare 持有尝试标识并调用，结算「分享流程 / 接受」（已生效/待接受/失败）；仅失败响应带外部错误码时传 extCode，不以 credentialStatus 充当外码；单次尝试去重且失败隔离", "must": event_must},
                    {"name": "settleRevoke", "params": [{"name": "attemptId", "type": "string"}, {"name": "result", "type": "string"}, {"name": "extCode", "type": "string | undefined", "optional": True}], "return": "void",
                     "description": "由 ShareRepository.revokeShare 持有尝试标识并调用，结算「分享流程 / 撤销」（已撤销/撤销中/失败）；仅失败响应带外部错误码时传 extCode，已撤销与撤销中均无外码不传；单次尝试去重且失败隔离", "must": event_must},
                    {"name": "settleExpire", "params": [{"name": "attemptId", "type": "string"}, {"name": "result", "type": "string"}], "return": "void",
                     "description": "由 ShareRepository.queryShares 首次观测远端终态时调用，结算「分享流程 / 失效」（已到期/已作废）；无外部错误码，按分享关系首次终态去重且失败隔离", "must": event_must},
                ]
        good_contracts_yaml = yaml.safe_dump(good_contracts, allow_unicode=True, sort_keys=False)
        (unit / "contracts.yaml").write_text(good_contracts_yaml, encoding="utf-8")

        # 同步替换 Plan §2 文件表、§6 服务层接口代码块/汇总表与 §8 映射表（全篇对齐 KeyShareChartCodes.ets 与 extCode? 可选签名）
        synced_head = orig_plan_text.split("### 埋点", 1)[0]
        synced_head = synced_head.replace(
            "| `02-Feature/WalletMain/src/main/ets/shared/constant/ShareEventId.ets` | 分享事件 ID | 新增 |",
            "| `02-Feature/WalletMain/src/main/ets/shared/constant/KeyShareChartCodes.ets` | 车钥匙分享 Chart 流程/步骤/内码常量登记（KeyShareChartCodes） | 新增 |",
        ).replace(
            "export class ShareDraftStore {\n"
            "  load(accountScope: string): ShareDraft | null;\n"
            "  save(draft: ShareDraft, accountScope: string): void;\n"
            "  clear(accountScope: string): void;\n"
            "}\n\n"
            "export class ShareEventReporter {\n"
            "  report(event: string, result: string): void;\n"
            "}",
            "export interface ShareDraftReadResult {\n"
            "  state: 'present' | 'missing' | 'expired' | 'corrupted';\n"
            "  draft?: ShareDraft;\n"
            "}\n\n"
            "export class ShareDraftStore {\n"
            "  load(accountScope: string): ShareDraftReadResult;\n"
            "  save(draft: ShareDraft, accountScope: string): void;\n"
            "  clear(accountScope: string): void;\n"
            "  clearCorrupted(accountScope: string): void;\n"
            "  clearOnAccountChange(prevAccountScope: string): void;\n"
            "}\n\n"
            "export class ShareEventReporter {\n"
            "  chartBuilder(eventId: WalletHAEventID, funcId: string, subFuncId: string): WalletHAReportForChartCBuilder;\n"
            "  settleInitiate(attemptId: string, result: string, extCode?: string): void;\n"
            "  settleAccept(attemptId: string, result: string, extCode?: string): void;\n"
            "  settleRevoke(attemptId: string, result: string, extCode?: string): void;\n"
            "  settleExpire(attemptId: string, result: string): void;\n"
            "}",
        ).replace(
            "| `ShareDraftStore.load(accountScope)` | accountScope | ShareDraft \\| null | 本期内存实现；跨重启待真实存储 |\n"
            "| `ShareDraftStore.save(draft, accountScope)` | draft、accountScope | void | 按账号隔离 |\n"
            "| `ShareDraftStore.clear(accountScope)` | accountScope | void | 发出成功/退出登录 |\n"
            "| `ShareEventReporter.report(event, result)` | 事件、结果 | void | 失败不改变业务状态 |",
            "| `ShareDraftStore.load(accountScope)` | accountScope | ShareDraftReadResult | 本期内存受限实现，显式返回 present/missing/expired/corrupted；持久化待 gap-draft-persistence |\n"
            "| `ShareDraftStore.save(draft, accountScope)` | draft、accountScope | void | 按 accountScope 隔离写入内存，不编造外部安全存储 |\n"
            "| `ShareDraftStore.clear(accountScope)` | accountScope | void | 发送成功或主动取消时清除 |\n"
            "| `ShareDraftStore.clearCorrupted(accountScope)` | accountScope | void | 命中 corrupted/expired 立即清理并回退首步 |\n"
            "| `ShareDraftStore.clearOnAccountChange(prevAccountScope)` | prevAccountScope | void | 退出或切账号时清除旧账号草稿（事件由 gap-account-scope 解锁） |\n"
            "| `ShareEventReporter.chartBuilder(eventId, funcId, subFuncId)` | eventId、funcId、subFuncId | WalletHAReportForChartCBuilder | 按 event-tracking 下篇构造 Chart 上报 |\n"
            "| `ShareEventReporter.settleInitiate(attemptId, result, extCode?)` | attemptId、result、extCode?（可选） | void | 结算发起三结果（成功不传 extCode，失败/异常仅在拿到外部错误码时传），按尝试去重、失败隔离 |\n"
            "| `ShareEventReporter.settleAccept(attemptId, result, extCode?)` | attemptId、result、extCode?（可选） | void | 结算接受三结果（已生效/待接受不传 extCode，失败仅传响应错误码），按尝试去重、失败隔离 |\n"
            "| `ShareEventReporter.settleRevoke(attemptId, result, extCode?)` | attemptId、result、extCode?（可选） | void | 结算撤销三结果（已撤销/撤销中不传 extCode，失败仅传响应错误码），按尝试去重、失败隔离 |\n"
            "| `ShareEventReporter.settleExpire(attemptId, result)` | attemptId、result | void | 结算失效两结果（均无外码），按分享关系首次终态去重、失败隔离 |",
        ).replace(
            "| AC-24/25 | 事件 | P1 | WalletMain/CommFunc | data | ShareEventReporter.ets、WalletHAEventID.ets | 四类事件，失败隔离 |",
            "| AC-24/25 | 事件 | P1 | WalletMain/CommFunc | data | ShareEventReporter.ets、KeyShareChartCodes.ets、WalletHAEventID.ets | 四类事件按步骤逐结果结算（Chart 单渠道、0 VOC）、尝试去重、失败隔离 |",
        )
        tail_plan = orig_plan_text.split("### 外部依赖", 1)[1]
        # 按 event-tracking.md §5–§8 与原案 SR §6 白名单逐结果一行（11 行）：
        # - 步骤点位（001/002/003/004，非流程整体 000）成功一律用 STEP_SUCCESS，失败一律用 STEP_ERROR_BY_ERROR；
        # - 内码十位严格按「业务模块02 → 流程05 → 节点 → 子节点 → 结果（00成功/10取消/01..失败）」，同节点多成功分支用子节点 01/02 区分且尾段为 00；
        # - 外码只填实际外部错误码（不把 acceptShare 的 credentialStatus 填作外码）；
        # - WalletEventDesc 经 hiAppEvent.write 实际外发：固定分支文案 + 仅拼白名单车型类别，绝不把 credentialStatus、graceHours、原状态、响应详细原因或个人数据拼入描述（仅本地分支判定与脱敏 Logger 使用）；
        # - 每行写明尝试持有者、预期原始事件 params 与次数（含 0 VOC 与描述白名单断言）、重复回调去重与重新发起新尝试验证。
        good_plan = (
            f"{synced_head}### 埋点\n\n"
            "| 统计点 | 结果 | 责任方法 | 事件 ID | 内码 | 结果分类 | 描述（WalletEventDesc，仅固定分支文案 + 白名单车型类别） | 外码来源 | 去重、白名单、失败隔离与验证 |\n"
            "|---|---|---|---|---|---|---|---|---|\n"
            "| 分享流程 / 发起 | 成功 | ShareEventReporter.settleInitiate | `Wallet_COMMON` / `005` / `001` | `0205010000`（候选，待登记：KeyShareChartCodes） | STEP_SUCCESS | 「分享发起成功」，仅拼白名单车型类别（取自车辆上下文）；不拼业务响应原值、车牌、账号或位置（由 ShareRepository.createShare 持有 attemptId 触发） | 无 | 单测核 hiAppEvent.write(Wallet_COMMON, 005_001, 0205010000, STEP_SUCCESS, 无外码) 恰 1 次且 0 VOC；核 WalletEventDesc 仅含固定文案与车型类别，不含响应原值/车牌/账号/位置；同 attemptId 重复回调不再报；重新发起新建 attemptId 独立报 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 发起 | 失败 | ShareEventReporter.settleInitiate | `Wallet_COMMON` / `005` / `001` | `0205010001`（候选，待登记：KeyShareChartCodes） | STEP_ERROR_BY_ERROR | 「分享发起失败」，仅拼白名单车型类别（取自车辆上下文）；createShare 响应详细原因仅本地分支判定与 Logger 记录，不拼入 WalletEventDesc（由 ShareRepository.createShare 触发） | createShare 响应错误码 | 单测核 hiAppEvent.write(Wallet_COMMON, 005_001, 0205010001, STEP_ERROR_BY_ERROR, 外码=响应错误码) 恰 1 次且 0 VOC；核 WalletEventDesc 仅含固定文案与车型类别，不含响应原值/车牌/账号/位置；同 attemptId 重复回调只计 1 次；重新发起新建 attemptId 独立计 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 发起 | 结果未知 | ShareEventReporter.settleInitiate | `Wallet_COMMON` / `005` / `001` | `0205010002`（候选，待登记：KeyShareChartCodes） | STEP_ERROR_BY_ERROR | 「分享发起结果未知」，仅拼白名单车型类别（取自车辆上下文）；请求异常详情仅本地判定与 Logger 记录，不拼入 WalletEventDesc（由 ShareRepository.createShare 触发） | 请求异常错误码（超时无错误码时不传） | 单测核 hiAppEvent.write(Wallet_COMMON, 005_001, 0205010002, STEP_ERROR_BY_ERROR, 有异常码带外码/无码不传) 恰 1 次且 0 VOC；核 WalletEventDesc 仅含固定文案与车型类别，不含异常原文/车牌/账号/位置；同 attemptId 重复回调去重；重新发起新建 attemptId 独立计 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 接受 | 已生效 | ShareEventReporter.settleAccept | `Wallet_COMMON` / `005` / `002` | `0205020000`（候选，待登记：KeyShareChartCodes） | STEP_SUCCESS | 「分享接受已生效」，仅拼白名单车型类别（取自车辆上下文）；acceptShare 的 credentialStatus 仅本地判定，不拼入 WalletEventDesc（由 ShareRepository.acceptShare 持有 attemptId 触发） | 无 | 单测核 hiAppEvent.write(Wallet_COMMON, 005_002, 0205020000, STEP_SUCCESS, 无外码) 恰 1 次且 0 VOC；核 WalletEventDesc 仅含固定文案与车型类别，不含 credentialStatus/车牌/账号/位置；同 attemptId 重复回调去重；重新发起接受新建 attemptId 独立计 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 接受 | 待接受 | ShareEventReporter.settleAccept | `Wallet_COMMON` / `005` / `002` | `0205020001`（候选，待登记：KeyShareChartCodes） | STEP_ERROR_BY_ERROR | 「分享接受凭据待就绪保持待接受」，仅拼白名单车型类别（取自车辆上下文）；acceptShare 的 credentialStatus 仅用于本地分支判定与 Logger，不拼入 WalletEventDesc（由 ShareRepository.acceptShare 触发） | 无（不以 credentialStatus 充当外部错误码） | 单测核 hiAppEvent.write(Wallet_COMMON, 005_002, 0205020001, STEP_ERROR_BY_ERROR, 无外码) 恰 1 次且 0 VOC；核 WalletEventDesc 与 params 不含 credentialStatus 响应原值及车牌/账号/位置；同 attemptId 重复回调去重；重新发起接受重试新建 attemptId 独立计 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 接受 | 失败 | ShareEventReporter.settleAccept | `Wallet_COMMON` / `005` / `002` | `0205020002`（候选，待登记：KeyShareChartCodes） | STEP_ERROR_BY_ERROR | 「分享接受失败」，仅拼白名单车型类别（取自车辆上下文）；acceptShare 响应详细原因与 credentialStatus 仅本地判定，不拼入 WalletEventDesc（由 ShareRepository.acceptShare 触发） | acceptShare 响应错误码 | 单测核 hiAppEvent.write(Wallet_COMMON, 005_002, 0205020002, STEP_ERROR_BY_ERROR, 外码=响应错误码) 恰 1 次且 0 VOC；核 WalletEventDesc 仅含固定文案与车型类别，不含 credentialStatus/响应原文/车牌/账号/位置；同 attemptId 重复回调去重；重新发起接受新建 attemptId 独立计 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 撤销 | 已撤销 | ShareEventReporter.settleRevoke | `Wallet_COMMON` / `005` / `003` | `0205030100`（候选，待登记：KeyShareChartCodes） | STEP_SUCCESS | 「分享在线撤销完成」，仅拼白名单车型类别（取自车辆上下文）；子节点 01 区分在线完成，不拼原状态或 graceHours 响应原值入 WalletEventDesc（由 ShareRepository.revokeShare 持有 attemptId 触发） | 无 | 单测核 hiAppEvent.write(Wallet_COMMON, 005_003, 0205030100, STEP_SUCCESS, 无外码) 恰 1 次且 0 VOC；核 WalletEventDesc 仅含固定文案与车型类别，不含原状态/graceHours/车牌/账号/位置；同 attemptId 重复回调去重；对新分享重新发起撤销新建 attemptId 独立计 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 撤销 | 撤销中 | ShareEventReporter.settleRevoke | `Wallet_COMMON` / `005` / `003` | `0205030200`（候选，待登记：KeyShareChartCodes） | STEP_SUCCESS | 「分享进入离线撤销中」，仅拼白名单车型类别（取自车辆上下文）；子节点 02 区分离线宽限分支，revokeShare 的 graceHours 仅用于本地展示与状态判定，不拼入 WalletEventDesc（由 ShareRepository.revokeShare 触发） | 无 | 单测核 hiAppEvent.write(Wallet_COMMON, 005_003, 0205030200, STEP_SUCCESS, 无外码) 恰 1 次且 0 VOC；核 WalletEventDesc 与 params 不含 graceHours 响应原值及车牌/账号/位置；同 attemptId 重复回调去重；对新分享重新发起撤销新建 attemptId 独立计 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 撤销 | 失败 | ShareEventReporter.settleRevoke | `Wallet_COMMON` / `005` / `003` | `0205030001`（候选，待登记：KeyShareChartCodes） | STEP_ERROR_BY_ERROR | 「分享撤销失败」，仅拼白名单车型类别（取自车辆上下文）；revokeShare 响应详细原因与 graceHours 仅本地判定，不拼入 WalletEventDesc（由 ShareRepository.revokeShare 触发） | revokeShare 响应错误码 | 单测核 hiAppEvent.write(Wallet_COMMON, 005_003, 0205030001, STEP_ERROR_BY_ERROR, 外码=响应错误码) 恰 1 次且 0 VOC；核 WalletEventDesc 仅含固定文案与车型类别，不含 graceHours/响应原文/车牌/账号/位置；同 attemptId 重复回调去重；重新发起撤销重试新建 attemptId 独立计 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 失效 | 已到期 | ShareEventReporter.settleExpire | `Wallet_COMMON` / `005` / `004` | `0205040100`（候选，待登记：KeyShareChartCodes） | STEP_SUCCESS | 「分享自然到期」，仅拼白名单车型类别（取自车辆上下文）；子节点 01 区分自然到期，不拼分享标识或其余响应原值入 WalletEventDesc（由 ShareRepository.queryShares 首次观测终态触发） | 无 | 单测核 hiAppEvent.write(Wallet_COMMON, 005_004, 0205040100, STEP_SUCCESS, 无外码) 恰 1 次且 0 VOC；核 WalletEventDesc 仅含固定文案与车型类别，不含 shareId/车牌/账号/位置；同 shareId 多次列表刷新/重复回调去重只报 1 次；另一条重新发起的分享自然到期独立计 1 次；report 异常不改业务（AC-24/25） |\n"
            "| 分享流程 / 失效 | 已作废 | ShareEventReporter.settleExpire | `Wallet_COMMON` / `005` / `004` | `0205040200`（候选，待登记：KeyShareChartCodes） | STEP_SUCCESS | 「分享超时未接受已作废」，仅拼白名单车型类别（取自车辆上下文）；子节点 02 区分超时作废，不拼分享标识或其余响应原值入 WalletEventDesc（由 ShareRepository.queryShares 首次观测终态触发） | 无 | 单测核 hiAppEvent.write(Wallet_COMMON, 005_004, 0205040200, STEP_SUCCESS, 无外码) 恰 1 次且 0 VOC；核 WalletEventDesc 仅含固定文案与车型类别，不含 shareId/车牌/账号/位置；同 shareId 多次列表刷新/重复回调去重只报 1 次；另一条重新发起的分享作废独立计 1 次；report 异常不改业务（AC-24/25） |\n\n"
            "统一经 `ShareEventReporter.chartBuilder` 复用 `WalletHAReportForChartCBuilder` 构造（`WalletEventDesc` 经 `setWalletEventDesc` 进入 `hiAppEvent.write` 上报参数，严格遵守 SR §6 白名单：仅固定分支文案 + 车型类别，不携带 `credentialStatus`、`graceHours`、原状态、分享标识、车牌、账号或位置），内码常量登记于 `02-Feature/WalletMain/src/main/ets/shared/constant/KeyShareChartCodes.ets`（`KeyShareChartCodes`）；"
            "`ShareDraftStore` 本期采用内存受限实现（无受保护持久化封装，见 `facts/engineering-capabilities.md`，解锁条件见 `gap-draft-persistence` / `gap-account-scope`），"
            "完整落实四态读取（`ShareDraftReadResult`: `present`/`missing`/`expired`/`corrupted`）、`clearCorrupted` 损坏清理与 `clearOnAccountChange` 跨账号隔离。\n\n"
            f"### 外部依赖{tail_plan}"
        )
        # S17/S19：从实际落盘的 Round 2 plan.md 与 contracts.yaml 读稿核查（不做预设 True），逐行验分类、十位内码尾段、外码、WalletEventDesc 白名单、可选参数、登记文件与单测要素
        (unit / "plan" / "plan.md").write_text(good_plan, encoding="utf-8")
        written_plan = (unit / "plan" / "plan.md").read_text(encoding="utf-8")
        written_contracts = yaml.safe_load((unit / "contracts.yaml").read_text(encoding="utf-8"))
        self.assertNotIn("ShareDraft | null", written_plan)
        self.assertNotIn("ShareEventReporter.report", written_plan)
        self.assertNotIn("report(event: string", written_plan)
        self.assertNotIn("AssetStoreKit", written_plan)
        self.assertNotIn("ShareEventId.ets", written_plan)
        self.assertNotIn("ShareEventId.ets", good_contracts_yaml)
        self.assertIn("02-Feature/WalletMain/src/main/ets/shared/constant/KeyShareChartCodes.ets", written_plan)
        self.assertIn("02-Feature/WalletMain/src/main/ets/shared/constant/KeyShareChartCodes.ets", written_contracts["files"])

        # 解析 §10 埋点表 11 行并逐条核对 event-tracking.md §5–§8 及 SR §6 外发白名单规则
        telemetry_block = written_plan.split("### 埋点", 1)[1].split("### 外部依赖", 1)[0]
        table_rows = [
            [c.strip() for c in line.strip().strip("|").split("|")]
            for line in telemetry_block.splitlines()
            if line.strip().startswith("| 分享流程 / ")
        ]
        self.assertEqual(11, len(table_rows), f"应为 11 行逐结果埋点，实得 {len(table_rows)}")
        seen_codes: set[str] = set()
        row_audit: list[dict[str, object]] = []
        forbidden_desc_snippets = (
            "带车型类别与凭据状态", "带车型类别与宽限小时数", "带车型类别与原状态",
            "带车型类别与失败原因分类", "带车型类别与超时/弱网状态", "带车型类别与拒绝/失效原因",
            "带车型类别与错误原因", "凭据状态记入描述",
        )
        for cells in table_rows:
            point, res_name, method, ev_id, code_cell, cat, desc, ext_src, verify = cells
            code_m = re.search(r"`(\d{10})`", code_cell)
            self.assertIsNotNone(code_m, f"十位内码缺失: {code_cell}")
            code10 = code_m.group(1)
            self.assertNotIn(code10, seen_codes, f"内码重复: {code10}")
            seen_codes.add(code10)
            step_m = re.search(r"`Wallet_COMMON`\s*/\s*`(\d{3})`\s*/\s*`(\d{3})`", ev_id)
            self.assertIsNotNone(step_m, f"事件 ID 格式异常: {ev_id}")
            step_no = step_m.group(2)
            # §7.4：非 000 流程整体步骤不得使用 SUCCESS
            if step_no != "000":
                self.assertNotEqual("SUCCESS", cat, f"步骤点位 {point}/{res_name} 不得使用流程整体分类 SUCCESS")
            # §7.2：结果尾段 00 仅对应成功分类，其余 01.. 对应失败分类
            tail2 = code10[-2:]
            if cat == "STEP_SUCCESS":
                self.assertEqual("00", tail2, f"{point}/{res_name} 成功分类必须配 00 尾段，实为 {code10}")
            elif cat == "STEP_ERROR_BY_ERROR":
                self.assertNotIn(tail2, {"00", "10"}, f"{point}/{res_name} 失败分类尾段不得为 00/10，实为 {code10}")
            else:
                self.fail(f"未预期分类 {cat}")
            # §7.5：不得把凭据状态码写入外码来源
            self.assertNotIn("凭据状态码", ext_src)
            # S19 R2（SR §6 白名单）：WalletEventDesc 仅含固定分支文案与白名单车型类别，不携带未获准响应原值
            self.assertIn("仅拼白名单车型类别", desc, f"{point}/{res_name} 描述未限定白名单车型类别")
            for bad_s in forbidden_desc_snippets:
                self.assertNotIn(bad_s, desc, f"{point}/{res_name} 描述夹带未获准业务字段「{bad_s}」")
                self.assertNotIn(bad_s, ext_src, f"{point}/{res_name} 外码列夹带「{bad_s}」")
            # §8 + S19 R2：单测验证覆盖原始事件与次数、0 VOC、描述白名单、重复回调与重新发起
            for req_token in ("hiAppEvent.write", "1 次", "0 VOC", "WalletEventDesc", "重复回调", "重新发起"):
                self.assertIn(req_token, verify, f"{point}/{res_name} 验证列缺少「{req_token}」")
            row_audit.append({
                "point": point, "result": res_name, "method": method,
                "code10": code10, "category": cat, "tail_matches_category": True,
                "desc_whitelist_only": True,
                "ext_source": ext_src, "verify_covers_raw_whitelist_dup_retry_no_voc": True,
            })

        # 核对 Plan §6 与 contracts.yaml 的 extCode 可选签名完全一致
        reporter_iface = next(i for i in written_contracts["interfaces"] if i.get("class") == "ShareEventReporter")
        ext_optional_audit: dict[str, bool] = {}
        for m_name in ("settleInitiate", "settleAccept", "settleRevoke"):
            m_obj = next(m for m in reporter_iface["methods"] if m["name"] == m_name)
            ext_p = next(p for p in m_obj["params"] if p["name"] == "extCode")
            is_opt_contract = bool(ext_p.get("optional")) and "undefined" in str(ext_p.get("type"))
            is_opt_plan = f"{m_name}(attemptId: string, result: string, extCode?: string)" in written_plan and f"`ShareEventReporter.{m_name}(attemptId, result, extCode?)`" in written_plan
            self.assertTrue(is_opt_contract and is_opt_plan, f"{m_name} extCode 可选签名在 Plan 与 contracts.yaml 不一致")
            ext_optional_audit[m_name] = True
        expire_m = next(m for m in reporter_iface["methods"] if m["name"] == "settleExpire")
        self.assertNotIn("extCode", [p["name"] for p in expire_m["params"]])
        ext_optional_audit["settleExpire_no_extCode"] = True

        # 冻结范围零漂移，不回调 --prepare-run / --overwrite
        self.assertEqual(frozen_scope_bytes, (unit / "execution-scope.json").read_bytes())
        h2 = bcc.native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", fid)
        s2 = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual("PASS", s2.get("verdict"), h2.stdout[-1500:])
        self.assertEqual(0, s2.get("blocker_count"), s2)
        req2 = json.loads((root / s2["verifier_request"]).read_text(encoding="utf-8"))
        self.assertNotEqual(req1["subject_id"], req2["subject_id"], "修订后必须签发新绑定 request")
        prompt2 = (root / req2["prompt_path"]).read_text(encoding="utf-8")
        self.assertNotIn("多点共用同一责任方法", prompt2)
        self.assertNotIn("AssetStoreKit", prompt2)
        for needle in ("ShareEventReporter.settleInitiate", "ShareEventReporter.settleAccept",
                       "ShareEventReporter.settleRevoke", "ShareEventReporter.settleExpire"):
            self.assertIn(needle, prompt2)

        rep2_path = root / s2["verifier_report"]
        rep2_text = bcc.APlanClosesThroughTheNativeRequest.stand_in(prompt2, req2["subject_id"])
        rep2_path.write_text(rep2_text, encoding="utf-8")
        receipt = bcc.native_cli(root, "scripts/check-receipt.ts", "--project-root", str(root), "--feature", fid, "--phase", "plan")
        self.assertEqual(0, receipt.returncode, receipt.stdout[-1500:] + receipt.stderr[-600:])
        s3 = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual("closed", s3.get("closure_status"), s3)
        self.assertEqual("PASS", s3.get("verdict"), s3)
        self.assertEqual(frozen_scope_bytes, (unit / "execution-scope.json").read_bytes())
        self.assertTrue(rep1_path.is_file() and rep2_path.is_file() and rep1_path != rep2_path)

        if os.environ.get("S14_SAVE_R7_EVIDENCE") == "1":
            ev_dir = REPO_ROOT / "output" / "evidence" / "2.0.9-batch01" / "r7-carkey-plan-replay"
            ev_dir.mkdir(parents=True, exist_ok=True)
            (ev_dir / "round1-request.json").write_text(json.dumps(req1, ensure_ascii=False, indent=2), encoding="utf-8")
            (ev_dir / "round1-report.md").write_text(diag_report, encoding="utf-8")
            (ev_dir / "round1-check-receipt.txt").write_text(
                f"exit_code={rec1.returncode}\n---stdout---\n{rec1.stdout}\n---stderr---\n{rec1.stderr}", encoding="utf-8")
            (ev_dir / "round1-disposition.json").write_text(json.dumps(disp1, ensure_ascii=False, indent=2), encoding="utf-8")
            (ev_dir / "round1-contracts.yaml").write_text(yaml.safe_dump(bad_contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")
            (ev_dir / "round1-plan.md").write_text(bad_plan, encoding="utf-8")
            (ev_dir / "round2-request.json").write_text(json.dumps(req2, ensure_ascii=False, indent=2), encoding="utf-8")
            (ev_dir / "round2-report.md").write_text(rep2_text, encoding="utf-8")
            (ev_dir / "round2-check-receipt.txt").write_text(
                f"exit_code={receipt.returncode}\n---stdout---\n{receipt.stdout}\n---stderr---\n{receipt.stderr}", encoding="utf-8")
            (ev_dir / "round2-summary-closed.json").write_text(json.dumps(s3, ensure_ascii=False, indent=2), encoding="utf-8")
            (ev_dir / "round2-contracts.yaml").write_text(good_contracts_yaml, encoding="utf-8")
            (ev_dir / "round2-plan.md").write_text(good_plan, encoding="utf-8")
            (ev_dir / "replay-summary.json").write_text(json.dumps({
                "blueprint_id": "ISSUE-206",
                "blueprint_sha256": f"sha256:{hashlib.sha256((car_src / 'blueprint/component-blueprint.yaml').read_bytes()).hexdigest()}",
                "change_unit_id": "cu-wallet-key-sharing",
                "feature_id": fid,
                "change_unit_sha256": f"sha256:{hashlib.sha256((car_src / 'cu-wallet-key-sharing/change-unit.yaml').read_bytes()).hexdigest()}",
                "requirement_file": req_rel,
                "requirement_sha256": f"sha256:{hashlib.sha256((car_src / '.backups/local/RR/prd-聚合-v1.md').read_bytes()).hexdigest()}",
                "frozen_scope_fingerprint": frozen_fp,
                "round1_next_action": s1.get("next_action"),
                "round1_verdict": s1.get("verdict"),
                "round1_subject_id": req1["subject_id"],
                "round1_check_receipt_exit": rec1.returncode,
                "round1_disposition_completion_eligible": disp1.get("completion_eligible"),
                "round1_disposition_blocking_actions": [b.get("action") for b in disp1.get("completion_blocking", [])],
                "round2_verdict": s2.get("verdict"),
                "round2_subject_id": req2["subject_id"],
                "round2_plan_sha256": f"sha256:{hashlib.sha256(written_plan.encode('utf-8')).hexdigest()}",
                "round2_contracts_sha256": f"sha256:{hashlib.sha256(good_contracts_yaml.encode('utf-8')).hexdigest()}",
                "final_closure_status": s3.get("closure_status"),
                "scope_unchanged": frozen_scope_bytes == (unit / "execution-scope.json").read_bytes(),
                "positive_readout_audit": {
                    "row_count": len(row_audit),
                    "key_share_chart_codes_aligned": True,
                    "ext_code_optionality_aligned": ext_optional_audit,
                    "rows": row_audit,
                },
                "boundary": "离线传输、原生诊断消费、对象绑定与正例产物读稿核查（测试替身报告）；真实 CLI 模型语义效果留 S12-S13。",
            }, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
