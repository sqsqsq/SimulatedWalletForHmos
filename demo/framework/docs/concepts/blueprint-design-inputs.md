# 蓝图设计输入与物化

P3 使用 `derive.blueprint-acceptance` 和 `derive.blueprint-contracts`，返回与 `acceptance@1`、`contracts@1` 相同的 typed 内容。起步深度与来源先按 [项目入口](../operations/project-entry.md) 判定：特别简单无蓝图/CU；小型经同协议短蓝图和原 request 消费 typed 验收，不建 CU；完整设计及已有 CU 保留原准入。短内容可解析、请求设计完成、完整设计 admitted 与产品验收分别报告；独立设计任务不会自动扩展为 coding。

## 小型请求的首次准备与消费

小型的四样内容和统一判据见 [项目入口](../operations/project-entry.md#小型短设计来源与原位升级)。同一 schema 保留身份、来源和必要 revision，按原 request 的有效 intake 判断内容义务，不以作者删字段或可手填档位降级。小型按适用内容校验，并从同一蓝图生成八章。一个交付结果按原请求施工。真实多 CU 的 resolver 继续核完整准入。

首次已有蓝图 check 的授权设计准备先复用 A writer 核原生 user 与规则事实，并返回同一 request，再校验 canonical 内容；不借 review/ut/testing 假 phase、不要求先编译或额外分类命令。已有权威项目需求文件直接复用。纯 inline 且确需项目内 `source_ref` 时，原 writer 保存稳定原文输入底稿后复用 `prepareBlueprintSourceItems` 的同一原始字节哈希；原生出处仍绑定原 request，底稿不是可编辑需求/设计真源。当前 `#fragment` 不改变整文件原字节哈希语义，不把可变 request 整文件当长期来源。只读检查不自动准备来源、不改 canonical 或 revision；缺原件/基线仍可报告结构与具体未核项，不能签完整请求完成。

当前公开调用在宿主 `framework/harness` 执行；同一次已有检查可显式准备获准写入的机器来源：

```powershell
npm run check:component-blueprint -- --project-root <host> --blueprint <blueprint-id> --session-ref '<绝对原生transcript>#<原始user消息ID>' --prepare-source --json
```

`--session-ref` 在同 writer 使用真实 `phase: component-design`，保存本请求 request/稳定原文源；**不带 `--prepare-source` 时也会准备这两个执行输入，但不改 canonical**。只有本次已授权设计写入时才加 `--prepare-source`：它仅补/刷新同源技术身份、来源 header/current-scope 项和指纹，不补 full 视图、admission 或业务 traceability，不删除已有人工/样例来源，也不替作者选择映射。写前须核本请求原 request 绑定/来源归属；其它请求、已有 canonical CU、admitted 完整材料或历史完成记录不允许由小型准备接管，须继续其原责任或为新独立请求使用自己的 blueprint_id。本请求自有、尚未完成且无 CU 的设计不因 full 形状而被拒绝；在途降档仍沿原 run 处理。已存在来源或 traceability 与本请求不一致时仍真实失败。校验/绑定失败或异常时，原 request/source 及本调用改变的 canonical 机器字段恢复原字节与旧绑定，不靠准备命令洗白。

准备时蓝图地址尚不存在，`--prepare-source` 可先保留原请求和来源，再在该地址编写草稿。只读检查用当前字节。用户已提供草稿时，按真实原话、附件、身份和来源指纹核验；更新机器来源需要原 request 绑定、用户明确指向或合法设计修订。已签蓝图的验收或契约变更由原 request 的专项 review 对照原话和已核更正，记录丢失或削弱的条目。通过后按当前版本重签。

用户在原请求指明外部单据时，`--prepare-source --session-ref <原生用户引用> --design-intent <JSON>` 在首次判档前准备和验证本单物化原件，供微型、短设计及完整设计共同消费。`--external-source` 如使用，须与已核用户指认吻合。以返回的工程 `source_refs` 和 `material_sources` 核项目内出处，再在原生对话公开七项并继续同一原请求。供 Story 单独查阅的 `publication_sources` 保留实际取材依据及角色，不加入工程 current_scope_items 或盲预期；仅其变化时保留仍有效的工程受理来源。实际规模和来源核定后前门消费适用 Story 规则，微型只须真实改动依据即可成文。已启用项目规则的普通本地请求也准备本单决定。联络平台与明确授权的归档由请求专用时点处理。[入口和宿主边界](../operations/component-design-host-adaptation.md#7-story-类扩展的职责映射)

可选 `--target <已知项目文件>`、`--requirement-source <已有项目内权威需求文件>` 均可重复；`--report-dir <宿主内相对目录>` 选择原独立报告目录。已有来源必须与原用户引用或已读调研关联；不提供需求文件时由 writer 保存必要原文底稿。JSON 在通过或具体失败时可返回 `request_file`、`source_refs` 与 `origin_gap`，作者沿真实结果补缺口；成功小型设计的 `design_scope` 为 `small-request-design`，另有 `summary`、`content_impact`，不是完整 admitted 或产品完成。

后续只读重验复用返回的项目相对 request 路径，不重新准备来源：

```powershell
npm run check:component-blueprint -- --project-root <host> --blueprint <blueprint-id> --request-file <返回的request_file> --json
```

该路径默认不改 canonical/request/source；缺稳定材料或新增更正尚未准备时保留 `origin_gap`，不自动改写。合法修订 canonical 后，原只读调用会拒绝旧 revision/摘要；需要在本请求原设计授权内重绑时，显式复用原请求准备：

```powershell
npm run check:component-blueprint -- --project-root <host> --blueprint <blueprint-id> --request-file <原request_file> --prepare-source --json
```

只有本请求的当前来源和修订内容检查通过才发布新绑定；失败保留原 bytes/绑定，作者在命令之前已写的合法业务内容不会被推倒。首次失败输出里的路径只是诊断位置，不代表 request/source 已提交，修复缺口后沿同一原请求重跑。`--request-file` 配合 `--ref <真实引用JSON>` 也使用同一上下文核当前身份。小型即使显式 `--write-review`，结果也是 `review_document.status=not_applicable`，不落独立评审 Markdown；正常摘要在原输出读取。完整 CU reader 仍要求完整准入。

四样内容的现有 typed 落点如下，根 `contracts` 仍为业务契约数组，不能改成施工对象：

| 业务内容 | 当前承载 |
|---|---|
| 改动点、目标与范围来源 | `discovery.inputs.current_scope_items`、`requirement_traceability` 与相关 development node 的 `current_state/target_state` |
| 可检验验收 | 该 node 的 `acceptance.criteria`，保留稳定 ID、操作/步骤、预期及原 `ut_layer`/focus |
| 当前已知文件 | 同一 node 的 `contracts.files` |
| 必要局部选择 | 可选 `decisions_and_gaps.decisions`；真实 `design_choice` 保留 alternatives、取舍与模块内 impact，无则省略 |

随包 [compact-blueprint.yaml](../../harness/schemas/examples/compact-blueprint.yaml) 和 [compact-blueprint.source.txt](../../harness/schemas/examples/compact-blueprint.source.txt) 是**形状示例，不是本任务授权或可直贴的 admitted 模板**。实际任务复用其 typed 表达，来源/provenance/traceability 必须对应本次返回的真实来源；不能把示例原话、hash 或 framework 示例路径当成本请求原件。原样演示示例也须保留其源文件原相对位置并具备真实用户核源上下文，无上下文默认完整校验仍拒绝短内容。

无 CU request 由同一蓝图 reader/typed 合并/SpecLoader 读取当前路径、身份和相关验收，原 request 绑定当前 revision/摘要及具体验收 ID；review 得到目标、短设计、最终 diff 与已验结果，UT 逐条引用相应预期。来源路径存在不代表验收语义正确，characterization 不计需求验收；蓝图相关修订只使受影响绑定/断言失效，不以旧报告自动通过。保留原基线、用户覆盖和有效证据，不生成假 Feature、CU、design_refs 或独立验收账本。

完整设计的作者在已有临时交回里给出同形施工映射候选，canonical CU 身份由接受后填齐；原 writer 以当前设计 owner/写界校验并发布唯一 `contracts.change_unit`。已明确映射只做确定复制，不开转录 plan；真实缺设计/测试归属才回原责任方。源码/测试结果不在映射候选中产出，失败不半写，读状态不物化。

## 来源与责任

CU 输入仅读取当前 canonical CU 的 `design_refs` 选中目标；小型 request 按原请求绑定的当前蓝图与验收读取同一 typed 内容，不伪造 design_refs。目标可携带明确的 `acceptance`、`contracts`、`use_cases` 机器内容；这些内容沿现有类型和 checker 校验，承载目标的 provenance 必须为 authoritative。缺字段、含混文字、纯 decisions/verification_refs 都不能成为默认值或占位产物。蓝图 checker 在 `--write-review --json` 同轮复用原消费者的逐条自身内容/形状规则，以 WARN 给出 canonical 路径及缺键；作者按[写作交付指引](../../skills/reference/app-component-blueprint-workflow.md#5-写作检查与本地交付)回原承载修正，不加别名或自动改数据。该接点不依赖 CU/Feature、不做整图合并/授权判断，不要求补齐空集合或派生身份；state_management 保持原形状和缺失/null 语义，不新增 data/holder 必填。原拆 CU/readiness/阶段内容、跨条目及映射检查仍按原 id/级别执行。

- 蓝图负责共同决策、部件边界、外部契约；新事实改变这些内容时回 component-design 或外部 owner。
- 术语在使用处引用配置词条，实际消歧在 component-design 用 `terminology_mapping` 决定保存原词、获准模块、置信度、易混项、确认方式及来源。CU-bound spec 从同一结果投影。已有页面或入口按真实标题、路由或前序原需求消歧，结论写在实际采用处。
- 模块范围归蓝图：可修改模块集合只由 CU `touches` 解析到的 development 节点 `module` 派生；spec/plan 的 Scope 只投影，`contracts.modules` 越出即 `cu_scope_matches_blueprint` 失败，范围扩大回 component-design。
- 架构影响项归蓝图：每项一条 `architecture_impact` 决策（`add_module` / `retire_module` / `move_module` / `responsibility_rewrite` / `dependency_edge` / `dsl_other`）；`dependency_edge` 施工前须已裁决且当前 DSL 已达目标许可（项目未启用架构约束时没有规则可改，不成立），模块增删迁与职责改写由 closure 归位到 catalog，`dsl_other` 只登记。plan 只投影决策 id，不判定、不写 DSL。
- component-design 在设计期给可引用目标写入 acceptance/contracts/use_cases：ID、优先级、步骤、预期、分层/focus、精确写集、类型/签名、生命周期和用例分支均来自已消费事实与权威裁决。spec/plan 优先直接消费已有投影，只补真正缺失的内容；不手写重做另一套验收、契约或用例。
- spec 补缺行为/验收与真实 UI 流程，原设计作者同次明确映射文件归属，原 writer 在 CU 接受后复用/确定生成唯一 Feature contracts.change_unit；plan 只补真实未决映射或施工决定并交付适用的设计用例。验收 ID 在 canonical CU predicate 的 verification_refs 明确引用（如 acceptance:AC-1）；引用仅建立映射。touches 不扩大 contracts.files，目录表/来源也不授写权限，不猜事务/DTO。

feature/source 由派生补写，schema_version 不自动补；最终 use-cases 产物必须有版本，合法分散片段可由其中一个提供，不逐片段强制。蓝图至少一个可消费 use_cases map 片段有非空用例条目数组，而所有片段（包括根 blueprint 直接目标上的片段）均未按原消费者有无判定提供 schema_version 时，只报一条 WARN，定位首个含用例片段并说明整图扫描边界；无用例内容或任一片段供版本（含仅版本片段）不报。不新增版本值/类型检查、不实现合并器；具体 CU 选择、版本冲突仍由原消费链判断，零 WARN 不代表每个 CU 均可派生，不改变 admission/readiness 或原消费级别。[artifact schema](../../specs/artifact-schemas/use-cases.schema.yaml) 只描述兼容身份/形状，完整用例按适用 profile 已发布的[业务 UT 用例模板](../../profiles/hmos-app/skills/business-ut/templates/use-cases-schema.md)及原消费规则填写，指引不写死版本值。

## 设计期挂载与共同继承

`design_refs` 只保存 CU 作者明确选择承担交付责任的目标，包括本单元要落实的节点、流程、验收承载与业务决定；所有 touches 的目标也须在其中。机器按需派生完整依赖闭包，用来解析来源及检查未决事项，不把任何派生地址写回 `design_refs`。依赖节点后来新增 `acceptance`、`contracts` 或 `use_cases`，不会因此变成本 CU 的交付或负责人声明。需要交付该内容时，设计作者显式引用原目标，仍整体继承，不按 touches 或验收编号筛掉其中的条目。

设计准备同时检查整批活动 CU 的认领是否覆盖组装所需的设计义务。判据与 P3 共用：变更节点、变更 runtime flow、关系、契约、需交付的决定，以及当前需求的承载，至少有一个显式责任单元；关系端点的引用不能代替关系本身。未变且未被选择的依赖仍是事实，`not_applicable` 且无人认领的决定仍按事实处理。缺失认领用既有 `change_unit_design_closure_incomplete` 在接受、内容修订及 readiness 返回，既有设计修复也在发布前检查同一候选集合；不另存归属表，不代作者补写引用。每个实际 owner 仍须有对应的 Feature design mapping 与证明。

存量 CU 已经声明的目标保持原语义。若旧闭包补全导致归属冲突，交原设计 owner 经现有 CU 内容修订入口改正选择及必要的承载内容，再由原范围修订/接续机制处理受影响产物；不在恢复时静默删引用、裁剪 required 义务或重写历史证据。

acceptance 挂 scenarios/logical 等设计目标；contracts 挂 development 节点和 runtime flow；use_cases 挂 runtime flow。目标 provenance 保留已有 authoritative 要求。引用目标后内容整体参与该 CU 合并：数组沿 `[module,file,holder,id??name??class??data]` 行身份去重、同身份不同内容报 authority_content_conflict；对象只在内容完全相同时接受，不逐键拼接。

CU-A 引 S+A、CU-B 引 S+B：共享 S 只放双方共同验收/写集/用例，A/B 专属 AC/BD/NFR、files、用例放独占目标。module_dependencies/navigation/resource_keys/acceptance.flows 等对象集中在一个承载目标，不拆开等自动拼接。整个 change_unit 不存入蓝图，也不从共享目标复制为第二真源；原设计请求的临时交回材料可带同形映射候选，CU 接受后由原 writer 校验并发布到唯一 Feature contracts.yaml。未知谓词、过期身份、引用不唯一或越权文件仍由原施工门拒绝，真实未决项才交 plan。合法先后写同文件不新增门禁，不能按 predicate 隐藏误继承的 AC/文件，也不因 CU 修订/替代复制稳定设计节点。

普通 AC/BD 的机器行身份只含 id，故单次 CU 投影内唯一；投影合并/冲突规则不变。人读展示身份为“来源目标 + 条目编号”，不同目标各自 AC-1 都保留，不按裸编号全蓝图去重，不新增唯一门禁。contracts.data_models.fields.description/source_ref 为可选说明/来源，现有加载和投影透传，schema 不变。目录来自 modules[].package_path/layer、依赖来自 contracts 根级 module_dependencies、写集仅 files。

P0 外部 UI 验收沿已核界面与导航依据写 checkpoint 和逐字需求引用。已核检查点能唯一组成屏链时，由原投影补齐未声明的 flows。缺依据的检查点交原验收责任方补充，已有语义变动沿既有权威修订。应用内集成测试使用 unit，以独立 ID 保留实际写入、读回等义务。蓝图写预期结果、真实产品触发与可观察通道；具体测试入口、数据前置和断言强度交既有 CU 和独立验收。详见[蓝图工作流](../../skills/reference/app-component-blueprint-workflow.md#2-写入同一蓝图)。

## 存储内容约定

根 `contracts[].table_schema` 同时承载现有单表 `{table, columns}` 和库级 `{database?, version?, security_level?, encrypt?, tables:[{name, primary_key?, columns, constraints?, upgrade?, source_ref?}]}`。库名、版本、安全级别和加密位于该既有子树；不另建数据库配置字段/schema。列保留 `name/type/description/from/encoding/default/constraints/source_ref` 等已写内容；`description` 说明语义、单位与约束，主键、表约束、升级与来源分别表达，不从类型推断索引/事务或安全结论。data_domains.security 解释敏感处理与生命周期，精确阈值仍在 acceptance。

其它结构位置声明 `table_schema` 时，既有展示诊断以 WARN 指出实际路径与已发布的根 `contracts[].table_schema` 约定，由作者修正承载；不自动搬数据、不兼容节点挂载或猜别名、不扩 schema、不影响 admission/readiness。合法根级双形状不报错位，未声明不告缺失，说明/引用/代码字符串中的同名词不算声明；其它独立 BLOCKER 保持原判定。

renderer 展示库级信息和每张表，旧单表仍可读；未知标量业务键一层保留，深层未展开如实说明，不把没有顶层 columns 的库级设计误判成缺失。只省真实整空列，不能减少宿主列或修改 YAML 适配 renderer；来源仍不授予写权限。

## 完整调用设计与派生时序

flow 承载的 `contracts.state_management[].ordered_steps`（现有 string[]）是调用设计主责位置：逐条明确 caller/callee/操作、参数/结果、等待/回调、条件、失败与完成返回。typed components/interfaces/data_models、根 operation/DTO/errors/idempotency/table_schema、flow 的发布/消费者/恢复及 use_cases 提供同源细节；保留 flow.ordered_steps 时同次同步。页面→业务对象→Repository→实际 helper/数据库、结果返回与完成/导航/消费者均须依真实设计，不从 user_sequence、expected_port_calls、类名或目录推断调用者。

选图遵循 [P1 工作流](../../skills/reference/app-component-blueprint-workflow.md#完整调用设计与时序图)。三方及以上或要说明失败责任时用时序图，两方简单交互由运行章短表讲清。调用返回、结果呈现和后续用户动作分别写清。

直线旅程用步骤列表；真实分支和回头路使用流程图。多个角色的责任需要分辨时可提供用例图。总览和局部图统一业务名称，每条分支走到终态或接回主线。

每张现有图按 `source_view_id` 出现在正文一次，未知视图在总览说明，无法绘制的图原位保留图源。

## 完整交接的只读前置检查

deriveDesignPreparationReadiness 保留原指针调和/人读文档物化副作用，并复用原 writer 准备当前缺失或等价的确定设计投影/Feature 映射；不覆盖冲突或借物化猜测试归属。随后对全部未退役（含已完成）且原 constructable CU 调用 deriveBlueprintSkillInput 的**默认只读模式**。纯 status 和 authorityGap 只读计算，不物化。acceptance/contracts/use_cases 分别检查 canonical 内容，另一类 absent 不漏坏用例；Feature 的 use-cases.yaml 不反向参与设计投影。阶段用例未对齐当前设计时，由既有定义缺口和 plan 对齐门安排 plan 重建，不判成蓝图冲突。absent 交回原 spec/plan 补设计责任且不加门禁；canonical 内容 invalid 复用现有原因使 perUnit blocked/not-ready。

交接从当前蓝图和 canonical CU 现算验收、契约及用例。候选独有的最小映射随 CU 同次接受与修订；若当前设计能还原该关系，直接读取设计。蓝图指针升版保留同一单元的真实关系。失败时保留原 CU 字节并报告具体缺口。

`validateChangeUnitFeatureProjection` 的 designOnly 不调用依赖未来 plan.design_ref_mappings 的 componentProjectionErrors：有组件索引和合法 typed UI 设计、无 change_unit 是合法设计输入。plan 及后续组件映射检查保持完整，组件选型设计原检查不变，不新增设计期替代门。

[人读样例](../operations/samples/blueprint-review-projection.valid.md)由 canonical 蓝图和已绑定正式 CU 生成。八章正文说明方案、调用、责任、取舍、施工与验收。字段、签名、步骤和施工映射沿链接打开原始 YAML。

所有单元格共用 string/number/bool/list 保真规则，false/0 非空，显式空对象/数组显示“无”，仅来源键的对象才称“仅来源信息”；陌生业务键只一层键值，机制元数据按所在结构排除，来源/验证引用保留。直接数组和业务对象的数组值支持一层扁平记录：业务键值为字符串、数字、布尔值或 null 时，按原顺序逐项显示“键：值”，记录间清楚分隔；仅深层对象/数组成员保留占位，同数组其它扁平成员不丢，不递归展开或特判 errors 别名。标量数组、显式空字符串、null、空集合及原 Markdown 转义/链接保护保持。有值不假报未记录，深层声明暂未展开如实说明；不产空表/整空列，每节一行集中真实缺项，明确未知/不适用与缺失分开。缺项汇总只处理 renderer 显式标记，不改作者标题/正文。框架枚举只在对应字段中文化，未知值/自由业务状态/API 原样；布尔含义列显示是/否，不改正文 true/false。

结构图只取显式模块依赖、关系和存储键引用。作者图进入对应视图正文，`label` 说明看点，坏图原位说明并保留可读图源。

同源 DTO/模型须核字段、语义、约束及来源后复用，required 与 nullable 独立、差异保留；同名不能判等。UI 主责表、相同恢复、验收全文和 files 仅主责处完整展示，其余链接，仍保留每 CU 精确范围、多源逐项关联和稳定锚点；不得全局删同值列或用 touches 代 files。指定说明列仅至少三行全同才可提表前。隔离材料 A 保留宿主 canonical/CU/图片原样，验证展示；B 明确另存补调用步骤/派生图的设计变体验证生成与质询，不把 B 新事实混入 A 或承诺原样无图数据凭空四图。宿主定向补时序、复检文档/readiness即可，保留其它有效设计。

设计深度沿 [P1 既有写作/质询问题](../../skills/reference/app-component-blueprint-workflow.md#2-写入同一蓝图) 补术语含义、表级存储/安全/升级、真实失败与用户中断、错误/幂等及质量结论，App 根问题及独立质询的回答用中文，不新增字段/机器阻断、不削弱原检查。示例或当前材料重渲染只证明忠实展示；缺失设计不会被 renderer 补成事实，当前时序效果仍须用户在原宿主定向补设计后实读。

## 读者说明与施工摘要边界

作者从同版蓝图和有效 CU 用 `--write-review --json` 生成评审稿并打开成品。质询前可渲染草稿，机器检查与文档状态分别报告。正文外的明细用相对路径打开原始 YAML，链接标签带稳定 ID，精确定位附一基行号。

首次独立读者先从原需求、参考图和真实裁决确定可观察结果。来源中同名异物或异名同物时，写明各处指代、可见标题、不同读法下的结果与选择依据。再用这些预期对照八章正文，按需查设计明细和宿主原件。

1. 能否向首次接触需求的人讲清方案和用户结果？
2. 关键取舍、理由和已有被否方案是什么？
3. 调用从哪里开始、怎样返回、每个环节由谁负责？
4. 存储、安全和账号隔离如何实现？
5. 成功、失败、中断分别到哪里，用户如何继续？
6. 当前正式 CU 如何分工，依赖和安全中间态是什么？
7. 代码落在哪些模块、文件组和类，各自有什么用途？
8. 如何验收，每个结果归属哪个目标和编号？

返修先定向核源，再读受影响的最新正文、图和关联消费者，复核原意见、直接影响和跨视图一致性。预览不可用时核图源，单独说明未核验的视觉项。删除、替换或收窄需求明示的数据交接、跳转或清栈行为须对照原句及有效授权，授权不足时列受控未决。真实缺口沿既有独立答卷交回。

只改图的 `label` 时刷新文档，原始字节 SHA 仍按文件计算。施工中立摘要只忽略整蓝图引用中图的该展示字段。流程、契约、验收和图内容改变仍沿原权威修订。

## 施工映射

`contracts.files` 仍为唯一施工写集，模型、接口、文件与运行设计继续来自蓝图。**Feature contracts.yaml 的 contracts.change_unit 是唯一施工映射**：原设计作者在同次临时交回里明确 predicate/provide/design ref 的真实 implementation/test/verification refs；CU 接受后由原 canonical resolver 填精确 change_unit_ref，原投影/物化 writer 校验整份候选再发布。先复用当前合法映射，其次确定复制已明确引用与已有选型投影；只有真实未决项才安排 plan，不复制定义或凭 touches/文件名/AC ID 猜测试落点。已有合法 Feature 映射可复用；存量蓝图的旧 change_unit 不继承为新 CU 权威，也不路由 B1 修改蓝图。

### CU 候选中的 construction_mapping

新 CU 的既有 `--accept-candidates` 数组可使用 `[{providerId, artifact, construction_mapping}]`。`construction_mapping` 与 `artifact` 同级，是原 `contracts.change_unit` 去掉 `change_unit_ref` 的同形临时候选，不是 canonical CU 内的新设计字段，也不写回蓝图：

| 数组 | 原字段与真实来源 |
|---|---|
| `predicate_mappings` | `predicate_id`、`implementation_refs`、`test_refs`；由同次设计作者明确实现/测试归属 |
| `provide_mappings` | `provide_id`、`implementation_refs`、`test_refs`；引用原 CU 提供项与真实/合法 planned 文件 |
| `design_ref_mappings` | `design_ref`、`implementation_refs`、`verification_refs`；设计引用对应当前蓝图，已有确定组件选型可复用 |

从原设计请求的获准临时输出写入既有候选位置，然后调用原 consumer：

```powershell
npm run check:change-unit -- --project-root <host> --blueprint <blueprint-id> --accept-candidates "<features_dir>/<blueprint-id>/blueprint/change-unit-candidates.json" --json
```

consumer 接受 CU 后取得真实 canonical ref，交原 `materializeBlueprintSkillInputs` writer 校验完整 bundle 并发布该 Feature 的唯一 `contracts.yaml`/适用派生输入；未显式携带 `construction_mapping` 时，也只在已有唯一且完整、可校验的设计映射能确定生成时沿同 writer 物化，不能猜缺失的测试归属；任一条来源、映射或写入失败回滚该批，保留原文件与具体缺口。候选消费成功沿既有清理规则删除，readiness/范围/出生/完成读同一当前映射，不制造 plan PASS 或额外转录模型调用。当前合法 canonical 映射与唯一明确设计映射优先复用；测试归属未定仍交原责任方，不从 touches、AC 或同名文件猜路径。已有 CU 不用重复 accept 覆盖；缺映射时由原 design-repair 作者在既有 `change-unit-candidates.json` 同次附该 CU 当前内容与 `construction_mapping`，沿原独立只读核对、consumer/materialize writer 的身份与整份校验补齐。CU 业务内容未变时只补 Feature 映射、不升 CU revision；非本请求 CU、冲突或失败不覆盖，作者不得绕写 child 产物，蓝图不另存映射。

flow 目标中的 `contracts.state_management` 缺少 `design_ref` 时绑定该已选中 flow，其生命周期字段仍须完整，不能仅靠有 ref 通过检查。映射候选只暂存在原设计交回，接受后的唯一正式映射仍经完整文件/符号/测试及来源检查；真正需要 plan 的工作结束时也沿同一检查。

需要用例时，`use_cases` 使用既有 UseCasesSpec；linked_flow/linked_branch 和 use-case schema 共用现有校验。**当前 CU 合法投影带用例时，原 writer 须发布适用的 use-cases.yaml 供 UT 真消费**；原文件与合法映射等价时直接复用，不能为此补假 plan。确需 plan 解决未决内容时，从规范化投影起步只作不冲突补充，原 required_outputs 仍同时看投影和文件，不能因尚无文件省略真实义务。无投影、无原文件时不为此修复造空文件，其它条件式义务照常派生。分支新写 expected_port_calls，旧 expected_boundary_calls 由共同纯归一化入口兼容，两键冲突如实诊断。合法空 boundaries/performance 不要求凑条目。

## 显式投影导出入口

在宿主的 framework/harness 目录执行：

```powershell
npx ts-node scripts/check-change-unit.ts --project-root <宿主根> --blueprint <蓝图ID> --readiness --json
```

也可显式指定 `--project-root` 和 `--framework-root`。入口先解析并校验完整 bundle、来源和所有目标文件，再沿已有 artifact resolver 物化 acceptance/contracts 及必要 use-cases。已有内容冲突时停止，不能覆盖人工决策；已有等价结果不重复写入。不会生成 spec.md、plan.md、summary、receipt 或批准记录。

该入口保留当前投影的显式导出用途，正常交接不用它。派生文件使用已有 source 标识 provider 与 canonical CU/蓝图字节身份；spec 可据真实 UI 补未声明键，原 writer 可复用/确定生成映射，plan 只补未决项，同一权威对齐规则保护已有内容、写集与来源，不删戳、不改称手写绕过。**刷新仅在能证明设计/CU 契约内容不变、只有来源身份升版时更新来源/引用身份，业务与阶段补充字节不变**；内容真变或等价不能证明则复核依赖后保留该 Feature 全部旧文件，返回空写集，不覆盖、不合并。带戳但指向别的身份或部分文件带戳也不能刷新 Feature，canonical 合法身份照升；旧 acceptance 由 spec 重建，旧 contracts/use-cases 由 plan 重建，不拖回其它 CU。真正无效的 canonical 仍归设计 owner，实际 I/O/CAS 失败仍回滚。

当前等价证明复用已有冻结 Feature contracts 的真实 CU 映射绑定，中立摘要展开 CU 及完整设计目标。仅 acceptance 子集相等不足以证明 CU/完整设计未变；未冻结或冻结后阶段文件已改，不能自动刷新 Feature 身份，但不阻挡 canonical 指针升版。蓝图/CU 从未发布，不维持未发布旧冻结格式的专用兼容；当前 spec/plan 正常产物仍可带 derive 来源戳。

## 未完成 CU 内容修订

尚未接受的候选先在草稿补齐，consumer 在接受前复用既有 runtime 角色判定，任一失败整批不写；普通重复接受仍拒绝覆盖。已接受且尚未退役的同一未完成交付，**仅无运行或运行已停住**时，可通过 consumer 内容修订入口提交旧精确 ChangeUnitRef 与新候选，保留 component/blueprint/CU ID、Feature identity 和目录，由框架 revision +1；无变化不增版，running 或锁竞争返回 busy。

设计准备的接点为 change-unit-design-preparation.ts 的 `reviseChangeUnitContent(projectRoot, blueprintId, [{ expectedRef, candidate }])`；expectedRef 来自 canonical resolver，候选使用原 ChangeUnitCandidate 格式，revision 由框架计算。结果分别列 revised、unchanged、busy 与 reviewDocument，不把文档刷新故障改成修订失败。

当前没有 CU 内容修订 CLI；`--accept-candidates` 只接受新候选，不能用它覆盖已有 CU。需要调用上述既有 API 时，可从已安装依赖的 `framework/harness` 用 ts-node 运行表达式。先完成必要的蓝图指针调和，再取当前 CU 快照及精确 ref 到**临时候选** `<features_dir>/<blueprint_id>/blueprint/change-unit-revisions.json`，由既有 resolver 定位蓝图目录，不放工作区根或宿主根级 scratch。例如下面的 PowerShell 用法（所有占位符由当前项目替换，providerId 使用原 provenance 中已登记的 provider）：

```powershell
cd framework/harness
npx ts-node --eval @'
const fs = require('fs');
const path = require('path');
const { componentBlueprintPath } = require('./scripts/utils/component-blueprint-path');
const p = require('./scripts/utils/change-unit-path');
const loaded = p.loadCanonicalChangeUnit('<宿主绝对路径>', '<blueprint-id>', '<cu-id>');
const candidateFile = path.join(path.dirname(componentBlueprintPath('<宿主绝对路径>', '<blueprint-id>')), 'change-unit-revisions.json');
const revisions = [{
  expectedRef: p.createChangeUnitRef(loaded),
  candidate: { providerId: '<原provider-id>', artifact: p.asChangeUnitArtifact(loaded.changeUnit) }
}];
fs.writeFileSync(candidateFile, JSON.stringify(revisions, null, 2) + '\n', 'utf8');
'@
```

只编辑临时候选中的 `candidate.artifact` 获准文字，保留快照的 expectedRef，不手改 revision/身份、提供项 ID、依赖或写集；其余内容仍经原校验。提交同一候选：

```powershell
npx ts-node --eval @'
const fs = require('fs');
const path = require('path');
const { componentBlueprintPath } = require('./scripts/utils/component-blueprint-path');
const api = require('./scripts/utils/change-unit-design-preparation');
const candidateFile = path.join(path.dirname(componentBlueprintPath('<宿主绝对路径>', '<blueprint-id>')), 'change-unit-revisions.json');
const revisions = JSON.parse(fs.readFileSync(candidateFile, 'utf8'));
const result = api.reviseChangeUnitContent('<宿主绝对路径>', '<blueprint-id>', revisions);
console.log(JSON.stringify(result, null, 2));
if (!result.busy) {
  try { fs.unlinkSync(candidateFile); }
  catch (error) { console.warn('修订已完成，临时候选清理失败，请清理该文件，不要重复提交：', candidateFile, error); }
}
'@
```

这是既有 consumer API 的调用示例，不新增命令或交接脚本。本批 `revised/unchanged` 完成后示例即删除候选，文档物化失败不阻止清理；busy、拒绝或异常时保留，清理失败只提示。旧 ref 竞争应重新读取并复核候选，busy 等原运行/锁结束后再提交；修订后沿已有 readiness/文档物化读成品。普通润色也遵守下述未完成资格，不能为改说明修订已完成或退役 CU。

资格依历史完成事实、run 和 Feature completion 原件判断；曾完成后变 INCOMPLETE、成功终局缺投影、broken/corrupt 记录不能当从未完成。完成后只补原义务走既有同 Feature successor；新增交付、拆分/合并/迁移使用新 CU，精确退役前身保持原字节。修订复用 schema/provenance/设计/角色/依赖校验、精确旧 ref、锁与原子事务，旧 ref 竞争或任一失败不写。提供承诺改变时同批对齐消费者或显式改 provide_id，旧 VALID 不证明新提供项。

内容修订不自动启动施工或刷新旧业务产物。旧映射按 CU revision/hash 形成既有 binding 缺口（无合同载体时 cu:feature-binding、owner_phase=plan），停住 run 沿原恢复/successor 接回 plan 更新映射/范围；保留出生 manifest、历史、有效证据和累计预算，不手填 scope_revised，不热修运行中 CU。真实内容变化不套用仅身份刷新捷径。

## 阶段消费

spec/plan 的 contract 为 1.1。显式 P1 调用上下文和 P2 scope 使用 typed 内容，`required_outputs` 决定是否检查叙述格式。必须产出的机器契约、facts 和实际视觉义务继续检查。新请求使用 obligation-driven 1.2，旧 workflow 仅按原出生协议读取；小型 request 的 typed 输入与 CU 分支共享解析，不反向构造阶段链。

执行本次 spec/plan 时，本阶段的正式产物属于获准输出，由当前 P1 解析重新绑定；外部蓝图、设计来源和下游只读契约不因此失去约束。完整交付中验证出的新设计内容通过既有 `scope_revision_input` 提议交由 P2 重签，普通作者不得删除或降级已冻结 required 义务；真实用户明确减少流程/验证范围时，由原范围修订核原文及请求关联，只调整对应未执行工作，保留历史 FAIL 和既有 CU；目标/验收实质变化仍走原修正入口。设计专项不提交施工后继。

源码、完整真实内容夹具和机械测试不能替代真实业务宿主验收；P7 汇总宿主结果。
