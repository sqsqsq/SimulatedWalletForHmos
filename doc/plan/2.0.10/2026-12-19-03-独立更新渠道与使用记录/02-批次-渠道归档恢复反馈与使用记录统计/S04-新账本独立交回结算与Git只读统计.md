# S04 新账本独立交回结算与 Git 只读统计

> **历史方案，仅供追证。** 原执行权限已结束。请从[全量重写实施方案](../../2026-12-19-DevOps全量重写/00-实施方案.md)开始。下文的继续、停点和命令只适用于原版本现场。

> 实施范围和实际评审点见[版本安排](../../../../spec/2.0.10/00-版本范围.md#连续实施与评审边界)。真实 CLI、正式实装与发布另行授权。
> 所属批次：[02-批次-渠道归档恢复反馈与使用记录统计](00-批次方案.md) · 对应规格锚点：`R3-A6`, `R3-A7`

**S04 的接收场景。** 只记可证活动并从 Git 复算。对应[功能清单 F25、F53、F74、F76](../../00-全量功能核查与重写实施方案.md#如何认定全量)。本步在 `d91e48736、904a6329f、6e409068b` 已有相应实现或复评证据，仅重验实际变化。后继关系见[批次方案](00-批次方案.md)。

### 接手后从哪里开始

先在第一轮完成时保留实际使用版本和主体，再让账本写入因真实坏件失败。第二轮更换版本和执行者，正常完成。补记第一轮只增加有据轮次和耗时，最后实质活动仍是第二轮。再重收一次，不新增。身份不能确证时保留未知。

同一变更含两单时项目总行数只算一次。构造一个增减量可独立计算的提交，再合并另一分支。按每一个真实父边判独有节点。浅仓父对象不可得时带提交号说明缺口。报告页只按 facts 明示已知部分。

**交回边界。** 接手者看到当次版本、可计时间和唯一提交数。旧轮迟记不改新身份。实现者可自主合并重复读取、调整内部函数和等义文字。保留原生调用、已确认数据、角色权限和下列正式合同。关键接口无法成立时保留现场，指出受影响步骤。S05 核业务成功与统计失败独立。

## 1. 必读输入

- `extensions/devops/base/skills/story/contracts/usage.json`、`scripts/core/usage.mjs`
- `extensions/devops/base/skills/story-stats/SKILL.md`、`scripts/stats.py`、`templates/report.md`
- [软件实现设计 §H L322、§I 使用记录与统计](../../../../DevOps软件实现设计.md#impl-i)

## 2. 已定决定

1. **`contracts/usage.json` 与 `usage.mjs` 告别旧 `spec/plan/review` 入账并保护历史账本**：
   - 保留 `schema: 1`、`record: doc/usage.json` 和现有 `steps` 的可读格式。以下区分本版实际可写与历史可读的语义，不引入第二套持久化枚举。
     - 新增记录取自已完成的适用工作。本版可独立核实的是 `story update` 及确有正式交回依据的既有活动类型。`coding / ut / testing` 只有对应真实活动、可核的完成记录及已授权写入方同时具备时才能记。不得把尚未接入的受管回调视为可用。
     - 历史 `spec / plan / review` 记录保持原义，只读不新增。受管初稿、未完成工作、归档、恢复、反馈及查询均不增加完成步骤。
   - `recordUsage(request, activity, outcome)` 铁律：
     - 执行者、模型、`ext` 与 `fw` 版本只取当次确证事实；缺少可靠起点时间、身份或操作未完成时保留缺证说明，**绝不补 `0` 秒，也绝不从文件 `mtime` 反推耗时**；
     - 在同一 OS 文件互斥锁（`withLock`）范围内读取最新有效 `doc/usage.json`、识别并合入本单真实增量（同一已收成果重读不重复累加）、原子替换并读回确认；
     - 若 `doc/usage.json` 损坏（非法 JSON、含 Git 冲突标记 `<<<<<<<` 或旧不兼容结构），**100% 保留原文件字节不动**并抛出可恢复的账本诊断说明。
2. **独立操作返回前结算、查询零写隔离与受管 `I8` 诚实边界**：
   - `updateClose` 交回适用的完成结果后，`story-cli.mjs` 在同次操作返回或相关提交之前调用一次 `recordUsage`。同一业务动作不能在入口和子模块各记一次。计时取首次真实业务开始和本轮完成事实，不把查询、准备或上传记作工作。账本受损或锁超时，返回实际业务结果和用量未结算原因，只补记录。
   - `/story init`、`/story stats`、`story-cli check`、`updatePrepare` 及一切状态查询入口**零调用写入、零创建 `.usage-id`/`.usage-state.json`、零触碰 `doc/usage.json`**；
   - 未接通的受管入口只在现有记录器输入边界做离线校验。用真实的原单结果与只验结束、等待、局部完成、重复收件作对照。不能从 `COMPLETED` 或退出码 0 猜完成的范围。不新增没有生产调用者的快照适配层。
3. **修复 `stats.py` 混合提交重复累加缺陷并落实多父提交只读比较**：
   - 保留 `stats.py` 的 `History.at` 和 `History.touched` 对每个真实父版的比较。改动点是 `collect` 的项目总增删行计算，它按需求对象逐行相加。改为对涉及的提交哈希集合各取一次 `numstat`。只有真实根提交或父版确无该账本时才用空表。
   - **混合提交去重规则（[软件实现设计 §I L639](../../../../DevOps软件实现设计.md#impl-i)）**：一笔提交同时修改了多个需求的账本节点时，在每个相关需求明细下列出该笔提交并显式标注 `mixed: true`（提示读者不可跨需求直接相加），而**项目级提交数和增删行数按提交哈希去重，作者仍按现有身份口径汇总**；多父 merge 提交只说明能从各父版区分的独有差异，普通整笔行数无法按需求拆分时不强行分摊；
   - 父提交对象缺失（浅克隆）或某历史提交 `doc/usage.json` 损坏时，在输出 JSON 的 `evidence_gaps` 中单列提交哈希与原因，不伪造 `0`；`stats.py` 全程不在目标工程目录写任何文件（仅在系统临时目录写 `facts.json`），`templates/report.md` 同步更新混合提交不可相加与缺证披露表头。

## 3. 实现落点

1. **更新 `extensions/devops/base/skills/story/contracts/usage.json` 与 `scripts/core/usage.mjs`**。
2. **独立更新仅在交回处结算。** 由 `story-cli.mjs` 接受 `updateClose` 结果后调用。`publish.mjs` 只负责渠道事实，不新增归档或恢复用量。
3. **修订 `extensions/devops/base/skills/story-stats/scripts/stats.py`、`templates/report.md` 与 `SKILL.md`**。
   - **P12，修正消费端解释。** `story-stats/SKILL.md` 与 `templates/report.md` 只按本次 `facts` 说话。删除“少了某一步是记录端没收尾”这一无依据推论。已完成而无耗时、无活动记录、仅部分轮次可计时、真实零秒各自说明。`timed=0` 没有可计样本，不能用空和推断零耗时。核坏账、补记、无执行记录和旧步共存的报告口径。保留 Git 按提交去重。
   - 同步读独立操作 Skill 与真实回件。明确旧上传补查、未发送、更新已完成但用量写入失败各自如何继续。已有输出足够时直接复用。仅修误导性入口语句，不另立状态或为查询触发写入。

## 4. 文件动作、保持与退出

- **修改**：`extensions/devops/base/skills/story/contracts/usage.json`、`scripts/core/usage.mjs`、`scripts/core/{update,publish}.mjs`（结算挂接）、`base/skills/story-stats/scripts/stats.py`、`templates/report.md`、`SKILL.md`。 同步核 `story-stats/SKILL.md` 与既有报告模板。
- **保持**：已入库历史 `doc/usage.json`（`schema: 1`）零迁移破坏、`withLock` 跨进程文件锁保护、`stats.py` 仅依赖 Python 标准库与 `git` CLI。
- **退出**：`usage.mjs` 中针对已退役 `spec`/`plan`/`review` 阶段的探测与新写入通路、`stats.py` 中混合提交汇总行数按需求重复累加的错误口径。

## 5. 完成条件、验证入口与失败处置

- **完成条件**：
  1. 新记账传入 `spec` 或 `plan` 被 `UsageError` 拦截；传入历史含 `spec`/`plan` 节点的 `doc/usage.json` 时，新独立 `story update` 正常追加合并且历史节点完好无损，`stats.py` 正常读取统计；
  2. 独立 `init` 可以按授权写材料，不能改账本或启动工作计时。`archive/restore` 只改变授权的渠道记录和远端对象。核查、统计入口不改项目文件，宿主桥准备如有独立副作用单列。
  3. 使用坏账本执行一笔真实独立更新，核本地修改保留、坏账原始字节保留、未入账原因可见。账本修复后补同一笔不再应用业务修改。
  4. 在真实临时 Git 仓构造“根提交 → 需求 A 单交 → 需求 A+B 混合提交（`+100/-20` 行） → 双分支 merge 提交”后运行 `python extensions/devops/base/skills/story-stats/scripts/stats.py collect --project-root <实际工程>`：A 与 B 明细均标混合提交不可相加，项目总增删行对混合提交只计一次 `+100/-20`（绝不重复计为 `+200/-40`），且临时 Git 仓工作区与 `.git` 状态零脏写。
- **验证入口**：
  ```powershell
  python -X utf8 test/scripts/verify.py affected test/tests/test_usage.py test/tests/test_usage_entries.py test/tests/test_usage_stats.py
  ```
- **失败处置**：若 Windows 下 `git` 子进程输出中文路径或作者名出现转义/编码问题，`stats.py` 统一加 `-c core.quotepath=false` 并以 UTF-8 解码（非法字节 `errors="replace"` 同时记编码告警），确保跨平台一致。
