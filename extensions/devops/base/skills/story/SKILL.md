---
name: story
description: /story 独立操作入口：只拉取转换材料（init）、整理已有单收件箱到阅读稿、查看切换或改善已有图、同步新材料或业务意见（update）、上传现稿（archive）、恢复覆盖前备份（restore）、适配知识（adapt）、只读统计（stats）、工具问题反馈（feedback）。普通需求开发由 Maison 原生受理。
---

# story — 独立操作路由

先看人要什么结果。开发交付先查同单原运行；有人在场的新单按当前安装的 `framework/docs/operations/project-entry.md` 完成判档。需要正式设计时从 `framework/skills/project/goal-mode/SKILL.md` 的准备动作开始，按返回命令领取任务。只要求设计才停在设计；只拉取才用 `init`。出版回件只决定稿件去向。

- **开发受理与首次准备**：按当前安装的 `framework/harness/scripts/goal-mode-entry.ts` 帮助先核是否已有运行。已有运行核原 run 与授权，已有专用任务先核已发未收，不遍历用户会话目录查入口。尚未绑定来源的需求单先办下方材料确认与导入，再进入首次绑定；无单且用户已明确只依据某份工程文件时直接采用获准文件，不强制补料。有人在场、非直改的全新开发将真实 feature、adapter、原用户来源、委托原文和实际判档依据交给 `--prepare-run --run-mode attended`（外部单按原生规则交 `--design-intent` 与适用 provider 指认），由返回动作承接 `--next`、实际 `execute_command` 及后续 `next_command`。仅拿到 `--prepare-source` 的 `PREPARED` 和 `publication.command` 时，不得进入主会话自行写业务代码的分支，也不重复新建原单。需要 Story 成文时随 Maison 原生设计完成节点执行（要求 AR 必交稿的项目先核已启用 `story-policy` 与同包 `story-review`），不把未提写稿解释为拒绝写稿；缺受管写作或独审权限时返回等待解除条件，不自行另写代签。
- **需求单与 Story 更新共用的材料确认**：无单日常微改、局部修辞、只查状态与现稿直接操作不创建收件箱、不追问补料；纯取件到本批交回即止。用户给单号或已有单目录办理开发或 Story 更新时，主会话在分析前先盘点：AR 先自动拉取本轮系统材料（复用原生已取批次），非 AR 从本地单目录开始，并核 `<实际单目录>/inbox/`。无论是否 AR、是否已有 SR、材料是否看似齐全或免写 Story，均展示盘点与路径并停在本轮选择（已有本轮明确答复直接采用）：
  > 已取得……，尚缺……。本轮若有补充，请放入 `<实际单目录>/inbox/`，可以放整个目录。
  > 1. 已放入，请导入。
  > 2. 现有材料就是全部，开始分析。
  支持自然语言同义答复。选 1 直接按[本地导入方法](rules/inbox_import.md)预览、归类并导入本单收件箱，不要求用户写路径、分类、摘要或补许可；选 2 不再追问是否补料，仍先处理已收到的待导入件。未答或仍有未处理原件不得认作确认完成，不能提前做需求范围、方案、编码或最终差异分析。确认并复盘后把本轮选择、实际到件与差异交给原设计或更新入口，仅对新出现或剩余且影响决定的关键缺口追问；受限角色接手缺本轮答复时退回原请求补齐，仅有正文写权时不顺带执行导入。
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
