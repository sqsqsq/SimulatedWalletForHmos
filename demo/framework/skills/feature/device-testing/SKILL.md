# 真机测试 Skill (`device-testing`)

正式交付按原 Goal 签发的任务读取[当前工作与验收证据](../../reference/agents-entry-detail.md#当前工作与验收证据)。

从 bug、改动或目标行为设计用例；按请求进行即席操作或验证，不要求先有 Feature。

## 请求分流（先判后进）

| 请求形态 | 走哪条 | 请求终点 |
|---|---|---|
| 解锁手机 / 唤醒设备 | `cd framework/harness && npx ts-node scripts/device-policy.ts --ready --json`，按 [device-policy-gate 正道节](../../reference/device-policy-gate.md) 处置 | 交付实际就绪结果；无需 Feature/bundle/报告 |
| 只设计用例 | [共享用例设计方法](../../reference/device-testing-workflow-detail.md#共享用例设计方法) | 交付用例；不调用设备、setup、安装或 request |
| 即席导航、观察或调试 | [Step 4.B](../../reference/device-testing-workflow-detail.md#即席模式)；步骤可由 Agent 从目标推导 | 交付实际 trace/观察结果；导航成功不代表业务预期通过 |
| 设计用例并验证修复 | 先共享设计方法，再 [request CLI](../../../docs/operations/request-harness.md) 的 testing 路径，首次能力调用自动准备；显式 request-file 可先 `--prepare-request` 后执行 | 每条提供可执行步骤与明确预期结果；分别报告通过、失败、未验证 |
| 工作单元真机验证 | 使用本单元当前候选，读 [用例方法与执行](../../reference/device-testing-workflow-detail.md) 并运行适用用例 | 实际原件进入同一工作单元的独立核验 |
| 独立核验设备上的已装对象 | 用 Goal 的 `--completion-target verification --requested-phases testing`，绑定原请求获准的包名及设备 | 保留当前安装，交回真实观察和缺证 |
| 独立核验源码候选的真机行为 | 有原用户明确构建、覆盖安装授权时，首次用 `--verify-built-candidate-with-install` 选择同候选装机。见[只核验命令](../../reference/goal-mode-operations.md#只核验的启动命令) | 对获准包和设备交回同候选实证。授权或对象绑定不足时保留缺证 |

步骤设计由 Agent 完成；用户只需提供目标行为和可查证的预期，不必先写点击脚本。已有 Feature/CU 交付责任不改走独立路径；小型沿自身原 request/当前短蓝图验收，专项按实际 UI/导航/集成义务执行，不因轻设计省略或伪称真机通过。
完整交付由原协调器按共同当前处置和已有授权继续，不在phase边界重复确认或轮流派作者。独立请求到本次原终点结束；真正独立核验保持另一个上下文。
解锁、即席和正式执行共用 [设备策略](../../reference/device-policy-gate.md)：实际操作时保留授权和 PIN 红线；即席 CLI 已含设备门，不必预先重复 `--ready`。

## 方法与执行

需要设计/执行测试的独立请求与正式 testing 阶段读取 [共享用例设计方法](../../reference/device-testing-workflow-detail.md#共享用例设计方法)，选择正常、边界、失败与恢复场景，明确测试层级、前置条件、步骤和可观察预期。仅解锁/唤醒按分流表直接结束，不进入用例设计。
工作单元从原请求和当前蓝图读取适用的设备验收、非功能要求和参考图。具名请求引用用户预期或其指定的现有依据。
用例设计完成且用户已要求验证时，在原授权内继续执行。仅缺少会影响目标、预期、设备授权或不可逆动作的决定时才澄清。

- 需要设备操作时读取当前 profile 的 `skills/device-testing/profile-addendum.md`。交付构建使用本次工程目标。只核验的应用覆盖权限须来自原用户请求，选择 testing、看到包或设备均不给予权限。核验已装对象时，UI 与 UT 遇到须换包的用例即记缺证。两种只核验均不派作者或自动返修。
- 构建只采用所选 product 且同目录同 basename signed/unsigned 配对未陈旧的包；配对未知/不可读保留验证缺口，不装机。主应用复用还须当前报告的成功记录绑定路径、完整摘要和 product/buildMode；缺记录回正常增量构建。打包装机使用 no-daemon 并保留增量；UT 策略不因此扩大。失败引用实际命令、环境选择、配对与原日志，按现有共同处置交合法作者，不猜签名服务根因或自动求人。
- 完整交付或具名验证修复前确认设备安装的版本来自本次目标工作树。具名即席调用只有获准安装并需要当前构建时才使用 `adhoc-device-test --install-current-build`，保留构建和安装原件。正式只核验沿原 Goal 的对象与授权取证，旧包原件不能给新代码作证。
- 独立 testing request 的 cases 沿现有 adhoc case 格式。小型原 request 直接取短蓝图的 device/both 验收，准备结果的 `device_acceptance` 给出操作、预期和设备关注点。用 `inputs.test_plan` 路径准备既有 Hylyre 派生格式，或用 `--test-plan` 复用现有计划。在「关联 AC」列为实际覆盖的 TC 登记一个或多个原验收 ID，同一 TC 的步骤和断言须能核对每项所列预期。执行语法见当前 profile 的步骤字段参考，实际请求在设备操作前校验输入。
- 导航和观察使用现有即席链。业务判断引用对应动作时点的原生断言或真机观察，见[执行及证据](../../reference/device-testing-workflow-detail.md#执行及证据)。工具结果分别说明步骤是否执行、断言检查了什么、哪些业务预期仍待核对。
- 缺设备、观察或断言能力时保留已设计内容及未执行项，报告真实失败。测试默认不修改产品、测试或构建声明。完整交付的缺陷按原责任交回。只核验只交结果和原件。

## 结果边界

输出本次目标与实际版本、已设计用例、通过/失败/未验证及证据路径；只设计时明确未执行。
具名执行沿当前 request 的报告目录，工作单元原件归同一 run。专题记录按 prepare 返回的 `factsPath` 和输出整理。
按[真机测试详细参考](../../reference/device-testing-workflow-detail.md)保留本次原生执行与观察文件。未执行的用例标记为未验证。
