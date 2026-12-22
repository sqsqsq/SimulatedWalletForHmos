---
name: story
description: /story 独立操作入口：只拉取转换材料（init）、整理已有单收件箱到阅读稿、查看切换或改善已有图、同步新材料或业务意见（update）、上传现稿（archive）、恢复覆盖前备份（restore）、适配知识（adapt）、只读统计（stats）、工具问题反馈（feedback）。普通需求开发由 Maison 原生受理。
---

# story — 独立操作路由

先核用户真实意图、同单原运行与本次行动权。已有运行沿原请求接续，不新建第二份；独立 `init`、现稿归档与免稿工程各自止于所托终点。

- **首次办理与材料确认**：
  1. 按当前安装的 `framework/harness/scripts/goal-mode-entry.ts` 帮助先查同单原运行；已有专用任务先核已发未收，不遍历用户会话目录查入口。
  2. 新需求单或已有单变更先按 `framework/docs/operations/project-entry.md` 保留发起委托时的原生引用（取最后一个 `#` 后的消息 ID，补料回复不替代起始消息）。只有明确单号或明确目录才走单据盘点与补料确认；无单日常微改、局部修辞、只查状态、现稿直接操作、纯取件或用户明确只依据指定工程文件时，不创建假单、不追问补料。
  3. 办理需求单或更新且尚未确认本轮材料时，先盘点：AR 先取或复用本轮系统件，非 AR 看本地单目录与 `<实际单目录>/inbox/`；已有本轮明确答复直接采用，不再重复询问。向用户只说明实际已到、缺项、收件箱路径和补充选择，不询问技术参数：
     > 已取得……，尚缺……。本轮若有补充，请放入 `<实际单目录>/inbox/`，可以放整个目录。
     > 1. 已放入，请导入。
     > 2. 现有材料就是全部，开始分析。
     具体预览、归类、导入与无补料确认命令只在[本地导入方法](rules/inbox_import.md)维护（更新入口指向同一处）。选 1 按该页导入；选 2 仍须先处理已收到的待导入件或按已核系统回执建立本轮选择，未处理完前不提前做需求分析、方案、编码或最终差异比较。受限角色缺本轮确认时退回原请求。
  4. 受理完整开发时，按授权、真实档位（见 `framework/docs/operations/project-entry.md`）与 `framework/skills/project/goal-mode/SKILL.md` 的准备动作从 `--prepare-run --run-mode attended` 进入，按原生返回领取 `--next`、执行 `execute_command` 与 `next_command`。仅有 `--prepare-source`、蓝图校验或本地稿件时，不得主会话自行编码或签完整交付。需要 Story 成文时随 Maison 原生设计完成节点执行，不把未提写稿当拒绝写稿，缺权限返回等待条件。
- **CLI 与定位约定**：以下命令均从**实际工程根**运行：`<ext>` 取签发的扩展安装根，或读 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`）；`<单目录>` 取已核主体对应的实际目录（直接交付稿或存在多候选时给 `status / check / view / update / publish` 传同一工程相对 `--request-file`，由原请求定位实际 `output_root`）。CLI 入口：`node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" <子命令> [参数]`。

## 独立操作路由（一步一止）

| 场景或命令 | 用途与入口 |
|---|---|
| `/story init <编号或目录>`（只要原件与可读副本） | **只取材料，交本批即止**：运行 `story-cli.mjs init <编号或目录> [--source-dir <本地目录>] [--out <批次目录>] [--json]`。输出原件位置、转换后可读 `.md` 与图片位置、版本及缺项后立即结束，**不建分类、不写阅读稿、不建蓝图**。明确本地目录时只读本地；按单号取件时 `AR` 前缀走系统对接，其余仅读本地 |
| 已有单收件箱整理归入阅读稿 | 有明确整理授权时，按[本地导入方法](rules/inbox_import.md)先预览内容、核 `.receipt.json` 与 `inbox/.classify.json`，再运行 `story-cli.mjs import --feature <原单> --json`；不发明新斜杠命令，不自动启动需求开发 |
| 查看、切换或改善已有图 | 按[本地图](reference/svg.md)先运行 `story-cli.mjs view --feature <原单> [--request-file <原请求>] --mode status`；查看不写盘，切换只处理指定图，另获配套编辑权才沿 update 留存前像并增强（仅限后续独立维护既有稿件，受管写作不走本入口） |
| `/story update <编号>`（新材料、评审回流或改稿） | 按 [phases/update.md](phases/update.md) 执行 `story-cli.mjs update --feature <编号> [--request-file <原请求>] --update-id <本轮编号> --action inputs\|prepare\|status\|feedback\|close\|restore` |
| `/story archive <AR>` 或“把这份现稿上传” | 均先运行 `story-cli.mjs publish --feature <AR> --status` 核目标、原请求、正文与应传集（`selection_sha256`）及远端现版（`remote_version`）；多候选时选定具体 `--request-file`。核通过后按本次授权执行 `story-cli.mjs publish --feature <AR> --archive --request-file <原请求> --sha256 <摘要> --selection-sha256 <集合摘要>`；远端已变且取得用户对所见远端版的明确覆盖许可后才带 `--confirm-remote <JSON>`。不把独立委托追加到成文请求，也不绕过 `publish` 直接调适配器；只有受管归档已接手本次操作时才沿原调用查结果 |
| `/story restore <AR>` | 仅按本次明确授权执行 `story-cli.mjs publish --feature <AR> --restore [--request-file <原请求>] [--archive-id <id>]` 恢复覆盖前远端正文，保留本地稿；第三方已改交回差异，用户取消冲突才带 `--cancel-conflict <版本>` |
| `/story adapt` | 转读 [../story-adaptation/SKILL.md](../story-adaptation/SKILL.md) 完成当前仓只读检查、知识适配与游标登记 |
| `/story stats` | 转读 [../story-stats/SKILL.md](../story-stats/SKILL.md) 输出本仓使用统计（严格只读） |
| `/story feedback [说明]`（工具用起来有问题） | **工具问题与需求变更分开**：需求行为变化交当前稿或 `/story update`；工具问题不用单号，运行 `story-cli.mjs feedback`（经 `--text` 或标准输入原样传入多行原话）定位目标仓 `<ext>/devops/adapters/skills/feedback/SKILL.md`，再按目标 Skill 办理并如实报告未配置、模拟未外发、实收号、失败或结果不明（不明先核原发送，不重发试探） |
| `/story help` | 只输出本表 |

## 续办先看原回件

- `init` 回件和更新中的 `acquired` 只证取到材料；业务采纳看本单正式依据，不能自行推进。
- 更新已 `closed` 但 `usage.recorded` 为 `false` 时，按回件原因修复后用原编号 `close` 只补账。
- 发布查询有 `pending` 或回件为 `write_state_unknown` 时，只按原单原操作核实；受管操作交原调用方。`recovered` 只说明原操作已核，须对照读回与本地稿，不能当作新稿上传成功。
- `not_written` 只说明原操作未写，续写须重核委托、覆盖许可与版本；`review_required` 保留原稿与待办，等同版有效审查。

## 取材边界与约定

- **本地来源**：递归保留相对路径与原件，区分完整、部分取得和未取得，列出不可读原因与缺图，回流件单列待核，严格离线不联网；`.docx` 经 `docx-svg.py` 拆出可读 `.md` 与独立图片，同名异版分开保留、不覆盖原件。
- **会议材料**：取件保留原话、版本和更正，取件即止；已有登记用[独立导入与更正](phases/meeting-read.md#独立导入与更正)核 `status` 中的原件、版本和有效更正。
- **外部来源**：仅在获准对接中取得凭据，缺凭据由目标环境配置，任务正文与回件不传密钥；未随正文送达的图优先用本次可用等价原型核图义，仍缺则保留未核及影响。

## 使用记录

你把本轮结果交给用户，或要先提交相关代码时，先用原单核账。原生任务还在推进就沿原命令继续；收到正式结果并确认写权释放后，按下面选一个收尾入口在答复用户或提交代码前结清（免写 Story、仅交本地稿或无后续轮次同样适用），核返回的新增、已记和缺口，不以 `/story stats` 补写：

- **原生运行已交回**（`goal_session_result.run_id`）：`node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" usage --finalize --feature <原主体> --run-id <实际运行号> --json`
- **原请求直接交稿即止**：`node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" usage --finalize --request-file <原受理文件> --json`
- **主会话直接微改（无运行号）**：`node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" usage --finalize --direct --request-file <原受理文件> --evidence <实际检查结果> --json`（已有项目身份时可用 `--feature <原主体>` 替代 `--request-file`）
- **独立更新现稿**：由 `update --action close` 直接结算 `story update`，主会话不重复结算。

命令只收定位参数与真实证据路径，不接收手工耗时、成功标志或 Git 提交人；若 `doc/usage.json` 属于本单候选被验输入或只读，先报告冲突并停写。只读统计、归档与查询不调用本命令。
