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
| `bindings.<绑定ID>.validation_inputs` | 仅 story.validate@1 可选 | — | 正式专业校验实际依赖的包根相对确切文件路径数组，宿主核真实普通文件和摘要。 |
| `bindings.<绑定ID>.enabled_by_default` | 可选 | `false` | 插件首装并启用时采用的绑定开关，Story 成文规则和正式专业校验必须由宿主显式启用。 |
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
| `story.validate@1` | 本单显式采用的专业校验在原生收件及身份核对后、独审或正式签收前检查当前稿件和正式依据。 | 项目，省略 `phase` | 原请求出版协调器（直接或受管入口，只读） | `hook_script` |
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

### 工程独立核验的共享知识

宿主在现有 `project.entry@1`、`component-design.before_discovery@1` 或实际相关工程阶段的 `feature.before_phase_work@1` 中选择的 `kind: knowledge`、`knowledge_file` 可作为工程事实、术语和规则原件，在本单授权内供设计作者和独立工程角色查阅。提供方应把共享原件与仅供作者使用的写作和动作指导、私密输入分开；例如公共付款恢复规则放工程 knowledge，作者的执行方式留在相应 Skill，Story 专用审读方法沿 `story.review@1`。已有工程原件保持原来源权威，安装或启用知识本身不授予读写或平台权限。

这项只读交接由原有角色在实际签发中消费，不增加时点或阶段：

| 当前实际角色 | 共享知识范围 |
|---|---|
| 初次独立用户预期 | 只依据原用户来源、实际参考附件和用户明确指认的规范，维持原始承诺编号与权威链。宿主默认扩展知识不进入该首签 |
| 同版设计独立对照（含实际设计修复发布后的必要复核） | 共同查阅项目入口、设计前知识及当前相关工程阶段的动笔知识。实际范围包含工作流中适用的 coding、review，按原请求选定阶段及正式设计验收等真实依据再确定相关 UT、testing 等 |
| 单结果、CU 工程独核及父层组合 | 同样的项目/设计公共知识，加当前实际施工与检查所涉工程阶段的动笔知识。普通施工含 coding 与实际适用的 review；按已有工程义务和本次实际选择的工具纳入其关联阶段，允许调用的全部工具集合不直接决定检查范围。当前组合及只核验按各自实际职责判断，父组合不凭空附加 coding 或普通通读；免 Story 的工程请求也沿这一范围。原本无需独立调用的特别简单直改不额外增加核验角色 |

独立签发由 loader 解析宿主实际启停、有效时点覆盖和当前资源，形成 `extension_verifier_knowledge` 只读材料。项目入口生成的静态索引用于导航，当前独核依据仍按真实宿主选择和签发确定。以下展示其中的可用条目，实际值由现有签发入口取得：

```js
{
  extension_verifier_knowledge: {
    phases: ['coding', 'review'],
    host_manifest: 'doc/extensions/manifest.yaml',
    host_status: 'usable',
    bindings: [{
      ability: 'finance-guidance', version: '2.0.0', id: 'coding-guidance',
      plugin_manifest: 'doc/extensions/finance-guidance/manifest.yaml',
      at: 'feature.before_phase_work@1', phase: 'coding',
      selected: true, enabled: true,
      path: 'doc/extensions/finance-guidance/rules.md',
      resource_sha256: S,
      summary: '付款恢复及错误码规则'
    }]
  }
}
```

`S` 是当前实际原件的完整 SHA-256。`phases` 是实际签发范围，`host_status` 可为 `absent`（无清单）、`usable` 或 `unreadable`，可定位时带清单路径及实际诊断。`selected` 表示宿主真实选择，`enabled` 表示该项在本次核验中具备可用原件。启用且经原有读取界核准的知识附实际原件路径及摘要；已选但不可用的项保留实际诊断；停用项供辨别选择状态及原件是否仍纳入依据。无插件或有效空集合可以核实，与清单不可读或局部知识不可用不同。实际项目的共享原件按当前角色和阶段筛选，无须作者先在蓝图登记，无须扫描其它目录或把原有作者 `extension-result`、提示、自评、动作、MCP 声明及 Story 专用知识送给独立方。该交接不运行包激活、准备、清理或其它脚本。

独立方沿真实只读能力回读原件并判断适用性、实际差距及关闭条件；知识索引只证明已提供实际查阅定位，不能证明已经理解或产品已满足。知识仅在确属实际要求或已有工程约束时影响核验。可选或不相关知识不增加门禁，确需而无法取得的原件按原核验缺证办理。已有用户承诺和真实反例保持原有事实依据。

施工独核的编号判词可在原 `evidence` 中引用本次已签且启用的知识原件，以 `路径#L12-L14`、`路径#实际逐字内容` 或 JSON Pointer（如 `路径#/rules/0`）定位。协调器核当前知识选择、包版本、签发路径和原件摘要，再按真实内容核具体定位，通过的辅助规则依据在判词中记录为 `knowledge_evidence`。它不能替代当前候选的实际产品观察、受管工具实跑、测试结果或原用户承诺的证据。宿主和插件清单的路径及启停信息用于定位来源和选择，清单原文不属于此次已签知识内容；未签原件或不能核实的引用不能作为正式观察。

设计对照如发现具体工程规则差距，优先关联受影响的既有用户预期编号；确无该编号时，在该独立回报中以 `knowledge_findings` 提供当前已签原件和实际设计差距，例如：

```js
{
  knowledge_findings: [{
    knowledge_ref: {
      path: 'doc/extensions/finance-guidance/rules.md',
      sha256: S
    },
    design_ref: '<当前设计实际位置>',
    difference: '恢复失败时缺少规则明确要求保留的错误码 E1。',
    close_condition: '核对当前实际规则和适用范围，设计明确保留 E1 或给出可核实的不适用依据。'
  }]
}
```

该条真实发现沿原有权作者的反馈办理，实际签发与交回关联原独立对照的 `comparison_invoke_id`；不创建用户承诺编号、改变已有 CU 归属或赋予新的设计写权限。原作者可调查、修正或有据提出不适用。实际设计修复正式发布后，当前有关联已选工程知识时，将真实修复发布时的版本和产物摘要记录为既有 `basis.design_repair_publication` 的一部分，核当前设计与原对照的适用性，必要时由同一现役独立角色复核。普通作者交回不凭空产生新的正式修复发布事实；已送达且仍适用的意见沿其原处理结果消费，无真实新依据时不反复派评。旧设计质询原件继续按其实际历史身份和已签原件读取；本机制不恢复已退役的全卷或修复质询调度。施工核验仍使用原编号判词和通读缺陷的反馈形状。

当前独立判断按实际角色范围、相关有效选择、包版本和原件摘要复用。同文件名换内容、从无相关知识到实际启用、从启用到停用、相关原件不可用或在途换版，都须复核受影响的旧结论。纯 Story 开关、无关阶段或绑定、清单的无关编辑不触发相关工程复核。真实在途管理继续遵守现有签发和占用约定，实际相关变化使旧交回不能代替当前判断；可核历史原件和用户订正仍保留。工程知识版本与产品候选身份分别核对，已有有效施工、测试及设备原件按实际适用范围复用。只读状态可报告当前知识适用性缺口，不签发新工作；尚在办理的原请求沿原有责任方重核，已正式完成的历史 Goal 保留当时事实，当前结论因知识变化失去适用性时返回 `next_action: new_request`。用户需要新交付时按新需求办理。

### 设计单据与 Story 的脚本接口

通过 `/extension install <本地包目录>` 登记。取材提供方使用 `component-design.before_source_binding@1` 的 action。Story 写作用 `component-design.after_design_completion@1` 的 knowledge 声明本单 `document`，例如 `AR/story.md`。路径相对 Maison 按原请求确定的 `output_root`。知识指向包内 Markdown 写作说明，可链接包内模板。归档是同一时点的单独 action，纯本地稿只需写作知识。

宿主采用企业成文规则时，提供方另声明 `story.publication_requirement@1` 的 action，其初始开关关闭，须由宿主明确执行 `extension enable <插件ID> <规则绑定ID>`。该规则按已核原请求和实际规模判断本地成文义务及独审要求。没有采用规则时沿原用户要求。准确选中本单提供方后，规则结果由同一个原请求复用，多 CU 不重复判断。用户明确不要稿与必交规则冲突时沿原请求澄清，只有用户明确授权同单归档才允许新外写。只取材不执行规则或写作。

所有上述 action 的 `ref` 指向包内普通 `.mjs`，Story 知识指向包内 Markdown 文件。专用时点只能由其相应的原请求消费者调用，宿主不得覆盖到其他时点。现有 `component-design.before_discovery@1` 继续在来源与写集绑定后向设计作者提供原有知识和适用动作。

脚本通过默认导出接收标准输入的 JSON 对象，可以异步返回一个 JSON 对象。脚本工作目录为插件根，runner 设置 `MAISON_EXTENSION_ROOT`。取材及归档沿宿主环境取得本次获准的平台能力。成文规则、本地专业工具和正式专业校验仅取得运行所需的系统环境变量，例如 PATH 和系统临时目录。作为受信任的宿主包代码，成文规则和正式专业校验只读取本次事实并返回判断，不访问平台、不改项目文件。普通宿主进程的环境变量限制与文件变化检查不构成 OS 进程隔离。stdout 由 runner 写单个结果，脚本日志、原始异常与凭据不可进入项目材料和回执。

Maison 为每次此类脚本子进程设置 30 分钟（1,800,000 毫秒）的防挂死兜底。原请求有更早的绝对截止时以该截止为准，收到取消时中止脚本。默认兜底到期时返回 `waiting`，原因为 `action_timeout`。扩展宜为每次网络请求设置独立超时，远端平台不可达或缺少所需条件时，及时返回 `waiting`、脱敏的 `reason` 和 `unlock_condition` 并退出，由 Maison 从原请求恢复。管理器在脚本执行期间保留本包资源，脚本退出后可继续清理或升级。

| 时点 | 输入 | 成功结果 |
|---|---|---|
| 取材 | `project_root`、`plugin_id`、`locator`、`request_ref`、`blueprint_id`、`component_id`、`material_dir` | `{status:"success", materialization, material_sources, publication_sources?, remote_baseline?}`。清单及材料位于指定批次目录，辅助材料缺失可返回 `missing_materials: [{kind, reason}]`。远端写前基线用 `{revision, sha256}` |
| 成文规则 | `project_root`、`request_file`、`subject_id`、`source?`、`scale`、`intent`、`user_messages`、`source_refs`、`material_sources`、`publication_sources?` | `{status:"success", required, review_required, display_required?, reason, rule_refs}` |
| 正式专业校验 | 下方当前稿件、来源、实际适用范围及 `scope_sha256` | `{status:"success", scope_sha256, validation}`，其中 `validation` 是当前受验对象的实际业务检查结果 |
| 回传 | 下方归档载荷及运输字段 `operation_id`、`project_root`、`output_root`、`receipt_path`、`recover_only` | `{status:"success", receipt}`，其中 `receipt` 指向指定路径的脱敏读回回执 |

除 `project_root` 外，传输中的文件路径相对宿主项目。成文规则的 `scale` 可为 `trivial`、`small`、`medium`、`complex` 或 `unknown`。`intent.publication` 分为 `unspecified`（用户未提成文）、`none`（明确不要稿）、`local`（明确要本地稿）及 `archive`（请求同单归档）；`intent` 携带当前已核控制，`user_messages` 为真实原话 `{id,text}`。`source` 在外部请求中携带已核 `plugin_id` 和 `locator`。规则返回布尔值 `required`、`review_required`，以及说明和非空 `rule_refs`。可选布尔 `display_required:true` 表明本单已生效的整稿独审还需核实际图示呈现，与原采用规则出处一起保留；省略或为 `false` 均不增加这一规则义务，用户真实要求仍有效，该项不单独触发成文或独审。`rule_refs` 指向包内相对路径或已核宿主项目相对路径，可含定位用 `#` 片段。`required:false` 表示本单适用规则且可免交。缺少规则事实或原件时返回明确待续条件。提供方不得改变档位或用户权限。

#### 取材用途、成文原件及换版

取材 action 在本次 `material_dir` 落盘后返回真实项目相对路径。正式需求在 `materialization` 中登记，工程辅助输入放 `material_sources`，仅供业务 Story 查阅的文件另放可选的 `publication_sources: string[]`。例如正式需求的固定阅读件可由物化清单引用，可用的工程图属于 `material_sources`，仅供成文的大 Word 原件和出版旁图属于 `publication_sources`。

```js
return {
  status: 'success',
  materialization: `${material_dir}/materialization.json`,
  material_sources: [`${material_dir}/reference.png`],
  publication_sources: [`${material_dir}/enterprise-original.docx`],
};
```

专属路径按实际同批取材目录内的普通文件及原角色核准，路径去重，工程与出版专属声明发生冲突时给出具体原因。原请求的 `external_source.publication_sources` 保存框架读得的 `{path,sha256}[]`；当工程受理批次与后续出版批次不同，`publication_batch: {path,sha256}` 标识出版批次的物化清单。工程 `materialization_sha256` 仍表示已受理清单和工程材料的身份。外部取材准备结果中供消费者读取的 `publication_sources` 为项目相对路径数组。成文规则依据业务需要读取已核专属原件；其实际输入变化按原决定复核。

本地原请求中实际指认的参考图片也按文件纳入成文依据，例如“参考图：doc/req/a.png”“修改 src/title.ts 布局参见 doc/req/a.png”“像素级还原 doc/req/a.png”。由原生用户消息、有效补充、既有参考图解析及真实路径角色共同核定。同句中改动目标与参考图按各自用途处理，修改范围限定只继承给直接并列的路径；“参考 doc/req/a.png，但不能修改 doc/req/a.png”保留其只读参考身份。本单采用写作知识的正文及 `write_paths` 指定输出范围，其中未明确作为参考的点名文件按成果办理，生成后仍为成果；明确指认为输入的文件保留其来源身份，与实际写域重叠时给出冲突。已受理参考图的路径和实际摘要由协调器记录在原 `publication.json.reference_images`。未点名的同级图片、非参考的随口提及、输出或修改目标、已排除或未经授权的路径不因所在目录而取得成文权限。首次仅提及、尚未找到且无明确必需依据的文件由出版摘要的 `source_notices` 提示实际缺口；明确必需或已受理的原件丢失时保留出版待续条件，已有成文义务继续有效。

仅供成文的原件保持只读，按实际文件路径与字节摘要绑定到当前 `basis`、作者和独立读者输入及适用本地工具的 `read_paths`。支持的实际参考图按现有适配器的图像输入方式提供，SVG、GIF、BMP 等当前原生图像输入不支持的参考文件仍作为有内容摘要的只读原件提供，`source_notices` 提示使用获准的可靠查看方式；不能读取实际必要内容时才按审读缺证处理。大 Word 可由有权角色直接查阅，配套提供可核对应版本的固定阅读件；不将该专属原件加入工程独立文本预期、验收条目或工程 `material_sources`。实际阅读能力不足时保留具体缺证条件。若原件也承担工程真实要求，按原工程来源和检查办理。

出版来源缺失或换版时，当前稿件及其相关成文规则和审读结果须重新核对，已有效的工程事实按实际用途保留。无 Goal 的直接办理若缺外部取材原件，续办命令指向同一原请求的 `--prepare-source --request-file <原请求路径>` 重取；本地指认的原件缺失则在原路径恢复实际文件或受理真实用户更正后续原交付命令。仍在办理的 Goal 随原 Goal 续办。准备输出中的 `publication_gap` 报告外部出版来源缺口；只取材在实际取材未齐时报告待续，普通工程可继续无依赖的已授权工作。普通只读查询不发平台动作。

重取时此前已受理的出版原件须按各自批次内的实际相对位置逐项交回核对，含经真实来源验证后转入工程辅助材料或正式工程条目的原件。同一批内相对位置可以返回新版字节；总数相同或没有依据的改名不能代替原位置的交付。仅漏报部分原件、未交任何原件或工程内容同时更新均不能静默清除旧出版依据。当前需成文或只取件时严格待续，保留此前已受理的原件及批次身份；当前明确免稿而因工程原件失效必须重取时，可以先受理已核实的新工程批次，保留原出版原件及批次和未解决的出版缺口，继续免稿工程。此后真实用户改为需要 Story 时沿原取材补齐实际原件。重取后若新旧工程原件、正式来源身份及角色保持一致且旧工程原件可核，保留工程受理批次，只更新本单真实的新出版批次。工程事实发生实质变化时沿原来源重绑及相应复验。已经正式完成的历史 Goal 保留交付时的事实，当前出版结论不再适用时返回 `next_action: new_request`；可恢复原交付原件后只读核实历史结论的当前适用性，需要重新交付新版本时由用户发起新需求。

业务正文可以普通 Markdown 链接指向实际已核成文来源，原件按相对正文的路径定位，例如 `[原件](../references/enterprise-original.docx)`。这种来源链接不产生正式资源、编辑源或外发附件义务。真正内嵌的图及需归档的件沿既有 `write_paths`、必要编辑源和应传子集，确需副本时使用获准输出范围。仅出版原件变化且应传正文与附件集合仍相同的有效读回可以复用；未知远端结果先按原操作对账。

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

`ready.resources` 只申报按声明属于正式交付的资源。例如将本单已签且实际存在、通过物理文件核验的制作图源或生产查看件误列为正式资源时，若没有原本须优先拒收的其他错误，协调器保留实际文件，按原生收件差距交回作者统一核正资源分类及交回关系，并一并交回本次发现的其他可修差距，待实际修正后再接收。文件角色以已采纳的 `delivery` 用途为准。同批存在未声明路径、缺失制作件或异常物理路径时仍按原边界拒收，不因纠错成为合法资源。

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

### 原生收件纠错与正式专业终稿校验

作者交回 `ready` 后，协调器核实际正文、资源、必要编辑关系、引用及本次授权写窗。由收件检查产生的缺正文、断链、声明内缺件、缺必要编辑关系等实际可修差距，保留问题、原件位置和可核关闭条件，沿原作者的真实调用接回。无效新稿不能成为有效 `draft`。已有稿件和资源保留；原会话不能恢复时携完整问题和仍有效的原件按原授权重建同角色。程序或运输故障、来源失效、实际越权或身份冲突按各自条件处理。此前独立反例仍须按原问题核实关闭。

本次正文能够安全核读时，协调器一次汇总实际可修的断链，按相同规范化目标和相同引用义务去重，保留各项实际链接、可安全确定的目标位置及可核关闭条件。普通来源链接与嵌图等正式资源引用按各自适用范围核对。其他可修收件差距不遮蔽已经发现的断链，实际越权、身份冲突和不可核快照等仍按原边界优先拒收。修复部分问题后核末版仍未解决的引用。

宿主需要对当前末版正式检验专业条件时，可在同一 Story 提供方声明 `story.validate@1`。该专用本地 action 默认关闭，须经宿主显式启用具体绑定；首装不得声明默认开启。真实已采用的同单检查不能因中途停用或缺文件而自动免除，按该义务的实际续办条件处理。多个已选校验绑定须澄清唯一正式入口；包可自行组合实际检查。未采纳、其它包、免稿和只取材不引入正式校验。

```yaml
story-validation:
  at: story.validate@1
  kind: action
  ref: scripts/validate-story.mjs
  enabled_by_default: false
  validation_inputs: [rules/checks.md, scripts/check-acceptance-coverage.mjs, scripts/simulator.mjs]
```

可选 `validation_inputs` 仅供该时点声明影响实际检查的包根相对确切文件，例如规则、共享实现；要求可读普通单链接文件，不接受目录、链接、通配或越界路径。宿主核实际路径及摘要，提供方须声明全部影响结果的包内输入；自包含脚本可以省略。作者可通过既有专业工具按需自查。正式 action 由协调器在原生收件和实际身份核验通过后、整稿独审或正式本地签收前，对当前末版执行，并在恢复、最终签收和获准外写入口核结论适用性。作者漏调自查不会取消正式检查，也不会单独作为稿件错误。

下面是短设计已正式绑定适用验收编号的输入形状。实际路径相对宿主工程，`S` 表示对应文件或范围的真实 64 位 SHA-256。

```js
const input = {
  project_root, plugin_id, request_file,
  basis,
  scope_sha256,
  rule_refs: [{path: 'doc/extensions/design-story-example/rules/story-policy.md', sha256: S}],
  validation_inputs: [
    {path: 'doc/extensions/design-story-example/rules/checks.md', sha256: S},
    {path: 'doc/extensions/design-story-example/scripts/check-acceptance-coverage.mjs', sha256: S},
    {path: 'doc/extensions/design-story-example/scripts/simulator.mjs', sha256: S}
  ],
  sources: [{path: 'doc/req/payment.png', sha256: S}],
  acceptance: {kind: 'bound', ids: ['AC-1', 'AC-3']},
  document: {path: 'doc/features/demo/AR/story.md', sha256: S},
  resources: [{path: 'doc/features/demo/AR/figures/payment.svg', sha256: S}],
  editor_sources,
  view_paths: [{path: 'doc/features/demo/AR/story-src/views/payment.png', sha256: S}]
};
```

输入的 `basis`、正文、资源、编辑关系和查看位置来自本单真实出版依据及当前实物。`sources` 含仍有效的责任方答复所指的可核实证，`rule_refs` 保留原件定位片段，`view_paths` 列当前实际存在的查看件及其摘要。微型无正式蓝图编号时为 `acceptance: {kind:'none', ids:[]}`；短设计使用原 request 正式绑定的实际适用编号；完整设计或原单仅具正式来源而无单独绑定编号集合时为 `kind:'from_sources'`，提供实际正式来源和 `current_scope_items` 供项目规则确定范围。应有依据缺失与经核实确无适用项是不同的结果。

正式检查的程序运输与业务结果使用不同字段。收到有效的执行回报示例：

```js
return {
  status: 'success', scope_sha256,
  validation: {
    status: 'findings',
    applicable_acceptance_ids: ['AC-1', 'AC-3'],
    checked: ['acceptance-number-coverage'],
    evidence_refs: [rule_refs[0].path, document.path],
    findings: [{
      kind: 'counterexample',
      problem: '末版正文缺正式 AC-3',
      evidence: [document.path, rule_refs[0].path],
      close_condition: '正式正文实际覆盖本次适用 AC-3'
    }]
  }
};
```

业务 `validation.status:'pass'` 须按当前实际适用范围给出编号、检查项、可核依据和空 `findings`。`bound` 的适用编号与正式绑定集合一致；`none` 表示本单无正式验收编号，`applicable_acceptance_ids` 必须为 `[]`，项目已采用的其他实际适用专业检查仍须执行，并在 `checked` 列出相应实际检查项。`from_sources` 用非空 `scope_reason` 说明实际确定的范围及来源。确无适用检查项时允许 `checked:[]`，须返回明确 `no_applicable_reason` 和实际 `evidence_refs`，例如规则只核正式编号时本次无蓝图的微型稿确无编号适用。编号、检查项及依据列表中的值应非空并去重；引用必须是已签的实际项目相对路径或其中可核片段。外层 `scope_sha256` 关联协调器的实际受验输入；字段回显本身不证明检查完成。脚本启动成功、退出 0、无效结果或空回报均不足以正式签收。

业务的实际反例随具体 finding 交原作者调查、修正及重新收件；校验只发现 `missing_evidence` 时保留待证结果，先补实际原件。混合结果保留完整专业结论，将其中的实际反例交作者，修复后继续核尚缺证据。缺资料、超时、取消、异常或无法识别的返回沿现有 runner 待续方式报告真实条件。规则或适用依据确有问题时，作者可按原 `needs_owner` 及同单处理答复交有权责任方据原件订正，随后复核。旧独立图义问题不因专业检查通过而关闭。

收件和正式专业校验发现的机器差距按同一原请求的实际问题及作者已获处理机会判断续办。原稿、问题及事实不变时，维持一次实际处理后快速暂停；改稿但连续两次实际处理仍无相关净改善时，也沿原 `no_progress_guard` 暂停。首次发现只送达问题。改无关文案、更换未解决目标或反复回退不能视为改善。经核未解决项实际减少、必要文件或关系变得有效，或出现新的相关依据及有权责任方事实时，沿原授权和截止继续。处理机会跨收件/校验、现场交回、进程重启及接管保留；相同可信交回不重复计入。等待结果保留原作者调用 ID、实际 findings 和续办条件，暂停原件与有效事实均无变化时查询或重复续办无需再派作者。这是机器返修的无进展处置，独立审读的实际业务意见、缺证及已有未知归档操作仍各沿原契约办理。

检查动作在本单当前正式只读范围运行，不取得业务写域、平台凭据或归档权限。协调器核实际输入与结果、脚本及已声明的依赖身份和保护文件变化；修改验收对象或越权后的结果不可使用。采用身份及正式检查结果（当前作用范围、脚本和实际依赖身份及业务判定）记录于原 `publication.json.validation`，由实际收件或专业校验产生的当前机器差距、作者关联和实际处理情况记录于 `correction`，均由协调器维护。规则仅要求结果时，提供方可核实际同版的等效证据后回报正式判断；规则指定必做程序动作时须取得该动作针对当前版本的实际执行结果。仍适用的同版结论可复用，稿件、必要资源、实际依据、采用规则、脚本或已声明依赖变化时重核受影响结果。普通查询不执行校验动作。正式专业检查和独立审读各按自己的实际判断范围核对，只有全部适用条件满足且有明确同单授权才能归档。已有远端结果未知时先对账原操作，应传集合及正文不变可保留仍有效的实际读回。

### 整稿独立审读与实际问题回送

`story.review@1` 的 knowledge 指向包内独立审读说明。只有用户真实明确要求或宿主已采用的成文规则返回 `review_required: true` 时，原请求才有 Story 独审义务。本单采用的写作知识与审读知识须由同一选定提供方给出，独审时需要该包唯一启用且可用的审读 knowledge。缺少条件时保留待续问题。已有设计核验只有确实覆盖当前 Story 的正文、必要资源、业务依据及审读范围才可复用。

Maison 按当前成稿、实际必要资源和可查看原件签发独立角色。读者直接对照原话、当前有效业务依据及真实工程/专业成果，不取得业务写域或专业作者的原生会话。宿主可在 `framework.local.json` 通过现有 `independent_verifier` 选择独立模型，未配置时使用本单冻结的可核模型身份。实际签发的独立模型身份随本单保留，已经使用纯文本独立读者的请求不会因修改本地配置自动切换读者或取得视觉能力。支持独立只读的 adapter 使用其实际只读工具/沙箱，既有可核只读写窗仍按实际适用条件验证。同一整稿、依据、知识和审读范围的适用结论可复用，正式本地签收或首次外写须取得本次适用的独立结论。

图示审读先确定当前哪些对象需要核业务含义、哪些另需核实际呈现。用户明确指向本单 Story 图示的查看要求和已采用规则中的硬要求进入当前审读范围并保留出处。引用的例子、否定或有效撤回的要求、无关图片及应用真机验收不自动增加 Story 显示义务。可可靠识别的实际 Mermaid 围栏、内嵌 SVG 和正式图须覆盖到实际对象；ASCII 等文本图由独立方据实际内容说明，普通代码示例和普通来源链接不自动成为需目视的图示。当前 Mermaid 自动定位沿用正文 Markdown 围栏解析，开启和结束围栏的行首至多缩进三个空格。列表内更深缩进的围栏未纳入自动图块登记，独立方仍须依据实际原件核相应业务。

若业务关系能直接从当前最终表达核清，例如内嵌 Mermaid 中的节点、边、条件和方向，读者可以按实际文本证据核语义并说明未实看的呈现范围。另有明确视觉还原、裁切、遮挡或关键信息只能从画面取得的要求时，须取得对应实际显示。单独派生 SVG 或位图等正式成果须核当前交付物与编辑源的一致性，编辑源正确不足以证明实际派生图正确。已知具有图像能力并有可辨认对应对象的同版显示入口，或已核该入口的原生读取成功时，须提供影响业务理解的标签、箭头、布局等实际观察，并据实指出反例。

实际图像能力与作者能力分别核对，依据本次独立模型可核的冻结输入声明、当前实际原生输入、已获准的真实只读工具及实际所见，区分明确的文本限定、图像能力和未知。实际已送达或成功读到的同版图像须与具体所见对应；没有可核原生读取事件时，可按本次实际签入的相应同版图像输入和独立方具体观察核实其报告，报告不会变成原生读图记录。明确为纯文本能力时，工具取得图像也不能成为读者实看；已证实读取失败的该入口不能作为观察依据，仍无可核显示时保留必要缺证。单纯描述、路径、日志或摘要均不能补齐缺失观察。仅有 SVG 源文件路径及文本不表示已核其实际显示。无需为了核可读的语义而默认生成位图或调用额外服务。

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

纯正文独立通过仍可返回 `{"status":"ready","findings":[]}`。含图的通过结论在原 `status`、`findings` 之外以 `observations` 记录实际审读依据，每行的 `subject` 指向当前对象，`basis` 为 `source` 或 `display`，`evidence` 为本次可核原件定位，`finding` 说明具体核对关系或所见、未观察范围及理由。正文实际 Mermaid 图块以 `文档路径#mermaid-1`、`#mermaid-2` 等定位，实际内嵌 SVG 以 `文档路径#svg-1` 等定位，独立正式图以项目相对路径定位。需要同时核源和显示时可分行说明，整稿仍只有一个结论。例如业务关系是唯一适用要求的内嵌图：

```json
{
  "status":"ready",
  "findings":[],
  "observations":[{
    "subject":"doc/features/ar-123/AR/story.md#mermaid-1",
    "basis":"source",
    "evidence":["doc/features/ar-123/AR/story.md#mermaid-1"],
    "finding":"当前图定义受理指向待确认，与正文条件一致；未目视排版，本单仅核业务关系。"
  }]
}
```

`evidence` 可以使用本次已签文件的普通业务片段，例如 `doc/material/payment-interface.md#查询原交易`，按文件部分核实际原件身份。当前正文的 `#mermaid-N`、`#svg-N` 必须指向真实登记的图块，行号定位须在当前正文实际范围内。ASCII 等正文文本图可用实际正文及普通片段说明，仍须逐项核已登记的必需图对象。显示依据须指向本次同版图像文件的确切路径。无法核实的引用由协调器在补交条件中明确列出。

正式成图的源观察须涉及当前实际交付物，派生物还需核实际对应编辑源。显示观察须涉及本次授权的同版实图或可靠显示入口。如果同一份已签查看材料呈现多个图对象，且无确定单图对应位置，读者应逐对象报告可区分的具体所见。协调器核实际独立交回、可可靠识别的对象覆盖、已签依据及其当前性和依据类型。裸 `ready`、错对象或仅核语义而遗漏适用显示要求均不能签收、复用或触发首次外写。当前受验范围及结论保存在原 `publication.json.review`，相关正文图块、正式资源、编辑源、查看材料、原件、采用规则或审读知识变化时重核适用性。无关缓存、与原已核事实无关的模型变更不因此推翻适用结果。

存在实际反例返回 `needs_owner` 和完整 `findings`。仅缺必要证据时返回 `waiting`，每条 finding 的 `kind` 为 `missing_evidence`，例如必须检查遮挡却无法取得当前显示，并注明实际所见、缺失原件及关闭条件。已由当前可核图示定义确认的相反分支应立即交为实际反例，即使另缺必要显示。混合反例与缺证一次完整返回；有效的反例或缺证交回可独立处理，不要求先有全部正向观察。

独立方可信 `waiting` 纯缺证时保留现稿及具体未取得的必要观察，缺口及当前依据无变化的查询或重复续办无需再次派读者，也不会重派作者。恢复本次已签查看原件、补交实际同版显示材料或新增可核事实、运行时可核的独立查看能力恢复均可沿原请求复核。含图 `ready` 缺少适用观察说明属于回件不全，协调器自动携准确缺项续问原读者一次。仍不全则保存原回件并等待，此后明确再次办理原直接交付命令或恢复原等待中的 Goal 可再给一次补交机会；普通只读查询、现场自动交回推进及重复回放不重置机会。原截止、取消、权限及独立身份核验继续生效。

作者交回需要原责任方处理或独立方交回纯缺证时，原请求入口取得 `feedback_invoke_id`、`findings`、`request_file` 和实际续办命令。实际处理人可在直接入口以 `--deliver-publication --request-file <原请求路径> --publication-response <JSON> --json` 携带本次处理说明及可核项目相对原件。补图的回报指向本次有权取得的真实同版查看件，经签发和当前性核对后进入独立方只读输入，既有正式资源的交付和归档集合仍由宿主声明决定。

```json
{
  "feedback_invoke_id":"<本次实际反馈调用ID>",
  "explanation":"已核接口原件，重试是查询原交易而非再次扣款。",
  "evidence_refs":["doc/material/payment-interface.md#查询原交易"]
}
```

该说明通过原 publication 记录送回同一作者或适用读者。提交说明不代表实际问题已经关闭。真实业务依据、正式授权、截止及已有工程工作继续沿原请求核验。有可恢复的原生会话时按实际同角色会话和冻结身份续接，其他情况携已有正确稿件与完整新旧反馈重建同一专业任务。无 Goal 的直接命令中 `waiting`、`needs_owner` 返回非零退出状态并完整回报本次待续事项，具备正式成果的成功返回零。已由 Goal 承接的原请求返回其准确续办入口。直接命令提交的原责任方补答由同一原 Goal 的有权负责人作为调查输入接收，完成必要工程复验和有权交回后才能用于关闭问题；独立审读补证由原 Goal 的独立角色沿原权限实际核对。

用户有效撤回可选成文义务且已采用规则无冲突时，本单旧 Story 反馈保留为历史记录，停止因此引起的作者、读者和责任方调用。已经由工程的独立核验确认的未满足义务仍沿原工程责任和事实处理。

### 原请求 Story 只读状态查询

插件或宿主主 Agent 已持有本单原请求的 `request_file` 时，可直接查询当前 Story 是否仍适用原独审通过结论。在宿主工程根执行：

```sh
npm --prefix framework/harness run --silent check:component-blueprint -- --project-root "<宿主工程绝对路径>" --request-file "<项目相对的原请求路径>" --publication-status --json
```

此独立只读模式由原请求核定实际主体，即使微型请求没有物理蓝图，亦无需预知蓝图 ID、Feature、Goal 或模型。可传已有 `--framework-root` 指定框架位置、`--blueprint` 校对主体。`--blueprint` 不能改变原请求归属。单次须指定一个实际属于本项目的 component-design `request.json`，它的 `--request-file` 参数为项目相对路径，不含 `..` 段；不得与取材、准备、交付、生成设计评审稿、补答、更新材料或专业工具等其它模式混合调用。原请求及其必要原生来源须在当前宿主环境可核实，归属不一致、非法路径或原件不可读按实际情况报告。

成功查询退出码为 0，JSON 标准输出为一个对象。例如同单原查看件被同名旧版替换，而历史独审判词仍为 `ready`：

```json
{
  "status": "OK",
  "request_file": "doc/reports/request/example/component-design/request.json",
  "blueprint_id": "example",
  "publication": {
    "required": true,
    "complete": false,
    "reason": "当前稿件缺少适用的独审通过结论。",
    "review": {
      "required": true,
      "verdict": "ready",
      "current": false,
      "reason": "当前稿件或审读依据与上次通过的范围不一致。"
    }
  }
}
```

`request_file` 为核定的实际项目相对原请求路径，`blueprint_id` 为从原请求绑定或合法设计目标核出的主体。无 Goal 时也按该原请求读取，不查找其它运行。

| 字段 | 用法 |
|---|---|
| `publication.required` | 原请求当前已受理范围有无 Story 交付义务。 |
| `publication.complete` | 当前本地可核的整份 Story 交付是否完成，计入适用的正式校验、独审及已授权归档的本地读回回执。已核实免稿时可为 `true`。 |
| `publication.review.required` | 本单成文范围内是否有已生效的整稿独审义务。 |
| `publication.review.verdict` | 已保存的最后独立判词，`ready`、`needs_owner`、`waiting` 或无记录的 `null`，包括尚不完整的历史 `ready`。 |
| `publication.review.current` | 本单确须独审且已有完整通过结论能够直接适用于当前已受理整稿时为 `true`。 |
| 两层 `reason` | 分别说明整体未完成和独审当前不能复用的实际原因，能核明具体文件时给项目相对路径，有效通过可省略。 |

判断“还是审过的那一版吗”使用 `publication.review.current`，并根据 `review.required` 说明本单是否需要独审。已核实免稿或成文无需独审时均为 `current:false`；旧 `ready`、不完整回件、缺证及原件变化也均不能作为当前通过。同版字节和其它有效依据恢复时可恢复原结论的适用性。只缺归档回执或适用的正式校验需重新核对时，可能有 `review.current:true` 同时 `publication.complete:false`。

合法原请求尚无 `publication.json` 时，若已受理的成文与独审义务能够确定，仍可返回实际待办或免稿状态，历史独审为 `null`。已经确定的义务遇到规则依据过期时保留该义务和可核的历史判词，提示当前待核；需要作规则决定或无法确定义务的请求按查询失败报告。

问话及同一会话中尚未受理的后来相关消息不纳入本次独审范围，原因中注明实际查询范围。已受理来源和内容仍须按原生证据核验，缺失或变更不得当作未受理而跳过。真正的业务更正须经原办理入口受理后再核当前适用性，`complete` 始终按原正式交付读口判定，尚未受理的补充也可能令其暂未完成。查询不改变现有请求意图、决定或授权。

状态未完成、独审失效或可解释的证据缺口仍是有效查询结果。如果原请求身份、已有出版记录或交付义务无法可靠确定，查询失败退出 1，开启 `--json` 时返回原命令的 `FAIL` 与 `issues`，每个 issue 有 `id`、`severity`、`path` 和 `message`。无 `--json` 时返回同义的人读结果。公开状态输出只包含当前查询所需字段和必要说明，不输出整份内部办理记录、用户全文、模型日志或平台凭据。查询只读当前本地原件，不派作者或读者，不执行规则脚本、专业校验、工具、取材、归档、对账、Goal 推进或生成设计评审文件，无需模型预检或平台写凭据。该状态只说明本次读取的本单 Story，正式续办及外写仍须走原入口、原授权和当前核验。

安装及检视反映声明和绑定选择。取材必须由本请求校验来源，归档必须从本次协调器和回执核对读回。完整运行与原生入口示例见 [宿主适配指南](../operations/component-design-host-adaptation.md#7-story-类扩展的职责映射)。

## 4. 生命周期里谁执行，怎样退出？

| 宿主管理命令 | 实际效果 |
| --- | --- |
| `install <本地目录> [插件ID]` | 校验来源包，首装、重装或升级同名插件。首装按提供方默认选择启用，加 `--no-enable` 暂缓启用。裸 Skill 首装公布手动入口。 |
| `enable <插件ID> [绑定ID]` | 整包启用按步骤确认效果，再公布入口和选定绑定。指定绑定时保存单条选择，整包关闭时需另行启用整包。 |
| `disable <插件ID> [绑定ID]` | 停止目标的新投递。整包撤下手动入口并按逆序退出，单条保留其他选择及共用依赖。 |
| `uninstall <插件ID>` | 停止新投递并退出，按归属和指纹清理受管副本及入口。宿主改写、自有来源及已交付业务产物保留。 |
| `materialize [--overwrite <项目相对路径>]…` | 按项目已接入的 adapter 刷新入口。仅覆盖维护者明确指定且通过预检的冲突文件。 |
| `inspect [插件ID]` | 管理检查。查看团队选择、磁盘就绪、按插件归属的桥及提示、在途占用和请求证据。此操作可清理已删除包的本地残留，并执行插件声明的就绪检查程序。 |
| `inspect [插件ID] --readonly` | 只读查询。返回同一结构的实例状态，宿主工程保持原样，不执行插件程序。见[只读查询实例状态](#只读查询实例状态)。 |

停用、卸载、替换或重新准备资源时，按插件 ID 核对受管蓝图或 CU 作者的有效在途请求。单独操作绑定时还按绑定 ID 核对。签发中的来源记录保留供追溯，已有资源路径的占用检查继续生效。有效请求仍占用时，管理命令列出请求 ID 和可重试的原命令，原资源保留到交回。升级等待回执的 JSON 可读取 `mutation.requestIds` 和 `mutation.outcomes[].pending.command`。例如从 B 安装时，在途请求交回后重试回执中指向 B 的安装命令。

### 只读查询实例状态

扩展需要向维护者说明当前安装、启停、绑定、客户端桥和异常时，从宿主根运行：

```bash
npm --prefix framework/harness run --silent extension -- inspect --readonly --json
npm --prefix framework/harness run --silent extension -- inspect <插件ID> --readonly --json
```

标准输出是一个 JSON 对象，状态在 `inspection` 中，结构与普通 `inspect --json` 相同，`cleaned` 恒为空数组。能取得结果时退出码为 0，扩展自身的异常列在结果里。参数错误或宿主无法读取时退出码非 0，原因写到标准错误。

| 要回答的问题 | 读取位置 |
| --- | --- |
| 当前安装根和宿主清单 | `inspection.extensionRoot`、`inspection.manifest`，没有时为 `null` |
| 插件是启用、停用还是异常 | `inspection.installations[].state`。`enabled` 为已启用，`installed` 为已安装但整包停用，`failed` 为启用后产物未就绪，`pending_cleanup` 为待升级或仍被在途请求占用，`unverified` 见下文 |
| 绑定是否已调度 | `inspection.rows[]` 中带 `bindingId` 的行。`state` 为 `scheduled` 表示已调度，`available` 表示未启用或不可用，原因在 `status`。插件为 `failed` 时，它的绑定、动作、能力、阶段规则和 Skill 资产都不会报 `scheduled` |
| 客户端桥是否完好 | `type` 为 `bridge` 的行，`status` 为 `present`、`missing`、`stale`、`drifted`、`unowned`、`orphan` 或 `unsafe` |
| 当前异常 | `inspection.manifestErrors` 和 `inspection.findings`，用 `code` 区分类别 |

只读查询与普通检视的区别只有三处。

- 不清理已删除插件的本地残留。残留目录不属于已安装插件，不会出现在结果里。
- 不删除持有进程已经退出的动作占用记录，这类记录也不计入在途占用。
- 不执行 `ready.check` 程序。产物缺失、`ready.version_file` 版本不符等可以直接读出的问题仍给出确定结论。产物齐备而就绪只能由程序证明时，对应步骤、`activation.status` 和安装 `state` 为 `unverified`，该插件原本会报 `scheduled` 的绑定、动作、能力、阶段规则和 Skill 资产也为 `unverified`。

`unverified` 表示宿主已选择启用、就绪未核实，不能当作已就绪、已失败或已调度。需要确定结论时，由维护者运行普通 `inspect`。希望只读查询也能给出确定结论的提供方，可改用 `ready.version_file`。

`--readonly` 只用于 `inspect`，可与 `--request`、`--tool-visible` 和 `--tool-missing` 同用。业务渠道是否可用由扩展自己判断。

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

提交宿主登记、插件清单、源文件、锁文件、共享产物和扩展根 `.gitignore`。管理入口维护忽略文件的框架段，宿主可保留自己的规则。已跟踪文件、来源和宿主手工资料受保护。其他 clone 拉到整包停用后，下次正式准备会撤下无在途占用的受管本地产物。插件被删除后，本地产物仍受忽略。已删除包只剩可识别的受管忽略文件时，下次管理操作（含普通查看，`inspect --readonly` 除外）或正式准备请求会清理目录并报告结果。合法安装同名插件时，也可先清理符合上述条件的本机残留再导入，结果列在回执的 `cleaned` 中。含跟踪文件、手工资料、宿主改写或有效在途引用的目录保留。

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

再次准备应撤下两条绑定，旧笔记仍在。动态版本可以移走一份本地产物，再发一次正式准备请求核对是否恢复。`inspect --readonly` 只报告当前状态，普通查看还可报告残留目录清理。检视中的 `available`、`scheduled` 和 `evidenced` 分别表示资源可用、配置已调度和已有实际证据。

## 版本与存量接入

框架 3.1.0 使用按包的 `schema_version: "2.0"`，宿主和插件分别用 `kind: host` 与 `kind: plugin`。扩展清单、workflow DAG 和 lifecycle hooks 的版本各自演进。已登记绝对来源路径的 2.0 导入包可以直接从新目录升级。3.0.0 的平铺 1.0 以及早期内测布局按 [迁移说明](../../MIGRATION.md) 手工接入。采用 2.0 旧数组格式的内测包由提供方改为路径映射并更换版本，宿主从新版所在目录升级。旧数组裸 Skill 重装会保留现有清单和入口并提示先卸载再安装。

[管理 Skill](../../skills/project/extension/SKILL.md) · [扩展概念](../concepts/extensibility.md)
