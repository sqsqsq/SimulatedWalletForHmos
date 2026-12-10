"""埋点逐点落实：设计里的统计点从蓝图的埋点明细读，plan 的逐点表按列名找，不认固定章节。

锁的是读法：蓝图 `story_details` 里 `kind: event`、依据落在本施工单位设计引用上的明细，正文里表头含「统计点」的表逐行是
统计点；plan.md 里表头同时含「统计点」与「责任方法」的表在哪一节都认，同一统计点可以多行。没有蓝图、没有落在本单位的
明细、明细里没有统计点表各自说清，不当作「有统计点」。
"""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from ext_workspace import DEV_EXT

MODULE = (DEV_EXT / "base" / "hooks" / "shared" / "stat-points.mjs").resolve().as_uri()

EVENT = """总述：开票结果进成功率统计。

#### 电子发票开具成功率

成功数 / 发起数。

| 统计点 | 业务动作 | 实际适用结果 |
|---|---|---|
| 开票流程 / 提交 | 点提交 | 成功、失败 |
| 开票流程 / 回执 | 收到回执 | 成功 |
"""

PLAN = """# 计划

## 宿主扩展（可选）

### 埋点

| 统计点 | 结果 | 责任方法 |
|---|---|---|
| 开票流程 / 提交 | 成功 | InvoiceService.submit |
| 开票流程/提交 | 失败 | `InvoiceService.submit` |
"""

BARE_PLAN = """# 计划

## 3. 开票

| 统计点 | 结果 | 责任方法 |
|---|---|---|
| 开票流程 / 提交 | 成功 | InvoiceService.submit |
| 开票流程/提交 | 失败 | `InvoiceService.submit` |
"""


def run(expr: str, design: dict | None = None, plan: str = "") -> object:
    script = (f"const m = await import({json.dumps(MODULE)});"
              "const [design, plan] = JSON.parse(process.argv[1]);"
              "if (design) design.scope = design.scope ? new Set(design.scope) : null;"
              f"process.stdout.write(JSON.stringify({expr}));")
    proc = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps([design, plan], ensure_ascii=False)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def design(details: list[dict], scope: list[str] | None = ("view:runtime/flow:invoice",)) -> dict:
    return {"blueprint": {"blueprint_id": "bp-invoice", "story_details": details}, "scope": list(scope) if scope else None}


def detail(kind: str = "event", body: str = EVENT, refs: tuple[str, ...] = ("view:runtime/flow:invoice",)) -> dict:
    return {"id": "detail-invoice", "kind": kind, "title": "开票埋点", "body": body, "evidence_refs": list(refs)}


class PlanRowsAreFoundByTheirColumns(unittest.TestCase):

    def test_s41_distinct_columns_annotated_headers_multi_methods_and_order_swap(self) -> None:
        swapped = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 责任方法（接口.方法） | 结果 | 统计点（主点位） |\n|---|---|---|\n"
            "| Gateway.save、Gateway.flush | 成功 | 保存结果 |\n"
            "| `Gateway.save` | 失败 | 保存结果 |\n"
        )
        rows = run("m.planStatRows(plan)", plan=swapped)
        self.assertEqual(
            [["保存结果", ["Gateway.save", "Gateway.flush"]], ["保存结果", ["Gateway.save"]]],
            [[r["point"], r["methods"]] for r in rows],
        )

    def test_s41_r4_rejects_history_subsections_no_full_doc_fallback_and_accepts_colon_annotation(self) -> None:
        """S41 R4：拒收缺方法列/单列/历史表/「历史埋点示例」/「埋点」下「历史示例」子节，完整 Plan 缺职责段不回捞全文，历史与当前共存只读当前表，支持「责任方法：接口.方法」附注。"""
        single_col = "# 计划\n\n| 统计点与责任方法示例 |\n|---|\n| Gateway.save |\n"
        hist_only = "# 计划\n\n| 历史统计点示例 | 原责任方法示例 |\n|---|---|\n| Gateway.save | Gateway.save |\n"
        hist_outside_empty_events = (
            "# 计划\n\n## 1. 历史参考\n\n| 统计点 | 责任方法 |\n|---|---|\n| 旧点 | OldService.save |\n\n"
            "## 宿主扩展（可选）\n\n### 埋点\n\n待补充当前逐点表。\n"
        )
        coexist = (
            "# 计划\n\n## 1. 历史方案示例\n\n| 历史统计点示例 | 原责任方法示例 |\n|---|---|\n| 旧点 | OldService.save |\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 历史对照点 | Legacy.run |\n\n"
            "## 宿主扩展（可选）\n\n### 埋点\n\n| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
            "| 当前提交 | 成功 | Gateway.save |\n"
        )
        hist_sub = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 历史埋点示例\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 当前提交 | Gateway.save |\n"
        )
        nested_hist = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n#### 历史示例\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 当前提交 | Gateway.save |\n"
        )
        colon_plan = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点：主点位 | 结果 | 责任方法：接口.方法 |\n|---|---|---|\n"
            "| 当前提交 | 成功 | Gateway.save |\n"
        )
        dual_col = "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n| 统计点/责任方法 | 结果 |\n|---|---|\n| Gateway.save | 成功 |\n"
        hist_note = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点（历史参考）\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 当前提交 | Gateway.save |\n"
        )
        both = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 当前提交 | Gateway.save |\n\n"
            "#### 历史对照\n\n| 统计点 | 责任方法 |\n|---|---|\n| 旧点 | Legacy.old |\n"
        )
        no_method_in_section = f"# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n{EVENT}\n"
        cases = {
            "missing_method_raw": EVENT,
            "missing_method_section": no_method_in_section,
            "single_col": single_col,
            "hist_only": hist_only,
            "hist_outside_empty_events": hist_outside_empty_events,
            "coexist": coexist,
            "hist_sub": hist_sub,
            "nested_hist": nested_hist,
            "bare_plan": BARE_PLAN,
            "colon_plan": colon_plan,
            "dual_col": dual_col,
            "hist_note": hist_note,
            "both": both,
        }
        got = run(
            "(() => { const out = {};"
            " for (const [k, md] of Object.entries(plan)) out[k] = m.planStatRows(md).map(r => [r.point, r.methods]);"
            " out.cols_ok = m.statTableCols(['统计点：主点位', '结果', '责任方法：接口.方法'], ['统计点', '责任方法']);"
            " out.cols_dual = m.statTableCols(['统计点/责任方法', '结果'], ['统计点', '责任方法']);"
            " return out; })()",
            plan=cases,
        )
        for empty_key in ("missing_method_raw", "missing_method_section", "single_col", "hist_only",
                          "hist_outside_empty_events", "hist_sub", "nested_hist", "bare_plan", "dual_col", "hist_note"):
            with self.subTest(case=empty_key):
                self.assertEqual([], got[empty_key])
        for cur_key in ("coexist", "colon_plan", "both"):
            with self.subTest(case=cur_key):
                self.assertEqual([["当前提交", ["Gateway.save"]]], got[cur_key])
        self.assertEqual([0, 2], got["cols_ok"])
        self.assertIsNone(got["cols_dual"])


    def test_s22_mixed_connector_and_valid_plus_mixed_tables_are_diagnosed_without_wordlist(self) -> None:
        """S22 R2：去掉有限连接词黑名单；未拆两职责却承载统计点/方法数据的表（含「统计点以及责任方法」），
        无论单独出现还是并排在合法表之后均报精确行号、原表头与原表行预览，且行不计入已覆盖；纯说明表继续放行。"""
        # 1) 仅有「统计点以及责任方法」混合表
        mixed_only = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点以及责任方法 | 场景 |\n|---|---|\n"
            "| 余额刷新 HomeRepository.refreshBalance | 返回首页 |\n"
        )
        self.assertEqual([], run("m.planStatRows(plan)", plan=mixed_only))
        only_issues = run("m.planStatTableIssues(plan)", plan=mixed_only)
        self.assertEqual(1, len(only_issues), only_issues)
        self.assertIn("第 7 行", only_issues[0])
        self.assertIn("| 统计点以及责任方法 | 场景 |", only_issues[0])
        self.assertIn("HomeRepository.refreshBalance", only_issues[0])

        # 2) 合法逐点表 + 纯说明表 + 追加的混合数据表：合法表不掩盖混合表，纯说明表不误报
        combo = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点与责任方法说明 | 备注 |\n|---|---|\n"
            "| 仅记录主链路结果 | 辅助说明，无方法调用 |\n\n"
            "| 统计点 | 责任方法 | 结果 |\n|---|---|---|\n"
            "| 余额刷新 | HomeRepository.refreshBalance | 成功 |\n\n"
            "| 统计点以及责任方法 | 场景 |\n|---|---|\n"
            "| 余额刷新 HomeRepository.refreshBalance | 返回首页 |\n"
        )
        rows = run("m.planStatRows(plan)", plan=combo)
        self.assertEqual([["余额刷新", ["HomeRepository.refreshBalance"]]], [[r["point"], r["methods"]] for r in rows])
        combo_issues = run("m.planStatTableIssues(plan)", plan=combo)
        self.assertEqual(1, len(combo_issues), combo_issues)
        self.assertIn("第 15 行", combo_issues[0])
        self.assertIn("| 统计点以及责任方法 | 场景 |", combo_issues[0])
        self.assertNotIn("统计点与责任方法说明", combo_issues[0])

        # 3) S26：说明/备注表含已知点位+方法或文件名、以及结构不确定表（| 埋点记录 | 场景 |）均不硬拦且永不充数，原表通过 extraOut 交独审
        for label, extra_tbl in (
            ("点位+方法说明表", "| 说明 | 备注 |\n|---|---|\n| 余额刷新 | 复用 HomeRepository.refreshBalance |"),
            ("点位+文件名说明表", "| 说明 | 备注 |\n|---|---|\n| 余额刷新 | 详见 docs.md |"),
            ("结构不确定表", "| 埋点记录 | 场景 |\n|---|---|\n| 余额刷新 HomeRepository.refreshBalance | 返回首页 |"),
        ):
            with self.subTest(label=label):
                p = f"# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n{extra_tbl}\n"
                self.assertEqual([], run("m.planStatRows(plan)", plan=p))
                res = run("(() => { const extra = []; const issues = m.planStatTableIssues(plan, extra); return { issues, extra }; })()", plan=p)
                self.assertEqual([], res["issues"], res)
                self.assertEqual(1, len(res["extra"]), res)
                self.assertIn("埋点段附表", res["extra"][0])
                self.assertIn(extra_tbl.splitlines()[0], res["extra"][0])



#: 一条带附加条件、多种结果的合法埋点明细
CONDITIONAL = """保存结果进统计。失败原因必须保留，拒绝时带上拒绝码。

| 统计点 | 业务动作 | 实际适用结果 |
|---|---|---|
| 保存结果 | 点保存 | 成功、拒绝 |
"""

CONTRACTS = {"interfaces": [{"class": "SaveService", "methods": [
    {"name": "save", "description": "统计点「保存结果」：成功报成功；拒绝报拒绝并带拒绝码与失败原因"}, {"name": "load"}]}]}

ACCEPTANCE = {"criteria": [{"id": "AC-001", "description": "拒绝时上报拒绝码", "verification_steps": ["触发一次拒绝"],
                            "expected_result": "统计里有一条拒绝，带拒绝码与失败原因", "ut_layer": "both",
                            "device_focus": "抓包看上报字段"}],
              "boundaries": [{"id": "BD-001", "scenario": "网络断开时保存", "expected": "报拒绝，失败原因为网络"}]}


class TheDeliveryCarriesTheOriginals(unittest.TestCase):
    """没有 plan.md 时送给作者与审查的是原文：明细正文与身份、方法说明、验收完整条目，不是只剩统计点名。"""

    def test_s18_no_regex_exemption_and_mixed_unresolved_never_swallowed(self) -> None:
        """S18 R4：退出纯外部词句正则豁免；中性外部与否定反例同报结构事实 empty 并送原文给独审；混合明细里坏引用永不被吞掉。"""
        # 1) 自然语言来源标签（非有效蓝图设计对象地址）→ unresolved，statDelivery 暴露阻塞缺口
        bad = design([{"id": "detail-borrow-rate", "kind": "event", "title": "借阅成功率",
                       "body": "衡量借阅成功比例。\n\n| 统计点 | 动作 |\n|---|---|\n| 借阅提交 | 点击借阅 |",
                       "evidence_refs": ["RR/prd.md#4.2"]}],
                     scope=["view:runtime/flow:book-borrow"])
        bad_res = run("m.designStatPoints(design)", bad)
        self.assertEqual("unresolved", bad_res["state"], bad_res)
        self.assertTrue(any("detail-borrow-rate" in p and "RR/prd.md#4.2" in p for p in bad_res["problems"]), bad_res)
        delivered = "\n".join(run("m.statDelivery(design, null, null)", bad))
        self.assertIn("归属解析失败", delivered)
        self.assertIn("detail-borrow-rate", delivered)

        # 2) 合法可解析但属其他 CU → missing 且明确归属其他施工单位
        other = design([detail(refs=("view:runtime/flow:other-cu",))], scope=["view:runtime/flow:book-borrow"])
        other["addresses"] = ["view:runtime/flow:book-borrow", "view:runtime/flow:other-cu"]
        other_res = run("(() => { design.addresses = new Set(design.addresses); return m.designStatPoints(design); })()", other)
        self.assertEqual("missing", other_res["state"], other_res)
        self.assertIn("归属其他施工单位", other_res["why"])

        # 3) 正反短句（中性外部 vs 否定“不是纯外部取数”）结构完全等价 → 均为 empty（零正则猜语义），原文均送达独审
        for label, body in (
            ("neutral_external", "由行业平台计算并发布。客户端仅展示月报。"),
            ("negated_local", "不是纯外部取数；本端仍须上报，但当前还没拆统计点表。"),
        ):
            with self.subTest(label=label):
                case = design([{"id": "detail-ind", "kind": "event", "title": "行业月报指标", "body": body,
                                "evidence_refs": ["view:runtime/flow:book-borrow", "gap:metrics-owner"]}],
                              scope=["view:runtime/flow:book-borrow"])
                res = run("m.designStatPoints(design)", case)
                self.assertEqual("empty", res["state"], res)
                self.assertEqual(["gap:metrics-owner"], res["details"][0]["gapRefs"])
                text = "\n".join(run("m.statDelivery(design, null, null)", case))
                self.assertIn(body, text)
                self.assertIn("gap:metrics-owner", text)

        # 4) 混合明细（一条本 CU 无表 + 一条坏引用 lost）→ problems 必保留 lost 归属缺口，绝不被吞
        mixed = design([
            {"id": "detail-ext", "kind": "event", "title": "外部月报", "body": "由行业平台计算并发布。客户端仅展示月报。",
             "evidence_refs": ["view:runtime/flow:book-borrow"]},
            {"id": "lost", "kind": "event", "title": "lost", "body": "借阅转化。\n\n| 统计点 | 动作 |\n|---|---|\n| 借阅 | 提交 |",
             "evidence_refs": ["unknown reference"]},
        ], scope=["view:runtime/flow:book-borrow"])
        mixed_res = run("m.designStatPoints(design)", mixed)
        self.assertEqual("empty", mixed_res["state"], mixed_res)
        self.assertTrue(any("lost" in p and "unknown reference" in p for p in mixed_res["problems"]), mixed_res)

    def test_s21_single_detail_mixed_bad_ref_and_gap_details_and_tableless_coexistence(self) -> None:
        """S21 R4：混合事件细节与兄弟 CU/非事件段过滤；同条明细混入本 CU 有效地址+坏地址+gap 时不吞坏地址；缺点表实况显式报 empty 且送原文。"""
        bp_base = design([
            {"id": "detail-valid-table", "kind": "event", "title": "提交转化",
             "body": "衡量提交成功转化。\n\n| 统计点 | 动作 |\n|---|---|\n| 提交动作 | 点提交 |",
             "evidence_refs": ["view:runtime/flow:book-borrow", "contract:ghost-bad", "gap:metrics-owner"]},
            {"id": "detail-pending-ext", "kind": "event", "title": "外部月报",
             "body": "月报结算口径待运营确认，当前无本端点位。",
             "evidence_refs": ["view:runtime/flow:book-borrow", "gap:metrics-owner"]},
            detail(kind="data_policy"),
            {"id": "detail-sibling-cu", "kind": "event", "title": "兄弟单位专属点",
             "body": "兄弟 CU 埋点正文不应出现在本 CU 任务输入。\n\n| 统计点 | 动作 |\n|---|---|\n| 兄弟点 | 点击 |",
             "evidence_refs": ["view:runtime/flow:other-cu"]},
        ], scope=["view:runtime/flow:book-borrow"])
        bp_base["blueprint"]["decisions_and_gaps"] = {
            "gaps": [{"gap_id": "metrics-owner", "owner": "analytics-team",
                      "unlock_condition": "确认月报结算归属方", "impact": "暂不新增客户端点位"}]
        }
        bp_base["addresses"] = ["view:runtime/flow:book-borrow", "view:runtime/flow:other-cu", "gap:metrics-owner"]
        # 同批核：混合（本 CU 2 条 + 非事件 + 兄弟 CU 排除）、仅无点表（empty）、仅他方/非事件（missing & statDelivery=[]）
        tableless_only = {**bp_base, "blueprint": {**bp_base["blueprint"], "story_details": [bp_base["blueprint"]["story_details"][1]]}}
        others_only = design([detail(kind="data_policy"), detail(refs=("view:runtime/flow:other",))])
        batch = run(
            "(() => {"
            " const [mixed, tless, other] = [design.mixed, design.tless, design.other];"
            " mixed.scope = new Set(mixed.scope); mixed.addresses = new Set(mixed.addresses);"
            " tless.scope = new Set(tless.scope); tless.addresses = new Set(tless.addresses);"
            " other.scope = new Set(other.scope);"
            " return {"
            "   res: m.designStatPoints(mixed),"
            "   delivered: m.statDelivery(mixed, null, null).join('\\n'),"
            "   emptyRes: m.designStatPoints(tless),"
            "   emptyDelivery: m.statDelivery(tless, null, null).join('\\n'),"
            "   missingRes: m.designStatPoints(other),"
            "   missingDelivery: m.statDelivery(other, null, null)"
            " }; })()",
            {"mixed": bp_base, "tless": tableless_only, "other": others_only},
        )
        res = batch["res"]
        self.assertEqual("ready", res["state"], res)
        self.assertEqual(2, len(res["details"]))
        self.assertTrue(any("contract:ghost-bad" in p and "detail-valid-table" in p for p in res["problems"]), res["problems"])
        self.assertEqual(["contract:ghost-bad"], res["details"][0]["badRefs"])
        self.assertEqual("analytics-team", res["details"][0]["gapDetails"][0]["owner"])
        delivered = batch["delivered"]
        for needle in ("contract:ghost-bad", "analytics-team", "确认月报结算归属方", "暂不新增客户端点位", "外部月报", "提交转化"):
            self.assertIn(needle, delivered)
        self.assertNotIn("兄弟单位专属点", delivered)
        self.assertNotIn("兄弟 CU 埋点正文", delivered)
        self.assertEqual("empty", batch["emptyRes"]["state"])
        self.assertIn("月报结算口径待运营确认", batch["emptyDelivery"])
        self.assertEqual("missing", batch["missingRes"]["state"])
        self.assertIn("bp-invoice", batch["missingRes"]["why"])
        self.assertEqual([], batch["missingDelivery"])

    def test_s16_r1_pure_external_gap_and_four_groups_reach_author_and_pre_verifier(self) -> None:
        """S16 R1：纯外部 gap 结算责任与解锁条件进入作者 statDelivery 与 Plan pre_verifier 实际载体，
        且不派生虚构端侧方法；同时校验他方独有、本责（含完整正文/方法/验收属性）+纯外部并存、合法+无效混合四组。"""
        gaps_cfg = {"gaps": [{"gap_id": "cloud", "owner": "数据组", "unlock_condition": "补齐云端终态回执", "impact": "端侧仅展示状态、不上报终态指标"}]}
        pure_ext = design([{"id": "detail-cloud-settle", "kind": "event", "title": "云端终态转化",
                            "body": "分子：云端终态成功关系数；分母：已发起关系数；按关系标识去重、跨日按终态归属；数据组结算。",
                            "evidence_refs": ["gap:cloud"]}], scope=["view:runtime/flow:book-borrow"])
        pure_ext["blueprint"]["decisions_and_gaps"] = gaps_cfg
        pure_ext["addresses"] = ["view:runtime/flow:book-borrow", "gap:cloud"]

        # 1) 纯外部 gap：designStatPoints 独立归入 externalGaps，statDelivery 保留负责方与解锁条件且明确不派生端侧义务
        r_ext = run("(() => { design.addresses = new Set(design.addresses); return m.designStatPoints(design); })()", pure_ext)
        self.assertEqual("missing", r_ext["state"])
        self.assertEqual(["detail-cloud-settle"], [x["id"] for x in r_ext["externalGaps"]])
        self.assertEqual([], r_ext["elsewhere"])
        d_ext = "\n".join(run("(() => { design.addresses = new Set(design.addresses); return m.statDelivery(design, null, null); })()", pure_ext))
        for needle in ("gap:cloud", "数据组", "补齐云端终态回执", "不派生本施工单位上报方法或端侧埋点义务", "按关系标识去重"):
            self.assertIn(needle, d_ext)

        # 2) 他方独有：statDelivery 返回空（不混淆为纯外部 gap）
        other_only = design([detail(refs=("view:runtime/flow:other-cu",))], scope=["view:runtime/flow:book-borrow"])
        other_only["addresses"] = ["view:runtime/flow:book-borrow", "view:runtime/flow:other-cu"]
        r_other = run("(() => { design.addresses = new Set(design.addresses); return m.designStatPoints(design); })()", other_only)
        self.assertEqual([], r_other["externalGaps"])
        self.assertEqual(1, len(r_other["elsewhere"]))
        self.assertEqual([], run("(() => { design.addresses = new Set(design.addresses); return m.statDelivery(design, null, null); })()", other_only))

        # 3) 本责（带完整正文、方法）与纯外部并存：statDelivery 仅交付本端明细/方法与纯外部 gap 结算责任，验收条目由 formatAcceptanceEntries 与请求装配单源承担
        coexist = design([
            {**detail(body=CONDITIONAL, refs=("view:runtime/flow:book-borrow",)), "id": "detail-save"},
            {"id": "detail-cloud-settle", "kind": "event", "title": "云端终态转化",
             "body": "两次尝试去重、迟到跨日按终态归属；数据组结算。", "evidence_refs": ["gap:cloud"]},
        ], scope=["view:runtime/flow:book-borrow"])
        coexist["blueprint"]["decisions_and_gaps"] = gaps_cfg
        coexist["addresses"] = ["view:runtime/flow:book-borrow", "gap:cloud"]
        res_co = run(
            "(() => { design.addresses = new Set(design.addresses); return {"
            "delivered: m.statDelivery(design, plan.contracts).join('\\n'),"
            "acceptance: m.formatAcceptanceEntries(plan.acceptance).join('\\n')}; })()",
            coexist, plan={"contracts": CONTRACTS, "acceptance": ACCEPTANCE},
        )
        d_co = res_co["delivered"]
        for needle in ("失败原因必须保留，拒绝时带上拒绝码", "| 保存结果 | 点保存 | 成功、拒绝 |",
                       "detail-save；依据 view:runtime/flow:book-borrow",
                       "`interfaces.SaveService.save`：统计点「保存结果」：成功报成功；拒绝报拒绝并带拒绝码与失败原因",
                       "gap:cloud", "数据组", "补齐云端终态回执", "两次尝试去重"):
            self.assertIn(needle, d_co)
        self.assertNotIn("验收条目（完整字段）：", d_co)
        self.assertNotIn("SaveService.load", d_co, "没有说明的方法不列")
        for needle in ("criteria `AC-001`", "expected_result：统计里有一条拒绝，带拒绝码与失败原因", "ut_layer：both",
                       "device_focus：抓包看上报字段", 'verification_steps：["触发一次拒绝"]',
                       "boundaries `BD-001`", "scenario：网络断开时保存", "expected：报拒绝，失败原因为网络"):
            self.assertIn(needle, res_co["acceptance"])

        # 4) 合法地址加无效地址：依然报 unresolved/problems，不被掩盖
        bad_mix = design([{"id": "detail-mix", "kind": "event", "title": "混合坏地址",
                           "body": "定义。\n\n| 统计点 | 动作 |\n|---|---|\n| 点击 | 触发 |",
                           "evidence_refs": ["gap:cloud", "contract:not-exist"]}], scope=["view:runtime/flow:book-borrow"])
        bad_mix["blueprint"]["decisions_and_gaps"] = gaps_cfg
        bad_mix["addresses"] = ["view:runtime/flow:book-borrow", "gap:cloud"]
        r_bad = run("(() => { design.addresses = new Set(design.addresses); return m.designStatPoints(design); })()", bad_mix)
        self.assertEqual("unresolved", r_bad["state"])
        self.assertTrue(any("contract:not-exist" in p for p in r_bad["problems"]), r_bad["problems"])

        # 5) 核实 statPointTable 在纯外部与并存两种状态都通过 externalGapLines 输出 gap 结算方与解锁条件
        pv_check = subprocess.run(
            ["node", "--input-type=module", "-e",
             f"import * as sp from {json.dumps(MODULE)};"
             f"console.log(JSON.stringify(sp.externalGapLines([{json.dumps(r_ext['externalGaps'][0], ensure_ascii=False)}])));"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        pv_lines = json.loads(pv_check.stdout)
        self.assertIn("gap:cloud", "\n".join(pv_lines))
        self.assertIn("数据组", "\n".join(pv_lines))
        self.assertIn("补齐云端终态回执", "\n".join(pv_lines))

    def test_s04_explicit_result_column_and_shared_method_semantics(self) -> None:
        """2.0.9 S04：planStatRows 提取显式「结果」列（空串 / 非空 / 无该列为 None）与责任方法（`post_check`/`pre_verifier` 实跑见紧邻 `test_s14_r8_real_hooks_empty_result_and_shared_method_point_key`）。"""
        with_empty_result = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
            "| 开票流程 / 提交 |  | AnalyticsReporter.report |\n"
            "| 开票流程 / 回执 | 成功 | AnalyticsReporter.report |\n"
        )
        rows = run("m.planStatRows(plan)", plan=with_empty_result)
        self.assertEqual(2, len(rows))
        self.assertEqual("", rows[0]["result"])
        self.assertEqual("成功", rows[1]["result"])
        self.assertEqual(["AnalyticsReporter.report"], rows[0]["methods"])
        self.assertEqual(["AnalyticsReporter.report"], rows[1]["methods"])

        without_result_col = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n"
            "| 开票流程 / 提交 | AnalyticsReporter.report |\n"
            "| 开票流程 / 回执 | AnalyticsReporter.report |\n"
        )
        rows_no_col = run("m.planStatRows(plan)", plan=without_result_col)
        self.assertEqual(2, len(rows_no_col))
        self.assertIsNone(rows_no_col[0]["result"])

    def test_s14_r8_real_hooks_empty_result_and_shared_method_point_key(self) -> None:
        """S23 C08：直接调用真实 `hooks/plan/post_check.mjs` 与 `hooks/shared/pre_verifier.mjs`，核实：
        1) 显式「结果」列为空被 plan post_check 诊断；
        2) 同统计点等价空格写法与多方法行不被 pre_verifier 误报共用责任方法；
        3) 真正不同点位共用单方法由 pre_verifier 置顶提示并保留原显示名。
        """
        import hashlib  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import yaml  # noqa: PLC0415
        from test_knowledge_task import BLUEPRINT, CU, REQUIREMENT, prepared_project  # noqa: PLC0415

        root = prepared_project(("prepare_plan",), REQUIREMENT)
        self.addCleanup(shutil.rmtree, root, True)
        bp_path = root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
        cu_dir = root / "doc/features" / BLUEPRINT / "balance-refresh"
        cu_doc = yaml.safe_load((cu_dir / "change-unit.yaml").read_text(encoding="utf-8"))
        old_cu = cu_doc["component_blueprint_ref"]
        t0 = cu_doc["design_refs"][0]["target"]
        first_ref = f"view:{t0['view_id']}/{t0['kind']}:{t0['id']}" if t0.get("view_id") else f"{t0['kind']}:{t0['id']}"
        doc = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        doc["story_details"] = [{
            "id": "detail-invoice-stat",
            "kind": "event",
            "title": "开票埋点",
            "body": EVENT,
            "evidence_refs": [first_ref],
        }]
        bp_path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        subprocess.run(
            ["node", "-e",
             "const ts=require('ts-node'); ts.register({transpileOnly:true});"
             "const fs=require('fs'), y=require('yaml');"
             "const u=require('./scripts/utils/design-repair-unattended');"
             "const bp=y.parse(fs.readFileSync(process.argv[1],'utf8'));"
             "u.refreshBlueprintFingerprints(bp);"
             "fs.writeFileSync(process.argv[1], y.stringify(bp), 'utf8');",
             str(bp_path)],
            cwd=str(root / "framework/harness"),
            capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
        )
        new_fp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))["source_fingerprint"]
        new_sha = f"sha256:{hashlib.sha256(bp_path.read_bytes()).hexdigest()}"
        for p in cu_dir.rglob("*"):
            if p.is_file() and p.suffix in (".yaml", ".json"):
                txt = p.read_text(encoding="utf-8")
                updated = txt.replace(old_cu["source_fingerprint"], new_fp).replace(old_cu["artifact_sha256"], new_sha)
                if updated != txt:
                    p.write_text(updated, encoding="utf-8")
        (cu_dir / "plan").mkdir(parents=True, exist_ok=True)
        (cu_dir / "contracts.yaml").write_text(
            "version: '1.0'\n"
            "interfaces:\n"
            "  - class: InvoiceService\n"
            "    file: src/InvoiceService.ets\n"
            "    methods:\n"
            "      - name: submit\n"
            "  - class: AuditLogger\n"
            "    file: src/AuditLogger.ets\n"
            "    methods:\n"
            "      - name: log\n"
            "  - class: AnalyticsReporter\n"
            "    file: src/AnalyticsReporter.ets\n"
            "    methods:\n"
            "      - name: report\n",
            encoding="utf-8",
        )
        fid = CU
        post_check_url = (root / "doc/extensions/devops/base/hooks/plan/post_check.mjs").resolve().as_uri()
        pre_verifier_url = (root / "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs").resolve().as_uri()

        def call_hook(url: str) -> dict:
            p = subprocess.run(
                ["node", "--input-type=module", "-e",
                 f"const fn = (await import({json.dumps(url)})).default;"
                 f"const out = await fn({{ phase: 'plan', feature: {json.dumps(fid)}, projectRoot: {json.dumps(root.as_posix())} }});"
                 "process.stdout.write(JSON.stringify(out));"],
                capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
            )
            return json.loads(p.stdout)

        # 1) 显式「结果」列为空 → plan/post_check 报显式结果列为空
        (cu_dir / "plan" / "plan.md").write_text(
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
            "| 开票流程 / 提交 |  | AnalyticsReporter.report |\n"
            "| 开票流程 / 回执 | 成功 | AnalyticsReporter.report |\n",
            encoding="utf-8",
        )
        pc_out = call_hook(post_check_url)
        pc_msg = str(pc_out.get("message") or "") + "\n" + "\n".join(pc_out.get("promptFragments") or [])
        self.assertIn("显式「结果」列为空", pc_msg, pc_out)

        # 2) 同统计点等价空白写法（含方法反引号标记）+ 多方法行 → pre_verifier 与 pointKey 均不误判为不同统计点
        self.assertEqual(1, run("new Set(m.planStatRows(plan).map(r => m.pointKey(r.point))).size", plan=PLAN))
        (cu_dir / "plan" / "plan.md").write_text(
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
            "| 开票流程 / 提交 | 成功 | InvoiceService.submit |\n"
            "| 开票流程/提交 | 失败 | `InvoiceService.submit` |\n"
            "| 开票流程 / 回执 | 成功 | InvoiceService.submit, AuditLogger.log |\n",
            encoding="utf-8",
        )
        pv_same = call_hook(pre_verifier_url)
        pv_same_text = "\n".join(pv_same.get("promptFragments") or [])
        self.assertNotIn("`InvoiceService.submit` 关联多个统计点", pv_same_text)

        # 3) 真正不同统计点共用单方法 → pre_verifier 按 pointKey 分组并保留原显示名（超 3072 B 时落盘对照表指针并保留真实内容）
        (cu_dir / "plan" / "plan.md").write_text(
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
            "| 开票流程 / 提交 | 成功 | AnalyticsReporter.report |\n"
            "| 开票流程 / 回执 | 成功 | AnalyticsReporter.report |\n",
            encoding="utf-8",
        )
        import re  # noqa: PLC0415
        pv_distinct = call_hook(pre_verifier_url)
        pv_distinct_text = "\n".join(pv_distinct.get("promptFragments") or [])
        m_ptr = re.search(r"完整对照表路径：`([^`]+)`", pv_distinct_text)
        pv_distinct_full = (root / m_ptr.group(1)).read_text(encoding="utf-8") if m_ptr else pv_distinct_text
        self.assertIn("`AnalyticsReporter.report` 关联多个统计点（开票流程 / 提交、开票流程 / 回执）", pv_distinct_full)

    def test_s21_format_acceptance_entries_and_include_acceptance_option(self) -> None:
        """S21/S29：formatAcceptanceEntries 单一真源渲染（含 performance、过滤空值），statDelivery 回归只送埋点明细与契约方法。"""
        acc = {
            "criteria": [{"id": "AC-1", "description": "展示余额", "prd_function": None, "tags": []}],
            "boundaries": [{"id": "BD-1", "scenario": "离线", "handling": ""}],
            "performance": [{"id": "PF-1", "metric": "P95 < 200ms"}],
        }
        got = run(
            "(() => {"
            " design.addresses = new Set(design.scope);"
            " return {"
            "   entries: m.formatAcceptanceEntries(plan.acc),"
            "   statOut: m.statDelivery(design, plan.contracts)"
            " }; })()",
            design([detail(body=CONDITIONAL, refs=("view:runtime/flow:book-borrow",))], scope=["view:runtime/flow:book-borrow"]),
            plan={"contracts": CONTRACTS, "acc": acc},
        )
        entries_text = "\n".join(got["entries"])
        for needle in ("criteria `AC-1`", "description：展示余额", "boundaries `BD-1`", "scenario：离线", "performance `PF-1`", "metric：P95 < 200ms"):
            self.assertIn(needle, entries_text)
        for empty_key in ("prd_function", "tags", "handling"):
            self.assertNotIn(empty_key, entries_text)
        stat_text = "\n".join(got["statOut"])
        self.assertNotIn("验收条目（完整字段）：", stat_text)
        self.assertNotIn("performance `PF-1`", stat_text)
        self.assertIn("`interfaces.SaveService.save`", stat_text)

    def test_s25_pre_verifier_typed_only_and_missing_plan_md_deliver_acceptance_once(self) -> None:
        """S25 R3：typed-only / 缺 plan.md / 无统计点表时，pre_verifier 只经知识任务输出一次「验收条目（完整字段）：」与 `criteria `AC-001``；
        当知识任务未带验收全文（如未冻结本地草稿预览）时，statPointTable 仍回退补送一次完整验收条目。"""
        import hashlib  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        import yaml  # noqa: PLC0415
        from test_knowledge_task import BLUEPRINT, CU, REQUIREMENT, make_project, prepare  # noqa: PLC0415

        def call_pv(root: Path) -> str:
            url = (root / "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs").resolve().as_uri()
            p = subprocess.run(
                ["node", "--input-type=module", "-e",
                 f"const fn = (await import({json.dumps(url)})).default;"
                 f"const out = await fn({{ phase: 'plan', feature: {json.dumps(CU)}, projectRoot: {json.dumps(root.as_posix())} }});"
                 "process.stdout.write((out.promptFragments || []).join('\\n'));"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, timeout=120,
            )
            return p.stdout

        def seed_event(root: Path, body: str) -> None:
            bp_path = root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
            cu_dir = root / "doc/features" / BLUEPRINT / "balance-refresh"
            cu_doc = yaml.safe_load((cu_dir / "change-unit.yaml").read_text(encoding="utf-8"))
            old_cu = cu_doc["component_blueprint_ref"]
            t0 = cu_doc["design_refs"][0]["target"]
            first_ref = f"view:{t0['view_id']}/{t0['kind']}:{t0['id']}" if t0.get("view_id") else f"{t0['kind']}:{t0['id']}"
            doc = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
            doc["story_details"] = [{
                "id": "detail-refresh-event", "kind": "event", "title": "余额刷新埋点",
                "body": body, "evidence_refs": [first_ref],
            }]
            bp_path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            subprocess.run(
                ["node", "-e",
                 "const ts=require('ts-node'); ts.register({transpileOnly:true});"
                 "const fs=require('fs'), y=require('yaml');"
                 "const u=require('./scripts/utils/design-repair-unattended');"
                 "const bp=y.parse(fs.readFileSync(process.argv[1],'utf8'));"
                 "u.refreshBlueprintFingerprints(bp);"
                 "fs.writeFileSync(process.argv[1], y.stringify(bp), 'utf8');",
                 str(bp_path)],
                cwd=str(root / "framework/harness"), capture_output=True, text=True, encoding="utf-8", check=True, timeout=60,
            )
            new_fp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))["source_fingerprint"]
            new_sha = f"sha256:{hashlib.sha256(bp_path.read_bytes()).hexdigest()}"
            for p in cu_dir.rglob("*"):
                if p.is_file() and p.suffix in (".yaml", ".json"):
                    txt = p.read_text(encoding="utf-8")
                    updated = txt.replace(old_cu["source_fingerprint"], new_fp).replace(old_cu["artifact_sha256"], new_sha)
                    if updated != txt:
                        p.write_text(updated, encoding="utf-8")

        import re  # noqa: PLC0415
        def resolve_pv(r_root: Path, text: str) -> str:
            m_ptr = re.search(r"完整对照表路径：`([^`]+)`", text)
            if not m_ptr:
                return text
            self.assertLessEqual(len(text.encode("utf-8")), 3072, text)
            return (r_root / m_ptr.group(1)).read_text(encoding="utf-8")

        for label, action, body in (
            ("typed_only", "freeze", EVENT),
            ("missing_plan_md", "prepare_plan", EVENT),
            ("empty_stat_table", "prepare_plan", "纯说明无点位表，仍需核外部结算与端侧责任。"),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                r = make_project(root=Path(tmp) / "p")
                seed_event(r, body)
                prepare(r, "materialize")
                prepare(r, action, requirement=REQUIREMENT)
                prompt = resolve_pv(r, call_pv(r))
                self.assertEqual(1, prompt.count("验收条目（完整字段）："), (label, prompt))
                self.assertEqual(1, prompt.count("criteria `AC-001`"), (label, prompt))
                self.assertIn("detail-refresh-event", prompt, label)

        # 未冻结时 knowledgeTask 为预览（不含「验收条目（完整字段）：」），statPointTable 回退补送一次完整验收
        with tempfile.TemporaryDirectory() as tmp:
            r = make_project(root=Path(tmp) / "p")
            seed_event(r, EVENT)
            prepare(r, "materialize")
            prompt = resolve_pv(r, call_pv(r))
            self.assertEqual(1, prompt.count("验收条目（完整字段）："), prompt)
            self.assertEqual(1, prompt.count("criteria `AC-001`"), prompt)


if __name__ == "__main__":
    unittest.main()
