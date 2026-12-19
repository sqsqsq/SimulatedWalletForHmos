---
name: story
description: /story 独立操作入口，查看、切换或改善已有图——init 仅拉取/转换需求材料即止，update 同步已有单新材料或业务意见，archive 归档，restore 恢复覆盖前备份，adapt 适配知识，stats 只读统计，feedback 问题反馈。普通需求开发由 Maison 原生受理。
---

# story — 独立操作路由

普通需求开发由 Maison 直接受理。用户只想查看、切换或改善已有图时，按[本地图](reference/svg.md)先运行 `view --feature <原单> --mode status`。查看不写盘，切换只处理指定图。另获配套编辑权才沿 update 留存前像并增强。用户要求单独拉取材料（`/story init`）、同步已有单新意见（`/story update`）、上传归档（`/story archive`）、恢复覆盖前备份（`/story restore`）、适配知识（`/story adapt`）、统计（`/story stats`）或反馈工具问题（`/story feedback`）时，按本页执行对应独立操作，一步一止。

> 扩展根 `<ext>` 取自 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`），命令行入口：`node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs <子命令> [参数]`。不把“用户没提写稿”解释为拒绝写稿；需要 Story 成文时随 Maison 原生设计完成节点执行。

## 命令路由（一步一止）

| 命令 | 用途与入口 |
|---|---|
| `/story init <编号>` | **只取材料，交本批即止**：运行 `story-cli.mjs init <编号> [--source-dir <本地目录>] [--out <批次目录>] [--json]`；输出原件位置、转换后的可读 `.md` 与抽出图片位置、版本及缺项后立即结束，随后停止（明确本地目录时只读本地。按单号取件时 `AR` 前缀走系统对接，其余单号仅读本地） |
| `/story update <编号>` | 同步已有单的新材料、评审回流或业务意见，按 [phases/update.md](phases/update.md) 执行 `story-cli.mjs update --feature <编号> --update-id <本轮编号> --action inputs\|prepare\|status\|close\|restore\|feedback` |
| `/story archive <AR>` | 先用 `publish --feature <AR> --status` 核本单原操作。仅按用户明确的本单稿件与覆盖许可，用 `story-cli.mjs publish --feature <AR> --archive`。指定版本带 --sha256。缺同版有效独审或仍缺附件时保留委托，不能绕过守门直接调渠道。 |
| `/story restore <AR>` | 仅按本次明确授权，用 `story-cli.mjs publish --feature <AR> --restore [--archive-id <id>]` 恢复覆盖前正文。保留本地稿，第三方已改则交回差异。用户取消该冲突才带 --cancel-conflict 和本次 conflict_version，版本变化需重新核实。 |
| `/story adapt` | 转读 [../story-adaptation/SKILL.md](../story-adaptation/SKILL.md) 完成当前仓只读检查、知识适配与游标登记 |
| `/story stats` | 转读 [../story-stats/SKILL.md](../story-stats/SKILL.md) 输出本仓使用统计（只读） |
| `/story feedback [说明]` | 工具问题按目标仓 adapters/skills/feedback/SKILL.md 办理。用 `story-cli.mjs feedback` 从标准输入原样转交多行原话。received 给实际接收号，mock 给模拟路径并说明未外发，unconfigured 说明未发送及缺少的入口。failed 交回原因，结果不明先核原发送，不能重发试探。业务评审意见用 update。 |
| `/story help` | 只输出本表 |

## 续办先看原回件

- init 回件和更新中的 acquired 只证取到材料。采纳看本单正式依据，不能自行推进。更新已 closed 但 usage.recorded 为 false 时，按回件原因修复后用原编号 close 只补账。
- 发布查询有 pending 或回件为 write_state_unknown 时，只按原单原操作核实。有查询许可才沿原入口查证，受管操作交原调用方。recovered 只说明原操作已核，按回件 id 对照最后读回和本地稿件，不能当成当前新稿上传成功。
- not_written 只说明原操作未写，续写须重核当前委托、覆盖授权和版本。review_required 保留原稿与待办，等同版有效审查。

## 取材边界与约定

- **本地来源**（非 `AR*` 或指定本地目录）：递归保留相对路径，保留原件。按回件区分完整、部分取得和未取得，列出不可读原因与缺图，回流件单列待核，严格离线不联网；`.docx` 经 `docx-svg.py` 拆出可读 `.md` 与独立图片，同名异版分开保留、不覆盖原件。
- **会议材料**：取件保留原话、版本和更正。取件即止。已有登记用 [独立导入与更正](phases/meeting-read.md#独立导入与更正) 查 status 中的原件、版本和有效更正。
- **外部来源**。取件入口在获准的本次对接中取得访问凭据。缺凭据由目标环境配置，任务正文与回件不传密钥。遇到未随正文送达的图，就本次可用的等价原型核图义，仍缺则保留该项未核和影响。
