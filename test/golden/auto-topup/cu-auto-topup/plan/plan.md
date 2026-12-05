# 交通卡自动充值 · 钱包端 CU 实现计划

> [CU 规格](../spec/spec.md) · [续更 Story](../../update/AR/story.md) · [五个端云契约及写集](../../update/blueprint/component-blueprint.yaml)。新增资产、路径和方法为拟议施工方案。

## Scope 声明与继承

```yaml
inherited_from_prd: true
in_scope_modules: [WalletMain, Phone]
out_of_scope_modules: [AccountManager, CommUI, CommFunc]
rationale: 业务留在 WalletMain，Phone 仅负责宿主导航登记。
expansions_with_user_approval: []
```

## 工程事实、施工契约与验收

| 源事实和适用知识 | 落点和职责 | 验证 |
|---|---|---|
| [Phone 的 Navigation](../../../../../demo/01-Product/Phone/src/main/ets/pages/index.ets)和[现有卡包](../../../../../demo/02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets) | WalletMain 的 `presentation/pages` 增加交通卡详情、签约、管理三个 builder。通过模块 `index.ets` 导出，Phone 的 `navDestinationMap` 登记，`NavPathContext` 复用原栈。存量卡包未提供真实交通卡时只用演示入口传入样卡 | 编译查导出及目的地映射。分别核从本卡详情到签约、管理和实名回跳。业务模块没有反向依赖 Phone |
| [AddCardEntryPage 示例](../../../../../demo/02-Feature/WalletMain/src/main/ets/presentation/pages/AddCardEntryPage.ets)，[页面交互模式](../../../../../demo/doc/extensions/devops/knowledge/design-patterns/page-interaction.md) | 页面收集两档和协议，呈现服务层的操作状态。WalletMain 的服务层负责云侧资格、状态和结果判断，`data/repository/AutoTopupRepository.ets` 适配五个端云请求。页面文案放 WalletMain 资源，使用已有共享主题色与组件 | 读屏可读选中与待确认状态，深色和长文案可读，资格不满足和等待回执期间不会重复提交。支付界面由原支付部件控制 |
| [HomeConstants 开关](../../../../../demo/02-Feature/WalletMain/src/main/ets/shared/constant/HomeConstants.ets)，[AccountService](../../../../../demo/04-BusinessBase/AccountManager/src/main/ets/domain/service/AccountService.ets)，[MineTabPage 登出](../../../../../demo/02-Feature/WalletMain/src/main/ets/presentation/pages/MineTabPage.ets) | 演示开关用 WalletMain 常量，生产由运营下发。两档、单日上限和协议由策略接口读取，端侧统一分单位。实名与真实隔离账号现为接入依赖。登出调用 `AutoTopupService.clearSession()` | 查缺配与关闭时仍保留存量，变策略即更新档位和协议。实机核实名及真实账号切换。用逾期响应检验登出后无旧值回灌 |
| [工程能力](../../../../../demo/doc/extensions/devops/knowledge/facts/engineering-capabilities.md)及[隐私规约](../../../../../demo/doc/extensions/devops/knowledge/constraints/security-privacy.md) | `AutoTopupService` 按账号和卡维护会话内状态副本及草稿，协议号只随本次建约透传。业务侧按卡号规则实现展示掩码，公共 `MaskUtil.maskAccount` 是账号展示函数且短值原样返回。脱敏串不做身份输入。无受保护持久化封装时使用现有内存能力 | 覆盖多卡、登出、重进程和损坏副本。模拟两个账号同卡标识和延迟回调。抓短号、假协议号等标记验证界面与日志、Chart 不泄漏 |
| [统计实现](../../../../../demo/05-SystemBase/CommFunc/src/main/ets/shared/ha/WalletHAManager.ets)与[埋点知识下篇](../../../../../demo/doc/extensions/devops/knowledge/facts/event-tracking.md) | WalletMain 的 `shared/constant/AutoTopupChartCodes.ets` 登记候选号。服务层按下表每次尝试结算一个 Chart，必要本地日志直接调 Logger | 原始事件逐结果检查身份、内码、描述、分类、外码及数量。重复回调不多报，主动再试新增一条，无额外 VOC |

## 应用模块、目录与页面组件

| 拟改路径（WalletMain/src/main 下） | 接入以及页面结构 |
|---|---|
| `ets/presentation/pages/CardPackPage.ets` 与 `TransitCardDetailPage.ets` | 卡包把卡标识传入详情，详情 → 卡片状态与余额 → 自动充值状态和可用动作。重查入口调用状态查询 |
| `ets/presentation/pages/AutoTopupSignupPage.ets` | 策略说明 → 门限和面额单选 → 协议勾选 → 主按钮。页面按处理中、失败、待确认更新提交能力，操作进入同一交互实例 |
| `ets/presentation/pages/AutoTopupManagePage.ets` | 状态和档位 → 停用横幅及重签 → 最近订单 → 改档和关闭。停用与空记录各有明确反馈 |
| `ets/presentation/pages/AutoTopupSignupPage.ets` 的页内交互实现 | 动作枚举与表、既有编排 SDK 的 PageInteractionBuilderV3 的适配、当前账号和卡与可续办的两档 |
| `ets/domain/service/AutoTopupService.ets` 与 `ets/data/repository/AutoTopupRepository.ets` | 服务组合签约与管理的业务动作，仓储连接五个卡云请求。支付另接 `AutoTopupPaymentVerifier.ets`，授权响应只在内存透传 |
| `ets/index.ets`、Phone 的 `src/main/ets/pages/index.ets` | 在已有 `Navigation` 中由页面名选择 WalletMain 导出的 destination builder。现有编排 SDK、CommUI、CommFunc、账号与导航依赖可复用；新增页面是 App 内路由。图标用系统符号或既有资源，五张交互稿只随设计文档分发 |

## 服务方法与数据契约

| 拟议方法签名 | 输出及边界 |
|---|---|
| `AutoTopupService.getPolicy(accountId: string, cardId: string): Promise<AutoTopupPolicy>` | 返回可判定策略或读失败。已知资格、两种档位、限额和协议字段按[蓝图](../../update/blueprint/component-blueprint.yaml) |
| `AutoTopupPaymentVerifier.verify(agreementText: string, agreementNo: string, amountCents: number): Promise<AutoTopupVerifyResult>` | 返回授权凭据、取消或可解释失败；只有当前尝试、当前账号、本卡的授权回调可进入建约 |
| `AutoTopupService.createContract(accountId: string, cardId: string, agreementNo: string, thresholdCents: number, amountCents: number): Promise<AutoTopupContract>` | 分新建、复用已有、明确失败、未确认四种。建约成功含卡云签约身份，未确认可开始状态查询 |
| `AutoTopupService.getStatus(accountId: string, cardId: string): Promise<AutoTopupStatus>` | 按本账号和卡取得未签约、生效、停用或待确认，成功时可含签约号、档位和订单 |
| `AutoTopupService.updateContract(contractNo: string, thresholdCents: number, amountCents: number): Promise<void>` | 签约号与当前卡绑定。明确成功、失败与未知有独立类型，只有明确成功才显示改档完成 |
| `AutoTopupService.cancelContract(contractNo: string): Promise<boolean>` | 确认关闭时回详情，失败留管理，未知查当前状态 |
| `AutoTopupService.clearSession(): void` | 登出清除会话中所有卡片状态与草稿，旧身份回调结束后无法写入下一会话 |

业务作用域由真实隔离账号和卡身份组成，业务原值只进正式请求。档位、限额和订单金额均以整数分流转。签约草稿只保存两档。授权凭据只随本次建约传递。Promise 正常履约仅对应明确成功，拒绝结果按明确业务失败和未确认分别在页面映射，并保留实际收到的外码。修改门限调用应透传当前已确认面额，不能借该调用改变面额。详情、管理和交互同一次进页共享已确认查询结果，仅换卡、明确重查或由一个写动作触发的恢复再读。

### 状态读写和异常恢复

| 输入 | 钱包读写和恢复 |
|---|---|
| 云侧未签约 | 决定是否显示新签入口，然后按策略、账号、支付能力办签约 |
| 云侧生效 | 原入口进管理，回显已确认状态和档位。运营关闭新签时继续管理 |
| 云侧停用 | 原入口进管理，展示停用原因和重签动作。重签重新校验开通条件 |
| 云侧状态未知 | 允许重查。可将当前账号、本卡的上次副本标为陈旧后显示，缺失或损坏则清条目。任何情况下均以云查结果解锁下一步 |

会话草稿只保存两档。一次授权只发一次建约请求。明确失败留在签约页，超时提示待确认并查本卡；确认生效才进管理。改门限或关闭分别处理确认成功、明确失败和未收到回执，状态重查只更新已知当前状态。确认关约后清理本卡生效副本，返回详情，卡云继续处理在途订单。面额重验、失败后协议号使用及单条记录失败原因分别由支付和风控、支付和卡云、卡云确认后开放。

## 宿主扩展（可选）

### 技术与规约落实

| 规约 | 正式施工责任与验证 |
|---|---|
| SEC-01、ENV-01 | `AutoTopupService.clearSession`、`AutoTopupService.getStatus` 负责账号隔离、读失败和损坏恢复。断网清数据及账号切换分别验证，日志和描述不得含业务身份 |
| ENV-02 | `AutoTopupService.createContract` 拒绝重复提交；用相同授权回调两次及服务端双请求验证钱包防重和卡云判重各自成立 |
| UX-01、RES-01、RES-02、DFX-02 | 三个新页面使用共享主题、方向和文本资源。查 RTL、深色和大字。新增文案进入 WalletMain 的 `resources/base/element/string.json` 与 `resources/en_US/element/string.json`，由翻译负责人按资源键跟踪原文、回稿和入库。提供新字符串数、UTF-8 字节与包体差异 |
| DFX-01 | `getPolicy` 与 `getStatus` 由实际进入、重查触发，组件重绘和停留不会发起后台轮询。以 mock 调用计数验证 |
| OBS-02、OBS-03、OBS-05、OBS-06 | 自动充值服务与支付适配器负责逐点采集边界，`AutoTopupChartCodes` 负责编号。AC-12 核次数、分类与敏感字段，牵连新取号由统计负责人审定 |

### 设计模式 · 签约页交互

| 模式角色 | 本案实体与责任 |
|---|---|
| 动作枚举、动作表 | `AutoTopupSignupAction` 与 `AutoTopupSignupOperates` 按进入页、读取策略、去实名、回跳、选档、确认、验证和建约声明动作及去向 |
| 交互封装与上下文 | `AutoTopupSignupInteraction` 复用目标仓页面交互 builder，在用户输入或外部回调未到时停机。 `AutoTopupSignupContext` 只保当前账号和卡、资格快照、两档和本次尝试状态 |
| 页面组件 | `AutoTopupSignupPage` 展示上下文并将按钮动作交给交互实例。未实名、取消、重复点击及无回执分别验。管理动作继续直接分支 |

### 埋点

使用 `Wallet_COMMON / 001`，步骤按表中六个点位的顺序取 001–006，内码与步骤为进登记前的具体候选号。上表服务方法持有各次业务尝试，免密由支付适配器的验证方法持有本次回调，与卡云建约判重分开。所有结果先检查并设置该次结算，再设 Chart 字段及 `report()`。晚到回调不改历史结算。重查进入取状态点位，不补发前一次写事件。只随明确错误带实际外码。模板现有，WalletMain 的本功能新增六个点位；取号前查没有既有同语义点位及未占用编号。签约新建与复用分别统计。跨零点的入窗时间取首次结算时刻。任何上报异常都不改业务返回、缓存或是否可重试。

| 统计点 | 结果 | 责任方法 | 内码 | 分类 | 描述及外码来源 |
|---|---|---|---|---|---|
| 签约流程 / 取策略 | 可签约 | AutoTopupService.getPolicy | 0701010000 | STEP_SUCCESS | 可签约、响应档位组数；无 |
| 签约流程 / 取策略 | 不可签约 | AutoTopupService.getPolicy | 0701010001 | STEP_SUCCESS | 不可签约、响应资格分类；无 |
| 签约流程 / 取策略 | 请求失败 | AutoTopupService.getPolicy | 0701010011 | STEP_ERROR_BY_ERROR | 策略请求失败、失败分支；策略回包错误码 |
| 签约流程 / 免密验证 | 授权 | AutoTopupPaymentVerifier.verify | 0701020000 | STEP_SUCCESS | 授权完成、支付回调分类；无 |
| 签约流程 / 免密验证 | 用户取消 | AutoTopupPaymentVerifier.verify | 0701020010 | STEP_ERROR_BY_USER | 用户取消、支付取消回调；无 |
| 签约流程 / 免密验证 | 验证失败 | AutoTopupPaymentVerifier.verify | 0701020011 | STEP_ERROR_BY_ERROR | 验证失败、支付回调分类；支付回调错误码 |
| 签约流程 / 建约 | 新建 | AutoTopupService.createContract | 0701030000 | STEP_SUCCESS | 新建成功、卡云未复用响应；无 |
| 签约流程 / 建约 | 复用 | AutoTopupService.createContract | 0701030001 | STEP_SUCCESS | 复用签约、卡云复用响应；无 |
| 签约流程 / 建约 | 明确失败 | AutoTopupService.createContract | 0701030011 | STEP_ERROR_BY_ERROR | 建约失败、卡云明确拒绝；卡云回包错误码 |
| 签约流程 / 建约 | 未知 | AutoTopupService.createContract | 0701030012 | STEP_ERROR_BY_ERROR | 建约待确认、调用截至无确定回包；无 |
| 管理流程 / 取状态 | 成功 | AutoTopupService.getStatus | 0701040000 | STEP_SUCCESS | 读取成功、回包状态与记录条数；无 |
| 管理流程 / 取状态 | 失败 | AutoTopupService.getStatus | 0701040011 | STEP_ERROR_BY_ERROR | 读取失败、调用异常分类；卡云回包错误码 |
| 管理流程 / 改档位 | 成功 | AutoTopupService.updateContract | 0701050000 | STEP_SUCCESS | 修改门限成功、卡云成功回包；无 |
| 管理流程 / 改档位 | 明确失败 | AutoTopupService.updateContract | 0701050011 | STEP_ERROR_BY_ERROR | 修改门限失败、卡云明确拒绝；卡云回包错误码 |
| 管理流程 / 改档位 | 未确认 | AutoTopupService.updateContract | 0701050012 | STEP_ERROR_BY_ERROR | 修改门限待确认、调用无确定回包；无 |
| 管理流程 / 解约 | 成功 | AutoTopupService.cancelContract | 0701060000 | STEP_SUCCESS | 解约成功、卡云成功回包；无 |
| 管理流程 / 解约 | 明确失败 | AutoTopupService.cancelContract | 0701060011 | STEP_ERROR_BY_ERROR | 解约失败、卡云明确拒绝；卡云回包错误码 |
| 管理流程 / 解约 | 未确认 | AutoTopupService.cancelContract | 0701060012 | STEP_ERROR_BY_ERROR | 解约待确认、调用无确定回包；无 |

## 推进及签认

1. 先通五个端云接口、导航、策略和签约。编译验主要写集，调用测试验证金钱单位、可空字段、策略值和协议一致。状态四态、未知后的重查，以及授权、取消、失败、重复回调分别验证。
2. 再通管理与清理。独立测试改档、关闭三类回执，验证陈旧副本只用于展示，处理晚到响应、账号更换和多卡隔离。逐项回验 18 个结算结果，检查异常中断未进入的后续步骤不产生事件，上报失败不改业务输出。
3. 联调先核实名与身份，再核支付和卡云。真机记录实名及支付回调，查同卡建约复用、达限及跨日、待写卡补写、连续失败停用和关约后在途订单。同步核运营原始事件与卡云订单。验证环境和硬件范围由实际接入决定。

| 施工验收标识 | 负责实体及注入样本 |
|---|---|
| AC-1、AC-2、AC-11、BD-2 | 签约交互及 `getPolicy`。试未实名回跳、未勾协议、已选和未选档位、金额为 300 元的完整协议响应。 |
| AC-4、AC-5、BD-5、BD-77 | 详情判入口、`getStatus` 读卡云、常量/生产策略。对成功、生效、停用、明确未签、未知各走一遍，分别接关闭、缺配与支付不可用。 |
| AC-3、BD-1 | `verify` 与 `createContract` 注入取消、失败、重复授权和丢回包。停留并保全输入。查得现有关系后进入管理。 |
| AC-6、AC-7、AC-10、BD-3、BD-4 | 管理页和仓储。注入达限、跨日、待补写、连续三次失败、空记录及无单条失败原因。检查时刻字段未接入时不显示推断值。对照卡云订单和 UI，核无端侧重扣，并检查卡号展示与日志。 |
| AC-8、AC-9、BD-6 | `updateContract` 与 `cancelContract` 做成功、失败、回包丢失各分支，核原签约号、更新档位、关闭去向和同卡回读。 |
| AC-12、AC-13 | 逐结果表全部 18 行。检查仓内编号冲突、去重、请求外码、跨日窗口、无 VOC 和上报失败。 |
| AC-14、AC-18 | 资源和三个页面。对照资源键、翻译回稿和新增体积，跑 RTL、深色、大字。 |
| AC-16、AC-17 | `clearSession` 与仓储。清数据后重新进入，注入损坏副本及额外 DTO 字段，核稳定读取和身份隔离。 |

[施工契约](../contracts.yaml)与[验收](../acceptance.yaml)绑定了本案蓝图的写集和验收条目。获准施工后，由 Maison 按真实运行环境生成范围报告和测试记录。业务、视觉和联调负责人分别签认实际实现及证据后方可开放。
