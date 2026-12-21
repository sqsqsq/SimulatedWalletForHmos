---
name: extension
description: 从本地目录安装、启用、停用、卸载或检视实例扩展。支持手动 Skill、设计前知识与动作、Feature 贡献、hooks 和 M7 接缝。
---

# Extension（实例扩展管理）

通过当前 Agent 的项目命令、Skill 或根项目指引进入。具名命令和用户同义说法共用以下操作。当前项目的配置与原请求写权继续生效。

在宿主的 `framework/harness` 工作目录中调用：

```bash
npx ts-node scripts/extension.ts <操作及其参数> --project-root "<宿主工程根>" --json
```

| 具名操作 | 用户说法示例 | 处理 |
| --- | --- | --- |
| `install <本地目录> [插件ID]` | 从这个目录安装或升级 UX 行为说明 | 校验并执行安装。成品包首装按提供方默认选择启用，裸 Skill 首装只公布手动入口。要先安装可加 `--no-enable`。 |
| `enable <插件ID> [绑定ID]` | 以后让蓝图在缺稿时自动提取 UX | 示例对应 `enable ux-behavior-spec fill-missing`。省略绑定 ID 启用整包及其步骤。选定绑定可用 `--at <时点ID>` 与 `--phase <阶段>` 保存宿主选择。 |
| `disable <插件ID> [绑定ID]` | 以后关闭自动提取，保留手动 UX | 示例对应 `disable ux-behavior-spec fill-missing`。省略绑定 ID 时停用整包的手动和自动参与。 |
| `uninstall <插件ID>` | 卸掉已装的 UX | 停止新调度，退出启用效果并清理有归属的副本。在途时立即返回待清理回执。 |
| `materialize [--overwrite <项目相对路径>]…` | 刷新项目入口 | 生成当前目标入口。已确认的冲突文件才用可重复的 `--overwrite` 明确列出。 |
| `inspect [插件ID]` | 现在能在哪儿用 | 不指定插件时列出目标发布件全部时点，即使宿主尚无扩展。展示实际绑定、启用结果、漂移和待清理。用户问上次时加 `--request <请求ID或项目相对请求路径>`。 |

裸入口展示当前检视和常用说法。插件译名先用检视解析成稳定 ID。作用范围、插件和本地来源明确时，直接调用对应 CLI。一次性「这次别提取」交给本次作者准备，不调用项目级 `disable`。

每个带清单的本地包提供一个插件。安装写入 `paths.extension_dir/<插件ID>/`，宿主选择与导入指纹记录在扩展根的 `kind: host` 清单。插件的 `kind: plugin` 清单在 `provides.skills` 下将 Skill ID 映射到实际的包内 `SKILL.md` 路径。裸目录须有有效的根 `SKILL.md`，初装时生成路径映射并公布手动入口，同一裸 Skill 可从新目录更新并保留生效清单。使用旧数组的带清单包由提供方改成路径映射并更换版本。使用旧数组的已装裸 Skill 须先卸载再安装。

用户指定目录执行安装即授权使用该包。带清单导入包可以直接从新目录安装同一 ID 的另一版本，保留整包启停、仍存在的绑定开关和时点覆盖，新绑定默认关闭。成功换目录升级时，转述回执的原来源、新来源、旧版本及新版本。同版本同内容重装保留原来源并可补回缺失文件。同版本内容变化时，请提供方更换版本号。安装失败时转述清单定位、可得的 ID 和路径。若回执指出导入包、就地登记或裸 Skill 的安装方式不同，告知用户需先卸载，再另行按其指示操作。

旧版平铺根会提示「旧版扩展未加载，请按需手工整理后重新接入」。普通业务继续。接入前先留存旧目录，或配置一个干净的新根，并由维护者确定各包资源。[旧版接入步骤](../../../MIGRATION.md#310-实例扩展按插件组织与手工接入)

正式调用会先准备所用插件。需要的本地产物若缺失或过期，按包清单执行可重复的文件生成并核对就绪；单包失败仅影响本轮相关投递。共享文件及非文件效果由维护者显式执行和退出。管理入口（含查看）或正式准备会报告并清理已删除插件留下的受管忽略文件。有在途引用、跟踪文件或手工资料时保留目录。合法安装同名插件也可先清理符合条件的本机残留，再导入来包。向用户转述回执 `cleaned` 中实际发生的清理。

停用、卸载和替换已安装资源的升级会按插件 ID 核对受管蓝图或 CU 作者的已签发请求。指定绑定时按绑定 ID 核对。原请求仍在运行或保有签发执行窗时，管理命令暂停目标的新调度，报告当前占用 ID 并回传待重试的原命令。转述实际请求 ID 和原命令，尤其保留升级命令中的来包目录。原请求仍可使用安装副本，交回后可重试。已结束或锁失效的记录只提示原因及签发请求路径。直接会话沿原非受管边界，从原会话交回查询结果。

暂存 `manifest.yaml` 的 SHA-256 匹配宿主登记的 `files["manifest.yaml"]` 时，升级已提交。无论替换备份是否仍在，插件准备、阶段和作者输入、入口物化和检视都按已安装版本处理。直接执行用户要的管理操作即可。下次 `enable`、`disable`、`uninstall` 或通过预检的 `install` 会先清理暂存和备份。安装可使用本次所需的合规包。

升级尚未提交时，停用或卸载会报告待处理。按回执转述可执行的恢复选项。

- 仅有暂存时，可安装与当前已装版本不同的合规包来改选升级。即使新来包与暂存版本相同，也可换成不同内容。已装旧版仍有占用时，等待交回后重试新的安装命令。
- 仅有暂存时，可安装与已装版本和导入内容均相同的包来取消。原入口和准备效果按需恢复。文件和效果就绪时可立即取消，补文件或重新准备仍检查占用。原整包停用时保持停用。
- 仅有暂存时，已装同版本异内容或预检不通过的来包会被拒绝，保留原暂存。已有替换备份时，请从可用目录提供与原暂存完全相同的待升级包，以恢复中断的替换。

检视区分 `available`（依赖具备）、`scheduled`（按支持时点绑定）和 `evidenced`（真实交付或检查的证据）。用户问实际参与时核对对应请求交付、交回和产物。旧稿存在仅供定位。纯文案直修按该原请求交付。

## 维护操作及手写声明

- `init / materialize / verify` 可用原 `--action` 参数。初始化为干净的根补齐骨架，物化按项目 `materialized_adapters[]` 刷新生成入口。校验也由 `harness-runner.ts --phase extensions --feature _global` 消费。
- 修改自有包时，在包清单的 `bindings.<绑定ID>` 维护时点，并按需要升版。项目常驻知识用 `project.entry@1`，单据取材用 `component-design.before_source_binding@1`，既有作者知识和动作使用 `component-design.before_discovery@1`。Story 企业成文规则使用 `story.publication_requirement@1` 的包内只读 action，默认关闭，项目明确采纳后启用具体绑定。Story 写作知识和归档 action 共用 `component-design.after_design_completion@1`；正文 `document` 及可选 `write_paths` 由写作知识声明，纯本地包无需配置归档 action。专业生产工具用 `story.local_tool@1` 的包内 .mjs action，由同一专用作者按实际签发范围使用。独立整稿审读方法用 `story.review@1` knowledge，仅本单真实用户或已采纳规则要求独审时由独立读者消费。Feature 和 harness 时点按有效阶段选择。[Extension 接入协议](../../../docs/evolution/extension-protocol-v1.md)
- 根项目入口与分流见 [project-entry](../../../docs/operations/project-entry.md)。

### 按描述接入裸 Skill 或静态资源

1. 检视目标发布件、已装插件和来源说明。为静态输入拟定资源、`at`、`phase`、实际消费者和出处。例如「评审作者读指南」使用 `feature.before_phase_work@1 / review`。用户已授权时可维护包清单并通过管理入口选择该绑定。
2. 涉及命令时，展示步骤、顺序、`run`、`undo`、参数、工作目录、`scope`、产物和就绪依据。得到对具体提议的明确确认后，才在包清单的 `activation.steps` 写入并从正式 `enable` 执行。尚待确认时保留手动入口并报告提议。修改已生效的步骤前，先通过 `disable` 完成旧效果退出。
3. 已确认的声明写入插件清单，团队选择留在宿主清单。维护后运行 `verify` 和 `materialize`。回执报告入口、已登记项和实际命令结果。

## MCP 与 M7 红线

- 宿主负责调用 MCP、认证、脱敏与落盘；Maison 只验证仓内 `produces`。manifest 不写 server、URL、token、登录配置，也不安装 MCP server。
- `usage` 只写人读操作说明，不参与 artifact 类型判断；只有产物实际 `artifact` 被识别并通过既有 validator，inspect 才显示 M7 consumer/evidenced。
- 调用 action 前由当前 agent 检查 `tool` 是否可见，并把本轮结果通过 inspect 的 `--tool-visible <action-id>` / `--tool-missing <action-id>` 参数展示；该值不落盘，数据源固定标为 `agent_self_report`。
- `requirement-source-materialization@1` 与 `blueprint-review-feedback@1` 必须复用 `check:component-blueprint --materialization/--feedback`。Maison 的设计评审投影按 canonical 确定性生成。Story 规则由原请求前门消费，文稿按已核微型依据或正式设计成文；作者按已签正文、专业资源和具体工具范围生产并查看实际稿。正式本地与归档资源取自已采纳的 `write_paths` 和实际文件；作者回报或调用工具不授予外写权。适用整稿独审由当前原请求的独立只读方完成，反例和缺证沿原业务任务处理。归档 action 只消费已经满足适用签收要求且获准的本单正文及应传附件和当前远端基线。
- 不碰 Goal Mode events / receipt / evidence，不新增完成裁决入口，不代签用户授权，不把 agent 自报工具可见性当机器证据。
- 不修改或接管宿主 Story extension；这里只提供 Maison 输入协议和桥接入口。

## 生成物保护

生成入口按受管标记和上次生成指纹处理。当前内容仍匹配时可刷新或清理。无标记、旧标记或正文有改动的冲突默认保留，其他入口照常物化。以回执中的 adapter、项目相对路径和写入结果为准。缺失入口用普通物化；已退出目标集的历史入口及不安全目标交宿主手工处理。

只从回执可直接执行的命令取候选路径。按安全可读范围回读候选原件并说明内容。推荐覆盖有正文证据的疑似旧桥，单独标明疑似手写入口及替换影响。只有文件名或位置时把归属记为未知。

按 [用户确认 UX](../../reference/user-confirmation-ux.md) 的 `extension.overwrite_bridges` 一次展示候选整批，供用户全部确认、排除部分或保留。已有明确授权的路径可直接执行。无人值守且缺少路径授权时保留冲突并继续其他工作。回执中的建议命令只供选择；执行时使用原回执命令中已授权的 `--overwrite <项目相对路径>` 项。通过后回读回执确认实际写入路径。
