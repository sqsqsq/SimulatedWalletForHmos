# 更新已有单

把你收到的意见指到这份原稿。只改表达就改相关段落和引用图；改变行为先回有权人；需要正式新版时，在动笔前选定本次作者和收件处，不要让独立编辑和受管作者各改一次。只拉材料用 `/story init`。Maison 原生独审退回的 `feedback_invoke_id` 或工程独核退修沿原调用处理，不另开 `/story update` 绕过否决。

**先盘点、确认补料，再比较与冻结写集。** 收到已有单更新或新材料请求时，先只读查询在途与盘点（AR 先核本轮系统件并复用已取批次，非 AR 看本地单目录与 `<实际单目录>/inbox/`），**未收件前不得抢先以空 `sources` 调用 `inputs` 开轮**。向用户展示已取得、尚缺与 `<实际单目录>/inbox/` 路径并请其选择「1. 已放入，请导入」「2. 现有材料就是全部，开始分析」（已有本轮明确答复直接采用，支持同义答复）。答 1 或仍有待导入件时先按[本地导入方法](../rules/inbox_import.md)预览、归类、导入并复盘，确认无剩余待导入件后才比较差异与调用 `inputs` 冻结本轮；已收补料但仍缺关键原件时先报实得、只追问新出现或剩余缺口，不无条件重复整道问题。

从工程根运行 `node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" update --feature <原单> [--request-file <原请求>] --update-id <本轮编号> --action <动作>`。`<ext>` 是本页路径里 `/devops/base/` 前的目录，默认 `doc/extensions`。续办先用 `status` 读原轮；以下 `--data` 接 JSON 或工程根相对文件路径。已有 Feature 按原路径，直接微型请求须传同一工程相对 `--request-file` 从原请求与 `output_root` 定位已交稿；路径不唯一或只有读权时禁止另选副本。`update.mjs` 只保存独立操作的前后像，不改 `publication.json`，也不自授审查。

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

`prepare` 只读。沿 `inspect` 的位置核同一前提涉及的图文、操作、恢复、验收、附录与同版审查资格（一个业务决定改变时须逐处同步受影响的图、操作、恢复、验收、附录并重核同版资格；纯措辞修改只局部处理，不重做全单）。按 `opinions` 的 `index` 和 `route` 逐项 `feedback`，给 `reason` 和 `outcome`（`accepted` 采纳、`equivalent` 已等价、`retained` 留原判、`pending` 未决）。回原决定方的意见收到有效裁定后给 `authority`，核明谁有权、原决定覆盖什么。依据换版按 `issues` 回查后重交该条意见。

核实 `inputs` 回件 `before` 与现场相同后，才可用 `view --feature <原单> [--request-file <原请求>] --mode prepare --id <图号>` 准备选中图。图号或原件变化先停写并重核。按同图读法制作和校验，再按 ID 切换。读回实际形态、改动文件和未改项，按下述 `close` 办理。仅看图无需更新。

## 参数形态示例

1. **同稿局部措辞**：假设现稿只有一处“返回列表”，用户要求改称“返回清单”。
   先执行 `--action inputs --request "将返回列表改为返回清单"`，附 `--data`：

```json
{"opinions":[{"text":"将返回列表改为返回清单","anchor":"返回列表","kind":"wording"}]}
```

   按 `prepare` 结果执行 `--action feedback`，附 `--data`：

```json
{"index":0,"outcome":"accepted","reason":"仅统一名称，返回位置不变"}
```

   改稿并读回写后摘要后执行 `--action close`，附 `--data`：

```json
{"AR/story.md":{"sha256":"<写后正文的64位SHA256>"}}
```

2. **外来批注（带被评底稿与版本）**：顶层传 `base` 与 `sources`，并在对应 `opinions` 条目中带 `"external": true` 和 64 位 `"version"`（被评底稿实际 SHA-256）：

```json
{"base":"<被评稿路径>","sources":["<回稿路径>"],"opinions":[{"text":"<原话>","anchor":"<唯一原文>","kind":"wording","external":true,"version":"<被评稿实际SHA256>"}]}
```

   按 `prepare` 返回的每条 `route` 办理 `feedback`：仅当 `route` 为 `original_request`（如行为变化或需原责任方核定）时才须附原决定方独立依据 `authority`；被评底稿或版本不符时保留冲突与原件，不得绕过。

逐件核实：首次带实际交件结果的 `close` 会锁定已交件的写后像（含已确认删除），后续补交缺件时先核既有写后像是否仍与现场一致——若现场已被他人修改，拒绝用新摘要覆盖旧归属，保留双方与未决项且不结算；现场未变则直接复用，只补尚缺件。未改附 `kept` 说明保留依据，获准删除用 `null` 摘要和 `deleted` 为 `true`。关闭不授权施工或上传。`usage` 未结算只修原因并按同编号再 `close`，不重做业务。

用户明确撤回这轮本地更新才用原编号执行 `restore`。若仅留有前像而尚无本轮已确认的写后归属，`restore` 返回 `restore_blocked` 及逐文件前像与现场差异，不自动覆盖未知改动，也不做成功关闭或记账。撤回先跳过围栏内的标题与空行，同时核保留正文中的图片链接与普通 Markdown 相对链接（保留仍被引用的图、源与依赖，清理已授权删除且无人引用的文件）。发生冲突时对照 `AR/story-src/updates/<本轮编号>/record.json` 与现场处理，不访问远端；恢复远端正文另走 `/story restore`。
