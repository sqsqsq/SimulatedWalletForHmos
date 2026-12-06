---
name: story
description: /story 需求流程编排——init 取材、导入并确认材料，蓝图设计后写映射卡、直接在 AR/story.md 成文与独立审查，archive 归档 Story（设计参考按需）、restore 回退归档覆盖，update 承接新材料、评审回流与人的新决定并更新已有产物。
---

# story — 需求开发流程编排

> 读者：执行 `/story` 的主 agent。时机：启动 `/story` 时读一遍；中途只按 `status` 的 `next` 回到对应规则页。

本文件只讲**链条怎么走、在哪停、产物各是什么**。各步的作业规则在 `rules/` 与 `phases/`，
命令由脚本自己打印，不在这里复述第二遍。

> **路径定位（读一次，以下通用）**：宿主桥 `sourceRel` 指向当前已安装的本文件，同目录 `scripts/` 即当前 Story 脚本目录；当前工程的扩展根 `<ext>` 取自 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`），同一插件下的机制包为 `<ext>/devops/base/`、业务对接为 `<ext>/devops/adapters/`、业务知识为 `<ext>/devops/knowledge/`。执行下文命令时将 `<ext>` 代入实际路径并按当前 shell 引号规则执行。

## 命令路由

`/story <命令> [参数]` 按命令只读本文的所需章节：

| 命令 | 读哪里 |
|---|---|
| `init <编号>` | 「命令入口 · 初始化」；`AR` 开头的先读「需求系统 Token」，其余编号走本地起手，不要 token |
| `archive <AR>` | 「需求系统 Token」+「命令入口 · 归档」 |
| `restore <AR>` | 「需求系统 Token」+「命令入口 · 恢复」 |
| `update <编号>` | 「命令入口 · 更新」；要从需求系统取新内容时先读「需求系统 Token」 |
| `adapt` | 改读 [../story-adaptation/SKILL.md](../story-adaptation/SKILL.md)：在当前业务工程内就地安装、升级、知识适配与校验，与需求流程无关 |
| `stats` | 改读 [../story-stats/SKILL.md](../story-stats/SKILL.md)：本仓的使用情况统计，与需求流程无关 |
| `feedback [问题描述]` | 「命令入口 · 使用问题反馈」；不需要单号、token 或 Story 工作区 |
| `help` | 只输出下面这张表 |

| 顺序 | 命令 | 功能 |
|---|---|---|
| 1 | `/story init <编号>` | 起手取材、导入与分析，之后按本文一路做到交付门；已有明确授权就按其范围继续，还没指定后续目标时问一次交付选择 |
| 2 | `/story archive <AR>` | `AR/story.md` 作正文；系统要求或本单已有交付请求时再加设计参考 `blueprint/component-blueprint.review.md`，逐件上传并读回（自动备份；任一缺失或未过门禁即拒绝） |
| 3 | `/story restore <AR>` | （可选）用备份回退 archive 的覆盖 |
| 4 | `/story update <编号>` | 上游材料、评审意见或人的新决定变了之后，据它更新已有产物 |
| — | `/story adapt` | 在当前业务工程内就地安装、升级与适配 Story Extension |
| — | `/story stats` | 统计本仓需求流程的使用情况 |
| — | `/story feedback [问题描述]` | 反馈使用 Framework 或 Story Extension 遇到的问题（交当前环境的问题反馈 Skill 办理） |
| — | `/story help` | 输出本表 |

`init` 之后不需要人再敲命令；中断后用 `python <ext>/devops/base/skills/story/scripts/core/story_flow.py status --feature <编号>` 问现在走到哪、下一步做什么。

## 链条

```
S1 取材        →  拉三套材料、建工作区骨架
S2 导入+初析   →  列收件箱 → 导入 → 材料盘点 → 材料确认（唯一的材料关卡）→ 有会议时读会、写当前会议结果 → 需求分析
S3 交给设计    →  材料确认、定位写定后直接进 component-design：蓝图与需求同根，需求条目引登记的材料版本（`import_sources.py --scope` 补齐来源）；需要人定的议题与已定决定只记在蓝图 gap/decision
   ↓
[framework component-design]  形成可评审设计并完成独立质询，生成评审投影（草稿可以成文与业务送审，准入控制施工）
   首次质询的真实回复到达后，作者先核被评候选/版本、按性质处理意见，只把满足必要问人条件且当前用户有权回答的问题集中问一次
   ↓
S4 成文        →  写映射卡 → 直接在 AR/story.md 替换待写章（随时 project 同步与 check --draft 增量检查）→ 回看 → 独立审查（定稿、派审、读者直接写报告、接收并核结果）→ `story_flow.py story` 登记 → 交付门
   ↓
S5 交付选择    →  送审（/story archive）/ 完整设计交接 / 实现方案 / 完整实现 / 暂不推进
S6 授权覆盖时  →  施工单位设计准备 → 各施工单位按原生阶段链完成 Spec/Plan → 最后交接再跑交付门（共同设计变了回原生设计负责方）
```

**位置由契约回答，不靠回忆**：`story_flow.py status --feature <AR>` 读契约给出 `next` 与下一步动作。

**先做完对应产物，再问对应问题**：盘点完材料才问还缺什么，原生质询回来才问其中真正要人定的事——人裁决的是结果不是预测。
**材料确认后再做需求分析**：材料一变，分析全废；范围由蓝图承载。

| 步 | 规则 |
|---|---|
| S1 骨架与占位件判读 | 本文「命令入口 · 初始化」 |
| S2 导入 | [rules/inbox_import.md](rules/inbox_import.md) |
| S2 读会（导入了会议材料时） | [phases/meeting-read.md](phases/meeting-read.md) |
| S2 初析与流程契约 | [rules/init_analysis.md](rules/init_analysis.md) |
| S3–S6 交给设计、成文顺序、独立审查、交付与施工单位 Spec/Plan | [phases/design.md](phases/design.md) |
| 成文：写映射卡、直接在 AR/story.md 成文与回看 | [phases/story-write.md](phases/story-write.md) |
| 产物更新 | [phases/update.md](phases/update.md) |

**作者要求怎么取**：原则页是 `<ext>/devops/base/hooks/<阶段>/author.md`（蓝图设计与六个施工阶段各一份）；
这一次的知识、承接的判断与缺口由 story-knowledge Skill 的知识任务给出，动笔前取。

## 推进契约

**这一节是本扩展里推进授权的唯一定义**，各阶段须知与作业书只引用它、不复述。

**`/story <AR>` 的启动语义 = 做到交付门；已有明确授权就按其范围继续，还没指定后续目标时问一次交付选择**。这是本扩展按 framework 原请求授权
（`framework/skills/reference/user-confirmation-ux.md` §8）给出的请求范围：**范围之内不再逐阶段要授权**；交付门之后按已有授权或人选的那一项接续，
完整交付由 framework 的同一完成协调器持续推进，单独的 Spec / Plan 请求止于它自己的终点。只用命令起手时请求里没有后续目标，交付门问一次。
`status` 在材料确认、进 component-design 那一步会把这句声明原样打出来。

| 层 | 谁说了算 | 怎么推进 |
|---|---|---|
| **story 流程段内**：S1→S4、蓝图设计与独立质询、S5 成文与交付门 | 本节 | 用户启动 `/story` 即构成明示授权，段内按契约 `next` 一路走完，只在下表列的地方停 |
| **交付门之后**：完整设计交接、实现方案、完整实现 | 已有授权或人的交付选择，与 framework 的原请求授权 | 已有明确授权覆盖的直接接续，做法见 phases/design.md 第六节；业务审批与实施授权分开对待 |

**交给设计之后直接进 component-design，不问**：本轮的终点在启动时就声明了，中途再问是把一个已经有主的问题重问一次。

**送审授权**：交付选择里人选了「送审」，或请求明确要 `/story archive`，即授权把当前展示的交付集合（Story，系统要求时加设计参考附件）写到这一张单据，
覆盖相应的归档写入。发布前核照常跑、结果向人展示，范围没变不再要第二次确认；目标被外部改过、待覆盖的内容超出这次授权、
附件或目标新增时，停下说明变化请人决定。恢复线上正文按它自己的授权，送审授权不含恢复。

## 停等真值表

整条链只在这几处停，**这张表是全部停等点的唯一清单**；表外一律不问。「门禁报错了要不要修」「check 过了下一步做什么」
「进 harness 还是进 verifier」「这一步做完了要不要继续」**都不是停等点**——那是义务不是选择题。

| 停在哪 | 谁问、何时问 | 选项来源 | 怎样记录 |
|---|---|---|---|
| **材料关卡**（`material_scope`） | 你问。第一轮必停；此后只在你拿新材料重新盘出缺口时停；`/story update` 的输入阶段每次必停一次 | 两项固定，顺序与标签来自章节合同；推荐由脚本按你写的缺口文件算 | `decide --gate material_scope --ask --reply` |
| **设计后必要问答** | 你问。首次原生质询的真实回复到达后、作者据此修订前，先核被评候选/版本、按性质处理意见；把本轮已知问题里**只有**满足必要问人条件（完整定义在 `phases/design.md`「首次质询后的集中问答与初始反馈」）且当前用户有权回答的一起问一次；已有答案直接复用，第三方才能定的保 gap，不强问当前用户 | 你写的问法文件（候选与建议来自原件与质询后分析）；脚本只排版与绑定 | `status --questions-file` 生成一次 `ask`，人回话后 `decide --ask --item --reply` |
| **术语确认**（framework 的关卡） | 你问。蓝图设计里确认术语时，交互态下请人逐条确认 | 蓝图的术语事实 | 人确认之后才登记为已确认；人没确认的不登记 |
| **视觉 provider**（framework 的个人设置询问） | framework 在阶段入口问 | framework 给的候选 | 人答了用 framework 的 `record-visual-provider` 落盘 |
| **交付选择** | 你问。`story-build check --deliver` 通过后，请求还没指定后续目标时问一次：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进（本地单没有送审）。已有明确授权的按其范围继续，不问；用户提出修改意见或补充新业务决定时统一转入 `/story update`（完整规则见 `phases/design.md`「五、独立审查、登记与交付」） | 交付门打印的选项 | 人选送审就走「命令入口 · 归档」 |
| **查无此单** | 你问。全是占位件且取材报「查无此单」 | 确认单号 | 按人给的单号重取 |
| **归档** | 你问。还没有送审授权时问一次；已有授权时只在发布前核报出外部改动、超出授权范围或新增附件、目标时问 | 发布前核的差异与冲突 | 覆盖冲突人看过仍要覆盖，带 `--reply` 记原话 |
| **恢复** | 你问。恢复会覆盖线上正文，人明确要求才做；恢复准备报「之后有人改过」时再停 | 恢复准备的三方比较与差异 | 人看过仍要恢复，`restored --prepare` 带 `--reply` 记原话 |

**停等的开关不交给被停的那一方**：「要不要停」不由判断材料齐不齐来决定。你的判断只进推荐与问法的候选，定不定由人；设计后必要问答只在必要问人条件内、由你整理后集中问一次。

### 问法由脚本出

到了停等点，`story_flow.py status` 除 `next` 之外返回 `ask`（问法编号 `ask_id`、编号选项、推荐、缺口）并写侧车。
**材料关卡**的停等消息三段：

```
<一句结论与缺口>              盘点做完了什么、要人定的是什么
<ask.block 原样>              选项一项一行，推荐单独一行「推荐：n（理由）」
```

材料缺口与材料选择是两件事：人若在说明第几份材料尚缺，保留这个缺口，不据此签认材料选择。问法之外只用一句使用说明：
「可以直接回编号或完整选项。若你在问这个选项的含义，我先回答；若还要补材料，我先保留缺口。」

**设计后必要问答**由你用 `status --questions-file <工程内 JSON>` 生成一次集中 ask：文件里每题写
`{item_id, question, options, recommend, reason, source_ref}`，`reason` 说明它符合必要问人条件、当前用户有权回答，
`source_ref` 指已取得原件或本轮质询报告。**形成问法文件之前先处理无权与第三方事项**：只由第三方决定的留蓝图 gap，
已有答案的直接复用，不进文件。问法先落盘，`status` 返回 `next: await_questions` 与整个展示块；
**状态返回的展示块（`ask.block`）原样交人，一次问完**；人只答了一部分时，下一条只摆余下的问题（取 `decide` 返回的 `ask_block`），
全答完后按原生下一步继续。没有要问的问题就不传这个参数，直接按原生工作继续。

**不放**：材料总表（在 `init-analysis.md` 里）、已经说过的事、流程解释、命令、文件路径、判据名。选项标签不改写、不调顺序。
有确认组件就用组件，没有就给编号菜单，同一轮消息内给全。

**人签只来自人的回话**：材料确认跑 `decide --gate material_scope --ask <ask_id> --reply "<人的原话>"`，材料门用现有 `ask`/`decide` 及澄清返回，不把自由附言写成已接受签认；只认整句明确选择（完整编号、完整选项标签、既有确认语或每分句均完整的单肯定复合选择）；含疑问、引用、条件、保留或附带额外议题的原话沿澄清分支只澄清这一个选择，本地材料问法不自动批准捎带选项。设计问答跑 `decide --ask <ask_id> --item <题号> --reply "<人的原话>"`（多题用 `--replies-file`），问题与选项从已落盘问法取、记录时不重填，无当前问法或跨轮旧问法均拒收；`rejected`（退出码 2）按补救动作原地重问。
**明确答复边界、已有答案不重问**：保存原话、材料身份与出处；补证沿用已有决定，遇到范围变化或相反证据交蓝图只处理变化。材料清单指向这版采用稿（区分可变阅读稿与本轮采用的固定件）。首次材料确认与后续修订均须辨明这个答复对应什么问题、能授权到哪里、什么还待定，先保留有出处的原话。仅将其中有权、对象与适用范围明确的决定交 owner 核定；仍未决定的部分保持 gap。临时准许的部分落本期验收，未决部分保留条件与责任（不写成已开放、可重试或本期不做）。已确认事项不再立题，部分回复后仅续问未答题；设计变更时的原请求保护按 [phases/design.md](phases/design.md) 执行。

**盘上的问法只证明绑定**：`.ask.json` 与 `answers` 记录证明「问题是这一组、原话是这几句」，不宣称人真的被问过或真的答了——实际展示与人答由会话原件核。

**流程契约只由脚本写**：`story-flow.json` 带自身摘要，手改会被报出来并给恢复路径；要改一笔记录，用对应命令重新记。

### 失败出口（不是停等点）

门禁反复报同一问题、而你判断改不动时，停下向人说明：卡在哪一条、缺什么、需要谁提供。这是请人接手，
不是停等点；能照报错文案改的照改，不靠多跑几次过关。

## 命令入口

### 初始化

- **输入**：AR 单号 + `<mcp-token>`（取法见「需求系统 Token」）
- **输出**：`doc/features/<AR>/` 下的收件箱 `inbox/`（带说明）、`AR/` 与骨架文件

```
python <ext>/devops/base/skills/story/scripts/core/usage.py --project-root . --feature <AR> --begin --step story   # ⓪ 开始计时
node <ext>/devops/adapters/scripts/story.js fetch <AR> <mcp-token> --out doc/features/<AR>/inbox/fetch-<时刻>   # ① 取材
python <ext>/devops/base/skills/story/scripts/core/story_flow.py init --feature <AR>  # ② 建骨架（唯一写入者，重跑安全）
```

⓪ 在取 token、取材之前跑：它记下 Story 这一轮的开始，耗时从这一刻算到 `story` 登记成功；重跑保留最早的。成文后回头返修，动手前再跑它开新一轮，多轮累计。漏了它，② 只记「开始了、起点不可核」，那一轮成功后记为耗时缺口。① 失败就停下，报出它的 `error`，不建骨架。

**看取材回执判材料**：① 的 stdout 末行逐份写着开发需求、系统设计、产品需求正文取到（`fetched`）、系统上没有（`absent`）
还是读取失败（`failed`）；取回的正文在批次目录里等导入。缺的那一类当缺料，请用户把对应文档放进 `inbox/` 一起导入。
`<时刻>` 写当前时间（如 `20261029-153000`），一次取材一个批次目录。

**没有需求系统单据时**（问题单、别人发来的需求文档）：入口不变，仍是 `/story init <编号>`。
非 `AR` 开头的编号不碰需求系统，跳过 ①、直接建骨架。**本地单没有归档环节**——交付终点是仓内的
`AR/story.md`；设计参考是同根蓝图的原生评审投影 `blueprint/component-blueprint.review.md`。

### 归档

- **前置**：Story 已登记并通过交付门，`AR/story.md` 齐备；不适用于本地单
- **交付哪几件**：Story 正文必交；设计参考附件在对接层给出的系统要求（取材回执 `delivery_requirements.design_reference`）为真时必交，
  本单已有交付请求要附它时带 `--with-design-reference`，两者都没有就只交正文。发布前核把这一次的集合记进取材回执，上传、读回与登记都照它；
  上次交过、这次没交的设计参考附件留在系统上，发布记录标明它不是这一次的新版
- **archive 不改业务正文**：上传只写取材回执里交付各件的读回，工作区其余文件不动；全程按正式形态上传（图块是 Mermaid，增强 SVG 不上传），结束后恢复可用的增强 SVG

```
node <ext>/devops/base/skills/story/scripts/core/story-build.mjs archive --feature <AR> --mcp-token <token> [--reply "<人确认覆盖外部改动的原话>"] [--with-design-reference]
```

一条命令依次走完：交付门 → 取外部当前内容 → 发布前核（定下交付集合） → 按 正文 →（设计参考附件）的顺序逐件写入并读回 → 核回执 → 登记发布记录（不可逆）。

- **交付门没过**不调用需求系统。
- **发布前核**用取回的内容逐件核需求系统上的正文与设计参考附件还是不是上次发布（或恢复）之后的那一版
  （首次发布的附件，系统上应当还没有）；最近一次 update 已按当前 Story 承接并收口的版本，外部此后没再变时直接可写，不必再答一次覆盖确认。
  某一件被别人改过时它报冲突、不上传——要并进来的走 `/story update`；
  人看过仍要覆盖，带 `--reply "<原话>"` 重跑，原话连同那一件的外部与本地版本记进契约。
- **上传或读回没成立**不登记，按它报的远端状态核清后重跑：已经写好的那几件判为相同、跳过，外部在失败之后又被改过的报冲突。
- **报「需求系统已写入、本地登记失败」**时不要重新上传，按它给的补登记命令只补登记；报「增强 SVG 没有恢复」时只补视图（`story-build view --mode svg`）。
- 成功后**保留门禁给出的完整说明**：未审写原因，建议写处置，蓝图待定及本次实际未验的业务范围分别交代；向人展示，这是说明，不是新的审批点，也不改变成功退出码。

**登记发布记录之后**，后续发布按逐件真实发布/恢复基线核外部有没有被别人改过；已承接的 update 轮只消除同一次外部变化的重复冲突，不产生送审授权。

### 恢复

把需求系统上的正文恢复到最近一次 archive 覆盖它之前的那一版；附件与之后的人工意见留在系统上。按这个顺序：

1. `node <ext>/devops/adapters/scripts/story.js fetch <AR> <mcp-token> --project-root <工程根> --out <本单 inbox/fetch-<时刻>>`：取外部当前内容；
2. `story_flow.py restored --prepare --feature <AR>`：核最近一次覆盖正文前的备份（对接层写正文时记在取材回执里，附件没交完、还没登记归档也算），按「那次覆盖之后的外部正文 / 恢复目标 / 现在的外部正文」三方判——
   现在已是目标只读回；仍是那次覆盖之后的版本就可以写；**都不是，说明之后有人改过，它报冲突、不写**：把差异摆给人，
   人看过仍要恢复时带 `--reply "<原话>"` 再准备（普通恢复请求不等于同意覆盖别人后来的改动）；
3. `node <ext>/devops/adapters/scripts/story.js restore <AR> <mcp-token>`：只照准备写正文并读回；远端在准备之后又变了就一字不写，读回不一致报恢复未确认；
4. `story_flow.py restored --feature <AR>`：读回成立才记下外部正文现在是恢复后的那一版，报告与本地 Story 的差异。

此后正文与附件分属不同版本，下一次 archive 的发布前核逐件核。没有那次覆盖前的备份就不能恢复。
本地文件一个都不动，归档登记与人签照旧。本地单没有远端，没有这一步。

### 更新

`/story update` 承接一切让已有产物不再成立的依据变化，**只有这一个入口**：

| 变化 | 怎么进来 |
|---|---|
| 新材料 | 人放进 `inbox/`，或系统需求经取材取回到收件箱的批次目录，走导入链 |
| 评审回流 | 评审人在系统上改 Story 或留下批注；系统取材把交付回流件、评审回稿与历史附件收进 `inbox/review/<批次>/`；本地评审意见/改稿也放这里 |
| 人的新决定 | 人在对话里说的：按 `phases/design.md`「首次质询后的集中问答与初始反馈」的必要问人条件整理成问题，经 `status --questions-file` 生成问法、`decide --ask --item --reply` 记原话 |
| 有人直接改过的文档 | 六项比较报出来；评审用途区另列已取得/失败/未读 |

- **前置**：这个单走过 /story（有流程契约）；update 只改需求级的材料、蓝图需求条目与 Story，不推进施工
- **取材不写业务文件**：取回的只往本单来源收件箱的批次目录与评审用途区放；原样保存人的改稿，首次改写 Story 前按 `phases/update.md` 输入阶段的三方方法核共同底稿与两边变化，不采纳的原话留在只读 `before/`、处置写进 `update-notes.md`，不能整章按蓝图重生成覆盖人的版本

```
python <ext>/devops/base/skills/story/scripts/core/usage.py --project-root . --feature <编号> --begin --step "story update"   # ⓪ 开始计时
python <ext>/devops/base/skills/story/scripts/core/story_flow.py update --feature <编号> --action status    # ① 续行状态与本需求的 paths
node <ext>/devops/adapters/scripts/story.js fetch <AR> <mcp-token> --project-root "<paths.project_root>" --out "<paths.fetch_batch>"   # ② 取上游（系统需求必做）
python <ext>/devops/base/skills/story/scripts/core/story_flow.py update --feature <编号> --action inputs    # ③ 报输入，材料关卡停一次问补料
python <ext>/devops/base/skills/story/scripts/core/story_flow.py update --feature <编号> --action prepare --result <materials|documents>   # ④ 比较并开这一轮
python <ext>/devops/base/skills/story/scripts/core/story_flow.py update --feature <编号> --action feedback  # 评审人对设计提了意见时：核本轮的设计反馈
python <ext>/devops/base/skills/story/scripts/core/story_flow.py update --feature <编号> --action close     # ⑤ 写好 update-notes.md 后收口
```

- **⓪** 用户要求更新时先跑，再查状态、取材；这一轮的耗时从这一刻算，④ 开轮时记进这一轮。已开着的轮次重跑不换开始时刻。
- **①** 有开着的更新（`open`）时按它的记录续做，本轮已经取过材的不再重复取。
- **②** 只对 AR 开头的系统需求执行，先按「需求系统 Token」取 token；两个路径取自 ① 返回的 `paths`，按当前 shell 加引号。
  这一轮没取过上游，③ 会停下并指回这一步。本地需求跳过 token 与 ②。取材成功与否以这一次调用 stdout 末行的
  `success` 与逐份状态为准：失败就停在这里，报出哪一份读取失败，不拿上一次的回执或「没有变化」代替。
- **③** 收件箱有新件先导入、`round` 登记到本轮，再 ④；④ 见到还没导入的件会拒绝并列出文件。

**④** 按人这次的请求记本轮终点（只取材与澄清、没有已有人读件受影响是 `materials`，其余是 `documents`），
把本扩展拥有的文件开轮时的样子留一份并开这一轮，比较结果（哪些上游来源取得了新版本、交付件哪几份变了、上次以来新导入的版本）交你读原文判断；
都没变也照常开轮，没有业务变化时 update-notes 写明比过什么、为什么不用改，照常收口。
这一轮要撤回用 `--action restore`。每一步做什么、怎么判，完整一份在 [phases/update.md](phases/update.md)。

**人的意见不随撤回退掉**：评审人要改哪、怎么改，逐处在 update-notes 写去向；未获授权或与有效约束冲突的保留原话或写明不采纳理由，
不以「一律采纳」或「全部重新问」代替判断。

### 使用问题反馈

这是使用 Framework 或 Story Extension 的问题反馈。当前环境有反馈 Skill 就按其说明办理，实际接收结果由它返回；未配置则提示并结束。

- **输入**：用户原话（`[问题描述]`）；不需要需求编号、token 预取或 Story 工作区，也不触发 `/story update`（某一需求的业务评审意见仍走 `/story update`）。
- **定位与分流**：按当前工程 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`）检查 `<ext>/devops/adapters/skills/feedback/SKILL.md`：
  - **存在**：读取该 Skill 并按其说明把用户原话交给它办理，如实返回它的实际接收结果或失败信息；
  - **不存在**：直接回复「当前环境未配置问题反馈服务」并结束，不写待提交材料、不编造回执。

## 产物定位

| 产物 | 回答什么 |
|---|---|
| `inbox/` | 上游原件（人放的与系统取材批次），导入后原样留着 |
| `inbox/review/` | 现收件箱的**评审用途区**：系统交付回流件、评审回稿与历史附件，及本地放的评审意见/改稿；由 update 取得并送独审，材料导入不读它 |
| `RR/prd.md`、`SR/design.md`、`AR/design.md` | 当前阅读稿：同类来源各自最新版本按来源拼成（本地补录的开发需求在 `AR/story-src/upstream.md`）；也可以直接写原文 |
| `assets/` | 文档内嵌图（按原件分目录）与界面材料 `assets/ux/` |
| `.backups/local/` | 每个版本的原件字节与阅读稿留存、当前稿覆盖前的备份（外部输入的历史，不改） |
| `AR/story-src/init-analysis.md` | 材料确认与需求分析的支撑、来源初筛（**非交付件**；设计与成文从它的来源初筛起步） |
| `AR/story-src/story-template.md` | 本需求的轻量结构与映射卡（仅 `## 骨架`）：按需登记关键小节载体、可选方案协作视图、上游图承接与蓝图地址映射（作者写，成文登记时随稿记指纹） |
| `AR/story-src/materials.json` | 材料索引：版本关系的唯一登记——每个来源取得过哪些版本、各自的完整摘要与留存位置，当前阅读稿由哪几版合成，图片说明与取舍，还有什么没导入 |
| `AR/story-src/story-flow.json` | init→归档的流程契约：每轮的材料版本、导入与决策（谁、何时、依据） |
| `AR/story-src/updates/<轮次>/` | 一轮 update 的原貌（before/）、说明与收口时的比较正文；评审输入原件与回执也在 before/ |
| `blueprint/` | 组件蓝图（framework `component-design`，与需求同根）：本部件怎么设计，需求条目引登记的材料版本（当前蓝图是 Story 附录的设计来源，准入后是施工的设计来源） |
| `AR/story.md` | 把材料、决定与当前设计组织成可评审的叙述（零新事实；archive 的上传正文）；只读 Story 就能理解全旅程、条件、未知/未决、责任与验收 |
| `blueprint/component-blueprint.review.md` | 设计参考：蓝图的原生评审投影，完整技术契约在这里（原生生成，设计要改回蓝图；系统要求或本单已请求时 archive 按原字节作设计参考附件上传） |

## 需求系统 Token

`story.js` 的每条命令都要 `<mcp-token>`。按顺序取，取到即用：

1. 跑 `node <ext>/devops/adapters/scripts/token.js`——exit 0 时 stdout 即 token；
2. 读 `~/.cac.json` 或 `~/.claude.json`（Windows 在 `%USERPROFILE%\` 下）：先看顶层
   `mcpServers.requirement-mcp.headers.X-MCP-Token`，再看
   `projects.<当前工程路径>.mcpServers.requirement-mcp.headers.X-MCP-Token`；
3. 都没有就向用户要，拿到后写入 `~/.cac.json` 顶层 `mcpServers.requirement-mcp`
   （`type: http`、`url` 为需求系统的 MCP 地址、`headers.X-MCP-Token` 为 token），
   只增改这一项、其余原样保留，写完继续执行原命令。

要 token 时对用户说明：需要需求系统的访问 token 才能拉取需求单，请到需求系统的
token 管理页申请后发给我，配一次以后都不用再配。
