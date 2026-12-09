"""一章解析一次：`core/story/document.mjs` 的视图，与判据对它的消费。

判据各自切文时，同一章在一次 check 里会被切上七八遍，而每一处对「围栏里的算不算」
「小节到哪结束」都有自己的一份答案——首表误认与围栏样例顶替真小节都是从这里来的。
这一份锁两件事：**视图本身的语义**（原文不动、围栏不入正文、表知道自己在哪一节），
以及**一次 check 里每章只解析一次**。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from ext_workspace import link_harness_yaml, DEV_EXT, DEV_ROOT
from designed_fixture import designed_copy

REPO_ROOT = Path(__file__).resolve().parents[2]
EXT = DEV_EXT
CORE = EXT / "base" / "skills" / "story" / "scripts" / "core"
DOCUMENT = CORE / "story-doc.mjs"
BUILD = CORE / "story-build.mjs"
FIXTURE = (REPO_ROOT / "test" / "fixtures" / "failure-modes"
           / "R01-verdict-echo" / "good")
FEATURE = "REQ-DEMO"

CHAPTER = (
    "章首一段话。\n"
    "\n"
    "```mermaid\n"
    "flowchart TD\n"
    "  A --> B\n"
    "```\n"
    "\n"
    "### 甲节\n"
    "\n"
    "| 编号 | 说明 |\n"
    "|---|---|\n"
    "| AC-1 | 提交成功 |\n"
    "\n"
    "### 乙节的业务名更长\n"
    "\n"
    "正文。\n"
    "\n"
    "```markdown\n"
    "### 假节\n"
    "\n"
    "| 交付物 | 给谁 |\n"
    "|---|---|\n"
    "```\n"
    "\n"
    "结尾一句。\n")


def node_eval(script: str, *args: str) -> object:
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script, "--", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, cwd=str(REPO_ROOT))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


class ViewCase(unittest.TestCase):
    """两个取法：整章视图，以及按名字查一个小节拿到的正文与表。"""

    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")

    def view(self, text: str = CHAPTER) -> dict:
        return node_eval(
            "import {pathToFileURL} from 'node:url';"
            "const m = await import(pathToFileURL(process.argv[1]).href);"
            "const v = m.parseChapter(process.argv[2]);"
            "const hasDia = !m.chapterStructureProblems({title:'业务流程', structure:{diagram:true}}, v).some(p => p.includes('没有图'));"
            "process.stdout.write(JSON.stringify({text: v.text, tables: v.tables,"
            "  sections: v.sections.map(s => s.name), fences: v.fences,"
            "  diagram: hasDia, 全章表: v.tables.map(t => t.header)}));",
            str(DOCUMENT), text)

    def section(self, text: str, name: str) -> dict:
        return node_eval(
            "import {pathToFileURL} from 'node:url';"
            "const m = await import(pathToFileURL(process.argv[1]).href);"
            "const v = m.parseChapter(process.argv[2]);"
            "const sec = v.sections.filter(s => s.name === process.argv[3] || s.name.includes(process.argv[3]));"
            "const exact = v.sections.filter(s => s.name === process.argv[3]);"
            "const hit = exact.length === 1 ? exact[0] : (exact.length === 0 && sec.length === 1 ? sec[0] : null);"
            "const body = hit ? hit.body.join('\\n') : null;"
            "const tables = hit ? v.tables.filter(t => t.line > hit.from && t.line < hit.to).map(t => t.header) : null;"
            "process.stdout.write(JSON.stringify({body, tables}));",
            str(DOCUMENT), text, name)


class TheViewKeepsWhatJudgesNeed(ViewCase):
    def test_a_table_belongs_to_the_section_it_sits_in(self) -> None:
        """共享整章视图：原文逐字节保留、围栏内假结构不入正文、表与小节精确/包含归属一致。"""
        v = self.view()
        self.assertEqual(CHAPTER, v["text"])
        self.assertEqual(["甲节", "乙节的业务名更长"], v["sections"], "围栏里的标题成了小节")
        self.assertNotIn("交付物", json.dumps(v["tables"], ensure_ascii=False),
                         "围栏里的表算成了本章的表")
        self.assertEqual([{"header": ["编号", "说明"], "line": 9}], v["tables"])
        self.assertEqual([["编号", "说明"]], v["全章表"])

        sec_a = self.section(CHAPTER, "甲节")
        self.assertIn("AC-1", sec_a["body"])
        self.assertEqual([["编号", "说明"]], sec_a["tables"])

        sec_b_prefix = self.section(CHAPTER, "乙节")
        self.assertIsNotNone(sec_b_prefix["body"], "合同给的是这一节讲什么，作者按业务命名")
        self.assertIn("结尾一句。", sec_b_prefix["body"], "围栏之后的正文被吞掉了")
        self.assertEqual([], self.section(CHAPTER, "乙节的业务名更长")["tables"], "那一节在但没有表")

        sec_missing = self.section(CHAPTER, "没有这一节")
        self.assertIsNone(sec_missing["body"])
        self.assertIsNone(sec_missing["tables"], "那一节缺席与「有节没表」不是一回事")


    def test_only_a_drawing_fence_counts_as_a_diagram(self) -> None:
        self.assertTrue(self.view()["diagram"])
        self.assertFalse(self.view('一段话。\n\n```json\n{"a": 1}\n```\n')["diagram"],
                         "贴一段数据不该顶掉这一章该画的那张图")
        v = self.view("一段话。\n\n```mermaid\nflowchart TD\n")
        self.assertEqual(1, len(v["fences"]), "没闭合的围栏也要看得见")
        self.assertTrue(v["diagram"])




class FencesCloseOnlyOnTheirOwnMarker(ViewCase):
    """围栏只能被**同种、不短于它**的标记关闭。

    一个反引号块里贴一段波浪号样例是常事；把任意围栏行都当关闭符，样例里的标题与表
    就会被算成本章的正文结构——贴一段别处的示例即可满足必要结构，后面的范围也跟着错位。
    """

    BT = "`" * 3
    TD = "~" * 3

    def test_a_different_kind_of_fence_does_not_close_the_block(self) -> None:
        v = self.view(chr(10).join([
            "章首一段。", "",
            self.BT + "text",
            self.TD + "markdown",
            "### 交付物", "",
            "| 交付物 | 给谁 | 做什么用 |", "|---|---|---|", "| a | b | c |",
            self.TD,
            self.BT, "",
            "后面的正文还要被认出来。", "",
            "### 真的交付物", "",
            "| 交付物 | 给谁 | 做什么用 |", "|---|---|---|", "| 说明 | 评审人 | 过目 |",
        ]))
        self.assertEqual(["真的交付物"], v["sections"], "样例里的标题成了本章小节")
        self.assertEqual(1, len(v["tables"]), "样例里的表算成了本章的表")

    def test_structure_after_a_real_close_is_seen_again(self) -> None:
        v = self.view(chr(10).join([
            self.BT + "json", '{"a": 1}', self.BT, "", "### 真节", "",
            "| 编号 | 可观察的通过条件 |", "|---|---|", "| AC-1 | 显示编号 |",
        ]))
        self.assertEqual(["真节"], v["sections"])
        self.assertEqual([["编号", "可观察的通过条件"]], v["全章表"])
        self.assertFalse(v["diagram"], "数据围栏不是图")


class SameNameSectionsKeepTheirOwnTables(ViewCase):
    """两个同名小节各管自己的表：按名字记归属，后一节的表会被算给前一节。

    形状是第一个「交付物」只有一句话、第二个才有完整表。同一父节下精确同名就是两处认不开：
    取第一个是替作者猜，前一节缺表被后一节的表顶替通过——两处都不取，按歧义报。
    """

    def test_two_exact_same_names_are_not_guessed(self) -> None:
        """精确同名两处都不取、按歧义报；只匹配一处的小节照常查到自己的表。"""
        text = chr(10).join([
            "### 交付物", "", "前节无表。", "",
            "### 交付物", "",
            "| 交付物 | 给谁 | 做什么用 |", "|---|---|---|", "| 说明 | 评审人 | 过目 |",
        ])
        got = self.section(text, "交付物")
        self.assertIsNone(got["body"], "同名两处却取了一处的正文")
        self.assertIsNone(got["tables"], "同名两处却取了一处的表")
        ambiguous = node_eval(
            "import {pathToFileURL} from 'node:url';"
            "const m = await import(pathToFileURL(process.argv[1]).href);"
            "process.stdout.write(JSON.stringify(m.chapterStructureProblems({title:'交付', structure:{h3:[{title:process.argv[3]}]}}, m.parseChapter(process.argv[2]))));",
            str(DOCUMENT), text, "交付物")
        self.assertTrue(ambiguous and "同时像「交付物」、「交付物」" in ambiguous[0], ambiguous)

        other = chr(10).join([
            "### 交付物", "", "前节无表。", "",
            "### 交付物与接收方", "",
            "| 交付物 | 给谁 | 做什么用 |", "|---|---|---|", "| 说明 | 评审人 | 过目 |",
        ])
        self.assertEqual([["交付物", "给谁", "做什么用"]],
                         self.section(other, "交付物与接收方")["tables"])


class SectionShapesAreChecked(ViewCase):
    """同一章里同名小节两处、小节标题下什么都没有：章提交与全篇 check 同一条判据点名。"""

    CHAPTER = chr(10).join([
        "章首一段。", "",
        "### 取件提醒", "",
        "### 取件提醒", "",
        "到柜后提醒取件。", "",
        "### 状态流转", "",
        "```mermaid", "stateDiagram-v2", "  A --> B", "```", "",
        "```markdown", "### 样例里的节", "### 样例里的节", "```", "",
        "### 结尾", "",
        "收尾一句。",
    ])

    def problems(self, text: str) -> list[str]:
        import tempfile  # noqa: PLC0415
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "w"
            fr = root / "doc" / "features" / "CH901"
            (fr / "AR" / "story-src").mkdir(parents=True)
            (root / "doc" / "extensions").mkdir(parents=True, exist_ok=True)
            (root / "doc" / "extensions" / "manifest.yaml").write_text('schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n', encoding="utf-8")
            (root / "doc" / "extensions" / "devops" / "knowledge").mkdir(parents=True, exist_ok=True)
            (root / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml").write_text("entries: []\n", encoding="utf-8")
            (fr / "AR" / "story-src" / "state.json").write_text(json.dumps({"schema": 1, "feature": "CH901"}), encoding="utf-8")
            (fr / "AR" / "story.md").write_text(f"# CH901 测试\n\n## 功能说明\n\n{text}\n", encoding="utf-8")
            return node_eval(
                "import {pathToFileURL} from 'node:url';"
                "const sc = await import(pathToFileURL(process.argv[1]).href);"
                "const c = await import(pathToFileURL(process.argv[2]).href);"
                "const ctx = c.requirementContext(process.argv[3], process.argv[4]);"
                "process.stdout.write(JSON.stringify(sc.storyCheck(ctx, {registration: false, draft: true}).problems));",
                str(CORE / "story-check.mjs"), str(CORE / "story" / "context.mjs"), str(root), str(fr))

    def test_a_repeated_and_an_empty_section_are_named(self) -> None:
        """同名两处、无正文小节各自点名；仅图小节与围栏样例标题不误报。"""
        got = self.problems(self.CHAPTER)
        repeated = [p for p in got if "两个「取件提醒」" in p]
        empty = [p for p in got if "「取件提醒」小节下面没有正文" in p]
        self.assertEqual(1, len(repeated), got)
        self.assertEqual(1, len(empty), got)
        self.assertIn("小节按标题名认", repeated[0], "没说这条怎么判")
        self.assertIn("只有标题的小节读者读不到内容", empty[0], "没说这条怎么判")
        self.assertFalse([p for p in got if "状态流转" in p or "样例里的节" in p or "结尾" in p], got)


class OnlyACleanMarkerLineCloses(ViewCase):
    """关闭行的三个条件：同种标记、不短于开启标记、标记之后到行末只有空白。

    开启行与关闭行不是同一种语法。把带语言信息的那一行（一段样例的开启行）当成关闭符，
    两件坏事同时发生：样例里的标题与表泄漏成本章结构，真正的关闭符又被当成新的开启，
    它后面的真正文跟着丢掉。
    """

    BT = "`" * 3

    def sample_block(self, second: str) -> str:
        """外层是一段 text 围栏，里面贴一段样例：`second` 是样例的那一行。"""
        return chr(10).join([
            self.BT + "text",
            second,
            "### 样例里的节", "",
            "| 甲 | 乙 |", "|---|---|",
            self.BT,
            "### 真的节", "",
            "| 编号 | 可观察的通过条件 |", "|---|---|", "| AC-1 | 显示编号 |",
        ])

    def test_a_marker_with_trailing_content_does_not_close(self) -> None:
        for second in (self.BT + "markdown", self.BT + " 说明", self.BT + ".",
                       self.BT + "text 再来一段"):
            with self.subTest(second=second):
                v = self.view(self.sample_block(second))
                self.assertEqual(["真的节"], v["sections"],
                                 f"「{second}」被当成了关闭行，样例里的标题泄漏进结构")
                self.assertEqual([["编号", "可观察的通过条件"]], v["全章表"],
                                 "样例里的表算进来了，或真正文的表丢了")
        for closer in ("~" * 3, "`" * 2, self.BT):
            with self.subTest(four_open_closer=closer):
                v = self.view(chr(10).join([
                    "`" * 4, "### 样例里的节", "| 甲 | 乙 |", "|---|---|", closer, "### 也在围栏里",
                    "`" * 4, "", "### 真的节", "",
                    "| 编号 | 可观察的通过条件 |", "|---|---|", "| AC-1 | 显示编号 |",
                ]))
                self.assertEqual(["真的节"], v["sections"], f"「{closer}」关上了不该关的围栏")
                self.assertEqual([["编号", "可观察的通过条件"]], v["全章表"])

    def test_a_bare_marker_or_only_whitespace_closes(self) -> None:
        for closer in (self.BT, self.BT + "   ", self.BT + "\t", "`" * 5):
            with self.subTest(closer=closer):
                v = self.view(chr(10).join([
                    self.BT + "text", "样例正文。", closer, "", "### 真的节", "",
                    "| 编号 | 可观察的通过条件 |", "|---|---|", "| AC-1 | 显示编号 |",
                ]))
                self.assertEqual(["真的节"], v["sections"], f"「{closer}」没关上围栏")
                self.assertEqual([["编号", "可观察的通过条件"]], v["全章表"])


class OneFenceScannerForEveryConsumer(unittest.TestCase):
    """围栏的开闭判断**只有一处**：`fenceRanges`。别处一律从它派生。

    从前三份（切章、区间定位、重编号）后来两份（`parseChapter` 与掩码）。两份在样例上
    一致不等于只有一份实现：以后改一个边界条件仍要改两处，而漏改的那一处会静默切错。
    这一组按**实际消费者**断言，不数 helper。
    """

    #: 四种「关不上」：不同种、比开启短、标记后还有字、压根没有关闭行
    OPEN = "`" * 4
    CASES = {
        "不同种": "~" * 4,
        "更短": "`" * 3,
        "尾随内容": "`" * 4 + " json",
        "没有关闭行": None,
    }

    def consumers(self, chapter_body: str) -> dict:
        """一次跑完四个消费者：章视图、切章、区间定位、重编号。"""
        src = rf"""
        import {{ parseChapter, storySections, chapterSpan, renumberStory, fenceRanges }}
          from {json.dumps(DOCUMENT.resolve().as_uri())};
        const CONTRACT = JSON.parse(process.argv[3]);
        const body = process.argv[2];
        const story = '# AR1 夹具\n\n## 背景\n\n' + body + '\n\n## 术语\n\n正文。\n';
        const view = parseChapter(body);
        process.stdout.write(JSON.stringify({{
          sections: view.sections.map(s => s.raw),
          tables: view.tables.length,
          closed: view.fences.map(f => f.closed),
          chapters: storySections(story).map(s => s.raw),
          spanEndsAtNext: (() => {{
            const at = chapterSpan(story, '背景');
            return at ? story.slice(at.start, at.end).includes('## 术语') : null;
          }})(),
          numbered: renumberStory(story, CONTRACT.chapters, CONTRACT.heading_counters)
            .split('\\n').filter(l => /^###\\s+\\d/.test(l)),
          fenced: fenceRanges(body.split(/\r?\n/)).reduce((n, f) => n + (f.to - f.from + 1), 0),
        }}));
        """
        contract = (EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json"
                    ).read_text(encoding="utf-8")
        proc = subprocess.run(["node", "--input-type=module", "-e", src, "x",
                               chapter_body, contract],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def body_for(self, closer) -> str:
        rows = [self.OPEN, "### 样例里的节", "## 样例里的章", "| 甲 | 乙 |", "|---|---|", "| 1 | 2 |"]
        if closer is not None:
            rows.append(closer)
        rows += ["### 后面的真节", "", "本节正文。"]
        return "\n".join(rows)

    def test_an_unclosable_marker_keeps_everything_inside_for_all_consumers(self) -> None:
        """关不上就一路到末行——**四个消费者对同一段文字给同一个答案**。

        「后半篇被吞掉」本身不是这里要修的事：它是围栏没关上的必然后果，
        由章提交那一条「围栏没有闭合」拒绝（见 test_story_build）。这里锁的是一致：
        不能出现「切章认为吞了、定位认为没吞」这种两份实现各说一套。
        """
        for name, closer in self.CASES.items():
            with self.subTest(case=name):
                out = self.consumers(self.body_for(closer))
                self.assertEqual([], out["sections"], "围栏里的 H3 顶替了真小节")
                self.assertEqual(0, out["tables"], "围栏里的表被算成本章的表")
                self.assertEqual([False], out["closed"], "关不上的围栏被当成关上了")
                self.assertEqual(["背景"], out["chapters"],
                                 "切章与视图对「后半篇在围栏里」给出了不同答案")
                self.assertTrue(out["spanEndsAtNext"], "定位与切章对不上")
                self.assertEqual([], out["numbered"], "围栏里的标题被编了号")

        legal = self.consumers(self.body_for(self.OPEN))
        self.assertEqual(["后面的真节"], legal["sections"])
        self.assertEqual(["背景", "术语"], legal["chapters"])
        self.assertEqual(0, legal["tables"], "围栏里的表仍不算本章的")
        # 编号只按位置铺，本用例不核它铺到第几号；这里只核**围栏里那一行没被铺上号**。
        self.assertNotIn("样例里的节", "".join(legal["numbered"]))



class OneRuleOnEveryPath(unittest.TestCase):
    """同一段带围栏样例的文字，语言红线、图身份、附录投影、材料清单四条路径给同一个答案。

    样例里的标题、表、图与文档坐标都是被引用的例子：四反引号里嵌三反引号、`~~~` 围栏、
    围栏里的 `## ` 标题，哪一条路径都不该把它们当成真的。
    """

    OUTER = "`" * 4

    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")

    def run_js(self, body: str, *argv: str):
        script = ("import {pathToFileURL} from 'node:url';"
                  "const at = (f) => pathToFileURL(" + json.dumps(str(CORE)) + " + '/' + f).href;"
                  + body)
        proc = subprocess.run(["node", "--input-type=module", "-e", script, "--", *argv],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def test_the_redline_skips_quoted_samples(self) -> None:
        text = "\n".join([
            "# AR1 夹具", "", "## 背景", "",
            self.OUTER + "markdown", "见 spec §5.1。", "```mermaid", "flowchart TD", "```", "## 样例章", self.OUTER, "",
            "~~~text", "口径以 prd.md 为准。", "~~~", "",
            "正文里写着 prd.md。",
        ])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "w"
            fr = root / "doc" / "features" / "AR1"
            (fr / "AR" / "story-src").mkdir(parents=True)
            (root / "doc" / "extensions").mkdir(parents=True, exist_ok=True)
            (root / "doc" / "extensions" / "manifest.yaml").write_text('schema_version: "2.0"\nkind: host\nplugins:\n  devops:\n    enabled: true\n', encoding="utf-8")
            (root / "doc" / "extensions" / "devops" / "knowledge").mkdir(parents=True, exist_ok=True)
            (root / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml").write_text("entries: []\n", encoding="utf-8")
            (fr / "AR" / "story-src" / "state.json").write_text(json.dumps({"schema": 1, "feature": "AR1"}), encoding="utf-8")
            (fr / "AR" / "story.md").write_text(text, encoding="utf-8")
            hits = self.run_js(
                "const sc = await import(at('story-check.mjs'));"
                "const c = await import(at('story/context.mjs'));"
                "const ctx = c.requirementContext(process.argv[1], process.argv[2]);"
                "const probs = sc.storyCheck(ctx, {registration: false, draft: true}).problems;"
                "process.stdout.write(JSON.stringify(probs.filter(p => p.includes('文档坐标'))));",
                str(root), str(fr))
            self.assertEqual(1, len(hits), hits)
            self.assertIn("prd.md", hits[0])
            self.assertNotIn("spec §5.1", hits[0])

    def test_diagram_identity_skips_quoted_samples(self) -> None:
        text = "\n".join([
            "## 5. 业务流程", "",
            self.OUTER + "markdown", "### 9.9 样例节", "```mermaid", "flowchart TD", "  X --> Y", "```", self.OUTER, "",
            "### 5.2 真节", "",
            "~~~mermaid", "flowchart TD", "  A --> B", "~~~",
        ])
        ids = self.run_js("const m = await import(at('figures.mjs'));"
                          "process.stdout.write(JSON.stringify(m.diagramsOf(process.argv[1]).map(d => d.id)));", text)
        self.assertEqual(["§5.2 #1"], ids)

    def test_the_material_list_is_located_past_quoted_headings(self) -> None:
        story = "\n".join([
            "# AR1 夹具", "", "## 背景", "", "~~~markdown", "## 附录", "### 材料清单", "~~~", "",
            "## 附录", "", self.OUTER, "### 材料清单", "- 样例", self.OUTER, "",
            "### 材料清单", "", "- 真材料",
        ])
        span = self.run_js("const m = await import(at('story-doc.mjs'));"
                           "process.stdout.write(JSON.stringify(m.subsectionSpan(process.argv[1], '附录', '材料清单')));",
                           story)
        self.assertEqual("- 真材料", story.split("\n")[span["start"] + 1])

    def test_a_name_matching_two_sections_is_named_not_guessed(self) -> None:
        chapter = "\n".join(["### 参与方与分工", "", "甲。", "", "### 参与方不在本轮", "", "乙。"])
        got = self.run_js(
            "const d = await import(at('story-doc.mjs'));"
            "const v = d.parseChapter(process.argv[1]);"
            "process.stdout.write(JSON.stringify(d.chapterStructureProblems({title: '业务方案', structure: {h3: [{title: '参与方'}]}}, v)));",
            chapter)
        self.assertEqual(1, len(got), got)
        self.assertIn("同时像「参与方与分工」、「参与方不在本轮」", got[0])

    def test_s20_chapter2_prose_without_table_passes_chapter_contract(self) -> None:
        contract = json.loads((EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))
        terms_ch = next(c for c in contract["chapters"] if c["id"] == "02-terms")
        problems = self.run_js(
            "const d = await import(at('story-doc.mjs'));"
            "process.stdout.write(JSON.stringify(d.chapterStructureProblems(JSON.parse(process.argv[1]), d.parseChapter(process.argv[2]))));",
            json.dumps(terms_ch, ensure_ascii=False),
            "本需求只出现「等待态」一个概念，指回执到达前界面保持查询中的状态，就近一句话已说明清楚。",
        )
        self.assertEqual([], problems)

    def test_s24_next_steps_delivers_contract_guide_questions_boundary_and_matches_reader(self) -> None:
        """S24：story-check.mjs::nextSteps 在第 1–10 章成文步均送达 story-chapters.json 与 ch.guide/questions/boundary，
        且与 reader-review-task.mjs 及 story-write.md 口径一致。"""
        contract = json.loads((EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))
        story_write = (EXT / "base" / "skills" / "story" / "phases" / "story-write.md").read_text(encoding="utf-8")
        self.assertNotIn("主叙事反复使用的概念必须进术语表", story_write)
        self.assertIn("单概念就近一句话释清即可，仅相邻易混概念再建辨析表", story_write)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "work"
            shutil.copytree(EXT.parent, root / "doc" / "extensions", ignore=shutil.ignore_patterns("__pycache__"))
            link_harness_yaml(root)
            fr = root / "doc" / "features" / FEATURE
            src = fr / "AR" / "story-src"
            src.mkdir(parents=True)
            (src / "materials.json").write_text(json.dumps({"sources": [], "materials": []}), encoding="utf-8")
            (src / "story-template.md").write_text("# 映射卡\n\n## 骨架\n", encoding="utf-8")
            story_path = fr / "AR" / "story.md"
            story_path.write_text("# REQ-DEMO 甲需求\n\n## 1. 背景\n\n<!-- 待写：背景 -->\n", encoding="utf-8")

            got = self.run_js(
                "import * as path from 'node:path';"
                "const ch = await import(at('story-check.mjs'));"
                "const rr = await import(pathToFileURL(process.argv[4]).href);"
                "const contract = JSON.parse(process.argv[2]);"
                "const root = process.argv[1];"
                "const fr = path.join(root, 'doc', 'features', process.argv[3]);"
                "const ctx = {contract, projectRoot: root, featureRoot: fr, srcDir: path.join(fr, 'AR', 'story-src'),"
                " storyPath: path.join(fr, 'AR', 'story.md'), templatePath: path.join(fr, 'AR', 'story-src', 'story-template.md'),"
                " scriptPath: path.join(root, 'doc', 'extensions', 'devops', 'base', 'skills', 'story', 'scripts', 'core', 'story-build.mjs'),"
                " args: {feature: process.argv[3]}};"
                "const mappingOut = ch.nextSteps(ctx, '<!-- 待写：背景 -->', '待写映射卡', {plan: {problems: ['空骨架']}, docs: []});"
                "const chapterOuts = Object.fromEntries(contract.chapters.map(c => [c.id, ch.nextSteps(ctx, `## ${c.title}\\n\\n<!-- 待写：${c.title} -->\\n`, '待成文', {plan: {problems: []}, docs: []})]));"
                "const taskText = rr.readerReviewTask(root, process.argv[3]);"
                "process.stdout.write(JSON.stringify({mappingOut, chapterOuts, taskText}));",
                str(root), json.dumps(contract, ensure_ascii=False), FEATURE,
                str(root / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "reader-review-task.mjs"),
            )

        contract_rel = "doc/extensions/devops/base/skills/story/contracts/story-chapters.json"
        m_lines = got["mappingOut"].splitlines()
        self.assertIn(contract_rel, m_lines[0])
        self.assertIn("各章 guide 确定主载体与是否建表/作图", m_lines[0])
        self.assertIn(f"章节合同 {contract_rel}", m_lines[1])

        for idx, ch in enumerate(contract["chapters"]):
            out_lines = got["chapterOuts"][ch["id"]].splitlines()
            self.assertIn(f"章级指引：{ch['guide']}", out_lines[0], ch["id"])
            self.assertIn("；".join(ch["questions"]), out_lines[0], ch["id"])
            self.assertIn(f"完整细则主责：{ch['boundary']}", out_lines[0], ch["id"])
            self.assertIn(f"章节合同 {contract_rel}", out_lines[1], ch["id"])
            if idx < 4:
                self.assertIn(f"［{ch['guide']}］", got["taskText"], ch["id"])
                self.assertIn("；".join(ch["questions"]), got["taskText"], ch["id"])
            else:
                self.assertTrue(ch.get("guide") and ch.get("questions") and ch.get("boundary"), ch["id"])
                self.assertIn(f"［{ch['guide']}］", got["taskText"], ch["id"])

if __name__ == "__main__":
    unittest.main()
