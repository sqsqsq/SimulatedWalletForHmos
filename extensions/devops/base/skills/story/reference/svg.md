# 增强阅读 SVG：正式图的同图阅读形态

> 读者：做增强阅读 SVG 的作者，以及做它验收的独立审查者。触发入口（两条同规）：作者写作时依难追程度与理解收益主动随文制作同 ID SVG，或在全文盲审第 3 行 `enhance_figures` 点名正式图 ID 后在本轮登记前补齐同图 SVG；两种触发一律走同一套同 ID SVG 与独立单图审（能追清的正式图直接保留 Mermaid，不以图型、节点数、没有渲染或“可能拥挤”触发转换）。
> 需改正文、表格、图义或新增正式图时退原 Story 作者回 `AR/story.md` 改正式 Mermaid 并 `project`，再重新全篇复核。正式登记、审查、update 比较与归档一律在 Mermaid 形态做，就绪的 SVG 在登记后自动原位呈现在本地阅读视图。

## 一张图、一个 ID、两种形态

- **唯一图义编辑面**：`AR/story.md` 里的正式 Mermaid 围栏是图义的唯一编辑位置，`AR/story-src/figures/<ID>.mmd` 是 `story-cli project` 与 `view` 自动同步的只读派生镜像（供制作同 ID SVG 与绑定图审哈希，禁止直接手改 `.mmd`）。若当前本地处于 SVG 阅读视图（块内为 `![<ID>](figures/<ID>.svg)`），改图义前先运行 `story-cli view --mode mermaid` 切回正式 Mermaid 形态，直接修改 `AR/story.md` 里的 Mermaid 围栏后再运行 `story-cli project` 同步图源并重做或更新同图 SVG。管理块结构坏了而边界还认得出、备份 `.mmd` 还在时，可用 `story-cli view --mode prepare --id <ID>` 从备份重建这一块。
- **增强阅读 SVG** 是同一张图的另一种形态：`AR/figures/<ID>.svg`，ID 与正式图相同。同样的事实，把布局、分组、角色或层次、
  标注与连线做得更清楚；不追加业务关系，不删条件与异常。与 Mermaid 表达相同事实是本来要求，不是不做的理由；
  要改的是图的意思时回 `AR/story.md` 的正式 Mermaid 围栏与业务依据，同步 `.mmd` 后再按新源重做 SVG。不是每张图都要做，见下一节。
- **原位切换**：图块里一次只放一种形态——Mermaid 围栏，或一行 `![<ID>](figures/<ID>.svg)`。`view --mode svg` 只把验收成立的图换成 SVG，
  其余保持 Mermaid 并说明原因；`view --mode mermaid` 全部换回；`view --mode toggle` 来回切（AR 目录下的 `切换视图.cmd` 双击就是它），
  带 `--id <ID>` 只动这一张。只读命令（`story-cli check`、`story-cli status`）在内存还原正式形态、零写盘；写盘命令动手前自动回到 Mermaid，结束或失败后恢复当前可用的 SVG。图块之外不写指向 `AR/figures/` 的引用，`check` 会逐处点名。

## 触发与职责边界

作者主动增强（沿着正式 `.mmd` 与邻文核对动作、分叉与回流，有同源可读画面时一并对照，确认交叉处会误导且重排成同 ID SVG 可显著改善可辨性）与全篇独立读者在 `enhance_figures` 点名补做，共用同一套同 ID SVG 与公开单图审查流程；两者互不等候、互不替代单图独立复核，也不以额外渲染工具或预览器为制作前置。主会话依据 `AR/story-src/figures/<ID>.mmd` 自做 `AR/figures/<ID>.svg`，或仅派纯单图制图任务（仅给该图 `.mmd` 与难追点，仅收单个 SVG 文本，由主会话落盘）。
图义错、缺图或需新增正式图均回 `AR/story.md` 由原作者在正式 Mermaid 围栏修订并 `project`，再按新正式稿全篇复核；纯 SVG 布局/标注问题只在单图内改图与单图审，不重开全文审查。只要 `AR/figures/<ID>.svg` 已存在，登记与交付前必须通过该版 `single_key` 的独立单图复核。

## 按图的用途组织

| 图在讲什么 | SVG 怎么组织 | 中性示例 | 必须保住（审查也核这些） |
|---|---|---|---|
| 流程与分支 | 主线清楚，复杂分支分区，多责任时用泳道 | 资料申请、补件、批准或退回 | 每个分支的条件与去向，回流接回正确位置；不凭布局多出分支 |
| 时序交互 | 参与方横排、时间纵向，调用与返回一眼分得开 | 预约请求、名额确认、通知结果 | 消息起止方、先后、等待、响应与失败处理；不把不同执行方混成一条线 |
| 状态与动作 | 状态节点 + 带触发条件的迁移箭头，必要时分组 | 申请草稿、待审、通过、撤回 | 初始与终止、合法迁移；动作不画成状态，终态不多出无依据的出口 |
| 对象关系 | 对象卡片 + 命名清楚的关系连线 | 场馆、房间、预约记录 | 名称、方向与源里已有的数量约束；不补造基数或字段 |
| 架构与责任边界 | 按真实边界分区，突出跨区连接 | 前台、审批、通知服务 | 所有权、依赖方向与数据交接；分区好看不能掩盖真实责任 |
| 依赖与开放顺序 | 前置到后继排列，可并行的并排 | 基础能力、业务接入、开放验证 | 依赖与并行关系；不因排版制造先后，不虚构日期 |

按实际图型用，不要求一单遍历六类；不固定坐标、颜色或节点数。**凡跨行、跨阶段的因果连接、条件分支与回退/返回路径，必须绘制方向明确的有向连线（带箭头与触发/结果标签）**，不得只用无向线段或靠读者位置猜测流向。

## 做一张

1. 按 `AR/story-src/figures/<ID>.mmd` 做，根元素是带 `xmlns="http://www.w3.org/2000/svg"` 的 `<svg>`，资源用内嵌或 `AR/` 下的本地文件
   （样式里的 `url(...)`、`@import` 也算），`viewBox` 写四个有限数。手边有能出 SVG 的现成工具可以先生成再整理；没有就按源手写。
   把 `.mmd` 改个后缀不是 SVG，Mermaid 文本也不是增强。
2. **结构检查**：`python <ext>/devops/base/skills/story/scripts/core/docx-svg.py --check-svg AR/figures/<ID>.svg --id <ID>`。
   它只核 XML、根元素、viewBox、文件名与引用（href 与样式里的 `url(...)`、`@import`，递归跟进），不判可读。
3. **派发单图独立复核任务**：`story-cli review --feature <FID> --prepare --reader task --figure <ID> --creator <制作者或会话引用>` 绑定该图 `.mmd`、SVG 树摘要、`textKey` 与 `single_key` 生成单图审查任务（`.render.json` 核验同源的渲染 PNG 存在时才随任务给出）。
4. **独立审查与收件**：交给宿主隔离的独立审查执行体（**制作者 `creator` 与签收 `executor` 必须隔离**），直接写出唯一指派的报告文件并返回四字段短回执 JSON，主会话调用 `story-cli review --feature <FID> --receive --task <task> --completion <json> --receipt <json> --executor <独立执行者标识>` 收件：
   - **能实看该版图面时**（直接查看当前 `AR/figures/<ID>.svg`，或经 `AR/story-src/figures/<ID>.render.json` 绑定同版 `svg_tree_sha256` 的渲染图）：填 `visual_verification: rendered_view` 与实际所看 `viewed_artifact:` 路径；同名但无同源证明的图片不得签作 `rendered_view`。
   - **宿主无法看图时**（如 `read_image` 不支持 `.svg` 且无同源绑定渲染图）：对照 `.mmd` 与邻接正文完整核对 SVG 源码结构、分区排布及业务语义一致性，如实填 `visual_verification: source_only`、`viewed_artifact: none`，写明不可达原因与「视觉收益待证」，可凭此解锁登记并在支持实看的环境补证。
   - **收件失败**：不手改 `state.json` 或替写报告，修好调用后按同任务重收，或 `--new` 另派新轮。
5. **切换与重登**：单图复核通过后即可执行 `story-cli publish --register --feature <FID>`（或本地切换 `story-cli view --mode svg --feature <FID>`）；若只改动 `AR/figures/<ID>.svg` 或其依赖而不改正文，仅重做该图单图审并重新 `publish --register`（保留上一版 `baselines/registered-.../` 底稿目录）。

## 改了之后怎么恢复

`view --mode status` 与 `review --check` 报出每张图的当前状态和最小恢复动作：

| 变了什么 | 恢复 |
|---|---|
| 图源 `.mmd`、SVG 或本地引用资源变了 | 按需修订后重跑 `story-cli review --prepare --figure <ID> --creator <制作者或会话引用>` 派独立单图复核 |
| 已有派单尚未收件或报告未核验通过 | 修好独立报告与回执后重跑 `story-cli review --receive`（必要时 `--new` 另派新轮），作者不代改结论 |
| 别的章节、正文非本图块调整或本地视图切换 | 不影响该图单图审查有效性与正式登记 |

报告结构核得过只说明它对得上这一份 `single_key` 派单，不证明审查真的独立发生——交回时写清每张图的制作者与独立审查执行会话。
