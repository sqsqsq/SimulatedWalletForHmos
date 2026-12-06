# spec 与 plan 阶段的审查闭环

> 读者：跑 spec 或 plan 阶段 harness 的作者。时机：harness 末尾给出 `NEXT:`、审查报告回来之后。

## 闭环

**下一步只看 harness 末尾的 `NEXT:` 行与 summary 的 `next_action`**，不按宿主名分叉：

| `next_action` | 你做什么 |
|---|---|
| `run_verifier_then_receipt`、`rerun_verifier_with_current_request` | 按 summary 的 `NEXT:` 运行原生阶段独核（`harness-runner.ts --execute-verifier --phase <阶段> --feature <Feature id>`），由原生执行器消费当前 `verifier_request` 并落盘完整报告，再按 `NEXT:` 跑 `check-receipt --phase <阶段> --feature <Feature id>`；缺模型或运输能力时保留待核与恢复条件，父作者不代写报告 |
| `run_verifier_for_repair` | 读取当前回执的 `NEXT:`，按其中的请求对当前对象做阶段诊断或复核。出现需本阶段修复的发现时，修齐承担该义务的契约或方案，完整重跑当前阶段 harness，再按新回执对修订对象派审、核验并收口。全程沿用已冻结的 CU 范围。初始化时内联文字用 `--requirement`，需求文件用 `--requirement-file`；阶段内修复保留原范围，禁止回调 `--prepare-run` 或以 `--overwrite` 覆写候选 |
| `fill_receipt_then_sync_closure` | 当前审查证据已可复用，不重派：按 NEXT 跑 `check-receipt` 或 `harness-runner.ts --sync-closure` 收口 |
| `fix_verifier_findings_then_rerun_harness` | 按下面的处置表修本职责必修项，再按 NEXT 重跑 harness，取新请求复验 |
| `phase_closed_wait_user` | 本阶段已闭环；按「现在能不能完成」查当前处置，双正文须先闭环 Spec（含已发布匹配 `facts.md` 的有效物证）再进 Plan，其余授权沿原生请求链继续 |

请求与报告路径均由 summary 与原生 `verifier.report_path` / `verifier.verdict` 给，不自拼 subject、不复用旧轮文件。`check-receipt` 校验并收口，回执与物证由原生生成，父作者不手写 summary 或回执，之后核 `verifier_subject_id` 匹配且 `readiness_signals` 无 `semantic_not_reverified`。格式不合或判据缺失按 `NEXT:` 重投同一 request；备注写 `<阶段>/notes.md`。

阶段原生闭环、本轮工作做完后跑 `python <ext>/devops/base/skills/story/scripts/core/usage.py --project-root . --feature <Feature id> --finalize --phase <阶段>`，返回 ok 才算记进 `doc/usage.json`；只有原生有效闭环才收尾，失败按它报的原因处理后重跑同一条。

**报告回来之后怎么处置，全扩展只有这一张表**：

| 报告结论 | 你做什么 | 闭环方式 |
|---|---|---|
| 有阻断项 | 按阻断项返修，改最早出错的那一处（本阶段产物、验收、契约或上游设计） | 完整 harness → 取新请求再派审 |
| PASS，改动只影响表达（措辞、格式、补说明、补可回查依据） | 改完跑 `harness-runner.ts --revalidate --feature <名>` | summary 记 `completed_with_prior_review` 与 `script_revalidated`；notes 写「按 <对象> 报告的建议修改，未独立重审」 |
| PASS，改动改变业务口径、范围、验收、契约实体 | 改完完整跑 harness | 取新请求再派审 |
| PASS，建议不在本阶段修 | 不改材料 | notes 逐条记建议与去处（下一阶段或评审） |

- 改动属于哪一类由你判断，写进 `<阶段>/notes.md`；门禁核报告里每条 WARN、FAIL 在 notes 里都有指向这份报告的处置记录：同一行写判据编号与报告对象前 8 位（终态块里的 `verifier_subject_id`），旧报告的同号处置不替新报告豁免。
- 审查之后改了知识判断或决策状态，notes 写新依据——只为消掉审查意见而改判断不算处置。
- 门禁反复报同一问题而你判断改不动时，停下向人说明缺什么、需要谁提供，不靠多跑几次过关。
- `/story update` 里的重新闭环与收口按 `phases/update.md`「二、一条线」第 7–9 步。

## 现在能不能完成

summary 的闭环是历史事实，不等于此刻还能完成或发布。说「做完了」「可以交付」之前，查原生的当前处置：

```
node <ext>/devops/base/hooks/shared/framework-access.mjs --project-root . --action disposition --feature <Feature id> --phases <本次负责的阶段，按顺序>
```

| 返回 | 含义与去处 |
|---|---|
| `completion_blocking` 非空 | 本次还不能完成：`repair` 由 `owner` 写的阶段返修，`verify` 补验，`wait` 等原生能力或外部执行；只阻相关的那部分工作 |
| `release_blocking` 非空、`completion_eligible: true` | 可以普通完成，不能说发布通过；交付说明照实披露 |
| `disclosed` | 允许披露的残差，写进交付说明，不改签原质量结论 |

完整 interactive 交付由原生同一完成协调器沿 attended run 的运行身份、范围与完成合同接续；单独及空链 `spec` / `plan` 独立阶段请求只按 `--freeze-scope`、各自独核与 `disposition --phases <按顺序>` 完成本阶段，不为它新建 run、不默认启动 Coding。
