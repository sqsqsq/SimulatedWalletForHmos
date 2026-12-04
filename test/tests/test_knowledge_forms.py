"""知识的类型 × 形态：`form` 声明与四格校验、按形态的登记单元、plan 送达下篇、机制零知识结构。

加载器按每份知识声明的 `form` 分派解析，只认四个合法格；登记单元随形态走（分面是面名，
上下篇是篇名，条目表是编号）。spec 登记用了上篇的上下篇知识，plan 任务包附上它的下篇全文。
机制只引用协议结构名：知识的名字、面名、节名与角色名一个都不写进 hooks、skills、rules。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_neutral_knowledge as nk  # noqa: E402
from ext_workspace import DEV_ROOT  # noqa: E402

REPO_ROOT = nk.REPO_ROOT
EXT = nk.EXT
FOUR_CELLS = {("facts", "facets"), ("facts", "halves"), ("constraints", "entries"), ("patterns", "halves")}

# 一份机制没见过的方法型事实：节名任意，下篇有一句可辨认的话。
METHOD = """---
name: neutral-method
kind: facts
form: halves
applies_when: 设计出口核对时：怎样一步步核出口
---

# 中性方法

# 上篇 · 设计（读者：spec）

## 甲步

先把出口逐个列出来。

# 下篇 · 落地（读者：plan）

## 乙步

每个出口写一行：出口名、核对人、核对时机。
"""


def load(root: Path) -> tuple[dict | None, str]:
    """按工作区加载激活知识：成功返回解析结果，失败返回错误文本。"""
    proc = nk.node("--input-type=module", "-e",
                   f"const k = await import({nk.as_url(root / 'doc/extensions/devops/base/hooks/shared/knowledge.mjs')});"
                   f"try {{ process.stdout.write(JSON.stringify(k.activeKnowledge({json.dumps(root.as_posix())}))); }}"
                   " catch (e) { process.stdout.write('ERR' + e.message); }")
    if proc.returncode != 0:
        raise AssertionError(proc.stderr)
    return (None, proc.stdout[3:]) if proc.stdout.startswith("ERR") else (json.loads(proc.stdout), "")


class TheShippedKnowledgeFillsTheFourCells(unittest.TestCase):
    """AC01：Demo 知识全部加载通过，每份带 `form`，四格各至少一份。"""

    def test_every_file_declares_a_legal_cell(self) -> None:
        got, err = load(DEV_ROOT)
        self.assertEqual("", err)
        cells = {(kind, x["form"]) for kind in ("facts", "constraints", "patterns") for x in got[kind]}
        self.assertEqual(FOUR_CELLS, cells)


class MethodCase(nk.NeutralKnowledgeCase):
    """中性工作区再加一份上下篇事实。"""

    def setUp(self) -> None:
        super().setUp()
        self.add("facts/neutral-method.md", METHOD)

    def add(self, rel: str, text: str) -> None:
        (self.ext / "devops" / "knowledge" / rel).write_text(text, encoding="utf-8")
        manifest = self.ext / "devops" / "knowledge" / "manifest.yaml"
        body = manifest.read_text(encoding="utf-8")
        manifest.write_text(body.replace("entries:\n", f"entries:\n  - {{path: {rel}, enabled: true}}\n", 1),
                            encoding="utf-8")

    def plan_task(self) -> str:
        proc = self.knowledge_task("plan")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout


class TheFormIsDeclaredAndChecked(MethodCase):
    """AC02：缺 form、值不在集合、组合不合法、声明与正文不符——同一次加载全部点名，含文件与改法。"""

    def test_every_breach_is_named_in_one_load(self) -> None:
        head = "---\nname: {n}\nkind: {k}\n{f}applies_when: 中性\n---\n\n# {n}\n\n"
        halves = "# 上篇 · 设计\n\n## 甲\n\n甲。\n\n# 下篇 · 落地\n\n## 乙\n\n乙。\n"
        files = {
            "facts/no-form.md": head.format(n="no-form", k="facts", f="") + "## 一面\n\n内容。\n",
            "facts/odd-form.md": head.format(n="odd-form", k="facts", f="form: tree\n") + "## 一面\n\n内容。\n",
            "facts/bad-cell.md": head.format(n="bad-cell", k="facts", f="form: entries\n") + "## 一面\n\n内容。\n",
            "facts/facets-halves.md": head.format(n="facets-halves", k="facts", f="form: facets\n") + halves,
            "facts/one-half.md": head.format(n="one-half", k="facts", f="form: halves\n") + "# 上篇 · 设计\n\n## 甲\n\n甲。\n",
            "facts/empty-half.md": head.format(n="empty-half", k="facts", f="form: halves\n")
            + "# 上篇 · 设计\n\n## 甲\n\n甲。\n\n# 下篇 · 落地\n\n只有一段话。\n",
        }
        for rel, text in files.items():
            self.add(rel, text)
        _, err = load(self.root)
        for needle in ("devops/knowledge/facts/no-form.md 的 frontmatter 缺 form",
                       "devops/knowledge/facts/odd-form.md 的 kind: facts 与 form: tree 不是合法组合",
                       "devops/knowledge/facts/bad-cell.md 的 kind: facts 与 form: entries 不是合法组合",
                       "facts 可用的形态：facets / halves",
                       "devops/knowledge/facts/facets-halves.md 声明 form: facets，正文却分了上下篇",
                       "devops/knowledge/facts/one-half.md 声明 form: halves，却缺一级标题 「# 下篇 · …」",
                       "devops/knowledge/facts/empty-half.md 的「下篇」下没有二级标题"):
            with self.subTest(needle=needle):
                self.assertIn(needle, err)


class TheUnitFollowsTheForm(MethodCase):
    """AC03：登记单元按形态；判断引用的单元按形态核。"""

    def test_each_cell_has_its_own_unit(self) -> None:
        got, err = load(self.root)
        self.assertEqual("", err)
        by_name = {x.get("name") or x.get("id"): x for kind in ("facts", "patterns") for x in got[kind]}
        self.assertEqual(["出口登记"], by_name["neutral-facts"]["units"])
        self.assertEqual(["上篇", "下篇"], by_name["neutral-method"]["units"])
        self.assertEqual(["上篇", "下篇"], by_name["neutral-pattern"]["units"])
        domain = next(c for c in got["constraints"] if c["domain"] == "NEU")
        self.assertEqual(["NEU-01", "NEU-02"], domain["units"])

    def test_a_wrong_half_is_named_as_a_half(self) -> None:
        """事实引用上下篇知识的某一篇：篇名按形态核，写错的篇点名。"""
        read = {"fact_id": "f-method", "subject": "method:neutral", "value": {"observation": "出口逐个列出、逐行核对"},
                "provenance": {"source_kind": "knowledge", "source_ref": "doc/extensions/devops/knowledge/facts/neutral-method.md#中篇",
                               "observed_at": "2026-10-30T00:00:00Z", "evidence_strength": "observed", "extraction_method": "read"}}
        self.write_contracts(facts=self.judged() + [read])
        self.assertIn("单元 中篇 不在 devops/knowledge/facts/neutral-method.md 里", self.hook("spec"))


class ThePlanTaskPointsAtTheLowerHalf(MethodCase):
    """AC26 / AC05：plan 的知识任务对本单位用到的上下篇只送前言与下篇，上篇按索引回查；节名怎么改、知识怎么增删，机制文件一个字节不动。"""

    def use_method(self) -> None:
        """契约里写一条引用这份方法的事实：这份知识与本 Feature 相关。"""
        used = {"fact_id": "k-neutral-method", "subject": "knowledge:neutral-method", "value": {"knowledge_kind": "facts", "used": "出口核对"},
                "provenance": {"source_kind": "knowledge", "source_ref": "doc/extensions/devops/knowledge/facts/neutral-method.md",
                               "observed_at": "2026-10-30T00:00:00Z", "evidence_strength": "inferred", "extraction_method": "read_and_apply"}}
        self.write_contracts(facts=[*self.judged(), used])

    def test_the_plan_task_carries_the_lower_half(self) -> None:
        start = self.plan_task()
        self.assertIn("本 Feature 还没有知识判断", start)
        self.assertIn("### neutral-method（knowledge，halves）", start, "还没判断时起步正文没送")
        self.write_contracts()
        judged = self.plan_task()
        self.assertNotIn("### neutral-method（knowledge，halves）", judged, "已有判断但没用到的知识也送了正文")
        self.assertIn("devops/knowledge/facts/neutral-method.md` · neutral-method", judged, "索引里没列这份知识")
        self.use_method()
        block = self.plan_task().split("### neutral-method（knowledge，halves）", 1)[1].split("\n### ", 1)[0]
        self.assertIn("- 下面是：前言与下篇（另一篇按位置读原文）", block)
        self.assertIn("每个出口写一行：出口名、核对人、核对时机。", block)
        self.assertNotIn("先把出口逐个列出来。", block, "上篇也整篇送了")


    def run_hook(self, hook: str, phase: str) -> str:
        proc = nk.node("--input-type=module", "-e",
                       f"const m = (await import({nk.as_url(self.ext / 'devops' / 'base' / 'hooks' / hook)})).default;"
                       f"const out = await m({{ phase: '{phase}', feature: {json.dumps(nk.FEATURE)},"
                       f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                       "process.stdout.write(JSON.stringify(out));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout


def knowledge_words() -> set[str]:
    """从激活知识派生：知识名、面名、节名与角色名。"""
    got, err = load(DEV_ROOT)
    assert not err, err
    words: set[str] = set()
    for kind in ("facts", "constraints", "patterns"):
        for x in got[kind]:
            words.add(x.get("name") or x.get("id"))
            words.update(x.get("roles") or [])
            if x["form"] == "facets":
                words.update(x["units"])
            for half in (x.get("halves") or {}).values():
                for m in re.finditer(r"^##\s+(.+?)\s*$", half, flags=re.M):
                    words.add(re.sub(r"^\d+(\.\d+)*\.?\s*", "", m.group(1).split(" — ")[0]).strip())
    return {w for w in words if w}






if __name__ == "__main__":
    unittest.main()
