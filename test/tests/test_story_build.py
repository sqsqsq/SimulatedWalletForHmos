"""`story-build` 各命令的单元断言——init 派生什么、chapter 怎么落盘、check 拦什么。

台账（`check_failure_modes.py`）判的是**形态回不回来**：一个已知会犯的错，机制现在抓不抓得住。
本文件判的是**判据本身的边界**：同一条判据，改一个字符就该翻面的那些地方。两者都要有，
因为台账只覆盖曾经真实发生过的错，而边界是它没走到的地方。

夹具借用 `R01-verdict-echo/good`——它是一份最小但完整的工作区（材料 + story + 激活清单 +
）。每个用例在**副本**上跑：这几条命令会写 `story.md` 与写作设计，
在夹具原地跑会把它写脏，且上一个用例的产物会影响下一个。
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from ext_workspace import link_framework, link_harness_yaml, DEV_EXT, DEV_EXT_ROOT, DEV_ROOT
import design_kit  # noqa: E402
import shared_state  # noqa: E402
from designed_fixture import FIXTURE_JUDGEMENTS, REAL_RUN_DESIGN, designed_copy, ensure_flow_state, skeleton_copy  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from flow_steps import walk_to_complete

REPO_ROOT = Path(__file__).resolve().parents[2]
IMAGES = (DEV_EXT / "base" / "skills/story/scripts/core/story/images.mjs")
BUILD = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story-build.mjs"
ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
FIXTURE = (REPO_ROOT / "test" / "fixtures" / "failure-modes"
           / "R01-verdict-echo" / "good")
FEATURE = "REQ-DEMO"
FLOW = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story_flow.py"
IMPORT = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "import_sources.py"
#: 一份协议齐全的最小写作设计（十章各一段、结构选择为空）——测正文路径的用例起手前放它。
PLAN_FIXTURE = FIXTURE / "doc" / "features" / FEATURE / "AR" / "story-src" / "story-template.md"


def with_carry(plan: str, sources, chapter: str = "05-flow", section: str | None = None) -> str:
    """写作设计里给一章（或它的一个 #### 小节）登记承接上游图：每个来源一行 `- 承接上游图：<身份>`。"""
    head = f"#### {section}\n" if section else f"### {chapter}\n"
    at = plan.index(f"### {chapter}\n")
    if section:
        at = plan.index(head, at)
    end = plan.index("\n", at + len(head))
    return plan[:end + 1] + "".join(f"- 承接上游图：{s}\n" for s in sources) + plan[end + 1:]


ZONE_BEGIN = "<!-- story-build:begin "
ZONE_END = "<!-- story-build:end -->"
#: 附录有机器区的设计：两条配置明细投进「技术契约·配置项」，一条埋点明细投进「埋点」
ZONE_DESIGN = {"details": [
    design_kit.story_detail("detail-flag", "configuration", "自动充值开关", "默认关闭，随版本放开。"),
    design_kit.story_detail("detail-limit", "configuration", "单日发起上限", "单日最多三次，超过当天不再发起。"),
    design_kit.story_detail("detail-sign", "event", "签约成功率", "签约成功的尝试 ÷ 全部签约尝试。")]}
CONFIG_ZONE = "技术契约·配置项"


def zone_bounds(lines: list[str], prefix: str | None = None) -> list[tuple[int, int]]:
    """每段机器区的起止行号（含首尾标记）。"""
    prefix = prefix or ZONE_BEGIN
    out = []
    for i, line in enumerate(lines):
        if line.startswith(prefix):
            out.append((i, next(k for k in range(i + 1, len(lines)) if lines[k].strip() == ZONE_END)))
    return out

CHAPTER_OUT_OF_CONTRACT = "第十五章"
QUOTE = "提交之后回执没到之前，界面停在等待态"


# 机制按运行环境选 shell（`story/drafts.mjs` 的 `SHELL`）：有 SHELL 变量的是 POSIX shell，
# Windows 上没有它的是 PowerShell。测试用同一条规则选，跑的就是机制引参数时对准的那个。
SHELL = "bash" if os.environ.get("SHELL") or os.name != "nt" else "powershell"


def run_in_shell(command: str, cwd=None) -> subprocess.CompletedProcess:
    """把渲染出来的命令**原样交给宿主的命令行**跑一遍。"""
    exe = shutil.which("pwsh") or shutil.which("powershell")
    args = ([exe, "-NoProfile", "-Command", command + "; exit $LASTEXITCODE"]
            if SHELL == "powershell" else ["bash", "-lc", command])
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=180,
                          cwd=None if cwd is None else str(cwd))


def _chapter_bodies(story_path) -> dict:
    """把 story 切成 {章标题: 正文}——夹具的引文要从真正的那一章里取。"""
    out, cur, buf = {}, None, []
    if story_path is None or not Path(story_path).is_file():
        return out
    for line in Path(story_path).read_text(encoding="utf-8").split("\n"):
        if line.startswith("## "):
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur, buf = line[3:].strip(), []
            continue
        if cur is not None:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return out


def _is_empty_chapter(body: str) -> bool:
    """不涉及章：正文以不涉及结论起头。"""
    return body.strip().startswith("本需求不涉及")


def _chapter_quote(body: str) -> str:
    """取该章正文的一段连续原文作引文。

    不能只找散文句：术语章与异常章天然是表、业务流程章天然是图，
    它们里面的文字同样是「答了这个问题」的证据。所以按**原文顺序**拼，
    取够长的一段——check 只要求它是该章的逐字子串且 ≥12 字。
    """
    for line in body.split("\n"):
        s = line.strip()
        if not s or s.startswith(("#", "```", "~~~")):
            continue
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            cells = [c for c in cells if c and not set(c) <= set("-: ")]
            if not cells:
                continue
            s = max(cells, key=len)
        if len(s) >= 14:
            return s[:60]
    return ""


def _appendix_title() -> str:
    """附录那一章的标题从合同取——用例不写死章名，合同改了它跟着变。"""
    contract = json.loads((DEV_EXT / "base" / "skills/story/contracts"
                           / "story-chapters.json").read_text(encoding="utf-8"))
    hit = next((c for c in contract.get("chapters") or [] if c.get("appendix")), None)
    return (hit or {}).get("title", "")


class StoryBuildCase(unittest.TestCase):
    """每个用例一份新工作区（交给设计、蓝图已准入）；子类只关心自己那一条判据。"""

    #: 蓝图带的设计内容（`designed_copy` 的 design）；要附录机器区的子类给 ZONE_DESIGN
    DESIGN: dict | None = None

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "work"
        self.prepare()
        self.addCleanup(self._tmp.cleanup)
        self.src = self.root / "doc" / "features" / FEATURE / "AR" / "story-src"
        self.story_path = self.root / "doc" / "features" / FEATURE / "AR" / "story.md"

    def prepare(self) -> None:
        """本例的起点；被测动作在起骨架之后的子类改从共享的骨架前态起步。"""
        designed_copy(FIXTURE, FEATURE, self.root, self.DESIGN)

    # ---- 驱动 ----

    def run_build(self, command: str) -> subprocess.CompletedProcess:
        if command == "skeleton":
            ensure_flow_state(self.root, FEATURE, self.src)
        return subprocess.run(
            ["node", str(BUILD), command, "--feature", FEATURE,
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def init_audit(self) -> None:
        """起手状态：Story 成文要用的依据就位。

        业务评审载体已退出，起手不再需要决策件；这里保留调用点，夹具不再预填业务决定。
        """

    def check_output(self) -> tuple[int, str]:
        proc = self.run_build("check")
        return proc.returncode, ((proc.stderr or "") + (proc.stdout or "")).strip()

    def assert_check_names(self, needle: str) -> str:
        """check 必须失败，且**点名**了原因——笼统说「有问题」等于没有区分力。"""
        code, out = self.check_output()
        self.assertEqual(code, 1, f"check 应当失败却过了：{out}")
        self.assertIn(needle, out)
        return out

    # ---- 产物读写 ----

    def story(self) -> str:
        return self.story_path.read_text(encoding="utf-8")

    def rewrite_story(self, old: str, new: str) -> None:
        text = self.story()
        self.assertIn(old, text, "夹具变了，用例要跟着改")
        self.story_path.write_text(text.replace(old, new), encoding="utf-8")


class AMissingRequirementDirectoryIsNamed(unittest.TestCase):
    """工程根或需求名写错：先说需求目录不存在、在哪，不往下报「台账缺」这类以目录存在为前提的问题，也不建目录。"""
    #: 命令行入口本身的见证：走真实进程（conftest「进程内宿主」）
    REAL_CLI = True

    def test_the_directory_and_the_inputs_are_named(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "工程"
            root.mkdir()
            proc = subprocess.run(["node", str(BUILD), "check", "--feature", "NO-SUCH", "--project-root", str(root)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            out = (proc.stderr or "") + (proc.stdout or "")
            self.assertEqual(1, proc.returncode, out)
            self.assertIn(str(root / "doc" / "features" / "NO-SUCH"), out)
            self.assertIn("不存在", out)
            self.assertNotIn("台账缺", out)
            self.assertEqual([], list(root.iterdir()), "报错前建了目录")


class TestArchiveRedlines(StoryBuildCase):
    """归档件四红线里机器判得了的那条：正文不许出现仓内路径。

    术语表实体词守恒随逐单元系统退场，这个类只剩红线这一面。
    """

    def test_repo_path_in_story_is_named(self) -> None:
        self.init_audit()
        self.rewrite_story("## 背景\n\n提交后等待回执期间需保持可见等待态，避免重复提交。",
                           "## 背景\n\n详见 doc/features/REQ-DEMO/AR/design.md。")
        self.assert_check_names("仓内路径")


class TestErrorWordingPointsAtForm(StoryBuildCase):
    """报错说的是「这一类事实的落点长什么样」，不是一张待抄的字面清单。

    上一版报的是「落点标在『附录』，但那一章里找不到：WalletMain、cardId、…」。
    模型逐轮照做，把这些字面一个个抄进附录——首跑那个占了全篇 58% 的倾倒区
    不是模型自己想出来的，是门禁一条一条教出来的（失败数 35→11→9→1→6→18）。
    """

    def drop_from_appendix(self, fragment: str) -> None:
        self.rewrite_story(fragment, "")

    def test_the_bare_token_list_style_is_gone_from_the_source(self) -> None:
        """禁止样式在源码里也不该留——留着下一轮就会有人接回去。"""
        source = (DEV_EXT / "base" / "skills/story/scripts/core/story-build.mjs"
                  ).read_text(encoding="utf-8")
        self.assertNotIn("但那一章里找不到", source)


class TestProcessFilesStayOutOfTheArRoot(StoryBuildCase):
    """AR 根下只有交付文档：过程件（如评审处置台账）进 story-src。"""

    def ar(self) -> Path:
        return self.root / "doc" / "features" / FEATURE / "AR"

    def test_a_file_in_the_root_is_moved_as_is(self) -> None:
        self.init_audit()
        # 拿一个**中性的过程件**当例子：判的是「AR 根只放交付件」这条通用规则，
        # 不绑任何一份具体台账的名字（旧的 review-disposition.json 已随回流退场）。
        (self.ar() / "update-notes.md").write_text("过程记录\n", encoding="utf-8")
        out = self.assert_check_names("AR/update-notes.md 不该在这一层")
        self.assertIn("辅助件的落点是 AR/story-src/", out)

    def test_the_ledger_in_story_src_is_not_a_stray(self) -> None:
        self.init_audit()
        (self.src / "update-notes.md").write_text("过程记录\n", encoding="utf-8")
        _, out = self.check_output()
        self.assertNotIn("update-notes.md", out)


class TestRequirementIdInTitle(StoryBuildCase):
    """大标题带需求编号——归档件离开这个仓库后，编号是它回到需求系统的唯一一根绳子。"""

    def test_title_without_the_id_is_named(self) -> None:
        self.init_audit()
        first = self.story().split("\n", 1)[0]
        self.rewrite_story(first, "# " + first[2:].replace(FEATURE, "").strip())
        out = self.assert_check_names("大标题：缺需求编号")
        self.assertIn(FEATURE, out, "报错要把该写的编号给出来")


class TestRedlineScope(StoryBuildCase):
    """逐类作用域：工程标识只管附录之外，文档坐标全篇判；一行命中几种坐标只报一条。"""

    def _put_in_appendix(self, line: str) -> None:
        """作者说明写在规约一节末尾：作者区，机器区之外。"""
        anchor = "### 埋点"
        self.assertIn(anchor, self.story())
        self.rewrite_story(anchor, line + "\n\n" + anchor)

    def test_a_doc_coordinate_in_the_appendix_is_named(self) -> None:
        """附录里作者写的那部分同样随归档走：指向不随归档的文件，放在哪里读者都打不开。"""
        self.init_audit()
        self.assertEqual(0, self.check_output()[0])
        self._put_in_appendix("口径以 PRD §3.2 为准。")
        self.assert_check_names("：文档坐标「")

    def test_one_line_with_several_coordinates_is_one_report(self) -> None:
        """同一行里既有章节坐标又有文件名：一条报错，两处都列出来——不再由两道判据各报一次。"""
        self.init_audit()
        self._put_in_appendix("口径见 spec §5.1 与 prd.md。")
        out = self.assert_check_names("：文档坐标「spec §5.1」「prd.md」")
        self.assertEqual(1, out.count("：文档坐标「"), "同一行几处坐标应只报一条")
        self.assertNotIn("悬空引用", out)

    def test_identifiers_stay_legal_in_the_appendix(self) -> None:
        """附录仍是工程标识的落点——顺手把它一起收紧，作者就无处可写了。"""
        self.init_audit()
        self._put_in_appendix("| 接口 | 用途 |\n|---|---|\n| queryLossState | 查挂失结果 |")
        self.assertEqual(0, self.check_output()[0])


class TheMachineZoneIsCheckedAgainstItsSource(StoryBuildCase):
    """附录的机器区与真源（当前蓝图）逐区逐行比 —— **不先 project 再比**。

    先 project 再比是必绿的：那等于拿刚写下去的东西跟自己比。这一组直接改盘上的机器区
    （改字、删行、换序、破标记）与真源，check 必须发现，且**一个字节都不许写**。
    """

    DESIGN = ZONE_DESIGN

    def setUp(self) -> None:
        super().setUp()
        self.init_audit()
        code, out = self.check_output()
        self.assertEqual(0, code, "夹具起点本该是干净的：" + out)

    def zone_lines(self, name: str) -> tuple[int, int, list[str]]:
        lines = self.story().split("\n")
        at = next(i for i, l in enumerate(lines)
                  if l.startswith("<!-- story-build:begin " + name + " "))
        end = next(i for i in range(at + 1, len(lines))
                   if lines[i].strip() == "<!-- story-build:end -->")
        return at, end, lines

    def rewrite(self, lines: list[str]) -> None:
        self.story_path.write_text("\n".join(lines), encoding="utf-8")

    def expect_caught(self, needle: str = "机器区") -> None:
        before = self.story_path.read_bytes()
        code, out = self.check_output()
        self.assertEqual(1, code, "改过的机器区没被发现：" + out)
        self.assertIn(needle, out)
        self.assertEqual(before, self.story_path.read_bytes(), "只读检查写了盘")

    def body(self, at: int, end: int, lines: list[str]) -> list[int]:
        return [i for i in range(at + 1, end) if lines[i].strip()]

    def test_a_change_outside_the_title_is_caught(self) -> None:
        """只比标题的老判据看不见这一类：明细名没动，说明被改了。"""
        at, end, lines = self.zone_lines(CONFIG_ZONE)
        target = next(i for i in range(at + 1, end) if "默认关闭" in lines[i])
        lines[target] = lines[target].replace("默认关闭", "默认打开", 1)
        self.rewrite(lines)
        self.expect_caught()

    def test_a_deleted_row_is_caught(self) -> None:
        at, end, lines = self.zone_lines(CONFIG_ZONE)
        del lines[self.body(at, end, lines)[-1]]
        self.rewrite(lines)
        self.expect_caught()

    def test_a_reordered_pair_of_rows_is_caught(self) -> None:
        """行序算在内：拿 Set 比集合的老判据换了顺序也看不见。"""
        at, end, lines = self.zone_lines(CONFIG_ZONE)
        body = self.body(at, end, lines)
        self.assertGreaterEqual(len(body), 2)
        lines[body[-1]], lines[body[-2]] = lines[body[-2]], lines[body[-1]]
        self.rewrite(lines)
        self.expect_caught()

    def test_a_broken_end_marker_is_caught(self) -> None:
        at, end, lines = self.zone_lines(CONFIG_ZONE)
        lines[end] = "<!-- 结束标记被改坏了 -->"
        self.rewrite(lines)
        self.expect_caught("结束标记")

    def test_a_duplicated_zone_is_caught(self) -> None:
        at, end, lines = self.zone_lines(CONFIG_ZONE)
        self.rewrite(lines[:end + 1] + lines[at:end + 1] + lines[end + 1:])
        self.expect_caught("两段机器区")

    def test_a_design_source_that_does_not_hold_is_not_an_empty_expectation(self) -> None:
        """评审投影不在（设计来源不成立）：不按「期望为空」放行，报出来源与责任方。"""
        (self.root / "doc" / "features" / design_kit.blueprint_of(self.root, FEATURE) / "blueprint"
         / "component-blueprint.review.md").unlink()
        self.expect_caught("评审投影")

    def test_an_unknown_machine_zone_is_not_author_text(self) -> None:
        """合同里没有这个名字的机器区：它没有真源可比，会一直冒充现行投影。"""
        at, endline, lines = self.zone_lines(CONFIG_ZONE)
        extra = ["<!-- story-build:begin obsolete · 由某处生成，改它请改真源 -->",
                 "| 旧 | 行 |", "|---|---|", "| 1 | 2 |", "<!-- story-build:end -->"]
        self.rewrite(lines[:endline + 1] + [""] + extra + lines[endline + 1:])
        self.expect_caught("obsolete")

    def test_an_orphan_end_marker_is_caught(self) -> None:
        at, endline, lines = self.zone_lines(CONFIG_ZONE)
        self.rewrite(lines[:endline + 1] + ["", "<!-- story-build:end -->"]
                     + lines[endline + 1:])
        self.expect_caught("孤立")

    def test_a_nested_begin_marker_is_caught(self) -> None:
        """一个结束只配一个开始：两个开始都去认后面同一行，其中一段的边界是编的。"""
        at, endline, lines = self.zone_lines(CONFIG_ZONE)
        inner = "<!-- story-build:begin 材料清单 · 由登记的冻结输入生成，改它请改真源 -->"
        self.rewrite(lines[:at + 1] + [inner] + lines[at + 1:])
        self.expect_caught("还没关上")

    def test_a_changed_source_is_caught(self) -> None:
        """蓝图修订了而机器区没跟着重投——报的是区与它的责任真源，不是让作者改机器区。"""
        design_kit.change_blueprint(self.root, FEATURE, ACCESS, "默认关闭，随版本放开。", "默认关闭，灰度后放开。")
        before = self.story_path.read_bytes()
        code, out = self.check_output()
        self.assertEqual(1, code, out)
        self.assertIn("机器区", out)
        self.assertIn("内容以真源为准", out, "没有指出内容以真源为准")
        self.assertEqual(before, self.story_path.read_bytes(), "只读检查写了盘")

    def test_an_unadmitted_blueprint_is_still_the_source_of_every_zone(self) -> None:
        """当前蓝图没准入照样是成文来源：机器区仍逐行与它比，不因准入状态停下，也不按「期望为空」放行。"""
        design_kit.change_blueprint(self.root, FEATURE, ACCESS, "  admission:\n    status: pass", "  admission:\n    status: fail")
        self.assertEqual(0, self.check_output()[0])
        at, end, lines = self.zone_lines(CONFIG_ZONE)
        target = next(i for i in range(at + 1, end) if "默认关闭" in lines[i])
        lines[target] = "默认打开。"
        self.rewrite(lines)
        self.expect_caught()

    def test_the_authors_own_words_next_to_the_zone_are_left_alone(self) -> None:
        """作者解释区在机器标记之外：不参加比较，也不被生成器重写。"""
        at, end, lines = self.zone_lines(CONFIG_ZONE)
        note = "这一节的取舍见业务方案章。"
        self.rewrite(lines[:at] + [note, ""] + lines[at:])
        code, out = self.check_output()
        self.assertEqual(0, code, "作者写在机器区旁边的话被当成了改动：" + out)
        proc = self.run_build("project")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn(note, self.story(), "project 把作者的解释冲掉了")


class TheStoryNeedsTheBlueprintCommonAcceptance(StoryBuildCase):
    """零 CU 的 Story 不经过 Spec/Plan：适用条目在蓝图里没有共同验收时，附录不能投、交付门不放行；
    删掉唯一一条是设计缺口，补回承担对象上的真实验收后恢复。"""

    def blueprint_path(self) -> Path:
        return (self.root / design_kit.features_dir(self.root) / design_kit.blueprint_of(self.root, FEATURE)
                / "blueprint" / "component-blueprint.yaml")

    def drop_criterion(self) -> bytes:
        canonical = self.blueprint_path()
        original = canonical.read_bytes()
        lines = canonical.read_text(encoding="utf-8").splitlines(keepends=True)
        start = next(i for i, line in enumerate(lines) if line.strip() == "- id: AC-G01")
        indent = len(lines[start]) - len(lines[start].lstrip())
        end = start + 1
        while end < len(lines) and len(lines[end]) - len(lines[end].lstrip()) > indent:
            end += 1
        design_kit.change_blueprint(self.root, FEATURE, ACCESS, "".join(lines[start:end]), "")
        return original

    def test_the_unique_acceptance_is_required_before_projection_and_delivery(self) -> None:
        skeleton = self.run_build("skeleton")
        self.assertEqual(0, skeleton.returncode, skeleton.stdout + skeleton.stderr)
        original = self.drop_criterion()
        before = self.story_path.read_bytes()
        for command in ("project", "check"):
            with self.subTest(command=command):
                proc = self.run_build(command)
                out = (proc.stdout or "") + (proc.stderr or "")
                self.assertEqual(1, proc.returncode, f"{command} 在没有共同验收时放行了：{out}")
                self.assertIn("没有共同验收承接它", out)
                self.assertIn("SMP-01", out)
                self.assertIn("由设计职责在 component-design 里修订", out)
                self.assertEqual(before, self.story_path.read_bytes(), "投影/检查在输入不成立时写了盘")
        self.blueprint_path().write_bytes(original)
        design_kit.render_projection(self.root, FEATURE, ACCESS)
        self.assertEqual(0, self.run_build("project").returncode)
        self.assertEqual(0, self.run_build("check").returncode)


class TheAuthorSectionsTakeAnyForm(StoryBuildCase):
    """附录里作者写的节（接口、数据、规约、取舍说明）收段落、表或列表；空着才报。只有机器区的节仍按投影或「不涉及」判。"""

    TABLE = ("| 规约 | 编号 | 判定 | 依据 |\n|---|---|---|---|\n"
             "| 甲域约束 | SMP-01 | 命中 | 本需求新增提交入口，受理单编号在入口生成 |\n"
             "| 甲域约束 | SMP-02 | 不命中 | 本需求没有任何上报动作 |\n")
    PROSE = ("甲域约束 SMP-01 适用：本需求新增提交入口，受理单编号由入口生成并承担它；"
             "SMP-02 不适用，本需求没有任何上报动作。\n")

    def setUp(self) -> None:
        super().setUp()
        self.init_audit()

    def structure_line(self, out: str) -> list[str]:
        return [line for line in out.splitlines() if "附录·规约」：" in line]

    def test_a_paragraph_and_a_list_are_both_legal(self) -> None:
        for body in (self.PROSE, "- " + self.PROSE):
            with self.subTest(body=body[:2]):
                text = self.story()
                self.story_path.write_text(text.replace(self.TABLE, body), encoding="utf-8")
                _, out = self.check_output()
                self.assertEqual([], self.structure_line(out), out)
                self.story_path.write_text(text, encoding="utf-8")

    def test_an_empty_author_section_is_named(self) -> None:
        self.rewrite_story("每条规约在本需求上命中与否及依据。\n\n" + self.TABLE, "")
        out = self.assert_check_names("附录·规约」：没有内容")
        self.assertIn("段落、表或列表都可以", out)


class TheReadersRenderTheNativeObjects(unittest.TestCase):
    """附录读取器：原生对象的字段原样排出，不补、不改写、不推断；表头与标签来自章节合同。

    接口、数据与规约由作者按蓝图写业务摘要（完整契约在设计参考），没有读取器；这里核仍由脚本投影的几区。
    """

    READERS = DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "appendix-readers.mjs"
    CONTRACT = DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json"

    def rows(self, zone: str, blueprint: dict) -> list[str]:
        """按合同里这一区登记的读取器，对一份蓝图记录算出机器区的行。"""
        script = (
            "import * as fs from 'node:fs';"
            "const [readers, contract, zone, bp] = process.argv.slice(1);"
            "const { READERS } = await import(readers);"
            "const c = JSON.parse(fs.readFileSync(contract, 'utf-8'));"
            "const sections = c.chapters.find(x => x.appendix).projection.sections;"
            "const [section, h4] = zone.split('·');"
            "const def = h4 ? sections[section].h4.find(x => x.title === h4) : sections[section];"
            "const gaps = [];"
            "const rows = READERS[def.reader].rows({ blueprint: JSON.parse(bp) }, def, zone, gaps);"
            "process.stdout.write(JSON.stringify({ rows, gaps }));")
        proc = subprocess.run(["node", "--input-type=module", "-e", script, self.READERS.resolve().as_uri(),
                               str(self.CONTRACT), zone, json.dumps(blueprint, ensure_ascii=False)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr[-600:])
        out = json.loads(proc.stdout)
        self.gaps = out["gaps"]
        return out["rows"]

    def test_details_take_only_their_kind_and_keep_the_body_verbatim(self) -> None:
        body = "开关名 `balance.refresh.enabled`。\n\n- 默认开启\n- 灰度 10%"
        bp = {"story_details": [{"id": "c1", "kind": "configuration", "title": "刷新开关", "body": body, "evidence_refs": ["n1"]},
                                {"id": "e1", "kind": "event", "title": "成功率", "body": "上报一次", "evidence_refs": ["n2"]}]}
        text = "\n".join(self.rows("技术契约·配置项", bp))
        self.assertIn(body, text)
        self.assertIn("**刷新开关**", text, "配置项的标题仍加粗，不升成小节")
        self.assertNotIn("上报一次", text, "别的类别混进来了")

    def test_two_indicators_each_keep_their_own_definition(self) -> None:
        """多指标、多流程的埋点：每个指标各自一段，按蓝图次序原样排出，不合并、不按事件数另起指标。"""
        bp = {"story_details": [
            {"id": "e1", "kind": "event", "title": "预约成功率", "body": "分子提交成功，分母提交次数。", "evidence_refs": ["n1"]},
            {"id": "e2", "kind": "event", "title": "取消恢复率", "body": "分子恢复成功，分母取消中断。", "evidence_refs": ["n2"]}]}
        text = "\n".join(self.rows("埋点", bp))
        self.assertLess(text.index("#### 预约成功率"), text.index("#### 取消恢复率"), "指标按合同登记的标题级成小节")
        for body in ("分子提交成功，分母提交次数。", "分子恢复成功，分母取消中断。"):
            self.assertEqual(1, text.count(body))
        self.assertEqual([], self.gaps)

    def test_metric_numbers_follow_the_source_order(self) -> None:
        """指标换序、增删后重投再重编号：编号按蓝图次序连续，机器区摘要仍认得出是投影原样（编号不算改动）。"""
        script = (
            "import * as fs from 'node:fs';"
            "const [readers, documents, contract, orders] = process.argv.slice(1);"
            "const { READERS } = await import(readers);"
            "const d = await import(documents);"
            "const c = JSON.parse(fs.readFileSync(contract, 'utf-8'));"
            "const def = c.chapters.find(x => x.appendix).projection.sections['埋点'];"
            "const out = [];"
            "for (const order of JSON.parse(orders)) {"
            "  const bp = { story_details: order.map(n => ({ id: 'e-' + n, kind: 'event', title: n, body: n + '的口径。', evidence_refs: ['n'] })) };"
            "  const block = d.zoneBlock('埋点', '蓝图', READERS[def.reader].rows({ blueprint: bp }, def, '埋点', []));"
            "  const text = d.renumberStory(['## 附录', '', '### 埋点', '', ...block, ''].join('\\n'), [{ title: '附录' }]);"
            "  const lines = text.split('\\n');"
            "  out.push({ heads: lines.filter(l => l.startsWith('#### ')), edited: d.zoneHandEdited(lines, d.zoneSpan(lines, '埋点')) });"
            "}"
            "process.stdout.write(JSON.stringify(out));")
        documents = self.READERS.parent / "document.mjs"
        orders = [["甲成功率", "乙时延"], ["乙时延", "甲成功率"], ["乙时延", "甲成功率", "丙成功率"], ["丙成功率"]]
        proc = subprocess.run(["node", "--input-type=module", "-e", script, self.READERS.resolve().as_uri(),
                               documents.resolve().as_uri(), str(self.CONTRACT), json.dumps(orders, ensure_ascii=False)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr[-600:])
        for order, got in zip(orders, json.loads(proc.stdout)):
            self.assertEqual([f"#### 1.1.{i} {n}" for i, n in enumerate(order, 1)], got["heads"], order)
            self.assertIsNone(got["edited"], f"重编号后的机器区被当成手改：{order}")

    def test_nothing_in_the_source_projects_nothing(self) -> None:
        """真源里没有这类对象：一行都不编，由结构判据要求作者写「不涉及：<依据>」。"""
        for zone in ("技术契约·配置项", "埋点"):
            with self.subTest(zone=zone):
                self.assertEqual([], self.rows(zone, {}))


class TestOwnRequirementIdIsNotAnIdentifier(StoryBuildCase):
    """本需求自己的编号不是工程标识。

    ①b 要求大标题带着它，材料清单也要写清这份文档出自哪张单——它恰恰是归档件与
    需求系统之间唯一的绳子。判它违规，两条判据就打架，作者无路可走。
    实测一轮实跑卡死在这里：模型反复改标题、始终过不了，最后没登记成文就交了。
    """

    def test_the_title_carrying_the_id_passes(self) -> None:
        self.init_audit()
        code, out = self.check_output()
        self.assertEqual(0, code, out)
        self.assertIn(FEATURE, self.story().split("\n", 1)[0], "夹具的大标题本来就带编号")

    def test_another_repo_identifier_is_still_named(self) -> None:
        """放行的只有本需求编号这一个——别的标识照拦，不然等于把 ⑩ 关掉。"""
        self.init_audit()
        first = self.story().split("\n", 1)[0]
        self.rewrite_story(first, first + "\n\n提交走 queryLossEligibility 这个接口。")
        self.assert_check_names("工程标识")


class TestFormLints(StoryBuildCase):
    """形态 lint：图的承接与图题、材料清单里的链接点不点得开、正文小节的编号。

    三条此前都只写在模板注释里，实测两轮四份产物一条都没达成——三张图全部把说明
    写在图后（读者先看见图再看见它是什么）、材料清单被写成表且没有一条能定位到原件、
    小节编号一章一个样。有判据的形态则全部达成。形态要么接上判据，要么承认它是建议。
    """

    IMAGE = "![图 1 · 提交入口页面布局](entry.png)"

    def put_features(self, body: str) -> None:
        text = self.story()
        head = "## 功能说明\n\n"
        start = text.index(head) + len(head)
        end = text.index("\n## ", start)
        self.story_path.write_text(text[:start] + body + text[end:], encoding="utf-8")

    def put_materials(self, body: str) -> None:
        """作者写的材料清单表（它在全篇末尾）：表头之下的行整体换成 `body`。"""
        text = self.story()
        head = "| 材料 | 来源 | 贡献 |\n|---|---|---|\n"
        start = text.index(head) + len(head)
        self.story_path.write_text(text[:start] + body, encoding="utf-8")

    # ---- lint 1：图前承接 + 图题形态 ----

    def test_an_image_with_a_lead_sentence_passes(self) -> None:
        self.put_features("### 6.1 提交与回执\n\n图 1 是提交入口的位置：\n\n"
                          + self.IMAGE + "\n")
        self.init_audit()
        code, out = self.check_output()
        self.assertNotIn("图前一句承接", out)
        self.assertNotIn("图题", out)

    # ---- lint 2：材料清单里作者写的链接要点得开 ----

    def test_a_link_that_cannot_be_opened_is_named(self) -> None:
        """链接得能点开——裸相对路径解析错一层就是断链。

        实测的失效形态：E 节写 `[prd.md](RR/prd.md)`。story.md 在 AR/ 下，
        这个路径解析出来是 `AR/RR/prd.md`，不存在。行形态判抓不到它——那条只看
        链接落在需求目录的哪一段。「这一段允许链」与「这个链接能不能点开」是两件事，得分开判。
        """
        self.put_materials("| [甲需求 PRD](RR/prd.md) | 需求目录（产品需求） | 提交回执的业务诉求与状态取值 |\n"
                           "| [开发需求](design.md) | 需求目录（开发需求） | 业务分工与本单范围 |\n")
        self.init_audit()
        out = self.assert_check_names("链接点不开")
        self.assertIn("RR/prd.md", out, "报错要把点不开的那个目标给出来")

    def test_a_link_that_resolves_passes(self) -> None:
        """同一份材料写对了相对层级就该过——判的是能不能点开，不是长什么样。"""
        self.put_materials("| [甲需求 PRD](../RR/prd.md) | 需求目录（产品需求） | 提交回执的业务诉求与状态取值 |\n"
                           "| [开发需求](design.md) | 需求目录（开发需求） | 业务分工与本单范围 |\n")
        self.init_audit()
        code, out = self.check_output()
        self.assertNotIn("链接点不开", out)

    def test_the_material_link_is_the_one_place_a_repo_path_may_appear(self) -> None:
        """豁免只到这一节的链接语法：正文里的仓内路径照拦。"""
        self.init_audit()
        code, out = self.check_output()
        self.assertEqual(0, code, out)          # 夹具的材料清单本来就带链接

        first = self.story().split("\n", 1)[0]
        self.rewrite_story(first, first + "\n\n实现见 doc/features/REQ-DEMO/spec/spec.md。")
        self.assert_check_names("仓内路径")


class TestAuthorWrittenNumbersAreStripped(unittest.TestCase):
    """作者自己写的裸序号要先剥掉，否则 `number` 再铺一层就是两个号。

    实测（`story-suite-20260904-091600`）：39 处小节标题里 32 处长成
    `### 1.1 1 闸机前的窘境`——`1.1` 是机器铺的，后面那个 `1` 是作者写的。

    **判据是位置不是词**：作者编号是一条从 1 开始的递增序列，一个裸整数接得上
    这条序列才算序号。上一版拿「后面不是量词」当主判据，被钱包域最常见的形态打穿——
    `20 元面额`、`30 秒超时`、`4 位密码`、`7 天内生效` 全会被剥掉第一个字，
    而量词白名单是一张会不断长的词表。量词现在退为第二道，只挡「内容数字恰好接上序列」。

    剥的动作在 `renumberStory` 里，不在 `normalizeHeading`——后者没有位置信息，
    而它被十几处标题匹配共用，剥错一个字那一节就「找不到」。
    """

    @staticmethod
    def renumber(*subsections: str) -> list[str]:
        """把几个小节摆进同一章重编号，返回 `### ` 行。"""
        body = "".join(f"### {t}\n\n正文。\n\n" for t in subsections)
        doc = "# X\n\n## 背景\n\n" + body
        script = (
            "import { renumberStory } from "
            + json.dumps((DEV_EXT / "base" / "skills/story/scripts/core/story/document.mjs")
                         .resolve().as_uri())
            + ";import { readFileSync } from 'node:fs';"
            + "const c = JSON.parse(readFileSync("
            + json.dumps(str(DEV_EXT / "base" / "skills/story/contracts/story-chapters.json"))
            + ", 'utf-8'));"
            + "process.stdout.write(renumberStory(process.argv[1], c.chapters, c.heading_counters));")
        proc = subprocess.run(["node", "--input-type=module", "-e", script, "--", doc],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60)
        assert proc.returncode == 0, proc.stderr
        return [l for l in proc.stdout.split("\n") if l.startswith("### ")]

    def test_a_bare_sequence_is_stripped(self) -> None:
        """1、2、3 接得上序列，全剥。"""
        self.assertEqual(
            ["### 1.1 闸机前的窘境", "### 1.2 本需求改变什么", "### 1.3 成功怎么衡量"],
            self.renumber("1 闸机前的窘境", "2 本需求改变什么", "3 成功怎么衡量"))

    def test_an_unnumbered_section_does_not_break_the_sequence(self) -> None:
        """作者漏编中间某节：他自己的序列没断，后面那个仍是序号。

        这正是实跑产物 6 章的形状——1、2、（页面状态无号）、3。
        按「等于机器序位」判就剥不掉最后那个，按序列判剥得掉。
        """
        self.assertEqual(
            ["### 1.1 签约入口", "### 1.2 签约页", "### 1.3 页面状态", "### 1.4 管理页"],
            self.renumber("1 签约入口", "2 签约页", "页面状态", "3 管理页"))

    def test_content_numbers_are_never_touched(self) -> None:
        """业务名开头的数字是内容——它们接不上序列，一个都不许动。

        这九个是复审者拿钱包域试出来的：上一版全被剥掉了第一个字。
        """
        for title in ("20 元面额的取舍", "30 秒超时", "7 天内生效", "24 小时",
                      "4 位密码", "6 位验证码", "3 方联调", "12 月账单", "2 期分批"):
            with self.subTest(title=title):
                self.assertEqual([f"### 1.1 {title}"], self.renumber(title))

    def test_a_content_number_that_lands_on_the_sequence_is_held_by_the_counter(self) -> None:
        """第二道：内容数字恰好接上序列时，看它后面是不是量词。"""
        self.assertEqual(["### 1.1 3 种签约情形"], self.renumber("3 种签约情形"))
        self.assertEqual(["### 1.1 1 元起充"], self.renumber("1 元起充"))

    def test_a_number_that_skips_the_sequence_stays(self) -> None:
        """作者跳号（1 之后直接写 3）是他写错了——留着让人看见，不猜。"""
        self.assertEqual(["### 1.1 签约入口", "### 1.2 3 管理页"],
                         self.renumber("1 签约入口", "3 管理页"))

    def test_normalize_heading_does_not_strip_bare_numbers(self) -> None:
        """`normalizeHeading` 被十几处标题匹配共用，它不碰裸序号。"""
        script = ("import { normalizeHeading } from "
                  + json.dumps((DEV_EXT / "base" / "skills/story/scripts/core/story/document.mjs")
                               .resolve().as_uri())
                  + ";process.stdout.write(normalizeHeading(process.argv[1]));")
        for title, want in (("1 闸机前的窘境", "1 闸机前的窘境"),   # 不剥
                            ("1.1 已经带号", "已经带号"),
                            ("1. 单级带点", "单级带点"),
                            ("10.1.1 接口", "接口"),
                            ("A. 接口", "A. 接口")):             # 字母序已退出，不再当序号剥
            with self.subTest(title=title):
                proc = subprocess.run(["node", "--input-type=module", "-e", script, "--", title],
                                      capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", timeout=60)
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertEqual(want, proc.stdout)


class TestNumbering(StoryBuildCase):
    """`number`：章序、小节序、图题序号由机器铺。

    上一轮它们是模板里的一句要求加一条 lint。实测顺境的那份做了、逆境的那份整章丢光
    ——而这件事根本不需要人来做：章序由合同定死，节序就是出现顺序，图序就是全篇顺序。
    机器铺完，判据也就不必再判自己的输出（lint 3 与图题前缀判随之退役）。
    """

    def put_features(self, body: str) -> None:
        text = self.story()
        head = "## 功能说明\n\n"
        start = text.index(head) + len(head)
        end = text.index("\n## ", start)
        self.story_path.write_text(text[:start] + body + text[end:], encoding="utf-8")

    def number(self) -> str:
        proc = self.run_build("number")
        self.assertEqual(proc.returncode, 0, f"number 跑不起来：{proc.stderr}")
        return self.story()

    def subsections(self, text: str) -> list:
        return [l for l in text.split("\n") if l.startswith("### ")]

    def test_a_missing_number_is_filled_in(self) -> None:
        self.put_features("### 提交与回执\n\n提交之后停在等待态。\n")
        self.assertIn("### 6.1 提交与回执", self.number())

    def test_a_number_from_another_chapter_is_corrected(self) -> None:
        """`### 4.1` 出现在第六章，「见 4.1」就指错地方——机器按它所在的章重编。"""
        self.put_features("### 4.1 提交与回执\n\n提交之后停在等待态。\n")
        self.assertIn("### 6.1 提交与回执", self.number())

    def test_out_of_order_numbers_are_resequenced(self) -> None:
        self.put_features("### 6.3 提交与回执\n\n提交之后停在等待态。\n\n"
                          "### 6.1 失败与重试\n\n失败之后可以重试。\n")
        subs = [s for s in self.subsections(self.number()) if s.startswith("### 6.")]
        self.assertEqual(["### 6.1 提交与回执", "### 6.2 失败与重试"], subs)

    def test_running_it_twice_changes_nothing(self) -> None:
        self.put_features("### 提交与回执\n\n提交之后停在等待态。\n")
        once = self.number()
        self.assertEqual(once, self.number(), "幂等：已经对的文件重跑一个字节都不该动")

    def test_figure_titles_are_numbered_across_the_whole_document(self) -> None:
        self.put_features("### 提交与回执\n\n下面是提交入口的位置：\n\n"
                          "![提交入口页面布局](entry.png)\n\n"
                          "状态走向如下：\n\n"
                          "![图 7 · 状态走向](flow.png)\n")
        text = self.number()
        self.assertIn("![图 1 · 提交入口页面布局](entry.png)", text)
        self.assertIn("![图 2 · 状态走向](flow.png)", text)

    def test_any_depth_is_numbered(self) -> None:
        """编号不设层级上限：几级小标题就几段号；换上级时下级从 1 重来。"""
        self.put_features("### 提交与回执\n\n#### 回执\n\n##### 超时\n\n###### 重试\n\n#### 撤回\n")
        text = self.number()
        for line in ("### 6.1 提交与回执", "#### 6.1.1 回执", "##### 6.1.1.1 超时",
                     "###### 6.1.1.1.1 重试", "#### 6.1.2 撤回"):
            self.assertIn(line, text)

    def test_the_appendix_is_numbered_like_the_body(self) -> None:
        """附录与正文同一条编号规则：章号.节号，H4、H5 往下接。"""
        text = self.number()
        self.assertIn("### 10.1 技术契约", text)
        self.assertIn("#### 10.1.1 端云接口", text)
        self.assertIn("### 10.4 材料清单", text)

    def test_a_chapter_outside_the_contract_is_left_alone(self) -> None:
        """合同里没有的章原样留着：那是 check ① 要点名的事，不是编号该悄悄接受的。"""
        self.rewrite_story("## 功能说明", "## " + CHAPTER_OUT_OF_CONTRACT)
        text = self.number()
        self.assertIn("## " + CHAPTER_OUT_OF_CONTRACT, text)


class TestNumberingIsAFixedPoint(unittest.TestCase):
    """编号是确定性渲染：编过号的稿再编一遍不变；把章号、节号、图号都去掉再编，逐字节还原。

    输入是专项夹具 REQ-DEMO 的 story，补上多级小节与一张带图号的图，覆盖章、节、小节与图四类编号。
    """

    STORY = FIXTURE / "doc" / "features" / FEATURE / "AR" / "story.md"
    STRIP_HEADING = r"^(#{2,4})\s+\d+(?:\.\d+)*\.?\s+"
    STRIP_FIGURE = r"!\[图\s*\d+\s*[·・]\s*"

    def renumber(self, text: str) -> str:
        script = (
            "import * as fs from 'node:fs';"
            "import { renumberStory } from './doc/extensions/devops/base/skills/story/scripts/core/story/document.mjs';"
            "const c = JSON.parse(fs.readFileSync("
            "'doc/extensions/devops/base/skills/story/contracts/story-chapters.json','utf-8'));"
            "let s=''; process.stdin.on('data',d=>s+=d).on('end',()=>"
            "process.stdout.write(renumberStory(s, c.chapters)));"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            input=text, capture_output=True, text=True, encoding="utf-8",
            cwd=str(DEV_ROOT), timeout=60)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    def numbered(self) -> str:
        text = self.STORY.read_text(encoding="utf-8")
        extra = ("### 状态与分支\n\n先受理再回执。\n\n#### 受理失败\n\n给出原因。\n\n"
                 "![提交页：填写后提交](../assets/demo/submit.png)\n")
        self.assertIn("## 业务流程\n", text, "夹具变了，用例要跟着改")
        return self.renumber(text.replace("## 业务流程\n", "## 业务流程\n\n" + extra, 1))

    def test_a_numbered_story_is_a_fixed_point(self) -> None:
        text = self.numbered()
        self.assertRegex(text, r"(?m)^### \d+\.\d+ 状态与分支$", "小节没编上号，这条什么都没验")
        self.assertRegex(text, r"!\[图 \d+ · 提交页", "图没编上号，这条什么都没验")
        self.assertEqual(text, self.renumber(text))

    def test_a_de_numbered_story_comes_back_byte_for_byte(self) -> None:
        import re
        text = self.numbered()
        stripped = "\n".join(re.sub(self.STRIP_FIGURE, "![", re.sub(self.STRIP_HEADING, r"\1 ", line))
                             for line in text.split("\n"))
        self.assertNotEqual(text, stripped, "去号版该和原稿不一样，否则这条什么都没验")
        self.assertEqual(text, self.renumber(stripped))


class TestRetiredThings(unittest.TestCase):
    """本轮退场的东西，机制层不该再有它们的痕迹——退场靠 grep 守，不靠记性。"""

    EXT = DEV_EXT

    def ext_text(self) -> str:
        out = []
        for path in sorted(self.EXT.rglob("*")):
            if path.suffix in (".mjs", ".js", ".py", ".md", ".json", ".yaml"):
                out.append(path.read_text(encoding="utf-8", errors="replace"))
        return "\n".join(out)

    def test_the_adapt_preconditions_are_gone(self) -> None:
        """framework 版本门槛与热修清单退场——framework 的事不归 adapt 管。

        读原生能力走 hooks/shared/framework-access.mjs 按路径加载原生模块，那是调用不是门槛；
        adapt 自己不再检查 framework 的哪个文件修没修。"""
        text = self.ext_text()
        for gone in ("3.0.0", "MaisonPrimaryButton"):
            self.assertNotIn(gone, text, f"「{gone}」还留在扩展包里")
        adapt = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                          for p in (self.EXT / "base" / "skills/story-adaptation").rglob("*") if p.is_file())
        self.assertNotIn("capability-resolution", adapt, "adapt 又在检查 framework 的热修")

    def test_adapt_leaves_no_work_files_behind(self) -> None:
        """adapt 不落任何工作件：确认靠 git diff，不写 before 快照。

        写快照的做法要求「先扫一遍建基线、再核对」两步，而基线本身会过期——
        目标在两步之间被动过，核对拿的就是一份说谎的底。git 的索引已经是那份底。
        """
        scan = (self.EXT / "base" / "skills/story-adaptation/scripts/adapt-scan.mjs").read_text(
            encoding="utf-8")
        for gone in ("before.json", "--scan", "mkdirSync(WORK"):
            self.assertNotIn(gone, scan, f"adapt 还在落工作件：{gone}")

    def test_host_entries_are_left_to_the_framework(self) -> None:
        """宿主入口由 Framework 按 manifest 1.1 的 skills 物化：包里不再自带跳板与入口段，也不登记它们。"""
        self.assertFalse((self.EXT / "bridges").exists(), "包里还带着自己的宿主跳板")
        self.assertFalse((self.EXT / "base" / "skills/story/AGENTS.section.md").exists(), "包里还带着入口文件的扩展段")
        manifest = (self.EXT / "manifest.yaml").read_text(encoding="utf-8")
        self.assertIn('schema_version: "2.0"', manifest)
        self.assertNotIn("bridges:", manifest)
        for key in ("adapters:", "adapted_for:"):
            self.assertFalse(any(l.startswith(key) for l in manifest.splitlines()),
                             f"{key} 还在 manifest 里——它归 adaptation.yaml")

    @staticmethod
    def version_problems(source_manifest: str, released_manifest: str) -> list[str]:
        """开发源的版本与 demo 发布版的关系：版本号是合法的 X.Y.Z，开发源不低于 demo 里装着的发布版。

        开发中高于发布版、正式发布之后两者同号，都是合法状态。新版本第一次改动就升号，由提交评审核，这一条静态比较代替不了。
        """
        def version(text: str) -> str | None:
            m = re.search(r'^version: "(\d+\.\d+\.\d+(?:-rc\.[1-9]\d*)?)"$', text, re.M)
            return m.group(1) if m else None
        source, released = version(source_manifest), version(released_manifest)
        if not source or not released:
            return [f"版本号不是 X.Y.Z(-rc.N)：开发源 {source or '读不出'}，发布版 {released or '读不出'}"]
        def as_tuple(v: str) -> tuple:
            base_v, _, rc = v.partition("-rc.")
            return (*[int(x) for x in base_v.split(".")], 0 if rc else 1, int(rc) if rc else 0)
        return [f"开发源 {source} 低于 demo 里的发布版 {released}"] if as_tuple(source) < as_tuple(released) else []

    def test_the_version_rule_accepts_development_and_release_states(self) -> None:
        manifest = lambda v: f'schema_version: "1.1"\nname: pkg\nversion: "{v}"\n'  # noqa: E731
        self.assertEqual([], self.version_problems(manifest("2.0.1"), manifest("2.0.0")), "开发中高于发布版")
        self.assertEqual([], self.version_problems(manifest("2.0.1"), manifest("2.0.1")), "正式发布后同号")
        self.assertTrue(self.version_problems(manifest("2.0.1"), manifest("2.1.0")), "开发源低于发布版没拦")
        self.assertTrue(self.version_problems(manifest("2.0"), manifest("1.9.8")), "不合法的版本号没拦")

    def test_the_manifest_version_is_not_behind_the_release(self) -> None:
        manifest = (self.EXT / "manifest.yaml").read_text(encoding="utf-8")
        released = (REPO_ROOT / "demo/doc/extensions/devops/manifest.yaml").read_text(encoding="utf-8")
        self.assertEqual([], self.version_problems(manifest, released))
        # 包不在 manifest 里记自己的演进：`version:` 上面那一段归装它的工程（那里写的是
        # 「我们这个仓怎么用它」），每一版改了什么在 doc/release/ 的发布说明里。
        # 按行找 `version:`：`schema_version:` 也含这个子串，直接 split 会切在第一行。
        rows = manifest.splitlines()
        at = next(i for i, l in enumerate(rows) if l.startswith("version:"))
        self.assertEqual([], [l for l in rows[:at] if l.lstrip().startswith("#")],
                         "包又往 `version:` 上面写演进记录了——那一段归装它的工程")


class TestChangesAfterRegistration(StoryBuildCase):
    """成文登记记下 story 与台账的指纹：之后改了任何一份，check 点名并指向重新登记。

    实测一轮：登记 00:04，spec 阶段 00:20 又跑了一次 init，登记那一刻的落点账被冲掉。
    产物还在，它据以成文的依据换了一批，谁也看不出来——指纹核对让它看得出来。
    """

    def register(self) -> None:
        """把成文态登记写进流程契约——含登记那一刻的成文依据（设计引用、输入、知识与文件指纹）。"""
        path = self.root / "doc" / "features" / FEATURE / "AR" / "story-src" / "story-flow.json"
        flow = json.loads(path.read_text(encoding="utf-8"))
        flow["status"] = "story_written"
        flow["story_basis"] = design_kit.registered_basis(self.root, FEATURE)
        path.write_text(json.dumps(flow, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_a_changed_story_is_named_by_check(self) -> None:
        """登记之后改了一章没重新登记：登记说的已经不是现在这份。"""
        self.init_audit()
        story = self.root / "doc" / "features" / FEATURE / "AR" / "story.md"
        story.write_text(story.read_text(encoding="utf-8") if story.is_file() else "# 需求\n", encoding="utf-8")
        self.register()
        story.write_text(story.read_text(encoding="utf-8") + "\n登记之后补的一句。\n", encoding="utf-8")
        out = self.assert_check_names("AR/story.md 在成文登记之后改过")
        self.assertIn("story_flow.py story", out)

    def test_nothing_changes_before_registration(self) -> None:
        """登记之前一切照旧——登记核对只在登记之后生效。"""
        self.init_audit()
        self.assertEqual(0, self.run_build("skeleton").returncode,
                         "没登记就拦 skeleton，那是把正常流程拦了")

def _without_story(base: Path) -> None:
    (base / "doc" / "features" / FEATURE / "AR" / "story.md").unlink()


class Step8Case(StoryBuildCase):
    """本组用例都要一份真的材料清单——它由 `story_flow.py round` 按磁盘现状生成。"""

    def feature_root(self) -> Path:
        return self.root / "doc" / "features" / FEATURE

    def round_now(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(FLOW), "round", "--feature", FEATURE,
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def put_inbox(self, files: dict[str, bytes], classes: dict[str, str] | None = None) -> None:
        inbox = self.feature_root() / "inbox"
        for name, body in files.items():
            path = inbox / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        if classes:
            (inbox / ".classify.json").write_text(json.dumps(classes, ensure_ascii=False), encoding="utf-8")

    def import_now(self, files: dict[str, bytes], classes: dict[str, str]) -> dict:
        """经真实导入命令导成材料版本并登记本轮，返回 `{收件箱键: 最新版本}`。"""
        self.put_inbox(files, classes)
        proc = subprocess.run([sys.executable, str(IMPORT), "--feature", FEATURE, "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.round_now()
        index = json.loads((self.src / "materials.json").read_text(encoding="utf-8"))
        return {s["origin"].get("inbox_path"): s["versions"][-1] for s in index["sources"]}


class TestArRootStaysClean(StoryBuildCase):
    """`AR/` 根下只放交付文档与单据身份，辅助件一律进 `story-src/`。

    守的是一个**持续的性质**：机制不往交付层散辅助件。所以是白名单不是黑名单——
    黑名单挡不住下一个往根下写的新文件，而下一个总会有。
    """

    def ar_root(self):
        return self.story_path.parent

    def test_a_stray_file_is_named_and_told_where_to_go(self) -> None:
        (self.ar_root() / "notes.md").write_text("随手记的东西", encoding="utf-8")
        out = self.assert_check_names("AR/notes.md 不该在这一层")
        self.assertIn("story-src", out,
                      "点名了还要说挪去哪——只说错了，作者不知道下一步做什么")

    def test_directories_are_left_alone(self) -> None:
        """`story-src/`、`assets/` 这类目录都是正当落点，限制它们没有意义。"""
        for name in ("story-src", "assets"):
            (self.ar_root() / name).mkdir(exist_ok=True)
        _, out = self.check_output()
        self.assertNotIn("不该在这一层", out)

    def test_the_delivery_documents_pass(self) -> None:
        """白名单上的照过：交付文档在这一层是正当住户；业务评审载体已退出，旧 `AR/review.md` 要报出来。"""
        for name in ("design.md", "story.md"):
            path = self.ar_root() / name
            if not path.exists():
                path.write_text("# x\n", encoding="utf-8")
        _, out = self.check_output()
        self.assertNotIn("不该在这一层", out)
        (self.ar_root() / "review.md").write_text("# 旧评审记录\n", encoding="utf-8")
        self.assert_check_names("AR/review.md 不该在这一层")

    def test_a_design_copy_is_no_longer_a_resident(self) -> None:
        """设计参考是同根蓝图的原生评审投影：交付层不再放一份 `AR/design-review.md` 副本。"""
        (self.ar_root() / "design-review.md").write_text("# 设计\n", encoding="utf-8")
        self.assert_check_names("AR/design-review.md 不该在这一层")

    def test_a_system_detail_file_is_no_longer_a_resident(self) -> None:
        """需求系统的单号与关系记在来源版本里：`AR/detail.json` 不再是这一层的住户。"""
        (self.ar_root() / "detail.json").write_text('{"id": "REQ-DEMO"}', encoding="utf-8")
        self.assert_check_names("AR/detail.json 不该在这一层")


class TestUxReferenceNeedsNoReadme(Step8Case):
    """`ux-reference/` 有图而没有 README —— 不阻断，也不再提起。

    那一档判据当初的话是「图片在而索引不在，导入做了一半」——它建立在
    **README 承载图片登记**之上。登记收成 `materials.json` 一处真源之后，
    README 不再是登记；图片的语义（哪张是签约页）也有了确定的家（`.captions.json`），
    于是它连「可选来源」都不是了，合同里那一条随之退场。

    实跑里这条的代价是具体的：首跑 `init` 被拦下 → 补 README → 材料指纹变了 →
    契约开出新一轮 → 轮次死锁，18 分钟；二跑它降成记一笔，仍出现两次，
    作者两次都停下来处理，其中一次顺手删了附录材料清单里的那一行。
    """

    def setUp(self) -> None:
        super().setUp()
        ux = self.feature_root() / "ux-reference"
        ux.mkdir(parents=True, exist_ok=True)
        (ux / "signup.png").write_bytes(b"\x89PNG\r\n\x1a\n1")
        (ux / "manage.png").write_bytes(b"\x89PNG\r\n\x1a\n2")
        self.assertFalse((ux / "README.md").exists(), "夹具要的就是没有 README")

    def test_skeleton_passes_without_mentioning_the_readme(self) -> None:
        """UX README 现在是可选来源：没有它不拦，也不该被当成缺件提起。"""
        proc = self.run_build("skeleton")
        self.assertEqual(0, proc.returncode,
                         f"有图无 README 又把 skeleton 拦住了：{proc.stderr}")
        out = (proc.stdout or "") + (proc.stderr or "")
        self.assertNotIn("导入做了一半", out, "那句话属于已退场的判据")

    def test_the_image_check_still_reads_the_manifest(self) -> None:
        """不拦不等于放弃判据：④ 图片身份照旧按 materials.json 认图。"""
        self.round_now()
        self.init_audit()
        self.rewrite_story("## 业务方案",
                           "![图 1 签约页](../ux-reference/signup.png)\n\n## 业务方案")
        _, out = self.check_output()
        self.assertNotIn("不在材料的图片登记里", out, "清单里有的图被判成没登记")


class TestImageIdentityComesFromTheManifest(Step8Case):
    """图片的身份是它的内容，登记只有一处：材料清单。

    早先登记是从材料正文的 `![](…)` 语法枚举的，于是「算不算数」取决于有没有人
    给它写过一条 markdown 链接——目录里四张、登记里两张，作者只能把差额标成不进 story。
    """

    def setUp(self) -> None:
        super().setUp()
        self.round_now()
        version = self.import_now({"上游文档/image1.png": b"PNGDATA1"}, {"上游文档/image1.png": "UX"})["上游文档/image1.png"]
        self.material_image = self.feature_root() / version["original"]["path"]
        self.registered = "../" + version["original"]["path"]
        self.init_audit()

    def put_image_ref(self, *refs: str) -> None:
        block = "\n\n".join(f"![图 {i + 1} 上游页面示意]({ref})" for i, ref in enumerate(refs))
        self.rewrite_story("## 业务方案", block + "\n\n## 业务方案")

    def test_a_reference_to_a_registered_image_passes(self) -> None:
        self.put_image_ref(self.registered)
        _, out = self.check_output()
        self.assertNotIn("不在材料的图片登记里", out)
        self.assertNotIn("同一张图被两个路径引用", out)

    def test_an_unregistered_image_is_named(self) -> None:
        self.put_image_ref("../assets/别处/image9.png")
        self.assert_check_names("不在材料的图片登记里")

    def test_an_unregistered_copy_is_named_even_if_the_bytes_match(self) -> None:
        """把材料里那张图复制进 `AR/assets/` 再改个名：**字节相同也不放行**。

        从前有一条「归档副本区按字节认」的特权，而它正是「自建一个图片目录、
        全树五份同一张图」的入口——登记里没有它，谁也说不出它是哪一轮、哪一份材料来的。
        """
        copy = self.feature_root() / "AR" / "assets" / "签约页.png"
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(self.material_image.read_bytes())
        self.put_image_ref("assets/签约页.png")
        self.assert_check_names("不在材料的图片登记里")

    def test_a_stranger_in_the_archive_dir_is_named(self) -> None:
        """`AR/assets/` 下没登记的文件同样不放行——它凭空多出一张没有出处的图。"""
        stray = self.feature_root() / "AR" / "assets" / "自己画的.png"
        stray.parent.mkdir(parents=True, exist_ok=True)
        stray.write_bytes(b"SOMETHINGELSE")
        self.put_image_ref("assets/自己画的.png")
        self.assert_check_names("不在材料的图片登记里")

    def test_a_registered_assets_path_is_legal(self) -> None:
        """已经登记进材料的 assets 路径照样合法——退的是特权，不是这个目录。"""
        manifest = json.loads((self.src / "materials.json").read_text(encoding="utf-8"))
        rel = "AR/assets/签约页.png"
        copy = self.feature_root() / "AR" / "assets" / "签约页.png"
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(self.material_image.read_bytes())
        img = next(m for m in manifest["materials"] if "image" in str(m.get("kind", "")))
        img["paths"] = sorted([*img["paths"], rel])
        (self.src / "materials.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        self.put_image_ref("assets/签约页.png")
        code, out = self.check_output()
        self.assertNotIn("不在材料的图片登记里", out, out[:400])

    def test_without_a_manifest_the_check_says_it_did_not_run(self) -> None:
        """没有清单时不许静默放过：说清楚这条判据没执行、怎么让它能执行。"""
        (self.src / "materials.json").unlink()
        self.put_image_ref("../assets/别处/image9.png")
        _, out = self.check_output()
        self.assertIn("图片身份与落点判据未执行", out)
        self.assertIn("story_flow.py round", out)


class TestNonPlaceholderChecksOnlyTwoThings(Step8Case):
    """「写没写」可以机械判，「写得够不够」不行。

    所以这里只认两件事：章有正文、模板占位符换掉了。设了下限的判据逼出来的都是凑数——
    给不涉及表格的章设「至少一张表」，作者只会造一张空表。
    """

    def setUp(self) -> None:
        super().setUp()
        self.init_audit()

    def test_a_chapter_with_only_a_title_is_named(self) -> None:
        text = self.story()
        marker = "## 背景\n"
        start = text.index(marker) + len(marker)
        end = text.index("## 术语")
        self.story_path.write_text(text[:start] + "\n" + text[end:], encoding="utf-8")
        self.assert_check_names("只有标题没有正文")

    def test_a_leftover_template_placeholder_is_named(self) -> None:
        self.rewrite_story("## 术语", "## 术语\n\n{{在这里写本需求的术语}}\n")
        out = self.assert_check_names("模板占位符")
        self.assertIn("{{在这里写本需求的术语}}", out)

    def test_one_sentence_in_a_chapter_is_enough(self) -> None:
        """最短正例：某章只有一句合法内容，不因为「太短」被拦。"""
        text = self.story()
        marker = "## 背景\n"
        start = text.index(marker) + len(marker)
        end = text.index("## 术语")
        self.story_path.write_text(
            text[:start] + "\n本需求把提交回执的等待态补齐。\n\n" + text[end:],
            encoding="utf-8")
        _, out = self.check_output()
        self.assertNotIn("只有标题没有正文", out)
        for quota in ("至少", "不少于", "过短", "太短"):
            self.assertNotIn(quota, out, "有判据在拿长度下限说话：%s" % quota)


def minimal_body(title: str, text: str) -> str:
    """这一章的**最小合法正文**：一句话 + 合同点名要定位的那几样。

    章提交现在写前先核（Q5），一句「第 N 章的正文」对有必要结构的章本来就不合法。
    这里按合同派生，不抄一份结构清单——合同改了，夹具跟着改。
    """
    contract = json.loads(
        (DEV_EXT / "base" / "skills/story/contracts/story-chapters.json")
        .read_text(encoding="utf-8"))
    ch = next((c for c in contract["chapters"] if c["title"] == title), None)
    st = (ch or {}).get("structure") or {}
    rows = [text]
    if st.get("diagram"):
        rows += ["", "```mermaid", "graph TD", "A[开始] --> B[结束]", "```"]
    at_rows = {}
    for tbl in st.get("tables", []):
        cols = [a[0] for a in tbl.get("anchors") or []] or ["列"]
        head = tbl.get("header", "|".join(cols)).split("|")
        cells = ["填" for _ in head]
        block = ["", "| " + " | ".join(head) + " |",
                 "|" + "|".join("---" for _ in head) + "|",
                 "| " + " | ".join(cells) + " |"]
        at_rows.setdefault(tbl.get("at"), []).extend(block)
    for h3 in st.get("h3", []):
        rows += ["", f"### {h3['title']}", ""] + at_rows.pop(h3["title"], [])
    for extra in at_rows.values():
        rows += extra
    return "\n".join(rows) + "\n"


class AWriteThatLandedIsNeverReportedAsFailed(unittest.TestCase):
    """落盘成立之后，接续算不出来也不冒充写入失败。

    说失败他会把这一章重写一遍，而盘上已经是新的了——重写的那一份会盖掉刚落盘的，
    或者他先去「修」一个根本没坏的东西。**故障注入在副本树上做**：
    把接续那一步换成抛异常，写入那一步一个字没改。
    """

    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        (self.root / "doc").mkdir(parents=True)
        self.mech = self.root / "doc" / "extensions"
        shutil.copytree(DEV_EXT_ROOT, self.mech)
        link_harness_yaml(self.mech.parents[1])
        self.feature_root = self.root / "doc" / "features" / FEATURE
        (self.feature_root / "AR" / "story-src").mkdir(parents=True)
        self.story_path = self.feature_root / "AR" / "story.md"
        titles = [c["title"] for c in json.loads(
            (DEV_EXT / "base" / "skills/story/contracts/story-chapters.json")
            .read_text(encoding="utf-8"))["chapters"]]
        rows = ["# " + FEATURE + " 夹具", ""]
        for t in titles:
            rows += ["## " + t, "", "<!-- 待写：" + t + " -->", ""]
        self.story_path.write_text("\n".join(rows), encoding="utf-8")
        shutil.copy2(PLAN_FIXTURE, self.feature_root / "AR" / "story-src" / "story-template.md")
        self.build = self.mech / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story-build.mjs"

    def break_next_steps(self) -> None:
        f = self.mech / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story" / "chapter.mjs"
        text = f.read_text(encoding="utf-8")
        hit = ("export function nextSteps(ctx, storyText, result,"
               " { warnings = [], plan = null, docs = null } = {}) {")
        self.assertIn(hit, text, "接续函数的签名变了，故障注入点要跟着改")
        f.write_text(text.replace(
            hit, hit + "\n  throw new Error('夹具注入：接续算不出来');", 1), encoding="utf-8")

    def submit(self, title: str, body: str) -> subprocess.CompletedProcess:
        src = self.root / "chapter.md"
        src.write_text(body, encoding="utf-8")
        return subprocess.run(
            ["node", str(self.build), "chapter", "--feature", FEATURE,
             "--project-root", str(self.root), "--chapter", title, "--from", str(src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def test_the_write_stands_and_the_recovery_command_is_given(self) -> None:
        self.break_next_steps()
        proc = self.submit("背景", "本章正文。\n")
        out = (proc.stderr or "") + (proc.stdout or "")
        self.assertEqual(0, proc.returncode, "写入成立却按失败退出——他会把这一章重写一遍：" + out)
        self.assertIn("本章正文。", self.story_path.read_text(encoding="utf-8"),
                      "说已落盘，盘上却没有")
        self.assertIn("已落盘", out)
        self.assertIn("不要重交", out)
        self.assertIn("skeleton", out, "没给取回定位的命令")

    def test_a_real_write_failure_still_fails(self) -> None:
        """只兜住写入之后那一段；写入本身失败仍然失败。"""
        self.story_path.unlink()
        self.story_path.mkdir()           # 落点变成目录：写入必然失败
        proc = self.submit("背景", "本章正文。\n")
        self.assertNotEqual(0, proc.returncode, "写不进去却报成功")

class ABrokenIdShapeIsObservable(unittest.TestCase):
    """合同里写错一条形态正则：从前每个消费处各 catch 掉就跳过——那一条静默不判，
    而门禁全绿。编译放一处，坏配置报给人看。

    跑的是**副本树**里的入口：机制自己按相对位置找合同，副本跑起来与正本同一条路径。
    """

    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.mech = Path(self._tmp.name) / "doc" / "extensions"
        shutil.copytree(DEV_EXT_ROOT, self.mech)
        link_harness_yaml(self.mech.parents[1])
        self.contract = (self.mech / "devops" / "base" / "skills" / "story" / "contracts"
                         / "story-chapters.json")
        self.build = (self.mech / "devops" / "base" / "skills" / "story" / "scripts" / "core"
                      / "story-build.mjs")
        # 专项夹具：交给设计、蓝图已准入的 REQ-DEMO 工作区，用副本机制的入口跑 check
        self.ws = Path(self._tmp.name) / "work"
        designed_copy(FIXTURE, FEATURE, self.ws)

    def check(self) -> str:
        proc = subprocess.run(
            ["node", str(self.build), "check", "--feature", FEATURE, "--project-root", str(self.ws)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        return (proc.stdout or "") + (proc.stderr or "")

    BAD = "章节合同的 id_shapes.{}：「{}」不是合法正则"

    def test_a_good_contract_says_nothing_about_id_shapes(self) -> None:
        self.assertNotIn("不是合法正则", self.check())

    def test_a_bad_drop_shape_is_named(self) -> None:
        data = json.loads(self.contract.read_text(encoding="utf-8"))
        data["id_shapes"]["drop"] = data["id_shapes"]["drop"] + ["S(\\d+"]
        self.contract.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        out = self.check()
        self.assertIn(self.BAD.format("drop", "S(\\d+"), out, "坏配置静默吞掉了")

    def test_the_shapes_are_compiled_once_per_command(self) -> None:
        """坏配置在**一条命令里只报一次**：从前每章各编译一遍，十章就该报十次。

        编译挪到建上下文那一刻，`new RegExp` 也只该出现在那一处——章内判据读现成的。
        """
        data = json.loads(self.contract.read_text(encoding="utf-8"))
        data["id_shapes"]["drop"] = data["id_shapes"]["drop"] + ["S(\\d+"]
        self.contract.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        out = self.check()
        self.assertEqual(1, out.count(self.BAD.format("drop", "S(\\d+")), "同一条坏配置报了不止一次")
        core = self.mech / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story"
        compiled = [f.name for f in sorted(core.glob("*.mjs"))
                    if "new RegExp(shape" in f.read_text(encoding="utf-8")]
        self.assertEqual(["context.mjs"], compiled,
                         f"编号形态不止一处编译：{compiled}")

    def test_a_bad_keep_shape_is_named(self) -> None:
        data = json.loads(self.contract.read_text(encoding="utf-8"))
        data["id_shapes"]["keep"] = data["id_shapes"]["keep"] + ["AC-[0-9"]
        self.contract.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.assertIn(self.BAD.format("keep", "AC-[0-9"), self.check(), "坏配置静默吞掉了")


class TheCandidateKeepsWhatIsNotOurs(Step8Case):
    """清洗只剥草稿生产者自己写的那几行，别的原样留着。

    从前是「像注释就删」：作者自己的备注、围栏里的注释示例、来源标记都会在落盘那一刻
    静默消失，而他不知道——下一次他只会再写一遍。
    """

    def setUp(self) -> None:
        super().setUp()
        self.story_path.unlink()
        self.assertEqual(0, self.run_build("skeleton").returncode)

    def put(self, title: str, body: str) -> subprocess.CompletedProcess:
        src = self.root / "chapter.md"
        src.write_text(body, encoding="utf-8")
        return subprocess.run(
            ["node", str(BUILD), "chapter", "--feature", FEATURE,
             "--project-root", str(self.root), "--chapter", title, "--from", str(src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def test_only_the_generators_own_guide_lines_are_stripped(self) -> None:
        body = ("<!-- story-draft:guide 读完这一章，读者要能回答：这一章要回答什么 -->\n\n"
                "本章正文。\n\n"
                "<!-- 作者自己的备注：这段等确认后再改 -->\n\n"
                "```markdown\n<!-- story-draft:guide 举例：长这样 -->\n```\n")
        proc = self.put("背景", body)
        self.assertEqual(0, proc.returncode, (proc.stderr or "") + (proc.stdout or ""))
        story = self.story_path.read_text(encoding="utf-8")
        self.assertNotIn("读者要能回答：这一章要回答什么", story, "自有指导没剥掉")
        self.assertIn("作者自己的备注", story, "作者写的注释被当成指导删掉了")
        self.assertIn("举例：长这样", story, "围栏里的样例被按指导清洗了")


class TheBytesOutsideTheChapterAreBytes(Step8Case):
    """「其余章一个字节未动」按**字节**核，不按读出来的文本核。

    读取时剥掉 BOM 对「读一份文档来判」是对的，对「按区间把原文拼回去」是错的：
    读进来少一个字节，写回去就少一个字节，而这句声明随之不成立。
    """

    def setUp(self) -> None:
        super().setUp()
        self.story_path.unlink()
        self.assertEqual(0, self.run_build("skeleton").returncode)

    def put(self, title: str, body: str) -> subprocess.CompletedProcess:
        src = self.root / "chapter.md"
        src.write_text(body, encoding="utf-8")
        return subprocess.run(
            ["node", str(BUILD), "chapter", "--feature", FEATURE,
             "--project-root", str(self.root), "--chapter", title, "--from", str(src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def rewrite_as(self, text: str) -> None:
        self.story_path.write_bytes(text.encode("utf-8"))

    def test_a_bom_and_crlf_story_keeps_every_byte_outside_the_target(self) -> None:
        plain = self.story_path.read_text(encoding="utf-8")
        self.rewrite_as("\ufeff" + plain.replace("\n", "\r\n"))
        before = self.story_path.read_bytes()
        title = "背景"
        start = before.index(("## " + title).encode("utf-8"))
        end = before.index(b"\r\n## ", start) + 2
        proc = self.put(title, "本章正文。\n")
        self.assertEqual(0, proc.returncode, (proc.stderr or "") + (proc.stdout or ""))
        after = self.story_path.read_bytes()
        self.assertEqual(before[:start], after[:start],
                         "目标章之前的字节变了（BOM 很可能没了）")
        self.assertEqual(before[end:], after[len(after) - len(before[end:]):],
                         "目标章之后的字节变了（CRLF 很可能被改写了）")
        self.assertTrue(after.startswith(b"\xef\xbb\xbf"), "BOM 没了")

    def test_the_appendix_keeps_the_bytes_outside_it_too(self) -> None:
        """附录那一章落盘时还要投影机器区——投影只许动它自己那一段。"""
        plain = self.story_path.read_text(encoding="utf-8")
        self.rewrite_as("\ufeff" + plain.replace("\n", "\r\n"))
        before = self.story_path.read_bytes()
        cut = before.index(b"\r\n## \xe9\x99\x84\xe5\xbd\x95")      # 「## 附录」之前
        proc = self.put("附录", "本章正文。\n")
        self.assertEqual(0, proc.returncode, (proc.stderr or "") + (proc.stdout or ""))
        after = self.story_path.read_bytes()
        self.assertEqual(before[:cut], after[:cut], "附录之前的字节变了")


class TheChapterIsCheckedBeforeItLandsCase(Step8Case):
    """写前核对：坏候选不进 story.md，作者手上只有一份要改的东西（草稿）。

    从前判据只在全篇 check 那一步跑，于是坏的那一章先落盘、再被报出来——
    作者得同时改草稿与已经写进去的正文，而两者哪个是准的没人说得清。
    """

    def prepare(self) -> None:
        # 删掉 story.md 再起骨架：这一段同一组输入只真实跑一次，本例从起好的骨架开始
        skeleton_copy(FIXTURE, FEATURE, self.root, self.DESIGN, variant="story-removed", owner=Path(__file__),
                      before=_without_story)

    def put(self, title: str, body: str) -> subprocess.CompletedProcess:
        src = self.root / "chapter.md"
        src.write_text(body, encoding="utf-8")
        return subprocess.run(
            ["node", str(BUILD), "chapter", "--feature", FEATURE,
             "--project-root", str(self.root), "--chapter", title, "--from", str(src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def out(self, proc) -> str:
        return (proc.stderr or "") + (proc.stdout or "")



class TheChapterIsCheckedBeforeItLands(TheChapterIsCheckedBeforeItLandsCase):
    def test_a_bad_chapter_changes_nothing_on_disk(self) -> None:
        before = self.story_path.read_text(encoding="utf-8")
        proc = self.put("术语", "只有一句话，没有那张表。\n")
        self.assertEqual(1, proc.returncode, self.out(proc))
        self.assertIn("术语", self.out(proc))
        self.assertEqual(before, self.story_path.read_text(encoding="utf-8"),
                         "判不过却已经写盘了——作者要改的东西变成两份")

    def test_the_same_bad_chapter_is_named_by_the_whole_check_too(self) -> None:
        """单章与全篇同一个实现：一处过一处不过，作者只能把差别当成运气。"""
        bad = "只有一句话，没有那张表。\n"
        self.assertEqual(1, self.put("术语", bad).returncode)
        text = self.story_path.read_text(encoding="utf-8")
        start = text.index("## 术语")
        end = text.index("\n## ", start) + 1
        self.story_path.write_text(text[:start] + "## 术语\n\n" + bad + "\n" + text[end:],
                                   encoding="utf-8")
        self.init_audit()
        self.assert_check_names("术语")

    def test_a_legal_chapter_lands_in_one_go(self) -> None:
        proc = self.put("术语", minimal_body("术语", "本需求用到的词。"))
        self.assertEqual(0, proc.returncode, self.out(proc))
        self.assertIn("本需求用到的词。", self.story_path.read_text(encoding="utf-8"))

    def test_a_second_anchor_with_the_same_name_is_refused(self) -> None:
        """两处同名章锚：替换只替得掉第一处，另一处仍是旧的而读者读到两遍。"""
        text = self.story_path.read_text(encoding="utf-8")
        self.story_path.write_text(text + "\n## 术语\n\n又一处。\n", encoding="utf-8")
        proc = self.put("术语", minimal_body("术语", "本需求用到的词。"))
        self.assertEqual(1, proc.returncode)
        self.assertIn("章锚", self.out(proc))

    def test_a_foreign_heading_at_the_top_is_refused(self) -> None:
        """开头是别的章的标题：从前静默留在正文里，于是多出一个章锚。"""
        proc = self.put("术语", "## 背景\n\n" + minimal_body("术语", "本需求用到的词。"))
        self.assertEqual(1, proc.returncode)
        self.assertIn("背景", self.out(proc))

    def test_an_unclosed_fence_is_refused(self) -> None:
        """围栏没关上，它之后的正文全被当成围栏里的东西——判据看不见，读者看见一坨代码。"""
        body = minimal_body("术语", "本需求用到的词。") + "\n```mermaid\ngraph TD\nA-->B\n"
        proc = self.put("术语", body)
        self.assertEqual(1, proc.returncode)
        self.assertIn("围栏", self.out(proc))

    def test_a_work_id_inside_a_diagram_is_not_flagged(self) -> None:
        """上游那张图是原样搬来的，里头的节点名不是作者写的字——让他改只能改坏图。"""
        body = "讲这一段流程。\n\n```mermaid\ngraph TD\nA[REQ-DEMO 的节点] --> B[结束]\n```\n"
        proc = self.put("业务流程", body)
        self.assertEqual(0, proc.returncode, self.out(proc))
        proc2 = self.put("业务流程", body.replace("```mermaid", "```text"))
        self.assertEqual(1, proc2.returncode, "围栏外的仓内编号仍要拦")

    def test_blank_lines_inside_a_fence_survive(self) -> None:
        """清洗只去掉自有指导，**不顺手压空行**：围栏里的原文连着几个空行就是几个。

        从前末尾挂着一句 `.replace(/\n{3,}/g, '\n\n')`，对整份候选生效——
        源图标签与原文摘录里的空行都会被它改写，而那不是清洗的职责。
        """
        body = ("<!-- story-draft:guide 提交：跑那条命令 -->\n\n正文一句。\n\n"
                "```text\nfirst\n\n\nsecond\n```\n")
        proc = self.put("背景", body)
        self.assertEqual(0, proc.returncode, (proc.stderr or "") + (proc.stdout or ""))
        story = self.story_path.read_text(encoding="utf-8")
        self.assertIn("first\n\n\nsecond", story, "围栏里的空行被压掉了")
        self.assertNotIn("提交：跑那条命令", story, "自有指导没剥掉")

    def test_a_second_chapter_heading_after_the_body_is_refused(self) -> None:
        """H2 写在正文之后：从前重新切出来的「这一章」只到它为止，写前核对看不见后半段，
        而整段仍然落了盘——story 里于是多出一个章锚。"""
        before = self.story_path.read_text(encoding="utf-8")
        proc = self.put("背景", "本章有效正文。\n## 术语\n非法新增章。\n")
        self.assertEqual(1, proc.returncode, self.out(proc))
        self.assertIn("章级标题", self.out(proc))
        self.assertEqual(before, self.story_path.read_text(encoding="utf-8"),
                         "拒绝了却已经写盘")
        self.assertEqual(1, before.count("## 术语"))

class TheChapterIsCheckedBeforeItLandsPart2(TheChapterIsCheckedBeforeItLandsCase):
    def test_a_heading_inside_a_fence_is_fine(self) -> None:
        """围栏里的标题是被引用的样例，不是新起一章。"""
        proc = self.put("背景", "本章有效正文。\n\n```markdown\n## 举例的标题\n```\n")
        self.assertEqual(0, proc.returncode, self.out(proc))

    def test_a_work_id_in_a_diagram_passes_the_whole_check_too(self) -> None:
        """单章放行而全篇报同一条，就是新旧判据并存——作者只能把差别当成运气。"""
        body = "讲这一段流程。\n\n```mermaid\ngraph TD\nS1 --> S2\n```\n"
        self.assertEqual(0, self.put("业务流程", body).returncode)
        self.init_audit()
        code, out = self.check_output()
        self.assertNotIn("仓内工作编号", out, "全篇还在用退了场的那条全文扫描")

    def test_a_work_id_outside_a_fence_is_named_by_both(self) -> None:
        body = "这一步由 S1 触发。\n"
        proc = self.put("背景", body)
        self.assertEqual(1, proc.returncode, self.out(proc))
        self.assertIn("仓内工作编号", self.out(proc))

    def test_other_acceptance_numbering_is_said_to_be_outside_the_mechanical_check(self) -> None:
        """上游用「验收甲」这类编号：机器核不到全集，照实说这一条没有可核对象，交审查对照原文。"""
        self.init_audit()
        _, out = self.check_output()
        self.assertNotIn("AC-", self.story_path.read_text(encoding="utf-8"), "夹具前提：Story 里没有 AC 形态的编号")
        self.assertIn("验收编号全集这一条没有可核对象", out)
        self.assertIn("独立审查对照采用的原文", out)

    def test_the_upstreams_own_numbering_is_not_a_work_id(self) -> None:
        """设计采用的上游原件自己用 F3 编功能点：Story 照原文引用它不是仓内工作编号，不强制改号。"""
        from designed_fixture import FIXTURE_JUDGEMENTS  # noqa: PLC0415
        feature = self.feature_root()
        prd = feature / "RR" / "prd.md"
        prd.write_text(prd.read_text(encoding="utf-8") + "\n功能点 F3：签约。\n", encoding="utf-8")
        for script, args in ((IMPORT, ()), (FLOW, ("round",))):
            proc = subprocess.run([sys.executable, str(script), *args, "--feature", FEATURE, "--project-root", str(self.root)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        # 设计采用新版本：需求条目改引 prd-v2
        design_kit.install_blueprint(self.root, FEATURE, design_kit.ACCESS, judgements=FIXTURE_JUDGEMENTS)
        self.assertEqual(0, self.put("背景", "签约对应上游的 F3。\n").returncode)
        proc = self.put("背景", "签约对应上游的 F4。\n")
        self.assertEqual(1, proc.returncode, "上游原文里没有的编号仍按仓内工作编号拦")
        self.assertIn("F4", self.out(proc))

    def test_the_first_three_lines_say_what_to_do_next(self) -> None:
        """首屏前三行固定 NEXT / INPUT / RESULT：当前动作、动作要读的东西、刚才做了什么。"""
        proc = self.put("术语", minimal_body("术语", "本需求用到的词。"))
        self.assertEqual(0, proc.returncode, self.out(proc))
        head = (proc.stdout or "").split("\n")[:3]
        self.assertTrue(head[0].startswith("NEXT: "), head)
        self.assertTrue(head[1].startswith("INPUT: "), head)
        self.assertTrue(head[2].startswith("RESULT: "), head)
        self.assertIn("术语", head[2], "RESULT 要写刚才真做过的那件事")
        self.assertIn("drafts/", head[1], "INPUT 要给出下一章的草稿在哪")

    def test_the_skeleton_never_claims_a_chapter_was_submitted(self) -> None:
        """skeleton 的 RESULT 只写它做过的事——说成「提交过一章」，作者会以为写过了。"""
        out = self.run_build("skeleton").stdout or ""
        result = next(l for l in out.split("\n") if l.startswith("RESULT: "))
        self.assertNotIn("已落盘", result)
        self.assertIn("草稿", result)


class TheChapterTaskCarriesItsBasis(TheChapterIsCheckedBeforeItLandsCase):
    """章接续交当前设计（投影、蓝图 revision、本体）、冻结来源与决策登记，以及写作设计里本章各处的依据原文：
    写了地址的按当前蓝图核，自由文字原样给并标未登记机器关联，别章的依据不混进来，一处都没写就如实说。"""

    PLAN = {
        "### 02-terms\n": "### 02-terms\n- 依据：蓝图 `view:runtime` 与评审会上对等待态的说法\n"
                          "#### 等待态\n- 依据：人签过的等待时长，见决策登记\n"
                          "##### 超时\n- 依据：`contract:nope`\n"
                          "#### 回执\n- 本节主线：没有登记依据的一节\n",
        "### 05-flow\n": "### 05-flow\n- 依据：别章的依据不该出现在术语章\n",
    }

    def setUp(self) -> None:
        super().setUp()
        plan = self.src / "story-template.md"
        text = plan.read_bytes().decode("utf-8")
        for old, new in self.PLAN.items():
            self.assertEqual(1, text.count(old), "夹具变了，用例要跟着改")
            text = text.replace(old, new)
        plan.write_bytes(text.encode("utf-8"))

    def test_the_next_chapter_gets_the_design_and_its_basis_verbatim(self) -> None:
        proc = self.put("背景", minimal_body("背景", "本章有效正文。"))
        self.assertEqual(0, proc.returncode, self.out(proc))
        lines = proc.stdout.split("\n")
        self.assertIn("当前设计投影 doc/features/REQ-DEMO/blueprint/component-blueprint.review.md（蓝图 REQ-DEMO r", lines[1])
        self.assertIn("本体 doc/features/REQ-DEMO/blueprint/component-blueprint.yaml", lines[1])
        self.assertIn("设计采用的材料版本 design-直接-v1、prd-直接-v1", lines[1])
        basis = [l for l in lines if l.startswith("  本章依据")]
        self.assertEqual([
            "  本章依据 （整章）：依据：蓝图 `view:runtime` 与评审会上对等待态的说法",
            "  本章依据 等待态：依据：人签过的等待时长，见决策登记（未登记机器关联）",
            "  本章依据 等待态 / 超时：依据：`contract:nope`（地址 contract:nope 在当前蓝图里没有——回写作设计核对）",
        ], basis)

    def test_a_chapter_without_basis_says_so(self) -> None:
        out = self.run_build("skeleton").stdout or ""
        self.assertIn("  本章依据：写作设计「01-background」没有登记依据——按当前设计与来源写，不等于本章不涉及", out)
        self.assertNotIn("别章的依据", out)


class ChaptersLandOneAtATime(Step8Case):
    """落盘只有一条路：一次一章，其余字节不动。

    作者拿编辑工具直接改整篇时，「已完成的章一个字节没动」只是期望；经这条命令落盘，
    它是机械事实。统稿也走它——要改第五章就替换第五章，不重新输出整篇：
    整篇重出是全有或全无，中途断了磁盘上什么都没有。
    """

    def prepare(self) -> None:
        # 删掉 story.md 再起骨架：这一段同一组输入只真实跑一次，本例从起好的骨架开始
        skeleton_copy(FIXTURE, FEATURE, self.root, self.DESIGN, variant="story-removed", owner=Path(__file__),
                      before=_without_story)

    def titles(self) -> list[str]:
        return [c["title"] for c in json.loads(
            (DEV_EXT / "base" / "skills/story/contracts/story-chapters.json")
            .read_text(encoding="utf-8"))["chapters"]]

    def put_chapter(self, title: str, body: str) -> subprocess.CompletedProcess:
        src = self.root / "chapter.md"
        src.write_text(body, encoding="utf-8")
        return subprocess.run(
            ["node", str(BUILD), "chapter", "--feature", FEATURE,
             "--project-root", str(self.root), "--chapter", title, "--from", str(src)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def chapter_text(self, title: str) -> str:
        text = self.story()
        start = text.index(f"## {title}")
        rest = text[start + 3:]
        nxt = rest.find("\n## ")
        return rest if nxt < 0 else rest[:nxt]

    def test_the_skeleton_has_every_chapter_and_a_pending_mark(self) -> None:
        text = self.story()
        for title in self.titles():
            self.assertIn(f"## {title}", text)
            self.assertIn(f"<!-- 待写：{title} -->", text)

    def test_the_skeleton_never_overwrites_an_existing_story(self) -> None:
        """骨架命令重跑不能把写过的内容抹掉——它是起手动作，不是重置键。"""
        self.put_chapter("背景", "用户现在拿不到凭据。\n")
        before = self.story_path.read_bytes()
        self.assertEqual(0, self.run_build("skeleton").returncode)
        self.assertEqual(before, self.story_path.read_bytes())

    def test_writing_one_chapter_leaves_the_others_byte_identical(self) -> None:
        others_before = {t: self.chapter_text(t) for t in self.titles() if t != "背景"}
        self.assertEqual(0, self.put_chapter("背景", "用户现在拿不到凭据。\n").returncode)
        self.assertIn("用户现在拿不到凭据。", self.chapter_text("背景"))
        for title, before in others_before.items():
            with self.subTest(chapter=title):
                self.assertEqual(before, self.chapter_text(title))

    def test_an_interrupted_run_only_writes_what_is_still_pending(self) -> None:
        """第 4 章中断：恢复时前三章逐字节不变，只写仍带 marker 的那几章。"""
        titles = self.titles()
        for i, title in enumerate(titles[:3]):
            self.assertEqual(0, self.put_chapter(title, minimal_body(title, f"第 {i + 1} 章的正文。")).returncode)
        done = {t: self.chapter_text(t) for t in titles[:3]}
        proc = self.put_chapter(titles[3], "第 4 章的正文。\n")
        self.assertEqual(0, proc.returncode)
        out = (proc.stderr or "") + (proc.stdout or "")
        self.assertIn("还剩 6 章待写", out, "剩几章要报出来，恢复时才知道从哪续")
        for title, before in done.items():
            with self.subTest(chapter=title):
                self.assertEqual(before, self.chapter_text(title), "已完成的章被动过了")

    def test_ten_chapters_land_without_ledgers_and_a_copyedit_replaces_one(self) -> None:
        """一条生命周期：从骨架写满十章，每一章之后都没有逐单元台账（逐单元系统退场的机械证据）；
        写满后统稿只改第 5 章，其余九章字节相同；全篇检查之后台账仍不出现。"""
        gone = ("source-units.json", "audit.json", "story-verdicts.md")
        titles = self.titles()
        for i, title in enumerate(titles):
            self.assertEqual(0, self.put_chapter(title, minimal_body(title, f"第 {i + 1} 章的正文。")).returncode)
            for name in gone:
                self.assertFalse((self.src / name).exists(), f"第 {i + 1} 章之后冒出了 {name}")
        before = {t: self.chapter_text(t) for t in titles}
        self.assertEqual(0, self.put_chapter(titles[4], minimal_body(titles[4], "统稿之后的第 5 章。")).returncode)
        for title in titles:
            with self.subTest(chapter=title):
                if title == titles[4]:
                    self.assertIn("统稿之后的第 5 章。", self.chapter_text(title))
                else:
                    self.assertEqual(before[title], self.chapter_text(title))
        self.check_output()
        for name in gone:
            self.assertFalse((self.src / name).exists(), f"check 之后冒出了 {name}")

    def test_an_unknown_chapter_is_refused(self) -> None:
        proc = self.put_chapter("并不存在的章", "随便写点。\n")
        self.assertEqual(1, proc.returncode)
        self.assertIn("合同里没有", (proc.stderr or "") + (proc.stdout or ""))

    def test_an_empty_body_is_refused(self) -> None:
        """章按正文判：真的不涉及时那句话本身就是结论。"""
        proc = self.put_chapter("背景", "   \n")
        self.assertEqual(1, proc.returncode)
        self.assertIn("章按正文判", (proc.stderr or "") + (proc.stdout or ""))

    def test_the_content_goes_through_a_file_not_an_argument(self) -> None:
        """正文走文件：它带换行、引号与 markdown，任何 shell 都会再解析一遍。"""
        proc = subprocess.run(
            ["node", str(BUILD), "chapter", "--feature", FEATURE,
             "--project-root", str(self.root), "--chapter", "背景"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(1, proc.returncode)
        self.assertIn("--from", (proc.stderr or "") + (proc.stdout or ""))

    def test_check_names_the_chapters_still_pending(self) -> None:
        """骨架当成品交，要被点名——marker 是明确记号，判它不用读懂任何一句话。"""
        self.init_audit()
        out = self.assert_check_names("待写 marker")
        self.assertIn("背景", out)


_REAL_WITH_KNOWLEDGE: dict[Path, Path] = {}


def real_with_knowledge(real: Path) -> Path:
    """真实一跑的需求目录加上开发版的激活清单与知识：设计要逐条判断激活的规约，知识要在交给设计之前就在。
    每个进程拼一份，交给 designed_copy 缓存设计。"""
    if real not in _REAL_WITH_KNOWLEDGE:
        base = Path(tempfile.mkdtemp(prefix="story-real-run-")) / "work"
        atexit.register(shutil.rmtree, base.parent, True)
        shutil.copytree(real, base / "doc" / "features" / real.name)
        shutil.copytree(DEV_EXT_ROOT, base / "doc" / "extensions")
        _REAL_WITH_KNOWLEDGE[real] = base
    return _REAL_WITH_KNOWLEDGE[real]


def _place_plan(root: Path, carried) -> None:
    """起手前放好写作设计：作者照设计写章之后的路径才是本组测的，设计本身另有用例。"""
    plan = root / "doc" / "features" / "AR90006" / "AR" / "story-src" / "story-template.md"
    if not plan.exists():
        plan.write_text(with_carry(PLAN_FIXTURE.read_text(encoding="utf-8"), carried), encoding="utf-8")


class RealRunCase(unittest.TestCase):
    """拿真实一跑的产物走作者路径。

    手造的最小样本全是 LF、字段规整、图片路径不带中文目录名，真实产物哪一样都不是。
    本组用例的第一条命令都是起骨架、之前不改工程：设计就绪 → 走流程 → 写作设计 → skeleton 这一段同一组输入只真实跑一次
    （`skeleton_copy`），本例第一次 skeleton 交回那次的真实结果；之后再起骨架照常真跑。
    """

    REAL = REPO_ROOT / "test" / "fixtures" / "real-run" / "AR90006"
    EXTENSION = DEV_EXT
    DESIGN = REAL_RUN_DESIGN
    #: 这份产物的上游（SR）里画过的图：写作设计按身份登记它们由业务流程章承接
    CARRIED = ("SR §1 #1", "SR §1 #2")

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.feature = self.root / "doc" / "features" / "AR90006"
        carried = self.CARRIED
        self._skeleton = skeleton_copy(real_with_knowledge(self.REAL), "AR90006", self.root, self.DESIGN,
                                       variant=f"carried={carried!r}", owner=Path(__file__),
                                       then=lambda base: _place_plan(base, carried))
        self.story_path = self.feature / "AR" / "story.md"
        self.drafts = self.feature / "AR" / "story-src" / "drafts"

    def build_raw(self, *args: str) -> subprocess.CompletedProcess:
        """跑一条命令，**不断言成功**——要核「它该拒绝」的用例用这一个。

        起手前放好写作设计：这一组测的是作者照设计写章之后的路径，设计本身另有用例。
        """
        if args == ("skeleton",) and self._skeleton is not None:
            ran, self._skeleton = self._skeleton, None
            return ran
        self._skeleton = None
        if "skeleton" in args:
            ensure_flow_state(self.root, "AR90006", self.feature / "AR" / "story-src")
            _place_plan(self.root, self.CARRIED)
        return subprocess.run(
            ["node", str(BUILD), *args, "--feature", "AR90006",
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def build(self, *args: str) -> subprocess.CompletedProcess:
        proc = self.build_raw(*args)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        return proc

    def check_output(self) -> tuple[int, str]:
        proc = self.build_raw("check")
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

    def draft(self, name: str) -> Path:
        return self.drafts / name

    def fill(self, draft: Path) -> Path:
        """把草稿里的 `{{…}}` 填掉再提交。

        它们是种子留给作者替换的位置，提交时机制会拦住没填的——夹具照抄未填的草稿，
        测的就不是这条判据要测的东西了。
        """
        text = re.sub(r"\{\{([^}]*)\}\}", lambda m: f"{m.group(1)}（夹具）",
                      draft.read_text(encoding="utf-8"))
        draft.write_text(text, encoding="utf-8")
        return draft

    def story(self) -> str:
        return self.story_path.read_text(encoding="utf-8")

    def land_appendix(self) -> str:
        """作者写完附录里属于他的那几节（接口、数据、规约与材料清单），提交附录。"""
        draft = self.draft("10-附录.md")
        text = (draft.read_text(encoding="utf-8")
                .replace("### 技术契约\n\n", "### 技术契约\n\n服务端返回的受理状态决定后续处理路径。\n\n", 1)
                .replace("#### 端云接口\n\n", "#### 端云接口\n\n不涉及：本需求复用既有接口，接口约定见设计参考。\n\n", 1)
                .replace("#### 数据存储\n\n", "#### 数据存储\n\n不涉及：本需求不新增持久化数据。\n\n", 1)
                .replace("### 规约\n\n", "### 规约\n\n| 规约 | 判定 | 本需求的理由 |\n|---|---|---|\n"
                         "| 可观测 | 适用 | 本需求新增提交入口 |\n\n", 1)
                .replace("### 材料清单\n\n", "### 材料清单\n\n| 材料 | 来源 | 贡献 |\n|---|---|---|\n"
                         "| [产品需求](../RR/prd.md) | 需求目录 | 产品需求给出了业务规则。 |\n\n", 1))
        draft.write_text(text, encoding="utf-8")
        self.build("chapter", "--chapter", "附录", "--from", str(self.fill(draft)))
        return self.story()



class MetricsAreNumberedSubsections(RealRunCase):
    """附录·埋点：一项明细一个指标，标题按合同登记的级别成小节、由重编号编号；配置项仍加粗。
    投影、检查与重编号认同一份表示（标题序号不算改动），机器区正文或标题文字被人改过照样拒绝。"""

    DESIGN = {**REAL_RUN_DESIGN, "details": [
        design_kit.story_detail("detail-flag", "configuration", "自动充值开关", "默认关闭，随版本放开。"),
        design_kit.story_detail("detail-sign", "event", "签约成功率", "签约成功的尝试 ÷ 全部签约尝试。"),
        design_kit.story_detail("detail-manage", "event", "管理操作成功率", "改档与关闭成功的尝试 ÷ 全部尝试。")]}

    def landed(self) -> str:
        self.build("skeleton")
        self.land_appendix()
        self.build("number")
        return self.story()

    def metric_heads(self, text: str) -> list[str]:
        lines = text.split("\n")
        at = next(i for i, l in enumerate(lines) if l.startswith("### ") and l.endswith(" 埋点"))
        end = next(i for i in range(at + 1, len(lines)) if lines[i].startswith(("### ", "## ")))
        return [lines[at][4:].split(" ")[0], [l for l in lines[at:end] if l.startswith("#### ")]]

    def test_each_metric_is_a_numbered_subsection(self) -> None:
        text = self.landed()
        number, heads = self.metric_heads(text)
        self.assertEqual([f"#### {number}.1 签约成功率", f"#### {number}.2 管理操作成功率"], heads)
        self.assertIn("**自动充值开关**", text)
        self.assertNotIn("#### 自动充值开关", text)

    def test_project_and_number_again_change_nothing(self) -> None:
        before = self.landed()
        self.build("project")
        self.build("number")
        self.assertEqual(before, self.story(), "重投与重编号不幂等")
        self.assertIn("服务端返回的受理状态决定后续处理路径。", before, "作者区被动了")
        code, out = self.check_output()
        self.assertNotIn("附录·埋点", out, out)

    def refused(self, old: str, new: str) -> None:
        text = self.landed()
        self.assertEqual(1, text.count(old), old)
        self.story_path.write_text(text.replace(old, new), encoding="utf-8")
        before = self.story_path.read_bytes()
        proc = self.build_raw("project")
        self.assertEqual(1, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("有人手改过", proc.stdout + proc.stderr)
        self.assertEqual(before, self.story_path.read_bytes(), "手改被投影盖掉了")

    def test_a_hand_edit_in_a_metric_body_is_still_refused(self) -> None:
        self.refused("签约成功的尝试 ÷ 全部签约尝试。", "签约成功的尝试 ÷ 进入页面次数。")

    def test_a_renamed_metric_title_is_still_refused(self) -> None:
        """只有序号不算改动；标题文字改了就是改了。"""
        self.refused(" 签约成功率\n", " 签约达成率\n")

class OneChapterIsJudgedWhenItIsSubmitted(RealRunCase):
    """只看本章正文就判得了的，提交这一章时判（10 §3.2）：位置是正在改的草稿与行，
    报错写问题与机制、不替作者选修法；整篇检查只留要读别的章才判得了的。"""

    def submit(self, name: str, title: str, extra: str) -> subprocess.CompletedProcess:
        self.build("skeleton")
        draft = self.fill(self.draft(name))
        draft.write_text(draft.read_text(encoding="utf-8").replace("agreementNo", "免密协议号")
                         + "\n" + extra + "\n", encoding="utf-8")
        return self.build_raw("chapter", "--chapter", title, "--from", str(draft))

    def test_a_backtick_name_is_caught_in_the_draft(self) -> None:
        self.build("skeleton")
        before = self.story()
        proc = self.submit("03-范围.md", "范围", "签约结果写进`自动充值签约缓存`。")
        out = proc.stdout + proc.stderr
        self.assertEqual(1, proc.returncode, out)
        self.assertEqual(before, self.story(), "判不过却落了盘")
        self.assertRegex(out, r"草稿 AR/story-src/drafts/03-范围\.md 第 \d+ 行")
        self.assertIn("「自动充值签约缓存」写在反引号里", out)
        self.assertIn("反引号里的文字", out, "没说这条规则怎么判")

    def test_the_same_sentence_twice_points_at_the_one_with_the_backtick(self) -> None:
        """位置取剥离时记下的草稿行号，不按文字认：同一句出现两次、第二处带反引号，报第二处的草稿行。"""
        proc = self.submit("03-范围.md", "范围",
                           "签约结果写进自动充值签约缓存。\n\n签约结果写进`自动充值签约缓存`。")
        out = proc.stdout + proc.stderr
        self.assertEqual(1, proc.returncode, out)
        lines = self.draft("03-范围.md").read_text(encoding="utf-8").split("\n")
        want = next(i for i, l in enumerate(lines, 1) if "`自动充值签约缓存`" in l)
        self.assertIn(f"草稿 AR/story-src/drafts/03-范围.md 第 {want} 行：工程标识「自动充值签约缓存」", out)

    def test_an_appendix_line_after_a_machine_zone_points_at_the_draft(self) -> None:
        """附录的逐行判据判投影机器区之前的作者正文：机器区之后的作者行出错，报草稿行。"""
        proc = self.submit("10-附录.md", "附录", "口径见 spec §5.1。")
        out = proc.stdout + proc.stderr
        self.assertEqual(1, proc.returncode, out)
        lines = self.draft("10-附录.md").read_text(encoding="utf-8").split("\n")
        want = next(i for i, l in enumerate(lines, 1) if "spec §5.1" in l)
        self.assertIn(f"草稿 AR/story-src/drafts/10-附录.md 第 {want} 行：文档坐标「spec §5.1」", out)
        self.assertNotIn("由真源投影", out)

    def test_an_image_reference_is_checked_against_the_registered_one(self) -> None:
        proc = self.submit("03-范围.md", "范围", "![签约页](../assets/auto-topup-signup-page.png)")
        out = proc.stdout + proc.stderr
        self.assertEqual(1, proc.returncode, out)
        self.assertIn("story 里的图按登记的引用认", out)
        self.assertRegex(out, r"`\.\./assets/ux/auto-topup-signup-page\.[0-9a-f]{16}\.png`", "没给出登记的引用")

    def test_a_direct_edit_of_story_md_is_named_by_chapter(self) -> None:
        self.build("skeleton")
        story = self.story()
        head = "## 范围\n"
        self.assertIn(head, story)
        self.story_path.write_text(story.replace(head, head + "\n签约结果写进`自动充值签约缓存`。\n", 1),
                                   encoding="utf-8")
        _, out = self.check_output()
        self.assertRegex(out, r"story\.md「范围」第 \d+ 行：工程标识「自动充值签约缓存」写在反引号里")
        self.assertIn("改哪一章就改它的草稿，再用 chapter 提交", out)

    def test_a_registered_image_nobody_uses_is_left_to_the_whole_check(self) -> None:
        proc = self.submit("03-范围.md", "范围", "")
        self.assertNotIn("没被引用", proc.stdout + proc.stderr, "跨章判据进了单章提交")
        _, out = self.check_output()
        self.assertIn("在 story 里没被引用", out)


class DraftsCarryTheDeterministicWork(RealRunCase):
    """作者拿到的不是白纸：形态、槽位表、术语起始行、流程图都已经在草稿里。

    这几样都是确定性工作，脚本在他动笔前做完；他填的是语义。
    草稿是作者区——`chapter --from` 消费它，story.md 的骨架只有章锚。
    """

    def test_a_draft_per_chapter(self) -> None:
        self.build("skeleton")
        made = sorted(p.name for p in self.drafts.glob("*.md"))
        self.assertEqual(10, len(made), made)
        self.assertTrue(made[0].startswith("01-"))

    def test_the_skeleton_itself_holds_no_seed(self) -> None:
        """种子只在草稿里：留在骨架里，作者就要把它们搬进自己的章文件。"""
        self.build("skeleton")
        story = self.story()
        self.assertNotIn("```mermaid", story, "流程图不该留在骨架里")
        self.assertNotIn("| 术语 |", story, "术语起始行不该留在骨架里")
        self.assertIn("<!-- 待写：术语 -->", story)

    def test_the_terms_seed_comes_from_the_blueprint_terms(self) -> None:
        """术语起始行是蓝图里确认过的术语，一词一行，带着它的来源；意思由作者按来源的定义写，不拿模块名代替。"""
        self.build("skeleton")
        draft = self.draft("02-术语.md").read_text(encoding="utf-8")
        rows = [l for l in draft.split("\n") if l.startswith("|") and "---" not in l][1:]
        self.assertEqual([f"| {t} | {{{{按 doc/module-catalog.yaml 的定义写}}}} |" for t in ("自动充值", "免密签约", "充值上限")], rows)
        self.assertNotIn("WalletMain", draft, "模块名顶替了解释")

    def test_no_diagram_is_preplaced_in_the_flow_draft(self) -> None:
        """图不预放：上游的图逐张送到任务包，放哪一章由作者按内容定。

        预放一张「第一张图」是另一条路径——它和「逐张送达、作者归位」并存，
        同一件事就有两个说法，作者不知道该照哪个来。
        """
        self.build("skeleton")
        draft = self.draft("05-业务流程.md").read_text(encoding="utf-8")
        self.assertNotIn("```mermaid", draft, "草稿又预放了一张图")
        self.assertIn("读者要能回答", draft, "章头指引还得在：这一章要一张作者自己画的图")

    def test_optional_form_quota_branches_are_gone(self) -> None:
        """可选形式（prose/list/labels/页面状态表）不再由草稿预置或机器核——
        形式由作者按内容的关系定（08 §3）。保留的只有验收/交付两张表。
        """
        self.build("skeleton")
        solution = self.draft("04-业务方案.md").read_text(encoding="utf-8")
        self.assertNotIn("| 参与方 |", solution, "强制参与方表该退了")
        self.assertNotIn("| 否了什么 |", solution, "取舍必须成表该退了")
        exceptions = self.draft("07-异常与恢复.md").read_text(encoding="utf-8")
        self.assertNotIn("### 设计内的受限结果", exceptions, "固定两个 H3 该退了")
        self.assertNotIn("| 受限情形 |", exceptions, "固定两张表该退了")

    def test_the_appendix_draft_only_asks_for_what_is_his(self) -> None:
        """附录的机器区由投影写，草稿里不放；作者写的几节给合同里的写法指引。"""
        draft = (self.build("skeleton"), self.draft("10-附录.md").read_text(encoding="utf-8"))[1]
        self.assertIn("节首可以有一句业务定位", draft, "定位句可写可不写，草稿只给指引")
        self.assertNotIn("{{", draft, "附录草稿里留了要作者填的占位")
        for needle in ("按蓝图契约逐个写接口", "逐类写数据由谁持有", "写影响本需求的规约判定",
                       "每份实际阅读稿对应一行"):
            self.assertIn(needle, draft)
        self.assertNotIn("story-build:begin", draft, "机器区进了草稿")

    def test_the_draft_head_carries_the_contract_questions(self) -> None:
        """章头是读者要能回答的问题与别章分工的唯一送达面——合同改了它跟着变。"""
        self.build("skeleton")
        draft = self.draft("04-业务方案.md").read_text(encoding="utf-8")
        self.assertIn("<!-- story-draft:guide 读完这一章，读者要能回答：", draft)
        contract = json.loads((DEV_EXT / "base" / "skills/story/contracts"
                               / "story-chapters.json").read_text(encoding="utf-8"))
        ch = next(c for c in contract["chapters"] if c["title"] == "业务方案")
        self.assertIn(ch["questions"][0], draft, "章头没从合同渲染读者问题")
        self.assertIn(f"完整细则主责：{ch['boundary']}。本章仍须保留回答本章读者问题所需的事实、条件与结果", draft, "章头没从合同渲染细则主责")
        self.assertNotIn("这里不重复", draft, "章头还在发笼统的禁写")

    def test_a_written_chapter_gets_its_draft_back_from_the_current_story(self) -> None:
        """返修要有落点：成文登记删掉草稿目录，之后 verifier 报了阻断问题，
        作者手上就没有可改的东西了。补回来的必须是**现稿**——补起点等于把成品换掉，
        而他下一次落盘就把成品覆盖了。
        """
        self.build("skeleton")
        draft = self.draft("02-术语.md")
        mine = "| 术语 | 在本需求里的意思 |\n|---|---|\n| 自动充值 | 余额低于阈值时自动补 |\n"
        draft.write_text(mine, encoding="utf-8")
        self.build("chapter", "--chapter", "术语", "--from", str(self.fill(draft)))

        shutil.rmtree(self.drafts)          # 成文登记做的就是这件事
        self.build("skeleton")

        back = self.draft("02-术语.md").read_text(encoding="utf-8")
        self.assertIn("自动充值", back, "补回来的是起点，不是现稿——作者改完会把成品覆盖掉")
        self.assertNotIn("<!-- 待写", back)
        # 恒等：原样再落一次盘，story 一个字节不变
        before = self.story()
        self.build("chapter", "--chapter", "术语", "--from", str(self.fill(self.draft("02-术语.md"))))
        self.assertEqual(before, self.story(), "按现稿补回的草稿再落盘却改动了 story")

    def test_a_pending_chapter_still_gets_the_seed(self) -> None:
        """还没写的章补的仍是起点：必要表头与章头指引都在里面。"""
        self.build("skeleton")
        shutil.rmtree(self.drafts)
        self.build("skeleton")
        self.assertIn("| 编号 | 验收点 | 可观察的通过条件 |",
                      self.draft("08-验收.md").read_text(encoding="utf-8"))

    def test_existing_drafts_are_never_overwritten(self) -> None:
        """中断恢复：缺哪章补哪章，写过的一个字节不动。"""
        self.build("skeleton")
        mine = self.draft("02-术语.md")
        mine.write_text("## 术语\n\n我写到一半的内容\n", encoding="utf-8")
        self.draft("03-范围.md").unlink()
        self.build("skeleton")
        self.assertEqual("## 术语\n\n我写到一半的内容\n", mine.read_text(encoding="utf-8"))
        self.assertTrue(self.draft("03-范围.md").exists(), "缺的那份没补回来")


class TheContractCarriesTheKeptSeeds(RealRunCase):
    """保留的种子照旧打底：验收、交付两张表在草稿里就搭好。"""

    def setUp(self) -> None:
        super().setUp()
        self.build("skeleton")

    def test_the_acceptance_seed_is_a_table(self) -> None:
        draft = self.draft("08-验收.md").read_text(encoding="utf-8")
        self.assertIn("| 编号 | 验收点 | 可观察的通过条件 |", draft)

    def test_the_deliverables_section_is_a_table(self) -> None:
        """只写「交什么」，评审者读不出谁在等、拿去做什么、缺了会卡谁。"""
        draft = self.draft("09-交付与上线.md").read_text(encoding="utf-8")
        self.assertIn("| 交付物 | 给谁 | 做什么用 | 什么时候要 |", draft)

    def test_the_located_section_is_seeded_where_the_table_is_checked(self) -> None:
        """机器要定位的那一节进草稿，表打在它下面——打底与核对同一个位置。

        两处不同位置的话，作者第一次知道「这张表该在哪一节」是在报错里，而报错不是
        首次交付规则的渠道。内容目标那类小节不预置标题：名字由作者按业务起。
        """
        rollout = self.draft("09-交付与上线.md").read_text(encoding="utf-8")
        self.assertIn("### 交付物", rollout)
        self.assertIn("| 交付物 | 给谁 | 做什么用 | 什么时候要 |",
                      rollout.split("### 交付物", 1)[1], "表没打在它该在的那一节下面")
        self.assertNotIn("### 回退设计", rollout, "内容目标不靠预置标题，名字由作者起")
        scope = self.draft("03-范围.md").read_text(encoding="utf-8")
        self.assertNotIn("### ", scope, "范围章没有要机器定位的小节，不预置标题")

class TheMachineZoneComesFromTheSource(RealRunCase):
    """附录的机器区每次都从当前真源（当前蓝图）重算，不读旧 story、不含占位。

    读旧的就成了「真源 + 一份会漂移的副本」；含占位则作者填了会被下一次投影打回。
    """

    def test_landing_the_appendix_projects_every_zone_the_blueprint_has(self) -> None:
        """蓝图里有埋点明细：埋点一区；接口、数据、规约与材料清单归作者。"""
        self.build("skeleton")
        appendix = self.land_appendix().split("## 附录", 1)[1]
        self.assertIn("story-build:begin 埋点 ", appendix)
        for name in ("技术契约·端云接口", "技术契约·数据存储", "规约 ", "材料清单"):
            self.assertNotIn(f"story-build:begin {name}", appendix, f"{name} 又成了机器区")
        self.assertIn("服务端返回的受理状态决定后续处理路径。", appendix, "作者写的那一句丢了")
        self.assertIn("产品需求给出了业务规则。", appendix, "作者写的材料清单丢了")

    def test_the_machine_zone_holds_no_placeholder(self) -> None:
        self.build("skeleton")
        appendix = self.land_appendix().split("## 附录", 1)[1]
        for zone in appendix.split("<!-- story-build:begin ")[1:]:
            body = zone.split("<!-- story-build:end -->", 1)[0]
            self.assertNotIn("{{", body, "机器区里有作者要填的占位")

    def test_reprojection_follows_the_source(self) -> None:
        """蓝图修订了，重投影跟上；作者区一个字节不动。"""
        self.build("skeleton")
        self.land_appendix()
        design_kit.change_blueprint(self.root, "AR90006", ACCESS, "统计点：签约成功时上报一次。", "统计点：签约成功时上报一次，失败不报。")
        self.build("project")
        story = self.story()
        self.assertIn("签约成功时上报一次，失败不报。", story, "重投影没跟上真源")
        self.assertIn("服务端返回的受理状态决定后续处理路径。", story)
        self.assertIn("产品需求给出了业务规则。", story)

    def test_the_appendix_basis_points_at_real_blueprint_objects(self) -> None:
        """写作设计里附录各节的「依据」引用的原生地址要在当前蓝图里；指不到的点名，附录不落盘。"""
        self.build("skeleton")
        plan = self.feature / "AR" / "story-src" / "story-template.md"
        base = plan.read_text(encoding="utf-8")
        head = base[:base.index("### 10-appendix")] + "### 10-appendix\n"
        skeleton = "#### 技术契约\n\n##### 端云接口\n\n- 依据：蓝图 r1 `{ref}`\n"
        plan.write_text(head + skeleton.format(ref="contract:not-in-blueprint"), encoding="utf-8")
        before = self.story_path.read_bytes()
        draft = self.draft("10-附录.md")
        proc = self.build_raw("chapter", "--chapter", "附录", "--from", str(self.fill(draft)))
        self.assertNotEqual(0, proc.returncode, "指不到的依据地址没被拦")
        self.assertIn("contract:not-in-blueprint", proc.stdout + proc.stderr)
        self.assertEqual(before, self.story_path.read_bytes(), "拦下了却改了 Story")
        plan.write_text(head + skeleton.format(ref="view:development/node:wallet-main-module"), encoding="utf-8")
        self.land_appendix()


class WhatTheAuthorLandsIsCleanAndLinkable(RealRunCase):
    """草稿原样落盘之后，story.md 里不该留下写给作者的东西，链接也要点得开。

    作者按指引「在草稿上写、写完 chapter --from 草稿」，那么草稿里的一切都会进
    story.md：形态说明里的「spec §0」被语言红线判成工程坐标，待写标记让写完的章
    仍被数成待写，材料链接差一层 `AR/` 点不开。三样都是脚本给他的，算对是脚本的事。
    """

    def landed(self, name: str, title: str) -> str:
        draft = self.fill(self.draft(name))
        # 术语章的起始行照抄 spec §0 的说明列，那里的接口字段名是作者要改写的正文，
        # 章提交按语言红线当场判（本组测的是脚本给的东西，不是这一处）
        draft.write_text(draft.read_text(encoding="utf-8").replace("agreementNo", "免密协议号"), encoding="utf-8")
        self.build("chapter", "--chapter", title, "--from", str(draft))
        return self.story()

    def test_guidance_never_reaches_the_archive(self) -> None:
        self.build("skeleton")
        story = self.landed("02-术语.md", "术语")
        body = story.split("## 术语", 1)[1].split("## 范围", 1)[0]
        # 章锚（`<!-- story-build:chapter <ID> -->`）是工具定位用的隐藏注释，不是写给作者的指引
        body = "\n".join(line for line in body.splitlines() if not line.startswith("<!-- story-build:chapter "))
        self.assertNotIn("<!--", body, "写给作者的注释进了归档件")
        self.assertIn("| 术语 |", body, "术语表本身该留下")

    def test_a_landed_chapter_is_no_longer_pending(self) -> None:
        """待写标记只在骨架里：它跟着草稿进正文，写完的章会一直被数成待写。"""
        self.build("skeleton")
        story = self.landed("02-术语.md", "术语")
        self.assertNotIn("待写：术语", story)
        self.assertIn("待写：范围", story, "别的章的待写标记该还在")

class ProjectionRefusesToInventContent(RealRunCase):
    """机器区宁可停下也不写占位——作者改不了它，挂着就永远不会被填。"""

    def test_a_related_domain_left_half_judged_stops_the_projection(self) -> None:
        """相关规约域只判了一条——投影不替设计把其余条目编出判断来。"""
        self.build("skeleton")
        self.land_appendix()
        design_kit.install_blueprint(self.root, "AR90006", ACCESS, exact=True,
                                     judgements=[design_kit.rule_judgement("OBS-02", "applied", "本需求新增提交入口")])
        proc = subprocess.run(
            ["node", str(BUILD), "project", "--feature", "AR90006",
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(1, proc.returncode, "缺判断还照投不误")
        out = (proc.stdout or "") + (proc.stderr or "")
        self.assertIn("相关域没有逐条判断", out)
        self.assertIn("设计职责", out)

    def test_a_zone_outside_the_contract_belongs_to_an_older_version(self) -> None:
        """本版章合同不再投影的机器区来自旧版本：不删不改，说清旧单在旧版收口或用本版重新起单。"""
        self.build("skeleton")
        draft = self.draft("10-附录.md")
        draft.write_text(draft.read_text(encoding="utf-8")
                         + "\n\n<!-- story-build:begin 技术契约·端云接口 · 由蓝图 contracts 生成，改它请改真源 -->\n"
                         + "| 旧 |\n|---|\n| 行 |\n<!-- story-build:end -->\n",
                         encoding="utf-8")
        before = self.story_path.read_bytes()
        proc = self.build_raw("chapter", "--chapter", "附录", "--from", str(self.fill(draft)))
        self.assertNotEqual(0, proc.returncode, "旧版机器区被静默处理了")
        out = proc.stdout + proc.stderr
        self.assertIn("技术契约·端云接口", out)
        self.assertIn("重新 `/story init`", out)
        self.assertEqual(before, self.story_path.read_bytes())


class DraftsFollowWhatIsAlreadyWritten(RealRunCase):
    """恢复时缺哪章补哪章，但**已落盘的章补的是现稿**，不是起点。

    补起点等于把成品换回白纸，作者下一次落盘就把成品覆盖了。补现稿是恒等：
    不动它什么也不变，动了改的正是他要改的那一章。
    """

    def test_a_landed_chapter_comes_back_as_the_current_story_not_the_seed(self) -> None:
        self.build("skeleton")
        draft = self.draft("02-术语.md")
        draft.write_text("| 术语 | 在本需求里的意思 |\n|---|---|\n| 甲词 | 甲词的意思 |\n",
                         encoding="utf-8")
        self.build("chapter", "--chapter", "术语", "--from", str(self.fill(draft)))
        draft.unlink()
        self.build("skeleton")
        back = draft.read_text(encoding="utf-8")
        self.assertIn("甲词", back, "补回来的是起点，成品丢了")
        self.assertNotIn("<!-- 待写", back)
        self.assertTrue(self.draft("03-范围.md").exists(), "还没写的章该有草稿")


class TheProjectedBytesBelongToTheProjection(RealRunCase):
    """投影区的字节归投影者：真源变了照常重投，有人在这里写过字就停下问他。

    静默盖掉的代价是具体的：他花时间写的几行没了，而他不会知道——
    下一次打开还会再写一遍，直到他发现「这里写什么都不算数」。
    """

    def land(self) -> str:
        self.build("skeleton")
        return self.land_appendix()

    def project(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(BUILD), "project", "--feature", "AR90006",
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def edit_zone(self, text: str) -> str:
        """在埋点那一段机器区里加一行——作者会做的事。"""
        at = text.index("story-build:begin 埋点")
        end = text.index("story-build:end", at)
        cut = text.rindex("\n", at, end)
        return text[:cut] + "\n| 我加的一行 | 改动 |" + text[cut:]

    def test_a_hand_edit_stops_the_reprojection(self) -> None:
        self.story_path.write_text(self.edit_zone(self.land()), encoding="utf-8")
        proc = self.project()
        self.assertEqual(1, proc.returncode, "手改被静默盖掉了")
        out = proc.stdout + proc.stderr
        self.assertIn("埋点", out, "没说清是哪一节")
        self.assertIn("不在时投影重新写出", out, "拒绝了却没给撤销的出口")
        self.assertIn("我加的一行", self.story(), "拒绝了却还是把文件改了")

    def test_deleting_the_zone_lets_it_be_written_again(self) -> None:
        """撤销手改的出口：连同首尾标记删掉这一节，重跑就重新写出来。"""
        text = self.edit_zone(self.land())
        at = text.index("<!-- story-build:begin 埋点")
        end = text.index("story-build:end -->", at) + len("story-build:end -->")
        self.story_path.write_text(text[:at] + text[end:], encoding="utf-8")
        self.assertEqual(0, self.project().returncode, "删干净了还是不让过")
        story = self.story()
        self.assertIn("story-build:begin 埋点", story, "投影没有重新写出来")
        self.assertNotIn("我加的一行", story)

    def test_a_source_change_reprojects_as_usual(self) -> None:
        """蓝图修订了照常重投——这条纪律拦的是手改，不是拦更新。"""
        self.land()
        design_kit.change_blueprint(self.root, "AR90006", ACCESS, "统计点：签约成功时上报一次。", "统计点：签约成功时上报一次，失败不报。")
        self.assertEqual(0, self.project().returncode)
        self.assertIn("签约成功时上报一次，失败不报。", self.story(), "真源改了却没重投")

    def test_a_zone_without_a_digest_counts_as_edited(self) -> None:
        """标记里没有摘要：无从分辨「真源变了」与「有人改了」，按改过处理，停下问人。"""
        text = self.land()
        at = text.index("<!-- story-build:begin 埋点")
        end = text.index("-->", at) + 3
        marker = text[at:end]
        stripped = marker[:marker.index(" · sha256:")] + " -->"
        self.story_path.write_text(text[:at] + stripped + text[end:], encoding="utf-8")
        self.assertEqual(1, self.project().returncode, "没有摘要的投影区被当成原样覆盖了")


class TheProjectionSpeaksTheSourceLanguage(RealRunCase):
    """投影要认真源的每一种合法写法，也要跟着它变空。

    机器区没有作者：它写出的每个字都随归档走，违规要指回真源，作者写在机器区之外的话不被动。
    """

    def landed_appendix(self) -> str:
        self.build("skeleton")
        return self.land_appendix()

    def test_a_redline_in_a_machine_zone_is_reported_to_its_source(self) -> None:
        """机器区没有作者：真源里的「PRD §」投进附录后，报错指向真源那一行，不叫作者改机器区。"""
        self.landed_appendix()
        design_kit.change_blueprint(self.root, "AR90006", ACCESS, "统计点：签约成功时上报一次。", "统计点：签约成功时上报一次（见 PRD §3）。")
        self.build("project")
        code, out = self.check_output()
        self.assertEqual(1, code, out)
        self.assertIn("（投影到 story.md 附录「", out)
        self.assertIn("「PRD §3」", out)
        self.assertIn("story-build project", out, "没说机器区由什么生成")
        self.assertNotIn("story.md 出现文档坐标", out, "机器区里的问题又就地报给了作者")
        self.assertNotIn("：文档坐标「PRD §3」", out, "机器区里的问题又按章报给了作者")

    def zone(self, story: str, name: str) -> str:
        at = story.index(f"<!-- story-build:begin {name} ")
        return story[at:story.index("<!-- story-build:end -->", at)]

    def test_an_author_note_after_a_zone_is_left_alone(self) -> None:
        """机器区之后是作者说明：不参加比较，重投也不动它。"""
        story = self.landed_appendix()
        end = story.index("<!-- story-build:end -->", story.index("<!-- story-build:begin 埋点 "))
        cut = end + len("<!-- story-build:end -->")
        note = "\n\n错误码上游未给出，联调时补齐失败语义。"
        self.story_path.write_text(story[:cut] + note + story[cut:], encoding="utf-8")
        code, out = self.check_output()           # 别的章还没写，整篇不过；只看这一区有没有被报
        self.assertNotIn("「附录·埋点」的机器区", out, out)
        self.build("project")
        self.assertIn("错误码上游未给出，联调时补齐失败语义。", self.story())

    def test_the_machine_zone_leaves_no_slot_for_the_author(self) -> None:
        """机器区里的占位，作者填了会被下一次投影打回，不填就一直挂着。目的句在机器区外，归作者。"""
        self.assertNotIn("{{", self.zone(self.landed_appendix(), "埋点"), "机器区还留着作者要填的格子")

    def test_every_machine_zone_passes_the_archive_redlines(self) -> None:
        """投影吐出来的每一个字都随归档走，所以它自己要过红线。

        **机器区没有作者**：它写出违规内容时，作者删掉，下一次 `project` 又写回来，
        check 再报——他赢不了，只能转去改判据或改脚本。一次实跑就这么卡了 25 分钟：
        「依据」列写着 spec 的小节坐标（§ 加节号与节名），而 spec.md 不随归档，红线判它是文档坐标。
        """
        # 「表后散文」那一条随段数配额退场（Q7 §1：说明是否倾倒业务内容归语义审查）；
        # 这里留下的是真红线——文档坐标与仓内路径，它们不读懂内容就看得见。
        story = self.landed_appendix()
        # 每段去掉起始标记的余下半行：标记是注释，check 不扫它。材料清单的链接是仓内路径唯一允许出现的位置
        # （check 先按 redactMaterialLinks 豁免），不在这里扫
        zones = [z.split("story-build:end", 1)[0].split("\n", 1)[-1]
                 for z in story.split("story-build:begin")[1:] if not z.startswith(" 材料清单 ")]
        self.assertTrue(zones, "一节机器区都没有，这条守卫在空跑")
        lint = self.EXTENSION / "base" / "skills" / "story" / "scripts" / "core" / "story" / "language.mjs"
        for i, zone in enumerate(zones):
            proc = subprocess.run(
                ["node", "--input-type=module", "-e",
                 f"const m = await import({json.dumps(lint.resolve().as_uri())});"
                 f"const t = {json.dumps(zone)};"
                 f"const hits = ["
                 f"  ...m.scanLanguageRedline(t, {{kinds: [{{kind: 'doc_coordinate', scope: 'all'}}],"
                 f"    projectRoot: {json.dumps(str(self.root))}}})"
                 f"    .map(h => `${{h.line}} 行${{h.label}}：${{h.hits.join('、')}}`),"
                 f"  ...m.formatHits(m.scanLocalPaths(t, {json.dumps(str(self.root))}), 'path'),"
                 f"];"
                 "process.stdout.write(JSON.stringify(hits));"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=60)
            self.assertEqual(0, proc.returncode, proc.stderr)
            hits = json.loads(proc.stdout or "[]")
            self.assertEqual([], hits, f"第 {i + 1} 节机器区自己撞了归档件红线：{hits}")


class SkeletonPreflightCase(Step8Case):
    """起手预检：**全部读完、判完，才写盘**；每一条不通过都给当前责任动作。

    夹具先把 S1–S4 走完（`ensure_flow_state`），再把上一轮留下的草稿清掉——
    这几条判的都是「这一次起手该不该开始」，盘上有没有旧草稿不该影响答案。
    """

    def setUp(self) -> None:
        super().setUp()
        ensure_flow_state(self.root, FEATURE, self.src)
        shutil.rmtree(self.src / "drafts", ignore_errors=True)

    def skeleton(self) -> tuple[int, str]:
        proc = subprocess.run(
            ["node", str(BUILD), "skeleton", "--feature", FEATURE,
             "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        return proc.returncode, ((proc.stderr or "") + (proc.stdout or "")).strip()

    def files_now(self) -> list[str]:
        return sorted(str(p.relative_to(self.root)).replace("\\", "/")
                      for p in self.root.rglob("*") if p.is_file())

    def assert_wrote_nothing(self, before: list[str]) -> None:
        self.assertEqual(before, self.files_now(),
                         "预检没通过却已经写了盘——半份起手比报错更难收拾")


class TestMaterialsMustStillBeTheOnesRegistered(SkeletonPreflightCase):
    """材料在收口之后被改：**两份落盘记录彼此照样相等**，只有按磁盘现状重算才看得见。

    上一版起手只比清单 `digest` 与轮次基准，两个都是旧值——改一份材料正文再起手，
    退出码 0、Story 照建，而它据以成文的那批料已经不是登记的那批。
    """

    def setUp(self) -> None:
        super().setUp()
        self.story_path.unlink(missing_ok=True)     # 复现的是「起手要新建 Story」那一刻

    def change_a_material(self) -> None:
        """产品需求有了新版本：直接给的原文 RR/prd.md 被改，经真实导入命令登记成 v2，还没 `round` 登记。"""
        prd = self.feature_root() / "RR" / "prd.md"
        prd.write_text(prd.read_text(encoding="utf-8") + "\n补一条：回执超时后允许重试一次。\n", encoding="utf-8")
        proc = subprocess.run([sys.executable, str(IMPORT), "--feature", FEATURE, "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertTrue((self.feature_root() / ".backups" / "local" / "RR" / "prd-直接-v2.md").is_file())

    def test_a_changed_material_blocks_the_skeleton_and_writes_nothing(self) -> None:
        self.change_a_material()
        before = self.files_now()
        code, out = self.skeleton()
        self.assertEqual(1, code, f"材料变了还是起了手：{out}")
        self.assertRegex(out, "材料在收口之后又变了|材料基准对不上")
        self.assertIn("round", out, "没给处置动作")
        self.assert_wrote_nothing(before)

    def test_an_edited_registered_version_blocks_the_skeleton(self) -> None:
        """已登记版本的留存字节被直接改了是损坏：起手停下并点名那份文件，不重填摘要放行。"""
        prd = self.feature_root() / ".backups" / "local" / "RR" / "prd-直接-v1.md"
        prd.write_text(prd.read_text(encoding="utf-8") + "\n手改了一行。\n", encoding="utf-8")
        before = self.files_now()
        code, out = self.skeleton()
        self.assertEqual(1, code, f"登记的版本被改了还是起了手：{out}")
        self.assertIn(".backups/local/RR/prd-直接-v1.md", out)
        self.assert_wrote_nothing(before)

    def test_registering_the_change_lets_it_start(self) -> None:
        """处置不是死路：`round` 把这次变化记到本轮之后，起手照常。"""
        self.change_a_material()
        self.round_now()
        code, out = self.skeleton()
        self.assertEqual(0, code, out)
        self.assertTrue(self.story_path.is_file(), out)

    def put_unimported_original(self, name: str = "后到的稿.md") -> None:
        """来源收件箱里放一份已归类、还没导入的原件。"""
        inbox = self.feature_root() / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / name).write_text("# " + name + "\n\n收口之后才到的材料。\n",
                                  encoding="utf-8")
        (inbox / ".classify.json").write_text(
            json.dumps({name: "AR"}, ensure_ascii=False), encoding="utf-8")

    def test_an_unimported_original_blocks_even_after_round(self) -> None:
        """`round` 登记的是基准，不是「已经并入正文」。

        上一版只认「材料变没变」：`round` 一刷新，那一项归假，而原件仍躺在收件箱里——
        起手照过、Story 照建，成文据以写的材料少一份而没有任何信号。
        """
        self.put_unimported_original()
        self.round_now()                      # 基准刷新：changed 归假，pending 仍在
        before = self.files_now()
        code, out = self.skeleton()
        self.assertEqual(1, code, f"未导入的原件还在，却起了手：{out}")
        self.assertIn("导入", out)
        self.assertIn("后到的稿.md", out)
        self.assert_wrote_nothing(before)

    def test_it_says_so_when_it_cannot_ask(self) -> None:
        """问不出来就说问不出来——把「问不到」当「材料齐备」等于替没人核过的输入背书。"""
        broken = self.src / "materials.json"
        broken.write_text("{ 这不是 JSON", encoding="utf-8")
        before = self.files_now()
        code, out = self.skeleton()
        self.assertEqual(1, code, out)
        self.assertIn("materials.json", out)
        self.assert_wrote_nothing(before)


class TheMaterialListNamesThisRoundsInputs(SkeletonPreflightCase):
    """材料清单列的是这一轮拿到的初始资料：各来源最新版本的原件，一份一行。"""

    def test_listing_this_rounds_sources_passes(self) -> None:
        """夹具列齐了这一轮的来源（产品需求与开发需求）：清单核对通过，备份之类的退路不是材料。"""
        code, out = self.check_output()
        self.assertEqual(0, code, out)
        self.assertNotIn(".backups", out)

    def test_two_paragraphs_of_source_notes_are_not_flagged(self) -> None:
        """材料清单那一节写两段说明不误拦——段数配额（`proseBlocks`）已随 Q7 退场。"""
        story = self.feature_root() / "AR" / "story.md"
        text = story.read_text(encoding="utf-8")
        at = text.index("### 材料清单") + len("### 材料清单")
        story.write_text(text[:at] + "\n\n这一节回答据哪几份材料写成。\n\n"
                         + "缺的那几份在上面的记一笔里说过。\n" + text[at:], encoding="utf-8")
        code, out = self.check_output()
        self.assertEqual(0, code, out)


class TestSourceNecessityIsJudgedOnce(SkeletonPreflightCase):
    """来源必不必需，起手与交付前的 check 是**同一份判定**。

    两处各判一次的代价，实测是同一份缺件被说成两件事：起手说「本地单缺它正常」，
    交付前的 check 说「它是必备来源」——作者只能挑一句信。来源是不是系统单的由编号决定。
    """

    def remote_copy(self) -> str:
        """同一份需求挪成 AR 开头的编号：材料不变，只有单据来源变成需求系统。"""
        remote = "AR90009"
        shutil.copytree(self.feature_root(), self.feature_root().parent / remote)
        return remote

    def run_remote(self, command: str, feature: str) -> tuple[int, str]:
        proc = subprocess.run(["node", str(BUILD), command, "--feature", feature, "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        return proc.returncode, (proc.stderr or "") + (proc.stdout or "")

    def test_a_missing_required_source_blocks_both(self) -> None:
        """系统单缺系统设计来源：起手拦、一个字节不写，交付前的 check 同样拦。"""
        remote = self.remote_copy()
        before = self.files_now()
        code, out = self.run_remote("skeleton", remote)
        self.assertEqual(1, code, out)
        self.assertIn("必备来源缺失", out)
        self.assertIn("系统设计（SR）", out)
        self.assert_wrote_nothing(before)

        code2, out2 = self.run_remote("check", remote)
        self.assertEqual(1, code2, f"起手拦了，交付前的 check 却放过：{out2}")
        self.assertIn("系统设计（SR）", out2)
        self.assertIn("必备来源", out2)

    def test_a_local_ticket_may_lack_the_remote_only_sources(self) -> None:
        """本地单没有需求系统给的系统设计：记一笔，不拦——两处都不拦。"""
        code, out = self.check_output()
        self.assertEqual(0, code, out)
        self.assertIn("本地单没有需求系统给的这一类", out)
        _, skeleton_out = self.skeleton()
        self.assertIn("本地单没有需求系统给的这一类", skeleton_out)


class TestNothingIsWrittenBeforeThePreflightPasses(SkeletonPreflightCase):
    """起手预检不过：当场报错，**一个字节不写**，更不覆盖已登记的判断。"""

    def test_a_design_source_that_does_not_hold_blocks_and_writes_nothing(self) -> None:
        """蓝图的评审投影不在：设计来源不成立，起手停下并指回设计职责——不是记一笔往下走。

        成文按已准入的蓝图写；一路往下走的话，作者要到十章都写完、附录投不出东西时才发现。
        """
        (self.root / "doc" / "features" / design_kit.blueprint_of(self.root, FEATURE) / "blueprint"
         / "component-blueprint.review.md").unlink()
        before = self.files_now()
        code, out = self.skeleton()
        self.assertEqual(1, code, f"设计来源不成立却起了手：{out}")
        self.assertIn("评审投影", out)
        self.assertIn("设计职责", out)
        self.assert_wrote_nothing(before)

    def test_active_knowledge_without_a_design_judgement_blocks(self) -> None:
        """相关规约域逐条判断：蓝图漏判一条，起手停下并点名那一条，判断归设计，不由成文补。"""
        design_kit.install_blueprint(self.root, FEATURE, ACCESS, judgements=FIXTURE_JUDGEMENTS[:1], exact=True)
        before = self.files_now()
        code, out = self.skeleton()
        self.assertEqual(1, code, out)
        self.assertIn("相关域没有逐条判断 SMP-02", out)
        self.assertNotIn("SMP-01", out.split("相关域没有逐条判断", 1)[1].split("\n", 1)[0])
        self.assert_wrote_nothing(before)

    def test_a_judgement_on_old_knowledge_text_blocks(self) -> None:
        """蓝图记着当时的知识输入身份：原文之后改了，蓝图待同步，起手停下。"""
        design_kit.install_blueprint(self.root, FEATURE, ACCESS, judgements=FIXTURE_JUDGEMENTS)
        rules = next((self.root / "doc" / "extensions" / "knowledge" / "constraints").glob("*.md"))
        rules.write_text(rules.read_text(encoding="utf-8") + "\n补一句说明。\n", encoding="utf-8")
        code, out = self.skeleton()
        self.assertEqual(1, code, out)
        self.assertIn("原文变了", out)

    def test_an_explicit_not_applicable_section_is_legal(self) -> None:
        """写出来的「不涉及：<依据>」是结论，起手照常——不逼作者补一张空表。"""
        code, out = self.skeleton()
        self.assertEqual(0, code, out)
        self.assertTrue(self.story_path.is_file(), out)


class TestTheSubmitCommandRunsAsWritten(StoryBuildCase):
    """草稿里那条提交命令**原样跑得通**——带上真实的工程根，参数按当前 shell 引用。

    只断言命令里有 `chapter` 的话，两种错法都看不见：少了 `--project-root`，
    作者在另一个仓里照抄就落到脚本自己的默认仓；引用规则写错，
    路径里的空格与 `$` 会被 shell 吃掉或展开。
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        # 工程根带空格与 `$`：两样都是 shell 会动手脚的字符
        self.root = Path(self._tmp.name) / "work space $x"
        designed_copy(FIXTURE, FEATURE, self.root)
        self.addCleanup(self._tmp.cleanup)
        self.src = self.root / "doc" / "features" / FEATURE / "AR" / "story-src"
        self.story_path = self.root / "doc" / "features" / FEATURE / "AR" / "story.md"

    def submit_command(self) -> str:
        self.story_path.unlink(missing_ok=True)
        proc = self.run_build("skeleton")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        draft = next(p for p in sorted((self.src / "drafts").glob("*.md"))
                     if "术语" in p.name)
        line = next(l for l in draft.read_text(encoding="utf-8").split("\n")
                    if "提交：" in l)
        return line.split("提交：", 1)[1].rsplit("-->", 1)[0].strip()

    def test_the_rendered_command_lands_the_chapter(self) -> None:
        command = self.submit_command()
        self.assertIn("--project-root", command, "命令没带工程根")
        draft = next(p for p in (self.src / "drafts").glob("*术语*.md"))
        draft.write_text("| 术语 | 在本需求里的意思 |\n|---|---|\n| 受理单编号 | 云侧受理后给的编号 |\n",
                         encoding="utf-8")
        proc = run_in_shell(command, cwd=self.root.parent)
        self.assertEqual(0, proc.returncode, (proc.stdout or "") + (proc.stderr or ""))
        self.assertIn("受理单编号", self.story_path.read_text(encoding="utf-8"))


class TestRequiredStructureIsMinimalButReal(StoryBuildCase):
    """必要结构：**位置、最低凭据、条件**三样都按合同判，围栏里的样例不算。

    退掉固定标题与固定张数之后，还要拦得住三种形态：凭据散成一列（「编号」一列的
    验收表）、表在章内错位（交付物表挂到回退设计下面）、总览图挂在某个局部小节里。
    这三样上一版都是零问题——判据只认「章里有一张表」「章里有一张图」。
    """

    def setUp(self) -> None:
        super().setUp()
        self.init_audit()

    def set_chapter(self, title: str, body: str) -> None:
        text = self.story()
        updated, n = re.subn(
            rf"(?ms)^## {re.escape(title)}\n.*?(?=\n## |\Z)",
            f"## {title}\n\n{body.strip()}\n",
            text,
            count=1,
        )
        self.assertEqual(1, n, f"未在 story.md 找到章节「{title}」")
        self.story_path.write_text(updated, encoding="utf-8")

    def test_one_bare_id_column_is_not_acceptance_evidence(self) -> None:
        self.set_chapter("验收", "| 编号 |\n|---|\n| AC-1 |\n")
        out = self.assert_check_names("通过条件")
        self.assertIn("验收", out)

    def test_a_helper_table_before_the_real_one_does_not_hide_it(self) -> None:
        """验收章前面先放一张「编号／说明」对照表、后面才是完整验收表——这一章是齐的。

        只认第一张同主语的表，合法产物就被拦在「缺通过条件」上，而作者改哪一张都不对。
        """
        self.set_chapter("验收",
                         "| 编号 | 说明 |\n|---|---|\n| AC-1 | 提交成功 |\n\n"
                         "### 提交与回执\n\n"
                         "| 编号 | 场景与前置 | 可观察的通过条件 | 主责 |\n|---|---|---|---|\n"
                         "| AC-1 | 已登录 | 界面显示受理单编号 | 端侧 |\n")
        code, out = self.check_output()
        self.assertEqual(0, code, out)

    def test_columns_split_across_two_tables_still_fail(self) -> None:
        """凭据散在两张表里要读者自己拼，那不是凭据——不跨表拼列。"""
        self.set_chapter("验收",
                         "| 编号 | 说明 |\n|---|---|\n| AC-1 | 提交成功 |\n\n"
                         "| 场景 | 可观察的通过条件 |\n|---|---|\n| 提交成功 | 显示受理单编号 |\n")
        self.assert_check_names("通过条件")

    def test_renamed_columns_in_one_table_pass(self) -> None:
        """列名按本需求换说法、加列都合法——判的是这几件事在不在同一张表里。"""
        self.set_chapter("验收",
                         "| 原始编号 | 场景与前置 | 怎么算通过 | 主责 |\n|---|---|---|---|\n"
                         "| AC-1 | 提交成功 | 界面显示受理单编号 | 端侧 |\n")
        code, out = self.check_output()
        self.assertEqual(0, code, out)

    def test_the_delivery_table_must_sit_in_its_own_section(self) -> None:
        """交付物那张表挂在回退设计下面：读者在「交付物」一节里什么也没看到。"""
        self.set_chapter("交付与上线",
                         "### 回退设计\n\n关掉提交入口，已受理的申请照常走完。\n\n"
                         "| 交付物 | 给谁 | 做什么用 | 什么时候要 |\n|---|---|---|---|\n"
                         "| 提交说明 | 评审人 | 过目 | 提交前 |\n\n"
                         "### 交付物\n\n随版本发布。\n")
        out = self.assert_check_names("交付物")
        self.assertIn("缺一张表", out)

    def test_a_fenced_example_does_not_substitute_for_the_real_section(self) -> None:
        """围栏里的标题与表是被引用的样例：贴一段示例不该满足本章的必要结构。"""
        self.set_chapter("交付与上线",
                         "```markdown\n### 交付物\n\n"
                         "| 交付物 | 给谁 | 做什么用 | 什么时候要 |\n|---|---|---|---|\n```\n")
        self.assert_check_names("缺「交付物」这一节")

    def test_a_chapter_without_any_diagram_fails(self) -> None:
        """这一章要一张图：一张都没有才是缺。"""
        self.set_chapter("业务流程",
                         "提交之后等回执。\n\n### 回执到达前的等待\n\n界面停在等待态。\n")
        self.assert_check_names("没有图")

    def test_an_overview_inside_its_own_section_is_legal(self) -> None:
        """总览放在一个总览小节里也行——按位置推断它是不是总览，会拦住合法产物。

        它讲没讲清整条业务、局部图接不接得回总览，归语义审查；机器只认这一章真有图。
        """
        self.set_chapter("业务流程",
                         "### 总览\n\n整条业务这样走：\n\n"
                         "```mermaid\nflowchart TD\n  提交 --> 等待 --> 已回执\n  等待 --> 超时未提交\n```\n\n"
                         "### 回执到达前的等待\n\n界面停在等待态。\n")
        code, out = self.check_output()
        self.assertEqual(0, code, out)

    def test_a_diagram_before_the_first_subsection_passes(self) -> None:
        self.set_chapter("业务流程",
                         "整条业务这样走：\n\n"
                         "```mermaid\nflowchart TD\n  提交 --> 等待 --> 已回执\n  等待 --> 超时未提交\n```\n\n"
                         "### 回执到达前的等待\n\n界面停在等待态。\n")
        code, out = self.check_output()
        self.assertEqual(0, code, out)

    def test_a_plain_code_fence_is_not_a_diagram(self) -> None:
        """普通示例代码不算图：算它的话，贴一段数据就能顶掉这一章该画的那张。"""
        self.set_chapter("业务流程",
                         '提交之后等回执。\n\n```json\n{"state": "waiting"}\n```\n')
        self.assert_check_names("没有图")

    def test_sections_named_by_business_are_not_reported_missing(self) -> None:
        """分工、交接、回退这些是**内容目标**：按标题名判会把用业务名起的标题说成缺了。

        金样里讲清了三方分工与权威来源的那一节，却因为标题不叫「参与方与分工」被报缺失。
        讲清没讲清读的是内容，由读者问题、章级维度与独立语义审查判；机器只定位它真要
        定位的那几处（给表定范围的小节与附录五节）。
        """
        self.set_chapter("范围",
                         "### 本单与补卡单怎么分\n\n本单只做提交与回执展示；"
                         "补卡由兄弟单承接，受理单编号由本单生成、它只读。\n")
        self.set_chapter("业务方案",
                         "### 三方各自做什么\n\n"
                         "| 参与方 | 输入 | 输出 | 责任 | 失败影响 |\n|---|---|---|---|---|\n"
                         "| 钱包端 | 用户提交 | 受理请求 | 入口与展示 | 用户看不到回执 |\n")
        code, out = self.check_output()
        self.assertEqual(0, code, f"按标题名判把业务名起的标题说成缺了：{out}")




class TheTitleCarriesTheName(StoryBuildCase):
    """AC24：归档件大标题是「编号 需求名」——只有编号，读者在需求系统外认不出是哪件事。"""

    def test_a_title_with_only_the_id_is_named(self) -> None:
        self.init_audit()
        first = self.story().split("\n", 1)[0]
        self.rewrite_story(first, f"# {FEATURE}")
        self.assertIn("没有需求名", self.assert_check_names("只有需求编号、没有需求名"))


class TheProjectionRefreshesAfterRegistration(Step8Case):
    """AC22：登记之后附录的真源（蓝图）改了，`project` 直接重投附录机器区，不必 reopen。"""

    def test_project_runs_on_a_registered_story(self) -> None:
        ensure_flow_state(self.root, FEATURE, self.src)
        flow = self.src / "story-flow.json"
        data = json.loads(flow.read_text(encoding="utf-8"))
        data["status"] = "story_written"
        flow.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        proc = self.run_build("project")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("重投", proc.stdout)
class TestMaterialListMatchesTheManifest(Step8Case):
    """材料表的来源与材料索引的 `origins` 对得上：漏行、重复原件、集合外的东西各被点名。

    集合由索引派生，不由作者表定义——漏写一行不能让那份原件从核对里消失。材料经真实导入命令进来。
    采用的版本对不对、贡献真不真，归独立审查，这里不判。
    """

    PRD = "../RR/prd.md"
    LISTED = f"| 甲需求 PRD [prd.md]({PRD}) | [prd.md]({PRD}) | 提交回执的业务诉求与状态取值。 |"
    DOCX = REPO_ROOT / "test" / "cases" / "auto-topup" / "supplements" / "交通卡自动充值.docx"

    def setUp(self) -> None:
        super().setUp()
        self.round_now()
        self.init_audit()

    def test_the_listed_material_passes(self) -> None:
        _, out = self.check_output()
        self.assertNotIn("少了来源", out)
        self.assertNotIn("不在本轮来源集合里", out)

    def test_a_missing_material_is_named(self) -> None:
        """漏一份等于那份材料没人知道——读者据这一节把材料找出来。"""
        self.rewrite_story(self.LISTED, f"| 甲需求 PRD [prd.md]({self.PRD}) "
                                        "| [别的](story-src/story-template.md) | 状态取值 |")
        out = self.assert_check_names("少了来源 RR/prd.md")
        self.assertIn("是本轮生成件", out)

    def test_an_intermediate_product_is_named(self) -> None:
        """本轮自己生成的记录不是来源，进了清单就把它变成倾倒区。"""
        self.rewrite_story(self.LISTED, self.LISTED
                           + "\n| 落点账 [写作设计](story-src/story-template.md) | [写作设计](story-src/story-template.md) | 本轮记录 |")
        out = self.assert_check_names("是本轮生成件")
        self.assertIn("story-src/story-template.md", out)

    def test_without_a_manifest_the_check_says_it_did_not_run(self) -> None:
        (self.src / "materials.json").unlink()
        _, out = self.check_output()
        self.assertIn("来源覆盖未核", out)

    def test_one_wrong_row_is_reported_once(self) -> None:
        """同一行只报一次——同一件事报两遍，读的人以为是两个问题。"""
        self.rewrite_story(self.LISTED, self.LISTED
                           + "\n| 本轮的判断 [依据](story-src/story-template.md) "
                           "| [依据](story-src/story-template.md) | 判断 |")
        _, out = self.check_output()
        hits = [line for line in out.splitlines() if "story-src/story-template.md" in line and "是本轮生成件" in line]
        self.assertEqual(1, len(hits), "同一行被报了不止一次：%s" % hits)
        self.assertIn("是本轮生成件", hits[0])

    def register_an_image(self) -> str:
        """导入一张界面图，返回它相对需求目录的路径。"""
        version = self.import_now({"入口原型.png": b"PNGDATA1"}, {"入口原型.png": "UX"})["入口原型.png"]
        return version["original"]["path"]

    def test_an_image_does_not_belong_in_this_section(self) -> None:
        """图不进材料表：图的去向（引了没有、不引为什么）跟着图的内容走，登记在图片说明里。"""
        rel = self.register_an_image()
        self.rewrite_story(self.LISTED, self.LISTED
                           + f"\n| 界面图 [prd.md]({self.PRD}) | ![image1](../" + rel + ") | 参考 |")
        out = self.assert_check_names("图不进这张表")
        self.assertIn(rel, out)

    def test_an_image_on_disk_does_not_make_this_section_incomplete(self) -> None:
        """盘上有图不等于这一节少了一份材料——图压根不在这个集合里。"""
        self.register_an_image()
        _, out = self.check_output()
        self.assertNotIn("少了来源", out, out[:500])

    def test_an_image_only_original_is_required_and_lists_itself(self) -> None:
        """只取图的原件是来源（R03）：漏写报漏源；材料列与来源列都链原件自己是正例，图不逐张成行。"""
        version = self.import_now({"产品原稿.docx": self.DOCX.read_bytes()}, {"产品原稿.docx": "IMAGES"})["产品原稿.docx"]
        rel = "inbox/产品原稿.docx"
        self.assert_check_names(f"少了来源 {rel}")
        link = f"[产品原稿.docx](../{rel})"
        self.rewrite_story(self.LISTED, self.LISTED
                           + f"\n| 产品原稿 {link} | {link}（v1，摘要 {version['original']['sha256'][:8]}）"
                           " | 只采用设置页的界面图；正文以产品需求单为准，不采用 |")
        _, out = self.check_output()
        self.assertNotIn("少了来源", out, out[:500])
        self.assertNotIn("不是来源列那几份原件的阅读稿", out, out[:500])

    def test_a_docx_original_is_required_and_read_through_its_converted_text(self) -> None:
        """docx 原件导入后是来源：漏写点名，材料列写它的转换正文，来源列写原件。"""
        self.import_now({"补充说明.docx": self.DOCX.read_bytes()}, {"补充说明.docx": "AR"})
        # 本地补录的开发需求材料：原件留在收件箱，转换正文并进当前阅读稿 AR/story-src/upstream.md
        original, readable = "inbox/补充说明.docx", "AR/story-src/upstream.md"
        out = self.assert_check_names(f"少了来源 {original}")
        self.assertIn(readable, out)
        self.rewrite_story(self.LISTED, self.LISTED
                           + f"\n| 补充说明 [upstream.md](../{readable}) | [补充说明.docx](../{original}) | 补充的签约规则 |")
        _, out = self.check_output()
        for word in ("少了来源", "不是来源列那几份原件的阅读稿", "点不开"):
            self.assertNotIn(word, out, out[:800])

    def test_a_path_with_a_space_is_written_in_angle_brackets(self) -> None:
        """带空格的原件名照常是一份来源，链接用尖括号写。"""
        self.import_now({"2-补充 说明.md": "# 补充\n".encode("utf-8")}, {"2-补充 说明.md": "AR"})
        self.rewrite_story(self.LISTED, self.LISTED
                           + "\n| 补充 [说明](story-src/upstream.md) | [2-补充 说明.md](<../inbox/2-补充 说明.md>) | 补充 |")
        _, out = self.check_output()
        for word in ("少了来源", "材料清单」第", "解析不了", "点不开"):
            self.assertNotIn(word, out, out[:800])

    def test_an_original_written_in_two_rows_is_named(self) -> None:
        self.rewrite_story(self.LISTED, f"| 甲需求 PRD [prd.md]({self.PRD}) | [prd.md]({self.PRD}) | 一 |\n"
                                        f"| 总体 [prd.md]({self.PRD}) | [prd.md]({self.PRD}) | 二 |")
        self.assert_check_names("写在了 2 行")

    def test_a_pending_original_cannot_be_listed_instead_of_imported(self) -> None:
        """还在来源收件箱里的件不能拿作者表的一行代替导入。"""
        self.put_inbox({"新料.md": "# 原件\n".encode("utf-8")}, {"新料.md": "RR"})
        self.round_now()
        self.rewrite_story(self.LISTED, self.LISTED + f"\n| 新料 [prd.md]({self.PRD}) | [新料.md](../inbox/新料.md) | 补充 |")
        self.assert_check_names("还在收件箱、没导入")

    def test_a_link_with_a_bare_space_is_reported_with_its_position(self) -> None:
        self.rewrite_story(self.LISTED, f"| 甲需求 PRD [prd.md]({self.PRD}) | [prd](../RR/p rd.md) | 状态取值 |")
        out = self.assert_check_names("链接写法解析不了")
        self.assertIn("行", out)

    def test_the_material_column_points_at_the_readable_copy(self) -> None:
        self.rewrite_story(self.LISTED, f"| 甲需求 PRD [design.md](design.md) | [prd.md]({self.PRD}) | 状态取值 |")
        self.assert_check_names("不是来源列那几份原件的阅读稿")


class TheCommandLineIsCheckedFirst(SkeletonPreflightCase):
    """帮助与参数错误在任何动作之前处理：帮助退出 0，错误退出 1，两者都不写盘、不跑命令。"""
    #: 命令行入口本身的见证：走真实进程（conftest「进程内宿主」）
    REAL_CLI = True

    SECRET = "tok-should-not-print"

    def setUp(self) -> None:
        super().setUp()
        self.story_path.unlink(missing_ok=True)

    def run_build(self, *args: str) -> tuple[int, str]:
        proc = subprocess.run(["node", str(BUILD), *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=60, cwd=str(self.root))
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

    def common(self) -> list[str]:
        return ["--feature", FEATURE, "--project-root", str(self.root)]

    def test_help_answers_without_acting(self) -> None:
        before = self.files_now()
        for argv in (["--help"], ["skeleton", "--help"], ["chapter", *self.common(), "-h"]):
            with self.subTest(argv=argv[:2]):
                code, out = self.run_build(*argv)
                self.assertEqual(0, code, out)
                self.assertIn("用法", out)
        code, out = self.run_build("chapter", "--help")
        self.assertIn("--chapter <章 ID 或章名>  必需", out)
        self.assertIn("--from <文件>", out)
        self.assertNotIn("--omit", out)
        self.assert_wrote_nothing(before)

    def test_bad_usage_stops_before_anything_runs(self) -> None:
        before = self.files_now()
        cases = {
            "不认识的选项 --form": ["skeleton", *self.common(), "--form", "x.md"],
            "不认识的选项 --omit": ["chapter", *self.common(), "--chapter", "02-terms", "--omit"],
            "不认识的选项 --delvier": ["check", *self.common(), "--delvier"],
            "--from 后面缺值": ["chapter", *self.common(), "--chapter", "背景", "--from"],
            "--from 后面缺值（": ["chapter", *self.common(), "--from", "--chapter", "背景"],
            "--feature 给了两次": ["check", *self.common(), "--feature", FEATURE],
            "--deliver 不用于 review": ["review", *self.common(), "--deliver"],
            "缺 --from": ["chapter", *self.common(), "--chapter", "背景"],
            "不认识的命令": ["chek", *self.common()],
        }
        for expected, argv in cases.items():
            with self.subTest(expected=expected):
                code, out = self.run_build(*argv)
                self.assertEqual(1, code, out)
                self.assertIn(expected, out)
                self.assertIn("--help", out, "没给用法入口")
                self.assertNotIn("[story-build check]", out, "拼错了参数却照样跑了检查")
        self.assert_wrote_nothing(before)

    def test_a_bare_title_is_flagged_where_it_starts(self) -> None:
        """本地单的大标题只有编号：起手当场说补哪里，check 的报错也说同一处，不必登记撞一次才知道。"""
        code, out = self.run_build("skeleton", *self.common())
        self.assertEqual(0, code, out)
        self.assertEqual(f"# {FEATURE}", self.story_path.read_text(encoding="utf-8").split("\n", 1)[0])
        self.assertIn("大标题只有需求编号", out)
        self.assertIn("AR/story.md 第 1 行", out)
        code, out = self.run_build("check", *self.common())
        self.assertIn("只有需求编号、没有需求名", out)
        self.assertIn("第 1 行", out)
        text = self.story_path.read_text(encoding="utf-8")
        self.story_path.write_text(text.replace(f"# {FEATURE}\n", f"# {FEATURE} 甲需求\n", 1), encoding="utf-8")
        _, out = self.run_build("skeleton", *self.common())
        self.assertNotIn("大标题只有需求编号", out, "补上名称之后还在提示")

    def test_inherited_names_are_not_commands(self) -> None:
        """表是无原型字典：`constructor` 一类名字不是命令，不会落进任何命令分支。"""
        review = self.feature_root() / "AR" / "review.md"
        review_before = review.read_bytes() if review.exists() else None
        before = self.files_now()
        for name in ("constructor", "toString", "__proto__", "hasOwnProperty"):
            with self.subTest(name=name):
                code, out = self.run_build(name, *self.common())
                self.assertEqual(1, code, out)
                self.assertIn("不认识的命令", out)
                self.assertNotIn("[story-build build]", out, "落进了渲染")
                self.assertNotIn("本地阅读", out, "动作开始了：视图被切换过")
                code, out = self.run_build(name, "--help")
                self.assertEqual(0, code, out)
                self.assertIn("命令:", out, "帮助应回到顶层命令清单")
        code, out = self.run_build("check", *self.common(), "--constructor")
        self.assertIn("不认识的选项 --constructor", out)
        self.assert_wrote_nothing(before)
        self.assertEqual(review_before, review.read_bytes() if review.exists() else None)

    def test_values_are_not_echoed(self) -> None:
        for argv in (["archive", *self.common(), "--mcp-token", self.SECRET, "--bogus"],
                     ["archive", *self.common(), self.SECRET]):
            with self.subTest(argv=argv[-1]):
                code, out = self.run_build(*argv)
                self.assertEqual(1, code, out)
                self.assertNotIn(self.SECRET, out)

    def test_a_value_that_starts_with_dashes_uses_the_explicit_form(self) -> None:
        code, out = self.run_build("chapter", *self.common(), "--chapter", "背景", "--from=--背景.md")
        self.assertNotIn("后面缺值", out)
        self.assertNotIn("不认识的选项", out)
        self.assertIn("--背景.md", out, "显式写法的值没有原样交给命令")


class TheMachineZoneStandsApart(StoryBuildCase):
    """附录机器区的首尾标记与正文、与两侧作者文字各隔一个空行（B4）。

    空行是生成器铺的格式，不是内容：盘上是紧贴的旧形态照样认作没人改过，重投后换成分隔形态、
    再投多少次字节都不变；区里真正的内容（行、内部空行）改了照旧报出来。
    """

    DESIGN = ZONE_DESIGN

    def setUp(self) -> None:
        super().setUp()
        self.init_audit()
        code, out = self.check_output()
        self.assertEqual(0, code, "夹具起点本该是干净的：" + out)

    def project(self) -> None:
        proc = self.run_build("project")
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)

    def put(self, lines: list[str]) -> None:
        self.story_path.write_bytes("\n".join(lines).encode("utf-8"))

    def test_an_old_tight_zone_is_not_an_edit_and_reprojects_apart_then_stays(self) -> None:
        apart = self.story().split("\n")
        # 旧形态：标记内侧不留空行
        tight = list(apart)
        for a, b in reversed(zone_bounds(apart)):
            if not tight[b - 1].strip():
                del tight[b - 1]
            if not tight[a + 1].strip():
                del tight[a + 1]
        self.put(tight)
        before = self.story()
        old = before.split("\n")
        bounds = zone_bounds(old)
        self.assertTrue(bounds)
        self.assertTrue(all(old[a + 1].strip() for a, _ in bounds), "旧形态没造出来")
        code, out = self.check_output()
        self.assertEqual(0, code, "紧贴的旧形态被当成了改动：" + out)
        bodies = [[l for l in old[a + 1:b] if l.strip()] for a, b in bounds]
        self.project()
        first = self.story_path.read_bytes()
        lines = self.story().split("\n")
        for (a, b), body in zip(zone_bounds(lines), bodies):
            with self.subTest(zone=lines[a][:40]):
                self.assertEqual(("", ""), (lines[a + 1], lines[b - 1]), "标记内侧没有分隔空行")
                self.assertFalse(lines[a - 1].strip(), "开始标记紧贴上面的内容")
                self.assertTrue(b + 1 == len(lines) or not lines[b + 1].strip(), "结束标记紧贴下面的内容")
                self.assertEqual(body, [l for l in lines[a + 1:b] if l.strip()], "重投改了区里的内容")
        # 作者区原有的空行不动；生成器只在缺空行处补一行，不叠出新的连续空行
        self.assertLessEqual(self.story().count("\n\n\n"), before.count("\n\n\n"), "分隔空行叠成了两行")
        for _ in range(2):
            self.project()
            self.assertEqual(first, self.story_path.read_bytes(), "重投又改了 story")
        code, out = self.check_output()
        self.assertEqual(0, code, out)

    def test_boundary_blank_lines_are_format_but_a_line_is_content(self) -> None:
        self.project()
        canon = self.story_path.read_bytes()
        lines = self.story().split("\n")
        a, b = zone_bounds(lines, ZONE_BEGIN + CONFIG_ZONE + " ")[0]
        tight = lines[:a + 1] + lines[a + 2:b - 1] + ["", "  ", ""] + lines[b:]
        self.put(tight)
        code, out = self.check_output()
        self.assertEqual(0, code, "首尾空行的多少被当成了改动：" + out)
        self.project()
        self.assertEqual(canon, self.story_path.read_bytes(), "首尾空行没回到分隔形态")
        target = next(i for i in range(a + 1, b) if "默认关闭" in lines[i])
        lines[target] = "默认打开，改成了别的说法。"
        self.put(lines)
        before = self.story_path.read_bytes()
        proc = self.run_build("project")
        self.assertEqual(1, proc.returncode, "区里的一行被改了却没报")
        self.assertIn("手改过", proc.stdout + proc.stderr)
        self.assertEqual(before, self.story_path.read_bytes(), "发现手改还是写了盘")

    def test_the_authors_words_touching_a_zone_get_one_blank_line(self) -> None:
        lines = self.story().split("\n")
        a, b = zone_bounds(lines)[-1]
        above, below = "这一节的取舍见业务方案章。", "上面这张表只列本单新增。"
        while not lines[a - 1].strip():
            del lines[a - 1]
            a, b = a - 1, b - 1
        self.put(lines[:a] + [above] + lines[a:b + 1] + [below] + lines[b + 1:])
        self.project()
        text = self.story()
        self.assertIn(above + "\n\n" + ZONE_BEGIN, text, "作者文字与开始标记之间没有空行")
        self.assertIn(ZONE_END + "\n\n" + below, text, "结束标记与作者文字之间没有空行")
        first = self.story_path.read_bytes()
        self.project()
        self.assertEqual(first, self.story_path.read_bytes())


class TheSkeletonListsEveryIndependentGap(SkeletonPreflightCase):
    """互不依赖的缺口一次报全；依赖缺口的判据不跑、明说没判；补齐后照常起手。"""

    def setUp(self) -> None:
        super().setUp()
        self.story_path.unlink(missing_ok=True)

    def test_two_independent_gaps_come_in_one_run(self) -> None:
        """收件箱里有没导入的件、设计来源又不成立：两件互不依赖，一次报全，补好之后照常起手。"""
        self.put_inbox({"后到的稿.md": "# 后到的稿\n".encode("utf-8")}, {"后到的稿.md": "AR"})
        self.round_now()
        projection = (self.root / "doc" / "features" / design_kit.blueprint_of(self.root, FEATURE)
                      / "blueprint" / "component-blueprint.review.md")
        projection.unlink()
        before = self.files_now()
        code, out = self.skeleton()
        self.assertEqual(1, code, out)
        self.assertIn("后到的稿.md", out)
        self.assertIn("导入", out, "待导入的件没给恢复入口")
        self.assertIn("评审投影", out, "第二个独立缺口要等补完第一个才报")
        self.assertNotIn("本地阅读图没有恢复", out, "还没有 story 却报阅读图恢复失败")
        self.assert_wrote_nothing(before)
        (self.feature_root() / "inbox" / "后到的稿.md").unlink()
        (self.feature_root() / "inbox" / ".classify.json").write_text("{}", encoding="utf-8")
        self.round_now()
        design_kit.install_blueprint(self.root, FEATURE, ACCESS, judgements=FIXTURE_JUDGEMENTS)
        code, out = self.skeleton()
        self.assertEqual(0, code, out)
        self.assertTrue(self.story_path.is_file(), out)

    def test_without_a_flow_contract_the_material_baseline_is_not_judged(self) -> None:
        (self.src / "story-flow.json").unlink()
        before = self.files_now()
        code, out = self.skeleton()
        self.assertEqual(1, code, out)
        self.assertIn("story-flow.json：不存在", out)
        self.assertIn("材料清单与本轮基准是否一致", out)
        self.assertNotIn("digest 与 story-flow.json", out, "没有流程契约却拿基准比了清单")
        self.assert_wrote_nothing(before)


class UpstreamDiagramsAreCarriedWhereTheDesignSays(StoryBuildCase):
    """上游图讲的关系由写作设计登记的小节承接：正文、表、图都可以；登记全、位置定得到、有正文才过。"""

    UPSTREAM_FIGURES = ("\n\n## 9. 补充流程\n\n### 9.1 提交\n\n```mermaid\ngraph TD\nA[提交] --> B[受理]\n```\n\n"
                        "### 9.2 回执\n\n```mermaid\ngraph TD\nC[回执] --> D[展示]\n```\n")

    def build_fixture(self, fixture: Path) -> None:
        """夹具加一份带两张图的系统设计，经真实导入命令导成材料版本。导入写下取得时刻，所以整轮只导一次（共享），
        各例按同一份导入结果准备设计。"""
        shutil.copytree(FIXTURE, fixture)
        inbox = fixture / "doc" / "features" / FEATURE / "inbox"
        (inbox / "SR").mkdir(parents=True)
        (inbox / "SR" / "design.md").write_text("# 甲需求 系统设计" + self.UPSTREAM_FIGURES, encoding="utf-8")
        (inbox / ".classify.json").write_text(json.dumps({"SR/design.md": "SR"}), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(IMPORT), "--feature", FEATURE, "--project-root", str(fixture)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        assert proc.returncode == 0, proc.stdout + proc.stderr

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        key = shared_state.digest(FIXTURE, *shared_state.COMMON, Path(__file__), self.UPSTREAM_FIGURES)
        fixture = shared_state.shared_tree("upstream-sr", key, self.build_fixture)
        index = json.loads((fixture / "doc" / "features" / FEATURE / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        origin = next(o for o in index["origins"] if o["class"] == "SR")
        sr, sr_reading = origin["path"], origin["readable_paths"][0]
        self.root = Path(self._tmp.name) / "work"
        designed_copy(fixture, FEATURE, self.root)
        self.src = self.root / "doc" / "features" / FEATURE / "AR" / "story-src"
        self.story_path = self.root / "doc" / "features" / FEATURE / "AR" / "story.md"
        self.init_audit()
        row = "| 开发需求 [design.md](design.md) |"
        self.rewrite_story(row, f"| 系统设计 [design.md](../{sr_reading}) | [design.md](../{sr}) | 补充流程的提交与回执两张图。 |\n" + row)
        self.plan = self.src / "story-template.md"

    def design(self, text: str) -> None:
        self.plan.write_text(text, encoding="utf-8")

    def test_an_unmapped_diagram_does_not_block_the_check(self) -> None:
        """作者没为上游图指定承接位置：全篇检查不因此报缺口，选了的位置照常核。"""
        _, out = self.check_output()
        self.assertNotIn("没有登记 SR §9", out)
        self.design(with_carry(self.plan.read_text(encoding="utf-8"), ["SR §9.7 #1"]))
        self.assert_check_names("「承接上游图：SR §9.7 #1」不是当前上游里的图")

    def test_prose_and_tables_can_carry_the_relation(self) -> None:
        """业务流程章只有正文、没有下游 Mermaid：登记在这一章即合法。"""
        self.design(with_carry(self.plan.read_text(encoding="utf-8"), ["SR §9.1 #1", "SR §9.2 #1"]))
        code, out = self.check_output()
        self.assertEqual(0, code, out)

    def test_a_place_that_is_not_in_the_story_is_named(self) -> None:
        plan = self.plan.read_text(encoding="utf-8").replace("### 05-flow\n", "### 05-flow\n#### 回执展示\n- 答：回执到了用户看到什么\n", 1)
        self.design(with_carry(plan, ["SR §9.1 #1", "SR §9.2 #1"], section="回执展示"))
        out = self.assert_check_names("由「业务流程 > 回执展示」承接")
        self.assertIn("找不到「回执展示」", out)

    def test_same_named_sections_are_not_guessed(self) -> None:
        plan = self.plan.read_text(encoding="utf-8").replace("### 05-flow\n", "### 05-flow\n#### 甲\n- 答：x\n", 1)
        self.design(with_carry(plan, ["SR §9.1 #1", "SR §9.2 #1"], section="甲"))
        self.rewrite_story("## 功能说明", "### 甲\n\n第一处。\n\n### 甲\n\n第二处。\n\n## 功能说明")
        self.assertIn("「甲」有 2 处同名", self.assert_check_names("承接"))

    def test_the_chapter_input_carries_the_original_diagram(self) -> None:
        """写到承接它的那一章时，NEXT 下面给出原图全文、原件位置与要落的小节；同一张只给一次。"""
        plan = with_carry(self.plan.read_text(encoding="utf-8"), ["SR §9.1 #1", "SR §9.2 #1"])
        last = "- 承接上游图：SR §9.2 #1\n"
        self.design(plan.replace(last, last + "#### 甲\n- 答：x\n- 承接上游图：SR §9.1 #1\n", 1))
        mark = json.loads((DEV_EXT / "base" / "skills/story/contracts/story-chapters.json").read_text(encoding="utf-8"))["pending_mark"]
        text = self.story()
        head, rest = text.split("## 业务流程\n", 1)
        body, tail = rest.split("\n## ", 1)
        self.story_path.write_text(f"{head}## 业务流程\n\n<!-- {mark}：业务流程 -->\n\n## {tail}", encoding="utf-8")
        out = self.run_build("skeleton").stdout
        self.assertIn("NEXT: 写「业务流程」", out)
        self.assertIn("本章登记承接的上游图", out)
        self.assertIn("A[提交] --> B[受理]", out)
        self.assertEqual(1, out.count("- SR §9.1 #1（"), "同一张图给了两遍")


class S05EmptyAppendixProjectionCannotBeBypassed(StoryBuildCase):
    """S05 AC04：附录机器投影节为空时，不能靠无序列表或裸「不涉及。」前缀绕过结构检查。"""

    DESIGN = {"details": [
        '  - id: detail-flag\n    kind: configuration\n    title: "示例开关"\n    body: |\n      默认关闭。\n    evidence_refs:\n      - view:logical/node:wallet-balance\n'
    ]}

    def setUp(self) -> None:
        super().setUp()
        self.init_audit()

    def test_s18_pending_prose_with_real_gap_passes_and_reaches_independent_reader(self) -> None:
        """S18 R5：退出「不涉及：」口令豁免；裸列表/裸「不涉及。」仍拦；真实蓝图 gap 的待决正文通过结构检查并进入独立读者任务。"""
        base = self.story()
        needle = "### 埋点\n\n不涉及：本需求不新增埋点。\n"
        self.assertIn(needle, base)
        # 1) 裸列表与裸「不涉及。」仍被拦
        for bad in ("- 待定\n", "不涉及。\n"):
            with self.subTest(bad=bad.strip()):
                self.story_path.write_text(base.replace(needle, f"### 埋点\n\n{bad}", 1), encoding="utf-8")
                code, out = self.check_output()
                self.assertEqual(1, code, out)
                self.assertIn("附录·埋点", out)
                self.assertIn("不能用空节、列表或裸「不涉及」前缀顶替", out)

        # 2) 在蓝图写入真实 discovery.gaps 并按待决正文表达（无「不涉及：」口令）→ project→check→review prepare 全通且独审收到 gap
        import yaml as _yaml  # noqa: PLC0415
        bp_path = self.root / "doc" / "features" / FEATURE / "blueprint" / "component-blueprint.yaml"
        bp_data = _yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        bp_data.setdefault("discovery", {})["gaps"] = [{
            "gap_id": "metrics-settlement-owner",
            "status": "open",
            "owner": "analytics-team",
            "needed_by": "component-closure",
            "unlock_condition": "外部月报结算归属待运营确认，本端当前无新增上报点位",
            "provenance": bp_data["provenance"],
        }]
        bp_path.write_text(_yaml.safe_dump(bp_data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        # 同步评审投影使蓝图来源成立（草稿含 open gap 时原生 check 退出码可能非 0，但会照常写出评审投影）
        subprocess.run(
            ["npx", "ts-node", "scripts/check-component-blueprint.ts", "--blueprint", FEATURE,
             "--project-root", str(self.root), "--write-review", "--json"],
            cwd=str(self.root / "framework" / "harness"), capture_output=True, text=True,
            encoding="utf-8", check=False, shell=(sys.platform == "win32"),
        )
        pending_prose = "当前埋点待定（见蓝图 gap:metrics-settlement-owner）：外部月报结算归属待运营确认，其余已定主链路义务仍有效。\n"
        self.story_path.write_text(base.replace(needle, f"### 埋点\n\n{pending_prose}", 1), encoding="utf-8")
        proj = self.run_build("project")
        self.assertEqual(0, proj.returncode, proj.stdout + proj.stderr)
        code, out = self.check_output()
        self.assertEqual(0, code, out)
        for rel_cfg in ("skills/story/contracts/story-chapters.json", "rules/story-reader-rules.yaml"):
            dst = self.root / "doc" / "extensions" / "devops" / "base" / rel_cfg
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(DEV_EXT / "base" / rel_cfg, dst)
        prep = subprocess.run(
            ["node", str(BUILD), "review", "--action", "prepare", "--reader", "task", "--feature", FEATURE, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
        task_text = (self.src / "review" / "task.md").read_text(encoding="utf-8")
        self.assertIn("gap:metrics-settlement-owner", task_text)
        self.assertIn("外部月报结算归属待运营确认", task_text)
        self.assertIn("本端观察什么、谁能结算、哪些部分尚未定", task_text)
        self.assertIn("无机器投影时结构检查不签适用性", task_text)

    def test_s17_adopted_v1_passes_while_unadopted_v2_and_edited_mutable_rr_fail(self) -> None:
        """S17 R3：按原生采用版本严格核对固定稿——采用 v1 通过，未采用另版 v2（不同字节）与被改写的可变 RR 均被拒绝。"""
        fdir = self.root / "doc" / "features" / FEATURE
        manifest_path = self.src / "materials.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        rr_alias = next(r for r in manifest["files"] if r["path"] == "RR/prd.md" and "reference" in r)
        frozen_v1 = rr_alias["reference"]["path"]
        frozen_bytes = (fdir / frozen_v1).read_bytes()

        # 1) 基线 skeleton 展示本轮采用固定稿 v1
        sk_out = self.run_build("skeleton").stdout
        self.assertIn("本轮采用固定稿", sk_out)
        self.assertIn(Path(frozen_v1).name, sk_out)

        # 构造同源未采用的 v2（不同字节）写入盘面与 materials.json（bare hex sha256，与 materials.json 同口径）
        v2_rel = ".backups/local/RR/prd-另一份-v2.md"
        (fdir / v2_rel).parent.mkdir(parents=True, exist_ok=True)
        v2_bytes = "# 未采用的产品需求 v2\n\n与采用版不同的正文。\n".encode("utf-8")
        (fdir / v2_rel).write_bytes(v2_bytes)
        v2_sha = __import__("hashlib").sha256(v2_bytes).hexdigest()
        rr_src = next(s for s in manifest["sources"] if s.get("class") == "RR")
        rr_src["versions"].append({
            "version": 2, "dir": ".backups/local/RR",
            "original": {"path": v2_rel, "sha256": v2_sha},
            "readable": {"path": v2_rel, "sha256": v2_sha},
        })
        manifest["files"].append({
            "path": v2_rel, "source_id": rr_src["source_id"], "version": 2,
            "kind": rr_src["kind"], "role": "text", "sha256": v2_sha, "dir": ".backups/local/RR",
        })
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        # 校验 originRows 只标注采用 v1 为固定稿，不把未采用 v2 列入固定稿
        src_mod = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "sources.mjs").resolve().as_uri()
        orig_proc = subprocess.run(
            ["node", "--input-type=module", "-e",
             f"import {{ originRows }} from {json.dumps(src_mod)}; "
             f"console.log(originRows({{ projectRoot: {json.dumps(str(self.root))}, featureRoot: {json.dumps(str(fdir))}, srcDir: {json.dumps(str(self.src))}, args: {{ feature: {json.dumps(FEATURE)} }} }}).join('\\n'));"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        self.assertIn(Path(frozen_v1).name, orig_proc.stdout)
        self.assertNotIn(Path(v2_rel).name, orig_proc.stdout)

        # 2) 材料列指向采用 v1 → check 通过
        base = self.story()
        self.assertIn("[prd.md](../RR/prd.md)", base)
        self.story_path.write_text(
            base.replace("[prd.md](../RR/prd.md)", f"[{Path(frozen_v1).name}](../{frozen_v1})", 1),
            encoding="utf-8",
        )
        code, out = self.check_output()
        self.assertEqual(0, code, out)

        # 3) 材料列冒充未采用 v2（不同字节）→ check 必须失败
        self.story_path.write_text(
            base.replace("[prd.md](../RR/prd.md)", f"[{Path(v2_rel).name}](../{v2_rel})", 1),
            encoding="utf-8",
        )
        code_v2, out_v2 = self.check_output()
        self.assertEqual(1, code_v2, out_v2)
        self.assertIn("不是来源列那几份原件的阅读稿", out_v2)

        # 4) 修改可变阅读稿 RR/prd.md 后，链到可变 RR/prd.md 被拒，链回冻结采用稿 v1 照常通过且字节不变
        (fdir / "RR" / "prd.md").write_text("# 被修改后的可变阅读稿\n\n临时草稿改动。\n", encoding="utf-8")
        self.story_path.write_text(base, encoding="utf-8")
        code_mut, out_mut = self.check_output()
        self.assertEqual(1, code_mut, out_mut)
        self.assertIn("可变别名 RR/prd.md 已漂移", out_mut)

        self.story_path.write_text(
            base.replace("[prd.md](../RR/prd.md)", f"[{Path(frozen_v1).name}](../{frozen_v1})"),
            encoding="utf-8",
        )
        code_fixed, out_fixed = self.check_output()
        self.assertEqual(0, code_fixed, out_fixed)
        self.assertEqual(frozen_bytes, (fdir / frozen_v1).read_bytes())

        # 5) 两种聚合组成：共享同一组件 s1@1，但只有全部组件均属采用集合的聚合稿通过，混入未采用组件 s2@2 的聚合稿被拒绝
        agg_ok = ".backups/local/RR/agg-v1.md"
        agg_bad = ".backups/local/RR/agg-mixed-v2.md"
        agg_ok_bytes = "# 聚合稿 v1\n采用组合。\n".encode("utf-8")
        agg_bad_bytes = "# 聚合稿 v2\n混入未采用组件。\n".encode("utf-8")
        (fdir / agg_ok).write_bytes(agg_ok_bytes)
        (fdir / agg_bad).write_bytes(agg_bad_bytes)
        agg_ok_sha = __import__("hashlib").sha256(agg_ok_bytes).hexdigest()
        agg_bad_sha = __import__("hashlib").sha256(agg_bad_bytes).hexdigest()
        ar_src = next(s for s in manifest["sources"] if s.get("class") == "AR")
        manifest["drafts"] = {
            "RR/prd.md": {
                "versions": [
                    {"version": 1, "current_sha256": agg_ok_sha, "components": [f"{rr_src['source_id']}@1"],
                     "readable": {"path": agg_ok, "sha256": agg_ok_sha}, "generated_at": "2026-11-27T00:00:00Z"},
                    {"version": 2, "current_sha256": agg_bad_sha, "components": [f"{rr_src['source_id']}@1", f"{ar_src['source_id']}@2"],
                     "readable": {"path": agg_bad, "sha256": agg_bad_sha}, "generated_at": "2026-11-27T00:00:01Z"},
                ]
            }
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        fixed_base = base.replace("[prd.md](../RR/prd.md)", f"[{Path(frozen_v1).name}](../{frozen_v1})")
        self.story_path.write_text(fixed_base.replace(f"[{Path(frozen_v1).name}](../{frozen_v1})", f"[agg-v1.md](../{agg_ok})", 1), encoding="utf-8")
        code_agg_ok, out_agg_ok = self.check_output()
        self.assertEqual(0, code_agg_ok, out_agg_ok)
        self.story_path.write_text(fixed_base.replace(f"[{Path(frozen_v1).name}](../{frozen_v1})", f"[agg-mixed-v2.md](../{agg_bad})", 1), encoding="utf-8")
        code_agg_bad, out_agg_bad = self.check_output()
        self.assertEqual(1, code_agg_bad, out_agg_bad)
        self.assertIn("不是来源列那几份原件的阅读稿", out_agg_bad)

    def test_s25_composite_draft_requires_all_components_on_the_same_row_and_s21_appendix_guards(self) -> None:
        """S25：合成稿须在本行来源列列齐全部登记组件，移走任一组件移到别行即指出缺件；相邻仅共享一组件的合成稿被拒。
        S21 R5：附录拒绝有序列表占位、HTML 注释与裸「不涉及：」；phases/design.md 含三条出处指导。"""
        import hashlib, json
        design_md = (DEV_EXT / "base" / "skills" / "story" / "phases" / "design.md").read_text(encoding="utf-8")
        for needle in ("已定义务", "部分待决或外部归属", "确实无关"):
            self.assertIn(needle, design_md)

        fdir = self.root / "doc" / "features" / FEATURE
        manifest_path = self.src / "materials.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        rr_src = next(s for s in manifest["sources"] if s.get("class") == "RR")
        ar_src = next(s for s in manifest["sources"] if s.get("class") == "AR")
        rr_orig = rr_src["versions"][0]["original"]["path"]
        ar_orig = ar_src["versions"][0]["original"]["path"]

        agg_both = ".backups/local/RR/agg-both-v1.md"
        agg_adj = ".backups/local/RR/agg-adj-v1.md"
        (fdir / agg_both).parent.mkdir(parents=True, exist_ok=True)
        both_bytes = "# 合成稿（RR+AR）\n双源合成正文。\n".encode("utf-8")
        adj_bytes = "# 相邻合成稿（RR+SR）\n仅共享 RR。\n".encode("utf-8")
        (fdir / agg_both).write_bytes(both_bytes)
        (fdir / agg_adj).write_bytes(adj_bytes)
        both_sha = hashlib.sha256(both_bytes).hexdigest()
        adj_sha = hashlib.sha256(adj_bytes).hexdigest()
        manifest["drafts"] = {
            "RR/prd.md": {"versions": [
                {"version": 1, "current_sha256": both_sha, "components": [f"{rr_src['source_id']}@1", f"{ar_src['source_id']}@1"],
                 "readable": {"path": agg_both, "sha256": both_sha}, "generated_at": "2026-11-27T00:00:00Z"},
                {"version": 2, "current_sha256": adj_sha, "components": [f"{rr_src['source_id']}@1", "local:other-sr@1"],
                 "readable": {"path": agg_adj, "sha256": adj_sha}, "generated_at": "2026-11-27T00:00:01Z"},
            ]}
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        base = self.story_path.read_text(encoding="utf-8")
        # 替换材料清单表：1) 同行列齐 RR + AR → 通过
        sec_head = "### 材料清单"
        prefix, _, rest = base.partition(sec_head)
        def with_table(rows_md: str) -> str:
            return f"{prefix}{sec_head}\n\n| 材料 | 来源 | 贡献 |\n|---|---|---|\n{rows_md}\n"

        ar_read = ar_src["versions"][0]["readable"]["path"]
        self.story_path.write_text(with_table(
            f"| 合成需求 [agg-both-v1.md](../{agg_both}) | [rr](../{rr_orig})、[ar](../{ar_orig}) | 双源合成采用 |"
        ), encoding="utf-8")
        c_ok, o_ok = self.check_output()
        self.assertEqual(0, c_ok, o_ok)

        # 2) 把 AR 移到别行，第一行仅列 RR → 失败并指出缺 AR@1
        self.story_path.write_text(with_table(
            f"| 合成需求 [agg-both-v1.md](../{agg_both}) | [rr](../{rr_orig}) | 漏写 AR |\n"
            f"| 开发需求 [ar](../{ar_read}) | [ar](../{ar_orig}) | 单独成行 |"
        ), encoding="utf-8")
        c_miss, o_miss = self.check_output()
        self.assertEqual(1, c_miss, o_miss)
        self.assertIn(f"{ar_src['source_id']}@1", o_miss)

        # 3) 仅共享 RR 的相邻合成稿 → 失败并指出缺 local:other-sr@1
        self.story_path.write_text(with_table(
            f"| 相邻合成 [agg-adj-v1.md](../{agg_adj}) | [rr](../{rr_orig})、[ar](../{ar_orig}) | 共享单组件 |"
        ), encoding="utf-8")
        c_adj, o_adj = self.check_output()
        self.assertEqual(1, c_adj, o_adj)
        self.assertIn("local:other-sr@1", o_adj)

        # 3b) S27 & S34：字节完全相同的相邻合成稿（v1=[RR,AR]，最新 v3=[RR,other-sr]）
        # 旧固定稿 v1 通过；新固定稿 v3 与当前聚合稿 RR/prd.md 同判失败（均按注册表当前版本核组件，不再靠旧版同 SHA 放行）
        agg_same_bytes = ".backups/local/RR/agg-same-bytes-v3.md"
        (fdir / agg_same_bytes).write_bytes(both_bytes)
        (fdir / "RR" / "prd.md").write_bytes(both_bytes)
        manifest["drafts"]["RR/prd.md"]["versions"].append(
            {"version": 3, "current_sha256": both_sha, "components": [f"{rr_src['source_id']}@1", "local:other-sr@1"],
             "readable": {"path": agg_same_bytes, "sha256": both_sha}, "generated_at": "2026-11-27T00:00:02Z"}
        )
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        # 旧固定稿 v1 仍通过
        self.story_path.write_text(with_table(
            f"| 合成需求 [agg-both-v1.md](../{agg_both}) | [rr](../{rr_orig})、[ar](../{ar_orig}) | 固定旧版组件完整 |"
        ), encoding="utf-8")
        c_v1, o_v1 = self.check_output()
        self.assertEqual(0, c_v1, o_v1)
        # 新固定稿 v3 失败并指出缺 local:other-sr@1
        self.story_path.write_text(with_table(
            f"| 等字节异组合成 [agg-same-bytes-v3.md](../{agg_same_bytes}) | [rr](../{rr_orig})、[ar](../{ar_orig}) | 字节相同但组件不同 |"
        ), encoding="utf-8")
        c_eq, o_eq = self.check_output()
        self.assertEqual(1, c_eq, o_eq)
        self.assertIn("local:other-sr@1", o_eq)
        # 当前聚合稿 RR/prd.md 与最新注册版 v3 同判失败并指出缺 local:other-sr@1
        self.story_path.write_text(with_table(
            f"| 当前合成需求 [prd.md](../RR/prd.md) | [rr](../{rr_orig})、[ar](../{ar_orig}) | 当前聚合稿须按最新版核组件 |"
        ), encoding="utf-8")
        c_cur_bad, o_cur_bad = self.check_output()
        self.assertEqual(1, c_cur_bad, o_cur_bad)
        self.assertIn("local:other-sr@1", o_cur_bad)
        # S07 R6：最新注册版 v4 组件与本行齐全时，单独给浮动当前导航 RR/prd.md 必须报缺固定入口，加上 v4 固定链接后通过
        agg_v4 = ".backups/local/RR/agg-latest-ok-v4.md"
        (fdir / agg_v4).write_bytes(both_bytes)
        manifest["drafts"]["RR/prd.md"]["versions"].append(
            {"version": 4, "current_sha256": both_sha, "components": [f"{rr_src['source_id']}@1", f"{ar_src['source_id']}@1"],
             "readable": {"path": agg_v4, "sha256": both_sha}, "generated_at": "2026-11-27T00:00:03Z"}
        )
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        c_cur_no_fixed, o_cur_no_fixed = self.check_output()
        self.assertEqual(1, c_cur_no_fixed, o_cur_no_fixed)
        self.assertIn("缺少可直达的固定阅读件入口", o_cur_no_fixed)
        self.assertIn("agg-latest-ok-v4.md", o_cur_no_fixed)
        # 加上当前行对应的 v4 固定链接（并列附注当前导航）后通过
        self.story_path.write_text(with_table(
            f"| 当前合成需求 [agg-latest-ok-v4.md](../{agg_v4})（当前导航：[prd.md](../RR/prd.md)） | [rr](../{rr_orig})、[ar](../{ar_orig}) | 固定入口并列当前导航 |"
        ), encoding="utf-8")
        c_cur_ok, o_cur_ok = self.check_output()
        self.assertEqual(0, c_cur_ok, o_cur_ok)
        # 改动当前稿 RR/prd.md 后，仅链固定 v1 的旧终稿仍可通过且打开的仍是 v1 字节
        (fdir / "RR" / "prd.md").write_text("# 新版合成稿 v5\n当前导航已切换。\n", encoding="utf-8")
        self.story_path.write_text(with_table(
            f"| 合成需求 [agg-both-v1.md](../{agg_both}) | [rr](../{rr_orig})、[ar](../{ar_orig}) | 切换新版后固定 v1 仍可读 |"
        ), encoding="utf-8")
        c_v1_after, o_v1_after = self.check_output()
        self.assertEqual(0, c_v1_after, o_v1_after)
        self.assertEqual(both_bytes, (fdir / agg_both).read_bytes())

        # 4) S21 R5 & S27：空壳占位（有序列表、HTML 注释、裸「不涉及：」）全被拦截；同文写成有序/无序列表的真实业务待决说明须放行
        self.story_path.write_text(with_table(
            f"| 合成需求 [agg-both-v1.md](../{agg_both}) | [rr](../{rr_orig})、[ar](../{ar_orig}) | 双源合成采用 |"
        ), encoding="utf-8")
        valid_story = self.story_path.read_text(encoding="utf-8")
        for label, bad_body in (("ordered_placeholder", "1. 待定"), ("html_comment", "<!-- todo -->"), ("bare_colon", "不涉及：")):
            with self.subTest(shell=label):
                mutated = __import__("re").sub(
                    r"(### 埋点\n\n)([\s\S]*?)(?=\n### )",
                    rf"\g<1>{bad_body}\n",
                    valid_story,
                    count=1,
                )
                if mutated != valid_story:
                    self.story_path.write_text(mutated, encoding="utf-8")
                    rc_shell, out_shell = self.check_output()
                    self.assertEqual(1, rc_shell, (label, out_shell))
        for label, good_body in (
            ("unordered_substantive", "- 核验结算单由运营负责；待供应商确认结算周期，未确认前仅展示本端受理状态。"),
            ("ordered_substantive", "1. 核验结算单由运营负责；待供应商确认结算周期，未确认前仅展示本端受理状态。"),
            ("paragraph_substantive", "核验结算单由运营负责；待供应商确认结算周期，未确认前仅展示本端受理状态。"),
        ):
            with self.subTest(substantive=label):
                mutated = __import__("re").sub(
                    r"(### 埋点\n\n)([\s\S]*?)(?=\n### )",
                    rf"\g<1>{good_body}\n",
                    valid_story,
                    count=1,
                )
                if mutated != valid_story:
                    self.story_path.write_text(mutated, encoding="utf-8")
                    rc_good, out_good = self.check_output()
                    self.assertEqual(0, rc_good, (label, out_good))

    def test_s07_r5_preserved_draft_and_appendix_deliver_guidance_without_mutating_bytes(self) -> None:
        """S07/S43：保留人工草稿零改字节并送达本节指引、真实失效地址告警与附录材料分组；v1/v10 合法文本不误判过期，提交后剥离维护注释。"""
        import hashlib
        self.assertEqual(0, self.run_build("skeleton").returncode)
        plan_path = self.src / "story-template.md"
        plan_text = plan_path.read_text(encoding="utf-8").replace(
            "### 01-background\n",
            "### 01-background\n#### 现状与变化\n"
            "- 依据：协议 v1 与兼容方案 v10 及无效地址 `interface:NonExistent.missing`\n"
            "- 待核：核对最新答复口径\n",
            1,
        )
        plan_path.write_text(plan_text, encoding="utf-8")
        bg_draft = self.src / "drafts" / "01-背景.md"
        app_draft = self.src / "drafts" / "10-附录.md"
        bg_content = (
            "## 背景\n\n### 现状与变化\n\n"
            "<!-- story-draft:guide 骨架：历史指引文本 -->\n\n"
            "用户当前需要手动操作，改后由系统自动处理并在本端可见结果。\n"
        )
        bg_draft.write_text(bg_content, encoding="utf-8")
        app_content = (
            "## 附录\n\n### 技术契约\n\n#### 端云接口\n\n业务提交接口。\n\n"
            "#### 数据存储\n\n本地状态缓存。\n\n#### 配置项\n\n### 规约\n\n本需求不涉及外部域规约。\n\n"
            "### 埋点\n\n### 材料清单\n\n| 材料 | 来源 | 贡献 |\n|---|---|---|\n"
            "| [prd.md](../RR/prd.md) | [prd.md](../RR/prd.md) | 规则 |\n"
        )
        app_draft.write_text(app_content, encoding="utf-8")
        bg_sha = hashlib.sha256(bg_draft.read_bytes()).hexdigest()
        app_sha = hashlib.sha256(app_draft.read_bytes()).hexdigest()

        # R1：真实登记人答 A1 → 替换为 A2，核 skeleton 与 chapter 均定位到最新人答 A2 及采用原件
        import json, sys
        flow_py = BUILD.parent / "story_flow.py"
        def run_flow(*args: str) -> dict:
            r = subprocess.run(
                [sys.executable, str(flow_py), *args, "--feature", FEATURE, "--project-root", str(self.root)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
            self.assertEqual(0, r.returncode, r.stdout + r.stderr)
            return json.loads(r.stdout)

        def record_answer(item_id: str, question: str, reply: str) -> str:
            qf = self.root / f"{item_id}.json"
            qf.write_text(json.dumps({"items": [{
                "item_id": item_id, "question": question, "options": [reply, "其他"],
                "recommend": reply, "reason": "阻断当前写作口径",
                "source_ref": f"doc/features/{FEATURE}/AR/story.md",
            }]}, ensure_ascii=False), encoding="utf-8")
            built = run_flow("status", "--questions-file", str(qf))
            run_flow("decide", "--ask", built["ask"]["ask_id"], "--item", item_id, "--reply", reply)
            mat = run_flow("status", "--materials")
            files = mat["required_answers"]["exported"]["files"]
            self.assertTrue(files, mat)
            return f"doc/features/{FEATURE}/{files[-1]['path']}"

        ans_a1 = record_answer("Q1", "口径一如何处理？", "按 A1 执行")
        out_a1 = self.run_build("skeleton").stdout or ""
        self.assertIn(ans_a1, out_a1, out_a1)
        self.assertIn("采用原件 ", out_a1, out_a1)

        ans_a2 = record_answer("Q2", "口径二如何收口？", "按 A2 修订")
        self.assertNotEqual(ans_a1, ans_a2)

        out = self.run_build("skeleton").stdout or ""
        self.assertEqual(bg_sha, hashlib.sha256(bg_draft.read_bytes()).hexdigest(), "保留草稿字节被改动")
        self.assertEqual(app_sha, hashlib.sha256(app_draft.read_bytes()).hexdigest(), "保留附录草稿字节被改动")
        self.assertIn("草稿当前指引：AR/story-src/drafts/01-背景.md（原稿只读未改）", out)
        self.assertIn(ans_a2, out, out)
        self.assertNotIn(ans_a1, out, out)
        self.assertIn("采用原件 ", out, out)
        self.assertIn("interface:NonExistent.missing", out)
        self.assertNotIn("不在本轮采用集合内", out, "S43 不得再按 v1/v10 字面版本名误判过期")
        self.assertNotIn("旧提示与当前骨架不一致", out, "S43 退出逐节反解析旧 GUIDE_MARK 差分")
        self.assertIn("草稿当前指引：AR/story-src/drafts/10-附录.md（原稿只读未改）", out)
        self.assertIn("当前附录材料分组（对照修订材料清单）：", out)

        # 留出下一章待写标记，核 chapter 提交后给下一章作者的接续输出同样带本轮依据头（定位 A2 与采用原件）
        contract_json = json.loads((BUILD.parent.parent.parent / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))
        pending_mark = contract_json["pending_mark"]
        ch2_title = contract_json["chapters"][1]["title"]
        story_now = self.story_path.read_text(encoding="utf-8")
        self.story_path.write_text(
            story_now.replace(f"## {ch2_title}\n", f"## {ch2_title}\n\n<!-- {pending_mark}：{ch2_title} -->\n", 1),
            encoding="utf-8",
        )
        # 作者修改后通过 chapter 提交：交付正文剥离 story-draft:guide，且下一章接续头同样定位到 A2 与采用原件
        r_ch = subprocess.run(
            ["node", str(BUILD), "chapter", "--chapter", "01-background", "--from", str(bg_draft),
             "--feature", FEATURE, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        self.assertEqual(0, r_ch.returncode, r_ch.stdout + r_ch.stderr)
        self.assertNotIn("story-draft:guide", self.story_path.read_text(encoding="utf-8"))
        self.assertIn("本轮依据：", r_ch.stdout, r_ch.stdout)
        self.assertIn(ans_a2, r_ch.stdout, r_ch.stdout)
        self.assertNotIn(ans_a1, r_ch.stdout, r_ch.stdout)
        self.assertIn("采用原件 ", r_ch.stdout, r_ch.stdout)

    def test_s09_selective_svg_restoration_preserves_mixed_view_and_discloses_invalid(self) -> None:
        """S09：两张均有有效 SVG 的图，一张显示 SVG、一张保留 Mermaid；正式命令后只恢复原 SVG 图，失效图保持 Mermaid 并披露。"""
        import json
        fdir = self.root / "doc" / "features" / FEATURE
        view = lambda *a: subprocess.run(
            ["node", str(BUILD), "view", *a, "--feature", FEATURE, "--project-root", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
        story = self.story()
        # 在业务流程章放两张正式图
        two_figs = (
            "```mermaid\nflowchart TD\n  A[开始] --> B[步骤一]\n```\n\n"
            "第二张局部流程：\n\n"
            "```mermaid\nflowchart TD\n  C[分支] --> D[结束]\n```\n"
        )
        self.story_path.write_text(
            __import__("re").sub(r"```mermaid[\s\S]*?```", two_figs, story, count=1),
            encoding="utf-8",
        )
        prep = view("--mode", "prepare")
        self.assertEqual(0, prep.returncode, prep.stdout + prep.stderr)
        st = json.loads(view("--mode", "status").stdout)
        fids = [f["id"] for f in st.get("figures", [])]
        self.assertGreaterEqual(len(fids), 2, st)
        fig_a, fig_b = fids[0], fids[1]

        for fid in (fig_a, fig_b):
            svg_path = fdir / "AR" / "figures" / f"{fid}.svg"
            svg_path.parent.mkdir(parents=True, exist_ok=True)
            svg_path.write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><text x="10" y="50">{fid}</text></svg>\n',
                encoding="utf-8",
            )
            rr = view("--mode", "review-request", "--id", fid)
            self.assertEqual(0, rr.returncode, rr.stdout + rr.stderr)
            req = json.loads((self.src / "figures" / f"{fid}.reading" / "request.json").read_text(encoding="utf-8"))
            report = {
                "request_id": req["request_id"], "executor": "isolated-test-reader",
                "checks": [
                    {"id": "semantic_fidelity", "verdict": "PASS", "evidence": "与图源语义一致"},
                    {"id": "reading_quality", "verdict": "PASS", "evidence": "增强排版更清晰"},
                ],
                "blocking_findings": [], "advisories": [], "unreviewed": [],
            }
            (self.src / "figures" / f"{fid}.reading" / "report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        # 仅切 fig_a 为 SVG，fig_b 保持 Mermaid
        sw = view("--mode", "svg", "--id", fig_a)
        self.assertEqual(0, sw.returncode, sw.stdout + sw.stderr)
        st_before = json.loads(view("--mode", "status").stdout)
        self.assertEqual([fig_a], st_before["active_svg_ids"])
        # 正式命令（check）后只恢复 fig_a，fig_b 保持 Mermaid
        chk = self.run_build("check")
        self.assertIn(f"![{fig_a}](figures/{fig_a}.svg)", self.story())
        self.assertNotIn(f"![{fig_b}](figures/{fig_b}.svg)", self.story())
        st_after = json.loads(view("--mode", "status").stdout)
        self.assertEqual([fig_a], st_after["active_svg_ids"], chk.stderr)
        # 使 fig_a 的 SVG 凭据失效后重跑 check：仅 fig_a 保持 Mermaid 并披露
        (fdir / "AR" / "figures" / f"{fig_a}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><text x="10" y="50">changed</text></svg>\n',
            encoding="utf-8",
        )
        chk2 = self.run_build("check")
        self.assertIn(fig_a, chk2.stderr)
        st_invalid = json.loads(view("--mode", "status").stdout)
        self.assertEqual([], st_invalid["active_svg_ids"])


class S17R3PerVersionSourceOriginalTests(StoryBuildCase):
    """S17 R3：附录来源列逐版本按真实原件路径与摘要校验，不把最新版原件路径推断成已列齐旧采用组件。"""

    def test_s17_r3_composite_v1_rejects_v2_only_source_links_and_detects_byte_drift_or_missing(self) -> None:
        import hashlib
        fdir = self.root / "doc" / "features" / FEATURE
        manifest_path = self.src / "materials.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        # 保留蓝图真实采用的 v1 原件，为两份来源各追加可打开的 v2 最新原件；挂一份由两份 v1 组成的固定合成阅读稿
        rr_src = next(s for s in manifest["sources"] if s.get("class") == "RR")
        ar_src = next(s for s in manifest["sources"] if s.get("class") == "AR")
        s1_v1_rel = rr_src["versions"][0]["original"]["path"]
        s2_v1_rel = ar_src["versions"][0]["original"]["path"]
        s1_v1_bytes = (fdir / s1_v1_rel).read_bytes()
        s1_v2_rel, s2_v2_rel = ".backups/local/RR/s1-v2.md", ".backups/local/AR/s2-v2.md"
        agg_v1_rel = ".backups/local/RR/composite-v1.md"
        new_blobs = {
            s1_v2_rel: "# S1 v2 最新原件\n".encode("utf-8"),
            s2_v2_rel: "# S2 v2 最新原件\n".encode("utf-8"),
            agg_v1_rel: "# 合成阅读稿 v1（来自两份蓝图采用的 v1 原件）\n".encode("utf-8"),
        }
        shas = {}
        for rel, data in new_blobs.items():
            p = fdir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            shas[rel] = hashlib.sha256(data).hexdigest()

        rr_src["versions"].append({
            "version": 2, "dir": ".backups/local/RR/v2",
            "original": {"path": s1_v2_rel, "sha256": shas[s1_v2_rel]},
            "readable": {"path": s1_v2_rel, "sha256": shas[s1_v2_rel]},
        })
        ar_src["versions"].append({
            "version": 2, "dir": ".backups/local/AR/v2",
            "original": {"path": s2_v2_rel, "sha256": shas[s2_v2_rel]},
            "readable": {"path": s2_v2_rel, "sha256": shas[s2_v2_rel]},
        })
        for o in manifest["origins"]:
            if o.get("source_id") == rr_src["source_id"]:
                o.update(path=s1_v2_rel, sha256=shas[s1_v2_rel], version=2, readable_paths=[agg_v1_rel])
            elif o.get("source_id") == ar_src["source_id"]:
                o.update(path=s2_v2_rel, sha256=shas[s2_v2_rel], version=2, readable_paths=[agg_v1_rel])
        manifest["drafts"] = {
            "RR/prd.md": {"versions": [{
                "version": 1, "current_sha256": shas[agg_v1_rel], "generated_at": "2099-01-01T00:00:00+00:00",
                "readable": {"path": agg_v1_rel, "sha256": shas[agg_v1_rel]},
                "components": [f"{rr_src['source_id']}@1", f"{ar_src['source_id']}@1"],
            }]}
        }
        manifest["files"].extend([
            {"path": rel, "role": "text", "sha256": sha} for rel, sha in shas.items()
        ])
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        # 用真实 story-build check（经由 materialListProblems）与 originRows 直查四路分流
        src_mod = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "sources.mjs").resolve().as_uri()
        def run_origin_rows() -> list[str]:
            script = (
                f"import {{ originRows }} from {json.dumps(src_mod)};"
                f"const ctx = {{ projectRoot: {json.dumps(str(self.root))}, featureRoot: {json.dumps(str(fdir))}, "
                f"srcDir: {json.dumps(str(self.src))}, storyPath: {json.dumps(str(self.story_path))}, "
                f"args: {{ feature: {json.dumps(FEATURE)} }} }};"
                f"console.log(JSON.stringify(originRows(ctx)));"
            )
            p = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
            return json.loads(p.stdout)

        def run_check(story_md: str) -> tuple[int, str]:
            self.story_path.write_text(story_md, encoding="utf-8")
            return self.check_output()

        base_story = self.story()
        def story_with_row(mat_cell: str, src_cell: str) -> str:
            lines = base_story.splitlines()
            out, in_tbl, replaced = [], False, False
            for ln in lines:
                if "| 材料 |" in ln and "| 来源 |" in ln:
                    in_tbl = True
                    out.append(ln)
                    continue
                if in_tbl and ln.startswith("|---"):
                    out.append(ln)
                    continue
                if in_tbl and ln.startswith("|"):
                    if not replaced:
                        out.append(f"| {mat_cell} | {src_cell} | 采用两份 v1 合成阅读稿 |")
                        replaced = True
                    continue
                if in_tbl and not ln.startswith("|"):
                    in_tbl = False
                out.append(ln)
            return "\n".join(out) + "\n"

        # 1) 来源列只链 v2 最新原件、材料列链 v1 固定合成稿 → 必须失败并指出缺少 v1 组件
        code_v2, out_v2 = run_check(story_with_row(
            f"[composite-v1.md](../{agg_v1_rel})",
            f"[s1-v2.md](../{s1_v2_rel})、[s2-v2.md](../{s2_v2_rel})",
        ))
        self.assertEqual(1, code_v2, out_v2)
        self.assertIn("缺少", out_v2)
        self.assertIn("@1", out_v2)

        # 2) 来源列正确直达两份 v1 固定原件 → 通过且 originRows 输出 v1 固定原件路径
        code_v1, out_v1 = run_check(story_with_row(
            f"[composite-v1.md](../{agg_v1_rel})",
            f"[{Path(s1_v1_rel).name}](../{s1_v1_rel})、[{Path(s2_v1_rel).name}](../{s2_v1_rel})",
        ))
        self.assertEqual(0, code_v1, out_v1)
        orig_rows = "\n".join(run_origin_rows())
        self.assertIn(s1_v1_rel, orig_rows)
        self.assertIn(s2_v1_rel, orig_rows)

        # 3) 修改 v1 源原件字节 → 明确报源原件字节与登记摘要不一致
        (fdir / s1_v1_rel).write_bytes(b"# tampered s1 v1\n")
        code_drift, out_drift = run_check(story_with_row(
            f"[composite-v1.md](../{agg_v1_rel})",
            f"[{Path(s1_v1_rel).name}](../{s1_v1_rel})、[{Path(s2_v1_rel).name}](../{s2_v1_rel})",
        ))
        self.assertEqual(1, code_drift, out_drift)
        self.assertIn("实际字节与登记摘要不一致", out_drift)
        self.assertIn("@1", out_drift)
        (fdir / s1_v1_rel).write_bytes(s1_v1_bytes)

        # 4) 删除 v1 源原件 → 明确报链接点不开
        (fdir / s1_v1_rel).unlink()
        code_miss, out_miss = run_check(story_with_row(
            f"[composite-v1.md](../{agg_v1_rel})",
            f"[{Path(s1_v1_rel).name}](../{s1_v1_rel})、[{Path(s2_v1_rel).name}](../{s2_v1_rel})",
        ))
        self.assertEqual(1, code_miss, out_miss)
        self.assertIn("链接点不开", out_miss)
        self.assertIn(Path(s1_v1_rel).name, out_miss)
        (fdir / s1_v1_rel).write_bytes(s1_v1_bytes)


class S20R3FixedOriginalVsAliasTests(StoryBuildCase):
    """2.0.8 S20 R3：可变直接别名在场不能掩盖固定原件缺失或漂移，materialListProblems 与 story-build check 同判。"""

    def test_s20_r3_direct_alias_does_not_mask_missing_or_drifted_fixed_original(self) -> None:
        import hashlib
        fdir = self.root / "doc" / "features" / FEATURE
        manifest_path = self.src / "materials.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        rr_src = next(s for s in manifest["sources"] if s.get("class") == "RR")
        rr_orig = next(o for o in manifest["origins"] if o.get("source_id") == rr_src["source_id"])
        alias_rel = rr_orig["path"]
        alias_bytes = (fdir / alias_rel).read_bytes()
        alias_sha = hashlib.sha256(alias_bytes).hexdigest()

        # 把版本固定原件指向独立路径 .backups/local/RR/v1-fixed.md，同时保持可变别名 alias_rel 完好
        fixed_rel = ".backups/local/RR/v1-fixed.md"
        (fdir / fixed_rel).parent.mkdir(parents=True, exist_ok=True)
        (fdir / fixed_rel).write_bytes(alias_bytes)
        rr_src["versions"][0]["original"] = {"path": fixed_rel, "sha256": alias_sha}
        rr_orig["sha256"] = alias_sha
        manifest["files"].append({"path": fixed_rel, "role": "text", "sha256": alias_sha})
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

        src_mod = (DEV_EXT / "base" / "skills" / "story" / "scripts" / "core" / "story" / "sources.mjs").resolve().as_uri()
        contract_path = DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json"
        def run_material_list_problems() -> list[str]:
            script = (
                f"import {{ materialListProblems }} from {json.dumps(src_mod)};"
                f"import fs from 'node:fs';"
                f"const storyText = fs.readFileSync({json.dumps(str(self.story_path))}, 'utf8');"
                f"const contract = JSON.parse(fs.readFileSync({json.dumps(str(contract_path))}, 'utf8'));"
                f"const ctx = {{ projectRoot: {json.dumps(str(self.root))}, featureRoot: {json.dumps(str(fdir))}, "
                f"srcDir: {json.dumps(str(self.src))}, storyPath: {json.dumps(str(self.story_path))}, "
                f"contract, args: {{ feature: {json.dumps(FEATURE)} }} }};"
                f"console.log(JSON.stringify(materialListProblems(ctx, storyText).problems));"
            )
            p = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
            return json.loads(p.stdout)

        # 0) 固定原件与别名均完好 → materialListProblems 为空
        self.assertEqual([], run_material_list_problems())

        # 1) 删除固定原件、保持可变别名 RR/prd.md 完好 → materialListProblems 必须直接报错，story-build check 退出 1
        (fdir / fixed_rel).unlink()
        probs_missing = run_material_list_problems()
        self.assertTrue(probs_missing, "固定原件缺失时 materialListProblems 不得被可变别名掩盖为 []")
        self.assertTrue(any(fixed_rel in p and "缺失" in p for p in probs_missing), probs_missing)
        code_m, out_m = self.check_output()
        self.assertEqual(1, code_m, out_m)

        # 2) 固定原件摘要漂移、别名完好 → 报固定原件字节不一致
        (fdir / fixed_rel).write_bytes(b"# fixed drifted\n")
        probs_fdrift = run_material_list_problems()
        self.assertTrue(any(fixed_rel in p and "不一致" in p for p in probs_fdrift), probs_fdrift)
        (fdir / fixed_rel).write_bytes(alias_bytes)

        # 3) 固定原件完好、可变别名漂移 → 报别名漂移并指回固定原件
        (fdir / alias_rel).write_bytes(b"# alias drifted\n")
        probs_adrift = run_material_list_problems()
        self.assertTrue(any(alias_rel in p and "漂移" in p and fixed_rel in p for p in probs_adrift), probs_adrift)
        (fdir / alias_rel).write_bytes(alias_bytes)

        # 4) 固定原件完好并直接链接固定原件（即使删除可变别名）→ 仍合法通过
        orig_story = self.story()
        try:
            self.story_path.write_text(orig_story.replace(f"../{alias_rel}", f"../{fixed_rel}"), encoding="utf-8")
            (fdir / alias_rel).unlink()
            self.assertEqual([], run_material_list_problems())
        finally:
            (fdir / alias_rel).write_bytes(alias_bytes)
            self.story_path.write_text(orig_story, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
