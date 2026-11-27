# 2.0.7 draft：同步 Framework 正式分发并退出本地阶段 verifier

**结论（2026-11-26）。可以安排退出。** 本项目 `origin/main` 的正式分发已包含 Maison 的跨宿主阶段独核，2.0.7 采用无旧 verifier 补丁的新分发接入。当前冻结的 2.0.6 继续用 `44467510` + `f8946531`，其 S13 沿原身份。本文是给后续实施者的操作草案；本次只 fetch 和隔离核验，没有更换 story 分支的 demo、测试 pin 或宿主配置，也没有运行真实模型。

## 1. 到件身份与本次验证

| 对象 | 已核身份或行为 |
|---|---|
| 集成分发 | 本仓 `origin/main = ce0da85d96a06ab7283698a2393e3d983eb0818d`，其中 `framework` 树 `b80eecd2aa67ff514f5fb56b3e6cb29ad8eecafc`。RELEASE-MANIFEST 版本仍为 3.1.0，源码 `f9c41f63aaebe5e892ce00214832b4556e824fd4`，构建于 2026-11-26 04:43:25 UTC。独立展开 Git 发布树，清单列出的 **1275** 份文件全部通过 SHA-256；清单自身 SHA-256 为 `3301d31f067227bb2024d2cc8cda5e7f01a90605ae9338ff367c7e6dbd200e5d`，与侧车相符。 |
| 能力来源 | `db29eb822c88f93fe748ff265dcfaa0eba14c27c` 是该源码的祖先；包中的 harness-runner、独核计划解析、阶段执行器、单阶段执行、模型绑定说明和两个 adapter 等八份关键文件逐字节与源码一致。旧 `3.1.0-dsh.patch` 在新包上 `git apply --check` 退出 1，包括补丁要改的 Claude/Codex 角色模板已由上游删除。 |
| 阶段是否会派审 | 从未打补丁的新包加载生产 `resolveVerifierPlan` 和 `canProduceVerifierRequest`。相同的交互式 Plan，在 OpenCode／deepseek-harness 两种宿主输入下均**不提供专用 verifier 能力**：required + 脚本 PASS，两组均 enabled 且允许 normal request；policy=off 则均 disabled、不签发。新版按 profile、workflow 与 policy 决定适用性；运行由 NEXT 及阶段执行器承接。 |
| 两个 Story 桥 | 同一无补丁包、现有完整根 manifest、base 内唯一 Story 源，原生 loader 零错误。调用新包原生 emitter，OpenCode 写出 `.opencode/skill/story/SKILL.md`，deepseek-harness 写出 `.dsh/skills/story/SKILL.md`，均实际读回指向 `doc/extensions/base/skills/story/SKILL.md`，零 warning。此处核到物化目标，尚未执行项目级 init 全流程、宿主会话实际调用或真实模型报告回流。 |

[正式分发提交](https://github.com/sqsqsq/SimulatedWalletForHmos/commit/ce0da85d96a06ab7283698a2393e3d983eb0818d) · [上游独核变更](https://github.com/sqsqsq/agent-maison/commit/db29eb822c88f93fe748ff265dcfaa0eba14c27c) · [未打补丁的发布树、resolver 与旧补丁验证](../../../../output/evidence/2.0.7-framework-sync/unpatched-release.json) · [原生桥探针](../../../../output/evidence/2.0.7-framework-sync/unpatched-bridges.json)

## 2. 退什么，保什么

| 工作面 | 新承担者与旧路径退出 |
|---|---|
| Framework 阶段 verifier | 采用新发布件的 `harness-runner.ts --execute-verifier --phase <phase> --feature <feature>` 及当前 NEXT。正常 PASS 与实质失败诊断按签发条件分别走，带回绑定本轮 subject 的完整报告。无适用义务按原生跳过；该核却缺模型／运输时保留待核与恢复条件。阶段角色、request 手工转派、父手动代写阶段报告、`host_verifier_role`／`verifier_subagent` 作为当前准入依据均退出；历史回执按原生读取。 |
| 旧补丁三个部分 | (1) OpenCode 自造的 `verifier_subagent: true`、角色源与旧物化；(2) 本地 `agents/dsh/` 里的 verifier 工具、`maison-verifier` preset、配置模板和私有 adapter 别名；(3) 为专用角色修改的 Claude/Codex 模板、阶段 Skill、协作提示、harness、verifier evidence、receipt-scaffold、回执模板和 runbook。已由新原生流程承接的部分一次撤销，保留各自有效行为测试。19 个补丁路径以 `git apply --stat test/fixtures/framework-local/3.1.0-dsh.patch` 和旧 pin 为清单。 |
| DSH 的独立约束 | 当前旧 overlay 还设 `tool-goal disabled: true`。在改后生产 profile 实测 interactive 边界；若该设置仍须显式给出，仅由 DSH 运行配置承担该单项并在 start/resume 生效。不为保一个独立设置继续装 verifier preset。CLI 可执行名 `dsh`、逻辑 profile `build`、provider/model 及实际 `batch-build` 的对应关系分别核。 |
| Story、蓝图与知识 | 蓝图质询继续由正式 component-design 的隔离质询与真实反馈承担。Story 读者仍须读固定材料、只写指定报告、返回同一完整正文；知识审查、读图仍用可满足各自约束的独立执行体。三者均不得因旧 verifier 角色消失而被跳过。阶段独核的 CLI 只接已签阶段 request；没有证据证明它接收任意 Story 任务。保留业务审稿标准、收件、来源绑定、失败与恢复。 |

## 3. 同步顺序（实施时按此执行）

1. **隔离 2.0.6，锁定输入。** 在 2.0.7 的实施分支／独立候选上操作，先核 `git status --porcelain -- demo` 和测试域在途改动，记录上一候选、已物化宿主、根 manifest、知识、adapter、游标、壳层入口及其所有权。保存旧补丁、补丁摘要与旧提交以便重现历史结果。大版本号字符串相同，必须核 commit、tree、source_commit 及 sidecar。后续 main 又前进时重新核对象再决定新基线。
2. **从发行树接入 Framework。** 仓根执行 `git fetch --no-tags origin main`、`git rev-parse origin/main:framework`、`git show ce0da85d:framework/RELEASE-MANIFEST.json`。将固定的整棵 framework 从 Git 归档到空的隔离目录（示例：`git archive --format=zip -o <临时包路径> ce0da85d -- framework`），验 sidecar、全部发布文件及资产清单。在实施候选整体替换 `demo/framework/` 的发行内容；只同步 Framework 与所需宿主配置，不覆盖 demo 的业务代码、知识和对接。恢复匹配依赖，当前新旧 harness 的依赖声明一致。核 `MIGRATION.md` 的阶段独核更新、原生 NEXT 和真实宿主能力。勿把旧发行文件或旧补丁重新叠回新树。
3. **统一 pin 与装配来源。** `test/config/framework-under-test.json` 改为上述 commit/tree，选择原生 `deepseek-harness`。若无需 Framework 修改，退掉旧 patch 并让 `load_framework_under_test`、`install_framework_under_test`、`test/scripts/design_fixture.py`、模板身份与缓存键能表达“无本地补丁”；有残余非 verifier 差异时按具体消费者和原始发布树单列最小差异与 SHA。两路均保留严格的 manifest、sidecar、完整包内容、demo/template/Case 同源核验。不能用空补丁或伪造旧字段求绿。
4. **切换宿主名称与会话入口。** 在 demo 的 `framework.config.json > materialized_adapters` 将自造 `dsh` 换为 `deepseek-harness`，保留实际已选其他宿主。在 `test/scripts/run_multi_case.py` 的 `seed_agent_adapter` 和 `dsh_host_problem` 中区分 CLI 名 `dsh` 与正式 adapter ID；经 `check-personal-setup --ensure --select-adapter deepseek-harness` 播种，再从实际 Case 读回。退出“activeAdapter 必须等于 dsh 且含 verifier_subagent”旧门。同步 `test/scripts/cli_config_group.py` 的 start/resume 参数、DSH 注册表快照及相关 preflight；去掉专为 verifier 注入的 `--patch {cwd}/.dsh/framework-verifier.patch.yml`，按第 2 节处理 interactive 设置，保持工程模型和路由身份。
5. **实际执行 init 与旧资产清理。** 在 demo 走完整项目级 `framework-init UPDATE`，复用已安装根 manifest 的 Story bridge 注册，然后从新的实际宿主桥运行 `/story adapt`，核根知识清单、两个测试对接、适配游标及项目自有修改。由原生 cleanup-deprecated 备份／退役可认领的 Claude、CodeAgent、Codex 内置旧 verifier 角色，检查清理报告。对本地增加的 `demo/.opencode/agent/verifier.md` 与 `demo/.dsh/framework-verifier.patch.yml`，在旧提交原件、所有权、内容相符且新职责已接手时精确撤下；本地漂移先保原件。核 OpenCode 插件／规则和真正的 Story 桥。保新 `.dsh/skills`、`.dsh/rules`；旧 `.agents/` 还可能被其他所选宿主共用，只清已退且不再被任何宿主使用的入口。仓根已退出的 .opencode 不重建。
6. **切换真正的上游与下游消费者。** 改 `extensions/base/skills/story/reference/phase-closure.md` 及实际阶段提示：从运行 summary 的 NEXT 走对应命令，当前 request、subject、report 和复用／续等由原生实现维护。回执和观测读新版 `verifier.report_path`、`verifier.verdict` 等原生投影；不要为新运行制造旧 `verifier_subagent` 证据。核 `test/scripts/run_case.py`、度量器和历史重放：原有终态块若仍由新版生成，保留其解析；只退按旧角色名或工具名推定完成的分支。同步检查 Story 实际派审载体、`design.md`、`figure-reading.mjs`／`svg.md` 及知识独审入口，把“宿主能读写什么并如何交回”落实到实际选用的执行体。保留原稿与返回不全时的阻断；有真实缺口时交宿主／Framework 归责，不再造新 verifier。
7. **同候选验证并按实际结果签退场。** 先对新 pin 运行受影响的装配、模型配置、verifier 路由、回执与 Story 收件回归（如 `test_cli_registry_snapshot.py`、`test_verifier_chain_in_workspace.py`、`test_multi_case_cli.py`）。将断言“有私有 verifier 文件／角色”换成“原生请求能绑定正确对象、结果可恢复、无能力不会误报完成”。接入按 AGENTS §6 在 `demo/framework/harness` 运行 `npm test`；仓根按 TEST 运行 `python test/scripts/verify.py assembly`、`cases`、规定的 `handback`，保存同一候选的发布树／补丁状态、demo/template/Case、桥与 DSH 有效配置。做测试提效 A/B 时固定新 pin 与场景，以免把换 Framework 的成本算作提效。
8. **交回、回退和发布边界。** 交回列真实同步提交、退出文件／旧补丁、保留原因、各入口验证证据、未跑项，核 `git diff --stat` 与 manifest、`check_framework_drift.py --ref <固定分发提交>` 的版本及 source_commit；同步 AGENTS §2/§6、`doc/release/维护操作.md`、`test/TEST.md` 和相应标准及回归台账，接入完成时再登记 EVOLUTION。真实组合失败时保留失败现场、request/日志及旧 pin 坐标，在隔离候选修正；必要时成套恢复旧候选的 demo、pin、补丁及宿主配置，不混用两套组件。用户决定正式发布后使用已通过 CLI 的同一候选；2.0.6 的测试与历史原件保持原身份。

## 4. 最终退场的验收证据

| 路线 | 通过条件 |
|---|---|
| 阶段 verifier 清理 | 核正式发行件和实际配置，清理两种宿主的旧本地补丁及引用。DSH 随 2.0.7 最终 CLI 使用，不额外安排双宿主实跑。 |
| Story 独立阅读 | 保留 Story 与知识独审原有职责。独立读者能看图就看，不能看就说明原因并跳过图像识别；按实际回件记录已核内容。 |
| 发行与重复装配 | 两次干净装配同源。原生 `deepseek-harness` 与 `opencode` 的 Story 桥分别读到 base 中真实 Skill，旧 overlay／私有角色无活动引用；无补丁仍能启动及续跑，模型仍为指定路由，interactive 的 tool-goal 策略有实测结果。 |

**最新裁定。** 清理本地阶段 verifier 定制，实际 DSH 行为随本版最终 CLI 观察。[逐项澄清结果](2026-11-26-版本收尾与2.0.7范围澄清.md)
