# App Component Blueprint 内部工作流

先消费 [统一入口](../../docs/operations/project-entry.md) 的起步深度与用户来源。小型以同协议短蓝图只写改动点、可检验验收、已知文件及必要局部选择，保留来源与原 request，沿后续能力完成适用验证。首次准备与下游来源见 [蓝图设计输入](../../docs/concepts/blueprint-design-inputs.md)。同一八章人读稿适用于所有进入设计链的请求。完整 4+1 和 CU 章节按实际影响与交付边界展开。

小型验收写实际操作顺序和可观测结果。搜索历史示例中，执行搜索后冷启动，核对从持久存储读回的实际记录。依次搜索两个词，再重复搜索较早一项，按原需求核对是否去重、是否移至首位。

交给 CU 设计准备的 `design_refs` 是作者的交付选择，不是依赖目录。明确选入本 CU 负责的节点、流程、验收承载及要落实的业务决定；尤其检查共享目标是否混入兄弟 CU 的内容。已选目标的内容会整体继承，并作为组装负责人依据；仅供理解的依赖由机器按需派生闭包，不回写成选择。已有错误选择沿原设计/CU 内容修订处理，不靠重命名条目、手改 canonical 或裁剪验收洗掉差额。

整批活动 CU 要覆盖 P3 的全部必需设计义务：变更节点、变更 runtime flow、每条 relation/contract、非 `not_applicable` 的决定，以及每条当前需求至少一个蓝图承载。通常由实际交付该内容的单元认领，跨 CU 关系由消费方承担本侧证明；不让每个 CU 重复认领整个传递闭包。未变的依赖节点和相邻场景可不列，但当前需求承载或已声明变更的目标不能漏掉。接受、修订及 readiness 的未认领诊断须在设计期交作者补选；不得用自动补引用或降低义务消除诊断。

对照原始需求逐项写预期结果、真实产品触发及可观察通道。需要不同证据的必需行为各用一个 AC 或 BD，即使使用同一通道。保留既有需求引用、优先级和用例关联，沿同一 CU 预期消费的目标核对 ID，多个目标共用同一义务时保留完整一致的定义。`ut_focus` 和 `device_focus` 写各自能观察的结果；跨层行为写清本次对象的生产、交接、消费与清理。

适用时分别登记输入映射和默认值、生产路径写入与实际读回、幂等效果、外部界面与导航、可见时间变化及真实调用次数。设备上的应用内集成测试仍归 `ut_layer: unit`。每项义务保留 ID、原文引用、验证步骤和预期结果。逐项核对 checkpoint 的动作、断言和能取得的证据。多个 UI 义务可以共用同一动作，各自的预期结果须由对应断言证明。结果页出现证明页面已到达，持久状态和调用次数分别由能观察实际值的通道验证。既有 CU 计划与独立核验负责具体测试入口、定位/注入方式、样本数据与隔离前置、用例步骤及断言强度。暂缺执行能力时保留义务。

由 [`/component-design`](../project/component-design/SKILL.md) 或合法内部消费者引用，负责 App 部件发现、设计、质询、准入与调和；不登记独立 Skill、不提供公开 command。蓝图是一次演进的设计权威，本流程不创建 CU、P2 ready set 或 P3 closure。

只有一种蓝图协议，内容深度由真实影响面派生；当前仅支持 `hmos-app` / App design lens，其它 component type 明确返回 unsupported / missing design lens。

正式完整交付的初始设计由原始请求的同一 Goal runtime 调用本流程，不要求先在主会话做完设计才出生。作者一次读取当前准确 schema、工程事实入口、当前缺口与精确命令；先展开当前交付切片，后续滚动细化，不能以全填空或反复重写整蓝图代替设计。作者交回蓝图后由同源检查及授权决定下一步；准入派生字段由 runtime 调用既有 `deriveBlueprintAdmission` 写回并复验，作者不自填通过。直接只设计调用仍止于设计职责，不因此获得施工权。

> 真实宿主的正式需求在进入蓝图前，材料准入与缺失路由见
> [真实宿主准入与回灌契约](./real-host-admission-and-feedback.md)（适用范围内）；
> 宿主侧三条接缝的适配细则见
> [宿主适配指南](../../docs/operations/component-design-host-adaptation.md)。

## 正式产物

唯一机器 SSOT（演进工作区布局，硬切无兼容）：

```text
<features_dir>/<blueprint_id>/blueprint/component-blueprint.yaml
```

`<features_dir>` 为 `paths.features_dir`（默认 `doc/features`，经框架解析，不硬编码）。`blueprint_id` 是稳定路径标识，必须是单个安全路径段（`^[A-Za-z0-9][A-Za-z0-9._-]*$`）；一次演进定名后不改，不为展示名改名。`component_id` 保留在 YAML 与所有 ref 中做所有权/一致性核验，**不再充当任何路径键**。不得用 feature 身份定位，不扫描 legacy 目录，不回退旧根 `blueprint/component/`，不建立 registry。同目录默认生成评审投影 `component-blueprint.review.md`，`derived_from` 绑定 canonical 蓝图和有效 CU 内容，同页展示需求、方案、运行流程、契约、拆分与显式依赖、安全中间态、替代关系、风险验收；不承载 readiness/run/完成状态，不反向覆盖 YAML。

## 静态 provider 顺序

1. `current-facts-discovery` 读原需求、代码、schema、接口、配置、测试和知识资产。只在采用处保留功能来源，冲突保留双方原件。
2. `conventions-knowledge` 按 `paths.conventions` 读取整个文件，实际采用处以 `verification_refs` 引真实标题 ID。默认文件确实缺席为 `not_applicable`，显式路径缺失或读取失败为 `unknown|degraded`。
3. `se-manual-contracts`：消费 SE/授权 owner 的 operation、DTO、mapping、错误、幂等和 NFR；来源不可达时保持 unknown，不编造字段。
4. `app-design-lens`：回答模块边界、能力接缝、feature flag、生产者/消费者、生命周期、state owner、初始化、发布订阅、UI refresh、进程恢复十个根问题。
5. `independent-design-questioning`：草稿文档生成后，在隔离上下文先据用户原始来源定可观察预期，再用八章正文对照适用视图、关系、flow、根问题，以及适用惯例是否已被相关视图/decision 引用；不继承父上下文 YAML/设计摘要，不提前读 YAML，编写方不得自证。

provider 固定内置并消费同一协议；id 必须唯一，requirement 只允许 `required|optional`，权威与来源规则不得由蓝图作者覆盖。不得动态加载、注册第二个全局 provider 真源，亦不得写 Goal events/receipt/evidence 或 P2/P3 状态。

现行静态 provider 的来源规则分别为 `Adopted design inputs cite their original source and any frozen revision.`（发现）、`External contract segments cite their authority and verification.`（外部契约）、`Applied conventions use verification_refs to cite the configured file and exact heading id.`（惯例）。

## 工作流

### 1. 发现与权威分位

先消费 component-design 入口给出的原生路径与可选 design knowledge，实际打开原文；六个静态 provider 是职责与校验接缝，不是自动执行器。catalog/glossary/CodeGraph 进入 current-facts-discovery，惯例与组件仍走各自专业 reader；lens 和独立质询不充当事实源。按本次实际读取登记 `discovery.inputs.knowledge_assets`，不复制为统一知识库。

先按 `blueprint_id` 读取已有 canonical 蓝图，遵循 `/component-design` 的请求范围：只读不写 canonical，草稿从未完成的设计/质询继续，已有 admitted 蓝图不因重入自动调和。

- 当前事实优先引用代码/schema/接口/配置/测试；知识资产提供稳定背景，不覆盖本次事实。当前范围的 requirement/goal/invariant/high-risk 必须在 `discovery.inputs.current_scope_items` 形成带稳定 id、可解析 source ref、provenance 和项目内来源实际原始字节 hash 的闭集；revision 可附加但不能替代 hash，并由 `discovery.requirement_traceability` 双向一一映射到真实蓝图稳定地址。
- `requirement-source-materialization@1` 只处理正式需求来源；接口契约继续逐段消费原 `source_ref`，直接人工/inline/本地来源保留。同一原文可被多个消费者引用，不扩大其 authority。
- 稳定权威决定引用实际承载结论的已有资产，将精确 `文件#模块名/术语/组件id/节点id/标题` 写入 `decision.knowledge_refs`，文件同时在 `discovery.inputs.knowledge_assets`。未来目标不提前写成当前画像。实现后才成立的结论，在相关 run 收口后按原写入授权由 catalog/glossary、CodeGraph、conventions、组件或 extension writer 归位，再由 P1 owner 经 reconciliation 补引用/所需 revision，随后 design preparation 升 CU 指针后 closure。相同已确认决定不重问，未变引用不重复升版；具体授权/刷新边界见[知识读取与维护](../../docs/concepts/skill-contracts.md#知识读取与维护)。
- 惯例文件存在时完整读取，在实际采用的节点或决定上以 `verification_refs` 引用 `<配置路径>#<标题 id>`。provider、spec 与 review 核同一个引用。
- 术语精确命中时在使用处引用配置词条。实际消歧写 `terminology_mapping` 决定，保留原词、获准模块、置信度、易混项、确认方式与来源。中低置信度沿 `spec.terminology` 确认，真正确认后记录 `user_confirmed`，无人值守 `headless_assumed` 进入 must-review。远期用既有 gap 指向该决定并填 `needed_by`，当前切片需要的仍须解决。CU-bound spec 从同一来源投影。
- 同一语义冲突时保留双方 source ref 与 owner，禁止 last-write-wins。
- **已有页面与入口识别**：需求提到已有页面或入口时，按本次相关范围将名称对应到实际页面、路由或入口调用位置；按需核标题字符串资源的真实使用位置、路由注册/调用及入口链，必要时读同系列前序需求，以触发路径和证据消歧，不靠类名或“否则无法满足”的循环理由自证。不全仓盘点页面，不强制三类证据齐全，不为识别启动编译或设备测试。结论及依据沿已有 实际使用的节点、决定或义务及其可定位原件承载；`term.canonical_module` 仍表示获准模块，不能塞页面类名，不新增页面/路由字段或注册表。代码用于识别当前对象，不据此取消当前需求要求的改变；前序需求只供上下文，不替代当前有效要求/裁决。证据足以确定时自主据证判断，不把可查清的问题交用户；不足或矛盾无法确定时如实记假定/unknown，沿既有 must_review/未决承载表达，不冒称已调和或已确认。授权内自主取舍须明确是方案选择，新页面不能冒充已有事实，也不因是自主设计一律要求用户确认；原术语映射的确认规则仍按上述术语条款执行。
- 本部件自有契约在蓝图中定义一次，运行流通过 `logical_contract_refs` 引用。若误列在 `external_contract_refs`，只移除该自有项，保留其它真实外部项。没有真实外部项时保留 `external_contract_refs: []`。
- 有真实外部契约时，运行流在 `external_contract_refs` 声明该外部依赖。按 `contract_id` 建 operation→request/response DTO→mapping→error/idempotency/NFR 链，逐段解析项目内 `source_ref` 指向的权威文件或片段并比对。来源缺失或语义不同即 blocker。
- mapping 只验证权威 wire 字段和显式转换/派生边；禁止将 wire DTO 与领域模型逐字段同形比较。

### 2. 写入同一蓝图

标题、说明及独立质询用中文，保留 API、类型、路径。概述写变化、目标、范围和用户结果；`must_review` 引实际取舍、假定或风险。视图只写各自事实，跨视图用稳定地址引用负责的决定。方法、验收及契约留在本 CU 实际选择的目标。

写作和质询共用七问：①需求与范围/非范围是什么；②当前问题是什么；③方案如何工作；④哪些模块负责；⑤关键选择为什么；⑥分几步、各交付什么、依赖与中间态是否安全；⑦风险/待决项和验证是什么。除核对原始证据外，评审者应能从文档回答；展示遗漏修 renderer，设计缺口交 owner 在现有字段补足并遵循 revision/权责，不以“未记录”宣称新设计质量通过。此为写作指引，不增加必填检查或人工批准。

**按 4+1 完成可评审设计**：App lens 回答十个根问题时分别使用本问题的真实依据，不复制同一个通用答案。场景（+1）描述目标用户、前提、旅程、人群差异并追到其它视图；逻辑表达能力边界、实体字段/枚举、操作/DTO/映射/错误/幂等；运行表达触发→首次加载→权威/状态→写入/发布→订阅消费→失败恢复，附完整调用步骤、设计期生成的时序图及用例分支；开发表达已消费 DSL 分层、真实目录/文件、组件/接口职责和已声明持久化设计；部署表达实际落点与外部责任、配套顺序及兼容性。核实未变只写结论与依据，未知、不适用、未记录分别说明。取舍、异常、部件质量属性、数据生命周期与 AC/BD/NFR 展开到能审查约束、失败与代价的粒度。代码骨架不入蓝图；图由下述同源设计生成，不替代步骤或分支。

**设计期 typed 内容**：被 CU `design_refs` 引用的目标在设计期写入已有 `acceptance`、`contracts`、`use_cases`。acceptance 挂 scenarios/logical 等设计目标，包含 ID、优先级、步骤/预期、分层与 focus；contracts 挂 development 节点/runtime flow，包含真实模块目录、根级 module_dependencies、模型字段、接口签名、组件、files 写集和状态；**原设计作者同次在临时交回里明确映射候选，CU 接受后原 writer 填真实身份并复用/确定生成唯一 Feature contracts.change_unit，只有真实未决项才交 plan**。use_cases 挂 runtime flow，包含阶段、UI/数据边界、命名调用、主路径/分支去向、预期和 linked_acceptance，分支新写 expected_port_calls。数据边界写 contracts 中登记的真实 Repository/Service 类；导航栈这类 UI 运行时能力不算数据边界。目标 provenance 仍须满足已有 authoritative 要求，作者写内容不等于拥有外部裁决权。详见[蓝图设计输入](../../docs/concepts/blueprint-design-inputs.md)。

**共享不是切片过滤**：引用一个目标就整体继承其设计内容。CU-A 引 S+A、CU-B 引 S+B：S 只放双方共同验收、共同合法写入文件/模型/用例；A/B 专属验收、files、用例放独占目标，设计节点保持语义稳定，不因 CU 身份变化复制版本节点。数组按既有行身份去重并合并，同行身份不同内容报 authority_content_conflict；对象不逐键拼接，module_dependencies/navigation/resource_keys/acceptance.flows 等分别集中在一个承载目标，重复声明只有全内容相等才接受。change_unit 属于 plan 的 Feature 产物，不进入蓝图设计投影，完整映射仍由 plan 原门校验。不能用 predicate 或模块范围过滤误继承内容，合法文件先后交叠不新增门禁。AC/BD 普通 ID 在一次 CU 机器投影中唯一（沿原行身份）；文档按“来源目标 + 编号”展示，不吞不同目标各自 AC-1，不新加全蓝图唯一门禁。

**P0 真机分工**：对 P0 外部 UI 交互，使用经核实的界面与导航依据，在验收原条目写 `checkpoint` 的前屏、实际触发动作及目标、后屏和需观察的元素。屏链按这些可观察转换组织，需求引用填写原文中可逐字定位的 `source_path` 与 `snippet`。无已核语义时先写 ID、优先级、步骤、预期、分层及 focus，具体屏幕、动作或断言由获得真实依据的原验收责任方补齐。保留蓝图已有预期和权威字段，改动已批准语义时走原责任方修订。feature/source 由 provider 推导，plan 通过 canonical resolver 取得 change_unit_ref 并生成映射，设计期不写 contracts.change_unit。

已核产品依据明确要求观察具体值时保留该值或变化语义。适用的 `checkpoint.assertions` 由获得真实依据的原责任方填入；依赖测试前置的具体数值与时序断言在既有用例和验证职责落实。

**写作位置一致**。通用决定的选择写 `conclusion`，原因写 `rationale`，真实被否方案写 `alternatives`。敏感数据、状态、发布载荷、失败处理与重试各写在承担行为的原字段，真实外部契约保留外部来源与验证。

物理表结构按已发布的根 `contracts[].table_schema` 内容约定承载。其它结构位置误写 `table_schema` 时，既有展示诊断仅 WARN 指出实际路径和正确位置；作者回原设计承载修订，框架不自动搬数据、不猜字段别名、不扩 schema，不影响 admission/readiness。合法根级单表/库级形状不报错位，没有该字段不告缺失，说明/引用/代码字符串中的同名词不是错位；其它独立 BLOCKER 仍按原规则处理。

**设计深度问题，沿现有承载回答**：逐项检查真实需求与来源，不用一句“已考虑”或通用模板作答；不增加字段、机器阻断或独立质询 scope，也不降低原 typed、来源、授权、准入和 P0 检查。

| 关切 | 写作与质询内容 | 现有主责承载 |
|---|---|---|
| 术语 | 结合原词条理解当前需求，仅在实际歧义时确认 | 配置词条和 `terminology_mapping` 选择 |
| 存储 | 实际库名/版本、安全级别与是否加密是什么？主键/唯一约束如何避免重复，升级如何兼容，敏感字段如何保存/清理？有真实设计才写，未定如实未知 | 根 contracts[].table_schema 按[双形状内容约定](../../docs/concepts/blueprint-design-inputs.md#存储内容约定)写单表或库级 tables[]，配 data_domains.security；库级事实仍在该子树，不新增数据库配置字段，不从类型推断索引/事务 |
| 完整调用 | 谁调用谁、参数/结果是什么、何处等待，写入确认如何返回，关键失败在哪里分叉，成功后的完成/导航/消费者如何接上？页面、业务对象、Repository、真实 helper 和数据库分别保留角色；双入口和导航调用者依真实设计 | flow 承载的 contracts.state_management[].ordered_steps（string[]），typed components/interfaces、根契约/存储、恢复和用例提供同源细节；设计生成与质询按下述步骤 |
| 失败与中断 | 逐项核真实依赖失败及返回、取消、selection 丢失、OTP 中断后的状态/恢复。先把已有说明归回正文主责位置，真实缺失才补；mock/本地场景不编外部故障或新业务 | acceptance.boundaries、flow.failure_recovery 及用例分支；已有失败/恢复责任不改 |
| 错误与幂等 | 约定错误与恢复动作是什么，幂等键及作用范围是什么？涉及跨会话重复卡时，策略、主键/唯一约束及重复提交结果是否一致？缺外部权威不编错误码 | 既有 errors/idempotency、triggers、table_schema、boundaries/use_cases；保持外部契约权威 |
| 质量 | 兼容、安全隐私、UX（深浅色/无障碍）、打点、性能分别有何结论/落点？不涉及给实际理由，不为凑量化而造阈值 | quality_attributes；安全/清理关联 data_domains，精确阈值/预期仍在 acceptance |
| 业务规则与状态 | 核目标、数值规则、状态生产者和获知时机。区分正常受限、明确失败、部分副作用与结果未知。未知写入循原请求身份查询权威结果，记录允许/禁止动作 | 负责的场景、runtime flow、契约、决定及可观察 `acceptance`／`use_cases` |
| 配置 | 管理台原件提供真实键、值域和默认值；设计写谁读、何时生效、缺省、关闭与回退。具体登记文件交拥有该落点的 CU | 相关节点、部署约束或状态契约，配置分支进对应 `acceptance`／`use_cases` |
| 埋点与指标 | 依据权威需求写统计窗口、分子、分母、排除及去重。端侧只记录可观察的真实事件；权威服务确认的终态由实际取数方提供 | 事件所在 flow／契约、`quality_attributes` 和可观察验收；平台点位表留作原件，注册和调用由相应 CU 实施 |
| 数据策略与专项设计 | 沿生产、传输、消费、失效及接管核实出处。写清权威源、持有者、存续、账号隔离、清理和恢复。云调用超时按真实调用 flow，部署和上线协调按外部责任；未决项给负责方和解锁条件 | 数据域、安全约束、接口和 `contracts.state_management`，涉及存储用根契约 `table_schema`；恢复、部署和 NFR 归现有目标及验收 |
| 页面与完成后去向 | 哪些真实页面/交互承担场景，已有截图如何对应，完成/返回后的 J5/JR1/JR2 等去向文本是否可读且保留？不把文字去向或共享动作当路由依据 | components.kind/useCases.ui_bindings、已登记图片引用和 journey_steps；不新增导航字段 |

独立质询按本单影响对照原件与责任承载。配置关停、未知写结果、指标去重和数据清理的施工义务分别落在 typed 目标，由相应 CU 明确用 `design_refs` 选入，检查目标进入实际 `contracts.yaml`、`acceptance.yaml`、`use-cases.yaml`。业务归档稿、纯叙述和依赖闭包不建立施工承诺。

App lens 的十个现有问题分别承接上述关切：module_boundaries/capability_seams 核真实职责与错误边界；feature_flags 核已有兼容策略；data_producers_consumers/state_owners/initialization 核存储、安全与幂等；lifecycle_triggers/process_recovery 核真实中断与恢复；publication_subscription/ui_refresh 核页面、更新、UX 与已有打点/性能结论。按真实关联回答，不为每个根问题复制整张表；不涉及说明理由，不能因此豁免原根问题的证据与 disposition。

#### 完整调用设计与时序图

方法签名写在所属节点的 `contracts.interfaces[].methods[]`，调用步骤用 `interface:view:development/node:<node_id>/<class>#<method>` 或原文字记录调用者、等待和结果去向。用例数据边界引用所属类的唯一方法或同一完整引用。运行章以 `ordered_steps`、状态、发布/订阅、用例和恢复字段说明交接，完整参数与类型通过原件查看。

有两条及以上有依据的分支或回头路时用流程图。用例需要区分多个角色或外部系统责任时单独画图。三方及以上交互或需要分清失败责任时用时序图，两方简单交互用表。总览和局部图使用同一套业务名称，每条分支走到终态或明确接回主线。

作者按现有 `generated_graphs` 形状写图，`label` 写一句看点。`source_view_id` 指定章节，同章保留原顺序，每图出现一次，归属不明的图在首章附具体问题。Mermaid 原样展示，支持预览器可绘制的分支和 subgraph。坏图原位说明，无法绘制时保留图源。图的内容和引用变化触及关联视图、节点和 flow 的原质询范围。

目录依据 `contracts.files`，模块边依据 `module_dependencies`，表间边依据根 `contracts[].table_schema` 的明确键引用，跨视图图依据实际 `relations`。关系简单时用文字或短表。图旁使用本章已有状态和恢复说明。

### 3. 运行时流与跨视图检查

逐项裁决六类 flow 触发条件。触发时记录 source-of-truth/reconciliation、trigger idempotency、initial-load freshness、state owner、mutation/publication/subscription cleanup、consumer、failure/recovery、证据和验证引用，并覆盖 cold start、warm resume、page attach/detach、account switch、process recreation、background write。闭环关键集合不得为空；局部 id 唯一，mutation/subscription/consumer 的引用必须解析到真实 flow 对象。

scenario 必须追到 logical/runtime/development 以及适用 deployment；runtime flow 必须追到 logical contract 和 development owner。缺边作为 frontier，不用图或标题补齐。

### 4. 设计对照、准入与调和

#### 作者预检

作者在原会话完成草案后从 `framework/harness` 运行以下只读检查。已有 CU 候选时追加 `--candidates "<候选文件>"`。

```bash
npm run check:change-unit -- --project-root "<宿主根>" --blueprint "<id>" --precheck --draft "<蓝图草案>" --json
```

依 `issues` 的责任和定位修复当前写集，并复验精确绑定。正式接收重读当前蓝图及候选。

#### 独立对照与准入

独立方从请求原文、参考图和真实用户裁决形成可观察预期。先核页面名称、指代与可见标题。来源有多种读法时，说明各自的动作结果、所取依据与选择。

蓝图与八章稿同版后，独立方用已固定预期对照一次。确有矛盾或遗漏时交回原承诺、设计位置及可观察关闭条件。多个正式 CU 时按行为、契约和依赖标明唯一负责单元。真实组合行为留给父层验收，未能归属的承诺回设计责任方。

机器准入核实身份、来源、引用、真实契约和当前切片的设计约束。开放发现继续参与完成验收。当前切片依赖的 unknown 必须保留，远期决定注明责任方、适用时点和解除条件。仅查看或重跑 checker 可重建八章，接受新事实或共享设计变更时更新同版蓝图及受影响引用。

### 5. 写作、检查与本地交付

designOnly 不调用依赖未来 plan.design_ref_mappings 的 componentProjectionErrors，有组件索引/合法 typed UI 设计不要求提前写 change_unit；plan 及后续组件映射检查保持完整、组件选型设计原门不变，不新增设计期替代检查。

组件索引文件在场时，CU 的 design_refs 须包含本 CU 显式选择的目标对应的全部 component_asset_selection 决定；普通依赖目标的选型不会变成本 CU 的交付认领。接受/readiness 返回缺失地址时，由设计 Agent 据原 message 修候选并重验，不让 plan 自行选型，也不由接受器自动补引用。

供人评审的蓝图交付默认包含同目录 `component-blueprint.review.md`，仅定稿蓝图、尚无 CU 也适用；已有 canonical CU 同页展示需求、方案、职责、施工拆分、显式依赖、安全中间态、替代关系及风险验收。Maison 自动收集 CU，宿主无需自拼 CU 附件；不把 readiness、run 或完成状态写入设计正文。

#### CU 候选输入

分解作者先尝试一个 CU 兑现已确认的结果。提交多个候选时，逐个用 `purpose`、`design_refs`、`provides/requires`、`target_predicates`、`verification_refs` 和 `safe_intermediate_state` 回答以下问题。

1. 单独交给谁，能验收原请求、已确认范围或有据架构承诺中的哪项结果？
2. 提供什么可观察结果或稳定契约？有依赖时，后续单元实际消费什么？
3. 单独合入如何保持安全？合并后会失去哪一条真实的交付、消费或分批验收边界？

技术切片仍需稳定契约、实际消费者或可执行验证，并且能安全合入、后续不反向推翻核心设计。只有页面、验收条目或技术层差异时先合并。原预检与接收器处理可定位的契约缺口，整批原子接收。作者负责业务交付边界的取舍，并遵守用户明示的单 CU、分批与施工范围。

候选文件是 `[{providerId, artifact, construction_mapping}]` JSON 数组。`artifact.component_blueprint_ref` 使用预检输出的 `blueprint_identity` 绑定当前蓝图，CU 其余字段沿用 `change-unit@1`。每个稳定目标在 `artifact.design_refs` 登记一次。下面是一条带施工及验证落点的设计引用。

```json
{
  "target": { "kind": "node", "view_id": "development", "id": "d.example" },
  "implementation_refs": ["planned:src/Example.ets#Example"],
  "verification_refs": ["planned:test/Example.test.ets"]
}
```

`touches[].design_ref` 可只写 `{target}`。`construction_mapping` 的 `predicate_mappings` 和 `provide_mappings` 填实际施工与测试引用。落点有歧义时由原作者核对实际证据。正式接收展开精确蓝图引用和原 `design_ref_mappings`，由 writer 填真实 `change_unit_ref` 并物化 Feature 契约。已有完整引用和映射仍可交回，两处显式声明须一致。设计得到的映射随候选交回，真实未决项按原边界交 plan。

### 按评审问题写说明

| 章节 | 读者看到的设计 |
| --- | --- |
| 一页看懂 | 本次变化、目标、范围与用户结果。未定 gap 列需要决定的事项和适用时间，`must_review` 列需要关注的事项。 |
| 用户怎么走（场景） | 真实入口、步骤、分支和终点。直线旅程列步骤，界面列表列适用条件与去向。 |
| 谁负责什么（逻辑） | 能力责任、显式依赖、契约和敏感数据的用途、保护、隔离与清理。 |
| 跑起来是什么顺序（运行） | 调用、返回、交接和状态归属。“结果与恢复”列触发、用户所见和后续动作，链接 `path_variants`、用例分支、`failure_recovery` 或 AC 原条目。 |
| 代码落在哪（开发） | 按 development 节点职责分组的去重文件、方法摘要、资产选型与理由。 |
| 装在哪、跑在哪（部署） | 实际进程、设备、持久化、账号隔离与外部配套。 |
| 怎么拆着做 | 当前精确绑定的正式 CU 的交付、依赖与安全中间态。 |
| 怎么算做完 | 按设计目标列 AC/BD/NFR 可观察结果及远期问题解锁条件，局部同号条目各有来源。 |

作者从同版蓝图和有效 CU 用 `--write-review --json` 生成评审稿并打开成品。质询前可渲染草稿，机器检查与文档状态分别报告。正文外的明细用相对路径打开原始 YAML，链接标签带稳定 ID，精确定位附一基行号。

首次独立读者先读原需求、参考图和真实裁决，逐处辨明页面或对象名称的指代和实际标题。两种读法会导致不同产品时，列出各自可观察结果和取舍依据。再从首屏与八章正文回答以下问题，按需查明细与宿主原件。实际标题字面不同，只有证据证明同一对象才记满足，否则列出差异。

1. 能否向首次接触需求的人讲清方案和用户结果？
2. 关键取舍、理由和已有被否方案是什么？
3. 调用从哪里开始、怎样返回、每个环节由谁负责？
4. 存储、安全和账号隔离如何实现？
5. 成功、失败、中断分别到哪里，用户如何继续？
6. 当前正式 CU 如何分工，依赖和安全中间态是什么？
7. 代码落在哪些模块、文件组和类，各自有什么用途？
8. 如何验收，每个结果归属哪个目标和编号？

返修先定向核源，再读受影响的最新正文、图和关联消费者，复核原意见、直接影响和跨视图一致性。预览不可用时核图源，单独说明未核验的视觉项。删除、替换或收窄需求明示的数据交接、跳转或清栈行为须对照原句及有效授权，授权不足时列受控未决。真实缺口沿既有独立答卷交回。

指针调和后，readiness 从当前蓝图和 canonical CU 现算验收、契约及适用用例。验收与共享契约缺口回原设计作者，候选独有的谓词、提供项和设计映射保存在该 CU。一个结果沿原请求施工，多个独立结果按真实依赖推进。

当前 spec/plan 的带戳产物可作不冲突补充。canonical CU 通过原校验后指针照常升版；只有冻结的完整绑定能证明设计/CU 契约等价时，才更新该 Feature 来源身份并保留补充原字节。plan 尚未冻结、重写后未再次冻结，或内容变化不能证明等价时，该 Feature 文件保持原字节，由既有绑定/输入缺口交回 spec/plan，不让兄弟 CU 因缺少冻结记录阻断整批升版。真实写入失败和依赖并发变化仍按原事务回滚；readiness 继续只读评估，不选择 CU 或启动 Goal。

保留蓝图原始字节 SHA、revision、有效 CU 绑定和评审格式标识。只改图题时重渲文档，无实质变化的业务题沿用签发。施工从已选 typed 目标派生，正文及原件链接用于阅读和核源。

```bash
cd framework/harness
npm run check:component-blueprint -- --project-root <宿主根> --blueprint <blueprint-id> --write-review --json
```

同轮检查返回的条目内容 WARN 须按 canonical 路径和缺键名回原 acceptance/contracts/use_cases 修正，再沿既有一轮定向修订重渲；未解决则如实披露。该接点与原消费入口共用逐条自身规则，三类材料互不短路、同一物理路径不重复报告，不自动改 canonical 或加字段别名。AC/BD 保留 id/priority/description 及原分层/focus 要求；AC 使用 testable/verification_steps/expected_result，BD 使用 scenario/handling/expected_behavior，NFR 使用 id/metric/threshold/unit/description，这五项均为非空字符串，数值阈值也写为字符串（如 `threshold: "2"`）；模型使用 name/file/kind 与字段 name/type/required，接口使用 class/file/methods 及方法 name/params/return，用例保留 schema_version、coordinator、ui_bindings 的 ui/role/user_actions、动作 trigger/calls、state_model.phases 和分支 scenario/linked_acceptance 等原结构。精确字段以 [acceptance](../../specs/artifact-schemas/acceptance.schema.yaml)、[contracts](../../specs/artifact-schemas/contracts.schema.yaml)、[use-cases](../../specs/artifact-schemas/use-cases.schema.yaml) 已发布契约及原运行校验为准；artifact schema 只描述兼容身份/形状，不是完整语义必填表。用例按适用 profile 已发布的[业务 UT 用例模板](../../profiles/hmos-app/skills/business-ut/templates/use-cases-schema.md)和原消费规则填写，不在本指引写死版本值。不从 TS 类型追加必填。集合/子字段形状沿 SpecLoader 原规则，保持缺失/null 原处理，不新增 state_management.data/holder 等必填。

该 WARN 不要求有 CU、Feature 或整图合并，不检查 contracts.files 授权、criteria 全局非空、跨条目冲突、用例引用解析或 CU/flow 映射。feature/source 由派生补写，schema_version 不自动补；最终 use-cases 产物必须有版本，合法分散片段可由其中一个提供，不逐片段强制。蓝图存在非空用例条目数组，且全部可消费 use_cases map 片段（包括根 blueprint 直接目标上的片段）均未按原消费者的有无判定提供 schema_version 时，只报一条 WARN，定位首个含用例片段并说明整图扫描边界。无用例内容或任一片段提供版本（含仅供合并的版本片段）不报；不新增版本值/类型检查、不实现合并器，也不保证具体 CU 选中了供版本片段。没有材料或合法分散片段不因此被要求补齐整份 Feature 产物。原拆 CU、readiness 和后续阶段仍按原 id、级别与责任检查，WARN 不豁免其 BLOCKER，也不改变 admission/readiness。

草稿可生成，显示真实准入与未决项；仅待质询不妨碍供人阅读，不要求伪填 admitted 或质询结果。`--write-review --json` 的整体 checker 状态/退出码与 `review_document` 分别报告：checker FAIL 时文档仍可能 current/refreshed，不能一概判未生成，也不能以生成成功冒称准入通过。真实解析、来源及其它设计错误仍按原规则处理，不吞 BLOCKER。生成不会改 YAML、升 revision、重签 CU 或重新质询；不与材料检查模式混用。查看/解释使用无参 checker 的只读文档状态，缺失/过期如实披露；用户明确要求补生成时直接重建。

生成失败保留 canonical 与原 readiness/接受结果，只重试物化。供人评审的蓝图交付最终回复必须链接当前文档并概述变化与未决项，单独报告已派生的 readiness；失败时明确文档未交付/过期，不声称交付完成。文档结果看整个尝试最终状态：内部已刷新而外层同字节未写仍是已刷新，最后失败不得被先前成功遮盖。


在消费者工程的 `framework/harness` 中运行：

```bash
npm run check:component-blueprint -- --project-root <宿主根> --blueprint <blueprint-id>
```

需要解析稳定切片时，传入序列化 `component_blueprint_ref`。target 支持 `blueprint|view|node|relation|flow|decision|contract`；只有 node/flow 强制 `view_id`，decision/contract 是顶层稳定对象，contract 以 `contract_id` 寻址。resolver 在返回 target 前必须先通过 canonical schema/完整性门。蓝图/评审投影/closure 投影同处工作区 `blueprint/` 目录。

作者图按声明视图进入评审正文，真实坏图在原位说明。canonical 关系、来源和业务后果由原检查及独立质询核实。

## 完成边界

checker 无 BLOCKER、当前切片可施工，P1 派生结果与当前 revision/fingerprint 一致。此结果只代表 P1 蓝图完成，不代表 P2 Change Unit 或 P3 Component closure 完成。

## 组件资产 App lens（b9）

新依赖边的人类裁决遵循 [用户确认 UX](./user-confirmation-ux.md)。

沿 [组件资产 SSOT](../../docs/concepts/component-assets.md) 消费配置的 index/catalog。development 或涉 UI 的 logical/scenarios 视图 changed 时，先读完整库存与策展卡，live 检索候选调用点，再按语义同一性、增量兼容、影响规模、变体轴判五级。每个页面/UI development 节点形成 component_asset_selection decision；节点沿既有 kind/decorator/navigation 信号并声明使用模块 module，target_ref 指该节点。实际 `source_ref` 或验证引用指 index/catalog 证据，component_ref 指定义；owner/verification_refs 齐全。verified_unchanged development 不产生选型。

同一 providers[] 必有静态 optional component-assets 卡。冻结 authority_rule = `Source is component fact authority; curation is human selection guidance.`，source_rule = `Selection evidence cites the configured component index or catalog; component_ref identifies the asset.`。definition=共享 UI 资产输入，consumer=builder/lens/questioning，provider=静态 index/catalog reader；missing_behavior=诚实 unknown/degraded/not_applicable，replacement_behavior=同源重扫并使相关 P1 结果过期，exit_behavior=丢临时检索保留 provenance，conflict_behavior=源码优先且保留策展冲突，writes=[canonical_blueprint_input]。

无 UI 维度可 not_applicable；有 UI 缺索引必须 unknown|degraded + unknown gap（verification_refs 含 provider:component-assets），owner/needed_by/unlock_condition 齐全。远期 open_decision 可继续，当前切片依赖则 blocker，不伪造选型。依赖预检复用 componentDependencyPermission（项目未启用架构约束时只核两端模块，不核层许可）；顺序换选>plan 声明下沉>用户批新边。无人值守原需求内由设计方静默裁决新边并经原配置 writer 重签；有人在场保持原确认。真实授权未成立时保留 open_decision/blocker 及原因。Story publication 由同一 renderer 输出四个选型字段并跑 --projection。

无人值守时 evolution_candidate.human_decision 仍用原字段和值域，由设计责任方依据原请求和事实填写，provenance 不伪称用户逐项确认。typed UI 与独立节点消费同一选型事实；带 asset_resolution 的类型错写在设计期指出，普通业务 kind 不封闭成枚举。


### 机器准入与设计续作

`review_summary.admission` 整块由 runtime 写回，包含当前切片技术编号；新受管请求在作者动笔前提供编号，作者只在业务 `gap.needed_by` 引用，不写 admission。已有编号和 gap 关联保持；旧蓝图缺编号且 `gaps=[]` 时由机器按 blueprint_id 补齐，有 gap 时机器分配标签但保留原 needed_by/status，作废旧质询并重新独立核实归属；歧义或真实 blocker 交作者修业务 gap，不推断当前/远期或把真实 blocker 洗成通过。机器元数据缺失不等于业务契约未冻结。

初建及修订把当前机器问题交对应设计责任方，独立发现附原承诺与关闭条件回原作者；机器异常由框架处理，作者不修机器准入、不自签质询。不设框架默认总轮次或墙钟配额，保显式用户截止、取消与既有无进展规则，超过局部次数但问题或实际候选仍有进展即可继续。同问题且可比实际候选无变化沿 `no_progress_guard` 暂停，用户明确继续或真实条件变化可接回；时间到不算变化，读失败或无基线为未知，机器元数据变化不算业务进展。
