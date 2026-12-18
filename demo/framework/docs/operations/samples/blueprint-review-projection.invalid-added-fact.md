---
derived_from:
  artifact: component-blueprint@1
  component_id: ledger
  blueprint_id: ledger-app-blueprint
  revision: 2
  source_fingerprint: sha256:a6b92c82355447c467b61de71346a0dfdc2f3de602d63cafb5fbf15f08770cc2
  artifact_sha256: sha256:ddd67778028994c5d97c6515664e776a711678be958386f007e10f0ef81dbefc
  change_units:
    - change_unit_id: ledger-refresh
      binding: bound
      identity_neutral_digest: 8cfe9c21786a9f6eb174c91c51fe14983e69494f0ddcc7f861c8f984bdd3f1ea
    - change_unit_id: ledger-report
      binding: bound
      identity_neutral_digest: e5b7b2d3a4facda824432fac8fb073229df8b1c2ae488af545f62e81ba6c43ed
projection: component-blueprint-review@15
---

# Ledger 完整设计表达样本（非真实需求）

## 1 一页看懂

原先各消费者自行拉取，持久化与缓存发布先后不清，重启后容易看见不同余额。

提交与发布之间没有可审查的责任边界，报表又复用了一份可变数组。

以 Repository 为持久账目真源，Store 重放已提交快照；刷新与只读报表拆为两个 CU，共享金额与账号隔离契约。

本批交付数据及运行语义，不承担首页布局或云侧内部实现。

- 所有消费者读取同一份已提交账目 · AC-1 与 AC-2 通过；BD-2 验证写失败不发布
- 报表独立消费而不改变账目 · AC-3 通过；BD-3 验证空月份

### 本次范围

- ledger 模块中的持久化、快照发布与本地报表消费

### 范围之外

- 首页视觉实现
- 云侧内部存储与运营配置台施工
- 未来多进程同步

### 需要决定

- [Approved cloud sync contract becomes accessible.](./component-blueprint.yaml#L1259 "cloud-sync-future") · 待决 · cu-cloud-sync-future

### 需要关注

- 核对 decision:seam-shape 的取舍
- 确认报表和账页在账号切换时分别清理缓存。

## 2 用户怎么走（场景）

#### 看提交成功与失败分别如何影响账页余额。

```mermaid
flowchart TD
  Start[登录后打开账页] --> Submit{提交账目}
  subgraph 账页结果
    Submit -->|成功| Saved[显示新余额]
    Submit -->|失败| Retry[保留旧快照并可重试]
  end

```

[图源 · ledger-journey](./component-blueprint.yaml#L1489)

### 记一笔后跨消费者刷新

账页消费已提交快照，重启仍一致。

[旅程步骤 · add-entry-scenario](./component-blueprint.yaml#L925)

### 纯本地读取月度报表

离线读取当前账号的月度报表，空月份返回空集合。

1. 本地有该月账目 · 选择已有月份 · 本地聚合后发布只读报表快照

[旅程步骤 · report-scenario](./component-blueprint.yaml#L965)

## 3 谁负责什么（逻辑）

### 设计取舍

#### 直接使用账目 Repository

keep\_direct

Repository 提交先于发布，重放 Store 统一首次加载与更新；直接宿主实现足以承担当前两个本地切片。

- 每个页面独立拉取并写缓存（提交与显示顺序不可统一；重启、订阅建立期间可能看到旧余额）
- 立刻抽出 Maison provider（尚无跨宿主变体证据；增加接缝维护面而没有实际复用）

[取舍依据](./component-blueprint.yaml#L1218 "seam-shape")

账目与只读报表各有契约，共享金额和账号隔离约束。

| 能力或对象 | 责任方 | 职责与边界 |
| --- | --- | --- |
| [账目领域](./component-blueprint.yaml#L60) | ledger-team | 稳定账目投影，提交成功后消费者才能读取。 |
| [共同金额与账户隔离约束](./component-blueprint.yaml#L68) | ledger-team | 两切片共享上述契约。 |
| [本地报表领域](./component-blueprint.yaml#L125) | ledger-team | 提供按月聚合的只读快照。 |

### 跨视图责任

看LedgerRepository、LedgerStore、账目领域、账目刷新模块、LedgerRepositoryReport、LedgerStoreReport、本地报表领域、账页报表模块、账目刷新运行落点、账目服务（外部事实）在各视图中的归属与实现关系。

```mermaid
flowchart LR
  n1["LedgerRepository（运行）"]
  n2["LedgerStore（运行）"]
  n3["账目领域（逻辑）"]
  n4["账目刷新模块（开发）"]
  n5["LedgerRepositoryReport（运行）"]
  n6["LedgerStoreReport（运行）"]
  n7["本地报表领域（逻辑）"]
  n8["账页报表模块（开发）"]
  n9["账目刷新运行落点（部署）"]
  n10["账目服务（外部事实）（部署）"]
  n1 -->|publishes_snapshot| n2
  n3 -->|implemented_by| n4
  n5 -->|publishes_snapshot| n6
  n7 -->|implemented_by| n8
  n9 -->|consumes_api| n10
```

### 契约边界

| 契约 | 责任方 | 操作与方向 |
| --- | --- | --- |
| [契约明细 · create-entry-v1](./component-blueprint.yaml#L1033) | ledger-contract-owner | createEntry；app-to-ledger-service |
| [契约明细 · read-report-v1](./component-blueprint.yaml#L1138) | ledger-contract-owner | readReport；app-to-local-report |

### 数据使用与保护

| 数据 | 用途 | 保护与隔离 | 保留与清理 |
| --- | --- | --- | --- |
| [data-domain:ledger-entry](./component-blueprint.yaml#L1540) | 已提交账目与账页快照 | 敏感金额不记录到日志；账号隔离 | 持久账目按宿主留存政策，缓存随会话；退出登录清缓存 |
| [data-domain:ledger-report](./component-blueprint.yaml#L1546) | 只读月度报表 | 不复制跨账号账目；随账号与月份隔离 | 当前会话；账号切换时丢弃 |

- 已提交状态才可发布 · Repository → Store · [质量约束 · QA-1](./component-blueprint.yaml#L1523)
- 单进程恢复且账号隔离，退出登录清理缓存 · App 生命周期与 LedgerShared · [质量约束 · QA-2](./component-blueprint.yaml#L1531)

## 4 跑起来是什么顺序（运行）

#### 看 Repository 完成写入后怎样通知 Store 和账页。

```mermaid
sequenceDiagram
  participant Page as 账页
  participant Repo as Repository
  participant Store as LedgerStore
  Page->>Repo: 提交账目
  alt 成功
    Repo->>Store: 发布已提交快照
    Store-->>Page: 显示新余额
  else 失败
    Repo-->>Page: 保留旧快照并可重试
  end

```

[图源 · ledger-submit](./component-blueprint.yaml#L1503)

### 关键交互

| 流程与依据 | 顺序或参与方 | 动作与结果 |
| --- | --- | --- |
| [调用步骤 · ledger-refresh-flow](./component-blueprint.yaml#L304) | 1 | 读取账号隔离的持久集合 |
|  | 2 | 提交或聚合成功后生成不可变快照 |
|  | 3 | 发布快照后由订阅者消费 |
|  | 4 | 失败保留旧快照；重启重新加载 |
| 账目提交、发布与恢复 | 初次读取 | app-state-team · 先读取持久快照，再建立订阅 · 当前登录账号的账目 |
| 账目提交、发布与恢复 | 发布 | full-current-ledger |
| 账目提交、发布与恢复 | ledger-page | publication:ledger-changed · 首次加载后建立订阅 · 最近已提交的账目 · 移除 observer token |
| [调用步骤 · ledger-report-flow](./component-blueprint.yaml#L514) | 1 | 读取当前账号已提交账目 |
|  | 2 | 按月份聚合金额 |
|  | 3 | 发布不可变报表快照 |
|  | 4 | 失败保留旧报表；账号切换丢弃缓存 |
| 报表首次读取与快照更新 | 初次读取 | app-state-team · 本地读取并按月份聚合 · 当前账号、当前月份 |
| 报表首次读取与快照更新 | 发布 | 按月聚合的不可变报表 |
| 报表首次读取与快照更新 | report-panel | publication:report-ready · 首次加载后建立订阅 · 最近已聚合的报表 · 移除 observer token |

### 状态归属

| 流程 | 持有方 | 状态 | 持久化、缓存与调和 |
| --- | --- | --- | --- |
| 账目提交、发布与恢复 | LedgerRepository | durable-ledger | sqlite:ledger-entry · LedgerStore · 已提交 Repository 版本为准；失败写操作不发布。 |
| 报表首次读取与快照更新 | LedgerRepositoryReport | empty；current；stale | 账号内已提交账目；报表缓存不回写账目。· LedgerStoreReport · 账目版本更新后重新聚合，不调用远程写接口。 |

### 结果与恢复

| 触发情形 | 用户看到什么 | 依据 |
| --- | --- | --- |
| 账目提交、发布与恢复 · 写入失败 | 保留旧快照并提供重试入口 | [恢复 · ledger-refresh-flow / reload-ledger](./component-blueprint.yaml#L255) |
| 账目提交、发布与恢复 · 订阅失败 | 重载 Repository 快照后重建订阅 | [恢复 · ledger-refresh-flow / reload-ledger](./component-blueprint.yaml#L255) |
| 账目提交、发布与恢复 · 进程重建 | 从持久账目重建 Store | [恢复 · ledger-refresh-flow / reload-ledger](./component-blueprint.yaml#L255) |
| 报表首次读取与快照更新 · 写入失败 | 本地读取失败时保留旧报表 | [恢复 · ledger-report-flow / reload-ledger](./component-blueprint.yaml#L463) |
| 报表首次读取与快照更新 · 订阅失败 | 重新读取并聚合 | [恢复 · ledger-report-flow / reload-ledger](./component-blueprint.yaml#L463) |
| 报表首次读取与快照更新 · 进程重建 | 丢弃会话缓存后重新聚合 | [恢复 · ledger-report-flow / reload-ledger](./component-blueprint.yaml#L463) |
| 首次使用 | 没有本地数据时显示空状态，等待首次成功提交。 | [路径 · add-entry-scenario / 首次使用](./component-blueprint.yaml#L961) |
| 已有账目 | 离线可查看旧快照，写失败不清空。 | [路径 · add-entry-scenario / 已有账目](./component-blueprint.yaml#L963) |
| 无该月账目 | 返回空报表，不请求外部服务。 | [路径 · report-scenario / 无该月账目](./component-blueprint.yaml#L988) |
| 有效账号与已提交数据 | 提交成功后账页显示新余额，重启后保持一致 | [用例分支 · ledger-refresh / success](./component-blueprint.yaml#L351) · [AC-2](./component-blueprint.yaml#L644) |
| 本地数据不可用或写失败 | 保留旧快照，不发布新余额 | [用例分支 · ledger-refresh / failure](./component-blueprint.yaml#L369) · [BD-2](./component-blueprint.yaml#L656) |
| 当前账号该月存在已提交账目 | 月度报表等于本地已提交账目聚合 | [用例分支 · ledger-report / success](./component-blueprint.yaml#L573) · [AC-3](./component-blueprint.yaml#L768) |
| 该月无账目 | 返回空报表，不修改账目 | [用例分支 · ledger-report / empty](./component-blueprint.yaml#L591) · [BD-3](./component-blueprint.yaml#L780) |

## 5 代码落在哪（开发）

1 个涉及模块，8 个不同文件。

### 账目刷新模块

Host-owned ledger seam

<details><summary>src/ledger、test/ledger（5 个文件）</summary>

```text
├── src/ledger/
│   ├── LedgerEntry.ets
│   ├── LedgerFeature.ets
│   ├── LedgerRepository.ets
│   └── LedgerStore.ets
└── test/ledger/
    └── LedgerFeature.test.ets
```

</details>

[文件声明 · ledger-module](./component-blueprint.yaml#L629)

### 账页报表模块

报表消费独立只读缓存。

```text
├── src/ledger/
│   ├── LedgerReport.ets
│   └── LedgerReportModel.ets
└── test/ledger/
    └── LedgerReport.test.ets
```

[文件声明 · ledger-report-module](./component-blueprint.yaml#L751)

### 接口摘要（1 个类，2 个方法）

#### LedgerRepository

- [commit](./component-blueprint.yaml#L715) · 原子持久化成功后返回；失败抛错，缓存不发布。
- [load](./component-blueprint.yaml#L722) · 按当前账号读取已提交集合。

### 组件选型

| 目标 | 选择 | 已有资产 | 理由 |
| --- | --- | --- | --- |
| [账目刷新模块](./component-blueprint.yaml#L1249 "ledger-page-custom") | 自定义实现 |  | 现有共享组件索引无对应账页，本切片实现账户内快照展示与提交入口。 |

## 6 装在哪、跑在哪（部署）

保持固有拓扑，刷新与报表在各自本地消费点落盘。

- [账目刷新运行落点](./component-blueprint.yaml#L841) · 本部件侧实现与回归 · 只保留上一份快照并显示重试入口。
- [纯本地报表运行落点](./component-blueprint.yaml#L859) · 本部件侧实现与回归 · 只保留上一份快照并显示重试入口。
- [账目服务（外部事实）](./component-blueprint.yaml#L877) · 提供获准 API · 本地旧快照仍可消费，写操作失败不发布。

运营配置台；负责入口开放配置；本部件不消费其施工，未创建根级 contract。

## 7 怎么拆着做

### ledger-refresh

持久化提交先于发布，首次加载与订阅重放一致，失败时保留上一份账目快照。

- 交付 · Ledger mutation, publication, consumer refresh, recovery and host seam are constructable.
- 安全中间态 · 刷新切片独立构建；报表切片未上线时，现有账页仍能从 Repository 恢复并刷新。
- [CU 明细 · ledger-refresh](../ledger-refresh/change-unit.yaml)

### ledger-report

独立交付本地账页报表读取，复用共同金额模型，保留账目刷新切片的安全中间态。

- 交付 · 报表加载、缓存快照和失败回退可以独立施工。
- 安全中间态 · 报表未接入时保持既有账页；报表失败仅展示上次缓存，不改变持久账目。
- [CU 明细 · ledger-report](../ledger-report/change-unit.yaml)

## 8 怎么算做完

### 共同金额与账户隔离约束

| 验收 | 操作与输入 | 可观察结果 | 验证重点 |
| --- | --- | --- | --- |
| [AC-1](./component-blueprint.yaml#L81) | 建立账号内测试数据；执行本切片动作并检查结果 | 金额保留十进制字符串，两个切片只读取当前账号 | 持久化、发布与账号隔离 |
| [BD-1](./component-blueprint.yaml#L93) | 账号切换 | 旧账号缓存全部丢弃 | 状态保持与恢复 |
| [NFR-1](./component-blueprint.yaml#L103) |  | 本地首次读取时间 &lt;= 500 ms | 可重复的计时样本 |

### 账目刷新模块

| 验收 | 操作与输入 | 可观察结果 | 验证重点 |
| --- | --- | --- | --- |
| [AC-2](./component-blueprint.yaml#L644) | 建立账号内测试数据；执行本切片动作并检查结果 | 提交成功后账页显示新余额，重启后保持一致 | 账页显示新余额且重启后保留 |
| [BD-2](./component-blueprint.yaml#L656) | 持久化失败 | 保留旧快照，不发布新余额 | 状态保持与恢复 |
| [NFR-2](./component-blueprint.yaml#L666) |  | 提交到消费者可见时间 &lt;= 500 ms | 可重复的计时样本 |

### 账页报表模块

| 验收 | 操作与输入 | 可观察结果 | 验证重点 |
| --- | --- | --- | --- |
| [AC-3](./component-blueprint.yaml#L768) | 建立账号内测试数据；执行本切片动作并检查结果 | 月度报表等于本地已提交账目聚合 | 持久化、发布与账号隔离 |
| [BD-3](./component-blueprint.yaml#L780) | 月份无账目 | 返回空报表，不修改账目 | 状态保持与恢复 |
| [NFR-3](./component-blueprint.yaml#L790) |  | 本地报表聚合时间 &lt;= 500 ms | 可重复的计时样本 |

### 待定问题及解锁条件

| 问题 | 状态 | 适用时点 | 责任方 | 解锁条件 |
| --- | --- | --- | --- | --- |
| [待决定事项](./component-blueprint.yaml#L1259 "cloud-sync-future") | 待决 | cu-cloud-sync-future | cloud-contract-owner | Approved cloud sync contract becomes accessible. |

- [打开设计原件](./component-blueprint.yaml)

新增设计事实：任何失败都会自动保存部分账目。
