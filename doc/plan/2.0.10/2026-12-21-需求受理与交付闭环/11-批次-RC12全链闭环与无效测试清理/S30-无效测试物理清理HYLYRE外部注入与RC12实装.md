# S30　无效测试物理清理、HYLYRE 外部注入与 RC.12 实装

[批次](00-批次方案.md) · [总方案与 Checklist 映射](../00-实施方案.md) · W01–W11 · 承接 `BUG-16`、`OPT-B05`（登记 `2.0.10` 控制线）、`UP-01/03/04/06` · G1–G5、D9、H1–H4、I8

**判错起点**　结合用户拍板与 C12 对 `RC.11` 保留现场（`9f17f29c/wallet`）及固定包的逐行核查，测试装置与候选收口需一次修妥四处真实细节：① 退役 `test/cases/traffic-card-loss/` 及无效/假故障/锁字测试待物理删除，但须精确保留 `test_verifier_smoke.py:162-178` 的五项绑定检查与 `test_s04` 未决恢复不重写检查（且 `corrupt-events-boom` 真实位置在 `test/tests/test_multi_scenario_cases.py:1022`）；② `225200` 中 `i11` 的 `ut / testing` `script-report.json` 并无顶层 `code`，真实原因位于 **`checks[0].details`（含 `code=device_policy_unset`）**；若要求观察者“必须等主会话完成 `usage --finalize` 才允许停机”，一旦模型漏调或调用失败就会陷入永久互等死锁，且 `run_case.py:1250-1268` 在保活期写死了 `_validate_ref("abort_update")`；③ 固定包内 `hylyre` 源码真实路径为 **`demo/framework/profiles/hmos-app/vendor/hylyre/src`**（`demo/framework/vendor/hylyre/src` 不存在），且外部解释器绝不能放在维护仓 `output/cache` 下以免向被测子进程暴露维护仓路径或联网解析依赖；④ `auto-topup` 恢复真实自然语言开发委托（`end_at: {kind: story, delivery: submitted}` + `after_initial: update`）后，须防初段已归档的 `V1` 使第二段 `update` 刚启动即误判 `reached=True`。

## 1. 必读上下文与门禁联动红线（动码前必核）

- 必读原件：[测试规程](../../../../../test/TEST.md)、[候选实装流程](../../../../release/维护操作.md#7-候选实装与发布)、`demo/framework/profiles/hmos-app/harness/providers/device-test-run.ts:816-829,929,1134,1386`、`demo/framework/profiles/hmos-app/vendor/hylyre/src`、`test/OBSERVER-BRIEF.md`、`test/cases/auto-topup/{case.yaml,OBSERVER-BRIEF.md,interaction-script.yaml}`、`test/cases/car-key-sharing/{case.yaml,OBSERVER-BRIEF.md,interaction-script.yaml}`、`test/scripts/{run_case.py,run_multi_case.py,end_target.py,measure_run.py,verify.py,check_failure_modes.py,bootstrap_local_story.py,test_inventory.py}`、`test/config/affected-map.yaml`、`test/regression/mechanism-budget.yaml`、`test/inventory/{node-map.yaml,scenarios.yaml,backlog.yaml}`。
- **四条门禁联动硬约束**：
  1. **M16 私有辅助符号同步收口（`check_failure_modes.py:936-988`）**：删除仅测不可达分支的白盒单测后，将扩展包内零跨文件生产消费者、原仅为白盒测试导出的辅助符号（如 `usage.mjs` 的 `UsageError` 等）去掉 `export` 改为模块私有，把有业务价值的负向断言迁入公共 CLI 测试；保留 `test_mechanism_budget.py` 供 `budget_report.py:45` 导入的计量函数。
  2. **同步全套测试清单**：删除或合并测试节点后，同步更新 `test/config/affected-map.yaml`、`test/regression/mechanism-budget.yaml` 的 `first` 节点及 `test/inventory/{node-map,scenarios,backlog}.yaml`，并运行 `python test/scripts/test_inventory.py` 重生成清单视图。
  3. **保活期 `external_blocker` 按本类别完整复核（`run_case.py:277-410, 1250-1268`）**：早停原件必须置于被测工作区、`demo` 与开发仓源码之外，满足 7 个必填字段、来源、SHA-256 与当前 `run_id / turn / segment` 校验；在 `:1250-1268` 中对 `req_stop_kind == "external_blocker"` 必须调用 **`_validate_ref("external_blocker")`** 完整校验（保留 `abort_update` 放弃续更的独立语义与 `_validate_ref("abort_update")` 分支，绝不混同）。
  4. **唯一离线门禁入口**：`python test/scripts/verify.py handback`。

## 2. 实现位置与具体改法

### 2.1 精准物理删除退役目录与无效测试、保留有效负例并收口 M16（`BUG-16①`）

1. **物理删除退役 Case 目录**：整目录删除 `test/cases/traffic-card-loss/`（12 个受跟踪文件），清理 `test/scripts/bootstrap_local_story.py:87-95` 过时注释。
2. **精准清理死类、极端白盒（`H-34`）、假故障注入与锁字测试**：
   - `test/tests/test_mechanism_budget.py:226-232`：删除零测试方法的死类 `MechanismBudget`。
   - `test/tests/test_s02_s03_plugin_and_report_governance.py:26-45`：删除未引用的 `DEMO_EXT` 及 import 期执行 `git archive 860cf4e2` 的死代码。
   - `test/tests/test_usage.py:55-76,802-803,849`：删除直调内部 `recordUsage` 喂 12 组不可达参数的白盒极端测试及锁导出缺席断言，同步收口 `usage.mjs` 无生产消费者的内部导出。
   - `test/tests/test_publish_to_demo.py:83-102` 与 **`test/tests/test_multi_scenario_cases.py:1022-1029`**（注意准确文件名）：删除 mock git 查询抛错与 `corrupt-events-boom` 自造装置异常测试，**保留真实坏输入对照测试**。
   - `test/tests/test_s04_review_and_publish.py:1383-1443`：删除手工篡改 `publish-history/*.json` 私有内部结构的伪造夹具及已退场 `--recover-mirror` 断言，**保留未决操作恢复时不重复外写的真实结果断言**。
   - `test/tests/test_s07_observer_and_harness_chain.py:1402-1416`：删除与 `test_s01` 重复的 `--readonly` 空断言。
   - `test/tests/test_s01_cli_and_adaptation.py:54-152,432-441,509-521,602-613`、`test/tests/test_cu_knowledge_chain.py:154-156,605,618`、`test/tests/test_s05_cu_short_request_and_phases.py:69-108`、`test/tests/test_multi_case_cli.py:314-572`：删除锁 help 行数、锁提示词字面原句、锁源码 token 及 `mock.patch(side_effect=AssertionError)` 锁内部函数调用次数的脆弱片段，保留真实结果字段断言。
3. **安全合并跨文件重复测试**：
   - 合并 `test_verifier_smoke.py` 时，**完整保留 `:162-178` 针对错主体（`mismatch`）、无落点（`no-landing`）、有落点缺原件（`no-file`）、无主体（`no-subject`）与完整绑定（`bound`）的五项链路断言**（`:36` 并未覆盖这五项）；
   - 清理 `test_s05:247-272`、`test_cu_knowledge_chain.py:628-650`、`test_neutral_knowledge.py:45-57` 中与 `test_knowledge_task.py:232-309` 重复的“知识停用+坏件”测试块；同步更新 `node-map.yaml / affected-map.yaml / mechanism-budget.yaml` 并运行 `python test/scripts/test_inventory.py`。

### 2.2 真实自然语言 `auto-topup` 与双段（`V1 → V2`）到达判定防早停（`H-04 / H-71`）

1. **还原 `test/cases/auto-topup/case.yaml` 为真实开发委托**：
   - `:16` 设为 `end_at: {kind: story, delivery: submitted}`；`:53` `prompt` 改为 **`"请按需求系统的 AR90006 开发交通卡自动充值。"`**（删除“给我一份本地 Story 初稿”，不加假阶段限制；在 `OBSERVER-BRIEF.md` 与 `interaction-script.yaml` 的 `update` 段补齐更新后询问归档时的确认答复，并如实标注完整端到端前置成文依赖上游 `#9` 合入，严禁由测试装置代调归档或篡改用户意图）。
2. **防止初段 `V1` 的 `story:submitted` 令 `update` 段刚开始就误判完成（`end_target.py:245,938-953`, `run_multi_case.py:5138,6866-6900`）**：
   - 在 `update` 段起跑时将初段已归档的请求文件、`V1` 正文/附件摘要与归档操作号记入 `before` 基线；`update` 段的 `story:submitted` 到达判定必须核实：**已产生晚于初段基线并实际采用 `update_inputs` 的本轮新请求/后继依据、新版 `V2` 本地稿与附件、真实用户归档确认问答事件，以及与 `V2` 同版的远端归档读回回执**（仅见初段 `V1` 旧归档回执时 `reached` 保持 `False`）。

### 2.3 仓外离线 `HYLYRE_PYTHON`、`checks[].details` 无死锁停机与回流隔离（`BUG-16②③`）

1. **从 `profiles/hmos-app/vendor/hylyre/src` 离线准备仓外受控 `HYLYRE_PYTHON`**：
   - 修正 vendor 源路径为 **`demo/framework/profiles/hmos-app/vendor/hylyre/src`**（配合同 profile 发布清单，对齐 `device-test-run.ts:816-829,929,1134,1386` 对 `import hylyre`、`hylyre/contracts/{report-sections.yaml,output-schema.json}` 与实际版本的全部校验）。
   - 优先复用已通过校验的外部解释器；缺失时在**维护仓与 Case 工作区之外**的受控系统缓存目录（如 `%LOCALAPPDATA%/devops-test-cache/hylyre-venv` 或系统临时受控目录，绝不传维护仓 `output/cache` 路径进被测子进程）使用本机离线 wheel 目录加 `--no-index --find-links` 安装（禁止仅靠 `--disable-pip-version-check` 放任联网解析依赖；缺离线 wheel 在起跑前直接明确报错），并通过真实 Case 子进程测试证明 `HYLYRE_PYTHON` 送达且零回退重复建 venv。
2. **基于 `events.jsonl` 最新有效 `harness_start/end` `evidence` 与 `checks[].details` 的无死锁停机规程（与 `S29` 共用同一取证规则）**：
   - **定位真实设备阻塞证据（不依赖过滤 `!executed` 的 `readCurrentWorkUnitTools`）**：宿主 `work-unit-completion.ts:464` 会过滤 `executed === false` 的设备缺失尝试且工具对象无 `report_ref`（如 `225200` `events.jsonl:107,111` 中 `ut/testing` 均为 `executed: false, successful: false` 但在 `work_unit_tool_result.evidence[]` 给出 `{path, sha256}`）。因此：已执行成功的 `compile` 从真实工具结果核实，而未成功的 `ut / testing` 沿当前运行 **`events.jsonl` 匹配同运行、同候选、同操作与调用号的 `harness_start` / `harness_end`**（确认无更新在途未结调用，只查**最新一次有效尝试**，不跳过未执行尝试去捡旧成功），按 `work_unit_tool_result.evidence[]` 记录的实际路径与 SHA-256 核实 `script-report.json`，确认失败项在 **`checks[].details` 仅来自 `code=device_policy_unset`**（严格区分“无尝试或无有效报告”“尝试后 `executed=false` 且纯设备条件不满足”“实际执行后失败或环境安装失败”；前者不推定纯设备，后者不被另一工具无设备覆盖；停止无效催办也不等于将 `coding` 或未执行 `ut/testing` 记为完成）。单测与 `S29` 共用“正式工具列表无 UT、原始 `events.jsonl` 有 `executed=false` 且 `evidence` 报告 SHA-256 可核”的真实夹具（严禁在测试夹具中编造 `report_ref` 或把设备缺失伪造成 `executed=true`）。
   - **零互锁停机次序**：一旦确认静态核查已完成且剩余未过操作最新有效尝试经上款证实仅属 `device_policy_unset`，立即在 `run_multi_case.py:3784-3819,3936-4034` **抑制发送 `NEUTRAL_CONTINUATION_TEXT` 中性催办**，不等待虚构的成功执行，仅等当前主会话回合自然结束（或到达既有停滞处置点），**无论主会话是否成功调用了 `usage --finalize`，观察者均立即以仓外合规 7 字段 `--early-end-ref` 执行 `--stop-kind external_blocker` 正常收工**——若模型漏调或调用失败、或宿主未交还主会话，在测量与评测中如实单列“结算未达成”，**绝不死等“已结算”才允许停机，也绝不由观察者代模型执行结算**！
   - 在 `run_case.py:1250-1268` 对 `pending_authorized_update` 增设 `req_stop_kind == "external_blocker"` 分支并调用 `_validate_ref("external_blocker")` 完整核验（保留 `abort_update` 原分支与语义不变；单测覆盖错案、错段、回合未交回、有效外部阻塞停机及更新保活不误解除）。
3. **按运行范围回流 `doc/reports/request` 与配对扫描子会话 `agent-events.jsonl`**：
   - 在 `run_case.py:5269` 与 `run_multi_case.py:7460-7466` 的回流插入点，仅回流当前运行及其必要前后继关联的 `doc/reports/request` 原件。
   - 在 `measure_run.py:3316-3335` 按 `(run_id, phase_invoke_dir)` 配对读取 `doc/features/*/goal-runs/*/phases/*/agent-events.jsonl` 的 `tool_call / tool_result`（妥善处理 `tool_result` 未到与重复快照副本，不把单句命令文本或镜像工作区内合法读取误判成污染）。

### 2.4 登记 `2.0.10` 预算控制线并实装主仓 `demo/` 为 `2.0.10-rc.12`（`OPT-B05`）

1. **同步 `test/regression/mechanism-budget.yaml`**：更新 `active_review` 为修订 7（`base: "080df89e7"`），并在顶部 `release` 段正式登记 `id: "2.0.10"` 控制线（保留历史版本注释）。
2. **实装 `2.0.10-rc.12` 并跑通全套离线门禁**：递增 `extensions/devops/manifest.yaml` 至 `2.0.10-rc.12`，执行 `python test/scripts/publish_to_demo.py`（53 个计量文件 SHA-256 零差异），运行 `entries.mjs --project-root demo --action check`、`extension -- inspect devops --project-root ../.. --readonly --json` 与 **`python test/scripts/verify.py handback`** 一次全绿。

## 3. 交回要求

- 按步提交 `S26..S30` 并完成主仓 `demo/` `2.0.10-rc.12` 实装提交，**严禁自行启动真实消费模型业务 CLI**。
- 交回报告必须包含：① `S26–S30` 逐项提交哈希与双基线 `budget_report.py` 实测表（53 计量文件）；② 删除测试与保留关键负例对照表、M16 私有化符号清单及 `verify.py handback` 全绿回执；③ [现状 Checklist](../../../../spec/DevOps现状优化与问题Checklist.md) 离线状态回填表（`OPT-*` / `REG-*` 不改标关闭）；④《第二层基准影响核对》。
