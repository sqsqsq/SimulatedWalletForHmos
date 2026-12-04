"""行为测试：往激活清单里加一条机制**不认识**的知识，全链要自己接住它。

这条测试守的是「三类知识的消费与传递不靠硬编码」——新增一条 fact / constraint / pattern，
**不改任何通用脚本**，它就该分别到达正确的消费者：

  设计：相关域逐条判它，漏判就点名，来源按激活知识核；
  spec：适用的条目在验收里有 knowledge_refs 承接；
  plan：适用的条目在契约里有实体扛着（must 的 source_ref 指它）；
  下游：义务经 contracts 的 `must.verify` 分派到对应阶段。

用的是平铺维护 Feature：适用性事实写在它原生契约的 `knowledge_facts` 里，不建蓝图、不走 Story。

为什么要有它：判据里凡是写死了域前缀、条目编号、模式名的地方，在现有知识上都测不出来
——现有知识恰好满足那些写死的假设。只有塞一条机制从没见过的知识，才知道它是按数据走的，
还是按当初那几条的样子写的。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from ext_workspace import link_harness_yaml, DEV_EXT, DEV_EXT_ROOT

REPO_ROOT = Path(__file__).resolve().parents[2]
EXT = DEV_EXT
FEATURE = "NK90001"

# 机制没见过的一条约束域、一份事实、一个模式。前缀 NEU 不在任何脚本里。
NEUTRAL_CONSTRAINT = """---
name: 中性域
kind: constraints
form: entries
applies_when: 需求有新增出口时：出口的标识与字段要求
domain: NEU
---

# 中性域

| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |
|---|---|---|---|---|---|---|
| NEU-01 | 中性域的第一条：出口要带一个可回查的标识 | 基线 | 有新增出口 | 出口处生成标识 | 模型：核对生成点 | 无 |
| NEU-02 | 中性域的第二条：重复触发时复用同一个标识 | 基线 | 有重试路径 | 重试复用 | 模型：核对重试分支 | 无 |

## 落法附注

标识由入口生成一次，向后透传；重试不重新生成。
"""

NEUTRAL_FACT = """---
name: neutral-facts
kind: facts
form: facets
applies_when: 设计出口与重试时：本工程已有的出口登记与重试入口
---

# 中性工程画像

## 出口登记

本工程的出口统一登记在中性出口表里。
"""

NEUTRAL_PATTERN = """---
name: neutral-pattern
kind: patterns
form: halves
applies_when: 同一标识要贯穿多个步骤
not_applies_when: 单步完成、无状态贯穿
roles: [标识生成者, 标识消费者]
coordinator_role: 标识生成者
sections:
  - 上篇 · 适用与选型
---

# 中性模式

# 上篇 · 适用与选型

## 适用

多步之间要传同一个标识时适用；单步完成时不适用。

# 下篇 · 结构与落地

## 角色

标识生成者在入口生成标识，标识消费者只读不改。
"""

# 一份与钱包上报协议完全不同的「统计上报」规约：编码是字母加六位、结果只有通过与拒绝、
# 没有取消也没有耗时的节点是合法的；它自己在落法附注里要求单独成节。机制一个字不认识它。
NEUTRAL_REPORTING = """---
name: 中性上报域
kind: constraints
form: entries
domain: NRP
applies_when: 需求涉及对外统计
---

# 中性上报域

| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |
|---|---|---|---|---|---|---|
| NRP-01 | 每个统计点在结果确定时报一条，编码为一个字母加六位数字 | 红线 | 需求涉及对外统计 | 列出统计点与编码 | 模型：核统计点与编码 | 无 |
| NRP-02 | 结果只取通过或拒绝 | 红线 | 需求涉及对外统计 | 逐统计点给出结果 | 模型：核结果取值 | 无 |

## 落法附注

- 命中 NRP-01 的需求，在业务章单独用一节讲统计方案。
- 有的统计点只有「通过」一种结果、也不计时，这是合法的，不补造拒绝或耗时。
"""


ACTIVE = """
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import { pathToFileURL } from 'node:url';
const [root, module] = process.argv.slice(1);
const k = (await import(pathToFileURL(module).href)).activeKnowledge(root);
const rows = [...k.constraints.map(c => ({ ...c, kind: 'constraints' })), ...k.patterns.map(p => ({ ...p, kind: 'patterns' }))]
  .map(c => ({ kind: c.kind, form: c.form, file: c.file, units: c.units, id: c.id ?? null,
    sha: 'sha256:' + crypto.createHash('sha256').update(fs.readFileSync(root + '/doc/extensions/' + c.file)).digest('hex') }));
process.stdout.write(JSON.stringify(rows));
"""

#: 非 CU 维护 Feature 的判断落点：没有蓝图稳定地址，写它契约里的承担对象
TARGET = "contract:neutral-exit"
#: 中性域规约文件：条目引用写 `<它>#<编号>`
REF = "doc/extensions/devops/knowledge/constraints/neutral-domain.md"




def node(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["node", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=90)


def as_url(path: Path) -> str:
    return json.dumps(path.resolve().as_uri())


class NeutralKnowledgeCase(unittest.TestCase):
    """一份工作区：真实扩展 + 三份中性知识，只改 manifest 与知识正文。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        (self.root / "doc").mkdir(parents=True)
        shutil.copytree(DEV_EXT_ROOT, self.root / "doc" / "extensions")
        link_harness_yaml(self.root)
        self.ext = self.root / "doc" / "extensions"

        self.kdir = self.ext / "devops" / "knowledge"
        self.kmanifest = self.kdir / "manifest.yaml"
        # ① 放三份中性知识
        (self.kdir / "constraints" / "neutral-domain.md").write_text(
            NEUTRAL_CONSTRAINT, encoding="utf-8")
        (self.kdir / "facts" / "neutral-facts.md").write_text(
            NEUTRAL_FACT, encoding="utf-8")
        (self.kdir / "design-patterns" / "neutral-pattern.md").write_text(
            NEUTRAL_PATTERN, encoding="utf-8")

        # ② 只在 2.0 业务知识清单 devops/knowledge/manifest.yaml 里加三行——**通用脚本一个字不改**
        text = self.kmanifest.read_text(encoding="utf-8")
        text = text.replace(
            "  - {path: design-patterns/page-interaction.md, enabled: true}",
            "  - {path: design-patterns/page-interaction.md, enabled: true}\n"
            "  - {path: constraints/neutral-domain.md, enabled: true}\n"
            "  - {path: facts/neutral-facts.md, enabled: true}\n"
            "  - {path: design-patterns/neutral-pattern.md, enabled: true}")
        self.kmanifest.write_text(text, encoding="utf-8")

        self.feature_root = self.root / "doc" / "features" / FEATURE
        self.feature_root.mkdir(parents=True)

    # ---- 驱动 ----

    def module(self, name: str) -> Path:
        return self.ext / "devops" / "base" / "hooks" / "shared" / name

    def eval_js(self, expr: str) -> str:
        proc = node("--input-type=module", "-e",
                    f"const k = await import({as_url(self.module('knowledge.mjs'))});"
                    f"const root = {json.dumps(self.root.as_posix())};"
                    f"process.stdout.write(String({expr}));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout.strip()

    def entries(self) -> list[str]:
        return self.eval_js("k.activeKnowledge(root).entries.map(e => e.id).join(',')").split(",")

    #: 激活知识的派生结果按清单与知识正文的内容缓存：同样的知识不再为每条判断起一次 node
    _active: dict[str, list[dict]] = {}

    def active(self) -> list[dict]:
        h = hashlib.sha256()
        for p in [self.ext / "devops" / "knowledge" / "manifest.yaml", *sorted((self.ext / "devops" / "knowledge").rglob("*.md"))]:
            h.update(p.relative_to(self.ext).as_posix().encode())
            h.update(p.read_bytes())
        key = h.hexdigest()
        if key not in NeutralKnowledgeCase._active:
            proc = node("--input-type=module", "-e", ACTIVE, str(self.root), str(self.module("knowledge.mjs")))
            self.assertEqual(0, proc.returncode, proc.stderr)
            NeutralKnowledgeCase._active[key] = json.loads(proc.stdout)
        return NeutralKnowledgeCase._active[key]

    def item(self, unit: str, outcome: str, rationale: str, target_refs: list[str] | None = None) -> dict:
        """一条规约条目的适用性：适用的落点默认是中性出口这个承担对象。"""
        return {"unit": unit, "outcome": outcome, "rationale": rationale,
                "target_refs": target_refs if target_refs is not None else ([TARGET] if outcome == "applied" else [])}

    def fact(self, source: str, value: dict) -> dict:
        """一份知识的适用性事实：`source` 是知识文件路径的一段，按激活知识挑出那一份。"""
        s = next(x for x in self.active() if source in x["file"])
        return {"fact_id": f"k-{Path(s['file']).stem}", "subject": f"knowledge:{Path(s['file']).stem}", "value": value,
                "provenance": {"source_kind": "knowledge", "source_ref": f"doc/extensions/{s['file']}",
                               "observed_at": "2026-10-30T00:00:00Z", "evidence_strength": "inferred",
                               "extraction_method": "read_and_apply"}}

    def judged(self, *, neutral: list[dict] | None = None) -> list[dict]:
        """设计的适用性事实：中性域按参数逐条（默认 NEU-01 适用、NEU-02 不适用），其余激活规约整域不涉及，模式没有候选不判。"""
        neutral = neutral if neutral is not None else [
            self.item("NEU-01", "applied", "本需求新增出口，出口在入口生成一次标识并向后透传"),
            self.item("NEU-02", "not_applicable", "本需求没有重试路径，出口只走一次")]
        return [self.fact("neutral-domain", {"knowledge_kind": "constraints", "items": neutral}),
                *[self.fact(s["file"], {"knowledge_kind": "constraints", "outcome": "not_applicable", "rationale": "本需求不涉及这一域"})
                  for s in self.active() if s["kind"] == "constraints" and not Path(s["file"]).stem.startswith("neutral-")]]

    def context(self) -> dict:
        """这一轮的知识输入身份：由产品的 `knowledgeContext` 生成，作者原样写进契约。"""
        proc = node("--input-type=module", "-e",
                    f"const k = await import({as_url(self.module('knowledge-application.mjs'))});"
                    f"process.stdout.write(JSON.stringify(k.knowledgeContext({json.dumps(self.root.as_posix())})));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def write_contracts(self, body: str = "", facts: list[dict] | None = None, context: bool = True) -> None:
        """维护 Feature 的原生契约：适用性事实在 `knowledge_facts`，这一轮的输入身份在 `knowledge_context`（`context` 为假时不写），
        其余按给的正文。"""
        (self.feature_root / "contracts.yaml").write_text(
            "knowledge_facts: " + json.dumps(self.judged() if facts is None else facts, ensure_ascii=False) + "\n"
            + ("knowledge_context: " + json.dumps(self.context(), ensure_ascii=False) + "\n" if context else "") + body,
            encoding="utf-8")

    def hook(self, phase: str) -> str:
        """跑本阶段的 post_check，返回它的消息。"""
        proc = node("--input-type=module", "-e",
                    f"const hook = (await import({as_url(self.ext / 'devops' / 'base' / 'hooks' / phase / 'post_check.mjs')})).default;"
                    f"const out = await hook({{ phase: '{phase}', feature: {json.dumps(FEATURE)},"
                    f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                    "process.stdout.write(JSON.stringify(out));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout or "{}").get("message") or ""

    def knowledge_task(self, action: str = "spec") -> subprocess.CompletedProcess:
        return node(str(self.module("knowledge-task.mjs")), "--project-root", str(self.root), "--feature", FEATURE,
                    "--action", action, "--audience", "author")


#: 挂在中性出口接口上的一条义务：出自 NEU-01 这条适用条目
EXIT_METHOD = ("interfaces:\n  - class: 中性出口接口\n    file: src/exit.ets\n"
               "    methods:\n      - name: emitWithTrace\n")


def must(rule: str, verify: str, source: str = REF, text: str = "入口生成标识并透传给后两步") -> str:
    return (f"          - text: {text}\n            source_ref: {source}#{rule}\n            verify: {verify}\n")


class _RuleTextHandoverCase(NeutralKnowledgeCase):
    """规约原文按路径送达的共享建场基座（不含 test_*，供默认目录与自定义扩展目录各自独立继承）。"""

    def setUp(self) -> None:
        super().setUp()
        (self.ext / "devops" / "knowledge" / "constraints" / "neutral-reporting.md").write_text(
            NEUTRAL_REPORTING, encoding="utf-8")
        manifest = self.ext / "devops" / "knowledge" / "manifest.yaml"
        text = manifest.read_text(encoding="utf-8")
        manifest.write_text(text.replace(
            "  - {path: constraints/neutral-domain.md, enabled: true}",
            "  - {path: constraints/neutral-domain.md, enabled: true}\n"
            "  - {path: constraints/neutral-reporting.md, enabled: true}"), encoding="utf-8")


class TheRuleTextIsHandedOverByPath(_RuleTextHandoverCase):
    """规约原文按路径送到作者与审查者手里——**从激活清单派生，不认域名**。

    「要不要单独成节」「结果有哪几种」由规约原文自己说，机制只负责把原文送到；
    换一个编码格式、结果集合都不同的上报规约，通用层一行不改照样送到。
    """

    def test_the_task_package_lists_every_active_rule_file(self) -> None:
        """索引列出每份激活规约；还没有判断时起步原文都送，已有判断时只送判过的（连附注），没判过的只在索引里。"""
        proc = self.knowledge_task("plan")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("doc/extensions/devops/knowledge/constraints/neutral-reporting.md", proc.stdout)
        self.assertIn("NRP-01", proc.stdout)
        self.assertIn("有的统计点只有「通过」一种结果", proc.stdout, "还没判断时起步原文没送")
        self.write_contracts()
        proc = self.knowledge_task("plan")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("有的统计点只有「通过」一种结果", proc.stdout, "没判过的规约也送了正文")
        self.write_contracts(facts=[*self.judged(), self.fact("neutral-reporting", {
            "knowledge_kind": "constraints", "outcome": "not_applicable", "rationale": "本需求没有上报动作"})])
        proc = self.knowledge_task("plan")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("有的统计点只有「通过」一种结果", proc.stdout, "规约原文连附注一起送到")

    def test_the_reviewer_gets_the_same_paths(self) -> None:
        for phase in ("spec", "plan"):
            with self.subTest(phase=phase):
                proc = node("--input-type=module", "-e",
                            f"const m = (await import({as_url(self.module('pre_verifier.mjs'))})).default;"
                            f"const out = await m({{ phase: '{phase}', feature: {json.dumps(FEATURE)},"
                            f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                            "process.stdout.write((out.promptFragments ?? []).join('\\n\\n'));")
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIn("doc/extensions/devops/knowledge/constraints/neutral-reporting.md", proc.stdout)
                self.assertIn("落法附注同样是要求", proc.stdout)

    def test_the_entries_derive_as_written(self) -> None:
        """条目按原文派生：结果集合就是「通过或拒绝」，没被补成别的集合。

        只证明派生不改写内容；知识在真实需求里被怎样应用，归 S4 的成品评价。
        """
        got = json.loads(self.eval_js(
            "JSON.stringify(k.activeKnowledge(root).entries.filter(e => e.prefix === 'NRP')"
            ".map(e => [e.id, e.constraint, e.handling]))"))
        self.assertEqual([["NRP-01", "每个统计点在结果确定时报一条，编码为一个字母加六位数字", "列出统计点与编码"],
                          ["NRP-02", "结果只取通过或拒绝", "逐统计点给出结果"]], got)


class TheRuleTextFollowsTheExtensionDir(_RuleTextHandoverCase):
    """扩展不在默认目录时，送到作者与审查者手里的仍是**实际存在的**原文路径。

    知识加载按 `paths.extension_dir` 找文件；入口若写死默认目录，规则照常加载，
    拿到路径的人却打不开——原文没送到，还看不出来。
    """

    MOVED = "tools/story-ext"

    def setUp(self) -> None:
        super().setUp()
        moved = self.root / self.MOVED
        moved.parent.mkdir(parents=True)
        shutil.move(str(self.ext), str(moved))
        self.ext = moved
        config = json.loads((self.root / "framework.config.json").read_text(encoding="utf-8"))
        config.setdefault("paths", {})["extension_dir"] = self.MOVED
        (self.root / "framework.config.json").write_text(json.dumps(config), encoding="utf-8")

    def listed(self, text: str) -> list[str]:
        return sorted(set(re.findall(r"`([^`\s]+/knowledge/[^`\s]+\.md)`", text)))

    def assert_all_exist(self, text: str) -> None:
        paths = self.listed(text)
        self.assertTrue(paths, "一条原文路径都没列出来")
        self.assertEqual([], [p for p in paths if not (self.root / p).is_file()], "列出了打不开的路径")
        self.assertTrue(all(p.startswith(self.MOVED + "/") for p in paths), paths)

    def test_the_task_package_lists_every_active_rule_file(self) -> None:
        proc = self.knowledge_task()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assert_all_exist(proc.stdout)

    def test_the_reviewer_gets_the_same_paths(self) -> None:
        for phase in ("spec", "plan"):
            with self.subTest(phase=phase):
                proc = node("--input-type=module", "-e",
                            f"const m = (await import({as_url(self.ext / 'devops' / 'base' / 'hooks' / 'shared' / 'pre_verifier.mjs')})).default;"
                            f"const out = await m({{ phase: '{phase}', feature: {json.dumps(FEATURE)},"
                            f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                            "process.stdout.write((out.promptFragments ?? []).join('\\n\\n'));")
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assert_all_exist(proc.stdout)


class TheNewDomainReachesEveryConsumer(NeutralKnowledgeCase):
    """新增一条机制不认识的知识，各环节自己接住它——没有一处要改脚本。"""

    def test_the_new_entries_are_derived(self) -> None:
        """派生先认得它：域前缀、条目、模式都不是写死的。"""
        ids = self.entries()
        self.assertIn("NEU-01", ids)
        self.assertIn("NEU-02", ids)
        self.assertIn("neutral-pattern",
                      self.eval_js("k.activeKnowledge(root).patternIds.join(',')"))

    def test_leaving_the_new_domain_unjudged_is_named(self) -> None:
        """相关域逐条判断认新条目：漏判就点名——这正是「机制不认识」时会静默漏掉的那一类。"""
        self.write_contracts(facts=self.judged(neutral=[self.item("NEU-01", "not_applicable", "本需求没有新增出口")]))
        self.assertIn("相关域没有逐条判断 NEU-02", self.hook("spec"))

    def test_a_complete_judgement_passes(self) -> None:
        self.write_contracts()
        self.assertNotIn("的契约 的事实", self.hook("spec"))

    def test_the_contract_records_this_rounds_knowledge_input(self) -> None:
        """契约记这一轮的知识输入身份：没记、或知识原文之后变了，门禁点名位置与哪份变了；按新的一份重写就过。"""
        self.write_contracts(context=False)
        self.assertIn("没有记知识输入身份（契约顶层 knowledge_context）", self.hook("spec"))
        self.write_contracts()
        self.assertNotIn("knowledge_context", self.hook("spec"))
        domain = self.ext / "devops" / "knowledge" / "constraints" / "neutral-domain.md"
        domain.write_text(domain.read_text(encoding="utf-8") + "\n出口的标识只在入口生成。\n", encoding="utf-8")
        self.assertIn(f"原文变了 {REF}", self.hook("spec"))
        self.write_contracts()
        self.assertNotIn("knowledge_context", self.hook("spec"))

    def test_the_new_pattern_is_a_legal_choice(self) -> None:
        """新模式一登记就能被选——在不在册查的是激活清单，不是一份写死的名单。"""
        chosen = self.fact("neutral-pattern", {"knowledge_kind": "patterns", "outcome": "selected",
                                               "rationale": "标识由入口生成、被后续两步消费，贯穿多步"})
        self.write_contracts(facts=self.judged() + [chosen])
        self.assertNotIn("的契约 的事实", self.hook("spec"))

    def test_an_unregistered_pattern_is_still_refused(self) -> None:
        """反面：没登记进激活清单的模式文件照样不是合法来源。"""
        chosen = self.fact("neutral-pattern", {"knowledge_kind": "patterns", "outcome": "selected", "rationale": "自己想的模式"})
        chosen["provenance"]["source_ref"] = "doc/extensions/devops/knowledge/design-patterns/我自己想的模式.md"
        self.write_contracts(facts=self.judged() + [chosen])
        self.assertIn("不是这一轮激活的知识文件", self.hook("spec"))



class ThePlanSideReadsTheSameSource(NeutralKnowledgeCase):
    """plan 侧读同一份判断——中性域的适用条目要在契约里有实体扛着，must 认得回它。"""

    def test_a_judgement_carried_by_an_entity_passes(self) -> None:
        self.write_contracts(EXIT_METHOD + "        must:\n" + must("NEU-01", "ut"))
        message = self.hook("plan")
        self.assertNotIn("没有实体扛着", message)
        self.assertNotIn("不是本施工单位承接的适用规约条目", message)

    def test_a_judgement_with_no_entity_is_named(self) -> None:
        """适用却没人扛：知识在设计阶段就丢了。"""
        self.write_contracts(EXIT_METHOD)
        self.assertIn("判定适用的 NEU-01（devops/knowledge/constraints/neutral-domain.md", self.hook("plan"))

    def test_the_retired_files_object_carries_nothing(self) -> None:
        """1.x 把义务挂在 files 对象上；2.0 的 files 只是预测的实现文件（原生读取时规整成路径）：
        挂在上面的义务不算有实体承担，对应的判断被点名。"""
        self.write_contracts("files:\n  - path: src/exit.ets\n    must:\n" + must("NEU-01", "ut").replace("          ", "      "))
        self.assertIn("判定适用的 NEU-01（devops/knowledge/constraints/neutral-domain.md", self.hook("plan"), "files 对象上的义务被当成了实体承担")

    def test_an_obligation_outside_the_judgement_is_named(self) -> None:
        """反过来也不许多出来：不适用的条目上挂义务，两处说法对不上。"""
        self.write_contracts(EXIT_METHOD + "        must:\n" + must("NEU-01", "ut") + must("NEU-02", "ut", text="重试复用同一个标识"))
        self.assertIn(f"must 出自 {REF}#NEU-02，它不是本施工单位承接的适用规约条目", self.hook("plan"))


class TheObligationReachesTheDownstream(NeutralKnowledgeCase):
    """约束的消费者不止 plan —— `must.verify` 是四阶段分派的单源。

    这一条验的是**分派不按编号前缀写死**：机制从没见过 NEU 这个域，
    但只要契约里挂着它、`verify` 写了 `ut`，ut 阶段就该把它当成本阶段的义务。
    """

    def ut_check(self, verify: str) -> str:
        self.write_contracts(EXIT_METHOD + "        must:\n" + must("NEU-01", verify))
        (self.feature_root / "ut").mkdir(parents=True, exist_ok=True)
        return self.hook("ut")

    def test_the_new_rule_is_dispatched_to_ut(self) -> None:
        """挂了 verify: ut 的中性条目，ut 阶段认它——报错点名的是 NEU-01。"""
        message = self.ut_check("ut")
        self.assertIn("NEU-01", message, f"ut 阶段没把中性域的义务列进来——分派按编号前缀写死了：{message}")

    def test_a_rule_for_another_phase_is_not_claimed_here(self) -> None:
        """反面：verify 写的是别的阶段，ut 就不该认领它。"""
        self.assertNotIn("NEU-01", self.ut_check("device"))


class TheAcceptanceBridgeKeepsEveryEntry(NeutralKnowledgeCase):
    """acceptance 桥接一对多：同一条规约的多个验收条目逐条核，不能只留最后一条。

    旧实现 `Map.set(rule, 单条)` 在同 rule 多条 AC 时静默只留最后一条——
    作者桥接了两条，下游只验一条。解析失败也要接住报出来，不能当空集合放行。
    """

    BRIDGE = f"    knowledge_refs: [{REF}#NEU-01]\n"

    def write_acceptance(self, text: str) -> None:
        (self.feature_root / "acceptance.yaml").write_text(text, encoding="utf-8")

    def cover(self, ids: list[str]) -> None:
        """UT 侧的覆盖证据：报告文件里出现这些编号就算覆盖到。"""
        report = self.feature_root / "ut" / "reports"
        report.mkdir(parents=True, exist_ok=True)
        (report / "ac-coverage.json").write_text(json.dumps(ids), encoding="utf-8")

    def ut_message(self) -> str:
        self.write_contracts(EXIT_METHOD + "        must:\n" + must("NEU-01", "ut"))
        (self.feature_root / "ut").mkdir(parents=True, exist_ok=True)
        return self.hook("ut")

    def acceptance_with(self, body: str) -> str:
        return ("criteria:\n"
                "  - id: AC-1\n" + self.BRIDGE + "    description: 正常路径拿到标识\n"
                "  - id: AC-2\n" + self.BRIDGE + "    description: 重试路径复用同一标识\n") + body

    def test_two_entries_same_rule_must_both_be_covered(self) -> None:
        """同 rule 的 AC-1/AC-2 只覆盖第二条：第一条必须被点名。"""
        self.write_acceptance(self.acceptance_with(""))
        self.cover(["AC-2"])
        message = self.ut_message()
        self.assertIn("AC-1", message, f"只验最后一条的话 AC-1 就静默溜了：{message}")
        self.assertNotIn("AC-2 在 UT 侧找不到覆盖证据", message)

    def test_both_entries_covered_and_plain_business_ac_not_flagged(self) -> None:
        """两条全覆盖通过；没有 knowledge_refs 的普通业务验收不误报。"""
        self.write_acceptance(self.acceptance_with("  - id: AC-9\n    description: 与规约无关的普通业务验收点\n"))
        self.cover(["AC-1", "AC-2"])
        message = self.ut_message()
        self.assertNotIn("找不到覆盖证据", message)
        self.assertNotIn("AC-9", message)
        self.assertNotIn("没写 id", message)

    def test_an_entry_from_another_file_does_not_count(self) -> None:
        """同编号、出自别的规约文件的条目不算承接这一条义务：按「知识文件 + 编号」认。"""
        self.write_acceptance("criteria:\n  - id: AC-1\n    knowledge_refs: [doc/extensions/devops/knowledge/constraints/neutral-other.md#NEU-01]\n")
        self.cover(["AC-1"])
        self.assertIn(f"没有 knowledge_refs 列着 {REF}#NEU-01 的验收条目", self.ut_message())

    def test_the_retired_bridge_fields_are_named(self) -> None:
        self.write_acceptance("criteria:\n  - id: AC-1\n    knowledge_rule: NEU-01\n    knowledge_decision_id: k-neu-01\n")
        self.assertIn("写的是 knowledge_rule / knowledge_decision_id", self.ut_message())

    def test_an_entry_without_an_id_is_named(self) -> None:
        """按编号回查覆盖证据的前提是有编号——缺 id 要逐条点名。"""
        self.write_acceptance("criteria:\n  - id: AC-1\n" + self.BRIDGE + "  -" + self.BRIDGE[3:])
        self.cover(["AC-1"])
        self.assertIn("没写 id", self.ut_message())

    def test_a_bare_reference_is_refused_not_wrapped(self) -> None:
        """knowledge_refs 写成一个字符串：下游按列表分派，报错，不悄悄包成列表。"""
        self.write_acceptance(f"criteria:\n  - id: AC-1\n    knowledge_refs: {REF}#NEU-01\n")
        self.assertIn("knowledge_refs 不是条目引用列表", self.ut_message())

    def test_a_broken_acceptance_is_surfaced_not_treated_as_empty(self) -> None:
        """解析失败接住报出来——当空集合放行，义务就全部静默失去验收条目。"""
        self.write_acceptance("criteria:\n - id: x\n  bad: [\n")
        self.assertIn("解析失败", self.ut_message())

    def test_a_section_that_is_not_a_list_is_named(self) -> None:
        """集合写成一句话：原生读规格时点名是哪个集合，扩展照样报义务没有验收承接，不当空集合放行。"""
        self.write_acceptance("criteria: 还没写\n")
        message = self.ut_message()
        self.assertIn("$.criteria: 类型不符：期望 array", message)
        self.assertIn(f"没有 knowledge_refs 列着 {REF}#NEU-01", message)

    def test_a_bare_value_row_is_named(self) -> None:
        """条目写成裸值：原生读规格时点名是哪一条并剔除，其余条目照常核。"""
        self.write_acceptance("criteria:\n  - id: AC-1\n" + self.BRIDGE + "  - 只写了一句话\n")
        message = self.ut_message()
        self.assertIn("$.criteria[1]: 类型不符：期望 object", message)

    def test_an_empty_reference_list_is_named(self) -> None:
        """`knowledge_refs: []` 与「没写这个字段」不是一回事：后者是普通业务验收。"""
        self.write_acceptance("criteria:\n  - id: AC-1\n" + self.BRIDGE + "  - id: AC-2\n    knowledge_refs: []\n")
        message = self.ut_message()
        self.assertIn("knowledge_refs 不是条目引用列表", message)
        self.assertIn("AC-2", message)

    def test_boundaries_count_for_spec_and_ut_alike(self) -> None:
        """spec 核桥接、UT/testing 按桥接分派，读的是同一组集合：criteria + boundaries。"""
        self.write_acceptance("boundaries:\n  - id: BD-1\n" + self.BRIDGE)
        self.cover(["BD-1"])
        message = self.ut_message()
        self.assertNotIn("门禁按它把验收条目认回", message, f"boundaries 的条目该计入 UT 桥：{message}")
        self.assertNotIn("没有验收条目承接", self.hook("spec"), "boundaries 的条目该计入 spec 的桥")

    def test_spec_names_a_judgement_the_acceptance_does_not_carry(self) -> None:
        self.write_contracts()
        self.write_acceptance("criteria:\n  - id: AC-9\n    description: 普通业务验收\n")
        self.assertIn("判定适用的 NEU-01（devops/knowledge/constraints/neutral-domain.md）由本施工单位承接，没有验收条目承接", self.hook("spec"))


#: 另一份规约里也有 NEU-01：编号相同、来源不同，要求实机证据
OTHER_CONSTRAINT = """---
name: 中性另一域
kind: constraints
form: entries
applies_when: 需求有新增出口时：出口的实机表现
domain: NEU
---

# 中性另一域

| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |
|---|---|---|---|---|---|---|
| NEU-01 | 另一域的同号条目：出口在弱网下也要给出结果 | 基线 | 有新增出口 | 弱网下给出结果 | 模型：核对超时分支。实机：弱网走查 | 无 |
"""


class TheSameIdFromTwoFiles(NeutralKnowledgeCase):
    """两份规约都有 NEU-01：激活照常，判断与义务按「来源文件 + 编号」认，各自按自己那一条的执行体核 verify。"""

    def setUp(self) -> None:
        super().setUp()
        (self.ext / "devops" / "knowledge" / "constraints" / "neutral-other.md").write_text(OTHER_CONSTRAINT, encoding="utf-8")
        manifest = self.ext / "devops" / "knowledge" / "manifest.yaml"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace(
            "  - {path: constraints/neutral-domain.md, enabled: true}\n",
            "  - {path: constraints/neutral-domain.md, enabled: true}\n  - {path: constraints/neutral-other.md, enabled: true}\n"), encoding="utf-8")

    def test_both_files_load(self) -> None:
        got = json.loads(self.eval_js("JSON.stringify(k.activeKnowledge(root).entries.filter(e => e.id === 'NEU-01').map(e => e.file))"))
        self.assertEqual(["devops/knowledge/constraints/neutral-domain.md", "devops/knowledge/constraints/neutral-other.md"], sorted(got))

    def test_each_must_follows_its_own_source(self) -> None:
        other = self.fact("neutral-other", {"knowledge_kind": "constraints",
                                            "items": [self.item("NEU-01", "applied", "出口要在弱网下给结果")]})
        facts = [other, *[f for f in self.judged() if "neutral-other" not in f["provenance"]["source_ref"]]]
        self.write_contracts(
            "interfaces:\n  - class: 中性出口接口\n    file: src/exit.ets\n    methods:\n"
            "      - name: emitWithTrace\n        must:\n" + must("NEU-01", "review")
            + "      - name: emitOnWeakNetwork\n        must:\n"
            + must("NEU-01", "review", "doc/extensions/devops/knowledge/constraints/neutral-other.md", "弱网下给出结果"),
            facts=facts)
        message = self.hook("plan")
        self.assertNotIn("emitWithTrace 的 NEU-01", message, "中性域的 NEU-01 只要模型证据，review 就够")
        self.assertIn("emitOnWeakNetwork 的 NEU-01 标了 verify: review，而该规约声明要「实机」证据", message)
        self.assertNotIn("一份知识一条适用性事实", message)


if __name__ == "__main__":
    unittest.main()
