# 扩展绑定、CLI 模块合同与安装适配（H）

[返回软件实现设计总览](../DevOps软件实现设计.md)

## 模块合同

### 接口凭什么结束

**同一委托只选一次对象。** `framework-access.mjs` 只读核原主体、外部号、`request_file`、实际交稿根、正文、来源、正式接收与待办。沿 `intake_context.design_intent.blueprint_id`、原 Goal 或正式引用认内部主体。`design_target` 是路径，不能当对象读取。指定文件只用于定位，不改变用户授权给谁。独立导入不依赖受理文件，受管查询不依赖导入索引。

`paths.mjs` 用实际根派生相对位置，无指定根的普通单与 CU 共用 `featureRoot`。`status / check / view / update / publish`、账本与维护观察端必须针对同一实物。恢复按所选原操作的真实根。候选不唯一时返回可选位置，不能用“最后修改”或默认目录换稿。

以下是目标函数的输入、输出和权责。用现有模块和原生结果，不引入一套通用状态或新的数据文件。接口名表示包内责任，不要求 Maison 采用同名 API。`story-cli.mjs` 只解析操作和用户指定的对象，把模块结果投为普通文本或 JSON。

查询与写操作按各自可达情形区分实际完成、尚待决定、缺输入、执行失败、未查与合法免办，并指出影响和下一位处理者。直接转交原生 action 时严格按该 action 的协议输出。

**交付范围从哪里来。** 原受理者按原话和有效决定区分行为、点名文件及各自接收者。“支持导出 CSV”约定能力，“交付 `评审说明.md`”还要求看到文件。未分类的要求仍要判断。不能从测试终点、作者的文件列表或空缺件清单反推范围。

DevOps 交出本单成文决定和自己的实际结果。Maison 核对每项真实接收。命令与查询共用同一结果，不能凭 `ok` 重算整单状态。没有新增工作就沿用已收结论。

| 调用者 → 接口或目标动作 | 必需输入与返回 | 有问题时的处理 |
|---|---|---|
| 取件、正式来源绑定或更新 → `material-batch.acquire(source, destination, options)` | 真实来源、可写批次目录 → 原件、可读稿、版本、缺项、读取结果。外部来源按可得事实附上基线 | 未访问远端不可报刷新。凭据缺失交环境，原件不足交使用该项的责任人。不得启动设计或上传 |
| 设计方 → `resolveAdoptedMaterials(projectRoot, feature, { designRead, storyText })` | 本批条目、已确认的采用范围及有效答复 → 采用原件位置、贡献和排除依据 | 同名不同内容按版本分开。作者解释冲突，脚本不选最新版本替人定案 |
| 设计或工程作者 → `listKnowledge(projectRoot)` | 项目根 → 启用项、条件和原文位置。进一步按选定原件读取完整的适用段 | 未启用与原件损坏分开。已知约束不得因查询失败而消失。无脚本权限时直接按同一清单读 |
| Maison → `story-policy.mjs` | 本次来源、档位和原意 → 必交布尔值、是否独审、理由及非空依据 | 规则缺件返回待续。由 Maison 合并真实意图、处理冲突和权限 |
| 正文处理 → `parseDocument(text, chapters)`、`formalFigures(storyText)`（RC.8 调用状态见[符号反查](../需求开发全流程推演/05-第四幕与反查-更新归档结算与可达性索引.md#912-符号级调用反查按-6c4ae5068-基线核实)） | 当前文本、章合同 → 各章范围、正式图源、实际引用。`figureAssets` 对照同图的源文件、显示件和依赖 | 断链和图号冲突一次列明。解析不改变文档，只有获权配套动作可写资源 |
| 协调者 → `checkFile(paths, applicableIds, display)` | 读取同版稿与章合同，核本地图片、当前展示结构和已传编号，交结构结果、核对范围与问题 | 脚本不修稿，不给语义通过。缺正式编号时核真实依据，不造空编号。通过后独审仍单独成立 |
| Maison → `story.review@1` | 原生任务持有现稿、图、依据与查看入口。DevOps 提供只读专业方法 | 依据有误交原责任人。表达错误交原作者。缺证待核，不能用结构成功顶替 |
| 用户更新 → `updateInputs(paths, id, request, data)`、`updatePrepare(paths, change)` | 用户意见和实际新增的来源 → 差异、保持项、受影响位置、冲突。单句改稿没有来稿时直接使用现稿 | 缺被评版就保留无法合并的材料。新批次未被正式采用时只报已取得 |
| 更新责任方 → `updateFeedback(paths, id, data)`、`updateClose(paths, id, results)` | 保留意见原文、对象和适用版本 → 有权方的采纳结果、已改实物及未完成项 | 业务变更沿原生决定处理。只修文字不触碰工程。提交意见不等于已采纳。部分完成不能收整单 |
| 用户要求撤回 → `updateRestore(paths, id)` | 本轮前后实物和当前实物 → 可撤路径、保留项、冲突及撤后图文 | 后续人改不覆盖。按撤后正文找图，不能误删引用。无远端操作 |
| 用户明确归档现稿 → `story-cli.mjs publish --archive` → `publish.mjs` | 从原请求只读核实已审版本和待办，按本次授权交目标渠道 | 不回写原请求，未审或版本变化不新写 |
| Maison → `archive-story.mjs` → `publish.mjs` | 原生同单操作、载荷和指定回执 → 目标渠道 | 已有操作先查证，不从独立入口再发一次 |
| 获权交回者 → `recordUsage(request, activity, outcome)` | 本次身份、已有时间事实和正式结果 → 本次记入、复用或缺证 | 记录失败只补账。`stats.py` 同时读 Git 和随仓记录，统计不改变工作状态 |

### 独立操作的调用与回件

以下是目标接口。实际入口为 `base/skills/story/scripts/core/story-cli.mjs`，完整参数拼写归该文件的 `COMMANDS / parseArgs`。表中省略共用的工程根和输出格式。按单操作使用 `--feature`，多候选必须给用户可辨的位置，受管定位用 `--request-file`。授权来自本次委托，命令行参数只定位对象。原生 action 另按[绑定合同](#impl-h)收件。

| 调用方要做的事 | 命令与关键输入 | 必须读到的结果与写入范围 |
|---|---|---|
| 只要本批原件 | `init <编号或目录>`，可指定 `--source-dir / --out` | `acquire` 交批次、实际目录、原件、图、缺口和可用的远端基线。只写本批，不派作者 |
| 只读查看盘点 | `status --feature <单号>`，沿用已定位的实际单根 | 在原回件增 `inventory`，不加命令。无稿、无既有导入记录也能读。仅查本地，不拉远端、不建目录、不补登记 |
| 取材盘点与导入 | `import --feature <单号>`。本轮取材与补料盘点传 `--data '{"operation":"inventory"}'`（AR 缺同轮回执时单次取件，非 AR 只读本地，产出 `confirmation_handoff` 问法，与写入/撤件互斥）；人工件先用 `--preview <文件>` 查看，确认后携 `decision` 导入，见[确认与导入](03-受理取材人工决定与知识工程契约-A_C_D.md#新开发和-story-更新共用的材料确认)；正式范围物化用 `--scope`，撤件用 `--retire`，会议更正用 `--meeting-corrections --meeting` | 预览与 `inventory` 均不落确认。缺分类返回 `import_classification_required`、未分类键与读法。确认导入后按版本查原件、阅读稿和图，失败仍能从原件接续 |
| 查本版稿 | `check`，可用 `--acceptance` 作本地对照 | 只读问题、正文同版性、宿主完成和独读结果。外给编号不改变正式分母 |
| 看图或切图 | `view --mode status/prepare/mermaid/svg/toggle`，指定图用 `--id` | status 只读源与显示件，写动作按图号、写权和源一致性准备或切换。结果给实际文件与未核范围 |
| 查看变化或改稿 | `update --action status` 可省轮号。其余操作用 `--update-id`，inputs 取 `--request / --data`，prepare 读冻结件并按授权处理候选，apply 显式合入，feedback、close 取处置和实物，restore 恢复本轮 | 无轮号只读列候选，不自动选最后一轮。无稿走盘点。有稿按[改稿合同](05-独立更新渠道归档与使用记录契约-E_F_I.md#impl-e)先核输入再写，只撤销能证明归属的内容 |
| 查渠道、上传或恢复 | `publish --status/--archive/--restore` 三选一。上传核 `--sha256 / --selection-sha256` 及必要的远端确认，恢复定位 `--archive-id` | 只读查询返回原操作。写入按[渠道合同](05-独立更新渠道归档与使用记录契约-E_F_I.md#impl-f)核目标、备份、实发与读回。恢复用指定远端备份，不能用本地改稿撤回代替 |
| 反馈工具问题 | `feedback --text <原话>` 或标准输入 | 给目标仓反馈入口、原话和下一动作。转交位置不代表送达 |
| 结算或查账 | `usage --finalize` 取运行号与单号、原请求或有证据的 `--direct`。统计走独立 `story-stats` | 读实际记录与未记原因。统计只读现有记录与 Git，不能顺带完成上一请求 |

**盘点数据只有一个生产者。** `material-inventory.mjs` 复用 `scanInbox` 和已有来源登记，给 `status` 与更新盘点同一份 `inventory`。包含单根相对的 `inbox` 位置、`items[]` 和未能检查的 `gaps[]`。每项至少给相对键 `path`、可得的当前 `sha256`、已有登记的 `previous_sha256` 和 `state`。未登记或已变为 `pending`，同版已处理为 `imported`，有明确排除依据为 `excluded`，无法读取或比较为 `unknown` 并附原因。实际缺件沿登记与当前目录的差集列出，不推断删除已获批准。未知摘要不填假值。此回件不落新账本，不代表人已确认，也不能单凭本地文件断言远端未变。

**读回件再判断。** 命令入口返回对象时，`ok:false` 或非空 `problems` 对应退出码 1，异常沿 `operation_failed` 返回，失败读 `error.rule / observed / path` 及补充信息。自行输出的分支沿用其数字退出码。退出 0 仍须核本次状态、对象与实物，不能把 waiting、未配置或只读定位判成业务完成。

### 跨调用数据的写入权

| 原件 | 身份与必要数据 | 谁改变，下一位怎样用 |
|---|---|---|
| 项目 `knowledge/manifest.yaml` | 按登记顺序识别条目、相对路径、启停。字段与格式归[知识协议](../../extensions/devops/base/skills/story/reference/knowledge/protocol.md) | 适配按有据选择迁移。读取方解析实际启用项，不把后代文件自动当成宿主直签 |
| `contracts/story-chapters.json` | publication、sources、chapters 和 named_tables 分别持有成文条件、来源、稳定章身份与查阅定义 | 分发包提供。政策、作者和检查器用同一份数据。标题变化不改身份，结构检查不替人判义 |
| `updates/<轮号>/record.json` | feature、update_id、input、started_at、before、originalAssets、reviewed、incoming、decisions、ownedAfter | `update.mjs` 冻结一次，后续只补处置和可证写后像。同号异输入要另办。未归属的人改不进撤回集 |
| `publish.json` 与 `publish-history/` | schema 1，按 feature、archive 或 restore、操作 id、序号与 items 核对 | `publish.mjs` 沿原操作保存备份和读回。同身份内容冲突优先对账，不能择新覆盖 |
| [使用记录](05-独立更新渠道归档与使用记录契约-E_F_I.md#impl-i) | 受理身份、已完成活动、实际执行者、依据和可证时间 | `usage.mjs` 按真实轮次去重。统计者读取同一事实，缺计时与无完成分别处理 |

### 文件由谁解释

- `knowledge/manifest.yaml` 的 `entries` 以相对路径和启用选择定位原件。文件自身的 `kind/form/applies_when` 给类别、读法和触发条件。`knowledge.mjs` 读，适配者更新。路由摘要不放项目专名清单。
- `story-chapters.json` 提供章合同、全稿判据及采用的企业成文条件。`story-review.md` 只写读者判断方法。凡改变交付结论的外部规则文件均纳入 `rule_refs`。
- `publish.json` 与其已有历史保存平台操作。**目标仓适配器是操作事实唯一写者**，`publish.mjs` 只读历史、选取获准对象并组织调用。

  已授权归档的 `operation_id` 关联实际 payload 及每件覆盖前备份、写入与读回。恢复显式引用原归档。旧记录只有本地 `archive.id` 的按原证据追查，不伪造新协议回执。
- `contracts/usage.json` 解释随仓 `doc/usage.json` 的原有格式。只取本需求、当轮执行者、阶段或工作对象、实际开始结束及结果、复用和缺证事实。`usage.mjs` 持有写入，`stats.py` 不补造记录。不得从估计或文件时间反填真实活动。

<a id="impl-h"></a>
### H　安装与知识适配

**独立 Story 操作。** 清单以 `provides.skills.story` 注册主 Skill，Maison 物化客户端桥。桥用 `prepare-skill` 定位已启用的安装件，模型读主 Skill 并按参数或实际意图选操作。

显式命令和自然语言都可以进入。模型直接选择或由 Maison 引导，执行的仍是同一项 DevOps 能力。无需逐条注册子命令或重新走需求受理、蓝图和写作。

| 主 Skill 识别到的操作 | 执行位置与终点 |
|---|---|
| `/story init` 或只取这张单 | 唯一改变的命令语义。只取材料，交本批即止 |
| `/story update` 或按新材料／意见更新需求 | `update.md` 先盘点确认材料并记录更新前像；涉及材料或需求变化时调 Maison `--prepare-source -> --prepare-run [--supersede]` 依次修正蓝图、编码前更新 Story（`AR*` 问人确认是否归档）并推进编码测试；仅零行为变化的纯措辞润色走 `update.mjs` 本地局部改稿 |
| `/story archive` 或“把这份现稿上传” | 按 [F](05-独立更新渠道归档与使用记录契约-E_F_I.md#impl-f) 先查 `publish --status`，核本次委托后走独立 `publish --archive`。若已有受管归档在途，只续原操作 |
| `/story restore` 或把备份恢复到需求系统 | `publish --restore` 调用 F，使用对应的本地备份 |
| `/story adapt`、`/story stats`、`/story feedback` 及同义请求 | 分别转适配 Skill、统计 Skill、环境已有反馈入口。保持原有职责 |

普通开发仍由 Maison 受理。独立操作由主 Skill 办理。插件桥解决发现与加载，不能扩大正在执行的受限任务的权限。项目入口摘要帮助模型找到相关方法，无须把命令语法复制成 Maison 的业务规则。

| 宿主实际时点 | 绑定及读取者 | 插件要交什么 |
|---|---|---|
| `project.entry@1` 的 `story-update-entry` | 保留原 ID 和 `required`。该标志规定选中后资源缺失的处理，不强制用户启用。指向 `base/hooks/shared/story-update-entry.md`，只说明委托与责任边界 | 项目入口摘要本身交付开发与更新的材料确认顺序，不能等用户打开独立 Skill。完整开发由[原请求](01-目标目录运行分层与数据所有权.md#原请求怎样成为一次可验的开发)承接；具体改稿入口才读 `phases/update.md` |
| `project.entry@1` 的知识索引 | 指向 `skills/story/reference/knowledge/protocol.md`。摘要直接给出从已装插件根到 `knowledge/manifest.yaml` 的相对位置和使用时机 | `direct_change` 选实现前即可打开。协议首段交清单定位、启用项读法与例外取法。知识撰写和升级说明移回适配 Skill。无作者任务时也能查原件 |
| `project.entry@1` 的 `usage-entry` | `base/hooks/shared/usage-entry.md` 只陈述工作身份和结算归属。两份索引页独立启停，均不把操作步骤交给独核 | 摘要注明交付或相关提交前由主会话按已装 Story Skill 使用记录段办理。分别验两项全开、各开其一与全关的物化索引和独核实收。关闭一项，另一项不得重新带入该动作。独立 Skill 按用户显式委托仍可用 |
| `component-design.before_source_binding@1` | action → `hooks/blueprint/fetch-source.mjs` | 目标仓取件和本批来源。只处理被选中的外部单 |
| `component-design.before_discovery@1` | knowledge → `hooks/blueprint/author.md` | 设计作者在发现前取得读法和可直接打开的清单位置 |
| `story.publication_requirement@1` | action → `hooks/blueprint/story-policy.mjs`，初装关闭，项目明确启用 | 只读，不接平台凭据。现行协议（`extension-protocol-v1.md`）消费 `required / review_required / reason / rule_refs`（不新增宿主自动归档字段，外部 `AR*` 单首次静默归档由 DevOps 内部机制直接完成） |
| `component-design.after_design_completion@1` | knowledge → `skills/story/phases/story-write.md`，只有该绑定声明 `document: AR/story.md` 和 `write_paths` | 【目标合同】对应**设计准入完成后、施工编码开始前**（覆盖首次需求开发与 `--supersede` 需求增量更新）；本单写作与返修在签发范围内完成。多份可用写作知识会造成歧义（`b0396522` 下 `mode==='local'` 编码前触发待 [#9](https://github.com/sqsqsq/agent-maison/issues/9)） |
| `story.local_tool@1` | action → `hooks/blueprint/story-tool.mjs` | 在当前作者调用、有效截止与授权写域内处理源和显示文件，或从已传输入生成临时查阅与自查视图，返回实际输出 |
| `story.validate@1` | action → `hooks/blueprint/story-validate.mjs` | 在原生收件后只读检查末稿，未显式选择时不执行 |
| `story.review@1` | knowledge → `skills/story/phases/story-review.md` | 由原始要求或已采用规则触发。启用说明本身不产生独审义务 |
| `component-design.after_design_completion@1` | action → `hooks/blueprint/archive-story.mjs`，不带文档声明 | 仅在原请求显式 `mode==='archive'` 且实例启用该绑定时由宿主调用；**外部 `AR*` 单正常开发首次成文（`mode==='local'`，`review.current===true`）的静默归档不依赖此绑定，直接由 DevOps 内部 `story-cli.mjs publish --archive --initial-silent` 完成备份与上传读回** |
| `feature.before_phase_work@1` | [实际受管作者](../../demo/framework/harness/scripts/goal-phase-runtime.ts)使用 `hooks/coding/author.md` 并依本次必需工具取 `ut`、`testing` 对应页；[独立工程核验者（`work-unit-verifier`）](../../demo/framework/harness/scripts/utils/work-unit-completion.ts#L996-L1003)连同 `project.entry@1` 的 `protocol.md` 一起，在常规整单元施工核验取 `coding`（加实际 `ut/testing`），在仅跑 `ut/testing`（`verifyOnly`）或多 CU `combination` 核验取 `ut/testing` | **不新增独立的 `phase: review` 绑定 ID**（既避免存量升级默认停用新 ID，也避免常规独核多读一份文件）：直接修正既有 `project-knowledge-entry` 与 `coding/ut/testing-author-knowledge` 的索引 `summary` 及正文核验段，让只读独核在首屏索引即识别开卷义务并按原承诺映射关系分流 `results[]` 与 `review.defects`。没有独立作者调用时走主模型的项目入口 |

实际安装必须同时核可用绑定、启用选择、桥、规则文件和工具。能返回退出码 0 只说明安装命令运行过。旧选择保留，缺新入口就按本次许可明确启用，不为迁移清空业务知识或覆盖目标适配器。

**适配只报告能证明的事实。** `story-adaptation/scripts/adapter-contract.mjs` 只按用途列出所需文件和可读性，`adapt-scan.mjs` 用同一结果决定安装准备情况。投递到文件、受控目录操作和真实渠道成功分别取证。不能解析目标脚本的注释、常量或函数名来猜它能做什么。未执行时只能说文件在场。一般接入就绪只表示插件及所需文件就位，不能代签渠道合同。用户明确要求验证某个渠道时，缺有效证据就列未证，不能用一般接入结果关闭该项。无需渠道的本地操作不运行渠道脚本，也没有渠道已验的结论。未知用途交参数错误。

按实际操作核同版输入与输出，不另造凭据台账。受控目录回件只证明该组合同，真实操作按本次授权、真实收件与读回判断。换脚本、改入口或换环境后不复用旧结论。安装游标不能豁免当次操作的核对。

**适配。** `entries.mjs` 只读安装、启用选择、实际加载的桥和资源。已装 Maison `b0396522` 起，通过 `framework-access.mjs:inspectHostExtension` 调用公开零写盘 CLI `extension -- inspect devops --project-root <root> --readonly --json`（`cleaned: []`）取得同构 `inspection` 结果，清退对内部 `scripts/utils/extension-inspect.ts` 的直接模块加载。不带 `--readonly` 的 `extension inspect` 与 `prepare-skill` 的准备过程仍可能写盘或清理，严禁作为只读检查调用。明确停用、选中却缺桥、已装却未适配分别返回。首次空仓适配起草或核验起步知识时，`adapt-scan.mjs` 按知识原件实际格式（`entries / halves / facets`）核每份起步知识的高影响业务条目数 `<= 3`（不按章节数、上下篇或标题数硬切，也不误拦存量升级），防止首装堆砌低信噪比大百科（`H-31`）。

**安装前核版本。** 安装前读取实际版本、受管文件摘要、已有选择和独立资产。同号异内容不能原位替换。中间步的功能试验用新的隔离根，升级试验使用递增的真实候选号，不在已装工程手改内容或清空选择。

| 入口 | 项目实际得到什么 | 接下来的决定 |
|---|---|---|
| 新装 | 原生入口按默认选择物化。`story-policy` 必须显式采用。`story-review` 启用本身不产生独审要求 | 安装者据项目已有选择执行原生启用，复查写作、独审及需要的工具。要求企业交付的项目在首单前查明这条链能否用，不能凭安装成功宣称 AR 会成稿 |
| 升级 | 已有开关沿用。新 ID 不因默认开启而自动启用。区分升级前不存在、原已关、原已开和没有可核旧记录 | `entries.mjs` 提供实际状态和差异，`adapt-scan.mjs` 只提示缺的能力与具体启用动作，按本次授权办理。先保证依赖可用，再开策略。`entries.mjs` 将未选择项从故障中分出。未启用一项不连带停用其余入口 |
| 只读 | `--status / --check` 及统计本体不安装、不清理、不写游标。存在真实旧稿、只读历史或坏件都不得触发采纳 | 从调用前比较桥准备、业务脚本各自的写集。用户明确只读且桥会修复时，走已定位的独立只读入口。不能把直接脚本的零写结论记给整条桥 |

只注册 `story` 客户端桥。`story-adaptation` 与 `story-stats` 是内部子命令实现。升级仅通过宿主撤销仍能证明受管且已退的旧桥和注入，不创建 `story-knowledge` 等额外桥。根入口只给方法位置及适用时机，不列项目知识条目。

配置或清单无法解析时，`entries.mjs` 返回实际文件和读取错误，`adapt-scan.mjs` 没有有效启用范围就没有可签的适配结果。`shared/paths.mjs` 按这次实际授权目录解析已有目录及写入目标，目录外目标不交给写入者。

`knowledge-task.mjs` 在目标设计中只返回查询结果，移除自选导出路径。

<a id="发布包内容归属"></a>
#### 发布内容与维护资料由谁提供

按[发布包内容边界](../../AGENTS.md#发布包内容边界)，从交付源、安装副本一直核到模型读到的最后一句。逐条判断它能否帮助消费模型在当前工程中作出正确决定。

| 内容 | 谁负责，放在哪里 |
|---|---|
| 当前角色要做的决定、输入、动作、结果和无法继续时的具体原因 | 在角色第一次要用的 Skill、方法页或脚本返回处给出。示例标明假设和替换位置，不向其他题材强加业务情境 |
| 项目事实、适用规约、真实模式、渠道及凭据位置 | 由目标仓知识与对接层提供。通用机制只解释如何查、怎样比对和如何使用。已有格式、命令参数、版本标识按实际接口保留 |
| 为什么改、曾经怎样做、哪轮出错、测试结果和维护仓坐标 | 只进入维护仓的[演进记录](../EVOLUTION.md)、[维护经验](../LESSONS.md)、需求方案、评审或测试证据。不得写进交付树、生成物、代码注释、数据字段或模型回件 |

**升级依靠当前差异。** `adapt-scan.mjs` 从实际安装、目标清单及其游标、知识原件、对接能力和有效审查结果确定本次差异。`knowledge-topics.md` 供选题，`knowledge-adaptation.md` 提供当前写法，`knowledge-review.md` 指导独立判断。仅返回受影响对象、当前差异、可执行的动作和完成依据。

现有脚本的存在只说明安装位置。按当前渠道实际使用的动作、参数、返回字段和故障恢复列出受影响的升级项。先用已有契约和无外写证据核差异；没有可用证据时保留未验证，不能靠空文件通过。知识迁入前核旧登记、顺序、覆盖和停用，不能把发现旧文件当作用户选择。当前导入器缺依赖、合法空集合、停用和尚未归类各给自己的恢复步骤。

操作条件归实际接收者，维护史留在发布包外。适配按当前合同与工程原件判断。已有选择和人工内容不覆盖，已有知识无实质变化允许零新增。若仅靠文件格式无法识别仍适用的义务，由适配者对照当前规则与真实项目核实，不能把“没有历史条目”当成适配已经完成。

同一项能力只判断一次。`entries.mjs` 先区分未装、未启用、选择与实际可用性，再给当前用途的缺口。`adapt-scan.mjs` 不通过变更记录推导需要升级哪些内容。四个入口共用当前差异，核对未迁项、内容、清单及审查结果。只有确有写权且已核实才更新游标。知识的文件名和目录名不代表用途，按实际归属核机制坐标。工程可有自己的 `hooks/`。词频、语言后缀和示例不得决定规约是否可用。

知识作者在 `knowledge-adaptation.md` 取得每种合法格式、字段、值域和可用示例。`knowledge.mjs` 负责实际解析和报错，错误返回要指到能改对该格式的位置。适配验收要从没有同类样本的工程检查首份知识能否按该页写出、登记、通过正文核查并被后续作者查到。已有知识读通只证明兼容。交付给开发者的 `protocol.md` 保留消费读法。

授权执行适配时，按实际扩展根把旧 `knowledge/` 迁到 `devops/knowledge/`。同名同内容复用，不同内容保留双方，逐件核清单后才移动游标。游标归 `devops/knowledge/manifest.yaml`。`devops/.adapt/.gitignore` 由插件管理，在本机忽略 `knowledge-review.md` 等工作件。不得依赖 `install-input.json`、另建 `adaptation.yaml` 或为此改项目根忽略项。随仓账本和其锁、临时文件按各自用途区分。适配不遍历、重写或重启既有需求。
