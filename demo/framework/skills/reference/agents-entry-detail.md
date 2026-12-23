# AGENTS.md 入口模板详细规则（条件加载：需要展开某条红线细则时读）

> **输入协议边界（仅正式阶段与机器 request）**：只审查、解释或设计用例仍先阅读真实代码和依据，但不建立身份/facts、不创建正式产物、不进入阶段确认/闭环。以下落盘与量化要求只用于正式或机器请求；以下 旧出生协议为 spec 的 facts 建立与固定上游阅读口径仅适用于 1.0。收到 runtime/专项入口明确提供的 1.1 调用上下文时，按[输入契约与 Facts 1.1](../../docs/concepts/skill-contracts.md#facts-11)读取真实内容与来源：首个实际 Skill 在主产出前建立 facts，后续或成功前驱基线只补本次 phase_delta；不补跑 spec、不伪造建立身份。无 Feature 时只用入口指定的 request report-dir/context/facts.md。调用上下文由实际入口解析，不自行补造。

> 项目根 `AGENTS.md` 由初始化物化。本文补充路径、授权、独立验收和续接细则。

## 路径术语表（共享 reference，M5A 定义一次）

框架文档与技能中的 `<features_dir>/<feature>/…` 指**物理 Feature 路径**，其中：

- `<features_dir>` = `paths.features_dir`（默认 `doc/features`），为根目录 SSOT，全框架经唯一解析；
- `<feature>` = **物理相对路径**，由框架唯一 SSOT（逻辑 featureId → 物理路径的纯函数）解析：
  - 老式平铺 Feature：`<feature> = <feature_id>`（目录名即身份）；
  - Change-Unit Feature（逻辑 id = `cu-` + base64url(`blueprint_id\0change_unit_id`)）：`<feature> = <blueprint_id>/<change_unit_id>`，即演进工作区子目录，同时持有该 CU 的 `change-unit.yaml`。

`<features_dir>/<feature>/…` 一律由框架解析（CLI 输出 / SSOT / harness 产物路径），**不得**手工把逻辑 identity（含编码后的 `cu-…`）拼接进路径；`cu-` 前缀的非法 payload 一律 fail-closed。

## 架构守门（BLOCKER）

以下三条在 `framework.config.json` 声明了 `architecture` 时生效；没有声明即项目未启用，不自行假设分层，模块边界仍按构建声明、模块卡和源码核对。

1. 层间依赖方向严格按 `framework.config.json` → `architecture.outer_layers` 声明，任何反向依赖一律拒绝。
2. 模块内依赖方向按 `architecture.module_inner_layers` + `inner_dependency_direction` 声明，禁止反向依赖。
3. 跨模块访问必须通过 `architecture.cross_module_exports_file` 声明的出口文件（实例配置为准），禁止深路径 import。

`enforced_by`：check-coding（层/依赖）。

## 术语守门（BLOCKER）

1. spec 必须以 `## 0. 术语映射表` 章节起始，列出原始术语 → 权威模块的映射（见 spec Step 1.5）。
2. 所有映射必须逐条人工确认（用户把 `[ ]` 改成 `[x]`），不启用 auto-approve；即便置信度 high 也必须确认。
3. 每一条映射的权威模块必须存在于模块画像（Catalog）；否则 `terminology_mapping_table` BLOCKER 阻塞。
4. 术语命中其他模块的 `easily_confused_with` 时，必须显式亮给用户看，不允许静默忽略。
5. 用户批准的新术语/修正后的映射必须回写到术语表（Glossary），作为下一次复用种子。

`enforced_by`：check-spec（术语/scope）。

## Scope 守门（BLOCKER）

1. spec 必须声明 `in_scope_modules`/`out_of_scope_modules`/`rationale`（见 spec SKILL）。
2. 二者的每个模块名都必须在模块画像中存在（`scope_matches_catalog` BLOCKER），禁止自造模块名。
3. plan.md 必须继承 spec 的 scope；如需扩展，必须停下来向用户发起「Scope 扩展提议」，获得用户明确批准后写入 `expansions_with_user_approval` 才可继续（见 plan Step 2.5）。
4. 编码阶段 git diff 涉及的所有文件必须落在 plan 的 `in_scope_modules` 内（`doc/`、`specs/`、`framework/` 等框架/实例基础设施目录除外）。
5. 严禁静默扩展：任何"顺手改一下"都必须回到 plan 阶段走扩展提议流程。

`enforced_by`：check-spec（术语/scope）。

## 宿主 toolchain 正确性守门（BLOCKER）

由渲染时注入的 `{{PROFILE_AGENT_GUARDRAILS}}` 段承载（各 project_profile 的宿主专属工具链/编译能力守门规则，见对应 `framework/profiles/<name>/skills/*/profile-addendum.md`）。`enforced_by`：compile capabilities。

## 文档与代码同步

- plan.md 与 `contracts.yaml`（文件路径/接口签名/数据模型/组件 Props/资源 key）是编码阶段的强契约；机器可读真源以 `contracts.yaml`/`use-cases.yaml` 为准，实现必须与之一致。
- `<features_dir>/<feature>/`（默认 `doc/features`）默认不假定提交进主代码仓——由 `framework.config.json` → `paths.docs_committed` 管控；脚本 harness 与工作区快照优先，completion receipt 不强求未入库即失败。含 UI 形态的 spec 应当声明 `ui_change`/Visual Handoff；非 UI/后端类需求不做硬性要求。
- feature 需求交付不自动触发架构文档更新——架构文档只承载架构级契约，不承担 feature 级变更日志（后者由 git 与 `<features_dir>/<feature>/` 承担）。
- 仅当 plan.md 的架构影响声明 `impact != none`（`dsl_change`/`module_set_change`/`responsibility_rewrite`）时，按 plan · Step 12 分支更新架构文档/模块画像/`framework.config.json` 的相应段落，并在架构文档的「架构级变更记录」追加一行。
- 模块画像是模块职责/公共能力/易混点的唯一 SSOT；不要把这些细节复制到架构文档。

## 输入事实

运行器签发的请求提供本轮用户来源、当前对象和获准范围。实际文件、工具输入和报告位置取该请求。具名专项仅使用 prepare 返回的 factsPath 或报告路径。需要核对来源是否仍有效时，打开原文件和相关条目，保留可定位的真实事实。

## Agent 行为规约（BLOCKER）

先核对原请求目标、实际调用链和写权。按同一原始来源解决可裁决的问题，目标或授权本身有实质歧义才澄清。实现和验证聚焦相关路径，应用现有依赖方向与工程惯例，及时核对实际结果。

## 阶段边界推进（BLOCKER）

完整交付沿同一原 Goal 运行到用户终点。出现外部服务缺口、明示时限或取消时，保留当前请求身份和成果，按原入口续接。具名专项的终点由本次实际请求决定。确认与授权规则见 [用户确认](user-confirmation-ux.md)。

## 独立阶段核验

- 有人在场时，从原 run 执行 `goal-mode-entry --next`，使用返回请求的 `execute_command`。调用已有绑定时用对应的 `observe_command`；需要中断时用返回的 `interrupt_command`。无人值守由原 `goal-runner` 持有执行，恢复使用原 `--resume <run-id>`。
- 独立方直接读取原始需求、参考图、用户裁决和当前候选。按实际操作、可观察结果与关闭条件判定。验证结果引用真实执行原件及可复核位置。运行器把实证差距交回原作者，并在修复后复验。
- 具名 review、UT 或 testing 使用[专项入口](../../docs/operations/request-harness.md)及返回的同一 request。只核验源码候选或设备已装对象时，通过 Goal 的 `--completion-target verification` 选择适用验证。授权与命令见[只核验入口](goal-mode-operations.md#只核验的启动命令)。

### 当前工作与验收证据

读取原请求的当前 instruction、运行器给出的候选和证据。每条原承诺按当前实证判为满足、存在可核对的反例或缺必需证据。提交发现时给出涉及文件或实际工具输出、触发条件和信得过的关闭条件。在原授权内修复实际差距，由原独立方核对当前候选。新增真实授权、外部依赖和用户明示截止时间继续沿原请求处理。

## §4.2 实例扩展与生命周期钩子

允许在不改 `framework/` 的前提下挂载业务 Skill/knowledge/phase 前后钩子。

- **落点**：`doc/extensions/`（可由 `framework.config.json → paths.extension_dir` 覆盖）；首份骨架由 `/extension init` 从 `framework/skills/project/extension/templates/extension-skeleton/` 补缺，此职责不属于 framework-init；UPDATE 路径见 `framework/MIGRATION.md` 3.1.0。
- **协议 SSOT**：`instance-extension-manifest.schema.yaml` · `lifecycle-hooks-schema.yaml` · `workflow-schema.json`；三层叠加见 `docs/concepts/extensibility.md`。

**何时主动询问用户**（仅询问，不改 manifest、不给 y/n diff；本会话被 n 后不再就同一资料二次发问）：

1. 强言语信号：「以后都…」「全工程都…」「我们家规矩…」；
2. 稳定资料：SDK 约定/合规清单/命名禁忌/设计规范/第三方协议；
3. 本会话反复 `Read` 同一资料 ≥3 次，且不属于 profile-addendum/模块画像/术语表覆盖范围；
4. 用户希望「每次进某 phase 前/后做某件事」→ lifecycle hook 本职。

**隔离**：业务名词/模块归属 → catalog/glossary（catalog-bootstrap）；带流程/钩子/校验 → `doc/extensions/`。

## §5 结果与跨会话恢复

正式结果从当前 run 的项目内记录读取。原请求身份和已签执行原件随 run 保留，用户通过需求目录的首页或 `npm run goal -- --feature <需求> --resume <run-id> --detach` 查看和推进。有人在场使用同 run 的 `goal-mode-entry --next`。以返回的 `run_dir`、报告路径和证据定位读取当前结果；手工指定的报告目录适用于具名专项。运行器保留真实工具原件和适用任务的独立判据、反例、证据缺口与复验结果。跨会话续接须核真实 run 身份和用户请求，以继承适用结果、写权限和原时限。

全局检查运行 `npm run check:global`。纯编译和其它具名检查见 [专项 harness](../../docs/operations/request-harness.md)。

## §六 交互硬规则完整表述

1. 最小改动原则：任何不在用户原始诉求内的修改，先问再做。
2. 遇到 scope 越界、架构违规、lint 持续失败：停下来报告，不要"硬着头皮继续"。
3. 不确定→用工具验证：不要凭记忆写 import/资源 key/模块路径，用 Read/Grep 主动查。
4. 完成对照原始承诺：工作单元的完成处置对照原始承诺与当前候选证据；返修保留原始承诺；实际构建、测试输入、运行目标或必需证据有变化时，按当前候选补核受影响项。
5. **用户确认 UX（渐进增强，BLOCKER）**：凡需用户显式确认才能继续的步骤，须遵守 `framework/skills/reference/user-confirmation-ux.md`——widget（若 adapter 支持）+ 同轮 portable 编号菜单；禁止仅要求用户打字。写入前须决策复述。真实裁决保留在原请求和获准的决策记录中。
6. **反假设条款（Rule Hallucination Ban，BLOCKER）**：
   - 若你声称某条规则限制你执行某动作（含执行 shell/harness/编译/工具/启动子 agent），必须立即逐字 quote 该规则原文+文件路径+行号给用户看。
   - quote 不出 = 该规则不存在 = 你必须执行该动作。
   - 严禁以"我假设"、"我理解"、"通常这类项目"、"为了安全起见"为由跳过工作流步骤。
   - 典型反例（已发生过）：声称"AGENTS.md 说我不能执行脚本"——但 AGENTS.md 从未写过此规则；这种"假设性自我设限"是软幻觉，违反一次即视为本次任务失败，必须立即承认并执行被跳过的动作。
   - 与之相对：AGENTS.md §4.1 已明示授权按当前职责执行结构级 harness 和独立核验入口；被允许的事项不允许借口"我以为不能"绕过。
   - **作用域澄清（v2.8 起）**：本条仅约束同一 cli 会话内的"假完成"行为。如果当前会话起始就不在某阶段流程中，只是看到了会话边界表描述的"跨会话遗留 state"提示，不属于本条的约束对象——此时 agent 应继续执行用户当前真实诉求，而不是接管旧任务。换言之：本条防的是"自己漏做了步骤还声称完成"，不是"上一会话留下的尾巴"。

P0 device/both 验收若存在，spec 完整性检查需要可解析的 UI 相关性定义：在 spec.md 的 YAML 中声明 ui_change（非 UI 为 none，既有界面复用为 reuse_only），或在尚无 spec 时提供有效需求输入；ui-spec 文件是否存在不决定适用性。已有 checkpoint 即使界面只复用也继续核验。蓝图投影仅检查已声明内容，不前移 spec 才能补的定义义务。
