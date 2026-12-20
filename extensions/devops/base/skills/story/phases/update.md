# 更新已有单

已有单收到新材料、用户改稿要求或业务意见，用 `/story update` 办理。只拉材料用 `/story init`。Maison 原生独审退回的 `feedback_invoke_id` 或工程独核退修沿原调用处理，不另开 `/story update` 绕过否决。

从工程根运行 `node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" update --feature <原单> --update-id <本轮编号> --action <动作>`。`<ext>` 是本页路径里 `/devops/base/` 前的目录，默认 `doc/extensions`。续办先用 `status` 读原轮；以下 `--data` 接 JSON 或工程根相对文件路径。已有 Feature 按原路径，直接微型请求须从明确的原请求和 `output_root` 定位已交稿；路径不唯一或只有读权时禁止另选副本。`update.mjs` 只保存独立操作的前后像，不改 `publication.json`，也不自授审查。

| 本次意图 | 改前先决定的事 |
|---|---|
| 当前稿只改措辞 | 原作者按受影响段落和引用图保留局部前像后直接修订，不派工程、不作全量取材或强制三方合并；无意见登记时只给变更原话 |
| 新材料、外来批注或行为变化 | 按本次委托取到新批次并读原件与图；会议材料按[实际来源](meeting-read.md#受管设计读原件)核版本与权限。外来批注先找被评底稿，按版本和锚点比现稿；改变行为、范围或安全口径须交原请求或正式设计责任方裁定，当前稿、来稿和本轮记录均不充当采纳依据 |
| 改后要正式交付或归档 | 动笔前先核原受理文件、同一对象、当前授权与是否已有有效归档意图；获准写稿时由原作者沿正式入口完成一次修订并交原生独审；仅同意本地交付时先确认无有效外写意图，不在作者后再改一次 |
| 已单独改完又要求原样上传 | 先核本版是否已有同版有效原生独审；若无，交回具体未审差异、已保留稿与未发事实，不得把“原样上传”扩成可改稿或虚构独审 |

## 保留原件，确认本轮写集

涉及图时按[本地图](../reference/svg.md)先从工程根执行同一脚本的 `view --feature <原单> --mode status --json`。核图号、所在行、形态和人改。首次增强须先将该图 paths 中的 story、source、svg 原值列入 targets，已有图按本次实际改动列出文件，包含获准改的依赖。文件尚未创建也要列出。此处不要给路径加 feature_dir 前缀。

inputs 必须在动笔前调用，带 `--request "<变更原话>"`。按需提供以下 data 字段。

- sources 列新原件路径，base 指被评底稿。两者和反馈所用的 authority 都从工程根定位。
- targets 从本单需求目录定位，列本轮获准改的全部文件，默认仅 `AR/story.md`。意见的 targets 与 close 的路径键也以需求目录为根。原件、备份、登记和设计不能列作改稿目标。
- opinions 每项保留 text 原话、anchor 唯一定位文字、kind（wording 或 behavior），可给 targets。外来批注另给 external 为 true 和 version（被评正文 SHA256）。已知执行者与模型时用 actor 的 agent、model 记录，未知留空。

prepare 只读。沿 inspect 的位置核同一前提涉及的图文、异常、验收和不变项。按 opinions 的 index 和 route 逐项 feedback，给 reason 和 outcome（accepted 采纳、equivalent 已等价、retained 留原判、pending 未决）。回原决定方的意见收到有效裁定后给 authority，核明谁有权、原决定覆盖什么。当前稿、被评版、来稿和本轮记录都不能充当裁定。依据换版按 issues 回查后重交该条意见。

核实 inputs 回件 before 与现场相同后，才可用 `view --feature <原单> --mode prepare --id <图号>` 准备选中图。图号或原件变化先停写并重核。按同图读法制作和校验，再按 ID 切换。读回实际形态、改动文件和未改项，按下述 close 办理。仅看图无需更新。

## 一次措辞更新的参数示例

假设现稿只有一处“返回列表”，用户要求改称“返回清单”。以下分别是上述命令各步的参数。先用 `--action inputs --request "将返回列表改为返回清单"`，附带的 `--data` 为

```json
{"opinions":[{"text":"将返回列表改为返回清单","anchor":"返回列表","kind":"wording"}]}
```

prepare 确认第 0 项指向现稿、无冲突后，用 `--action feedback` 提交

```json
{"index":0,"outcome":"accepted","reason":"仅统一名称，返回位置不变"}
```

按授权改正文，读回后用 prepare 对照 current。只把本轮亲自写出的字节摘要代入下例的占位，作为 `--action close` 的 data。

```json
{"AR/story.md":{"sha256":"<写后正文的64位SHA256>"}}
```

逐件核实：首次带实际交件结果的 `close` 会锁定已交件的写后像（含已确认删除），后续补交缺件时先核既有写后像是否仍与现场一致——若现场已被他人修改，拒绝用新摘要覆盖旧归属，保留双方与未决项且不结算；现场未变则直接复用，只补尚缺件。未改附 `kept` 说明保留依据，获准删除用 `null` 摘要和 `deleted` 为 `true`。关闭不授权施工或上传。usage 未结算只修原因并按同编号再 `close`，不重做业务。

用户明确撤回这轮本地更新才用原编号执行 `restore`。撤回先跳过围栏内的标题与空行，同时核保留正文中的图片链接与普通 Markdown 相对链接（保留仍被引用的图、源与依赖，清理已授权删除且无人引用的文件）。发生冲突时对照 `AR/story-src/updates/<本轮编号>/record.json` 与现场处理，不访问远端；恢复远端正文另走 `/story restore`。
