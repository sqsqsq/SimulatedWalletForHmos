# S02 DevOps 原生安装与运行入口迁移

**当前落盘合同。** [S40](../01-批次-联合发行与知识接入/S40-临时独审与业务知识适配游标.md)按 22:15 用户裁定接替本卡原报告和游标位置；以前的已验对象仅供历史还原。


**当前安装合同（修订 6）。** [S37](S37-安装启用后自动进入DevOps适配.md) 取代此前正常首装需再输入一次 `/story adapt` 的操作分工。原包映射、旧资产保护和 S34 的完成门沿用。本页既有三步材料仍可用于独立验证各入口；发布指南只有在同一会话的一条 install 请求真实走完后才标“自动接续”。


修订 3 · 强化交接 · 规格 R01／AC01、AC09a 及 R13／AC13 的路径接入。必读 [S01](S01-同步正式Framework并确认原生接点.md)、[整版规格](../../../../spec/2.0.8/2026-11-28-Extension全场景交付与Story十章技术方案.md)、[反馈、使用记录与安装标准](../../../../../test/regression/extension-acceptance.md#h-安装适配)。开发源位移立即正式实施。原生安装、旧安装职责退场和 Demo 切换分别按下文所列实际接点取证。

## 开发源先切换

直接在开发分支把版本控制中的 `extensions/base/` 整体迁到 `extensions/devops/base/`。以一个可检索的提交固定路径位移及其直接消费者，供 S19–S21 合入同一棵新树。涉及同一路径的修改先对齐该提交，再在新路径继续改。独立的测试域或产品语义工作可以同时实施，不以 S19–S21 完成为本步前置。迁移提交后开发入口和测试定位只认新源。老版本正式包、已装 Demo、历史输入与运行 pin 按其真实版本和所有权保留，开发树无第二份旧实现，也不做路径回落。

同次迁移动作更新开发源消费的打包器、发布器、验证与装配脚本、测试 fixture 和定位帮助、影响映射、现行维护入口、静态扫描及正式计量。先保留旧版本装配所依赖的真正协议，等已证明原生接替的对应环节再退旧职责；旧协议测试用它所属的真实历史输入，开发回归须使用迁移后的唯一新源。扫描实际路径和 `Path / "base"`、拼接的源根、路径常量、glob 及 Git 树引用，检查当前新增改动也命中新影响范围。开发路径核验、计量和相关离线回归随该提交交回。不能拿隔离副本的目录移动代替开发树切换。

## 包和安装合同

- 正式插件声明的供应方唯一真源为 `extensions/devops/manifest.yaml`，声明 `schema_version: "2.0"`、`kind: plugin`、`name: devops`、`version` 及 S03 对应的提供项和绑定；Skill 路径和根索引选项按 S01 已验证正式契约填写。宿主 `doc/extensions/manifest.yaml` 只由原生安装记录注册、来源、指纹及插件和绑定选择。当前源码已有 `provides.phase_rules_overlays` 公开位置，插件相对资源填写 `base/rules/<phase>-rules.overlay.yaml`。不重复登记同一包版本、方法和选择。
- 外网发行根只有 manifest 与 base。内网发行方用同一包身份组合自己的 adapters，完整输入可含 `adapters/scripts/`、`adapters/skills/`；测试装配取 `test/fixtures/demo-extension/` 的模拟 adapters，样板知识和激活清单从该夹具置于已装目标的业务归属位置。外网发布件不得带 demo 原文、模拟脚本、真实环境配置、目标清单、适配游标或使用记录。换版以原生同源机制守文件指纹，并保目标新增文件和合法宿主选择。若目标手改的是内网发件定义的同名 adapter，按原生冲突保护交其实际维护者处理；测试替身不得覆盖真实 adapter。
- 桥的文件名和路径由正式 adapter 决定。按 demo 和目标实际选用的宿主验证，包括 DSH 的 `.dsh/skills/story/SKILL.md`、OpenCode 的单数 `.opencode/skill` 目录、Claude 的 commands 和实际启用的 `.agents`、Codex、Cursor 等生成入口。按 adapter 原生配置枚举，保留四个既有 Skill 的原命令和调用方式。真实桥或 `prepare-skill` 指向 `doc/extensions/devops/base/skills/<id>/SKILL.md`，可从同一个工程真正进入；不增加转发 Skill、手动改桥提示或路径回落。
- demo、模板和业务指南采用项目根相对的稳定来源 `.extension-install/devops`，是放置已验证发行输入的普通目录，位于宿主扩展根之外。每次发布把新归档解到同一个来源位置，并从目标工程调用 `/extension install .extension-install/devops`。由现有发布器装配到临时同级路径、核 manifest 与归档摘要，装配完成后放到该稳定入口；持久登记由原生 install 形成，归档、代码 checkout 绝对路径与临时目录均无需持久。来源目录只作安装输入，不随 demo 签入或打进 Case；需要安装或升级时由原归档在各目标重新装配。安装后另验移开输入，已签入的 demo 和正常 Case 仍由已装资源运行。正式包若采用另一种原生稳定来源语义，须核同样的迁移和重试结果并更新指南及发布器后再采用。
- 首装登记后的洁净克隆、搬迁目录和模板各以下一版正式可用包从同一相对来源实升版，核原生登记 source 值、安装类型、已装指纹与四桥。另一相对目录、仅路径不同的绝对源、同版不同字节都保旧并报告原来源或发行错误。同一归档重跑可幂等恢复。稳定既有绑定 ID，正式件核新增且必须默认生效的时点。占用、写前失败和中断按下表取得生产入口证据。[原生安装实现](https://github.com/sqsqsq/agent-maison/blob/56f8389881e3a74a2b9a866dd53ff2ccd15da92e/harness/scripts/utils/extension-lifecycle.ts)
- 适配状态与知识随目标仓保存。正本是 `<ext>/devops/adaptation.yaml`、`<ext>/devops/knowledge-review.md`，分别记录游标和目标仓独审原件，按 S03 接续。`<ext>/devops/.adapt/` 是唯一日常临时件目录。旧 `<ext>/.adapt/` 仅作为首升历史输入。`doc/usage.json` 留在原有位置。后续 install 保留已有游标、正式报告与 usage，并可从原桥直接工作。

## Framework 资产接入与插件联合切换

S01 从可取得的最新 Maison 源码装配，核源码提交、Release Manifest、文件摘要、子树与依赖测试后，将 `demo/framework/` 和对应测试 pin 依次合入当前工作分支。资产进仓无须旧插件在新版上可运行，也无须等待 S02/S03 或 S19–S21。真实旧 Demo 的项目级 UPDATE、保业务资产和新版插件联合使用由 S02/S03 用同一已接入资产及真实产品包分别取证。插件接点未成立时，工作分支标记过渡态，现用旧组合以固定旧 Git 对象独立保留供另处回放，正式 Case 不使用过渡组合。各接点决定以下范围。

| 实际接点 | 对应验收与前置 |
|---|---|
| 项目级 UPDATE 在真旧 Demo 能成功保业务设置与旧入口；原生 install 接受空根及仅剩旧知识的根，建立有效 2.0 host | 前者决定旧 Demo 首升的项目级初始化是否成立，后者决定保知识现场能否安装 DevOps。仅 extension init 的空根通过，不能代签真实 UPDATE 或保知识首升。 |
| loader/verify 与 prepare-skill 解析 `devops/base/skills`；正式 adapter 实际接管可识别的旧桥并保护同名人工文件 | 决定可签收的新包布局、各宿主四条入口及可退出的旧桥职责；真实 1.x 与 2.0.7 分开验。独立的开发目录搬迁、知识清单与版本计量照常推进。 |
| 原生 materialize 保留他方段与人工字节，能收掉两份根文件的可信旧区块，保留的活动导航满足 G1 | 决定首换时根文件能否正式收口。源码探针的四条 Skill 索引仍需取实际差分，零导航只在实际投递已证后采用。 |
| 正常同源实升版、洁净克隆与搬迁、在途请求保护、坏资源写前拒绝和中断恢复 | 分别决定 H2 的来源、占用、预检、恢复是否通过。稳定相对来源在旧探针中已走通搬迁，须以正式包复演；普通及在途同导航升级均要拿根文件物理零写证据。 |
| 安全发表、清单条件替换、退源；实际蓝图、各阶段作者与独审时点 | 分别约束 S03 的破坏性迁移和实际消费签收。每个时点和角色单独记录结果。它们不阻挡 Framework 资产装配、开发路径切换或不依赖它们的安装探针。 |

用 S01 的探针记录及原始日志区分已通过、部分覆盖和失败。更换源码候选后复验受影响接点。未通过的结果限制表中对应动作，不把整个表设成每项工作的共同门。

## demo 首次切换与原生命令签收

从 `9ea602d3` 的真实 demo 副本固定旧 1.1 根清单及 2.0.7 base 身份、根人工段、实际 DSH/OpenCode 四个已归属桥、13 项知识原件、旧适配状态、模拟 adapters 与仓级 `doc/usage.json`。先按 S01 用正式 Framework 执行 UPDATE，并通过普通初始化及保旧桥判据。清理旧扩展根前，按 S03 处理受跟踪的旧独审报告并留证；保留旧 `knowledge/` 和待迁持久原件，清理其余已确认归属的旧安装内容。清理前对照 Git 原件与现场，差异、未归属资产由维护者查明并保全；本仓 demo 的原模拟对接改从已核测试夹具随环境包装配，和旧实际模拟入口逐一对上，保护未见过的文件。实际桥位于旧扩展根之外，清理阶段留作待接管原件。由工程内稳定来源走原生 install，实际宿主进新版 `/story adapt`。检查 13 个原件、示范启用次序、已装模拟对接、根规则及 usage 后才第一次签入可复用的新版 demo。已批准首装用例的真实 1.x 无归属桥另跑，现行 demo 的受管标记和旧源位置不能代签 1.x。

| 输入 | 原生命令须观测的结果 |
|---|---|
| 同名人工桥、改过的旧桥；缺或坏 Skill 正文；必需阶段资源缺失、类型或路径错误 | 原生错误级别、退出码及受影响资源、宿主和归属明确；`untouched`、`drifted`、`incompatibleBindings` 等须和实际路径核对。目标生产文件、登记和当前可用入口写前保全，成功标志不得掩盖坏入口。修好归属或改用正确发行件后执行同一 install 并实进四 Skill。 |
| 已装版 → 同来源更高版，Skill 及方法改了、根导航未变；同版同字节再进 | 普通宿主实际 install 后读到更高版，核允许写面与两份根文件前后哈希，命令全程对 `AGENTS.md`、`CLAUDE.md` 无实际写、删除、迁名或重建。另以导航真正变化的输入证明跟踪可发现写入并且只刷新本包拥有的导航。 |
| 同样升级时已有活动受管请求 | 原生 pending 给出准确 request ID 和重试指令，保护旧插件、旧登记、旧请求已绑定资源，原生控制新签发；两份根文件在等待和重试全程维持导航同值零写。旧请求正常交回后执行同一 install，读到新版并保留用户选择。记录真正写入的 staging 或恢复文件，与已生效路径的变更分开对照。 |
| 在原生已支持的 staging、替换及登记交界处中断或原生激活失败 | 保存实际完成写、已复原写、留下的 staging/备份、生产版本与可用桥、返回级别、命令及原始诊断。照正式命令给出的路径用同一来源恢复，并核最终资源、登记、根导航、他方与人工资产。旧版恢复失败或只写成一部分须判失败。 |

当前源码出现写后才报告缺资源、占用前暂撤入口等情形时，保隔离证据将缺口交 Maison。发布器负责供应同源、执行公开命令及验收，生产安装与恢复由正式公共能力负责。联合接点失败时，把当前工作分支的组合标为过渡态，旧 Demo、旧 pin 和入口从同一旧 Git 对象独立回放。开发源迁移、Framework 资产接入及不受影响的探针正常交回。

### 两份根文件的清理时点和职责

当前 `demo/AGENTS.md` 和 `demo/CLAUDE.md` 各有 13 条业务知识路径、1 个 story-knowledge 机制入口及 6 条阶段提示，由旧 1.1 根清单的 `provides.knowledge`、`phase_bindings` 经 Framework 的 `renderExtensionKnowledgeRoutes` 生成。Framework 原生物化在 **S02/S03 首次联合安装切换** 清掉该旧受管内容，保留普通项目说明、他方受管内容与人工字节。业务清单已经进入 S03 的私有真源，首次发现与阶段动笔前的方法由实际角色时点取得。根文档承担一般项目入口及按 G1 实测确定的最小导航，根级发文和 Skill 导航限额以有无插件的同工程净增对照确认。根文档的手改无法接替旧声明或新派发。

签收时对比两份真实文件的移除项、保留段和实际写事件，再验证方法可送达、四桥可用、13 份中的应启用项进入相应实际任务。纯知识变化或导航语义不变的后续 install，两份文件必须保持字节与物理零写。S12/S13 用同一候选复验。

## I7 的项目根写面

在现有 `adapt-scan.mjs` 保留 `missingGitignoreLines`、`usageBlockedBy`、`usageWriter` 和 `ensureUsage`，将 `--apply` 旧写面中的项目根 `.gitignore` 追加接到新版 adapt 的 usage 步骤；`--status`、`--check`、`--mark-adapted` 核真实忽略状态和 usage 合法性。旧逻辑里与包覆盖相关的 Git 写面退出。首次 adapt 先只读 inspect 已有的记录，坏原件出声并保留；使用既有 usage 原子写和锁仅在缺失时初始化。已有合法记录与历史归属逐字节保留。

在 `story adapt` 的常规写入分支补目标项目根忽略规则，按已配置扩展根生成锚定的 `/<扩展根>/devops/.adapt/`（默认 `/doc/extensions/devops/.adapt/`）。首升处理遗留目录时同时补精确的 `/<扩展根>/.adapt/`。复用已有 Git 规则追加助手，两处临时件均应命中，日常只写新版目录。新持久报告应可正常暂存，遇用户已有更宽、跨层的规则导致它不可跟踪时按同一 I7 机制报实际规则与所有者。追加前用 `git check-ignore -v --no-index` 核规则来源。保既有规则、已有白名单、无关行与换行；只追加缺失的工作文件忽略及能确实放行该记录的最窄项目根白名单。仅缺行时经一次 append-only 写入向项目根现有文件末尾追加完整规则段（含行界），对不存在的文件独占新建。既有文件使用追加句柄，禁止清空、回写完整原像或把临时副本 rename 到人手维护的路径。并发编辑可在校验后改变内容，写后重开当前路径，核文件身份和有效规则；遇目标被换、条件变化、规则未生效或平台无法安全追加，保留双方现场，报告待续，不用旧原像回滚。事务只证明本次写入没有覆写人工字节；后续外部编辑按当前规则重核。干净重入时零写。遇父目录排除、嵌套或项目外规则、读取/替换错误等导致无法安全放行，输出具体规则、位置与所有者，保原件并让适配待续。验法用独立副本的受跟踪与未跟踪记录，各放项目根 `/doc/usage.json` 忽略规则、已有部分白名单、人工注释与无关规则。执行 adapt 后核 `git check-ignore --no-index`、正常 `git add --dry-run -- doc/usage.json`、实际索引/提交可见性、原样业务日志和 stats，重入查零写；在末次只读校验与写入之间注入不遵守本工具锁的人工追加及整文件替换：核人工改动原样保留，只有当前路径复读并通过实际 Git 检查才算完成，否则留原件并待续。再验忽略源在他方、坏 JSON、短写与权限失败。宿主扩展目录自身生成的 ignore 不承担项目根 Git 归属。保该能力的专项测试是旧 writer 退场前置。

## 文件动作与旧职责退出

| 当前承担者及行为 | 新承担者与动作 | 保住的实际结果 |
|---|---|---|
| `base/package-manifest.yaml`、`adapt-scan.mjs::composeManifest/manifestConflicts/legacyState`、`publish_to_demo.py::compose_root_manifest/compose_extension_files` 复制 base 并把 Story 声明与目标知识合成 1.1 宿主根。 | 迁移真源到插件级 manifest。原生安装／loader 接手包、选择、归属和资源严格校验。S03 的私有业务清单接知识。publish_to_demo 保留发布包白名单、来源和干净目标核对及只读装配身份；改用原生 install 调用，退出 Python 合成与手写安装，`pack_external_base` 负责只打包 manifest 加 base。 | 无旧 1.1 生效、无包内第二清单。缺 manifest、虚假资源或 release 内容越界有真实失败；一切待写输入从正式安装入口校验。 |
| `base/skills/story-adaptation/scripts/entries.mjs::entryPlan/entryMaterialize/entryCheck/initSkillBridgeHook` 调用旧 Framework 原生桥，并保外来根段、判断可信旧桥、校验生成物；`docs.post_check` 钩子和 `contracts/legacy-preimages.json` 支持旧布局退场。 | 正式原生 install／UPDATE 及 `inspect/verify/prepare-skill` 接手桥、根受管段、冲突及差异核对。核上游对可信 1.x 的实际识别；删除整个 `entries.mjs`、仅旧扫描消费的 preimages、`docs.post_check` 入口以及文案和专用夹具。日常 Story 命令不再持有任何物化能力。 | 同一真实 Skill 可用，可信旧内容退出、其他资产保留、改坏或撞名可核；S01 不通过时无接替者，不能先删除接入然后把结果算通过。 |
| `adapt-scan.mjs` 的 `--prepare-init`、`--apply` 安装支路、`--check-base`、`--source-base`、`checkBaseReplace`、`planAdapterMigration` 负责混装升级、自建写前核验及搬运散落脚本；`--status/--mark-adapted` 另有活消费者。 | 安装分支及本版本明确退出的混装兼容删除；将保留的状态、定向适配、独审和 `--mark-adapted` 留给现有 adapt-scan，`--apply` 若保留为动词只做 S03 迁移、目标忽略规则和 usage 初始化，去掉一切机制安装、宿主写入及重复配置。旧状态对接、坏 usage 保护及真实独审保留。 | 安装成功与知识适配完成分开；首次三步、后续一步、不手搬对接脚本。由同一业务工程内的新 Skill 接续。 |
| `hooks/shared/paths.mjs::extensionRoot/baseRoot`、`skills/story/scripts/core/usage.py::ext_version` 和 `flow/routing.py` 生成安装路径、使用版本和下一步命令。 | `extensionRoot` 仍指宿主扩展根，在同一现有模块让 DevOps 插件根固定为其 `devops/`，`baseRoot`、环境 adapters 定位和 S03 清单派生都从该根取得。Python 自带机制以脚本位置取插件 manifest；需要输出项目路径的现有 Python 入口继续从工程根和配置解析。新路径在命令产生处修，常用 `--project-root` 保原语义。 | 使用配置的非默认扩展根可跑，`source_ref` 显示工程相对路径，多个工程互不读错。缺插件或 manifest 有真实错误，不翻查旧包。 |
| `test/scripts/run_multi_case.py::install_dev_source/create_workspace_template` 严格模式目前校验 `base/package-manifest.yaml`、根 `adaptation.yaml` 与同源 base，另有旧合成预览兜底；`test/scripts/check_failure_modes.py`、`test/tests/ext_workspace.py`、`test/config/affected-map.yaml` 仍读旧路径。 | 严格改读宿主与插件两个清单、插件同源 base、目标适配状态及真实 adapter，继续核提交的 demo、模板和 Case 字节／身份。预览复用原生安装所需配套，路径消失就定位失败，其他消费者与 TEST 运行指引随同迁。S12/S13 负责最终单一装配全链。 | 维护测具确实调用新安装和产品命令。无旧复制工具兜底、无静默取维护工作区的开发字节。 |

同一步改计量路径别名。把 `test/tests/test_mechanism_budget.py::canonical_rel/classify_rel` 识别 `devops/base/` 及 `devops/manifest.yaml`，分别与原 base 逻辑路径及旧包清单对齐；业务知识、环境 adapters、内嵌旧适配器路径、`upgrade-changes.md` 与已有运行态排除照旧。原 `budget_report.py::group_by_canonical` 继续消费该逻辑；用两份真正的 Git 树只做 1:1 目录搬迁，核类型、总量一致且 endpoint 与 invested 的 G/X 为零。再改一条指令及删一个机制文件，必须正常进入 G/X。扫描规则不变。

除上表函数外，当前路径检索还有这些现行消费者。迁移后的同一输入应从各自入口继续工作。

| 范围 | 当前命中与处理 |
|---|---|
| 消费模型实际指令 | `hooks/blueprint/{author,reviewer}.md`、六个 `hooks/<phase>/author.md`、`rules/*-rules.overlay.yaml`、`rules/story-reader-rules.yaml`，以及 Story 的 `phases/{design,meeting-read,update}.md`、`reference/{phase-closure,svg}.md`、`rules/inbox_import.md`。替换生成命令和回源路径，S03 同步其中的知识清单指路。 |
| 测试输入与安装依赖 | `test/config/{test,affected-map}.yaml`、`test/scripts/design_fixture.py`、`test/fixtures/demo-extension/adapters/skills/feedback/SKILL.md`、`test/fixtures/yaml/knowledge-contract.yaml`，以及 `test/tests/ext_workspace.py`。前者改实际测试命令、影响路由、装配路径与夹具声明，后者改标准工作区入口。 |
| 保持行为的测试 | `test/tests/` 下的 `test_adapt_source_kinds.py`、`test_contracts_single_source.py`、`test_neutral_knowledge.py`、`test_blueprint_case_closure.py`、`test_story_{inputs,build,update}.py`、`test_evidence_delivery.py`、`test_verify_entry.py`、`test_verifier_report_protocol.py`、`test_material_rounds.py`、`test_figure_view.py`、`test_image_registration.py`、`test_update_checkpoints.py`、`test_run_measurement.py`。改测试启动和配置定位，沿用业务判据。历史 archive、golden、真正旧版 fixture 保其原身份。 |

## 命令消费者与验法

1. 迁 `skills/story/SKILL.md` 的 help、init 本地／系统、状态与续行、材料补录、meeting、update／feedback、archive／restore、adapt 与使用问题反馈，连同 `phases/`、`reference/`、`rules/inbox_import.md`、阶段作者和规则 overlay 里实际渲染的路径。同步 `flow/routing.py` 下一动作、`story_flow.py` 与它派生的命令、`materials/importer.py`、`story-build.mjs` 及同模块的 Story 任务路径。用实装后第一次、已存在的本地材料和失败后的实际输出命令再运行，不能只比 grep。只读 help/status 和本地输入不得调用系统 adapter。
2. 系统 token、fetch/init、archive 与 restore 从同一工程的 `devops/adapters/scripts/token.js`、`story.js` 进入。验证相同身份的取材、可信读回、远端冲突时保留现场、失败不伪装完成。更新的业务反馈仍从既有设计流程进入。**使用问题反馈**的关键句固定为「从本工程已安装的 DevOps 对接中查找 feedback Skill。存在则按它的说明逐字交转用户原话，依据实际回执报告结果；未配置则回复『当前环境未配置问题反馈服务』并结束。」一个配置了模拟的合法工程应能读回该次原话并标模拟；另一个未配置的合法工程应报告未配置，不产生伪回执。保留模拟输出的隔离及错误路径保护。
3. `story-stats/SKILL.md`、`story-stats/scripts/stats.py::collect/run` 从新入口读取原 `doc/usage.json` 与原版本归属。实际使用版本由 `usage.py::ext_version` 读新插件 manifest，保留时计、混合提交、多模型、脏／并发数据和只读 stats 的合同。已完成记录和仅本地产物的历史样本均跑真实脚本；已有记录改版前后不能因安装丢失、重置或补写历史活动。模拟反馈、业务指标和运行装置度量均走各自路径。
4. 在步骤交回中准备 README 快启、Story 使用指南、首次/后续更新、常见问题及环境归属的改稿，S12 用实际命令核实，发布授权时按 S15 的交接同步当前版说明，按真实安装回执明确如何核当前桥。维护契约、GLOSSARY、TEST 和现行运行文档对应更新，过往方案与已冻结证据保历史坐标。另在项目演进记录登记本次职责退出和实际提交证据，当前分发使用说明同本版交付。
5. 从项目根跑 `python test/scripts/verify.py affected test/tests/test_publish_to_demo.py test/tests/test_in_place_adapt_and_distribution.py test/tests/test_requirement_system.py test/tests/test_usage_stats.py test/tests/test_adapt_ownership.py test/tests/test_multi_case_cli.py test/tests/test_mechanism_budget.py test/tests/test_budget_report.py`。移除只证明旧合成与旧混装机理的专用测试，保留其历史对象；将安装冲突、空仓、首次旧桥、同源换版及占用恢复的判据走正式命令。运行 `python test/scripts/check_failure_modes.py` 检查实际 demo，按 S01 比较 AGENTS/CLAUDE 字节及写事件。仓根用 `git grep -n -E 'doc/extensions/(base|adapters|skills)|package-manifest|entries[.]mjs|prepare-init' -- extensions demo test tools README.md` 盘活动命中，保留的旧路径须属于首次旧知识／旧桥输入、历史夹具、计量兼容或明确拒绝的反例。

完成条件是 S01 固定发行身份下，空仓和真实 1.x 分别从原宿主进入四 Skill，真实 2.0.7 demo 可完成首次签入，洁净克隆和搬迁后的 2.x 能用已登记来源升级，目标内容与 I7 归属得以保持，普通或有占用的同导航升级取到根文件物理零写证据，全部受迁移运行命令与失败恢复可复验。开发路径、资产接入和插件联合验证分别交回。对应源码接点未通过时，记录受阻动作及待接替职责。旧运行组合按固定历史对象回放，开发源位移与 Framework 资产接入照常交回。§5 拟 G289/X884，含 scripts_mjs 中临时目录忽略路径及规则校验相对修订 2 的 +G8/+X2，逐文件与保留职责见[安装退出计量依据](../02-安装退出计量依据.md)。S03 的业务清单迁移与身份成本另记。

