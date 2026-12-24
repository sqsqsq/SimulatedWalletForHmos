# 本地材料与收件箱导入

本页维护本地材料读取与已有单收件箱（`<单目录>/inbox/`）独立导入的唯一规则。命令均从**实际工程根**运行：`<ext>` 取签发的扩展安装根或 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`），`<单目录>` 取 `paths.features_dir/<原单>`（缺省 `doc/features/<原单>`）。

## 1. 取件边界与目录约定

- 递归读取本次获准目录，保留相对路径、原件与同名版本；不同子目录允许存在同名文件，按相对路径区分、互不覆盖。
- 以 `.` 开头的文件/目录、临时锁文件（`~$*`）与各层 `README.md` 不进入普通业务材料。顶层 `inbox/review/` 的排除规则**仅适用于已登记的 `<单目录>/inbox/` 收件箱**；显式指定的普通本地目录会递归读取其中的全部非隐藏子目录（包括名为 `review/` 的资料目录）。在收件箱中，若用户把评审回稿或批注混放入普通子目录，不得替它填写业务类别，也不可在未获分开处理授权时擅自移动，须指明卡在哪份原件并保留原字节。
- 只取件（`/story init`）到本批回执为止，不建 `.classify.json`、不写阅读稿。独立导入不自动启动需求开发，也不把目录里的全部文件当作自动采纳。
- 用回件中的 `original_path` 找原文，用 `readable_path` 打开可读稿，按实际引用读同版图片与邻文；未读到的文件、图或表格说明影响。原件留存在收件箱不删除，历史版本留存在 `.backups/local/`，仅同一来源的同版字节才能复用，不同目录同名件、矛盾上游版本与会议更正不得按时间自动替换。

## 2. 预览原件与识别来源

1. 先核 `<单目录>/inbox/` 下的文件。人工 `.docx` 先在工程根预览内容，文本文件直接读原文，独立图片按实际用途核对：

```text
node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" import --feature <原单> --preview "<单目录>/inbox/说明/材料.docx" --json
```

2. 先查条目所属目录、相对路径、单号、实际字节摘要与有效 `.receipt.json` 是否一起匹配：
   - 全部匹配有效 `.receipt.json` 的系统来源自动认领其真实单号与角色，手填分类不得覆盖系统身份；若文件已被修改导致字节或单号与回执不符，保留两版并交责任人辨认，不按旧系统身份或手填分类直接采纳。
   - 未命中回执的人工材料按**实际正文内容**判断类别，严禁按目录名或示例文件名猜类。缺分类时命令返回待预览的具体文件、可用类别与登记位置，且不改动原件与索引。

## 3. 人工材料分类依据

| 原件主要回答什么 | 登记值与接收处 | 改变分类的条件 |
|---|---|---|
| 用户要解决的问题、关键场景和要求 | `RR`，`RR/prd.md` | 接口分工和时序为主时走 `SR` |
| 多方怎么交接、谁给权威结果 | `SR`，`SR/design.md` | 只约束本部件的补充说明走 `AR` |
| 本部件侧的要求、业务边界和历史决定 | `AR`，人工件进 `AR/story-src/upstream.md` | 需求系统正文仍在 `AR/design.md`，不得用人工件覆盖 |
| 页面、原型、控件、动作和反馈 | `UX`，页面说明与图片进入 `assets/ux/` 的实际阅读位置 | 独立图片归 `UX`。若图文还有唯一业务限制，必须保留该限制的正文去向 |
| 仅抽图且可说明正文由哪份定稿承接或明确不采用 | `IMAGES`，按实际转换结果核提取的图片 | 给含图 Word；按正文承担者判定，无须为用户已放入的文件另问能否解析。先核全文，仍有独立规则或例外须保留正文去向，禁止把过期旧正文并入正式要求；无图不能当作抽图成功 |
| 带发言与来回讨论的会议 | `MEETING`，按原始 Word 版本留原文和行号 | 在[读会页](../phases/meeting-read.md)处理纠偏与权威，普通受管会议不要求先建导入记录 |

## 4. 本轮盘点问答、明确确认导入与撤出旧件

按单开发收到原生 `waiting(source_selection_required)` 或独立更新需要确认本轮材料时，使用同一套 `import` 命令（受管开发优先传原请求的 `--request-file`，脚本直接读取原请求起始引用；无开发请求的独立更新由主会话显式传本次更新委托的 `--session-ref`，取最后一个 `#` 后为消息 ID，绝不借用历史开发旧引用）：

1. **当轮盘点与交接（只盘点，不签确认）**：

```text
node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" import --feature <原单> [--request-file "<原请求>"] [--session-ref "<起始引用>"] --data '{"operation":"inventory"}' --json
```

   独立更新在 `--data` 中加 `"mode":"update"`。AR 系统单仅在尚无同轮已核批次回执时由脚本内部单次取件并复用回执（绝不二次拉取）；非 AR 本地单严格只读、零联网且不创建空 `inbox/` 或额外状态文件。回件 `confirmation_handoff` 直接返回 `user_prompt`（含盘点结论、两项编号选项与推荐行）、`options`、`recommend`、`inbox_rel`、`receipt_path` 与仅带定位、不含 `decision` 的 `next_import_args`。

2. **向用户展示一次三段式问答并停等回复**（宿主有确认组件优先用组件，无组件原样展示 `user_prompt`，不暴露内部命令、路径或判据名）。当发起原话仅提单号、名称与开发动作、尚未限定材料范围时，展示问答并结束当前回合等待用户回复即完成本步；用户答 `1`/`2`、选项文字或含义清楚的自然语言同等有效，未答先停等，答稍后保留现场。

3. **按明确 `decision` 执行导入**：
   - 用户选 1 / 答“已放入”：先预览新增人工件，将新增键写入 `<单目录>/inbox/.classify.json`（相对 `inbox/` 的完整 POSIX 路径，不含 `inbox/` 前缀，保留其他有效选择）：

```json
{
  "说明/原始诉求.md": "RR",
  "接口/交互时序.md": "SR"
}
```

     然后沿 `next_import_args` 附加 `decision` 执行导入（导入时重扫本轮实际文件，允许空箱盘点后新增；确实未见新件时报告实际 `<inbox_rel>/` 与缺口）：

```text
node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" import --feature <原单> [--request-file "<原请求>"] [--session-ref "<起始引用>"] [--receipt "<回执路径>"] --data '{"decision":{"basis":"reply","choice":"added","quote":"<用户原话>"}}' --json
```

   - 用户选 2 / 答“现有材料就是全部 / 不补”：沿同一 `next_import_args` 传 `{"decision":{"basis":"reply","choice":"no_supplement","quote":"<用户原话>"}}`（不再等新件，问前已有待处理件仍须处理，有效直放原稿与系统件自动保留）。
   - 发起原话**本身已明确限定材料范围**（免补问直通）：
     - 限定现有全部材料：传 `{"decision":{"basis":"origin","choice":"use_current","quote":"<限定范围的原话子句>"}}`（仅引用限定范围的子句，严禁把发起开发的整句或仅提单号的原话填入 `quote`）。
     - 限定部分子集或用途分流：传 `{"decision":{"basis":"origin","choice":"subset","quote":"<限定子集的原话>"}}` 并同时在 `--data` 中提供对应的非空选件/覆盖/排除项（同名冲突只问歧义，用 `direct:`/`local:`/`system:` 明确来源键）。
   - 需要非默认用途、明确排除或图片处置差异时，与 `decision` 合并在同一 `--data` 对象中（例如 `{"decision":{"basis":"reply","choice":"subset","quote":"<原话>"},"overrides":[{"path":"参考.md","usage":"publication_only"}],"excluded":["旧稿.md"]}`）。
   - **仅整理收件箱**（非当轮开发/更新确认）：不传 `--session-ref` 与 `decision`，运行 `import --feature <原单> --json`；未传有效 `decision` 绝不形成或刷新 `notes.source_selection`。

明确以新件替代收件箱中的旧原件后，才执行撤出命令将其移至 `.backups/local/inbox/` 并移除该键（保留历史版本与其他分类，不自动变更正式采用结论）；`--scope` 仅用于将已导入登记项物化为正式范围条目或来源信封，不能用于确认选材，且 `--preview` / `--data`（含 `inventory`） / `--retire` / `--meeting-corrections` / `--scope` 彼此互斥，禁止组合传入：

```text
node "<ext>/devops/base/skills/story/scripts/core/story-cli.mjs" import --feature <原单> --retire "<相对inbox的POSIX键>" --json
```

按返回的 `inventory_path`、`imported`、`reused`、`drafts`、`held`、`meetings`、`direct` 逐项核对：
- 从工程根打开 `inventory_path`，从 `<单目录>` 打开对应阅读稿与原件，对照标题与正文确认各来自哪份原件；路径名作节标题，同类多份按路径排序拼接。
- 已被人工直接修改的阅读稿进入 `held` 并保留原件，不覆盖人工改动。
- 返回 `ok` 仅说明导入完成，不代表业务已采纳；未分类、映射路径不存在、误改已登记类别、不可读或冲突时保持现场不变，只退问题材料，按回件路径与原因纠正后重跑以补齐已获准的缺项。
