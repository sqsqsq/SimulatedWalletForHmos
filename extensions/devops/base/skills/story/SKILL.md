---
name: story
description: /story 独立操作入口：只拉取转换材料（init）、整理已有单收件箱到阅读稿、查看切换或改善已有图、同步新材料或业务意见（update）、上传现稿（archive）、恢复覆盖前备份（restore）、适配知识（adapt）、只读统计（stats）、工具问题反馈（feedback）。普通需求开发由 Maison 原生受理。
---

# story — 独立操作路由

**开发需求时的首次动作。** 用户要求开发时，从本次原请求取得 Maison 返回的启动或继续动作，沿该动作领取执行并交回；已有本地材料直接按本次受理读取。只取件命令（`/story init`）只办理独立取件，不代替需求开发受理。材料还引用另一份决定依据时，先核是否已到手；缺件会改变业务范围、用户结果或验收时，一次交代已知事实、缺什么、影响什么并请求补齐，已有依据的部分继续。

- **沿同一路径完成受管开发**：对有人在场的完整开发，把当前安装随附的项目入口位置、领取执行与接回动作留在同一路径，不另起平行运行器。已受理的直接设计、本地微改、仅索取现稿或显式免稿照常可用；不把“用户没提写稿”解释为拒绝写稿，需要 Story 成文时随 Maison 原生设计完成节点执行（要求 AR 必交稿的项目先核已启用 `story-policy` 与同包 `story-review`）。
- **严禁推定权限与旁路代写**：禁止以已经能写文件、蓝图 PASS 或编译通过推断得到受管作者或独立审读权限。遇到必写但受管写作未启动，按当前等待原件返回解除条件，不能自行另写一版报完成。
- **首次选择与写权边界**：只要原件和可读副本，取到这一批就交回。要把已有单收件箱里的文件归入对应阅读稿，先按[本地导入方法](rules/inbox_import.md)核原件、已有回执和本次允许改的范围。评审意见或对既有稿的修改按更新办理。用户只说“材料放好了”或给出已有单但未明示目的时，先依原委托区分受管续办、独立整理和只取件；无关联委托时先只读定位，一次确认需要哪种结果。当前角色仅有正文写权时，不得顺带执行独立导入或改动其他文件；冲突未解、未授权移动或混入普通子目录的回稿留在原位并指明卡在哪份原件。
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
