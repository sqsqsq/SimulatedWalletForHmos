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

### 设计模式 · 设置页交互

设置页的页面组件只调交互封装的同一个 `doOperator` 实例。动作表和动作枚举同文件，处理选人完成、加载权限、选择或确认、提交及结果。上下文保留当前对象、权限快照和同一提交键。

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
| 分享流程 / 提交创建 | 配额拒绝 | KeySharingSetupOperates.resolveNextAction / KeySharingRepository.createShare | 用户实际确认时的配额预检或服务端满额 | `Wallet_COMMON/001/001` · `0101010001` | STEP_ERROR_BY_ERROR | 车云返回码，单纯本地预检无 |
| 分享流程 / 提交创建 | 网络中断或超时 | KeySharingRepository.createShare | 传输失败仅能确认通信异常，保留同键继续查证 | 无 Chart 事件 | 过程诊断，不结算创建终态 | 无 |
| 分享流程 / 提交创建 | 车云明确拒绝或参数不合法 | KeySharingRepository.createShare | 当前请求收到明确业务拒绝或服务端参数错误 | `Wallet_COMMON/001/001` · `0101010002` | STEP_ERROR_BY_ERROR | 创建响应错误码 |
| 接受流程 / 添加到钱包 | 成功 | KeySharingRepository.acceptShare | 车云返回 active / issued | `Wallet_COMMON/001/002` · `0101020000` | STEP_SUCCESS | 无 |
| 接受流程 / 添加到钱包 | 凭据下发失败 | KeySharingRepository.acceptShare | 车云返回 pending / failed | `Wallet_COMMON/001/002` · `0101020001` | STEP_ERROR_BY_ERROR | 接受响应有则带 |
| 接受流程 / 添加到钱包 | 网络中断或超时 | KeySharingRepository.acceptShare | 传输异常时结果未知，恢复后用同分享读取或重试 | 无 Chart 事件 | 过程诊断，不结算接受终态 | 无 |
| 接受流程 / 添加到钱包 | 分享已失效 | KeySharingRepository.acceptShare | 当前尝试取得分享失效的明确拒绝 | `Wallet_COMMON/001/002` · `0101020002` | STEP_ERROR_BY_ERROR | 接受响应的失效错误码 |
| 管理流程 / 撤销 | 在线已撤销 | KeySharingRepository.revokeShare | 车云撤销响应返回 revoked | `Wallet_COMMON/001/003` · `0101030000` | STEP_SUCCESS | 无 |
| 管理流程 / 撤销 | 离线撤销中 | KeySharingRepository.revokeShare | 车云撤销响应返回 revoking；有效宽限来自该响应 | `Wallet_COMMON/001/003` · `0101030003` | STEP_SUCCESS | 无 |
| 管理流程 / 撤销 | 网络中断或超时 | KeySharingRepository.revokeShare | 仅确定通信异常，等待同分享回读确认 | 无 Chart 事件 | 过程诊断，不结算撤销终态 | 无 |
| 管理流程 / 撤销 | 车云拒绝 | KeySharingRepository.revokeShare | 收到明确业务拒绝，原状态仍由车云维护 | `Wallet_COMMON/001/003` · `0101030001` | STEP_ERROR_BY_ERROR | 撤销响应错误码 |
| 分享流程 / 列表回读 | 已作废 | KeySharingRepository.queryShareList | 权威列表首次返回 voided | `Wallet_COMMON/001/004` · `0101040000` | STEP_SUCCESS | 无 |
| 分享流程 / 列表回读 | 已到期 | KeySharingRepository.queryShareList | 权威列表首次返回 expired | `Wallet_COMMON/001/004` · `0101040003` | STEP_SUCCESS | 无 |
| 分享流程 / 列表回读 | 已撤销 | KeySharingRepository.queryShareList | 权威列表首次返回 revoked | `Wallet_COMMON/001/004` · `0101040004` | STEP_SUCCESS | 无 |
| 分享流程 / 列表回读 | 仍生效 | KeySharingRepository.queryShareList | 权威列表返回 active；保留观察记录，不当作失效 | 无 Chart 事件 | 不结算失效 | 无 |
| 分享流程 / 列表回读 | 离线或未观察 | KeySharingRepository.queryShareList | 网络不可达或未返回目标条目，当前没有权威新观察 | 无 Chart 事件 | 不计零、不计失败、不结算失效 | 无 |

号码按当前仓仅有 Wallet_COMMON 模板、尚无车钥匙注册的事实，从未用父范围分别取号。上表是候选，编码前由观测负责人核登记文件 `KeySharingChartCodes` 和独立流程的号码冲突。上报走 Chart，运输故障或未观察只走必要的本地 Logger，不另发同事实 VOC。

创建、接受、撤销各由当前尝试持有者把结算交给 `KeySharingEvents`。同键晚到、回读和重试仅更新同一未结案件，重复回调不再上报。明确失败后主动再发才是新尝试。发起前无实际提交的浏览与禁用按钮不计尝试。按权威结果发生日落窗口；只有客户端观察的结果同时保留观察日期，数据方归并迟到和跨日。失效按车云关系与终止结果去重，未观察的终态交车云结算；列表未返回时不得作零。账户、车牌、位置及业务标识均不上传，去重键仅限本地本次尝试。

产品目标按上游用户级口径另算。数据方基于车云的权威关系状态、去重身份与窗口算分子和分母；端侧事件只反映过程和失败构成。

### 规约落实与工程验证

- 兼容与防重由仓储方法承担。解析未知状态或权限保留内码用于诊断，用户看可理解提示，不用本地枚举假定兼容外部值。
- 性能只在进页、必要对象变化或显式重试时查询。无轮询。依业务变化更新内存草稿。包体以实际构建差异验证。
- 页面用 `NavDestination`、模块 builder 导出、Phone 的 `navDestinationMap` 及 `NavPathContext`。共享色值从 CommUI 取，文案从 WalletMain 资源取，方向用逻辑方向参数。验证阿语镜像、深色、大字、短长文案和只用 SymbolGlyph 的图标。
- 验证两个合成账号仓储隔离、应用被杀合成续办、清数据、新旧账号分别可见和重试不多建。真机单账号种子走发起或接受链路。实际跨设备、凭据及撤销车辆拒绝由外部联调确认。
