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


def must(rule: str, verify: str, source: str = REF, text: str = "入口生成标识并透传给后两步") -> str:
    return (f"          - text: {text}\n            source_ref: {source}#{rule}\n            verify: {verify}\n")


class _RuleTextHandoverCase(NeutralKnowledgeCase):
    """规约原文按路径送达的共享建场基座（不含 test_*，供自定义扩展目录继承）。"""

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
        """D1/D9：扩展搬到自定义目录后，作者任务与独审提示按登记读到同一批现存原件；新域的路径、条目标识与原文从登记文件现读，
        登记了没启用与没登记的知识都不进任务包；读任务与独审不造回默认扩展目录。"""
        kdir = self.ext / "devops" / "knowledge"
        manifest = kdir / "manifest.yaml"
        # 两份未激活的知识：一份登记了没启用，一份只在目录里；都不该被任何消费者读到
        (kdir / "constraints" / "neutral-draft.md").write_text(
            "---\nname: 中性草稿域\nkind: constraints\nform: entries\napplies_when: 草稿\ndomain: NRD\n---\n\n"
            "# 中性草稿域\n\n| 编号 | 约束 | 强制力 | 命中条件 | 处置 | 验证（执行体） | 探针 |\n"
            "|---|---|---|---|---|---|---|\n| NRD-01 | 草稿条目 | 基线 | 草稿 | 草稿 | 模型：草稿 | 无 |\n", encoding="utf-8")
        (kdir / "facts" / "unregistered-facts.md").write_text(
            "---\nname: unregistered-facts\nkind: facts\nform: facets\napplies_when: 没登记\n---\n\n"
            "# 没登记的事实\n\n## 面\n\nUNREGISTERED_FACT_MARKER\n", encoding="utf-8")
        manifest.write_text(manifest.read_text(encoding="utf-8").replace(
            "  - {path: constraints/neutral-reporting.md, enabled: true}",
            "  - {path: constraints/neutral-reporting.md, enabled: true}\n"
            "  - {path: constraints/neutral-draft.md, enabled: false}"), encoding="utf-8")
        active = re.findall(r"-\s*\{path:\s*([^,}]+),\s*enabled:\s*true\}", manifest.read_text(encoding="utf-8"))
        self.assertIn("constraints/neutral-reporting.md", active)
        self.assertNotIn("constraints/neutral-draft.md", active)
        expected = {f"{self.MOVED}/devops/knowledge/{p}" for p in active}
        knowledge_paths = lambda text: {p for p in self.listed(text) if p.startswith(f"{self.MOVED}/devops/knowledge/")}  # noqa: E731
        absent = ("neutral-draft.md", "NRD-01", "unregistered-facts.md", "UNREGISTERED_FACT_MARKER")
        # 新域的条目标识与原文按登记文件现读，不在测试里写死
        new_domain = f"{self.MOVED}/devops/knowledge/constraints/neutral-reporting.md"
        front, body = (self.root / new_domain).read_text(encoding="utf-8").split("\n---\n", 1)
        name = re.search(r"^name:\s*(.+)$", front, re.M).group(1).strip()
        ids = re.findall(r"^\| ([A-Z][A-Z0-9]*-\d{2}) \|", body, re.M)
        self.assertTrue(ids, "登记的新域文件里没有条目")

        # 作者任务：登记启用的每一份都在，路径在自定义目录里真的打得开
        proc = self.knowledge_task()
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assert_all_exist(proc.stdout)
        self.assertEqual(expected, knowledge_paths(proc.stdout))
        index = next(line for line in proc.stdout.splitlines() if line.startswith(f"- `{new_domain}` "))
        self.assertIn(f"· {name}（knowledge，entries）· 单元：{'、'.join(ids)} ·", index)
        self.assertIn(body.strip(), proc.stdout)
        for word in absent:
            self.assertNotIn(word, proc.stdout, word)

        # 独审（spec 与 plan）拿的是同一个包：同一批现存原件、同一份新域原文；落盘的完整对照表就是它指针里的那一份
        for phase in ("spec", "plan"):
            ver = node("--input-type=module", "-e",
                       f"const m = (await import({as_url(self.ext / 'devops' / 'base' / 'hooks' / 'shared' / 'pre_verifier.mjs')})).default;"
                       f"const out = await m({{ phase: '{phase}', feature: {json.dumps(FEATURE)},"
                       f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                       "process.stdout.write((out.promptFragments ?? []).join('\\n\\n'));")
            self.assertEqual(0, ver.returncode, ver.stderr)
            m_ptr = re.search(r"完整对照表路径：`([^`]+)`", ver.stdout)
            self.assertIsNotNone(m_ptr, f"{phase} 独审注入没给完整对照表指针")
            table = self.root / m_ptr.group(1)
            self.assertEqual(re.search(r"完整对照表 SHA-256：`sha256:([0-9a-f]{64})`", ver.stdout).group(1),
                             hashlib.sha256(table.read_bytes()).hexdigest())
            full = ver.stdout + "\n" + table.read_text(encoding="utf-8")
            self.assert_all_exist(full)
            self.assertEqual(expected, knowledge_paths(full))
            self.assertIn(body.strip(), full)
            for word in absent:
                self.assertNotIn(word, full, (phase, word))
        self.assertFalse((self.root / "doc" / "extensions").exists(), "读取造出了默认扩展目录")


class S05ScenarioDispatchAndNativeStructuralMapping(NeutralKnowledgeCase):
    """S05 09：同一规约下按每条 AC 的 ut_layer（unit/device/both）分派 + 原生结构映射替代目录搜号。"""

    def _hook_raw(self, phase: str) -> dict:
        proc = node("--input-type=module", "-e",
                    f"const hook = (await import({as_url(self.ext / 'devops' / 'base' / 'hooks' / phase / 'post_check.mjs')})).default;"
                    f"const out = await hook({{ phase: '{phase}', feature: {json.dumps(FEATURE)},"
                    f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                    "process.stdout.write(JSON.stringify(out));")
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout or "{}")

    def _run_pre(self, phase: str) -> str:
        ver = node("--input-type=module", "-e",
                   f"const m = (await import({as_url(self.ext / 'devops' / 'base' / 'hooks' / 'shared' / 'pre_verifier.mjs')})).default;"
                   f"const out = await m({{ phase: '{phase}', feature: {json.dumps(FEATURE)},"
                   f" projectRoot: {json.dumps(self.root.as_posix())} }});"
                   "process.stdout.write((out.promptFragments ?? []).join('\\n\\n'));")
        self.assertEqual(0, ver.returncode, ver.stderr)
        m_ptr = re.search(r"完整对照表路径：`([^`]+)`", ver.stdout)
        return ver.stdout + ("\n" + (self.root / m_ptr.group(1)).read_text(encoding="utf-8") if m_ptr else "")

    def test_ut_and_testing_dispatch_by_ac_layer_and_use_native_structural_readers(self) -> None:
        self.write_contracts(
            "schema_version: '1.0'\n"
            f"feature: {FEATURE}\n"
            "modules:\n"
            "  - name: entry\n"
            "    package_path: entry\n"
            "    layer: 01-Entry\n"
            "    type: hap\n"
            "interfaces:\n"
            "  - class: NeutralService\n"
            "    file: entry/src/main/ets/NeutralService.ets\n"
            "    methods:\n"
            "      - name: runFlow\n"
            "        must:\n"
            f"{must('NEU-01', 'both')}",
        )
        (self.feature_root / "acceptance.yaml").write_text(
            "schema_version: '1.0'\n"
            f"feature: {FEATURE}\n"
            "criteria:\n"
            "  - id: AC-001\n"
            "    scenario: 单测场景\n"
            "    expected: 透传标识\n"
            "    ut_layer: unit\n"
            f"    knowledge_refs: ['{REF}#NEU-01']\n"
            "  - id: AC-002\n"
            "    scenario: 实机场景\n"
            "    expected: 页面呈现标识\n"
            "    ut_layer: device\n"
            f"    knowledge_refs: ['{REF}#NEU-01']\n"
            "  - id: AC-003\n"
            "    scenario: 双侧场景\n"
            "    expected: 单测与实机均可观察\n"
            "    ut_layer: both\n"
            f"    knowledge_refs: ['{REF}#NEU-01']\n",
            encoding="utf-8",
        )

        # 1) Testing：未建 test-plan.md → 显式 skipped 且 ok=True
        t_no_plan = self._hook_raw("testing")
        self.assertTrue(t_no_plan["ok"], t_no_plan)
        self.assertIn("testing/test-plan.md 尚未建立", "\n".join(t_no_plan.get("promptFragments") or []), t_no_plan)

        # 2) Testing：散文里裸提 AC-002 / AC-003 而无结构化「关联 AC」列 → 判零映射 FAIL，且不索要 unit 专属 AC-001；不含「最后一道关」动态断语
        plan_file = self.feature_root / "testing" / "test-plan.md"
        plan_file.parent.mkdir(parents=True, exist_ok=True)
        plan_file.write_text("# 测试计划\n\n散文提到 AC-002 与 AC-003，未建结构化用例表。\n", encoding="utf-8")
        t_prose = self._hook_raw("testing")
        self.assertFalse(t_prose["ok"], t_prose)
        self.assertIn("零映射", t_prose["message"])
        self.assertIn("AC-002", t_prose["message"])
        self.assertIn("AC-003", t_prose["message"])
        self.assertNotIn("最后一道关", t_prose["message"])
        self.assertNotIn("验收条目 AC-001", t_prose["message"])
        self.assertIn("AC-001(ut_layer=unit)", t_prose["message"])

        # 3) Testing：结构化「关联 AC」列绑定 AC-002、AC-003 → 通过，且 pre_verifier 呈现分派与分开的实体义务（不伪造实体归属）
        plan_file.write_text(
            "# 测试计划\n\n## 测试用例\n\n"
            "| 用例编号 | 用例名称 | 关联 AC |\n|---|---|---|\n"
            "| TC-001 | 实机核对 | AC-002, AC-003 |\n",
            encoding="utf-8",
        )
        t_ok = self._hook_raw("testing")
        self.assertTrue(t_ok["ok"], t_ok)
        t_pre = self._run_pre("testing")
        self.assertIn("AC-002", t_pre)
        self.assertIn("AC-003", t_pre)
        self.assertIn("从本场景的动作和结果核对由哪个实体承担", t_pre)
        self.assertIn("各规约来源在契约中的现有实体义务", t_pre)
        self.assertIn("AC-001(ut_layer=unit)", t_pre)

        # 4) UT：在旧报告 ut/reports/ac-coverage.json 伪造 AC-001/AC-003 仍被原生结构读口判零匹配 FAIL，且不索要 device 专属 AC-002
        cov_file = self.feature_root / "ut" / "reports" / "ac-coverage.json"
        cov_file.parent.mkdir(parents=True, exist_ok=True)
        cov_file.write_text(json.dumps({"covered": ["AC-001", "AC-003"]}), encoding="utf-8")
        ut_fake = self._hook_raw("ut")
        self.assertFalse(ut_fake["ok"], ut_fake)
        self.assertIn("AC-001", ut_fake["message"])
        self.assertIn("AC-003", ut_fake["message"])
        self.assertIn("原生 UT 结构映射中零匹配", ut_fake["message"])
        self.assertNotIn("验收条目 AC-002", ut_fake["message"])
        self.assertIn("AC-002(ut_layer=device)", ut_fake["message"])

        # 5) UT：在模块 src/ohosTest/ets/test 下写入真实带 [AC-001] / [AC-003] 的测试用例 → 原生 readUtAcceptanceCases 识别正式映射并通过
        ut_src = self.root / "entry" / "src" / "ohosTest" / "ets" / "test" / "NeutralService.test.ets"
        ut_src.parent.mkdir(parents=True, exist_ok=True)
        ut_src.write_text(
            "import { describe, it, expect } from '@ohos/hypium';\n"
            "export default function neutralTest() {\n"
            "  describe('NeutralService', () => {\n"
            "    it('runs flow [AC-001]', 0, () => { expect(1).assertEqual(1); });\n"
            "    it('runs dual [AC-003]', 0, () => { expect(1).assertEqual(1); });\n"
            "  });\n"
            "}\n",
            encoding="utf-8",
        )
        ut_ok = self._hook_raw("ut")
        self.assertTrue(ut_ok["ok"], ut_ok)
        ut_pre = self._run_pre("ut")
        self.assertIn("AC-001", ut_pre)
        self.assertIn("AC-003", ut_pre)
        self.assertIn("从本场景的动作和结果核对由哪个实体承担", ut_pre)
        self.assertIn("AC-002(ut_layer=device)", ut_pre)

        # 6) S05 同源对照：按来源取 AC 并集、同号异源不混并、verify=review 不派自动化单测、非原生 ut_layer=manual 拦截、不伪造实体归属
        ob_mod = as_url(self.module("obligations.mjs"))
        replay_js = (
            f"const ob = await import({ob_mod});\n"
            "const run = (contracts, acceptance) => {\n"
            "  const obs = ob.obligationsFromContracts(contracts);\n"
            "  return { ut: ob.dispatchAcceptanceScenarios(obs, acceptance, 'ut'), testing: ob.dispatchAcceptanceScenarios(obs, acceptance, 'testing') };\n"
            "};\n"
            "const R1 = 'doc/extensions/devops/knowledge/rules.md#RULE-1';\n"
            "const R2 = 'doc/extensions/devops/knowledge/other.md#RULE-1';\n"
            "const c4 = run({ interfaces: [{ class: 'Session', methods: [{ name: 'reuseCache', must: [{ text: 'reuse', source_ref: R1, verify: 'ut' }] }, { name: 'resetCache', must: [{ text: 'reset', source_ref: R1, verify: 'ut' }] }] }] },\n"
            "  { criteria: [{ id: 'AC-001', ut_layer: 'unit', knowledge_refs: [R1] }, { id: 'AC-005', ut_layer: 'unit', knowledge_refs: [R1] }], boundaries: [] });\n"
            "const c6 = run({ interfaces: [{ class: 'Session', methods: [{ name: 'observeDevice', must: [{ text: 'obs', source_ref: R1, verify: 'review' }] }] }] },\n"
            "  { criteria: [{ id: 'AC-004', ut_layer: 'device', knowledge_refs: [R1] }], boundaries: [] });\n"
            "const c7 = run({ interfaces: [{ class: 'Session', methods: [{ name: 'observeDevice', must: [{ text: 'obs', source_ref: R1, verify: 'device' }] }] }] },\n"
            "  { criteria: [{ id: 'AC-006', ut_layer: 'manual', knowledge_refs: [R1] }], boundaries: [] });\n"
            "const cSameId = run({ interfaces: [{ class: 'Session', methods: [{ name: 'a', must: [{ text: 'a', source_ref: R1, verify: 'ut' }] }, { name: 'b', must: [{ text: 'b', source_ref: R2, verify: 'ut' }] }] }] },\n"
            "  { criteria: [{ id: 'AC-010', ut_layer: 'unit', knowledge_refs: [R1, R2] }], boundaries: [] });\n"
            "const cOmitted = run({ interfaces: [{ class: 'Session', methods: [{ name: 'a', must: [{ text: 'a', source_ref: R1, verify: 'ut' }] }] }] },\n"
            "  { criteria: [{ id: 'AC-011', knowledge_refs: [R1] }], boundaries: [] });\n"
            "const cZeroSide = run({ interfaces: [{ class: 'Session', methods: [{ name: 'a', must: [{ text: 'a', source_ref: R1, verify: 'ut' }] }] }] },\n"
            "  { criteria: [{ id: 'AC-012', ut_layer: 'device', device_focus: '人工现场核验', knowledge_refs: [R1] }], boundaries: [] });\n"
            "process.stdout.write(JSON.stringify({ c4, c6, c7, cSameId, cOmitted, cZeroSide }));\n"
        )
        rp = node("--input-type=module", "-e", replay_js)
        self.assertEqual(0, rp.returncode, rp.stderr)
        rd = json.loads(rp.stdout)
        # Multi-entity same-side -> unique per (sourceRef, id), NO fabricated entityPath, NO dead relevant/wanted[].obligations!
        self.assertNotIn("relevant", rd["c4"]["ut"], rd["c4"])
        self.assertEqual(["AC-001", "AC-005"], [w["id"] for w in rd["c4"]["ut"]["wanted"]], rd["c4"])
        for w in rd["c4"]["ut"]["wanted"]:
            self.assertNotIn("entityPath", w, w)
            self.assertNotIn("obligations", w, w)
        # verify=review only -> neither ut nor testing wants automated test
        self.assertEqual(([], [], [], []), (rd["c6"]["ut"]["wanted"], rd["c6"]["ut"]["problems"], rd["c6"]["testing"]["wanted"], rd["c6"]["testing"]["problems"]), rd["c6"])
        # Non-native ut_layer=manual -> rejected with explicit problem
        self.assertTrue(any("非原生 ut_layer=manual" in p for p in rd["c7"]["testing"]["problems"]), rd["c7"])
        # Same AC ID across two different sourceRefs -> BOTH preserved (unique by sourceRef + id)
        self.assertEqual(2, len(rd["cSameId"]["ut"]["wanted"]), rd["cSameId"])
        # Omitted ut_layer -> legal fallback to must.verify with explicit fallbackBasis
        self.assertEqual(["AC-011"], [w["id"] for w in rd["cOmitted"]["ut"]["wanted"]], rd["cOmitted"])
        self.assertEqual("must.verify", rd["cOmitted"]["ut"]["wanted"][0].get("fallbackBasis"), rd["cOmitted"])
        # Same-source AC all on device side while must.verify=ut -> NO hard error on UT; explicit zero-dispatched note + obligationsBySource preserved
        self.assertEqual([], rd["cZeroSide"]["ut"]["wanted"], rd["cZeroSide"])
        self.assertEqual([], rd["cZeroSide"]["ut"]["problems"], rd["cZeroSide"])
        self.assertTrue(any("本侧零分派来源" in s["what"] for s in rd["cZeroSide"]["ut"]["skipped"]), rd["cZeroSide"])
        self.assertEqual(1, len(rd["cZeroSide"]["ut"]["obligationsBySource"]), rd["cZeroSide"])
        self.assertEqual(["AC-012"], [w["id"] for w in rd["cZeroSide"]["testing"]["wanted"]], rd["cZeroSide"])

        # 7) must.verify=ut 但同源 AC 为 ut_layer=device（含人工 TC）→ UT 不判整源硬错而输出未分派与待核实体责任，实机侧在 test-plan.md 核对
        self.write_contracts(
            "schema_version: '1.0'\n"
            f"feature: {FEATURE}\n"
            "interfaces:\n"
            "  - class: NeutralService\n"
            "    file: entry/src/main/ets/NeutralService.ets\n"
            "    methods:\n"
            "      - name: runFlow\n"
            "        must:\n"
            f"{must('NEU-01', 'ut')}",
        )
        (self.feature_root / "acceptance.yaml").write_text(
            "schema_version: '1.0'\n"
            f"feature: {FEATURE}\n"
            "criteria:\n"
            "  - id: AC-002\n"
            "    scenario: 仅设备人工核验\n"
            "    expected: 实机手动观察到标识\n"
            "    ut_layer: device\n"
            "    device_focus: 人工现场观察页面呈现\n"
            f"    knowledge_refs: ['{REF}#NEU-01']\n",
            encoding="utf-8",
        )
        ut_zero = self._hook_raw("ut")
        self.assertTrue(ut_zero["ok"], ut_zero)
        self.assertIn("本侧零分派来源（待核实体责任）", "\n".join(ut_zero.get("promptFragments") or []), ut_zero)
        ut_zero_pre = self._run_pre("ut")
        self.assertIn("逐条读当前验收，以每条场景的验证层和关注点安排验证。", ut_zero_pre)
        self.assertIn("先核当前签发 subject 和实际受审原件。按本次适用义务判断覆盖，写明实际调用、场景结果、可回查原件及缺证影响。", ut_zero_pre)
        self.assertIn("本侧零分派来源（待核实体责任）", ut_zero_pre)
        # Testing side verifies AC-002 against test-plan.md (and manual TC stays device layer)!
        plan_file.write_text("# 测试计划\n\n## 测试用例\n\n| 用例编号 | 用例名称 | 关联 AC | 验证方式 |\n|---|---|---|---|\n| TC-001 | 仅其他 | AC-999 | 人工 |\n", encoding="utf-8")
        t_catch = self._hook_raw("testing")
        self.assertFalse(t_catch["ok"], t_catch)
        self.assertIn("AC-002", t_catch["message"])
        plan_file.write_text("# 测试计划\n\n## 测试用例\n\n| 用例编号 | 用例名称 | 关联 AC | 验证方式 |\n|---|---|---|---|\n| TC-001 | 人工核验标识 | AC-002 | 人工 |\n", encoding="utf-8")
        t_manual_ok = self._hook_raw("testing")
        self.assertTrue(t_manual_ok["ok"], t_manual_ok)
        # 校验 S05 文案与 overlay 同步：退掉「最后一道关」与「must.verify 就是分派单源」
        self.assertNotIn("最后一道关", (self.ext / "devops/base/rules/testing-rules.overlay.yaml").read_text(encoding="utf-8"))
        for ph in ("ut", "testing"):
            self.assertNotIn("must.verify 就是分派单源", (self.ext / f"devops/base/hooks/{ph}/author.md").read_text(encoding="utf-8"))
            self.assertIn("逐条读当前验收，以每条场景的验证层和关注点安排验证。", (self.ext / f"devops/base/hooks/{ph}/author.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
