# 部件内设计阶段：宿主适配指南

## 新版 profile 接入

通用 profile 由原请求进入共同蓝图、八章与施工循环。已有领域 lens 的 profile 在同一通用设计上提供自己的视角和约束。两者都可从 `framework/harness` 运行 `npx ts-node scripts/goal-mode-entry.ts --prepare-run --run-mode attended --feature <请求 ID> --adapter <adapter> --requirement-file <原文>`，也可使用 `scripts/goal-runner.ts` 带相同目标、来源和 `--detach` 后台推进。手动只做设计时走 `component-design`。

外部或内网 profile 仍应提供实际产品根、源码种类、参与构建的工程配置和依赖输入，以及所需的原生编译、测试和装机能力。真机结果携带受测包身份、用例与步骤结论、当前图片或控件树及其明确归属。无设备或原生图片能力时对应观察保留缺口。

Maison 的 `spec/plan` 阶段执行、视觉分档与 provider 金丝雀、三份施工投影文件退出接口。扩展取材、评审发布、工件发布与第三方标识沿其各自声明；已有源码契约或具名测试计划可按授权明确传入。通用与专用视角共享仓内链路，真实外部 profile、设备及跨 CU 组合分别验证。

> **受众**：把自己的需求管理 / 评审 / 归档系统接到 AgentMaison 的**宿主工程开发者**。
>
> **定位**：这是宿主适配的**唯一人读入口**。它只串联解释三条接缝的方向、时点、责任和最小
> 接入流程；**精确字段真值在发布件内的 schema 与 checker 里**（本文逐条点名），本文不复制
> 出第二套可漂移的协议描述。
>
> **适用框架版本**：3.1+。
>
> **样例值都是示例，不是约定**：本文与 `samples/` 下所有样例中的 `ledger-app-blueprint`、
> `ledger`、`requirements/ledger.md`、各 `sha256:` 与 `revision` 都取自 framework 自己的
> 开发夹具，**接入时必须整体替换为你们工程的真实事实**——blueprint id、component id、项目内
> 来源路径、该路径下文件的实际原始字节 hash、被评审的实际 revision。样例的价值在于**形状与
> 失败语义**，不在于这些值。

---

## 1. Maison 与宿主的责任边界

AgentMaison 从 3.1 起把**部件演进蓝图**定位为"每项正式需求在当前架构部件内的设计权威"
（组织侧常把这个活动称为 **Story Design**）。它不是"复杂需求才启用的可选路线"。

创建、继续、查看、质询与调和设计都从
[`/component-design`](../../skills/project/component-design/SKILL.md) 进入，宿主无需调用内部 P1。
入口按请求和已有产物从未完成步骤继续：草稿继续设计与质询；只读不改 canonical，重入或重跑
checker 不自动升 revision；只有被接受的新事实、权威裁决或冲突解决才按既有规则修订。
用户要求完整交接时，admitted 且 0 CU 的蓝图经既有设计准备流程首次分解；已有 CU 复用，
不重复创建。局部请求不强制分解或交接；完整交接仍要求 admitted 蓝图、1..N canonical CU、
`design_refs`、readiness 与当前人读文档链接。两者均不自动启动施工或闭环。

上述停止点适用于直接设计请求。用户已授权正式完整交付时，原始需求从 Goal 公共入口进入同一 runtime，由它调用设计职责、真实独立质询与原检查/consumer，准入后沿 P2 接正常 CU；全部适用CU完成不代签原部件终点；同一root按原授权继续必要工作，原producer正式记录并重读校验closure、装配及独核证据；宿主不再先自行完成全部初始设计，也无需新增设计回调。原始材料、可信授权和显式用户截止跨设计/施工保持连续，真实activity沿原请求统计，运输能力及真实完成结论按 [统一入口](project-entry.md) 披露。

| 谁 | 负责什么 |
|---|---|
| **宿主** | 从你们自己的需求系统**获取**原始材料、按你们的规定**脱敏**、把结果**物化**成项目内的文件；接收 Maison 输出的评审投影并装配成你们的评审 / 归档件；把评审结论按结构化格式送回 |
| **Maison** | 按请求创建或继续设计；完整交接时使蓝图 admitted、首次分解或复用 1..N canonical Change Unit 并派生 readiness；输出确定性的评审投影，被接受的新事实或授权裁决按既有调和规则生成新 revision |

### 1.1 设计期内容与下游分工

设计 owner 在 canonical 蓝图完成 4+1：场景（+1）与旅程、逻辑边界和模型、运行顺序与分支/恢复、开发目录/文件与组件、适用部署落点和外部配套；同时写清选择与被否方案、质量属性、数据生命周期和验收。实读应能回答需求/范围、当前问题、工作方案、模块责任、选择依据、CU 交付与安全中间态、风险验收七问。详细程度取决于真实关切，不按行数压缩必要细节。

会被 CU 引用的设计目标在 canonical 蓝图记录适用的验收、契约与用例。已有设计承诺从各引用重新读取。无法从稳定引用推导的施工映射由 canonical CU 保存，修改范围沿原请求的授权和实际产品范围核对。

引用一个目标即整体继承其设计内容。共享目标放引用方共同承担的设计内容，各单元专属验收、文件和用例留在对应目标。输入读口只合并同一适用范围中的内容，同身份冲突须交回设计责任方。

六类可选表达为背景/目标/范围、被否方案、术语含义、场景旅程、部署参与方/上线协同、质量属性/数据生命周期，位置与形状见 [P1 写作约定](../../skills/reference/app-component-blueprint-workflow.md#2-写入同一蓝图)。真正缺失每节一行集中提示，明确未知/不适用分别保留；形状错误由原 validator 给 WARN，不增加缺字段门禁、不改 schema。模型字段的可选 `description/source_ref` 沿现有加载/投影透传，展示保留有值事实、真实非法形状如实说明；来源只引用设计期已有材料，不把未来施工文件当输入。

设计里的真机验收写明动作、目标状态和所见。工具用当前设备取得原生执行、截图和控件树，独立方核对用户原图与该状态。缺真实元素或界面依据时，保留实际观察缺口。编译、UT、真机专项按需从当前蓝图与正式 CU 读取各自输入。

标题与本次改变分别写 review_summary.title/summary，概述末在既有叙述中连起总体方案；通用决策选择写 conclusion、rationale 解释原因。术语含义取自 glossary 原词条，实际消歧写入 `terminology_mapping` 决定，`sample_usage` 用于对照用法；需求所指已有页面/入口在发现时按相关标题资源真实使用位置、路由/入口链及必要前序需求消歧，不要求三类齐全、不全仓盘点或启动编译/设备。把结论写在实际采用的设计位置并链接原件，canonical_module 仍指模块、不能填页面类名，不新增页面表或字段。代码识别当前对象，不取代当前目标要求；证据足够自主据证定，不足/冲突才如实假定或 unknown 并沿原待确认机制处理，不靠循环理由或冒称已调和/已确认。新页面及授权内自主选择如实称方案，不冒充已有事实、不一律要求用户确认，原术语确认规则不变；模型字段 description 表达约束/单位。运行章简述发布和恢复，完整载荷、处理与重试规则，以及根 `contracts[].table_schema` 的列、约束、默认值和编码沿同版 YAML 链接查看。

设计 owner/App lens/独立质询沿现有问题检查存储的库名/版本、安全级别/是否加密、主键唯一、升级及敏感字段（table_schema + data_domains.security + 既有叙述）；逐项核真实依赖失败与用户中断，已有 selection/OTP 等内容归 boundaries/failure_recovery，真缺才补，不为 mock 编外部故障。错误/幂等键、涉及跨会话重复卡时的策略与主键明确；quality_attributes 对兼容、安全隐私、UX 深浅色/无障碍、打点/性能给实际结论，不涉及给理由，不凑量化阈值。决定与 generated_graphs 使用现有 label 写中文名称，稳定 decision_id/graph_id 不变；缺 label 沿原回退，不自动翻译或新增检查。App 根问题与独立质询的回答使用中文，代码/API 名可保留。这些不增加机器字段/scope/阻断，也不降级现有 typed、来源、授权及 P0 检查。

作者在 `contracts.state_management[].ordered_steps` 写真实调用者、返回、等待、失败分支和后续动作。复杂时序在 `generated_graphs` 记录，`label` 写一句看点，`source_view_id` 指定正文位置。两方简单交互由短表展示。真实字段和签名通过同版 YAML 链接查看。具体选图规则见 [P1 工作流](../../skills/reference/app-component-blueprint-workflow.md#完整调用设计与时序图)。

物理表结构仍按已发布根 `contracts[].table_schema` 约定承载。其它结构位置误写该键时，仅 WARN 指明实际路径及正确位置，作者沿原设计责任修正；不自动搬数据、不扩节点挂载兼容/字段别名/schema、不影响 admission/readiness。合法根级单表/库级不报错位，未声明不告缺失，说明/引用/代码字符串中的同名词不算声明；其它独立 BLOCKER 保持原规则。

八章正文说明方案、角色、调用和验收，文件组可展开。精确条目用相对链接打开同版蓝图和 CU。

同一未完成交付的活动 CU 在无运行或已停住时通过既有正式修订接点提交精确旧引用与候选。读口按当前 canonical 内容派生局部契约和适用验证。运行中的单元处理完现有调用和写权后再接对应修订，原请求和有用原件继续保存。

纯文字修订同样遵守上述资格，保持原职责、提供项、依赖与写集。当前没有 CU 内容修订 CLI，使用既有 `reviseChangeUnitContent` API；临时候选与调用示例见[未完成 CU 内容修订](../concepts/blueprint-design-inputs.md#未完成-cu-内容修订)。不得用 `--accept-candidates` 重复接受或直接覆盖 canonical。

### 1.2 部署视图与外部参与方

deployment 是否适用依据部件固有的运行拓扑：平台、进程、独立持久化和外部边界；不随单次需求切换。适用性与本次 `evolution_impact` 正交，适用 deployment 仍进入已有独立质询；不适用保留依据。适用时所有场景（含纯本地场景）的 `deployment_refs` 都要指向本部件实际运行节点，外部节点不能代替本部件落点。

云服务、HA、配置台等外部节点只记录当前事实，`current_state = target_state`，不声明变化。蓝图根级 contracts 只登记本部件实际消费/提供的接口，由消费 CU 的 `design_refs` 认领契约及指向外部节点的 relation，并承担本部件这一侧的证据。外部方自己的施工中本部件不消费的部分，阻挡切片时用既有 gap 与 CU blocker 说明解除条件，其余写 `coordination/rollout`，不建根级 contract、不冒充本部件 CU 已完成外部施工。rollout 表示配套顺序，不转成 `requires` 或执行授权。

Maison 从真实用户请求运输不透明单据定位符，决定本请求何时取材及交付。单据语义、凭据、
端点、外部系统权限和实际归档协议由宿主解释。Maison 核对以下项目材料：

- **项目内相对路径**的 `source_ref`（可带 `#fragment`）
- 该路径下文件的**原始字节 sha256**
- `provenance`（来源种类 / 证据强度 / 提取方式 / 观测时间）
- `authority`（谁为这份材料负责、上游是否显式标为正式需求）

---

## 2. 三条接缝一览

三条接缝**方向不同、owner 不同、彼此独立**。特别注意 publication 与 feedback 方向相反，
**不是**同一条接缝的两半，不要用一个 provider 同时做两件事。

| # | 接缝 | 方向 | 触发时点 | 生产者 | 消费者 | required/optional |
|---|---|---|---|---|---|---|
| 1 | `requirement-source-materialization` | **宿主 → Maison** | 本请求首次选路和绑定来源前 | 宿主取材脚本 | Maison 统一前门和蓝图 builder | 外部来源 **required**（见 §3.0） |
| 2 | `blueprint-review-publication` | **Maison → 宿主** | 完整设计准入后交付同版 review，短设计正式绑定或完整设计准入后按请求交付 Story | Maison 确定性 renderer、受限 Story 作者与归档协调器 | 设计读者、宿主归档适配器 | 外部归档按请求选择 |
| 3 | `blueprint-review-feedback` | **宿主 → Maison** | 评审产生结论**之后** | 宿主评审系统 / 评审人 adapter | Maison 既有 reconciliation | **optional** |

```text
原用户请求 → ① 取材物化 → 统一前门判档 → 短设计正式绑定／完整设计准入
  → ② 本地设计交付；按请求成文和归档读回 → 按原终点结束或开始施工
  → ③ 宿主评审反馈 → Maison 原设计责任方调和
```

---

## 3. 接缝 1：requirement-source-materialization（宿主 → Maison）

### 3.0 什么时候必须用这条接缝

先由统一前门按真实用户原话定位请求和外部单据，再执行本请求的取材绑定。验证材料后才依据七项事实决定短设计或完整设计。小型保留已绑定的原 request 与验收来源；完整设计沿原质询和准入处理。特别简单的本地请求依既有入口保留原用户来源。[统一前门](project-entry.md)

**单一判据**：每项进入蓝图的当前需求最终必须形成**至少一个合法 `currentScopeItem`**（项目内可解析
`source_ref` + 原始字节 hash + provenance + authority）。达成方式有两条，**都合法、产出同一
形状**：

| 输入来自 | 走哪条 |
|---|---|
| 你们的需求系统 / 外部 provider | **必须**用本节的 `requirement-source-materialization@1` 文件接缝 |
| 直接人工、inline、或已在项目内的本地文件 | 由蓝图 builder 直接规范化为同一 `currentScopeItem`，**不必额外制造一份 provider manifest** |

也就是说：**小正式需求由人直接给需求文本时，不需要为此多产一个 JSON**；这条接缝是给"有宿主
provider 参与"的场景用的。但两条路径都**不得无来源、凭模型转述**生成 scope item。

### 3.1 契约与校验入口

| 项 | 值 |
|---|---|
| 发布件内 schema（SSOT） | `framework/harness/schemas/requirement-source-materialization.schema.json` |
| artifact 标识 | `requirement-source-materialization@1` |
| 校验入口 | `check:component-blueprint` 的 `--materialization <path>` 模式（**没有新的顶层 CLI**） |
| 来源解析 | 复用既有 `resolveCurrentScopeSource`：项目相对路径 + 原始字节 hash |

```bash
cd framework/harness
npm run check:component-blueprint -- \
  --project-root <宿主工程根> \
  --blueprint <blueprint-id> \
  --materialization doc/requirements/ledger-materialization.json \
  --json
```

### 3.2 你要产出什么

宿主把需求材料**落到项目内**（例如 `doc/requirements/<name>.md`），再产出一份物化清单指向
它们。清单每一项对应蓝图里的一个 `current_scope_item`：

| 字段 | 含义 | 必填 |
|---|---|---|
| `item_id` | 稳定 id，跨 revision 保持同一语义身份 | ✅ |
| `kind` | `requirement` / `goal` / `invariant` / `high_risk` | ✅ |
| `source_ref` | **项目内相对路径**，可带 `#fragment` 定位片段 | ✅ |
| `source_sha256` | 该文件**原始字节**的 `sha256:<64 hex>` | ✅ |
| `source_revision` | 你们系统里的版本标识（可选，**不能替代内容 hash**） | — |
| `provenance` | `source_kind` / `source_ref` / `observed_at` / `evidence_strength` / `extraction_method` | ✅ |
| `authority.owner` | 谁为这份材料负责 | ✅ |
| `authority.formality` | `formal_requirement` / `non_formal_maintenance` / `unspecified` | ✅ |

> `provenance.source_ref` 必须与顶层 `source_ref` 逐字一致。
>
> `authority.formality` 为 `formal_requirement` 时，上游分类具有权威性。`unspecified`
> 始终保留原值。原用户明确指定该单做设计时已确认用途；只有仍会影响范围或交付的缺口才需要确认。

### 3.3 失败行为（照此实现你的 adapter）

| 情况 | Maison 行为 |
|---|---|
| 正式需求**缺**物化材料 | 结构化 **blocker**（带 owner 与解除条件）；**不会**凭转述补造 scope item |
| `source_ref` 在项目内解析不到 / 不是文件 | `materialization_source_unresolvable` |
| 带 `#fragment` 但文件里找不到该片段 | `materialization_source_unresolvable` |
| 声明 `source_sha256` ≠ 文件实际原始字节 | `materialization_source_hash_mismatch`，**同时报告两值**，不按任一侧取胜 |
| 同一 `item_id` 出现两份不同字节 | `materialization_source_conflict`，**fail-closed**，禁止 last-write-wins |
| `blueprint_id` / `component_id` 与目标工作区不一致 | `materialization_blueprint_mismatch` / `materialization_component_mismatch`（跨工作区材料不得混用） |
| 缺 `authority.owner` | `materialization_authority_missing` |

### 3.4 随包样例

- 有效：[`samples/requirement-source-materialization.valid.json`](samples/requirement-source-materialization.valid.json)
- 无效（hash 冲突）：[`samples/requirement-source-materialization.invalid-hash.json`](samples/requirement-source-materialization.invalid-hash.json)

---

## 4. 接缝 2：blueprint-review-publication（Maison → 宿主）

### 4.1 契约与校验入口

| 项 | 值 |
|---|---|
| 发布件内 schema（SSOT） | **复用** `framework/harness/schemas/app-component-blueprint.schema.json`（**没有平行的 publication schema**） |
| renderer | `framework/harness/scripts/utils/blueprint-review-projection.ts`（确定性、单向派生） |
| 产物 | 工作区内 `<features_dir>/<blueprint_id>/blueprint/component-blueprint.review.md` |
| 生成与校验入口 | `check:component-blueprint --write-review` 默认本地生成；`--projection <path>` 同源校验 |

```bash
npm run check:component-blueprint -- \
  --project-root <宿主工程根> \
  --blueprint <blueprint-id> \
  --projection doc/features/<blueprint-id>/blueprint/component-blueprint.review.md
```

### 4.2 你拿到什么

默认本地文档由 Maison 生成：

```bash
npm run check:component-blueprint -- --project-root <宿主工程根> --blueprint <blueprint-id> --write-review --json
```

写入 resolver 定位的蓝图同目录，不支持第二输出路径。当前可解析、身份有效的蓝图即可生成，含仅定稿蓝图、尚无 CU 的评审交付；草稿显示真实准入与缺口，不要求先通过含质询结果的完整准入。checker FAIL 与 review_document current/refreshed 分别报告：非零退出码不等于未生成，生成成功不等于准入通过；真正解析/来源错误及其它 BLOCKER 仍按原规则处理。无参 checker 只读展示文档当前/过期/缺失及重建命令；`--write-review` 不与材料模式混用。内容变化后的调用结束前重建，包含局部修改、草稿和质询写回；不升 revision、不重签或重做设计。接受、readiness、整批持锁指针调和与 B1 自动刷新；文档失败只披露和重建，不影响原业务结论。

设计作者在承担行为的原目标写事实和取舍，依 [P1 工作流](../../skills/reference/app-component-blueprint-workflow.md#按评审问题写说明) 渲染并打开成稿。现场使用原件和当前格式，由 `--write-review --json` 或 `--projection` 校验。

主 agent 把评审稿位置和八问写进独立质询任务。独立方先据用户原文、参考图和真实裁决辨明对象和预期，再读八章正文与宿主原件。

作者采纳建议前核原需求和授权。数据交接、跳转或清栈修订须沿原承载同步步骤、分支、图与状态。返修先核源，再读受影响正文、图及消费者。

渲染结果与准入分别报告。坏图在原处说明，无法绘制时保留图源。

投影是 Markdown，头部 frontmatter 精确绑定蓝图身份和当前有效 CU 内容：

```yaml
---
derived_from:
  artifact: component-blueprint@1
  component_id: <…>
  blueprint_id: <…>
  revision: <n>
  source_fingerprint: sha256:<…>
  artifact_sha256: sha256:<…>
  change_units:
    - change_unit_id: <unit-id>
      binding: bound
      identity_neutral_digest: <digest> # 仅 canonical 能确定原架构相关集合时提供
projection: component-blueprint-review@15
---
```

正文依次展示一页看懂、场景、逻辑、运行、开发、部署、施工拆分与验收。精确明细用相对路径和原始 YAML 行号定位。

参考 G 节的独立质询按本蓝图及已有 CU 的有效调用原件逐 scope 重建：仍为 blocker 的问题与依据、待人决定项直接列出；曾被否定而后续明确关闭的 scope，在两次质询所读作者内容有变化时保留原问题与复核结果，称“改稿后关闭”，只说明先后顺序，不逐题归因到具体改动。作者内容未变即关闭的 scope 仅呈现去重后的撤回数量及相关有效原件相对链接；例行覆盖项留在最近有效原件。逐 scope 核对实际独立调用、原报告和当前签发材料。漏项、未完成、失去独立性或不可解析的交回不能证明对应问题关闭。无关并发变动保留为观察。依赖发生变化时，只把相关问题交原责任方重核。完整提示、输出、被审稿和格式错误原文继续保存在原 goal-runs 调用目录，不新增问题台账，不参与准入；无关联 run 时仍展示蓝图已有未决项，并说明缺原件、无法确认历史关闭或撤回。原件发生有效变化后沿同一 `--write-review` 入口刷新，原件差异由既有全文比较提示重建，不升蓝图 revision。

Maison 收集当前精确绑定正式 CU 的目的、交付、依赖和安全中间态。施工使用由实际 design_refs 绑定的 typed 内容，评审稿用于阅读。

单元格统一取值保留 string/number/bool/list，false/0 非空；已知业务键用专用格式，陌生业务键一层键值、不递归 dump，深层已有声明暂未展开如实说明。直接数组和业务对象的数组值支持一层扁平记录：业务键值为字符串、数字、布尔值或 null 时，按原顺序逐项显示“键：值”，记录间清楚分隔；仅深层对象/数组成员保留占位，同数组其它扁平成员不丢，不递归展开或特判 errors 别名。标量数组、显式空字符串、null、空集合及原 Markdown 转义/链接保护保持。按所在结构排除机制元数据，来源/验证引用保留；不产空表/整空列，每节一行集中源缺项，缺失不冒充不适用。

作者图按 `source_view_id` 归入正文，图前的 `label` 讲清看点，分支使用同一业务名称并走到终态。跨视图关系、模块依赖、表的键引用和目录只取真实声明。

相同 DTO/模型需核字段/语义/约束/来源后复用，保留 nullable 与 required 等差异；UI/恢复/验收/写集只主责处完整展示，其余链接，并保留每 CU 精确范围和多源关联，不全局删同值列。显式空对象/数组为“无”，false/0 保真，缺项汇总仅处理 renderer 标记、不改作者文本；框架枚举按消费字段中文化，未知值/API/自由状态原样。

页面清单来自 components.kind/useCases.ui_bindings；界面说明旁按精确 source_refs 配对应已登记截图，每张图片一次，追溯表等其它位置链接；journey_steps 中完成后去向文本保留。renderer 不自动推断页面导航图：navigation 只有 config_files，不从共享动作连页面边或由文字去向推路由；作者旅程总览只表达已明确的顺序。renderer 只输出已登记图片引用，不读外部图像字节作新设计事实/绑定输入。验证 A 是 canonical/CU/图片原样隔离副本、只验证展示；B 另存明确补完整调用步骤及派生图的设计变体，验证生成/质询和真实 Mermaid 预览，不混入 A、不声称原样副本凭空四图。原宿主不执行会写指针/文档的 readiness；用户集成发布件后在原工作区定向补时序、按既有修订复检文档/readiness，保留其它有效设计、不重置重做。设计专项不代替后续施工端到端验收。

已有图各展示一次，无法归属的图在总览说明。可确定的图问题原位诊断，真实设计与准入由原规则判断。

owner 指针待升版时保留 CU 自身契约，模块/设计链接待绑定，合并集合标“待指针升版后显示”，不填假摘要、不承诺 carry-forward。当前精确绑定的 CU 若某层级相关性须靠外部 catalog 才能确定，则省略中立摘要，精确绑定与声明集合仍展示；原摘要算法/字段不变，不把省略变成新增来源缺口或阻断。单项坏 CU 不妨碍其余设计展示，缺口附 id/路径/原因；生成成功不等于来源完整或准入通过。内部刷新与外层补生成按整个尝试最终状态汇总，实际写入路径保留。

### 4.3 交接 readiness 的独立结论

指针调和非 busy 后，readiness 对全部未退役（含已完成旧 CU）且原设计判定 constructable 的单元，复用 `deriveBlueprintSkillInput` 默认只读模式完整检查 canonical acceptance/contracts/use_cases。另一类 absent 不漏掉已声明的坏 use_cases；Feature 的阶段用例不反向参与设计投影，未对齐当前设计时由既有定义缺口和 plan 对齐门交 plan 重建。absent 提示“设计期未写入，将由 spec/plan 补”并明确责任，不新增缺字段机器门禁；canonical 已声明的坏形状、来源、写集或冲突为 invalid，复用原原因使 perUnit blocked/not-ready，不等运行中再首次发现。

校验按当前设计和 canonical CU 身份推导施工输入，结果只表示本次设计交接和已验证条件。真实缺口回原负责方，真实写入失败或并发变化沿接收事务处理。

designOnly 不调用依赖未来 plan.design_ref_mappings 的 componentProjectionErrors；合法组件索引/typed UI 设计无需提前写 change_unit。plan 及后续组件映射检查完整保留，组件选型设计仍经原门，不新增替代检查。

### 4.4 铁律：投影相对蓝图与 CU 零新事实

- 投影由 canonical 蓝图和 CU 单向确定性派生。Story 采用业务文体，交付时核对本次设计依据、文稿和读回，保留原设计权威。
- 宿主仍可附 spec 等附件；部件设计权威继续在蓝图，CU 保持施工契约职责。
- 同一收集/renderer 全文比对，蓝图变化为 `publication_derived_from_mismatch`，CU 集合/内容变化为 `publication_change_units_mismatch`，旧格式为 `publication_projection_format_stale`；可同时报告。相同来源/格式正文不同为 `publication_projection_content_mismatch`，不推断新增事实或格式升级。来源缺口为 `publication_change_units_unresolved`，不能声称来源完整。
- 上述差异从当前 canonical 重建即可；旧 @1 格式不用修改 canonical revision。归档适配不可用时，本地文档仍默认交付；用户明确要求归档时保留本单待办与续办条件。

Maison 在短设计正式绑定或完整设计准入后按原请求派发 Story 交付。宿主负责目标系统的备份、条件写及读回。[Story 类扩展的职责映射](#7-story-类扩展的职责映射)

### 4.5 随包样例

- 有效：[`samples/blueprint-review-projection.valid.md`](samples/blueprint-review-projection.valid.md)
- 历史无效样例（投影新增设计事实，保留旧格式，单独校验同时报格式过期）：[`samples/blueprint-review-projection.invalid-added-fact.md`](samples/blueprint-review-projection.invalid-added-fact.md)；当前正文新增事实反例由测试在当前有效投影上追加事实后验证。

完整样例由一个充实的框架表达夹具生成，展示两个 CU 共享/专属目标与 4+1 细节；它不是真实需求，不能替代宿主下一项正式需求从设计写作、只读校验到下游实际投影消费的验收。

---

## 5. 接缝 3：blueprint-review-feedback（宿主 → Maison）

### 5.1 契约与校验入口

| 项 | 值 |
|---|---|
| 发布件内 schema（SSOT） | `framework/harness/schemas/blueprint-review-feedback.schema.json` |
| artifact 标识 | `blueprint-review-feedback@1` |
| 校验入口 | `check:component-blueprint` 的 `--feedback <path>` 模式（reconciliation intake） |

```bash
npm run check:component-blueprint -- \
  --project-root <宿主工程根> \
  --blueprint <blueprint-id> \
  --feedback doc/reviews/ledger-r2-feedback.json
```

### 5.2 四类反馈必须显式区分

| `kind` | 含义 | 额外要求 | 能否成为设计权威 | 校验通过后是什么 |
|---|---|---|---|---|
| `opinion` | 意见 | — | ❌ | 只记录，**不进入 reconciliation** |
| `fact_supplement` | 事实补充 | 必须带 `evidence_refs` | ❌（作为证据被消费） | **事实候选**——可进入 reconciliation |
| `suggestion` | 建议 | — | ❌ | 只记录，**不进入 reconciliation** |
| `authoritative_ruling` | **授权裁决** | 必须同时带 `authority`（`owner` + `role`）与 `decision`（`verdict` ∈ accept/reject/amend + `rationale`） | ✅ | **裁决候选**——可进入 reconciliation |

**只有** `authoritative_ruling` 且 authority、`source_revision`、决策语义三者齐备，才能进入
`decided_with_authority`。缺任一项 → `review_feedback_authority_insufficient`，只能记为
意见 / 建议。非 `authoritative_ruling` 携带 `decision` → `review_feedback_non_ruling_carries_decision`。

> **校验通过 ≠ 已被接受。** `--feedback` 只判**候选资格**：它没有"Maison 已接受"这个输入，
> 因此不会、也不能声称任何反馈已被采纳或已升 revision。是否接受由蓝图的 write owner 裁决。

### 5.3 被**接受的**反馈产生新 revision，不回写旧 revision

```text
revision N（被评审）
   │
   ├── opinion / suggestion ──────────────▶ 只记录，永不进入 reconciliation
   │
   ├── fact_supplement（带 evidence）─┐
   └── authoritative_ruling（authority + source_revision + decision）─┤
                                      │  ← intake 到此为止：**只判候选资格**
                                      ▼
                          蓝图 write owner 裁决是否接受
                                      │（接受）
                                      ▼
                          经既有 reconciliation ──▶ revision N+1
                             · 受影响的 P1 派生结论标 stale 并按新 revision 重算
                             · revision N 原样保留为历史，不被修改
```

**`--feedback` 的输出是候选，不是结果**：`authoritativeRulingCandidateIds` /
`factSupplementCandidateIds` / `requiresReconciliation`。它们表示"够格进入 reconciliation"，
**不表示已被接受、更不表示已升 revision**。未被接受的候选不改变任何 revision。

- `source_revision` 必须指向**当前** canonical revision；指向旧 revision →
  `review_feedback_stale_source_revision`（这正是"不得回写旧 revision"的机器表达）；
- `target_ref` 必须能在该 revision 内解析为蓝图稳定地址（`view:` / `view:…/node:` /
  `relation:` / `decision:` / `contract:` / `view:runtime/flow:` 等）；否则
  `review_feedback_target_unresolvable`。

### 5.4 随包样例

- 有效：[`samples/blueprint-review-feedback.valid.json`](samples/blueprint-review-feedback.valid.json)
- 无效（authority 不足却声称裁决）：[`samples/blueprint-review-feedback.invalid-authority.json`](samples/blueprint-review-feedback.invalid-authority.json)

---

## 6. 两条最小接入流程

### 6.1 单 CU 正式需求（最常见）

```text
1. 请求：/component-design <blueprint-id> 用 <提供方> 的单号 <定位符> 做设计
2. 前门选择提供方 → 宿主拉取/脱敏/物化 → Maison 核身份、条目和哈希    ← 接缝 1
3. Maison 结合已验证的来源判档
4. 本例需要完整设计
     · 完成 4+1 与目标上的 acceptance/contracts/use_cases → 独立质询 → 调和 → admitted
       （按真实影响展开必要细节；未触发的义务是空集，不用空章节凑）
     · 设计准备子流程：0 CU 入口 → 1 个候选 → validator 原子写 1 个 canonical CU
     · 默认只读 readiness 完整校验 → 返回当前人读文档链接与独立交接结论
5. 按原请求交付，同版评审稿默认本地生成；明确归档时先成文、回传和核读回   ← 接缝 2
6. 本单还有施工授权时，按实际义务范围施工并核对闭环
7. 本单另有评审结论时由宿主反馈，已采纳的权威修改产生新 revision     ← 接缝 3
```

### 6.2 多 CU 正式需求

与 6.1 相同，差别在第 4 步蓝图内部会**额外触发**条件式设计义务：

- **CU 边界与关系分析**：真实依赖、共享资源、可并行性、独立性。**只有事实要求时**才写
  `requires` 与顺序约束——不得为了记录"我想先做 A 再做 B"伪造依赖边（顺序意图放优先级）；
- **共享部件级决策**（数据真源、状态 owner、外部契约、迁移顺序）：**只在蓝图裁决一次**，各
  CU 通过 `design_refs` 消费，不在多个 Feature plan 里各裁一次；
- **组合闭环义务**：当"各 CU 单独绿了仍不能证明整体完成"时，closure 追加真实组装与组合证据。

设计准备子流程一次接受整批候选并**原子**写出 N 个 canonical CU：任一候选不通过就整批拒绝、
一个字节都不落盘。施工阶段仍是**单并发**——一次一个 CU。

---

## 7. Story 类扩展的职责映射

| 宿主能力 | Maison 接入 |
|---|---|
| 需求系统、管理台、接口平台取材和脱敏 | `component-design.before_source_binding@1` 的包内 action。原用户点名单据后由统一前门调用 |
| 通用设计、配置和指标语义、验收、施工 | `/component-design` 的正式蓝图和有权决定，施工沿短设计或正式 CU 投影 |
| 归档文体、模板与外网回传 | `component-design.after_design_completion@1` 的 knowledge 和 action，由既有协调器分别派发 |
| 独立评审反馈 | `blueprint-review-feedback@1` 经 `--feedback` 交回同版设计调和 |

### 7.1 从原生入口带单

在隔离宿主用 `/extension install <design-story-example 包目录>` 从本地安装独立分发样例。宿主真实用户可以发 `/component-design wallet-entry 用 design-story-example 的单号 DEMO-42 做设计并归档`，也可用原 Goal 入口要求有人在场或无人值守完成同一请求。WalletMain 卡包空态的短设计使用 `DEMO-7`，本地对照直接提供需求原件。主 Agent 在原请求入口用 `--design-intent` 运输单据指认和出版选择，机器从原生用户消息核对同单原话。[统一入口](project-entry.md)

| 原请求终点 | 正常执行 |
|---|---|
| 只设计或直接实现 | 交付原生设计，有施工授权时按原链推进 |
| 只要本地 Story | 短设计绑定或完整设计准入后，由受限作者写正文并本地交回 |
| 要求归档 | 成文后协调器复核目标与基线，调用宿主回传并核验项目内读回回执。只要求设计和归档时到此结束；还要求施工时首次读回后方派发施工 |

完整设计的写作输入包括准入 YAML 与整份同版 `component-blueprint.review.md`，短设计读源请求绑定的 YAML 和验收。业务稿按正文文体讲清条件、场景、责任、异常恢复与验收编号，可单篇阅读。施工从原设计与正式 CU 的 `contracts.yaml`、`acceptance.yaml`、`use-cases.yaml` 取事实。配置、指标、数据存续与专项设计的落点见 [P1 作者与质询指引](../../skills/reference/app-component-blueprint-workflow.md#2-写入同一蓝图)。

### 7.2 授权、回传与恢复

- 配置启用只决定有哪些可用绑定。用户在原请求或已受理更正中指明本单并要求归档，才授权覆盖该单据正文。首次以取材记录的版本为基线，之后以本请求最近一次成功读回的版本为基线。第三方修改触发有权人处理，重新取材不自动授予覆盖权。
- 插件凭据从宿主已有安全设施提供给平台适配进程。脚本应按授权条件写，先保全旧正文再写、逐件读回。凭据、原始异常和端点信息留在宿主安全边界，写作输入与回执只含脱敏信息。若平台无法提供可核验的条件写与恢复查询，保留本地稿和归档待办。
- 受理时绑定缺失或禁用，报告具体原因和续办入口，有材料支持的设计继续。首次回传失败、凭据缺失或平台只给未知结果时，等待解除条件。恢复先读回，确认未写且仍获授权时才重传。脚本交回后释放本次执行；由原请求保留交付意图。
- 已受理的归档可沿 `/component-design <id> 继续本单归档` 接回，受管执行沿原 Goal 续接。机器入口为 `check:component-blueprint --blueprint <id> --request-file <原请求路径> --deliver-publication`。用户新增批准、更正或撤回时，前门先沿同一 request 受理带单号的真实用户原话。首次放行后并行的设计修订和施工按原流程，收口只比较最终正文。需要更新时补传一次，补传失败时保留已完成的设计与施工并报告未完成的归档。

`/extension inspect` 只说明声明、配置与准备状态；成功的物化由本次来源校验证明，成功的归档由本次目标读回证明。安装、脚本及回执字段见 [Extension 接入协议](../evolution/extension-protocol-v1.md)。

发布件内另附 [design-notes](samples/design-notes/) 验证 `before_discovery` 的既有作者知识和动作，以及 [extension-m7-manifest.yaml](samples/extension-m7-manifest.yaml) 演示 MCP 材料与评审反馈声明。两份样例分别对应各自消费者。

---

## 8. 适配检查清单

在宣称"宿主已接入"之前，逐项验证：

- [ ] 物化清单通过 `--materialization` 校验（正例 PASS）
- [ ] 故意改一个 `source_sha256` → 校验 FAIL 且**同时报告声明值与实际值**
- [ ] 故意让同一 `item_id` 出现两份不同字节 → fail-closed，不是后写取胜
- [ ] 带单请求首次选路前实际完成取材。必需材料失败时报告责任与恢复条件，本地需求仍沿原入口
- [ ] 评审投影通过 `--projection` 校验（正例 PASS）
- [ ] 新需求实读 4+1 各视图与模型/接口/步骤/分支/验收子表，七问能由实际内容回答，图表关系与 CU 一致
- [ ] 两 CU 引用共享/专属目标时，各自实际继承的验收与 files 可核对，对象冲突没有被逐键拼接或隐藏
- [ ] readiness 的默认完整检查与文档声明集合分别报告；后续 spec/plan 实际消费同源 typed 内容，来源戳与规范化物化内容可核对
- [ ] 适用的 P0 真机 UI 关联来自真实 ui-spec，只补缺键且保留原验收预期；表达夹具不代替这项真实宿主证据
- [ ] 在投影里加一句 canonical 中不存在的设计结论 → 校验 FAIL
- [ ] 未要求归档时无成文和回传，明确归档并施工时有首个读回后才开工，收口只更新最终有变化的正文
- [ ] Story 可独立阅读；后续设计和施工从正式蓝图、验收与 CU 投影读取依据
- [ ] 反馈清单通过 `--feedback` 校验（正例 PASS）
- [ ] 去掉 `authority` 后仍标 `authoritative_ruling` → 校验 FAIL
- [ ] 把 `source_revision` 改成旧 revision → 校验 FAIL
- [ ] 合法授权裁决走完 reconciliation 后，产生的是**新** revision，旧 revision 字节未变

## 9. 验证命令速查

```bash
cd framework/harness

# 蓝图本体
npm run check:component-blueprint -- --project-root <root> --blueprint <id>

# 接缝 1
npm run check:component-blueprint -- --project-root <root> --blueprint <id> --materialization <path> --json

# 接缝 2
npm run check:component-blueprint -- --project-root <root> --blueprint <id> --projection <path> --json

# 接缝 3
npm run check:component-blueprint -- --project-root <root> --blueprint <id> --feedback <path> --json

# CU 与闭环
npm run check:change-unit      -- --project-root <root> --blueprint <id> --unit <cu-id>
npm run check:component-closure -- --project-root <root> --blueprint <id>
```

`--json` 输出含 `status`、`host_seam_modes`（本次评估了哪几条接缝）与 `issues[]`。

## 10. 常见错误

| 症状 | 真因 | 处理 |
|---|---|---|
| `materialization_source_unresolvable` | `source_ref` 用了绝对路径、项目外路径，或 `#fragment` 在文件里不存在 | 改成项目内相对路径；fragment 必须是文件内真实出现的文本 |
| `materialization_source_hash_mismatch` | 物化后又改了文件，hash 没重算 | 重算 hash；不要用 `source_revision` 顶替内容 hash |
| `materialization_authority_missing` | 只填了 `formality` 没填 `owner` | 两者都要——`owner` 是"谁负责"，`formality` 是"上游怎么分类" |
| `publication_projection_content_mismatch` | 相同来源和格式的评审投影正文不同 | 从 canonical 蓝图和 CU 重建 Maison 评审稿 |
| `publication_change_units_mismatch` / `publication_projection_format_stale` | CU 内容/集合或 renderer 格式变更 | 执行 --write-review，无需改 canonical revision |
| `publication_derived_from_mismatch` | 用了旧 revision 的投影，或手改了 frontmatter | 重新生成投影 |
| `review_feedback_authority_insufficient` | 评审系统只给了"同意/不同意"，没有 owner+role 或没有 rationale | 补齐；补不齐就老实标成 `opinion` |
| `review_feedback_stale_source_revision` | 评审是针对 revision N 做的，期间蓝图已到 N+1 | 反馈必须针对当前 revision；先重新评审，或让裁决方确认在新 revision 上仍成立 |
| `review_feedback_target_unresolvable` | `target_ref` 用了展示标题而不是稳定地址 | 从投影正文里取稳定 id（`view:…`、`view:…/node:…`、`relation:…`、`decision:…`、`contract:…`） |
| 蓝图校验报 `blueprint_evolution_impact_no_changed_view` | 所有视图都标了 `verified_unchanged` | 本次不构成演进——要么它其实不是正式需求，要么漏标了真正改动的视图 |
| 蓝图校验报 `blueprint_view_unchanged_masks_change` | 视图标了 `verified_unchanged`，里面却有节点声明了本次 delta | 把该视图改回 `changed`，或修正节点 |

---

## 11. 明确不在本文范围

本文不涉及任何内网敏感实现。内网单据的格式和关联规则、访问 token、URL、真实归档接口和平台权限机制由宿主维护。Maison 运输不透明定位符并核对本单交付证据。

组件库存接入沿 [组件资产 SSOT](../concepts/component-assets.md)：所有蓝图增加静态 optional component-assets Seam Card，changed development 的 UI 节点经五级选型 decision 接入原 CU design_refs。宿主只提供可选 index/catalog 输入，不另建 provider registry；无资产时按 UI 维度和 needed_by 如实保留 unknown/gap。

development 节点的模块身份：3.1.0 起 `applicable` + `changed` 的 development 视图中每个节点都须填 `module`（module-catalog 模块，或本蓝图 `architecture_impact` 的 add_module / move_module / retire_module 决策声明的模块；`owner` 仍只表示责任方）。宿主在途蓝图升级后须补该字段，否则 P1 报 `blueprint_node_module_missing`（填了但不是获准模块报 `blueprint_node_module_unadmitted`）。CU 的可修改模块集合由 `touches` 指向节点的 `module` 派生，spec/plan 只投影。
