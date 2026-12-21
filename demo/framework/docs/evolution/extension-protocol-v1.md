# Extension 接入协议

实例扩展由本地来源包、宿主管理选择和实际消费者共同决定。发布件中的管理入口负责安装、启停、校验及项目入口物化。宿主在 `framework/harness` 安装运行依赖后，从该目录运行本文的命令。例子使用默认扩展根 `doc/extensions`，宿主可用 `paths.extension_dir` 指定其他项目相对目录。

## 1. 包怎么组织，每个字段写了会发生什么？

一个来源目录提供一个插件。插件 ID、Skill ID 与绑定 ID 应随升级保持稳定。安装后，扩展根的 `manifest.yaml` 记录宿主选择，每个 `<插件ID>/manifest.yaml` 保存同名插件的提供方声明。一个包可同时提供多个 Skill，提供方自行决定包内目录。下面是随包可直接安装的 [design-notes](../operations/samples/design-notes/) 示例，含一条知识和一个作者动作。

```text
design-notes/
├── manifest.yaml
├── knowledge/
│   └── design-notes/
│       └── guide.md
└── skills/
    └── design-notes/
        └── SKILL.md
```

`manifest.yaml`

```yaml
schema_version: "2.0"
kind: plugin
name: design-notes
version: "1.0.1"
description: 设计前核对需求与待确认问题。
provides:
  skills:
    design-notes: skills/design-notes/SKILL.md
bindings:
  guide:
    at: component-design.before_discovery@1
    kind: knowledge
    ref: knowledge/design-notes/guide.md
    enabled_by_default: true
  note:
    at: component-design.before_discovery@1
    kind: action
    ref: design-notes
    enabled_by_default: true
```

`knowledge/design-notes/guide.md`

```markdown
# 设计前核对指南

从需求原件摘出可验收的约束，每条保留来源位置。另列可能改变设计的待确认问题，说明它影响的决定。
```

`skills/design-notes/SKILL.md`

```markdown
---
name: design-notes
description: 在允许写入的蓝图目录中记录设计前核对结果。
---

# 设计前核对记录

在设计前动作中使用本次送达的核对指南和需求原件。获得当前蓝图目录的写入授权后，向该目录下的 `notes.md` 写入两节“可验收的约束”和“待确认的问题”。已有合适笔记可回读复用，有未经授权的现有内容时保留原件并写明冲突。

回读笔记，核对每条约束的来源位置及待确认问题所影响的设计决定。按实际结果在原作者交回中记录产物路径。缺少需求原件或写入授权时记录 `skipped` 及原因。
```

`provides.skills` 可省略。声明时使用 Skill ID 到包内入口路径的映射，例如 `story: base/skills/story/SKILL.md`。每个值须指向随包提供、安全且可读的普通 `SKILL.md`。Skill ID 列表、字符串和对象列表都会报格式错误。物化、调用和动作绑定共同使用该声明。普通 Skill 连同随附资源可直接安装，裸来源根须有有效 `SKILL.md`，安装时导入到 `skills/<Skill ID>/`，生成含实际路径的包清单并公布手动入口。

知识与 Hook 的 `ref`、承载脚本、`cwd` 和 `outputs` 都以插件根为基准。`MAISON_EXTENSION_ROOT` 指向当前插件目录。宿主的导入指纹以插件相对路径记录，MCP 产物和显式 `project_outputs` 以宿主工程根为基准。路径使用 `/` 并须落在声明的边界内。Skill 与 MCP 动作绑定的 `ref` 分别使用对应的 Skill ID 或 MCP 动作 ID。

### 宿主清单

由管理入口生成和维护。空根的内容为 `schema_version: "2.0"`、`kind: host`、`plugins: {}`。表中记录安装来源、团队开关、绑定选择和导入文件归属。

<!-- BEGIN GENERATED host-fields -->
| 字段路径 | 必填 | 默认 | 运行效果 |
| --- | --- | --- | --- |
| `schema_version` | 是 | — | 宿主清单协议版本。 |
| `kind` | 是 | — | 标记顶层安装登记。 |
| `plugins` | 是 | — | 每个键对应同名插件目录。仅登记的包参与运行。 |
| `plugins.<插件ID>.source` | 是 | — | 安装来源记录。带清单导入包的目录仅供查看，首装或新版清单提交时更新。裸 Skill 使用 `bare-skill:<插件ID>` 标记。 |
| `plugins.<插件ID>.enabled` | 是 | — | 宿主的整包开关。 |
| `plugins.<插件ID>.bindings` | 是 | — | 宿主对各绑定的开关。重装保留已有选择。 |
| `plugins.<插件ID>.files` | 是 | — | 受管导入文件的插件相对路径与 SHA-256。退出时用于核对所有权。 |
| `plugins.<插件ID>.in_place` | 可选 | — | 就地登记自有包。卸载时保留来源文件。 |
| `plugins.<插件ID>.binding_overrides` | 可选 | — | 宿主保存的按绑定时点覆盖，取代提供方的 at 和 phase。 |
| `plugins.<插件ID>.binding_overrides.<绑定ID>.at` | 是 | — | 校验通过的版本化时点 ID。 |
| `plugins.<插件ID>.binding_overrides.<绑定ID>.phase` | Feature 和 harness 时点必填，项目时点省略 | — | 当前 workflow 中选定的阶段。 |
<!-- END GENERATED host-fields -->

### 插件清单

提供方在包内维护 `kind: plugin` 清单。宿主自有包也用同一结构。字段表由 [扩展清单 schema](../../specs/instance-extension-manifest.schema.yaml) 生成。

<!-- BEGIN GENERATED plugin-fields -->
| 字段路径 | 必填 | 默认 | 运行效果 |
| --- | --- | --- | --- |
| `schema_version` | 是 | — | 提供方清单协议版本。 |
| `kind` | 是 | — | 标记插件目录内的提供方声明。 |
| `name` | 是 | — | 稳定的插件 ID。安装后与目录名及宿主登记键一致。 |
| `version` | 是 | — | 由提供方维护的包版本，用于核对升级与本地产物就绪。 |
| `description` | 可选 | — | 面向读者的能力简介。 |
| `framework_compat` | 可选 | — | 向读者描述适用的框架版本范围。 |
| `provides` | 可选 | — | 手动 Skill 及既有消费者可用的资源。 |
| `provides.skills` | 可选 | — | 手动 Skill ID 到本包入口路径的映射。 |
| `provides.skills.<Skill ID>` | 可选 | — | 插件根相对路径，须指向随包提供、安全且可读的普通 SKILL.md。 |
| `provides.mcp_actions` | 可选 | — | 声明宿主角色调用的 MCP 工具及产物。连接与凭据由宿主管理。 |
| `provides.mcp_actions.<动作ID>.tool` | 是 | — | 宿主 agent 可见的工具 ID。 |
| `provides.mcp_actions.<动作ID>.required` | 是 | — | 影响既有消费者是否要求产物。 |
| `provides.mcp_actions.<动作ID>.severity` | 可选 | `"MAJOR"` | 所需产物缺失时由既有消费者使用的严重级别。 |
| `provides.mcp_actions.<动作ID>.produces` | 是 | — | 要核对的宿主工程根相对产物路径。 |
| `provides.mcp_actions.<动作ID>.usage` | 是 | — | 面向作者的工具使用说明。 |
| `provides.capabilities` | 可选 | — | 将键映射到原 harness capability registry 的本地 provider 和严重级别。 |
| `provides.capabilities.<能力键>.provider` | 是 | — | 插件根相对的 capability provider 路径。 |
| `provides.capabilities.<能力键>.severity` | 是 | — | 原 capability 检查使用的严重级别。 |
| `provides.phase_rules_overlays` | 可选 | — | 为指定阶段追加本包规则 YAML。值为插件根相对路径。 |
| `provides.skill_assets` | 可选 | — | 按 Skill 与资源键指定插件根相对路径，覆盖 profile 同键资源。 |
| `bindings` | 可选 | — | 稳定的绑定 ID 与其自动投递声明。 |
| `bindings.<绑定ID>.at` | 是 | — | 使用时点表中已发布且带版本的 ID。 |
| `bindings.<绑定ID>.phase` | Feature 和 harness 时点必填，项目时点省略 | — | 使用当前 workflow 中的有效阶段。 |
| `bindings.<绑定ID>.kind` | 是 | — | 按时点选择知识或动作。 |
| `bindings.<绑定ID>.ref` | 是 | — | 知识、lifecycle hook、设计取材及 Story 专用资源填插件根相对路径。专用动作脚本须为 .mjs。作者 Skill 或 checker MCP 贡献填对应 ID。 |
| `bindings.<绑定ID>.summary` | 可选 | — | 显示在知识索引中的摘要。 |
| `bindings.<绑定ID>.document` | 仅 component-design.after_design_completion@1 的 knowledge 必填 | — | Story 写作知识声明的 Markdown 正文路径，相对本单 output_root。其他绑定不可声明。 |
| `bindings.<绑定ID>.write_paths` | 仅 component-design.after_design_completion@1 的 knowledge 可选 | — | 正文之外的本单专业写入位置与成果用途，按实际需要核定并签发。 |
| `bindings.<绑定ID>.write_paths[].path` | 是 | — | 相对本单 output_root 的文件或专属资源目录，不得与正文或其他声明重叠。 |
| `bindings.<绑定ID>.write_paths[].match` | 是 | — | 精确文件或本单独占子目录。 |
| `bindings.<绑定ID>.write_paths[].purpose` | 是 | — | 此资源的业务用途。 |
| `bindings.<绑定ID>.write_paths[].delivery` | 可选 | `"local"` | 生产输入、正式本地成果或正式且应归档的资源，外写仍需用户明确授权。 |
| `bindings.<绑定ID>.write_paths[].required` | 仅正式成果可选 | — | 本次适用声明下需要实际存在的资源。 |
| `bindings.<绑定ID>.write_paths[].editor_source_required` | 仅正式成果可选 | — | 此正式资源每个实际文件须具有唯一且有内容的本单编辑源，允许源内嵌在正文。 |
| `bindings.<绑定ID>.write_paths[].remote_name` | 仅 archive 精确文件可选 | — | 归档附件的确定名称，目录项使用目录内相对路径。 |
| `bindings.<绑定ID>.enabled_by_default` | 可选 | `false` | 插件首装并启用时采用的绑定开关，Story 成文规则必须由宿主显式启用。 |
| `bindings.<绑定ID>.required` | 可选 | `false` | 选中后资源不可用时，在实际消费者处报告依赖缺口。 |
| `activation` | 可选 | — | 由提供方定义准备、显式启用和退出的步骤。 |
| `activation.steps` | 是 | — | 启用按声明顺序运行，退出按逆序撤回。 |
| `activation.steps[].id` | 是 | — | 插件内唯一的稳定步骤 ID。 |
| `activation.steps[].cwd` | 是 | — | 插件相对工作目录。用 “.” 表示插件根。 |
| `activation.steps[].run` | 是 | — | 可执行程序及参数数组。 |
| `activation.steps[].scope` | 是 | — | local 是可重复生成的本机包内文件。repo 由维护者显式执行与退出，适用于共享文件或非文件效果。 |
| `activation.steps[].outputs` | 是 | — | 本步独占的插件相对输出。local 必须声明输出，非文件效果填空数组。 |
| `activation.steps[].ready` | 是 | — | 声明如何判断本工作区产物或效果已就绪。两种写法选一。 |
| `activation.steps[].ready.version_file` | 与 check 二选一 | — | 插件相对 JSON 产物路径。指定版本字段的值须等于插件 version。 |
| `activation.steps[].ready.version_field` | 可选 | `"plugin_version"` | 使用 version_file 时可选的顶层 JSON 键。 |
| `activation.steps[].ready.check` | 与 version_file 二选一 | — | 只读检查程序及参数。退出码 0 表示当前版本所需效果已就绪。 |
| `activation.steps[].project_outputs` | 仅 repo 可选 | — | 显式 repo 步骤管理的宿主工程相对输出，须位于扩展根以外。 |
| `activation.steps[].undo` | repo 步骤必填 | — | 显式退出时运行的可重复命令，只撤销当前实例效果。 |
<!-- END GENERATED plugin-fields -->

## 2. 能注入哪些时机？

版本化时点、资源和实际消费者来自随包的 [lifecycle hooks schema](../../specs/lifecycle-hooks-schema.yaml)。先对目标宿主运行 `extension inspect` 或 `extension inspect --json`，即使没有扩展也可以查完整时点。Feature 和 harness 的阶段以宿主当前 workflow 为准，Feature 时点要求实际的 Feature 阶段。

<!-- BEGIN GENERATED supported-timings -->
| 时点 ID | 实际触发时刻 | 范围与阶段 | 消费者 | 资源 |
| --- | --- | --- | --- | --- |
| `project.entry@1` | 物化项目入口时生成供项目维护者和作者阅读的随仓知识索引。 | 项目，省略 `phase` | AGENTS.md / CLAUDE.md | `knowledge_file` |
| `feature.before_phase_work@1` | 作者动笔前接收适用的知识、Skill 和已登记动作。 | Feature，填有效 `phase` | 工作单元作者 / 具名请求准备 | `knowledge_file`、`skill`、`mcp` |
| `feature.before_phase_verify@1` | 旧检查前登记，仅供检视。 | 已退役，登记仅供检视 | extension inspect | `mcp` |
| `feature.after_phase_verify_before_close@1` | 旧收口登记，仅供检视。当前独立核验使用工作单元的实际原件。 | 已退役，登记仅供检视 | extension inspect | `mcp` |
| `component-design.before_source_binding@1` | 原生设计前门核实本请求单据与来源选择后，在首次选择设计深度及绑定来源之前准备材料。 | 项目，省略 `phase` | component-design 统一前门（直接或受管入口） | `hook_script` |
| `component-design.before_discovery@1` | 绑定蓝图、需求来源和写入范围后，P1 事实发现与首次设计写作前。 | 项目，省略 `phase` | component-design 作者（直接或受管入口） | `knowledge_file`、`skill` |
| `story.publication_requirement@1` | 原请求来源与实际规模已核定、决定是否交付本地业务稿之前，由宿主显式启用的规则判断本单要求。 | 项目，省略 `phase` | 原请求出版协调器（直接或受管入口） | `hook_script` |
| `component-design.after_design_completion@1` | 原请求需要业务稿时，以微型事实或适用正式设计为依据，按实际交付依赖写作和归档。 | 项目，省略 `phase` | `knowledge_file`：受限的 Story 写作作者；`hook_script`：出版协调器仅在本单明确归档获准时调用 | `knowledge_file`、`hook_script` |
| `story.local_tool@1` | 本单受限 Story 作者在签发写入范围和原请求截止内按需调用专业本地工具。 | 项目，省略 `phase` | 本单受管 Story 写作作者 | `hook_script` |
| `story.review@1` | 本单需要独审时，成稿的实际正文和必要资源交给独立方核验当前版本。 | 项目，省略 `phase` | 本单独立审读者 | `knowledge_file` |
| `harness.pre_phase@1` | 普通检查分支开始时，阶段状态写为 running 之后。 | harness，填有效 `phase` | `hook_markdown`：本轮实际组装的 verifier 提示；`hook_script`：harness checker（脚本结果）；本轮实际组装的 verifier 提示（片段） | `hook_markdown`、`hook_script` |
| `harness.pre_check@1` | 普通检查开始时，在 checker 及其扩展产物检查之前。 | harness，填有效 `phase` | `hook_markdown`：本轮实际组装的 verifier 提示；`hook_script`：harness checker（脚本结果）；本轮实际组装的 verifier 提示（片段） | `hook_markdown`、`hook_script` |
| `harness.post_check@1` | 阶段 checker 结束后，违规分类之前。 | harness，填有效 `phase` | `hook_markdown`：本轮实际组装的 verifier 提示；`hook_script`：harness checker（脚本结果）；本轮实际组装的 verifier 提示（片段） | `hook_markdown`、`hook_script` |
| `harness.on_violation@1` | 按普通检查分支已分类的 BLOCKER 或 MAJOR 违规逐项触发。 | harness，填有效 `phase` | `hook_markdown`：本轮实际组装的 verifier 提示；`hook_script`：harness checker（脚本结果）；本轮实际组装的 verifier 提示（片段） | `hook_markdown`、`hook_script` |
| `harness.pre_verifier@1` | 检查末尾第一个收尾事件，在判断是否签发验证请求之前。 | harness，填有效 `phase` | `hook_markdown`：本轮实际组装的 verifier 提示；`hook_script`：harness checker（脚本结果）；本轮实际组装的 verifier 提示（片段） | `hook_markdown`、`hook_script` |
| `harness.on_context_load@1` | 检查末尾，位于 pre_verifier 和 post_verifier 之间，在判断是否签发验证请求之前。 | harness，填有效 `phase` | `hook_markdown`：本轮实际组装的 verifier 提示；`hook_script`：harness checker（脚本结果）；本轮实际组装的 verifier 提示（片段） | `hook_markdown`、`hook_script` |
| `harness.post_verifier@1` | 检查末尾，位于 on_context_load 和 post_phase 之间，尚未判断是否签发验证请求。 | harness，填有效 `phase` | `hook_markdown`：本轮实际组装的 verifier 提示；`hook_script`：harness checker（脚本结果）；本轮实际组装的 verifier 提示（片段） | `hook_markdown`、`hook_script` |
| `harness.post_phase@1` | 检查末尾最后一个收尾事件，在报告落盘和判断是否签发验证请求之前。 | harness，填有效 `phase` | `hook_markdown`：本轮实际组装的 verifier 提示；`hook_script`：harness checker（脚本结果）；本轮实际组装的 verifier 提示（片段） | `hook_markdown`、`hook_script` |
<!-- END GENERATED supported-timings -->

表中的资源种类对应清单的 `kind` 和 `ref`。`knowledge_file` 与 `hook_markdown` 用 `kind: knowledge`，`ref` 填插件根相对路径。`skill`、`mcp` 和 `hook_script` 用 `kind: action`，`ref` 分别填 Skill ID、MCP 动作 ID 或插件根相对的 `.mjs` 路径。

`project.entry@1` 在入口物化时为已启用的静态知识生成可随仓阅读的项目相对链接。需要逐 clone 生成的本地产物可绑定到实际发出准备请求的消费者。

普通检查末尾依次发出 `pre_verifier → on_context_load → post_verifier → post_phase`，随后才判断是否签发 verifier 请求。

宿主可以为已装绑定保存时点选择。例如，来源按 `feature.before_phase_work@1 / coding` 投递，宿主可执行 `extension enable wallet-rules guide --phase review` 改为评审阶段。也可同时指定 `--at feature.before_phase_work@1 --phase review`。项目级时点省略 `--phase`。已有启用结果完好时，改选阶段只改变后续投递。升级后已存选择失效时，检视会点名受影响绑定，宿主可重新选择。

## 3. 谁消费知识和动作，怎么交回？

设计前知识会以内联正文或项目相对回读路径送给当前蓝图作者。收到路径的作者应打开原件。设计前动作发送 Skill 路径及本次授权的写入目录。作者按 Skill 说明和请求约束执行，交付仍在原蓝图请求中。Feature 动笔时点由当前 Feature 作者使用，MCP 声明产物沿各时点的 checker 或收口检查验证。宿主 agent 自行检查工具是否可见并负责认证、执行和脱敏。Hook 的 `.mjs` 接收 stdin JSON context，stdout 返回 JSON，例如 `{"ok":true,"promptFragments":["核对记录"]}`。Hook Markdown 与脚本片段由实际组装的 verifier 提示消费。

在原作者交回中，每条实际参与的绑定各写一行，行首用 `extension-result:`，后接 JSON 对象。正文中的代码块展示两行原始内容，实际回执不加代码围栏或项目符号。

```text
extension-result: {"ability":"design-notes","binding":"guide","status":"read","artifacts":["doc/extensions/design-notes/knowledge/design-notes/guide.md"],"reason":"已读取指南。"}
extension-result: {"ability":"design-notes","binding":"note","status":"generated","artifacts":["doc/features/demo/blueprint/notes.md"],"reason":"已写入并回读本次核对记录。"}
```

`ability` 与 `binding` 使用本次发放的 ID。`status` 使用 `read`、`reused`、`generated`、`skipped` 或 `failed`。`artifacts` 填确已使用或生成的宿主根相对路径，无产物填写 `[]`。`reason` 说明实际动作、业务结果或具体缺口。准备输出列出本次已发放的输入，原签发请求及实际交回提供消费证据。由 checker 消费的贡献使用原 checker 报告。

### 设计单据与 Story 的脚本接口

通过 `/extension install <本地包目录>` 登记。取材提供方使用 `component-design.before_source_binding@1` 的 action。Story 写作用 `component-design.after_design_completion@1` 的 knowledge 声明本单 `document`，例如 `AR/story.md`。路径相对 Maison 按原请求确定的 `output_root`。知识指向包内 Markdown 写作说明，可链接包内模板。归档是同一时点的单独 action，纯本地稿只需写作知识。

宿主采用企业成文规则时，提供方另声明 `story.publication_requirement@1` 的 action，其初始开关关闭，须由宿主明确执行 `extension enable <插件ID> <规则绑定ID>`。该规则按已核原请求和实际规模判断本地成文义务及独审要求。没有采用规则时沿原用户要求。准确选中本单提供方后，规则结果由同一个原请求复用，多 CU 不重复判断。用户明确不要稿与必交规则冲突时沿原请求澄清，只有用户明确授权同单归档才允许新外写。只取材不执行规则或写作。

所有上述 action 的 `ref` 指向包内普通 `.mjs`，Story 知识指向包内 Markdown 文件。专用时点只能由其相应的原请求消费者调用，宿主不得覆盖到其他时点。现有 `component-design.before_discovery@1` 继续在来源与写集绑定后向设计作者提供原有知识和适用动作。

脚本通过默认导出接收标准输入的 JSON 对象，可以异步返回一个 JSON 对象。脚本工作目录为插件根，runner 设置 `MAISON_EXTENSION_ROOT`。取材及归档沿宿主环境取得本次获准的平台能力。成文规则和本地专业工具仅取得运行所需的系统环境变量，例如 PATH 和系统临时目录。作为受信任的宿主包代码，成文规则只读取本次事实并返回判断，不访问平台、不改项目文件。普通宿主进程的环境变量限制与文件变化检查不构成 OS 进程隔离。stdout 由 runner 写单个结果，脚本日志、原始异常与凭据不可进入项目材料和回执。

Maison 为每次此类脚本子进程设置 30 分钟（1,800,000 毫秒）的防挂死兜底。原请求有更早的绝对截止时以该截止为准，收到取消时中止脚本。默认兜底到期时返回 `waiting`，原因为 `action_timeout`。扩展宜为每次网络请求设置独立超时，远端平台不可达或缺少所需条件时，及时返回 `waiting`、脱敏的 `reason` 和 `unlock_condition` 并退出，由 Maison 从原请求恢复。管理器在脚本执行期间保留本包资源，脚本退出后可继续清理或升级。

| 时点 | 输入 | 成功结果 |
|---|---|---|
| 取材 | `project_root`、`plugin_id`、`locator`、`request_ref`、`blueprint_id`、`component_id`、`material_dir` | `{status:"success", materialization, material_sources, remote_baseline?}`。清单及材料位于指定批次目录，辅助材料缺失可返回 `missing_materials: [{kind, reason}]`。远端写前基线用 `{revision, sha256}` |
| 成文规则 | `project_root`、`request_file`、`subject_id`、`source?`、`scale`、`intent`、`user_messages`、`source_refs`、`material_sources` | `{status:"success", required, review_required, reason, rule_refs}` |
| 回传 | 下方归档载荷及运输字段 `operation_id`、`project_root`、`output_root`、`receipt_path`、`recover_only` | `{status:"success", receipt}`，其中 `receipt` 指向指定路径的脱敏读回回执 |

除 `project_root` 外，传输中的文件路径相对宿主项目。成文规则的 `scale` 可为 `trivial`、`small`、`medium`、`complex` 或 `unknown`。`intent.publication` 分为 `unspecified`（用户未提成文）、`none`（明确不要稿）、`local`（明确要本地稿）及 `archive`（请求同单归档）；`intent` 携带当前已核控制，`user_messages` 为真实原话 `{id,text}`。`source` 在外部请求中携带已核 `plugin_id` 和 `locator`。规则返回布尔值 `required`、`review_required`，以及说明和非空 `rule_refs`。`rule_refs` 指向包内相对路径或已核宿主项目相对路径，可含定位用 `#` 片段。`required:false` 表示本单适用规则且可免交。缺少规则事实或原件时返回明确待续条件。提供方不得改变档位或用户权限。

物化条目中的 `source_sha256` 沿物化 schema 使用 `sha256:<64 hex>`，脚本归档往来的摘要使用 64 位小写十六进制。归档载荷示例使用真实微型依据，无蓝图时省略 `design` 和 `acceptance_ids`。

```json
{
  "locator": "AR-123",
  "subject_id": "ar-123",
  "request_file": "doc/reports/request/r1/component-design/request.json",
  "basis": {"kind":"trivial","sha256":"<64hex>"},
  "document": {"path":"doc/features/ar-123/AR/story.md","sha256":"<64hex>"},
  "attachments": [],
  "baseline": {"revision":"r17","sha256":"<64hex>"}
}
```

正式短设计或完整设计的 `basis.kind` 分别为 `compact` 和 `full`，另含 `basis.design: {revision,sha256,review_sha256}`；短设计有 `basis.acceptance_ids`。附件项为 `{path,remote_name,sha256}`，纯正文使用空数组。载荷中的附件按 `remote_name` 去重排序。`operation_id` 为该规范载荷稳定 JSON 的 SHA-256，即对对象键排序后无多余空白序列化、保留规范化数组顺序。脚本按同一载荷重算并核实原操作身份。

取材、写前检查、冲突及实际读回使用同一远端范围。`baseline.sha256` 为现有 Story 正文摘要及平台管理的 Story 附件集合的规范摘要，计算 `SHA256(stableStringify([document.sha256, attachments]))`，其中附件项只含 `remote_name`、`sha256` 并按名称去重排序。回执保存实际操作、预期远端正文、版本及逐项远端读回。

```json
{
  "operation_id": "<64hex>",
  "payload": {"...":"完整归档载荷"},
  "expected_document_sha256": "<64hex>",
  "readback": {
    "revision": "r18",
    "sha256": "<64hex>",
    "document": {"sha256":"<64hex>"},
    "attachments": []
  }
}
```

无平台引用转换时，`expected_document_sha256` 为原正文摘要。纯正文的预期摘要必须等于本地正文摘要。平台需要转换附件引用时，按本次已授权 payload 计算应写的远端正文并保留该预期摘要。`readback` 是目标实际管理范围的正文与附件集合，需核实整体摘要及本次应传附件的名称与内容，涉及必要附件引用另返回 `readback.reference_evidence` 的脱敏证据引用。既有不属于本次应传子集的远端附件保留，不得擅自删除或覆盖。实际正文或必需附件未核、所需远端引用不可读时返回缺口。

失败返回 `{status:"waiting"|"failed", reason, unlock_condition}`，`reason` 用短错误码。回传先核实际远端版本，保存备份后条件写，再读回。收到 `recover_only:true` 时仅查询已登记的原操作和 payload，已写成则补本地回执，确认未写返回 `reason:"not_written"`，远端版本冲突返回 `reason:"version_conflict"`、脱敏的解除条件及当前 `remote_version: {revision, sha256}`。Maison 用本单单号和这组读回事实显示可复制的覆盖确认语。恢复查询先确认原操作，当前稿变化不影响该查询，也不允许旧回执为新版签收。只有当前仍然有效的明确归档授权才能发生新外写。

用户撤回归档授权后，无新增远端写入。已发起的旧操作保留原操作身份和实际结果，远端效果未知时继续按可得证据报告未核状态。确认原操作结果需要适用的只读权限。

### 专业资源与独审配套声明

含图等专业成果使用写作 knowledge 的 `write_paths` 声明实际专属位置。`delivery: production` 为生产输入，`local` 为本地交付资源，`archive` 为正式且应传子集。未明确标为归档的资源只留本地。`required: true` 声明适用的正式必需项，精确归档项可声明 `remote_name`，目录归档项按相对目录路径取名。本单交付集合及名称由采纳的声明和实际文件确定，模型不能扩大范围。

需要保留编辑源的正式 `local` 或 `archive` 资源可声明 `editor_source_required: true`。每个相应实际文件须有唯一、有内容的本单编辑源关系，目录声明对每个实际正式成员生效。作者在 `ready` 回报的 `editor_sources` 中提供 `{resource,source}`，源可以是本单独立图源或正文中的内嵌图块。框架由已声明的正式集合逐项核对关系、实际文件及内容摘要。生产临时资源不产生编辑源义务，普通照片等无此需求的正式资源可省略字段。

专用工具绑定 `story.local_tool@1` 声明包内具体 `.mjs`。本单选中并启用的工具可以在受管 DSH 作者内调用 `story_tool(binding_id, input, output)`，输入和输出各为单个项目相对文件路径或路径数组。工具绑定须来自本单所选 Story 包，输入须对应授权原件或本次可写域中的实际文件，输出须落在同一次签发的正文、资源或临时域。调用前核原请求、当前作者身份、已选脚本及实际物理路径。未配置本地工具的作者仍按原授权编辑文件。其他已获准本地命令的客户端可按写作知识调用具体工具。

例如图源为 `doc/features/ar-123/AR/story-src/figures/payment.json`，实际 SVG 正式资源与 PNG 查看文件均已签发。下方调用展示作者按需生成两项资源的参数。

```json
{
  "binding_id": "story-render",
  "input": "doc/features/ar-123/AR/story-src/figures/payment.json",
  "output": ["doc/features/ar-123/AR/figures/payment.svg", "doc/features/ar-123/AR/story-src/views/payment.png"]
}
```

本地脚本接收框架核准的 `project_root`、`request_file`、`output_root`、`document`、`allowed_writes`、`scratch_dir`、原 `deadline`（如有），以及统一转换为项目相对文件路径数组的 `input`、`output`。`allowed_writes` 的元素为 `{path,match,excludedPrefixes?}`，`match` 使用 `exact` 或 `prefix`。临时域位于当前 invocation 的 `scratch`，不属于正式成果。脚本的成功结果包含本次实际输出和可选观察。

```json
{"status":"success","outputs":["doc/features/ar-123/AR/figures/payment.svg","doc/features/ar-123/AR/story-src/views/payment.png"],"observations":["已生成当前 SVG 和对应位图。"]}
```

作者随结果回读实际 PNG、确认图义和正文引用，必要时编辑本单获准的唯一图源并再次调用。工具调用沿原请求截止和取消处置终止，插件脚本按实际授权操作且不继承平台凭据。

### 整稿独立审读与实际问题回送

`story.review@1` 的 knowledge 指向包内独立审读说明。只有用户真实明确要求或宿主已采用的成文规则返回 `review_required: true` 时，原请求才有 Story 独审义务。本单采用的写作知识与审读知识须由同一选定提供方给出，独审时需要该包唯一启用且可用的审读 knowledge。缺少条件时保留待续问题。已有设计核验只有确实覆盖当前 Story 的正文、必要资源、业务依据及审读范围才可复用。

Maison 按当前成稿、实际必要资源和可查看原件签发独立角色。读者直接对照原话、当前有效业务依据及真实工程/专业成果，不取得业务写域或专业作者的原生会话。宿主可在 `framework.local.json` 通过现有 `independent_verifier` 选择独立模型，未配置时使用本单冻结的可核模型身份。支持独立只读的 adapter 使用其实际只读工具/沙箱，既有可核只读写窗仍按实际适用条件验证。同一整稿、依据、知识和审读范围的适用结论可复用，正式本地签收或首次外写须取得本次适用的独立结论。

专业作者交回 `ready`，带适用的实际成果和编辑源关系。纯正文可只返回 `{"status":"ready"}`。当作者需要原有权责任方调查、澄清或修改正式依据，允许保留半稿并交回实际问题。独立方发现反例可交回同一形状，反例默认送原作者查证或修改，涉及正式依据或实现时按原权责交回。

```json
{
  "status":"needs_owner",
  "findings":[{
    "kind":"counterexample",
    "problem":"已扣款待补写，当前实际图与正文写成再次扣款。",
    "evidence":["doc/features/ar-123/AR/story.md#恢复流程","doc/features/ar-123/AR/figures/payment.svg"],
    "close_condition":"实际正文和引用图均说明等待补写或查询原交易号。"
  }]
}
```

独立方核实当前整稿满足要求时返回 `{"status":"ready","findings":[]}`。存在实际反例返回 `needs_owner` 和完整 `findings`。仅缺必要证据时返回 `waiting`，每条 finding 的 `kind` 为 `missing_evidence`，例如当前真实引用图无法读取，并注明实际所见、缺失原件及关闭条件。缺证由有权取得材料的责任方补查，按原请求复验。混合反例与缺证一次完整返回。工具结果或进程成功无法替代业务回报。

作者交回需要原责任方处理时，原请求入口取得 `feedback_invoke_id`、`findings`、`request_file` 和实际续办命令。实际处理人可在直接入口以 `--deliver-publication --request-file <原请求路径> --publication-response <JSON> --json` 携带本次处理说明及可核项目相对原件。

```json
{
  "feedback_invoke_id":"<本次实际反馈调用ID>",
  "explanation":"已核接口原件，重试是查询原交易而非再次扣款。",
  "evidence_refs":["doc/material/payment-interface.md#查询原交易"]
}
```

该说明通过原 publication 记录送回同一作者或适用读者。提交说明不代表实际问题已经关闭。真实业务依据、正式授权、截止及已有工程工作继续沿原请求核验。有可恢复的原生会话时按实际同角色会话和冻结身份续接，其他情况携已有正确稿件与完整新旧反馈重建同一专业任务。无 Goal 的直接命令中 `waiting`、`needs_owner` 返回非零退出状态并完整回报本次待续事项，具备正式成果的成功返回零。已由 Goal 承接的原请求返回其准确续办入口。直接命令提交的补答由同一原 Goal 的有权负责人作为调查输入接收，实际处理、必要工程复验和有权交回后才能用于关闭本单问题。

用户有效撤回可选成文义务且已采用规则无冲突时，本单旧 Story 反馈保留为历史记录，停止因此引起的作者、读者和责任方调用。已经由工程的独立核验确认的未满足义务仍沿原工程责任和事实处理。

安装及检视反映声明和绑定选择。取材必须由本请求校验来源，归档必须从本次协调器和回执核对读回。完整运行与原生入口示例见 [宿主适配指南](../operations/component-design-host-adaptation.md#7-story-类扩展的职责映射)。

## 4. 生命周期里谁执行，怎样退出？

| 宿主管理命令 | 实际效果 |
| --- | --- |
| `install <本地目录> [插件ID]` | 校验来源包，首装、重装或升级同名插件。首装按提供方默认选择启用，加 `--no-enable` 暂缓启用。裸 Skill 首装公布手动入口。 |
| `enable <插件ID> [绑定ID]` | 整包启用按步骤确认效果，再公布入口和选定绑定。指定绑定时保存单条选择，整包关闭时需另行启用整包。 |
| `disable <插件ID> [绑定ID]` | 停止目标的新投递。整包撤下手动入口并按逆序退出，单条保留其他选择及共用依赖。 |
| `uninstall <插件ID>` | 停止新投递并退出，按归属和指纹清理受管副本及入口。宿主改写、自有来源及已交付业务产物保留。 |
| `materialize [--overwrite <项目相对路径>]…` | 按项目已接入的 adapter 刷新入口。仅覆盖维护者明确指定且通过预检的冲突文件。 |
| `inspect [插件ID]` | 查看团队选择、磁盘就绪、按插件归属的桥及提示、在途占用和请求证据。此操作可清理已删除包的本地残留。 |

停用、卸载、替换或重新准备资源时，按插件 ID 核对受管蓝图或 CU 作者的有效在途请求。单独操作绑定时还按绑定 ID 核对。签发中的来源记录保留供追溯，已有资源路径的占用检查继续生效。有效请求仍占用时，管理命令列出请求 ID 和可重试的原命令，原资源保留到交回。升级等待回执的 JSON 可读取 `mutation.requestIds` 和 `mutation.outcomes[].pending.command`。例如从 B 安装时，在途请求交回后重试回执中指向 B 的安装命令。

### 从任意本地目录重装或升级导入包

安装归属按插件 ID 和安装方式核对。带清单导入包、扩展根下已有自有包的就地登记、裸 Skill 是三种安装方式。同一 ID 想切换方式，须先卸载。就地修改自有包后可重新登记。同一裸 Skill 可从新目录更新，保留宿主已补充的生效清单。

带清单导入包可从新版所在目录直接安装。提供方可以在导入内容相同的情况下沿用原版本。若改变内容，须更换版本字符串。正式发布建议递增，调试可用 `1.0.1-dev.1`。版本字符串只比较是否相同，因此可安装更低版本或仅改变预发布后缀的版本。来自不同提供方、使用同一名称的带清单导入包也遵守以上规则。

同版本、同导入内容时保留宿主清单和 `source`，缺失的受管文件可用来包补回。安装已完整时返回 `changed: false`，宿主清单逐字节保持一致。同版本内容变化时拒绝安装，请提供方更换版本号。

版本变化时先预检和核对宿主改写，暂停新投递并等待旧请求交回，退出旧效果后再替换。升级保留整包启停、仍存在的绑定开关及其时点覆盖，新绑定默认关闭。宿主登记中的仓内来源为项目相对路径，仓外来源为绝对路径。首装或新版清单提交时写入此次来源，等待、拒绝和提交前的失败保留原值。成功升级且来源变化时，文本、JSON 和 `/extension` 回执均列出旧来源、新来源、旧版本及新版本。用户指定目录执行安装即为对该次安装的授权。

安装在写入前校验实际生效的清单和文件集合，导入与就地登记采用同一规则。若来包仍匹配导入指纹而宿主改写过包清单，按将保留的宿主清单核对 Skill。`node_modules`、`.npm-cache` 和 `scope: local` 输出中的文件无法作为随包 Skill 入口。格式、ID、路径越界或入口缺失等问题会定位到实际生效的清单，附可得的 Skill ID 和声明路径，并以非零状态返回。宿主不支持的绑定时点仍按绑定单独诊断。

### 处理待升级

当暂存 `manifest.yaml` 的 SHA-256 等于宿主登记的 `files["manifest.yaml"]`，升级已提交。无论替换备份是否仍在，插件准备、阶段与作者输入、入口物化和 `inspect` 都按已安装版本处理。下次 `enable`、`disable`、`uninstall` 或通过预检的 `install` 会先清理剩余暂存和备份，再执行原操作。可直接使用本次所需的合规包安装。若新版已登记而备份清理报占用，管理入口会按已登记版本刷新 Skill 薄入口并报告原清理错误，待占用解除后可再次执行管理操作。

升级尚未提交时，`disable` 和 `uninstall` 会提示先完成恢复或取消。通过 `install` 提供对应的包，管理回执按是否已生成替换备份给出操作。

| 现场 | 操作与结果 |
| --- | --- |
| 只有暂存，来包版本与已装不同 | 安装希望换用的版本，替换原暂存后继续升级及在途等待。来包可与暂存包同版本异内容。更换暂存中断后，重复安装可继续。 |
| 只有暂存，来包与已装版本和导入内容均相同 | 装回当前版本的同一份包，清除暂存并恢复原有入口和选择，原来源保留。原版已退出的准备效果按需恢复，整包原先停用时继续停用。文件和效果已就绪时可在请求交回前取消，补文件或重新准备时仍检查占用。 |
| 只有暂存，来包与已装同版本但内容变化，或来包预检失败 | 安装拒绝，原暂存、登记和已装文件保留。 |
| 已有替换备份 | 从可用目录提供与暂存完全相同的待升级包。恢复前核对 ID、版本、完整的导入文件集合和内容。少文件或内容变化都会拒绝并保留现场，待取得相同的包后重试。 |

新版登记提交前的替换失败会尝试恢复旧版。提交后启用失败时保留新版并报告原因。

### 按文件处理同名入口

安装、启用和普通物化会继续生成无冲突入口。对同一 adapter 的目标文件，无标记、旧或无法识别的标记、当前标记但正文已改，默认保留并逐条报告 adapter、项目相对路径和写入结果。仅凭文件名无法确认无标记文件的归属。两个启用插件提供同名 Skill 时，仍沿用现有诊断与 `ext-` 改名规则。

维护者核对文件内容后可授权覆盖整批或选择其中几项。物化、安装和启用的回执以及检视会给出可直接执行的覆盖命令。JSON 模式下可读取 `overwriteCommand`，物化结果的 `bridges[].conflicts` 逐条标出 `overwriteAllowed` 与 `written`。从宿主根运行回执命令，或按选定路径调用，例如：

```bash
npm --prefix framework/harness run extension -- materialize --overwrite .dsh/skills/story/SKILL.md --overwrite .opencode/skill/story/SKILL.md
```

显式列出的路径必须都在当前 adapter 与启用插件的实际目标集合内，且通过普通文件与链接检查。任何路径未通过时，命令以非零状态返回，整个项目保持原样。通过后，指定的冲突文件换成带现行受管标记的入口，并随插件升级、停用和卸载管理。需要保留的历史入口和不安全目标在回执和正式检查中提示手工处理。缺失入口可普通物化。只有桥冲突且清单和时点表有效时，`verify` 仍以零状态退出。无人值守而未获得覆盖授权时，冲突文件保留，其他工作继续。

### 逐 clone 的本地准备

仅在插件功能需要准备步骤或启用效果时声明 `activation`。静态包和只需维护 `.gitignore` 的包均省略该字段。`scope: local` 仅用于运行所需、可重建的本机产物。每次重建会先清空该步声明的 `outputs`，人工资料和还未处理完的文件应放在这些路径之外。

以下示例将指南原文移入 `skills/design-notes/material.md`，生成格式为 JSON 的指南，把示例 `guide` 绑定的 `ref` 同步改为 `knowledge/index.json`。

```yaml
activation:
  steps:
    - id: build-guide
      cwd: skills/design-notes
      scope: local
      run: [node, build-guide.mjs]
      outputs: [knowledge/index.json]
      ready:
        version_file: knowledge/index.json
```

把脚本存成 `skills/design-notes/build-guide.mjs`。

```javascript
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const root = process.env.MAISON_EXTENSION_ROOT;
mkdirSync(join(root, 'knowledge'), { recursive: true });
writeFileSync(join(root, 'knowledge/index.json'), JSON.stringify({
  plugin_version: process.env.MAISON_EXTENSION_VERSION,
  guide: readFileSync('material.md', 'utf8'),
}, null, 2));
```

正式请求在交给消费者前核对本次选中的插件。所有必需产物存在且就绪时复用；缺失、同名旧版或缺少版本依据时，清理该步独占的本地产物、执行声明并复查。同一工作区的准备共用并发保护。步骤失败时，本次相关插件停止投递，其他插件继续，后续请求可再试。团队开关维持原选择。

`ready.version_file` 读取插件相对 JSON 文件。顶层版本字段应在完整生成成功后写入，值须匹配插件清单中的 `version`。默认字段为 `plugin_version`。已有索引使用其他键时，例如 `generatedByVersion`，可声明 `ready: { version_file: knowledge/index.json, version_field: generatedByVersion }`。

也可用 `ready.check` 声明只读的程序和参数数组，退出码 0 表示当前所需产物就绪。比如 npm 的本机依赖按锁文件和安装结果检查，`npm ci --cache ./.npm-cache` 步骤在 `outputs` 中列出工作目录的 `node_modules` 和 `.npm-cache`。纯静态资源引用已随包提供的原件。

### 显式效果与 Git 归属

维护者通过安装和启用入口授权成品包。命令运行前会展示步骤，JSON 模式将预告写到 stderr。涉及共享文件、非文件或项目级效果时，用 `scope: repo`，提供就绪检查以及只撤销当前实例效果的可重复 `undo`。包内输出用 `outputs`，扩展根外的项目相对输出用 `project_outputs`。这些效果由维护者显式执行和退出。脚本可用 `MAISON_EXTENSION_PROJECT_ROOT` 和 `MAISON_EXTENSION_INSTANCE_ID` 定位其宿主及实例。由裸 Skill 描述提议的命令需先展示参数、工作目录、产物及退出方式，得到对具体提议的确认后写入清单并启用。

提交宿主登记、插件清单、源文件、锁文件、共享产物和扩展根 `.gitignore`。管理入口维护忽略文件的框架段，宿主可保留自己的规则。已跟踪文件、来源和宿主手工资料受保护。其他 clone 拉到整包停用后，下次正式准备会撤下无在途占用的受管本地产物。插件被删除后，本地产物仍受忽略。已删除包只剩可识别的受管忽略文件时，下次管理操作（含查看）或正式准备请求会清理目录并报告结果。合法安装同名插件时，也可先清理符合上述条件的本机残留再导入，结果列在回执的 `cleaned` 中。含跟踪文件、手工资料、宿主改写或有效在途引用的目录保留。

## 5. 怎么自己验证？

准备一个已初始化、集成目标发布件的宿主。在宿主新建一份需求原件 `design-notes-requirement.md`，例如写明“订单查询页须显示最近三条订单，排序以提交时间倒序；离线能否展示历史订单待确认”。下列命令从宿主的 `framework/harness` 执行，把 `<宿主根>` 换成宿主绝对路径。可用上面的独立来源目录替换命令中的随包样例。

```bash
npx ts-node scripts/extension.ts inspect --project-root "<宿主根>" --json
npx ts-node scripts/extension.ts install "../docs/operations/samples/design-notes" --no-enable --project-root "<宿主根>" --json
npx ts-node scripts/extension.ts enable design-notes --project-root "<宿主根>" --json
npm run check:component-blueprint -- --project-root "<宿主根>" --blueprint demo --requirement-source design-notes-requirement.md --prepare-design --json
```

首次检视应列出宿主支持的时点。只安装回执显示已安装未启用。启用后，准备输出的 `extension_preparation.bindings` 应含 `guide` 和 `note`，知识正文在 `knowledge` 中，超出内联预算时提供回读路径。

在宿主 Agent 中发起 `/component-design demo`，说明「请以 `design-notes-requirement.md` 为需求原件创建蓝图，授权在 `demo` 的蓝图目录写入首稿和本次核对记录」。若客户端仅提供自然语言入口，请它按 `component-design` Skill 执行相同请求。直接作者按正常入口取得准备结果，受管作者读取正式签发的同一输入。验收时核对笔记中的约束来源、离线问题，以及作者原交回中上文两条 `extension-result`。持有已签发受管请求 ID 时，用 `extension inspect design-notes --request "<请求ID>" --json` 查询交付和已取得的交回证据。

```bash
npx ts-node scripts/extension.ts disable design-notes --project-root "<宿主根>" --json
npm run check:component-blueprint -- --project-root "<宿主根>" --blueprint demo --requirement-source design-notes-requirement.md --prepare-design --json
```

再次准备应撤下两条绑定，旧笔记仍在。动态版本可以移走一份本地产物，再发一次正式准备请求核对是否恢复。只读校验报告当前状态，查看还可报告残留目录清理。检视中的 `available`、`scheduled` 和 `evidenced` 分别表示资源可用、配置已调度和已有实际证据。

## 版本与存量接入

框架 3.1.0 使用按包的 `schema_version: "2.0"`，宿主和插件分别用 `kind: host` 与 `kind: plugin`。扩展清单、workflow DAG 和 lifecycle hooks 的版本各自演进。已登记绝对来源路径的 2.0 导入包可以直接从新目录升级。3.0.0 的平铺 1.0 以及早期内测布局按 [迁移说明](../../MIGRATION.md) 手工接入。采用 2.0 旧数组格式的内测包由提供方改为路径映射并更换版本，宿主从新版所在目录升级。旧数组裸 Skill 重装会保留现有清单和入口并提示先卸载再安装。

[管理 Skill](../../skills/project/extension/SKILL.md) · [扩展概念](../concepts/extensibility.md)
