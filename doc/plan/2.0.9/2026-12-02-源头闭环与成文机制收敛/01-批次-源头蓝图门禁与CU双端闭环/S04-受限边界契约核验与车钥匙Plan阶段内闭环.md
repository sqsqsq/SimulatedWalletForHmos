# S04 受限边界契约核验与车钥匙Plan阶段内闭环

修订 3 · 2026-12-02 · 强化交接档 · 所属批次：`01-批次-源头蓝图门禁与CU双端闭环`（含 01 批末组合验证）。对应规格 `R06`、`R07`、`T3`（锚点 `A3`、`A4`；标准 `B5@7`、`D10@9`）。

## 1. 必读输入

- [2.0.9 整版规格 §4.3 `R06`/`R07` 与 `T3`](../../../../spec/2.0.9/2026-12-02-源头闭环与成文机制收敛.md)
- [车钥匙 Plan 根因调查](../../../../spec/2.0.9/参考/2026-12-02-原始反馈根因-车钥匙Plan.md) 与 [四维纠偏 D1-1/D1-2](../../../../spec/2.0.9/参考/2026-12-02-全草稿四维反审视与纠偏定案.md)
- 源码现状：`extensions/devops/base/skills/story/reference/phase-closure.md`（`L1–48`）、`extensions/devops/base/hooks/plan/author.md`（`L1–85`）、`extensions/devops/base/hooks/plan/post_check.mjs`（`L66–106`）、`demo/framework/harness/scripts/{goal-mode-entry.ts,utils/correction-routing.ts}`（只读核对上游复现，严禁修改 `demo/framework/`）

## 2. 已定决定（含强化交接关键句与合法分流对）

1. **补齐 `phase-closure.md` 首次校验失败修复闭环与参数防呆**：
   - 在 `skills/story/reference/phase-closure.md` 的 `next_action` 表（`L9–14`）补入 `run_verifier_for_repair` 分支，并增补阶段内修补禁令与参数区分。
   - **关键提示词定句（写入 `reference/phase-closure.md`，不改语义）**：
     > - `run_verifier_for_repair`：读取当前回执的 `NEXT:`，按其中的请求对当前对象做阶段诊断或复核。出现需本阶段修复的发现时，修齐承担该义务的契约或方案，完整重跑当前阶段 harness，再按新回执对修订对象派审、核验并收口。全程沿用已冻结的 CU 范围。初始化时内联文字用 `--requirement`，需求文件用 `--requirement-file`；阶段内修复保留原范围，禁止回调 `--prepare-run` 或以 `--overwrite` 覆写候选。
2. **明确外部能力未就绪时的本端责任（写入 `hooks/plan/author.md`）**：
   - **关键提示词定句**：
     > 外部能力尚未就绪时，依据当前蓝图、有效验收、项目事实与适用规约，写清本期获准的实现、可用边界、缺口责任方和解锁条件。将本端已承诺且可达的分支落到契约实体和方案：说明触发条件、结果与可验证行为，按实际义务写清恢复、隔离或清理。实现引用须有工程依据。本 CU 承接统计点时，依激活知识把每种适用结果落实到实际构造、结算责任和验证。
3. **增强 `hooks/plan/post_check.mjs::statProblems`（`L66–106`）**：
   - 当逐点统计表包含显式 `结果` 主列时，检查结果列不得为空；当多个不同统计点行指向完全相同的单个 `责任方法` 字符串时，不作一刀切硬阻断（合法同入口分发可能存在），复用已有逐点行数据，在 Verifier 实际收到的逐点对照段置顶展示共用入口及关联点位，由 Verifier 按本 CU 的蓝图和已送达的知识判断分发与结算是否完整。
4. **整理 Maison 上游最小复现说明**：
   - 在 `output/evidence/2.0.9-maison-repro/single-phase-scope-drift-deadlock.md` 写出 `goal-mode-entry.ts:1303-1309` 与 `correction-routing.ts:36-41` 在 `requested_phases: ["plan"]` 下的精确复现步骤与根因，供转交 Maison；`demo/framework/` 保持零改动。
5. **车钥匙验收与通用分流对照**：
   - **输入 A（合法受限实现 + 完整四态恢复契约 + 逐结果 `settle` 方法）**：`ShareDraftStore` 明示本期内存受限实现并标外部安全存储解锁条件，同时完整定义四态读取/损坏清理与跨账号隔离，4 类埋点按 `event-tracking.md` 下篇落实 `chartBuilder` 与 `settle<结果>` → `post_check` 与 Plan Verifier 通过并达 `closed`。
   - **输入 B（两类反例：编造不存在的 `AssetStoreKit` 违反 `SEC-01`，或仅写 3 行空签名删掉损坏恢复/账号清理义务 + 4 类埋点塞单个 `report()`）** → 结构缺项由门禁指出，能力、已承诺分支和结算责任的实质遗漏由 Plan Verifier 据实指出。另核合法共用入口：当各点的结果与分发责任可定位，名称相同仍可通过。未知业务按自身设计与有效验收确定状态，不套用车案四态。

## 3. 实现设计落点

混合落点：阶段参考与作者指令（`prompts_md`）、Plan 阶段确定性门禁（`hooks_mjs`）及 01 批离线端到端组合验证。

## 4. 文件动作

- `extensions/devops/base/skills/story/reference/phase-closure.md`：补入 `run_verifier_for_repair` 行与参数防呆定句。
- `extensions/devops/base/hooks/plan/author.md`：按激活知识写明本期边界、本端可达分支和逐结果责任，精简重复泛化套话。
- `extensions/devops/base/hooks/plan/post_check.mjs`：在 `statProblems` 核显式结果列空值；共用方法提示复用 `shared/stat-points.mjs` 的逐点解析与 `shared/pre_verifier.mjs` 的现有对照段，批末检查实际 prompt。
- `test/tests/test_design_handover.py`（及必要的 Plan 门禁单测）：新增首次失败 `run_verifier_for_repair` → 阶段内修齐 → Verifier 回件 → `closed` 正向回放，以及单桩埋点/空壳契约反例断言；生成 `output/evidence/2.0.9-maison-repro/single-phase-scope-drift-deadlock.md`。

## 5. 保持与退出

- **保持**：保持 `demo/framework/` 100% 只读（`local_patch: null`）；保留 `plan/post_check.mjs` 全部既有 `must`、`pattern_roles`、验收引用与报告绑定检查。
- **退出**：退出 `plan/author.md` 中未区分外部缺口与空壳签名的含糊表述。

## 6. 完成条件

1. 从车钥匙原需求文件、同一活动 CU 与首次失败 `run_verifier_for_repair` 状态离线重放，先按当前 NEXT 核验，修订后重跑 harness 取得与当前产物绑定的新请求，再核独立回件及 `closed`；保留两次请求绑定对象与对应回执；
2. 01 批组合验证（S01 基线 Tag + S02 成文门与人答防伪 + S03 双端知识送达与历史 `update` 减负 + S04 Plan 闭环）全部通过；
3. `check_failure_modes.py`、`check_framework_drift.py` 与 `test_mechanism_budget.py` 全绿。

## 7. 验证入口

```powershell
python -m pytest test/tests/test_writing_flow.py test/tests/test_story_build.py test/tests/test_material_rounds.py test/tests/test_knowledge_task.py test/tests/test_knowledge_application.py test/tests/test_review_closure.py test/tests/test_design_handover.py test/tests/test_mechanism_budget.py -o cache_dir=output/scratch/2.0.9-batch01/.pytest_cache
python test/scripts/check_framework_drift.py
python test/scripts/budget_report.py --base 2.0.8 --to HEAD --out output/evidence/2.0.9-batch01/budget-report.md
```

## 8. 预期结果

- 01 批全部离线验证与门禁通过，预算报告存盘且 `hooks_mjs ≤ 4,922`、`scripts_py ≤ 6,336`；
- 本步预计预算：`G30 / X16`（`prompts_md` `18 / 10`，`hooks_mjs` `12 / 6`）；**完成后停下交设计者独立评审 01 批**。

修订 3 依据：[执行者原交回](实施反馈/2026-12-02-182300-S01-开工核对与方案反审视质疑-交回.md) · [设计者裁定](评审意见/2026-12-02-182800-S01开工质疑独立评审.md)。
