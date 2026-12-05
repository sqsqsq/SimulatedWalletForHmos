# S03 按独立读者的发现制作与复核

修订 8 · 2026-12-05 · 维护设计者。承接 [Spec R04–R06][spec]、[S02][s02]与[本批方案](00-批次方案.md)。先核[同图合同][svg]和 `phases/design.md` 的审查、登记及交付顺序。

## 首审回件决定下一步

| 当版回件 | 主会话办理 |
|---|---|
| `pass/warn` 且 `enhance_figures: none` | 直接登记。本轮无制作任务。 |
| `pass/warn` 且已点名正式图 ID | 只完成点名图的同 ID SVG 与独立单图审。图审就绪后原位呈现并登记，复用同一份全文回件。 |
| 正文或图义有误，或原有文字、表格需要新增关系图 | 原 Story 作者统一改正文、表格和正式 Mermaid，新增图先 `project` 登记图 ID。按 [S02][s02] 全文复核，以新回件的 ID 办理增强。 |

`AR/story.md` 的文字、表格与图义由原 Story 作者编辑。点名图已定准时，主会话按该图的 `AR/story-src/figures/<ID>.mmd` 和读者指出的难追关系制作 `AR/figures/<ID>.svg`，或派纯单图制图任务，仅给该图源与难追点，仅收单个 SVG 文本，由主会话落盘。发现图义需修改时回原作者，先切回 Mermaid 视图再改正式稿和投影。保持必要的 UX 原型、原验收及附录权威源。

## 单图审、就绪与签收

沿 `figure-check.py`、`view --mode review-request/review-check` 逐图办理，复用 `figure-reading.mjs` 对同图源、SVG 和递归本地资源的绑定，图审核语义保真和阅读增益。在 `reference/svg.md` 要求跨行、跨阶段的因果、条件分支和回退有方向明确的连线。制作者与签收它的图审执行体必须隔离。派发前由主会话核宿主实际身份，报告 `executor` 填宿主返回的执行或会话引用；沿同一请求记录制作者引用，`figure-reading.mjs` 拒绝制作者与 `executor` 相同的回件。实际调用与不同执行体由宿主证据确认。源码独审可签源码结论，布局观感以实际打开图面为据。

只读门从当前已接收、可复用的 Story 报告取 `enhance_figures`，逐 ID 用现有单图状态检查就绪。已有有效同版图审直接复用；没有 SVG、请求、有效报告或任一图非 `ready`，返回 ID、原因和恢复动作。现有 `readingWork.items` 只含已开工的图，空集合不能代替点名集合；`view --mode review-check --id` 的单图路径可点出尚未开工的缺口。无独立图审执行体时按现有路径披露、保留已做的图与请求，点名项留待验，保持 Mermaid 可读，不用全文未审或作者自核放行。全部就绪后执行 `view --mode svg` 原位呈现。检查就绪依据请求/回件状态，切回 Mermaid 供登记或 S06 绑定正式字节不重开图审。

在共享的 `reviewResult` 当前有效 `pass/warn` 出口核点名项，就绪前返回 `figure_pending` 并带原报告结论、ID、状态；`story-build review --action check`、`story_flow.py story`、`delivery.mjs::deliveryProblems` 和 update 的状态/收口沿现有审查结果通路消费。状态与收口按单图恢复动作指路；就绪后沿已登记摘要及当前审查键判断能否直接接续。将成功接收的全文回件与登记资格分开，`prepareReview` 仍按同对象复用正式回件。图资产、图审或视图改变只重核涉及的单图，报告头、派审任务和正文审查状态不随单图进度改写。

`readingWork` 继续提供本地已开工资产的状态与恢复提示。将 `deliveryNextSteps` 与 `flow/routing.py::next_step` 的「所有已开工图先做完」转成阅读提示，由本报告点名集合决定当前登记、交付和接续；未点名的旧图走原有就绪视图和 Mermaid 回退。登记保持原有正式字节口径，恢复先前启用且仍可用的 SVG，并原位启用本轮点名的就绪图。

## 替换与验收

- `phases/design.md` 第五节、`phases/update.md` 的同入口引用、`flow/routing.py` 的 `STORY_STAGE_ORDER` 与 `story_stage_step`、`reference/svg.md` 开头与制作前指令统一改为先审、点名后制作。S02 同步 `writing-plan.mjs`、其他作者入口和旧夹具的预选指令。无点名即不派制作，退出独立视觉作者编辑正文和纯 SVG 改动后再送全文的流程。
- 用现有 `test_figure_view.py`、`test_story_build.py`、`test_review_closure.py`、`test_verifier_report_protocol.py`、`test_story_update.py` 的入口及受影响夹具联验。覆盖可签且 `none` 直接登记，点名但从未开工时登记阻断，同人图审拒收，缺独立图审显式待验，图审就绪后同全文回件登记；错线、旧资源、当版纯 SVG 重做只重开单图审。正文／图义修改或新增正式图则按 S02 全文复核。复测原位切换、正式字节、读取无写盘、归档和 S06 绑定。

预算 G32/X30，沿已批本步估算。投入现有报告出口的就绪检查、单图身份及入口说明，退预选和重复派审。沿用同图绑定、图审与视图，无新增状态文件。按 [批次方案](00-批次方案.md) 做组合验证。

[spec]: ../../../../spec/2.0.9/02-面向评审与施工的需求交付/2026-12-04-面向评审与施工的需求交付.md
[s02]: S02-十章写作与当前成稿独审.md
[svg]: ../../../../../extensions/devops/base/skills/story/reference/svg.md
