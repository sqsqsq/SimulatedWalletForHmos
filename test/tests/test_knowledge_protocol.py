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

        # 知识任务索引给每份知识的单元与何时读；判过它的 Feature 拿到原文，连强制力与命中条件
        spec_proc = self.knowledge_task()
        self.assertEqual(0, spec_proc.returncode, spec_proc.stderr)
        index = spec_proc.stdout.split("knowledge/constraints/neutral-domain.md", 1)[1].split("\n", 1)[0]
        self.assertIn("单元：NEU-01、NEU-02、NEU-03、NEU-04", index)
        self.assertIn("何时读：需求有新增出口时：出口的标识与字段要求", index)
        self.write_contracts()
        plan_proc = self.knowledge_task("plan")
        self.assertEqual(0, plan_proc.returncode, plan_proc.stderr)
        block = plan_proc.stdout.split("- 位置：`doc/extensions/devops/knowledge/constraints/neutral-domain.md`", 1)[1]
        self.assertIn("- 单元：NEU-01、NEU-02、NEU-03、NEU-04", block)
        self.assertIn("| NEU-02 | 重复触发时复用同一个标识 | 红线 | 有重试路径 |", block, "原文连强制力与命中条件一起送到")

    def describe(self, value: str) -> None:
        self.edit_knowledge("facts/neutral-facts.md",
                            "applies_when: 设计出口与重试时：本工程已有的出口登记与重试入口\n", value)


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


class TheProtocolIsCheckedOnLoad(ProtocolCase):
    """载入即核：完整知识先通过，随后文件级与协议级各类违例在同一次加载中全部点名。"""

    def test_the_shipped_knowledge_loads_clean(self) -> None:
        self.assertEqual("", self.load_error())

        # 缺文件、缺 kind、缺 applies_when、kind 不在三类里、frontmatter 读不出 + 协议字段违例，一次加载全部报全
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
        self.edit_knowledge("constraints/neutral-domain.md", "| 基线 | 有新增出口 |", "| 必须 | 有新增出口 |")
        self.edit_knowledge("constraints/neutral-domain.md", "| 模型：核对生成点 | 无 |", "| 模型：核对生成点 | grep:出口 |")
        self.edit_knowledge("constraints/neutral-domain.md", "| 记耗时 | 模型：核对耗时点 |", "| （评审动作）记耗时 | 测试：核对耗时点 |")
        self.edit_knowledge("design-patterns/neutral-pattern.md", "# 下篇 · 结构与落地", "## 结构与落地")
        message = self.load_error()
        for needle in ("读不到 —— devops/knowledge/facts/missing.md", "devops/knowledge/facts/no-kind.md 的 frontmatter 缺 kind",
                       "devops/knowledge/facts/no-use.md 的 frontmatter 缺 applies_when",
                       'devops/knowledge/facts/odd-kind.md 的 kind="index" 不在封闭集合里',
                       "devops/knowledge/facts/bad-yaml.md 的 frontmatter 不是合法 YAML",
                       "强制力「必须」", "探针形态未知", "不认识的执行体「测试」", "验证列要有「人工」",
                       "「# 下篇 · …」"):
            with self.subTest(needle=needle):
                self.assertIn(needle, message)



class EachLandingCarriesTheEvidenceItsRuleAsks(ProtocolCase):
    """应用：一条 must 一处落点，它的 verify 由规约声明的执行体定。"""

    def plan(self, text: str) -> str:
        self.write_contracts(text)
        result = self.hook_result("plan")
        # 阻断的问题与交给审查者的未执行判据一起看：这一组判据两类都会报
        return (result.get("message") or "") + "\n" + self.fragments(result)

    def test_a_method_probe_without_a_method_landing_is_reported(self) -> None:
        # 1) 方法体探针落在字段上 + 无 class 只有 name 的接口挂着 must：分别报探针无落点与缺 class（且不拼空地址）
        text = ("data_models:\n  - name: 出口上下文\n    fields:\n      - name: traceId\n        must:\n"
                + landing("NEU-02", "重试复用标识", "ut") +
                "interfaces:\n  - name: 中性出口接口\n    file: src/exit.ets\n    methods:\n"
                "      - name: emitWithTrace\n        must:\n"
                + landing("NEU-01", "入口生成标识并透传", "review") + landing("NEU-03", "出口字段名不用方向词", "review"))
        msg_probe = self.plan(text)
        self.assertIn("NEU-02", msg_probe)
        self.assertIn("interfaces[].methods[]", msg_probe)
        self.assertIn("contracts.yaml 的 interfaces 第 1 项没有 class，却挂着 must 或 pattern_roles", msg_probe)
        self.assertNotIn("interfaces..", msg_probe)

        # 2) 同一真实设备/Review 落点：声明「实机」证据时标 review 报错，改标 ut/both 放行，撤销「实机」声明后再标 review 放行
        msg_review = self.plan(contracts(v02="review"))
        self.assertIn("reuseTrace 的 NEU-02 标了 verify: review，而该规约声明要「实机」证据", msg_review)
        self.write_contracts(contracts(v02="ut", second02="both"))
        res_pass = self.hook_result("plan")
        self.assertTrue(res_pass.get("ok"), res_pass)
        self.assertEqual("", res_pass.get("message") or "")
        self.edit_knowledge("constraints/neutral-domain.md", "模型：核对重试分支。实机：重复触发走查", "模型：核对重试分支")
        self.write_contracts(contracts(v02="review"))
        res_review_ok = self.hook_result("plan")
        self.assertTrue(res_review_ok.get("ok"), res_review_ok)
        self.assertEqual("", res_review_ok.get("message") or "")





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

    def test_review_table_pass_missing_and_unlanded_verdicts(self) -> None:
        self.assertEqual("", self.review(*self.full()))
        rows_missing = [row for row in self.full() if not (row[0] == "NEU-02" and row[1] == self.EMIT)]
        self.assertIn(f"义务 NEU-02（{self.EMIT}） 在复核表里没有对应行", self.review(*rows_missing))
        rows_unlanded = [(r, at, "未落实", b) if (r, at) == ("NEU-02", self.REUSE) else (r, at, v, b)
                         for r, at, v, b in self.full()]
        self.assertIn(f"义务 NEU-02（{self.REUSE}） 判「未落实」，这条规约是红线", self.review(*rows_unlanded))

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

    def test_a_blocking_probe_follows_the_force(self) -> None:
        # 1) 线索探针未命中不阻断、仅送证据缺口
        self.assertEqual("", self.coding(self.GOOD))
        self.assertTrue(self.result.get("ok"), self.result)
        self.assertIn("NEU-02", self.fragments(self.result))
        self.assertIn("cachedTrace", self.fragments(self.result))

        # 2) 阻断探针按强制力处置，且同规约挂两处时只报一次
        bad = self.GOOD.replace("const trace = this.newTrace();", "const trace = this.newTrace({ leftSide: 1 });")
        self.write_contracts(contracts().replace(
            "      - name: reuseTrace\n        must:\n",
            "      - name: reuseTrace\n        must:\n" + landing("NEU-03", "出口字段名不用方向词", "review")))
        (self.root / "src").mkdir(exist_ok=True)
        (self.root / "src" / "exit.ets").write_text(bad, encoding="utf-8")
        msg_red = self.coding(bad)
        self.assertFalse(self.result.get("ok"), self.result)
        self.assertIn("src/exit.ets", msg_red)
        self.assertEqual(1, len([ln for ln in msg_red.splitlines() if "NEU-03" in ln]))

        self.edit_knowledge("constraints/neutral-domain.md", "| 红线 | 有新增出口 | 字段名用中性词",
                            "| 基线 | 有新增出口 | 字段名用中性词")
        self.assertEqual("", self.coding(bad), "基线只记未落实，交 review 写依据")
        self.assertTrue(self.result.get("ok"), self.result)
        self.assertIn("NEU-03", self.fragments(self.result))
        self.assertIn("src/exit.ets", self.fragments(self.result))
        self.edit_knowledge("constraints/neutral-domain.md", "| 基线 | 有新增出口 | 字段名用中性词",
                            "| 红线 | 有新增出口 | 字段名用中性词")
        self.edit_knowledge("constraints/neutral-domain.md", "阻断：absent_regex", "absent_regex")
        self.assertEqual("", self.coding(bad), "不带阻断的同一个表达式只是证据缺口")
        self.assertTrue(self.result.get("ok"), self.result)
        self.assertIn("NEU-03", self.fragments(self.result))
        self.assertIn("leftSide", self.fragments(self.result))

        # 3) 只在注释里出现实体找不到；注释里的规约编号报行号、字符串里不误报
        only_comment = self.GOOD.replace("reuseTrace(prev: string)", "// reuseTrace 在这里\n  retry(prev: string)")
        msg_oc = self.coding(only_comment)
        self.assertFalse(self.result.get("ok"), self.result)
        self.assertIn("reuseTrace", msg_oc)
        with mock.patch.dict(os.environ, {"HARNESS_DIFF_BASE_REF": "0" * 40}):
            no_base = self.coding(self.GOOD.replace("reuseTrace(prev: string)", "retry(prev: string)"))
        self.assertEqual("", no_base)
        self.assertTrue(self.result.get("ok"), self.result)
        self.assertIn("0" * 8, self.fragments(self.result) + json.dumps(self.result, ensure_ascii=False))

        rule_comment = self.GOOD.replace("    const trace = this.newTrace();",
                                         "    // 按 NEU-01 生成\n    const trace = this.newTrace('NEU-01');")
        msg_comment = self.coding(rule_comment)
        self.assertIn("src/exit.ets:3 注释里写了规约编号 NEU-01", msg_comment)
        self.assertNotIn("src/exit.ets:4", msg_comment, "字符串里的同名字面不是注释")

        # 4) 实际实现落在同模块另一文件：找得到就成立，少方法照样点名
        module = "modules:\n  - {name: exit, layer: feature, format: har, change_type: modify, package_path: src}\n"
        (self.root / "src" / "exit.ets").write_text("export const placeholder = 1;\n", encoding="utf-8")
        self.write_contracts(module + contracts())
        (self.root / "src" / "exit-impl.ets").write_text(self.GOOD, encoding="utf-8")
        self.assertEqual("", self.hook("coding"))
        (self.root / "src" / "exit-impl.ets").write_text(
            self.GOOD.replace("reuseTrace(prev: string)", "retry(prev: string)"), encoding="utf-8")
        res_miss = self.hook_result("coding")
        self.assertFalse(res_miss.get("ok"), res_miss)
        self.assertIn("reuseTrace", res_miss.get("message") or "")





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
        # 同路径来源重复挂两次只报一次
        self.write_contracts(self.landings(OTHER, OTHER))
        self.assertEqual(1, self.hook("coding").count("而这条规约是红线"))


class TheNativeInputProblemIsNeverDropped(ProtocolCase):
    """原生对本阶段输入报的问题在每个出口都带着：Feature 不存在时，本判据没跑成也不能自报通过；
    有激活知识但契约无任何义务时照常不阻断。"""

    def run_hook(self, phase: str, feature: str) -> dict:
        proc = nk.node("--input-type=module", "-e",
                       f"const hook = (await import({nk.as_url(self.ext / 'devops' / 'base' / 'hooks' / phase / 'post_check.mjs')})).default;"
                       f"const out = await hook({{ phase: '{phase}', feature: {json.dumps(feature)},"
                       f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                       "process.stdout.write(JSON.stringify(out));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout or "{}")

    def test_a_missing_feature_blocks_every_downstream_gate(self) -> None:
        self.write_contracts("interfaces:\n  - class: 中性出口接口\n    file: src/exit.ets\n"
                             "    methods:\n      - name: emitWithTrace\n")
        for phase in ("coding", "review", "ut", "testing"):
            with self.subTest(phase=phase):
                bad = self.run_hook(phase, "NK99999")
                self.assertFalse(bad.get("ok"), bad)
                self.assertIn("原生", bad.get("message") or "")
                ok = self.run_hook(phase, nk.FEATURE)
                self.assertTrue(ok.get("ok"), ok)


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
        fixed_entries = self.load_entries()
        self.assertIn("NEU-89", fixed_entries)
        self.assertIn("NEU-01", fixed_entries)

        # 参数化其余坏行/空隔行/说明表/换列序第二表场景
        only_bad = CONSTRAINT.split("| NEU-01 |")[0] + (
            "| NEU-TYPO | 第一条错号约束 | 基线 | 有新增出口 | 处置一 | 模型：核对 | 无 |\n"
        )
        two_bad = CONSTRAINT + (
            "| NEU-TYPO | 错号约束 | 基线 | 有新增出口 | 处置一 | 模型：核对 | 无 |\n"
            "|  | 缺号但有实质约束 | 基线 | 有新增出口 | 处置二 | 模型：核对 | 无 |\n"
        )
        for label, content, needles in (
            ("only_bad", only_bad, ("NEU-TYPO", "条目表解析出零行")),
            ("two_bad", two_bad, ("第 5 行", "NEU-TYPO", "第 6 行", "(空)")),
        ):
            with self.subTest(case=label):
                self.put("constraints/neutral-domain.md", content)
                e = self.load_error()
                for n in needles:
                    self.assertIn(n, e)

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

        # 同文件第二张条目表（换列序）+ 表间说明表跳过 + 坏行报错后修正送达
        note_table = "\n## 中间说明表\n\n| 术语 | 含义 |\n|---|---|\n| 出口 | 统一出口 |\n\n"
        second_head = "## 第二组条目\n\n| 约束 | 编号 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |\n|---|---|---|---|---|---|---|\n"
        second_bad = "| 第二表错号义务 | NEU-TYPO | 基线 | 有新增出口 | 处置二 | 模型：核对 | 无 |\n"
        self.put("constraints/neutral-domain.md", CONSTRAINT + note_table + second_head + second_bad)
        err2 = self.load_error()
        self.assertIn("NEU-TYPO", err2)
        self.assertIn("第 5 行", err2)
        second_good = "| 第二表合法义务 | NEU-89 | 基线 | 有新增出口 | 处置二 | 模型：核对 | 无 |\n"
        self.put("constraints/neutral-domain.md", CONSTRAINT + note_table + second_head + second_good)
        self.assertEqual("", self.load_error())
        self.assertEqual(["NEU-01", "NEU-02", "NEU-03", "NEU-04", "NEU-89"],
                         [i for i in self.load_entries() if i.startswith("NEU-")])


if __name__ == "__main__":
    unittest.main()
