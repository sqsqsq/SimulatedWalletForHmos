# S10　同步正式 Framework 并清理本地阶段 verifier

[本批范围](00-批次方案.md) · [总方案与三表](../00-实施方案.md) · [计量与估算](../01-预算与退场.md)

**必读输入与前置。** [Spec 修订 2](../../../../spec/2.0.7/2026-11-26-Story交付质量与环境对接.md) 的 AC11、AC08。正式分发已到；可独立于 01–03 批核同步。 交接按强化档。

**实际入口与文件动作。** 以下从仓根或列明的模块目录定位。test/config/framework-under-test.json、test/fixtures/framework-local/3.1.0-dsh.patch、demo/framework、demo/framework.config.json、demo/.dsh 与 .opencode；test/scripts/run_multi_case.py、cli_config_group.py、design_fixture.py；extensions/base/skills/story/reference/phase-closure.md、相关阶段页及图审、独审输入。

**方案决定。** 按正式分发核 commit、tree、source_commit、sidecar 与发布清单，以已核 ce0da85d／b80eecd2／f9c41f63 为本方案候选；若 main 又变先比影响、固定同一身份再装。装进 demo，更新 pin、缓存键和本轮装配，选正式 deepseek-harness。原生 NEXT、请求 subject、执行结果/报告、缺模型或运输待核承接阶段核验。旧 patch 的 19 个文件按 git apply --stat 加旧 demo 落地件逐一验接替；旧包证据保留。

**关键分流与保持边界。** 撤 OpenCode 自造 verifier_subagent、DSH adapter/preset/patch 和私有别名、旧 Claude/Codex 模板及手工派发口令，去掉以旧工具名作为成功的判断。start 与 resume 均核 dsh/build→batch-build/百炼模型、interactive 约束；tool-goal 有独立用途才以正式运行配置保留该项。父作者不得接管独立报告。图审/Story/知识独审按实际公共独立执行体走自己的协议。

**开工裁定 Q2。** 采用测试域单项 tool-goal 禁用 patch，使用实际 batch-build 合成配置；start 与 resume 引用同一个 runner 路径。旧阶段角色与 preset 完整退出，不修改用户 profile。SVG、Story、知识三种独审走宿主可承载自足任务的隔离执行体，各自保持原有报告合同。 [原裁定](../评审意见/2026-11-26-215115-开工核对逐项答复.md)

**替换与退场。** 不改 vendored 逻辑，不用空补丁伪装同源。project init UPDATE 后按原生清理与所有权回收旧物化件，保有效插件、规则、共用桥及用户改动。同步 AGENTS、维护操作与 TEST 的已变现状。

**复验与完成条件。** 用正式未打补丁发布件核请求/报告绑定和正常跳过；核两次空装配、旧角色无活动引用、历史回执可读。DSH 真实结果等 S14，OpenCode 不加实跑专项。按已核的 Framework 同步草案全部 8 项核销。

**交回。** 给出同一候选、修改前后实际输入与输出、正反例及下游原件，列真实失败、未执行与退出位置。本步产品估算 G17/X34。按总方案交接档位与本批末条件取证；此卡不启动真实模型。 后续消费者：S11、S13。
