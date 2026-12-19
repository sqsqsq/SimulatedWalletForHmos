# 更新已有单

已有单收到新材料或业务意见，用 /story update 同步。只拉材料用 /story init。产品独审和工程独核的退修沿原调用处理。

从工程根运行 `node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" update --feature <原单> --update-id <本轮编号> --action <动作>`。`<ext>` 是本页路径里 `/devops/base/` 前的目录，默认 `doc/extensions`。续办先用 status 读原轮。以下 `--data` 接 JSON 或工程根相对文件路径。

| 本次输入 | 改前要做的决定 |
|---|---|
| 只改措辞 | 按现稿改，不派工程。没有意见要登记时只给变更原话 |
| 新材料 | 按本次委托取到新批次，打开可读件和图片。会议材料按[实际来源](meeting-read.md#受管设计读原件)核版本和权限。纠正转写不代表接受业务变化。acquired 只表示已取得 |
| 外来批注 | 找被评底稿，按版本与锚点比现稿。缺底稿或同段冲突保留双方。改变行为、范围或安全口径的意见交原请求或正式设计责任方裁定 |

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

逐件核实，未改附 kept 说明保留依据，获准删除用 null 摘要和 deleted 为 true。不认领人改。按 pending 和 issues 补缺件或裁定再 close，未决时分开报告已改和待办。关闭不授权施工或上传。usage 未结算只修原因并按同编号再 close，不重做业务。经过时间含等待。

用户明确撤回这轮本地更新才用原编号执行 restore。按冲突回件对照 `AR/story-src/updates/<本轮编号>/record.json` 和现场，保留人改及引用，核撤后可读与可编辑。此动作不访问远端。恢复远端正文另走 /story restore。
