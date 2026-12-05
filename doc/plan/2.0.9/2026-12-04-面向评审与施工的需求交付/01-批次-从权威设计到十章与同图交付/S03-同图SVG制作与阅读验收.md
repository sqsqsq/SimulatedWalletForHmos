# S03 同图 SVG 制作与阅读验收

修订 3 · 2026-12-05 · 强化交接档。承接 [R06、T2/T3/T5][spec] 和 [S02][s02]。历史 `9aa1f46c` 已把同图制作和独立源码图审接入正常写作。RC1 正式候选交回未见 SVG，且现行派审只给图源。依据[第三次评审 R5 与用户裁定][r3]，本步把制图选型与实际图面验收接到各自能取得的输入。

## 必读输入

读 [同图合同][svg]、[现行写作阶段][write]、[根因记录][cause] 第二节、[本次独审][review] R1 和 S02 的实际回件。开工核当前运行的作者读了哪一段写作任务或方法、实际执行过哪项制作或图审动作。

## 作者选型与制图

在 [写作阶段][write] 现有逐图选型段，让作者在每张正式 Mermaid 有可核图义后，按责任分区、跨边界交接、时序与回退关系决定是否制作同 ID SVG。把结构上能改善的关系交给作者实际制图，例如用分区显出责任、用泳道交代交接、让回线与主线程容易区分。作者直接走现有 `view --mode prepare/review-request/review-check/svg`，按当前图源制作实物并取得独立源码图审。基础图已足够时允许保留基础形态，使用既有写作和回看入口完成选择。读者指出关键关系确有图面难读时也可走 S02 原作者返修；选型和制图由作者承担，正常路径无须等到图面复核发生才可以制作。

在 [同图合同][svg] 就地写清证据。源码任务据 Mermaid、SVG 及依赖核语义结构、标签条件、线向及保真；图面阅读增益只有实际看了基础图和增强图的人或有看图能力的读者可确认。真实窗口用现有工具打开两份图面，按同一关系说明能否识别条件、责任边界与接续或回退方向，保留打开证据和判定出处。该窗口未取得图面或未能读取时，在交回中写「图面未核」，增强正例未签。复用现有产物和验收记录，不增加渲染依赖、图面状态或选型表。

## 实物与读法

| 正常入口 | 现场查什么 |
|---|---|
| `story-build.mjs::cmdProject` 自 `AR/story.md` 正式 Mermaid 登记同 ID、同步只读 `AR/story-src/figures/<ID>.mmd`。 | 在该图所在章记录实际 ID 和围栏，核作者实际读的同版图源与 `AR/figures/<ID>.svg`。只有投影文件时登记已完成到图源。 |
| `figure-view.mjs::readingWork` 的 `figures` 是正式图，`items` 只跟踪已有 SVG 或图审工作目录； `complete` 表示现有资产已收尾。 | 已开始任务的下一动作由既有 status 指明。空待办记录资产状态，活动图的语义结构由源码读者判，阅读增益按上文图面判法取得。 |
| `reviewRequest → readingRequest` 绑定同版源、SVG 和本地依赖，`reviewCheck → readingState` 查回件及新鲜度。 | 核实际隔离任务读入的 `.mmd`、SVG 源文与依赖，独立身份、原样回件及磁盘 `<ID>.reading/report.json`；图面实读在正式窗口另取证。图后续变化按原合同重审。 |
| `switchView` 切已验收的图；`canonicalStoryBytes` 服务正式形态消费。 | 实际切入 SVG 阅读并切回 Mermaid，核关键条件、责任边界与回退方向。只读检查不改盘，登记、归档及下游摘要使用原正式形态。 |

## 验证与完成条件

- 运行 `python test/scripts/verify.py affected test/tests/test_figure_view.py test/tests/test_story_build.py test/tests/test_review_closure.py`。经 `project → view --mode review-request --id <ID> → view --mode review-check --id <ID> → view --mode svg → view --mode mermaid` 核同图路径，变更图源或递归依赖后旧回件过期。分别在两种视图态跑 `story-build basis/check` 和 `story_flow.py status`，核零写盘和正式摘要。同一关系分别给清楚的基础图、保真的增强和错接回边的增强；独立源码读者退错线、核语义保真。测试替身只签结构与协议。
- 正式窗口按 T5 保留正常成文中作者自主制作的正例。证据包括制作动作、同 ID XML 实物、实际独立源码图审回件、两种视图的图面原件、视觉读取者与可定位的阅读收益。基础 Mermaid 已清楚时照常合格。源错应修源，增强错线应退同图。S02 的真实 `fail` 可验证返修路径，另记正常成文自主产出；缺实物或匹配回件时增强验收未达。验收期间使用合法业务任务与已有工作流，维持证明自主产出的条件。
- 依 [批次方案](00-批次方案.md) 汇总组合证据。G10/X8。新增估在现有逐图制作指令与实际图面判法，退出同处含混的读图表述及等义指引。只调整 `story-write.md` 的逐图制图段与 `reference/svg.md` 的图面判法，复用生产、回件及读取入口。

[spec]: ../../../../spec/2.0.9/02-面向评审与施工的需求交付/2026-12-04-面向评审与施工的需求交付.md
[s02]: S02-十章写作与当前成稿独审.md
[cause]: ../../../../spec/2.0.9/02-面向评审与施工的需求交付/调查/2026-12-04-三项反复失效的根因与方案取舍.md
[svg]: ../../../../../extensions/devops/base/skills/story/reference/svg.md
[write]: ../../../../../extensions/devops/base/skills/story/phases/story-write.md
[review]: ../评审意见/2026-12-04-成品与维护范围独立审查.md
[r3]: ../评审意见/2026-12-04-235500-第二需求Spec与Plan-评审.md#用户裁定与处置2026-12-05
