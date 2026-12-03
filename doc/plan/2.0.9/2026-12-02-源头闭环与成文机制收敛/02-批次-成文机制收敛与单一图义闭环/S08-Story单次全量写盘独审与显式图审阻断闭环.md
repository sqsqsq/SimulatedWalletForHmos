# S08 Story单次全量写盘独审与显式图审阻断闭环

修订 2 · 2026-12-02 · 强化交接档 · 所属批次：`02-批次-成文机制收敛与单一图义闭环`（含 02 批末组合验证）。对应规格 `R04`、`R05`（锚点 `A2`、`A5`；标准 `B3@12`、`B8@12`、`G3@21`）。

## 1. 必读输入

- [2.0.9 整版规格 §4.2 `R04`/`R05`](../../../../spec/2.0.9/2026-12-02-源头闭环与成文机制收敛.md) 与 [四维纠偏 D4-3/D4-4](../../../../spec/2.0.9/参考/2026-12-02-全草稿四维反审视与纠偏定案.md)
- 源码现状：`extensions/devops/base/skills/story/scripts/core/story/independent-review.mjs`（`L35–50`、`L135–155`、`L265–285`、`L345–365`）、`extensions/devops/base/hooks/shared/reader-review-task.mjs`（`L275–285`、`L350–449`）、`extensions/devops/base/rules/story-reader-rules.yaml`（`L40–78`）、`extensions/devops/base/skills/story/phases/design.md`（`L130–165`）

## 2. 已定决定（含强化交接关键句与合法分流对）

1. **退出无头半截首答拆写仪式，保住直接写盘与哈希防伪底线**：
   - 从 `story/independent-review.mjs` 删除 `isFirstAnswerDraft` 及“先写无头 `## 第一章首答` 半截文件再 `edit` 补报告头”相关的中间半截态分支，同步清理 `phases/design.md:143` 与 `reader-review-task.mjs` 中的拆写操作说明；
   - **完整保留 5 项核心安全机制**：① 隔离子代理直接将完整报告写入分配路径并返回同一全文；② `headOf()` 实质内容非空校验（拦裸 `OK`/空壳）；③ `report_sha256` 与 `material_key` 字节绑定；④ 子代理调用结束态接收；⑤ 首次审查仍须先限行只读 `AR/story.md` 第 1 章形成原始理解，在完整报告中写出非空的 `## 第一章首答` 章节后再读全文完成其余审查。
2. **`reader-review-task.mjs` 逐张显式列出正文正式图 ID**：
   - 修改 `reader-review-task.mjs:279–283`：当 `AR/story.md` 存在正式图块（`<!-- story-figure:<ID>:begin/end -->`）时，无论当前是否有已开始的 SVG 增强工作，均逐张列出 `<ID>`、所在章节标题及当前状态（如 `仅 Mermaid，未做同图增强 SVG` 或 `已有 AR/figures/<ID>.svg — <state>`），要求独立读者逐张判断可读性。
3. **精准拆分 `rules/story-reader-rules.yaml` 阻断与豁免边界（防误伤 `B2@9` 死循环；S21 校准：按读者能否还原责任与去向判，不按参与方个数机械判，交付修订由 [S27](S27-直写续写图义保全与独审回件修复.md) 计量一次）**：
   - **关键规则定句（写入 `story-reader-rules.yaml`，不改语义）**：
     > - **表达与载体阻断项（`MAJOR`，结论须判 `fail`）**：① 涉及多方/异步交接、跨端时序或多状态迁移、读者仅凭文字难以一眼还原责任与去向的规则只堆砌长段落文字而不给图或决策表（按实际关系与阅读负担判，不按参与方个数机械判）；② 图前把图中主流程整段讲完，或图后逐箭头机械复述图中已有连线；③ 涉及多角色交接、异步通知/对账或双计时边界的复杂正式图，仅靠基础 Mermaid 仍让读者难以一眼分清责任边界或回退去向，却未按 `reference/svg.md` 制作同 ID 增强 SVG（原图已清楚的保留 Mermaid）。
     > - **合法重现豁免（不判阻断、不报冗余）**：第 10 章附录机器投影与正文业务摘要并存，以及验收章、异常章等跨章为独立回答另一决策问题而对关键前提条件、状态名或数值所做的必要重现（`B2@9`），均属合法自足表达，不得判为重复缺陷。
4. **合法输入分流对**：
   - **输入 A（应判 `fail` 阻断）**：第 5 章时序图前用 200 字长段把“用户点击→钱包请求→卡云受理→返回成功”从头讲了一遍，或车钥匙跨车主/云端/车辆/离线设备双计时撤销图仅画了一张拥挤的基础 Mermaid 未做增强 SVG → 独立读者按 `MAJOR` 判 `fail` 指回具体图 ID 与段落。
   - **输入 B（合法重现，应判 `pass`；S21 按原 PRD 校订维护样例金额）**：第 4 章业务方案写“自动充值单笔按签约所选面额（20/50/100 元）发起、单日累计上限 200 元”，第 7 章异常与恢复写“达到日累计 200 元上限后当日不再触发自动充值”，第 8 章验收条重现“当日已累计自动充值满 200 元时再次触发低余额不再发起扣款”，第 10 章附录投影列出了配置项与统计点表，复杂交接图已配通过图审的同 ID SVG、简单两态图保留 Mermaid → 独立读者一次全量写盘判 `pass`。

## 3. 实现设计落点

混合落点：独立审查接收脚本（`scripts_mjs`）、读者任务装配（`hooks_mjs`）、读者审查规则（`data`）与设计阶段说明（`prompts_md`）。

## 4. 文件动作

- `extensions/devops/base/skills/story/scripts/core/story/independent-review.mjs`：移除 `isFirstAnswerDraft` 及半截草稿放行/提示分支，保留完整报告头、`## 第一章首答` 章节存在性、`headOf()` 与 `report_sha256` 校验。
- `extensions/devops/base/hooks/shared/reader-review-task.mjs`：显式枚举正文全部正式图 ID、所在章节与增强状态；将报告写盘指令改为单次全量 `write`。
- `extensions/devops/base/rules/story-reader-rules.yaml`：将上述三项表达与复杂图漏做 SVG 缺陷从 `MINOR` 拆出升为 `MAJOR`，并写入合法重现明文豁免条款。
- `extensions/devops/base/skills/story/phases/design.md`（`L135–160`）：删除临时半截首答说明，对齐单次全量写盘流程。
- `test/tests/{test_verifier_report_protocol.py,test_story_update.py}`：删除旧半截首答拆写专用断言，保留并验证单次全量写盘、首章首答非空、父篡改拒收、截断拒收、显式图 ID 列表及 02 批端到端组合测试。

## 5. 保持与退出

- **保持**：保留隔离子代理直接写盘、`headOf()`、`report_sha256`、`## 第一章首答`、宿主无子代理时 `--reader unavailable` 诚实未审披露（`F1@6`）以及 `B2@9` 必要重现保护。
- **退出**：完整退出 `isFirstAnswerDraft` 4 步无头半截文件拆写仪式及伴生文案。

## 6. 完成条件

1. 全仓搜索 `isFirstAnswerDraft` 为 0 命中；
2. 零 SVG 时 `reader-review-task` 生成的任务中明确列出每张正式图的 `fig-...` ID 与所在章节；
3. 02 批组合验证（S05 映射卡 + S06 直接成文 + S07 单一图编辑面与 SVG 零写盘 + S08 单次写盘独审）及 `check_failure_modes.py` 全绿。

## 7. 验证入口

```powershell
python -m pytest test/tests/test_verifier_report_protocol.py test/tests/test_writing_plan.py test/tests/test_story_build.py test/tests/test_story_inputs.py test/tests/test_figure_view.py test/tests/test_writing_flow.py test/tests/test_story_update.py test/tests/test_mechanism_budget.py -o cache_dir=output/scratch/2.0.9-batch02/.pytest_cache
python test/scripts/check_failure_modes.py
python test/scripts/budget_report.py --base 2.0.8 --to HEAD --out output/evidence/2.0.9-batch02/budget-report.md
```

## 8. 预期结果

- 02 批全部单测、组合验证与 62 条失效形态检查全绿，`budget_report.py` 兑现 02 批约 `450` 有效行净减；
- 本步预计预算：`G42 / X62`；**完成后停下交设计者独立评审 02 批**。
