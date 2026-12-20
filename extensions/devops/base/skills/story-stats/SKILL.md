---
name: story-stats
description: 本仓 Framework + Extension 使用情况统计（/story stats）：脚本从 doc/usage.json 与 Git 取出逐需求事实，你按模板把它写成报告
---

# story-stats — 使用情况统计

用户输入 `/story stats`。这是维护能力，不是需求阶段：不需要需求编号或系统 token，不新增需求或步骤，也不改业务产物。

## 步骤

1. **取事实**：`<ext>` 取工程 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`），在工程根跑 `python <ext>/devops/base/skills/story-stats/scripts/stats.py collect --project-root .`。
   - `ok: true`：`facts` 是这次的事实文件，`report` 是报告要写到的位置，`template` 是报告模板。
   - `ok: false`：把 `error` 原话转告用户（坏记录、旧合同记录、不是 Git 仓、写不进去等），不出报告。
2. **写报告**。读本次 `facts` 和 `template`，按模板写到 `report`。先看各步骤的 completed 和 timed，再解释 spent_total。只报有据的累计和计时覆盖，按模板区分无记录、未知与明确零秒。按 gaps 和 evidence_gaps 披露缺证。混合提交不可跨需求相加，项目合计只用去重后的 summary。
3. **交回**。告知报告路径、主要发现及哪些结论仍缺证据。临时文件和报告只放本次工程外的统计目录。

统计只读本次账本和 Git。某步没有行只能说本次无可见记录。独立更新在关闭时结算，受管运行与直接请求由主会话在交付或提交前经 `usage --finalize` 结算，历史步骤（如 `spec`、`plan`）与新增的 `design` 均可读。是否适用、做过、获得写权或漏记，都不能从缺行倒推。用户要求追因时，另按授权核同一操作的完成事实、写权与结算回件，不用统计命令补记。
