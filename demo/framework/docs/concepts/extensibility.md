# 为项目选择扩展方式

假设团队希望 AI 能在工程里编译应用、读取业务单据，还能按团队格式交付图文说明。这三件事需要不同的接入方式。

| 你希望改变什么 | 配置位置 | 例子 |
|---|---|---|
| 项目怎样构建、安装和测试 | [工程 Profile](../../profiles/README.md) | 选择 `hmos-app` 或 `generic`，准备项目工具链 |
| AI 客户端怎样找到和调用 Maison | [Agent Adapter](../../agents/README.md) | 在初始化时选择客户端，生成对应入口 |
| 项目有哪些专业知识、工具和交付要求 | [实例扩展](../../skills/project/extension/SKILL.md) | 读取单据、生成图件、要求业务稿独立审读 |

## 安装一个业务插件

插件由提供方单独分发。先检查包的来源、它会调用的工具和需要访问的文件，再在宿主工程使用 `/extension install <本地包目录>`。希望先检查再启用时，可加 `--no-enable`。

默认情况下，`doc/extensions/manifest.yaml` 保存工程的选择，`doc/extensions/<插件ID>/` 保存插件清单和资源。项目配置了 `paths.extension_dir` 时，使用该目录。安装后核对回执中的插件版本、启用状态和实际生成的入口。

手动 Skill 由使用者按需调用。需要自动提供的知识和动作，由插件声明适用时机，项目决定启用哪些绑定。例如，写稿时可以提供团队术语和制图工具，审读时可提供需要核对的业务规则。安装插件本身不会授予外部写入权限。

## 用 Story 检查接入是否符合预期

1. **取材。** 在有读取权限的测试单上发起“开发 AR-123”。核对读取的单号、提供方和原始内容。存在多个提供方时，明确指定要使用的来源。
2. **成文。** 如果用户没提稿件，核对项目已启用的规则是否要求本地 Story。明确要求本地稿时，检查正文、配图和引用能否一起打开。工作量很小也可以只交必要内容。
3. **审读。** 如果需要独审，确认读者查看了当前完整稿件和必要图件。缺少观察时补证，图文不一致时修正并复验。涉及实现或设计的问题交回原请求的责任方。
4. **归档。** 只要求本地交付时到此结束。另有同单归档授权时，检查远端读回的正文、附件和引用。写后断连先查原操作，避免重复写入。

## 插件提供方参考

扩展与工作流的契约定义于：

- [`framework/specs/workflow-schema.json`](../../specs/workflow-schema.json) — workflow YAML 校验
- [`framework/specs/instance-extension-manifest.schema.yaml`](../../specs/instance-extension-manifest.schema.yaml) — 宿主和插件清单
- [`framework/specs/lifecycle-hooks-schema.yaml`](../../specs/lifecycle-hooks-schema.yaml) — lifecycle hook 事件与上下文

字段、时点、动态启停和版本演进见 [Extension 接入协议](../evolution/extension-protocol-v1.md)。

扩展根的宿主清单登记插件及团队选择。每个插件目录保存提供方清单和资源。用 [`/extension`](../../skills/project/extension/SKILL.md) 安装和管理，知识与动作由版本化绑定投递到项目入口、Feature、蓝图作者或 harness。需要本地产物时在正式消费前准备，失败只影响相关插件。MCP 声明由宿主执行，harness 核对仓内产物。旧平铺格式按需手工接入。[迁移说明](../../MIGRATION.md#310-实例扩展按插件组织与手工接入)

工程中已启用的项目入口、设计前与相关阶段动笔 knowledge 可作为已授权的共同查阅原件，由现役设计对照（包括实际修复发布后的必要复核）和工程独立核验按当前选择只读取得。独立用户预期仍从原始用户来源建立。提供方把公共工程知识和仅供作者操作的指导分开；独立方自行核查实际适用性及具体差距。相关知识变化使受影响的独立结论需要重核，已有效且无关的工程结果继续使用。[工程知识接入](../evolution/extension-protocol-v1.md#工程独立核验的共享知识)

Story 是原请求的可选或必需业务成果。宿主明确启用 `story.publication_requirement@1` 后，提供方可根据真实来源及规模和项目规则判断本地交付义务。Maison 负责消费该决定、保持原请求及实际分档，并在原终点核实本地稿。写作知识以 `document` 声明正文位置，按需用 `write_paths` 声明本单专业资源，并由 `story.local_tool@1` 提供作者获准的本地工具。原用户或已采纳规则要求独审时，通过现有独立执行核同版完整成果，使用适用的 `story.review@1` 知识；发现的实际问题回原请求的责任方处理。只交本地稿的包不需要归档配置。外部写入必须来自明确同单授权，由协调器核定正文和应传资源、派发归档动作并核实读回。[宿主接入示例](../operations/component-design-host-adaptation.md#7-story-类扩展的职责映射)
