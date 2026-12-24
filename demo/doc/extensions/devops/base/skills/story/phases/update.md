# 更新已有单

把你收到的意见指到这份原稿。只改表达就改相关段落和引用图；改变行为先回有权人；需要正式新版时，在动笔前选定本次作者和收件处，不要让独立编辑和受管作者各改一次。只拉材料用 `/story init`。Maison 原生独审退回的 `feedback_invoke_id` 或工程独核退修沿原调用处理，不另开 `/story update` 绕过否决。

**先盘点、确认补料，再比较与冻结写集。** 收到已有单更新或新材料请求时，先以本次更新委托的 `--session-ref` 按[本地导入方法](../rules/inbox_import.md)执行 `operation:"inventory"`（带 `"mode":"update"`，AR 单内部单次取件并复用回执，非 AR 本地盘点零建空目录），再运行不带 `--update-id` 的只读查询 `update --feature <原单> [--request-file <原请求>] [--session-ref <本轮引用>] [--receipt <本轮回执>] --action status --json`（零写盘、不建记录）：核在途更新记录（唯一未结指出续办位置，多项列明差异，无记录不报错），同时取收件箱与直放原稿待导入清单、当前正文与最终引用图摘要、本轮已核系统取材回执与上一有效未撤回关闭记录的只读对照（按材料身份/版本/原件摘要比较，不按时间猜新旧；缺历史或取材失败不得误报未变）。**未完成当轮材料确认或收件箱仍有阻塞待导入件前，不得抢先以空 `sources` 调用 `inputs` 开轮**（纯局部措辞修改不强开补料）。向用户展示盘点结论与两项编号选项（「1. 材料已放进 `<实际单目录>/inbox/`，请导入」「2. 现有材料就是全部，开始对比与修订」）及推荐行（已有本轮明确答复直接采用，未答先停等）。取得答复后按[本地导入方法](../rules/inbox_import.md)带明确 `decision` 落盘确认并处理完待导入件，复盘无剩余待导入件后再比较差异并调用一次 `inputs` 冻结本轮；已收补料但仍缺关键原件时先报实得、只追问新出现或剩余缺口，不无条件重复整道问题。

**只有材料或正式设计、尚无已落盘 Story 正文时（无稿路径）**，由只读 `status` 回件列出主体、已取得的材料变更、未决项、原 `request_file` 及可继续动作，直接将新事实沿原生下一步交回原请求或设计责任方并核真实接收——**绝不创建空 `AR/story.md` 开轮，不分配 `--update-id`，不调用 `inputs`/`prepare`/`close`，也不把只读盘点记作一次更新完成**。

**按责任和正式进度分流**，动笔前先区分三类情形：① 不改变正式决定的局部措辞或图面修正按现有写权办理，不重绑工程来源；② 原承诺已成立但工程未兑现，沿原在途运行或原生纠错入口处理；③ 用户新增或改变原承诺时，先查实际 `request_file`、蓝图是否已准入（准入成功可以有零个正式 CU，不靠数文件判断）、既有正式 CU 及 `origin_request` / 运行状态——有活跃 Goal 时先找真实当前 initial run 与原生 `next`，先收已签发报告、不并开活跃写者，确需替代且宿主允许时才沿 `--prepare-run --supersede` 指向该唯一当前原请求（不传 CU 或过期祖先）；无 Goal 的本次未准入草稿走原生允许的准备；已有正式 CU、已准入或历史完成受限时不得强跑重绑或仅因已有 CU 另立 feature；已有 `origin_request` 时由原 Goal 接管，不能以独立出版替代工程验收；仅授权改稿绝不新开施工。

从工程根运行 `node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" update --feature <原单> [--request-file <原请求>] [--update-id <本轮编号>] --action <动作>`。`<ext>` 是本页路径里 `/devops/base/` 前的目录，默认 `doc/extensions`。首次盘点可省 `--update-id` 跑只读 `status`，具名续办传原 `--update-id`；以下 `--data` 接 JSON 或工程根相对文件路径。已有 Feature 按原路径，直接微型请求须传同一工程相对 `--request-file` 从原请求与 `output_root` 定位已交稿；路径不唯一或只有读权时禁止另选副本。`update.mjs` 只保存独立操作的前后像，不改 `publication.json`，也不自授审查或签收后重排润色。

| 情形 | 改前先取得什么 | 谁改、如何交回 |
|---|---|---|
| 现稿局部措辞 | 沿同一原单和根，`inputs` 留本轮实际目标前像和原话（无第二份稿时不布置外部批注或三方合并） | 当前作者按授权改，`prepare` 核影响，`close` 只确认实际写后件；未授权正式交付时不自动上传 |
| 新材料、外来批注或行为变化 | 按本次委托取到新批次并读原件与图；会议材料按[实际来源](meeting-read.md#受管设计读原件)核版本与权限。外来批注须取得真实被评底稿，在顶层 `--data` 传 `base`，并在对应 `opinions` 项中带 `external: true` 与该底稿的 64 位 `version`（相同锚点不能代替版本） | 先核被评版再与现稿对照；版本缺失或不符时仅保留原件、位置与待核意见。改变行为、范围或安全口径须交原请求或正式设计责任方裁定，当前稿、被评版、来稿和本轮记录均不充当采纳依据 |
| 这次要求改后正式交付或归档 | 保留原受理文件和改前像，核用户实际许可、有效意图与原稿；仅允许本地时先确认无有效外写意图 | 由主会话沿原请求交更正与正式作者任务，原作者在签发范围内只写一次；回读宿主实际接收的稿和资源、核对目标后 `close`，不在作者后再改一次 |
| 已完成本地修改后只要求原样上传 | 先核本版是否已有同版有效原生独审，不能用旧审查替新版 | 已审稿直接走 `/story archive`（`publish --archive`）；无本版有效审查时说明「本地已改，本版未审，未上传」，不改稿、不代签、不暗发 |

## 保留原件，确认本轮写集

涉及图时按[本地图](../reference/svg.md#独立查看与切换仅后续维护既有稿件)先从工程根执行同一脚本的 `view --feature <原单> [--request-file <原请求>] --mode status --json`。核图号、所在行、形态和人改。首次增强须先将该图 `paths` 中的 `story`、`source`、`svg` 原值列入 `targets`，已有图按本次实际改动列出文件（含获准改动的 `AR/story-src/views/**`、`AR/attachments/**` 与依赖）。文件尚未创建也要列出，此处不要给路径加 `feature_dir` 前缀。

`inputs` 必须在动笔前调用，带 `--request "<变更原话>"`。按需提供以下 `--data` 字段：

- `sources` 列新原件路径，`base` 指外来批注的被评底稿；两者和反馈所用的 `authority` 均从工程根定位。
- `targets` 从本单输出根定位，列本轮获准改的全部文件，默认仅 `AR/story.md`。意见的 `targets` 与 `close` 的路径键也以该输出根为准。原件、备份、登记和设计不能列作改稿目标。
- `opinions` 每项保留 `text` 原话、`anchor` 唯一定位文字、`kind`（`wording` 或 `behavior`），可给 `targets`。外来批注须在顶层 `--data` 传 `base`，并在对应意见项带 `external: true` 与 64 位 `version`（被评底稿 SHA-256）；只要存在顶层 `base` 或该项标为 `external: true`，均强制核验该底稿的 64 位 `version`。已知执行者与模型时用 `actor` 的 `agent`、`model` 记录，未知留空。

`prepare` 默认只读，返回 `inspect`、`comparison`、`candidate_dir` 与 `numbering`（确定性编号、图题与唯一内链差异）。需要应用确定性编号重排时，仅在未结案轮次带 `--renumber`（可选 `--candidate <路径>`），脚本只在 `candidate_dir`（`AR/story-src/updates/<本轮编号>/candidates/`）内的作者候选写入并返回新摘要，绝不改正式正文或已关闭轮次。沿 `inspect` 与 `comparison` 核同一前提涉及的图文、操作、恢复、验收、附录与同版审查资格（一个业务决定改变时须逐处同步受影响的图、操作、恢复、验收、附录并重核同版资格；纯措辞修改只局部处理，不重做全单）。按 `opinions` 的 `index` 和 `route` 逐项 `feedback`，给 `reason` 和 `outcome`（`accepted` 采纳、`equivalent` 已等价、`retained` 留原判、`pending` 未决）。每条 `retained`/`equivalent` 决定均绑定被评版与当时唯一对应区段；之后若原位置被改写、定位变歧义、锚点消失或裁定依据变化，旧确认立即失效并须重新核对 `feedback`，而异段人改不受误覆盖且不认领为本轮写后归属。回原决定方的意见收到有效裁定后给 `authority`，核明谁有权、原决定覆盖什么。依据换版按 `issues` 回查后重交该条意见。

逐件核实与作者归属：`inputs` 冻结前像 B 并使用 B 初始化唯一作者候选 `candidate_path`（`AR/story-src/updates/<本轮编号>/candidates/story.md`，同轮重入不覆盖已编辑候选）。本地授权改稿一律只在 `candidate_path` 上编辑作者改动 A（如需重排执行 `prepare --renumber`），再执行 `--action apply` 对现场 L 做只读三方计算 `merge(L, B, A)`、无冲突且写前 L 未变化才原子合入并读回（已签受管稿须走 Maison 原生作者，不得走独立 `apply`；不得复制现场 L 冒充 A；冲突与工具失败零冲突标记落盘）。`close` 仅核结果与审查状态、不改稿，将 `ownedAfter["AR/story.md"]` 记为独立候选 A 而把异段人改记入 `preservedExternal`；无候选或无 `apply` 凭据时仅靠现场摘要不得取得正文撤回权；无需改稿或仅保留异段人改时附 `kept`（不授予撤回权）。二进制资源沿用原写集与字节冲突保护，不做文本自动合并。首次带实际交件结果的 `close` 会锁定已交件的写后像（含已确认删除），后续补交缺件时先核现场是否仍与锁定像一致，分叉则拒绝覆盖。获准删除用 `null` 摘要和 `deleted` 为 `true`。关闭前自动复核最终编号、图题与图源（失序报行号与预期值，不静默偷改），并将已处理材料与最终引用图快照随 `record.json` 存盘供下轮对比。只有有效采纳或未决行为变化才标 `needs_engineering_recheck`，不凭 `kind` 误判。收口交代变化项、重要不变项及理由、未决对象、接手人与复核义务：本地 `closed` 不代表工程已验或平台签收，关闭不授权施工或上传。`usage` 未结算只修原因并按同编号再 `close`，不重做业务。

核实 `inputs` 回件 `before` 与现场相同后，在本轮更新中统一带 `--candidate <candidate_path>` 运行 `view --feature <原单> [--request-file <原请求>] --mode prepare --id <图号> --candidate <candidate_path>` 准备选中图（只改本轮作者候选、不直接覆写现场正文）。图号或原件变化先停写并重核。按同图读法制作和校验，再带同一 `--candidate` 按 ID 切入 `svg`，随后执行 `update --action apply` 三方合入现场并读回实际形态、改动文件和未改项，最后按下述 `close` 办理。仅看图无需更新。

## 参数形态示例

1. **一次候选编辑与三方合入（含同稿局部措辞与异段人改并存）**：假设现稿只有一处“返回列表”，用户要求改称“返回清单”。
   先执行 `--action inputs --request "将返回列表改为返回清单"`，附 `--data`（回件同时冻结前像 B 并初始化 `candidate_path`）：

```json
{"opinions":[{"text":"将返回列表改为返回清单","anchor":"返回列表","kind":"wording"}]}
```

   按 `prepare` 结果执行 `--action feedback`，附 `--data`：

```json
{"index":0,"outcome":"accepted","reason":"仅统一名称，返回位置不变"}
```

   只在 `candidate_path`（`AR/story-src/updates/<本轮编号>/candidates/story.md`）编辑作者改动 A（如需确定性重排，先跑 `--action prepare --renumber`），再执行 `--action apply` 原子合入现场（保留异段人改、同段冲突零落盘）：

```text
node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" update --feature <原单> --update-id <本轮编号> --action apply --json
```

   合入并读回后执行 `--action close`，附 `--data`（可传 `author_candidate` 与 `base_sha256`，或直接沿用本轮已验证的 `apply` 凭据）：

```json
{"AR/story.md":{"author_candidate":"AR/story-src/updates/round1/candidates/story.md","base_sha256":"<前像B的64位SHA256>"}}
```

2. **外来批注（带被评底稿与版本）**：顶层传 `base` 与 `sources`，并在对应 `opinions` 条目中带 `"external": true` 和 64 位 `"version"`（被评底稿实际 SHA-256）：

```json
{"base":"<被评稿路径>","sources":["<回稿路径>"],"opinions":[{"text":"<原话>","anchor":"<唯一原文>","kind":"wording","external":true,"version":"<被评稿实际SHA256>"}]}
```

   按 `prepare` 返回的每条 `route` 办理 `feedback`：仅当 `route` 为 `original_request`（如行为变化或需原责任方核定）时才须附原决定方独立依据 `authority`；被评底稿或版本不符时保留冲突与原件，不得绕过。

用户明确撤回这轮本地更新才用原编号执行 `restore`（沿同一三方函数 `merge(当前现场, A, B)` 只逆转本轮差异、逐字节保留异段人改）。若仅留有前像而尚无本轮已确认的写后归属，`restore` 返回 `restore_blocked` 及逐文件前像与现场差异，不自动覆盖未知改动，也不做成功关闭或记账。撤回先跳过围栏内的标题与空行，同时核保留正文中的图片链接与普通 Markdown 相对链接（保留仍被引用的图、源与依赖，清理已授权删除且无人引用的文件）。发生冲突时对照 `AR/story-src/updates/<本轮编号>/record.json` 与现场处理，不访问远端；恢复远端正文另走 `/story restore`。
