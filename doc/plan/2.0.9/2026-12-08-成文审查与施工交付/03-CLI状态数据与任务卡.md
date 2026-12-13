# CLI、状态数据与任务卡

本篇规定目标态接口。主体沿 [v3 §2–4](../../../spec/2.0.9/03-成文审查与施工交付/评审意见/2026-12-07-第三需求draft独立评审-v3.md)，平台接缝按 [v4 §2](../../../spec/2.0.9/03-成文审查与施工交付/评审意见/2026-12-08-对Astra重写评估与draft的独立复审-v4.md) 收口。按固定 Maison 3.1.0 的 interactive 路径实施。下文命令和 JSON 是目标态合同示例，验收需分别查脚本读写、独立业务判断和宿主实际事件。

S0–S6 表示消费流程中的门，S01–S08 表示维护实施步骤。S05 实施消费 S6 的 CU 输入、双稿与原生阶段闭环。S06 实施 update、usage 自动记账及 stats 只读统计。

## 1. CLI 输入与输出

在目标工程根运行 `node doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs`，下文写作 `story-cli`。公开 Skill 保留 `/story help|init|update|archive|restore|adapt|stats|feedback` 的职责及原生续接入口。`/story init <ID>` 映射到 `next --feature <ID>` 的初始化路径。公开 `/story feedback` 继续薄转发目标端 adapters。只在分支需要时读取命令帮助，帮助限 20 行，给参数、调用前置与结果。正常 `next` 每次给一张当前工作卡或终点。首次材料确认和既有授权选择先出可恢复的问题，再接收实际答复。材料提供后的其他需求意见只经质询取得。

| 命令 | 输入与前置 | 输出与副作用 |
|---|---|---|
| `status --feature ID --json` | 有效需求身份，未初始化也可查；物理需求根及 CU 报告目录由原生身份解析 | 单个 JSON，含 `ok, feature, source, stage, outcome, next, evidence`。`source` 由既定系统单身份判定导出 `system` 或 `local`，未初始化也可取得。outcome 为 `action`、`wait`、`complete` 或 `blocked`；已实际发出的真人问句尚待回答时，返回顶层 `kind: "human_question"`、`question`（稳定问题 ID）及 `basis`（本轮有效问答基线 SHA）。其他等待无需构造真人问题字段。纯 Node 只读快路径，观察探针超时上限 5s，不加载 ts-node，不生成任务、计时、暂存、取单或签名。 |
| `next --feature ID` | 当前实际产物、已定授权和人答；首次运行具有 init 请求 | 重建当前门的事实，一次发一张卡。该动作要先派发才能写的派审任务、材料回执或原生请求由本步生成。重入返回当前动作和原件；已达授权终点给结果与证据路径。 |
| `check --feature ID --deliver --json` / `view --feature ID --status --json` | 当前原件及已登记结果；两者均只读 | deliver 输出 `{ok,feature,deliverable,problems}`，交付资格不成立时 `deliverable:false`，命令失败按公共错误信封。view 输出 `{ok,feature,applicable,complete,items,problems,next}`，沿用实际本地阅读结果合同及逐图原因；合法无图可不适用，缺应交 Story、命令失败或畸形结果由装置判为未知。 |
| `import --feature ID` | 首次取材任务指定的需求根 inbox 或 S1 批次；有归类疑问时读同批 `.classify.json` | 按来源路径、版本和摘要记进材料索引，保留原件并生成阅读稿和可读资产；同版本无变化则复用。首次材料提供后的增补、替换与采用变更走获授权的 `story update`。上传与交付各走原入口。 |
| `decide --feature ID --input <json>` | 首次材料确认、既有授权选择或质询所用当前卡给出的 `id,basis` 及实际答复。输入含 `choice`（预设选项时）与逐字 `reply`；可由受调用者写到卡给的工程内路径 | 验问题、当前输入指纹及授权选择，原子写入 state。相同答复幂等返回既有记录，改变答复走当前轮实际新问题或明确纠正。 |
| `project --feature ID` / `check --feature ID` | 当前 canonical 蓝图及采用材料；`check --draft` 仅撰写中可用 | project 建/更新确定性投影、校对受保护区并供续写；check 只读输出问题与因前置不足暂未执行的检查。正式检查要求空待写位归零、引用与附件可达且同源。 |
| `review --feature ID --prepare --reader task` / `review --feature ID --receive --task <path> --completion <json> --receipt <json>` | 分别提交当前审查对象，或派发时生成的任务路径、本次调用的结束信号及回件 | 蓝图 prepare 复用已有有效任务，同输入主动另派用 `--new`（见 Maison 附篇）。新任务分配独立的报告路径；receive 核本次任务、内容指纹、结束信号与报告，登记原件路径及摘要。复跑同一有效接收只读回原登记。质询、全文审查、单图复核共用此收件框架，各自按合同校验正文。 |
| `review --feature ID --prepare --reader unavailable --reason <事实>` | 宿主确无可用独立任务能力，写明事实 | 披露审查状态。全新稿允许按产品授权标出未审；旧报有必修或稿件已变而待复核时保留前报、阻断签收。蓝图必需质询和已点名的图增强复核继续等待真实读者。 |
| `publish --feature ID --register\|--archive\|--restore` | 每次选一个操作。登记需完稿、本版有效审查或适用披露，以及全部必做增强履行（见 §4）；归档/恢复需当前交付授权且远端比较已完成 | register 固定正式 Story 身份；archive/restore 在冲突时返回提问，否则按 §6 核对、写回及逐件读回。多件只部分成功时保留每件可核证据。 |
| `update --feature ID --prepare\|--close\|--restore` | 每次选一个操作，需对应更新或恢复授权；prepare 引用已收输入，close/restore 只作用当前卡指定轮 | 准备共同底稿与快照，导入本轮材料并依影响回到共同路径；close 写本轮差异与收口证据；restore 按轮次还原可核的派生改动。 |

机器 JSON 模式 stdout 只输出一个对象，日志进 stderr。可等待、合法不适用和终点正常返回 0，理由和证据都可读。参数、来源、回件或写读验证失败返回 1，附 `error: {path, rule, observed, action}`；2.x 旧流程格式明确提示旧版收口或按新入口重新 init，保留原文件。内部命令复用同栈模块，公开 Skill 不把一套准备、检查与计时命令交给模型串行背诵。

首次使用例。字段中的摘要值用调用时实际 SHA-256，用户原话来自当次交互。

```text
story-cli status --feature LOCAL-17 --json
story-cli next --feature LOCAL-17
story-cli import --feature LOCAL-17
story-cli next --feature LOCAL-17
story-cli decide --feature LOCAL-17 --input doc/features/LOCAL-17/AR/story-src/answer-input.json
story-cli next --feature LOCAL-17
```

```json
{"id":"materials-1","basis":"<sha256>","choice":"confirm","reply":"范围按这份材料确认，先完成业务评审稿。"}
```

`answer-input.json` 是这次调用的输入件，人答的持久真源只写 state。以上先后关系假设当前卡确实给出导入、材料确认两个动作。已有输入、已有答复或合法直通时，以实际卡为准。

## 2. 状态判定

每次先定位安装、目标、授权和资料，再按下表从最早未满足的适用门推进。原生产物在原处读，state 只记录本层事实与同源引用。仅手工删除侧车、写出同名 Markdown 或把某字段改成 pass 均不能推出闭环。活动 update 的范围与授权独立于初段，不把这次运行的观察停点当成产品请求。

| 当前门 | 可推进时的真实输入 → 写盘／下一门 | 合法跳过或停等 | 失败与恢复 |
|---|---|---|---|
| S0 安装／adapt | `framework-init` 后核宿主根登记、包与版本、adapter/知识归属，按 §6 完成适配 → S1 | 同版本且当前摘要与审查均有效直接复用；升级有知识主题而用户稍后处理，保持原游标 | 缺入口、机制不符、本机审查不符或知识冲突，报告其位置与责任方；补正后从核对继续。 |
| S1 取单／导入 | 第一次取得远端批次（AR）或本地 inbox；按身份、版本、相对路径入索引，阅读稿、资产和本地备份落盘 → S2 | 本地单只做本地取材；成功批次重复调用复用。合法的只图采用按同一材料项登记，并保留来源与资产身份 | 取单失败保留回执到达的事实；导入错误指向文件/分类或损坏原件。未成功件仍待办，可续取首次批次尚未取得的原件。 |
| S2 读会／初析／首次材料确认 | 有会则审核录音稿转写依据、会议行段、纠偏与正式材料采用关系；初析给范围、差异、首次缺件事实与采用清单；真人确认首次已给材料后生成原生 materialization → S3 | 无会议跳过读会；同一首次材料已确认时直接复用 | 首次缺件或出处不明时，说明具体原件及其影响，保全已给材料和已有首次确认。缺件或确认闭合均不自动派发新问题。材料提供后的其他人答通过质询取得；主动补材、替换材料或来源改版只在获授权的 `story update` 中改变采用集。 |
| S3 蓝图设计／独立质询 | 先只读核 materialization 的来源 SHA；`--prepare-design` 后由作者写 canonical、变更时升 revision。首轮用原生 required scopes，随后用 select scopes；按当前候选收件、apply 合并、检查 admission，再写阅读投影 → S4 或合法直通 S6 | 需要人提供事实判断、意见或权威裁决时，走既有质询；设计 owner 采纳的裁决走原生反馈信封校验并由作者合入；外部依赖列责任人和解锁条件，原生 admission 判准入。非 AR 确属 B7 免写的，保留依据、原生范围与授权后直通，跳过 Story 成文与登记 | 缺闭合质询、仍有 blocker、版本或任务不匹配，仍留 S3 并指向新任务或需修的蓝图对象；局部改动用命中 scopes，全局字段变动依法全审。 |
| S4 成文／独立审查／登记 | 以当前准入蓝图生成骨架与机器区；作者写十章和实际需要的增强。同版正式检查、全文审查、点名图复核与登记都完成 → S5 | 有效同键全文报告可复用；合法简单图保留 Mermaid，首稿无读者按披露条件处理 | 文字、图义、获授权 update 后采用的材料或规则键变更重开全篇；只重绘增强件时重看该图；必做图未履行、已知必修或前报失鲜时阻断登记；图面取证和登记条件见 §4。登记失效的现有 CU 暂停。 |
| S5 交付／归档／恢复 | 已登记的 Story 与当前蓝图同版；按授权选择业务终点或交到施工；远端操作执行三方核对、备份、逐件读回 → 业务终点或 S6 | 已明确终点直接到该动作；未指定且需要决定时问一次。只交正式 Story 的授权不启动 CU。 | 远端在准备后变化、覆盖冲突或读回失败，保留既有成功证据并交下一张恢复卡。 |
| S6 CU 与阶段闭环 | 读原生 CU 候选/可施工性，生成当前 CU 来源与义务，再按 §3 的原生阶段序推进并读原生闭环 → 授权终点 | 零 CU 由原生范围说明；同源 fresh 的原生合法复用走既定复用合同。授权只到 Plan 时完成后停，不进入 Coding。 | 当前阶段排队、Verifier 失败或证据失鲜，保留原生报告，按原 owner 与 NEXT 接续。施工中改上游先纠正冻结，再升蓝图、回 S4 重登后续接。 |
| update 活动轮 | 有登记/发布共同底稿与获授权的明确更新请求后，S06 的 `story update` 接收新材料。缺可验证共同底稿时按 E2 报不可比较，保两侧原件与待决差异；普通 init 不采纳新料或代造登记。备份 before，按 B/L/H 合并，业务改变回 S3→S4，必要时回授权内 S6；切材料、文档或施工终点，收口时保存 after/diff 与人读变更说明 | 材料或表达修订按实际影响走最短链。只获准补材时停在材料终点；用户人稿与远端同段冲突须裁决。 | 信封过期、同段冲突、投影覆盖检测失败或未重新闭合即返回当前动作；用同轮 before、来源指纹和已答问题恢复，不重建一轮丢掉人稿。明确撤回只还原本轮仍与 after 一致的派生变化。 |

观察者只在上述真人等待与实际发问对应时请求宿主代答。已经公开给用户但尚未进入 Story 状态的原生问句，凭公开的实际问句识别；普通等待、待准备任务和缺失信号继续观察。等待态命令参数由真实输入生成。

```json
{"ok":true,"feature":"LOCAL-17","source":"local","stage":"S2","outcome":"wait","kind":"human_question","basis":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","next":"decide","evidence":["AR/story-src/materials.json","AR/story-src/init-analysis.md"],"question":"materials-1"}
```

## 3. 原生副作用与交接证据

平台命令的完整输入与实际写盘职责见 [Maison 交互与 CU 输入](02-Maison交互与CU输入.md)。

S2/S3 使用 `check:component-blueprint --blueprint <id> --materialization <json>` 核来源。它是只读核验。准备设计的 `--prepare-design` 装配 `component-design.before_discovery@1` 并送直绑蓝图作者契约，作者写设计候选，已绑定正式版时保留旧 canonical 直至新候选通过核验。独立质询的 scope 由 `requiredQuestioningScopes` 或 `selectQuestioningScopes` 从实际候选与有效前轮派生；收件后按 02 的 interactive 桥使用 `mergeIndependentQuestioningResult` 合并候选的 `review_summary.questioning`。材料提供后所需人答通过质询取得；设计 owner 需采纳的反馈先经 `--feedback` 校验，再由作者合入候选，机器按 P1 定下一 revision 并以原生函数回填指纹与准入。首稿和已绑定正式版的修订，分别按 02 的原生人读稿路径处理。修订候选在旧正式字节和投影之外渲染，准入后才刷新正式投影。以最终 canonical 的 `checkCanonicalComponentBlueprint`、实际准入和零 blocker 解开 S4。

写操作四态按 02 的三类原生对象及地址挂载。外部写操作挂 `contracts[i].operation_outcomes`，以 `contract:<contract_id>` 加 `operation_id` 定位。满足原生运行时触发条件的内部写操作挂 `runtime_data_flows[i].mutations[j].operation_outcomes`，以 `view:runtime/flow:<flow_id>` 加 `mutation_id` 定位。其余本端写操作挂 `decisions_and_gaps.decisions[i].operation_outcomes`，以原生单数 `target_ref` 指向 `view:<v>/node:<n>`。以稳定 ID 投影到 Story 与 CU，避开 CU schema 的封闭对象。脚本核结果分支、引用及同源，独立质询、Story 读者和阶段 Verifier 核业务语义。全局字段变化依法扩大质询范围。

S6 每个活动 CU 的短请求是 首次在 `<cu>/cu-requirement.md`。若旧短请求字节仍为已签输入，保留原件，新请求按附篇 02 使用 `<cu>/context/<完整短请求SHA>/cu-requirement.md`；上限 3000 UTF-8 B，含登记的正式 `story_sha256`、蓝图 revision、本 CU 的业务边界、验收 ID、写操作义务、采用材料及人答位置，并逐项给原生可认的 `doc/features/.../*.png` UX 原型路径（允许其它原生支持的图片格式）。测试需按实际请求、绑定身份与原生观察到的原型核验，路径断言随同迁移。Scope 显式给用户授权的实际目标（例如 `--prepare-scope --completion-target request --requested-phases spec,plan --requested-results spec.md --requested-results plan.md --requirement-file <cu-request>`）。每个结果独立重复传参，逗号只用于 `--requested-phases` 的阶段列表。已有 acceptance 时若原生自动排 Plan，但本次需要的 Spec 既无 fresh closure 也无原生有效复用，先由同一 owner 实际走完 Spec，再走 Plan。使用 strict，或者在目标确有 balanced 配置时保留所需的 Plan Verifier，并以已签发请求为执行前置。

独立阶段动笔前按 02 由实际 owner 走原生准备、冻结及修订转交。standalone 已闭环且空链时，`--correction-init` 只登记纠正对象；保留出生候选与旧短请求，按 02 由当前 Feature owner 重验并消费合法的 scope revision proposal，不能覆写冻结、不能强建空 run；仅实际存在待转交的未完阶段才准备 run。Spec 先走原生 fidelity initializer，Spec 或 Plan 缺 typed 投影时走 `prepare-blueprint-design.ts`。经 Story 前台派发的作者收到当前阶段义务卡再写稿；裸原生 CU 和普通 Feature 按 [Q1 的实际入口](03-批次-施工接续与真实计量/评审意见/2026-12-09-S05返修与S06开工质疑裁定.md) 从原生请求及生效知识读取，不假设已有 CU 卡。写稿后运行 `harness-runner.ts --phase <p>`，按原生执行检查、post_check、pre_verifier 与签发；post_check 在受管请求下透传 `MAISON_GOAL_RUN_ID` / `MAISON_GOAL_ATTEMPT`。仅已签发且原生 NEXT 要求时单独调用 `--execute-verifier --phase <p>`。同主题可复用证据时按 NEXT 直接收口。随后按原生 `--sync-closure` / receipt / 当前证据复核。已有 attended run 由原请求持有和推进。已有冻结需改原权威源时，先走原生 `--correction-init`／范围变更手续，再改源与升版，回 S4 重登后，依 02 保存新请求并按原生同 owner 范围修订/合法后继接续；未签发修订就保留原件、报告阻断。仅做原生状态检查的命令保持只读。

## 4. 数据身份、回件与图

`AR/story-src/state.json` 由 CLI 唯一更新。采用版本字段 `schema: 1`、需求身份 `feature` 和以下持久事实。未发生的对象省略，`status` 的 stage/outcome 从它们及当前原件派生。由原生拥有的 Blueprint/CU/Verifier closure 留原处，更新快照、适配游标和 usage 各按自身合同持久化。

| state 字段 | 内容与读法 |
|---|---|
| `gate` | `{id,basis,decision}`，decision 指向 `answers` 中同基线实际答复。materialization 与首次材料确认共用当轮采用集及已生效人答的摘要。 |
| `answers[]` | `{id,basis,question,options,choice,reply,received_at}`。保存实际提问原义、能选的选项及人答原字节。人读材料或 Maison 反馈信封可按此生成。同题新答保留旧答与原基线。 |
| `reviews[]` | `{kind,task,report,task_sha256,contentKey,received}`，其中 received 处理前可省略，成功时保存本次调用关联、报告 SHA、结论、开放发现引用、待复核图 ID 和视觉读证据。task 和 report 均是需求工程相对路径。新任务保留前报，不重写最初接收件。 |
| `story` | `{story_sha256,blueprint_revision,blueprint_sha256,textKey,figureAssets,review,registered_at}`，指向当前已登记的正式字节、采用的审查和图资产。当前 canonical 同版性检查以 revision 和 SHA 同时为准。 |
| `delivery` / `update` | 已实际选择的交付 `{target,decision,receipt?}`，receipt 指向发布回执。更新准备、收口和撤回按 §6 的更新轮合同。 |

`AR/story-src/materials.json` 采用 `{schema:1,items:[]}`。每项 `{id,kind,source,version,sha256,reading,assets,adopted}`。source 含原件相对路径及可得的远端身份，reading 可省略（只图或未转换），assets 为带路径与 SHA 的有序清单，adopted 可携采用关系及实际依据位置。获授权的 `story update` 替换材料时，保留旧项供溯源并明确当前采用项。会议、人工答复和阅读稿以来源指向及摘要并入真正消费的材料集。不可读来源明示；材料散列用于核对所指版本。首次 import 记录已取得项；作者初析时明确实际采用的来源和用途，首次确认闭合后由本轮采用关系定位到这些条目的版本及摘要。来源物化、蓝图质询任务和 Story 的输入读取相同的采用关系。未采用项和单纯库存变化不进入材料门的 basis；质询答复关联实际问题和这组依据，不借答复改写需求材料。

审查身份用两个层级。对文本确立 `textKey = SHA256(canonicalJSON(sortedRolePathHashRows))`。输入包括正式 Mermaid 态 Story、canonical 蓝图、采用材料／会议／人答与任务判据（包括十章合同）的内容 SHA。行按角色与 POSIX 相对路径排序，采用 UTF-8，无平台换行依赖。计算任务判据时用规则及输入指针，生成的 key、报告路径或时间不回喂；本次 task 完整字节另算 `task_sha256`。图资产层 `figureAssets[id]` 保存对应增强资产 SHA。SVG 有本地引用时，按 SVG 内容与其实际引用资产的已排序路径/SHA 树派生图资产摘要，单独保留 SVG 原文件 SHA。全文任务的 `contentKey` 等于 textKey；单图复核等于 `SHA256(canonicalJSON([textKey,id,figureAssets[id]]))`；蓝图质询等于本轮候选 SHA 和原生 scope 输入指纹的有序组合 SHA。前版文本变化重审十章并逐项核销旧发现。仅图资产摘要变更按受影响图重新复核，文字语义稳定时复用全文审查。报告归档可用短 key 目录，判同一对象时使用完整 SHA。

正式图义在 `AR/story.md` 的 Mermaid 与邻接正文。镜像与阅读视图可再生，发布与哈希统一取 Mermaid 正式字节。作者用三方交接、双计时、异常恢复、跨端迁移找候选。只有确实难追且图形化能用同份事实改善时，随成文做同 ID SVG。独立读者逐图核业务关系与阅读障碍。关系错漏退回原作者修正式图义。关系正确、版面困难且具增强收益时，读者在报告点名对应 ID，成为必须交付的增强。简单 Mermaid 无需逐图解释。

- **必做增强履行（`enhancement_fulfilled`）。** 每个必做 ID 均有 `AR/figures/<ID>.svg`，通过 `docx-svg.py` 的 XML、viewBox 与本地引用安检，且独立读者核过当前资产的源码结构、分区排布及与 Mermaid、邻接正文的业务语义一致性，所有阻断发现均已关闭。缺件、结构或图义未过、缺本版独立复核都阻断登记，不能以 `none` 或未审披露代替必做资产及独审。
- **图面视觉取证（`visual_verification`）。** 独立读者实际能看到该版 SVG 渲染图时，必须核图面并记 `rendered_view`，确认布局可读、关系可追且确有阅读收益。视觉模型能力与宿主工具支持的文件格式分别判断。同版可信渲染生成的 PNG 可以作为实看输入，证据定位到原 SVG 和所看图像。当前安装的 DSH `read_image` 拒绝 `.svg`，本机格式证据见总方案。仅当当前独立读者没有可达的渲染图，且已完成结构与语义复核时，记 `source_only` 及其所核内容、图面不可达事实和视觉收益待证。`source_only` 可以凭已履行的必做增强解锁登记，图面收益留 S08 在可实看环境取证。生成、同源核验和登记采用同一合同。

### 调用者收件合同

CLI 为每次委派落 `task.md`、记录任务和目标报告，父会话只把原路径和产出位置交给隔离读者。任务首行明确范围以文件为准，读者直接写唯一报告文件，再在本次任务成功结束时回短 JSON。短回件使用同派发目录内的报告**文件名**，避免完整路径挤破 200 UTF-8 B。

```json
{"status":"ok","report_path":"reply.md","sha256":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","blocker_count":0}
```

`status:ok` 是成功产出回件，blocker_count 可大于零，报告结论从原件读取。路径是卡分配报告的文件名，实际定位由 state 绑定的报告目录给出。全文或单图报告首页含 `contentKey`、结论与可消费发现。首次全文报告保留第 1 章先读的实质回答，再覆盖十章和本轮必读材料；接续优先使用同一隔离读者。新宿主或原读者不可续接时，新隔离读者重读完整稿并逐项核销原发现。接续报告写出原发现由何证据关闭或仍开放。报告结构用于接收与定位，业务文风及结论由独立读者判断。

调用者把当次任务卡派给隔离读者，等待同一次真实宿主调用成功终止。蓝图质询收件还须显式传入当次独立读者的 `--provider`。对已受理的 invocation，可从现有 `reviews[].received` 查到原任务；同任务同回件可复用，已归属另一任务的完成通知应拒绝。未有收件记录时，调用者须从这次派发的原生返回取得完成信号，脚本核指定任务位置、原件与报告头；本地提供的标识不能自行认证宿主写者。同步任务以本次 Task 成功结束响应为准；DSH 后台任务须等同一子代理的成功终止通知及返回正文（挂起、失败或停止不能收件）。完成后只调用一次 `--receive`：`--task` 使用当次任务卡原路径，`--completion` 提交把派发与终止关联起来的最小宿主可见标识和终止状态，例如 `{"invocation":"<host-call-id>","state":"completed"}` 或后台返回的子会话标识，`--receipt` 只传该次结束响应中的 ≤200 B 回件。CLI 在同一接收事务核任务与当前对象指纹、结束信号、回件和指定报告，再写入调用关联与收件。未见成功终止、调用关联不上、只有盘上报告或报告字节不符时留待收件。保留原件与失败原因，优先补收同一次的有效回件，失去调用结果才在同对象另派。

产品脚本核对任务、调用者提交的本次结束信号、报告字节、报告头、结论和当前对象的一致性。以下以蓝图独立质询为例；两个命令之间实际派发并等待完成。

```text
story-cli review --feature LOCAL-17 --prepare --reader task
story-cli review --feature LOCAL-17 --receive --task <task-path> --completion <host-completion-json> --receipt <child-receipt-json> --provider <实际独立读者标识>
```

DSH adapter 声明 `tool_event_provenance: none`，没有可用于文件作者认证的运行签名。产品的调用关联不是密码学签名，也不从私有宿主日志推断。测试用保全的 `native-sessions` 关联父派发/子实际写盘/子完结回件/接收文件 SHA，查明首次来源及父会话有没有代写。缺事件标缺证。原生 Verifier 保持其自身报告合同与独立进程留档；对同 subject 首报仅核原生 `independent-<target>` 留档或首次可证 SHA，退出本层自定义四键报告和重复聊天正文。

## 5. 任务卡与计时

任务卡按 UTF-8 字节计首屏 ≤4 KB（常态 ≤2 KB）、≤35 行，槽位固定，中文句式自由。`--help` 每个入口 ≤20 行。完整的独立任务文件为正文和本轮依据的导航，Story 独审 ≤12 KB，首轮蓝图质询目标 ≤15 KB；修订轮局部 scope 目标 ≤5 KB，全局实际命中按原生范围完整覆盖。超首屏时给权威路径和精确小节／行段，先给必须读的结论依据和近处跳转，按需展开任务文件和原始材料。超过有硬上限的交接包时压去复述并引用精确段落，所需原生范围、义务和原型列表保留；原生质询允许携完整范围，且明确报告字节数。CU 短请求 ≤3000 B，`<cu>/context/cu-obligations-<phase>.md` 由阶段准备动作在派发作者前生成，首块 ≤4096 B、前 50 行直出义务、单行 ≤160 字，后续每块沿同一上限；`pre_verifier` 注入 ≤3072 B，完整对照表超限时落 `<cu>/context/verifier-obligations-<phase>-<完整内容SHA>.md`，注入汇总和唯一精确路径，保留全部义务。`--help` 和短卡应能提供可运行路径，无需倒读工具源码。全仓消费可见字数 ≤85,000，按总方案计量，首屏预算与总预算都需报告。

一张 S4 成文卡示例。材料项与图 ID 均由本轮实例选择。

```text
当前阶段与唯一目标
S4，在已准入蓝图上完成 LOCAL-17 的评审稿。

必读输入
blueprint/component-blueprint.review.md §范围、设计对象与结果
AR/story-src/materials.json 当前采用项；读相关阅读稿的业务条件段
phases/story-write.md §十章承载规则；按复杂图候选读取 reference/svg.md

产出与硬条件
写 AR/story.md。验收编号可定位，写操作结果与蓝图同源。
第 1 章交代背景、范围和责任，前四个关键承载章以独立阅读效果核图。
增强图保留同一图 ID 和正式 Mermaid 语义。

合法豁免
简单图直接保留 Mermaid；图或原型不适用时按对应章合同表明事实理由。

完成后的命令
story-cli next --feature LOCAL-17
```

五槽派生覆盖下列常用卡，推进命令用§1 的现有动作。每张只给当前角色动作，问题或调用参数从本轮 state/原生输出取值。

| 卡 | 目标与必读 | 产出和核对 | 合法分支／下一动作 |
|---|---|---|---|
| S1 导入 | 认领 inbox 与实际取单回执 | 原件、采用身份、阅读稿、图资产可定位 | 本地无远端；`import` 后 `next` |
| S2 读会、初析或确认 | 分卡读取会稿行段、采用材料、初析中的实际缺口 | 会议信息可追源；首次确认只认已给材料对应的人答及基线 | 无会略读会，已确认直接用；等待首次确认时走 `decide`，后续其他人答走质询 |
| S3 作者或质询 | 原生材料输入和 prepare-design；独立读者按候选和命中 scope | 作者写 canonical，读者对照当前候选写原件 | 局部采用原生 scope；按原生缺口修后 `next` |
| S4 独立审查或图审 | 原样任务先读第 1 章，再读全文与关键依据；单图按待办 ID 和图邻接正文 | 子代理直写，回件只带本次结果摘要；按图/原决议核销 | 有效同键复用；`review --receive` 后 `next` |
| S5 | 当前登记、交付授权和远端差异 | 要么交付终点，要么逐件读回和备份 | 无远端时直出本地结果；有冲突先 `decide` |
| S6 | 只读本 CU 请求、阶段义务、原生 NEXT 和未闭合项 | 以原生作者、Verifier、receipt 交付当前授权阶段 | 同源复用/零 CU 说明依据；继续同 owner |
| update | 本轮 before、L/H 差异和本轮终点 | 只改相应派生件、保人稿、人读差异可追溯 | 已有同轮授权则续接；`update --close` 在本轮条件闭合才执行 |

### 记录真实工作与完成事件

`usage.mjs` 保存现行 `contracts/usage.json` 与 stats 的共用字段。保留原需求身份、未提交旧实例替换、已提交历史保留、自报 agent/model、不入库的两阶段去重事务、原子写和记录锁。没有身份与实际工作时不立计时。`story-cli` 的实际工作入口自动计时，事务待写区放工程级 `doc/` 的既有非受保护位置。静态作者知识绑定只送达文本，模型无需手跑 begin/finalize。重复调同轮保留最早可靠开始，失败或重新启动保留原点，成功时间取一次并先固定待写值；写入失败续同次记录。

| 对象 | 真正 begin | 成功与结算 |
|---|---|---|
| Story | `next` 首次实际进入该轮取材前，或进入受影响返修的执行动作前。只预览和只发等待卡无 begin。 | 本轮正式登记成功当场取机器时刻，对应原登记事务，同一轮重复登记只返回已有结果；真实返修已另起一轮时，工作后按当次成功事件结算，正式字节恰好不变也成立。 |
| update | 实际进入本轮取材时记录机器时刻，由 prepare 转交到本轮 record.started_at。 | 本轮 close 写 record.closed_at。保留已收口轮数及缺起点轮，撤回不抹完成历史。 |
| 六个原生阶段 | 经 S6 调度时，在实际 owner 派发本轮阶段作者前由 `story-cli` 自动记录。纯预览或独立读者不计。直接调用裸原生命令而缺可靠起点时，按下文披露 `timing_gap: true`。 | 同次成功 sync-closure 或正常推进/交付收口时消费该轮原生 receipt 与当前 fresh 证据；原生 sync-closure 的 `closure_commit: committed` 和 `already_committed` 区分本次跃迁与读到已有闭环。终点取此轮闭环成功时刻，推进恢复可用已落盘的 `closure_commit.committed_at`，并通过该对象的 `receipt_path`、`evidence_manifest_path` 关联原生证据。原生 `closure_commit` 本身没有 owner 字段，按本次执行绑定及原生 receipt 判归属；需与当前 owner、阶段、当次交接及开始一致，且与开始有有效时序。缺明确成功事件时继续等待或披露。 |

首次遇到已有历史 fresh closure 可供原生复用时，复用工程证据，别把旧结论归到新工作。直接跑原生且没有可靠 begin 的阶段，仅在能够由本轮的有界调用或原生交接确定这是实际新完成时登记完成缺口。重入时从当前执行绑定和可核原生证据辨认完成；只有盘上 `closure_status:"closed"`、含糊的关闭时间、文件 mtime 或一次 stats 访问，均不足以归为本轮。没有新闭环时保留未结算起点。不能从原生 author/readout 取得可靠 begin 的直接路径按缺口披露，现有适用 hooks、实际送达和归属验证要在实施与里程碑实跑时分别确认。

入库仍为 `{schema:1,requirements:{ "<编号>-<身份时刻>":{ext,fw,agent,model,steps} }}`。`steps` 沿原合同，包括 `story`、`story update` 及六个原生阶段。有起点的已完成轮累加可核 `spent`；无起点的首次完成行是 `{}`（update 保留 `rounds`），不填零或改写旧累计。有旧累计时追加缺口在本次返回的 `timing_gap:true` 和说明体现，保留既有 schema。stats 对只靠当前入库事实无法定位到的该类缺口不补写、不推断。事务待写区保存按当前证据计算的绝对目标值，重试赋值、避免二次相加。

`/story stats` 只读当前 `doc/usage.json` 快照与固定 Git HEAD 的可达历史，工程内零写、零补录。保留逐需求步骤、耗时、运行版本及自报模型、贡献与提交归属、团队汇总和缺口披露的既有报告。按需求节点的提交前后结构变化归属，混合提交为每个需求计整笔加减并标混合，人数与提交数去重。旧 `stats.py` 依赖 `usage.parse` 的只读协议，退出写入端的 Python 模块时将最小 schema 读取与解析留给 stats，共用 `contracts/usage.json`，不保留第二套 Python 写入器。

## 6. 适配、发布与恢复场景

适配入口保持原有分权。根 manifest 负责安装状态，包 manifest 负责公共入口与绑定，目标知识目录维护正文与适配游标。安装与升级由 framework-init 和发行包更新处理，entries 核原生实际物化结果。首装按目标事实写起步知识并完成四维独审；后续按游标逐主题判适用。保留 `adapt-scan.mjs` 的 `classifyKnowledgeDoc`、`scanKnowledgeDocs`、`syncBizKnowledgeManifest`、`pendingKnowledgeState` 行为，1.x `doc/extensions/knowledge/` 中适用的现有知识进入 2.x `doc/extensions/devops/knowledge/` 的迁移与登记流程；检查相同项可复用、冲突明示、重复执行不覆盖业务改稿。当前知识报告和入口校验成功后，`--mark-adapted` 写 `adapted_for` 及 `reviewed_knowledge_digest`，`--status` 只读。1.x 知识迁移的保留不扩大到旧版需求状态与旧合约 usage 文件。

demo adapters 保留 `node story.js <fetch|archive|restore> <AR ID> <token> [--project-root …] [--out …]` 的调用行为、成功字段与错误边界。只传既有外部 Markdown 件。下表约定新原件与测试装置的共同读法。SHA 均为原始字节的完整小写 SHA-256，时间为 UTC ISO 8601；新发布与更新回执的路径均相对当前需求根，fetch 沿用当前工程相对路径。带 `?` 的字段尚无事实时省略。

| 真源和写入者 | 字段及读取合同 |
|---|---|
| `AR/story-src/fetched.json`，adapter `fetch.js` 写 | 保持 `{mode:"fetch",reqNo,parentNo,rrNo,fetchedAt,delivery_requirements:{design_reference:boolean},items,review_out?,delivery_return?}`。逐件保留 `name,ticket,status`，取得字节的件保留 `origin,sha256,digest,bytes`（短 digest 沿用外部返回合同，身份比较取完整 sha256），已落盘件带 `saved`；`status` 沿用 `fetched/same/absent/failed`。批次 `.receipt.json` 保留对应 items。取材失败仍记录逐件结果；系统单缺回执、票号不符或交付声明非布尔时，发布及 submitted 探针均报告缺证。发布事实由下行持有，fetch 刷新时据其分类回流，禁止复制另一份可独立变化的覆盖状态。 |
| `state.json.story`，`publish --register` 写 | 使用 §4 的 `registered_at,story_sha256,blueprint_revision,blueprint_sha256`。只有当前字节和 canonical 同版才具有当前登记身份。消费端和测试探针引用同一登记及只读交付资格；旧登记存在不足以放行。 |
| `AR/story-src/publish.json`，发布协调器根据 adapter 写入和读回结果逐件原子登记 | `{schema:1,feature,archive:{id,registered_story_sha256,prepared_at,completed_at?,items},restore?:{archive_id,prepared_at,completed_at?,items}}`。archive.items 按远端稳定件名 `AR-design.md`、`design-review.md` 索引，值为 `{local_path,local_sha256,remote_path,before?:{path,sha256},published?:{path,sha256},written_at?,readback?:{sha256,at},error?}`。正文当前源为 `AR/story.md`，设计参考为 `blueprint/component-blueprint.review.md`。系统夹具对应 `design.md`、`attachments/design-review.md`，已核副本对应 `.backups/published/story.md`、`.backups/published/design-review.md`。覆盖前备份落 `.backups/cloud/`；读回等于本地内容才记本次件完成，所有已选件完成才写 `completed_at`。重试沿同一 id 补足，不因附件失败抹去成功正文；已有写入事实但读回失败依旧保留覆盖前备份。 |
| 同一发布回执的 `restore`，`publish --restore` 写 | 只作用 `archive_id` 指定的覆盖。items 用同一远端键，值为 `{backup:{path,sha256},expected_remote_sha256,observed_remote_sha256,written_at?,readback?:{sha256,at},error?}`。实际读回等于备份才记成功，逐件保留失败与已成功原件；恢复后的件不再当作当前交付。fetch 对外部字节的来源分类同时看所指归档、可信覆盖/读回与已核恢复，遇身份未知保留疑义。 |
| `state.json.update` 与轮次 record，`update --prepare/--close/--restore` 写 | `{open:null\|{id,record},closed_rounds:[{id,record,closed_at}]}`；id 为轮次的稳定身份，record 引用轮次记录路径。轮次记录为 `{schema:1,feature,id,started_at?,opened_at,inputs,before,after?,diff?,closed_at?,restore?}`；inputs、before、after、diff 指向轮次保存的原件或清单（`{path,sha256}`）。restore 记录 `{at,items}`，逐路径保存 `before_sha256,after_sha256,observed_sha256,action`，action 为 `restored/preserved/already_restored`；合法不存在一侧用 null。prepare 固定 before 后写 open；close 完成 after/diff 后追加一次 closed_rounds 并清空 open；restore 保留闭合历史，不制造新的 closed id。第二段以起跑时最近闭合 id 为基线，仅当前 id 新闭合且 open 为 null 才判结束；坏账或缺账为未知。 |

每次做新发布准备前保留被替换的回执原件及其引用的备份字节；`.backups/published/` 的固定名只代表当前版。覆盖准备先固定已选件、比较结果和已有远端的备份；adapter 在远端写入确认后、开始校验读回前登记 `written_at`，进程中断后先取同件现状再判定补校验或重试。外部尚无同件原稿时回执不造备份，恢复据实报告该件无可还原原稿。产品命令与原外部调用共用这份逐件写入结果；fetch 的 `delivery_return` 从发布原件推导，不再往取材回执写独立 `body_write` / `restore`。归档的同件读回结论和恢复状态以发布原件为准。

S04 将测试夹具 fetch 的回流判断与 archive、restore 同切至单一发布回执，S08 再将已验模拟实现同步进 demo。S04 同步发布命令、`end_target.py` 的 story:local / story:submitted 以及 `run_case.py`、`phase_state.py` 的登记与读图接缝，并将配置 `gates` 切到新命令。submitted 探针额外核有效取材声明、当前登记、批准件集合、实际本地与已发布副本字节及系统同件字节，测试不上传。S06 同步更新开闭读者与第二段判断。S07 用真实适配入口组成端到端离线夹具，历史日志兼容仅留评价侧。任何旧格式都不作为当前运行的成功后备。

| 同一合同里的恢复 | 已有事实 | 必须观察到 |
|---|---|---|
| 取材后回到当前确认 | 同一批已导入，答复写入后调用中断 | `next` 根据题号与基线读出已答，跳过重问；采用集沿用首次确认；材料变动由获授权的 `story update` 处理。 |
| 报告在盘，结束回件未到／错误 | 已派发的报告和本轮任务仍可查 | 不以文件存在签收；同调用结果可补收且不重写报告，失去调用结果则另派且保留前证据。 |
| 发布成功件与失败件共存 | E 为刚取回的远端现状，B 为上次允许覆盖的基线（含已实际承接的 documents 轮），L 为本次已登记待交内容；回执已有某件写入/读回 | E=L 时只读回并登记已完成，E=B 时允许写入，否则给用户差异。人的继续覆盖授权绑定该件当次 E 与 L 摘要。失败件先重新读回再判，正文覆盖前能定位那一次备份。 |
| 恢复远端失败后续接 | 有针对那次覆盖的恢复准备和覆盖前备份 | 恢复比较中 B 为那次覆盖后核实的远端正文，L 是目标备份，E 是刚取回的远端正文；E=L 只核读回，E=B 时可写。远端写入仍核准备时身份，完成后同件读回。远端变了则重比并确认，不用老备份静默覆盖人改。 |
| update 人改与本轮派生变化同在 | B 为已登记或已发布基线，L 为本地有效稿，H 为新材料/批注/人改稿 | 非重叠变化保留、合同冲突留真人裁决；撤回只还原仍与 after 一致的派生文件，后续人稿和既有提交受保护。 |
| 原生旧闭环仍在，新一轮已起 | closure owner/receipt 或有效时序与当前轮不匹配 | 无新增耗时或完成行；新本轮 closure 后按事务补收一次。stats 任何时点均零写。 |
| 旧知识有待迁项 | 1.9.9 夹具含已有条目、待迁条目和明确状态 | 连续适配两遍旧知识与目标知识不丢，不重复登记；冲突或知识审查缺失时不推进游标。 |

发布验证在 demo adapters 外部 CLI 入口取 fetch、部分归档、恢复及同件读回证据。图义、业务裁决、原型是否真正送达原生作者和耗时覆盖以各角色实际输入、实际事件和可读产物验收；离线用例核产物身份、边界与恢复，不锁产品卡的中文句式、业务专名或示例 ID。
