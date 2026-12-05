---
derived_from:
  artifact: component-blueprint@1
  component_id: WalletForHMOS
  blueprint_id: ISSUE-206
  revision: 1
  source_fingerprint: sha256:626a5fb529f0d542e411f4a4725f95b21bec690b67ec5f52cebe1a1a3f363670
  artifact_sha256: sha256:2401833c885a3017b89826ca6b90204def70fbf4df59d57b4ad8434308cad6d6
  change_units:
    - change_unit_id: cu-key-sharing
      binding: bound
      identity_neutral_digest: 39cb00ef9cd56a715ce8e45c1717032a14cae41e71274584e90257afea1192a0
projection: component-blueprint-review@13
---

# 数字车钥匙分享（钱包端）

<a id="design-626c75657072696e743a49535355452d323036"></a>
阅读入口：先阅读方案、旅程、关键流程和交付安排；类型、方法、完整分支与验收全文见同文档的[技术与追溯参考](#reference)。

<a id="summary"></a>
## 1 方案摘要

在钱包里为已拥有的车钥匙增加分享：车主选择对象、权限与有效期发出分享，并在分享管理里查看状态与撤销；被分享人从待接受入口添加到钱包，看到与自己权限一致的共享钥匙卡片。车云是分享关系真源，车厂云签发凭据；本设计在钱包端提供页面、模拟网关、草稿与事件，并把外部未定项登记为缺口。

施工安排见[施工与上线](#delivery)。

<a id="background"></a>
## 2 背景、目标与边界

### 为什么做分享

车主把车钥匙分享给家人或临时借车人，解决实体钥匙不够用、临时用车要送钥匙或藏钥匙的问题。
车主先看到待接受。被分享人打开钱包看到邀请，主动添加并完成凭据下发后才得到共享钥匙。车主可按关系状态管理和收回。


[设计依据](#reader-guide-source-1)

<a id="terms"></a>
## 3 术语

### 术语与容易读混的对象

车主钥匙是当前账号自己拥有的车钥匙；共享钥匙是别人分享给当前账号的钥匙，两者都进卡包但来源不同。
待接受、生效、已作废、已到期、撤销中、已撤销是分享的六个互斥状态；待接受是已发出但对方还没添加，
已作废是 72 小时内没接受，已到期是生效后过了有效期，撤销中是车主已撤销但对方还没确认失效。
全功能与仅解闭锁是权限档位：全功能含解闭锁、启动与后备箱，仅解闭锁只含解闭锁；档位由对象与车辆的关系决定。
分享草稿是同账号同车辆的进程内选择和幂等标识。合成测试单独验证跨重启；生产缺原键及权威查证时停发。配额是生效加待接受合计的上限。


[设计依据](#reader-guide-source-2)

<a id="journey"></a>
## 4 用户旅程与界面

### 三条用户旅程

车主从卡包里的车主钥匙卡进入分享设置，选对象、权限与有效期后发出；被分享人从待接受卡片进入接受页，
添加到钱包后在共享钥匙详情看到权限与有效期；车主在分享管理里按状态撤销或重发。


[设计依据](#reader-guide-source-3)

<a id="design-67726170683a67726170683a6a6f75726e65792d73686172696e67"></a>
结构图：graph:journey-sharing

```mermaid
flowchart LR
  A["车主打开卡包"]
  B["进入分享设置"]
  C["选对象并查询权限"]
  D["选权限与有效期"]
  E["发出分享"]
  F["分享管理看待接受"]
  G["被分享人打开待接受"]
  H["添加到钱包"]
  I["共享钥匙详情"]
  J["撤销或重发"]
  A --> B
  B --> C
  C --> D
  D --> E
  E --> F
  F --> G
  G --> H
  H --> I
  F --> J
```

<a id="solution"></a>
## 5 整体方案

### 端侧方案与责任边界

钱包端新增分享设置、分享管理、接受页与共享钥匙详情，用 KeySharingRepository 模拟车云与车厂云；
分享关系真源仍在车云，钱包只收集三要素、展示状态、发起撤销，不签发凭据也不裁决车辆可用性。


[设计依据](#reader-guide-source-4)

<a id="design-67726170683a67726170683a726f6c65732d73686172696e67"></a>
结构图：graph:roles-sharing

```mermaid
flowchart LR
  R["车主"]
  O["车主钥匙卡"]
  S["分享设置页"]
  P["分享管理页"]
  G["被分享人"]
  A["接受页"]
  K["共享钥匙详情"]
  H["KeySharingRepository"]
  R --> O
  O --> S
  S --> P
  P --> R
  G --> A
  A --> K
  S --> H
  P --> H
  A --> H
  K --> H
```

<a id="flows"></a>
## 6 关键流程

### 关键调用链

发出分享时设置页保存草稿与幂等键，再调创建接口；成功清草稿并回管理页，失败保留输入可重试。
卡包补拉当前账号的邀请。接受接口触发向设备下发凭据，失败保持待接受。车云确认撤销时车辆侧立即拒绝，48 小时用于离线设备卡片收回。


[设计依据](#reader-guide-source-5)

<a id="design-67726170683a67726170683a73657175656e63652d637265617465"></a>
时序图 graph:sequence-create 已过期，请由设计责任方重建：decision\_fingerprint\_mismatch；explicitly\_stale。

<a id="design-67726170683a67726170683a73657175656e63652d616363657074"></a>
时序图 graph:sequence-accept 已过期，请由设计责任方重建：decision\_fingerprint\_mismatch；explicitly\_stale。

<a id="design-67726170683a67726170683a73657175656e63652d7265766f6b65"></a>
时序图 graph:sequence-revoke 已过期，请由设计责任方重建：decision\_fingerprint\_mismatch；explicitly\_stale。

<a id="data"></a>
## 7 数据与存储

### 数据、存储与账号隔离

分享列表不本地缓存，每次进页重拉；草稿在同账号的进程内存续办，合成测试替身验证跨进程恢复，退出登录与发出成功清除；
页面、日志、事件与草稿展示都用 MaskUtil 脱敏，完整账号只作为业务请求参数传给车云。


[设计依据](#reader-guide-source-6)

<a id="decisions"></a>
## 8 关键取舍

入口放在卡包页的车主钥匙卡，满足登录与有钥匙门槛；真实草稿用进程内存；保护存储和服务端确认能力齐备后才启用正式跨重启续办；
撤销宽限窗取服务端 graceHours，用户已裁决演示按 48 小时；接受侧在推送不可达时用卡包页补拉；解锁/闭锁只做本地模拟。


[设计依据](#reader-guide-source-7)

<a id="design-6465636973696f6e3a6f776e65722d656e7472792d686f7374"></a>
### owner-entry-host

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 本仓用演示车主卡承载分享入口；真实车主钥匙能力交上游，真车开锁、凭据签发与设备能力不在本次做。|
| 理由 | 用户 2026-12-04 明确接受本仓演示车主卡 + 无钥匙 fixture，真实车主钥匙能力交上游；本仓没有车主钥匙卡，不新造首页入口。|

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 从添卡类目的车钥匙条目直接进分享 | 添卡是添加路径，任何登录用户都可见，无法满足没有车钥匙看不到入口<br>破坏入口门槛 |
| 新建独立钱包首页入口 | 与现有卡包信息架构冲突，且扩大本次范围<br>影响面更大 |

<a id="design-6465636973696f6e3a64726166742d70657273697374656e6365"></a>
### draft-persistence

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 真实草稿仅在同账号进程内续办；生产跨进程续办保留为待解锁义务。测试使用隔离的最小合成记录。|
| 理由 | AC-6 要求退出后能续办，AppStorage 只在内存；在途同键按账号和车辆存进程内存。仅测试替身隔离落盘；生产账号作用域和受保护存储由账号平台和安全提供后再启用 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 只用 AppStorage | 进程被杀后内存不能恢复。保留 AC-6 的生产续办义务，测试以合成夹具跨重启证明同键行为。<br>续办失败 |
| 用数据库存草稿 | 草稿是小对象、单条覆盖写，数据库成本过高<br>过度设计 |

<a id="design-6465636973696f6e3a7265766f6b652d67726163652d706172616d65746572"></a>
### revoke-grace-parameter

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 宽限按 48 小时，指对方设备上的卡片多久收回；车辆侧自车云确认受理撤销即拒绝；客户端使用响应 graceHours，不硬编码。|
| 理由 | 用户 2026-12-04 明确选择 48 小时，并明确车辆侧一撤销就拒绝不变；PRD 的 24 小时由该决定覆盖，演示与 AC-5 按 48。|

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a6163636570742d656e7472792d66616c6c6261636b"></a>
### accept-entry-fallback

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 推送不可达时由卡包页补拉待接受列表并显示待接受卡片。|
| 理由 | 推送未实现；卡包页在进入时补拉当前账号的待接受列表并显示待接受卡片，作为推送不可达时的可达入口 |

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a6b65792d75736167652d73696d756c6174696f6e"></a>
### key-usage-simulation

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 共享钥匙详情展示权限与有效期；解锁/闭锁只做本地模拟；真车开锁、凭据签发与设备上的能力不在本次做。|
| 理由 | 用户 2026-12-04 明确把真实车主钥匙能力交上游，真车开锁、凭据签发与设备能力不在本次范围；本仓只保留展示与本地模拟。|

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a6576656e742d6d657472696373"></a>
### event-metrics

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 建立发起、接受、撤销、失效四个统计点；分母与咨询量由外部取数。|
| 理由 | 按 PRD 的四类事件建立发起、接受、撤销、失效四个统计点，只带车型类别、阶段与结果分类；15% 的分母与咨询量由外部取数 |

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a7377697463682d676174696e67"></a>
### switch-gating

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 开关默认关闭，只挡新增分享；既有分享仍可管理与使用。|
| 理由 | 开关默认关闭，只挡新增分享；车主卡、管理页与已生效分享仍可用，避免开关关闭把已有钥匙锁死 |

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a6163636f756e742d73636f70652d736f75726365"></a>
### account-scope-source

| 关切 | 结论 |
| --- | --- |
| 选了什么 | AccountManager 在登录时写入不可逆的账号作用域标识，草稿与仓储查询都带它。|
| 理由 | 现有 AccountService 只有展示账号与登录态；新增账号作用域标识并在登录/退出时维护，草稿与查询都用它隔离，不把展示账号当身份。|

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a6d6f636b2d73746f72652d70657273697374656e6365"></a>
### mock-store-persistence

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 允许测试期以最小字段落盘模拟车云状态，只作测试替身、不含完整账号，真实网关接入后移除；重启接着办，换账号必须清掉。|
| 理由 | 用户 2026-12-04 明确接受测试替身落盘，同时要求行为不变：重启恢复续办、换账号清除；SR 的「钥匙类数据不落盘」由测试替身边界与真实网关接入后移除来约束。|

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a756e6b6e6f776e2d726573756c742d7265636f76657279"></a>
### unknown-result-recovery

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 真实草稿与在途同键只留在进程内，合成夹具可在测试恢复。未知态以同键同参数重试，或以权威查证恢复。没有原键且权威查证不可用时停发，不能生成新键或改参数另发。|
| 理由 | \`attempted\` 布尔不能区分明确失败与结果未知；新增 in-flight 状态，结果未知时冻结参数，查询或重试证明终结后才允许编辑；明确失败才换新键。|

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a74776f2d6163636f756e742d766572696669636174696f6e"></a>
### two-account-verification

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 按模拟边界验：两个账号作用域的仓储/单测加真机单账号种子；真实跨设备与推送联调另算，这次不算验过。|
| 理由 | 用户 2026-12-04 明确接受模拟边界，并要求真实跨设备与推送单独联调、不计入本次已验；AC-1/K2 保留原句，本仓只标模拟可验部分。|

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a73686f72742d6163636f756e742d646973706c6179"></a>
### short-account-display

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 短账号不显示原值，统一显示「已绑定账号」；长账号用 MaskUtil 脱敏。|
| 理由 | MaskUtil 对长度不超过 4 的账号原样返回，不能当已脱敏；分享场景新增展示封装，短标识退化为不含原值的文案。|

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a6f70656e2d626f756e646172696573"></a>
### open-boundaries

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 再分享与长期离线强制下线保持未定；本期不实现入口，也不写成已定。|
| 理由 | PRD 第五节明确这两件本期不做结论，分别等安全评审与车厂结论。|

被否方案：

未记录；不推测被否选择。

<a id="recovery"></a>
## 9 失败与恢复

创建结果未知先按同幂等键查询或重试，不生成新键、不改参数；接受凭据失败保持待接受；配额满不发请求；撤销离线显示撤销中；
合成测试可重启后续办。生产仅同进程续办，无原键与权威查证时停发。退出或换账号清草稿与测试索引。


[设计依据](#reader-guide-source-8)

边界验收：[BD-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d31)；[BD-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32)；[BD-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d33)；[BD-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d34)。

<a id="quality"></a>
## 10 质量与安全

### 质量与规约

深色与大字体可读、RTL 使用 start/end、图标复用系统符号、字符串中英文齐备；四类事件按自然日与结果分类上报，
同点位同次尝试不重复；查询只在页面进入时发生，不轮询。


[设计依据](#reader-guide-source-9)

<a id="delivery"></a>
## 11 施工与上线

### 施工与外部依赖

客户端新增页面、仓储、草稿、模拟存储、事件与路由，仍是单 HAP；车云与车厂云按联调顺序接入。
推送与待接受列表、系统通讯录、权限/状态取值、真实车控、受保护存储与真实账号标识登记为缺口，不冒充已联调。
本次只到可评审设计与业务送审，施工单元拆分不在本次终点；获准完整实现后由设计准备段按交付边界拆分。


[设计依据](#reader-guide-source-10)

### cu-key-sharing

交付钱包端数字车钥匙分享的完整能力：车主发起、管理与撤销分享，被分享人接受与查看共享钥匙，以及草稿续办、配额、权限、开关、隐私与四类事件。

- 车主可从车主钥匙卡发起分享，选对象、权限与有效期，配额允许时带幂等标识发出
- 被分享人可从待接受入口打开接受页，添加到钱包，凭据失败保持待接受
- 车主可按六状态查看分享，撤销在线立即失效、离线 48 小时宽限，已作废可重发
- 六个端云接口按契约调用，未知值保留并按错误提示
- 结果未知优先同幂等标识重试，真实查询待车云确认；重启可续办；换账号清除
- 页面、日志、事件与草稿展示脱敏，短账号显示已绑定账号
- 登录且有车主钥匙才显示入口；开关关闭只挡新增分享

模块分工：AccountManager；Phone；WalletMain。

- 车主钥匙卡与分享入口（责任方：端侧开发）
- 分享设置页（责任方：端侧开发）
- 分享管理页（责任方：端侧开发）
- 接受页（责任方：端侧开发）
- 共享钥匙详情（责任方：端侧开发）
- 分享仓储与模拟网关（责任方：端侧开发）
- 分享草稿存储（责任方：端侧开发）
- 模拟车云状态存储（责任方：端侧开发）
- 分享事件（责任方：端侧开发）
- 分享资源与主题（责任方：端侧开发）
- 分享路由登记（责任方：端侧开发（宿主路由））
- 账号作用域（责任方：端侧开发（账号））

未声明上游依赖。

安全中间态：先落模型、仓储、草稿与模拟存储，再接页面、入口与路由；开关默认关闭，未完成前不出现分享入口；每步编译通过，旧卡包、账号与路由行为不变。

精确映射见 [施工单元参考](#design-756e69743a63752d6b65792d73686172696e67)。

### 文件与目录

```text
├── 01-Product/Phone/src/main/ets/pages/
│   └── index.ets
├── 02-Feature/WalletMain/src/main/
│   ├── ets/
│   │   ├── data/
│   │   │   ├── model/
│   │   │   │   ├── GranteePermission.ets
│   │   │   │   ├── KeyShare.ets
│   │   │   │   ├── KeyShareListItem.ets
│   │   │   │   ├── KeyShareRecord.ets
│   │   │   │   ├── KeySharingEnums.ets
│   │   │   │   ├── OwnerKey.ets
│   │   │   │   ├── ShareDraft.ets
│   │   │   │   ├── ShareQuota.ets
│   │   │   │   ├── ShareSummary.ets
│   │   │   │   └── SharedKey.ets
│   │   │   └── repository/
│   │   │       ├── KeySharingDraftStore.ets
│   │   │       ├── KeySharingMockStore.ets
│   │   │       └── KeySharingRepository.ets
│   │   ├── index.ets
│   │   ├── presentation/
│   │   │   ├── components/
│   │   │   │   ├── KeySharingContactPickerSheet.ets
│   │   │   │   ├── KeySharingPermissionOptions.ets
│   │   │   │   ├── KeySharingValidityPicker.ets
│   │   │   │   ├── OwnerKeyCard.ets
│   │   │   │   ├── PendingShareCard.ets
│   │   │   │   └── ShareRecordRow.ets
│   │   │   └── pages/
│   │   │       ├── CardPackPage.ets
│   │   │       ├── KeySharingAcceptPage.ets
│   │   │       ├── KeySharingManagePage.ets
│   │   │       ├── KeySharingSetupPage.ets
│   │   │       └── SharedKeyDetailPage.ets
│   │   └── shared/
│   │       ├── constant/
│   │       │   └── KeySharingConstants.ets
│   │       ├── ha/
│   │       │   ├── KeySharingChartCodes.ets
│   │       │   └── KeySharingEvents.ets
│   │       └── utils/
│   │           └── KeySharingMask.ets
│   └── resources/
│       ├── base/element/
│       │   ├── color.json
│       │   ├── float.json
│       │   └── string.json
│       └── dark/element/
│           └── color.json
└── 04-BusinessBase/AccountManager/src/main/ets/
    ├── domain/service/
    │   └── AccountService.ets
    └── shared/constant/
        └── AccountConstants.ets
```

| 上线顺序 | 交付单元 | 配套前提 | 说明 |
| --- | --- | --- | --- |
| 1 | 钱包客户端 | 无 | 先完成页面、模拟网关与本地验收 |
| 2 | 车云 | 钱包客户端 | 创建/接受/撤销/列表接口联调 |
| 3 | 车厂云 | 车云 | 凭据签发与车辆失效联调 |

| 配套方 | 协同关系 |
| --- | --- |
| 车云 | 分享关系、配额与状态真源 |
| 车厂云 | 凭据签发与车辆侧失效 |
| 推送/系统通讯录 | 待接受入口与联系人选择的外部能力 |

<a id="acceptance"></a>
## 12 验收

### 验收怎么判

按原验收意图 [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)–K11 逐条判：发起、接受、逾期作废、配额、撤销、中断续办、状态一致、隐私、入口门槛、
功能开关与权限随对象；另加创建结果未知、接受凭据失败、配额满、撤销离线与账号切换的边界。

| 编号 | 场景 | 可观察的通过条件 |
|---|---|---|
| [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31) | 发起分享 | 三项选齐后发出，分享管理出现待接受；模拟被分享账号的待接受列表出现同一条；真实跨设备与推送另验 |
| [AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32) | 接受生效 | 接受后卡包出现共享钥匙，详情权限与有效期与分享一致，权限外操作不出现；真实凭据签发与车控另验 |
| [AC-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d33) | 逾期作废 | 超过 72 小时的待接受显示已作废，列表可见且可重发 |
| [AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34) | 配额 | 生效加待接受合计到 5 后不能再发起，并显示原因 |
| [AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35) | 撤销 | 在线显示已撤销；离线显示撤销中，48 小时内收回对方设备卡片；车辆侧自车云确认受理撤销起拒绝 |
| [AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36) | 中断续办 | 退出后重进恢复草稿与同一幂等键，重试不产生第二条分享 |
| [AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37) | 状态一致 | 六种状态展示与实际一致，撤销与重发入口只出现在应有状态 |
| [AC-8](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d38) | 隐私 | 页面、日志、事件与草稿不出现完整账号或手机号 |
| [AC-9](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d39) | 入口门槛 | 未登录或无车主钥匙不出现分享入口；登录且有钥匙才出现 |
| [AC-10](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3130) | 功能开关 | 关闭后不能发起新分享；既有分享仍可查看、撤销与使用 |
| [AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131) | 权限随对象 | 家庭成员可选全功能；换其他联系人清空全功能并要求重选；换回可恢复 |

边界：
| 编号 | 场景 | 通过条件 |
|---|---|---|
| [BD-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d31) | 分别注入创建响应丢失与车厂预签发明确拒绝 | 响应丢失保持确认中，原参数同键继续；明确拒绝显示失败，回滚后没有可见分享关系 |
| [BD-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32) | 接受凭据失败 | 保持待接受，同一 shareId 可重试，不产生新分享 |
| [BD-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d33) | 配额满 | 发送不可用并显示原因，不调用创建接口 |
| [BD-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d34) | 撤销离线 | 显示撤销中与 48 小时宽限，车辆侧自车云确认受理撤销起拒绝 |


[设计依据](#reader-guide-source-11)

<a id="questions"></a>
## 13 待补问题

撤销 24/48 小时冲突、本仓缺少车主钥匙卡、待接受列表/推送、系统通讯录、权限档位与状态取值、
权限文案下发、事件分母、真实车控、再分享与极端离线，都还等责任方给出结论；组件资产索引未提供。


[设计依据](#reader-guide-source-12)

### 必须关注的评审问题

- 撤销离线宽限窗：用户 2026-12-04 裁决 48 小时（对方设备卡片收回），车辆侧自车云确认受理撤销起拒绝；PRD/SR 与 AC-5 已按此同步
- 车主侧车钥匙卡片在本仓不存在，设计以演示车主钥匙卡承载入口，真实上游能力待确认
- 推送与待接受列表接口、系统通讯录、权限档位/状态取值、真实车控均登记为外部缺口

### 缺口及当前状态

| 问题 | 状态 | 责任方 | 解除条件 |
| --- | --- | --- | --- |
| [revoke-grace-conflict](#design-6761703a7265766f6b652d67726163652d636f6e666c696374) | 不适用 | 出行产品组（产品负责人）+ 车云系统设计（端云接口负责方）| 用户已选择 48 小时（对方设备卡片收回），车辆侧自车云确认受理撤销起拒绝；PRD/SR/模拟/AC-5 按 48 同步 |
| [owner-key-capability](#design-6761703a6f776e65722d6b65792d6361706162696c697479) | 不适用 | 钱包端工程 + 出行产品组（产品负责人）| 本仓用演示车主卡 + 无钥匙 fixture；真实车主钥匙能力交上游，真车开锁、凭据签发与设备能力不在本次做 |
| [pending-share-discovery](#design-6761703a70656e64696e672d73686172652d646973636f76657279) | 待决 | 车云 + 出行产品组（产品负责人）| 提供待接受列表查询或推送协议、字段与到达时机；本设计暂以卡包页补拉模拟数据 |
| [contacts-picker](#design-6761703a636f6e74616374732d7069636b6572) | 待决 | 钱包端工程（系统权限）| 接入系统通讯录选择器、权限申请与隐私声明；本设计暂用本地联系人表 |
| [permission-level-values](#design-6761703a7065726d697373696f6e2d6c6576656c2d76616c756573) | 待决 | 车云系统设计（端云接口负责方）| 确认 permissionLevel 的取值集合与未知值处理；本设计用本地枚举映射并保留原值 |
| [share-status-values](#design-6761703a73686172652d7374617475732d76616c756573) | 待决 | 车云系统设计（端云接口负责方）| 确认列表返回中作废与到期的 wire 取值与字段；本设计用本地六状态映射 |
| [permission-labels](#design-6761703a7065726d697373696f6e2d6c6162656c73) | 待决 | 车云系统设计（端云接口负责方）+ 出行产品组（产品负责人）| 提供权限档位文案下发接口与字段；本设计暂用 WalletMain 资源文案 |
| [event-denominator](#design-6761703a6576656e742d64656e6f6d696e61746f72) | 待决 | 数据分析 + 车云 | 提供车钥匙用户分母、咨询量口径、用户级去重键与统计责任；本端只提供发起/接受/撤销/失效事件 |
| [real-vehicle-control](#design-6761703a7265616c2d76656869636c652d636f6e74726f6c) | 待决 | 车厂云 | 提供解锁/闭锁接口、凭据校验与失败语义；本设计只做本地模拟 |
| [reshare](#design-6761703a72657368617265) | 待决 | 安全评审 + 出行产品组（产品负责人）| 确认被分享人能否再分享；安全评审前保持未定，不实现入口，不写成已禁止 |
| [force-offline](#design-6761703a666f7263652d6f66666c696e65) | 待决 | 车厂谈判 + 出行产品组（产品负责人）| 确认极端离线强制下线策略；车厂结论前保持未定，本期不实现强制下线 |
| [component-assets](#design-6761703a636f6d706f6e656e742d617373657473) | 待决 | 工程 / 组件资产负责人 | 提供 doc/component-index.yaml 与 doc/component-catalog.yaml 后按五级选型复用组件；本设计复用现有 CommUI 容器与系统图标 |
| [draft-storage-protection](#design-6761703a64726166742d73746f726167652d70726f74656374696f6e) | 待决 | 安全/隐私 + 钱包端工程 | 安全与账号平台确认受保护存储、账号作用域和期限，车云确认在途同键或权威检索能力，再启用真实跨进程续办 |
| [idempotency-query](#design-6761703a6964656d706f74656e63792d7175657279) | 待决 | 车云系统设计（端云接口负责方）| 提供按幂等键查询创建结果或确认服务端幂等重试语义；本设计在模拟存储中提供查询，真实接口待定 |
| [real-account-id](#design-6761703a7265616c2d6163636f756e742d6964) | 待决 | 账号能力 + 钱包端工程 | 账号能力提供稳定、不可逆的账号作用域标识；演示用固定测试作用域，生产不能用展示账号代替 |


<a id="reference"></a>
## 技术与追溯参考

部件 WalletForHMOS · 蓝图 ISSUE-206 · revision 1 · 准入 通过

本文根据 canonical 蓝图与当前施工单元确定性生成，文首保留精确来源身份。是否通过设计交接见 readiness；施工授权、映射与完成结论由原责任阶段确认。可选说明缺失或过期不改变这些结论。

参考保留全部声明；不从名称、目录或数组顺序推断调用、依赖与未声明存储设计。正文的验收链接按来源目标与条目编号定位。

### A 字段与类型

<a id="review-summary-details"></a>
#### 原概述与目标

| 关切 | 设计说明 |
| --- | --- |
| 背景 | 一辆车全家用而实体钥匙只有一两把，临时用车要么送钥匙要么藏钥匙。车钥匙本人使用能力已上线， 本需求补分享与收回。 |
| 问题 | 车主缺少把已有车钥匙临时授予家人或借车人的端侧闭环；被分享人缺少可接受的入口与可见的权限边界。 |
| 本次改变 | 在钱包里为已拥有的车钥匙增加分享：车主选择对象、权限与有效期发出分享，并在分享管理里查看状态与撤销； 被分享人从待接受入口添加到钱包，看到与自己权限一致的共享钥匙卡片。车云是分享关系真源，车厂云签发凭据； 本设计在钱包端提供页面、模拟网关、草稿与事件，并把外部未定项登记为缺口。 |
| 整体定位 | 本单是钱包端数字车钥匙分享的完整端侧设计，不包含车云/车厂云内部实现，也不包含车钥匙本人使用能力的重做。 |
| 范围 | 车主侧分享设置、分享管理、撤销与重发入口；被分享人侧待接受入口、接受页、共享钥匙卡片与权限边界；分享草稿续办、幂等、配额、权限随对象、功能开关、隐私脱敏与四类事件 |
| 不做什么 | 被分享人再分享给第三人（安全评审未定）；撤销后设备与车辆长期离线的车厂强制下线（车厂谈判未定）；真实车辆控制、真实推送与系统通讯录接入（外部能力，本设计登记缺口） |

| 目标 | 目标说明 | 成功衡量 |
| --- | --- | --- |
| G1 | 分享能力上线三个月内，车钥匙用户中发起过分享的比例不低于 15% | 分子：发起过至少一次成功分享的车钥匙用户数；分母：同期车钥匙用户数（车云/数据分析提供）<br>本端提供发起与接受事件，分母与咨询量口径由外部取数 |
| G2 | 「借车送钥匙」类客服咨询量下降一半 | 由客服与运营按同一口径统计，本端事件只提供定位与分类 |

<a id="review-terms"></a>
#### 必须关注的评审问题

见正文[必须关注的评审问题](#questions)。

#### 领域模型、字段与枚举

<a id="design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6b65792d73686172652f4b65795368617265"></a>
内容承载于：[分享](#design-766965773a6c6f676963616c2f6e6f64653a6b65792d7368617265) · 契约设计

#### KeyShare · 接口

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/KeyShare.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| shareId | string | 是 |
| accountScope | string | 是 |
| vehicleId | string | 是 |
| vehicleName | string | 是 |
| granteeId | string | 是 |
| granteeNickname | string | 是 |
| granteeMaskedAccount | string | 是 |
| permissionLevel | PermissionLevel | 是 |
| permissionLevelRaw | string | 否 |
| statusRaw | string | 否 |
| validUntil | string | 是 |
| acceptDeadline | string | 是 |
| status | KeyShareStatus | 是 |
| credentialStatus | CredentialStatus | 否 |
| graceHours | number | 否 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6b65792d73686172652f4b657953686172654c6973744974656d"></a>


#### KeyShareListItem · 接口

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/KeyShareListItem.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| shareId | string | 是 |
| accountScope | string | 是 |
| status | KeyShareStatus | 是 |
| statusRaw | string | 否 |
| permissionLevel | PermissionLevel | 是 |
| permissionLevelRaw | string | 否 |
| validUntil | string | 是 |
| granteeMasked | string | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6b65792d73686172652f4b657953686172655265636f7264"></a>


#### KeyShareRecord · 接口

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/KeyShareRecord.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| shareId | string | 是 |
| accountScope | string | 是 |
| vehicleId | string | 是 |
| status | string | 是 |
| idempotencyKey | string | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a73686172652d64726166742f53686172654472616674"></a>
内容承载于：[分享草稿](#design-766965773a6c6f676963616c2f6e6f64653a73686172652d6472616674) · 契约设计

#### ShareDraft · 接口

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/ShareDraft.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| vehicleId | string | 是 |
| accountScope | string | 是 |
| granteeId | string | 否 |
| granteeNickname | string | 否 |
| permissionLevel | PermissionLevel | 否 |
| permissionLevelRaw | string | 否 |
| validityOption | ValidityOption | 是 |
| customValidUntil | string | 否 |
| idempotencyKey | string | 是 |
| attempted | boolean | 是 |
| requestState | DraftRequestState | 是 |
| updatedAt | string | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a73686172652d71756f74612f536861726551756f7461"></a>
内容承载于：[分享配额](#design-766965773a6c6f676963616c2f6e6f64653a73686172652d71756f7461) · 契约设计

#### ShareQuota · 接口

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/ShareQuota.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| canShare | boolean | 是 |
| remaining | number | 是 |
| reason | string | 否 |
| shares | ShareSummary\[\] | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a73686172652d71756f74612f536861726553756d6d617279"></a>


#### ShareSummary · 接口

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/ShareSummary.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| shareId | string | 是 |
| status | KeyShareStatus | 是 |
| statusRaw | string | 否 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6772616e7465652d7065726d697373696f6e2f4772616e7465655065726d697373696f6e"></a>
内容承载于：[对象权限](#design-766965773a6c6f676963616c2f6e6f64653a6772616e7465652d7065726d697373696f6e) · 契约设计

#### GranteePermission · 接口

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/GranteePermission.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| shareable | boolean | 是 |
| permissionLevels | PermissionLevel\[\] | 是 |
| permissionLevelsRaw | string\[\] | 否 |
| reason | string | 否 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6f776e65722d6b65792f4f776e65724b6579"></a>
内容承载于：[车主钥匙](#design-766965773a6c6f676963616c2f6e6f64653a6f776e65722d6b6579) · 契约设计

#### OwnerKey · 接口

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/OwnerKey.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| vehicleId | string | 是 |
| vehicleName | string | 是 |
| hasKey | boolean | 是 |
| ownerMaskedAccount | string | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a7368617265642d6b65792f5368617265644b6579"></a>
内容承载于：[共享钥匙](#design-766965773a6c6f676963616c2f6e6f64653a7368617265642d6b6579) · 契约设计

#### SharedKey · 接口

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/SharedKey.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| shareId | string | 是 |
| accountScope | string | 是 |
| vehicleName | string | 是 |
| ownerNickname | string | 是 |
| ownerMaskedAccount | string | 是 |
| permissionLevel | PermissionLevel | 是 |
| validUntil | string | 是 |
| status | KeyShareStatus | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

### B 接口与存储明细

#### 本部件实际消费或提供的操作与 DTO

<a id="design-636f6e74726163743a6b65792d73686172696e672d637265617465"></a>
#### key-sharing-create

操作：createKeySharing · 2.1 · wallet\_to\_car\_cloud；责任方 车云系统设计（端云接口负责方）；需要方 车云端云联调

<a id="design-64746f3a6b65792d73686172696e672d6372656174652f726571756573745f64746f"></a>
**请求 DTO：CreateKeySharingRequest**

来源：[request](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/request)
验证引用：[AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| vehicleId | string | 是 | 否 | 车辆标识，必传 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/request/fields/0 | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31) |
| granteeId | string | 是 | 否 | 被分享人账号标识，必传 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/request/fields/1 | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31) |
| permissionLevel | string | 是 | 否 | 车云权限档位，取值由车云档位定义 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/request/fields/2 | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131) |
| validUntil | string | 是 | 否 | ISO 8601 有效期截止 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/request/fields/3 | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31) |
| idempotencyKey | string | 是 | 否 | 幂等标识，同一标识返回同一条分享 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/request/fields/4 | [AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36) |

未记录：默认值；约束。

<a id="design-64746f3a6b65792d73686172696e672d6372656174652f726573706f6e73655f64746f"></a>
**响应 DTO：CreateKeySharingResponse**

来源：[response](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/response)
验证引用：[AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| shareId | string | 是 | 否 | 分享标识 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/response/fields/0 | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37) |
| status | string | 是 | 否 | 创建成功固定为 pending | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/response/fields/1 | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37) |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| create-vehicle-id | 直接映射 | vehicleId | KeySharingDraft.vehicleId | 原样写入草稿车辆标识。 |
| create-grantee-id | 直接映射 | granteeId | KeySharingDraft.granteeId | 原样写入草稿被分享人标识。 |
| create-permission | 推导映射 | permissionLevel | KeySharingDraft.permissionLevel | 把车云档位字符串映射为本地 PermissionLevel 枚举；未知取值保存在 permissionLevelRaw 并按契约错误处理。 |
| create-valid-until | 直接映射 | validUntil | KeySharingDraft.validUntil | 原样写入 ISO 8601 截止时间。 |
| create-idempotency | 直接映射 | idempotencyKey | KeySharingDraft.idempotencyKey | 原样写入草稿幂等标识，重试沿用同一值。 |
| create-share-id | 直接映射 | shareId | KeyShare.shareId | 原样写入分享标识。 |
| create-status | 推导映射 | status | KeyShare.status | pending 映射为 KeyShareStatus.PENDING；未知取值保存在 statusRaw 并按契约错误处理。 |

错误：summary：失败返回车云错误码与可读信息；本需求不新增错误码。；codes：无
来源：[errors](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/errors)
验证：[BD-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d31)
幂等：key\_field：idempotencyKey；scope：同一车辆、同一被分享人、同一权限与有效期的一次创建尝试；replay\_behavior：同一幂等标识重复请求返回同一条分享，不重复建立；车厂云签发失败时不留下分享关系。
来源：[idempotency](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/idempotency)
验证：[AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36)；[BD-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d31)
非功能要求：notes：用户确认发出时调用；不轮询；失败可重试。
来源：[nfr](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/createKeySharing/nfr)
验证：[AC-14](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3134)

未记录：默认值；约束。

<a id="design-636f6e74726163743a6b65792d73686172696e672d616363657074"></a>
#### key-sharing-accept

操作：acceptKeySharing · 2.1 · wallet\_to\_car\_cloud；责任方 车云系统设计（端云接口负责方）；需要方 车云端云联调

<a id="design-64746f3a6b65792d73686172696e672d6163636570742f726571756573745f64746f"></a>
**请求 DTO：AcceptKeySharingRequest**

来源：[request](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/acceptKeySharing/request)
验证引用：[AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| shareId | string | 是 | 否 | 分享标识，必传 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/acceptKeySharing/request/fields/0 | [AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32) |

未记录：默认值；约束。

<a id="design-64746f3a6b65792d73686172696e672d6163636570742f726573706f6e73655f64746f"></a>
**响应 DTO：AcceptKeySharingResponse**

来源：[response](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/acceptKeySharing/response)
验证引用：[AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| credentialStatus | string | 是 | 否 | 凭据状态，issued 或 failed | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/acceptKeySharing/response/fields/0 | [AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32)；[BD-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32) |
| status | string | 是 | 否 | 分享状态，active 或 pending | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/acceptKeySharing/response/fields/1 | [AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32)；[BD-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32) |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| accept-share-id | 直接映射 | shareId | KeyShare.shareId | 原样写入分享标识。 |
| accept-credential-status | 推导映射 | credentialStatus | KeyShare.credentialStatus | issued 映射为 CredentialStatus.ISSUED，failed 映射为 CredentialStatus.FAILED。 |
| accept-status | 推导映射 | status | KeyShare.status | active 映射为 ACTIVE，pending 映射为 PENDING；其它取值保存在 statusRaw 并按契约错误处理。 |

错误：summary：失败返回车云错误码与可读信息；本需求不新增错误码。；codes：无
来源：[errors](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/acceptKeySharing/errors)
验证：[BD-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32)
幂等：key\_field：shareId；scope：同一分享的一次接受尝试；replay\_behavior：重复接受同一分享不产生第二条分享；凭据下发失败保持 pending，可重试。
来源：[idempotency](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/acceptKeySharing/idempotency)
验证：[AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32)；[BD-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32)
非功能要求：notes：接受页主按钮触发；不轮询；失败留在待接受。
来源：[nfr](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/acceptKeySharing/nfr)
验证：[AC-14](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3134)

未记录：默认值；约束。

<a id="design-636f6e74726163743a6b65792d73686172696e672d71756f7461"></a>
#### key-sharing-quota

操作：queryKeySharingQuota · 2.1 · wallet\_to\_car\_cloud；责任方 车云系统设计（端云接口负责方）；需要方 车云端云联调

<a id="design-64746f3a6b65792d73686172696e672d71756f74612f726571756573745f64746f"></a>
**请求 DTO：QueryKeySharingQuotaRequest**

来源：[request](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/request)
验证引用：[AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| vehicleId | string | 是 | 否 | 车辆标识，必传 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/request/fields/0 | [AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34) |

未记录：默认值；约束。

<a id="design-64746f3a6b65792d73686172696e672d71756f74612f726573706f6e73655f64746f"></a>
**响应 DTO：QueryKeySharingQuotaResponse**

来源：[response](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/response)
验证引用：[AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| canShare | boolean | 是 | 否 | 是否还能发起分享 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/response/fields/0 | [AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34) |
| remaining | integer | 是 | 否 | 剩余可分享数 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/response/fields/1 | [AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34) |
| reason | string | 否 | 是 | 满额时的可读原因 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/response/fields/2 | [AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34) |
| shares | object\[\] | 是 | 否 | 现有分享摘要列表，每项含 shareId 与 status | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/response/fields/3 | [AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34)；[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37) |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| quota-vehicle-id | 直接映射 | vehicleId | KeySharingRepository.queryQuota.vehicleId | 作为查询入参使用。 |
| quota-can-share | 直接映射 | canShare | ShareQuota.canShare | 原样写入是否可发起。 |
| quota-remaining | 直接映射 | remaining | ShareQuota.remaining | 原样写入剩余名额。 |
| quota-reason | 直接映射 | reason | ShareQuota.reason | 原样写入可读原因，可空。 |
| quota-shares | 推导映射 | shares | ShareQuota.shares | 逐项取 shareId 与 status 生成 ShareSummary 列表。 |

错误：summary：失败返回车云错误码与可读信息；本需求不新增错误码。；codes：无
来源：[errors](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/errors)
验证：[AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34)
幂等：key\_field：none；scope：只读查询；replay\_behavior：重复查询返回当前配额与分享摘要，不产生副作用。
来源：[idempotency](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/idempotency)
验证：[AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34)
非功能要求：notes：每个页面进入查询一次，不轮询；失败保留上一次可见状态并提示重试。
来源：[nfr](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingQuota/nfr)
验证：[AC-14](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3134)

未记录：默认值；约束。

<a id="design-636f6e74726163743a6b65792d73686172696e672d7065726d697373696f6e"></a>
#### key-sharing-permission

操作：queryGranteePermission · 2.1 · wallet\_to\_car\_cloud；责任方 车云系统设计（端云接口负责方）；需要方 车云端云联调

<a id="design-64746f3a6b65792d73686172696e672d7065726d697373696f6e2f726571756573745f64746f"></a>
**请求 DTO：QueryGranteePermissionRequest**

来源：[request](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/request)
验证引用：[AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| vehicleId | string | 是 | 否 | 车辆标识，必传 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/request/fields/0 | [AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131) |
| granteeId | string | 是 | 否 | 被分享人账号标识，必传 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/request/fields/1 | [AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131) |

未记录：默认值；约束。

<a id="design-64746f3a6b65792d73686172696e672d7065726d697373696f6e2f726573706f6e73655f64746f"></a>
**响应 DTO：QueryGranteePermissionResponse**

来源：[response](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/response)
验证引用：[AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| shareable | boolean | 是 | 否 | 该对象是否可分享 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/response/fields/0 | [AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131) |
| permissionLevels | string\[\] | 是 | 否 | 可用权限档位；不可分享时为空 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/response/fields/1 | [AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131) |
| reason | string | 否 | 是 | 不可分享时的可读原因 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/response/fields/2 | [AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131) |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| permission-vehicle-id | 直接映射 | vehicleId | KeySharingRepository.queryGranteePermission.vehicleId | 作为查询入参使用。 |
| permission-grantee-id | 直接映射 | granteeId | KeySharingRepository.queryGranteePermission.granteeId | 作为查询入参使用。 |
| permission-shareable | 直接映射 | shareable | GranteePermission.shareable | 原样写入是否可分享。 |
| permission-levels | 推导映射 | permissionLevels | GranteePermission.permissionLevels | 逐项映射为本地 PermissionLevel；未知值保留原值并提示重选。 |
| permission-reason | 直接映射 | reason | GranteePermission.reason | 原样写入可读原因，可空。 |

错误：summary：失败返回车云错误码与可读信息；本需求不新增错误码。；codes：无
来源：[errors](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/errors)
验证：[AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131)
幂等：key\_field：none；scope：只读查询；replay\_behavior：重复查询返回当前可用档位，不产生副作用。
来源：[idempotency](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/idempotency)
验证：[AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131)
非功能要求：notes：选定对象时查询一次；换对象重查；失败不呈现旧档位。
来源：[nfr](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryGranteePermission/nfr)
验证：[AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131)

未记录：默认值；约束。

<a id="design-636f6e74726163743a6b65792d73686172696e672d7265766f6b65"></a>
#### key-sharing-revoke

操作：revokeKeySharing · 2.1 · wallet\_to\_car\_cloud；责任方 车云系统设计（端云接口负责方）；需要方 车云端云联调

<a id="design-64746f3a6b65792d73686172696e672d7265766f6b652f726571756573745f64746f"></a>
**请求 DTO：RevokeKeySharingRequest**

来源：[request](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/revokeKeySharing/request)
验证引用：[AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| shareId | string | 是 | 否 | 分享标识，必传 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/revokeKeySharing/request/fields/0 | [AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35) |

未记录：默认值；约束。

<a id="design-64746f3a6b65792d73686172696e672d7265766f6b652f726573706f6e73655f64746f"></a>
**响应 DTO：RevokeKeySharingResponse**

来源：[response](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/revokeKeySharing/response)
验证引用：[AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| status | string | 是 | 否 | revoked 或 revoking | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/revokeKeySharing/response/fields/0 | [AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35) |
| graceHours | integer | 否 | 是 | revoking 时的宽限小时数 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/revokeKeySharing/response/fields/1 | [AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)；[BD-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d34) |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| revoke-share-id | 直接映射 | shareId | KeyShare.shareId | 原样写入分享标识。 |
| revoke-status | 推导映射 | status | KeyShare.status | revoked 映射为 REVOKED，revoking 映射为 REVOKING；其它取值保存原值并提示。 |
| revoke-grace-hours | 直接映射 | graceHours | KeyShare.graceHours | 原样写入宽限小时数，可空。 |

错误：summary：失败返回车云错误码与可读信息；本需求不新增错误码。；codes：无
来源：[errors](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/revokeKeySharing/errors)
验证：[AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)
幂等：key\_field：shareId；scope：同一分享的一次撤销尝试；replay\_behavior：重复撤销同一分享返回当前状态，不产生第二条失效指令。
来源：[idempotency](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/revokeKeySharing/idempotency)
验证：[AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)
非功能要求：notes：用户确认撤销时调用；不轮询；车辆侧自撤销发起即拒绝该钥匙。
来源：[nfr](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/revokeKeySharing/nfr)
验证：[AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)

未记录：默认值；约束。

<a id="design-636f6e74726163743a6b65792d73686172696e672d6c697374"></a>
#### key-sharing-list

操作：queryKeySharingList · 2.1 · wallet\_to\_car\_cloud；责任方 车云系统设计（端云接口负责方）；需要方 车云端云联调

<a id="design-64746f3a6b65792d73686172696e672d6c6973742f726571756573745f64746f"></a>
**请求 DTO：QueryKeySharingListRequest**

来源：[request](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingList/request)
验证引用：[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| vehicleId | string | 是 | 否 | 车辆标识，必传 | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingList/request/fields/0 | [AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37) |

未记录：默认值；约束。

<a id="design-64746f3a6b65792d73686172696e672d6c6973742f726573706f6e73655f64746f"></a>
**响应 DTO：QueryKeySharingListResponse**

来源：[response](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingList/response)
验证引用：[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37)

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- | --- |
| items | object\[\] | 是 | 否 | 分享列表，每项含 shareId、status、permissionLevel、validUntil、granteeMasked | doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingList/response/fields/0 | [AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37)；[AC-8](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d38) |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| list-vehicle-id | 直接映射 | vehicleId | KeySharingRepository.queryShareList.vehicleId | 作为查询入参使用。 |
| list-items | 推导映射 | items | KeySharingRepository.queryShareList.items | 逐项取 shareId、status、permissionLevel、validUntil、granteeMasked 生成 KeyShareListItem 列表；不回填完整账号。 |

错误：summary：失败返回车云错误码与可读信息；本需求不新增错误码。；codes：无
来源：[errors](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingList/errors)
验证：[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37)
幂等：key\_field：none；scope：只读查询；replay\_behavior：重复查询返回当前列表，不产生副作用。
来源：[idempotency](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingList/idempotency)
验证：[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37)
非功能要求：notes：每次进入管理页重拉；不缓存列表；失败显示网络失败态。
来源：[nfr](../../../../doc/features/ISSUE-206/blueprint/contracts/se-interfaces.yaml#/queryKeySharingList/nfr)
验证：[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37)

未记录：默认值；约束。

内容承载于：[车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264) · 契约设计

内容承载于：[分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) · 契约设计

内容承载于：[分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765) · 契约设计

内容承载于：[接受页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765) · 契约设计

内容承载于：[共享钥匙详情](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d70616765) · 契约设计

内容承载于：[分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) · 契约设计

<a id="design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f4b657953686172696e675265706f7369746f7279"></a>
接口 KeySharingRepository · 未记录 / 未记录 · 02-Feature/WalletMain/src/main/ets/data/repository/KeySharingRepository.ets

| 方法 | 参数 | 返回 | 异步 |
| --- | --- | --- | --- |
| queryOwnerKey | accountScope: string | Promise&lt;OwnerKey &#124; null&gt; | 是 |
| queryQuota | vehicleId: string；accountScope: string | Promise&lt;ShareQuota&gt; | 是 |
| queryGranteePermission | vehicleId: string；granteeId: string | Promise&lt;GranteePermission&gt; | 是 |
| createShare | draft: ShareDraft | Promise&lt;KeyShare&gt; | 是 |
| acceptShare | shareId: string；accountScope: string | Promise&lt;KeyShare&gt; | 是 |
| revokeShare | shareId: string；accountScope: string | Promise&lt;KeyShare&gt; | 是 |
| queryShareList | vehicleId: string；accountScope: string | Promise&lt;KeyShareListItem\[\]&gt; | 是 |
| queryPendingShares | accountScope: string | Promise&lt;SharedKey\[\]&gt; | 是 |
| querySharedKeys | accountScope: string | Promise&lt;SharedKey\[\]&gt; | 是 |
| queryShareDetail | shareId: string；accountScope: string | Promise&lt;SharedKey &#124; null&gt; | 是 |
| queryShareByIdempotencyKey | idempotencyKey: string；accountScope: string | Promise&lt;KeyShare &#124; null&gt; | 是 |
| requestVehicleAction | shareId: string；action: string | Promise&lt;boolean&gt; | 是 |

未记录：职责/失败语义。

内容承载于：[模拟车云状态存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d6f636b2d73746f7265) · 契约设计

<a id="design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d6f636b2d73746f72652f4b657953686172696e674d6f636b53746f7265"></a>
接口 KeySharingMockStore · 未记录 / 未记录 · 02-Feature/WalletMain/src/main/ets/data/repository/KeySharingMockStore.ets

| 方法 | 参数 | 返回 | 异步 |
| --- | --- | --- | --- |
| loadRecords | accountScope: string | Promise&lt;KeyShareRecord\[\]&gt; | 是 |
| saveRecords | accountScope: string；records: KeyShareRecord\[\] | Promise&lt;void&gt; | 是 |
| loadIdempotency | accountScope: string | Promise&lt;Record&lt;string, string&gt;&gt; | 是 |
| saveIdempotency | accountScope: string；records: Record&lt;string, string&gt; | Promise&lt;void&gt; | 是 |
| clear | accountScope: string | Promise&lt;void&gt; | 是 |

未记录：职责/失败语义。

内容承载于：[分享草稿存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f7265) · 契约设计

<a id="design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f4b657953686172696e67447261667453746f7265"></a>
接口 KeySharingDraftStore · 未记录 / 未记录 · 02-Feature/WalletMain/src/main/ets/data/repository/KeySharingDraftStore.ets

| 方法 | 参数 | 返回 | 异步 |
| --- | --- | --- | --- |
| load | accountScope: string；vehicleId: string | Promise&lt;ShareDraft &#124; null&gt; | 是 |
| save | draft: ShareDraft | Promise&lt;void&gt; | 是 |
| clear | accountScope: string；vehicleId: string | Promise&lt;void&gt; | 是 |

未记录：职责/失败语义。

内容承载于：[分享事件](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473) · 契约设计

内容承载于：[分享资源与主题](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573) · 契约设计

内容承载于：[分享路由登记](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6e617669676174696f6e) · 契约设计

内容承载于：[账号作用域](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636f756e742d73636f7065) · 契约设计

<a id="design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636f756e742d73636f70652f4163636f756e7453657276696365"></a>
接口 AccountService · 未记录 / 未记录 · 04-BusinessBase/AccountManager/src/main/ets/domain/service/AccountService.ets

| 方法 | 参数 | 返回 | 异步 |
| --- | --- | --- | --- |
| getAccountScopeId | 无 | string | 否 |

未记录：职责/失败语义。

#### 运行流与状态明细

<a id="design-766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d7374617465"></a>
##### key-sharing-state

数据域：key-sharing；契约：contract:key-sharing-create；contract:key-sharing-accept；contract:key-sharing-quota；contract:key-sharing-permission；contract:key-sharing-revoke；contract:key-sharing-list；开发责任：view:development/node:key-sharing-repository

触发：

| 类型 | 时机 | 幂等 |
| --- | --- | --- |
| 冷启动 | 冷启动后进入卡包页 | 重复进入只重拉，不写 |
| 页面挂载 | 进入分享设置、管理或接受页 | 每次进入重查，不重复创建 |
| 页面卸载 | 离开分享设置页 | 草稿按账号与修订时间覆盖保存 |
| 账号切换 | 退出登录或切换账号 | 清空草稿与页面状态，按新账号重新加载 |

首次加载：card-pack-load · 进入卡包页时按账号作用域查询车主钥匙、配额、分享列表、待接受列表与已接受共享钥匙；管理页与接受页按各自参数重查；责任方 卡包页；范围 当前账号作用域；新鲜度 每次进入重拉；列表不本地缓存

权威状态：view:development/node:key-sharing-repository；持久化 view:development/node:key-sharing-mock-store；投影/缓存 view:development/node:key-sharing-draft-store；view:development/node:key-sharing-manage-page；调和 车云是分享关系真源；模拟存储只代表车云测试替身，端侧仍每次进页 queryList 重拉，不缓存真实列表；草稿只承接续办
状态责任方：view:development/node:key-sharing-repository；状态 PENDING；ACTIVE；VOIDED；EXPIRED；REVOKING；REVOKED

写入与发布：

| 写入 | 类型 | 持久化 | 发布 | 恢复 |
| --- | --- | --- | --- | --- |
| create-share | user | view:development/node:key-sharing-mock-store | publication:shares-changed | recovery:key-sharing-recovery |
| accept-share | user | view:development/node:key-sharing-mock-store | publication:shares-changed | recovery:key-sharing-recovery |
| revoke-share | user | view:development/node:key-sharing-mock-store | publication:shares-changed | recovery:key-sharing-recovery |
| save-draft | user | — | publication:draft-changed | recovery:key-sharing-recovery |

| 发布 | 载荷 |
| --- | --- |
| shares-changed | 分享列表、待接受列表与配额变化 |
| draft-changed | 分享草稿变化 |

订阅与消费者：

| 订阅 | 消费者 | 建立/解除 | 快照/重放 | 清理 | 顺序 |
| --- | --- | --- | --- | --- | --- |
| card-pack-revision | consumer:card-pack | 卡包页出现时读取 AppStorage 修订号并注册监听 / 卡包页销毁时注销监听 | 首次加载完成后以当前修订号对齐 | 清除回调引用 | 按修订号单调递增应用 |
| manage-revision | consumer:manage-page | 管理页出现时读取 AppStorage 修订号并注册监听 / 管理页销毁时注销监听 | 首次加载完成后以当前修订号对齐 | 清除回调引用 | 按修订号单调递增应用 |
| setup-draft | consumer:setup-page | 设置页出现时读取草稿并注册草稿变化监听 / 设置页销毁时注销监听 | 首次读取草稿后以当前修订号对齐 | 清除回调引用 | 按修订号单调递增应用 |
| accept-revision | consumer:accept-page | 接受页出现时读取分享详情并注册修订号监听 / 接受页销毁时注销监听 | 首次加载完成后以当前修订号对齐 | 清除回调引用 | 按修订号单调递增应用 |

| 消费者 | 首次加载 | 更新 |
| --- | --- | --- |
| card-pack | initial-load:card-pack-load | publication:shares-changed |
| manage-page | initial-load:card-pack-load | publication:shares-changed |
| setup-page | initial-load:card-pack-load | publication:draft-changed |
| accept-page | initial-load:card-pack-load | publication:shares-changed |
| detail-page | initial-load:card-pack-load | publication:shares-changed |

失败与恢复：key-sharing-recovery

| 恢复关切 | 处理 |
| --- | --- |
| 策略 | 明确失败保留输入可重试；结果未知先按同幂等键查询或重试；模拟存储只代表车云测试替身 |
| 失败处理 | 明确失败保留输入与草稿并提示可重试；结果未知时按同幂等键查询或重试，不允许改参数；账号切换与退出登录清草稿与页面状态 |
| 重试 | 明确失败后才允许改参数并生成新键；结果未知保持原请求、原主体与原参数，直到查询证明终结 |
| 持久化失败 | 模拟存储写入失败时保留内存态并提示重试，不静默丢弃；真实网关接入后由车云保证幂等与持久化 |
| 进程重建 | 应用被杀后重进，仅合成测试模式从夹具重建同账号草稿与在途同键；生产重启无保护记录时先向车云核对，无法确认则停止补发 |

生命周期：

全表共同覆盖裁决：已覆盖。

| 场景 | 依据 |
| --- | --- |
| 冷启动 | view:development/node:key-sharing-repository |
| 页面挂载 | view:development/node:key-sharing-manage-page |
| 页面卸载 | view:development/node:key-sharing-setup-page |
| 账号切换 | view:development/node:key-sharing-account-scope；view:development/node:key-sharing-draft-store |
| 进程重建 | view:development/node:key-sharing-draft-store；view:development/node:key-sharing-mock-store |

验证关注：[AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32)；[AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)；[AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36)；[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37)

未记录：触发；持久化；时机；快照/语义；发布；消费语义；处理。

内容承载于：[key-sharing-state](#design-766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d7374617465) · 契约设计

#### 施工状态与有序步骤

状态 分享状态、草稿与测试替身记录；持有者 KeySharingRepository；作用域 当前账号作用域；责任方 未记录

| 顺序 | 行为 |
| --- | --- |
| 1 | 页面进入时按账号作用域加载当前账号的分享与草稿状态 |
| 2 | 创建、接受或撤销后写入模拟存储并递增发布修订号 |
| 3 | 页面按修订号刷新，不轮询 |

生命周期触发：—

### C 完整验收

内容承载于：[车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d39"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d3231"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d3334"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-9 | P0 / — | 未登录或没有车钥匙的用户看不到分享入口 | 1. 以未登录账号打开卡包页，观察是否有分享入口<br>2. 以已登录但无车主钥匙的账号打开卡包页，观察是否有分享入口<br>3. 以已登录且有车主钥匙的账号打开卡包页，观察分享入口 | 前两种账号不出现分享入口；第三种出现车主钥匙卡与分享入口 | 单测与真机；UT：入口门槛由登录态与车主钥匙存在性共同决定；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-entry |
| AC-21 | P0 / — | 车主钥匙卡不显示完整账号，未登录或无钥匙不显示 | 1. 检查车主卡上的车主标识<br>2. 以未登录与无钥匙账号打开卡包 | 只显示脱敏标识；未登录或无钥匙不出现卡片 | 单测与真机；UT：入口隐私与门槛；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-34 | P1 / — | 车主卡与待接受卡方向性参数在 RTL 下正确镜像 | 1. 切阿语检查卡片布局与箭头<br>2. 检查代码没有 left/right 方向参数 | 卡片与箭头随语言镜像 | 单测与真机；UT：RTL 适配；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3130"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3135"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3139"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3331"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-1 | P0 / — | 三项选齐后发出，对方收到待接受的钥匙 | 1. 以有车主钥匙的账号进入分享设置<br>2. 选家庭成员、全功能与 30 天，点发出<br>3. 查看分享管理列表与模拟待接受列表 | 创建成功并进入分享管理；列表出现待接受；模拟被分享账号的待接受列表出现同一条；真实跨设备与推送另验，不计入本次已验 | 单测与真机；UT：创建成功后的状态与列表刷新；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-owner-share；cu-key-sharing/pred-cloud-contract；cu-key-sharing/pred-recovery |
| AC-4 | P0 / — | 生效加待接受合计到 5 后不能再发起，能看到原因 | 1. 让模拟仓储有 4 条生效或待接受分享<br>2. 进入分享设置并发出第 5 条<br>3. 再进入分享设置并尝试发出第 6 条 | 第 5 条成功；第 6 条发送不可用并显示配额原因 | 单测与真机；UT：配额按生效加待接受合计判定；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-owner-share |
| AC-6 | P0 / — | 发起途中退出或断网，回来接着办，不会发出第二条 | 1. 设置页选齐后离开页面或断网。合成夹具另测关闭再打开钱包进程<br>2. 重新进入分享设置<br>3. 使用同一幂等键重试并观察分享列表条数 | 同进程恢复原选择和同一幂等键；合成夹具跨重启重建同一请求，重试只留一条。生产无原键与权威查询时停发。 | 单测与真机；UT：同进程续办和合成夹具跨进程同键复用；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-owner-share；cu-key-sharing/pred-recovery |
| AC-10 | P1 / — | 开关关闭后不能发起新分享，已生效的分享不受影响 | 1. 将分享开关置为关闭<br>2. 观察车主钥匙卡的分享入口与分享管理页<br>3. 打开一条已生效分享 | 不能发起新分享；分享管理仍可查看与撤销已生效分享 | 单测与真机；UT：开关只挡新增，不挡既有管理；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-entry |
| AC-11 | P0 / — | 选家庭成员时全功能可选；换成其他联系人后全功能不再可选，已选全功能要重选；换回家庭成员又可选 | 1. 选家庭成员，选全功能<br>2. 换成其他联系人，观察权限区<br>3. 换回家庭成员，观察权限区 | 其他联系人只给仅解闭锁且清空全功能；换回家成员后全功能恢复可选 | 单测与真机；UT：权限随对象重新查询，旧选择不作数；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-owner-share |
| AC-15 | P1 / — | 进入设置页只查询一次配额与权限，不轮询 | 1. 进入设置页统计配额与权限查询次数<br>2. 停留观察没有定时查询 | 每次进入只查询一次；换对象时按对象重新查询一次 | 单元测试；UT：查询频次 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-19 | P1 / — | 发出按钮重复触发不产生第二条分享 | 1. 连续快速点发出<br>2. 检查分享列表条数 | 只出现一条待接受分享 | 单元测试；UT：发出防重 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-31 | P1 / — | 设置页方向性参数与文本对齐在 RTL 下正确镜像 | 1. 切阿语检查三段布局与文本对齐<br>2. 检查代码没有 left/right 方向参数 | 布局与文本随语言镜像，没有硬编码左右 | 单测与真机；UT：RTL 适配；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d33"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d3332"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-3 | P0 / — | 72 小时未接受自动作废，列表可见，可重新发起 | 1. 让模拟待接受分享的接受截止早于当前时间<br>2. 重新进入分享管理 | 状态显示已作废；条目可见；重发入口可用 | 单测与真机；UT：作废由服务端状态返回，不由端侧计时器本地改状态；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-grantee-accept |
| AC-5 | P0 / — | 对方在线立即失效；离线的 48 小时内收回对方设备上的卡片，期间车辆侧自车云确认受理撤销起就拒绝这把钥匙 | 1. 对一条生效分享发起撤销，模拟对方在线<br>2. 对另一条生效分享发起撤销，模拟对方离线<br>3. 观察状态、宽限时间与车辆侧拒绝记录 | 在线显示已撤销；离线显示撤销中与48 小时宽限说明；车辆侧自车云确认受理撤销起记录拒绝 | 单测与真机；UT：客户端使用响应 graceHours，不硬编码；用户已裁决演示按 48 小时；车辆侧自车云确认受理撤销起拒绝；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-manage-revoke |
| AC-7 | P0 / — | 列表状态与实际一致：待接受、生效、已作废、已到期、撤销中、已撤销 | 1. 构造六种状态的模拟分享<br>2. 打开分享管理逐条核对状态与可用操作 | 六种状态展示正确，撤销与重发入口只出现在应有状态 | 单测与真机；UT：六状态映射与操作可用性；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-manage-revoke |
| AC-32 | P1 / — | 管理页方向性参数与文本对齐在 RTL 下正确镜像 | 1. 切阿语检查列表与操作按钮对齐<br>2. 检查代码没有 left/right 方向参数 | 列表与操作随语言镜像，没有硬编码左右 | 单测与真机；UT：RTL 适配；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[接受页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d3333"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-2 | P0 / — | 对方接受后钥匙可用，权限与车主所选一致 | 1. 以被分享人打开一条待接受分享的接受页<br>2. 点添加到钱包<br>3. 打开共享钥匙卡片详情核对权限与有效期 | 接受成功进入卡包；详情权限与有效期与分享一致；权限外操作不出现；真实凭据签发与车控另验 | 单测与真机；UT：接受结果、凭据状态与权限展示一致；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-grantee-accept；cu-key-sharing/pred-cloud-contract |
| AC-33 | P1 / — | 接受页方向性参数与文本对齐在 RTL 下正确镜像，深色与大字体可读 | 1. 切阿语检查信息卡与主按钮<br>2. 切深色与最大字体检查可读可点 | 布局随语言镜像；深色与大字体下信息与按钮可见可用 | 单测与真机；UT：RTL、深色与大字体；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[共享钥匙详情](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d70616765) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d706167652f63726974657269613a41432d3335"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-35 | P1 / — | 共享钥匙详情在 RTL、深色与大字体下可读可点 | 1. 切阿语、深色与最大字体检查权限与有效期<br>2. 检查代码没有 left/right 方向参数 | 布局镜像，信息可读，操作可点 | 单测与真机；UT：RTL、深色与大字体；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d38"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3132"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3133"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3134"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3138"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3230"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d31"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d33"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d34"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-8 | P0 / — | 全程页面与记录不出现对方完整账号或手机号 | 1. 在设置、管理、接受与详情页检查被分享人/车主标识<br>2. 检查 Logger 与事件参数<br>3. 检查内存草稿和仅测试使用的合成落盘字段 | 页面与记录只出现昵称与 MaskUtil 脱敏后的账号；日志、事件与草稿不含完整账号或手机号 | 单测与真机；UT：展示、日志、事件与测试夹具四个出口分别排除敏感值；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | cu-key-sharing/pred-privacy |
| AC-12 | P1 / — | 新增契约不改既有字段，未知权限与状态值按契约错误处理 | 1. 用已知与未知 permissionLevel 调创建接口<br>2. 用已知与未知 status 调列表归一化 | 已知值正常映射；未知值返回可识别错误并保留原值用于提示 | 单元测试；UT：新契约兼容与未知值处理 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-13 | P1 / — | 不新增或修改车云错误码 | 1. 核对契约转写与服务调用<br>2. 用现有错误码触发失败 | 旧错误码编号与含义不变；端侧只做分类提示 | 单元测试；UT：错误码兼容 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-14 | P1 / — | 配额、列表与待接受只在页面进入时查询一次，不轮询 | 1. 进入卡包页与管理页，统计仓储查询次数<br>2. 停留一段时间，确认没有定时查询 | 每次进入只查询一次；没有后台轮询 | 单元测试；UT：查询频次 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-18 | P1 / — | 创建、接受与撤销重复触发不产生第二次副作用 | 1. 快速重复点发出、接受与撤销<br>2. 检查分享列表与接受记录条数 | 只产生一次创建、一次接受与一次撤销 | 单元测试；UT：重复触发防重 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-20 | P0 / — | 页面、日志、事件与草稿展示均排除完整账号与手机号 | 1. 检查页面上被分享人与车主标识<br>2. 检查 Logger 与事件参数<br>3. 检查内存草稿和仅测试环境的合成夹具 | 只出现昵称与脱敏账号；完整账号只在请求参数中出现 | 单元测试；UT：四个输出面脱敏 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

边界验收：

| BD | 优先级 | 异常场景 | 处理 | 可见结果/预期 | 分层/关注点 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- |
| BD-1 | P0 | 分别注入两种创建结果：① 车云已建立待接受关系，但创建响应丢失；② 车厂预签发明确拒绝，车云返回创建失败。 | ① 设置页显示确认中，保留原请求键和原参数，只许同键重试或权威查证；② 设置页显示失败并保留输入，车云回滚，收件方无新增邀请，关系无可见或半生效记录。 | 同键恢复成功只出现一条分享。模拟预签发明确失败时保留输入并提示失败，收件方无新增邀请，云侧无半生效关系；明确失败后才允许修改参数并生成新键。实际预签发失败由车厂云联调验。 | 单元测试；UT：单测覆盖该边界条件与结果 | 未登记直接谓词引用 |
| BD-2 | P1 | acceptKeySharing 返回 credentialStatus=failed、status=pending | 不改变分享关系；留在接受页提示可重试，使用同一 shareId | 分享仍为待接受；重试不产生新分享 | 单元测试；UT：单测覆盖该边界条件与结果 | 未登记直接谓词引用 |
| BD-3 | P1 | 配额接口返回 canShare=false | 发送按钮不可用，显示配额原因；不调用 createKeySharing | 用户看到原因，没有多余请求 | 单元测试；UT：单测覆盖该边界条件与结果 | 未登记直接谓词引用 |
| BD-4 | P1 | revokeKeySharing 返回 status=revoking 与 graceHours | 列表显示撤销中与48 小时宽限说明；车辆侧自车云确认受理撤销起拒绝 | 状态与实际一致，宽限窗内不显示已撤销 | 单元测试；UT：单测覆盖该边界条件与结果 | 未登记直接谓词引用 |

内容承载于：[分享草稿存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f7265) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f63726974657269613a41432d3137"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f63726974657269613a41432d3232"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-17 | P1 / — | 清除数据后仍可进入分享设置，是否允许提交由在途状态决定 | 1. 分别在确认没有在途、提交结果未知两种情况下清除应用数据并重进设置<br>2. 观察页面可达、草稿为空与发送按钮状态；未知场景不提供原键和权威查证 | 均可进入且无自动提交；确认无在途时允许新提交；未知且无原键、无查证时提示确认中并禁用发送 | 单测与真机；UT：清除数据恢复；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-22 | P0 / — | 草稿只留续办必需字段，按账号隔离并在退出登录与成功后清除 | 1. 检查内存草稿和测试夹具字段<br>2. 切换账号与退出登录后检查草稿<br>3. 发出成功后检查草稿 | 草稿不含完整账号与列表；账号间不可见；退出登录与成功后为空 | 单元测试；UT：草稿最小化与清理 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[分享事件](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3233"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3234"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3235"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3236"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3237"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-23 | P0 / — | 事件参数不带车牌、账号与位置 | 1. 触发四类事件并检查上报参数<br>2. 检查描述文本 | 事件只含车型类别、阶段与结果分类；描述不含完整账号或车牌 | 单元测试；UT：事件隐私 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-24 | P1 / — | 失败时有可定位的本地记录，定位信息随事件描述带 | 1. 触发创建、接受与撤销失败<br>2. 检查 Logger 与事件描述 | 失败上下文可定位；没有重复的定位事件 | 单元测试；UT：定位记录 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-25 | P0 / — | 四类事件按流程与结果落点，同点位同次尝试只报一次 | 1. 先注入超时、同键重试、晚到回调与回读，再构造明确失败后主动重试<br>2. 逐点核同一操作只结算一次；明确失败和后续主动尝试各按本次结果结算 | 同一未决操作的同键重试、晚到回调和权威回读只结算一个终态；收到明确失败后用户主动再次提交，才记录新尝试 | 单元测试；UT：统计点覆盖与去重 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-26 | P1 / — | 事件字段含义与取值来源符合项目协议 | 1. 检查事件 ID、内码、结果分类、描述与外码来源<br>2. 对照 KeySharingChartCodes | 字段有来源；缺席条件明确；不编造外码 | 单元测试；UT：字段映射 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-27 | P1 / — | 新增事件与内码唯一登记，不改既有含义 | 1. 检查 KeySharingChartCodes 与 WalletHAEventID<br>2. 核对没有修改既有事件 | 新事件唯一；既有事件含义与消费方兼容 | 单元测试；UT：事件登记 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[分享资源与主题](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3136"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3238"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3239"></a>
<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3330"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-16 | P1 / — | 新增资源体积可量化，不新增图片与 SDK | 1. 统计新增字符串条数与体积<br>2. 核对没有新增图片与 SDK 依赖 | 新增字符串约 40 条且总体积可量化；图片与 SDK 增量为零 | 单元测试；UT：包体增量 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-28 | P1 / — | 图标复用系统 SymbolGlyph，不新引入图片 | 1. 检查新页面图标来源<br>2. 核对资源目录没有新增图片 | 全部使用系统图标；资源目录没有新增图片 | 单测与真机；UT：图片复用；device：在真机走查对应页面与状态，核对可见结果与错误提示。 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-29 | P1 / — | 新增文案按中文原文建条目，中英文齐备 | 1. 核对 string.json 新增条目与页面引用<br>2. 核对英文资源 | 没有用户可见中文字面量；新增条目中英文齐备 | 单元测试；UT：字符串复用与翻译 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-30 | P1 / — | 新增文案形成待翻译字符串清单并跟踪回稿 | 1. 对照 string.json diff 与清单<br>2. 检查清单状态 | 每条新增或修改文案都在清单内；回稿合入状态可查 | 单元测试；UT：翻译清单闭环 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

### D 全部用例分支与界面调用

<a id="design-75693a766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d73746174652f75632d6f776e65722d7368617265"></a>
#### 用例 uc-owner-share 的界面与交互

内容承载于：[key-sharing-state](#design-766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d7374617465) · 用例设计

| 界面/交互 | 职责 | 用户动作与调用 |
| --- | --- | --- |
| KeySharingSetupPage | 入口 | 无 |

未记录：订阅。

<a id="design-75693a766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d73746174652f75632d6772616e7465652d616363657074"></a>
#### 用例 uc-grantee-accept 的界面与交互



| 界面/交互 | 职责 | 用户动作与调用 |
| --- | --- | --- |
| KeySharingAcceptPage | 过程 | 无 |

未记录：订阅。

<a id="design-75693a766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d73746174652f75632d6d616e6167652d7265766f6b65"></a>
#### 用例 uc-manage-revoke 的界面与交互



| 界面/交互 | 职责 | 用户动作与调用 |
| --- | --- | --- |
| KeySharingManagePage | 过程 | 无 |

未记录：订阅。

#### 用例、数据边界与分支



#### 用例 uc-owner-share

车主从车主钥匙卡进入分享设置，选对象、权限与有效期，配额允许时带幂等标识发出。

编排入口：KeySharingRepository；文件 未记录

| 状态集合 |
| --- |
| editing |
| submitting |
| success |
| failed |
| unknown |

阶段流转（展示基准：br-owner-share-success；基准已出现的边不标标签，其余边标分支，完整来源见下方分支表）：

```mermaid
flowchart TD
  p1["editing"]
  p2["submitting"]
  p3["success"]
  p4["failed"]
  p5["unknown"]
  p1 --> p2
  p2 --> p3
  p2 -->|br-owner-share-unknown| p5
  p5 -->|br-owner-share-unknown| p3
```

界面职责、动作、调用与订阅见 [用例 uc-owner-share 的交互表](#design-75693a766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d73746174652f75632d6f776e65722d7368617265)。

主路径及分支去向：

| 分支 | 条件 | 关联验收 |
| --- | --- | --- |
| br-owner-share-success | 家庭成员全功能 30 天且配额允许 | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34) |
| br-owner-share-quota | 配额已满 | [AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34) |
| br-owner-share-unknown | 创建结果未知后同键重试 | [AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36) |

**分支 br-owner-share-success 的行为与去向**

| 关切 | 声明内容 |
| --- | --- |
| 动作顺序 | — |
| 阶段去向 | editing；submitting；success |
| 端口调用 | — |
| 预期状态 | — |
| 不得调用 | — |

**分支 br-owner-share-quota 的行为与去向**

| 关切 | 声明内容 |
| --- | --- |
| 动作顺序 | — |
| 阶段去向 | editing |
| 端口调用 | — |
| 预期状态 | — |
| 不得调用 | — |

**分支 br-owner-share-unknown 的行为与去向**

| 关切 | 声明内容 |
| --- | --- |
| 动作顺序 | — |
| 阶段去向 | editing；submitting；unknown；success |
| 端口调用 | — |
| 预期状态 | — |
| 不得调用 | — |

未记录：动作顺序（声明内容）；端口调用（声明内容）；预期状态（声明内容）；不得调用（声明内容）。

#### 用例 uc-grantee-accept

被分享人从待接受入口打开接受页，添加到钱包；凭据失败保持待接受。

编排入口：KeySharingRepository；文件 未记录

| 状态集合 |
| --- |
| pending |
| accepting |
| active |
| failed |

阶段流转（展示基准：br-grantee-accept-success；基准已出现的边不标标签，其余边标分支，完整来源见下方分支表）：

```mermaid
flowchart TD
  p1["pending"]
  p2["accepting"]
  p3["active"]
  p4["failed"]
  p1 --> p2
  p2 --> p3
  p2 -->|br-grantee-accept-fail| p4
  p4 -->|br-grantee-accept-fail| p2
```

界面职责、动作、调用与订阅见 [用例 uc-grantee-accept 的交互表](#design-75693a766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d73746174652f75632d6772616e7465652d616363657074)。

主路径及分支去向：

| 分支 | 条件 | 关联验收 |
| --- | --- | --- |
| br-grantee-accept-success | 凭据签发成功 | [AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32) |
| br-grantee-accept-fail | 凭据签发失败后重试 | [AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32) |

**分支 br-grantee-accept-success 的行为与去向**

| 关切 | 声明内容 |
| --- | --- |
| 动作顺序 | — |
| 阶段去向 | pending；accepting；active |
| 端口调用 | — |
| 预期状态 | — |
| 不得调用 | — |

**分支 br-grantee-accept-fail 的行为与去向**

| 关切 | 声明内容 |
| --- | --- |
| 动作顺序 | — |
| 阶段去向 | pending；accepting；failed；accepting；active |
| 端口调用 | — |
| 预期状态 | — |
| 不得调用 | — |

未记录：动作顺序（声明内容）；端口调用（声明内容）；预期状态（声明内容）；不得调用（声明内容）。

#### 用例 uc-manage-revoke

车主看待状态，撤销在线立即失效、离线 48 小时宽限，已作废可重发。

编排入口：KeySharingRepository；文件 未记录

| 状态集合 |
| --- |
| pending |
| active |
| revoking |
| revoked |
| voided |
| expired |

阶段流转（展示基准：br-manage-revoke-online；基准已出现的边不标标签，其余边标分支，完整来源见下方分支表）：

```mermaid
flowchart TD
  p1["pending"]
  p2["active"]
  p3["revoking"]
  p4["revoked"]
  p5["voided"]
  p6["expired"]
  p2 --> p4
  p2 -->|br-manage-revoke-offline| p3
  p3 -->|br-manage-revoke-offline| p4
  p5 -->|br-manage-resend| p1
```

界面职责、动作、调用与订阅见 [用例 uc-manage-revoke 的交互表](#design-75693a766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d73746174652f75632d6d616e6167652d7265766f6b65)。

主路径及分支去向：

| 分支 | 条件 | 关联验收 |
| --- | --- | --- |
| br-manage-revoke-online | 对方在线撤销 | [AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)；[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37) |
| br-manage-revoke-offline | 对方离线撤销 | [AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)；[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37) |
| br-manage-resend | 已作废重发 | [AC-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d33) |

**分支 br-manage-revoke-online 的行为与去向**

| 关切 | 声明内容 |
| --- | --- |
| 动作顺序 | — |
| 阶段去向 | active；revoked |
| 端口调用 | — |
| 预期状态 | — |
| 不得调用 | — |

**分支 br-manage-revoke-offline 的行为与去向**

| 关切 | 声明内容 |
| --- | --- |
| 动作顺序 | — |
| 阶段去向 | active；revoking；revoked |
| 端口调用 | — |
| 预期状态 | — |
| 不得调用 | — |

**分支 br-manage-resend 的行为与去向**

| 关切 | 声明内容 |
| --- | --- |
| 动作顺序 | — |
| 阶段去向 | voided；pending |
| 端口调用 | — |
| 预期状态 | — |
| 不得调用 | — |

未记录：动作顺序（声明内容）；端口调用（声明内容）；预期状态（声明内容）；不得调用（声明内容）。

### E 施工精确映射

#### 声明文件（完整施工写集）

<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f436172645061636b506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4f776e65724b6579436172642e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f50656e64696e675368617265436172642e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4b657953686172696e67436f6e7374616e74732e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f737472696e672e6a736f6e"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f636f6c6f722e6a736f6e"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4b657953686172696e675365747570506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4b657953686172696e67436f6e746163745069636b657253686565742e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4b657953686172696e675065726d697373696f6e4f7074696f6e732e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4b657953686172696e6756616c69646974795069636b65722e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f536861726544726166742e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4772616e7465655065726d697373696f6e2e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4b657953686172696e674d616e616765506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f53686172655265636f7264526f772e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4b657953686172696e67416363657074506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f5368617265644b65792e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f5368617265644b657944657461696c506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4b657953686172696e675265706f7369746f72792e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172654c6973744974656d2e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172655265636f72642e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f7574696c732f4b657953686172696e674d61736b2e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f536861726553756d6d6172792e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f536861726551756f74612e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4f776e65724b65792e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172696e67456e756d732e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4b657953686172696e674d6f636b53746f72652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4b657953686172696e67447261667453746f72652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f68612f4b657953686172696e674368617274436f6465732e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f68612f4b657953686172696e674576656e74732e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f666c6f61742e6a736f6e"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f6461726b2f656c656d656e742f636f6c6f722e6a736f6e"></a>
<a id="design-66696c653a30312d50726f647563742f50686f6e652f7372632f6d61696e2f6574732f70616765732f696e6465782e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f696e6465782e657473"></a>
<a id="design-66696c653a30342d427573696e657373426173652f4163636f756e744d616e616765722f7372632f6d61696e2f6574732f646f6d61696e2f736572766963652f4163636f756e74536572766963652e657473"></a>
<a id="design-66696c653a30342d427573696e657373426173652f4163636f756e744d616e616765722f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4163636f756e74436f6e7374616e74732e657473"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d70616765"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d6f636b2d73746f7265"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f7265"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6e617669676174696f6e"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636f756e742d73636f7065"></a>
| 文件 | 声明目标 |
| --- | --- |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets | [车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264) |
| 02-Feature/WalletMain/src/main/ets/presentation/components/OwnerKeyCard.ets | [车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264) |
| 02-Feature/WalletMain/src/main/ets/presentation/components/PendingShareCard.ets | [车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264) |
| 02-Feature/WalletMain/src/main/ets/shared/constant/KeySharingConstants.ets | [车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264)；[分享草稿存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f7265) |
| 02-Feature/WalletMain/src/main/resources/base/element/string.json | [车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264)；[分享资源与主题](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573) |
| 02-Feature/WalletMain/src/main/resources/base/element/color.json | [车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264)；[分享资源与主题](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573) |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/KeySharingSetupPage.ets | [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) |
| 02-Feature/WalletMain/src/main/ets/presentation/components/KeySharingContactPickerSheet.ets | [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) |
| 02-Feature/WalletMain/src/main/ets/presentation/components/KeySharingPermissionOptions.ets | [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) |
| 02-Feature/WalletMain/src/main/ets/presentation/components/KeySharingValidityPicker.ets | [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) |
| 02-Feature/WalletMain/src/main/ets/data/model/ShareDraft.ets | [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) |
| 02-Feature/WalletMain/src/main/ets/data/model/GranteePermission.ets | [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765)；[分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/KeySharingManagePage.ets | [分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765) |
| 02-Feature/WalletMain/src/main/ets/presentation/components/ShareRecordRow.ets | [分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765) |
| 02-Feature/WalletMain/src/main/ets/data/model/KeyShare.ets | [分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765)；[分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/KeySharingAcceptPage.ets | [接受页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765) |
| 02-Feature/WalletMain/src/main/ets/data/model/SharedKey.ets | [接受页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765)；[共享钥匙详情](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d70616765)；[分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/SharedKeyDetailPage.ets | [共享钥匙详情](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d70616765) |
| 02-Feature/WalletMain/src/main/ets/data/repository/KeySharingRepository.ets | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279)；[分享事件](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473) |
| 02-Feature/WalletMain/src/main/ets/data/model/KeyShareListItem.ets | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/data/model/KeyShareRecord.ets | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/shared/utils/KeySharingMask.ets | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/data/model/ShareSummary.ets | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/data/model/ShareQuota.ets | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/data/model/OwnerKey.ets | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/data/model/KeySharingEnums.ets | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/data/repository/KeySharingMockStore.ets | [模拟车云状态存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d6f636b2d73746f7265) |
| 02-Feature/WalletMain/src/main/ets/data/repository/KeySharingDraftStore.ets | [分享草稿存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f7265) |
| 02-Feature/WalletMain/src/main/ets/shared/ha/KeySharingChartCodes.ets | [分享事件](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473) |
| 02-Feature/WalletMain/src/main/ets/shared/ha/KeySharingEvents.ets | [分享事件](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473) |
| 02-Feature/WalletMain/src/main/resources/base/element/float.json | [分享资源与主题](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573) |
| 02-Feature/WalletMain/src/main/resources/dark/element/color.json | [分享资源与主题](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573) |
| 01-Product/Phone/src/main/ets/pages/index.ets | [分享路由登记](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6e617669676174696f6e) |
| 02-Feature/WalletMain/src/main/ets/index.ets | [分享路由登记](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6e617669676174696f6e) |
| 04-BusinessBase/AccountManager/src/main/ets/domain/service/AccountService.ets | [账号作用域](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636f756e742d73636f7065) |
| 04-BusinessBase/AccountManager/src/main/ets/shared/constant/AccountConstants.ets | [账号作用域](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636f756e742d73636f7065) |

#### 文件用途与已声明关联

| 文件 | 已声明用途或关联 |
| --- | --- |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f436172645061636b506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/components/OwnerKeyCard.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4f776e65724b6579436172642e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/components/PendingShareCard.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f50656e64696e675368617265436172642e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/shared/constant/KeySharingConstants.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4b657953686172696e67436f6e7374616e74732e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/resources/base/element/string.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f737472696e672e6a736f6e) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/resources/base/element/color.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f636f6c6f722e6a736f6e) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/KeySharingSetupPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4b657953686172696e675365747570506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/components/KeySharingContactPickerSheet.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4b657953686172696e67436f6e746163745069636b657253686565742e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/components/KeySharingPermissionOptions.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4b657953686172696e675065726d697373696f6e4f7074696f6e732e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/components/KeySharingValidityPicker.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4b657953686172696e6756616c69646974795069636b65722e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/data/model/ShareDraft.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f536861726544726166742e657473) | 声明模型：[ShareDraft](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a73686172652d64726166742f53686172654472616674) |
| [02-Feature/WalletMain/src/main/ets/data/model/GranteePermission.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4772616e7465655065726d697373696f6e2e657473) | 声明模型：[GranteePermission](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6772616e7465652d7065726d697373696f6e2f4772616e7465655065726d697373696f6e) |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/KeySharingManagePage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4b657953686172696e674d616e616765506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/components/ShareRecordRow.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f53686172655265636f7264526f772e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/data/model/KeyShare.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172652e657473) | 声明模型：[KeyShare](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6b65792d73686172652f4b65795368617265) |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/KeySharingAcceptPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4b657953686172696e67416363657074506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/data/model/SharedKey.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f5368617265644b65792e657473) | 声明模型：[SharedKey](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a7368617265642d6b65792f5368617265644b6579) |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/SharedKeyDetailPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f5368617265644b657944657461696c506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/data/repository/KeySharingRepository.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4b657953686172696e675265706f7369746f72792e657473) | 接口：[KeySharingRepository](#design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f4b657953686172696e675265706f7369746f7279) |
| [02-Feature/WalletMain/src/main/ets/data/model/KeyShareListItem.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172654c6973744974656d2e657473) | 声明模型：[KeyShareListItem](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6b65792d73686172652f4b657953686172654c6973744974656d) |
| [02-Feature/WalletMain/src/main/ets/data/model/KeyShareRecord.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172655265636f72642e657473) | 声明模型：[KeyShareRecord](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6b65792d73686172652f4b657953686172655265636f7264) |
| [02-Feature/WalletMain/src/main/ets/shared/utils/KeySharingMask.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f7574696c732f4b657953686172696e674d61736b2e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/data/model/ShareSummary.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f536861726553756d6d6172792e657473) | 声明模型：[ShareSummary](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a73686172652d71756f74612f536861726553756d6d617279) |
| [02-Feature/WalletMain/src/main/ets/data/model/ShareQuota.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f536861726551756f74612e657473) | 声明模型：[ShareQuota](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a73686172652d71756f74612f536861726551756f7461) |
| [02-Feature/WalletMain/src/main/ets/data/model/OwnerKey.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4f776e65724b65792e657473) | 声明模型：[OwnerKey](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6f776e65722d6b65792f4f776e65724b6579) |
| [02-Feature/WalletMain/src/main/ets/data/model/KeySharingEnums.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172696e67456e756d732e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/data/repository/KeySharingMockStore.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4b657953686172696e674d6f636b53746f72652e657473) | 接口：[KeySharingMockStore](#design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d6f636b2d73746f72652f4b657953686172696e674d6f636b53746f7265) |
| [02-Feature/WalletMain/src/main/ets/data/repository/KeySharingDraftStore.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4b657953686172696e67447261667453746f72652e657473) | 接口：[KeySharingDraftStore](#design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f4b657953686172696e67447261667453746f7265) |
| [02-Feature/WalletMain/src/main/ets/shared/ha/KeySharingChartCodes.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f68612f4b657953686172696e674368617274436f6465732e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/shared/ha/KeySharingEvents.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f68612f4b657953686172696e674576656e74732e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/resources/base/element/float.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f666c6f61742e6a736f6e) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/resources/dark/element/color.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f6461726b2f656c656d656e742f636f6c6f722e6a736f6e) | 未声明用途或接口/模型关联 |
| [01-Product/Phone/src/main/ets/pages/index.ets](#design-66696c653a30312d50726f647563742f50686f6e652f7372632f6d61696e2f6574732f70616765732f696e6465782e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/index.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f696e6465782e657473) | 未声明用途或接口/模型关联 |
| [04-BusinessBase/AccountManager/src/main/ets/domain/service/AccountService.ets](#design-66696c653a30342d427573696e657373426173652f4163636f756e744d616e616765722f7372632f6d61696e2f6574732f646f6d61696e2f736572766963652f4163636f756e74536572766963652e657473) | 接口：[AccountService](#design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636f756e742d73636f70652f4163636f756e7453657276696365) |
| [04-BusinessBase/AccountManager/src/main/ets/shared/constant/AccountConstants.ets](#design-66696c653a30342d427573696e657373426173652f4163636f756e744d616e616765722f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4163636f756e74436f6e7374616e74732e657473) | 未声明用途或接口/模型关联 |

<a id="design-756e69743a63752d6b65792d73686172696e67"></a>
#### cu-key-sharing

交付钱包端数字车钥匙分享的完整能力：车主发起、管理与撤销分享，被分享人接受与查看共享钥匙，以及草稿续办、配额、权限、开关、隐私与四类事件。

来源绑定：已绑定。

交付结果：

| 谓词 | 职责 | 交付语义 | 提供项 | 验证关注 |
| --- | --- | --- | --- | --- |
| pred-owner-share | 行为责任 | 车主可从车主钥匙卡发起分享，选对象、权限与有效期，配额允许时带幂等标识发出 | provide-key-sharing | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34)；[AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36)；[AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131) |
| pred-grantee-accept | 消费方 | 被分享人可从待接受入口打开接受页，添加到钱包，凭据失败保持待接受 | provide-key-sharing | [AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32)；[AC-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d33) |
| pred-manage-revoke | 主责 | 车主可按六状态查看分享，撤销在线立即失效、离线 48 小时宽限，已作废可重发 | provide-key-sharing | [AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)；[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37) |
| pred-cloud-contract | 契约责任 | 六个端云接口按契约调用，未知值保留并按错误提示 | provide-key-sharing | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32) |
| pred-recovery | 恢复责任 | 结果未知优先同幂等标识重试，真实查询待车云确认；重启可续办；换账号清除 | provide-key-sharing | [AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36)；[AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31) |
| pred-privacy | 行为责任 | 页面、日志、事件与草稿展示脱敏，短账号显示已绑定账号 | provide-key-sharing | [AC-8](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d38) |
| pred-entry | 行为责任 | 登录且有车主钥匙才显示入口；开关关闭只挡新增分享 | provide-key-sharing | [AC-9](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d39)；[AC-10](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3130) |

| 提供项 | 交付说明 |
| --- | --- |
| provide-key-sharing | 钱包端数字车钥匙分享的完整能力：发起、管理、撤销、接受、共享钥匙展示、草稿续办、配额、权限、开关、隐私与四类事件 |

显式依赖：

未声明上游依赖。

可修改模块：AccountManager；Phone；WalletMain。

| 修改责任方 | 写入范围 | 设计引用 |
| --- | --- | --- |
| 端侧开发 | [CardPackPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f436172645061636b506167652e657473)；planned:02-Feature/WalletMain/src/main/ets/presentation/components/OwnerKeyCard.ets；planned:02-Feature/WalletMain/src/main/ets/presentation/components/PendingShareCard.ets；planned:02-Feature/WalletMain/src/main/ets/shared/constant/KeySharingConstants.ets；[string.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f737472696e672e6a736f6e)；[color.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f636f6c6f722e6a736f6e) | view:development/node:key-sharing-owner-card |
| 端侧开发 | planned:02-Feature/WalletMain/src/main/ets/presentation/pages/KeySharingSetupPage.ets；planned:02-Feature/WalletMain/src/main/ets/presentation/components/KeySharingContactPickerSheet.ets；planned:02-Feature/WalletMain/src/main/ets/presentation/components/KeySharingPermissionOptions.ets；planned:02-Feature/WalletMain/src/main/ets/presentation/components/KeySharingValidityPicker.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/ShareDraft.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/GranteePermission.ets | view:development/node:key-sharing-setup-page |
| 端侧开发 | planned:02-Feature/WalletMain/src/main/ets/presentation/pages/KeySharingManagePage.ets；planned:02-Feature/WalletMain/src/main/ets/presentation/components/ShareRecordRow.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/KeyShare.ets | view:development/node:key-sharing-manage-page |
| 端侧开发 | planned:02-Feature/WalletMain/src/main/ets/presentation/pages/KeySharingAcceptPage.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/SharedKey.ets | view:development/node:key-sharing-accept-page |
| 端侧开发 | planned:02-Feature/WalletMain/src/main/ets/presentation/pages/SharedKeyDetailPage.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/SharedKey.ets | view:development/node:key-sharing-shared-detail-page |
| 端侧开发 | planned:02-Feature/WalletMain/src/main/ets/data/repository/KeySharingRepository.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/KeyShare.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/KeyShareListItem.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/KeyShareRecord.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/ShareSummary.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/ShareQuota.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/GranteePermission.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/OwnerKey.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/SharedKey.ets；planned:02-Feature/WalletMain/src/main/ets/data/model/KeySharingEnums.ets；planned:02-Feature/WalletMain/src/main/ets/shared/utils/KeySharingMask.ets | view:development/node:key-sharing-repository |
| 端侧开发 | planned:02-Feature/WalletMain/src/main/ets/data/repository/KeySharingDraftStore.ets；planned:02-Feature/WalletMain/src/main/ets/shared/constant/KeySharingConstants.ets | view:development/node:key-sharing-draft-store |
| 端侧开发 | planned:02-Feature/WalletMain/src/main/ets/data/repository/KeySharingMockStore.ets | view:development/node:key-sharing-mock-store |
| 端侧开发 | planned:02-Feature/WalletMain/src/main/ets/shared/ha/KeySharingChartCodes.ets；planned:02-Feature/WalletMain/src/main/ets/shared/ha/KeySharingEvents.ets；planned:02-Feature/WalletMain/src/main/ets/data/repository/KeySharingRepository.ets | view:development/node:key-sharing-events |
| 端侧开发 | [string.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f737472696e672e6a736f6e)；[color.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f636f6c6f722e6a736f6e)；[float.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f666c6f61742e6a736f6e)；planned:02-Feature/WalletMain/src/main/resources/dark/element/color.json | view:development/node:key-sharing-resources |
| 端侧开发（宿主路由） | [index.ets](#design-66696c653a30312d50726f647563742f50686f6e652f7372632f6d61696e2f6574732f70616765732f696e6465782e657473)；[index.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f696e6465782e657473) | view:development/node:key-sharing-navigation |
| 端侧开发（账号） | [AccountService.ets](#design-66696c653a30342d427573696e657373426173652f4163636f756e744d616e616765722f7372632f6d61696e2f6574732f646f6d61696e2f736572766963652f4163636f756e74536572766963652e657473)；[AccountConstants.ets](#design-66696c653a30342d427573696e657373426173652f4163636f756e744d616e616765722f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4163636f756e74436f6e7374616e74732e657473) | view:development/node:key-sharing-account-scope |

保留约束：

| 说明 | 依据 |
| --- | --- |
| 分享关系与状态真源在车云；钱包每次进页重拉，不缓存真实列表。 | AC-7；decision:revoke-grace-parameter |
| 车辆侧自撤销发起即拒绝；48 小时只影响设备卡片收回；长期离线强制下线待车厂结论。 | AC-5 |
| 开关关闭只挡新增分享，既有分享仍可查看、撤销与使用。 | AC-10 |
| 草稿与测试替身按账号隔离，换账号清除，不跨账号带出。 | AC-6 |

安全中间态：先落模型、仓储、草稿与模拟存储，再接页面、入口与路由；开关默认关闭，未完成前不出现分享入口；每步编译通过，旧卡包、账号与路由行为不变。
构建：cwd=framework/harness npm run compile -- --project-root &lt;root&gt; --json；兼容：AC-9；AC-10；恢复：[AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36)；[AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)

设计与执行阻塞项：无。

设计引用：

- [车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264)
- [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765)
- [分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765)
- [接受页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765)
- [共享钥匙详情](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d70616765)
- [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279)
- [分享草稿存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f7265)
- [模拟车云状态存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d6f636b2d73746f7265)
- [分享事件](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473)
- [分享资源与主题](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573)
- [分享路由登记](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6e617669676174696f6e)
- [账号作用域](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636f756e742d73636f7065)
- [分享](#design-766965773a6c6f676963616c2f6e6f64653a6b65792d7368617265)
- [分享草稿](#design-766965773a6c6f676963616c2f6e6f64653a73686172652d6472616674)
- [分享配额](#design-766965773a6c6f676963616c2f6e6f64653a73686172652d71756f7461)
- [对象权限](#design-766965773a6c6f676963616c2f6e6f64653a6772616e7465652d7065726d697373696f6e)
- [车主钥匙](#design-766965773a6c6f676963616c2f6e6f64653a6f776e65722d6b6579)
- [共享钥匙](#design-766965773a6c6f676963616c2f6e6f64653a7368617265642d6b6579)
- [车主发起分享](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6f776e65722d7368617265)
- [被分享人接受](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6772616e7465652d616363657074)
- [车主管理并撤销](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6d616e6167652d7265766f6b65)
- [钱包客户端](#design-766965773a6465706c6f796d656e742f6e6f64653a77616c6c65742d686170)
- [key-sharing-state](#design-766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d7374617465)
- [rel-owner-card](#design-72656c6174696f6e3a72656c2d6f776e65722d63617264)
- [rel-share-repo](#design-72656c6174696f6e3a72656c2d73686172652d7265706f)
- [rel-scenario-owner](#design-72656c6174696f6e3a72656c2d7363656e6172696f2d6f776e6572)
- [rel-scenario-grantee](#design-72656c6174696f6e3a72656c2d7363656e6172696f2d6772616e746565)
- [rel-setup-contract](#design-72656c6174696f6e3a72656c2d73657475702d636f6e7472616374)
- [rel-accept-contract](#design-72656c6174696f6e3a72656c2d6163636570742d636f6e7472616374)
- [key-sharing-create](#design-636f6e74726163743a6b65792d73686172696e672d637265617465)
- [key-sharing-accept](#design-636f6e74726163743a6b65792d73686172696e672d616363657074)
- [key-sharing-quota](#design-636f6e74726163743a6b65792d73686172696e672d71756f7461)
- [key-sharing-permission](#design-636f6e74726163743a6b65792d73686172696e672d7065726d697373696f6e)
- [key-sharing-revoke](#design-636f6e74726163743a6b65792d73686172696e672d7265766f6b65)
- [key-sharing-list](#design-636f6e74726163743a6b65792d73686172696e672d6c697374)
- [owner-entry-host](#design-6465636973696f6e3a6f776e65722d656e7472792d686f7374)
- [draft-persistence](#design-6465636973696f6e3a64726166742d70657273697374656e6365)
- [revoke-grace-parameter](#design-6465636973696f6e3a7265766f6b652d67726163652d706172616d65746572)
- [accept-entry-fallback](#design-6465636973696f6e3a6163636570742d656e7472792d66616c6c6261636b)
- [key-usage-simulation](#design-6465636973696f6e3a6b65792d75736167652d73696d756c6174696f6e)
- [event-metrics](#design-6465636973696f6e3a6576656e742d6d657472696373)
- [switch-gating](#design-6465636973696f6e3a7377697463682d676174696e67)
- [account-scope-source](#design-6465636973696f6e3a6163636f756e742d73636f70652d736f75726365)
- [mock-store-persistence](#design-6465636973696f6e3a6d6f636b2d73746f72652d70657273697374656e6365)
- [unknown-result-recovery](#design-6465636973696f6e3a756e6b6e6f776e2d726573756c742d7265636f76657279)
- [two-account-verification](#design-6465636973696f6e3a74776f2d6163636f756e742d766572696669636174696f6e)
- [short-account-display](#design-6465636973696f6e3a73686f72742d6163636f756e742d646973706c6179)
- [分享状态](#design-766965773a72756e74696d652f6e6f64653a6b65792d73686172696e672d7374617465)
- [open-boundaries](#design-6465636973696f6e3a6f70656e2d626f756e646172696573)

验证关注：[AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32)；[AC-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d33)；[AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34)；[AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)；[AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36)；[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37)；[AC-8](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d38)；[AC-9](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d39)；[AC-10](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3130)；[AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131)；[AC-12](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3132)；[AC-13](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3133)；[AC-14](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3134)；[AC-15](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3135)；[AC-16](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3136)；[AC-17](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f63726974657269613a41432d3137)；[AC-18](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3138)；[AC-19](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3139)；[AC-20](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3230)；[AC-21](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d3231)；[AC-22](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f63726974657269613a41432d3232)；[AC-23](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3233)；[AC-24](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3234)；[AC-25](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3235)；[AC-26](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3236)；[AC-27](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3237)；[AC-28](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3238)；[AC-29](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3239)；[AC-30](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3330)；[AC-31](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3331)；[AC-32](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d3332)；[AC-33](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d3333)；[AC-34](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d3334)；[AC-35](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d706167652f63726974657269613a41432d3335)

合并所得声明集合：

| 内容 | 本 CU 整体继承的编号/文件 |
| --- | --- |
| AC | [AC-9](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d39)；[AC-21](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d3231)；[AC-34](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d3334)；[AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34)；[AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36)；[AC-10](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3130)；[AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131)；[AC-15](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3135)；[AC-19](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3139)；[AC-31](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3331)；[AC-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d33)；[AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35)；[AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37)；[AC-32](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d3332)；[AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32)；[AC-33](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d3333)；[AC-35](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d706167652f63726974657269613a41432d3335)；[AC-8](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d38)；[AC-12](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3132)；[AC-13](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3133)；[AC-14](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3134)；[AC-18](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3138)；[AC-20](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3230)；[AC-17](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f63726974657269613a41432d3137)；[AC-22](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f63726974657269613a41432d3232)；[AC-23](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3233)；[AC-24](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3234)；[AC-25](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3235)；[AC-26](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3236)；[AC-27](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3237)；[AC-16](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3136)；[AC-28](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3238)；[AC-29](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3239)；[AC-30](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3330) |
| BD | [BD-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d31)；[BD-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32)；[BD-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d33)；[BD-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d34) |
| NFR | — |
| contracts.files 声明写集 | 36 个文件；[CardPackPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f436172645061636b506167652e657473)；[OwnerKeyCard.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4f776e65724b6579436172642e657473)；[PendingShareCard.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f50656e64696e675368617265436172642e657473)；[KeySharingConstants.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4b657953686172696e67436f6e7374616e74732e657473)；[string.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f737472696e672e6a736f6e)；[color.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f636f6c6f722e6a736f6e)；[KeySharingSetupPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4b657953686172696e675365747570506167652e657473)；[KeySharingContactPickerSheet.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4b657953686172696e67436f6e746163745069636b657253686565742e657473)；[KeySharingPermissionOptions.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4b657953686172696e675065726d697373696f6e4f7074696f6e732e657473)；[KeySharingValidityPicker.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f4b657953686172696e6756616c69646974795069636b65722e657473)；[ShareDraft.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f536861726544726166742e657473)；[GranteePermission.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4772616e7465655065726d697373696f6e2e657473)；[KeySharingManagePage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4b657953686172696e674d616e616765506167652e657473)；[ShareRecordRow.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f636f6d706f6e656e74732f53686172655265636f7264526f772e657473)；[KeyShare.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172652e657473)；[KeySharingAcceptPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4b657953686172696e67416363657074506167652e657473)；[SharedKey.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f5368617265644b65792e657473)；[SharedKeyDetailPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f5368617265644b657944657461696c506167652e657473)；[KeySharingRepository.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4b657953686172696e675265706f7369746f72792e657473)；[KeyShareListItem.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172654c6973744974656d2e657473)；[KeyShareRecord.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172655265636f72642e657473)；[KeySharingMask.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f7574696c732f4b657953686172696e674d61736b2e657473)；[ShareSummary.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f536861726553756d6d6172792e657473)；[ShareQuota.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f536861726551756f74612e657473)；[OwnerKey.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4f776e65724b65792e657473)；[KeySharingEnums.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f4b657953686172696e67456e756d732e657473)；[KeySharingDraftStore.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4b657953686172696e67447261667453746f72652e657473)；[KeySharingMockStore.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4b657953686172696e674d6f636b53746f72652e657473)；[KeySharingChartCodes.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f68612f4b657953686172696e674368617274436f6465732e657473)；[KeySharingEvents.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f68612f4b657953686172696e674576656e74732e657473)；[float.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f666c6f61742e6a736f6e)；[color.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f6461726b2f656c656d656e742f636f6c6f722e6a736f6e)；[index.ets](#design-66696c653a30312d50726f647563742f50686f6e652f7372632f6d61696e2f6574732f70616765732f696e6465782e657473)；[index.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f696e6465782e657473)；[AccountService.ets](#design-66696c653a30342d427573696e657373426173652f4163636f756e744d616e616765722f7372632f6d61696e2f6574732f646f6d61696e2f736572766963652f4163636f756e74536572766963652e657473)；[AccountConstants.ets](#design-66696c653a30342d427573696e657373426173652f4163636f756e744d616e616765722f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4163636f756e74436f6e7374616e74732e657473) |
| 用例 | uc-owner-share；uc-grantee-accept；uc-manage-revoke |

未记录：NFR（本 CU 整体继承的编号/文件）。

### F 需求追溯

#### 需求追溯总表

| 需求项 | 类型 | 原始来源 |
| --- | --- | --- |
| requirement:sharing-main | requirement | doc/features/ISSUE-206/.backups/local/RR/prd-聚合-v1.md#二、用户旅程 |
| requirement:grantee-accept | requirement | doc/features/ISSUE-206/.backups/local/UX/README-聚合-v1.md#一、接受页 |
| goal:share-adoption | goal | doc/features/ISSUE-206/.backups/local/RR/prd-聚合-v1.md#一、背景与目标 |
| invariant:product-rules | invariant | doc/features/ISSUE-206/.backups/local/RR/prd-聚合-v1.md#四、产品规则 |
| invariant:system-design | invariant | doc/features/ISSUE-206/.backups/local/SR/design-直接-v1.md#1. 整体协作 |
| requirement:acceptance-intent | requirement | doc/features/ISSUE-206/.backups/local/RR/prd-聚合-v1.md#六、验收意图 |
| high\_risk:open-boundaries | high\_risk | doc/features/ISSUE-206/.backups/local/RR/prd-聚合-v1.md#五、还没定的两件事 |

- requirement:sharing-main：[来源](../../../../doc/features/ISSUE-206/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v1.md#%E4%BA%8C%E3%80%81%E7%94%A8%E6%88%B7%E6%97%85%E7%A8%8B)
- requirement:grantee-accept：[来源](../../../../doc/features/ISSUE-206/.backups/local/UX/README-%E8%81%9A%E5%90%88-v1.md#%E4%B8%80%E3%80%81%E6%8E%A5%E5%8F%97%E9%A1%B5)
- goal:share-adoption：[来源](../../../../doc/features/ISSUE-206/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v1.md#%E4%B8%80%E3%80%81%E8%83%8C%E6%99%AF%E4%B8%8E%E7%9B%AE%E6%A0%87)
- invariant:product-rules：[来源](../../../../doc/features/ISSUE-206/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v1.md#%E5%9B%9B%E3%80%81%E4%BA%A7%E5%93%81%E8%A7%84%E5%88%99)
- invariant:system-design：[来源](../../../../doc/features/ISSUE-206/.backups/local/SR/design-%E7%9B%B4%E6%8E%A5-v1.md#1.%20%E6%95%B4%E4%BD%93%E5%8D%8F%E4%BD%9C)
- requirement:acceptance-intent：[来源](../../../../doc/features/ISSUE-206/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v1.md#%E5%85%AD%E3%80%81%E9%AA%8C%E6%94%B6%E6%84%8F%E5%9B%BE)
- high\_risk:open-boundaries：[来源](../../../../doc/features/ISSUE-206/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v1.md#%E4%BA%94%E3%80%81%E8%BF%98%E6%B2%A1%E5%AE%9A%E7%9A%84%E4%B8%A4%E4%BB%B6%E4%BA%8B)

| 需求项 | 蓝图登记地址 | 当前 CU 直接引用 |
| --- | --- | --- |
| requirement:sharing-main | [车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264) | cu-key-sharing |
| requirement:sharing-main | [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) | cu-key-sharing |
| requirement:sharing-main | [分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765) | cu-key-sharing |
| requirement:sharing-main | [车主发起分享](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6f776e65722d7368617265) | cu-key-sharing |
| requirement:sharing-main | [key-sharing-create](#design-636f6e74726163743a6b65792d73686172696e672d637265617465) | cu-key-sharing |
| requirement:grantee-accept | [接受页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765) | cu-key-sharing |
| requirement:grantee-accept | [共享钥匙详情](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d70616765) | cu-key-sharing |
| requirement:grantee-accept | [被分享人接受](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6772616e7465652d616363657074) | cu-key-sharing |
| requirement:grantee-accept | [key-sharing-accept](#design-636f6e74726163743a6b65792d73686172696e672d616363657074) | cu-key-sharing |
| goal:share-adoption | [分享事件](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473) | cu-key-sharing |
| goal:share-adoption | [event-metrics](#design-6465636973696f6e3a6576656e742d6d657472696373) | cu-key-sharing |
| invariant:product-rules | [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) | cu-key-sharing |
| invariant:product-rules | [分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765) | cu-key-sharing |
| invariant:product-rules | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) | cu-key-sharing |
| invariant:product-rules | [分享](#design-766965773a6c6f676963616c2f6e6f64653a6b65792d7368617265) | cu-key-sharing |
| invariant:system-design | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) | cu-key-sharing |
| invariant:system-design | [key-sharing-create](#design-636f6e74726163743a6b65792d73686172696e672d637265617465) | cu-key-sharing |
| invariant:system-design | [key-sharing-accept](#design-636f6e74726163743a6b65792d73686172696e672d616363657074) | cu-key-sharing |
| invariant:system-design | [revoke-grace-parameter](#design-6465636973696f6e3a7265766f6b652d67726163652d706172616d65746572) | cu-key-sharing |
| requirement:acceptance-intent | [分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765) | cu-key-sharing |
| requirement:acceptance-intent | [分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765) | cu-key-sharing |
| requirement:acceptance-intent | [接受页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765) | cu-key-sharing |
| requirement:acceptance-intent | [车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264) | cu-key-sharing |
| requirement:acceptance-intent | [分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279) | cu-key-sharing |
| high\_risk:open-boundaries | [open-boundaries](#design-6465636973696f6e3a6f70656e2d626f756e646172696573) | cu-key-sharing |
| high\_risk:open-boundaries | [reshare](#design-6761703a72657368617265) | 无 CU 直接引用 |
| high\_risk:open-boundaries | [force-offline](#design-6761703a666f7263652d6f66666c696e65) | 无 CU 直接引用 |

### G 质询、决定与稳定地址

<a id="reader-source-details"></a>
#### 读者说明完整来源

<a id="reader-guide-source-1"></a>
##### 为什么做分享

| 完整来源位置 |
| --- |
| /review\_summary/background |
| /review\_summary/problem |
| /review\_summary/goals |

图引用：未引用图

<a id="reader-guide-source-2"></a>
##### 术语与容易读混的对象

| 完整来源位置 |
| --- |
| /design\_views/0 |
| /review\_summary/summary |

图引用：未引用图

<a id="reader-guide-source-3"></a>
##### 三条用户旅程

| 完整来源位置 |
| --- |
| /design\_views/4/nodes/0 |
| /design\_views/4/nodes/1 |
| /design\_views/4/nodes/2 |

图引用：graph:journey-sharing

<a id="reader-guide-source-4"></a>
##### 端侧方案与责任边界

| 完整来源位置 |
| --- |
| /review\_summary/summary |
| /design\_views/2/nodes/5 |

图引用：graph:roles-sharing

<a id="reader-guide-source-5"></a>
##### 关键调用链

| 完整来源位置 |
| --- |
| /design\_views/1/runtime\_data\_flows/0 |

图引用：graph:sequence-create；graph:sequence-accept；graph:sequence-revoke

<a id="reader-guide-source-6"></a>
##### 数据、存储与账号隔离

| 完整来源位置 |
| --- |
| /data\_domains/0 |
| /story\_details/0 |
| /design\_views/2/nodes/6 |

图引用：未引用图

<a id="reader-guide-source-7"></a>
##### 关键取舍

| 完整来源位置 |
| --- |
| /decisions\_and\_gaps/decisions |

图引用：未引用图

<a id="reader-guide-source-8"></a>
##### 失败与恢复

| 完整来源位置 |
| --- |
| /design\_views/2/nodes/5/acceptance/boundaries |

图引用：未引用图

<a id="reader-guide-source-9"></a>
##### 质量与规约

| 完整来源位置 |
| --- |
| /quality\_attributes |

图引用：未引用图

<a id="reader-guide-source-10"></a>
##### 施工与外部依赖

| 完整来源位置 |
| --- |
| /design\_views/3 |
| /design\_views/2/nodes/8 |
| /design\_views/2/nodes/9 |

图引用：未引用图

<a id="reader-guide-source-11"></a>
##### 验收怎么判

| 完整来源位置 |
| --- |
| /design\_views/2/nodes/0/acceptance |
| /design\_views/2/nodes/1/acceptance |
| /design\_views/2/nodes/2/acceptance |
| /design\_views/2/nodes/3/acceptance |
| /design\_views/2/nodes/5/acceptance |

图引用：未引用图

<a id="reader-guide-source-12"></a>
##### 待补问题

| 完整来源位置 |
| --- |
| /decisions\_and\_gaps/gaps |

图引用：未引用图

#### 决策精确声明

##### owner-entry-host

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [owner-entry-host](#design-6465636973696f6e3a6f776e65722d656e7472792d686f7374) |
| 类型 | 设计取舍 |
| 状态 | 已授权裁决 |
| 责任方 | 端侧设计 |

##### draft-persistence

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [draft-persistence](#design-6465636973696f6e3a64726166742d70657273697374656e6365) |
| 类型 | 设计取舍 |
| 状态 | 已据证回答 |
| 责任方 | 端侧设计 |

##### revoke-grace-parameter

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [revoke-grace-parameter](#design-6465636973696f6e3a7265766f6b652d67726163652d706172616d65746572) |
| 类型 | 设计取舍 |
| 状态 | 已授权裁决 |
| 责任方 | 端侧设计 |

##### accept-entry-fallback

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [accept-entry-fallback](#design-6465636973696f6e3a6163636570742d656e7472792d66616c6c6261636b) |
| 类型 | 设计取舍 |
| 状态 | 已据证回答 |
| 责任方 | 端侧设计 |

##### key-usage-simulation

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [key-usage-simulation](#design-6465636973696f6e3a6b65792d75736167652d73696d756c6174696f6e) |
| 类型 | 设计取舍 |
| 状态 | 已授权裁决 |
| 责任方 | 端侧设计 |

##### event-metrics

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [event-metrics](#design-6465636973696f6e3a6576656e742d6d657472696373) |
| 类型 | 设计取舍 |
| 状态 | 已据证回答 |
| 责任方 | 端侧设计 |

##### switch-gating

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [switch-gating](#design-6465636973696f6e3a7377697463682d676174696e67) |
| 类型 | 设计取舍 |
| 状态 | 已据证回答 |
| 责任方 | 端侧设计 |

##### account-scope-source

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [account-scope-source](#design-6465636973696f6e3a6163636f756e742d73636f70652d736f75726365) |
| 类型 | 设计取舍 |
| 状态 | 已据证回答 |
| 责任方 | 端侧设计 |

##### mock-store-persistence

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [mock-store-persistence](#design-6465636973696f6e3a6d6f636b2d73746f72652d70657273697374656e6365) |
| 类型 | 设计取舍 |
| 状态 | 已授权裁决 |
| 责任方 | 端侧设计 |

##### unknown-result-recovery

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [unknown-result-recovery](#design-6465636973696f6e3a756e6b6e6f776e2d726573756c742d7265636f76657279) |
| 类型 | 设计取舍 |
| 状态 | 已据证回答 |
| 责任方 | 端侧设计 |

##### two-account-verification

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [two-account-verification](#design-6465636973696f6e3a74776f2d6163636f756e742d766572696669636174696f6e) |
| 类型 | 设计取舍 |
| 状态 | 已授权裁决 |
| 责任方 | 端侧设计 |

##### short-account-display

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [short-account-display](#design-6465636973696f6e3a73686f72742d6163636f756e742d646973706c6179) |
| 类型 | 设计取舍 |
| 状态 | 已据证回答 |
| 责任方 | 端侧设计 |

##### open-boundaries

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [open-boundaries](#design-6465636973696f6e3a6f70656e2d626f756e646172696573) |
| 类型 | 设计取舍 |
| 状态 | 已据证回答 |
| 责任方 | 安全评审 + 车厂谈判 + 出行产品组 |

<a id="review-quality"></a>
#### 质量属性与数据生命周期

| 要求 | 类别 | 要求说明 | 落点 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- |
| AC-31 | ux | 深色主题与大字体下车辆信息与主按钮可读可点；权限文案写人话 | 新增 WalletMain dark 颜色；页面使用 fp 与弹性布局；权限档位用资源文案 | doc/features/ISSUE-206/.backups/local/UX/README-聚合-v1.md#三、可读性要求 | [AC-31](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3331) |
| AC-28 | resource | 图标复用系统 SymbolGlyph；字符串先复用再新增，中英文齐备 | 新增字符串约 40 条，无新增图片与 SDK；翻译清单交 DLV-01 | doc/extensions/devops/knowledge/constraints/resource-usage.md#RES-02 | [AC-28](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3238) |
| AC-20 | security | 完整账号与手机号不出现在页面、日志、事件与草稿展示 | 仓储与页面统一用 MaskUtil；短账号显示「已绑定账号」；事件白名单排除账号与车牌；真实业务数据仅在内存，生产跨进程续办登记 gap:draft-storage-protection | doc/extensions/devops/knowledge/constraints/security-privacy.md#SEC-01 | [AC-8](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d38) |
| AC-14 | performance | 配额、列表与待接受只在页面进入时查询一次，不轮询；模拟存储只在业务变更时写入 | 卡包/管理页 onPageShow 查询；仓储不做后台定时器；mock store 每次业务变更写最小记录 | doc/extensions/devops/knowledge/constraints/dfx-baseline.md#DFX-01 | [AC-14](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3134) |
| NFR-OBS-1 | observability | 发起、接受、撤销、失效四类事件可算且同点位同次尝试不重复 | KeySharingEvents 与 KeySharingChartCodes；结果分类与描述随事件带 | doc/extensions/devops/knowledge/constraints/observability.md#OBS-03 | NFR-OBS-1；[AC-24](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3234) |
| NFR-RTL-1 | ux | RTL 语言下界面镜像正确 | 使用 start/end 与 Start/End，不写 left/right | doc/extensions/devops/knowledge/constraints/ux-consistency.md#UX-01 | [AC-31](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3331) |
| AC-12 | compatibility | 不改既有端云接口字段与错误码；新增状态与权限值待联调确认 | 新契约与映射只新增；未知值按错误处理并保留原值 | doc/extensions/devops/knowledge/constraints/compatibility-checklist.md#COMPAT-01 | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31)；[AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32) |
| AC-17 | robustness | 清除数据后不崩溃；重复点击不产生第二条分享或重复接受 | 草稿丢失时仍可打开设置页；有确认无在途的依据才可重新发起。创建与接受按原键/原分享标识防重。 | doc/extensions/devops/knowledge/constraints/env-exceptions.md#ENV-02 | [AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36)；[BD-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d31)；[BD-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32) |

<a id="review-data-domains"></a>
#### 数据用途与生命周期

| 数据域 | 用途 | 有效期 | 隔离 | 清理 | 安全 | 使用流 |
| --- | --- | --- | --- | --- | --- | --- |
| key-sharing | 分享关系、状态、配额与草稿，用于发起、接受、管理与撤销 | 分享关系在车云；端侧列表不缓存；测试替身只存最小记录并在真实网关接入后移除；草稿保留到发出成功、退出登录或清除数据 | 草稿按账号作用域隔离；页面只显示脱敏标识；不跨账号带出 | 发出成功清除草稿；退出登录清除；清除应用数据后重建；分享关系按车云有效期与撤销清理 | 页面、日志、事件与草稿展示使用 MaskUtil；短账号不显示原值；草稿只留续办必需字段；完整账号只在业务请求中传给车云；真实业务数据仅在内存，生产跨进程续办登记 gap:draft-storage-protection | key-sharing-state |

#### 风险、缺口与诊断

准入 通过；切片 ISSUE-206:current；阻塞 无

<a id="design-6761703a7265766f6b652d67726163652d636f6e666c696374"></a><a id="design-6761703a6f776e65722d6b65792d6361706162696c697479"></a><a id="design-6761703a70656e64696e672d73686172652d646973636f76657279"></a><a id="design-6761703a636f6e74616374732d7069636b6572"></a><a id="design-6761703a7065726d697373696f6e2d6c6576656c2d76616c756573"></a><a id="design-6761703a73686172652d7374617475732d76616c756573"></a><a id="design-6761703a7065726d697373696f6e2d6c6162656c73"></a><a id="design-6761703a6576656e742d64656e6f6d696e61746f72"></a><a id="design-6761703a7265616c2d76656869636c652d636f6e74726f6c"></a><a id="design-6761703a72657368617265"></a><a id="design-6761703a666f7263652d6f66666c696e65"></a><a id="design-6761703a636f6d706f6e656e742d617373657473"></a><a id="design-6761703a64726166742d73746f726167652d70726f74656374696f6e"></a><a id="design-6761703a6964656d706f74656e63792d7175657279"></a><a id="design-6761703a7265616c2d6163636f756e742d6964"></a>
| 缺口 | 状态 | 责任方 | 需要方 | 解除条件 |
| --- | --- | --- | --- | --- |
| revoke-grace-conflict | 不适用 | 出行产品组（产品负责人）+ 车云系统设计（端云接口负责方） | 已裁决 | 用户已选择 48 小时（对方设备卡片收回），车辆侧自车云确认受理撤销起拒绝；PRD/SR/模拟/AC-5 按 48 同步 |
| owner-key-capability | 不适用 | 钱包端工程 + 出行产品组（产品负责人） | 上游能力接入时 | 本仓用演示车主卡 + 无钥匙 fixture；真实车主钥匙能力交上游，真车开锁、凭据签发与设备能力不在本次做 |
| pending-share-discovery | 待决 | 车云 + 出行产品组（产品负责人） | 推送联调前 | 提供待接受列表查询或推送协议、字段与到达时机；本设计暂以卡包页补拉模拟数据 |
| contacts-picker | 待决 | 钱包端工程（系统权限） | 真机联调前 | 接入系统通讯录选择器、权限申请与隐私声明；本设计暂用本地联系人表 |
| permission-level-values | 待决 | 车云系统设计（端云接口负责方） | 车云端云联调前 | 确认 permissionLevel 的取值集合与未知值处理；本设计用本地枚举映射并保留原值 |
| share-status-values | 待决 | 车云系统设计（端云接口负责方） | 车云端云联调前 | 确认列表返回中作废与到期的 wire 取值与字段；本设计用本地六状态映射 |
| permission-labels | 待决 | 车云系统设计（端云接口负责方）+ 出行产品组（产品负责人） | 车云端云联调前 | 提供权限档位文案下发接口与字段；本设计暂用 WalletMain 资源文案 |
| event-denominator | 待决 | 数据分析 + 车云 | 上线观察 | 提供车钥匙用户分母、咨询量口径、用户级去重键与统计责任；本端只提供发起/接受/撤销/失效事件 |
| real-vehicle-control | 待决 | 车厂云 | 车辆控制联调前 | 提供解锁/闭锁接口、凭据校验与失败语义；本设计只做本地模拟 |
| reshare | 待决 | 安全评审 + 出行产品组（产品负责人） | 安全评审结论 | 确认被分享人能否再分享；安全评审前保持未定，不实现入口，不写成已禁止 |
| force-offline | 待决 | 车厂谈判 + 出行产品组（产品负责人） | 车厂结论 | 确认极端离线强制下线策略；车厂结论前保持未定，本期不实现强制下线 |
| component-assets | 待决 | 工程 / 组件资产负责人 | 施工前 | 提供 doc/component-index.yaml 与 doc/component-catalog.yaml 后按五级选型复用组件；本设计复用现有 CommUI 容器与系统图标 |
| draft-storage-protection | 待决 | 安全/隐私 + 钱包端工程 | 施工前 | 安全与账号平台确认受保护存储、账号作用域和期限，车云确认在途同键或权威检索能力，再启用真实跨进程续办 |
| idempotency-query | 待决 | 车云系统设计（端云接口负责方） | 车云端云联调前 | 提供按幂等键查询创建结果或确认服务端幂等重试语义；本设计在模拟存储中提供查询，真实接口待定 |
| real-account-id | 待决 | 账号能力 + 钱包端工程 | 生产接入前 | 账号能力提供稳定、不可逆的账号作用域标识；演示用固定测试作用域，生产不能用展示账号代替 |

#### 来源不可用与降级影响

| 来源能力 | 可用 | 实际处置 |
| --- | --- | --- |
| conventions-knowledge | 否 | 不适用 |
| component-assets | 否 | 待确认 |

#### App 根问题

| 问题 | 回答 | 裁决 | 依据 |
| --- | --- | --- | --- |
| 模块边界是什么？ | 页面与仓储在 WalletMain；账号作用域扩展在 AccountManager；脱敏与日志用 CommFunc；公共容器与 Toast 用 CommUI；宿主路由在 Phone | 已据证回答 | doc/module-catalog.yaml；fact:engineering-capabilities |
| 哪些能力通过接缝消费？ | KeySharingRepository 是端侧与车云的接缝，当前用本地模拟；KeySharingDraftStore 保有当前进程的草稿；合成夹具用于跨重启验证，保护存储待解锁。替换真实网关不改页面 | 已据证回答 | view:development/node:key-sharing-repository；view:development/node:key-sharing-draft-store |
| 功能开关如何影响本切片？ | KeySharingConstants.SHARING\_ENABLED 默认 false；关闭只挡新增分享，不影响既有分享的查看、撤销与使用 | 已据证回答 | view:development/node:key-sharing-owner-card；decision:switch-gating |
| 谁生产、谁消费数据？ | 车云产生分享、配额与状态；KeySharingRepository 模拟并归一化；卡包、管理、设置与接受页消费；草稿由设置页产生、草稿存储消费；待接受与已接受共享钥匙按账号查询，模拟存储只作测试替身 | 已据证回答 | view:runtime/flow:key-sharing-state；view:logical/node:key-share |
| 生命周期有哪些触发？ | 冷启动进入卡包、页面出现与离开设置页触发加载或草稿保存；账号切换清草稿与模拟存储并重新加载；不在后台定时改状态，作废与到期由查询返回 | 已据证回答 | view:runtime/flow:key-sharing-state |
| 谁拥有状态？ | 分享关系与状态的车云真源由 KeySharingRepository 模拟；草稿归 KeySharingDraftStore；页面只持有展示状态 | 已据证回答 | view:development/node:key-sharing-repository；view:development/node:key-sharing-draft-store |
| 如何初始化？ | 仓储首次使用时写入演示车主钥匙与两个账号的测试 fixture；模拟存储只存测试最小记录；真实环境不得写入伪造待接受数据；草稿存储按账号读取 | 已据证回答 | view:development/node:key-sharing-repository；view:development/node:key-sharing-draft-store |
| 如何发布与订阅？ | 仓储在创建、接受、撤销后递增 AppStorage 修订号；卡包、管理、接受与详情页订阅修订号，设置页订阅草稿变化 | 已据证回答 | view:runtime/flow:key-sharing-state |
| 界面如何刷新？ | 页面出现时重拉；收到修订号变化时刷新列表、配额、待接受与已接受共享钥匙；不轮询 | 已据证回答 | view:runtime/flow:key-sharing-state；view:development/node:key-sharing-manage-page |
| 进程如何恢复？ | 真实草稿和在途状态按账号与车辆放进程内存。合成测试夹具才验证重启恢复。生产无原键时只可用权威回读，无法确认就停发。退出或换账号清理旧作用域。 | 已据证回答 | view:runtime/flow:key-sharing-state；view:development/node:key-sharing-draft-store |

#### 独立质询处理结果

缺少可核验的关联调用原件；仅展示蓝图已有未决项，不能判定历史关闭或撤回。

| 范围 | 处理结果 | 问题 | 回答与依据 |
| --- | --- | --- | --- |
| terminology:current\_scope\_items | 待人决定 | 7 条当前范围是否承接，未定事是否越界 | 7 条均有 traceability；24/48 已由用户裁决 48，车主钥匙按用户裁决用演示卡；reshare/force-offline、事件分母、wire 值仍 open；gap:reshare；gap:force-offline；gap:event-denominator；gap:real-vehicle-control |

#### 编号速查

| 编号 | 类别 | 主责来源 |
| --- | --- | --- |
| KeyShare | 领域模型 | [KeyShare](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6b65792d73686172652f4b65795368617265) |
| KeyShareListItem | 领域模型 | [KeyShareListItem](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6b65792d73686172652f4b657953686172654c6973744974656d) |
| KeyShareRecord | 领域模型 | [KeyShareRecord](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6b65792d73686172652f4b657953686172655265636f7264) |
| ShareDraft | 领域模型 | [ShareDraft](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a73686172652d64726166742f53686172654472616674) |
| ShareQuota | 领域模型 | [ShareQuota](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a73686172652d71756f74612f536861726551756f7461) |
| ShareSummary | 领域模型 | [ShareSummary](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a73686172652d71756f74612f536861726553756d6d617279) |
| GranteePermission | 领域模型 | [GranteePermission](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6772616e7465652d7065726d697373696f6e2f4772616e7465655065726d697373696f6e) |
| OwnerKey | 领域模型 | [OwnerKey](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a6f776e65722d6b65792f4f776e65724b6579) |
| SharedKey | 领域模型 | [SharedKey](#design-6d6f64656c3a766965773a6c6f676963616c2f6e6f64653a7368617265642d6b65792f5368617265644b6579) |
| uc-owner-share | 用例 | [key-sharing-state](#design-766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d7374617465) |
| uc-grantee-accept | 用例 | [key-sharing-state](#design-766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d7374617465) |
| uc-manage-revoke | 用例 | [key-sharing-state](#design-766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d7374617465) |
| AC-9 | 功能验收 | [AC-9](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d39) |
| AC-21 | 功能验收 | [AC-21](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d3231) |
| AC-34 | 功能验收 | [AC-34](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d636172642f63726974657269613a41432d3334) |
| AC-1 | 功能验收 | [AC-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d31) |
| AC-4 | 功能验收 | [AC-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d34) |
| AC-6 | 功能验收 | [AC-6](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d36) |
| AC-10 | 功能验收 | [AC-10](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3130) |
| AC-11 | 功能验收 | [AC-11](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3131) |
| AC-15 | 功能验收 | [AC-15](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3135) |
| AC-19 | 功能验收 | [AC-19](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3139) |
| AC-31 | 功能验收 | [AC-31](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d706167652f63726974657269613a41432d3331) |
| AC-3 | 功能验收 | [AC-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d33) |
| AC-5 | 功能验收 | [AC-5](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d35) |
| AC-7 | 功能验收 | [AC-7](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d37) |
| AC-32 | 功能验收 | [AC-32](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d706167652f63726974657269613a41432d3332) |
| AC-2 | 功能验收 | [AC-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d32) |
| AC-33 | 功能验收 | [AC-33](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d706167652f63726974657269613a41432d3333) |
| AC-35 | 功能验收 | [AC-35](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d706167652f63726974657269613a41432d3335) |
| AC-8 | 功能验收 | [AC-8](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d38) |
| AC-12 | 功能验收 | [AC-12](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3132) |
| AC-13 | 功能验收 | [AC-13](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3133) |
| AC-14 | 功能验收 | [AC-14](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3134) |
| AC-18 | 功能验收 | [AC-18](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3138) |
| AC-20 | 功能验收 | [AC-20](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f63726974657269613a41432d3230) |
| BD-1 | 边界验收 | [BD-1](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d31) |
| BD-2 | 边界验收 | [BD-2](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d32) |
| BD-3 | 边界验收 | [BD-3](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d33) |
| BD-4 | 边界验收 | [BD-4](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f72792f626f756e6461726965733a42442d34) |
| AC-17 | 功能验收 | [AC-17](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f63726974657269613a41432d3137) |
| AC-22 | 功能验收 | [AC-22](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f72652f63726974657269613a41432d3232) |
| AC-23 | 功能验收 | [AC-23](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3233) |
| AC-24 | 功能验收 | [AC-24](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3234) |
| AC-25 | 功能验收 | [AC-25](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3235) |
| AC-26 | 功能验收 | [AC-26](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3236) |
| AC-27 | 功能验收 | [AC-27](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e74732f63726974657269613a41432d3237) |
| AC-16 | 功能验收 | [AC-16](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3136) |
| AC-28 | 功能验收 | [AC-28](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3238) |
| AC-29 | 功能验收 | [AC-29](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3239) |
| AC-30 | 功能验收 | [AC-30](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f75726365732f63726974657269613a41432d3330) |

#### 稳定设计地址

- blueprint:ISSUE-206：[ISSUE-206](#design-626c75657072696e743a49535355452d323036)
- view:logical：[逻辑视图](#design-766965773a6c6f676963616c)
- view:logical/node:key-share：[分享](#design-766965773a6c6f676963616c2f6e6f64653a6b65792d7368617265)
- view:logical/node:share-draft：[分享草稿](#design-766965773a6c6f676963616c2f6e6f64653a73686172652d6472616674)
- view:logical/node:share-quota：[分享配额](#design-766965773a6c6f676963616c2f6e6f64653a73686172652d71756f7461)
- view:logical/node:grantee-permission：[对象权限](#design-766965773a6c6f676963616c2f6e6f64653a6772616e7465652d7065726d697373696f6e)
- view:logical/node:owner-key：[车主钥匙](#design-766965773a6c6f676963616c2f6e6f64653a6f776e65722d6b6579)
- view:logical/node:shared-key：[共享钥匙](#design-766965773a6c6f676963616c2f6e6f64653a7368617265642d6b6579)
- view:runtime：[运行时视图](#design-766965773a72756e74696d65)
- view:runtime/node:key-sharing-state：[分享状态](#design-766965773a72756e74696d652f6e6f64653a6b65792d73686172696e672d7374617465)
- view:runtime/flow:key-sharing-state：[key-sharing-state](#design-766965773a72756e74696d652f666c6f773a6b65792d73686172696e672d7374617465)
- view:development：[开发视图](#design-766965773a646576656c6f706d656e74)
- view:development/node:key-sharing-owner-card：[车主钥匙卡与分享入口](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264)
- view:development/node:key-sharing-setup-page：[分享设置页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765)
- view:development/node:key-sharing-manage-page：[分享管理页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765)
- view:development/node:key-sharing-accept-page：[接受页](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765)
- view:development/node:key-sharing-shared-detail-page：[共享钥匙详情](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d70616765)
- view:development/node:key-sharing-repository：[分享仓储与模拟网关](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279)
- view:development/node:key-sharing-mock-store：[模拟车云状态存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d6f636b2d73746f7265)
- view:development/node:key-sharing-draft-store：[分享草稿存储](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f7265)
- view:development/node:key-sharing-events：[分享事件](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473)
- view:development/node:key-sharing-resources：[分享资源与主题](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573)
- view:development/node:key-sharing-navigation：[分享路由登记](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6e617669676174696f6e)
- view:development/node:key-sharing-account-scope：[账号作用域](#design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636f756e742d73636f7065)
- view:deployment：[部署视图](#design-766965773a6465706c6f796d656e74)
- view:deployment/node:wallet-hap：[钱包客户端](#design-766965773a6465706c6f796d656e742f6e6f64653a77616c6c65742d686170)
- view:scenarios：[场景视图](#design-766965773a7363656e6172696f73)
- view:scenarios/node:scenario-owner-share：[车主发起分享](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6f776e65722d7368617265)
- view:scenarios/node:scenario-grantee-accept：[被分享人接受](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6772616e7465652d616363657074)
- view:scenarios/node:scenario-manage-revoke：[车主管理并撤销](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6d616e6167652d7265766f6b65)
- relation:rel-owner-card：[rel-owner-card](#design-72656c6174696f6e3a72656c2d6f776e65722d63617264)
- relation:rel-share-repo：[rel-share-repo](#design-72656c6174696f6e3a72656c2d73686172652d7265706f)
- relation:rel-scenario-owner：[rel-scenario-owner](#design-72656c6174696f6e3a72656c2d7363656e6172696f2d6f776e6572)
- relation:rel-scenario-grantee：[rel-scenario-grantee](#design-72656c6174696f6e3a72656c2d7363656e6172696f2d6772616e746565)
- relation:rel-setup-contract：[rel-setup-contract](#design-72656c6174696f6e3a72656c2d73657475702d636f6e7472616374)
- relation:rel-accept-contract：[rel-accept-contract](#design-72656c6174696f6e3a72656c2d6163636570742d636f6e7472616374)
- decision:owner-entry-host：[owner-entry-host](#design-6465636973696f6e3a6f776e65722d656e7472792d686f7374)
- decision:draft-persistence：[draft-persistence](#design-6465636973696f6e3a64726166742d70657273697374656e6365)
- decision:revoke-grace-parameter：[revoke-grace-parameter](#design-6465636973696f6e3a7265766f6b652d67726163652d706172616d65746572)
- decision:accept-entry-fallback：[accept-entry-fallback](#design-6465636973696f6e3a6163636570742d656e7472792d66616c6c6261636b)
- decision:key-usage-simulation：[key-usage-simulation](#design-6465636973696f6e3a6b65792d75736167652d73696d756c6174696f6e)
- decision:event-metrics：[event-metrics](#design-6465636973696f6e3a6576656e742d6d657472696373)
- decision:switch-gating：[switch-gating](#design-6465636973696f6e3a7377697463682d676174696e67)
- decision:account-scope-source：[account-scope-source](#design-6465636973696f6e3a6163636f756e742d73636f70652d736f75726365)
- decision:mock-store-persistence：[mock-store-persistence](#design-6465636973696f6e3a6d6f636b2d73746f72652d70657273697374656e6365)
- decision:unknown-result-recovery：[unknown-result-recovery](#design-6465636973696f6e3a756e6b6e6f776e2d726573756c742d7265636f76657279)
- decision:two-account-verification：[two-account-verification](#design-6465636973696f6e3a74776f2d6163636f756e742d766572696669636174696f6e)
- decision:short-account-display：[short-account-display](#design-6465636973696f6e3a73686f72742d6163636f756e742d646973706c6179)
- decision:open-boundaries：[open-boundaries](#design-6465636973696f6e3a6f70656e2d626f756e646172696573)
- gap:revoke-grace-conflict：[revoke-grace-conflict](#design-6761703a7265766f6b652d67726163652d636f6e666c696374)
- gap:owner-key-capability：[owner-key-capability](#design-6761703a6f776e65722d6b65792d6361706162696c697479)
- gap:pending-share-discovery：[pending-share-discovery](#design-6761703a70656e64696e672d73686172652d646973636f76657279)
- gap:contacts-picker：[contacts-picker](#design-6761703a636f6e74616374732d7069636b6572)
- gap:permission-level-values：[permission-level-values](#design-6761703a7065726d697373696f6e2d6c6576656c2d76616c756573)
- gap:share-status-values：[share-status-values](#design-6761703a73686172652d7374617475732d76616c756573)
- gap:permission-labels：[permission-labels](#design-6761703a7065726d697373696f6e2d6c6162656c73)
- gap:event-denominator：[event-denominator](#design-6761703a6576656e742d64656e6f6d696e61746f72)
- gap:real-vehicle-control：[real-vehicle-control](#design-6761703a7265616c2d76656869636c652d636f6e74726f6c)
- gap:reshare：[reshare](#design-6761703a72657368617265)
- gap:force-offline：[force-offline](#design-6761703a666f7263652d6f66666c696e65)
- gap:component-assets：[component-assets](#design-6761703a636f6d706f6e656e742d617373657473)
- gap:draft-storage-protection：[draft-storage-protection](#design-6761703a64726166742d73746f726167652d70726f74656374696f6e)
- gap:idempotency-query：[idempotency-query](#design-6761703a6964656d706f74656e63792d7175657279)
- gap:real-account-id：[real-account-id](#design-6761703a7265616c2d6163636f756e742d6964)
- contract:key-sharing-create：[key-sharing-create](#design-636f6e74726163743a6b65792d73686172696e672d637265617465)
- contract:key-sharing-accept：[key-sharing-accept](#design-636f6e74726163743a6b65792d73686172696e672d616363657074)
- contract:key-sharing-quota：[key-sharing-quota](#design-636f6e74726163743a6b65792d73686172696e672d71756f7461)
- contract:key-sharing-permission：[key-sharing-permission](#design-636f6e74726163743a6b65792d73686172696e672d7065726d697373696f6e)
- contract:key-sharing-revoke：[key-sharing-revoke](#design-636f6e74726163743a6b65792d73686172696e672d7265766f6b65)
- contract:key-sharing-list：[key-sharing-list](#design-636f6e74726163743a6b65792d73686172696e672d6c697374)

通过 /component-design 提出意见。

### H 4+1 与章节对照

| 建模视图 | 正文阅读位置 |
| --- | --- |
| 场景（+1） | [用户旅程与界面](#journey)、[验收](#acceptance) |
| 逻辑 | [整体方案](#solution)、[数据与存储](#data) |
| 运行时 | [关键流程](#flows)、[失败与恢复](#recovery) |
| 开发 | [整体方案](#solution)、[施工与上线](#delivery) |
| 部署 | [质量与安全](#quality)、[施工与上线](#delivery) |

#### 场景视图（+1）

<a id="design-766965773a7363656e6172696f73"></a>
表达车主发起、被分享人接受与车主管理撤销三条用户旅程及其跨视图追踪

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | 无分享旅程 | 三条旅程可从卡包页进入并到达可见结果 | 新增发起、接受与管理撤销旅程 |

<a id="design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6f776e65722d7368617265"></a><a id="design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6772616e7465652d616363657074"></a><a id="design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6d616e6167652d7265766f6b65"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 |
| --- | --- | --- | --- |
| 车主发起分享 | — / 产品 | 不存在 | 车主从车主钥匙卡进入设置，选对象、权限与有效期后发出，回到管理看到待接受 |
| 被分享人接受 | — / 产品 | 不存在 | 被分享人从待接受卡片进入接受页，添加到钱包后看到共享钥匙详情 |
| 车主管理并撤销 | — / 产品 | 不存在 | 车主在管理页按状态查看并撤销或重发，撤销中显示48 小时宽限说明 |

未记录：依据。

#### 逻辑视图

<a id="design-766965773a6c6f676963616c"></a>
表达分享、草稿、配额、权限与钥匙卡片的能力边界和数据模型

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | 没有车钥匙分享实体；CardRepository 只把车钥匙列为添卡类目 | 形成 KeyShare、ShareDraft、ShareQuota、GranteePermission、OwnerKey、SharedKey 六类模型与六状态 | 新增分享与草稿实体、权限/配额值对象、车主钥匙与共享钥匙视图模型 |

<a id="design-766965773a6c6f676963616c2f6e6f64653a6b65792d7368617265"></a><a id="design-766965773a6c6f676963616c2f6e6f64653a73686172652d6472616674"></a><a id="design-766965773a6c6f676963616c2f6e6f64653a73686172652d71756f7461"></a><a id="design-766965773a6c6f676963616c2f6e6f64653a6772616e7465652d7065726d697373696f6e"></a><a id="design-766965773a6c6f676963616c2f6e6f64653a6f776e65722d6b6579"></a><a id="design-766965773a6c6f676963616c2f6e6f64653a7368617265642d6b6579"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 |
| --- | --- | --- | --- |
| 分享 | — / 端侧数据模型 | 不存在 | 一条分享包含分享标识、车辆、被分享人、权限、有效期、接受截止与六状态 |
| 分享草稿 | — / 端侧数据模型 | 不存在 | 记录对象、权限、有效期与幂等标识，按账号隔离，发出成功或退出登录清除 |
| 分享配额 | — / 端侧数据模型 | 不存在 | 返回是否可发起、剩余名额、原因与现有分享摘要 |
| 对象权限 | — / 端侧数据模型 | 不存在 | 按车云返回的可用档位呈现；换对象重新查询，旧结果不作数 |
| 车主钥匙 | — / 端侧数据模型 | 不存在；添卡类目只有车钥匙条目 | 当前账号拥有一把可分享的车钥匙，是分享入口的宿主 |
| 共享钥匙 | — / 端侧数据模型 | 不存在 | 被分享人可见的共享钥匙视图：来源车主、权限、有效期与状态 |

未记录：依据。

#### 运行时视图

<a id="design-766965773a72756e74696d65"></a>
表达分享状态的所有者、首次加载、写入、发布、消费与恢复

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | 不存在分享状态与刷新链路 | KeySharingRepository 持有模拟车云状态，AppStorage 修订号通知卡包、管理与设置页刷新 | 新增分享状态仓储、草稿仓储、AppStorage 修订号与失败恢复 |

<a id="design-766965773a72756e74696d652f6e6f64653a6b65792d73686172696e672d7374617465"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 | 依据 |
| --- | --- | --- | --- | --- |
| 分享状态 | — / KeySharingRepository | 不存在 | 车云分享关系在端侧的模拟真源；列表每次进页重拉，不做本地列表缓存 | view:logical/node:key-share；contract:key-sharing-create；contract:key-sharing-accept |

#### 开发视图

<a id="design-766965773a646576656c6f706d656e74"></a>
表达要改的页面、仓储、草稿、事件、导航与账号作用域，以及各自文件与接口

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | 没有分享页面、仓储、草稿、事件或路由；AccountService 只有登录态与展示账号 | 新增分享设置/管理/接受/共享详情页与车主卡入口，新增仓储、草稿、事件与路由，AccountManager 提供账号作用域标识 | 新增 4 个页面（另改造卡包页）、6 个组件、3 个仓储/存储、1 组事件、1 个账号作用域方法、4 个宿主路由 |

<a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6f776e65722d63617264"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d73657475702d70616765"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d616e6167652d70616765"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636570742d70616765"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7368617265642d64657461696c2d70616765"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265706f7369746f7279"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6d6f636b2d73746f7265"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d64726166742d73746f7265"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6576656e7473"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d7265736f7572636573"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6e617669676174696f6e"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a6b65792d73686172696e672d6163636f756e742d73636f7065"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 | 依据 |
| --- | --- | --- | --- | --- |
| 车主钥匙卡与分享入口 | WalletMain / 端侧开发 | CardPackPage 只有添卡入口与本设备卡片占位，没有车钥匙卡片 | 登录且拥有车主钥匙时显示车主钥匙卡；提供分享与分享管理入口；未登录或无钥匙不显示 | view:logical/node:owner-key；decision:owner-entry-host |
| 分享设置页 | WalletMain / 端侧开发 | 不存在 | 三段式设置页；选对象后查询权限，换对象重查；权限不可用时清空已选；三项齐备且配额允许才可发出 | view:logical/node:share-draft；view:logical/node:grantee-permission；decision:draft-persistence；contract:key-sharing-create |
| 分享管理页 | WalletMain / 端侧开发 | 不存在 | 顶部配额与车辆，逐条展示对象、权限、有效期与六状态；按状态提供撤销或重发；撤销中显示48 小时宽限说明 | view:logical/node:key-share；decision:revoke-grace-parameter |
| 接受页 | WalletMain / 端侧开发 | 不存在 | 展示车辆、车主昵称、权限范围与有效期；只有添加到钱包一个主动作；不设拒绝 | view:logical/node:shared-key；decision:accept-entry-fallback |
| 共享钥匙详情 | WalletMain / 端侧开发 | 不存在 | 展示来源车主、权限范围、有效期与到期提醒；权限外功能不显示；解锁/闭锁走本地模拟 | view:logical/node:shared-key；decision:key-usage-simulation |
| 分享仓储与模拟网关 | WalletMain / 端侧开发 | 不存在；仓内只有 CardRepository 与本地 mock 数据 | 提供车主钥匙、配额、权限、创建、接受、撤销、列表与待接受查询；模拟车云与车厂云结果；维护幂等与六状态 | view:logical/node:key-share；view:logical/node:share-quota；view:logical/node:grantee-permission；contract:key-sharing-create；contract:key-sharing-accept |
| 模拟车云状态存储 | WalletMain / 端侧开发 | 不存在；仓内只有内存 mock | 以测试专用的文件夹具按合成账号作用域记录模拟车云的最小分享记录、待接受索引与幂等映射，不含完整账号；仅测试替身，真实网关接入后移除 | view:logical/node:key-share；decision:mock-store-persistence |
| 分享草稿存储 | WalletMain / 端侧开发 | 不存在；仓内只有 AppStorage 内存态 | 真实草稿放进程内存，按账号与车辆隔离。测试替身保存最小合成续办种子；退出、换账号及成功后清除 | view:logical/node:share-draft；decision:draft-persistence |
| 分享事件 | WalletMain / 端侧开发 | CommFunc 有 HA SDK，业务无 Chart/VOC 调用与取号登记 | 新增 KeySharingChartCodes 与四类事件的统计点，复用 WalletHAManager | decision:event-metrics |
| 分享资源与主题 | WalletMain / 端侧开发 | WalletMain 只有 base 资源；没有分享文案与深色颜色覆盖 | 新增分享文案、颜色与浮点资源；新增 WalletMain dark 颜色；复用系统图标与 CommUI 组件 | view:logical/node:key-share |
| 分享路由登记 | Phone / 端侧开发 | navDestinationMap 只映射 CardPackPage 与 AddCardEntryPage | 新增分享设置、管理、接受与共享详情四个路由，并导出 WalletMain 的 builder | view:development/node:key-sharing-setup-page；view:development/node:key-sharing-manage-page；view:development/node:key-sharing-accept-page；view:development/node:key-sharing-shared-detail-page |
| 账号作用域 | AccountManager / 端侧开发 | AccountService 只有登录布尔与展示账号，没有稳定账号标识 | 提供当前账号作用域标识，供草稿隔离与仓储查询使用；登录时写入、退出登录清理；展示账号不能代替它 | view:logical/node:share-draft；decision:draft-persistence |

#### 部署视图

<a id="design-766965773a6465706c6f796d656e74"></a>
表达钱包客户端与外部车云/车厂云的落点、联调顺序与协调责任

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | 单 HAP 加 WalletMain、AccountManager、CommUI、CommFunc 四 HAR；无真实网络与推送 | 仍是单 HAP；新增分享页面与本地模拟网关；真实车云/车厂云接口按 SR 联调 | 客户端新增页面与本地模拟；外部接口联调与真机验收在后续 |

<a id="design-766965773a6465706c6f796d656e742f6e6f64653a77616c6c65742d686170"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 |
| --- | --- | --- | --- |
| 钱包客户端 | — / 应用壳 | 单 HAP 聚合四 HAR，页面通过 Phone 路由 | 单 HAP 新增分享页面与本地模拟网关；不新增 HAP |

未记录：依据。

#### 本部件落点与外部参与方

| 参与方 | 职责 | 输入 | 输出 | 不负责范围 | 失败影响 |
| --- | --- | --- | --- | --- | --- |
| 钱包客户端 | 承载分享与接受页面；承载草稿与模拟网关 | 用户动作；车云/车厂云响应 | 分享请求；分享状态展示；事件 | 分享关系真源；凭据签发；车辆最终裁决 | 客户端失败只影响本次操作展示与草稿续办，不改变车云分享关系 |

#### 外部契约与关系的本侧责任

| 契约 | 责任方 | 本侧需要方 | 认领 CU |
| --- | --- | --- | --- |
| key-sharing-create | 车云系统设计（端云接口负责方） | 车云端云联调 | cu-key-sharing |
| key-sharing-accept | 车云系统设计（端云接口负责方） | 车云端云联调 | cu-key-sharing |
| key-sharing-quota | 车云系统设计（端云接口负责方） | 车云端云联调 | cu-key-sharing |
| key-sharing-permission | 车云系统设计（端云接口负责方） | 车云端云联调 | cu-key-sharing |
| key-sharing-revoke | 车云系统设计（端云接口负责方） | 车云端云联调 | cu-key-sharing |
| key-sharing-list | 车云系统设计（端云接口负责方） | 车云端云联调 | cu-key-sharing |

#### 各视图的显式联系

<a id="design-72656c6174696f6e3a72656c2d6f776e65722d63617264"></a><a id="design-72656c6174696f6e3a72656c2d73686172652d7265706f"></a><a id="design-72656c6174696f6e3a72656c2d7363656e6172696f2d6f776e6572"></a><a id="design-72656c6174696f6e3a72656c2d7363656e6172696f2d6772616e746565"></a><a id="design-72656c6174696f6e3a72656c2d73657475702d636f6e7472616374"></a><a id="design-72656c6174696f6e3a72656c2d6163636570742d636f6e7472616374"></a>
| 关系 | 起点 | 终点 | 类型 | 责任方 | 认领 CU |
| --- | --- | --- | --- | --- | --- |
| rel-owner-card | view:logical/node:owner-key | view:development/node:key-sharing-owner-card | 由其实现 | 端侧设计 | cu-key-sharing |
| rel-share-repo | view:logical/node:key-share | view:development/node:key-sharing-repository | 由其持有 | 端侧设计 | cu-key-sharing |
| rel-scenario-owner | view:scenarios/node:scenario-owner-share | view:runtime/flow:key-sharing-state | exercised\_by | 产品 | cu-key-sharing |
| rel-scenario-grantee | view:scenarios/node:scenario-grantee-accept | view:runtime/flow:key-sharing-state | exercised\_by | 产品 | cu-key-sharing |
| rel-setup-contract | view:development/node:key-sharing-setup-page | contract:key-sharing-create | 消费 | 端侧设计 | cu-key-sharing |
| rel-accept-contract | view:development/node:key-sharing-accept-page | contract:key-sharing-accept | 消费 | 端侧设计 | cu-key-sharing |

```mermaid
flowchart LR
  n1["车主钥匙（逻辑）"]
  n2["车主钥匙卡与分享入口（开发）"]
  n3["分享（逻辑）"]
  n4["分享仓储与模拟网关（开发）"]
  n5["车主发起分享（场景）"]
  n6["key-sharing-state（运行）"]
  n7["被分享人接受（场景）"]
  n8["分享设置页（开发）"]
  n9["key-sharing-create"]
  n10["接受页（开发）"]
  n11["key-sharing-accept"]
  n1 -->|实现于| n2
  n3 -->|归属| n4
  n5 -->|exercised_by| n6
  n7 -->|exercised_by| n6
  n8 -->|消费| n9
  n10 -->|消费| n11
```

##### 车主发起分享

| 旅程步骤 | 阶段 | 前置条件 | 用户动作 | 系统行为 |
| --- | --- | --- | --- | --- |
| S1 | 入口 | 已登录；有车主钥匙；开关开启 | 在卡包页点车主钥匙卡的分享 | 校验登录、车主钥匙与开关后进入分享设置 |
| S2 | 选择对象 | 车辆标识有效 | 从本地联系人表或输入账号选择被分享人 | 查询该对象可用权限档位并呈现 |
| S3 | 选择权限与有效期 | 已选对象 | 选权限与 7/30/自定义有效期 | 校验权限在当前档位内、有效期不超过 180 天 |
| S4 | 发出 | 三项齐备；配额允许 | 点发出分享 | 校验配额与三项齐备，带幂等键创建分享 |
| S5 | 结果 | 创建成功 | 查看分享管理 | 列表显示待接受并刷新配额 |

| 适用人群/路径 | 差异 |
| --- | --- |
| 家庭成员 | 全功能与仅解闭锁都可选 |
| 其他联系人 | 只能选仅解闭锁；已选全功能要重选 |

| 逻辑对象/契约 | 运行流 | 开发落点 | 部署落点 |
| --- | --- | --- | --- |
| view:logical/node:key-share；view:logical/node:share-draft；view:logical/node:grantee-permission；view:logical/node:share-quota | view:runtime/flow:key-sharing-state | view:development/node:key-sharing-setup-page | view:deployment/node:wallet-hap |

##### 被分享人接受

| 旅程步骤 | 阶段 | 前置条件 | 用户动作 | 系统行为 |
| --- | --- | --- | --- | --- |
| A1 | 入口 | 已登录 | 打开钱包卡包页 | 补拉当前账号的待接受分享并显示待接受卡片 |
| A2 | 接受页 | 待接受未过期 | 点待接受卡片 | 展示车辆、车主昵称、权限范围与有效期，只有添加到钱包 |
| A3 | 添加 | 分享仍为待接受 | 点添加到钱包 | 调用接受接口，成功则钥匙进入卡包，失败保持待接受 |
| A4 | 详情 | 已接受 | 打开共享钥匙详情 | 展示权限范围、有效期与到期提醒；权限外功能不出现 |

| 适用人群/路径 | 差异 |
| --- | --- |
| 全功能 | 解锁/闭锁、启动、后备箱都可展示 |
| 仅解闭锁 | 只展示解锁/闭锁，启动与后备箱不出现 |

| 逻辑对象/契约 | 运行流 | 开发落点 | 部署落点 |
| --- | --- | --- | --- |
| view:logical/node:shared-key；view:logical/node:key-share | view:runtime/flow:key-sharing-state | view:development/node:key-sharing-accept-page | view:deployment/node:wallet-hap |

##### 车主管理并撤销

| 旅程步骤 | 阶段 | 前置条件 | 用户动作 | 系统行为 |
| --- | --- | --- | --- | --- |
| M1 | 入口 | 已登录；有车主钥匙 | 在车主钥匙卡点分享管理 | 拉取配额与分享列表 |
| M2 | 查看 | 无 | 逐条查看对象、权限、有效期与状态 | 按状态展示撤销或重发；开关关闭时隐藏发起新分享 |
| M3 | 撤销 | 分享为待接受或生效 | 点撤销并确认 | 调用撤销接口，在线显示已撤销，离线显示撤销中与48 小时宽限说明 |
| M4 | 重发 | 分享已作废 | 对已作废条目点重发 | 带原对象与上次权限/有效期进入设置，生成新幂等键 |

| 逻辑对象/契约 | 运行流 | 开发落点 | 部署落点 |
| --- | --- | --- | --- |
| view:logical/node:key-share；view:logical/node:share-quota | view:runtime/flow:key-sharing-state | view:development/node:key-sharing-manage-page | view:deployment/node:wallet-hap |
