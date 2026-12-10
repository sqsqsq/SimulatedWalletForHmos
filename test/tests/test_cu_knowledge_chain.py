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
#: 只落在运行视图上的两条判断（另一个施工单位独有）：一条适用、一条不适用
ELSEWHERE_REF = f"{OBS}#OBS-05"
ELSEWHERE_QUIET = f"{OBS}#OBS-06"
#: 蓝图里登记的原生决定；两条待定都引它：一条只引它（承担对象未定），一条连同运行视图一起引（已知落在运行视图）
DECISION = "decision:balance-refresh-policy"
UNOWNED = f"{OBS}#OBS-03"
PENDING_ELSEWHERE = f"{OBS}#OBS-07"
#: 交付物规约里标「（评审动作）」的条目：只要归档动作与留痕，不产生代码要求
DELIVERABLES = "doc/extensions/devops/knowledge/constraints/deliverables.md"
REVIEW_REF = f"{DELIVERABLES}#DLV-02"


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
const author = kt.knowledgeTask(root, { action: 'plan', audience: 'author', feature });
const o = await import(base + 'shared/obligations.mjs');
const addresses = o.obligationsFromContracts(a.contracts ?? {}).map(x => x.entityPath);
const roleAddresses = o.patternRolesFromContracts(a.contracts ?? {}).map(x => x.entityPath);
process.stdout.write(JSON.stringify({ must: i.methods?.[0]?.must ?? null, roles: i.pattern_roles ?? null, problems: a.problems,
  gate: gate.message ?? '', review: (review.promptFragments ?? []).join('\\n'), author, dir: a.dir, addresses, roleAddresses,
  resolved: [...addresses, ...roleAddresses].map(r => c.resolveEntityRef(a.contracts, r).ok) }));
"""


SPEC_PROBE = """
import { pathToFileURL } from 'node:url';
const [root, feature] = process.argv.slice(1);
const base = pathToFileURL(root + '/doc/extensions/devops/base/hooks/').href;
const spec = (await import(base + 'spec/post_check.mjs')).default;
const pre = (await import(base + 'shared/pre_verifier.mjs')).default;
const gate = await spec({ phase: 'spec', feature, projectRoot: root });
const review = await pre({ phase: 'spec', feature, projectRoot: root });
process.stdout.write(JSON.stringify({ gate: gate.message ?? '', review: (review.promptFragments ?? []).join('\\n') }));
"""

POINTS = ("| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
          "| 余额刷新 / 保存结果 | 成功 | HomeRepository.refreshBalance |\n"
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
    prepare-blueprint-design 同一函数）后冻结；改工程的用例用 `variant`，结束即恢复。实体上的义务与角色原样到门禁与审查任务。"""
    STEPS = ("materialize", "freeze")

    def test_obligations_and_roles_survive_derivation_and_are_used(self) -> None:
        out = self.probe()
        self.assertEqual([], out["problems"], out["problems"])
        self.assertEqual(KNOWLEDGE_REF, out["must"][0]["source_ref"])
        self.assertEqual([{"pattern_ref": PATTERN_REF, "role": "节点表"}], out["roles"])
        self.assertNotIn("契约还没建", out["gate"])
        self.assertNotIn("没有实体扛着", out["gate"], out["gate"])
        self.assertNotIn("没有实体承担", out["gate"], out["gate"])
        # 落在兄弟实体上的角色（「上下文」）不得误给当前 CU，且作者只拿与理解有关但未承担的判断
        self.assertNotIn("上下文", out["gate"])
        facts = out["author"].split("## 2. 有效事实与决定", 1)[1].split("## 3. 当前契约与义务", 1)[0]
        self.assertIn("→ not_applicable", facts)
        self.assertNotIn(f"`{KNOWLEDGE_REF}`", facts)
        self.assertNotIn(f"`{PATTERN_REF}`", facts)
        self.assertIn(f"| {KNOWLEDGE_REF} |", out["review"], "审查任务没按条目列出实体上的义务")
        self.assertIn("刷新失败时记一条带页面与原因的日志 · ut", out["review"])


    def test_the_stat_detail_reaches_author_and_reviewer_in_full(self) -> None:
        """没有 plan.md：埋点明细正文、方法说明与验收完整条目原样送到 plan 作者与审查。"""
        out = self.probe()
        for who in ("author", "review"):
            for needle in ("失败原因必须保留，拒绝时带上拒绝码", "| 余额刷新 / 保存结果 | 返回首页 | 成功、拒绝 |",
                           "detail-balance-refresh-event；依据 " + MODULE, "`interfaces.HomeRepository.refreshBalance`：刷新余额",
                           "criteria `AC-001`", "expected_result：账户卡片展示最新余额", "device_focus：返回首页后账户卡片余额文本更新"):
                self.assertIn(needle, out[who], who)
        self.assertIn("required_outputs", out["review"])
        self.assertIn("plan.md", out["review"])
        self.assertNotIn("| 埋点明细 | 设计的这一行 | plan 的结果行 |", out["review"])

    def test_s18_typed_only_ignores_stale_plan_md_and_missing_or_unknown_outputs_reject(self) -> None:
        """S18：`typed-only` 下盘上残留旧 `plan/plan.md` 绝不送入 `pre_verifier`；`missing` / `unknown` / 空文件均不豁免为无 `plan.md`。"""
        # 1) typed-only + 盘上残留旧 plan/plan.md（含旧统计点表）：pre_verifier 绝不读入旧表
        self.variant(
            "plan/plan.md",
            "# 旧计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
            "| 余额刷新 / 保存结果 | 旧残留结果 | StaleClass.staleMethod |\n",
        )
        out = self.probe(fresh=True)
        for leaked in ("StaleClass.staleMethod", "旧残留结果", "| 埋点明细 | 设计的这一行 | plan 的结果行 |"):
            self.assertNotIn(leaked, out["review"], f"typed-only 读入了残留旧 plan.md：{leaked}")
        self.assertIn("这一次没有 plan.md：逐点核每个统计点", out["review"])
        self.assertIn("detail-balance-refresh-event", out["review"])

        # 2) unknown（未冻结）与 missing / 空文件（冻结要求 plan.md）均真实调用 pre_verifier 并拒绝按无 plan.md 豁免
        pv_js = (
            "const [modUrl, root, feat] = process.argv.slice(1);"
            "const pv = (await import(modUrl)).default;"
            "const res = await pv({ phase: 'plan', feature: feat, projectRoot: root });"
            "process.stdout.write((res.promptFragments || []).join('\\n'));"
        )
        with tempfile.TemporaryDirectory() as tmp:
            r = make_project(root=Path(tmp) / "p")
            design(r, True, pattern="selected")
            pv_url = (r / "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs").resolve().as_uri()
            p_unk = subprocess.run(["node", "--input-type=module", "-e", pv_js, pv_url, r.as_posix(), CU],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(0, p_unk.returncode, p_unk.stderr)
            unk_txt = expand_pre_verifier(r, p_unk.stdout)
            self.assertIn("required_outputs", unk_txt)
            self.assertNotIn("这一次没有 plan.md", unk_txt)

            prepare(r, "materialize")
            prepare(r, "freeze", requested_results=("返回首页余额刷新", "plan.md"))
            p_miss = subprocess.run(["node", "--input-type=module", "-e", pv_js, pv_url, r.as_posix(), CU],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(0, p_miss.returncode, p_miss.stderr)
            miss_txt = expand_pre_verifier(r, p_miss.stdout)
            self.assertIn("plan/plan.md", miss_txt)
            self.assertIn("缺失", miss_txt)
            self.assertNotIn("这一次没有 plan.md", miss_txt)

            plan_file = r / "doc/features" / BLUEPRINT / "balance-refresh" / "plan" / "plan.md"
            plan_file.parent.mkdir(parents=True, exist_ok=True)
            plan_file.write_text("", encoding="utf-8")
            p_empty = subprocess.run(["node", "--input-type=module", "-e", pv_js, pv_url, r.as_posix(), CU],
                                     capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(0, p_empty.returncode, p_empty.stderr)
            empty_txt = expand_pre_verifier(r, p_empty.stdout)
            self.assertIn("为空文件", empty_txt)
            self.assertIn("（plan 没有这个统计点）", empty_txt)
            self.assertNotIn("这一次没有 plan.md", empty_txt)


class TheDerivedUnitWithNarratives(ChainCase):
    """请求双正文（spec.md + plan.md）的冻结范围：宿主章门禁、逐点表、结构歧义与真实验收引用全量生效。"""
    STEPS = ("materialize", "freeze")
    REQUESTED_RESULTS = ("返回首页余额刷新", "spec.md", "plan.md")

    def write(self, phase: str, text: str) -> None:
        self.variant(f"{phase}/{phase}.md", text)

    def spec_probe(self) -> dict:
        proc = subprocess.run(["node", "--input-type=module", "-e", SPEC_PROBE, str(self.root.as_posix()), CU],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        out = json.loads(proc.stdout)
        out["review"] = expand_pre_verifier(self.root, out["review"])
        return out

    # plan.md 逐点表的责任方法写「接口 class.方法 name」：契约声明的方法认得出，写错的方法照样被拒绝，
    # 且校验章位置、小节齐全、点位覆盖与真实验收引用。

    def test_the_declared_method_passes_and_a_wrong_one_is_named(self) -> None:
        # 1) 完整合法 plan.md（含宿主扩展章、三小节、真实验收 AC-001 与有效逐点表）通过全部门禁
        self.write("plan", "# 计划\n\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n" + RULES
                   + "\n验证见 AC-001。\n\n### 设计模式选型与角色\n\n节点表由 HomeRepository 承担。\n\n### 埋点\n\n" + POINTS)
        ok_gate = self.probe(fresh=True)["gate"]
        for gone in ("宿主扩展（可选）」章", "没有讲它的小节", "逐点表不在", "不是设计判断过的规约",
                     "HomeRepository.refreshBalance 在 contracts.yaml", "逐点表里没有行", "AC-001 在"):
            self.assertNotIn(gone, ok_gate)

        # 2) 契约未声明的方法被拒绝，已声明方法不误报
        self.variant("plan/plan.md", "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
                     "| 余额刷新 / 保存结果 | 成功 | HomeRepository.refreshBalance |\n"
                     "| 余额刷新 / 保存结果 | 拒绝 | HomeRepository.saveNothing |\n")
        gate = self.probe(fresh=True)["gate"]
        self.assertIn("HomeRepository.saveNothing 在 contracts.yaml 的 interfaces[].methods[] 里找不到", gate)
        self.assertNotIn("HomeRepository.refreshBalance 在 contracts.yaml", gate)
        self.assertNotIn("逐点表里没有行", gate)

        # 3) 蓝图埋点明细的统计点在逐点表里没有行：点名那个统计点
        self.variant("plan/plan.md", "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
                     "| 别的点 | 成功 | HomeRepository.refreshBalance |\n")
        missing_pt = self.probe(fresh=True)["gate"]
        self.assertIn("逐点表里没有行：余额刷新 / 保存结果", missing_pt)

        # 4) 错误验收编号点名 AC-999，合法 AC-001 不误报
        self.write("plan", "# 计划\n\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n" + RULES
                   + "\n验证见 AC-001 与 AC-999。\n\n### 设计模式选型与角色\n\n节点表由 HomeRepository 承担。\n\n### 埋点\n\n" + POINTS)
        bad_ac = self.probe(fresh=True)["gate"]
        self.assertIn("plan.md「宿主扩展（可选）」：引用的验收 AC-999 在 acceptance.yaml 里没有", bad_ac)
        self.assertNotIn("AC-001 在", bad_ac)

        # 5) 逐点表落在错误章节且「宿主扩展（可选）」缺埋点与设计模式小节：同时点名错位与缺节
        self.write("plan", "# 计划\n\n## 9. 埋点\n\n" + POINTS + "\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n" + RULES)
        bad_sec = self.probe(fresh=True)["gate"]
        self.assertIn("的逐点表不在「宿主扩展（可选）」的「埋点」小节里", bad_sec)
        self.assertIn("本单位承接埋点，这一章下没有讲它的小节", bad_sec)
        self.assertIn("本单位承接设计模式，这一章下没有讲它的小节", bad_sec)

    # spec「宿主扩展治理项」、plan「宿主扩展（可选）」：有 Markdown 时章在、承接的几类各有小节、规约编号引得到、
    # 逐点表在「埋点」小节里；作者与审查拿到本单位不承接的判断，用来写不适用与不选的理由。

    def test_spec_governance_chapter_and_review_rules(self) -> None:
        review = self.spec_probe()["review"]
        self.assertIn(f"| {KNOWLEDGE_REF} |", review)
        self.assertIn("| 需求级公共依据（无落点） |", review)

        self.write("spec", "# 规格\n\n## 1. 概述\n\n刷新余额。\n")
        self.assertIn("spec.md：没有「宿主扩展治理项」章", self.spec_probe()["gate"])

        self.write("spec", "# 规格\n\n## 宿主扩展治理项\n\n### 规约\n\n| 编号 | 判定 |\n|---|---|\n| OBS-02 | 适用，见 AC-001 |\n| ZZZ-99 | 适用，见 AC-999 |\n")
        gate = self.spec_probe()["gate"]
        self.assertIn("本单位承接设计模式，这一章下没有讲它的小节", gate)
        self.assertIn("ZZZ-99 不是设计判断过的规约", gate)
        self.assertNotIn("OBS-02 不是", gate)
        self.assertNotIn("本单位承接规约", gate)
        self.assertIn("引用的验收 AC-999 在 acceptance.yaml 里没有", gate)
        self.assertNotIn("AC-001 在", gate)

        self.write("spec", "# 规格\n\n## 宿主扩展治理项\n\n### 规约\n\n" + RULES + "\n### 设计模式\n\n刷新分支按决策树编排。\n\n## 附录\n")
        self.assertNotIn("宿主扩展治理项", self.spec_probe()["gate"])


    def test_s07_production_plan_gate_and_pre_verifier_accept_annotated_header_and_diagnose_mixed_column(self) -> None:
        """S07 生产 Plan 门禁与独审装配：合法附注列（含另一职责词或示例）取到原行，单格混合列报精确行号与实际表头。"""
        # 1) 附注含「统计点」的「责任方法（该统计点的归属）」+ 同节附加说明表「| 统计点与责任方法说明 | 备注 |」+ 历史子节
        self.variant(
            "plan/plan.md",
            "# Plan\n\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n| 编号 | 落点 |\n|---|---|\n| OBS-02 | HomeRepository.refreshBalance |\n\n"
            "### 设计模式选型与角色\n\n决策树节点表落在 HomeRepository。\n\n"
            "### 埋点\n\n| 统计点与责任方法说明 | 备注 |\n|---|---|\n| 仅对主链路记点 | 辅助说明表，不是双职责列 |\n\n"
            "| 责任方法（该统计点的归属） | 结果 | 统计点（示例：余额刷新） |\n|---|---|---|\n"
            "| HomeRepository.refreshBalance | 成功 | 余额刷新 / 保存结果 |\n"
            "| HomeRepository.refreshBalance | 拒绝 | 余额刷新 / 保存结果 |\n\n"
            "#### 历史参考\n\n| 统计点 | 责任方法 |\n|---|---|\n| 历史旧点 | Legacy.oldMethod |\n",
        )
        ok_out = self.probe(fresh=True)
        self.assertNotIn("逐点表里没有行", ok_out["gate"], ok_out["gate"])
        self.assertNotIn("结构歧义", ok_out["gate"], ok_out["gate"])
        self.assertIn("余额刷新 / 保存结果", ok_out["review"])
        self.assertNotIn("历史旧点", ok_out["review"])
        self.assertNotIn("（plan 没有这个统计点）", ok_out["review"])
        self.assertNotIn("表头结构歧义", ok_out["review"], ok_out["review"])

        # 2) 单格混合两职责（统计点/责任方法）：门禁与独审均报出结构歧义、精确行号与实际表头，不误报单纯缺行
        self.variant(
            "plan/plan.md",
            "# Plan\n\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n| 编号 | 落点 |\n|---|---|\n| OBS-02 | HomeRepository.refreshBalance |\n\n"
            "### 设计模式选型与角色\n\n决策树节点表落在 HomeRepository。\n\n"
            "### 埋点\n\n| 统计点/责任方法 | 结果 |\n|---|---|\n"
            "| 余额刷新 / 保存结果 HomeRepository.refreshBalance | 成功 |\n",
        )
        bad_out = self.probe(fresh=True)
        self.assertIn("结构歧义", bad_out["gate"], bad_out["gate"])
        self.assertIn("| 统计点/责任方法 | 结果 |", bad_out["gate"], bad_out["gate"])
        self.assertNotIn("逐点表里没有行", bad_out["gate"], bad_out["gate"])
        self.assertIn("表头结构歧义", bad_out["review"], bad_out["review"])
        self.assertIn("| 统计点/责任方法 | 结果 |", bad_out["review"], bad_out["review"])

        # 3) S26：同一主表旁说明附表与结构不确定表均不硬拦、永不充数，原表随 extraOut 送独审
        for note_case, table_md, expected_needle in (
            ("无引用说明表", "| 统计点与责任方法说明 | 备注 |\n|---|---|\n| 仅对主链路记点 | 仅注释，无带点引用 |", "仅注释，无带点引用"),
            ("结构不确定附表", "| 埋点记录 | 场景 |\n|---|---|\n| 余额刷新 / 保存结果 HomeRepository.refreshBalance | 返回首页 |", "返回首页"),
        ):
            with self.subTest(note_case=note_case):
                self.variant(
                    "plan/plan.md",
                    "# Plan\n\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n| 编号 | 落点 |\n|---|---|\n| OBS-02 | HomeRepository.refreshBalance |\n\n"
                    "### 设计模式选型与角色\n\n决策树节点表落在 HomeRepository。\n\n"
                    "### 埋点\n\n"
                    "| 统计点 | 责任方法 | 结果 |\n|---|---|---|\n"
                    "| 余额刷新 / 保存结果 | HomeRepository.refreshBalance | 成功 |\n\n"
                    f"{table_md}\n\n"
                    "#### 历史参考\n\n| 统计点 | 责任方法 |\n|---|---|\n| 历史旧点 | Legacy.oldMethod |\n",
                )
                note_out = self.probe(fresh=True)
                self.assertNotIn("结构歧义", note_out["gate"], (note_case, note_out["gate"]))
                self.assertNotIn("逐点表里没有行", note_out["gate"], (note_case, note_out["gate"]))
                self.assertNotIn("表头结构歧义", note_out["review"], (note_case, note_out["review"]))
                self.assertIn("埋点段附表", note_out["review"], (note_case, note_out["review"]))
                self.assertIn(expected_needle, note_out["review"], (note_case, note_out["review"]))
                self.assertNotIn("历史旧点", note_out["review"])

        # 结构不确定附表单独存在（无正式两列表）：不充抵正式覆盖，门禁按必需点缺失报，原表仍送独审
        self.variant(
            "plan/plan.md",
            "# Plan\n\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n| 编号 | 落点 |\n|---|---|\n| OBS-02 | HomeRepository.refreshBalance |\n\n"
            "### 设计模式选型与角色\n\n决策树节点表落在 HomeRepository。\n\n"
            "### 埋点\n\n| 埋点记录 | 场景 |\n|---|---|\n"
            "| 余额刷新 / 保存结果 HomeRepository.refreshBalance | 返回首页 |\n",
        )
        uncertain_only = self.probe(fresh=True)
        self.assertNotIn("结构歧义", uncertain_only["gate"], uncertain_only["gate"])
        self.assertIn("逐点表里没有行", uncertain_only["gate"], uncertain_only["gate"])
        self.assertIn("埋点段附表", uncertain_only["review"], uncertain_only["review"])
        self.assertIn("| 埋点记录 | 场景 |", uncertain_only["review"], uncertain_only["review"])
        self.assertIn("（plan 没有这个统计点）", uncertain_only["review"], uncertain_only["review"])

        # 明确把统计点和责任方法合为一列的表头（| 统计点以及责任方法 |）仍硬拦并指出行号、表头与原行
        self.variant(
            "plan/plan.md",
            "# Plan\n\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n| 编号 | 落点 |\n|---|---|\n| OBS-02 | HomeRepository.refreshBalance |\n\n"
            "### 设计模式选型与角色\n\n决策树节点表落在 HomeRepository。\n\n"
            "### 埋点\n\n| 统计点与责任方法说明 | 备注 |\n|---|---|\n| 辅助说明 | 只说明复用 HomeRepository.refreshBalance |\n\n"
            "| 统计点 | 责任方法 | 结果 |\n|---|---|---|\n"
            "| 余额刷新 / 保存结果 | HomeRepository.refreshBalance | 成功 |\n\n"
            "| 统计点以及责任方法 | 场景 |\n|---|---|\n"
            "| 余额刷新 / 保存结果 HomeRepository.refreshBalance | 返回首页 |\n",
        )
        mixed_beside_valid = self.probe(fresh=True)
        self.assertIn("第 25 行", mixed_beside_valid["gate"], mixed_beside_valid["gate"])
        self.assertIn("| 统计点以及责任方法 | 场景 |", mixed_beside_valid["gate"], mixed_beside_valid["gate"])
        self.assertNotIn("统计点与责任方法说明", mixed_beside_valid["gate"], mixed_beside_valid["gate"])
        self.assertIn("表头结构歧义", mixed_beside_valid["review"], mixed_beside_valid["review"])
        self.assertIn("| 统计点以及责任方法 | 场景 |", mixed_beside_valid["review"], mixed_beside_valid["review"])
        self.assertIn("返回首页", mixed_beside_valid["review"], mixed_beside_valid["review"])


class AMissingOwnRoleIsNamed(ChainCase):
    """本单位承担的角色没有实体：点名那个角色，不点名别的施工单位的角色。"""
    WITH_ROLES = False
    STEPS = ("materialize", "freeze")

    def test_only_the_units_own_role_is_asked_for(self) -> None:
        gate = self.probe()["gate"]
        self.assertIn("「节点表」", gate)
        self.assertIn("没有实体承担", gate)
        self.assertNotIn("「上下文」", gate)


class ADerivedContractIsAnInputUntilThePlanWritesIt(ChainCase):
    """只冻结、本阶段的 contracts.yaml 还没写出：原生选中的契约是蓝图派生的输入。作者任务按它列义务并写明还没写出；
    本阶段的规格（门禁读的那一份）没有契约，不拿输入当成本阶段已交的产物。"""

    def test_the_author_sees_the_input_and_the_stage_has_no_contract_yet(self) -> None:
        out = self.probe()
        self.assertIsNone(out["must"], "门禁读到了还没写出的契约")
        self.assertEqual([], out["addresses"])
        duties = out["author"].split("## 3. 当前契约与义务", 1)[1].split("## 4. 激活知识：索引与本动作的原文", 1)[0]
        self.assertIn("derive.blueprint-contracts", duties)
        self.assertIn("contracts.yaml", duties)
        self.assertIn(KNOWLEDGE_REF, duties, "作者看不到选中输入上的义务")


class NoPatternIsACandidate(ChainCase):
    """没有模式出现候选信号：零模式判断合法，任务不编角色，规约义务与模式知识原文照样送达，门禁不因没有角色而拒绝。"""
    PATTERN = "none"
    STEPS = ("materialize", "freeze")

    def test_no_role_is_invented_and_the_rule_still_arrives(self) -> None:
        out = self.probe()
        self.assertEqual([], out["problems"], out["problems"])
        self.assertEqual(KNOWLEDGE_REF, out["must"][0]["source_ref"])
        self.assertIsNone(out["roles"])
        self.assertEqual([], out["roleAddresses"])
        for gone in ("没有实体承担", "pattern_roles", "节点表", "模式"):
            self.assertNotIn(gone, out["gate"], out["gate"])
        self.assertNotIn("没有实体扛着", out["gate"], out["gate"])
        front = out["author"].split("## 1. 当前动作与对象", 1)[1].split("## 2. 有效事实与决定", 1)[0]
        for head in ("- 阶段：plan", "- 请求产物：", "- 验收条件与边界：", "- 适用知识汇总：", "- 本 CU 承担对象："):
            self.assertIn(head, front)
        self.assertIn(f"`{KNOWLEDGE_REF}`", front)
        duties = out["author"].split("## 3. 当前契约与义务", 1)[1].split("## 4. 激活知识：索引与本动作的原文", 1)[0]
        self.assertIn(f"`{KNOWLEDGE_REF}`", duties)
        self.assertIn("刷新失败", duties)
        self.assertNotIn("pattern_roles", duties)
        self.assertNotIn("节点表", duties)
        knowledge = out["author"].split("## 4. 激活知识：索引与本动作的原文", 1)[1].split("## 5. 本次完成条件", 1)[0]
        self.assertIn("doc/extensions/devops/knowledge/manifest.yaml", knowledge, "未选中的模式不再在 CU 阶段铺全量索引，但保留 devops/knowledge/manifest.yaml 按需回查入口")
        self.assertNotIn(PATTERN_REF, knowledge, "未涉及的模式不应在 CU 阶段重复列进精简索引")
        self.assertNotIn("````markdown", knowledge, "S04：CU plan 阶段只给位置与有效版本摘要，不再重贴整篇知识正文")


SIBLING_PROBE = """
import { pathToFileURL } from 'node:url';
const [root, ...features] = process.argv.slice(1);
const base = pathToFileURL(root + '/doc/extensions/devops/base/hooks/').href;
const k = await import(base + 'shared/knowledge-application.mjs');
const kt = await import(base + 'shared/knowledge-task.mjs');
const pre = (await import(base + 'shared/pre_verifier.mjs')).default;
const out = {};
for (const f of features) {
  const j = k.featureKnowledge(root, f, null);
  const c = k.unitContext(j);
  const author = kt.knowledgeTask(root, { action: 'spec', audience: 'author', feature: f });
  const review = await pre({ phase: 'spec', feature: f, projectRoot: root });
  out[f] = { problems: j.problems, decisions: c.mine.map(d => d.source_ref).sort(), global: c.common.map(d => d.source_ref),
             roles: c.mine.flatMap(d => k.rolesOf(d, j.scope).map(r => r.role)).sort(),
             facts: author.split('## 2. 有效事实与决定')[1].split('## 3. 当前契约与义务')[0], author,
             review: (review.promptFragments ?? []).join('\\n') };
}
process.stdout.write(JSON.stringify(out));
"""


class SiblingUnitsInOneBlueprint(ChainCase):
    """同一蓝图两个施工单位：共同落点上的义务两边都承接，只落在一边设计责任内的角色与判断只归那一边；
    没有落点的需求级判断两边各拿一次，作者任务与审查任务按同一份作用域取。待定按承担实体归属，只引决定的是归属待核的公共缺口。"""
    STEPS = ()
    ELSEWHERE = True
    PENDING = True
    SECOND = "balance-runtime"

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        base = cls.root / "doc" / "features" / BLUEPRINT
        text = (base / "balance-refresh" / "change-unit.yaml").read_text(encoding="utf-8")
        text = text.replace("change_unit_id: balance-refresh", f"change_unit_id: {cls.SECOND}")
        head, tail = text.split("design_refs:\n", 1)
        refs, after = tail[:tail.index("touches:")], tail[tail.index("touches:"):]
        first = refs[:refs.index("  - artifact: component-blueprint@1", 4)]
        runtime = first.replace("  - &a1\n    artifact", "  - artifact").replace(
            "kind: node\n      id: wallet-main-module\n      view_id: development", "kind: view\n      id: runtime")
        (base / cls.SECOND).mkdir()
        (base / cls.SECOND / "change-unit.yaml").write_text(head + "design_refs:\n" + refs + runtime + after, encoding="utf-8")

    def sibling(self) -> tuple[dict, str]:
        if "_sibling" not in self.__class__.__dict__:
            second = cu_id(BLUEPRINT, self.SECOND)
            proc = subprocess.run(["node", "--input-type=module", "-e", SIBLING_PROBE, str(self.root.as_posix()), CU, second],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
            self.assertEqual(0, proc.returncode, proc.stderr[-600:])
            data = json.loads(proc.stdout)
            for item in data.values():
                item["review"] = expand_pre_verifier(self.root, item["review"])
            self.__class__._sibling = (data, second)
        return self.__class__._sibling


    def test_s19_owned_pending_and_compact_index_hold_across_all_six_stages(self) -> None:
        """S19 R1 + 双 CU 归属/粘连/受众/共担/待定/需求级依据：
        1) 同一蓝图双单位共同落点义务两边都承接，专属判断/角色只归承担者，不串给兄弟单位；
        2) 第 4 块精简索引只列本单位相关项（spec 送上篇、全 6 阶段不含全量 13 份），含按需回查总入口；
        3) 需求级判断两边各拿一次并标明，有主待定全 6 阶段保留在承担者，无主待定双单位全 6 阶段可见。"""
        import re  # noqa: PLC0415

        out, second = self.sibling()
        registered = [e["path"] for e in yaml.safe_load((self.root / "doc/extensions/devops/knowledge/manifest.yaml").read_text(encoding="utf-8"))["entries"] if e.get("enabled")]

        # A. 归属、角色与各自专属判断
        for f in (CU, second):
            self.assertEqual([], out[f]["problems"], f)
        self.assertEqual(sorted([KNOWLEDGE_REF, PATTERN_REF]), out[CU]["decisions"], "模块单位漏了共同落点上的判断")
        self.assertEqual(sorted([KNOWLEDGE_REF, PATTERN_REF, ELSEWHERE_REF, ELSEWHERE_QUIET, PENDING_ELSEWHERE]), out[second]["decisions"],
                         "运行视图单位漏了它独有的判断")
        self.assertEqual(["节点表"], out[CU]["roles"], "运行视图上的角色被强给了不承担它的单位")
        self.assertEqual(sorted([*ELSEWHERE_ROLES, "节点表"]), out[second]["roles"], "承担运行视图的单位漏了它的角色")

        self.assertNotIn(ELSEWHERE_REF, out[CU]["author"])
        self.assertNotIn(ELSEWHERE_REF, out[CU]["review"])
        self.assertIn(f"| {ELSEWHERE_REF} |", out[second]["review"])
        self.assertNotIn(ELSEWHERE_REF, out[second]["facts"], "承接的适用判断在第 3 块，不在第 2 块重复")

        self.assertNotIn(ELSEWHERE_QUIET, out[CU]["author"])
        self.assertNotIn(ELSEWHERE_QUIET, out[CU]["review"])
        own_na = out[second]["facts"].split("本单位相关、不产生义务的判断（宿主扩展章引用其理由，不重判）：", 1)[1]
        self.assertIn(f"`{ELSEWHERE_QUIET}`", own_na)
        self.assertNotIn(ELSEWHERE_QUIET, out[second]["author"].split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0])

        # B. 各自精简索引与同索引不同正文、需求级判断、有主/无主待定
        for f in (CU, second):
            with self.subTest(unit=f):
                author = out[f]["author"]
                part = author.split("## 4. 激活知识：索引与本动作的原文", 1)[1].split("## 5. 本次完成条件", 1)[0]
                index = [line for line in part.splitlines() if line.startswith("- `doc/extensions/devops/knowledge/")]
                self.assertIn("doc/extensions/devops/knowledge/manifest.yaml", part, "精简索引缺少按需回查总入口")
                sent = set(re.findall(r"^- 位置：`doc/extensions/(devops/knowledge/[^`]+)`", part, re.M))
                self.assertEqual(len(sent), len(index), "CU 阶段索引应只列本单位相关项")
                self.assertIn(OBS.removeprefix("doc/extensions/"), sent, "本单位承接与待核的规约没有正文")
                self.assertIn(DECISION_TREE, sent, "本单位承担角色的模式没有正文")
                self.assertLess(len(sent), len(registered), "施工单位拿到了全部知识的正文")
                self.assertEqual({OBS.removeprefix("doc/extensions/"), DECISION_TREE,
                                  "devops/knowledge/facts/component-profile.md",
                                  "devops/knowledge/facts/engineering-capabilities.md"}, sent)
                facts = out[f]["facts"]
                self.assertIn("需求级公共依据", facts, "夹具前提变了：没有需求级整域不涉及")
                pattern = part.split(f"`doc/extensions/{DECISION_TREE}`（", 1)[1].split("\n### ", 1)[0]
                self.assertIn("上篇", pattern)
                self.assertIn("有效内容摘要 sha256:", pattern)
                self.assertNotIn("````markdown", part, "S04：spec 定位交付，不重复整篇正文")

                self.assertTrue(out[f]["global"], f)
                for d in out[f]["global"]:
                    self.assertEqual(1, facts.count(f"`{d}`"), (f, d))
                    self.assertEqual(1, out[f]["review"].count(f"| {d} |"), (f, d))
                    row = next(line for line in out[f]["review"].splitlines() if line.startswith(f"| {d} |"))
                    if d == UNOWNED:
                        self.assertIn(DECISION, row)
                    else:
                        self.assertNotIn("view:", row)
                self.assertIn(UNOWNED, out[f]["global"], f)
                unowned = facts.split("归属待核的公共知识缺口", 1)[1]
                self.assertIn(f"`{UNOWNED}`", unowned, f)
                self.assertIn(DECISION, unowned, f)

        self.assertNotIn(PENDING_ELSEWHERE, out[CU]["author"])
        self.assertNotIn(PENDING_ELSEWHERE, out[CU]["review"])
        own_pend = out[second]["facts"].split("本单位待定知识项", 1)[1]
        self.assertIn(f"`{PENDING_ELSEWHERE}`", own_pend.split("本单位相关、不产生义务的判断", 1)[0])
        duties_second = out[second]["author"].split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0]
        self.assertNotIn(PENDING_ELSEWHERE, duties_second, "待定成了已生效的义务")
        self.assertNotIn(UNOWNED, duties_second, "待定成了已生效的义务")

        # C. 全部 6 个施工阶段（spec/plan/coding/review/ut/testing）连续保持
        probe_6 = """
import { pathToFileURL } from 'node:url';
const [root, cuA, cuB] = process.argv.slice(1);
const kt = await import(pathToFileURL(root + '/doc/extensions/devops/base/hooks/shared/knowledge-task.mjs').href);
const out = {};
for (const action of ['spec', 'plan', 'coding', 'review', 'ut', 'testing']) {
  out[action] = {
    a: kt.knowledgeTask(root, { action, audience: 'author', feature: cuA }),
    b: kt.knowledgeTask(root, { action, audience: 'author', feature: cuB }),
  };
}
process.stdout.write(JSON.stringify(out));
"""
        proc = subprocess.run(["node", "--input-type=module", "-e", probe_6, str(self.root.as_posix()), CU, second],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        by_stage = json.loads(proc.stdout)
        for stage, pair in by_stage.items():
            with self.subTest(stage=stage):
                a_txt, b_txt = pair["a"], pair["b"]
                self.assertNotIn(PENDING_ELSEWHERE, a_txt, f"{stage} 把兄弟单位专属 pending 串给了 CU-A")
                self.assertIn(f"`{PENDING_ELSEWHERE}`", b_txt, f"{stage} 丢了有主待定 OBS-07")
                self.assertNotIn(PENDING_ELSEWHERE, b_txt.split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0])
                for unit_name, txt in ((CU, a_txt), (second, b_txt)):
                    self.assertIn(f"`{UNOWNED}`", txt, f"{stage} 丢了无主公共待定 OBS-05")
                    part = txt.split("## 4. 激活知识：索引与本动作的原文", 1)[1].split("## 5. 本次完成条件", 1)[0]
                    self.assertIn("doc/extensions/devops/knowledge/manifest.yaml", part)
                    idx = [l for l in part.splitlines() if l.startswith("- `doc/extensions/devops/knowledge/")]
                    self.assertLess(len(idx), len(registered), f"{stage} 不应重复全量 {len(registered)} 份索引")
                    expected = 4 if stage == "spec" else 5
                    self.assertEqual(expected, len(idx), f"{stage}/{unit_name} 应只列本单位相关的 {expected} 份知识（含项目事实）")
                if stage in ("spec", "plan"):
                    self.assertNotIn("````markdown", a_txt, f"{stage} CU 不应重贴整篇知识正文")
                    self.assertNotIn("````markdown", b_txt, f"{stage} CU 不应重贴整篇知识正文")
                else:
                    self.assertIn("````markdown", a_txt, f"{stage} 后四阶段应保留整篇知识正文投递")
                    self.assertIn("````markdown", b_txt, f"{stage} 后四阶段应保留整篇知识正文投递")
                    self.assertNotIn(ELSEWHERE_QUIET, b_txt, f"{stage} 仍重复铺陈本单位不适用项 OBS-06")


class AUnitCarryingNoJudgementStillGetsTheShared(ChainCase):
    """只承担运行视图的施工单位：没有落在它设计责任内的判断，但需求级公共依据仍是它的判断依据，
    作者任务与审查判断表都列出；两组都空才说没有相关判断。"""
    STEPS = ()
    PATTERN = "none"
    LONE = "balance-watch"

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        base = cls.root / "doc" / "features" / BLUEPRINT
        text = (base / "balance-refresh" / "change-unit.yaml").read_text(encoding="utf-8")
        text = text.replace("change_unit_id: balance-refresh", f"change_unit_id: {cls.LONE}")
        head, tail = text.split("design_refs:\n", 1)
        refs, after = tail[:tail.index("touches:")], tail[tail.index("touches:"):]
        runtime = refs[:refs.index("  - artifact: component-blueprint@1", 4)].replace(
            "kind: node\n      id: wallet-main-module\n      view_id: development", "kind: view\n      id: runtime")
        (base / cls.LONE).mkdir()
        (base / cls.LONE / "change-unit.yaml").write_text(head + "design_refs:\n" + runtime + after, encoding="utf-8")

    def test_the_review_table_keeps_the_common_rows(self) -> None:
        lone = cu_id(BLUEPRINT, self.LONE)
        proc = subprocess.run(["node", "--input-type=module", "-e", SIBLING_PROBE, str(self.root.as_posix()), lone],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-600:])
        out = json.loads(proc.stdout)[lone]
        out["review"] = expand_pre_verifier(self.root, out["review"])
        self.assertEqual([], out["decisions"], "夹具变了：这个单位不该有落在它设计责任内的判断")
        self.assertTrue(out["global"], "夹具变了：要有需求级公共依据")
        self.assertNotIn("没有与本施工单位相关的知识判断", out["review"])
        for d in out["global"]:
            self.assertIn(f"| {d} |", out["review"])
            self.assertIn(f"`{d}`", out["facts"], "作者任务与审查表不同源")


class APlanWithoutAProjectionWritesItsOwnContract(ChainCase):
    """设计对象只带义务与角色、不带机器契约：原生 contracts 投影是 absent，plan 阶段不回蓝图补、自己写契约。
    作者任务说明由本阶段写；按设计写出的契约把承接的义务与角色落到实体上，plan 门禁照常核过。"""
    NESTED = False

    def test_a_contract_the_plan_writes_carries_the_duties(self) -> None:
        # 1) 写契约前：作者接到的是设计未给投影的提示与派生义务
        out = self.probe()
        duties = out["author"].split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0]
        self.assertIn("设计没有给本施工单位的机器契约投影", duties)
        self.assertIn(KNOWLEDGE_REF, duties, "承接的适用条目没交给写契约的作者")

        # 2) 按第 3 块把本单位义务与角色写进 contracts.yaml 后，生产校验消费作者写入的义务与角色
        body = yaml.safe_load(textwrap.dedent(self.removed))["contracts"]
        body["interfaces"][0]["pattern_roles"] = [{"pattern_ref": PATTERN_REF, "role": "节点表"}]
        self.variant("contracts.yaml", yaml.safe_dump(body, allow_unicode=True, sort_keys=False))
        got = self.probe(fresh=True)
        self.assertEqual(KNOWLEDGE_REF, (got["must"] or [{}])[0].get("source_ref"), got["problems"])
        self.assertNotIn("没有实体扛着", got["gate"], got["gate"])
        self.assertNotIn("没有实体承担", got["gate"], got["gate"])


#: 阶段实际消费者：原生阶段解析（本阶段与 plan）、本阶段门禁，plan 阶段再加原生的设计权威对齐（与原生 plan 检查同一函数）
STAGE_PROBE = """
import { pathToFileURL } from 'node:url';
const [root, feature, phase] = process.argv.slice(1);
const base = pathToFileURL(root + '/doc/extensions/devops/base/hooks/').href;
const access = await import(base + 'shared/framework-access.mjs');
const gate = await (await import(base + phase + '/post_check.mjs')).default({ phase, feature, projectRoot: root });
const view = f => ({ status: f.status, issues: f.issues, inputs: Object.fromEntries(Object.entries(f.inputs).map(([k, v]) => [k, [v.state, v.binding?.source ?? null]])) });
const here = access.readFeature(root, feature, phase);
const n = access.loadNative(root);
const p = n.module('scripts/utils/blueprint-skill-projection.ts');
const drift = phase === 'plan' ? p.authoritativeContentDrift(root, feature, n.frameworkRoot, 'contracts', here.spec?.contracts ?? {}) : null;
process.stdout.write(JSON.stringify({ ...view(here), plan: view(access.readFeature(root, feature, 'plan')), gate: gate.message ?? '', ok: gate.ok !== false,
  drift: drift && { state: drift.state, items: (drift.items ?? []).map(i => [i.id, i.field]), expected: drift.items?.[0]?.expected ?? null } }));
"""

#: 模块节点验收的同一条（spec 作者按设计写出的验收）
ACCEPTANCE_TEXT = {"schema_version": "1.0", "feature": CU, "criteria": [{
    "id": "AC-001", "prd_function": None, "priority": "P0", "description": "返回首页时余额刷新", "testable": True,
    "verification_steps": ["切到其他页面后返回首页"], "expected_result": "账户卡片展示最新余额", "ut_layer": "device",
    "device_focus": "返回首页后账户卡片余额文本更新"}], "boundaries": []}


class StageCase(ChainCase):
    def stage(self, phase: str) -> dict:
        proc = subprocess.run(["node", "--input-type=module", "-e", STAGE_PROBE, str(self.root.as_posix()), CU, phase],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)


ACCEPTANCE_CHECK = """
import { pathToFileURL } from 'node:url';
const [root, feature, acceptanceJson] = process.argv.slice(1);
const base = pathToFileURL(root + '/doc/extensions/devops/base/hooks/').href;
const ka = await import(base + 'shared/knowledge-application.mjs');
const knowledge = (await import(base + 'shared/knowledge.mjs')).activeKnowledge(root);
const active = ka.activation(root, knowledge);
const judged = ka.featureKnowledge(root, feature);
const acceptance = JSON.parse(acceptanceJson);
process.stdout.write(JSON.stringify(ka.knowledgeAcceptanceProblems({ knowledge, active, judged, acceptance })));
"""


class TheAcceptanceOwnershipIsCheckedPerReference(ChainCase):
    """spec、plan 共用的验收知识归属检查：真实工程取出的激活知识与本单位判断，喂不同的验收，逐类点名；它不读文件。"""
    ELSEWHERE = True
    STEPS = ()

    def check(self, criteria: list[dict]) -> list[str]:
        acceptance = json.dumps({"criteria": criteria, "boundaries": []}, ensure_ascii=False)
        proc = subprocess.run(["node", "--input-type=module", "-e", ACCEPTANCE_CHECK, str(self.root.as_posix()), CU, acceptance],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def test_each_kind_of_wrong_reference_is_named(self) -> None:
        stray = "doc/extensions/devops/knowledge/constraints/not-active.md#X-01"
        problems = self.check([{"id": "AC-1", "knowledge_refs": [KNOWLEDGE_REF]}, {"id": "AC-2", "knowledge_refs": [KNOWLEDGE_REF]},
                               {"id": "AC-3", "knowledge_refs": [stray]},
                               {"id": "AC-4", "knowledge_refs": [ELSEWHERE_REF]}, {"id": "AC-5", "knowledge_refs": [ELSEWHERE_REF]}])
        text = "\n".join(problems)
        self.assertIn(f"「AC-3」：knowledge_refs 的 {stray} 不是激活规约的条目", text)
        self.assertIn(f"「AC-4、AC-5」：knowledge_refs 的 {ELSEWHERE_REF} 不是本施工单位承接的适用规约条目", text, "同一条目的几条验收要全保留")
        self.assertNotIn("没有验收条目承接", text, "两条验收都承接了 OBS-02")
        self.assertEqual(2, len(problems), problems)

        # 应用义务未桥接时报告对象及去向
        unbridged = self.check([{"id": "AC-1", "description": "返回首页时余额刷新"}])
        self.assertEqual(1, len(unbridged), unbridged)
        self.assertIn("由本施工单位承接，没有验收条目承接——验收由蓝图承担对象给出的，交设计负责方", unbridged[0])
        self.assertIn(f"两种都在 knowledge_refs 列 {KNOWLEDGE_REF}", unbridged[0])


class ASpecWithoutAnAcceptanceProjectionWritesItsOwn(StageCase):
    """设计对象既不带验收也不带契约：spec 阶段的验收投影是 absent，spec 自己写 acceptance.yaml。写出之前 plan 被原生挡在缺验收；
    写出的验收由 spec 门禁核承接，plan 阶段改按这份阶段产物解析验收。"""
    NESTED = False
    ACCEPTANCE = False

    def test_the_spec_writes_the_acceptance_and_the_plan_reads_it(self) -> None:
        before = self.stage("spec")
        self.assertEqual(("ok", ["absent", None]), (before["status"], before["inputs"]["acceptance"]), before)
        self.assertIn("acceptance=absent", json.dumps(before["plan"]["issues"], ensure_ascii=False))
        self.variant("acceptance.yaml", yaml.safe_dump(ACCEPTANCE_TEXT, allow_unicode=True, sort_keys=False))
        unbridged = self.stage("spec")
        self.assertIn("由本施工单位承接，没有验收条目承接——验收由蓝图承担对象给出的，交设计负责方", unbridged["gate"])
        self.assertIn(f"在 acceptance.yaml 补一条 criteria；两种都在 knowledge_refs 列 {KNOWLEDGE_REF}", unbridged["gate"])
        bridged = json.loads(json.dumps(ACCEPTANCE_TEXT))
        bridged["criteria"][0]["knowledge_refs"] = [KNOWLEDGE_REF]
        self.variant("acceptance.yaml", yaml.safe_dump(bridged, allow_unicode=True, sort_keys=False))
        after = self.stage("spec")
        self.assertTrue(after["ok"], after["gate"])
        artifact = ["resolved", {"kind": "artifact", "artifact": "acceptance@1"}]
        self.assertEqual((artifact, "ok"), (after["inputs"]["acceptance"], after["plan"]["status"]), after["plan"])
        self.assertEqual(artifact, after["plan"]["inputs"]["acceptance"])

        # 原生身份下可在承接条目之外合法局部深化业务验收与更细的承接条目
        local = {**bridged["criteria"][0], "id": "AC-003", "description": "刷新失败时页面仍在等待态"}
        local.pop("knowledge_refs", None)
        deeper = {**bridged["criteria"][0], "id": "AC-004", "description": "刷新失败日志带页面与原因",
                  "knowledge_refs": [KNOWLEDGE_REF]}
        bridged["criteria"] += [local, deeper]
        self.variant("acceptance.yaml", yaml.safe_dump(bridged, allow_unicode=True, sort_keys=False))
        deepened = self.stage("spec")
        self.assertTrue(deepened["ok"], deepened["gate"])
        self.assertEqual("ok", deepened["plan"]["status"], deepened["plan"])
        self.assertEqual(artifact, deepened["plan"]["inputs"]["acceptance"])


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
    同时保住已有 contracts.yaml 不动。"""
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


class S05PlanOptionalChapterThreeStatesTests(unittest.TestCase):
    """S05 Plan 可选章三分流真实 gate 校验：
    1) 确有义务且缺「宿主扩展（可选）」章 → 阻断；
    2) 有效依据齐全且确无义务（applied=0, selected=0, stat=none） → 允许省略该章（已写仍核结构与合法引用）；
    3) 知识或统计投影未解析（unresolved/empty/激活知识损坏） → 保留实因、不得以空集合放行、列前置，已知义务仍分别核。
    """

    def _make_cu(self, *, with_obligations: bool, stat_mode: str = "none") -> Path:
        tmp = tempfile.mkdtemp(prefix="story-s05-plan-host-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = make_project(root=Path(tmp) / "p")
        bp_path = root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
        bp_text = bp_path.read_text(encoding="utf-8")
        old_sha = sha(bp_path)
        old_stamp = bp_text.split("source_fingerprint: ", 1)[1].split("\n", 1)[0]

        active = design_kit.active_constraints(root, design_kit.ACCESS)
        if with_obligations:
            judgements = [design_kit.rule_judgement("OBS-02", "applied", "刷新失败要记日志")]
            method = "                - name: refreshBalance\n"
            bp_text = bp_text.replace(
                method,
                method + f"                  must:\n                    - text: 刷新失败记日志\n                      source_ref: {KNOWLEDGE_REF}\n                      verify: ut\n",
                1,
            )
            last = "              device_focus: 返回首页后账户卡片余额文本更新\n          boundaries: []\n"
            bp_text = bp_text.replace(last, last.split("          boundaries")[0] + BRIDGED_CRITERION + "          boundaries: []\n", 1)
        else:
            judgements = []
        knowledge, attach = design_kit.knowledge_facts(judgements, active, False, acceptance=False)
        bp_text = bp_text.replace("  facts:\n", "  facts:\n" + knowledge, 1).replace(
            "  inputs:\n",
            "  inputs:\n    knowledge_context: "
            + json.dumps(design_kit.knowledge_context(root, design_kit.ACCESS), ensure_ascii=False) + "\n",
            1,
        )
        if stat_mode == "unresolved":
            bp_text += (
                "story_details:\n"
                "  - id: detail-bad-ref\n    kind: event\n    title: 坏归属埋点\n"
                "    body: 坏引用。\n    evidence_refs:\n      - view:logical/node:nonexistent-node\n"
            )
        elif stat_mode == "empty":
            bp_text += (
                "story_details:\n"
                "  - id: detail-empty-table\n    kind: event\n    title: 无表埋点\n"
                "    body: 无统计点表的纯说明。\n    evidence_refs:\n      - " + MODULE + "\n"
            )
        elif stat_mode == "ready":
            bp_text += STAT_DETAIL
        if attach:
            bp_text = design_kit.with_entities(bp_text, attach)
        bp_path.write_bytes(bp_text.encode("utf-8"))
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", design_kit.REFINGERPRINT, str(root), str(design_kit.ACCESS), BLUEPRINT, str(bp_path)],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(0, proc.returncode, proc.stderr)
        unit = root / "doc/features" / BLUEPRINT / "balance-refresh/change-unit.yaml"
        new_stamp = bp_path.read_text(encoding="utf-8").split("source_fingerprint: ", 1)[1].split("\n", 1)[0]
        unit.write_bytes(unit.read_bytes().replace(old_sha.encode(), sha(bp_path).encode()).replace(old_stamp.encode(), new_stamp.encode()))
        prepare(root, "materialize")
        prepare(root, "freeze", requested_results=("返回首页余额刷新", "plan.md"))
        return root

    def _run_plan_gate(self, root: Path, plan_md: str) -> dict:
        pfile = root / "doc/features" / BLUEPRINT / "balance-refresh/plan/plan.md"
        pfile.parent.mkdir(parents=True, exist_ok=True)
        pfile.write_text(plan_md, encoding="utf-8")
        js = (
            "const [url, root, feat] = process.argv.slice(1);"
            "const fn = (await import(url)).default;"
            "process.stdout.write(JSON.stringify(await fn({ phase: 'plan', feature: feat, projectRoot: root })));"
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", js,
             (root / "doc/extensions/devops/base/hooks/plan/post_check.mjs").resolve().as_uri(),
             str(root), CU],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(0, proc.returncode, proc.stderr)
        return json.loads(proc.stdout)

    def test_three_states_of_plan_optional_host_chapter(self) -> None:
        # 1) 确有义务（适用规约 + 真实统计点）且缺「宿主扩展（可选）」章 → 阻断，同时核非空错误引用与真实统计点
        r1 = self._make_cu(with_obligations=True, stat_mode="ready")
        res_missing = self._run_plan_gate(r1, "# Plan\n\n## 1. 概述\n\n省略宿主章。\n")
        self.assertFalse(res_missing.get("ok"), res_missing)
        self.assertIn("宿主扩展（可选）", res_missing["message"])
        self.assertIn("余额刷新 / 保存结果", res_missing["message"])

        res_bad_ref = self._run_plan_gate(
            r1,
            "# Plan\n\n## 宿主扩展（可选）\n\n### 规约落实到实体\n\n" + RULES + "\n见 AC-999。\n\n"
            "### 埋点\n\n" + POINTS,
        )
        self.assertFalse(res_bad_ref.get("ok"), res_bad_ref)
        self.assertIn("AC-999", res_bad_ref["message"])
        self.assertNotIn("余额刷新 / 保存结果", res_bad_ref["message"])

        # 2) 有效依据齐全且确无义务 → 允许省略「宿主扩展（可选）」章；若已写仍核结构与合法引用
        r2 = self._make_cu(with_obligations=False, stat_mode="none")
        res_omit_ok = self._run_plan_gate(r2, "# Plan\n\n## 1. 实现\n\n无宿主义务。\n")
        self.assertTrue(res_omit_ok.get("ok"), res_omit_ok)
        res_written_bad = self._run_plan_gate(
            r2,
            "# Plan\n\n## 宿主扩展（可选）\n\n### 规约\n\n| 编号 | 判定 |\n|---|---|\n| ZZZ-99 | 误写 |\n\n引用 AC-999。\n",
        )
        self.assertFalse(res_written_bad.get("ok"), res_written_bad)
        self.assertIn("ZZZ-99", res_written_bad["message"])
        self.assertIn("AC-999", res_written_bad["message"])

        # 3a) 统计投影未解析（unresolved 坏归属）→ 保留实因、不得以空集合放行
        r3a = self._make_cu(with_obligations=False, stat_mode="unresolved")
        res_unres = self._run_plan_gate(r3a, "# Plan\n\n## 1. 实现\n\n缺章。\n")
        self.assertFalse(res_unres.get("ok"), res_unres)
        self.assertIn("nonexistent-node", res_unres["message"])
        self.assertIn("宿主扩展（可选）", res_unres["message"])

        # 3b) 统计投影 empty（无统计点表的本 CU 埋点明细）→ 保留未解析提示、不静默当确无义务放行
        r3b = self._make_cu(with_obligations=False, stat_mode="empty")
        res_empty = self._run_plan_gate(r3b, "# Plan\n\n## 1. 实现\n\n缺章。\n")
        self.assertTrue(res_empty.get("ok"), res_empty)
        frags = "\n".join(res_empty.get("promptFragments") or [])
        self.assertIn("宿主扩展（可选）", frags)
        self.assertIn("detail-", frags)

        # 3c) 激活知识损坏 + 同时存在已知埋点/设计判断缺失 → 保留知识实因
        (r2 / "doc/extensions/devops/knowledge/manifest.yaml").write_text("entries:\n  - path: facts/missing.md\n    enabled: true\n", encoding="utf-8")
        res_bad_k = self._run_plan_gate(r2, "# Plan\n\n## 1. 实现\n\n缺章。\n")
        self.assertFalse(res_bad_k.get("ok"), res_bad_k)
        self.assertIn("facts/missing.md", res_bad_k["message"])
        self.assertIn("宿主扩展（可选）", res_bad_k["message"])


class S21PartialChainRegisteredStoryDualBodyTests(unittest.TestCase):
    """S21/S25 端到端：同一已登记 AR/story.md（story_written）+ 获准 CU（初始无 contracts.yaml、无 facts.md），
    部分入链 phase_chain=["plan"] + requested_results=["spec.md", "plan.md"]：
    1) 首次冻结前先跑 prepare-blueprint-design --phase spec，再一次性 --prepare-scope + --freeze-scope（唯一指纹 fp）；
    2) 早跑拒绝：Spec 未闭环发布前直调 harness-runner --phase plan 失败；未闭环 facts.md（established_by: spec）
       使 resolveFeature(..., 'plan') 返回 status='invalid'、facts_context=None 并原样保留原生 facts input invalid；
    3) 同一首次冻结 fp 下走 Spec（knowledge-task 第 1 块分开呈现 phase_chain / requested_results / required_outputs / facts.md 归属）
       → Spec 独核 + --sync-closure 发布基线；
    4) Spec 闭环后 resolveFeature(..., 'plan') 获 has_baseline=True, baseline_established_by='spec'，在同一个 fp 上完成 Plan delta 与全链闭合；
    5) 另行探针固定 Maison 3.1.0 在未物化 acceptance.yaml 时请求 spec.md 的原生 check-spec 行为边界。"""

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

    def _setup_registered_story_project(self) -> tuple[Path, Path, Path, Path, bytes]:
        tmp = tempfile.mkdtemp(prefix="story-s21-partial-chain-")
        self.addCleanup(shutil.rmtree, tmp, True)
        root = make_project(root=Path(tmp) / "p")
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
        for rel in self.EXPLORED:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO / "demo" / rel, root / rel)
        (root / "framework.local.json").write_text(json.dumps({"schema_version": "1.0", "agent_adapter": "codex"}), encoding="utf-8")

        feat_root = root / "doc" / "features" / BLUEPRINT
        unit = feat_root / "balance-refresh"
        inbox = feat_root / "inbox"
        (inbox / "RR").mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / REQUIREMENT, inbox / "RR" / "prd.md")
        (inbox / ".classify.json").write_text('{"RR/prd.md": "RR"}', encoding="utf-8")
        access = root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
        flow_py = root / "doc/extensions/devops/base/skills/story/scripts/core/story_flow.py"
        import_py = root / "doc/extensions/devops/base/skills/story/scripts/core/import_sources.py"
        build_mjs = root / "doc/extensions/devops/base/skills/story/scripts/core/story-build.mjs"

        def flow(*args: str) -> dict:
            p = subprocess.run([sys.executable, str(flow_py), *args, "--feature", BLUEPRINT, "--project-root", str(root)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(0, p.returncode, f"{args}: {p.stdout}\n{p.stderr}")
            return json.loads(p.stdout[p.stdout.index("{"):])

        imp = subprocess.run([sys.executable, str(import_py), "--feature", BLUEPRINT, "--project-root", str(root)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, imp.returncode, imp.stdout + imp.stderr)
        src = feat_root / "AR" / "story-src"
        design_fixture.walk_to_design(flow, src, access, hand=False)

        bp_path = feat_root / "blueprint" / "component-blueprint.yaml"
        old_bp = bp_path.read_bytes()
        old_sha = sha(bp_path)
        old_fp = yaml.safe_load(old_bp.decode("utf-8"))["source_fingerprint"]
        items = design_fixture.handed_items(root, BLUEPRINT, access)
        self.assertTrue(items)
        bp_path.write_bytes(design_fixture.consume_items(old_bp.decode("utf-8"), items).encode("utf-8"))
        refp = subprocess.run(["node", "--input-type=module", "-e", design_fixture.REFINGERPRINT,
                               str(root), str(access), BLUEPRINT, str(bp_path)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, refp.returncode, refp.stdout + refp.stderr)
        new_bp = bp_path.read_bytes()
        new_sha = sha(bp_path)
        new_fp = yaml.safe_load(new_bp.decode("utf-8"))["source_fingerprint"]
        cu_path = unit / "change-unit.yaml"
        cu_path.write_text(cu_path.read_text(encoding="utf-8").replace(old_fp, new_fp).replace(old_sha, new_sha), encoding="utf-8")
        design_fixture.render_projection(root, BLUEPRINT, access)

        r = subprocess.run(["node", str(build_mjs), "skeleton", "--feature", BLUEPRINT, "--project-root", str(root)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        fixture_ar = REPO / "test/fixtures/failure-modes/R01-verdict-echo/good/doc/features/REQ-DEMO/AR"
        shutil.copy2(fixture_ar / "story-src" / "story-template.md", src / "story-template.md")
        story_text = (fixture_ar / "story.md").read_text(encoding="utf-8").replace("# REQ-DEMO 甲需求", f"# {BLUEPRINT} 首页余额刷新", 1)
        head_part, _, _ = story_text.partition("### 材料清单\n")
        (feat_root / "AR" / "story.md").write_text(
            head_part + "### 材料清单\n\n本篇据以写成的材料。\n\n| 材料 | 来源 | 贡献 |\n|---|---|---|\n"
            "| 首页余额刷新 PRD ([inbox/RR/prd.md](../inbox/RR/prd.md)) | [inbox/RR/prd.md](../inbox/RR/prd.md) | 返回首页余额刷新业务诉求与验收。 |\n",
            encoding="utf-8",
        )
        for cmd in (
            ["node", str(build_mjs), "project", "--feature", BLUEPRINT, "--project-root", str(root)],
            ["node", str(build_mjs), "review", "--action", "prepare", "--reader", "task", "--feature", BLUEPRINT, "--project-root", str(root)],
        ):
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(0, r.returncode, r.stdout + r.stderr)
        design_fixture.write_review(root, BLUEPRINT, "pass")
        for cmd in (
            ["node", str(build_mjs), "review", "--action", "prepare", "--reader", "task", "--feature", BLUEPRINT, "--project-root", str(root)],
            [sys.executable, str(flow_py), "story", "--feature", BLUEPRINT, "--project-root", str(root)],
            ["node", str(build_mjs), "check", "--deliver", "--feature", BLUEPRINT, "--project-root", str(root)],
        ):
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(0, r.returncode, r.stdout + r.stderr)

        # 严格前提核实：story_written + 无两阶段投影 + 无预写 facts.md，同时补写 schema: 1 state.json 供 S04 observe_target 绑定核验
        self.assertEqual("story_written", json.loads((src / "story-flow.json").read_text(encoding="utf-8"))["status"])
        story_sha = hashlib.sha256((feat_root / "AR" / "story.md").read_bytes()).hexdigest()
        (src / "state.json").write_text(json.dumps({
            "schema": 1, "feature": BLUEPRINT,
            "story": {"registered_at": "2026-12-06T00:00:00Z", "story_sha256": story_sha},
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        self.assertFalse((unit / "acceptance.yaml").exists())
        self.assertFalse((unit / "contracts.yaml").exists())
        self.assertFalse((unit / "context" / "facts.md").exists())
        return root, fw, unit, cu_path, new_bp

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
        p_req = subprocess.run(["node", str(kt), "--project-root", str(root), "--feature", CU, "--prepare-cu-request"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, p_req.returncode, p_req.stdout + p_req.stderr)
        cu_req_rel = json.loads(p_req.stdout)["path"]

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
        ph = self._native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        p_sum = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertTrue(p_sum.get("verifier_request"), ph.stdout[-2000:] + ph.stderr[-600:])
        p_req = json.loads((root / p_sum["verifier_request"]).read_text(encoding="utf-8"))
        (root / p_sum["verifier_report"]).write_text(
            self._stand_in((root / p_req["prompt_path"]).read_text(encoding="utf-8"), p_req["subject_id"], "plan"),
            encoding="utf-8",
        )
        p_sync = self._native_cli(root, "harness-runner.ts", "--sync-closure", "--project-root", str(root), "--phase", "plan", "--feature", CU)
        self.assertEqual(0, p_sync.returncode, p_sync.stdout + p_sync.stderr)
        p_after = json.loads((unit / "plan" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(("PASS", "closed"), (p_after.get("verdict"), p_after.get("closure_status")), p_after)
        plan_manifest = json.loads((unit / "plan" / "reports" / "phase-evidence-manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(any(o["path"].endswith("contracts.yaml") for o in plan_manifest["outputs"]), plan_manifest)
        self.assertTrue(any(o["path"].endswith("plan/plan.md") for o in plan_manifest["outputs"]), plan_manifest)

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
            story_build="doc/extensions/devops/base/skills/story/scripts/core/story-build.mjs",
            start_phase="story",
        )
        self.assertEqual("closed", obs["units"][0]["phases"]["spec"]["state"], obs)
        plan_nat = obs["units"][0]["phases"]["plan"]["native"]
        self.assertEqual({"summary": True, "closure": True, "verdict": "PASS", "missing": []}, plan_nat["completion"], plan_nat)
        self.assertEqual("fresh", plan_nat["freshness"]["verdict"], plan_nat)
        self.assertTrue(plan_nat["verifier"]["ok"], plan_nat)
        self.assertTrue(obs["units"][0]["requirement_binding"]["ok"], obs["units"][0]["requirement_binding"])

    def test_derived_acceptance_spec_without_acceptance_yaml_hits_fixed_maison_check_spec_boundary(self) -> None:
        """S25 边界探针：不跑 prepare-blueprint-design --phase spec（无物理 acceptance.yaml、仅蓝图派生验收）时，
        请求 spec.md + plan.md 在首次冻结下验证：resolveFeature 如实给出 derived acceptance，而固定 Maison 3.1.0 check-spec.ts
        在 spec.md 路径仍要求物理 acceptance.yaml（acceptance_yaml_present=FAIL）——保留原生拒绝作为固定 Maison 边界。"""
        root, fw, unit, _cu_path, new_bp = self._setup_registered_story_project()
        kt = root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
        p_req = subprocess.run(["node", str(kt), "--project-root", str(root), "--feature", CU, "--prepare-cu-request"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, p_req.returncode, p_req.stdout + p_req.stderr)
        cu_req_rel = json.loads(p_req.stdout)["path"]

        scope_proc = self._native_cli(
            root, "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(fw),
            "--feature", CU, "--prepare-scope", "--completion-target", "request",
            "--requested-phases", "spec,plan", "--requested-results", "spec.md", "--requested-results", "plan.md",
            "--requirement-file", cu_req_rel,
        )
        self.assertEqual(0, scope_proc.returncode, scope_proc.stdout + scope_proc.stderr)
        fr = subprocess.run(["node", str(kt), "--project-root", str(root), "--feature", CU, "--freeze-scope"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)

        c_s, f_s = self._read_feature(root, "spec")
        self.assertEqual(0, c_s, f_s)
        self.assertEqual(["plan"], f_s["phase_chain"])
        self.assertEqual("derive", f_s["inputs"]["acceptance"]["binding"]["source"]["kind"])
        self.assertIn("acceptance.yaml", f_s["required_outputs"])
        self.assertIn("spec/spec.md", f_s["required_outputs"])
        fp = f_s["frozen_scope_fingerprint"]

        self._write_spec_facts(unit, fp)
        fid_init = self._native_cli(root, "scripts/fidelity-intent-init.ts", "--project-root", str(root),
                                    "--feature", CU, "--requirement-file", cu_req_rel)
        self.assertEqual(0, fid_init.returncode, fid_init.stdout + fid_init.stderr)
        self._write_spec_md(root, unit, new_bp)
        self.assertFalse((unit / "acceptance.yaml").exists())

        sh = self._native_cli(root, "harness-runner.ts", "--project-root", str(root), "--phase", "spec", "--feature", CU)
        self.assertNotEqual(0, sh.returncode)
        s_sum = json.loads((unit / "spec" / "reports" / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual("FAIL", s_sum.get("verdict"), s_sum)
        acc_check = next((c for c in (s_sum.get("blockers") or []) if c.get("id") == "acceptance_yaml_present"), None)
        self.assertIsNotNone(acc_check, s_sum)
        self.assertEqual("FAIL", acc_check.get("status"), acc_check)
        self.assertEqual("check-spec.ts", acc_check.get("source"), acc_check)


if __name__ == "__main__":
    unittest.main()
