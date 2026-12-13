# Story Extension 使用指南

Story 把上游需求、本地材料和人工决定整理成可评审的业务说明。它先通过 AgentMaison Framework 完成组件蓝图，再用 `AR/story.md` 讲清业务流程、异常处理与验收。评审意见和需求变化可以在原单上继续处理。需要施工时，由 Framework 按授权推进到施工单位的规格、方案及后续阶段。

| 你要用的版本 | 从哪里开始 |
|---|---|
| **正式版 1.9.9** | 搭配 Framework 3.0.0。安装和操作请读 [1.9.9 使用指南](https://github.com/sqsqsq/SimulatedWalletForHmos/blob/89c384b2f6e1c345f110a803c3ed583564ee8d7d/README.md)及 [1.9.9 发布说明](doc/release/1.9.9.md)。 |
| **当前候选 2.0.9-rc.8** | 本仓开发源和 `demo/` 当前安装的 DevOps 插件均为 2.0.9-rc.8，Demo 搭配 Framework 3.1.0。以下是这个候选的用法。见[开发源清单](extensions/devops/manifest.yaml)、[已装插件清单](demo/doc/extensions/devops/manifest.yaml)和 [Framework 发布清单](demo/framework/RELEASE-MANIFEST.json)。 |

## 开始一个需求

在已启用 DevOps 插件的业务工程中打开交互式 AI 会话。还没接入的工程见下方「安装与升级」。

- **需求系统单**。输入 `/story init <AR单号>`。扩展经业务工程的对接脚本取回本单及关联的上游材料。工程须已接入需求系统并配置访问凭据。首次取单或凭据失效时，按团队的本地凭据配置方式处理。
- **本地需求**。例如输入 `/story init REQ-42`。按会话给出的路径把材料放进 `doc/features/REQ-42/inbox/`。本地单可以完成设计、评审和施工交接。
- **补材料**。收件箱支持子目录，可放产品文档、系统设计、文本说明和界面稿。需求澄清会的原始转写用 `.docx`。PDF 等其他格式由会话判断能否读取，读不到时请提供可读版本。原件留在收件箱。同一位置换成改版会记为同一来源的新版本，换路径或文件名时请说明是否替代旧件。

会话先展示采用的材料和待补项，请你确认或补充，再进入原生蓝图。遇到影响本单承诺、验收或上游边界且需要你决定的问题时，会话按整组问题请你裁决。范围、依赖和责任落在蓝图里。Story 据此写业务正文，经检查与独立审查后登记。

如果已经知道希望推进到哪里，可以在启动时说清，例如「`/story init REQ-42`，先交付 Story，等我看完再继续」。当前候选在成文登记后提供本地交付并暂停、继续施工，系统单还可送审。只需要实现方案时，请明确说明“只到方案，不改代码”。若选项没有准确表达这个范围，直接说明边界，不要选择授权更大的动作。实际交付以本次产物和阶段结果为准。

中断或换会话时，在同一工程说明要继续的需求编号。会话会从该单已记录的状态接着处理。

## 阅读和评审交付件

以下路径相对需求目录，默认为工程内 `doc/features/<编号>/`。目录位置可通过工程 `framework.config.json` 的 `paths.features_dir` 配置。

| 去哪里看 | 可以核对什么 |
|---|---|
| `inbox/`、`RR/prd.md`、`SR/design.md`、`AR/design.md` | 收件原件和按来源归并的当前阅读稿。实际出现的阅读稿取决于材料类型。 |
| `AR/story.md` | 给需求评审人看的业务正文，包括适用范围、业务流程、功能、异常与恢复、验收、交付和技术附录。正文的 Mermaid 图是正式形态。 |
| `blueprint/component-blueprint.review.md` | 给设计评审人看的蓝图投影，可核对需求条目、设计约束和待决定事项，也可随系统单作为设计参考交付。 |
| `AR/figures/`、`AR/切换视图.cmd` | 如交付含经复核的增强阅读 SVG，可在 Windows 上使用切换入口查看同图的两种形态。 |
| 会话交回的施工单位目录 | 已授权阶段的阶段产物，例如施工规格与方案。 |
| `AR/story-src/updates/<轮次>/update-notes.md` | 已有更新轮次对输入、修订和仍有效内容的说明。 |

评审时请指出具体条目、原有表述、希望怎样改和原因。有明确的设计意见时，请指明对应蓝图条目或设计对象，便于回到设计依据处理。意见可在会话中交代，也可作为补充材料放进收件箱，再发起更新。

## 更新、送审和恢复

| 会话命令 | 何时使用 |
|---|---|
| `/story update <编号>` | 上游材料改版、收到评审意见、有新决定或人工编辑过业务稿时使用。系统单先取上游，本轮会问是否还要补料，再按有效依据修订受影响的已有需求产物。 |
| `/story archive <AR单号>` | 授权送审时使用。将 Story 正文写入需求系统，有系统要求或本单明确要求时附蓝图评审投影。覆盖前备份，写入后逐件读回核验。 |
| `/story restore <AR单号>` | 用归档备份恢复最近一次覆盖的远端内容。遇到他人后来改动时，先展示差异并等你裁决。 |
| `/story stats` | 按本仓 `doc/usage.json` 和 Git 记录生成使用情况报告。会话返回系统临时目录中的报告路径。 |
| `/story feedback [说明]` | 已配置反馈服务的工程可提交工具使用问题。需求评审意见通过 `update` 处理。 |
| `/story help` | 查看当前安装所支持的 Story 命令。 |

更新时，如果新材料与有效决定冲突，先确认哪个决定生效。业务变化回到蓝图，纯表达修订只影响相关 Story 内容。已进入施工的需求，更新回报会说明现有实现与验证证据受哪些变化影响，后续施工和远端回写各按其授权推进。如果要撤回仍开着的本地更新，请在会话中说「撤回本轮更新」。更新保护会保留与开轮快照冲突的人工改动供核对。

## 安装与升级

以下操作在**目标业务工程**内进行。会话命令使用该工程的宿主入口。安装前核对将被覆盖的路径，先保全未提交改动。

1. 集成团队选定的 AgentMaison Framework 发布件。用 `/framework-init` 初始化或更新工程并为所用宿主生成入口。当前候选在本仓使用 Framework 3.1.0。见 [Framework 初始化说明](demo/framework/skills/project/framework-init/SKILL.md)。
2. 将团队选定的本地 DevOps 插件包交给 Framework，例如在会话输入 `/extension install "<本地 DevOps 插件包目录>" devops`。安装后确认插件已启用且当前宿主已生成 `/story` 入口。必要时用 `/extension inspect devops` 查看状态，或用 `/extension enable devops` 启用。见 [Framework 扩展入口](demo/framework/skills/project/extension/SKILL.md)。
3. 在这个工程里执行 **`/story adapt`**。首次接入时，确认从本工程代码、配置和规约得出的起步知识范围。升级时先保留本工程已有知识和对接，再按适用的版本主题补漏或修订。如果报告适配待续，按回报补齐知识、对接或宿主入口后重新执行 `/story adapt`。

默认扩展根为 `doc/extensions/`，可以用工程的 `paths.extension_dir` 配置。插件的通用机制在 `devops/base/`，需求系统对接在 `devops/adapters/`，团队自己维护的知识在 `devops/knowledge/`。已启用的插件和已适配的知识分别查扩展根 `manifest.yaml` 与 `devops/knowledge/manifest.yaml`。知识经过审查、对接核验后才登记 `adapted_for`。从 1.x 首迁时，请先备份旧的扩展目录、宿主入口、知识、对接与使用记录。在旧版中收口在途需求，或按新流程重新发起。见 [Framework 迁移说明](demo/framework/MIGRATION.md)和 [Story 知识适配说明](extensions/devops/base/skills/story-adaptation/SKILL.md)。

### 工程知识怎么维护

- **项目事实**写清工程已有能力在哪里、通常怎么用，并给出出处。
- **规约**写清哪种情况必须做什么、有哪些例外、怎样验收。命中的要求会进入蓝图与相关施工单位。
- **设计模式**说明在什么情形可用、由哪些角色承担、怎样验证，并指向目标工程实际具备的依赖与参照实现。

由目标工程在 `devops/knowledge/manifest.yaml` 中登记知识并管理启停。首次审阅起步知识时，优先检查事实能否查证、规约能否判断是否适用，以及所选模式是否确实有工程依据。见 [知识编写与适配方法](extensions/devops/base/skills/story-adaptation/reference/knowledge-adaptation.md)。

维护本仓请从[维护契约](AGENTS.md)进入。各版发布说明见[发布目录](doc/release/)。
