# ut 阶段 · 扩展要求（写之前读这一页）

> 读者：UT 阶段的作者。时机：动笔前读一遍；门禁报错时回到「门禁会拦什么」。

> **写前入口（三种进入方式；作者不自制卡）**：
> 1. **经 Story 前台派发的 CU**：动笔前先打开本次派发所指的原生请求和本阶段义务，跟完续块并打开适用于本动作的原件。以当前 CU、采用设计与验收绑定确定责任范围。按本次原生输出要求交事实与结果。
> 2. **裸原生 CU（含 B7）**：直读本次原生绑定原件、`contracts.yaml`、验收与设计来源；需动态汇集时调只读 `knowledge-task.mjs --project-root <根> --feature <FID> --action ut --read-obligations`（按实际「必读原件」读取）。
> 3. **普通非 CU Feature**：直读当前原生请求、`contracts.yaml`、验收与原生装配的 `knowledge_context`/`knowledge_facts` 正文与义务（不改 usage 计时）。
> 闭环跑 `harness-runner.ts --phase ut --feature <FID>`、`--execute-verifier` 与 `--sync-closure`（工时按闭合时刻自动结算）。

**契约实体上的 `must` 定本次义务**：plan 已经把每条规约要求挂到扛着它的实体上，本阶段不重新判断适用性、不改选型。要弄清义务背后的方法、语义或项目协议时，查它指回的原知识（`must.source_ref` 指的规约条目、选中的模式、相关项目事实，都在激活清单里）；真实接口以代码为准。契约与知识、代码对不上时回 plan 改，不在本阶段绕过。

## 一、读哪几个文件

| 文件 | 拿什么 |
|---|---|
| `contracts.yaml` | 各实体上的 `must`（`text`、`source_ref` 与 `verify` 分派方向） |
| 当前绑定的 `acceptance.yaml` 或原生 resolved acceptance | `knowledge_refs` 列着这条义务出自规约条目（与 `must.source_ref` 相同）的验收条目，按每条条目自身的原生 `ut_layer`（`unit` / `both`）与 `ut_focus` 写用例和断言 |

## 二、产出形态

从本次验收中读取需要单测的一侧。把每个相关场景落到原生可定位的测试和断言，实测后给同一负责范围的当前执行证据。只能取得场景映射或部分执行时，写出仍缺的场景和证据。

**按验收条目自身的 `ut_layer` 分派，并与 `must.verify` 保持一致**：

| 验收 `ut_layer` | 本阶段 |
|---|---|
| `unit` | 只由 UT 验——**必须精确落到当前范围用例并实测** |
| `both` | UT 与实机各自保留本侧要求——**UT 侧必须覆盖与取证** |
| `device` / 仅 `review` | **本阶段不适用**，写清另一侧或审查归属即可，不强行造假单测 |

同一 `source_ref` 下多个不同层级的场景各自保留。每个需要单测的场景必须有精确的原生定位（`[AC-N]` 用例标签、明确 `linked_branch`、当前 DAG 或 `ac-coverage.json` 绑定），仅有未分派的 `candidate` 猜想不算覆盖；执行后须给出同一负责范围的当前执行证据，若 `executedUtChecks` 缺 `executionOriginals` 或存在 `unsupported_gap`，须在报告里保留在分母中如实写出仍缺的场景与证据，不得单靠 `ac-coverage.json` 或总 PASS 宣布已实测通过。

## 三、跑哪条命令

```
cd framework/harness && npx ts-node harness-runner.ts --phase ut --feature <需求名>
```

阶段按原生 `--sync-closure` 闭环确认后，再交付、进下一阶段或提交代码。

## 四、门禁会拦什么

- `verify` 为 `ut` / `both` 却找不到关联该 `source_ref` 且 `ut_layer` 为 `unit` / `both` 的验收条目；或验收条目的 `ut_layer` 缺失/非法、与 `must.verify` 分层矛盾。
- UT 产物（目标用例、DAG 或 `ac-coverage.json`）已建，但 `unit` / `both` 验收条目仅有 `candidate` 猜想或零精确映射；已转交 run 却缺 `MAISON_GOAL_RUN_ID` 时，门禁披露范围未知而不从裸 Feature 回落重建。
- 用例名对得上而断言不相干，或仅给出映射未给出当前范围真实执行证据——判据是**用例是否真的覆盖并实测了那个场景**，按验收条目的 `ut_focus` 写断言与交付证据。

断言对准义务说的可观察行为（产生了什么、何时、几次、带什么值），不对准「调用了某个封装」。

覆盖不了就回 plan 核实际验法——场景确实 UT 验不了时，由 plan 修正 `must.verify`；不要为过检查改分派，也不要留一条名字对得上、断言不相干的用例充数。
