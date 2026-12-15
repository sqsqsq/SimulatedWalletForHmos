# testing 阶段 · 扩展要求（写之前读这一页）

> 读者：真机测试阶段的作者。时机：动笔前读一遍；门禁报错时回到「门禁会拦什么」。

> **写前入口（三种进入方式；作者不自制卡）**：
> 1. **经 Story 前台派发的 CU**：动笔前先打开本次派发所指的原生请求和本阶段义务，跟完续块并打开适用于本动作的原件。以当前 CU、采用设计与验收绑定确定责任范围。按本次原生输出要求交事实与结果。
> 2. **裸原生 CU（含 B7）**：直读本次原生绑定原件、`contracts.yaml`、验收与设计来源；需动态汇集时调只读 `knowledge-task.mjs --project-root <根> --feature <FID> --action testing --read-obligations`（按实际「必读原件」读取）。
> 3. **普通非 CU Feature**：直读当前原生请求、`contracts.yaml`、验收与原生装配的 `knowledge_context`/`knowledge_facts` 正文与义务（不改 usage 计时）。
> 闭环跑 `harness-runner.ts --phase testing --feature <FID>`、`--execute-verifier` 与 `--sync-closure`（工时按闭合时刻自动结算）。

**契约实体上的 `must` 定本次义务**：plan 已经把每条规约要求挂到扛着它的实体上，本阶段不重新判断适用性、不改选型。要弄清义务背后的方法、语义或项目协议时，查它指回的原知识（`must.source_ref` 指的规约条目、选中的模式、相关项目事实，都在激活清单里）；真实接口以代码为准。契约与知识、代码对不上时回 plan 改，不在本阶段绕过。

**本阶段是最后一道关**——这些约束再往后就没有验证环节了。

## 一、读哪几个文件

| 文件 | 拿什么 |
|---|---|
| `contracts.yaml` | 各实体上的 `must`（`text`、`source_ref` 与 `verify` 分派方向） |
| 当前绑定的 `acceptance.yaml` 或原生 resolved acceptance | `knowledge_refs` 列着这条义务出自规约条目（与 `must.source_ref` 相同）的验收条目，按每条条目自身的原生 `ut_layer`（`device` / `both`）与 `device_focus` 设用例与走查 |

## 二、产出形态

从本次验收中读取需要设备的一侧。将每个 TC 关联到该场景，核实际设备／模拟范围、当前 HAP 和执行证据。人工或组合义务按当前授权及验证责任披露执行原件、两侧结果或缺口。

**按验收条目自身的 `ut_layer` 分派，并与 `must.verify` 保持一致**：

| 验收 `ut_layer` | 本阶段 |
|---|---|
| `device` | 只由实机验——**须在 `test-plan.md` 关联 TC 并核实机/模拟证据** |
| `both` | UT 与实机各自保留本侧要求——**实机侧必须关联 TC、核实证据并说明两侧结果** |
| `unit` / 仅 `review` | **本阶段不适用** |

在 `testing/test-plan.md` 的「测试用例」表 `关联 AC` 列把每条待测 `device` / `both` 验收编号准确映射到对应 `TC-xxx`。按 `device_focus` 核查，给**可复核证据**：当前 HAP 指纹、实际设备或模拟器范围、截图、数值、日志或人工执行原件；存在 `unsupported_gap` 仍保留在分母中、不算 PASS。

**「已验证」三个字不构成结论**——只写「符合要求」而没有可复核证据的，记为未验证；interactive 模式无 goal 规范的 `device-test-evidence.json` 时，如实核对上述执行原件与范围边界，确实到不了的（环境不具备、无设备授权、依赖未就绪），诚实写「待验证 + 阻塞原因」，不要标成已验证。
**未到达的阶段不得称已验证，这条比覆盖率重要。**

## 三、跑哪条命令

```
cd framework/harness && npx ts-node harness-runner.ts --phase testing --feature <需求名>
```

阶段按原生 `--sync-closure` 闭环确认后，再交付、进下一阶段或提交代码。

## 四、门禁会拦什么

- `verify` 为 `device` / `both` 却找不到关联该 `source_ref` 且 `ut_layer` 为 `device` / `both` 的验收条目；或验收条目的 `ut_layer` 缺失/非法、与 `must.verify` 分层矛盾。
- `testing/` 已有他件却缺 `test-plan.md`、`test-plan.md`「测试用例」表零 TC→AC 映射，或应测 `device` / `both` 条目在 `关联 AC` 列没有对应 TC（只写散文提编号或旧报告提编号均不算结构映射）。
- 结论只有「已验证」「符合要求」而没有当前 HAP、设备/模拟范围、两侧结果或可复核执行原件。
