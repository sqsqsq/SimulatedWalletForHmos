# testing 阶段 · 扩展要求（写之前读这一页）

> 读者：承接设备验证职责的工作单元作者。时机：动笔前读一遍；检查报错时回到「门禁会拦什么」。

> **首读指引（`work-unit-author` 统一边界）**：打开当前原生请求、适用义务和它指向的完整明细。在本次写界内交付所需成果，按原生给出的作者检查入口提交原件并处理当次反馈。没有相应职责时返回当前签发查看负责方。**本角色不重新准备范围、不重新派发、不自办独立审查，也不代执行 verifier 或关闭阶段**。
> - **CU 动态回读本阶段完整义务与命中知识定位**：受管运行直接执行 `node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <根> --feature <FID> --action testing --read-obligations`（由原生注入的 `MAISON_GOAL_*` 绑定当前调用）；主会话只读预览传 `--run-id <runId> --request <请求路径>`（可选 `--attempt-id <attemptId>` 核对身份；仅传 `--run-id`/`--attempt-id` 不带 `--request` 仅返回状态导航，且不得与 `--requirement-file` / `--requirement` 混传；零写盘、不改工时）；无 run 的独立请求按原生约定提供 `--requirement-file` 或 `--requirement`。
> - **普通非 CU Feature**：直读当前原生请求、`contracts.yaml`、验收与原生装配的 `knowledge_context`/`knowledge_facts` 正文与义务（零写盘、不改工时）。

**契约实体上的 `must` 定本次义务**：plan 已经把每条规约要求挂到扛着它的实体上，本阶段不重新判断适用性、不改选型。要弄清义务背后的方法、语义或项目协议时，查它指回的原知识（`must.source_ref` 指的规约条目、选中的模式、相关项目事实，都在激活清单里）；真实接口以代码为准。契约与知识、代码对不上时回 plan 改，不在本阶段绕过。

**按当前有效验收的 `device_focus`、原生测试计划与设备门办理，仅在原生授权范围内执行**——不替代其他验证通道，也不越过原生设备门自行操作设备或凭据。

## 一、读哪几个文件

| 文件 | 拿什么 |
|---|---|
| `contracts.yaml` | 各实体上的 `must`（`source_ref`、义务说明与预期验证责任 `verify`） |
| 当前原生 `cases` 输入（resolved acceptance 或原生绑定文件）与 `testing/test-plan.md` | `knowledge_refs` 对应本义务出处的验收条目及结构化「关联 AC」列，按每条 AC 的 `ut_layer` / `device_focus` 组织验证，不虚构本地 `acceptance.yaml` |

## 二、产出形态

逐条读当前验收，以每条场景的验证层和关注点安排验证。对照当前契约核实体责任。同源但关系未明的逐项核实，按需读实际断言和当次证据。两侧皆需的场景分别验收。人工、未运行或受阻的场景说明原件和缺口。

- `ut_layer` 为 `device` 或 `both` 的同源场景归本阶段覆盖（人工 TC 保原生 `device` 层及人工证据性质；`both` 仅承接设备侧，不代签单测侧）；`ut_layer` 为 `unit` 或 `must.verify: review` 的不强造实机用例；原生合法省略 `ut_layer` 时按 `must.verify` 取预计验证侧并标明依据；同源 AC 全在单测侧而本侧零分派时，仍须对照当前契约核实实体责任。
- 按验收条目的 `device_focus` 在 `testing/test-plan.md` 的结构化「测试用例」表绑定「关联 AC」列，并给**可复核证据**：当前设备/模拟范围、当前产物、截图、数值或日志。
- **「已验证」三个字不构成结论**——只写「符合要求」、引用旧 trace 或缺逐项原证的记为未验证；计划未建、缺设备支持、人工未执行或受阻的场景如实写原件与缺口，不标已验证。

## 三、交付边界与回交

在本次原生授权的设备测试职责与当前写界内交付可复核证据（未到达或无设备/缺授权的场景如实记待验证与阻塞原因）；不重新准备范围、不重新派发、不自办独立审查、不代执行 verifier 或关闭阶段，按返回的作者检查入口交原件并接回反馈。

## 四、门禁会拦什么

- `testing/test-plan.md` 已建立却在结构化「关联 AC」列零映射，或漏绑分派到实机侧的同源验收条目（散文、备注或旧报告里裸提编号不算映射）。
- 要求执行验证却缺有效验收，或找不到 `knowledge_refs` 指向完整 `source_ref` 的同源验收条目，或 AC 缺 `id`／写了非原生 `ut_layer`。
- 结论只有「已验证」「符合要求」而没有当次可复核证据，或用旧 trace／总体 PASS 代替逐项实证。
