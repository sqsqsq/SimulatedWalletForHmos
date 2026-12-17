---
name: story
description: /story 需求流程主入口——init 取单、导入并确认材料，经原生蓝图设计与独立质询后直写 AR/story.md 并独立审查登记，archive 归档（系统要求或本单请求时附设计参考）、restore 回退归档，update 承接上游变化并保全人稿，adapt 适配知识，stats 只读统计。
---

# story — 需求开发流程

> 读者：执行 `/story` 的主会话。启动 `/story` 时读一次；推进只执行 `story-cli` 返回的当前卡。

扩展根 `<ext>` 取自 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`），统一命令行前台：
`node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs <子命令> --feature <编号>`

## 命令与帮助

| 命令 | 用途与入口 |
|---|---|
| `/story init <编号>` | 按首次选路先核绑定与交付终点；需要 Story 时进入取材与 `story-cli next --feature <编号>`（`AR` 按 Token 取单，非 `AR` 走本地）；免 Story 走原生路径 |
| `/story archive <AR>` | 核交付门后用 `story-cli publish --feature <AR> --archive [--with-design-reference]` 上传登记原件与必交/请求的设计参考并逐件读回 |
| `/story restore <AR>` | `story-cli publish --feature <AR> --restore [--archive-id <id>]` 回退默认最近可证覆盖或指定归档 ID 的前像（只动远端正文，保人改冲突检查） |
| `/story update <编号>` | `story-cli update --feature <编号> --action inputs\|prepare\|status\|close\|restore\|feedback`，见 [phases/update.md](phases/update.md) |
| `/story adapt` | 转读 [../story-adaptation/SKILL.md](../story-adaptation/SKILL.md) 完成当前仓安装核验、知识适配与游标登记 |
| `/story stats` | 转读 [../story-stats/SKILL.md](../story-stats/SKILL.md) 输出本仓使用统计（只读） |
| `/story feedback [说明]` | 存在 `<ext>/devops/adapters/skills/feedback/SKILL.md` 时按其办理；否则直复「当前环境未配置问题反馈服务」 |
| `/story help` | 只输出本表 |

中断后用 `node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs status --feature <编号> --json` 查当前门与下一步（只读、零副作用），再按实际动作继续。

## 首次选路与流程链（S1–S6）

- **首次选路（B7）**：先核本次请求的已有绑定、业务范围与交付终点。需要 Story 时进入取材。免 Story 的请求沿本次原生路径继续，保留该档设计、实现与验证要求。`AR*` 单（任何粒度）必须走 Story 成文、独立审查与登记；非 `AR*` 单有显式 Story 请求或按实际业务承诺需成文时同样办理（本地材料不等于免写）。无 Story 义务的非 `AR` **特别简单**改动直达实现与适用验证、**小型**沿原生短蓝图与同一请求继续，两者零 Story 目录、盘点、派审或登记。
- **S1 取单/导入**：系统单经 `<ext>/devops/adapters/scripts/story.js fetch <AR> <token> --out <需求目录>/inbox/fetch-<时刻>` 拉取；`story-cli import` 将批次与本地 `inbox/` 入索引。
- **S2 材料盘点/确认/读会/定界**：导入、盘点、确认、读会、定界与蓝图来源物化规程见 [rules/inbox_import.md](rules/inbox_import.md)：先按 `materials.json` 写 `AR/story-src/.material-gaps.json` 并经 `story-cli decide --input <json>` 记录四字段人答（`id`/`basis`/`choice`/`reply`）；材料确认后若有新增或变化会议再按 [phases/meeting-read.md](phases/meeting-read.md) 写 `AR/story-src/doc-refresh.md`，最后用 `story-cli import --scope <条目.json> --component <组件标识>` 生成蓝图来源物化。
- **S3 蓝图设计/独立质询**：设计前先核当前激活知识，经原生 `component-design` 写 canonical 蓝图：**「沿真实操作从触发走到用户可见结果和最终权威。逐个找出改变状态的一方。分别说清允许什么、什么会使结果更坏、谁能恢复，以及验收如何观察。遇到当期结果有两种合法解释时，说明各自依据、会改变谁的动作，请当前有权者裁决。」** 外部写挂 `contracts[].operation_outcomes`，原生触发内部写挂 `runtime_data_flows[].mutations[].operation_outcomes`，其余单实体持久写挂 `decisions[].operation_outcomes`（只有 `authority_ref` 不推定写入或 owner；无副作用读取保持可用）。有权答复直写蓝图 `decisions_and_gaps.decisions`/`gaps` 与原答出处 `provenance`，不走 `story-cli decide`；明确外部待定只限受影响动作，不得留到下游首次交接重问。用 `story-cli review --prepare` 签发 `task.md` 与 `dispatch_prompt` 派独立读者只写 `reply.md` 并回 4 字段短回执，收到真实结束后**先用返回的 `review --receive` 命令收件（含 blocker 也要收进累计结论，未收件不重派；确已终止且无法恢复或报告违反原生合同时用 `--target blueprint --prepare --new --task ... --completion ... --reason ...` 替代）**；有 blocker 退回修订并重派，零阻断才运行 `story-cli review --admit` 准入刷新投影。
- **S4 成文/独立审查/登记**：同一主会话按 [phases/story-write.md](phases/story-write.md) 在 `AR/story.md` 直写十章（从 §1 旧困境→改变→可见结果图起步）与按需同 ID SVG；派独立读者按首章先冻、2–4 逐章后通读 §5–10 盲审，**任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。先保留并接收真实结论。只因阅读过程失效且没有实质否决时，说明依据并重做独读。有实质否决先按原件处理。**（仅过程失效且 `blocker_count=0` 时可带 `--reason "<依据>"` 作废该件资格而不覆盖原报告与原结论）；确认通过后运行 `story-cli publish --register` 登记正式身份（纯工程绑定变化复用原有效业务审）。
- **S5 登记分流与主动归档**：`/story init 发起本单开发。登记后按真实依赖继续施工、验证与收尾。已有请求或运行时，先取当前持有者的下一动作。影响业务结果的歧义或缺少实际许可时，向有权人澄清。` `story-cli check --deliver --json` 核验当前登记身份；不预设交付选择菜单、不自动归档，远端归档仅由用户主动调用 `/story archive <AR>` 触发。
- **S6 CU 与阶段闭环**：先核父单原生整单运行与 CU 持有者，已有运行直接沿当前持有者与原请求续行（不再以候选反推原授权）；未归属就绪 CU 由 `story-cli dispatch` 按当前授权制备含完整边界、四态与 UX 原型的 `cu-requirement.md` 并转交原生 `--prepare-scope` / attended `--prepare-run` 或 `--freeze-scope`。工作单元作者打开当前原生请求、适用义务和它指向的完整明细，在本次写界内交付所需成果，按原生给出的作者检查入口提交原件并处理当次反馈；正式报告、verifier 与收口由原生持有者办理。

## 停等真值表（表外一律不停）

| 停在哪 | 触发条件 | 记录入口 |
|---|---|---|
| 材料与覆盖确认 | S2 首次材料确认与补件核对、`update` 输入核对，以及 S5 远端 `archive-overwrite` / `restore-overwrite` 覆盖冲突（仅限 `state.json` 已激活 `pending_question`） | `story-cli decide --feature <编号> --input <json>` |
| 必要权威问答 | S3 蓝图质询或原件口径冲突中仅存在当前有权人裁决且改变当期结果的未决项（已知事实、研发取舍与无待定问题不在本入口停留） | 向当前有权人确认后直写蓝图 `decisions_and_gaps.decisions`/`gaps` 与原答出处 `provenance` |
| 原生术语 / 视觉配置 | Framework 交互态明确询问术语或视觉 provider 时 | Framework 原生入口 |
| 查无此单 / 归档或恢复冲突 | 取单为空或远端在准备后被他人改写 | 说明差异，获确认后重跑 |

## 需求系统 Token（仅 `AR*` 系统单使用）

1. 运行 `node <ext>/devops/adapters/scripts/token.js`（退出 0 取 stdout）；
2. 读取 `~/.cac.json` 或 `~/.claude.json`（Windows 在 `%USERPROFILE%\`）的 `mcpServers.requirement-mcp.headers.X-MCP-Token`；
3. 仍缺失时向用户索取并只写入 `~/.cac.json` 的 `mcpServers.requirement-mcp`，保留其余配置后重跑原命令。
