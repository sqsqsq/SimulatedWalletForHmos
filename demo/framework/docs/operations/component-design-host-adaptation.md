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

AgentMaison 从 3.1 起把**部件演进蓝图**定位为需要设计的请求在当前架构部件内的设计权威
（组织侧常把这个活动称为 **Story Design**）。微型直接改动保留原请求和实际预期。各档都可以按企业规则交付业务 Story。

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
| **宿主** | 从需求系统获取、脱敏和物化原始材料；维护项目已采纳的成文规则、业务文体、平台备份与读回脚本；把正式设计的评审结论按结构化格式送回 |
| **Maison** | 按请求和实际规模决定交付路径；核定本单 Story 义务及原始授权，协调本地成文和获准归档；需设计时沿原设计准入、实际 CU 与 readiness，输出确定性评审投影，被采纳的新事实或授权裁决沿既有规则调和 |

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

### 1.3 工程共享知识与独立核验

项目已采纳的工程事实、规则和术语可作为共同查阅的知识文件，声明于现有 `project.entry@1`、`component-design.before_discovery@1` 或相关阶段的 `feature.before_phase_work@1`。把作者操作步骤、专业稿件指引和私密资料分开，避免独立方从作者提示取得预先给定的结论。独立用户预期仍先从实际用户来源与明确指认的规范形成；在现役设计对照（含实际修复发布后的必要复核）和实际工程核验中，独立方另从宿主当前选定的真实知识位置自行查证。工程免稿请求同样可以消费这些原件。

以下两个文件组成一个可独立安装的最小示例包。项目采用的具体规则和适用场景应由宿主明确维护。

`manifest.yaml`

```yaml
schema_version: "2.0"
kind: plugin
name: finance-guidance
version: "2.0.0"
bindings:
  coding-guidance:
    at: feature.before_phase_work@1
    phase: coding
    kind: knowledge
    ref: rules.md
    enabled_by_default: false
```

`rules.md`

```markdown
# 付款恢复

本地演示项目中，付款恢复失败时保留原错误码 E1，供后续按原交易号查询。
本规则仅适用于该付款恢复路径。
```

在隔离宿主以真实授权安装此包，执行 `/extension enable finance-guidance coding-guidance`，从正常入口发起付款恢复改造请求并明确本场只办理工程、无需 Story。受控对照中可让设计作者漏掉 E1 的规定。核实际设计对照及适用工程独立签发是否提供当前绑定身份、真实规则路径和摘要，再核独立方有否实际读取并指出当前设计或产品的可核对差距。存在已签用户编号时沿其处理；确无该编号的设计问题可以按实际 `knowledge_findings` 交还作者。在原权限内查明事实、处理正确性或有据说明不适用。字段例子和实际角色范围见[工程独立核验的共享知识](../evolution/extension-protocol-v1.md#工程独立核验的共享知识)。

施工独核可以在编号判词的 `evidence` 中引用已签的 `doc/extensions/finance-guidance/rules.md#L3`，读回成功后该引用作为辅助规则依据记录；当前产品是否实际保留 E1，仍须由符合该编号的真实产品证据核实。插件及宿主清单用于定位选择和来源。

对照保留同一规则文件，仅停用绑定（`/extension disable finance-guidance coding-guidance`），或同路径更正规则内容。仍在办理的原请求须按当前选择和原件重核受影响的独立结论，已采信的用户事实和真实工程反例继续有效。同候选上的其它有效检查可以复用；原本无独立核验的特别简单直改不为此新增阶段。若已选原件缺失，记录实际缺口并根据该规则对本单的必要性处理。

再对照已有正式 CU 绑定且确实需要修订共享设计的场景。原有权设计职责沿既有修订事务发布实际变更，之后由现役独立对照核当前共享知识和真实修复发布后的设计，原先仍适用的意见无需重复交回。普通作者完成一次无关修订或继续说明已有意见时，核是否沿原结论复用。原件能查阅和当前知识状态不同于已实际读懂、业务判断正确和交付完成，受控输出用于验证签发与接续路径。

---

## 2. 三条接缝一览

三条接缝**方向不同、owner 不同、彼此独立**。特别注意 publication 与 feedback 方向相反，
**不是**同一条接缝的两半，不要用一个 provider 同时做两件事。

| # | 接缝 | 方向 | 触发时点 | 生产者 | 消费者 | required/optional |
|---|---|---|---|---|---|---|
| 1 | `requirement-source-materialization` | **宿主 → Maison** | 本请求首次选路和绑定来源前 | 宿主取材脚本 | Maison 统一前门和蓝图 builder | 外部来源 **required**（见 §3.0） |
| 2 | `blueprint-review-publication` | **Maison → 宿主** | 设计交付同版 review；原请求需要 Story 时按真实依据及交付依赖办理，含微型请求 | Maison 确定性 renderer、受限 Story 作者与归档协调器 | 设计读者、宿主归档适配器 | 本地 Story 按本单决定，外部归档按明确授权 |
| 3 | `blueprint-review-feedback` | **宿主 → Maison** | 评审产生结论**之后** | 宿主评审系统 / 评审人 adapter | Maison 既有 reconciliation | **optional** |

```text
原用户请求 → ① 需要时取材物化 → 统一前门判档与 Story 决定
  → 微型直接办理 / 短设计正式绑定 / 完整设计准入
  → ② 按原请求施工及交付；适用设计稿、Story 与获准归档读回满足实际先后依赖
  → ③ 宿主评审反馈 → Maison 原设计责任方调和
```

---

## 3. 接缝 1：requirement-source-materialization（宿主 → Maison）

### 3.0 什么时候必须用这条接缝

先由统一前门按真实用户原话定位请求和外部单据，再执行本请求的取材绑定。验证材料后依据七项事实确定特别简单、短设计或完整设计路径，并取得适用的 Story 成文决定。小型保留已绑定的原 request 与验收来源；完整设计沿原质询和准入处理。特别简单的本地或外部请求保留原用户来源和可核改动依据。[统一前门](project-entry.md)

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

工程需要的辅助材料由取材 action 返回 `material_sources`，仅供 Story 查阅的实际原件通过可选 `publication_sources` 返回。正式来源物化清单和工程辅助输入保持原有用途，出版原件单独进入成文身份及读取授权。需要成文的大文档或专用图参见[成文原件的指定与续办](#成文原件的指定与续办)。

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

- 投影由 canonical 蓝图和 CU 单向确定性派生。Story 采用业务文体，依据按实际规模分别核定，交付时核对文稿及适用的归档读回，保留原请求及相应设计权威。
- 宿主仍可附 spec 等附件；部件设计权威继续在蓝图，CU 保持施工契约职责。
- 同一收集/renderer 全文比对，蓝图变化为 `publication_derived_from_mismatch`，CU 集合/内容变化为 `publication_change_units_mismatch`，旧格式为 `publication_projection_format_stale`；可同时报告。相同来源/格式正文不同为 `publication_projection_content_mismatch`，不推断新增事实或格式升级。来源缺口为 `publication_change_units_unresolved`，不能声称来源完整。
- 上述差异从当前 canonical 重建即可；旧 @1 格式不用修改 canonical revision。归档适配不可用时，本地文档仍默认交付；用户明确要求归档时保留本单待办与续办条件。

Maison 在真实微型依据核定、短设计正式绑定或完整设计准入后，按本单决定办理 Story。宿主负责目标系统的备份、条件写及读回。[Story 类扩展的职责映射](#7-story-类扩展的职责映射)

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
5. 按原请求交付，同版评审稿默认本地生成；按实际决定成文，获准归档时回传和核读回   ← 接缝 2
6. 本单还有施工授权时，按实际先决条件推进施工并核对闭环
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
| 项目成文规则及出处 | `story.publication_requirement@1` 的本地只读 action，由前门依据原请求和实际规模调用。宿主明确采纳后启用，插件安装默认不触发规则 |
| 业务文体、模板、正文与配套资源 | `component-design.after_design_completion@1` 的 knowledge，`document` 声明本单正文位置，必要时以 `write_paths` 声明图源、正式本地稿资源、归档附件及查看位置，协调器签发受限作者 |
| 专业生产与查看工具 | `story.local_tool@1` 的本地 action，获准的本单作者在同一写作任务中按需调用，查看实际生成的内容后可继续修正 |
| 正式专业终稿校验 | `story.validate@1` 的本地只读 action，宿主显式采纳后，由协调器核当前末版专业约束并按实际结果交回 |
| 业务稿整稿独审 | `story.review@1` 的 knowledge，为原请求要求的独立读者提供专业方法；协调器签发只读职责，核当前整稿与适用依据 |
| 获准外部归档与读回 | `component-design.after_design_completion@1` 的 action，由协调器核授权、实际正文与应传资源以及基线后调用 |
| 独立评审反馈 | `blueprint-review-feedback@1` 经 `--feedback` 交回同版设计调和 |

### 7.1 从原生入口带单

在隔离宿主用 `/extension install <design-story-example 包目录>` 从本地安装独立分发样例。项目维护者采纳样例规则后，用 `/extension enable design-story-example story-policy` 启用；纯本地联验可独立停用归档动作（`/extension disable design-story-example archive-story`），归档联验时再启用该绑定。宿主真实用户可发 `/component-design wallet-entry 用 design-story-example 的单号 DEMO-42 做设计并归档`，也可用原 Goal 入口要求有人在场或无人值守完成同一请求。样例还提供 WalletMain 卡包空态的短设计 `DEMO-7` 与仅改提示文字的微型 `DEMO-8`，均可用同一前门办理。后者要求把 `src/title.ts` 的“已扣款，请稍侯”改成“已扣款，请稍候”，保留现有提示条件及扣款处理。主 Agent 在原请求入口用 `--design-intent` 运输单据指认和稿件原意，机器从原生用户消息核对同单原话。[统一入口](project-entry.md)

| 原请求与项目规则 | 正常执行 |
|---|---|
| “开发 DEMO-8”，样例规则已启用 | 真实判为微型后直接修改或沿受管 Goal 修改，完成适用检查并交本地 Story，不上传 |
| “修复本地提示错字”，样例规则已启用且本单为微型 | 即使无成文意图或外部单，也判断项目规则；样例免交，正常工程收尾 |
| “修复本地问题”，实际为中型，样例规则已启用 | 本地稿必交，使用正式设计依据，无外部写入 |
| “开发 DEMO-8，不上传” | 原意为 `unspecified`，按已采纳规则本地交稿；无归档 action 调用 |
| “开发 DEMO-8 并交本地 Story” | 明确成文，即使规则免交也按本单真实依据写本地正文 |
| “开发 DEMO-8 并归档” | 使用真实微型依据，协调器核同单授权、目标、基线和读回；采用归档先行约定时首次读回后派发施工 |
| “只取 DEMO-8 的材料” | 只调用取材；到取件即止 |

已启用规则返回 `required`、`review_required`、理由及真实 `rule_refs`，可另返回布尔 `display_required`，为真时本单已要求的整稿独审还须核图示实际呈现。省略或为假时，原用户明确的实际显示要求仍有效，该项不单独触发独审。样例的 `story-policy` 对四张 DEMO 单均判为必交，其中 DEMO-43 还返回 `review_required:true` 和 `display_required:true`；对普通本地微型/小型免交、中型/复杂必交，本地尺度规则不主动增加独审义务。未知规模须先补事实。规则和文稿配置保持同一提供方。本单若明确不要稿且规则必交，出示真实规则出处并澄清。规则不可用时保留实际续办条件，用户原话和既有施工授权继续生效。

微型写作使用已核原话、有效业务补充、实际取材、改动对象、可观察预期和已有实际结果；既不创建蓝图也不编造验收编号。短设计读原请求绑定的 YAML 和真实验收，完整设计读准入 YAML 与整份同版 `component-blueprint.review.md`。业务稿按正文文体讲清适用条件、场景、责任、异常恢复以及可核预期或结果，能单篇阅读。施工从原请求或相应正式设计及 CU 的 `contracts.yaml`、`acceptance.yaml`、`use-cases.yaml` 取事实。

直接微型的原请求与 `publication.json` 同处原请求报告目录。没有正式 Feature 时，样例的正文路径为该 `component-design/` 目录下的 `AR/story.md`，实际以准备结果的 `publication.output_root` 和 `publication.document` 为准。已有正式 Feature 或受管请求沿其原输出根。多 CU 使用整单父请求和一份 Story。直接入口按前门的 `steps` 接续；已有 Goal 由原 Goal 协调接续。以“开发 DEMO-8，先归档再施工”为例，前门给出 `publication.construction_command`，使用同一原 `request_file` 调用 `--deliver-publication --publication-before-construction`。此时成文以已核事实和待实现的预期为依据，返回 `archived` 或仍有效的 `released` 后可依现有授权施工。施工和适用检查完成后用普通 `publication.command`（仅 `--deliver-publication`）核对最终实物。若原请求要求先批准施工，先走返回的批准接续步骤，再核前置依赖。[完整命令示例](project-entry.md#前台调用取材与归档)

#### 成文原件的指定与续办

原生请求可直接点名项目内参考图，例如“修改 src/title.ts 布局参见 doc/req/a.png”“按 doc/req/a.png 像素级还原并交 Story”或“参考 doc/req/a.png，但不能修改 doc/req/a.png”。框架从真实用户消息和已有参考图判定取得各自用途，按实际文件核准。用户另行要求把图输出到本单获准资源写域且未指认为参考时，该文件作为成果管理；明确点名的参考输入与成果写域重叠时，应解除实际读写冲突。无需把参考图另列为一条正式验收，也无需展开其同级目录；图确属工程参考时仍保留原工程核验义务。SVG、GIF、BMP 等当前原生图像入口不支持的参考文件仍可作为实际只读来源绑定摘要，查看能力不足时按具体缺证继续。已要求的本地参考图缺失时在原路径恢复实际原件或沿真实用户更正调整，然后续原交付。

外部单据由同一取材脚本交付三类原件。正式需求由物化清单登记，工程辅助材料放 `material_sources`，仅供出版查阅的文件放可选 `publication_sources`（项目相对路径数组）。各文件都在实际取材批次内，通过路径及实际字节核定。

样例 `design-story-example` 1.3.1 的 DEMO-43 可在隔离宿主现有模拟平台 `doc/design-story-example-simulator/controls.json` 设置以下值，供定向联验：

```json
{"publication_originals":"v1"}
```

样例在实际取材批次中保存 `enterprise-original.docx`（大于 256 KiB）和 `publication-reference.png`，通过 `publication_sources` 返回。固定可读的 `publication-reading.md` 由工程辅助材料提供，同批仍含正式需求及实际支付恢复契约。隔离联验中切换配置为 `v2`，再模拟此前已取出版原件缺失或被替换并恢复实际取材，可复现只更新同名 Word 原件而工程材料和出版图片内容保持一致的情况。未配置该选项时沿原样例办理。实际 action 形状和路径、角色、摘要契约见[脚本接口](../evolution/extension-protocol-v1.md#取材用途成文原件及换版)。

继续办理时，无 Goal 的直接原请求如缺外部取材原件，沿已受理的准备入口取得当前确需的新批次，从宿主根运行：

```sh
npm --prefix framework/harness run check:component-blueprint -- --project-root "<宿主根>" --blueprint "<本单ID>" --request-file "<原请求路径>" --prepare-source --json
```

若是本地指认原件丢失，在原路径恢复实际文件或受理真实用户更正后沿原交付命令续办。尚在办理的受管请求由原 Goal 续办时准备。仅出版原件丢失或变化须核当前稿件与适用审读，无关且仍有效的工程证据保留；重取须逐项覆盖此前已受理的批次内相对位置。若只交回原集合的一部分（例如 Word 缺失、参考图仍在），当前成文或只取件须继续处理具体缺件；换版可在对应位置提供新字节。此前原件若真实转为工程来源，按实际用途核实。明确免稿的工程若因工程原件失效需要重取，可以受理合法的新工程材料并继续办理，原出版原件及缺口依然保留，用户后来改为要 Story 时再沿原取材补齐。重取后工程正式来源发生实质变化时沿原设计和工程验证处理。仅查看状态不发平台动作。历史 Goal 已正式完成时保留当时的交付事实，当前版本是否仍获有效结论按只读状态核实。需要重新交付时由用户发起新需求，无须重复恢复历史 run。如果当前仍在办理的仅供成文来源不齐，正文交付保留具体缺口；无依赖的工程可按原授权继续。

作者与独立读者读取实际已签原件，可用实际获准的本地查看能力和工具输入。大 Word 可以直接查阅或利用内容可核的同版固定阅读件；必要观察仍不可得时，按实际缺证办理。纯本地正文可把实际 Word 原件作为普通链接，使用相对正文的真实批次路径。需显示内嵌或归档的资源仍按[正式资源声明](#73-含图等专业资源的本地交付)核写域及实际应传集合。来源和普通链接不自动成为外发附件。样例归档脚本要求本地的远端内容引用对应实际获准的应传资源，普通来源链接未获该项授权时返回实际缺口。

**纯本地插件最小例。** 随包提供 `story-writing.md` 即可供明确要求的纯正文 Story 使用。若项目还有必交规则，同时提供规则文件与本地规则脚本，绑定可如下声明。该包无需归档 action，也无需平台注册或凭据。

```yaml
schema_version: "2.0"
kind: plugin
name: local-story
version: "1.0.0"
bindings:
  story-policy:
    at: story.publication_requirement@1
    kind: action
    ref: scripts/story-policy.mjs
    enabled_by_default: false
  story-writing:
    at: component-design.after_design_completion@1
    kind: knowledge
    ref: story-writing.md
    document: AR/story.md
    enabled_by_default: true
```

规则脚本读取本包已采纳的 `rules/story-policy.md`，依据请求中的 `scale` 等真实输入决定。比如项目规定中型必须交稿，可以返回下列 JSON。宿主维护者安装后明确启用 `local-story story-policy`。同一真实业务请求中的多次推进共享其决定。完整规则输入及失败处理见[接入协议](../evolution/extension-protocol-v1.md#设计单据与-story-的脚本接口)。

```json
{
  "status": "success",
  "required": true,
  "review_required": false,
  "reason": "本项目已采用的中型需求成文规则",
  "rule_refs": ["rules/story-policy.md"]
}
```

### 7.2 授权、回传与恢复

- 项目启用成文规则可以使本地稿成为本单义务；用户在原请求或已受理更正中指明本单并要求归档，才授权外部写入。首次以取材记录的版本和正文、已关联 Story 附件的规范集合摘要为基线，之后以本请求最近一次成功读回的版本和同口径内容摘要为基线。第三方修改触发有权人处理，重新取材不自动授予覆盖权。
- 插件凭据从宿主已有安全设施提供给平台适配进程。脚本应按授权条件写，先备份再写并逐件读回实际远端正文和应传附件。需要转换正文中的附件引用时，按本次载荷的获准名称转换并核实际远端引用可读，返回可核的脱敏证据位置。保留既有未获授权修改的远端附件。凭据、原始异常和端点信息留在宿主安全边界，写作输入与回执只含脱敏信息。若平台无法证明必要附件或远端引用，保留本地稿和归档待办。
- 纯本地 Story 可以只用成文声明、作者知识及适用的独审能力。含图的本地稿还可用获准专业工具，仍无需归档 action 或平台凭据。实际必需的绑定缺失或禁用时，报告具体原因和续办入口；与稿件无前置依赖的获准工程动作可继续。实际归档失败或平台只给未知结果时，保存原操作并以原载荷和操作身份优先查询。查明确证未写且仍有实际授权时才续传。旧操作未确认期间的新稿或附件变化不授予重复外写；原授权撤回后不发起新写。
- 已受理的交付可沿 `/component-design <id> 继续本单 Story` 接回，受管执行沿原 Goal 续接。直接普通交付入口为 `check:component-blueprint --blueprint <本单ID> --request-file <原请求路径> --deliver-publication`，施工前归档沿同一入口加 `--publication-before-construction`，按实际前置依赖选择。用户新增批准、更正或撤回时，前门先沿同一 request 受理真实较新用户原话。撤回后不发起新外写，旧操作以实际读回为准；尚未核实的旧操作保留未知，不能宣称已撤销或未写入。无成文规则冲突且当前决定已确认为免交时，不再派发旧稿件反馈，原工程独立成立的反例继续按原工程职责处理。首次放行后的正常设计修订和施工遵从原授权，收口核当前依据、正文及适用归档。补传失败时保留仍有效的设计、本地稿和施工结果，并报告未完成的归档。

`/extension inspect` 只说明声明、配置与准备状态；成功的物化由本次来源校验证明，成功的归档由本次目标读回证明。安装、脚本及回执字段见 [Extension 接入协议](../evolution/extension-protocol-v1.md)。

### 7.3 含图等专业资源的本地交付

专业成果沿原请求和同一专用写作任务办理。宿主按实际文稿要求，在 Story knowledge 的 `write_paths` 声明正文之外的具体位置和用途，路径相对本单 `output_root`；不同用途的声明应有清楚的边界。下面的形状用于需要三张本地图、其中两张应归档的业务稿。只写 Markdown 时沿前面的最小例即可。

```yaml
bindings:
  story-writing-figures:
    at: component-design.after_design_completion@1
    kind: knowledge
    ref: story-writing-figures.md
    document: AR/story.md
    write_paths:
      - {path: AR/story-src/figures, match: directory, purpose: 独立图源, delivery: production}
      - {path: AR/story-src/views, match: directory, purpose: 实际图形的查看位图, delivery: production}
      - {path: AR/figures/payment.svg, match: exact, purpose: 付款处理图, delivery: archive, remote_name: payment.svg, required: true, editor_source_required: true}
      - {path: AR/figures/exception.svg, match: exact, purpose: 异常恢复图, delivery: archive, remote_name: exception.svg, required: true, editor_source_required: true}
      - {path: AR/figures/state.svg, match: exact, purpose: 本地状态图, delivery: local, required: true, editor_source_required: true}
    enabled_by_default: false
  story-render:
    at: story.local_tool@1
    kind: action
    ref: scripts/render-story.mjs
    enabled_by_default: false
```

| 用途 | 本单作者与交付 |
|---|---|
| `production` | 图义的编辑源和生产输入，以及生产使用的派生文件。确需编辑时获准写入；仅供生产使用的文件不自动成为正式交付件 |
| `local`（默认） | 实际本地正式资源，例如本地引用图或应交查看文件 |
| `archive` | 本地正式资源及应传子集；写域与外部写入授权仍分别核定 |

精确文件使用 `match: exact`，专属资源目录使用 `match: directory`。应归档的精确项可声明 `remote_name`，省略时用文件名；目录项以目录内相对路径为远端名。必需的正式资源及正文实际引用的本地文件必须存在。作者只能编辑本单签发的正文、图源及配套资源，并使用签发的临时位置。原始材料、蓝图、插件自身文件、独立意见、回执和他单均受保护。

正式资源有明确的编辑源责任时，在其 `local` 或 `archive` 声明加 `editor_source_required: true`。每个实际正式文件须有唯一、非空、同单获准的编辑源关系，目录声明覆盖目录内的每个实际正式成员。编辑源可以是独立文件，也可以是正文中内嵌的图块，以实际正文路径及可选 `#fragment` 定位。用于交付的派生资源本身不能代充其编辑源。普通照片等无需另交编辑源的资源可以省略该字段。

**作者的生产与查看。** 图义以正文内嵌图块或独立图源中的一处为编辑源。当本单的已选知识要求图形时，作者在同一任务中按实际需要调用本地渲染工具，打开此次真实生成或引用的图，再修正其编辑源或重新渲染。受管 DSH 作者可以用获准的 `story_tool(binding_id, input, output)` 传所选绑定及本次输入、输出，使用实际宿主根相对文件路径，单个路径或数组均可。实际获准离线命令执行的客户端沿该包写作知识所述方法运行具体工具。工具只服务本单，调用成功表明工具实际产出；必须查看当前实际资源才能判断其显示。原生工具或普通宿主进程的权限以实际执行限制为准，可信的插件脚本和既有文件变化检查不构成 OS 进程隔离。

**含图模拟联验。** 样例 `design-story-example` 还提供虚构单据 `DEMO-43`（已扣款待补写），依次启用相应写作知识与专业工具：

```text
/extension disable design-story-example story-writing
/extension enable design-story-example story-writing-figures
/extension enable design-story-example story-render
```

从原生入口提出“用 DEMO-43 的材料编写业务 Story，交付三图并归档”，也可只要求本地 Story。下面使用本单 `output_root = doc/features/story-demo` 举例，实跑替换为前门返回的实际输出根。按样例知识创建 `AR/story-src/figures/payment.json`，内容可为 `{"steps":["PAID","WAIT FOR RECOVERY","DONE"]}`。受管 DSH 作者按需调用 `story_tool`，参数为：

```json
{
  "binding_id": "story-render",
  "input": ["doc/features/story-demo/AR/story-src/figures/payment.json"],
  "output": [
    "doc/features/story-demo/AR/figures/payment.svg",
    "doc/features/story-demo/AR/story-src/views/payment.png"
  ]
}
```

打开实际生成的 PNG（在 DSH 用 `read_image`），核对当前内容与源及正式引用的 SVG 的图义。需要纠正业务图义时修实际编辑源后重新渲染，若仅派生资源出错，则从正确源重新生成，维持正确原文。其它客户端应按真实能力及获准范围使用所选包的本地命令，例如从宿主根执行 `node doc/extensions/design-story-example/scripts/render-story.mjs --input doc/features/story-demo/AR/story-src/figures/payment.json --output doc/features/story-demo/AR/figures/payment.svg --output doc/features/story-demo/AR/story-src/views/payment.png`（实际包路径依宿主配置）。

同样生成其他两图，成稿可本地读取三张 SVG，正文如需归档可引用 `figures/payment.svg` 与 `figures/exception.svg`。本地专用的 `state.svg` 独立交付；如正文确需将其作为远端可见引用而无获准远端资源，归档脚本须返回实际缺口。只有在原用户明确归档时才将正式应传的两图及正文交给模拟平台，并核实远端实际引用及读回附件。样例将上述两条本地引用转换为 `attachments/payment.svg`、`attachments/exception.svg`，回执的 `readback.reference_evidence` 指向 `doc/design-story-example-simulator/readbacks/` 中该操作与版本对应的真实模拟远端正文及附件原件快照。该结果用于本地模拟联验。回到纯正文场景时切回 `story-writing`，停用含图知识与渲染绑定。

**成稿对象。** 作者交回明确 `ready`，说明当前正文和配套资源的路径及编辑源、查看关系。协调器从已采纳的 `document` 和 `write_paths` 枚举实物，核当前文件、字节摘要和实际本地引用，再按本单范围接收。作者遗漏列举的声明资源仍属于实际应交项，不能靠交回增加附件、改变远端名或把其他单的文件并入本单。未知、缺件或越界的结果不得作为完整成稿签收。实际收件发现的可修稿件差距沿原作者任务送达，保留已有实物，修后重核。日志、临时预览等只供本次生产使用。适用的正式专业校验与整稿独审按末版要求继续；作者若因正式依据冲突尚不能据实成稿，可保留未完部分交回问题。

例如作者把正式显示资源连同已签且实际存在的制作图源、生产查看件一起申报为 `resources`，没有其他须优先拒收的错误时，与本次其他可修差距一并交原作者沿实际声明核正资源分类和交回关系后再收件。资源身份依 `write_paths` 的实际用途，不因回报或文件后缀改变。未经授权的资源路径（包括编辑源和查看关系）仍沿原边界拒收。

作者及后续独立读者均应首选将整个最终回答直接写成唯一的严格 JSON 对象，按各自交回字段记录真实结果，避免在正式结论中混入额外解释、多份对象或示例。纯正文作者可只交回 `{"status":"ready"}`。含图任务的作者回报结构如下，将本单的真实资源和编辑源、查看关系给协调器。字段只是实际实物的定位，正式资源和应传文件仍以本单声明及真实文件核定。

```json
{
  "status": "ready",
  "document": "doc/features/story-demo/AR/story.md",
  "resources": [
    "doc/features/story-demo/AR/figures/payment.svg",
    "doc/features/story-demo/AR/figures/exception.svg",
    "doc/features/story-demo/AR/figures/state.svg"
  ],
  "editor_sources": [
    {
      "resource": "doc/features/story-demo/AR/figures/payment.svg",
      "source": "doc/features/story-demo/AR/story-src/figures/payment.json"
    },
    {
      "resource": "doc/features/story-demo/AR/figures/exception.svg",
      "source": "doc/features/story-demo/AR/story-src/figures/exception.json"
    },
    {
      "resource": "doc/features/story-demo/AR/figures/state.svg",
      "source": "doc/features/story-demo/AR/story-src/figures/state.json"
    }
  ],
  "view_paths": [
    "doc/features/story-demo/AR/story-src/views/payment.png",
    "doc/features/story-demo/AR/story-src/views/exception.png",
    "doc/features/story-demo/AR/story-src/views/state.png"
  ]
}
```

协调器在原请求的 `publication.json` 的 `draft` 中记录实际正文和正式资源路径及摘要、已确定的远端名、编辑源及其实际摘要和查看位置。声明需要编辑源的资源若遗漏合法编辑源的交回关系，须补齐该实际源后方可签收。相关编辑源变化会影响当前稿件核对；无关的生产缓存和临时 PNG 不因此进入正式身份。只更新本地图时核最终本地实物，远端应传集合、正文及采用的归档适配保持相同时可沿用仍适用的归档结果。应传附件变化时，须核新版实际远端读回。精确字段、签发资源、工具输入输出和回执形状参见 [Extension 接入协议](../evolution/extension-protocol-v1.md)。

### 7.4 整稿独立审读与原请求接续

项目采用的 Story 规则可返回 `review_required: true`，原生用户也可明确要求本次稿件独审。独立执行只在本单确实需要成文且独审要求生效时发生。提供方在同包内声明适用的独审知识，描述业务原件读法、专业语义和实际图文检查方法。例如样例使用如下知识绑定：

```yaml
bindings:
  story-review:
    at: story.review@1
    kind: knowledge
    ref: story-review.md
    enabled_by_default: true
```

知识是否可用和本单是否需要审读分别由宿主绑定选择和原请求要求确定。仅安装审读知识不会触发独立调用。需要独审的本单应启用同包一份适用知识，缺少时沿本单实际缺口续办。Maison 在成稿 ready、实际必要资源可核且已采用的正式专业检查满足后签发 `design-publication-verifier` 只读职责。读者从本单原始来源、有效补充、规则、真实微型事实或正式设计、当前正文、实际图与必要编辑源、已有可核工程原件判断整稿；业务要求由原始来源和已采纳规则确定。独审使用宿主配置的 `framework.local.json.independent_verifier` 模型选择（未配置时按本单已核运行模型），与作者的实际调用/会话保持独立。实际独立模型一经签发，本单恢复沿用原身份，纯文本独立读者已开始审读后，仅改本地配置不会自动取得图像能力。

**独立读者的业务结果。** 完整核对后按实际所见交回一份结果。

| 状态 | 交回含义 |
|---|---|
| `ready`，`findings: []` | 已核当前适用原件和实际成果，含图回报记录对象及其实际 `observations`，整稿符合适用业务要求 |
| `needs_owner`，有 `counterexample` | 已有具体业务或实物反例，交完整问题、原件位置与可复验关闭条件 |
| `waiting`，只有 `missing_evidence` | 已有原件不足以判断，指出实际未取得的证据和继续条件 |

混合反例及缺证时一次传齐，纠正已证实错误后仍需核所缺证据。读者先核当前原话和已采用规则明确的业务、显示要求。例如“Story 图必须目检裁切和遮挡”明确要求实际显示，用户针对其它图片的意见或应用真机检查不自动扩到 Story 图示。实际最终表达本身足以核清关系、条件和方向时，可以按源核业务含义，注明未实看的呈现范围。有独立编辑源和正式派生图时，仍须核当前实际交付物与源的一致性。涉及视觉还原、可读排版或画面独有的信息时须实际观察对应显示。

独立读者已核的文本限制、实际图像能力和未知能力分别处理。已知具有图像能力且有可辨认对应对象的同版显示入口，或已实际取得可核的原生图像读取结果时，须按当前版本报告相应具体显示。如果一份查看材料呈现多图且无单图确切定位，要逐图说明可区分的所见。若原生工具没有可核读图事件，可据本次实际签入的同版图像和独立方具体观察核其报告，需说明实际所见及依据。纯文本模型即使通过工具取得图像也不能声称实看；已核实读取失败的入口不能作为观察依据，仍无可核显示时保留必要缺证。作者看到过图、程序成功或图源与输出摘要相符均无法证明独立方实际看到什么。纯正文旧回报形状保持可用，普通参考链接和代码示例不会增加需目视的图示。

判词适用范围随正文、真实资源、必要编辑源、适用显示要求、当前查看入口及其实际内容、有效事实和审稿知识核对；相同版本和范围可复用，修改后核受影响内容。无关的生产缓存和审稿日志不改变整稿结论。只有整稿独审达到适用通过结论才签收当前本地稿，也只有已获准后才首次外写。

**三张内嵌 Mermaid 的业务关系对照。** 例如本地 Story 正文有如下三块图，本单只要求核业务关系。当前自动定位使用开启与结束行至多三个空格缩进的普通 Markdown 围栏，列表中更深缩进的 Mermaid 围栏未纳入自动图块登记。

````markdown
### 受理流程图
```mermaid
flowchart LR
  A[受理] --> B[待确认]
```

### 确认流程图
```mermaid
flowchart LR
  B[待确认] -->|确认| C[完成]
```

### 拒绝流程图
```mermaid
flowchart LR
  B[待确认] -->|拒绝| D[退出]
```
````

若本例没有额外查看件，独立方已读实际正文图块、核实正文和依据与三图业务关系一致，并确认无额外显示义务，可按下例交回。示例正文用 `doc/features/repair-demo/AR/story.md`，实际路径以本单签发为准。

```json
{
  "status": "ready",
  "findings": [],
  "observations": [
    {
      "subject": "doc/features/repair-demo/AR/story.md#mermaid-1",
      "basis": "source",
      "evidence": ["doc/features/repair-demo/AR/story.md#mermaid-1"],
      "finding": "实际定义由受理指向待确认。未目视排版，本单仅核业务关系。"
    },
    {
      "subject": "doc/features/repair-demo/AR/story.md#mermaid-2",
      "basis": "source",
      "evidence": ["doc/features/repair-demo/AR/story.md#mermaid-2"],
      "finding": "待确认仅沿确认边进入完成。未目视排版，本单仅核业务关系。"
    },
    {
      "subject": "doc/features/repair-demo/AR/story.md#mermaid-3",
      "basis": "source",
      "evidence": ["doc/features/repair-demo/AR/story.md#mermaid-3"],
      "finding": "待确认沿拒绝边进入退出。未目视排版，本单仅核业务关系。"
    }
  ]
}
```

这里只展示业务关系成立时的审读回报。若第三图把拒绝边指向完成，读者从实际图块即可给出 `needs_owner` 反例，无需等到看过渲染画面。即使同时要求目检且缺少实际画面，也应将该反例和缺证一次完整交回。

同一 `evidence` 中可补充本次已签需求文件的普通片段，如 `doc/material/repair-request.md#拒绝规则`；普通片段按实际文件核身份，当前正文的 `#mermaid-N`、`#svg-N` 须与实际图块对应，显示依据使用同版图像的确切文件路径。正文还有 ASCII 等文本图时可另按正文路径及实际普通片段说明，仍须完成已登记图对象的覆盖。

若本单另明确要求“请目检拒绝流程图是否有裁切和遮挡”，源关系正确仍须核对应实际显示。必要同版显示尚不可得时，按下例保留正确稿件并报告缺证：

```json
{
  "status": "waiting",
  "findings": [{
    "kind": "missing_evidence",
    "problem": "第三图拒绝边语义已核，尚未取得本单要求的实际显示，无法判断裁切或遮挡。",
    "evidence": ["doc/features/repair-demo/AR/story.md#mermaid-3"],
    "close_condition": "提供当前第三图的同版可靠显示入口，独立方实际核裁切与遮挡。"
  }]
}
```

在原授权内恢复当前已签查看件，或取得当前第三图同版显示后用当前等待返回的反馈 ID 补交真实材料。以下回报中的文件必须是本次实际有权取得并可核实对应当前图块的查看件，实际路径按本单替换：

```json
{
  "feedback_invoke_id": "<当前缺证反馈调用ID>",
  "explanation": "补交与当前正文第三个 Mermaid 图块对应的同版查看件，供独立读者实际核裁切和遮挡。",
  "evidence_refs": ["doc/features/repair-demo/AR/story-src/views/mermaid-3.png"]
}
```

直接办理在原 `--deliver-publication --request-file` 命令中使用 `--publication-response` 提交，已有 Goal 沿原 run 接续。缺证条件未变时查询或反复续办不会重复派读者；恢复当前实际材料或有据补证后按原独立职责核实，提交说明本身不证明实看。正确正文无需为纯缺证重写。若含图稿给出 `ready` 却缺适用对象、依据或具体所见，协调器自动带缺项向原读者续问一次，仍不全则等待；明确重新调用原直接交付命令、或恢复原等待中的 Goal，可再给一次补交机会。原现场交回后的自动推进不增加机会。完整命令见[原请求续办](project-entry.md#story-问题交回与续办)。

**半稿和真实问题交回。** 写作者如果能在本单写界内查明并纠正稿件，继续使用原任务。需要原有工程或设计责任方才能处理时，允许保留半稿，交回 `needs_owner` 及结构化问题。例如已扣款待补写却看见可能会重复付款的设计分支：

```json
{
  "status": "needs_owner",
  "findings": [
    {
      "kind": "counterexample",
      "problem": "用户禁止重复付款，当前稿件或正式依据却出现重新发起下单的分支。",
      "evidence": ["<原用户依据>", "<当前正文或正式设计原件>", "<实际图形路径>"],
      "close_condition": "核清重试实际语义；正文与图体现等待补写或按原交易号查询，并与原话一致。"
    }
  ]
}
```

独立方发现稿件反例时，协调器将完整意见交回原 Story 作者据证纠正、查证或质疑。作者确认必须由原请求的有权角色处理时，向原请求交回问题。实际责任方可据现有原件解释、补证，或沿真实授权修正设计和工程实现。已经完成的工程若出现有据差距，须由原责任方根据该问题重核受影响的现有义务，保留其余仍有效的成果。只有与当前动作确有依赖的未了事项需要阻挡该动作。

| 原请求入口 | 如何接手和续办 |
|---|---|
| 直接微型，无 Goal | 承接本单的主 Agent 收到交付命令的 `needs_owner`、完整意见、本单 `request_file` 与反馈 ID；核对象、实际改动、原话和获准检查，再沿同一本单提交处理结果续写 |
| 直接只设计或正式设计，无 Goal | 主 Agent 按原设计责任和正式修订入口处理设计事实；若原依据正确，可直接补充可核事实，不必重新生成版本 |
| 受管微型或普通单结果 | 原 Goal 的现有责任工作循环自动接收，向已有获准角色派发反馈，核受影响的实际结果后把处理事实送回当前 Story |
| 受管父层多 CU | 父级原请求持有整单 Story；已有责任范围明确的局部问题回原有 CU，公共契约回父级有权设计；只设计保持原终点，父级统一收口 |
| 已有 Goal，从直接命令尝试续办 | 返回已绑定的原 Goal 接续入口；若附当前反馈 ID、处理说明及原件，原责任方问题由原有权方核实，独立审读补证由独立角色按其实际范围复验，回报本身不关闭问题 |

例如直接无 Goal 的负责人核到原交易号查询接口及其实际约束，可用当前反馈的 `feedback_invoke_id`、具体说明及可核的 `evidence_refs` 通过 `--publication-response <JSON>` 提交同一原请求。完整命令见[直接入口续办](project-entry.md#story-问题交回与续办)。受管请求由原工作循环携实际反馈与处理事实在已有交回中运输，同一审批、原截止和取消边界持续生效。可恢复的实际作者或读者原生会话按其各自原身份续用；原生上下文无法恢复时根据本单稿件、原件和完整意见接回同一任务。已完成部分、实际稿及完整意见保留；无新事实的反复尝试按原有无进展处置。协调器记录处理回报所引用的实际原件摘要，原件变更后重新核实处理事实；问题关闭后仍保留有效说明供同单后续写作和审读使用。解释或修正进入下一次写作和适用读者核对，提交解释本身不会自动把未了问题变成通过。

**样例的整稿审读对照。** 含图样例 1.3.1 启用 `story-policy` 后对 DEMO-43 要求独审和实际显示，默认可用的 `story-review` 提供审稿知识。可按原 `/extension install <本地包目录>` 升级同 ID 样例，保留已显式选择的绑定。用户也可在本地或归档 Story 请求中明确要求独审和实际显示。本单三张正式 SVG、唯一 JSON 编辑源及查看 PNG 各自保持原角色。实际独立查看当前付款图且核实其 SVG 和编辑源一致时，可以在 `observations` 中提供如下其中一项，异常图和本地状态图分别提供同类实际观察：

```json
{
  "subject": "doc/features/story-demo/AR/figures/payment.svg",
  "basis": "display",
  "evidence": [
    "doc/features/story-demo/AR/figures/payment.svg",
    "doc/features/story-demo/AR/story-src/figures/payment.json",
    "doc/features/story-demo/AR/story-src/views/payment.png"
  ],
  "finding": "独立实际查看同版付款图 PNG，PAID 指向 WAIT FOR RECOVERY 再指向 DONE，标签和箭头清楚，未见裁切或遮挡；当前 SVG 与唯一 JSON 源一致。"
}
```

- 直接无 Goal 的案例：从原生入口提出“用 DEMO-43 做设计，交业务 Story 并独立审读”，真实设计依据明确后按前门进入本单出版。若作者交回“重试是否再次扣款”的问题，核当前 `findings`。样例取材提供 `payment-recovery-interface.json`（按原交易号查询并补写，`initiates_payment: false`），在已核取材材料中找到该实际原件并确认业务语义。若原依据无错误，用本次反馈 ID 和真实原件路径按[原请求续办](project-entry.md#story-问题交回与续办)提交实际解释，续同一 Story。若现有正式依据确有错，先沿原设计职责修正。可通过样例平台替身 `controls.json` 的 `unavailable_materials: ["payment-recovery-interface.json"]` 构造明确缺件，再恢复取材或补给原请求已核事实。
- 受管案例：从原生入口明确要求有人在场或无人值守完成 DEMO-43 的原请求和 Story，消费 Goal 入口返回的实际运行命令。受管工程完成后若 Story 发现本单实施遗漏，协调器把问题送回已有实施责任方；前台按原 `next_command` 和 `execute_command` 继续，后台按原回执和 `wait_command` 等待真实终点。若只要求设计，按原设计授权处理矛盾。双方均保留仍有效的工程或设计结果。
- 实际图义对照：可控样例先在已扣款流程图实际编辑源中写入 `PAY AGAIN`，再按真实依据改为 `WAIT FOR RECOVERY` 并重新生成；核读者实际收到当前引用图与独立判断。派生资源过期时保持正确正文和正确图源，只重新生成实际错误图并复核。同样用无法查看必要实图的场景核缺口和恢复。

预置否决和返回值用于证明运输与复验接线；模型自主发现问题、真实平台和当前受验版本的实际结果须由相应联验取得。

### 7.5 首稿收件与正式专业终稿校验

首次作者交回 `ready` 后，若正文仍有实际断链、应交文件缺失或必要编辑关系未填，协调器保存真实调用与具体差距，将原件路径和可核关闭条件随原作者任务自动送达，并保留已写稿件和资源。该稿未通过收件，不能签为有效新稿，也不能先送必需独立审读或首次外写。实际发生写域违规、身份或输入变化时按原有边界处置。能准确恢复原作者会话时继续使用，否则按原角色、权限与原件重建；已有独立意见并行保留，补齐文件后仍要处理相关业务问题。

例如正文三张必需图均有实际断链，其中一张被重复引用。本次收件会将不同断链及各自的目标与关闭条件一次交回，重复的同一目标、同一引用义务合并。作者补齐其中两张后再交回，按末版核余下断链。普通链接到获准只读原件与实际嵌图的要求分别核实；发现越权或不可核快照时仍按原条件拒收。

**正式专业检查的采用。** 项目需要确定性检查最后一版 Story 时，提供方在同包声明 `story.validate@1`，例如核正式适用验收编号是否实际覆盖。该时点默认关闭，宿主需显式选择具体绑定，已有同包提供方和写作选择保持。可在隔离样例中使用：

```text
/extension enable design-story-example story-validation
```

样例 1.3.1 的绑定使用 `scripts/validate-story.mjs`，声明实际依赖 `rules/checks.md`、`scripts/check-acceptance-coverage.mjs`、`scripts/simulator.mjs`。例中的专业检查 `acceptance-number-coverage` 仅核正文中实际可定位的正式编号覆盖，隐藏注释或链接目标中的编号不计为正文覆盖。业务表达及图义由适用独立读者核验。建议提供方在有明确检查项或正式适用验收编号时，在具体 `problem` 或 `close_condition` 中写明实际检查项 ID 或正式编号，便于区分逐项改善，微型无正式编号时沿实际检查项处理即可。

作者可以按需自查。样例提供另一个默认关闭的专业工具，可用 `/extension enable design-story-example story-acceptance-check` 按需启用。对已正式绑定编号的请求或无设计编号的真实微型，已签的受管作者可用 `story_tool` 传实际 `request_file` 与正文作为 `input` 数组，在本次准许的 scratch 下提供报告 JSON 文件作为 `output` 数组；其结果用于作者试查。本单正式采用的校验由协调器对原生收件通过的末版自动执行，漏调自查不影响正式检查安排。校验输入含实际 `basis`、适用编号或来源、最后正文与必要资源、实际规则/依赖摘要。完整接口和样例回报见[正式专业校验协议](../evolution/extension-protocol-v1.md#原生收件纠错与正式专业终稿校验)。选择仅适用本单已选提供方，未选、免稿或只取材均不会触发校验；已经采用的本单要求缺少可用绑定时保持具体待续条件。

| 实际情况 | 接续与完成判断 |
|---|---|
| 自查后删去正式适用的验收编号 | 正式检查核最后一版。当次确有遗漏时返回 `validation.status: findings` 和具体反例，送原作者补齐再核当前实物 |
| 正文已据实满足规则 | `validation.status: pass`，仍须有当前作用范围、实际检查或等效依据及必要的正式编号、可核原件 |
| 本单为微型，无正式设计编号 | 输入 `acceptance.kind: none`，回报 `applicable_acceptance_ids: []`。例如已采用的报修交接规则要求每单均有交接责任人，即使无编号仍须实际执行该项专业检查，在 `checked` 中列出相应检查项（如 `repair-handoff-owner`），据实给出 `pass` 或 `findings`。仅核正式编号的规则确无适用项时交回具体 `no_applicable_reason` 和实际依据，不虚构验收条目 |
| 完整设计或原来源没有单独绑定适用编号集合 | `acceptance.kind: from_sources`，规则按实际来源确定适用范围并交理由；应有依据缺失时保留实际待续条件 |
| 专业结果仅缺必要证据，或反例和缺证并存 | 保留完整实际专业结论；只将其中有据反例交作者调查修正，必要证据补齐后复核 |
| 脚本异常、超时、取消、缺输入或结果不可解析 | 保留真实故障或缺口，沿原条件续办；该次不能作为专业通过，也不能冒作稿件反例 |
| 稿件符合原承诺，但专业规则误判 | 作者可据本次正式依据交回真实异议，有权方核规则或资料后订正，下一次按实物和有效规则继续校验 |

**编号对照片段。** 假设隔离请求的正式短设计实际绑定 `AC-1` 和 `AC-3`；编号取实际原 request 中的适用集合。正文可采用下列位置表达，例中的文字仅作结构示例：

```markdown
- AC-1：本单正式要求对应的业务结果……
- AC-3：本单正式要求对应的恢复情形……
```

先自查该稿，再从实际末版删除 AC-3 行，即使正文还出现 `AC-30`、或在隐藏注释中保留 AC-3，正式脚本仍应交回缺 AC-3 的具体差距。补回准确覆盖后须按正式末版复验，若业务语义仍错误，则由适用独立审读继续指出。DEMO-8 的真实微型无设计编号，可以核无适用编号的返回。DEMO-42 的正式来源本身含 `AC-DEMO-42-RECOVERY` 等编号，在没有独立绑定编号集合的完整设计请求中，样例仅从实际已核官方单据的明确编号确定适用范围；例如没有已确定编号范围的完整 DEMO-43 请求须报告具体待续条件。无需为微型或示例临时创造验收编号。

正式 action 只读当前稿及其实际来源和采用依赖，不获业务写域、平台凭据或上传权。框架对照同版实际输入与文件变化核收结论，受信任的本地代码及文件快照不构成完整 OS 沙箱。规则若要求特定程序操作，须证明该操作对当前版实际执行；仅要求结果时可核符合采用规则的等效当前证据。有效结论同版复用；正文、必要图、依据、规则或实际检查实现变化后按其影响重核。只读查询及无关缓存不触发重复工作。专业检查只证明实际专业条件，图义等业务含义仍由适用独立方直接核验。首次或新版外写还须原同单真实授权，旧未知操作先按原动作对账。

收到具体问题后，作者在已有权限内可连续查证、修正或提出有据异议，修后机器核实际成稿、必要校验及独立审读是否适用。同一稿件及问题没有变化时，实际处理一次后即可暂停。稿件虽有变化，但两次实际处理仍无真实净改善或相关新事实时，机器返修沿原无进展处置。例如始终缺图，仅反复改标题或将坏图链接改为另一个也不存在的文件名，均不增加新的处理机会；三张缺图逐步补齐，则可持续核剩余实物。收件与正式校验交替、现场交回或重新打开原请求时保留已有处理事实。等待结果保留原作者调用 ID、具体 findings 和续办条件，原稿或有效事实出现实际变化后可沿原请求恢复。直接办理沿原交付命令继续，已有 Goal 沿原工作循环继续。确实需要原责任方处理并交回明确 `needs_owner` 时，才使用对应责任方的实证答复。

### 7.6 原请求同版独审与交付状态查询

插件若需要回答“当前这份 Story 还是独立审读过的那一版吗”，保留本次准备时返回的原 `request_file` 即可。无需自行读取 `publication.json`、重算内部摘要或导入内部 TypeScript。即使原请求没有 Goal 或物理蓝图，也从本单请求进入同一个公开只读命令。在宿主工程根运行：

```sh
npm --prefix framework/harness run --silent check:component-blueprint -- --project-root "<宿主工程绝对路径>" --request-file "<项目相对的原请求路径>" --publication-status --json
```

以实际原请求路径替换占位符；传 `--project-root` 绝对路径避免 npm 改变子进程工作目录。可选 `--framework-root` 及 `--blueprint`，后者只核对原请求主体。查询与 `--prepare-source`、`--deliver-publication`、`--write-review`、`--publication-response`、`--story-tool` 等实际办理操作互斥。已有 Goal 时仍只读本单 Story，不驱动工程流程。原生用户来源、已经受理的实际补充及本单其它必要原件仍须在查询环境可核实。

程序先检查退出码及 JSON 外层 `status`。成功查询为退出 0、`status: OK`，可直接读 `publication.review.current`，并结合 `review.required` 判断独审适用性。历史判词位于 `review.verdict`，整份 Story 的当前交付完成度位于 `publication.complete`，两者的不同组合有各自业务含义。

| 本地隔离对照 | 应取得的状态及含义 |
|---|---|
| 当前整稿与通过独审的原件、必要查看件及有效依据均相符，其他应交义务已满足 | `review.required:true`，`review.verdict:ready`，`review.current:true`，`complete:true` |
| 只将一张必要查看件换成同名旧版，正文和历史独审记录保持 | 历史 `review.verdict:ready`，`review.current:false`，`complete:false`；原因报告当前适用范围差异，恢复原同版字节且其余依据仍有效后可恢复适用 |
| 已获准归档且稿件仍为原审过的版本，只缺本地归档读回回执 | `review.current:true`，`complete:false`；查询不向远端对账或补回执 |
| 必审但还未有独立记录，或读者缺证、发现反例、回件仍不全 | `review.current:false`；历史 `verdict` 据实为 `null`、`waiting`、`needs_owner` 或不完整的 `ready` |
| 已核实无成文义务 | `publication.required:false`，`complete:true`，`review.required:false`，`review.current:false`；说明免稿 |
| 仅问状态，同一原生会话有尚未受理的新问话或更正 | `review.current` 仍按已受理范围核，`reason` 提示未计入的后续消息，不返回其原文。正式整体 `complete` 仍可能待核 |

输入非法、无法核定原请求、已有出版记录损坏或义务不可判定时，退出非零并返回 `FAIL` 及 `issues`。相关义务已明确的普通缺件或失效仍可作为查询结果说明原因。查询不修改原请求、稿件、独审结论、状态或回执，不执行脚本、作者、读者、远端动作或 Goal。后续确实要纠正稿件、受理较新业务事实、补证或交付时，再沿原办理入口推进。本次查询结果不能作为下次交付或外写的缓存。[外层结果及字段契约](../evolution/extension-protocol-v1.md#原请求-story-只读状态查询)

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
- [ ] 无插件或规则未启用且无明确稿件要求时，普通请求零成文和回传；启用规则后，纯本地和外部请求按实际规模及已采纳规则判断，重复查询与多 CU 不重复规则决定
- [ ] 本地指认参考图实际进入作者及独立读者的成文输入和适用只读工具范围；只换同名已核图触发当前稿件核对，未点名的旁图或输出/排除路径不扩大成文授权；已受理原件丢失保留真实缺口
- [ ] 外部仅供成文的大 Word 和专属图片来自当前真实取材批次，普通链接可核、缺件可沿直接入口或原 Goal 续办；只换 Word 保留仍有效的工程来源及结果，工程来源同时变化时沿原工程重绑；仅供成文的原件不因链接自动归档
- [ ] 微型直接、微型受管都能保持真实规模并交付必需稿件；纯本地稿可不配归档 action；明确归档的微型使用无蓝图真实依据，只有获准外写场景调用回传
- [ ] 仅本地稿不阻挡已获准、与稿件独立的施工；直接微型有归档先行要求时前门先给 `construction_command`，首次读回后才开工，最终普通交付命令核当前成果；待施工批准时前门先给批准接续；撤回归档后不发起新外写
- [ ] 含图作者在同一任务内按已签范围创建图源、调用工具、查看实际结果并修正；越权编辑或工具输入输出指向他单时实际拒绝，不把越界结果作为成稿
- [ ] 首稿缺必要图、实际断链或缺编辑关系时，原作者实际接到各项具体差距及关闭条件；不同断链一次交回，重复引用合并、部分修复后按末版核余项，保留已有实物；修后才能接收。已处理但只改无关文案或来回换版时收敛暂停，有真实改善或新依据时按原请求续办
- [ ] 正式专业校验默认关闭，显式采用后检查末版，核漏调自查、自查后删适用编号、微型无编号及有据订正的对照；脚本故障、超时、无效回报或越权不能作为专业通过或稿件反例
- [ ] 正式依据、末版资源、专业规则或已声明检查依赖变化后按实际影响重核；此前独立反例仍须核实关闭；仅查询及无关缓存不重复执行，已知需校验的义务不因停用静默免除
- [ ] 必需图及实际引用逐项存在；三张本地图均有声明要求的唯一、实际非空编辑源，遗漏关系时不能签收；三张图中只有声明的两张应传，回报漏列或添加未声明资源不能改变远端成员/命名；读回实际正文、全部应传附件及适用引用证据
- [ ] 仅改本地图或临时产物不触发无关工程重验或新外写；应传附件变化时核新版本；写后中断先恢复原操作，撤回、旧回执、第三方改变或读回缺项不误放行
- [ ] 本单明确要求独审时，纯正文旧回报可用，内嵌 Mermaid 的业务关系能由最终表达证实时可核源并注明未实看；明确适用显示义务、当前实际派生图和画面独有信息须核相应对象和同版依据。裸 `ready` 或部分图未核不签收、不首次外写；真实错分支与缺证并存时一次交齐
- [ ] 可信纯缺证保持现稿、同缺口续办不重复派读者，恢复当前查看材料或真实补证后能重核；含图通过回件不全只自动续问一次，仍不全保留原回件等待，明确从原入口恢复可再次补交；同版有效结果可复用，正文、实际图、有效依据或适用显示范围变化后重核
- [ ] 仅凭本单 `request_file` 的只读查询分别报告历史独审判词、当前适用性与整份 Story 交付状态；同名旧图换版、恢复及缺归档回执均按实际结果反映，未受理的问话不加入独审依据；只读查询不派发角色、触发动作或改文件
- [ ] 直接和受管办理时半稿可交回具体依据或工程问题，准确传到原责任方；补事实、解释或实际修正后同单自动续写/复核。受管原工程已完成或某 CU 已完成时，新增真实差距仍送原有权方并重核相应项，其他有效结果保留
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

项目的 `architecture` 可以不配置：不配置时蓝图、目录和术语都不要求写层，`add_module` 只需名字和决策依据；`move_module`、`dependency_edge` 改的是架构规则，须先有完整约束。宿主若曾依赖框架代填的五层，升级后需自行写明，见 [MIGRATION](../../MIGRATION.md)。

development 节点的模块身份：3.1.0 起 `applicable` + `changed` 的 development 视图中每个节点都须填 `module`（module-catalog 模块，或本蓝图 `architecture_impact` 的 add_module / move_module / retire_module 决策声明的模块；`owner` 仍只表示责任方）。宿主在途蓝图升级后须补该字段，否则 P1 报 `blueprint_node_module_missing`（填了但不是获准模块报 `blueprint_node_module_unadmitted`）。CU 的可修改模块集合由 `touches` 指向节点的 `module` 派生，spec/plan 只投影。
