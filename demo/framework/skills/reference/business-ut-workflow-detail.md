# 业务 UT 方法与执行

## 共享 UT 方法

1. 确认真正被调用的业务入口、输入、输出和已有测试。只有执行新增或修改测试时，才设计新的用例和替身。
2. 从用户原话及当前设计的适用验收取得预期。逐用例登记来源。只记录现有行为的用例使用 characterization。命名业务入口、隔离必要依赖并覆盖正常、边界和失败路径。
3. 只运行已有测试时，按返回的测试载体和目标直接运行。简单纯函数直接测输入和输出。复杂流程可加状态序列、依赖调用顺序与失败恢复断言，DAG、可测性说明或 mock-plan 按实际需要使用。
4. 替身贴合现有接口和失败语义。涉及产品接口、设计或原承诺时，由相应原作者在授权内处理。保留真实失败和值得核对的原件。

## 具名 UT 执行

在宿主的 `framework/harness` 执行，替换已知工程根、测试路径和报告目录。原入口返回了 `session_ref` 或签发 request 时，沿原引用继续。显式测试文件也可用于无可用原生来源的局部执行，报告会保留来源缺口。

```powershell
npm run check -- --project-root <host> --phase ut --test-target <项目内实际测试文件> --report-dir doc/reports/ut-current --prepare-request
npm run check -- --project-root <host> --phase ut --request-file doc/reports/ut-current/request.json --report-dir doc/reports/ut-current
```

`--request-file` 使用 prepare 返回的 `request_file` 相对于工程根的路径。准备结果列出实际允许写入的测试载体。需要编辑注册文件时，先在准备命令加入 `--allow-test-write <项目相对路径>`，按返回的权限和缺口继续。执行后读取同次 `summary.json`、`script-report.json` 与 profile 返回的原生日志，汇报实际数量、失败和未覆盖项。请求原件、目标与报告路径详见 [专项 harness](../../docs/operations/request-harness.md)。

## 正式 Feature/CU 阶段

通过原 Goal 的 `--next --run-id` 或 `goal-runner --resume` 领取工作。核本次签发请求的已选目标、适用判据和写域。作者在授权内实现和自查，独立核验按签发请求选择实际测试，由运行器执行并读回当前候选的真实原件。完整交付向同一作者回交可复现差距和关闭条件。涉及公共设计或扩大授权时，沿原请求交相应责任方。只核验直接交回结果，设备 UT 须换包而未获该项授权时记缺证。[只核验入口](goal-mode-operations.md#只核验的启动命令)

## 编译、设备运行与恢复

实际编译与执行用本次具名 request 或原 Goal 签发的调用。先读编译、装机或执行的确切错误与相关工具日志。获准维护测试时，修复实际出错的签名、import、注册入口或替身。业务行为有反例时保留失败，完整交付再交有写权的原作者。纯编译用 `npm run compile -- --project-root <host> --json`。

需要真机的 profile 沿 [device-policy-gate](device-policy-gate.md) 使用获准设备和当次有效安装包。设备、签名产物或执行结果无法取证时报告缺口。签名失败先核实际构建日志、所选产品和 signed/unsigned 配对，版本降级涉及卸载或提升版本时按原设备政策处理。工具未得到任何用例时检查注册入口及执行配置，原输入和失败原因相同就沿执行器的诊断续接。

## Hypium 用例参考

写入前逐用例核对预期来源。只有使用了 mock-plan 的用例才按其约定选择 Spy 和 preset。

**路径 A（有 use-cases.yaml）骨架**：按动作及有序 calls 定位实际业务入口，不 new `@Component struct`。Page 命名方法只能证明 UI 事件可定位；unit/both 的倒计时、重发门禁等仍须经无需 UI runtime 的真实业务入口驱动，不能只测辅助函数。跨入口交接时，让真实生产者的输出进入真实消费者并断言其业务结果。例如从银行和卡型的选择入口取本次交接对象，由选卡页的业务入口读取并列出相应卡片，再经选卡与同意协议的入口核对进入验证码的条件。直接写死上一步应提供的银行和卡型不能证明交接。纯 UI 导航和控件可见性留给设备验收。若原设计缺接缝，向本次有权限的作者提出可重现证据，不自行降低验收：

```typescript
import { describe, it, expect, beforeEach } from '@ohos/hypium'
import { HandoffCoordinator, Phase } from '../../../main/ets/domain/flow/HandoffCoordinator'
import { SpyTaskRemoteApi } from './spy/SpyTaskRemoteApi'

export default function taskHandoffFlowTest() {
  describe('HandoffCoordinator', () => {
    let api: SpyTaskRemoteApi
    let coord: HandoffCoordinator
    beforeEach((): void => { api = new SpyTaskRemoteApi(); coord = new HandoffCoordinator(api) })
    it('[BRANCH-happy_path][AC-1] 提交流程成功', 0, async () => {
      api.whenEnqueue.returns({ ok: true, jobId: 'j1' })
      await coord.submitDraft({ title: 'demo' })
      expect(coord.state.phase).assertEqual(Phase.Pending)
      expect(api.callLog).assertDeepEquals(['enqueue'])
    })
  })
}
```

**路径 B（无 use-cases.yaml）骨架**：直接针对 data 层或导出函数：

```typescript
import { describe, it, expect, beforeEach } from '@ohos/hypium'
import { DashboardRepository } from '../../../main/ets/data/repository/DashboardRepository'

export default function dashboardRepoTest() {
  describe('demo-dashboard', () => {
    let repo: DashboardRepository
    beforeEach((): void => { repo = new DashboardRepository() })
    it('[AC-1] DashboardRepository 契约完整', 0, async () => {
      const widgets = await repo.fetchWidgets()
      expect(widgets.length).assertLarger(0)
    })
  })
}
```

打桩形式与隔离复用「共享 UT 方法」；正式路径只对 `data_boundaries[].type` 命中 `contracts.interfaces[].class` 的数据边界要求替身，未登记类型由 `boundary_matches_contracts` WARN 披露；需要调用序列时由 Spy 暴露 `callLog[]` 和相应 preset。

按每个行为实际需要断言数据、调用序列或状态。需要证明跨入口交接时，使用实际生产者输出和实际消费者观察。

**import 白名单**（`ut_import_whitelist` BLOCKER）：允许测试框架、被测命名业务入口、data 层与被允 Spy/Fake、同目录替身；禁止符号清单由 profile 的 `ut-ui-import-ban` + addendum 声明。
