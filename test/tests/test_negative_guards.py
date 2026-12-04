"""反例夹具库：**原来拦得住的坏产物，改完还得拦得住**。

## 这一份为什么存在

上一轮（F8 首版）对判据做的净账是「删 2 条、弱化 4 处、净增 1 条」，而验收只测了
一个方向——「既有良品还过不过」。那是假阳性方向。六处放宽全部通过这一个方向的验收，
于是离线全绿（单测 474、失效形态 73/73、金样零 FAIL、两 case 回灌全绿），
实跑产物却明显变差：图片 3→0 / 4→2，流程图 3→0 / 6→1。

**只有正向夹具的验收，结构上就看不见「漏掉了」。** 这一份补的是另一半：
每一条都是一个**坏产物**，断言 `check` 必须拦住它、而且**点名**是哪一条判据拦的。

## 纪律

- 每条用例的 docstring 第一句写清**它防的是什么坏产物**；
- 断言一律走 `assert_check_names(<该判据的特征串>)`——只断言 `returncode == 1`
  不算数：那证明不了是这条判据拦的，换一条判据误报也能让它绿；
- **当前拦不住的也要写进来**，标 `expectedFailure` 并注明哪一批转正。
  不写＝看不见＝上一轮的老路。
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# 复用 story-build 那一份工作区基座（每个用例一份新副本、跑真脚本、读真产物），
# 不另起一套：基座各写一份，两边就会慢慢长歪。
from test_story_build import (  # noqa: E402
    FEATURE, REPO_ROOT, StoryBuildCase,
)
from ext_workspace import DEV_EXT  # noqa: E402

CONTRACT = (DEV_EXT / "base" / "skills" / "story"
            / "contracts" / "story-chapters.json")


class NegativeCase(StoryBuildCase):
    """反例共用的造坏产物手法。"""

    def feature_root(self) -> Path:
        return self.root / "doc" / "features" / FEATURE

    def append_material(self, text: str) -> None:
        """往材料里加内容——**加在材料侧**，因为来源单元是从材料枚举的。"""
        prd = self.feature_root() / "RR" / "prd.md"
        prd.write_text(prd.read_text(encoding="utf-8") + text, encoding="utf-8")

    def seed_images(self, n: int) -> None:
        self.append_material(
            "\n\n" + "\n\n".join(
                "### 界面 %d\n\n![图 %d 界面示意](assets/ui-%d.png)" % (i, i, i)
                for i in range(1, n + 1)) + "\n")

    def seed_diagrams(self, n: int) -> None:
        self.append_material(
            "\n\n" + "\n\n".join(
                "### 流程 %d\n\n```mermaid\nflowchart TD\n  A%d[提交] --> B%d[回执]\n```" % (i, i, i)
                for i in range(1, n + 1)) + "\n")

    def units_of_kind(self, kind: str) -> list[dict]:
        return [u for u in self.units if u.get("kind") == kind]

    def set_record(self, key: str, **state) -> None:
        """把这条记录改成只有指定的那一态（不传就是三态皆空）。"""
        data = self.audit
        for record in data["records"]:
            if record["key"] == key:
                record.clear()
                record["key"] = key
                record.update(state)
                break
        else:
            self.fail("审计记录里没有 " + key)
        self.write_audit(data)


class RetiredJudgementsDoNotBlock(NegativeCase):
    """读者审查按语义判的内容，check 不按字面拦：发布用语、附录节首不写定位句、人工区里的「下一步：」。"""

    def put_chapter_line(self, line: str) -> None:
        text = self.story()
        head = "## 功能说明\n\n"
        at = text.index(head) + len(head)
        self.story_path.write_text(text[:at] + line + "\n\n" + text[at:], encoding="utf-8")


    def test_an_appendix_section_may_open_with_its_content(self) -> None:
        self.rewrite_story("### 10.4 材料清单\n\n本篇据以写成的材料。\n\n", "### 10.4 材料清单\n\n")
        self.init_audit()
        _, out = self.check_output()
        self.assertNotIn("材料清单」：开头", out)

    def test_c10_maintenance_path_classifier_distinguishes_test_paths(self) -> None:
        """C10：指向维护域 test/ 资产的路径要认出，普通源码或文本中含 test/ 的路径不误伤。"""
        import sys  # noqa: PLC0415
        scripts_dir = str(Path(__file__).resolve().parents[2] / "test" / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from check_failure_modes import maintenance_path_hits  # noqa: PLC0415
        for leak in ("按 test/fixtures/sample/input.md 写", "`test/TEST.md`", "(test/cases/a/case.yaml)"):
            with self.subTest(leak=leak):
                self.assertTrue(maintenance_path_hits(leak), leak)
        for legal in ("Read docs/latest/reference.md before using the API.",
                      "单测放在 entry/src/test/ 下", "contest/rules.md", "写 test/ 目录的说明"):
            with self.subTest(legal=legal):
                self.assertEqual([], maintenance_path_hits(legal), legal)


class DeclaredSourcesMustExist(NegativeCase):
    """声明了却不存在的来源 —— **当前没有任何人拦**。

    `story-chapters.json` 的 `sources` 按来源类声明；材料索引里没有某一类时若静默跳过，
    守恒面缩掉一整类而零信号。

    实跑实证：界面说明没被产出，UX 整类枚举出 0 个单元——上一轮 auto-topup 34 个、car-key 11 个，
    那一轮双双归零，全程没有一条报错。这与 ⓪ 判据的立意一致（它防「枚举之后材料变了」），
    但 ⓪ 管不到「声明的来源压根不在」。

    **本夹具就是这个洞的形状**：夹具的材料索引里没有系统设计这一类来源，而本地单照样能起手。
    """

    @staticmethod
    def declared_sources() -> set[str]:
        import json
        return set(json.loads(CONTRACT.read_text(encoding="utf-8")).get("sources") or {})

    def test_the_hole_is_real(self) -> None:
        """先证明这个洞确实存在：夹具缺了声明的来源类。本地单缺它们不拦、一律记一笔。"""
        import json
        index = json.loads((self.feature_root() / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))
        missing = self.declared_sources() - {s.get("class") for s in index.get("sources", [])}
        self.assertTrue(missing, "夹具变了——它本该缺声明的来源类，这条反例才有对象")

    def test_missing_optional_source_is_visible_but_not_blocking(self) -> None:
        """缺失一律**可见**——根因是零信号，不是没拦。

        夹具本身就缺声明的来源类。可选的（含本地单的产品需求与系统设计）不拦——
        skeleton 起手照走，但每一类缺的都要在输出里各记一笔。
        """
        proc = self.run_build("skeleton")
        self.assertEqual(proc.returncode, 0, "可选来源缺失不该拦：" + proc.stderr)
        out = (proc.stdout or "") + (proc.stderr or "")
        self.assertIn("材料索引里没有这一类来源", out)
        self.assertIn("记一笔：", out)


class LedgersMustAllExist(NegativeCase):
    """台账缺一件都要被点名。

    登记核对只管「登记之后改台账」，管不到登记之前把台账删掉。而删掉是有动力的：
    实跑里台账错到 1000+ 之后被整份删除，删完 check 的报错数确实下去了。

    逐单元系统退场后台账收到一件：写作设计。判据一个字没动，基线跟着走。
    """

    LEDGERS = ("story-template.md",)

    def test_each_missing_ledger_is_named(self) -> None:
        for name in self.LEDGERS:
            with self.subTest(ledger=name):
                self.setUp()
                self.init_audit()
                (self.src / name).unlink(missing_ok=True)
                code, out = self.check_output()
                self.assertNotEqual(code, 0, name + " 缺失居然没拦：" + out)
                self.assertIn(name, out, "拦是拦了，但没点名是哪一件：" + out)
                self.assertIn("报错数随之减少而问题仍在", out, "报错没说删台账为什么不解决问题")



class CheckOutputIsGroupedByJudgement(NegativeCase):
    """报错按判据类分组 —— 放宽项（改的是输出形态，判定一个字节没动）。

    ## 放宽账

    - **它防的是什么**：这一项不是判据，它不防任何坏产物；
    - **误伤面**：分组之后若人只修头几类；
    - **谁来接**：全量列出、零截断、无第二个文件——下面三条各锁一面。

    一次报八十几条平铺下来，翻不到头也看不出错在哪一类，而「报错太多」本身就是
    删台账的动力：删掉一件依据，报错数当场下去一片。
    """

    HEAD_RE = re.compile(r"\[story-build check\] (\d+) 处未通过，分属 (\d+) 类")
    COUNT_RE = re.compile(r"^  \[(.+?)\] (\d+) 处$")
    ITEM_RE = re.compile(r"^  (\d+)\. (.*)$")

    def broken(self) -> str:
        """造一份多类报错的坏产物：大标题掉编号、残留模板占位符、主叙事塞工程标识。

        三类分属三条仍在的判据（①b / ⑫a / ⑩），足以验分组、计数与零截断——
        这条测的是**输出形态**，不是哪几条判据，所以判据换了它照样成立。
        """
        self.init_audit()
        text = self.story()
        first = text.split("\n")[0]
        body = text.replace(first, "# 没有编号的大标题", 1)
        # 再塞两类：残留的模板占位符，以及主叙事里的工程标识
        for line in body.split("\n"):
            if line.startswith("## ") and "附录" not in line:
                body = body.replace(
                    line,
                    line + "\n\n这里留一个 {{待替换的占位}}，还写了 queryLossEligibility。",
                    1)
                break
        self.story_path.write_text(body, encoding="utf-8")
        _, out = self.check_output()
        return out

    def test_the_counts_add_up(self) -> None:
        """每类一行计数，加起来等于总数——分组不许把哪一类漏掉。"""
        out = self.broken()
        head = self.HEAD_RE.search(out)
        self.assertIsNotNone(head, "没有按类分组的总述行：\n" + out[:400])
        total, classes = int(head.group(1)), int(head.group(2))
        counts = [int(m.group(2)) for m in
                  (self.COUNT_RE.match(l) for l in out.splitlines()) if m]
        self.assertEqual(len(counts), classes, "计数行数与类数对不上")
        self.assertEqual(sum(counts), total, "每类计数加起来不等于总数")

    def test_nothing_is_truncated(self) -> None:
        """**零截断**：报了几条就列几条，编号 1..N 一个不少、不重复、按序。

        把明细挪进另一个文件或封顶截断，都要求读者多走一步；人只修看得见的那些。
        """
        out = self.broken()
        total = int(self.HEAD_RE.search(out).group(1))
        nums = [int(m.group(1)) for m in
                (self.ITEM_RE.match(l) for l in out.splitlines()) if m]
        self.assertEqual(nums, list(range(1, total + 1)),
                         "明细编号不是 1..%d 的完整升序" % total)








if __name__ == "__main__":
    unittest.main()
