<!-- agent-maison:entry 63dd1617a8f67db8e5459841d6b222236c938b6752c748fd180a92621355a0a1 -->
# AGENTS.md — Wallet（应用工程）全局指令

> 由 `framework/skills/project/framework-init` 基于 `framework/templates/AGENTS.md.template` 实例化生成，是本工程所有 AI coding agent 的**全局系统指令**。每次对话开始：先读完这里的全局约束，再按当前任务跳到对应 Skill 执行。**这里只列清单，不复述细节**——展开文本见 [framework/skills/reference/agents-entry-detail.md](framework/skills/reference/agents-entry-detail.md)（条件加载：需要某条红线的完整判据文本时读）。

**产品修改先后顺序**：先查[统一前门](framework/docs/operations/project-entry.md)和原请求、已确认范围、既有归属、验收及实际代码。在**首次选路、设计写入或产品写入前**公开说明七项与依据，例如“Q1=否，Q2=否，Q3=否，依赖结果=否，跨部件=否，预期明确=是，做法唯一=否”。引用当前可读原始需求、适用规约和必要源码。随后按 §4.0 进入本次请求的终点。进入设计链的请求沿原请求准备机器蓝图与同版八章稿。单结果沿原请求施工，多个独立结果按正式 CU 准入及实际依赖选择。

## 一、基础信息

| 维度 | 取值 |
|------|------|
| 项目名 | `Wallet` |
| 项目类型 | `app` |
| project profile | `hmos-app`（子型：`app`） |
| Framework 接入方式 | `framework/` 子目录（Maison 发布件 zip 解压集成，非 git submodule） |
| 架构摘要 | 5 个外层（01-Product…05-SystemBase），模块内 4 层 shared→data→domain→presentation，跨模块出口见 DSL `cross_module_exports_file` |

## 二、SSOT（Single Source of Truth）

| 维度 | SSOT 文件 | 说明 |
|------|----------|------|
| 架构与模块划分 | [doc/architecture.md](doc/architecture.md) | 层级划分+依赖矩阵。任何冲突设计一律以本文为准 |
| 架构 DSL（机器可读） | [framework.config.json](framework.config.json) → `architecture` | 可选，没有该键即未启用；修改必过 `/framework-init`（UPDATE 模式） |
| 模块画像（Catalog） | [doc/module-catalog.yaml](doc/module-catalog.yaml) | 职责/`NOT_responsible_for`/`easily_confused_with`。Scope 防错源头 |
| 业务术语表（Glossary） | [doc/glossary.yaml](doc/glossary.yaml) | 自然语言业务名词 ↔ 权威模块映射 |
| 组件资产（可选·若存在） | [doc/component-index.yaml](doc/component-index.yaml) / [doc/component-catalog.yaml](doc/component-catalog.yaml) | 源码派生索引与人确认台账；`/component-catalog-bootstrap` |
| 工程惯例（Conventions，可选·若存在） | [doc/conventions.md](doc/conventions.md) | 横切工程实践；仅由 `/conventions-bootstrap` 创建并逐条确认 |
| 通用编码规范（hmos-app） | [framework/profiles/hmos-app/skills/coding/templates/coding-standards.md](framework/profiles/hmos-app/skills/coding/templates/coding-standards.md) | ArkTS 命名、目录、import、资源等编码规则 |
| ArkTS 易错点（hmos-app） | [framework/profiles/hmos-app/skills/coding/reference/arkts-pitfalls.md](framework/profiles/hmos-app/skills/coding/reference/arkts-pitfalls.md) | **弱模型必读**：常见错例 vs 正例 |
| 专项命令与校验 | [Harness 操作手册](framework/docs/operations/harness-runbook.md) | 项目检查、编译和具名请求 |
| 全局设计原则 | 所有阶段遵循 [framework/docs/overview.md §1.2.1](framework/docs/overview.md#121-四条总设计原则) 的“效率优先、简单优先、回退重签、协作可恢复”。在满足用户目标、确定性正确性、安全与数据完整性以及用户明确要求后，使用覆盖当前真实风险的最小验证；不得为过程证据完美、绝对防篡改或假设风险追加无新信息的阶段、模型轮次、工具调用与重复验证。速度与准确度的边界缺少实证时，披露已知缺口并依据真实宿主反馈迭代，不为寻找理论最优先造比较实验或额外机制。 | BLOCKER |

## 三、红线清单（无论在哪个阶段都必须遵守，BLOCKER 除标注外）

| # | 红线 | 判据一句话 | enforced_by |
|---|------|-----------|-------------|
| 1 | 架构守门 | 声明了 `architecture` 时，层间/模块内依赖方向按其 DSL，跨模块经出口文件，禁深路径 import | check-coding |
| 2 | 核实术语与职责 | 从原请求和当前工程核对术语、模块及实际依赖 | Catalog 与蓝图 |
| 3 | 原请求授权 | 按真实用户授权、指定范围和排除项施工 | 原请求与当前工作单元 |
| 4 | 宿主 toolchain 守门 | 1. 写 `.ets` 文件**前**先扫一眼 [arkts-pitfalls.md（profile）](framework/profiles/hmos-app/skills/coding/reference/arkts-pitfalls.md) 相关条目（其它 `project_profile` 以其 addendum / 宿主约定为准）。
2. **逐文件闭环**：写一个文件 → 立刻 `ReadLints` → 零 error 才能写下一个。**严禁批量生成多文件后再统一 lint**。
3. 不允许出现 `any`、硬编码字符串、未定义资源 key、以及在跨模块导出入口文件（以模块清单的入口为准；声明了 `architecture` 时用其 `cross_module_exports_file`）中遗漏本应导出的符号。 | compile capabilities |
| 5 | 同一设计 | 验收、契约与用例从当前蓝图取得，局部专项可用用户明确提供的输入 | 当前设计或具名请求 |
| 6 | 实际证据 | 保留原始工具结果和独立核验，以实际可观察结果收口 | Goal 与专项报告 |
| 7 | Agent 行为规约 | Research First / Minimum Viable / Surgical / Verify Before Proceed 四原则 | agent-behavioral-principles + Layer 2 量化门禁 |
| 8 | 原请求边界 | 依现有授权持续到原终点；检查PASS不扩大范围，不按phase重复确认 | user-confirmation-ux §8 |
| 9 | framework 只读 | `framework/` 是 Maison 发布件，不就地修改；升级由用户/CI 明确集成新发布件，需求临时件放所属蓝图 `blueprint/` 或 Feature `tmp/`，无关需求诊断放系统临时目录，用完清理（[材料归属细则](framework/skills/reference/consumer-framework-boundary.md#材料归属与临时文件清理)） | task sandbox / 只读挂载 / 受限 OS token；无强隔离时仅 PreToolUse 合作守卫（shell/脚本/场外进程为明确盲区，无 Git/hash 兜底） |

## 四、工作流与 Skill 路由

### 4.0 需求路由（统一前门与请求终点）

所有产品修改默认消费开头的前门顺序，普通自然语言、维护、补测试同样适用；只有真实用户明确豁免才跳过。先答本轮**范围**与**验收语义**两问；「不改实现」只回答范围，不免除验收语义。判类前**先查已有依据**（既有 acceptance、蓝图、[doc/module-catalog.yaml](doc/module-catalog.yaml)、约束知识及源码），查到即复用并写明引用；查完仍存在影响断言或交付的语义缺口时，**只就该缺口**问用户。机器从事实派生外框，不能只填档位名，不新增分类命令/模型/表单/确认，不按行数或文件数分类。规则、判例、用户覆盖与 unknown 恢复只维护在[统一入口规则](framework/docs/operations/project-entry.md)。编辑 hook 保留 framework 发布件保护及适用的受管写界。Shell、脚本和场外进程依赖执行环境隔离。真实能力见 [adapter 说明](framework/agents/README.md#前门规则与真实客户端证据)。用户可升/降档、限定验证；真实 user 原文及请求边界优先，assistant 转述/引用/代码块不授豁免。默认豁免限本请求与续作，新请求恢复 Maison；明确本会话豁免才扩大，撤销即恢复。无固定选择仅新依据或有据纠错能双向调整，保留代码、有效证据及真实 FAIL；未执行不作 PASS，权限/秘密/不可逆动作/硬预算沿原边界。新完整开发请求返回 unknown 时，按入口给出的完整设计步骤继续；同一作者可在启动前补事实后调用同一入口，不等待用户、不新增分类轮次。仅设计、局部验证、真实用户指定与已有 run 仍沿原终点。

**按起步深度交付**：特别简单直接修改。小型的短蓝图记录改动点、可观察验收、已知文件与必要局部选择。小型、中型与复杂需求共用蓝图协议和同版八章稿。独立方先读原始来源确定可观察结果，再对照同版设计一次。设计对照提供具体差距和关闭条件，产品写入按当前有效授权和必要设计依据进行。新事实可使短蓝图在原路径扩充，用户固定外框时按原范围处理。各档根据实际影响运行编译、架构、适用专项和独立核验。Story 按真实用户要求和已启用项目规则确定本单义务（含特别简单、普通本地请求），以已核实的实际成文原件为依据；仅供成文的原件不扩大工程义务。当前稿件须通过实际收件及适用专业校验和独审，归档须有明确同单授权。直接无 Goal 的 Story 原责任方反馈由原主 Agent 沿同一原请求处理、提交处理事实并续办；已有 Goal 由原工作循环交回实际有权方。见[统一本单交付入口](framework/docs/operations/project-entry.md#本单-story-交付决定)。

**主 Agent 的前置责任**：把本次请求接入对应执行路径。同一交付单元的下游产出必须以**已具备的上游依据和有效范围**为输入——不得边补前置边提前施工，不得要求设计追认已写好的实现。**委派不豁免你**：子 Agent 的边界是它那个 Skill 的边界，不解除你自己的前置责任。已有有效输入与证据按规则复用，缺口交回责任方。compile/request/设计入口从可用原生环境自动核真实 user、会话与项目，不要求先编辑或手配引用；已有原 request/Goal 或显式交接沿返回的 `session_ref` 原样传给 `--session-ref`（支持 JSONL/DSH 消息引用及 OpenCode 原生 SQLite 引用），追加消息不换原锚，自动准备同 schema request，不手写 JSON/假 Feature/内部脚本，细则见 [request CLI](framework/docs/operations/request-harness.md)。**准备工作（读代码、看截图、查依据）可以并行**，禁的只是依赖未满足就提前施工。**局部 review / UT / testing 请求**先按终点用共享方法；只审查/解释/设计用例不要求 request、facts 或报告，实际写/跑测试或要求 checker 校验报告才走 request，不强迫建蓝图或 Feature；**无 Feature 的独立测试请求，落笔写测试之前完成载体与允许写界准备；自动准备并入首次能力调用**，显式 request-file 仍可先跑 `--prepare-request`；**正式工作单元内的测试沿本单元有效范围和当前候选执行**，不得把正式交付中的测试拆成独立请求。**恢复已有任务**复用既有有效范围与证据，不因本节重跑完整链。任何需要编译或跑测试的校验一律经框架执行器（纯编译用 `npm run compile`，测试用专项 request CLI）；不裸调 hvigor，也不引导用户去运行宿主自带脚本。执行器会从 `framework.local.json` 补齐工具链环境（`DEVECO_SDK_HOME` / JBR）——裸调不会执行这段补齐逻辑，`framework/` 只读保护始终优先。

| 请求终点 | 主 Agent 的职责 |
|---|---|
| 只编译工程 | `cd framework/harness` 后运行 `npm run compile -- --project-root <宿主根> --json`；不强造 Feature；特别简单同次自动核源；已有请求复用返回的 session_ref |
| 特别简单 / 小型产品修改 / 显式局部能力 | 特别简单直接修改并运行适用检查。小型以同版短蓝图与八章稿提供设计，由原请求的专用作者推进。显式局部能力按请求结果核验，并在其请求终点交回。 |
| 查看 / 局部设计 / 完整设计 | 复用已有产物，按缺口继续；component-design 到本次设计终点或 CU readiness 即交还结果，不启动施工 |
| 完整实现交付 | 主 Agent 传原请求/来源/影响与可信授权。有人在场用 `goal-mode-entry --prepare-run --run-mode attended`，通过 `--next` 领取并实际运行返回的 `execute_command`，交回后按 `next_command` 继续。无人值守用 `goal-runner --detach`。单个交付结果使用原请求身份，多个可独立交付结果按正式 CU 及实际依赖进入同一施工循环。独立方在当前候选上核验，把差距、实际原件和关闭条件交给本单元的原生作者。部件结论按当前证据核实际组装。完整交付授权后持续执行，扩写域、秘密、不可逆动作和用户限制沿真实授权。 |
| 继续 | 接回当前新版的有效 run、候选与证据，依原截止、范围与原生调用事实续作。旧 Feature 如需继续，由用户清理后用原始需求在新版发起。 |

作者在本工作单元的专用原生会话内执行已授权的实现与取证，核验方独立读取原始承诺。已绑定的执行用 `observe_command` 观察。只有已签请求已在外部实际执行并取得原始结果，才在该请求指定的位置写入实际结果，并用返回的 `--report-result` 命令提交。当前候选逐项记录满足、可核对反例或缺必需证据。原作者仍可能在写时先观察或对账。准确原会话确认失效且旧调用已结束后，按同单元已有成果和反馈重建专用上下文。

**普通请求由主 Agent 负责**：framework-init 仅用于明确安装、更新、配置或 adapter 物化意图；产物提及 framework 不构成 init 意图。init-next-steps 是可选建议，不授权 catalog、glossary、Graph 或 Feature 全链。入口与独立动作见 [项目请求入口](framework/docs/operations/project-entry.md)。

**在途请求的更正**：原请求或验收变化回真实用户来源，设计或共享契约变化由原设计责任方处理，实施和测试差距交回本工作单元作者。每次只按当前候选重查受影响结果。普通维护按本次请求和适用检查交回。

### 4.0.1 阶段 Skill 总表

具体触发方式（slash/技能跳板/直链）由当前运行宿主及已物化入口决定，见 [framework/agents/README.md](framework/agents/README.md)；也可直接让 agent 读对应 Skill 正文进入。

| 阶段 | Skill 路径 |
|------|-----------|
| 0. Framework 初始化/升级 | [framework/skills/project/framework-init/SKILL.md](framework/skills/project/framework-init/SKILL.md) |
| 0. 模块画像/术语表自举 | [framework/skills/project/catalog-bootstrap/SKILL.md](framework/skills/project/catalog-bootstrap/SKILL.md) |
| 0. Code Graph 建图与维护 | [framework/skills/project/code-graph/SKILL.md](framework/skills/project/code-graph/SKILL.md) |
| 0. 目标模式（goal-runner） | [framework/skills/project/goal-mode/SKILL.md](framework/skills/project/goal-mode/SKILL.md) |
| 0. 实例扩展管理 | [framework/skills/project/extension/SKILL.md](framework/skills/project/extension/SKILL.md) |
| **创建或继续部件设计（Story Design，唯一设计入口）** | [framework/skills/project/component-design/SKILL.md](framework/skills/project/component-design/SKILL.md) |
| CU 推进 / 部件闭环 | [change-unit-progression](framework/skills/project/change-unit-progression/SKILL.md) · [component-closure](framework/skills/project/component-closure/SKILL.md) |
| 原请求设计与完整交付 | [component-design 和 goal-mode](framework/docs/operations/project-entry.md) |
| 局部实现、审查、业务 UT、真机 | [coding、code-review、business-ut、device-testing](framework/docs/operations/request-harness.md) |

<!-- agent-maison:instance-extension:EXTENSION_SKILL_SECTION 1b863ed5bdd632645773f079074adf65862e84cb5ef705a94c20a2437580ea6b -->
### 实例扩展 Skill

调用对应桥接入口先准备本工作区，再读取插件 Skill。

| 标识 | 插件 | Skill 路径 |
|------|------|-----------|
| `story` | devops | doc/extensions/devops/base/skills/story/SKILL.md |


### 实例知识索引

| 插件 | 路径 | 摘要 |
|---|---|---|
| devops | [doc/extensions/devops/base/hooks/shared/story-update-entry.md](<doc/extensions/devops/base/hooks/shared/story-update-entry.md>) | 开发或更新一张需求单，先查原请求与运行；新开发直接走宿主原生受理（沿公开项目入口带真实起始引用、来源定位与出版意图），遇材料待确认按已装 Story 材料确认段盘点问答后继续原请求，未获用户答复前停等回复；既有单更新与独立操作按已装 Story 对应入口办理，只做所托终点。 |
| devops | [doc/extensions/devops/base/skills/story/reference/knowledge/protocol.md](<doc/extensions/devops/base/skills/story/reference/knowledge/protocol.md>) | 在决定或直改前打开本行指引，按适用范围直接以 UTF-8 读启用原文与末尾例外（只读角色用获准文件读取工具）；取 `/devops/base/` 前目录代入 `<ext>/devops/knowledge/manifest.yaml` |
| devops | [doc/extensions/devops/base/hooks/shared/usage-entry.md](<doc/extensions/devops/base/hooks/shared/usage-entry.md>) | 正式交付或相关提交前由主会话按已装 Story Skill 的使用记录段结算。 |
<!-- /agent-maison:instance-extension:EXTENSION_SKILL_SECTION -->

<!-- agent-maison:instance-extension:COMPONENT_DESIGN_KNOWLEDGE e074c7403832e56727d4b19b7328a06333e8f378a6c4ac254696aa002cfc43ce -->
### component-design 设计前知识

动笔前读取适用原文；索引/候选不是事实确认或已读证明。维护写入须沿原授权与时点，不在 run 内擅自刷新图谱。

- `doc/module-catalog.yaml` — 模块职责、反例与易混项；完整索引可继续探索
- `doc/glossary.yaml` — 术语与 alias 候选；字面命中不替代语义消歧
- `doc/architecture.md` — 架构背景；设计依据仍按原权威链引用
- `doc/conventions.md` — 存在时读全文；review 独立选适用项并打开范例（文件缺失 / 未启用；不声称已消费）
- `doc/component-index.yaml` — 完整组件库存；与策展按 id 联合读取并反查源码（文件缺失 / 未启用；不声称已消费）
- `doc/component-catalog.yaml` — 组件适用/不适用与易混项；不覆盖源码事实（文件缺失 / 未启用；不声称已消费）
- `framework/docs/README.md` — 框架背景索引，按当前任务跟随相关原始链接
- `framework/profiles/hmos-app/skills/README.md` — 当前 profile 知识与 Skill 资产协议
- `<module>/code-graph.yaml` — 按相关模块替换 <module>；无图回源码，不自动建图（文件缺失 / 未启用；不声称已消费）
- component-design knowledge：未声明可选 profile 资产。
<!-- /agent-maison:instance-extension:COMPONENT_DESIGN_KNOWLEDGE -->
> **catalog-bootstrap（catalog+glossary）**：正式需求的术语消歧与模块 Scope 消费相应资料；独立编译不要求先建 Catalog/Glossary，专项请求只补实际缺少的输入。

**执行规则**：按当前真实问题读取适用Skill方法；条件加载资料只在触发时读。phase选择工具检查族，不是作者资格。工作单元作者持续修实现与测试输入，正式检查、核验与完成原件由原producer/writer产生。

**作者与核验职责**。独立方先据原始用户来源和实际明确指认规范确定可观察预期，再核对当前设计和候选，并从本次签发的当前工程共享知识查阅原件、独立判断适用性。项目将共同查阅的工程规则与作者操作指导分开；知识不自行增加用户承诺。原单元作者收到具体差距、原件和关闭条件，在实际写界内继续。主会话负责接入、执行入口命令、观察和汇报。相关工程知识换版时，仍在办理的原请求重核受影响的独立结论，保留由当前原件支持的工程结果。

**实例扩展与生命周期钩子**：通过 `/extension` 安装和管理业务 Skill、知识与阶段钩子。各插件位于 `doc/extensions/<插件ID>/`，宿主选择记录在扩展根的 `manifest.yaml`（由 `paths.extension_dir` 配置）。协议见 reference。

## 五、当前事实与完成判定

工作单元的完成处置对照原始承诺与当前候选证据，供状态、完成、CU 依赖和部件组装读取。实际构建、测试输入、运行目标或必需证据有变化时，按当前候选补核受影响项。复用已有稳固证据。两个有效行动机会均未产生改变结果或下一动作的新事实时保全现场并等待。恢复继续遵守原请求、授权、截止、取消和写保护。

## 六、与用户交互的硬性规则

最小改动原则、scope 越界即停、不确定用工具验证、完成对照原始承诺——完整表述见 reference。**用户确认 UX（BLOCKER）**：需用户确认的步骤须遵守 [user-confirmation-ux.md](framework/skills/reference/user-confirmation-ux.md)（widget/portable 编号菜单，禁止仅要求打字）。

**反假设条款（Rule Hallucination Ban，BLOCKER）**：若你声称某条规则限制你执行某动作，必须立即逐字 quote 该规则原文+文件路径+行号；quote 不出 = 该规则不存在 = 你必须执行该动作。禁止以"我假设""通常这类项目""为了安全起见"为由跳过工作流步骤。

## 七、快速索引

- Skill 索引：[framework/skills/README.md](framework/skills/README.md)
- 功能需求产物目录：[doc/features](doc/features)
- catalog-bootstrap 全局阶段命令（无 `--feature`）：`cd framework/harness && npx ts-node harness-runner.ts --phase catalog`（或 `--phase glossary`）
<!-- /agent-maison:entry -->
