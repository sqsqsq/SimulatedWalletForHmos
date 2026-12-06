"""写作设计的骨架：协议、草稿、提交核对、回看交接与随稿登记。

`AR/story-src/story-template.md` 由作者写成骨架——每章一个 `### <章 ID>`，下面是正文将要有的
`####`/`#####` 小节、每节要答什么（`- ` 说明行）、以及用什么形式承载（`形式：`）与它表达什么（`- 描述：`）。
脚本只做确定的事：建空壳、读骨架、把骨架铺成草稿、提交时核骨架里的标题与表图在不在。
这一组锁住其中确定的那几件：

  ① 空壳不算设计过；骨架缺在哪一次报全、指得到位置；
  ② 没动过的草稿按骨架铺好标题、说明与表图；动过的一个字节不改，只给缺的起点；
  ③ 章提交与全篇 check 同一份核对：骨架里的标题、表、图正文都要有，正文可以多；
  ④ 十章齐后下一步是回看清单；设计随稿登记指纹，登记之后改了由重新登记跟上。

测不了的是骨架合不合理、作者照没照它把问题答清——那归回看、独立审查与真实运行。
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_story_build import (  # noqa: E402
    BUILD, FEATURE, FIXTURE, FLOW, PLAN_FIXTURE, REPO_ROOT, StoryBuildCase, minimal_body,
)
from designed_fixture import skeleton_copy  # noqa: E402
from ext_workspace import DEV_EXT, project_root_of  # noqa: E402
import design_kit  # noqa: E402

STORY_CORE = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
sys.path.insert(0, str(STORY_CORE))
import import_sources as import_sources_cli  # noqa: E402
import story_flow as story_flow_cli  # noqa: E402
from flow import state as flow_state  # noqa: E402

CONTRACT_PATH = DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json"
PLAN_MODULE = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core"
               / "story" / "writing-plan.mjs")
BASE = PLAN_FIXTURE.read_text(encoding="utf-8")

#: 功能说明的一份中性骨架：本机数据一节带表，失败提示一节下面还有一小节。
FEATURES = ("- 本章主线：提交之后到回执之前用户看到什么\n"
            "#### 本地数据\n"
            "- 答：哪些数据存在本机、保存多久、何时清除\n"
            "- 待核：退出登录时是否清除待提交内容\n"
            "形式：表格\n"
            "- 描述：把每类本机数据与它的保存与清除时机对照起来\n"
            "#### 失败提示\n"
            "- 答：提交失败时用户看到什么、怎么继续\n"
            "##### 重试入口\n"
            "- 答：从哪里再次提交\n")
TABLE = ("### 本地数据\n\n| 数据 | 保存多久 | 何时清除 |\n|---|---|---|\n"
         "| 待提交内容 | 到提交成功 | 退出登录 |\n")
FAILURE = "### 失败提示\n\n提交失败时停在原页面并说明原因。\n\n#### 重试入口\n\n在原页面再次提交。\n"
FEATURES_BODY = "提交后界面停在等待态。\n\n" + TABLE + "\n" + FAILURE
#: 只有一节带表的骨架，给「已落盘的章改骨架」那一组用。
LOCAL = ("#### 本地数据\n- 答：本机数据的保存与清除\n形式：表格\n"
         "- 描述：本机数据与它的保存、清除时机对照\n")
#: 合同要求验收章有一张表；作者在骨架里只声明形式，列由写章时按内容定。
ACCEPTANCE = ["编号", "场景与前置", "可观察的通过条件", "主责"]
ACCEPTANCE_LINE = "形式：表格\n- 描述：每条验收一行，写清情形与可观察的通过条件"


def with_chapter(chapter_id: str, block: str, base: str | None = None) -> str:
    """最小设计里换掉一章的骨架。"""
    text = BASE if base is None else base
    start = text.index(f"### {chapter_id}\n")
    nxt = text.find("\n### ", start + 1)
    end = len(text) if nxt < 0 else nxt + 1
    return text[:start] + f"### {chapter_id}\n{block.strip()}\n\n" + text[end:]


def read_plans(texts: list[str]) -> list[dict]:
    """批量调 `readWritingPlan`：纯函数校验共用一次 node 宿主调用。"""
    script = (
        "import {pathToFileURL} from 'node:url'; import * as fs from 'node:fs';"
        "import * as os from 'node:os'; import * as path from 'node:path';"
        "const m = await import(pathToFileURL(process.argv[1]).href);"
        "const contract = JSON.parse(fs.readFileSync(process.argv[2], 'utf-8'));"
        "const texts = JSON.parse(process.argv[3]);"
        "const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'plan-'));"
        "const file = path.join(dir, 'story-template.md');"
        "const out = texts.map(t => {"
        "  fs.writeFileSync(file, t, 'utf-8');"
        "  const plan = m.readWritingPlan({contract, featureRoot: dir, templatePath: file});"
        "  return {problems: plan.problems, structures: plan.structures,"
        "    rechecks: plan.rechecks, ids: [...plan.skeletons.keys()],"
        "    acceptance: m.selectedStructure(plan, '08-acceptance'),"
        "    features: m.selectedStructure(plan, '06-features')};"
        "});"
        "fs.rmSync(dir, {recursive: true, force: true});"
        "process.stdout.write(JSON.stringify(out));")
    proc = subprocess.run(["node", "--input-type=module", "-e", script, "--",
                           str(PLAN_MODULE), str(CONTRACT_PATH), json.dumps(texts, ensure_ascii=False)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=60, cwd=str(REPO_ROOT))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def read_plan(text: str) -> dict:
    """直接调 `readWritingPlan`：协议判定是纯函数，不必为每种坏形状走一遍整条命令。"""
    return read_plans([text])[0]


def plan_in(text: str, sr_files: dict | None = None) -> dict:
    """在一个临时需求目录里放系统设计来源的材料版本与写作设计，调 `readWritingPlan`，取问题、承接与阅读图选择。"""
    import tempfile  # noqa: PLC0415
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sources = []
        for rel, body in (sr_files or {}).items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(body.encode("utf-8"))
            sources.append({"source_id": f"local:{rel}", "kind": "local", "class": "SR", "versions": [
                {"version": 1, "original": {"path": rel}, "readable": {"path": rel}, "images": []}]})
        (root / "AR" / "story-src").mkdir(parents=True)
        (root / "AR" / "story-src" / "materials.json").write_text(
            json.dumps({"schema": 5, "sources": sources, "materials": []}), encoding="utf-8")
        (root / "plan.md").write_bytes(text.encode("utf-8"))
        script = (
            "import {pathToFileURL} from 'node:url'; import * as fs from 'node:fs'; import * as path from 'node:path';"
            "const m = await import(pathToFileURL(process.argv[1]).href);"
            "const contract = JSON.parse(fs.readFileSync(process.argv[2], 'utf-8'));"
            "const root = process.argv[3];"
            "const plan = m.readWritingPlan({contract, featureRoot: root, srcDir: path.join(root, 'AR', 'story-src'),"
            " templatePath: path.join(root, 'plan.md')});"
            "process.stdout.write(JSON.stringify({problems: plan.problems, carry: plan.carry, reading: plan.reading}));")
        proc = subprocess.run(["node", "--input-type=module", "-e", script, "--", str(PLAN_MODULE), str(CONTRACT_PATH), str(root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, cwd=str(REPO_ROOT))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


UPSTREAM = {
    ".backups/local/SR/design-v1.md": "## 3. 协作\n\n```mermaid\ngraph TD\nE[发起] --> F[处理]\n```\n\n"
                    "## 5. 业务流程\n\n### 5.1 受理\n\n```mermaid\ngraph TD\nA[提交] --> B[受理]\n```\n\n"
                    "### 5.2 回执\n\n```mermaid\ngraph TD\nC[回执] --> D[展示]\n```\n",
}
FLOW_CARRY = ("- 本章主线：x\n- 承接上游图：SR §5.1 #1\n#### 回执\n- 答：回执到了以后怎样\n"
              "- 承接上游图：SR §5.2 #1\n- 承接上游图：SR §3 #1\n")


class UpstreamDiagramsAreRegisteredInTheDesign(unittest.TestCase):
    """写作设计按需登记上游图由哪一节承接：一源多处、多源一节都合法；错身份、重复、空值点名；CRLF 与 LF 一致。"""

    def test_one_source_many_places_and_many_sources_one_place(self) -> None:
        plan = with_chapter("07-exceptions", "- 本章主线：y\n- 承接上游图：SR §5.1 #1",
                            with_chapter("05-flow", FLOW_CARRY))
        got = plan_in(plan, UPSTREAM)
        self.assertEqual([], got["problems"])
        places = {(c["source"], c["chapter"], c["at"]) for c in got["carry"]}
        self.assertEqual({("SR §5.1 #1", "05-flow", ""), ("SR §5.2 #1", "05-flow", "回执"),
                          ("SR §3 #1", "05-flow", "回执"), ("SR §5.1 #1", "07-exceptions", "")}, places)
        self.assertEqual([], plan_in(with_chapter("05-flow", FLOW_CARRY).replace("\n", "\r\n"),
                                     {k: v.replace("\n", "\r\n") for k, v in UPSTREAM.items()})["problems"])

    def test_bad_registrations_are_named(self) -> None:
        cases = {"不是当前上游里的图": FLOW_CARRY + "- 承接上游图：SR §9.9 #1\n",
                 "同一位置登记了两次": FLOW_CARRY + "- 承接上游图：SR §3 #1\n",
                 "没写图身份": FLOW_CARRY + "- 承接上游图：\n"}
        for needle, block in cases.items():
            with self.subTest(needle):
                problems = plan_in(with_chapter("05-flow", block), UPSTREAM)["problems"]
                self.assertTrue(any(needle in p for p in problems), problems)


READING_OK = ("## 阅读图选择\n\n### order-recovery\n- 阅读问题：清掉本地记录后靠什么恢复\n"
              "- 增益：把本地记录与远端事实放在一起对比\n- 放置：07-exceptions\n"
              "- 依据：spec/spec.md > 业务流程 > 回执\n- 依据：AR/story-src/figures/fig-a.mmd\n")


def reading(section: str) -> str:
    return BASE.split("## 阅读图选择", 1)[0] + section


class TheSkeletonIsReadInOnePlace(unittest.TestCase):
    """骨架缺在哪，一次报全、指得到位置；形状合法的标题、表、图原样交给核对与打底。"""

    def test_each_broken_shape_is_located(self) -> None:
        cases = {
            "未知章 ID": (BASE.replace("### 03-scope", "### 03-范围"),
                       ["「### 03-范围」不是章节合同里的章 ID"]),
            "空骨架": ("# 表达与映射卡\n\n## 骨架\n\n",
                    ["没有登记任何章"]),
            "重复章 ID": (BASE.replace("### 03-scope", "### 02-terms\n- 又一段\n\n### 03-scope"),
                       ["「### 02-terms」出现了两次"]),
            "没有骨架": (with_chapter("02-terms", ""), ["「### 02-terms」没有骨架"]),
            "缺骨架": (BASE.replace("## 骨架", "## 读法"), ["缺「## 骨架」"]),
            "形式为空": (with_chapter("06-features", "#### 本地数据\n形式："),
                     ["「形式：（空）」不认识", "表格", "有序列表"]),
            "不认识的形式": (with_chapter("06-features", "#### 本地数据\n形式：随手画"),
                        ["「形式：随手画」不认识", "流程图", "时序图", "状态图"]),
            "不涉及还留小节": (with_chapter("06-features", "- 不涉及：没有功能变化\n#### 本地数据\n- 依据：x"),
                          ["写了不涉及，却还留着"]),
            "五级标题没有上级": (with_chapter("06-features", "##### 重试入口\n- 依据：x"),
                           ["前面没有 #### 小节"]),
            "小节重名": (with_chapter("06-features", "#### 本地数据\n- 依据：x\n#### 本地数据\n- 依据：y"),
                      ["「本地数据」重复"]),
            "附录外小节": (with_chapter("10-appendix", "#### 补充说明\n- 依据：x"), ["附录只有合同那几节"]),
        }
        items = list(cases.items())
        plans = read_plans([text for _, (text, _) in items])
        for (name, (_, needles)), plan in zip(items, plans):
            with self.subTest(case=name):
                problems = "\n".join(plan["problems"])
                for needle in needles:
                    self.assertIn(needle, problems)

    def test_the_skeleton_carries_titles_forms_and_open_questions(self) -> None:
        block = FEATURES + "形式：时序图\n"          # 挂在「重试入口」这一小节下
        got = read_plan(with_chapter("06-features", block))
        self.assertEqual([], got["problems"])
        picks = [{k: v for k, v in s.items() if k != "index"} for s in got["structures"]]
        self.assertIn({"chapter": "06-features", "at": "本地数据", "kind": "table"}, picks,
                      "模板选的表格带上了列——列归写章时定")
        self.assertIn({"chapter": "06-features", "at": "失败提示", "under": "重试入口",
                       "kind": "diagram", "syntax": "sequenceDiagram"}, picks)
        self.assertEqual([{"chapter": "06-features", "at": "本地数据",
                           "text": "退出登录时是否清除待提交内容"}], got["rechecks"])
        titles = [h["title"] for h in got["features"]["h3"] if h.get("selected")]
        self.assertEqual(["本地数据", "失败提示"], titles)
        self.assertEqual([{"title": "重试入口", "parent": "失败提示"}], got["features"]["h4"])



def _not_started(base: Path) -> None:
    src = base / "doc" / "features" / FEATURE / "AR" / "story-src"
    (src / "story-template.md").unlink(missing_ok=True)
    shutil.rmtree(src / "drafts", ignore_errors=True)
    (src.parent / "story.md").unlink(missing_ok=True)


class PlanCase(StoryBuildCase):
    """从「Spec 写完、还没起手」开始：流程收口，设计、草稿与 Story 都不在。"""

    def setUp(self) -> None:
        super().setUp()
        self.plan = self.src / "story-template.md"

    def prepare(self) -> None:
        # 走完流程、撤掉设计、草稿与 Story：这一段同一组输入只真实跑一次，本例从这里起手
        skeleton_copy(FIXTURE, FEATURE, self.root, self.DESIGN, variant="plan-start", owner=Path(__file__),
                      then=_not_started, skeleton=False)

    def cmd(self, *args: str) -> tuple[int, str]:
        proc = subprocess.run(["node", str(BUILD), *args, "--feature", FEATURE,
                               "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=180)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

    def write_chapter(self, title: str, body: str) -> None:
        import re as _re  # noqa: PLC0415
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        ch = next((c for c in contract["chapters"] if c["id"] == title or c["title"] == title), None)
        assert ch is not None, f"未知章：{title}"
        story = self.story_path.read_text(encoding="utf-8")
        pat = _re.compile(
            rf"(?ms)(<!-- story-build:chapter {_re.escape(ch['id'])} -->\n## (?:\d+\.\s*)?{_re.escape(ch['title'])}\n)(.*?)(?=\n<!-- story-build:chapter |\Z)"
        )
        updated, n = pat.subn(lambda m: f"{m.group(1)}\n{body.strip()}\n", story, count=1)
        assert n == 1, f"未在 story.md 找到章锚 {ch['id']} / {ch['title']}"
        self.story_path.write_text(updated, encoding="utf-8")
        if ch.get("appendix"):
            self.cmd("project")

    def put(self, title: str, body: str) -> tuple[int, str]:
        self.write_chapter(title, body)
        return self.cmd("check", "--draft")

    def write_plan(self, text: str = BASE) -> None:
        self.plan.write_text(text, encoding="utf-8")


class TheFirstSkeletonAsksForTheDesign(PlanCase):
    def test_a_shell_is_made_and_the_next_action_is_to_write_it(self) -> None:
        code, out = self.cmd("skeleton")
        self.assertEqual(0, code, out)
        head = out.split("\n")[:3]
        self.assertTrue(head[0].startswith("NEXT: 按需写整篇映射卡"), head)
        self.assertIn("story-template.md", head[1], "INPUT 没给写作设计在哪")
        self.assertIn("init-analysis.md", head[1], "INPUT 没给来源初筛在哪")
        self.assertFalse((self.src / "drafts").exists(), "S06 退场后不应再建 drafts 目录")
        shell = self.plan.read_text(encoding="utf-8")
        self.assertIn("## 骨架", shell)
        self.assertNotIn("## 阅读主线", shell)
        self.assertNotIn("30–50", shell)
        for cid in ("04-solution", "05-flow", "06-features", "10-appendix"):
            self.assertIn(f"### {cid}", shell)

    def test_s24_real_skeleton_delivers_contract_and_ch1_to_ch4_guides(self) -> None:
        """S24：真实 `story-build skeleton` 在映射卡阶段与第 1–4 章逐章成文阶段均在 NEXT/INPUT 送达章节合同、guide、questions 与 boundary。"""
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        contract_rel = "doc/extensions/devops/base/skills/story/contracts/story-chapters.json"

        code0, out0 = self.cmd("skeleton")
        self.assertEqual(0, code0, out0)
        head0 = out0.splitlines()[:2]
        self.assertIn(contract_rel, head0[0])
        self.assertIn("各章 guide 确定主载体与是否建表/作图", head0[0])
        self.assertIn(f"章节合同 {contract_rel}", head0[1])

        self.write_plan(BASE)
        for idx, ch in enumerate(contract["chapters"][:4]):
            code, out = self.cmd("skeleton")
            self.assertEqual(0, code, out)
            head = out.splitlines()[:2]
            self.assertIn(f"直接在 AR/story.md 写「{ch['title']}」", head[0], (ch["id"], head))
            self.assertIn(f"章级指引：{ch['guide']}", head[0], ch["id"])
            self.assertIn("；".join(ch["questions"]), head[0], ch["id"])
            self.assertIn(f"完整细则主责：{ch['boundary']}", head[0], ch["id"])
            self.assertIn(f"章节合同 {contract_rel}", head[1], ch["id"])
            self.write_chapter(ch["id"], minimal_body(ch["title"], f"第 {idx + 1} 章「{ch['title']}」的实际正文。"))

        code5, out5 = self.cmd("skeleton")
        self.assertEqual(0, code5, out5)
        ch5 = contract["chapters"][4]
        self.assertIn(f"写「{ch5['title']}」", out5.splitlines()[0])
        self.assertIn(f"章级指引：{ch5['guide']}", out5.splitlines()[0])

    def test_check_names_shell_and_missing_design(self) -> None:
        """空壳写作设计按模板占位符点名；删掉写作设计时 check 点名台账缺，不因删除而通过。"""
        self.cmd("skeleton")
        code_shell, out_shell = self.cmd("check")
        self.assertEqual(1, code_shell, out_shell)
        self.assertIn("[⓪c 写作设计]", out_shell)
        self.assertIn("模板占位符", out_shell.split("[⓪c 写作设计]", 2)[-1])

        self.plan.unlink()
        code, out = self.cmd("check")
        self.assertEqual(1, code, out)
        self.assertIn("台账缺", out)
        self.assertIn("story-template.md（由 skeleton 建空壳", out)


class TheSkeletonBecomesTheDraft(PlanCase):
    def test_submit_and_check_hold_the_skeleton(self) -> None:
        self.write_plan(with_chapter("06-features", FEATURES))
        self.cmd("skeleton")
        code, out = self.put("功能说明", "提交后界面停在等待态。\n\n" + TABLE)
        self.assertEqual(1, code, out)
        self.assertIn("「功能说明」缺「失败提示」这一节", out)
        code, out = self.put("功能说明", "提交后界面停在等待态。\n\n" + TABLE
                             + "\n### 失败提示\n\n提交失败时停在原页面。\n")
        self.assertEqual(1, code, out)
        self.assertIn("缺「重试入口」这一小节", out)
        # 正文多出骨架外小节时照样合法
        code_extra, out_extra = self.put("功能说明", FEATURES_BODY + "\n### 骨架里没列的一节\n\n写作中发现的另一种受限情形。\n")
        self.assertEqual(0, code_extra, out_extra)
        code, out = self.put("功能说明", FEATURES_BODY)
        self.assertEqual(0, code, out)
        story = self.story_path.read_text(encoding="utf-8")
        self.story_path.write_text(story.replace("#### 重试入口\n\n在原页面再次提交。\n", ""),
                                   encoding="utf-8")
        _, out = self.cmd("check")
        self.assertIn("缺「重试入口」这一小节", out, "全篇 check 应拦住缺失小节")



class TheSkeletonBecomesTheDraftPart2(PlanCase):

    def test_a_form_is_checked_under_its_own_parent(self) -> None:
        """H4 的形式先定位父节：别的父节下的同名子节顶替不了。"""
        block = ("#### 甲路径\n- 答：甲怎么走\n##### 结果\n- 答：甲的结果\n形式：表格\n"
                 "- 描述：甲的结果与后续对照\n#### 乙路径\n- 答：乙怎么走\n##### 结果\n- 答：乙的结果\n")
        self.write_plan(with_chapter("06-features", block))
        self.cmd("skeleton")
        body = ("提交后界面停在等待态。\n\n### 甲路径\n\n甲这样走。\n\n#### 结果\n\n甲的结果说明。\n\n"
                "### 乙路径\n\n乙这样走。\n\n#### 结果\n\n| 结果 | 后续 |\n|---|---|\n| 成功 | 结束 |\n")
        code, out = self.put("功能说明", body)
        self.assertEqual(1, code, out)
        self.assertIn("甲路径·结果", out, "甲节缺的表被乙节的同名子节顶替了")


class TheSkeletonBecomesTheDraftPart3(PlanCase):

    def test_not_applicable_body_conflicts_with_a_skeleton_that_lists_structure(self) -> None:
        """骨架列了表图却写空模板或不适用正文时结构检查拦截；骨架改成「- 不涉及：<理由>」后，带非空理由单句通过形态核验（理由充分性与真实性交独立审查）。"""
        cases = {
            "小节与表": ("功能说明", "06-features", FEATURES),
            "小节图": ("异常与恢复", "07-exceptions", "#### 跨方恢复\n- 答：x\n形式：图"),
            "章级图与合同重合": ("业务流程", "05-flow", "- 本章主线：x\n形式：图"),
            "表与合同重合": ("验收", "08-acceptance", ACCEPTANCE_LINE),
        }
        ar_dir = self.src.parent
        ar_bak = Path(self._tmp.name) / "ar-bak"
        shutil.copytree(ar_dir, ar_bak)
        for idx, (name, (title, chapter_id, block)) in enumerate(cases.items()):
            with self.subTest(case=name):
                if idx > 0:
                    shutil.rmtree(ar_dir)
                    shutil.copytree(ar_bak, ar_dir)
                self.write_plan(with_chapter(chapter_id, block))
                self.cmd("skeleton")
                # 1) 裸空句「本需求不涉及。」无专用豁免，check --draft 与默认 check 均拦截
                code, out = self.put(title, "本需求不涉及。\n")
                self.assertEqual(1, code, out)
                if idx == 0:
                    code_full, out_full = self.cmd("check")
                    self.assertEqual(1, code_full, out_full)

                # 2) 带依据单句在骨架仍列结构时仍被结构冲突拦住；骨架改「- 不涉及：<理由>」后通过形态核验
                code, out = self.put(title, "本需求不涉及：本需求没有这部分。\n")
                self.assertEqual(1, code, out)

                self.write_plan(with_chapter(chapter_id, "- 不涉及：本需求没有这部分"))
                code, out = self.put(title, "本需求不涉及：本需求没有这部分。\n")
                self.assertEqual(0, code, f"骨架写了不涉及且正文给出非空依据后应通过形态核验：{out}")


#: 骨架点名要时序图的一节；围栏开头可以先有空行与 `%%` 注释，之后才是声明。
SEQUENCE = "#### 跨方恢复\n- 答：受理结果回到谁\n形式：时序图"
FLOW_FENCE = "```mermaid\nflowchart TD\nA-->B\n```\n"
SEQ_FENCE = ("```mermaid\n%% 先讲受理，再讲结果回到谁\n\nsequenceDiagram\n"
             "  申请方->>受理方: 提交\n  受理方-->>申请方: 受理结果\n```\n")


PAGE_HEAD = "| 页面 | 来路/入口 | 用户操作 | 正常结果 | 异常提示与去向 |\n|---|---|---|---|---|\n"
PAGE_PLAN = "- 本章主线：x\n形式：流程图\n#### 办理入口\n- 答：从哪进入、经过哪些页面、异常去哪\n形式：页面流转表"


class ThePageFlowTableIsChosenNotForced(PlanCase):
    """页面流转表是写作设计选的形式：选了才核，表头由合同给、可以在后面补列；没选不因「页面」二字强制。"""

    def body(self, table: str) -> str:
        return "提交之后等回执。\n\n" + FLOW_FENCE + "\n### 办理入口\n\n从首页进入办理。\n\n" + table

    def test_a_page_journey_and_chosen_table_rules(self) -> None:
        self.write_plan(with_chapter("05-flow", "- 本章主线：x\n形式：流程图\n#### 办理入口\n"
                                     "- 答：从哪进入、经过哪些页面、异常去哪\n形式：流程图"))
        self.cmd("skeleton")
        page_flow = ("```mermaid\nflowchart TD\n首页 -->|点办理| 办理页\n办理页 -->|提交成功| 结果页\n"
                     "办理页 -->|网络失败| 办理页\n结果页 -->|返回| 首页\n```\n")
        body = ("提交之后等回执。\n\n" + FLOW_FENCE + "\n### 办理入口\n\n从首页进入办理，失败留在办理页重试：\n\n"
                + page_flow + "\n成功后回到首页可见最新状态。\n")
        code, out = self.put("业务流程", body)
        self.assertEqual(0, code, out)

        self.write_plan(with_chapter("05-flow", PAGE_PLAN))
        self.cmd("skeleton")
        code, out = self.put("业务流程", self.body("没有表。\n"))
        self.assertEqual(1, code, out)
        self.assertIn("缺「页面流转表」", out)
        code, out = self.put("业务流程", self.body("| 步骤 | 说明 |\n|---|---|\n| 1 | 进入 |\n"))
        self.assertEqual(1, code, "别的表顶替了页面流转表")
        row = "| 办理页 | 首页「办理」 | 填写并提交 | 进入结果页 | 网络失败提示重试，留在办理页 | 有原图 |\n"
        head = PAGE_HEAD.replace("异常提示与去向 |", "异常提示与去向 | 备注 |").replace("|---|---|---|---|---|", "|---|---|---|---|---|---|")
        self.assertEqual(0, self.put("业务流程", self.body(head + row))[0], "补在后面的列不该挡")



class ASkeletonDiagramTypeIsHeld(PlanCase):
    """点名时序图之后流程图顶替不了；与合同要求重合时，一个缺口只报一次。"""

    def section(self, fence: str) -> str:
        return f"中断后重新进入。\n\n### 跨方恢复\n\n两边各自重试：\n\n{fence}"

    def test_any_named_diagram_type_is_held_and_reported_once(self) -> None:
        """图种由写作设计按内容判定，不偏向时序图：点名流程图与点名时序图双向互斥，重合缺口只报一次。"""
        self.write_plan(with_chapter("07-exceptions", "#### 跨方恢复\n- 答：失败后走哪条分支\n形式：流程图"))
        self.cmd("skeleton")
        code, out = self.put("异常与恢复", self.section(SEQ_FENCE))
        self.assertEqual(1, code, out)
        self.assertIn("「异常与恢复·跨方恢复」没有流程图", out)
        self.assertEqual(0, self.put("异常与恢复", self.section("```mermaid\ngraph TD\nA-->B\n```\n"))[0],
                         "graph 与 flowchart 是同一种图")

        self.write_plan(with_chapter("05-flow", "- 本章主线：x\n形式：时序图"))
        self.cmd("skeleton")
        code, out = self.put("业务流程", "提交之后等回执。\n")
        self.assertEqual(1, code, out)
        self.assertEqual(1, out.count("没有图") + out.count("没有时序图"), f"同一个缺口报了不止一次：{out}")
        code, out = self.put("业务流程", "提交之后等回执。\n\n" + FLOW_FENCE)
        self.assertEqual(1, code, out)
        self.assertIn("「业务流程」没有时序图", out, "章里已有流程图时没核图类型")
        self.assertEqual(0, self.put("业务流程", "提交之后等回执。\n\n" + SEQ_FENCE)[0])


class TenChaptersHandOverToTheRecheck(PlanCase):
    """十章写完：下一步是回看清单，输入给全——全文、写作设计、当前设计投影、来源初筛与原材料。"""

    def test_the_last_chapter_hands_over_to_the_recheck_list(self) -> None:
        self.write_plan(with_chapter("02-terms", "- 本章主线：解释等待态\n- 待核：等待态这个词评审人认不认得"))
        self.cmd("skeleton")
        for ch in json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))["chapters"]:
            self.write_chapter(ch["title"], minimal_body(ch["title"], f"「{ch['title']}」的正文。"))
        code, again = self.cmd("skeleton")
        self.assertEqual(0, code, again)
        head = again.split("\n")[:2]
        self.assertTrue(head[0].startswith("NEXT: 十章均已写完——回看"), head)
        for needle in ("story-template.md", "component-blueprint.review.md", "init-analysis.md",
                       ".backups/local/RR/prd-直接-v1.md"):
            self.assertIn(needle, head[1], f"回看的输入少了「{needle}」")
        self.assertIn("02-terms", again)
        self.assertIn("等待态这个词评审人认不认得", again)


class FixedTenChaptersContract(PlanCase):
    """固定十章合同：章名与章序固定不变，不改名、不换序、不省章；
    不涉及章保留原位并写简短依据，编号固定 1..10；改名/换序/缺章全部拒绝。"""

    def test_rename_reorder_omit_and_missing_chapter_are_rejected(self) -> None:
        # 1) 改名（已退出的 展示标题）必须被拒绝并指明章 ID
        renamed = with_chapter("05-flow", "- 展示标题：申请与使用流程\n- 本章主线：提交、等待与回执三步")
        self.write_plan(renamed)
        code, out = self.cmd("skeleton")
        self.assertEqual(0, code, out)
        code, out = self.cmd("check")
        self.assertEqual(1, code, out)
        self.assertIn("05-flow", out)
        self.assertIn("展示标题", out)

        # 2) 换序（05-flow 排到 04-solution 前）必须被拒绝并指明章 ID
        text = BASE
        start = text.index("### 04-solution\n")
        block = text[start:text.index("### 05-flow\n")]
        reordered = text[:start] + text[start + len(block):]
        at = reordered.index("### 06-features\n")
        self.write_plan(reordered[:at] + block + reordered[at:])
        code, out = self.cmd("check")
        self.assertEqual(1, code, out)
        self.assertIn("04-solution", out)
        self.assertIn("固定十章顺序", out)

        # 3) chapter 子命令已整体退出
        code, out = self.cmd("chapter", "--chapter", "02-terms")
        self.assertEqual(1, code, out)
        self.assertIn("不认识的命令", out)

    def test_inapplicable_chapter_stays_in_place_and_numbers_stay_1_to_10(self) -> None:
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        order = [c["id"] for c in contract["chapters"]]
        titles = {c["id"]: c["title"] for c in contract["chapters"]}
        plan = with_chapter("02-terms", "- 不涉及：没有需要单列解释的歧义术语")
        self.write_plan(plan)
        code, out = self.cmd("skeleton")
        self.assertEqual(0, code, out)
        story = self.story_path.read_text(encoding="utf-8")
        self.assertEqual([f"<!-- story-build:chapter {i} -->" for i in order],
                         [line for line in story.splitlines() if line.startswith("<!-- story-build:chapter ")])

        # 不涉及章保留在原位，只写简短依据，不强造表/图；其余章直接写进 AR/story.md
        self.write_chapter("02-terms", "本需求不涉及。没有需要单列解释的歧义术语。")
        for cid in [i for i in order if i != "02-terms"]:
            self.write_chapter(cid, minimal_body(titles[cid], f"「{titles[cid]}」的正文。"))
        code, out = self.cmd("check")
        self.assertNotIn("章标题与顺序", out, out)

        # 编号固定 1..10，不因 02-terms 不涉及而顺移；project 与 number 均幂等
        code, out = self.cmd("project")
        self.assertEqual(0, code, out)
        numbered = self.story_path.read_bytes()
        code, out = self.cmd("project")
        self.assertEqual(0, code, out)
        self.assertEqual(numbered, self.story_path.read_bytes(), "重复 project 改了字节")
        code, out = self.cmd("number")
        self.assertEqual(numbered, self.story_path.read_bytes(), "重复 number 改了字节")
        heads = [line for line in numbered.decode("utf-8").splitlines() if line.startswith("## ")]
        want = [f"## {n}. {titles[i]}" for n, i in enumerate(order, 1)]
        self.assertEqual(want, heads)

        # 删掉一章后，全篇检查按固定十章报错
        removed = numbered.decode("utf-8").replace(f"<!-- story-build:chapter 02-terms -->\n## 2. {titles['02-terms']}\n\n本需求不涉及。没有需要单列解释的歧义术语。\n\n", "")
        self.story_path.write_text(removed, encoding="utf-8")
        code, out = self.cmd("check")
        self.assertEqual(1, code, out)
        self.assertIn("章标题与顺序", out)
        self.assertIn(titles["02-terms"], out)
        self.story_path.write_bytes(numbered)

        # 单章去掉序号会被登记口径 check --registering 拦住
        unnumbered_one = numbered.decode("utf-8").replace(f"## 6. {titles['06-features']}", f"## {titles['06-features']}", 1)
        self.story_path.write_text(unnumbered_one, encoding="utf-8")
        code, reg_check = self.cmd("check", "--registering")
        self.assertEqual(1, code, reg_check)
        self.assertIn("定稿标题字面编号", reg_check)
        self.assertIn(titles["06-features"], reg_check)


class TheDesignIsRegisteredWithTheStory(PlanCase):
    """登记记下设计与决策登记的指纹：之后改了 check 点名、指向重新登记；重新登记之后不再点名。"""

    def register(self) -> None:
        sys.path.insert(0, str(FLOW.parent))
        from flow.state import STORY_REGISTERED  # noqa: PLC0415
        self.assertIn("AR/story-src/story-template.md", STORY_REGISTERED)
        feature_root = self.src.parent.parent
        path = self.src / "story-flow.json"
        flow = json.loads(path.read_text(encoding="utf-8"))
        flow["status"] = "story_written"
        flow["story_basis"] = design_kit.registered_basis(project_root_of(feature_root), feature_root.name)
        path.write_text(json.dumps(flow, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_an_edit_after_registration_is_named_until_registered_again(self) -> None:
        self.write_plan()
        self.cmd("skeleton")
        self.register()
        self.plan.write_text(self.plan.read_text(encoding="utf-8")
                             .replace("为什么要改提交后的等待体验", "登记之后改了：为什么要改提交后的等待体验"), encoding="utf-8")
        _, out = self.cmd("check")
        self.assertIn("AR/story-src/story-template.md 在成文登记之后改过", out)
        self.assertIn("story_flow.py story", out, "点名了却不说重新登记")
        code, out = self.cmd("skeleton")
        self.assertEqual(0, code, "登记之后 skeleton 是恢复动作，不该拒绝：" + out)

        self.register()
        _, out = self.cmd("check")
        self.assertNotIn("在成文登记之后改过", out, "重新登记之后设计仍被点名")


class S21InapplicableDraftReasonAndHeadingChapterName(PlanCase):
    """S21 R2：从真实 skeleton -> chapter -> prepare -> check --registering / --deliver 走三组对照：
    1) 空输入与通用空模板（裸「本需求不涉及。」/ 占位模板）均被拒且空输入不再提示写裸空句；
    2) 骨架自带依据直接落进草稿正文，提交后完整稿可见具体依据且保十个固定章位；
    3) 正常多级（### / ####）通过，跳级报错顺带标明所属章名。"""

    def test_three_groups_from_skeleton_to_deliver_and_heading_jump_names_chapter(self) -> None:
        for rel in ("base/skills/story/contracts/story-chapters.json", "base/rules/story-reader-rules.yaml"):
            dst = self.root / "doc" / "extensions" / "devops" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(DEV_EXT / rel, dst)
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        order = [c["id"] for c in contract["chapters"]]
        titles = {c["id"]: c["title"] for c in contract["chapters"]}
        self.write_plan()
        code, out = self.cmd("skeleton")
        self.assertEqual(0, code, out)

        # 组 1：空输入、裸空句与占位模板均被 check --draft 拒绝且不提示只写固定空句
        for bad_tpl in ("   \n", "本需求不涉及。", "本需求不涉及：{{写明本需求不适用的具体依据}}"):
            code, out = self.put("03-scope", bad_tpl)
            self.assertEqual(1, code, (bad_tpl, out))

        # 组 2：直接把带具体依据的正文写入 03-scope，其余 9 章一并写入 AR/story.md
        code, out = self.put("03-scope", "本需求不涉及：范围已在背景里交代。")
        self.assertEqual(0, code, out)

        # 组 3：功能说明写合法多级标题（### -> ####）；附录沿用夹具四节结构
        fixture_appendix = (FIXTURE / "doc" / "features" / FEATURE / "AR" / "story.md").read_text(encoding="utf-8").split("## 附录\n", 1)[1].strip()
        for cid in order:
            if cid == "03-scope":
                continue
            if cid == "06-features":
                body = "### 提交等待\n\n提交后界面停在等待态。\n\n#### 回执到达\n\n收到受理单编号后转为已回执。"
            elif cid == "10-appendix":
                body = fixture_appendix
            else:
                body = minimal_body(titles[cid], f"「{titles[cid]}」的实际正文。")
            self.write_chapter(cid, body)
        code, out = self.cmd("check", "--draft")
        self.assertEqual(0, code, out)
        self.story_path.write_text(
            self.story_path.read_text(encoding="utf-8").replace(f"# {FEATURE}\n", f"# {FEATURE} 甲需求\n", 1),
            encoding="utf-8",
        )

        # prepare 铺编号并生成审查对象；完整稿可见具体不涉及理由且固定 1..10 章位齐
        code, out = self.cmd("review", "--action", "prepare", "--reader", "task")
        self.assertEqual(0, code, out)
        full_story = self.story_path.read_text(encoding="utf-8")
        self.assertIn("## 3. 范围\n\n本需求不涉及：范围已在背景里交代。", full_story)
        self.assertIn("### 6.1 提交等待", full_story)
        self.assertIn("#### 6.1.1 回执到达", full_story)
        self.assertEqual(10, sum(1 for l in full_story.splitlines() if l.startswith("## ")))

        # 写入合法 PASS 审查报告并接收，登记后 --registering 与 --deliver 均通过
        design_kit.write_review(self.root, FEATURE, "pass")
        code, out = self.cmd("review", "--action", "prepare", "--reader", "task")
        self.assertEqual(0, code, out)
        code, out = self.cmd("check", "--registering")
        self.assertEqual(0, code, out)
        flow_path = self.src / "story-flow.json"
        flow = json.loads(flow_path.read_text(encoding="utf-8"))
        flow["status"] = "story_written"
        flow["story_basis"] = design_kit.registered_basis(self.root, FEATURE)
        flow_path.write_text(json.dumps(flow, ensure_ascii=False, indent=2), encoding="utf-8")
        code, out = self.cmd("check", "--deliver")
        self.assertEqual(0, code, out)

        # 跳级反例：去掉 ### 父级直接写 ####，层级报错顺带标明章名「功能说明」
        bad_story = full_story.replace("### 6.1 提交等待\n\n提交后界面停在等待态。\n\n#### 6.1.1 回执到达", "#### 回执到达")
        self.story_path.write_text(bad_story, encoding="utf-8")
        code, out = self.cmd("check", "--registering")
        self.assertEqual(1, code, out)
        self.assertIn("「功能说明」标题层级跳级", out)


class S05LightweightMappingCardAndOneWayCheck(PlanCase):
    """S05：轻量 30–50 行表达映射卡、单向可解析核验、正文增补子节放行、悬空映射报错及下游接口/退场验证。"""

    def test_s05_inputs_a_and_b_downstream_interfaces_and_retirements(self) -> None:
        # 1) 全仓 extensions/ 下 template-adjustments 零命中；29 量词保留，S06 已退场 drafts/**
        hits = [
            str(p.relative_to(REPO_ROOT))
            for p in (REPO_ROOT / "extensions").rglob("*")
            if p.is_file() and "template-adjustments" in p.read_text(encoding="utf-8", errors="ignore")
        ]
        self.assertEqual([], hits, f"extensions/ 仍残留 template-adjustments 引用：{hits}")
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        self.assertEqual(29, len(contract["heading_counters"]))
        self.assertNotIn("AR/story-src/drafts/**", contract["update_files"]["editable"])

        # 2) 通过真实导入路径引入含 1 张图的上游 SR，写 30–50 行以内轻量映射卡（仅登记关键章，不预写 10 章）
        inbox = self.src.parents[1] / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "design.md").write_text(
            "## 5. 业务流程\n\n### 5.1 签约\n\n```mermaid\nsequenceDiagram\n  用户->>系统: 发起签约\n  系统-->>用户: 返回结果\n```\n",
            encoding="utf-8",
        )
        (inbox / ".classify.json").write_text('{"design.md": "SR"}', encoding="utf-8")
        def _call_py_cli(main_fn, prog: str, *cli_args: str) -> None:
            argv = [prog, *cli_args, "--feature", FEATURE, "--project-root", str(self.root)]
            old_argv, old_out, old_err = sys.argv, sys.stdout, sys.stderr
            out_buf, err_buf = io.StringIO(), io.StringIO()
            flow_state.TAMPER_NOTES.clear()
            try:
                sys.argv, sys.stdout, sys.stderr = argv, out_buf, err_buf
                rc = int(main_fn() or 0)
            finally:
                sys.argv, sys.stdout, sys.stderr = old_argv, old_out, old_err
                flow_state.TAMPER_NOTES.clear()
            self.assertEqual(0, rc, out_buf.getvalue() + err_buf.getvalue())

        _call_py_cli(import_sources_cli.main, str(BUILD.parent / "import_sources.py"))
        _call_py_cli(story_flow_cli.main, str(FLOW), "round")
        mat = json.loads((self.src / "materials.json").read_text(encoding="utf-8"))
        sr_src = next(s for s in mat["sources"] if s.get("class") == "SR")
        sr_rel = sr_src["versions"][-1]["readable"]["path"]
        bp_path = self.src.parent.parent / "blueprint" / "component-blueprint.yaml"
        import yaml  # noqa: PLC0415
        bp_doc = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        sr_ver = sr_src["versions"][-1]["readable"]
        base_item = dict(bp_doc["discovery"]["inputs"]["current_scope_items"][0])
        base_item.update({
            "id": "sr-design",
            "title": "系统设计签约流程",
            "source_ref": f"doc/features/{FEATURE}/{sr_rel}",
            "summary": "上游签约时序设计",
        })
        for k in ("source_sha256", "sha256", "digest"):
            if k in base_item:
                base_item[k] = f"sha256:{sr_ver['sha256']}"
        bp_doc["discovery"]["inputs"]["current_scope_items"].append(base_item)
        bp_path.write_text(yaml.safe_dump(bp_doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        design_kit.render_projection(self.root, FEATURE, design_kit.ACCESS)

        card = (
            "# 表达与映射卡\n\n"
            "## 骨架\n\n"
            "### 04-solution\n"
            "#### 方案协作分工\n"
            "形式：流程图\n"
            "- 依据：decision:signup-ownership\n\n"
            "### 05-flow\n"
            "#### 签约流程\n"
            "形式：时序图\n"
            "- 承接上游图：SR §5.1 #1\n"
            "- 依据：view:runtime/flow:signup-flow\n"
            "- 待核：跨日结果确认的查询时效\n"
        )
        self.write_plan(card)
        code, out = self.cmd("skeleton")
        self.assertEqual(0, code, out)

        # 3) 输入 A（合法深化）：写完方案协作视图并写登记的 ### 签约流程（含时序图），额外增补未登记的 #### 跨日结果确认 表格
        sol_body = "### 方案协作分工\n\n由端侧发起请求，受理服务裁定状态。\n\n```mermaid\nflowchart LR\n  A[端侧]-->B[受理]\n```\n"
        code_sol, out_sol = self.put("04-solution", sol_body)
        self.assertEqual(0, code_sol, f"第 4 章可选协作视图应通过 check --draft：{out_sol}")
        flow_body = (
            "### 签约流程\n\n"
            "用户发起签约后由前端送达签约服务并返回结果：\n\n"
            "```mermaid\nsequenceDiagram\n  用户->>服务: 提交签约\n  服务-->>用户: 签约结果\n```\n\n"
            "- 明确拒绝时留在签约页展示原因。\n\n"
            "#### 跨日结果确认\n\n"
            "| 状态 | 用户看到 | 下一步 |\n|---|---|---|\n"
            "| 确认中 | 签约结果确认中 | 稍后查询 |\n"
        )
        code, out = self.put("05-flow", flow_body)
        self.assertEqual(0, code, f"合法增补未登记子节应放行：{out}")

        # 校验结构接口返回值，并核对独审任务仅出现承接段落标签（语义对齐由独立审查判断）
        probe = (
            "import {pathToFileURL} from 'node:url'; import * as fs from 'node:fs'; import * as path from 'node:path';"
            "const wp = await import(pathToFileURL(process.argv[1]).href);"
            "const rr = await import(pathToFileURL(process.argv[2]).href);"
            "const root = process.argv[3]; const feature = process.argv[4];"
            "const contract = JSON.parse(fs.readFileSync(process.argv[5], 'utf-8'));"
            "const fr = path.join(root, 'doc', 'features', feature);"
            "const ctx = {contract, projectRoot: root, args: {feature}, featureRoot: fr,"
            " srcDir: path.join(fr, 'AR', 'story-src'), storyPath: path.join(fr, 'AR', 'story.md'),"
            " templatePath: path.join(fr, 'AR', 'story-src', 'story-template.md')};"
            "const plan = wp.readWritingPlan(ctx);"
            "const story = fs.readFileSync(ctx.storyPath, 'utf-8');"
            "const targets = wp.carryTargets(plan, story);"
            "const basis = wp.basisSections(plan).filter(b => b.refs.length);"
            "const task = rr.readerReviewTask(root, feature);"
            "process.stdout.write(JSON.stringify({problems: plan.problems, targets, basis, rechecks: plan.rechecks, hasPair: task.includes('承接它的「业务流程 > 签约流程」'), hasAdjust: task.includes('template-adjustments')}));"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", probe, "--",
             str(PLAN_MODULE), str(DEV_EXT / "base" / "hooks" / "shared" / "reader-review-task.mjs"),
             str(self.root), FEATURE, str(CONTRACT_PATH)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, cwd=str(REPO_ROOT),
        )
        self.assertEqual(0, proc.returncode, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertEqual([], got["problems"])
        self.assertEqual(1, len(got["targets"]))
        self.assertIsNone(got["targets"][0]["problem"])
        self.assertEqual([["decision:signup-ownership"], ["view:runtime/flow:signup-flow"]], [b["refs"] for b in got["basis"]])
        self.assertEqual("跨日结果确认的查询时效", got["rechecks"][0]["text"])
        self.assertTrue(got["hasPair"], "独审任务未出现承接段落标签")
        self.assertFalse(got["hasAdjust"], "独审任务仍残留 template-adjustments")

        # 4) 输入 B（映射悬空）：删掉正文里的 ### 签约流程，单向可解析核验必须指明悬空映射项
        story = self.story_path.read_text(encoding="utf-8")
        self.story_path.write_text(story.replace("### 签约流程", "### 其他名称"), encoding="utf-8")
        code, out = self.cmd("check")
        self.assertEqual(1, code, out)
        self.assertIn("签约流程", out)
        self.assertIn("SR §5.1 #1", out)

    def test_s16_empty_registered_h4_rejected_and_shell_is_compact_fillable(self) -> None:
        """S16 (R1 & R2 / 2.0.9 S02)：空壳只含 ## 骨架（退出阅读主线、描述与行数门槛）；已登记 #### 仅剩空标题时 check 均拒绝，补齐后放行且允许额外未登记子节。"""
        ev_dir = REPO_ROOT / "output" / "evidence" / "2.0.9-s16"
        ev_dir.mkdir(parents=True, exist_ok=True)

        # R2-a: skeleton 生成的空壳只保留 ## 骨架 与关键章结构映射，不再包含 ## 阅读主线 / 30–50 行 / 拟增强
        code, out = self.cmd("skeleton")
        self.assertEqual(0, code, out)
        shell = self.plan.read_text(encoding="utf-8")
        (ev_dir / "shell-generated.md").write_text(shell, encoding="utf-8")
        self.assertNotIn("### 01-background", shell)
        self.assertNotIn("## 阅读主线", shell)
        self.assertNotIn("- 描述：", shell)
        self.assertNotIn("拟增强", shell)
        for needle in ("## 骨架", "### 04-solution", "### 05-flow", "### 06-features", "### 10-appendix", "- 承接上游图：", "- 依据：", "- 不涉及："):
            self.assertIn(needle, shell)

        # R1: 无阅读主线仅含 ## 骨架，登记带 - 依据： 的 ##### 失败分支，在 story 中仅写空标题 #### 失败分支 时 check 均拒绝
        card = (
            "# 表达与映射卡\n\n"
            "## 骨架\n\n"
            "### 06-features\n"
            "#### 凭据提交\n"
            "- 依据：view:runtime/flow:submit-credential\n"
            "##### 失败分支\n"
            "- 依据：view:runtime/flow:submit-credential-fail\n"
        )
        self.write_plan(card)
        code, out = self.cmd("skeleton")
        self.assertEqual(0, code, out)

        empty_h4_body = (
            "### 凭据提交\n\n"
            "用户点击提交后由受理服务校验参数并返回凭据号。\n\n"
            "#### 失败分支\n"
        )
        before = self.story_path.read_text(encoding="utf-8")
        code, out = self.put("06-features", empty_h4_body)
        self.assertEqual(1, code, f"已登记 #### 仅剩空标题时 check --draft 应拒绝：{out}")
        self.assertIn("失败分支", out)
        self.assertIn("没有正文", out)

        # 全篇 check 同样拦截
        code_chk, out_chk = self.cmd("check")
        (ev_dir / "story-empty-h4-check.txt").write_text(
            f"[check --draft exit={code}]\n{out}\n\n[check exit={code_chk}]\n{out_chk}\n",
            encoding="utf-8",
        )
        self.assertEqual(1, code_chk, out_chk)
        self.assertIn("失败分支", out_chk)
        self.assertIn("没有正文", out_chk)

        # 补齐 #### 失败分支 正文并额外增补未登记的 #### 人工复核 后，chapter 与 check 均通过
        self.story_path.write_text(before, encoding="utf-8")
        filled_body = (
            "### 凭据提交\n\n"
            "用户点击提交后由受理服务校验参数并返回凭据号。\n\n"
            "#### 失败分支\n\n"
            "网络超时或服务拒绝时停留在当前页面，展示错误原因并保留用户输入供重试。\n\n"
            "#### 人工复核\n\n"
            "风控触发时转入人工复核队列，不自动重试。\n"
        )
        code_ok, out_ok = self.put("06-features", filled_body)
        (ev_dir / "story-valid-h4-check.txt").write_text(f"[chapter exit={code_ok}]\n{out_ok}\n", encoding="utf-8")
        self.assertEqual(0, code_ok, f"补齐已登记子节正文并增补未登记子节应放行：{out_ok}")


if __name__ == "__main__":
    unittest.main()
