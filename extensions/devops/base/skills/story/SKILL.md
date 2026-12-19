---
name: story
description: /story 独立操作入口——init 仅拉取/转换需求材料即止，update 同步已有单新材料或业务意见，archive 归档，restore 恢复覆盖前备份，adapt 适配知识，stats 只读统计，feedback 问题反馈。普通需求开发由 Maison 原生受理。
---

# story — 独立操作路由

普通需求开发由 Maison 直接受理；只有用户要求单独拉取材料（`/story init`）、同步已有单新意见（`/story update`）、上传归档（`/story archive`）、恢复覆盖前备份（`/story restore`）、适配知识（`/story adapt`）、统计（`/story stats`）或反馈工具问题（`/story feedback`）时，才按本页执行对应独立操作，一步一止。

> 扩展根 `<ext>` 取自 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`），命令行入口：`node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs <子命令> [参数]`。不把“用户没提写稿”解释为拒绝写稿；需要 Story 成文时随 Maison 原生设计完成节点执行。

## 命令路由（一步一止）

| 命令 | 用途与入口 |
|---|---|
| `/story init <编号>` | **只取材料，交本批即止**：运行 `story-cli.mjs init <编号> [--source-dir <本地目录>] [--out <批次目录>] [--json]`；输出原件位置、转换后的可读 `.md` 与抽出图片位置、版本及缺项后立即结束，不创建 `state.json`，不建蓝图，不推进开发阶段（`AR*` 走系统对接，非 `AR` 仅读本地且绝不联网） |
| `/story update <编号>` | 同步已有单的新材料、评审回流或业务意见，按 [phases/update.md](phases/update.md) 执行 `story-cli.mjs update --feature <编号> --action inputs\|prepare\|status\|close\|restore\|feedback` |
| `/story archive <AR>` | 仅在用户对本单明确要求归档时执行 `story-cli.mjs publish --feature <AR> --archive [--with-design-reference]`，逐件上传并读回确认 |
| `/story restore <AR>` | 恢复远端正文覆盖前备份：`story-cli.mjs publish --feature <AR> --restore [--archive-id <id>]`（只动远端正文，先核冲突） |
| `/story adapt` | 转读 [../story-adaptation/SKILL.md](../story-adaptation/SKILL.md) 完成当前仓只读检查、知识适配与游标登记 |
| `/story stats` | 转读 [../story-stats/SKILL.md](../story-stats/SKILL.md) 输出本仓使用统计（只读） |
| `/story feedback [说明]` | 存在 `<ext>/devops/adapters/skills/feedback/SKILL.md` 时按其办理；否则直复「当前环境未配置问题反馈服务」 |
| `/story help` | 只输出本表 |

## 取材边界与约定

- **本地来源**（非 `AR*` 或指定本地目录）：递归保留相对路径，保留原件。按回件区分完整、部分取得和未取得，列出不可读原因与缺图，回流件单列待核，严格离线不联网；`.docx` 经 `docx-svg.py` 拆出可读 `.md` 与独立图片，同名异版分开保留、不覆盖原件。
- **会议材料**：取件保留原话、版本和更正。采用时按 [会议材料的读法](phases/meeting-read.md#一这份材料是什么) 分清议题、各方责任和待核冲突。
- **外部系统 Token（仅 `AR*` 系统单使用）**：
  1. 运行 `node <ext>/devops/adapters/scripts/token.js`（退出 0 取 stdout）；
  2. 读取 `~/.cac.json` 或 `~/.claude.json`（Windows 在 `%USERPROFILE%\`）的 `mcpServers.requirement-mcp.headers.X-MCP-Token`；
  3. 仍缺失时向用户索取并只写入 `~/.cac.json` 的 `mcpServers.requirement-mcp`，保留其余配置后重跑原命令。
