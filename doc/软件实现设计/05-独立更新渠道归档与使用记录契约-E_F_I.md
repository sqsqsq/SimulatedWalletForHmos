# 独立更新（E）、渠道归档恢复（F）与使用记录结算（I）契约

[返回软件实现设计总览](../DevOps软件实现设计.md) · 动态状态流转见[第四幕推演](../需求开发全流程推演/05-第四幕与反查-更新归档结算与可达性索引.md)

<a id="impl-e"></a>
### E　更新与撤回

| 用户意图 | 由谁接收，怎么改 | 明确的结束条件 |
|---|---|---|
| “把 Story 这句表述改顺一点”（经只读盘点确认已有现稿、零新件、零远端差异、零行为变化的纯措辞润色） | 先走只读盘点确认无待导入件与在途活动调用；`updateInputs -> updatePrepare -> updateApply`（写前复核无在途调用）`-> updateClose` 局部修改现稿并留前像（无变化或只读查询不建新轮次） | `updateClose` 为正常终点（不串联 `restore`），记 `story update` 一次。不重开蓝图与施工，不自动上传（已建 `updates/` 记录后静默归档亦永久关闭，未重过同版独审前写口硬拒外写） |
| `/story update <单号>` 或收到新材料、远端变更与需求评审意见（**需求更新主路，含有稿与无稿单**） | `update.md` 先走只读盘点（`import(inventory, mode="update", --session-ref)` + `status`）与三段式补料确认（同轮只问一次）并提交 `import` 确认（即使零新增文件沿用全部现有材料，也携 `mode:"update"` 与当轮 `--session-ref` 持久化至 `materials.json` `notes.source_selection`；只读与无变化不写）；**有现稿 `V1`** 时调 `updateInputs` 冻结前像与当轮更新引用，**无稿单**不造空稿不调 `updateInputs`；随即携同一蓝图身份调 Maison `--prepare-source`（引用物化 `source_refs` 判档）→ `goal-mode-entry.ts --prepare-run [--supersede <当前原交付根run>]` | **触发 Maison 先按新材料增量修正蓝图 → 在蓝图准入后、编码前生成/更新 Story `V2` 与同版独审（有稿单由 `updateClose --request-file <后继request_file>` 交叉核实当轮选用/引用、后继 manifest 所指请求及受管 `V2` 与附件归属后收口且不重复记账；外部 `AR*` 单无论此前有无现稿均主动提示用户确认，同意后携 `--sha256` 与 `--selection-sha256` 归档） → 自然触发后续编码、单测与工程独核** |
| 另有明确要求撤回本轮本地更新 | `updateRestore` 比较写入前、本轮写后归属（`ownedAfter`）和当前字节，先定保留正文，再保其引用图和人改 | 本地稿与图可重新使用，不重复记账，不访问远端恢复接口 |

#### 更新先找到能办理变化的责任方

已有请求未准入且允许更换来源时，才用受理入口重核同单材料。已有正式 CU、完整设计已经准入或工程已有完成记录时，不能用准备命令强行替换旧来源。对未兑现的原承诺，沿原生支持的纠错、复核或新修复请求办理。对新增或改变原承诺的事项，尊重原单归属和本轮开发授权，必要时由新请求明确接手。不能因为旧单不再允许重绑就自动新开工程。纯稿件意见不据此改变工程范围。仅有材料和蓝图也能盘点和交回变化，不要求先生成 Story。

保留或等价处置绑定到当时的被评版本、对应区段及条件。决定后同一处再变、消失或不再唯一，原决定不能关闭新内容。受理当前整稿摘要只确认读到的版本，不能证明变化全属于本轮。无关人改要保留，不能因写后归属记录而被撤回。

#### 本轮材料到齐前后如何交接

在同一轮内分清两次读取。作者先拿到可答的盘点，不要求他在问人之前就填好尚未收到的 `sources`。

| 时机 | 负责者、输入与持有者 | 交接结果 |
|---|---|---|
| 只读查进度 | `story-cli.mjs` 从本单已有更新目录按 feature 和真实未结记录查询。已指定编号就精确匹配。无进行中的记录不创建，有多个候选列实际差异 | 有在途先续同轮，不自动选最近或重开；查进度不执行导入、关闭或记账 |
| 首次盘点 | DevOps 根据本轮委托核当前原件、已有合并关系、上次可证材料与人改。AR 以实际取件回执区分新、相同、缺席、失败及本方回传。按同一收件箱规则列待处理文件。直接看现有记录，不调用会立即固化目标的写操作 | 人看到有哪些、哪份变了、哪份没读到以及这次是否补料。没有历史时仅报告当前事实 |
| 本轮选择与到件 | 按[材料确认](03-受理取材人工决定与知识工程契约-A_C_D.md#新开发和-story-更新共用的材料确认)导入。在任何本次导入可能影响现有稿件前，沿已有材料版本与人改保护保留原内容。只在新增、替换、撤件或用途变化后重盘差异，仍缺才问剩余项 | 不允许尚未处理的来件静默进入比较。新增图、替换原件或纠偏文字都属于可能变化 |
| 改稿前冻结 | 只有本轮依据、被评版和写集确定后，才以最终输入一次调用 `updateInputs`。旧行为依据来自最近可核的已处理批次，写前保护来自当前真实目标。两者不可互代 | 只读盘点从现有来源记录取可比较的历史版本。有本轮冻结记录时，`updatePrepare` 复用同一比较逻辑，另核写后漂移，逐项说明已变、未变、缺证或正在续办。不得用刚读取的当前材料与它自己比较。已经冻结后新增来件必须保留原写集、差异和未决项，不能覆写原轮身份 |
| 修什么 | 仅有材料或正式设计而无稿时，按盘点结果把原件、差异和缺口交原设计责任方，不分配更新编号，不调用 `updateInputs / updatePrepare / updateClose`，不自动施工。有稿才开启相应写入。业务意见核原话、被评版及实际行为影响。是否修改由实际影响决定，不依据调用方的措辞标签 | 修改一个前提，要能追到所有受影响结果；未变的邻项给出保留依据。只改措辞保持不变的工程结论；已关闭的有影响结论要重验 |
| 交回 | 复用本轮记录、真实差异、已关闭结果和待办向用户说明。写后像只证明文件归属。业务处置、独立复核、用量补记分别说明 | 能分辨已同步可继续、已同步有保留、仍缺必要处理和核对后无需修订。未取得历史时不能说从未改变。没有修改就不制造文件变化或新费用 |

撤回只动本次能证明归属的文件。旧机制曾允许还原整目录，不恢复对未知人改的覆盖权。本轮已留前像、尚无可信写后像时，列出具体差异与可接续处，不给用户一个笼统的失败码。


**需求更新衔接 Maison 后继运行、有稿／无稿收口与宿主同文换件边界（`H-04` 2026-12-24 权威确认）。** `/story update <单号>` 的本质是需求更新而非仅改本地文本，一律**先经只读盘点核清本地来件、远端差异、在途调用与现稿存在性后再分支**：
1. **无稿单更新出口（如前轮停在蓝图/编码尚未产出 `AR/story.md`，含零新文件仅行为更正）**：保持 `update.mjs:310-311`“无稿不造空稿、不建假 `updates/<id>` 轮次”约束，不调用 `updateInputs`；由于 `import(operation:"inventory")` 严格只读（`story-cli.mjs:389-398`），确认进入需求更新时**即便零新增文件、沿用全部现有材料（`choice: "no_supplement"`），也必须沿同一选择提交 `import` 确认并带上 `mode: "update"` 与当轮 `--session-ref`**，由 `materials.mjs` 在 `materials.json` 的 `notes.source_selection` 持久化 `mode: "update"` 与当轮引用（不造空稿、不造新文件、不重问；只读查询与无变化退出不写），再直接进入 Maison `--prepare-source -> --prepare-run [--supersede <当前原交付根run_id>]`（严禁传 CU 子运行号；若原运行尚未终结且仍有活进程或未报签发窗口，先按原生提示接回/报告后再续办）。无稿单经 `/story update` 首次产出 `AR*` Story 时，`publish.mjs` 以**本次正式 `request_file` 对应的同轮 `notes.source_selection` 核实身份**（绝不用另一轮旧 `dev` 选件给本轮授权；当 `mode === "update"`、选用记录缺失、错轮或不可归属时一律返回 `initial_silent_archive_eligible === false` 硬拒 `--initial-silent`），主动提示用户确认后才归档。
2. **有稿单需求更新与受管 `V2` 权威收口（`updateClose` 受管接收路径）**：已有 `AR/story.md`（`V1`）且存在新材料/远端差异/行为意见时，`updateInputs` 冻结 `before = V1`、`originalAssets` 及本轮更新引用（`session_ref` / 当轮 `source_selection` 关联身份，无需增加新的轮次文件）；Maison 后继运行完成蓝图修订与新版受管 `AR/story.md`（`V2`，`review.current === true`）后，不重复执行本地 `--action apply`、也不允许仅凭“同单、较晚时间、整稿摘要相同”认领 `ownedAfter`（因用户消息早于冻结，且第一轮未 `close` 就完成下一轮时 `req3` 同样同单较晚且匹配 `V3`），而是由 `updateClose` 新增**受管出版权威接收分支**（传入 `--request-file <本轮后继request_file>`）：通过 `framework-access.mjs` **以本轮冻结记录的当轮引用/选件、实际后继运行 `manifest.initial_design.request_file` 所指请求（核 `intake_context.session_ref` 归属本轮）及当前现场受管交付集（`review.current === true && complete === true`、`draft.document.sha256` 与现场 `AR/story.md` 及受管附件摘要一致）三向交叉核实**（不按用户消息时间或文件 `mtime` 猜归属；不能归属本轮或 `V1 → V2` 存在未纳入受管写集的外部人改/原资产分叉时保留现场，绝不给旧轮误写 `ownedAfter`），验证通过后将受管 `V2` 及随稿正式图记入 `ownedAfter` 关闭本轮记录（保留 `updateRestore` 本地撤回资格，且 `story-cli.mjs` 对受管请求收口不重复记本地 `story update` 账，统一由受管 `--run-id` 结算一次）。随后主会话对外部 `AR*` 单调 `publish --status --request-file <本轮后继request_file>` 取得 `sha256` 与 **`selection_sha256`**，提示用户确认；用户同意后必须同时传 `--request-file`、`--sha256` 与 `--selection-sha256`（避免有附件时触发 `publish.mjs:1045` `selection_required` 拒收）。
3. **宿主 `b0396522` 连续两次同文 `/story update <单号>` 换件边界**：`goal-mode-entry.ts:1110-1112` 在外部单上将 `manifest.requirement` 取自发起消息 `intake.user.text`，而 `initial-design-delivery.ts:508-523` 的 `requestDesignRepair` 遇 `isRepeatedRequirement(source.requirement, manifest.requirement)`（如连续两轮用户均只输入相同字面 `"/story update AR90006"` 仅更换 `.docx` 或回稿）会提前返回。主会话必须保留用户真实原话（严禁编造假用户指令或无限循环 `--supersede`），在 `goal_run_prepared`（`continuation` 为 `fresh / rejoin / successor`；`hold` 会在准备期直接抛错）返回后，沿 `run_id` 与 `manifest` 追到 `initial_design.request_file` 核对 `external_source.materialization` 与摘要/`source_refs`（`requirement_source_files` 存在时仅作路径佐证）以及新批次是否已实际进入蓝图 `current_scope_items` 与新修订节点；若固定包在同文换件下未能证明新设计已采纳，按已定限制如实报告并保留最小复现证据。
4. **纯本地措辞润色支路**：仅在只读盘点确认已有现稿、零待导入件、零远端差异且零行为变化时使用；将 `update.mjs:684` 的 `managed_draft_forbidden` 收窄为**在实际 `apply` 写盘前复核无活动在途受管运行（`RUNNING / active invocation`）**，`close` 为正常终点（已建 `updates/` 记录的单据同样不再允许静默归档，未重过同版独审硬拒外写）。
**一条意见什么时候算办完？** 先保存意见原文和被评版本。对已冻结的稿件用 `updatePrepare` 对比有效依据、已采用决定和现稿，再沿同一条件检查文字、图、验收及工程责任。文字没变的段落也可能因前提改变失效。

- 仅改表达时作者核原义和实物。未采用的草稿、同义补充不改变正式决定。
- 业务条件从 200 改为 300，先核有权人独立作出的决定，再核受影响结果是否真改。不能把作者改过的稿件当作它自己的采纳依据。
- 外部意见按用户实际所评的底稿和版本核实，等义文字不代签版本。普通一句直接改稿不要求回稿。受管正式修订只由原作者落稿，独立更新只收变更事实。`updateClose` 保护已确认的写后像，未知归属不能因补交摘要被覆盖。实际获准的图源、查看件、随稿原型副本随本轮写集处理，原始输入和平台记录只读。

**比较用上次实际接收的版本。** `update status` 只读本单和已有回件。需要获取本轮系统变化时，由 DevOps 共用取材逻辑取得本轮有效集合，交更新盘点及差异比较，不在查询内联网。系统、评审和本地补件统一按本单来源键、原字节、有效版本和用途比较。回流要有实际交付身份。上次关闭时保存已处理来源的版本引用以及最终正文实际引用的图和摘要，沿用原记录。时间只解释先后。首次、旧记录不全、失败和未变是四种结果；没有可比依据时不能填未变。新建、撤下、同名换件和仅换用途分别查影响。

`updateStatusInventory` 与 `updatePrepare` 都应把实际盘点交 `compareUpdateBaseline`（**应然契约**：RC.8 已装 `update.mjs:380` 在 `updatePrepare` 漏传 `inventory`，待对齐修复，见[问题核定 #39](../diagnosis/2026-12-22-全流程问题三类四分核定与Maison诉求清单.md)）。前者只读当下，后者用 `updateInputs` 已冻结的本轮范围并另核新增或变化的键。需要取材的更新，只有已处理并可解释的最终集合才可冻结。空 sources 不能表达用户没有补件。仅纠正一句文字时走现稿局部修订，不因没有新材料伪造确认。关闭后接手者仍能区分已改、依据未变、保留分歧、待工程复核和待业务复核。读取原记录和正式交付的当前结果，不能把 close 当作平台已接受。

**按本轮实际改动确定撤回范围。** 对需要关闭与撤回保护的独立改稿，inputs 冻结写前正文 B，作者只编辑本轮候选 A，现场 L 由程序在合入时读取。单一候选承担重排和归属证明，不再从意见锚点、相似段落、kept 或关闭时的整稿摘要反推作者写了什么。用户直接要求局部措辞且不进入独立更新时，沿原写作路径。受管退稿沿原调用，不进入本地合并。

- 作者写前现场已含异段人改时，合并已确认的作者差异并保留异段。写后复核实际采用部分，已采纳意见可以同保留项共存。无归属依据或同段变义时保留现场并报告具体位置。
- 独立更新由 prepare 对本轮候选给出编号、图题与明确链接差异，只有作者获权且明确选择重排时才在自己的未签候选上应用。获权作者明确选择应用候选时，以 B 为共同基准将 A 合入现场 L，冲突或现场又变化时不覆盖。`update --action apply` 仅将本轮获权候选合入现场。`close` 只核结果，不在提交摘要后改正文。越出写域或碰到人改时交冲突。绝不在正式签收后自动重写。
- `ownedAfter` 只保存可证明属于本轮的写后依据。现场版本与作者版本不同要分别核对，不能仅凭 kept、采纳标签或整稿摘要认领。撤回按前像、作者写后像和现场逆转本轮差异。保留下一位作者的改动和引用。补交缺件仍沿用首次确认的归属。
- 只读盘点和无稿转交不记改稿。是否重验工程取决于生效决定与工程影响，不能只查意见类别。保留或等义且行为未变不触发工程变更。

**两次交回之间有人改稿时。** 正文甲和图片乙同时获准。首次关闭只交甲，乙待补。第二次只补乙且甲仍为原写后版本，正常关闭。若甲已变，无论第二次有没有提交甲的新摘要，都保留最初写后像和现场，明确返回甲冲突，不结算。已独立完成的乙可核实并记在原轮，不覆盖甲。作者先核来源，只有确认本轮原结果仍可安全恢复时才沿本轮续办。若另有变更授权，保原轮未决与原件，用现有更新入口从新现场起步。撤回仍按原轮前后像合并人改。不能把人改内容抄成写后像来解除冲突。

**撤回时先确定要留下哪一版正文。** `updateRestore` 核本轮写前原件、实际写后版本和当前现场，再从要保留的正文反查显示件、同图源与依赖。

| 现场 | 如何处理 |
|---|---|
| 后来没有人改 | 按本轮前像恢复，复核打开和切换编辑 |
| 有独立的人改或新增引用 | 从保留的正文与新图继续查间接引用。保留人改和仍使用的资源，可以分开的修改分别处理 |
| 同一段或同一路径争用 | 保存双方版本，只停冲突部分，不能凭同名或时间覆盖 |
| 缺本轮写后正文、原图字节或实际依赖 | 列出证据缺口。仅有摘要不能用来还原内容，也不能证明恢复后可编辑 |

<a id="impl-f"></a>
### F　归档与恢复

**先分清旧操作和新请求。** [渠道入口](../../extensions/devops/base/skills/story/scripts/core/publish.mjs)先认原操作与实际版本。已有一次授权不能给新的操作或新版签字。

| 当前事实 | 当前入口的结果 | 可以继续什么 |
|---|---|---|
| 有待确认写入，无法核实对象或缺可信记录 | `write_state_unknown` | 只查原操作。没有证据不能声称未写，更不能重发 |
| 已写，能关联原载荷和完整读回 | 核本次原件，缺回执时按原合同补回 | 不重新写正文、附件或备份 |
| 确认未写，当前只要求核旧操作 | `recover_only` 可据证返回 `not_written` | 由宿主处理旧待办，不因此自动获得新许可 |
| 外部 `AR*` 单首次成文（DevOps 内部静默归档），或原生委托显式 `mode='archive'` | 现版独审通过（`review.current === true`）后，**由 `publish.mjs` 写口（`--initial-silent`）跨同单全部 `relatedOutputRoots` 机械核验**：① `paths.source === 'system'`（`AR*` 外部单），且无宿主受管 `archive_pending` 并发待办；② `readPublishHistory(...).all` 中 **`0` 条 `kind === 'archive'` 操作记录且 `pending` 为空**（不按可恢复覆盖子集 `history.archive` 判首次，确保空远端首传后或执行过 `restore` 后均不再误判为首次；历史记录损坏或输出根歧义按非首次阻断）；③ 同单 `AR/story-src/updates/` 无任何记录，且**本次正式 `request_file` 对应的同轮 `materials.json` `notes.source_selection` 可正向归属（匹配同一请求 `intake_context.session_ref`）且 `mode !== 'update'`**（严禁用另一轮旧 `dev` 选件给本轮授权；选件缺失、错轮、不可归属或无稿单经 `/story update` 首次产稿均禁静默）；④ 传入 `--request-file`、`--sha256` 及（有受管附件时必带的）`--selection-sha256` 与当版已审稿及远端基线一致 | 核对本单载荷、实际成员和远端基线，直接静默先备份远端原文（远端非空时）至 `.backups/cloud/` 再上传并逐件读回。远端存在第三方冲突修改时停等问人；缺渠道适配器明报缺口待办；任一首次条件不满足时 `--initial-silent` 立即硬拒 |
| `/story update` 需求更新产出新版 Story 后，或用户显式执行 `/story archive` | `publish.mjs` 写口检出 `history.all` 已有 `archive` 记录、`updates/` 已有记录、或本次 `request_file` 对应的选件为 `mode === 'update'`／缺失／错轮不可归属时**硬拒 `--initial-silent` 静默上传**；主会话先通过 `publish --status --request-file <本轮request_file>` 取得当前已审 `sha256` 与 `selection_sha256` 向用户确认（或接收显式 `/story archive`），发送时同时核对 `--request-file`、`--sha256`、`--selection-sha256` 与 `review.current === true` | 满足条件直接由渠道脚本备份、上传、读回。换图、附件变化或换请求均须重新确认；未答或拒绝保留本地稿零外写，不阻塞无关工程；未过同版独审硬拒上传 |
| 明确授权恢复 | 核同单原归档、覆盖前备份和真实远端版本 | 独立恢复调用 `restoreFromArchive`。缺件、冲突或无法核实时保留现场 |

下面从已具备写入条件的渠道边界推演。远端原文为 A，归档本地稿 B 后，用户又在本地改成 C。恢复操作引用这次备份 A，不能拿 C 当备份。隔离样件演练到这里，不能证明真实服务已写入。

```mermaid
sequenceDiagram
    participant P as publish.mjs
    participant A as archive.js
    participant R as restore.js
    participant L as 本地备份
    participant S as 需求系统
    P->>A: 核准新写后交本单和稿件 B
    A->>S: 读取现有正文
    S-->>A: A
    A->>L: 保存 A 并记录备份位置
    A->>S: 上传 B
    S-->>A: 读回 B
    A-->>P: 归档结果和备份关联
    Note over P,L: 本地后来改为 C，恢复不得覆盖 C
    P->>R: 获准恢复这次归档，先核远端现版
    R->>L: 取这次覆盖前的 A
    R->>S: 上传 A
    S-->>R: 读回 A
    R-->>P: 远端正文恢复为 A，本地 C 与附件保留
```

**受管新写前先核同一安装。** `entries.mjs` 只读检查原生实际启用的成文规则、写作知识、独审知识和归档动作。企业规则对必交稿及明确要稿都要求独审。缺配置时阻止新写，不影响有权的原操作查询。检查启用选择本身不能代替本次正式签收。

**先确定谁接手。** 外部系统单（`AR*`）首次成文在同版独审通过（`review.current === true`）后，主会话通过 `publish --status --request-file <原请求>` 读取 `initial_silent_archive_eligible`、`sha256` 与 `selection_sha256`，直接调用 `story-cli.mjs publish --feature <AR> --archive --initial-silent --request-file <原请求> --sha256 <稿摘要> [--selection-sha256 <集合摘要>]` 静默完成备份与上传读回（若原请求显式 `mode=archive` 已有受管待办则续原调用，不并发抢写；并在交付答复前复查 `--status` 防止漏调）。`/story update` 更新后的新版 Story 落本地后先查 `--status` 固定 `sha256` 与 `selection_sha256` 并主动提示用户，经用户人工确认后，与用户显式下达 `/story archive <AR>` 走同一 `publish --archive` 通道（不带 `--initial-silent`，有附件时必带 `--selection-sha256`）。直接给原写作请求追加归档意图可能改变成文依据并重新授写，不用它办理现稿上传。

#### 独立归档如何核对原稿

1. `SKILL.md` 先调 `story-cli.mjs publish --feature <AR> --status`。据原单与用户指定版本，找出原 `request_file`、实际正文与操作历史。只有一份与目标、稿件及有效来源相符时才能选定。直接微型的根可以在请求报告下。多个候选不按修改时间选。认出受管在途操作时只查原结果，不能抢写。
2. `framework-access.mjs` 以唯一原请求定位（主体从原请求核实，不拿外部单号充当内部标识）：在已装 `837623e0+`（当前基线 `b0396522`）上通过宿主[公开只读查稿命令](../../demo/framework/docs/operations/project-entry.md#L74)（`check:component-blueprint --publication-status --request-file <原请求> --json`）判定 `publication.required`、`publication.complete` 及 `publication.review.{required, verdict, current, reason}`（`review.current === true` 才是同版独审当前有效的权威判据，区别于历史 `verdict` 与待渠道读回导致的 `complete:false`；**严禁将 `publication.json` 内部的 `construction_released` 当作通用的“已审可施工／可归档”证明**——`design-publication.ts:400-408, 1433-1438` 仅在用户首句显式 `intent.publication === 'archive'` 且受管归档已完成时才记录该字段，`mode === 'local'` 下恒为 `false`）；并用只读请求准备与 `publicationArchivePending` 识别原生受管归档待办（原请求 `mode=archive` 正等首次写入时由原生动作接手，独立命令只查进展不抢写）。未要求独审的 `local` 完成不能冒充已审。无效、缺件或换版只报告缺口，独立命令不派作者或代签审查。
3. 同一版的 `publication.json` 提供 `draft`。公开完成态不能代替实物清单：通过宿主 `story-publication-artifacts.ts` 的 `storyArchiveAttachments` 与 `storyRequiresArchiveReferenceEvidence` 重核正式正文字节未漂移及真实链接/附件引用（读取或校验异常按未核清阻断，绝不转成 `false`）。若需正式评审附件，从已加载规范蓝图同目录定位 `component-blueprint.review.md` 并经 `validateBlueprintReviewPublication` 核字节，不能因独立操作缺受管载荷就传空依据。没有蓝图不造投影。
4. 两个入口只在资格和最终回件格式上分开。独立操作按外部授权（或企业首次成文规则衔接）、已审稿和指定集合办理。受管动作按原生待办和签发许可办理，它本身是完成归档的必要一步，不能反过来要求已经归档。共用一次写前选择、同范围基线、渠道条件写和实际读回。独立上传不重派、不得写原生出版记录。

#### 受管归档如何接收载荷

**以下字段只约束 Maison 调用的动作。** 调用上下文有 `project_root / output_root / receipt_path / recover_only`。另取 `operation_id` 和下表七个顶层字段组成的载荷。`archive-story.mjs` 核原始传参，`publish.mjs` 把本次操作交给同一目标适配器。不得从最近一份稿另算载荷或把 `receipt_path` 当操作号。

| 载荷 | 来源和用途 |
|---|---|
| `locator / subject_id / request_file` | 用户授权目标、宿主原单和受理文件。取材和归档要能指向同一外部单 |
| `basis` | `kind / sha256`。`trivial` 到此为止。`compact` 和 `full` 还有 `design.{revision,sha256,review_sha256}`，短设计另含 `acceptance_ids` |
| `document / attachments` | 正文为 `{path,sha256}`。实际应传件为 `{path,remote_name,sha256}[]`，名称唯一并排序。纯正文用空数组。拒绝重名冲突、越界路径和摘要不符 |
| `baseline` | `{revision,sha256}` 取自取材时同一远端受管范围，不能用本地 Story 摘要代入 |

按候选的稳定 JSON 排序对象键、不加空白、保留规范数组顺序。`operation_id = SHA256(stableStringify(payload))`。取材、写前、版本冲突和实际读回用同一算法，`SHA256(stableStringify([document.sha256, attachments]))`，此处附件是远端**全部受管项**按名称去重排序后的 `{remote_name,sha256}`。渠道摘要为 64 位小写十六进制，取材条目 `source_sha256` 另按物化格式加前缀。

1. **确认旧操作。** `recover_only=true` 只按原操作号、原载荷和渠道历史查证，不读新版来替换旧操作。已写则补原回执。确证未写才回 `waiting / not_written`。未知回 `waiting / write_state_unknown` 和脱敏 `unlock_condition`，未查到本地记录不足以证明未写。普通重入也先查旧操作，撤权后只可在有权查询时核实。
2. **新写前。** 受管看原生载荷，独立看当前原单最后同范围确认版本或受理时的基线。查询到远端已变不代表用户同意覆盖。原入口按当前版本取得本次决定。已有同实物的有效送达只查证。目标适配器对实际覆盖项先备份到 `.backups/cloud/`，确认版本仍相符再写。没有旧件不能声称有备份。
3. **确认实际结果。** 只有目标适配器写渠道历史，按真实字节、逐件名称和整组摘要确认结果。需转换引用时先算预期，渠道必须证明对应引用可读。禁用预期附件清单拼“已验证”的文字。两个入口都不能在组合核验失败后回退到原始读回并签成功。发前缺配置、缺审、附件不符按实际原因回，发送效果不明才查原操作。只有受管成功后写指定 `receipt_path`。

```json
{
  "operation_id": "原操作号",
  "payload": {"...":"本次完整载荷"},
  "expected_document_sha256": "应写的远端正文摘要",
  "readback": {
    "revision": "本次远端版本",
    "sha256": "实际远端受管范围摘要",
    "document": {"sha256":"实际读回正文摘要"},
    "attachments": [{"remote_name":"图名","sha256":"实际附件摘要"}]
  }
}
```

纯正文预期等于源稿摘要。有必要的平台引用转换时只根据本次载荷计算预期，保留 `readback.reference_evidence` 的脱敏引用。把业务原图或平台明确必交的设计评审稿作为附件时，独立核对获准来源和等字节副本，设计稿比对 `basis.design.review_sha256`。不能默认上传所有蓝图、图源或本地资料。附件变化须体现在实际集合里。

`restoreFromArchive` 按用户本次明确指定的原归档恢复覆盖前正文，不改本地 Story 或顺带恢复其他附件。此操作与 `recover_only` 查询分开。

**历史只有一个写入方。** 适配器把实际操作写入 `AR/story-src/publish.json` 与已有 `publish-history/`。

`publish.mjs` 的 `readPublishHistory` 按同单、原操作和目标项读取，一次报告最后确认的远端事实、仍待核的操作和指定覆盖前可恢复的备份。查询、`fetch`、`update`、归档续办与恢复直接消费相应结果。

**取回刚才发布的稿件。** 目标适配器先按同一查询取得原单和目标项的真实读回，再对照本次取回的字节。最后确认归档的正文与本次收到的正文相同时，认作交付回流。恢复后收到恢复的原文时，按恢复结果交原件。准备但未写不改变最后确认。无法确认或出现第三方修改时，两份来源都保留，写明影响，不能仅凭文件名或另一份本地副本决定是否采用。覆盖前的 `.backups/cloud/` 原件只供指定恢复，不能由当前工作稿重建。

归档资格取原调用签发的正式输入、当版稿和实际依赖。同一版不能由受管入口只选请求文件、独立入口只选蓝图来分别生成签收依据。没有能核实的原调用与独立终答时，只能陈述实物和缺口。恢复旧操作的授权与上传新稿分开。

归档 A、恢复 R、再准备 B 时，R 仍是最后确认，B 不能覆盖它。写后断联先查原目标，不再取新备份顶替旧件。缺备份影响可恢复性，不抹去已确认的历史。时间戳与最近文件名不承担选择职责。

恢复准备时比较三种结果。远端已是 A，直接查证。远端仍是此次覆盖后的 B，当前许可有效才上传 A。远端另有修改时保住双方，不默认覆盖。若本次授权明确指向更早备份，先核本次所指操作和现远端。不得把备份路径或私有历史字段塞进原生回执。

**冲突与收尾。** 恢复时发现远端已不同，交回本次覆盖、目标项和当前版本。用户取消时在已有操作结果保留该决定。相同操作、目标与冲突版本再次取消，`publish` 直接读取已取消结果，不再调用准备或写入。新的明确委托与旧委托分开。

对端内容碰巧等于备份，或仅有单项读回，都只能描述观测到的内容。恢复完成要能关联本次授权、指定备份、实际操作及对应读回。历史已经确认后备份丢失，影响再次恢复，不改当时结论。

**两条路径共用渠道历史。** 同单同目标已有写入待核，先沿原身份核实。实际稿件可在不同输出根，按原请求和目标核对各自已有操作，不能只看当前目录没有待办就发起新写。独立上传成功后，受管续办也要能认出同一远端内容。只有用户明确允许改稿后归档才重新成文，旧审查不能签新稿。

**工具反馈。** 主 Skill 沿实际安装根查 `adapters/skills/feedback/SKILL.md`，无该页回未配置，无须单号。只有 Skill 而没有约定脚本也能转给目标 Skill。通用层不猜服务脚本名、不取凭据、不自动上传诊断资料。用户委托原话只交一次，模拟、收到凭据、已发但未证和未发送分开。接收凭据丢失先查原发送，不据退出码盲重试。针对业务稿的意见走更新，针对已签任务的异议仍走该任务。


<a id="impl-i"></a>
### I　使用记录与统计

`usage.mjs` 各入口把本轮已采信工作交同一个 `recordUsage` 写入。正式身份和当前授权来自本单原件，不把同号、目录、补账时钟或当前安装版当作工作身份。保留历史累计和未决原件，禁止另起一套按事件累加的影子账。

| 工作 | 谁提供事实，何时结算 | 只有部分证据时 |
|---|---|---|
| 独立更新或有权直接改动 | 本次实际动作到有效结果。命令自己能取到终点时在返回前完成，主会话直改时在原交回处办 | 只取件、准备和查询不启动开发计时。没有可靠起点就保留未知 |
| 受管成文与工程（含外部环境阻塞阶段交回） | Maison 交回正式结果（`completionEligible === true` 继续原结算路径），或因外部环境阻塞（如无真机）在已取得整单元独核真实接受证据后停在阶段交回。原主会话在本轮向用户交回或提交前调用 `usage --finalize --run-id`，读回后再提交或答复 | 未完成阶段绝不伪报完成；同一运行内已确认完成的设计（`designAccepted`）与同版成文照常入账，而未完结分支（`completionEligible === false`）下的 **`coding` 仅使用 `readWorkUnitCompletion`、`readCurrentWorkUnitTools`（仅含已执行工具）与 `events.jsonl` 的真实返回字段交叉核验**：① `deliveredSet.size > 0` 且存在 `evidence.candidateSha256`；② 无 `evidence.knowledgeRecheckNeeded`、`!(evidence.pendingChallenges?.length)`、`judgmentIssues` 为空、`(evidence.qualityDefects ?? []).length === 0`（含 `held` 在内的未结缺陷必须全空）；③ `evidence.workUnitResults` 非空，每项均为 `satisfied` 或不含未观测占位（`actual !== '缺当前候选的独立验收原件'` 且非未终判过渡文案）且 `author_action !== true` 的 `missing_evidence`（零 `counterexample`）；④ `evidence.problems` 无 `open_finding`、写冲突或“尚缺覆盖本单元全部承诺的独立核验及适用通读／负责人仍在调查／尚未核对原请求用户补充”问题，且 `events` 存在同候选已校验独立会话的 `work_unit_evidence` 原件（非 `verifyOnly` 时含 `review` 通读块）；⑤ **已执行成功的受管 `compile` 继续从 `readCurrentWorkUnitTools` 核实（`executed === true && successful === true`），而未成功的必需 `ut / testing` 因其 `executed === false` 会被宿主 `work-unit-completion.ts:464`（`readActualTools`）直接过滤且工具结果无 `report_ref`，必须沿本运行 `events.jsonl` 原件匹配同运行、同候选、同操作和调用号的 `harness_start/end`（无更新在途调用，且只查最新有效尝试，绝不跳过未执行/失败尝试去捡旧成功），按 `work_unit_tool_result.evidence[]` 记录的实际路径与 SHA-256 核实 `script-report.json`，区分“无尝试或无有效报告”“尝试后 `executed=false` 且失败项在 `checks[].details` 仅来自 `code=device_policy_unset`”“实际执行后失败或非设备错误”——仅全部未过必需操作均属第二种且满足 ①–④ 时才结 `coding`（第一种不能推定纯设备，第三种不能被另一工具无设备覆盖，`ut / testing` 未执行永不记完成）**。各实际运行按自身 `(feature, run_id)` 独立读取（父设计运行仅在无 `ownedRuns` 子运行时读取自身工作单元，不双读），分改不同文件的多作者按 `invoke` 归时、重写同文件的多作者记唯一候选活动 `spent: null`（`timing_gap`）、排除空 `owned` 环境探测与失败调用，并按单元稳定去重（后续补齐设备或重编换摘要不二次累加 `coding.completed`；无新增入账活动时如实回报 `0` 新增） |
| 换会话与连续执行 | 恢复原请求和同次活动，按同一时基分轮计算，等待与迟记分开 | 一次作者调用含多方法只计一次。缺分界时不拆算各方法耗时 |

#### 最后一轮由谁触发

**区分两次交回。** Maison 把本次正式结果还给主会话后，主会话仍要完成用户委托。启用记录且有权写账时，在该会话给用户最后答复或作相关代码提交前结算，以先到者为准。只维护交互场景。特别简单的直改可能既不启动 Goal 也不成文，所以单靠这两条路径的回调仍会漏记。没有成文、没有归档、没有下一轮消息，同样有这个时机。

1. **让最后交回者看见动作。** 项目入口 `usage-entry` 标明本轮记录责任。主会话从已装 Story Skill 取使用记录段，保留原请求定位。长任务回来只重取本段，核实际结算结果。不能让工程独核执行记账。入口存在不证明已结算。
2. **按本次身份取原件。** `story-cli.mjs usage` 将下表定位交 `framework-access.mjs` 只读核实。不得接受模型直接填写的完成标志、秒数或最近一次运行。只处理已获授权且完成的活动。仅查询已有结果不启动计时、不写账。
3. **先核能否写，再认新增。** `usage.mjs` 核项目写权、当前执行者是否已释放写权、账本是否属于被验输入。核对正式活动与版本，逐项区分新增、已记、复用、未完成、缺证。写前后核同一候选及读回结果，失败只补原次。统计者不承担补记。

| 交回场景 | 由谁调用，取哪件实物 | 不能据此认定什么 |
|---|---|---|
| 受管原单（含 `initial_design_delivery` 与外部阻塞停点） | 用本次 `run_id` 与实际主体取原 manifest，根单只解析一次。每个 `r` 按自身 `(r.manifest.feature, r.manifest.run_id)` 读取：`rIsInitial` 提 `extractInitialAcceptedActivities`，仅在无 `ownedRuns` 子运行的单运行施工时合并本运行 `extractWorkUnitAcceptedActivities`（有子 CU 运行时工作单元活动归各自子运行读取，父子绝不重复消费）；未完结分支仅在满足上表真实 `WorkUnitCompletion` + `readCurrentWorkUnitTools` `compile` 成功 + `events.jsonl` 最新有效 `harness_start/end` `evidence` 报告 `checks[].details` 纯 `device_policy_unset` 交叉核验时提取 `coding` | 不能引用宿主内部未返回的局部变量（如 `missingWholeVerification` / `missingOperations`）或不存在的 `report_ref`，不能要求 `readCurrentWorkUnitTools` 含 `executed=false` 的无设备项，不能在独核整单元原件产生前、仍有在途调用或仍有 `held` 缺陷时抢记 `coding`。未执行的 `ut / testing` 永不记完成或填 `0` 秒；无新增入账时不谎报再次结算，不向 `doc/usage.json` 塞入合同外字段 |
| 多 CU、连续修订 | 先认实际采纳的活动和候选，再按原调用分别计时，父层单独判组合是否完成 | 无活动不补造编码行，重复投影不累计，不用父总时长平分给阶段 |
| 直接交稿即结束 | 用本次 `request_file` 和原主体，读 `readPublicationCompletion` 及实际稿件、独审与调用原件。应交、已交且同版才结算成文 | 可免、旧稿复用、只查状态、上传成功本身均不新增写作 |
| 主会话直改 | 以实际受理身份和同次修改、专项结果核完成。已有可靠执行事件直接复用，无需另报起点。没有 Goal 不补造运行 | 不能拿受理、准备或查询时间当开工。缺可靠起点只认完成并报计时缺口 |
| 独立 `story update` | 保留 `updateClose → recordUsage` 同次调用和写后读回，未完成补件不结算 | 主会话不再记同一轮。统计、归档、恢复、反馈没有代记权 |

**观察与结算。** 原请求、角色和调用号确定一次调用。开始、结束、正式回件与同版采信各自证明不同事实。观察端只能转述原生对同版对象和调用的接收事实，缺少权威关联就记未证。不得从终答 ready 或拼装字段重演宿主裁决。重复投递只按实际独立交回计，缺身份、部分覆盖与确实免办分别报告。工程单测先核本次工具确实执行，再核断言定位与结果。

**当前步骤键。** 使用合同在 `contracts/usage.json`，保旧键只读。正式采信的初始设计、成文、独立审查、工程交付、工具结果、独立更新分别映射到现有对应活动。`recordUsage` 在一个写点保原始身份、核候选范围、比较同轮有效活动和原账、原子写并读回。专用方法只识别来源，不重复开户或另写一份累计。直改用实际改动与对应检查原件，日志非空不能当成功，缺起点不猜耗时。

**候选保护。** 按 `work-unit-completion.ts` 的实际产品根、测试输入和判定范围查 `doc/usage.json`。不能假设 `doc/` 天然排除。若账本本身是本轮候选或被显式选中，普通收尾不能擅改，交回缺口并保留已验结果。缺写权、运行尚未释放或归属不明也不能抢写。账本失败不撤销业务完成，但本次记录未达标。

**联验要看最容易漏掉的情况。** 只给普通免稿开发委托，用户不再发消息。观察实际入口、原生终答、主会话的记录器调用、账本读回与用户答复的顺序。仅验证脚本可运行、安装有摘要或手工补记，都不能签 I8。既有 `post_phase` 早于正式结果，`closeoutPublication` 对免稿可为空。两者均不承担最后交回。

#### 先用已有产物和入口取证

| 接收者 | 取哪些原件 | 怎样保留缺口 |
|---|---|---|
| [记录器](../../extensions/devops/base/skills/story/scripts/core/usage.mjs) | 按[账本合同](../../extensions/devops/base/skills/story/contracts/usage.json)取当次活动、已有起止、执行者与结果。在同一互斥范围内重读、合入、原子替换并读回 | 历史 Spec、Plan 记录只按原义读取，不再作为新活动登记。身份、计时和收件缺失时保留未知。坏账保原件，重收只补同一次活动 |
| [统计入口](../../extensions/devops/base/skills/story-stats/scripts/stats.py) | 从 `doc/usage.json` 和 Git 实际父提交复算。只有真实根提交或确认原版没有账本才按空表比较 | 缺父对象、浅历史、读取失败和坏文件保留提交与 `evidence_gaps`。统计和输出报告不回写账本 |

补记使用原轮实际结束时的身份、版本与时刻。较早的结果后补时，只补当轮缺项，不替换后来完成的工作。缺证留未知。只有开始和结束时刻时，计的是含等待的经过时间。

`story-stats` 只解释该次 `facts` 可证的范围。某步没有行，只能说明没有该步的可见记录。某步已有完成记录但可计时数为零，报告耗时未知。当部分轮次可计时，说明覆盖了哪些记录和已知累计，不能把未计时的活动说成零耗时。用户要查漏记原因时，须另取该操作的完成与写账事实。

混合提交可以在多个需求下展示，项目总量按提交去重。例如同一笔新增 100 行、删除 20 行，关联两单仍只计一次。合并提交只认相对所有父版均有差异的节点。行数不能可靠分摊时说明原因。
