# S2 规则：来源材料导入与取材定界

> 读者：S2 处理材料与定界的主 agent。时机：进入 S2 时读一遍；收件箱已有或新增待导入件时按前三节归类导入，材料确认后按第四节完成定界与来源物化。

收件箱 `doc/features/<AR>/inbox/` 是一切上游材料的唯一入口：需求系统取材结果、人工补充文档、界面设计图与会议记录都从这里进入。原件导入后**留在收件箱**；转换正文进 `RR/prd.md`、`SR/design.md` 等当前阅读稿，每份原件的每个版本登记在材料索引 `AR/story-src/materials.json`（仅 `schema: 1`）中，后续设计、成文与审查按登记版本引用它。**严禁手写 `AR/story-src/state.json` 或 `materials.json`**。

**评审用途区不是材料**：`inbox/review/` 是现收件箱的评审用途区，不是第七种分类。系统取材的交付回流件、评审回稿与历史评审附件写在 `inbox/review/<取材批次>/`；用户放进普通 `inbox/` 但明确说是评审意见或被改 Story 的，由你按内容与说明在导入前**原字节移到 `inbox/review/` 子树并记下原位置**，不覆盖既有文件。材料导入与六类归类**只跳过 `inbox/review/` 子树**，其他路径照常导入。`.docx` 用预览/转换器取正文与批注，读不出批注就如实列未取得。

## 一、材料怎么进来与格式

- **需求系统单据**：取材命令把关联的 RR / SR / AR 正文拉到 `inbox/fetch-<时刻>/`，批次 `.receipt.json` 已标明类别与单号，**无需手写归类**。
- **人工材料**：请用户放入 `inbox/`（可整目录放入）；以 `.` 开头的文件/目录与 `README.md` 不导入，符号链接不跟随。
- **可读性**：文本类（`.md` / `.txt` / `.log` 等）直接读取；`.docx` 必须先跑预览再导入；脚本不支持的格式（如 `.pdf`），你能读懂就转写成 `.md` 放回 `inbox/` 再归类，读不了则请用户提供可读版本。

## 二、归类与导出阅读稿

人工放进来的件**由你按内容主体归类**（六类），不是按文件名猜：

| 类 | 内容判据（回答什么问题） | 谁来消费 | 落点 |
|---|---|---|---|
| `RR` | 要解决的问题、给谁用、业务规则是什么——**用户与业务视角** | 背景、范围、流程、验收、交付 | `RR/prd.md` |
| `SR` | 系统怎么分工、接口/时序/数据/异常怎么定——**系统与端云视角** | 业务方案、流程、异常恢复、附录 | `SR/design.md` |
| `AR` | 本部件侧的需求说明、补充说明、历史结论、部件内约束 | 取材定界与蓝图设计 | 系统取进 `AR/design.md`，人工补进 `AR/story-src/upstream.md` |
| `UX` | 界面长什么样（设计图、视觉稿、交互说明） | 界面交互、蓝图设计对象与页面承接 | 图进 `assets/ux/`，文字并入 `assets/ux/README.md` |
| `IMAGES` | **整份正文已被其他有效材料完整承接、只需抽取其中图片**，或用户明确只作视觉补图 | 各章与原型按图取用，正文不作依据 | 图进 `assets/<主名>.<路径摘要>/`，正文不并入 |
| `MEETING` | **需求澄清会议的讨论记录**（发言人、时间、来回讨论） | 读会（[phases/meeting-read.md](../phases/meeting-read.md)）；仅原始 `.docx` | `AR/story-src/meetings/` |

- **什么时候选 `IMAGES`**：先预览全文并对照已有材料，确信其规则、关系与异常都已被别的有效材料承接，才归 `IMAGES`；一旦存在独有业务规则/约束/差异，必须归 `RR` / `SR` / `AR` / `UX` 保留正文，冲突按矛盾登记与有效人答处理（由你按材料判断，不在导出阶段多问一次）。
- **预览 `.docx`**（只读零落盘，与导入同解析器）：
  `node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs import --preview <docx 路径>`

## 三、落盘、取代与图片登记

1. **分类文件（不传命令行 JSON）**：人工材料写入 `doc/features/<AR>/inbox/.classify.json`（键为相对 `inbox/` 的 `/` 路径，取 `RR|SR|AR|UX|IMAGES|MEETING`；取材批次 `.receipt.json` 已列件不写）；
2. **执行导入**：`node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs import --feature <AR>`。原件留 `inbox/`，定版留 `.backups/local/`，阅读稿写入对应位置（同名异目录各自独立成源；直接手工改写 `RR/prd.md`、`SR/design.md`、`AR/design.md` 后再运行 `import` 也会自动生成新版本）；
3. **新原件取代旧原件或纠类**：先退掉旧原件，再导入新原件或换相对路径重新归类：
   `node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs import --feature <AR> --retire <旧原件相对 inbox 路径>`
4. **每张图必有说明或明确不用理由**（`<图片路径>` 为工程根相对路径，如 `doc/features/<AR>/assets/...`；成文作者仅靠路径和这句说明认图）：
   - 标清这张图是什么页面/流程/状态机：
     `node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs import --feature <AR> --caption-image <工程根相对图片路径> --caption "<这张图是什么>"`
   - 确认不属于本需求（废弃稿/他单页面）：
     `node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs import --feature <AR> --caption-image <工程根相对图片路径> --unused "<原因>"`
     （若恢复使用，执行 `--caption-image <工程根相对图片路径> --used`）

## 四、S2 两段节奏：材料盘点确认 → 取材定界与来源物化

材料不全时不得提前定死范围；S2 严格分两步，以材料确认关卡为界（中断后先跑只读 `story-cli status --feature <AR> --json`）：

1. **S2a 材料盘点与缺口识别（先问清料够不够）**：
   - 依据 `AR/story-src/materials.json` 与待导入 `inbox/` 盘点实有来源，同类多份合并写类别与件数，逐项看清**正文是否真有实质内容**（「文件在」不等于「内容全」）。
   - 将本轮缺口结论写入 `AR/story-src/.material-gaps.json`（`{"missing": [...], "why": "..."}`；不缺料时 `"missing": []`），然后运行 `story-cli next --feature <AR>` 触发材料关卡，在对话中一屏向用户汇报导入清单与缺口，等用户回复并把四字段 JSON（`{"id":"<待答id>","basis":"<当前basis>","choice":"<选项key>","reply":"<用户逐字原话>"}`）写入输入文件后执行 `story-cli decide --feature <AR> --input <json>` 落盘。
2. **S2b 读会、本部件定界与蓝图来源物化（材料确认后执行）**：
   - 有新会议版本先按 [phases/meeting-read.md](../phases/meeting-read.md) 完成纠偏、逐话题定位分项判断与 `AR/story-src/doc-refresh.md`。
   - 对照激活知识中自述「本部件是谁、职责边界、与谁交互」的那一份（按 `applies_when` 查），逐项核对职责边界与交互方；按优先级定本 AR 当前范围：**AR 标题 > 开发需求预填 > 系统设计关联 AR 分工清单 > 没给分工时按部件在本 SR 下全量（标待确认）**。
   - **区分两种重要边界，不得混淆丢弃**：
     - **建设归属 vs 对本端约束**：他方/外部组件负责建设、但对本端输入、校验、状态、时序、展示或失败恢复施加约束的，**必须保留为本端消费来源与设计依据**，不得因“归外部做”就写成无关或丢弃；
     - **已决排除 vs 未决待定**：有明确权威依据或有效人答确认「本期不做 / 本单不纳入」（即使改变原范围或接口）的，记为已决排除边界；尚无裁决的记为未决待定，交设计 gap，既不擅定也不退成普通备选。
   - **区分两类范围要求**：`本次只要 A` 把本期明确不承担的部分记入边界与非目标；`完整设计 A+B 但先做 A` 在蓝图保留 A+B 完整设计，仅在 CU 拆分与施工授权时先做 A（两条都不新增审批）。
   - 系统单与带外部系统来源的需求按已定界范围直接生成条目数组 JSON 并运行：
     `node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs import --feature <AR> --scope <条目.json> --component <组件标识>`
     核验输出 `blueprint/requirement-source-materialization.json` 后进入 S3 原生 `/component-design`（设计原件与需求条目直接回指 `materials.json` 登记的版本留存与有效人答；无须另写 `.positioning.json`）。
