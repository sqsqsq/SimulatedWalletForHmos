"""真实施工单位的知识承接正常链：蓝图里的适用性事实、设计对象上的义务与模式角色，经原生派生 / 物化 → 阶段解析 → 门禁与审查任务。

用 demo Framework 与夹具蓝图（`wallet-balance-refresh`）在临时工程里走原生入口：蓝图带产品生成的知识输入身份，
规约按域写适用性事实（OBS-02 适用，其余域整域不涉及），决策树模式有候选信号时写选中事实，
角色写在承担它的设计对象上（一个落在本施工单位的设计引用内、一个落在别处）；设计对象的契约里带 `must` / `pattern_roles`；
改过蓝图之后按原生的摘要口径更新施工单位的蓝图引用，再冻结范围。

锁的是：原生派生、复用本地物化件时，实体上的义务与角色都还在，并且被 plan 门禁与审查任务实际用上；
施工单位只承担落在自己设计引用内的角色；没有候选信号的模式零判断；测试的转译缓存钩子不改变结果；
设计对象不带验收或契约时由本阶段写出、经实际门禁与原生阶段解析，契约不在而用例权威在时 plan 仍按它对齐。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml


sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_knowledge_task import BLUEPRINT, CU, FIXTURE, IMPACT_BASIS, REQUIREMENT, cu_id, make_project, prepare  # noqa: E402
from ext_workspace import link_framework, DEV_EXT_ROOT  # noqa: E402
import design_fixture  # noqa: E402
import end_target  # noqa: E402
import shared_state  # noqa: E402
import design_kit  # noqa: E402
REPO = Path(__file__).resolve().parents[2]

OBS = "doc/extensions/devops/knowledge/constraints/observability.md"
#: 本施工单位承接的那条适用规约条目
KNOWLEDGE_REF = f"{OBS}#OBS-02"
#: 决策树模式：有候选信号时选中，声明的必需角色都有承担者：节点表落在本施工单位的设计对象上，其余落在别处
DECISION_TREE = "devops/knowledge/design-patterns/decision-tree.md"
PATTERN_REF = f"doc/extensions/{DECISION_TREE}"
MODULE = "view:development/node:wallet-main-module"
#: 运行视图里的设计对象：由承担运行视图的另一个施工单位负责
ELSEWHERE = "view:runtime/node:background-sync"
ELSEWHERE_ROLES = ("上下文", "步骤枚举", "构建与启动")
#: 运行视图原来没有节点：放一个后台同步节点作为另一个施工单位的承担对象
RUNTIME_NODE = ("""    nodes:
      - node_id: background-sync
        owner: wallet-team
        current_state: HomeRepository loads data on page mount.
        target_state: HomeRepository loads data on page mount.
        design_basis_refs:
          - view:logical/node:wallet-balance
        provenance: *a2
        verification_refs:
          - verify:background-sync
""")
#: 蓝图里登记的原生决定；两条待定都引它：一条只引它（承担对象未定），一条连同运行视图一起引（已知落在运行视图）
DECISION = "decision:balance-refresh-policy"


def sha(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def expand_pre_verifier(root: Path, text: str) -> str:
    assert len(text.encode("utf-8")) <= 3072, f"pre_verifier 注入超 3072 B：{len(text.encode('utf-8'))}"
    m = re.search(r"完整对照表路径：`([^`]+)`", text)
    if not m:
        return text
    return text + "\n" + (root / m.group(1)).read_text(encoding="utf-8")


def design(root: Path, with_roles: bool, pattern: str = "selected", elsewhere: bool = False, facts: bool = False,
           pending: bool = False, nested: bool = True, acceptance: bool = True, use_cases: bool = False,
           review: bool = False, bridged: bool = True) -> str | None:
    """改夹具蓝图（按原文插入）：知识输入身份、适用性事实、设计对象契约上的义务与角色；再按原生口径（蓝图原字节的摘要与
    来源指纹）更新施工单位的蓝图引用。`pattern` 是决策树：selected（有候选信号，选中并写角色）/ none（没有候选信号，不判）。
    `elsewhere` 再加两条只落在运行视图上的规约判断（另一个施工单位独有）；`pending` 再加两条待定（见 `UNOWNED`、`PENDING_ELSEWHERE`）；
    `facts` 加两条项目事实 fact-1、fact-10：模块节点的验证引用写 fact-10 与一个合法的裸验收编号，正文提到 fact-1。
    `nested` 为假时模块节点不带机器契约（原生 contracts 投影为 absent，plan 阶段自己写契约），返回拿掉的那段契约原文；
    `acceptance` 为假时模块节点也不带验收（spec 阶段的验收投影为 absent，spec 自己写验收）；
    `use_cases` 给模块节点加一段用例权威（`USE_CASES`），契约不在时它仍是 plan 阶段要对齐的设计权威；
    `review` 再加一条适用的评审动作（`REVIEW_REF`），落点只指原生决定，不产生代码义务；
    `bridged` 为假时模块节点的验收里不写承接 OBS-02 的那一条（`BRIDGED_CRITERION`）。"""
    canonical = root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml"
    old = sha(canonical)
    old_text = canonical.read_text(encoding="utf-8")
    text = old_text
    active = design_kit.active_constraints(root, design_kit.ACCESS)
    judgements = [design_kit.rule_judgement("OBS-02", "applied", "余额刷新是新增的业务过程，刷新失败要记一条可定位的日志")]
    if elsewhere:
        judgements += [design_kit.rule_judgement("OBS-05", "applied", "运行视图上的后台同步要上报结果", [ELSEWHERE]),
                       design_kit.rule_judgement("OBS-06", "not_applicable", "后台同步复用已有事件定义，不新增", [ELSEWHERE])]
    if pending:
        judgements += [design_kit.rule_judgement("OBS-03", "pending", "刷新失败要不要计入运维指标等运维定", [DECISION]),
                       design_kit.rule_judgement("OBS-07", "pending", "后台同步要不要单独采集等运营定", [ELSEWHERE, DECISION])]
    if review:
        judgements.append(design_kit.rule_judgement("DLV-02", "applied", "本需求新增对外开放的签约页，说明文档要归档", [DECISION]))
    if pattern == "selected":
        judgements.append(design_kit.pattern_judgement(DECISION_TREE, "selected", "刷新有多个分支，拆成节点",
                                                       [{"role": "节点表", "target_ref": MODULE},
                                                        *({"role": r, "target_ref": ELSEWHERE} for r in ELSEWHERE_ROLES)]))
    knowledge, attach = design_kit.knowledge_facts(judgements, active, False, acceptance=False)
    runtime = "      - verify:runtime\n    nodes: []\n"
    assert text.count(runtime) == 1
    text = text.replace(runtime, "      - verify:runtime\n" + RUNTIME_NODE, 1)
    text = text.replace("  facts:\n", "  facts:\n" + knowledge, 1).replace(
        "  inputs:\n", "  inputs:\n    knowledge_context: "
        + json.dumps(design_kit.knowledge_context(root, design_kit.ACCESS), ensure_ascii=False) + "\n", 1)
    method = "                - name: refreshBalance\n"
    assert text.count(method) == 1
    text = text.replace(method, method + "                  must:\n                    - text: 刷新失败时记一条带页面与原因的日志\n"
                        f"                      source_ref: {KNOWLEDGE_REF}\n                      verify: ut\n", 1)
    if use_cases:
        anchor = "        contracts:\n          modules:"
        assert text.count(anchor) == 1
        text = text.replace(anchor, USE_CASES + anchor, 1)
    if acceptance and bridged:
        # 适用的 OBS-02 在承担对象上的共同验收：knowledge_refs 与 must 列同一条目
        last = "              device_focus: 返回首页后账户卡片余额文本更新\n          boundaries: []\n"
        assert text.count(last) == 1
        text = text.replace(last, last.split("          boundaries")[0] + BRIDGED_CRITERION + "          boundaries: []\n", 1)
    if not acceptance:
        start = text.index("        acceptance:\n          criteria:\n")
        end = text.index("          boundaries: []\n", start) + len("          boundaries: []\n")
        text = text[:start] + text[end:]
    removed = None
    if not nested:
        start, end = text.index("        contracts:\n          modules:"), text.index("  - view_id: deployment")
        removed, text = text[start:end], text[:start] + text[end:]
    elif with_roles and pattern == "selected":
        owner = "              class: HomeRepository\n"
        assert text.count(owner) == 1
        text = text.replace(owner, owner + "              pattern_roles:\n"
                            f"                - pattern_ref: {PATTERN_REF}\n                  role: 节点表\n", 1)
    assert text.endswith("derived_results: []\n")
    text += STAT_DETAIL
    if facts:
        text = with_facts(text)
    if attach:
        text = design_kit.with_entities(text, attach)
    canonical.write_bytes(text.encode("utf-8"))
    # 事实变了来源指纹跟着变：按原生算法重算，施工单位的蓝图引用记着它与原字节摘要，按原生口径一并更新
    proc = subprocess.run(["node", "--input-type=module", "-e", design_kit.REFINGERPRINT, str(root), str(design_kit.ACCESS),
                           BLUEPRINT, str(canonical)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert proc.returncode == 0, proc.stderr[-600:]
    unit = root / "doc" / "features" / BLUEPRINT / "balance-refresh" / "change-unit.yaml"
    stamp = lambda s: s.split("source_fingerprint: ", 1)[1].split("\n", 1)[0]  # noqa: E731
    unit.write_bytes(unit.read_bytes().replace(old.encode(), sha(canonical).encode())
                     .replace(stamp(old_text).encode(), stamp(canonical.read_text(encoding="utf-8")).encode()))
    return removed


#: 模块节点上承接适用规约的验收：可观察行为与 must 同一件事，knowledge_refs 列同一条目
BRIDGED_CRITERION = f"""            - id: AC-002
              prd_function: null
              priority: P1
              description: 刷新失败时记一条可定位的日志
              testable: true
              verification_steps:
                - 断开网络后返回首页
              expected_result: 日志里有一条带页面与失败原因的刷新失败记录
              ut_layer: device
              device_focus: 刷新失败时日志带页面与原因
              knowledge_refs:
                - {KNOWLEDGE_REF}
"""


#: 模块节点上的一段用例权威：一个用例、一个分支，分支引验收 AC-001（原生 use-cases 结构校验的必填项齐全）
USE_CASES = """        use_cases:
          schema_version: "2.1"
          use_cases:
            - id: balance_refresh
              description: 返回首页刷新余额
              coordinator: HomeRepository
              ui_bindings:
                - ui: HomePage
                  role: entry
                  subscribes: []
                  user_actions:
                    - trigger: 用户返回首页
                      calls: repository.refreshBalance
              data_boundaries:
                - name: wallet
                  type: WalletService
                  kind: cloud
                  methods:
                    - { name: queryBalance, params: [], returns: Balance, async: true }
              state_model:
                phases: [Idle, Refreshing, Done]
              branches:
                - id: refreshed
                  scenario: 返回首页后余额刷新
                  linked_acceptance: [AC-001]
"""


def with_facts(text: str) -> str:
    """两条项目事实与模块节点上的引用：验证引用里整项写 fact-10 与裸验收编号 AC-001，fact-1 只在正文里被提到。"""
    provenance = {"source_kind": "facts", "source_ref": "doc/extensions/devops/knowledge/facts/event-tracking.md",
                  "observed_at": "2026-09-30T00:00:00Z", "evidence_strength": "observed", "extraction_method": "read_and_apply"}
    rows = "".join(f"    - fact_id: {fid}\n      subject: {subject}\n"
                   f"      value: {json.dumps({'observation': subject}, ensure_ascii=False)}\n"
                   f"      provenance: {json.dumps(provenance, ensure_ascii=False)}\n"
                   for fid, subject in (("fact-1", "WalletMain.Logger"), ("fact-10", "WalletMain.WalletHAManager")))
    for old, new in (("  facts:\n", "  facts:\n" + rows),
                     ("        verification_refs:\n          - verify:wallet-main-module\n",
                      "        verification_refs:\n          - verify:wallet-main-module\n          - fact-10\n          - AC-001\n"),
                     ("        current_state: no refresh trigger\n", "        current_state: no refresh trigger (see fact-1)\n")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


#: 落在本施工单位模块上的埋点明细：带附加条件与多种结果
STAT_DETAIL = f"""story_details:
  - id: detail-balance-refresh-event
    kind: event
    title: 余额刷新埋点
    body: |
      刷新结果进统计。失败原因必须保留，拒绝时带上拒绝码。

      | 统计点 | 业务动作 | 实际适用结果 |
      |---|---|---|
      | 余额刷新 / 保存结果 | 返回首页 | 成功、拒绝 |
    evidence_refs:
      - {MODULE}
"""


PROBE = """
import { pathToFileURL } from 'node:url';
const [root, feature] = process.argv.slice(1);
const base = pathToFileURL(root + '/doc/extensions/devops/base/hooks/').href;
const c = await import(base + 'shared/contracts.mjs');
const plan = (await import(base + 'plan/post_check.mjs')).default;
const pre = (await import(base + 'shared/pre_verifier.mjs')).default;
const a = c.phaseArtifacts(root, feature, 'plan');
const i = a.contracts?.interfaces?.[0] ?? {};
const gate = await plan({ phase: 'plan', feature, projectRoot: root });
const review = await pre({ phase: 'plan', feature, projectRoot: root });
const kt = await import(base + 'shared/knowledge-task.mjs');
let author = '', authorError = '';
try { author = kt.knowledgeTaskData(root, { action: 'plan', audience: 'author', feature }).text; }
catch (e) { authorError = String(e?.message ?? e); }
const o = await import(base + 'shared/obligations.mjs');
const addresses = o.obligationsFromContracts(a.contracts ?? {}).map(x => x.entityPath);
const roleAddresses = o.patternRolesFromContracts(a.contracts ?? {}).map(x => x.entityPath);
process.stdout.write(JSON.stringify({ must: i.methods?.[0]?.must ?? null, roles: i.pattern_roles ?? null, problems: a.problems,
  gate: gate.message ?? '', gate_ok: gate.ok === true, gate_info: (gate.promptFragments ?? []).join('\\n'),
  review: (review.promptFragments ?? []).join('\\n'), author, author_error: authorError, dir: a.dir, addresses, roleAddresses,
  resolved: [...addresses, ...roleAddresses].map(r => c.resolveEntityRef(a.contracts, r).ok) }));
"""


SPEC_PROBE = """
import { pathToFileURL } from 'node:url';
const [root, feature] = process.argv.slice(1);
const base = pathToFileURL(root + '/doc/extensions/devops/base/hooks/').href;
const spec = (await import(base + 'spec/post_check.mjs')).default;
const gate = await spec({ phase: 'spec', feature, projectRoot: root });
process.stdout.write(JSON.stringify({ spec_gate: gate.message ?? '' }));
"""


POINTS = ("| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"          "| 余额刷新 / 保存结果 | 成功 | HomeRepository.refreshBalance |\n"
          "| 余额刷新 / 保存结果 | 拒绝 | HomeRepository.refreshBalance |\n")
RULES = "| 编号 | 落实成什么 | 落点 |\n|---|---|---|\n| OBS-02 | 刷新失败记一条可定位的日志 | `HomeRepository.refreshBalance` |\n"


class ChainCase(unittest.TestCase):
    WITH_ROLES = True
    PATTERN = "selected"
    ELSEWHERE = False
    FACTS = False
    PENDING = False
    NESTED = True
    ACCEPTANCE = True
    USE_CASES = False
    REVIEW = False
    BRIDGED = True
    STEPS: tuple[str, ...] = ("freeze",)
    REQUESTED_RESULTS: tuple[str, ...] = ("返回首页余额刷新",)

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        pre_steps = tuple(st for st in cls.STEPS if st != "freeze")
        cfg = (cls.WITH_ROLES, cls.PATTERN, cls.ELSEWHERE, cls.FACTS, cls.PENDING, cls.NESTED,
               cls.ACCEPTANCE, cls.USE_CASES, cls.REVIEW, cls.BRIDGED, pre_steps, cls.REQUESTED_RESULTS)
        key = shared_state.digest(
            FIXTURE, REPO / "demo" / "doc" / "module-catalog.yaml", REPO / "demo" / IMPACT_BASIS,
            DEV_EXT_ROOT, *shared_state.COMMON, Path(__file__), shared_state.framework_version(),
            "cu-chain-pre", repr(cfg),
        )
        meta: dict[str, list[str]] = {}
        def build(out: Path) -> None:
            r = make_project(root=out)
            removed = design(r, cls.WITH_ROLES, cls.PATTERN, cls.ELSEWHERE, cls.FACTS, cls.PENDING, cls.NESTED,
                             cls.ACCEPTANCE, cls.USE_CASES, cls.REVIEW, cls.BRIDGED)
            for st in pre_steps:
                prepare(r, st)
            meta["removed"] = removed
            (out / ".cu_chain_removed.json").write_text(json.dumps(removed), encoding="utf-8")
            fw = out / "framework"
            if fw.is_symlink() or fw.is_dir():
                try:
                    fw.unlink()
                except OSError:
                    shutil.rmtree(fw, ignore_errors=True)
        cls.root = Path(cls._tmp.name) / "p"
        shared_state.copy_tree(shared_state.shared_tree("cu-chain-pre", key, build), cls.root)
        link_framework(cls.root)
        rm_file = cls.root / ".cu_chain_removed.json"
        cls.removed = meta.get("removed") or json.loads(rm_file.read_text(encoding="utf-8"))
        rm_file.unlink(missing_ok=True)
        if "freeze" in cls.STEPS:
            prepare(cls.root, "freeze", requested_results=cls.REQUESTED_RESULTS)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def probe(self, env: dict | None = None, fresh: bool = False) -> dict:
        """门禁、审查任务与作者任务读到的结果。类的原状态默认环境下只读一次；`fresh` 读改过之后的工程，读数不进缓存。"""
        cached = env is None and not fresh
        if cached and "_out" in self.__class__.__dict__:
            return self.__class__._out
        proc = subprocess.run(["node", "--input-type=module", "-e", PROBE, str(self.root.as_posix()), CU],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, env=env)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        out = json.loads(proc.stdout)
        out["review"] = expand_pre_verifier(self.root, out["review"])
        if cached:
            self.__class__._out = out
        return out

    @property
    def unit(self) -> Path:
        """施工单位的原生目录：阶段产物写在这里。"""
        return self.root / "doc" / "features" / BLUEPRINT / "balance-refresh"

    def spec_gate(self) -> str:
        """同一冻结单位上 Spec 门禁读到的结果（只跑 Spec 门禁）。"""
        proc = subprocess.run(["node", "--input-type=module", "-e", SPEC_PROBE, str(self.root.as_posix()), CU],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)["spec_gate"]

    def variant(self, rel: str, text: str) -> Path:
        """本例的局部变体：在施工单位目录下写 `rel`，结束时恢复它原来的有无与字节，同组其它用例仍看原状态（变体读数用 `fresh`）。"""
        f = self.unit / rel
        before = f.read_bytes() if f.exists() else None
        made = next((d for d in reversed(f.parents) if not d.exists()), None)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")

        def restore() -> None:
            if before is not None:
                f.write_bytes(before)
                return
            f.unlink(missing_ok=True)
            if made is not None:
                shutil.rmtree(made, ignore_errors=True)
        self.addCleanup(restore)
        return f


class TheDerivedUnitWithItsRole(ChainCase):
    """同一份前态：模块单位选中决策树并写了角色，原生阶段准备把蓝图契约写成本阶段的 contracts.yaml（与
    prepare-blueprint-design 同一函数）后冻结；改工程的用例用 `variant`，结束即恢复。实体上的义务与角色原样到门禁与审查任务。
    冻结范围请求 plan.md：逐点表由门禁与独核材料真读；整门通过与否按门禁自己的 ok 判，不靠消息里有没有某个词。"""
    STEPS = ("materialize", "freeze")
    REQUESTED_RESULTS = ("返回首页余额刷新", "plan.md")

    @staticmethod
    def plan_md(table: str) -> str:
        """完整稿：宿主扩展章三节齐全，只有「埋点」小节的逐点表不同。"""
        return ("## 宿主扩展（可选）\n\n### 规约落实\n\n" + RULES
                + "\n### 设计模式\n\n决策树选中，节点表由 HomeRepository 承担。\n\n### 埋点\n\n" + table)

    def test_obligations_and_roles_survive_derivation_and_are_used(self) -> None:
        # 使用项目上报知识自定列名与显式接口方法，不要求固定「统计点」「责任方法」列名
        self.variant("plan/plan.md", self.plan_md(
            "| 业务节点 | 适用结果 | 记录方法 | 去重与隐私白名单 |\n|---|---|---|---|\n"
            "| 余额刷新 | 成功 | interfaces.HomeRepository.refreshBalance | 同次只记一次，仅报结果码 |\n"
            "| 余额刷新 | 拒绝 | interfaces.HomeRepository.refreshBalance | 记拒绝码，不报敏感字段 |\n"))
        out = self.probe(fresh=True)
        self.assertEqual([], out["problems"], out["problems"])
        self.assertEqual(KNOWLEDGE_REF, out["must"][0]["source_ref"])
        self.assertEqual([{"pattern_ref": PATTERN_REF, "role": "节点表"}], out["roles"])
        self.assertTrue(out["gate_ok"], out["gate"])
        self.assertNotIn("埋点逐统计点落实", out["gate_info"], out["gate_info"])
        self.assertIn(f"| {KNOWLEDGE_REF} |", out["review"], "审查任务没按条目列出实体上的义务")
        # 埋点原件与 plan.md「宿主扩展（可选）·埋点」原文及逐节点核查任务一起送给作者与独核
        self.assertIn("余额刷新埋点", out["author"])
        self.assertIn("余额刷新 / 保存结果", out["author"])
        self.assertIn("余额刷新埋点", out["review"])
        self.assertIn("interfaces.HomeRepository.refreshBalance", out["review"])
        self.assertIn("从每个业务节点走完适用的各个结果，在本次方案中找到谁何时获知、用哪个方法记录、如何避免重记，并检查缺项与错配", out["review"])
        # 换用另一种列序或纯散文分段描述同样放行（不再因列名固定拦截）
        self.variant("plan/plan.md", self.plan_md(
            "| 记录入口 | 口径 | 业务节点 |\n|---|---|---|\n"
            "| HomeRepository.refreshBalance | 成功/拒绝分支分别记一次 | 余额刷新 / 保存结果 |\n"))
        swapped = self.probe(fresh=True)
        self.assertTrue(swapped["gate_ok"], swapped["gate"])
        # 坏件一：「埋点」小节内容为空（仅有注释）→ 门禁拦截
        self.variant("plan/plan.md", self.plan_md("<!-- 待补埋点 -->"))
        empty_sec = self.probe(fresh=True)
        self.assertFalse(empty_sec["gate_ok"])
        self.assertIn("内容为空", empty_sec["gate"], empty_sec["gate"])
        # 坏件二：显式写了无效的 interfaces.<Class>.<method> → 门禁点名
        self.variant("plan/plan.md", self.plan_md(
            "| 业务节点 | 记录方法 |\n|---|---|\n| 余额刷新 | interfaces.MissingClass.fakeReport |\n"))
        bad_method = self.probe(fresh=True)
        self.assertFalse(bad_method["gate_ok"])
        self.assertIn("interfaces.MissingClass.fakeReport", bad_method["gate"], bad_method["gate"])
        # 坏件三：缺少「埋点」小节 → 门禁拦截
        self.variant("plan/plan.md", "## 宿主扩展（可选）\n\n### 规约落实\n\n" + RULES + "\n### 设计模式\n\n决策树选中，节点表由 HomeRepository 承担。\n")
        bad_missing = self.probe(fresh=True)
        self.assertFalse(bad_missing["gate_ok"])
        self.assertIn("埋点", bad_missing["gate"], bad_missing["gate"])
        # R5c: review 多行冲突与空依据拦截（按完整 source_ref 与 pattern_ref + role + 落点定位）
        base_hooks = (self.root / "doc/extensions/devops/base/hooks").resolve().as_uri()
        hook_js = (
            "const base = process.argv[1]; const root = process.argv[2]; const feat = process.argv[3]; const phase = process.argv[4];\n"
            "const hook = (await import(base + '/' + phase + '/post_check.mjs')).default;\n"
            "const out = await hook({ phase, feature: feat, projectRoot: root });\n"
            "process.stdout.write(JSON.stringify(out));\n"
        )
        run_hook = lambda ph_name: json.loads(subprocess.run(
            ["node", "--input-type=module", "-e", hook_js, base_hooks, str(self.root.as_posix()), CU, ph_name],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=120,
        ).stdout).get("message", "")
        self.variant("review/review-report.md", (
            "## 知识义务复核\n\n| source_ref | 落点 | 落实位置 | 结论 | 依据 |\n|---|---|---|---|---|\n"
            f"| {KNOWLEDGE_REF} | interfaces.HomeRepository.refreshBalance | HomeRepository.ets:refreshBalance | 落实 | 已记日志 |\n"
            f"| {KNOWLEDGE_REF} | interfaces.HomeRepository.refreshBalance | HomeRepository.ets:refreshBalance | 不适用 | 不适用 |\n\n"
            "| pattern_ref | role | 落点 | 落实位置 | 结论 | 依据 |\n|---|---|---|---|---|---|\n"
            f"| {PATTERN_REF} | 节点表 | interfaces.HomeRepository | HomeRepository.ets | 落实 | 已承载 |\n"
        ))
        rev_msg = run_hook("review")
        self.assertIn("在复核表出现多行且结论冲突", rev_msg, rev_msg)
        self.assertIn("依据列是空的", rev_msg, rev_msg)
        # Spec 缺结果原义而 Plan 收到：只签「规约承接缺失」这一项；独核输入里本 CU 承担的条目仍在，Plan 作者任务被原生按验收无效拒绝
        acceptance = yaml.safe_load((self.unit / "acceptance.yaml").read_text(encoding="utf-8"))
        kept = [c for c in acceptance["criteria"] if KNOWLEDGE_REF not in (c.get("knowledge_refs") or [])]
        self.assertLess(len(kept), len(acceptance["criteria"]), "夹具验收里没有承接本规约的条目")
        self.variant("acceptance.yaml", yaml.safe_dump({**acceptance, "criteria": kept}, allow_unicode=True, sort_keys=False))
        self.assertIn("没有验收条目承接", self.spec_gate())
        after = self.probe(fresh=True)
        self.assertIn(f"| {KNOWLEDGE_REF} |", after["review"], "独核输入里应能看到本 CU 承担的条目")
        self.assertIn("acceptance", after["author_error"], after["author_error"])
        contracts = yaml.safe_load((self.unit / "contracts.yaml").read_text(encoding="utf-8"))
        musts = [m for i in contracts["interfaces"] for method in i["methods"] for m in (method.get("must") or [])]
        self.assertIn(KNOWLEDGE_REF, [m.get("source_ref") for m in musts], "Plan 的契约仍带着这条 must")

class AMissingOwnRoleIsNamed(ChainCase):
    """本单位承担的角色没有实体：点名那个角色，不点名别的施工单位的角色。"""
    WITH_ROLES = False
    STEPS = ("materialize", "freeze")

    def test_only_the_units_own_role_is_asked_for(self) -> None:
        gate = self.probe()["gate"]
        self.assertIn("「节点表」", gate)
        self.assertIn("没有实体承担", gate)
        self.assertNotIn("「上下文」", gate)


class S19PlanDirectEntryPreparesUseCasesAndKeepsAuthorization(ChainCase):
    """S19 R3：蓝图带 use_cases 权威的未冻结 CU 即使已有 contracts.yaml，直入 Plan 仍提示 prepare-blueprint-design --phase plan
    补齐 use-cases.yaml；实际运行准备并冻结后，正式作者任务仍带 S08 受权终点原则且 Plan 门禁通过。"""
    USE_CASES = True
    STEPS = ()

    def _run_task(self, action: str) -> str:
        proc = subprocess.run(
            ["node", str(self.root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"),
             "--project-root", str(self.root), "--feature", CU, "--action", action, "--audience", "author"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return proc.stdout

    def test_existing_contracts_still_prompts_use_cases_preparation_and_post_freeze_keeps_s08_boundary(self) -> None:
        # 构造已有 contracts.yaml 但缺 use-cases.yaml 的未冻结 CU 现场
        contracts_file = self.unit / "contracts.yaml"
        use_cases_file = self.unit / "use-cases.yaml"
        self.assertFalse(use_cases_file.exists())
        # 先从原生准备出完整投影，再删除 use-cases.yaml 模拟“已有 contracts.yaml 缺 use-cases.yaml”
        prepare(self.root, "materialize")
        self.assertTrue(contracts_file.is_file() and use_cases_file.is_file())
        use_cases_file.unlink()
        self.assertFalse(use_cases_file.exists())

        # 未冻结预览：即使 contracts.yaml 已存在，因蓝图有 use_cases 权威，仍提示准备 use-cases.yaml
        preview = self._run_task("plan")
        self.assertIn("预览，执行范围未冻结", preview)
        self.assertIn("prepare-blueprint-design.ts --feature", preview)
        self.assertIn("--phase plan", preview)
        self.assertIn("use-cases.yaml", preview)

        # 实际执行准备后 use-cases.yaml 落盘，再重取预览不再重复提示 prepare-blueprint-design
        prepare(self.root, "materialize")
        self.assertTrue(use_cases_file.is_file())
        preview_ready = self._run_task("plan")
        self.assertNotIn("prepare-blueprint-design.ts", preview_ready)

        # 冻结范围后重取正式 Plan 任务：不再是预览
        prepare(self.root, "freeze")
        formal = self._run_task("plan")
        self.assertNotIn("预览，执行范围未冻结", formal)
        self.assertIn(KNOWLEDGE_REF, formal)
        # 冻结后 Plan 门禁正常通过
        out = self.probe(fresh=True)
        self.assertNotIn("use_cases_invalid", out["gate"], out["gate"])
        self.assertNotIn("没有实体扛着", out["gate"], out["gate"])


class S22PlanAuthorityMissingStopsAndRoutesToDesignOwner(ChainCase):
    """S22 R3：验收含重试/分支要求（原生触发 change_unit_use_cases_required），但蓝图自身缺少 use_cases 权威
    （原生 deriveBlueprintSkillInput 返回 state='invalid'）时，已有 contracts.yaml 不得再误导执行
    prepare-blueprint-design 或冻结范围，须停在准备/冻结之前并按原生报错交回设计负责方（component-design），
    同时保住已有 contracts.yaml 不动；同一节点另经原生 CU 施工输入解析区分「确无义务」与「来源不完整」。"""
    USE_CASES = False
    STEPS = ()

    def _run_task(self, action: str) -> str:
        proc = subprocess.run(
            ["node", str(self.root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"),
             "--project-root", str(self.root), "--feature", CU, "--action", action, "--audience", "author"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return proc.stdout

    def _unit_duties(self) -> dict:
        """原生 CU 施工输入解析（`featureKnowledge` + `unitDuties`）：本单位要履行的适用规约与选中模式条数与问题列表；
        读真实工程里的蓝图与本 CU 的设计引用，不另造投影。"""
        js = (
            "import { pathToFileURL } from 'node:url';"
            "const [root, feature] = process.argv.slice(1);"
            "const k = await import(pathToFileURL(root + '/doc/extensions/devops/base/hooks/shared/knowledge-application.mjs').href);"
            "const j = k.featureKnowledge(root, feature, null);"
            "const d = k.unitDuties(j);"
            "process.stdout.write(JSON.stringify({applied: d.applied.length, selected: d.selected.length, problems: j.problems}));"
        )
        proc = subprocess.run(["node", "--input-type=module", "-e", js, self.root.as_posix(), CU],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def test_invalid_use_cases_authority_does_not_prompt_prepare_and_keeps_contracts_untouched(self) -> None:
        # 1) 先物化 contracts.yaml（此时蓝图无 use_cases 义务，正常预览不提示 prepare-blueprint-design）
        prepare(self.root, "materialize")
        contracts_file = self.unit / "contracts.yaml"
        self.assertTrue(contracts_file.is_file())
        before_bytes = contracts_file.read_bytes()

        no_uc_preview = self._run_task("plan")
        self.assertNotIn("prepare-blueprint-design.ts", no_uc_preview)
        self.assertNotIn("蓝图设计权威无效或缺失", no_uc_preview)

        # 2) 在蓝图自身 acceptance.boundaries 加入会触发原生 change_unit_use_cases_required 的重试分支边界
        #    （蓝图没有 use_cases 权威），并同步刷新 CU 的蓝图摘要 -> 原生 deriveBlueprintSkillInput 返回 state='invalid'
        bp_path = self.root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml"
        old_sha = sha(bp_path)
        bp_text = bp_path.read_text(encoding="utf-8")
        import re as _re  # noqa: PLC0415
        m = _re.search(r"^([ \t]+)boundaries: \[\]\n", bp_text, _re.M)
        self.assertIsNotNone(m, "蓝图里未找到 boundaries: []")
        ind = m.group(1)
        bp_text = bp_text[:m.start()] + (
            f"{ind}boundaries:\n"
            f"{ind}- id: BD-001\n"
            f"{ind}  scenario: 刷新网络超时后用户点击重试按钮，重试超限后停止重试并提示人工刷新\n"
            f"{ind}  expected: 展示失败态且不再发起重复请求\n"
        ) + bp_text[m.end():]
        bp_path.write_text(bp_text, encoding="utf-8")
        new_sha = sha(bp_path)
        cu_yaml = self.unit / "change-unit.yaml"
        cu_yaml.write_text(cu_yaml.read_text(encoding="utf-8").replace(old_sha, new_sha), encoding="utf-8")

        blocked_preview = self._run_task("plan")
        self.assertIn("预览，执行范围未冻结", blocked_preview)
        self.assertIn("蓝图设计权威无效或缺失", blocked_preview)
        self.assertIn("设计负责方", blocked_preview)
        self.assertIn("停止在准备与冻结之前", blocked_preview)
        self.assertNotIn("prepare-blueprint-design.ts --feature", blocked_preview,
                         "权威缺失时不得再误导执行 prepare-blueprint-design")
        self.assertNotIn("先准备范围（没有候选先走原生 prepare-scope", blocked_preview,
                         "权威缺失时不得继续引导冻结范围")
        self.assertEqual(before_bytes, contracts_file.read_bytes(), "阻断时必须保住已有 contracts.yaml 不动")

        # 3) 原生 CU 施工输入解析按真源区分「确无义务」与「来源不完整」：设计把相关域整域判不适用、不选模式、实体上没有
        #    must / 角色 / 承接验收时，本单位职责为空且无问题；同一份设计删掉知识输入身份后报未解析阻塞，不被当成确无义务放行
        def rebind(pre_sha: str, pre_text: str) -> None:
            """设计改了蓝图：来源指纹按原生算法重算，施工单位对蓝图的引用按原生口径更新。"""
            proc = subprocess.run(["node", "--input-type=module", "-e", design_kit.REFINGERPRINT, str(self.root), str(design_kit.ACCESS),
                                   BLUEPRINT, str(bp_path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(0, proc.returncode, proc.stderr[-600:])
            stamp = lambda s: s.split("source_fingerprint: ", 1)[1].split("\n", 1)[0]  # noqa: E731
            cu_yaml.write_bytes(cu_yaml.read_bytes().replace(pre_sha.encode(), sha(bp_path).encode())
                                .replace(stamp(pre_text).encode(), stamp(bp_path.read_text(encoding="utf-8")).encode()))

        pre_sha, pre_text = sha(bp_path), bp_path.read_text(encoding="utf-8")
        bp = yaml.safe_load(pre_text)
        bp["discovery"]["facts"] = [f for f in bp["discovery"]["facts"]
                                    if "design-patterns" not in str(f.get("provenance", {}).get("source_ref", ""))]
        for fact in bp["discovery"]["facts"]:
            if str(fact.get("provenance", {}).get("source_ref", "")).endswith("constraints/observability.md"):
                fact["value"] = {"knowledge_kind": "constraints", "outcome": "not_applicable", "rationale": "本需求不涉及"}
        for view in bp["design_views"]:
            for node in view.get("nodes") or []:
                node.pop("must", None)
                node.pop("pattern_roles", None)
                if "acceptance" in node and "criteria" in node["acceptance"]:
                    node["acceptance"]["criteria"] = [c for c in node["acceptance"]["criteria"] if not c.get("knowledge_refs")]
        bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        rebind(pre_sha, pre_text)
        zero = self._unit_duties()
        self.assertEqual((0, 0, []), (zero["applied"], zero["selected"], zero["problems"]), zero)

        pre_sha, pre_text = sha(bp_path), bp_path.read_text(encoding="utf-8")
        bp = yaml.safe_load(pre_text)
        del bp["discovery"]["inputs"]["knowledge_context"]
        bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
        rebind(pre_sha, pre_text)
        unresolved = self._unit_duties()
        self.assertTrue(any("knowledge_context" in p for p in unresolved["problems"]), unresolved)


class S21PartialChainRegisteredStoryDualBodyTests(unittest.TestCase):
    """S21/S25 端到端：同一已登记 AR/story.md（story_written）+ 获准 CU（初始无 contracts.yaml、无 facts.md），
    部分入链 phase_chain=["plan"] + requested_results=["spec.md", "plan.md"]：
    0) 共享母版只准备一次（真实登记 Story 之后、首次请求之前）；两条节点各自复制到自己的根，核注册与物料身份在本根
       重读仍与母版同源、Framework 状态与报告目录各自独立、复制件不回指母版绝对路径，再各自私有执行；
    1) 首次冻结前先跑 prepare-blueprint-design --phase spec，再一次性 --prepare-scope + --freeze-scope（唯一指纹 fp）；
    2) 早跑拒绝：Spec 未闭环发布前直调 harness-runner --phase plan 失败；未闭环 facts.md（established_by: spec）
       使 resolveFeature(..., 'plan') 返回 status='invalid'、facts_context=None 并原样保留原生 facts input invalid；
    3) 同一首次冻结 fp 下走 Spec（knowledge-task 第 1 块分开呈现 phase_chain / requested_results / required_outputs / facts.md 归属）
       → Spec 独核 + --sync-closure 发布基线；
    4) Spec 闭环后 resolveFeature(..., 'plan') 获 has_baseline=True, baseline_established_by='spec'；漏 Plan 拒绝：正文与契约
       都还没写时 Plan 阶段仍被真实门禁挡住并点名缺的那一份；
    5) 在同一个 fp 上完成 Plan delta 与全链闭合：两个当前正文（spec.md、plan.md）的字节分别进入各自阶段的已签材料；
    6) 另行探针固定 Maison 3.1.0 在未物化 acceptance.yaml 时请求 spec.md 的原生 check-spec 行为边界。"""

    EXPLORED = (
        "02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets",
        "02-Feature/WalletMain/src/main/ets/data/repository/CardRepository.ets",
        "02-Feature/WalletMain/src/main/ets/data/model/HomeCardState.ets",
        "02-Feature/WalletMain/src/main/ets/data/model/FinanceEntry.ets",
        "02-Feature/WalletMain/src/main/module.json5",
        "02-Feature/WalletMain/build-profile.json5",
        "build-profile.json5",
    )

    @staticmethod
    def _native_cli(root: Path, *args: str) -> subprocess.CompletedProcess:
        env = ({k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
               if any("harness-runner" in a for a in args) else None)
        cmd = (["node", "node_modules/ts-node/dist/bin.js", "--transpile-only", *args]
               if env is not None else ["node", "-r", "ts-node/register/transpile-only", *args])
        return subprocess.run(cmd, cwd=root / "framework" / "harness", capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=600, env=env)

    @staticmethod
    def _read_feature(root: Path, phase: str) -> tuple[int, dict]:
        fa = root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
        p = subprocess.run(["node", str(fa), "--project-root", str(root), "--action", "feature",
                            "--feature", CU, "--phase", phase],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        return p.returncode, json.loads(p.stdout)

    @staticmethod
    def _stand_in(prompt: str, subject: str, phase: str) -> str:
        native = re.findall(r"^\| ([a-z_]+) \| (BLOCKER|MAJOR|MINOR) \|$",
                            prompt.split("## 七、输出格式", 1)[1].split("### 7.1", 1)[0], re.M)
        ext_block = ""
        for marker in ("## 本阶段扩展语义判据", "## 本阶段全部判据（逐条出结论）"):
            if marker in prompt:
                ext_block = prompt.split(marker, 1)[1]
                break
        ext = re.findall(r"^- `([a-z_]+)`（(BLOCKER|MAJOR|MINOR)）", ext_block, re.M) if ext_block else []
        rows = ["| id | status | severity | 证据 |", "|---|---|---|---|",
                *[f"| {i} | PASS | {sev} | 测试替身：只核确定性消费 |" for i, sev in native + ext]]
        listed = []
        if "的必审输入（报告的 examined_inputs 按这张表逐项声明）" in prompt:
            table = prompt.split("的必审输入（报告的 examined_inputs 按这张表逐项声明）", 1)[1].split("\n\n上面每一项", 1)[0]
            listed = re.findall(r"^- (?:原生输入 )?`([^`]+)`", table, re.M)
        yaml_block = (
            f"```yaml\nverification_result:\n  phase: \"{phase}\"\n  checks:\n    - id: knowledge_obligation_substance\n"
            "      status: PASS\n      severity: BLOCKER\n      details:\n        blocking_findings: []\n        advisories: []\n"
            "        examined_inputs:\n" + "".join(f"          - {k}\n" for k in listed) + "        unreviewed: []\n```\n\n"
            if ext and phase == "plan" else ""
        )
        return ("测试替身回复：只用于验证原生请求、收口与观测的确定性消费，不是业务审查结论。\n\n" + "\n".join(rows) + "\n\n"
                + yaml_block
                + f"<!-- maison-verifier-result:v1 -->\nverifier_subject_id: {subject}\nverdict: PASS\nblocker_count: 0\n"
                + "<!-- /maison-verifier-result:v1 -->\n")

    @classmethod
    def setUpClass(cls) -> None:
        """共享母版只建一次：真实登记 Story 之后、首次请求之前；两条节点各自复制到自己的根，再私有执行。"""
        cls._master_tmp = tempfile.TemporaryDirectory(prefix="story-s21-master-")
        cls.addClassCleanup(cls._master_tmp.cleanup)
        cls._master_root = cls._build_registered_story_master(Path(cls._master_tmp.name) / "p")
        feat_root = cls._master_root / "doc" / "features" / BLUEPRINT
        cls._master_story = json.loads((feat_root / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))["story"]
        cls._master_story_sha = sha(feat_root / "AR" / "story.md")
        code, feature = cls._read_feature(cls._master_root, "spec")
        assert code == 0 and feature["status"] == "ok", feature
        cls._master_blueprint_ref = feature["blueprint_ref"]

    @classmethod
    def _build_registered_story_master(cls, root: Path) -> Path:
        """真实入口建场：接入 Framework 与开发版扩展、按设计改蓝图、放入材料并真实登记 Story；不冻结、不发任何请求。"""
        root = make_project(root=root)
        fw_src = design_fixture.framework_under_test()
        fw = root / "framework"
        if fw.is_symlink() or design_fixture._is_junction(fw):
            os.rmdir(fw)
        elif fw.exists():
            shutil.rmtree(fw)
        shutil.copytree(
            fw_src, fw,
            ignore=lambda d, names: ({"node_modules", "state", "reports"} if Path(d) == fw_src / "harness" else {".git", "__pycache__"}).intersection(names),
        )
        design_fixture._link_dir(fw_src / "harness" / "node_modules", fw / "harness" / "node_modules")
        for d in ("state", "reports"):
            (fw / "harness" / d).mkdir(parents=True, exist_ok=True)
        design(root, True, pattern="selected")
        for rel in cls.EXPLORED:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / "demo" / rel, root / rel)
        (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")

        feat_root = root / "doc" / "features" / BLUEPRINT
        unit = feat_root / "balance-refresh"
        inbox = feat_root / "inbox"
        (inbox / "RR").mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / REQUIREMENT, inbox / "RR" / "prd.md")
        (inbox / ".classify.json").write_text('{"RR/prd.md": "RR"}', encoding="utf-8")
        from test_blueprint_case_closure import register_real_story  # noqa: PLC0415
        register_real_story(root, BLUEPRINT)
        st = json.loads((feat_root / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        assert "registered_at" in (st.get("story") or {}), st
        assert not (unit / "acceptance.yaml").exists() and not (unit / "contracts.yaml").exists()
        assert not (unit / "context" / "facts.md").exists()
        return root

    @staticmethod
    def _files_naming(root: Path, needles: tuple[str, ...]) -> list[str]:
        """`root` 下正文里出现任一 `needles` 的文件（项目根相对路径）；跳过 node_modules、.git、__pycache__ 与超大文件。"""
        hits: list[str] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in ("node_modules", ".git", "__pycache__")]
            for name in filenames:
                p = Path(dirpath) / name
                if p.is_symlink():
                    continue
                try:
                    if p.stat().st_size > 4_000_000:
                        continue
                    data = p.read_bytes()
                except OSError:
                    continue
                if any(n.encode("utf-8") in data for n in needles):
                    hits.append(str(p.relative_to(root)))
        return hits

    def _setup_registered_story_project(self) -> tuple[Path, Path, Path, Path, bytes]:
        """本节点自己的根：复制共享母版，核注册与物料身份在本根重读仍与母版同源、Framework 状态与报告目录各自独立、
        复制件不回指母版绝对路径；母版的状态与报告目录必须仍为空（前面节点没有写进去）。"""
        tmp = tempfile.mkdtemp(prefix="story-s21-partial-chain-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp) / "p"
        shutil.copytree(self._master_root, root, ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".git"))
        fw_src = design_fixture.framework_under_test()
        fw = root / "framework"
        design_fixture._link_dir(fw_src / "harness" / "node_modules", fw / "harness" / "node_modules")
        self.assertFalse(fw.is_symlink() or design_fixture._is_junction(fw), "本根的 Framework 目录不得指回母版")
        for d in ("state", "reports"):
            own, master = fw / "harness" / d, self._master_root / "framework" / "harness" / d
            self.assertTrue(own.is_dir(), own)
            self.assertNotEqual(os.path.realpath(own), os.path.realpath(master), d)
            self.assertEqual([], sorted(p.name for p in master.iterdir()), f"母版的 {d} 目录被前面的节点写入")
        self.assertEqual([], self._files_naming(root, (self._master_root.as_posix(), str(self._master_root))),
                         "复制件里的生成物回指了母版绝对路径")

        feat_root = root / "doc" / "features" / BLUEPRINT
        unit = feat_root / "balance-refresh"
        bp_path = feat_root / "blueprint" / "component-blueprint.yaml"
        st = json.loads((feat_root / "AR" / "story-src" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(self._master_story, st.get("story"), "注册记录在本根重读后与母版不同源")
        self.assertIn("registered_at", st.get("story") or {})
        self.assertEqual(self._master_story_sha, sha(feat_root / "AR" / "story.md"), "Story 正文在本根重读后与母版不同源")
        code, feature = self._read_feature(root, "spec")
        self.assertEqual(0, code, feature)
        self.assertEqual("ok", feature["status"], feature)
        self.assertEqual(self._master_blueprint_ref, feature["blueprint_ref"], "物料身份在本根重读后与母版不同源")
        self.assertFalse((unit / "acceptance.yaml").exists())
        self.assertFalse((unit / "contracts.yaml").exists())
        self.assertFalse((unit / "context" / "facts.md").exists())
        return root, fw, unit, unit / "change-unit.yaml", bp_path.read_bytes()

    def _write_spec_facts(self, unit: Path, scope_fp: str) -> None:
        rows = "".join(f"| {r} | 已核 {r.rsplit('/', 1)[-1]} | 承接首页余额刷新 |\n" for r in self.EXPLORED)
        (unit / "context").mkdir(exist_ok=True)
        (unit / "context" / "facts.md").write_text(
            f'---\nschema_version: "1.1"\nfeature: "{CU}"\nphase: "spec"\nestablished_by: "spec"\n'
            f'frozen_scope_fingerprint: "{scope_fp}"\nready_to_produce: true\nhas_blocker_coverage_risk: false\n'
            'key_inputs_read:\n  - "paths.module_catalog — 已读"\n  - "doc/extensions/devops/base/hooks/spec/author.md — 已读"\n'
            '  - "build-profile.json5 — 已读"\n  - "module.json5 — 已读"\nsource_code_paths:\n' + "".join(f"  - {r}\n" for r in self.EXPLORED)
            + 'exploration_mode: "sequential"\nchange_intent: "feature"\nestimated_loc_delta: 20\ntouches_layers: ["02-Feature"]\n'
            'adds_new_exports: false\nsingle_function_scope: true\ndecisions_unlocked:\n  - "HomeRepository.refreshBalance 承接返回首页刷新"\n'
            'subagents_used: ""\nsearches_performed_estimate: 10\nfiles_inspected_count: 10\n---\n\n'
            '## Code Facts\n\n| 路径 | 发现的事实 | 对本阶段产出的影响 |\n|------|-----------|------------------|\n' + rows,
            encoding="utf-8",
        )

    def _write_spec_md(self, root: Path, unit: Path, bp_bytes: bytes) -> None:
        bp_doc = yaml.safe_load(bp_bytes.decode("utf-8"))
        catalog = yaml.safe_load((root / "doc" / "module-catalog.yaml").read_text(encoding="utf-8"))
        layer_of = {m.get("name"): m.get("layer", "02-Feature") for m in (catalog.get("modules") or [])}
        term_rows = "".join(
            f"| {t['term']} | {t['canonical_module']} | {layer_of.get(t['canonical_module'], '02-Feature')} "
            f"| {t['confidence']} | {'、'.join(t.get('easily_confused_with') or ['无'])} | [x] |\n"
            for t in (bp_doc.get("terminology") or [])
        )
        fid_path = unit / "spec" / "reports" / "fidelity-intent.json"
        fid_ssot = json.loads(fid_path.read_text(encoding="utf-8")) if fid_path.is_file() else {}
        fid_yaml = (
            f"fidelity_target: {fid_ssot['selected_fidelity']}\nasset_acquisition_mode: {fid_ssot['asset_acquisition_mode']}\n"
            if fid_ssot.get("selected_fidelity") else ""
        )
        (unit / "spec").mkdir(parents=True, exist_ok=True)
        (unit / "spec" / "spec.md").write_text(
            "# 首页余额刷新 Spec\n\n## 0. 术语映射表\n\n"
            "| 原始术语 | 权威模块 | 所属层 | 置信度 | 易混项 | 用户确认 |\n|---|---|---|---|---|---|\n"
            f"{term_rows}\n## 1. 功能概述\n\n返回首页时自动刷新账户卡片余额。\n\n"
            "## Scope 声明\n\n```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\n"
            f"rationale: 仅在 WalletMain 内部承接返回首页余额刷新\n```\n\n```yaml\nui_change: none\n{fid_yaml}```\n\n"
            "## 2. 目标用户与使用场景\n\n- S1：用户返回首页触发卡片余额刷新。\n\n"
            "## 3. 功能清单\n\n| 编号 | 功能名称 | 优先级 | 描述 | 关联场景 |\n|---|---|---|---|---|\n"
            "| F1 | 返回首页余额刷新 | P0 | 返回首页自动刷新余额 | S1 |\n\n"
            "## 4. 页面/界面描述\n\n### 首页卡片\n\n| 组件 | 类型 | 交互行为 |\n|---|---|---|\n"
            "| BalanceCard | Card | 返回首页触发余额刷新展示 |\n\n"
            "## 5. 业务流程图\n\n```mermaid\nflowchart LR\n  A[返回首页] --> B{触发刷新 F1}\n  B -->|成功| C[展示最新余额]\n```\n\n"
            "## 6. 异常/边界场景处理\n\n| 编号 | 异常场景 | 处理方式 |\n|---|---|---|\n"
            "| E1 | 网络失败 | 保留最近一次成功余额 |\n| E2 | 请求超时 | 提示结果未知并允许查证 |\n| E3 | 会话失效 | 引导重新登录后重试 |\n\n"
            "## 7. 非功能性需求\n\n- 余额刷新耗时 ≤ 1.5 秒，日志遵循脱敏规范。\n\n"
            "## 8. 验收标准\n\n- **AC-1** (F1): 返回首页触发余额刷新，账户卡片展示最新余额。\n\n"
            "## 宿主扩展治理项\n\n### 规约\n\n" + RULES + "\n### 设计模式\n\n决策树节点表落在 HomeRepository。\n",
            encoding="utf-8",
        )

    def test_partial_chain_from_registered_story_through_spec_and_plan_closure(self) -> None:
        root, fw, unit, cu_path, new_bp = self._setup_registered_story_project()
        access = root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
        kt = root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
        p_req = subprocess.run(["node", str(kt), "--project-root", str(root), "--feature", CU, "--story-feature", BLUEPRINT, "--prepare-cu-request"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, p_req.returncode, p_req.stdout + p_req.stderr)
        cu_req_rel = json.loads(p_req.stdout)["path"]
        # 原生 request 首次准备：Story 所派 CU 的短请求记着本次登记 Story 的身份；此时还没有物化投影，也没有冻结
        cu_req_txt = (root / cu_req_rel).read_text(encoding="utf-8")
        self.assertIn("- story_binding: registered", cu_req_txt)
        self.assertIn("- cu_id: balance-refresh", cu_req_txt)
        self.assertIn(f"- blueprint_id: {BLUEPRINT}", cu_req_txt)
        req_story_sha = re.search(r"^- story_sha256: sha256:([0-9a-f]{64})$", cu_req_txt, re.M)
        self.assertIsNotNone(req_story_sha, cu_req_txt)
        self.assertIn(req_story_sha.group(1), {
            hashlib.sha256((root / "doc" / "features" / BLUEPRINT / "AR" / "story.md").read_bytes()).hexdigest(),
            str(self._master_story["story_sha256"]).removeprefix("sha256:"),
        }, "短请求记的不是本次登记 Story 的身份")
        self.assertFalse((unit / "acceptance.yaml").exists())
        self.assertFalse((unit / "execution-scope.json").exists())

        # 1) 第一次冻结前按指引先物化 Spec 投影（仍无 contracts.yaml、无 facts.md），随后一次性 prepare-scope + freeze-scope
        prep_spec = self._native_cli(root, "scripts/prepare-blueprint-design.ts", "--feature", CU, "--phase", "spec",
                                     "--project-root", str(root), "--framework-root", str(fw))
        self.assertEqual(0, prep_spec.returncode, prep_spec.stdout + prep_spec.stderr)
        self.assertTrue((unit / "acceptance.yaml").is_file())
        self.assertFalse((unit / "contracts.yaml").exists())
        self.assertFalse((unit / "context" / "facts.md").exists())

        scope_proc = self._native_cli(
            root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(fw),
            "--feature", CU, "--prepare-scope", "--completion-target", "request",
            "--requested-phases", "spec,plan", "--requested-results", "spec.md", "--requested-results", "plan.md",
            "--requirement-file", cu_req_rel,
        )
        self.assertEqual(0, scope_proc.returncode, scope_proc.stdout + scope_proc.stderr)
        scope_json = json.loads(scope_proc.stdout[scope_proc.stdout.rindex("\n{") + 1 if "\n{" in scope_proc.stdout else scope_proc.stdout.index("{"):])
        self.assertEqual(["plan"], scope_json["phase_chain"])
        feat_cand = yaml.safe_load((unit / "feature.yaml").read_text(encoding="utf-8"))
        self.assertEqual(["spec.md", "plan.md"], feat_cand["execution_scope"]["request"]["requested_results"])

        fr = subprocess.run(["node", str(kt), "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)
        self.assertEqual("frozen", json.loads(fr.stdout)["status"])
        frozen_at = json.loads((unit / "execution-scope.json").read_text(encoding="utf-8"))["frozen_at"]

        # 2) 早跑拒绝（无 facts.md）：resolveFeature(..., 'plan') 原生返回 first_phase='plan', has_baseline=False；harness-runner --phase plan 失败
        c_p0, f_p0 = self._read_feature(root, "plan")
        self.assertEqual(0, c_p0, f_p0)
        self.assertEqual(["plan"], f_p0["phase_chain"])
        self.assertEqual(["spec.md", "plan.md"], f_p0["requested_results"])
        self.assertEqual("feature", f_p0["scope_owner"])
        self.assertIsNone(f_p0["run_id"])
        fp = f_p0["frozen_scope_fingerprint"]
        self.assertRegex(fp or "", r"^[0-9a-f]{64}$")
        self.assertEqual({"first_phase": "plan", "has_baseline": False, "baseline_established_by": None,
                          "rebuild_reason": None, "expected_establishing": "plan"}, f_p0["facts_context"])
        ph_early = self._native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        self.assertNotEqual(0, ph_early.returncode)

        # 3) 同一首次冻结 fp 走 Spec：knowledge-task 第 1 块清楚分开 phase_chain / requested_results / required_outputs / facts.md 归属
        c_s0, f_s0 = self._read_feature(root, "spec")
        self.assertEqual(0, c_s0, f_s0)
        self.assertEqual(fp, f_s0["frozen_scope_fingerprint"])
        self.assertIn("spec/spec.md", f_s0["required_outputs"])
        # Story 所派 CU 的身份与它绑定的验收同源：原生读回的 CU 身份与本次物化的 acceptance@1
        self.assertEqual({"feature": CU, "kind": "cu", "blueprintId": BLUEPRINT, "changeUnitId": "balance-refresh"}, f_s0["identity"], f_s0["identity"])
        acc_binding = f_s0["inputs"]["acceptance"]["binding"]
        self.assertEqual(("artifact", "acceptance@1"), (acc_binding["source"].get("kind"), acc_binding["source"].get("artifact")), acc_binding)
        self.assertIn(f"doc/features/{BLUEPRINT}/balance-refresh/acceptance.yaml", acc_binding.get("source_refs") or [], acc_binding)
        spec_kt = subprocess.run(["node", str(kt), "--project-root", str(root), "--feature", CU, "--action", "spec", "--audience", "author"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, spec_kt.returncode, spec_kt.stderr)
        spec_front = spec_kt.stdout.split("## 1. 当前动作与对象", 1)[1].split("## 2.", 1)[0]
        self.assertIn("- 当前范围持有者：`feature`", spec_front)
        self.assertIn(fp, spec_front)
        self.assertIn("- 实际 `phase_chain`：`plan`；冻结请求 `requested_results`：`spec.md`、`plan.md`", spec_front)
        self.assertIn("- 请求产物：`spec/spec.md`、`acceptance.yaml`", spec_front)
        self.assertIn("原生 `first_phase`=`plan`、当前无已发布基线；本阶段（`spec`）不在 `phase_chain` 但须交付获准产物", spec_front)
        self.assertIn("先独立闭环时以本冻结身份建 `facts.md`（`established_by: spec`）并发布证据后再转后续阶段承接", spec_front)
        self.assertNotIn("expected_establishing", spec_front)
        spec_duties = spec_kt.stdout.split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0]
        self.assertIn("验收条目（完整字段）：", spec_duties)
        self.assertIn("criteria `AC-001`", spec_duties)
        self.assertIn("expected_result：账户卡片展示最新余额", spec_duties)

        # 4) 按 Spec 指南写 facts.md（established_by: spec, frozen_scope_fingerprint: fp）；
        #    早跑拒绝（未闭环 facts.md）：resolveFeature(..., 'plan') 返回 status='invalid', facts_context=None 并原样保留原生 facts input invalid，且 --phase plan 失败
        self._write_spec_facts(unit, fp)
        c_p_mid, f_p_mid = self._read_feature(root, "plan")
        self.assertEqual(1, c_p_mid)
        self.assertEqual("invalid", f_p_mid["status"])
        self.assertEqual(["plan"], f_p_mid["phase_chain"])
        self.assertEqual(fp, f_p_mid["frozen_scope_fingerprint"])
        self.assertIsNone(f_p_mid["facts_context"])
        self.assertTrue(any("facts input invalid:" in i.get("message", "") for i in f_p_mid.get("issues") or []), f_p_mid)
        ph_mid = self._native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        self.assertNotEqual(0, ph_mid.returncode)

        # 5) 在同一个首次冻结 fp 下跑 fidelity-intent-init + 写 spec/spec.md → Spec 独核 + --sync-closure 发布基线（绝不删 execution-scope.json / 不重冻 / 不换稿）
        fid_init = self._native_cli(root, "scripts/fidelity-intent-init.ts", "--project-root", str(root),
                                    "--feature", CU, "--requirement-file", cu_req_rel)
        self.assertEqual(0, fid_init.returncode, fid_init.stdout + fid_init.stderr)
        self._write_spec_md(root, unit, new_bp)
        sh = self._native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
        s_sum = json.loads((unit / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual("PASS", s_sum.get("verdict"), sh.stdout[-2500:] + sh.stderr[-800:])
        self.assertTrue(s_sum.get("verifier_request"), sh.stdout[-2000:] + sh.stderr[-600:])
        s_req = json.loads((root / s_sum["verifier_request"]).read_text(encoding="utf-8"))
        (root / s_sum["verifier_report"]).write_text(
            self._stand_in((root / s_req["prompt_path"]).read_text(encoding="utf-8"), s_req["subject_id"], "spec"),
            encoding="utf-8",
        )
        s_sync = self._native_cli(root, "harness-runner.ts", "--sync-closure", "--project-root", str(root), "--phase", "spec", "--feature", CU)
        self.assertEqual(0, s_sync.returncode, s_sync.stdout + s_sync.stderr + "\n" + sh.stdout[-2000:])
        spec_manifest = json.loads((unit / "spec" / "reports" / "phase-evidence-manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(any(o["path"].endswith("context/facts.md") for o in spec_manifest["outputs"]), spec_manifest)
        spec_signed = {o["path"].rsplit("/", 1)[-1]: o for o in spec_manifest["outputs"] if o.get("role") in ("output", "both")}
        self.assertIn("spec.md", spec_signed, spec_manifest["outputs"])
        self.assertTrue(spec_signed["spec.md"]["exists"], spec_signed["spec.md"])
        self.assertEqual(hashlib.sha256((unit / "spec" / "spec.md").read_bytes()).hexdigest(), spec_signed["spec.md"]["sha256"],
                         "Spec 已签材料登记的不是当前 spec.md 的字节")

        # 6) Spec 闭环发布后（同一 fp）：resolveFeature(..., 'plan') 原生返回 has_baseline=True, baseline_established_by='spec'
        c_p1, f_p1 = self._read_feature(root, "plan")
        self.assertEqual(0, c_p1, f_p1)
        self.assertEqual("ok", f_p1["status"])
        self.assertEqual(fp, f_p1["frozen_scope_fingerprint"])
        self.assertEqual({"first_phase": "plan", "has_baseline": True, "baseline_established_by": "spec",
                          "rebuild_reason": None, "expected_establishing": "spec"}, f_p1["facts_context"])
        plan_kt = subprocess.run(["node", str(kt), "--project-root", str(root), "--feature", CU, "--action", "plan", "--audience", "author"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, plan_kt.returncode, plan_kt.stderr)
        plan_front = plan_kt.stdout.split("## 1. 当前动作与对象", 1)[1].split("## 2.", 1)[0]
        self.assertIn(fp, plan_front)
        self.assertIn("承接已发布基线（`established_by: spec`；保留基线并追加 `## phase_delta: plan`）", plan_front)
        plan_duties = plan_kt.stdout.split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0]
        self.assertEqual(1, plan_duties.count("验收条目（完整字段）："))
        self.assertIn("criteria `AC-001`", plan_duties)
        self.assertIn(f"prepare-blueprint-design.ts --feature {CU} --phase plan", plan_duties)
        self.assertIn("不改冻结输入、不重冻", plan_duties)

        # 6.5) 漏 Plan 拒绝：Spec 已闭环但 Plan 正文与契约都还没写，Plan 阶段仍被真实门禁挡住并点名缺的那一份
        ph_missing = self._native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        self.assertNotEqual(0, ph_missing.returncode, ph_missing.stdout[-1500:])
        miss_sum = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(("FAIL", "open"), (miss_sum.get("verdict"), miss_sum.get("closure_status")), miss_sum)
        miss_blk = next((b for b in (miss_sum.get("blockers") or []) if b.get("id") == "plan_file_exists"), None)
        self.assertIsNotNone(miss_blk, miss_sum)
        self.assertEqual(("BLOCKER", "FAIL", "check-plan.ts"),
                         (miss_blk.get("severity"), miss_blk.get("status"), miss_blk.get("source")), miss_blk)
        self.assertIn("plan/plan.md", " ".join(miss_blk.get("affected_files") or []), miss_blk)
        self.assertIn("不存在", miss_blk.get("details_excerpt") or "", miss_blk)
        self.assertIn("lifecycle_hook_post_check_extension_devops", miss_sum["quality_axes"]["functional"]["source_checks"],
                      miss_sum["quality_axes"])
        self.assertFalse((unit / "plan" / "plan.md").exists())
        self.assertFalse((unit / "contracts.yaml").exists())

        # 7) 写 plan delta facts.md（保留 established_by: spec 与同一 fp）、准备并写 contracts.yaml 与 plan.md，完成 Plan 独核与 --sync-closure
        (unit / "context" / "facts.md").write_text(
            (unit / "context" / "facts.md").read_text(encoding="utf-8") + "\n\n## phase_delta: plan\n\n- 承接 Spec 基线补充 Plan。\n",
            encoding="utf-8",
        )
        prep_plan = self._native_cli(root, "scripts/prepare-blueprint-design.ts", "--feature", CU, "--phase", "plan",
                                     "--project-root", str(root), "--framework-root", str(fw))
        self.assertEqual(0, prep_plan.returncode, prep_plan.stdout + prep_plan.stderr)
        mid_scope = json.loads((unit / "execution-scope.json").read_text(encoding="utf-8"))
        _c_mid_p, f_mid_p = self._read_feature(root, "plan")
        self.assertEqual(fp, f_mid_p["frozen_scope_fingerprint"])
        self.assertEqual(frozen_at, mid_scope["frozen_at"])
        cu_bytes = cu_path.read_bytes()
        cu = yaml.safe_load(cu_bytes)
        impl = f"planned:{self.EXPLORED[0]}#HomeRepository.refreshBalance"
        test_ref = "planned:02-Feature/WalletMain/src/test/HomeRepository.test.ets#refreshBalance"
        contracts = yaml.safe_load((unit / "contracts.yaml").read_text(encoding="utf-8"))
        contracts["change_unit"] = {
            "change_unit_ref": {"artifact": "change-unit@1", "component_id": cu["component_id"], "blueprint_id": cu["blueprint_id"],
                                "change_unit_id": cu["change_unit_id"], "revision": cu["revision"],
                                "artifact_sha256": "sha256:" + hashlib.sha256(cu_bytes).hexdigest()},
            "predicate_mappings": [{"predicate_id": x["predicate_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                   for x in cu.get("target_predicates") or []],
            "provide_mappings": [{"provide_id": x["provide_id"], "implementation_refs": [impl], "test_refs": [test_ref]}
                                 for x in cu.get("provides") or []],
            "design_ref_mappings": [{"design_ref": ref, "implementation_refs": [impl], "verification_refs": [test_ref]}
                                    for ref in cu["design_refs"]],
        }
        (unit / "contracts.yaml").write_text(yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False), encoding="utf-8")
        (unit / "plan").mkdir(parents=True, exist_ok=True)
        (unit / "plan" / "plan.md").write_text(
            "# 首页余额刷新实现方案\n\n## 1. Scope 声明与继承\n\n```yaml\nin_scope_modules:\n  - WalletMain\n"
            "out_of_scope_modules: []\nrationale: 仅在 WalletMain 内部承接返回首页余额刷新\n```\n\n"
            "### 架构影响声明 (architecture_impact)\n\n```yaml\nimpact: none\nsummary: 仅在 WalletMain 内部刷新首页余额\n```\n\n"
            "| 模块 | 所属层 | 格式 | 变更类型 |\n|---|---|---|---|\n| WalletMain | 02-Feature | HSP | 修改 |\n\n"
            "## 2. 模块架构图\n\n```mermaid\nflowchart LR\n  HomePage --> HomeRepository\n```\n\n"
            "## 3. 目录/文件结构规划\n\n### WalletMain\n\n```text\n02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets\n```\n\n"
            "## 4. 数据模型定义\n\n```ts\nexport interface BalanceRefreshResult { balanceCents: number; updatedAt: string; }\n```\n\n"
            "## 5. 页面组件树\n\n### HomePage\n\n```text\nHomePage\n  └── BalanceCard\n```\n\n"
            "## 6. 状态管理方案\n\n| 状态项 | 数据 | 装饰器/机制 | 说明 |\n|---|---|---|---|\n"
            "| HomeCardState | `balanceCents: number` | `@Observed` | 失败时保留上次值 |\n\n"
            "## 7. 服务层接口定义\n\n```ts\nexport interface IHomeRepository { refreshBalance(cardId: string): Promise<BalanceRefreshResult>; }\n```\n\n"
            "## 8. 路由/导航设计\n\n| 入口 | 目标页面 | 机制与说明 |\n|---|---|---|\n| 返回首页 | `HomePage` | 复用首页返回生命周期触发刷新 |\n\n"
            "## 9. spec 功能映射表\n\n| 功能名称 | 优先级 | 实现模块 | 关键文件 | spec 编号 |\n|---|---|---|---|---|\n"
            "| 返回首页余额刷新 | P0 | WalletMain | HomeRepository.ets | F1 |\n\n"
            "## 10. 宿主扩展（可选）\n\n### 规约落实到实体\n\n" + RULES + "\n验证见 AC-001。\n\n"
            "### 设计模式选型与角色\n\n决策树节点表落在 HomeRepository。\n\n### 埋点\n\n" + POINTS,
            encoding="utf-8",
        )
        mid_disp = subprocess.run(
            ["node", str(access), "--project-root", str(root), "--action", "disposition", "--feature", CU, "--phases", "spec,plan"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        mid = json.loads(mid_disp.stdout) if mid_disp.returncode == 0 else {"status": "error", "stdout": mid_disp.stdout[-800:]}
        self.assertTrue(mid.get("completion_blocking") or mid.get("status") != "ok",
                        f"两份正文都在盘上、Plan 还没签就宣告了收工：{mid}")
        ph = self._native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        p_sum = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertTrue(p_sum.get("verifier_request"), ph.stdout[-2000:] + ph.stderr[-600:])
        p_req = json.loads((root / p_sum["verifier_request"]).read_text(encoding="utf-8"))

        # R5b: 真实 plan harness-runner + post_check C08 账本拦截 FAIL->PASS 静默覆写、篡改与损坏账本
        base_hooks = (root / "doc/extensions/devops/base/hooks").resolve().as_uri()
        plan_hook = (
            "const base = process.argv[1]; const root = process.argv[2]; const feat = process.argv[3]; const phase = process.argv[4];\n"
            "const hook = (await import(base + '/' + phase + '/post_check.mjs')).default;\n"
            "const out = await hook({ phase, feature: feat, projectRoot: root });\n"
            "process.stdout.write(JSON.stringify(out));\n"
        )
        run_hook = lambda ph_name: json.loads(subprocess.run(
            ["node", "--input-type=module", "-e", plan_hook, base_hooks, str(root.as_posix()), CU, ph_name],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=120,
        ).stdout).get("message", "")
        prompt_text = (root / p_req["prompt_path"]).read_text(encoding="utf-8")
        full_rep = self._stand_in(prompt_text, p_req["subject_id"], "plan")
        fail_rep = full_rep.replace("verdict: PASS\nblocker_count: 0", "verdict: FAIL\nblocker_count: 1")
        rep_abs = root / p_sum["verifier_report"]
        ledger_abs = rep_abs.parent / "verifier.conclusions.json"
        sub_id = p_req["subject_id"]
        rep_abs.write_bytes(fail_rep.encode("utf-8"))
        self.assertEqual("", run_hook("plan"))
        fail_ledger = json.loads(ledger_abs.read_text(encoding="utf-8"))
        self.assertEqual("FAIL", fail_ledger[sub_id]["verdict"], fail_ledger)

        # 未签收静默覆写（FAIL->PASS）、前缀 SHA、坏 JSON 都必须被 C08 拦截
        rep_abs.write_bytes(full_rep.encode("utf-8"))
        self.assertIn("拒绝同对象换内容或无效摘要覆写（C08）", run_hook("plan"))
        ledger_abs.write_text(json.dumps({sub_id: "abcd"}), encoding="utf-8")
        self.assertIn("首报账本记录损坏（非 64 位 SHA），拒绝放行（C08）", run_hook("plan"))
        ledger_abs.write_text("{broken-json", encoding="utf-8")
        self.assertIn("verifier.conclusions.json 损坏或不是 JSON 对象", run_hook("plan"))

        # 重置本次独核对象账本后写入真实 PASS 报告，同摘要复核放行，完成后再改字节仍被 C08 拦截
        ledger_abs.unlink()
        rep_abs.write_bytes(full_rep.encode("utf-8"))
        self.assertEqual("", run_hook("plan"))
        rep_abs.write_bytes(full_rep.replace("测试替身回复", "完成后二次篡改", 1).encode("utf-8"))
        self.assertIn("拒绝同对象换内容或无效摘要覆写（C08）", run_hook("plan"))
        rep_abs.write_bytes(full_rep.encode("utf-8"))
        self.assertEqual("", run_hook("plan"))

        p_sync = self._native_cli(root, "harness-runner.ts", "--sync-closure", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        self.assertEqual(0, p_sync.returncode, p_sync.stdout + p_sync.stderr)
        p_after = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(("PASS", "closed"), (p_after.get("verdict"), p_after.get("closure_status")), p_after)
        plan_manifest = json.loads((unit / "plan" / "reports" / "phase-evidence-manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(any(o["path"].endswith("contracts.yaml") for o in plan_manifest["outputs"]), plan_manifest)
        self.assertTrue(any(o["path"].endswith("plan/plan.md") for o in plan_manifest["outputs"]), plan_manifest)
        plan_signed = {o["path"].rsplit("/", 1)[-1]: o for o in plan_manifest["outputs"] if o.get("role") in ("output", "both")}
        for name in ("plan.md", "contracts.yaml"):
            self.assertIn(name, plan_signed, plan_manifest["outputs"])
            self.assertTrue(plan_signed[name]["exists"] and plan_signed[name]["sha256"], plan_signed[name])
        self.assertEqual(hashlib.sha256((unit / "plan" / "plan.md").read_bytes()).hexdigest(), plan_signed["plan.md"]["sha256"],
                         "Plan 已签材料登记的不是当前 plan.md 的字节")
        self.assertIsNotNone(spec_manifest["environment"]["requirement_sha256"], spec_manifest["environment"])
        self.assertEqual(spec_manifest["environment"]["requirement_sha256"], plan_manifest["environment"]["requirement_sha256"],
                         "两次闭环绑定的不是同一份需求身份")
        facts_now = (unit / "context" / "facts.md").read_text(encoding="utf-8")
        self.assertIn(f'frozen_scope_fingerprint: "{fp}"', facts_now)
        self.assertIn('established_by: "spec"', facts_now)
        self.assertIn("## phase_delta: plan", facts_now)

        disp_proc = subprocess.run(
            ["node", str(access), "--project-root", str(root), "--action", "disposition", "--feature", CU, "--phases", "spec,plan"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, disp_proc.returncode, disp_proc.stdout + disp_proc.stderr)
        disp = json.loads(disp_proc.stdout)
        self.assertEqual("ok", disp["status"], disp)
        self.assertEqual([], disp["completion_blocking"], disp)

        self.assertEqual(frozen_at, json.loads((unit / "execution-scope.json").read_text(encoding="utf-8"))["frozen_at"])
        _c_p2, f_p2 = self._read_feature(root, "plan")
        self.assertEqual([], f_p2["phase_chain"])

        obs = end_target.observe(
            root, "doc/features", BLUEPRINT, {"kind": "phase", "phase": "plan"},
            case={"blueprint_id": BLUEPRINT},
            story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
            start_phase="story",
        )
        self.assertEqual("closed", obs["units"][0]["phases"]["spec"]["state"], obs)
        plan_nat = obs["units"][0]["phases"]["plan"]["native"]
        self.assertEqual({"summary": True, "closure": True, "verdict": "PASS", "missing": []}, plan_nat["completion"], plan_nat)
        self.assertEqual("fresh", plan_nat["freshness"]["verdict"], plan_nat)
        self.assertTrue(plan_nat["verifier"]["ok"], plan_nat)
        self.assertTrue(obs["units"][0]["requirement_binding"]["ok"], obs["units"][0]["requirement_binding"])

        for d in ("state", "reports"):
            self.assertEqual([], sorted(p.name for p in (self._master_root / "framework" / "harness" / d).iterdir()),
                             f"本节点写进了母版的 {d} 目录")


def _run_phase_hook(root: Path, feature: str, phase: str, env: dict[str, str] | None = None) -> dict:
    base_hooks = (root / "doc/extensions/devops/base/hooks").resolve().as_uri()
    js = (
        "const [base, root, feat, phase] = process.argv.slice(1);\n"
        "const hook = (await import(base + '/' + phase + '/post_check.mjs')).default;\n"
        "const out = await hook({ phase, feature: feat, projectRoot: root });\n"
        "process.stdout.write(JSON.stringify(out));\n"
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js, base_hooks, str(root.as_posix()), feature, phase],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, env=env,
    )
    assert proc.returncode == 0, proc.stderr[-800:]
    return json.loads(proc.stdout)


class S05CodingSingleFileAndBaselineTest(ChainCase):
    """07 退场对照：同文件真调用与单文件模式协作通过；无有效代码基线如实披露未证实范围；空壳或注释占位在基线就绪时拒绝。"""
    STEPS = ("materialize",)

    def _write_root_file(self, rel: str, content: str) -> Path:
        f = self.root / rel
        before = f.read_bytes() if f.exists() else None
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content, encoding="utf-8")

        def restore() -> None:
            if before is not None:
                f.write_bytes(before)
            else:
                f.unlink(missing_ok=True)
        self.addCleanup(restore)
        return f

    def test_single_file_collaboration_passes_and_missing_baseline_disclosed(self) -> None:
        contracts = yaml.safe_load((self.unit / "contracts.yaml").read_text(encoding="utf-8"))
        impl_rel = contracts["interfaces"][0]["file"]
        # 1) 同文件内部协作（没有任何跨文件引用），且指定不存在的 git 基线 → 允许单文件协作，并披露基线不可得
        self._write_root_file(impl_rel, textwrap.dedent("""
            export class HomeRepository {
              refreshBalance(): boolean {
                Logger.info('balance_refresh');
                return this.runDecisionTree();
              }
              private runDecisionTree(): boolean {
                return true;
              }
            }
        """).lstrip())
        res_single = _run_phase_hook(self.root, CU, "coding", env={**os.environ, "HARNESS_DIFF_BASE_REF": "missing-baseline-ref"})
        self.assertTrue(res_single.get("ok"), res_single)
        joined_info = "\n".join(res_single.get("promptFragments") or [])
        self.assertIn("有效基线不可得", joined_info, joined_info)

        # 2) 初始化 git 基线后：只有注释占位（未定义真实实体方法）被机械门禁拦截
        if not (self.root / ".git").exists():
            subprocess.run(["git", "init"], cwd=self.root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=self.root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=self.root, check=True, capture_output=True)
            (self.root / ".gitignore").write_text("framework/\n", encoding="utf-8")
            subprocess.run(["git", "add", "doc", ".gitignore"], cwd=self.root, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "base"], cwd=self.root, check=True, capture_output=True)
        head_sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()
        env = {**os.environ, "HARNESS_DIFF_BASE_REF": head_sha}

        # 单文件真实现在有效基线下仍通过（不再强制 referenced_outside_definition）
        res_git_ok = _run_phase_hook(self.root, CU, "coding", env=env)
        self.assertTrue(res_git_ok.get("ok"), res_git_ok)
        self.assertNotIn("有效基线不可得", "\n".join(res_git_ok.get("promptFragments") or []))

        # 只在注释/跨文件字符串出现，实体未落入真实代码 → 拦截
        self._write_root_file(impl_rel, textwrap.dedent("""
            export class WalletPlaceholder {
              // HomeRepository.refreshBalance 未接入
              noop(): string { return "HomeRepository"; }
            }
        """).lstrip())
        res_stub = _run_phase_hook(self.root, CU, "coding", env=env)
        self.assertFalse(res_stub.get("ok"), res_stub)
        self.assertIn("代码里找不到「refreshBalance」", res_stub.get("message", ""), res_stub)


class S05ReviewIdentityAndRolesTest(ChainCase):
    """08 复核身份对照：同短号不同来源各自按完整 source_ref + 落点认行；pattern_roles 按完整 pattern_ref + role + 落点认行；保红线阻断与依据检查。"""
    STEPS = ("materialize",)

    def test_same_short_id_two_sources_and_explicit_pattern_roles(self) -> None:
        # 注册第二份激活规约文件，带同短号 OBS-02（红线）但来源路径不同
        second_rel = "constraints/extra-obs.md"
        second_file = self.root / "doc" / "extensions" / "devops" / "knowledge" / second_rel
        second_file.write_text(textwrap.dedent("""\
            ---
            name: extra-observability
            kind: constraints
            form: entries
            applies_when: 补充可观测约束时读
            ---

            | 编号 | 约束内容 | 强制力 | 命中条件 | 命中后要给出 | 验证 | 探针 |
            |---|---|---|---|---|---|---|
            | OBS-02 | 同短号他源红线要求记录审计事件 | 红线 | 刷新余额失败 | 写明审计落点 | 模型：核审计落点 | 无 |
        """), encoding="utf-8")
        self.addCleanup(lambda: second_file.unlink(missing_ok=True))

        k_manifest_path = self.root / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
        before_km = k_manifest_path.read_bytes()
        km = yaml.safe_load(before_km.decode("utf-8"))
        km["entries"].append({"path": second_rel, "enabled": True})
        k_manifest_path.write_text(yaml.safe_dump(km, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.addCleanup(lambda: k_manifest_path.write_bytes(before_km))

        second_ref = f"doc/extensions/devops/knowledge/{second_rel}#OBS-02"
        contracts_path = self.unit / "contracts.yaml"
        contracts = yaml.safe_load(contracts_path.read_text(encoding="utf-8"))
        contracts["interfaces"][0]["methods"][0]["must"].append({
            "text": "记录同短号他源审计事件",
            "source_ref": second_ref,
            "verify": "review",
        })
        self.variant("contracts.yaml", yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False))

        # 坏件一：只写了一个来源（漏掉同短号 second_ref），pattern_ref 也只出现在散文格而非 pattern_ref+role 列 → 两者均报缺失
        self.variant("review/review-report.md", (
            "## 知识义务复核\n\n| source_ref | 落点 | 落实位置 | 结论 | 依据 |\n|---|---|---|---|---|\n"
            f"| {KNOWLEDGE_REF} | interfaces.HomeRepository.refreshBalance | HomeRepository.ets:refreshBalance | 落实 | 已记日志 |\n"
            f"| {PATTERN_REF} | interfaces.HomeRepository | HomeRepository.ets | 落实 | 散文提及但缺 role 列 |\n"
        ))
        miss = _run_phase_hook(self.root, CU, "review")
        self.assertFalse(miss.get("ok"), miss)
        self.assertIn(second_ref, miss.get("message", ""), miss)
        self.assertIn(f"{PATTERN_REF}#节点表（interfaces.HomeRepository）", miss.get("message", ""), miss)

        # 坏件二：同短号他源（红线）判「未落实」→ 红线阻断
        self.variant("review/review-report.md", (
            "## 知识义务复核\n\n| source_ref | 落点 | 落实位置 | 结论 | 依据 |\n|---|---|---|---|---|\n"
            f"| {KNOWLEDGE_REF} | interfaces.HomeRepository.refreshBalance | HomeRepository.ets:refreshBalance | 落实 | 已记日志 |\n"
            f"| {second_ref} | interfaces.HomeRepository.refreshBalance | HomeRepository.ets:refreshBalance | 未落实 | 暂未实现 |\n\n"
            "| pattern_ref | role | 落点 | 落实位置 | 结论 | 依据 |\n|---|---|---|---|---|---|\n"
            f"| {PATTERN_REF} | 节点表 | interfaces.HomeRepository | HomeRepository.ets:runDecisionTree | 落实 | 同文件协作调用 |\n"
        ))
        red = _run_phase_hook(self.root, CU, "review")
        self.assertFalse(red.get("ok"), red)
        self.assertIn("红线未落实即阻断", red.get("message", ""), red)

        # 正件：两条同短号不同 source_ref 各自按完整身份成行，pattern_roles 按 pattern_ref + role + 落点成行 → 通过
        self.variant("review/review-report.md", (
            "## 知识义务复核\n\n| source_ref | 落点 | 落实位置 | 结论 | 依据 |\n|---|---|---|---|---|\n"
            f"| {KNOWLEDGE_REF} | interfaces.HomeRepository.refreshBalance | HomeRepository.ets:refreshBalance | 落实 | 已记日志 |\n"
            f"| {second_ref} | interfaces.HomeRepository.refreshBalance | HomeRepository.ets:refreshBalance | 落实 | 已记审计 |\n\n"
            "| pattern_ref | role | 落点 | 落实位置 | 结论 | 依据 |\n|---|---|---|---|---|---|\n"
            f"| {PATTERN_REF} | 节点表 | interfaces.HomeRepository | HomeRepository.ets:runDecisionTree | 落实 | 同文件分支调用已核实 |\n"
        ))
        ok_res = _run_phase_hook(self.root, CU, "review")
        self.assertTrue(ok_res.get("ok"), ok_res)


class S05UtAndTestingLayeringAndNativeQueryTest(ChainCase):
    """09 原生层级分派与结构查询对照：同源拆 unit/device/both、candidate-only 拒收、缺计划/零映射区分、未带 runId 转交未知披露。"""
    STEPS = ("materialize",)

    def _write_root_file(self, rel: str, content: str) -> Path:
        f = self.root / rel
        before = f.read_bytes() if f.exists() else None
        made = next((d for d in reversed(f.parents) if not d.exists()), None)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content, encoding="utf-8")

        def restore() -> None:
            if before is not None:
                f.write_bytes(before)
            else:
                f.unlink(missing_ok=True)
                if made is not None and made != self.root:
                    shutil.rmtree(made, ignore_errors=True)
        self.addCleanup(restore)
        return f

    def test_per_ac_layering_ut_testing_controls_and_transfer_unknown(self) -> None:
        # 1) 契约 must.verify 设 both；同 source_ref 在 acceptance.yaml 拆出 unit / device / both 三条场景
        contracts = yaml.safe_load((self.unit / "contracts.yaml").read_text(encoding="utf-8"))
        contracts["interfaces"][0]["methods"][0]["must"][0]["verify"] = "both"
        self.variant("contracts.yaml", yaml.safe_dump(contracts, allow_unicode=True, sort_keys=False))

        acceptance = yaml.safe_load((self.unit / "acceptance.yaml").read_text(encoding="utf-8"))
        criteria = [c for c in acceptance["criteria"] if KNOWLEDGE_REF not in (c.get("knowledge_refs") or [])]
        criteria.extend([
            {"id": "AC-101", "prd_function": None, "priority": "P1", "description": "单测断言日志落库",
             "testable": True, "ut_layer": "unit", "ut_focus": "refreshBalance 失败时记录本地日志",
             "knowledge_refs": [KNOWLEDGE_REF]},
            {"id": "AC-102", "prd_function": None, "priority": "P1", "description": "真机核日志采集",
             "testable": True, "ut_layer": "device", "device_focus": "真机断网刷新余额核端侧日志",
             "knowledge_refs": [KNOWLEDGE_REF]},
            {"id": "AC-103", "prd_function": None, "priority": "P1", "description": "两侧同核错误码",
             "testable": True, "ut_layer": "both", "ut_focus": "错误码传递", "device_focus": "页面展示与日志一致",
             "knowledge_refs": [KNOWLEDGE_REF]},
        ])
        self.variant("acceptance.yaml", yaml.safe_dump({**acceptance, "criteria": criteria}, allow_unicode=True, sort_keys=False))

        # 无 UT / 无 Testing 产物时：区分“尚未建立”，不误报零映射
        ut_empty = _run_phase_hook(self.root, CU, "ut")
        self.assertTrue(ut_empty.get("ok"), ut_empty)
        self.assertIn("尚未建立", "\n".join(ut_empty.get("promptFragments") or []))
        tst_empty = _run_phase_hook(self.root, CU, "testing")
        self.assertTrue(tst_empty.get("ok"), tst_empty)
        self.assertIn("还没建", "\n".join(tst_empty.get("promptFragments") or []))

        # 2) UT 产物已建（空白 coverage-evidence.json）→ 报零映射
        self.variant("ut/reports/coverage-evidence.json", json.dumps({
            "schema_version": "1.0",
            "feature": CU,
            "mappings": [],
        }, ensure_ascii=False))
        ut_zero = _run_phase_hook(self.root, CU, "ut")
        self.assertFalse(ut_zero.get("ok"), ut_zero)
        self.assertIn("零映射", ut_zero.get("message", ""), ut_zero)

        # 3) UT 仅有未分配 DAG candidate 猜想（无精确 AC tag / 无 use_case）→ 拒收 candidate 并点名
        pkg_path = contracts["modules"][0]["package_path"]
        ut_test_rel = f"{pkg_path}/src/ohosTest/ets/test/HomeRepository.test.ets"
        self.variant("ut/reports/flow-dag/refresh.dag.yaml", yaml.safe_dump({
            "feature": CU,
            "linked_acceptance": ["AC-101", "AC-103"],
            "branches": ["BR-UNIT-ONLY"],
            "nodes": [{"id": "n1", "type": "branch", "linked_branch": "BR-UNIT-ONLY"}],
        }, allow_unicode=True, sort_keys=False))
        self._write_root_file(ut_test_rel, textwrap.dedent("""
            import { describe, it, expect } from '@ohos/hypium';
            export default function homeRepoTest() {
              describe('HomeRepo', () => {
                it('[BRANCH-BR-UNIT-ONLY] candidate guess without exact AC tag', () => { expect(1).assertEqual(1); });
                it('[AC-103] covers both layer unit side', () => { expect(1).assertEqual(1); });
              });
            }
        """).lstrip())
        ut_cand = _run_phase_hook(self.root, CU, "ut")
        self.assertFalse(ut_cand.get("ok"), ut_cand)
        self.assertIn("candidate", ut_cand.get("message", ""), ut_cand)
        self.assertNotIn("AC-102", ut_cand.get("message", ""), "UT 不得索要纯 device 条目")

        # 4) UT 精确覆盖 AC-101 与 AC-103（不覆盖 AC-102）→ UT 门禁通过
        self._write_root_file(ut_test_rel, textwrap.dedent("""
            import { describe, it, expect } from '@ohos/hypium';
            export default function homeRepoTest() {
              describe('HomeRepo', () => {
                it('[AC-101] exact unit coverage', () => { expect(1).assertEqual(1); });
                it('[AC-103] exact both coverage', () => { expect(1).assertEqual(1); });
              });
            }
        """).lstrip())
        ut_ok = _run_phase_hook(self.root, CU, "ut")
        self.assertTrue(ut_ok.get("ok"), ut_ok)

        # 5) Testing 有其他文件但缺 test-plan.md → 报 missing plan；建计划但零映射 → 报零映射；只映 AC-102 漏 AC-103 → 报漏项；映全 device+both（不映 AC-101）→ 通过
        self.variant("testing/device-notes.md", "已做部分真机准备")
        tst_no_plan = _run_phase_hook(self.root, CU, "testing")
        self.assertFalse(tst_no_plan.get("ok"), tst_no_plan)
        self.assertIn("缺少 test-plan.md", tst_no_plan.get("message", ""), tst_no_plan)

        self.variant("testing/test-plan.md", "## 测试用例\n\n| 用例编号 | 关联 AC |\n|---|---|\n")
        tst_zero = _run_phase_hook(self.root, CU, "testing")
        self.assertFalse(tst_zero.get("ok"), tst_zero)
        self.assertIn("零映射", tst_zero.get("message", ""), tst_zero)

        self.variant("testing/test-plan.md", "## 测试用例\n\n| 用例编号 | 关联 AC |\n|---|---|\n| TC-001 | AC-102 |\n")
        tst_partial = _run_phase_hook(self.root, CU, "testing")
        self.assertFalse(tst_partial.get("ok"), tst_partial)
        self.assertIn("AC-103", tst_partial.get("message", ""), tst_partial)
        self.assertNotIn("AC-101", tst_partial.get("message", ""), "Testing 不得索要纯 unit 条目")

        self.variant("testing/test-plan.md", "## 测试用例\n\n| 用例编号 | 关联 AC |\n|---|---|\n| TC-001 | AC-102 |\n| TC-002 | AC-103 |\n")
        tst_ok = _run_phase_hook(self.root, CU, "testing")
        self.assertTrue(tst_ok.get("ok"), tst_ok)

        # 6) must.verify 与 acceptance ut_layer 分层冲突（verify: ut 却只有 device 条目）→ 拦截
        bad_acc = [c for c in acceptance["criteria"] if KNOWLEDGE_REF not in (c.get("knowledge_refs") or [])]
        bad_acc.append({"id": "AC-104", "prd_function": None, "priority": "P1", "description": "仅实机",
                        "testable": True, "ut_layer": "device", "device_focus": "实机", "knowledge_refs": [KNOWLEDGE_REF]})
        contracts_ut = yaml.safe_load((self.unit / "contracts.yaml").read_text(encoding="utf-8"))
        contracts_ut["interfaces"][0]["methods"][0]["must"][0]["verify"] = "ut"
        self.variant("contracts.yaml", yaml.safe_dump(contracts_ut, allow_unicode=True, sort_keys=False))
        self.variant("acceptance.yaml", yaml.safe_dump({**acceptance, "criteria": bad_acc}, allow_unicode=True, sort_keys=False))
        mismatch = _run_phase_hook(self.root, CU, "ut")
        self.assertFalse(mismatch.get("ok"), mismatch)
        self.assertIn("must.verify 与 acceptance ut_layer 分层不一致", mismatch.get("message", ""), mismatch)

        # 7) Feature 范围已转交 run 但未带 MAISON_GOAL_RUN_ID：utCoverageQuery 必须拒回裸 Feature 并如实披露未知/不可确定权威
        prepare(self.root, "freeze", requested_results=self.REQUESTED_RESULTS)
        scope_path = self.unit / "execution-scope.json"
        scope_doc = json.loads(scope_path.read_text(encoding="utf-8"))
        scope_doc["transfers"] = [{"run_id": "run-transferred-demo", "scope_fingerprint": "0" * 64}]
        self.variant("execution-scope.json", json.dumps(scope_doc, ensure_ascii=False, indent=2))
        access_uri = (self.root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs").resolve().as_uri()
        q_js = (
            "const [uri, root, feat] = process.argv.slice(1);\n"
            "const { utCoverageQuery } = await import(uri);\n"
            "process.stdout.write(JSON.stringify(utCoverageQuery(root, feat)));\n"
        )
        q_proc = subprocess.run(
            ["node", "--input-type=module", "-e", q_js, access_uri, str(self.root.as_posix()), CU],
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=120,
        )
        q_res = json.loads(q_proc.stdout)
        self.assertFalse(q_res.get("ok"), q_res)
        self.assertIn("转交给 run run-transferred-demo", q_res.get("reason", ""), q_res)
        ut_transferred = _run_phase_hook(self.root, CU, "ut")
        self.assertFalse(ut_transferred.get("ok"), ut_transferred)
        self.assertIn("转交给 run run-transferred-demo", ut_transferred.get("message", ""), ut_transferred)


if __name__ == "__main__":
    unittest.main()
