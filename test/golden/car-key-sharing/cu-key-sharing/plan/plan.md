# cu-key-sharing — 实现计划（plan）

> **模块标识**: `cu-key-sharing`
> **对应规格** 见 [施工规格](../spec/spec.md) 与 [验收清单](../acceptance.yaml)
> **版本**: v1.0
> **创建日期**: 2026-12-04
> **最后更新**: 2026-12-04
> 金样参考实现设计，待真实施工与验收。

> `plan.md` 是契约草案与来源；`contracts.yaml` / `use-cases.yaml` 是机器契约真源，coding / review / UT / harness 优先读取它们。

## Scope 声明与继承

| 字段 | 取值 | 说明 |
|---|---|---|
| 继承自 spec | true | 本计划完全继承 CU 的 scope，不扩展 |
| 本计划允许修改的模块 | WalletMain、AccountManager、Phone | 来自 CU touches |
| 明确不修改的模块 | 无 | 无新增模块，不涉及架构级变更 |
| 已获用户批准的扩展 | 无 | `[]` |

```yaml
inherited_from_prd: true
in_scope_modules:
  - WalletMain
  - AccountManager
  - Phone
out_of_scope_modules: []
rationale: |
  分享页面、仓储、草稿、模拟存储与事件在 WalletMain；登录态与变更通知接点在 AccountManager，合成作用域由测试装配；
  宿主路由登记在 Phone。没有新增模块，不涉及架构级变更。
expansions_with_user_approval: []
```

### 架构影响声明

```yaml
architecture_impact:
  impact: none
  affected_items: []
  architecture_md_updates: []
  catalog_updates: []
```

## 1. 模块架构图

```mermaid
graph TD
    phone["Phone - HAP 入口"] --> wallet["WalletMain - HAR 分享页面与仓储"]
    wallet --> account["AccountManager - HAR 账号作用域"]
    wallet --> commfunc["CommFunc - HAR 日志与脱敏"]
    wallet --> commui["CommUI - HAR 公共 UI 组件"]
```

| Module | 所属层 | 格式 | 变更类型 | 说明 |
|---|---|---|---|---|
| WalletMain | 02-Feature | HAR | 修改 | 新增分享设置、管理、接受、共享详情页与仓储、草稿、模拟存储、事件 |
| AccountManager | 04-BusinessBase | HAR | 修改 | 复用登录、退出与账号切换边界；测试注入合成作用域 |
| Phone | 01-Product | HAP | 修改 | 新增四个分享页面路由 |

## 2. 目录/文件结构规划

### WalletMain

```text
02-Feature/WalletMain/src/main/ets/
├── data/
│   ├── model/
│   │   ├── KeyShare.ets
│   │   ├── KeyShareListItem.ets
│   │   ├── KeyShareRecord.ets
│   │   ├── KeySharingEnums.ets
│   │   ├── GranteePermission.ets
│   │   ├── OwnerKey.ets
│   │   ├── ShareDraft.ets
│   │   ├── ShareQuota.ets
│   │   ├── ShareSummary.ets
│   │   └── SharedKey.ets
│   └── repository/
│       ├── KeySharingDraftStore.ets
│       ├── KeySharingMockStore.ets
│       └── KeySharingRepository.ets
├── presentation/
│   ├── components/
│   │   ├── KeySharingContactPickerSheet.ets
│   │   ├── KeySharingPermissionOptions.ets
│   │   ├── KeySharingValidityPicker.ets
│   │   ├── OwnerKeyCard.ets
│   │   ├── PendingShareCard.ets
│   │   └── ShareRecordRow.ets
│   ├── interaction/
│   │   ├── KeySharingSetupOperates.ets
│   │   ├── KeySharingSetupInteraction.ets
│   │   └── KeySharingSetupContext.ets
│   └── pages/
│       ├── CardPackPage.ets（修改）
│       ├── KeySharingAcceptPage.ets
│       ├── KeySharingManagePage.ets
│       ├── KeySharingSetupPage.ets
│       └── SharedKeyDetailPage.ets
├── shared/
│   ├── constant/KeySharingConstants.ets
│   ├── ha/KeySharingChartCodes.ets
│   ├── ha/KeySharingEvents.ets
│   └── utils/KeySharingMask.ets
└── index.ets（修改，导出四个 builder）
```

### AccountManager

```text
04-BusinessBase/AccountManager/src/main/ets/
├── domain/service/AccountService.ets（复用登录态，接清理；生产稳定作用域待账号平台提供）
└── shared/constant/AccountConstants.ets（复用登录态常量）
```

### Phone

```text
01-Product/Phone/src/main/ets/pages/index.ets（修改，navDestinationMap 加四个路由）
```

## 3. 数据模型定义

```typescript
export enum PermissionLevel { FULL = 'full', LOCK_ONLY = 'lock_only' }
export enum KeyShareStatus { PENDING = 'pending', ACTIVE = 'active', VOIDED = 'voided', EXPIRED = 'expired', REVOKING = 'revoking', REVOKED = 'revoked' }
export enum CredentialStatus { ISSUED = 'issued', FAILED = 'failed' }
export enum DraftRequestState { NOT_SENT = 'not_sent', SENT_UNKNOWN = 'sent_unknown', DEFINITIVE_FAILED = 'definitive_failed' }

export interface KeyShare {
  shareId: string;
  accountScope: string;
  vehicleId: string;
  vehicleName: string;
  granteeId: string;
  granteeNickname: string;
  granteeMaskedAccount: string;
  permissionLevel: PermissionLevel;
  permissionLevelRaw?: string;
  status: KeyShareStatus;
  statusRaw?: string;
  validUntil: string;
  acceptDeadline: string;
  credentialStatus?: CredentialStatus;
  graceHours?: number;
}

export interface KeyShareListItem {
  shareId: string;
  accountScope: string;
  status: KeyShareStatus;
  statusRaw?: string;
  permissionLevel: PermissionLevel;
  permissionLevelRaw?: string;
  validUntil: string;
  granteeMasked: string;
}

export interface ShareSummary { shareId: string; status: KeyShareStatus; statusRaw?: string }
export interface ShareQuota { canShare: boolean; remaining: number; reason?: string; shares: ShareSummary[] }
export interface GranteePermission { shareable: boolean; permissionLevels: PermissionLevel[]; permissionLevelsRaw?: string[]; reason?: string }
export interface OwnerKey { vehicleId: string; vehicleName: string; hasKey: boolean; ownerMaskedAccount: string }
export interface SharedKey { shareId: string; accountScope: string; vehicleName: string; ownerNickname: string; ownerMaskedAccount: string; permissionLevel: PermissionLevel; validUntil: string; status: KeyShareStatus }
export interface KeyShareRecord { shareId: string; accountScope: string; vehicleId: string; status: string; idempotencyKey: string }

export interface ShareDraft {
  vehicleId: string;
  accountScope: string;
  granteeId?: string;
  granteeNickname?: string;
  permissionLevel?: PermissionLevel;
  permissionLevelRaw?: string;
  validityOption: 'days7' | 'days30' | 'custom';
  customValidUntil?: string;
  idempotencyKey: string;
  attempted: boolean;
  requestState: DraftRequestState;
  updatedAt: string;
}
```

## 4. 页面组件树

### 4.1 KeySharingSetupPage

```text
KeySharingSetupPage (NavDestination)
├── SectionCard 给谁
│   └── KeySharingContactPickerSheet
├── SectionCard 权限范围
│   └── KeySharingPermissionOptions
├── SectionCard 有效期
│   └── KeySharingValidityPicker
└── Button 发出分享
```

### 4.2 KeySharingManagePage

```text
KeySharingManagePage (NavDestination)
├── 车辆与剩余名额
├── Button 发起新分享
└── List
    └── ShareRecordRow（对象、权限、有效期、状态、撤销/重发）
```

### 4.3 KeySharingAcceptPage

```text
KeySharingAcceptPage (NavDestination)
├── 车辆信息卡（车型、车主、权限、有效期）
└── Button 添加到钱包
```

### 4.4 SharedKeyDetailPage

```text
SharedKeyDetailPage (NavDestination)
├── 共享钥匙卡片（来源车主、权限、有效期）
└── 到期提醒与权限外不显示说明
```

## 5. 状态管理方案

| 数据 | 作用域 | 装饰器/机制 | 持有者 | 生命周期 | 说明 |
|---|---|---|---|---|---|
| 分享列表、配额、待接受 | 当前账号 | Repository 每次进页重拉 | KeySharingRepository | 页面级 | 不本地缓存真实列表 |
| 分享草稿 | 当前账号 + 车辆 | 进程内存 + `@State` | KeySharingDraftStore | 当前进程，合成夹具单验重启 | 成功、退出或换账号清除 |
| 模拟车云记录 | 合成账号 | 测试文件夹具 | KeySharingMockStore | 测试期 | 最小记录，真实网关接入后移除 |
| 页面展示状态 | 页面 | `@State` | 各页面 | 页面级 | 加载、错误、确认中 |
| 修订号 | 应用 | AppStorage | KeySharingRepository | 进程级 | 创建/接受/撤销后递增，页面订阅刷新 |

## 6. 服务层接口定义

| 方法 | 参数 | 返回 | 异步 | 说明 |
|---|---|---|---|---|
| `KeySharingRepository.queryOwnerKey(accountScope: string)` | accountScope | `Promise<OwnerKey \| null>` | 是 | 查当前账号车主钥匙 |
| `KeySharingRepository.queryQuota(vehicleId: string, accountScope: string)` | vehicleId, accountScope | `Promise<ShareQuota>` | 是 | 查配额 |
| `KeySharingRepository.queryGranteePermission(vehicleId: string, granteeId: string)` | vehicleId, granteeId | `Promise<GranteePermission>` | 是 | 查对象可用权限 |
| `KeySharingRepository.createShare(draft: ShareDraft)` | draft | `Promise<KeyShare>` | 是 | 带幂等标识创建 |
| `KeySharingRepository.acceptShare(shareId: string, accountScope: string)` | shareId, accountScope | `Promise<KeyShare>` | 是 | 接受分享 |
| `KeySharingRepository.revokeShare(shareId: string, accountScope: string)` | shareId, accountScope | `Promise<KeyShare>` | 是 | 撤销分享 |
| `KeySharingRepository.queryShareList(vehicleId: string, accountScope: string)` | vehicleId, accountScope | `Promise<KeyShareListItem[]>` | 是 | 分享列表 |
| `KeySharingRepository.queryPendingShares(accountScope: string)` | accountScope | `Promise<SharedKey[]>` | 是 | 待接受列表 |
| `KeySharingRepository.querySharedKeys(accountScope: string)` | accountScope | `Promise<SharedKey[]>` | 是 | 已接受共享钥匙 |
| `KeySharingRepository.queryShareDetail(shareId: string, accountScope: string)` | shareId, accountScope | `Promise<SharedKey \| null>` | 是 | 分享详情 |
| `KeySharingRepository.queryShareByIdempotencyKey(idempotencyKey: string, accountScope: string)` | idempotencyKey, accountScope | `Promise<KeyShare \| null>` | 是 | 按幂等键查询 |
| `KeySharingDraftStore.load(accountScope: string, vehicleId: string)` | accountScope, vehicleId | `Promise<ShareDraft \| null>` | 是 | 读草稿 |
| `KeySharingDraftStore.save(draft: ShareDraft)` | draft | `Promise<void>` | 是 | 存草稿 |
| `KeySharingDraftStore.clear(accountScope: string, vehicleId: string)` | accountScope, vehicleId | `Promise<void>` | 是 | 清草稿 |
| `KeySharingMockStore.loadRecords(accountScope: string)` | accountScope | `Promise<KeyShareRecord[]>` | 是 | 读测试替身记录 |
| `KeySharingMockStore.saveRecords(accountScope: string, records: KeyShareRecord[])` | accountScope, records | `Promise<void>` | 是 | 写测试替身记录 |
| `KeySharingMockStore.clear(accountScope: string)` | accountScope | `Promise<void>` | 是 | 清测试替身 |
| `AccountService.getAccountScopeId()` | 无 | `string` | 否 | 当前账号作用域 |

## 7. 路由/导航设计

```mermaid
flowchart LR
    A["CardPackPage"] --> B["KeySharingSetupPage"]
    A --> C["KeySharingManagePage"]
    A --> D["KeySharingAcceptPage"]
    D --> E["SharedKeyDetailPage"]
```

| 页面 | NavDestination / 路由名 | 参数 | 说明 |
|---|---|---|---|
| CardPackPage | `CardPackPage` | 无 | 车主钥匙卡与待接受入口 |
| KeySharingSetupPage | `KeySharingSetupPage` | vehicleId | 分享设置 |
| KeySharingManagePage | `KeySharingManagePage` | vehicleId | 分享管理 |
| KeySharingAcceptPage | `KeySharingAcceptPage` | shareId | 接受页 |
| SharedKeyDetailPage | `SharedKeyDetailPage` | shareId | 共享钥匙详情 |


## 8. spec 功能映射表

逐条按 [验收清单](../acceptance.yaml) 与上游 [施工规格](../spec/spec.md) 对照。模拟车云入口只装配到测试，供权威回读和可重复测试。

| spec 编号 | 功能名称 | 优先级 | 实现模块 | 实现层级 | 关键文件 |
|---|---|---|---|---|---|
| AC-1 | 三项选齐后发出，对方收到待接受的钥匙 | P0 | WalletMain | presentation | KeySharingSetupInteraction.doOperator、KeySharingRepository.createShare、KeySharingManagePage |
| AC-2 | 对方接受后钥匙可用，权限与车主所选一致 | P0 | WalletMain | presentation | KeySharingAcceptPage、KeySharingRepository.acceptShare、SharedKeyDetailPage |
| AC-3 | 72 小时未接受自动作废，列表可见，可重新发起 | P0 | WalletMain | presentation | KeySharingRepository.queryShareList、KeySharingManagePage |
| AC-4 | 生效加待接受合计到 5 后不能再发起，能看到原因 | P0 | WalletMain | presentation | KeySharingRepository.queryQuota、KeySharingSetupOperates |
| AC-5 | 对方在线立即失效；离线的 48 小时内收回对方设备上的卡片，期间车辆侧自车云确认受理撤销起就拒绝这把钥匙 | P0 | WalletMain | presentation | KeySharingManagePage、KeySharingRepository.revokeShare |
| AC-6 | 发起途中退出或断网，回来接着办，不会发出第二条 | P0 | WalletMain | data/shared | KeySharingDraftStore.load、KeySharingMockStore、KeySharingRepository.createShare |
| AC-7 | 列表状态与实际一致：待接受、生效、已作废、已到期、撤销中、已撤销 | P0 | WalletMain | presentation | KeySharingRepository.queryShareList、KeySharingManagePage |
| AC-8 | 全程页面与记录不出现对方完整账号或手机号 | P0 | WalletMain | data/shared | KeySharingMask、KeySharingDraftStore、KeySharingEvents |
| AC-9 | 未登录或没有车钥匙的用户看不到分享入口 | P0 | WalletMain | presentation | CardPackPage、OwnerKeyCard |
| AC-10 | 开关关闭后不能发起新分享，已生效的分享不受影响 | P1 | WalletMain | presentation | KeySharingConstants、KeySharingSetupPage、KeySharingManagePage |
| AC-11 | 选家庭成员时全功能可选；换成其他联系人后全功能不再可选，已选全功能要重选；换回家庭成员又可选 | P0 | WalletMain | presentation | KeySharingSetupOperates、KeySharingRepository.queryGranteePermission |
| AC-12 | 新增契约不改既有字段，未知权限与状态值按契约错误处理 | P1 | WalletMain | data/shared | KeySharingRepository 端云响应解码 |
| AC-13 | 不新增或修改车云错误码 | P1 | WalletMain | data/shared | KeySharingRepository 端云错误映射 |
| AC-14 | 配额、列表与待接受只在页面进入时查询一次，不轮询 | P1 | WalletMain | data/shared | CardPackPage、KeySharingManagePage、KeySharingRepository.queryQuota/queryShareList/queryPendingShares |
| AC-15 | 进入设置页只查询一次配额与权限，不轮询 | P1 | WalletMain | presentation | KeySharingSetupOperates、KeySharingRepository.queryGranteePermission |
| AC-16 | 新增资源体积可量化，不新增图片与 SDK | P1 | WalletMain | resources | WalletMain 字符串、色值和构建差异 |
| AC-17 | 清除数据后仍可进入分享设置，是否允许提交由在途状态决定 | P1 | WalletMain | data/shared | KeySharingDraftStore.load、KeySharingMockStore |
| AC-18 | 创建、接受与撤销重复触发不产生第二次副作用 | P1 | WalletMain | data/shared | KeySharingRepository.acceptShare/revokeShare |
| AC-19 | 发出按钮重复触发不产生第二条分享 | P1 | WalletMain | presentation | KeySharingSetupOperates、KeySharingRepository.createShare |
| AC-20 | 页面、日志、事件与草稿展示均排除完整账号与手机号 | P0 | WalletMain | data/shared | KeySharingMask、KeySharingDraftStore、KeySharingEvents |
| AC-21 | 车主钥匙卡不显示完整账号，未登录或无钥匙不显示 | P0 | WalletMain | presentation | OwnerKeyCard、CardPackPage |
| AC-22 | 草稿只留续办必需字段，按账号隔离并在退出登录与成功后清除 | P0 | WalletMain | data/shared | KeySharingDraftStore.save/clear、KeySharingMockStore.clear |
| AC-23 | 事件参数不带车牌、账号与位置 | P0 | WalletMain | data/shared | KeySharingEvents 上报字段白名单 |
| AC-24 | 失败时有可定位的本地记录，定位信息随事件描述带 | P1 | WalletMain | data/shared | KeySharingRepository 异常出口与 Logger |
| AC-25 | 四类事件按流程与结果落点，同点位同次尝试只报一次 | P0 | WalletMain | data/shared | KeySharingEvents 结算出口 |
| AC-26 | 事件字段含义与取值来源符合项目协议 | P1 | WalletMain | data/shared | KeySharingEvents、KeySharingChartCodes |
| AC-27 | 新增事件与内码唯一登记，不改既有含义 | P1 | WalletMain | data/shared | KeySharingChartCodes |
| AC-28 | 图标复用系统 SymbolGlyph，不新引入图片 | P1 | WalletMain | resources | WalletMain 页面与组件的 SymbolGlyph |
| AC-29 | 新增文案按中文原文建条目，中英文齐备 | P1 | WalletMain | resources | WalletMain 本地化字符串资源 |
| AC-30 | 新增文案形成待翻译字符串清单并跟踪回稿 | P1 | WalletMain | resources | WalletMain 翻译清单 |
| AC-31 | 设置页方向性参数与文本对齐在 RTL 下正确镜像 | P1 | WalletMain | presentation | KeySharingSetupPage |
| AC-32 | 管理页方向性参数与文本对齐在 RTL 下正确镜像 | P1 | WalletMain | presentation | KeySharingManagePage |
| AC-33 | 接受页方向性参数与文本对齐在 RTL 下正确镜像，深色与大字体可读 | P1 | WalletMain | presentation | KeySharingAcceptPage |
| AC-34 | 车主卡与待接受卡方向性参数在 RTL 下正确镜像 | P1 | WalletMain | presentation | OwnerKeyCard、PendingShareCard |
| AC-35 | 共享钥匙详情在 RTL、深色与大字体下可读可点 | P1 | WalletMain | presentation | SharedKeyDetailPage |
| BD-1 | 分别注入创建响应丢失、车厂预签发明确拒绝，核同键唯一与失败回滚 | P0 | WalletMain | data/shared | KeySharingRepository.createShare / KeySharingDraftStore |
| BD-2 | 接受时凭据下发失败保持待接受可重试 | P1 | WalletMain | data/shared | KeySharingRepository.acceptShare |
| BD-3 | 配额满时不发创建请求 | P1 | WalletMain | presentation | KeySharingSetupInteraction / KeySharingRepository.queryQuota |
| BD-4 | 撤销时对方离线显示撤销中 | P1 | WalletMain | presentation | KeySharingRepository.revokeShare / KeySharingManagePage |

## 宿主扩展（可选）

### 工程能力与施工接点

| 能力 | 现有代码与本单接点 |
|---|---|
| 页面导航 | `05-SystemBase/CommFunc/src/main/ets/shared/navigation/NavPathContext.ets` 管导航栈，WalletMain 导出四个页面 builder，由 `01-Product/Phone/src/main/ets/pages/index.ets` 的 `navDestinationMap` 接入。 |
| 登录、切换与退出 | `04-BusinessBase/AccountManager/src/main/ets/domain/service/AccountService.ets` 提供登录态和资料；WalletMain 的 `presentation/pages/MineTabPage.ets` 已有确认退出和调用 `logout` 的路径。主动退出清旧作用域再更新登录页面；切号、清数据重载同样禁用旧会话写入。生产稳定作用域通过账号平台确认，测试注入作用域，禁止从昵称或掩码推导。 |
| 隐私 | CommFunc `shared/utils/MaskUtil.ets` 只生成展示值。短账号（长度 ≤4）和短手机号（长度 ≤7）可能原样返回，`KeySharingMask` 先拦短值。列表使用车云 `granteeMasked`，协议调用用有权发送的 `granteeId`，日志或 Chart 使用固定安全说明。 |
| 观测 | CommFunc `shared/log/Logger.ets` 与 `shared/ha/WalletHAManager.ets`。前者承担定位，后者的 `chartBuilder` 承担统计。 `WalletHAEventID.ets` 只登记模板，新增流程编码由 `KeySharingChartCodes.ets` 承担。 |
| 组件、开关与资源 | 共享色和通用容器复用 CommUI。新增开关按 `WalletMain/src/main/ets/shared/constant/HomeConstants.ets` 的 `SHOW_LOCAL_CARD_SECTION` 先例实现。钱包文本资源进入 `WalletMain/src/main/resources/` 的 base 和 en_US。 |
| 联系人、草稿与权威回读 | 真实联系人、稳定生产标识与受保护存储均缺现成接入，车云六接口也没有同键恢复或按账号查未决的承诺。测试装配承担合成联系人、草稿和查证；生产留进程内，首次进入、成功后再次发起、清数据或草稿损坏时都以是否能证明无在途作为写入门槛。 |

WalletMain 复用已装的页面交互能力与原导航、日志和统计依赖，不更新 HAR 或 SDK。四个页面以 WalletMain builder 接入 Phone，账号平台继续拥有登录状态和生产稳定作用域。演示开关从 WalletMain 读取，旧构建缺配置时关闭新增分享。发布前比对构建依赖清单、资源字节与包体差异，单独核本地翻译文案未影响车云决定的权限。

### 设计模式 · 设置页交互

设置页的页面组件只调交互封装的同一个 `doOperator` 实例。动作表和动作枚举同文件，处理选人完成、加载权限、选择或确认、提交及结果。上下文保留当前对象、权限快照和同一提交键。

| 模式角色 | 施工实体 | 承担职责 |
|---|---|---|
| 动作枚举 | `KeySharingSetupAction`，位于 `KeySharingSetupOperates.ets` | 声明初始化、选人、选档、选期限、确认与回读动作。 |
| 动作表 | `KeySharingSetupOperates.resolveNextAction` | 将草稿恢复和查询结果分到继续、等待用户或明确失败，提交中的重复动作停机。 |
| 交互封装 | `KeySharingSetupInteraction.doOperator` | 依[设置页模式](../../../../../demo/doc/extensions/devops/knowledge/design-patterns/page-interaction.md)使用工程已有的 `PageInteractionBuilderV3` 及上下文入口，把操作送入同一个实例。 |
| 上下文 | `KeySharingSetupContext` | 保留对象、当前权限响应作用域、选择与在途状态；`clearPermission` 在换对象后撤掉旧权限快照。 |
| 页面组件 | `KeySharingSetupPage` | 绑定用户动作并呈现表单、受限或确认中。验收从 [use-cases](../use-cases.yaml) 的用户动作进入。 |

发起链路及管理页保持直接分支，依据见 [施工规格的模式判断](../spec/spec.md#设计模式验收)。

接受页的单一提交交给仓储，确认失败后保持待接受，回执丢失时先显示确认中并回读同一分享；无需页内动作表。撤销由仓储按一个回执分出已撤销和撤销中，车辆侧拒绝由外部协作负责；无需在钱包内另建车端状态机。对照 use-cases 分别校验直接分支和设置页交互的跳转、停机和结果恢复。

选人成功才查权限。每次换对象清旧权限，忽略前一个对象迟到的返回。需要用户选档、期限或确认时，动作返回空并停机。确认动作到达才提交。提交成功进入管理页，明确失败保留表单。BD-1 分两次注入。第一次让模拟车云建立待接受关系后丢失响应，保持原键和参数，核确认中与同键恢复后只有一条。第二次让模拟车厂预签发明确拒绝，核车主看到失败、收件人无新邀请及关系回滚后无可见或半生效记录。主链路沿仓储返回结果推进。

### 草稿与在途恢复

| 读出结果 | 可继续的动作 | 结果核对和清理 |
|---|---|---|
| 已恢复 | 同账号同车恢复选择。曾发出时只允许原参数同键继续。 | 当前进程用仓储同键重试；合成重启走同键夹具。 |
| 空草稿 | 已知未提交或权威证据已确认无在途，可以从空表单开始。 | 生产重启且无法排除已提交时，先按有权查询核对。原键与可用的权威查询都缺时停止重发。 |
| 作用域不符 | 仅加载新账号列表。 | 清旧草稿、模拟索引、在途和页面快照，不复用旧账号键。 |
| 夹具无法读取 | 停止重放并显示确认中。 | 清损坏的合成副本；测试用权威回读确认，无法确认时停止补发。 |
| 生产持久化未接入 | 同进程保留允许的草稿。 | 进程重启后真实恢复功能保持受限。安全、账号平台和车云分别确认保护、隔离身份和确认通道后再启用。 |

### 埋点

只接受已登记的固定分类。未取得登记编号和内外码映射时保存候选，接线前由观测负责人确认。观测失败不改变分享状态。本地诊断走 `Logger`，事件走 `WalletHAManager`，只带车型分类、固定阶段和结果码。内部定位信息留本地，业务账号、手机号、车牌和位置排除在事件采集前。

| 统计点 | 实际结果 | 责任方法 | 本端获知与描述来源 | 事件 ID 与候选内码 | 结果分类 | 外码来源 |
|---|---|---|---|---|---|---|
| 分享流程 / 提交创建 | 成功 | KeySharingRepository.createShare / queryShareByIdempotencyKey | 创建响应 pending 或车云权威同键查询已建立 | `Wallet_COMMON/001/001` · `0101010000` | STEP_SUCCESS | 无 |
| 分享流程 / 提交创建 | 提交后被车云拒绝，原因为满额 | KeySharingRepository.createShare | 创建响应明确返回满额。本地预检满额在发出前提示，无创建尝试 | `Wallet_COMMON/001/001` · `0101010001` | STEP_ERROR_BY_ERROR | 创建响应的满额错误码 |
| 分享流程 / 提交创建 | 网络中断或超时 | KeySharingRepository.createShare | 传输失败仅能确认通信异常，保留同键继续查证 | 无 Chart 事件 | 过程诊断，不结算创建终态 | 无 |
| 分享流程 / 提交创建 | 车云明确拒绝或参数不合法 | KeySharingRepository.createShare | 当前请求收到明确业务拒绝或服务端参数错误 | `Wallet_COMMON/001/001` · `0101010002` | STEP_ERROR_BY_ERROR | 创建响应错误码 |
| 接受流程 / 添加到钱包 | 成功 | KeySharingRepository.acceptShare | 车云返回 active / issued | `Wallet_COMMON/001/002` · `0101020000` | STEP_SUCCESS | 无 |
| 接受流程 / 添加到钱包 | 凭据下发失败 | KeySharingRepository.acceptShare | 车云返回 pending / failed | `Wallet_COMMON/001/002` · `0101020001` | STEP_ERROR_BY_ERROR | 无，凭据状态由正常响应返回 |
| 接受流程 / 添加到钱包 | 网络中断或超时 | KeySharingRepository.acceptShare | 传输异常时结果未知，恢复后用同分享读取或重试 | 无 Chart 事件 | 过程诊断，不结算接受终态 | 无 |
| 接受流程 / 添加到钱包 | 分享已失效 | KeySharingRepository.acceptShare | 当前尝试取得分享失效的明确拒绝 | `Wallet_COMMON/001/002` · `0101020002` | STEP_ERROR_BY_ERROR | 接受响应的失效错误码 |
| 接受流程 / 添加到钱包 | 车云其他明确拒绝 | KeySharingRepository.acceptShare | 接受响应明确拒绝，固定映射说明指向失败步骤，随后用回读结果更新页面 | `Wallet_COMMON/001/002` · `0101020003` | STEP_ERROR_BY_ERROR | 接受失败响应中的真实错误码 |
| 管理流程 / 撤销 | 在线已撤销 | KeySharingRepository.revokeShare | 车云撤销响应返回 revoked | `Wallet_COMMON/001/003` · `0101030000` | STEP_SUCCESS | 无 |
| 管理流程 / 撤销 | 离线撤销中 | KeySharingRepository.revokeShare | 车云撤销响应返回 revoking；有效宽限来自该响应 | `Wallet_COMMON/001/003` · `0101030003` | STEP_SUCCESS | 无 |
| 管理流程 / 撤销 | 网络中断或超时 | KeySharingRepository.revokeShare | 仅确定通信异常，等待同分享回读确认 | 无 Chart 事件 | 过程诊断，不结算撤销终态 | 无 |
| 管理流程 / 撤销 | 车云拒绝 | KeySharingRepository.revokeShare | 收到明确业务拒绝，原状态仍由车云维护 | `Wallet_COMMON/001/003` · `0101030001` | STEP_ERROR_BY_ERROR | 撤销响应错误码 |
| 分享流程 / 列表回读 | 已作废 | KeySharingRepository.queryShareList | 权威列表首次返回 voided | `Wallet_COMMON/001/004` · `0101040000` | STEP_SUCCESS | 无 |
| 分享流程 / 列表回读 | 已到期 | KeySharingRepository.queryShareList | 权威列表首次返回 expired | `Wallet_COMMON/001/004` · `0101040003` | STEP_SUCCESS | 无 |
| 分享流程 / 列表回读 | 已撤销 | KeySharingRepository.queryShareList | 权威列表首次返回 revoked | `Wallet_COMMON/001/004` · `0101040004` | STEP_SUCCESS | 无 |
| 分享流程 / 列表回读 | 仍生效 | KeySharingRepository.queryShareList | 权威列表返回 active；保留观察记录，不当作失效 | 无 Chart 事件 | 不结算失效 | 无 |
| 分享流程 / 列表回读 | 离线或未观察 | KeySharingRepository.queryShareList | 网络不可达或未返回目标条目，当前没有权威新观察 | 无 Chart 事件 | 不计零、不计失败、不结算失效 | 无 |

号码从未用父范围取候选。编码前由观测负责人核 `KeySharingChartCodes` 及共享登记冲突。实施用 `chartBuilder(模板, 流程, 步骤)` 提交标准字段，Chart 的事件参数识别值为「流程号_步骤号」。经 `setWalletEventDesc` 传固定说明与安全字段，设置内码、分类和实际取得且格式合规的外码后 `report()`。Chart 属统计事件，报告失败只写本地定位。传输故障或未观察本次只写必要的 Logger。现有 `logErrorAndReport` 会同时发 VOC，本处用独立 `Logger.error` 避免重复。车型分类由响应或合成种子的明确字段提供，缺失记「未知」；`setChannel`、`setSource` 等扩展字段待项目方给出取值协议。

创建、接受、撤销各由当前尝试持有者把结算交给 `KeySharingEvents`。同键晚到、回读和重试仅更新同一未结案件，重复回调不再上报。明确失败后主动再发才是新尝试。发起前无实际提交的浏览与禁用按钮不计尝试。按权威结果发生日落窗口；只有客户端观察的结果同时保留观察日期，数据方归并迟到和跨日。失效按车云关系与终止结果去重，未观察的终态交车云结算；列表未返回时不得作零。账户、车牌、位置及业务标识均不上传，去重键仅限本地本次尝试。

产品目标按上游用户级口径另算。数据方基于车云的权威关系状态、去重身份与窗口算分子和分母；端侧事件只反映过程和失败构成。

| 业务结果来源 | 仓储接收与记录时机 | 契约中的结算入口 |
|---|---|---|
| 发出响应或权威同键回读 | 先以仓储正在处理的本次操作标识归并确认，明确受理或拒绝后结算。宿主超时仅写安全诊断 | KeySharingEvents.settleCreate |
| 接受回执或同分享权威状态 | 以当前被分享人作用域核分享，确认凭据已发、明确未发或明确失效后结算 | KeySharingEvents.settleAccept |
| 撤销回执或同分享权威状态 | 只按车云的已撤销、撤销中或明确拒绝结算，车辆证据不混入钱包受理结果 | KeySharingEvents.settleRevoke |
| 列表首次确认同一关系的终态 | 权威结果进入状态归一化后按关系和终态归并。列表缺少目标行时不造结果 | KeySharingEvents.observeExpiry |

以上方法消费 ConfirmedShareOutcome。验收对照接口回执、原始 Chart、操作次数和页面结果四者。连续注入提交明确拒绝、再次主动发出、网络中断、跨日回读和迟到回复，核明确拒绝属上一次尝试，同键未决操作只结算一次。车辆即时拒绝以车辆侧联调实测及对应记录验收。

| 验证组 | 依次注入并断言 |
|---|---|
| 创建 | 本地满额挡住调用且不算尝试；提交后车云满额、预签发拒绝分别取得各自明确结果和实际错误码；两侧无新关系。超时且车云已建立时只记诊断，保留同原键与参数，权威确认出现一条后仅结算一次。 |
| 接受 | `active/issued` 进入卡包，`pending/failed` 留待接受且允许新尝试；明确失效移除入口。通信异常先确认中，权威查到生效或已终止后再结算，不把后者回写成待接受。 |
| 撤销 | 在线 `revoked`、离线 `revoking` 分别结算受理状态，宽限取响应。车云拒绝用实际外码。通信异常回读已撤销或撤销中时去掉再次撤销入口，重复响应不再结算。 |
| 列表回读 | 同分享分别构造 `voided`、`expired`、`revoked` 验各候选号与首次观察；同一终态重复回读仍为一次。`active`、目标不在列表及离线三种均无失效事件；车辆拒绝和设备收卡各由车厂联调。 |

### 规约落实与工程验证

- 兼容测试从 KeySharingRepository 的 queryQuota、queryGranteePermission、createShare、acceptShare、revokeShare 与 queryShareList 进入，覆盖未知枚举、合法可空值、附加字段和旧错误码。交互层只接安全结果，现有错误码调用侧不增加映射编号（COMPAT-01、COMPAT-02）。
- KeySharingDraftStore 的读取、作用域不符与成功清理分别验，切换账号时同时检查 KeySharingMockStore 和页面快照。测试真实草稿只在当前进程、合成替身可受控跨重启；可用回读缺失时停止重发（SEC-01、ENV-01、ENV-02）。
- 在 KeySharingEvents 的四个入口查每个结果的时机、源字段、内码、真实外码、计数和结果归并；Logger 单独验失败定位，不再从同一个统计点发 VOC。取号前核 KeySharingChartCodes 和现有模板已有记录，数据方按批准的权威分母单独结算产品指标（OBS-02、OBS-03、OBS-05、OBS-06、OBS-07）。

- 兼容与防重由仓储方法承担。解析未知状态或权限保留内码用于诊断，用户看可理解提示，不用本地枚举假定兼容外部值。
- 性能只在进页、必要对象变化或显式重试时查询。无轮询。依业务变化更新内存草稿。包体以实际构建差异验证。
- 页面用 `NavDestination`、模块 builder 导出、Phone 的 `navDestinationMap` 及 `NavPathContext`。共享色值从 CommUI 取，文案从 WalletMain 资源取，方向用逻辑方向参数。验证阿语镜像、深色、大字、短长文案和只用 SymbolGlyph 的图标。
- 验证两个合成账号仓储隔离、应用被杀合成续办、清数据、新旧账号分别可见和重试不多建。真机单账号种子走发起或接受链路。实际跨设备、凭据及撤销车辆拒绝由外部联调确认。
- 在设置页统计进页配额查询、对象变化权限查询和明确重试次数。管理页与卡包只在进入、回到前台或明确重试等本节约定触点查询，草稿只在完成选择、提交或清理时更新。切号时让原请求晚到，核仓储仍按原操作结算且旧响应不创建草稿、不改新账号页面。
- 在 WalletMain 新增文案时同步交付 CU 的 `plan/translation-list.md`，逐条写资源键、中文、英文和回稿状态。测试前核对新旧键、base/en_US 条数与 UTF-8 字节，构建后记录实际打包差异。系统符号不满足时先查已归档资源，再记录新增图标的依据。
