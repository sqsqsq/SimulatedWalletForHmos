> [!NOTE]
> **[历史联验回交快照 · 对应 `RC.8 / f9d1757f`]** 文末两点后续结论：①“设计完未立即发 Story”属正常 `closeout` 时点（非缺陷）；②“重复核验”已定位为 Issue #6 并在 `b0396522` 修复同步。最新状态唯一见 [Maison契约与问题台账](../Maison契约与问题台账.md)。

# DevOps 联验回交 · rc.8 实跑

2026-12-22 · 对应 [1221 Maison 回复](1221-Maison回复_DSH受管执行配置与联验方案.md)的 D1–D7

Maison 团队好，

按 1221 的联验方案，我们在 DSH 0.3.0-rc.4 上用 3.1.0 `f9d1757f` 构建和 DevOps 2.0.10-rc.8 实跑了一次 car-key-sharing。

结论先说：受管执行在 rc.4 上真实跑通，作者与读者各自取得会话并实际调用了模型。但 Goal 流程没有走到 Story 成文与独审，施工核验在候选未变时重复了 5 次。两条请你们看。

## 环境与办理方式

| 项 | 值 |
|---|---|
| DSH | 0.3.0-rc.4 |
| 操作系统 | Windows 11 家庭版 10.0.26300 |
| Maison 构建 | `Br_release_3.1.0` @ `f9d1757f24468dd97398cff90a085450acc809a2`，built_at 2026-12-22T09:56:04.151Z |
| 集成 | 主树 `de727ce18be3a1573c45e3b9446076a188e9c9bb`，Framework 子树 `20d9d5e3248cb37f28e5e66c28e7db9d615b580b`，`local_patch: null` |
| RELEASE-MANIFEST.json sha256 | `f4da4b039f6573d4498de73dedde732f703983b6bba4b6d5a434a67bf41d2f89` |
| ZIP 摘要 | 宿主未留存 ZIP 原件；集成记录只记了 1,151 个内容文件与两份清单逐字节比对 |
| 插件 | devops 2.0.10-rc.8，源与实装同版，`base_matches_dev_source=true` |
| 办理方式 | 测试装置 `run_multi_case.py start car-key-sharing --jobs 1`；被测模型走 `goal-mode-entry --prepare-run --run-mode attended`，run `ISSUE-206-run-1` |
| 运行 | suite `story-suite-20261222-035200`，run `20261222-034917-37864-da588504` |
| 模型 | bailian/deepseek-v4.1-flash-1017；前台 profile `batch-build`，受管 profile `headless` |

## 配置核对、模型启动、最终交付

- **配置核对**：通过。按 author 与 readonly 两条补丁链导出受管配置复算，未获准组件 0 项。`managed-author-patch.yaml` 仍提示 `tool-working-directory`、`tool-executor-ptc` 找不到，仅提示。
- **模型是否真正启动**：是。
  - 前台会话 `session-6befc21c-d13a-4f17-98b1-83e5d6c34659`。
  - 受管作者 `session-dc73d0af-46af-48df-90f3-c4b7258ce093`：`initial-design-author` i2、i3，`work-unit-author` i5。
  - 受管读者 `session-bc6c5ef5-9b0f-4569-92a1-5e72f29603d8`：`initial-design-expectations` i1，`initial-design-comparison` i4，`work-unit-verifier` i6–i9。
- **最终是否交付**：否。run 状态 `RUNNING`，停在 `work-unit-verifier`（i10 已发出、无结果）；Story 未签收。

## D1–D7 实际核过的项目

| 编号 | 本轮结果 |
|---|---|
| D1 | 作者与读者均以 headless 受管启动；前台来源与受管补丁无冲突 |
| D2 | 未执行：本轮没有跑普通 headless 会话对照；headless profile 未改动 |
| D3 | 部分：受管作者产出蓝图 137 KB 与八章稿 47 KB，`work-unit-author` 产出实现；含图本地 Story 未由受管作者产出 |
| D4 | 部分：工作单元的独立核验已发生，读者与作者会话不同，读者给出判词与缺证；Story 独审未发生 |
| D5 | 未逐项核：本轮没有枚举受管会话的实际工具面 |
| D6 | 未执行（Maison 侧项目） |
| D7 | Goal 终点未达；无平台写入；普通宿主能力未受影响 |

## 请你们看的两条

### 1　Goal 在设计完成后没有发放 Story 成文与独审

设计作者 i3 交回原文：

> 检查器提示本单按企业规则需要本地 Story，`publication.document` 为 `doc/features/ISSUE-206/AR/story.md`，并给出 `--deliver-publication` 命令。该文件不在本次作者可写的 `blueprint/` 目录内，因此未执行；应由协调器/运行器完成归档或按原流程续办。

之后的阶段（`initial-design-comparison`、`work-unit-author`、`work-unit-verifier`）的 prompt 里，没有 `component-design.after_design_completion@1`（DevOps 的 story-write 知识与归档动作）和 `story.review@1` 的任何内容。

请说明：Goal 流程里 Story 成文与独审在哪个时点、由谁发放。若在 run 终点发放，施工阶段卡住时 Story 就永远出不来。

### 2　施工核验在候选未变时重复，缺陷不回派作者

- 同一候选（sha256 `7bcde9913ca4bb364407fbbdcbde14abf9054422676af999b52b3e0b59a7d009`）被 `work-unit-verifier` 核验 5 次（i6–i10）。每次 compile exit 0，ut 与 testing exit 1（本机无设备）。
- i7、i8、i9 的结论相同：`missing_evidence`（AC-1 真机动作未执行），并指出幂等键作用域缺陷（`review.defects`）。候选未变，作者未被回派，`progress.json` 的处置一直是 `verify`。

请核 work-unit 完成的回流规则：核验提出缺陷且候选未变时，应回派作者还是继续核验；设备类检查持续失败时的收敛条件是什么。

## 说明

本轮在宿主侧因隔离判定被收工，后经产品负责人裁定为误判（污染仅指查看到了维护代码仓）。以上是诊断证据，不是正式评分。

---

附：内部证据位置（交付时可删）

- 运行记录：`output/story/story-suite-20261222-035200/`
- Goal run 事件与阶段原件：`output/story/story-suite-20261222-035200/cases/car-key-sharing/20261222-034917-37864-da588504/artifact/`（含 `goal-runs/ISSUE-206-run-1/`）
- 容量与候选事实：`output/evidence/2.0.10-rc8-20261222/capacity.json`
