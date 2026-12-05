# S03 同图 SVG 制作与阅读验收

修订 2 · 2026-12-04 · 验收步骤。承接 [R06、T2/T3/T5][spec] 和 [S02][s02]。只验交付和真实行为，产品改动 G0/X0。历史 `9aa1f46c` 已把按收益选择、亲手制作、独立图审接入正常写作。RC1 缺少的是正式同图成品；现有时序与工具予以复用。

## 必读输入

读 [同图合同][svg]、[现行写作阶段][write]、[根因记录][cause] 第二节、[本次独审][review] R1 和 S02 的实际回件。开工核当前运行的作者读了哪一段写作任务或方法、实际执行过哪项制作或图审动作。

## 实物与读法

| 正常入口 | 现场查什么 |
|---|---|
| `story-build.mjs::cmdProject` 自 `AR/story.md` 正式 Mermaid 登记同 ID、同步只读 `AR/story-src/figures/<ID>.mmd`。 | 在该图所在章记录实际 ID 和围栏，核作者实际读的同版图源与 `AR/figures/<ID>.svg`。只有投影文件时登记已完成到图源。 |
| `figure-view.mjs::readingWork` 的 `figures` 是正式图，`items` 只跟踪已有 SVG 或图审工作目录； `complete` 表示现有资产已收尾。 | 已开始任务的下一动作由既有 status 指明。空待办记录资产状态，所读关系及阅读增益另由独立读者据实物判。 |
| `reviewRequest → readingRequest` 绑定同版源、SVG 和本地依赖，`reviewCheck → readingState` 查回件及新鲜度。 | 核实际隔离任务读入的 `.mmd` 原文、读者打开的 SVG 与依赖、独立身份、原样回件及磁盘 `<ID>.reading/report.json`；跟 Story 读者的实读位置和受影响关系对照。图后续变化按原合同重审。 |
| `switchView` 切已验收的图；`canonicalStoryBytes` 服务正式形态消费。 | 实际切入 SVG 阅读并切回 Mermaid，核关键条件、责任边界与回退方向。只读检查不改盘，登记、归档及下游摘要使用原正式形态。 |

## 验证与完成条件

- 运行 `python test/scripts/verify.py affected test/tests/test_figure_view.py test/tests/test_story_build.py test/tests/test_review_closure.py`。经 `project → view --mode review-request --id <ID> → view --mode review-check --id <ID> → view --mode svg → view --mode mermaid` 核同图路径，变更图源或递归依赖后旧回件过期。分别在两种视图态跑 `story-build basis/check` 和 `story_flow.py status`，核零写盘和正式摘要。测试替身只签结构与协议。
- 正式窗口按 T5 保留正常成文中作者自主制作的正例。证据包括制作动作、同 ID XML 实物、实际独立图审回件、读者打开的图和可判的排布收益。基础 Mermaid 已清楚时照常合格。源错应修源，增强错线应退同图。S02 的真实 `fail` 可验证返修路径，另记正常成文自主产出；缺实物或匹配回件时增强验收未达。验收期间使用合法业务任务与已有工作流，维持证明自主产出的条件。
- 依 [批次方案](00-批次方案.md) 汇总组合证据。此步复用生产、回件与读取入口，执行者选择隔离验证取证方法；产品新增和退出均为 0。

[spec]: ../../../../spec/2.0.9/02-面向评审与施工的需求交付/2026-12-04-面向评审与施工的需求交付.md
[s02]: S02-十章写作与当前成稿独审.md
[cause]: ../../../../spec/2.0.9/02-面向评审与施工的需求交付/调查/2026-12-04-三项反复失效的根因与方案取舍.md
[svg]: ../../../../../extensions/devops/base/skills/story/reference/svg.md
[write]: ../../../../../extensions/devops/base/skills/story/phases/story-write.md
[review]: ../评审意见/2026-12-04-成品与维护范围独立审查.md
