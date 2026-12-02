"""知识与机制的协议：知识声明强制力、执行体与探针职责，各道门按同一份协议、同一个粒度执行。

全部用中性知识（机制从没见过的域前缀与模式），机制零改动：
  载入——协议版本与值域不合就点名，一次列全；
  看到——知识任务按文件送原文、单元与「何时读」；
  识别——设计的判断逐条落在相关域的每个条目上；争议、豁免与待定交原生决定或缺口；
  应用——每处落点的 verify 符合规约声明的执行体，契约流式与块式同一读法、resource_keys 按 framework 两层合同；
  传递——review 一处落点一行、结论按列取准确值、未落实按强制力处置；
        coding 探针按「阻断」声明与强制力处置，注释不当代码证据，注释里的在册编号报到行号。
改知识（执行体、强制力、阻断前缀）会改同一份产物的门禁结论——这是「知识驱动机制」的验收。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_neutral_knowledge as nk  # noqa: E402

CONSTRAINT = """---
name: 中性域
kind: constraints
form: entries
applies_when: 需求有新增出口时：出口的标识与字段要求
domain: NEU
---

# 中性域

| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |
|---|---|---|---|---|---|---|
| NEU-01 | 出口要带一个可回查的标识 | 基线 | 有新增出口 | 出口处生成标识 | 模型：核对生成点 | 无 |
| NEU-02 | 重复触发时复用同一个标识 | 红线 | 有重试路径 | 重试复用 | 模型：核对重试分支。实机：重复触发走查 | present_in_method:cachedTrace |
| NEU-03 | 出口字段不写方向词 | 红线 | 有新增出口 | 字段名用中性词 | 模型：检索方向词 | 阻断：absent_regex:\\bleftSide\\b |
| NEU-04 | 出口处记一条耗时 | 建议 | 有新增出口 | 记耗时 | 模型：核对耗时点 | 无 |
"""

FACT = """---
name: neutral-facts
kind: facts
form: facets
applies_when: 设计出口与重试时：本工程已有的出口登记与重试入口
---

# 中性工程画像

## 出口登记

本工程的出口统一登记在中性出口表里。

## 重试入口

重试入口可能在中性调度器里。
"""

#: 一份判全的判断：三条适用并落实，一条不涉及。键里的 `-` 换成 `_` 就是覆写参数名。
JUDGED = {
    "NEU-01": ("applied", "出口生成一次标识"),
    "NEU-02": ("applied", "重试复用标识"),
    "NEU-03": ("applied", "出口字段不用方向词"),
    "NEU-04": ("not_applicable", "本需求的出口不计耗时"),
}

#: 中性域与另一域的规约文件：条目引用写 `<文件>#<编号>`
REF = nk.REF
OTHER = "doc/extensions/devops/knowledge/constraints/neutral-other.md"


def landing(rule: str, text: str, verify: str, source: str = REF, indent: int = 10) -> str:
    pad = " " * indent
    return (f"{pad}- text: {text}\n{pad}  source_ref: {source}#{rule}\n{pad}  verify: {verify}\n")


def contracts(v01: str = "review", v02: str = "ut", *, second02: str = "", head: str = "") -> str:
    """两个方法：emitWithTrace 扛 NEU-01 / NEU-03，reuseTrace 扛 NEU-02；`second02` 给 NEU-02 再加一处落点。"""
    return (head + "interfaces:\n  - class: 中性出口接口\n    file: src/exit.ets\n    methods:\n"
            "      - name: emitWithTrace\n        must:\n"
            + landing("NEU-01", "入口生成标识并透传", v01)
            + landing("NEU-03", "出口字段名不用方向词", "review")
            + (landing("NEU-02", "重试时复用入口生成的标识", second02) if second02 else "")
            + "      - name: reuseTrace\n        must:\n"
            + landing("NEU-02", "重试时复用入口生成的标识", v02))


class ProtocolCase(nk.NeutralKnowledgeCase):
    """中性工作区之上换一份带四种强制力 / 执行体 / 探针组合的中性域，事实带一个未确认的面。"""

    def setUp(self) -> None:
        super().setUp()
        self.put("constraints/neutral-domain.md", CONSTRAINT)
        self.put("facts/neutral-facts.md", FACT)

    def put(self, rel: str, text: str) -> None:
        (self.ext / "devops" / "knowledge" / rel).write_text(text, encoding="utf-8")

    def edit(self, path: Path, old: str, new: str) -> None:
        body = path.read_text(encoding="utf-8")
        self.assertIn(old, body, f"{path.name} 里没有要改的「{old}」")
        path.write_text(body.replace(old, new), encoding="utf-8")

    def edit_knowledge(self, rel: str, old: str, new: str) -> None:
        self.edit(self.ext / "devops" / "knowledge" / rel, old, new)

    def load_error(self) -> str:
        proc = nk.node("--input-type=module", "-e",
                       f"const k = await import({nk.as_url(self.module('knowledge.mjs'))});"
                       f"try {{ k.activeKnowledge({json.dumps(self.root.as_posix())}); }}"
                       " catch (e) { process.stdout.write(e.message); }")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    def hook_result(self, phase: str) -> dict:
        proc = nk.node("--input-type=module", "-e",
                       f"const hook = (await import({nk.as_url(self.ext / 'devops' / 'base' / 'hooks' / phase / 'post_check.mjs')})).default;"
                       f"const out = await hook({{ phase: '{phase}', feature: {json.dumps(nk.FEATURE)},"
                       f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                       "process.stdout.write(JSON.stringify(out));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout or "{}")

    def hook(self, phase: str) -> str:
        """门禁报的问题（阻断消息）；不阻断的信息见 `fragments`。"""
        return self.hook_result(phase).get("message") or ""

    def fragments(self, result: dict) -> str:
        """门禁交给审查提示的片段：告警与未执行判据。"""
        return "\n".join(result.get("promptFragments") or [])

    def judged(self, **over: tuple[str, str]) -> None:
        """设计的适用性：中性域按 JUDGED 逐条（可覆写），其余激活规约整域不涉及；之后写的契约都带上它。"""
        neutral = [self.item(unit, *over.get(unit.replace("-", "_"), (outcome, why))) for unit, (outcome, why) in JUDGED.items()]
        self.facts = nk.NeutralKnowledgeCase.judged(self, neutral=neutral)

    def write_contracts(self, text: str = "") -> None:
        if not hasattr(self, "facts"):
            self.judged()
        super().write_contracts(text, self.facts)


class KnowledgeDescribesItself(ProtocolCase):
    """知识靠自己的 applies_when 描述自己：解析结果带上它，任务包与审查按它列出；缺了与别的错误一起报。"""

    def loaded(self) -> dict:
        proc = nk.node("--input-type=module", "-e",
                       f"const k = await import({nk.as_url(self.module('knowledge.mjs'))});"
                       f"const r = k.activeKnowledge({json.dumps(self.root.as_posix())});"
                       f"process.stdout.write(JSON.stringify({{ facts: r.facts, guide: k.knowledgeGuide({json.dumps(self.root.as_posix())}, r) }}));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def test_each_file_carries_its_own_description(self) -> None:
        got = self.loaded()
        fact = next(f for f in got["facts"] if f["name"] == "neutral-facts")
        self.assertEqual("设计出口与重试时：本工程已有的出口登记与重试入口", fact["appliesWhen"])
        self.assertIn("- `doc/extensions/devops/knowledge/facts/neutral-facts.md` —— 设计出口与重试时：本工程已有的出口登记与重试入口",
                      got["guide"])
        self.assertTrue(any("protocol.md" in line for line in got["guide"]))

    def describe(self, value: str) -> None:
        self.edit_knowledge("facts/neutral-facts.md",
                            "applies_when: 设计出口与重试时：本工程已有的出口登记与重试入口\n", value)

    def test_every_legal_yaml_form_reaches_the_reader(self) -> None:
        """引号、折叠与保留换行都是合法 YAML：读者拿到的是它们的真实文字，不是 `>` 或两个引号。"""
        cases = {
            "引号": ('applies_when: "设计出口时: 出口登记在哪"\n', "设计出口时: 出口登记在哪"),
            "折叠": ("applies_when: >\n  设计出口时：\n  出口登记在哪\n", "设计出口时： 出口登记在哪"),
            "保留换行": ("applies_when: |\n  设计出口时：\n  出口登记在哪\n", "设计出口时：\n出口登记在哪"),
        }
        before = self.ext.joinpath("devops/knowledge/facts/neutral-facts.md").read_text(encoding="utf-8")
        for form, (value, want) in cases.items():
            with self.subTest(form=form):
                self.ext.joinpath("devops/knowledge/facts/neutral-facts.md").write_text(before, encoding="utf-8")
                self.describe(value)
                got = self.loaded()
                fact = next(f for f in got["facts"] if f["name"] == "neutral-facts")
                self.assertEqual(want, fact["appliesWhen"])
                self.assertIn("—— " + want.replace("\n", "\n  "), "\n".join(got["guide"]))

    def test_an_empty_or_non_text_description_is_named(self) -> None:
        before = self.ext.joinpath("devops/knowledge/facts/neutral-facts.md").read_text(encoding="utf-8")
        for value, needle in (('applies_when: ""\n', "applies_when 是空的"),
                              ("applies_when: '   '\n", "applies_when 是空的"),
                              ("applies_when:\n", "缺 applies_when"),
                              ("applies_when: [a, b]\n", "applies_when 不是文字"),
                              ("applies_when: 1\n", "applies_when 不是文字")):
            with self.subTest(value=value):
                self.ext.joinpath("devops/knowledge/facts/neutral-facts.md").write_text(before, encoding="utf-8")
                self.describe(value)
                self.assertIn(f"devops/knowledge/facts/neutral-facts.md 的 {'frontmatter ' if needle.startswith('缺') else ''}{needle}",
                              self.load_error())

    def test_every_file_problem_is_reported_in_one_load(self) -> None:
        """缺文件、缺 kind、缺 applies_when、kind 不在三类里、frontmatter 读不出，与合法文件混在一起：一次报全。"""
        facts = self.ext / "devops" / "knowledge" / "facts"
        (facts / "no-kind.md").write_text("---\nname: x\n---\n\n# x\n", encoding="utf-8")
        (facts / "no-use.md").write_text("---\nname: y\nkind: facts\nform: facets\n---\n\n# y\n", encoding="utf-8")
        (facts / "odd-kind.md").write_text("---\nname: z\nkind: index\napplies_when: 说明\n---\n\n# z\n", encoding="utf-8")
        (facts / "bad-yaml.md").write_text("---\nname: w\nkind: facts\napplies_when: 何时: 回答: 什么\n---\n\n# w\n",
                                           encoding="utf-8")
        manifest = self.ext / "devops" / "knowledge" / "manifest.yaml"
        self.edit(manifest, "entries:\n",
                  "entries:\n  - {path: facts/missing.md, enabled: true}\n  - {path: facts/no-kind.md, enabled: true}\n"
                  "  - {path: facts/no-use.md, enabled: true}\n  - {path: facts/odd-kind.md, enabled: true}\n"
                  "  - {path: facts/bad-yaml.md, enabled: true}\n")
        message = self.load_error()
        for needle in ("读不到 —— devops/knowledge/facts/missing.md", "devops/knowledge/facts/no-kind.md 的 frontmatter 缺 kind",
                       "devops/knowledge/facts/no-use.md 的 frontmatter 缺 applies_when",
                       'devops/knowledge/facts/odd-kind.md 的 kind="index" 不在封闭集合里',
                       "devops/knowledge/facts/bad-yaml.md 的 frontmatter 不是合法 YAML"):
            with self.subTest(needle=needle):
                self.assertIn(needle, message)

    def test_renaming_or_splitting_knowledge_touches_only_knowledge_and_manifest(self) -> None:
        """维护知识只动知识文件与清单：改名并拆成两份之后照常加载，机制一行不改。"""
        facts = self.ext / "devops" / "knowledge" / "facts"
        body = (facts / "neutral-facts.md").read_text(encoding="utf-8")
        (facts / "neutral-facts.md").unlink()
        (facts / "exit-registry.md").write_text(body.replace("name: neutral-facts", "name: exit-registry"),
                                               encoding="utf-8")
        (facts / "retry-entry.md").write_text("---\nname: retry-entry\nkind: facts\nform: facets\napplies_when: 设计重试时：重试从哪进\n"
                                              "---\n\n# 重试\n\n## 重试入口\n\n中性调度器。\n", encoding="utf-8")
        manifest = self.ext / "devops" / "knowledge" / "manifest.yaml"
        self.edit(manifest, "  - {path: facts/neutral-facts.md, enabled: true}",
                  "  - {path: facts/exit-registry.md, enabled: true}\n  - {path: facts/retry-entry.md, enabled: true}")
        self.assertEqual("", self.load_error())
        names = sorted(f["name"] for f in self.loaded()["facts"])
        self.assertIn("exit-registry", names)
        self.assertIn("retry-entry", names)


class TheProtocolIsCheckedOnLoad(ProtocolCase):
    """载入即核：版本不一致、值域不合，各自点名，一次列全。"""

    def test_the_shipped_knowledge_loads_clean(self) -> None:
        self.assertEqual("", self.load_error())

    def test_every_breach_is_named_at_once(self) -> None:
        self.edit_knowledge("constraints/neutral-domain.md", "| 基线 | 有新增出口 |", "| 必须 | 有新增出口 |")
        self.edit_knowledge("constraints/neutral-domain.md", "| 模型：核对生成点 | 无 |", "| 模型：核对生成点 | grep:出口 |")
        self.edit_knowledge("constraints/neutral-domain.md", "| 记耗时 | 模型：核对耗时点 |", "| （评审动作）记耗时 | 测试：核对耗时点 |")
        self.edit_knowledge("design-patterns/neutral-pattern.md", "# 下篇 · 结构与落地", "## 结构与落地")
        message = self.load_error()
        for needle in ("强制力「必须」", "探针形态未知", "不认识的执行体「测试」", "验证列要有「人工」",
                       "「# 下篇 · …」"):
            self.assertIn(needle, message)


class TheJudgementSeesTheEntry(ProtocolCase):
    """看到：判断时要的内容按文件送到——原文带强制力与验法，单元逐个列出，每份带自己的「何时读」。"""

    def task(self) -> str:
        proc = self.knowledge_task()
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    def test_the_task_carries_each_file_with_its_units(self) -> None:
        """索引给每份知识的单元与何时读；判过它的 Feature 拿到原文，连强制力与命中条件。"""
        index = self.task().split("knowledge/constraints/neutral-domain.md", 1)[1].split("\n", 1)[0]
        self.assertIn("单元：NEU-01、NEU-02、NEU-03、NEU-04", index)
        self.assertIn("何时读：需求有新增出口时：出口的标识与字段要求", index)
        self.write_contracts()
        proc = self.knowledge_task("plan")
        self.assertEqual(0, proc.returncode, proc.stderr)
        block = proc.stdout.split("- 位置：`doc/extensions/devops/knowledge/constraints/neutral-domain.md`", 1)[1]
        self.assertIn("- 单元：NEU-01、NEU-02、NEU-03、NEU-04", block)
        self.assertIn("| NEU-02 | 重复触发时复用同一个标识 | 红线 | 有重试路径 |", block, "原文连强制力与命中条件一起送到")

    def test_each_fact_says_when_to_read_it(self) -> None:
        """每份项目事实带自己的「何时读」，作者据它判用不用；多行自述照样送到。"""
        self.assertIn("何时读：设计出口与重试时：本工程已有的出口登记与重试入口", self.task())
        self.edit_knowledge("facts/neutral-facts.md",
                            "applies_when: 设计出口与重试时：本工程已有的出口登记与重试入口\n",
                            "applies_when: |\n  设计出口时：\n  出口登记在哪\n")
        block = self.task().split("knowledge/facts/neutral-facts.md", 1)[1]
        self.assertIn("设计出口时：", block)
        self.assertIn("出口登记在哪", block)


class EachLandingCarriesTheEvidenceItsRuleAsks(ProtocolCase):
    """应用：一条 must 一处落点，它的 verify 由规约声明的执行体定。"""

    def plan(self, text: str) -> str:
        self.write_contracts(text)
        result = self.hook_result("plan")
        # 阻断的问题与交给审查者的未执行判据一起看：这一组判据两类都会报
        return (result.get("message") or "") + "\n" + self.fragments(result)

    def test_a_device_rule_landing_marked_review_is_named(self) -> None:
        message = self.plan(contracts(v02="review"))
        self.assertIn("reuseTrace 的 NEU-02 标了 verify: review，而该规约声明要「实机」证据", message)

    def test_every_landing_with_device_evidence_passes(self) -> None:
        message = self.plan(contracts(v02="ut", second02="both"))
        self.assertNotIn("证据", message)
        self.assertNotIn("NEU-01", message, "只声明「模型」的规约标 review 就够了")

    def test_probe_is_no_longer_a_verify_value(self) -> None:
        self.assertIn("verify「probe」不是", self.plan(contracts(v01="probe")))

    def test_a_method_probe_without_a_method_landing_is_reported(self) -> None:
        text = ("data_models:\n  - name: 出口上下文\n    fields:\n      - name: traceId\n        must:\n"
                + landing("NEU-02", "重试复用标识", "ut") +
                "interfaces:\n  - class: 中性出口接口\n    file: src/exit.ets\n    methods:\n"
                "      - name: emitWithTrace\n        must:\n"
                + landing("NEU-01", "入口生成标识并透传", "review") + landing("NEU-03", "出口字段名不用方向词", "review"))
        self.assertIn("探针无落点", self.plan(text))

    def test_changing_the_declared_executor_changes_the_verdict(self) -> None:
        self.assertIn("要「实机」证据", self.plan(contracts(v02="review")))
        self.edit_knowledge("constraints/neutral-domain.md", "模型：核对重试分支。实机：重复触发走查", "模型：核对重试分支")
        self.assertNotIn("要「实机」证据", self.plan(contracts(v02="review")))

    def test_flow_style_and_block_style_read_the_same(self) -> None:
        """契约与 framework 同一读法：流式 `- { … }` 是合法 YAML，不再被扩展点名。

        同一条 must 用两种写法挂在同一字段上，门禁给出同样的结论——读取器不再给作者加限制。
        """
        flow = ("data_models:\n  - name: 出口记录\n    fields:\n"
                "      - { name: traceId, type: string,\n"
                f"          must: [ {{ text: 重试复用标识, source_ref: \"{REF}#NEU-02\", verify: ut }} ] }}\n")
        block = ("data_models:\n  - name: 出口记录\n    fields:\n      - name: traceId\n        type: string\n"
                 "        must:\n" + landing("NEU-02", "重试复用标识", "ut"))
        self.assertNotIn("流式", self.plan(contracts(head=flow)))
        self.assertEqual(self.plan(contracts(head=flow)), self.plan(contracts(head=block)))

    def test_resource_keys_are_read_as_the_framework_contract(self) -> None:
        """`resource_keys` 是 framework 合同里的两层对象：模块 → 分类 → 资源条目。

        义务挂在资源条目上，引用写完整的 `resource_keys.<模块>.<分类>.<key>`，key 带点也按整串认；
        挂在分类层的 must 被点名。
        """
        rk = ("resource_keys:\n  中性模块:\n    string:\n"
              "      - key: exit.trace.label\n        value: 出口标识\n"
              "        must:\n" + landing("NEU-03", "出口文案不用方向词", "review") +
              "    media:\n      - key: exit_icon\n        value: 图\n")
        message = self.plan(contracts(head=rk))
        self.assertNotIn("resource_keys", message, message)
        layered = ("resource_keys:\n  中性模块:\n    string:\n"
                   "      must:\n" + landing("NEU-03", "出口文案不用方向词", "review", indent=8))
        self.assertIn("resource_keys.中性模块.string 分类层挂了 must", self.plan(contracts(head=layered)))
        flat = "resource_keys:\n  - key: exit.trace.label\n    value: 出口标识\n"
        self.assertIn("resource_keys 不是「模块 → 分类 → 资源列表」的两层对象", self.plan(contracts(head=flat)))



class TheReviewTableIsOneRowPerLanding(ProtocolCase):
    """传递（review）：按 rule + 落点定位，结论从结论列取准确值，未落实按强制力处置。"""

    EMIT = "interfaces.中性出口接口.emitWithTrace"
    REUSE = "interfaces.中性出口接口.reuseTrace"

    def review(self, *rows: tuple[str, str, str, str], roles: str = "") -> str:
        """`roles` 插在中性出口接口上（`pattern_roles` 块）。"""
        self.write_contracts(contracts(second02="ut").replace("    file: src/exit.ets\n", "    file: src/exit.ets\n" + roles))
        (self.feature_root / "review").mkdir(parents=True, exist_ok=True)
        table = "\n".join(f"| {r} | {at} | src/exit.ets | {verdict} | {basis} |" for r, at, verdict, basis in rows)
        (self.feature_root / "review" / "review-report.md").write_text(
            "# 审查报告\n\n## 知识义务复核\n\n| rule | 落点（契约实体） | 落实位置（文件:符号） | 结论 | 依据 |\n"
            f"|---|---|---|---|---|\n{table}\n", encoding="utf-8")
        return self.hook("review")

    def full(self, **over: tuple[str, str]) -> list[tuple[str, str, str, str]]:
        rows = {("NEU-01", self.EMIT): ("落实", "入口处生成"), ("NEU-03", self.EMIT): ("落实", "字段名无方向词"),
                ("NEU-02", self.EMIT): ("落实", "重试复用"), ("NEU-02", self.REUSE): ("落实", "重试复用")}
        rows.update({k: v for k, v in over.items()})
        return [(r, at, *v) for (r, at), v in rows.items()]

    def test_every_landing_with_a_verdict_passes(self) -> None:
        self.assertEqual("", self.review(*self.full()))

    def test_one_landing_does_not_cover_the_other(self) -> None:
        rows = [row for row in self.full() if not (row[0] == "NEU-02" and row[1] == self.EMIT)]
        self.assertIn(f"义务 NEU-02（{self.EMIT}） 在复核表里没有对应行", self.review(*rows))

    def test_not_landed_is_not_read_as_landed(self) -> None:
        rows = [(r, at, "未落实", b) if (r, at) == ("NEU-02", self.REUSE) else (r, at, v, b)
                for r, at, v, b in self.full()]
        self.assertIn(f"义务 NEU-02（{self.REUSE}） 判「未落实」，这条规约是红线", self.review(*rows))

    def test_a_role_carried_pattern_needs_its_own_row(self) -> None:
        """实体承担已选模式的角色：复核表没有这个模式的行就点名，rule 列写它的 pattern_ref 就过。"""
        pattern = "doc/extensions/devops/knowledge/design-patterns/neutral-pattern.md"
        self.judged()
        self.facts = self.facts + [self.fact("neutral-pattern", {"knowledge_kind": "patterns", "outcome": "selected",
                                                                  "rationale": "标识由入口生成、被后续两步只读消费"})]
        roles = f"    pattern_roles:\n      - {{pattern_ref: {pattern}, role: 标识生成者}}\n"
        self.assertIn(f"采用的模式 {pattern} 在复核表里没有对应行", self.review(*self.full(), roles=roles))
        row = (pattern, "interfaces.中性出口接口", "落实", "入口生成标识，两步只读")
        self.assertEqual("", self.review(*self.full(), row, roles=roles))

    def test_a_baseline_not_landed_needs_a_basis_and_the_force_decides(self) -> None:
        bare = [(r, at, "未落实", "—") if r == "NEU-01" else (r, at, v, b) for r, at, v, b in self.full()]
        self.assertIn("NEU-01", self.review(*bare))
        argued = [(r, at, "未落实", "本轮沿用旧标识，下一轮补齐") if r == "NEU-01" else (r, at, v, b)
                  for r, at, v, b in self.full()]
        self.assertEqual("", self.review(*argued))
        self.edit_knowledge("constraints/neutral-domain.md", "| 基线 | 有新增出口 |", "| 红线 | 有新增出口 |")
        self.assertIn("这条规约是红线", self.review(*argued))


class TheCodeIsTheEvidence(ProtocolCase):
    """传递（coding）：探针按「阻断」声明与强制力处置；注释不是证据，注释里的在册编号报到行号。
    工作区是 git 仓库、基线是提交过的初始状态：实际实现文件取原生的定位（契约预测的引用加实际源码变更）。"""

    def setUp(self) -> None:
        super().setUp()
        (self.root / ".gitignore").write_text("framework/\n", encoding="utf-8")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false"]
        for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
            proc = subprocess.run(git + cmd, cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(0, proc.returncode, proc.stderr)

    GOOD = ("export class 中性出口接口 {\n"
            "  emitWithTrace(): string {\n"
            "    const trace = this.newTrace();\n"
            "    return trace;\n"
            "  }\n"
            "  reuseTrace(prev: string): string {\n"
            "    const current = prev;\n"
            "    return current;\n"
            "  }\n"
            "}\n")

    def coding(self, source: str) -> str:
        self.write_contracts(contracts())
        (self.root / "src").mkdir(exist_ok=True)
        (self.root / "src" / "exit.ets").write_text(source, encoding="utf-8")
        self.result = self.hook_result("coding")
        return self.result.get("message") or ""

    def test_a_clue_probe_that_misses_does_not_fail(self) -> None:
        """NEU-02 的方法体探针只是线索：换一种写法认不出，不等于没做，作为告警交给审查者。"""
        self.assertEqual("", self.coding(self.GOOD))
        self.assertTrue(self.result.get("ok"), self.result)
        self.assertIn("证据缺口", self.fragments(self.result))

    def test_a_blocking_probe_follows_the_force(self) -> None:
        bad = self.GOOD.replace("const trace = this.newTrace();", "const trace = this.newTrace({ leftSide: 1 });")
        self.assertIn("而这条规约是红线", self.coding(bad))
        self.edit_knowledge("constraints/neutral-domain.md", "| 红线 | 有新增出口 | 字段名用中性词",
                            "| 基线 | 有新增出口 | 字段名用中性词")
        self.assertEqual("", self.coding(bad), "基线只记未落实，交 review 写依据")
        self.assertIn("记未落实", self.fragments(self.result))
        self.edit_knowledge("constraints/neutral-domain.md", "| 基线 | 有新增出口 | 字段名用中性词",
                            "| 红线 | 有新增出口 | 字段名用中性词")
        self.edit_knowledge("constraints/neutral-domain.md", "阻断：absent_regex", "absent_regex")
        self.assertEqual("", self.coding(bad), "不带阻断的同一个表达式只是证据缺口")
        self.assertIn("证据缺口", self.fragments(self.result))

    def test_a_file_probe_is_reported_once_per_rule(self) -> None:
        """同一规约挂两处、探针不按实体收窄：扫的是同一批文件，同样的行号只报一次。"""
        bad = self.GOOD.replace("const trace = this.newTrace();", "const trace = this.newTrace({ leftSide: 1 });")
        self.write_contracts(contracts().replace(
            "      - name: reuseTrace\n        must:\n",
            "      - name: reuseTrace\n        must:\n" + landing("NEU-03", "出口字段名不用方向词", "review")))
        (self.root / "src").mkdir(exist_ok=True)
        (self.root / "src" / "exit.ets").write_text(bad, encoding="utf-8")
        self.assertEqual(1, self.hook("coding").count("而这条规约是红线"))

    def test_the_implementation_may_land_outside_the_predicted_file(self) -> None:
        """契约预测 src/exit.ets，实现落在同模块的另一个文件：实体在实际变更里找得到就成立；
        同一处少了一个方法，照样点名——预测不是白名单，也不因此放过真实缺口。"""
        module = "modules:\n  - {name: exit, layer: feature, format: har, change_type: modify, package_path: src}\n"
        (self.root / "src").mkdir(exist_ok=True)
        (self.root / "src" / "exit.ets").write_text("export const placeholder = 1;\n", encoding="utf-8")
        self.write_contracts(module + contracts())
        (self.root / "src" / "exit-impl.ets").write_text(self.GOOD, encoding="utf-8")
        self.assertNotIn("代码里找不到", self.hook("coding"))
        (self.root / "src" / "exit-impl.ets").write_text(
            self.GOOD.replace("reuseTrace(prev: string)", "retry(prev: string)"), encoding="utf-8")
        self.assertIn("代码里找不到「reuseTrace」", self.hook("coding"))

    def test_without_a_comparable_baseline_a_missing_entity_is_a_gap(self) -> None:
        """基线不可达（指定的基线提交不存在）：只剩契约预测的文件，没找到不判未落实，报这组证据缺口。"""
        with mock.patch.dict(os.environ, {"HARNESS_DIFF_BASE_REF": "0" * 40}):
            result_text = self.coding(self.GOOD.replace("reuseTrace(prev: string)", "retry(prev: string)"))
        self.assertNotIn("代码里找不到", result_text)
        self.assertIn("有效基线不可得", self.fragments(self.result) + json.dumps(self.result, ensure_ascii=False))

    def test_an_entity_only_in_a_comment_is_not_found(self) -> None:
        source = self.GOOD.replace("reuseTrace(prev: string)", "// reuseTrace 在这里\n  retry(prev: string)")
        self.assertIn("代码里找不到「reuseTrace」", self.coding(source))

    def test_a_rule_id_in_a_comment_is_named_but_not_in_a_string(self) -> None:
        source = self.GOOD.replace("    const trace = this.newTrace();",
                                   "    // 按 NEU-01 生成\n    const trace = this.newTrace('NEU-01');")
        message = self.coding(source)
        self.assertIn("src/exit.ets:3 注释里写了规约编号 NEU-01", message)
        self.assertNotIn("src/exit.ets:4", message, "字符串里的同名字面不是注释")


class TheAuthorPagesSayWhereThingsGo(unittest.TestCase):
    """作者页：coding 不再要「说法」、模式指针指下篇；plan 有执行体对照、义务带出自的决定、业务规则不挂义务。"""

    def read(self, phase: str) -> str:
        return (nk.EXT / "base" / "hooks" / phase / "author.md").read_text(encoding="utf-8")

    def test_the_coding_page(self) -> None:
        page = self.read("coding")
        self.assertNotIn("每条义务在本阶段都要有个说法", page)
        self.assertNotIn("sections.implement", page)
        self.assertIn("下篇", page)

    def test_the_plan_page(self) -> None:
        page = self.read("plan")
        for needle in ("不是某条规约要求的业务规则写在实体自己的描述里", "含「实机」", "写 `review`", "source_ref"):
            self.assertIn(needle, page)



#: 另一份规约里也有 NEU-03：同一个阻断探针，强制力是红线
OTHER_SAME_ID = """---
name: 中性另一域
kind: constraints
form: entries
applies_when: 需求有新增出口时：出口字段的对外约定
domain: NEU
---

# 中性另一域

| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |
|---|---|---|---|---|---|---|
| NEU-03 | 对外约定里出口字段不写方向词 | 红线 | 有新增出口 | 字段名用中性词 | 模型：检索方向词 | 阻断：absent_regex:\\bleftSide\\b |
"""


class TheSameIdFromTwoSourcesIsProbedEach(ProtocolCase):
    """两份规约都有 NEU-03、探针相同：本域那条是基线，另一域那条是红线。同一处代码未过时两条各按自己的强制力处置，
    红线那条不因编号、结果和文字都相同而被基线那条遮住；义务的先后不影响结果。"""

    def setUp(self) -> None:
        super().setUp()
        self.edit_knowledge("constraints/neutral-domain.md", "| 红线 | 有新增出口 | 字段名用中性词",
                            "| 基线 | 有新增出口 | 字段名用中性词")
        self.put("constraints/neutral-other.md", OTHER_SAME_ID)
        self.edit(self.ext / "devops" / "knowledge" / "manifest.yaml", "  - {path: constraints/neutral-domain.md, enabled: true}\n",
                  "  - {path: constraints/neutral-domain.md, enabled: true}\n  - {path: constraints/neutral-other.md, enabled: true}\n")
        self.judged()
        other = self.fact("neutral-other", {"knowledge_kind": "constraints",
                                            "items": [self.item("NEU-03", "applied", "对外约定也要求字段不用方向词")]})
        self.facts = [f for f in self.facts if "neutral-other" not in f["provenance"]["source_ref"]] + [other]
        (self.root / "src").mkdir(exist_ok=True)
        (self.root / "src" / "exit.ets").write_text(TheCodeIsTheEvidence.GOOD.replace(
            "const trace = this.newTrace();", "const trace = this.newTrace({ leftSide: 1 });"), encoding="utf-8")

    def landings(self, *sources: str) -> str:
        return ("interfaces:\n  - class: 中性出口接口\n    file: src/exit.ets\n    methods:\n"
                "      - name: emitWithTrace\n        must:\n"
                + "".join(landing("NEU-03", "出口字段名不用方向词", "review", s) for s in sources))

    def test_the_red_line_blocks_in_either_order(self) -> None:
        for order in ((REF, OTHER), (OTHER, REF)):
            with self.subTest(order=order):
                self.write_contracts(self.landings(*order))
                result = self.hook_result("coding")
                self.assertFalse(result.get("ok"), result)
                self.assertEqual(1, result["message"].count("而这条规约是红线"), result["message"])
                self.assertIn(f"出自 {OTHER}#NEU-03", result["message"])
                self.assertIn("记未落实", self.fragments(result), "基线那条照样记未落实")

    def test_the_same_source_twice_is_reported_once(self) -> None:
        self.write_contracts(self.landings(OTHER, OTHER))
        self.assertEqual(1, self.hook("coding").count("而这条规约是红线"))


class TheNativeInputProblemIsNeverDropped(ProtocolCase):
    """原生对本阶段输入报的问题在每个出口都带着：Feature 不存在时，本判据没跑成也不能自报通过；
    输入成立、只是没有义务时照常不阻断。"""

    def run_hook(self, phase: str, feature: str) -> dict:
        proc = nk.node("--input-type=module", "-e",
                       f"const hook = (await import({nk.as_url(self.ext / 'devops' / 'base' / 'hooks' / phase / 'post_check.mjs')})).default;"
                       f"const out = await hook({{ phase: '{phase}', feature: {json.dumps(feature)},"
                       f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                       "process.stdout.write(JSON.stringify(out));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout or "{}")

    def test_a_missing_feature_blocks_every_downstream_gate(self) -> None:
        for phase in ("coding", "review", "ut", "testing"):
            with self.subTest(phase=phase):
                result = self.run_hook(phase, "NK99999")
                self.assertFalse(result.get("ok"), result)
                self.assertIn("原生", result.get("message") or "")

    def test_a_valid_input_without_obligations_passes(self) -> None:
        self.write_contracts("interfaces:\n  - class: 中性出口接口\n    file: src/exit.ets\n"
                             "    methods:\n      - name: emitWithTrace\n")
        for phase in ("coding", "review", "ut", "testing"):
            with self.subTest(phase=phase):
                result = self.run_hook(phase, nk.FEATURE)
                self.assertTrue(result.get("ok"), result)



class AnInterfaceIsKnownByItsClass(ProtocolCase):
    """原生接口按 class 认：只写 name 的接口挂着义务时，plan 点名它缺 class，不拼出空身份的地址。"""

    def test_a_name_only_interface_is_named(self) -> None:
        self.write_contracts(contracts().replace("  - class: 中性出口接口", "  - name: 中性出口接口"))
        message = self.hook("plan")
        self.assertIn("contracts.yaml 的 interfaces 第 1 项没有 class，却挂着 must 或 pattern_roles", message)
        self.assertNotIn("interfaces..", message)


class MalformedConstraintRowsNeverExitSilently(ProtocolCase):
    """S40：规约条目表有实质内容但编号缺失或不合协议的行必须进 bad 一次列全，不得静默 continue 漏载。"""

    def load_entries(self) -> list[str]:
        proc = nk.node("--input-type=module", "-e",
                       f"const k = await import({nk.as_url(self.module('knowledge.mjs'))});"
                       f"const out = k.activeKnowledge({json.dumps(self.root.as_posix())});"
                       "process.stdout.write(JSON.stringify(out.entries.map(e => e.id)));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def test_valid_plus_typo_row_blocks_loading_and_fix_delivers_all(self) -> None:
        bad_row = "| NEU-TYPO | 本需求须独立保留的另一项 | 基线 | 有新增出口 | 出口处生成标识 | 模型：核对生成点 | 无 |\n"
        self.put("constraints/neutral-domain.md", CONSTRAINT + bad_row)
        err = self.load_error()
        self.assertIn("neutral-domain.md", err)
        self.assertIn("第 5 行", err)
        self.assertIn("NEU-TYPO", err)
        self.assertIn("<域前缀>-<两位数>", err)
        # 下游 plan post_check 亦因加载失败阻断，不把残缺集合当完整
        plan_res = self.hook_result("plan")
        self.assertFalse(plan_res.get("ok"), plan_res)
        self.assertIn("NEU-TYPO", plan_res.get("message") or "")

        # 修正错号后两条及原有条目全部送达
        self.put("constraints/neutral-domain.md", CONSTRAINT + bad_row.replace("NEU-TYPO", "NEU-89"))
        self.assertEqual("", self.load_error())
        self.assertIn("NEU-89", self.load_entries())
        self.assertIn("NEU-01", self.load_entries())

    def test_only_bad_rows_and_two_bad_rows_report_all_in_one_pass(self) -> None:
        only_bad = CONSTRAINT.split("| NEU-01 |")[0] + (
            "| NEU-TYPO | 第一条错号约束 | 基线 | 有新增出口 | 处置一 | 模型：核对 | 无 |\n"
        )
        self.put("constraints/neutral-domain.md", only_bad)
        err_only = self.load_error()
        self.assertIn("NEU-TYPO", err_only)
        self.assertIn("条目表解析出零行", err_only)

        two_bad = CONSTRAINT + (
            "| NEU-TYPO | 错号约束 | 基线 | 有新增出口 | 处置一 | 模型：核对 | 无 |\n"
            "|  | 缺号但有实质约束 | 基线 | 有新增出口 | 处置二 | 模型：核对 | 无 |\n"
        )
        self.put("constraints/neutral-domain.md", two_bad)
        err_two = self.load_error()
        self.assertIn("第 5 行", err_two)
        self.assertIn("NEU-TYPO", err_two)
        self.assertIn("第 6 行", err_two)
        self.assertIn("(空)", err_two)

    def test_blank_separator_rows_and_trailing_note_table_remain_valid(self) -> None:
        with_blank_and_note = (
            CONSTRAINT
            + "|  |  |  |  |  |  |  |\n"
            + "\n## 补充说明表\n\n| 术语 | 含义 |\n|---|---|\n| 出口 | 统一出口 |\n"
        )
        self.put("constraints/neutral-domain.md", with_blank_and_note)
        self.assertEqual("", self.load_error())
        entries = self.load_entries()
        self.assertEqual(["NEU-01", "NEU-02", "NEU-03", "NEU-04"], [i for i in entries if i.startswith("NEU-")])
        for multi_id in ("UX-01", "DFX-01", "ENV-01"):
            self.assertIn(multi_id, entries)

    def test_second_entry_table_with_different_column_order_loads_and_reports_bad_rows(self) -> None:
        """S40 R3：同文件第二张条目表（即便换列序）仍须解析；表间说明表跳过；第二表坏行进同一 bad，修正后送达。"""
        note_table = "\n## 中间说明表\n\n| 术语 | 含义 |\n|---|---|\n| 出口 | 统一出口 |\n\n"
        second_head = "## 第二组条目\n\n| 约束 | 编号 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |\n|---|---|---|---|---|---|---|\n"
        second_bad = "| 第二表错号义务 | NEU-TYPO | 基线 | 有新增出口 | 处置二 | 模型：核对 | 无 |\n"
        self.put("constraints/neutral-domain.md", CONSTRAINT + note_table + second_head + second_bad)
        err = self.load_error()
        self.assertIn("NEU-TYPO", err)
        self.assertIn("第 5 行", err)

        second_good = "| 第二表合法义务 | NEU-89 | 基线 | 有新增出口 | 处置二 | 模型：核对 | 无 |\n"
        self.put("constraints/neutral-domain.md", CONSTRAINT + note_table + second_head + second_good)
        self.assertEqual("", self.load_error())
        neu_ids = [i for i in self.load_entries() if i.startswith("NEU-")]
        self.assertEqual(["NEU-01", "NEU-02", "NEU-03", "NEU-04", "NEU-89"], neu_ids)


if __name__ == "__main__":
    unittest.main()
