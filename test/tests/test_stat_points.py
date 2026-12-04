"""埋点逐点落实：设计里的统计点从蓝图的埋点明细读，plan 的逐点表按列名找，不认固定章节。

锁的是读法：蓝图 `story_details` 里 `kind: event`、依据落在本施工单位设计引用上的明细，正文里表头含「统计点」的表逐行是
统计点；plan.md 里表头同时含「统计点」与「责任方法」的表在哪一节都认，同一统计点可以多行。没有蓝图、没有落在本单位的
明细、明细里没有统计点表各自说清，不当作「有统计点」。
"""
from __future__ import annotations

import json
import subprocess
import unittest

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


class DesignPointsComeFromTheBlueprint(unittest.TestCase):
    def test_points_are_the_rows_of_the_stat_point_table(self) -> None:
        got = run("m.designStatPoints(design)", design([detail()]))
        self.assertEqual("ready", got["state"])
        self.assertEqual(["开票流程 / 提交", "开票流程 / 回执"], [r[0] for r in got["details"][0]["rows"]])

    def test_only_event_details_in_this_unit_count(self) -> None:
        others = [detail(kind="data_policy"), detail(refs=("view:runtime/flow:other",))]
        got = run("m.designStatPoints(design)", design(others))
        self.assertEqual("missing", got["state"])
        self.assertIn("bp-invoice", got["why"])

    def test_a_detail_without_a_point_table_is_empty_not_ready(self) -> None:
        self.assertEqual("empty", run("m.designStatPoints(design).state", design([detail(body="只有一句话。")])))

    def test_no_blueprint_says_so(self) -> None:
        got = run("m.designStatPoints(design)", {"scope": None})
        self.assertEqual("none", got["state"])


class PlanRowsAreFoundByTheirColumns(unittest.TestCase):
    def test_rows_are_read_wherever_the_table_is(self) -> None:
        rows = run("m.planStatRows(plan)", plan=PLAN)
        self.assertEqual([["开票流程 / 提交", ["InvoiceService.submit"]], ["开票流程/提交", ["InvoiceService.submit"]]],
                         [[r["point"], r["methods"]] for r in rows])

    def test_point_names_align_without_spaces_and_marks(self) -> None:
        self.assertEqual(1, run("new Set(m.planStatRows(plan).map(r => m.pointKey(r.point))).size", plan=PLAN))

    def test_a_table_without_the_method_column_is_not_the_plan_table(self) -> None:
        self.assertEqual([], run("m.planStatRows(plan)", plan=EVENT))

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

    def test_s41_single_column_and_historical_examples_never_fill_obligations(self) -> None:
        single_col = "# 计划\n\n| 统计点与责任方法示例 |\n|---|\n| Gateway.save |\n"
        self.assertEqual([], run("m.planStatRows(plan)", plan=single_col))

        hist_only = "# 计划\n\n| 历史统计点示例 | 原责任方法示例 |\n|---|---|\n| Gateway.save | Gateway.save |\n"
        self.assertEqual([], run("m.planStatRows(plan)", plan=hist_only))

        hist_outside_empty_events = (
            "# 计划\n\n## 1. 历史参考\n\n| 统计点 | 责任方法 |\n|---|---|\n| 旧点 | OldService.save |\n\n"
            "## 宿主扩展（可选）\n\n### 埋点\n\n待补充当前逐点表。\n"
        )
        self.assertEqual([], run("m.planStatRows(plan)", plan=hist_outside_empty_events))

    def test_s41_historical_and_current_coexist_reads_only_current_section(self) -> None:
        coexist = (
            "# 计划\n\n## 1. 历史方案示例\n\n| 历史统计点示例 | 原责任方法示例 |\n|---|---|\n| 旧点 | OldService.save |\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 历史对照点 | Legacy.run |\n\n"
            "## 宿主扩展（可选）\n\n### 埋点\n\n| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
            "| 当前提交 | 成功 | Gateway.save |\n"
        )
        rows = run("m.planStatRows(plan)", plan=coexist)
        self.assertEqual([["当前提交", ["Gateway.save"]]], [[r["point"], r["methods"]] for r in rows])

    def test_s41_r4_rejects_history_subsections_no_full_doc_fallback_and_accepts_colon_annotation(self) -> None:
        """S41 R4：拒收「历史埋点示例」节与「埋点」下「历史示例」子节，完整 Plan 缺职责段不回捞全文，支持「责任方法：接口.方法」附注。"""
        hist_sub = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 历史埋点示例\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 当前提交 | Gateway.save |\n"
        )
        self.assertEqual([], run("m.planStatRows(plan)", plan=hist_sub))

        nested_hist = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n#### 历史示例\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 当前提交 | Gateway.save |\n"
        )
        self.assertEqual([], run("m.planStatRows(plan)", plan=nested_hist))

        # 完整 Plan 缺少宿主扩展章/埋点段时，planStatRows 不回捞全文
        self.assertEqual([], run("m.planStatRows(plan)", plan=BARE_PLAN))
        self.assertEqual([0, 2], run("m.statTableCols(['统计点：主点位', '结果', '责任方法：接口.方法'], ['统计点', '责任方法'])"))
        self.assertIsNone(run("m.statTableCols(['统计点/责任方法', '结果'], ['统计点', '责任方法'])"))

        # 冒号附注列名（责任方法：接口.方法）合法识别，单列双职责（统计点/责任方法）仍拒收
        colon_plan = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点：主点位 | 结果 | 责任方法：接口.方法 |\n|---|---|---|\n"
            "| 当前提交 | 成功 | Gateway.save |\n"
        )
        self.assertEqual([["当前提交", ["Gateway.save"]]], [[r["point"], r["methods"]] for r in run("m.planStatRows(plan)", plan=colon_plan)])
        dual_col = "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n| 统计点/责任方法 | 结果 |\n|---|---|\n| Gateway.save | 成功 |\n"
        self.assertEqual([], run("m.planStatRows(plan)", plan=dual_col))

        # S41 R2：「### 埋点（历史参考）」不是规范「### 埋点」小节，不承担本期义务；规范「### 埋点」后附同列名历史子表只取当前表
        hist_note = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点（历史参考）\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 当前提交 | Gateway.save |\n"
        )
        self.assertEqual([], run("m.planStatRows(plan)", plan=hist_note))
        both = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 责任方法 |\n|---|---|\n| 当前提交 | Gateway.save |\n\n"
            "#### 历史对照\n\n| 统计点 | 责任方法 |\n|---|---|\n| 旧点 | Legacy.old |\n"
        )
        self.assertEqual([["当前提交", ["Gateway.save"]]], [[r["point"], r["methods"]] for r in run("m.planStatRows(plan)", plan=both)])

    def test_s07_annotated_method_headers_with_role_word_or_example_and_ambiguity_diagnostics(self) -> None:
        """S07：按主列名识别，附注含另一职责词或「示例」不再误拒；单格混合两职责与重复职责列报行号和实际表头。"""
        for header in (
            "责任方法（该统计点的归属）",
            "责任方法（示例：InvoiceService.submit）",
            "责任方法：接口.方法",
            "责任方法 - 该统计点落点",
        ):
            with self.subTest(header=header):
                plan = (
                    "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
                    f"| {header} | 结果 | 统计点（含示例说明） |\n|---|---|---|\n"
                    "| Gateway.save | 成功 | 当前提交 |\n"
                )
                rows = run("m.planStatRows(plan)", plan=plan)
                self.assertEqual([["当前提交", ["Gateway.save"]]], [[r["point"], r["methods"]] for r in rows])
                self.assertEqual([], run("m.planStatTableIssues(plan)", plan=plan))

        # 单格混合两职责：不认作有效逐点表，并给出精确行号与实际表头
        mixed = "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n| 统计点/责任方法 | 结果 |\n|---|---|\n| Gateway.save | 成功 |\n"
        self.assertEqual([], run("m.planStatRows(plan)", plan=mixed))
        issues = run("m.planStatTableIssues(plan)", plan=mixed)
        self.assertEqual(1, len(issues), issues)
        self.assertIn("第 7 行", issues[0])
        self.assertIn("| 统计点/责任方法 | 结果 |", issues[0])
        self.assertIn("结构歧义", issues[0])

        # 重复同职责列：不静默猜第一列，报结构歧义
        dup_col = (
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 责任方法（主） | 责任方法（备） |\n|---|---|---|\n"
            "| 当前提交 | Gateway.save | Gateway.backup |\n"
        )
        self.assertEqual([], run("m.planStatRows(plan)", plan=dup_col))
        dup_issues = run("m.planStatTableIssues(plan)", plan=dup_col)
        self.assertEqual(1, len(dup_issues), dup_issues)
        self.assertIn("第 7 行", dup_issues[0])
        self.assertIn("责任方法", dup_issues[0])
        self.assertIn("出现 2 个「责任方法」列", dup_issues[0])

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
                self.assertIn("原表供独审核实质矛盾", res["extra"][0])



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

    def test_the_whole_body_the_methods_and_every_acceptance_field_are_there(self) -> None:
        got = "\n".join(run("m.statDelivery(design, plan.contracts, plan.acceptance)",
                            {**design([{**detail(body=CONDITIONAL), "id": "detail-save"}])},
                            plan={"contracts": CONTRACTS, "acceptance": ACCEPTANCE}))
        for needle in ("失败原因必须保留，拒绝时带上拒绝码", "| 保存结果 | 点保存 | 成功、拒绝 |",
                       "detail-save；依据 view:runtime/flow:invoice",
                       "`interfaces.SaveService.save`：统计点「保存结果」：成功报成功；拒绝报拒绝并带拒绝码与失败原因",
                       "criteria `AC-001`", "expected_result：统计里有一条拒绝，带拒绝码与失败原因", "ut_layer：both",
                       "device_focus：抓包看上报字段", 'verification_steps：["触发一次拒绝"]',
                       "boundaries `BD-001`", "scenario：网络断开时保存", "expected：报拒绝，失败原因为网络"):
            self.assertIn(needle, got)
        self.assertNotIn("SaveService.load", got, "没有说明的方法不列")

    def test_a_detail_outside_this_unit_sends_nothing(self) -> None:
        self.assertEqual([], run("m.statDelivery(design, null, null)", design([detail(refs=("view:runtime/flow:other",))])))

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
                self.assertIn("本端观察什么、谁能结算、哪些部分尚未定", text)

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
        """S21 R4：同条明细混入本 CU 有效地址+坏地址+gap 时不吞坏地址；gap 负责方/解锁条件/影响完整送达；有表与无表并存不丢无表项。"""
        bp_base = design([
            {"id": "detail-valid-table", "kind": "event", "title": "提交转化",
             "body": "衡量提交成功转化。\n\n| 统计点 | 动作 |\n|---|---|\n| 提交动作 | 点提交 |",
             "evidence_refs": ["view:runtime/flow:book-borrow", "contract:ghost-bad", "gap:metrics-owner"]},
            {"id": "detail-pending-ext", "kind": "event", "title": "外部月报",
             "body": "月报结算口径待运营确认，当前无本端点位。",
             "evidence_refs": ["view:runtime/flow:book-borrow", "gap:metrics-owner"]},
        ], scope=["view:runtime/flow:book-borrow"])
        bp_base["blueprint"]["decisions_and_gaps"] = {
            "gaps": [{"gap_id": "metrics-owner", "owner": "analytics-team",
                      "unlock_condition": "确认月报结算归属方", "impact": "暂不新增客户端点位"}]
        }
        bp_base["addresses"] = ["view:runtime/flow:book-borrow", "gap:metrics-owner"]
        res = run("(() => { design.addresses = new Set(design.addresses); return m.designStatPoints(design); })()", bp_base)
        self.assertEqual("ready", res["state"], res)
        self.assertEqual(2, len(res["details"]))
        self.assertTrue(any("contract:ghost-bad" in p and "detail-valid-table" in p for p in res["problems"]), res["problems"])
        self.assertEqual(["contract:ghost-bad"], res["details"][0]["badRefs"])
        self.assertEqual("analytics-team", res["details"][0]["gapDetails"][0]["owner"])
        delivered = "\n".join(run("(() => { design.addresses = new Set(design.addresses); return m.statDelivery(design, null, null); })()", bp_base))
        for needle in ("contract:ghost-bad", "analytics-team", "确认月报结算归属方", "暂不新增客户端点位", "外部月报", "提交转化"):
            self.assertIn(needle, delivered)

    def test_s16_r1_pure_external_gap_and_four_groups_reach_author_and_pre_verifier(self) -> None:
        """S16 R1：纯外部 gap 结算责任与解锁条件进入作者 statDelivery 与 Plan pre_verifier 实际载体，
        且不派生虚构端侧方法；同时校验他方独有、本责+纯外部并存、合法+无效混合四组。"""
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

        # 3) 本责与纯外部并存：statDelivery 同时交付本端点位与纯外部 gap 结算责任
        coexist = design([
            detail(refs=("view:runtime/flow:book-borrow",)),
            {"id": "detail-cloud-settle", "kind": "event", "title": "云端终态转化",
             "body": "两次尝试去重、迟到跨日按终态归属；数据组结算。", "evidence_refs": ["gap:cloud"]},
        ], scope=["view:runtime/flow:book-borrow"])
        coexist["blueprint"]["decisions_and_gaps"] = gaps_cfg
        coexist["addresses"] = ["view:runtime/flow:book-borrow", "gap:cloud"]
        d_co = "\n".join(run("(() => { design.addresses = new Set(design.addresses); return m.statDelivery(design, null, null); })()", coexist))
        for needle in ("开票流程 / 提交", "gap:cloud", "数据组", "补齐云端终态回执", "两次尝试去重"):
            self.assertIn(needle, d_co)

        # 4) 合法地址加无效地址：依然报 unresolved/problems，不被掩盖
        bad_mix = design([{"id": "detail-mix", "kind": "event", "title": "混合坏地址",
                           "body": "定义。\n\n| 统计点 | 动作 |\n|---|---|\n| 点击 | 触发 |",
                           "evidence_refs": ["gap:cloud", "contract:not-exist"]}], scope=["view:runtime/flow:book-borrow"])
        bad_mix["blueprint"]["decisions_and_gaps"] = gaps_cfg
        bad_mix["addresses"] = ["view:runtime/flow:book-borrow", "gap:cloud"]
        r_bad = run("(() => { design.addresses = new Set(design.addresses); return m.designStatPoints(design); })()", bad_mix)
        self.assertEqual("unresolved", r_bad["state"])
        self.assertTrue(any("contract:not-exist" in p for p in r_bad["problems"]), r_bad["problems"])

        # 5) 核实 pre_verifier.mjs 在纯外部与并存两种状态都复用 externalGapLines 透出数据组与解锁条件
        pv_file = DEV_EXT / "base" / "hooks" / "shared" / "pre_verifier.mjs"
        pv_check = subprocess.run(
            ["node", "--input-type=module", "-e",
             f"import * as sp from {json.dumps(MODULE)};"
             f"import fs from 'fs'; const src = fs.readFileSync({json.dumps(str(pv_file))}, 'utf8');"
             f"console.log(JSON.stringify({{usesHelper: src.includes('externalGapLines(design.externalGaps)'), lines: sp.externalGapLines([{json.dumps(r_ext['externalGaps'][0], ensure_ascii=False)}])}}));"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        pv_out = json.loads(pv_check.stdout)
        self.assertTrue(pv_out["usesHelper"])
        self.assertIn("数据组", "\n".join(pv_out["lines"]))
        self.assertIn("补齐云端终态回执", "\n".join(pv_out["lines"]))

    def test_s04_explicit_result_column_and_shared_method_semantics(self) -> None:
        """2.0.9 S04 / S23 C08：planStatRows 提取显式「结果」列（空串/非空/无列为 null）；真实调用 plan/post_check 与 shared/pre_verifier 核实空结果列诊断及共用责任方法提示。"""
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

        # 2) 同统计点等价空白写法 + 多方法行 → pre_verifier 不误报多点共用同一责任方法
        (cu_dir / "plan" / "plan.md").write_text(
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
            "| 开票流程 / 提交 | 成功 | InvoiceService.submit |\n"
            "| 开票流程/提交 | 失败 | InvoiceService.submit |\n"
            "| 开票流程 / 回执 | 成功 | InvoiceService.submit, AuditLogger.log |\n",
            encoding="utf-8",
        )
        pv_same = call_hook(pre_verifier_url)
        pv_same_text = "\n".join(pv_same.get("promptFragments") or [])
        self.assertNotIn("多点共用同一责任方法", pv_same_text)

        # 3) 真正不同统计点共用单方法 → pre_verifier 置顶提示并保留原显示名
        (cu_dir / "plan" / "plan.md").write_text(
            "# 计划\n\n## 宿主扩展（可选）\n\n### 埋点\n\n"
            "| 统计点 | 结果 | 责任方法 |\n|---|---|---|\n"
            "| 开票流程 / 提交 | 成功 | AnalyticsReporter.report |\n"
            "| 开票流程 / 回执 | 成功 | AnalyticsReporter.report |\n",
            encoding="utf-8",
        )
        pv_distinct = call_hook(pre_verifier_url)
        pv_distinct_text = "\n".join(pv_distinct.get("promptFragments") or [])
        self.assertIn("多点共用同一责任方法", pv_distinct_text)
        self.assertIn("AnalyticsReporter.report", pv_distinct_text)
        self.assertIn("开票流程 / 提交", pv_distinct_text)
        self.assertIn("开票流程 / 回执", pv_distinct_text)


if __name__ == "__main__":
    unittest.main()
