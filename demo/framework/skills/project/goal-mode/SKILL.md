# Goal 模式（同一完成协调器）

先按统一前门核对实际请求和用户授权。特别简单走直接修改及适用工具，已受管的微型请求同样保留实际规模。进入设计的请求交同版蓝图和八章稿，独立方从原始来源定预期并对照设计。只有多个可独立交付结果才建正式 CU。原请求和各 CU 沿同一 `GoalPhaseRuntime` 施工和核验，父层承担组合义务和正式组装。存在适用 Story 成文规则或明确稿件要求时，原 Goal 消费前门准备的同一决定，在原请求的交付终点办理；微型按真实改动依据成文，无需蓝图。只有原请求确有施工前置依赖时才在施工前等待稿件或获准归档。维护、单独设计、单项核验与纯编译各按原授权终点交回。[统一入口](../../../docs/operations/project-entry.md)

本 Skill 选择呈现与运输，转交原始请求和可信授权。`readWorkUnitCompletion` 从当前候选的原始工具证据和独立结论给出未完成项。`assess`、NEXT、状态和报告消费同一结果，发布继续查看其独立门禁。

## 两种呈现，一个执行循环

- **有人在场**：主会话可统筹工作、展示进度、转交用户补充和真实授权，执行时使用返回的命令。正式路径可用时，本单元专用作者上下文负责业务写入和交回。主会话接手的条件见下文「发现 framework 问题」。
- **无人值守**：同一单元、授权、作者上下文与完成规则，使用后台运输和通知。需要人处理的真实条件保全为可恢复等待。

前门从原始用户消息核对“我会看着”“不要后台”或“无人值守、后台继续”，返回唯一启动动作。显式 `--detach` 沿已有后台入口。核实用户明确要求同一完整交付无人值守后，后台和会话接续均可在原授权内自动修复设计。`--authorize-autonomy` 转交可信自主授权，运输继续遵从用户选择。主会话保留工作单元现有准确 SID，原生续接失效时由专用执行器根据当前原件重建上下文。独立质询和核验保持独立。

## 请求与授权

提供原需求/来源、Feature 或原请求身份、请求终点与结果、adapter 和可信授权。`--requested-phases` 仅表达明确请求的方法/检查族，不是阶段派工顺序或写权。输入/绑定/技术 ID 由入口派生，不手填机器字段。

只核验使用 `--completion-target verification`，明确采用源码候选还是设备已装对象，两者都不派作者或自动返修。已装对象保留当前安装。需要把源码候选装到设备时，先核实真实用户原请求明确允许构建并覆盖安装，再签发适用参数并绑定应用包和设备。仅选择 compile、UT、testing 或标出包和设备不给予安装权。UI 和设备 UT 遇到需未经授权换包的步骤时，保留实际缺证。[只核验命令](../../reference/goal-mode-operations.md#只核验的启动命令)

可通过 `--user-deadline-at <UTC时间>` 明示截止；只归一一次到 `user_deadline_at`，resume 不重置或自动延长。新运行没有 token、调用次数、每阶段重试或默认总墙钟配额；旧 budget/phase-timeout 数字仅历史读取，不能转成用户截止，也不能靠提额或新 run 刷新机会。调用数和耗时只作事后统计。

用户已授权的原范围内工作持续推进，不反复确认。目标/验收实质变化、扩范围、共享契约/设计、真实秘密、不可逆动作和明确禁止仍沿真实权责边界处理；主 Agent 的日志、never 或模式名不自授权限。设计修订回原设计单元，经独立核验、正式发布与必要重绑后接回施工，不由 CU 原地洗白。


## 模型选择与费用授权

前台 agent 先判断用户是否在本次任务中明确指定运行模型（业务正文提及模型不算）。对照当前 adapter/provider 的实际模型清单校对缩写、错字或原生别名为正式完整 ID；唯一时直接校对，歧义才列候选请用户确定。启动摘要显示原输入和最终正式 ID、provider、推理设置。框架只精确匹配正式 ID，不模糊匹配、不试发候选。

显式选择通过 manifest 的 `adapter_model_pin: {adapter,value,provider?,reasoning_effort?,config_source?,route_identity?}` 或 `--adapter-model <完整ID> --adapter-provider <路由> [--adapter-reasoning <设置>] [--adapter-model-config <原生配置路径>]` 转交。模型 ID 中的斜杠保持原样。没有显式选择时，DSH 启动器从当前前台 agent shell 的 `DSH_SESSION_ID`、`DSH_HOME`、`DSH_PROFILE_DIR` 定位准确会话，读取启动时最后一个 `request/header`，自动继承本轮正在使用的配置；不要求 agent 猜测 seq。模型来源为该实际 profile 的 `cordis.patch.yml`，不默认取 desktop。`--frontend-request-file <准确原件> --frontend-session-id <准确SID> --frontend-request-id <请求ID>` 保留为显式覆盖手段，另传准确模型来源；Codex 请求 ID 为 turn_id。不能取得准确原件时，请用户明确型号及路由，保全等待；不得从 lastUsed、最近会话、模型自称或后台默认值补齐。

DSH 的非秘密来源声明摘要冻结在同一 pin 的 `route_identity`；每次派发将实际最终配置与该身份核对，同路径 endpoint 变化也须经原授权入口改选。补绑前须在锁内核对既有 manifest 身份漂移，模型补绑不授权改变截止时间或其它任务字段。历史 `approved_alternative` 仅可读，不能作为继续执行的授权。

profile 未声明的 DSH 内置 `deepseek-official`、`deepseek-account` 按实际 DSH 版本、provider、完整 model 和生效的非秘密 endpoint 冻结同一 `route_identity`，无需虚构 `llm-pi-ai.providers` 配置；调用前仍核对版本、最终模型选择和原生请求。已在 profile 声明的路由继续按非秘密声明核对。detach 子进程直接消费父进程捕获的完整 pin，不因原始模型参数仍在 argv 中而重新冻结。

自动捕获的前台选择只在新任务出生或旧任务缺 pin 时绑定；已有任务及其业务后继沿用原 pin，UI 换模型或推理档位不构成任务改选。先完成这项接续裁决，再冻结实际需要绑定的前台来源；无需使用的 UI 选择不可阻断原任务接回。


视觉选择在新建、接回和后继出生时都走既有授权裁决；接回时主模型和视觉改选由同一锁内转换落盘，不能成功返回却遗留旧视觉 pin。OpenCode 前台导出与 `--adapter-model-config` 组合只用于定位来源，可直接继承 `model.variant`，不要求重复提供 `--adapter-model`。

作者模型取 `manifest.adapter_model_pin`。独立方首次派发优先采用 `framework.local.json.independent_verifier` 配置，配置形状与模型 pin 相同，缺配置时采用该任务模型。接续按准确原请求中已经签发的 adapter 与模型执行。任务明确改选通过现有 `--override-manifest`，按实际授权重新签发未执行请求。原生辅助小模型保留其前台配置。

配置来源随绑定回放：DSH 使用实际 `DSH_HOME/profiles/<profile>/cordis.patch.yml`（同时按原生优先级读取 `DSH_HOME/cordis.patch.yml`，无需把模型抄进 profile），Codex 使用实际 `CODEX_HOME/config.toml`，Claude 使用实际 `CLAUDE_CONFIG_DIR/settings.json`，OpenCode 当前使用实际 `<home>/.config/opencode` 目录。框架只传递路径和非秘密模型元数据，凭据由原生工具读取；来源不能准确确定时等待。OpenCode 的额外配置覆盖层、Cursor 的独立 provider/推理覆盖、以及尚不能精确冻结的原生扩展选择不能无绑定启动。


DSH 以 headless 启动，后台模型来源与前台最终生效值一致：同名声明以 home 级 `cordis.patch.yml` 为准，前台 profile 的其他配置照常加载，再施加框架权限及模型补丁。付费前以最终 --dump-config 核对 provider/model、baseURL/apiKeyEnv/contextWindow/input。凭据由 DSH 原生读取，框架不复制凭据；MISSING_CREDENTIAL 按既有硬失败交回。approved_models 已停用，每次启动提示一次后忽略任何旧值，不自动替代、不重探候选。

当前原生能力不足或无法准确回放时，在付费前等待；实际同类原生主模型字段失配时立即取消并停止后续派发。启动参数、配置核对和请求身份观察分别报告；只有响应后可见的身份不能保证此前零误扣。

## 唯一协调循环

正式施工的负责人由本单元专用作者会话承载。负责人按授权安排设计细化、实现、测试和调查，可使用宿主已开放的原生协作能力。Maison 发起正式独立核验，独立方以原始来源、当前候选和有效原件判断。负责人派出的帮手可以支持解题和调查，正式判词仍由独立方给出。

独立用户预期首签沿原始用户来源及已确认规范；后续工程独核从本次签发 `extension_verifier_knowledge` 读取实际已选工程知识及其真实原件，按现行角色和工程检查范围判断适用性。相关知识变化后，尚在办理的原请求重核受影响的设计对照、原单元或父组合；仍适用的测试、候选事实及用户订正继续保留，独立成立的反例不因知识停用消除。历史已完成 Goal 不自动重新派发。没有适用知识或仅有原不需要的动作，不新增检查或权限。[独核知识与续办](../../../docs/operations/goal-mode-runbook.md#工程独核的知识签发与重核)

以下是单结果正式施工和正式 CU 的作者交回字段。直接小改、只核验及父层组合验收采用各自的入口和适用检查。

- `tools` 选择获准的受管自查。工具交回实际执行结果、原件位置及无法执行的原因。
- `verify: "all"` 请求核验本单元全部适用承诺，`verify: [0, 2]` 按原承诺编号请求局部核验。可用 `verify_reason` 说明要查的事实。
- `challenge: [{"expectation": 0, "reason": "具体异议", "evidence": ["项目相对原件或用户来源路径#位置"]}]` 请求独立方重看当前的满足结论。独立方根据可复核事实维持、撤回为缺证或改判反例。
- 带 `verify` 或 `challenge` 时先请求独立核验。`deliver: false` 表示继续调查。省略 `verify` 和 `challenge` 时，`deliver: true` 或省略 `deliver` 表示交验。
- 当前签发实际含 `publication_feedback` 时，核对其具体问题、原件及关闭条件，沿本工作单元现有授权处理后在原作者 JSON 加 `publication_response: {"feedback_invoke_id":"<当前反馈调用ID>","explanation":"实际调查、解释或修订","evidence_refs":["项目相对原件路径#位置"]}`。适用时以原 `verify` 或 `challenge` 请求对受影响预期的实际核验。确实需要修改正式设计且当前作者无权直接修改时，沿既有 `cannot_continue: [{"responsibility":"local_design","design_ref":"实际设计位置","attempted":"已核原件","reason":"真实冲突及必要修订"}]` 交原有权设计方，使用正式修订事务继续。处理说明及相应核实结果进入原 Story 继续办理。

核验结论与判词原件、反例和关闭条件、缺证及拒收原因送回原负责人。局部与整单均按本次签发的原编号交回判词。切换范围时可沿用有效原件，并逐项交回本次签发的结论。负责人据此安排下一步，局部设计差距交有权设计方。确实无法继续时写明原因及解除条件，其余获准工作继续。实际无进展时保全成果和续点。

原 Goal 有 Story 交付义务时，成稿具备独审要求则由独立读者对照原始依据及当前整稿、实际必要资源。稿件反例回本单专用 Story 作者；其 `needs_owner` 问题按原请求范围交有权的设计或施工责任方。已受管请求中，原请求的未了 Story 问题由既有工作循环送达，原工程完成结论或已完成 CU 不免除本次有据新增差距。按实际签发范围调查、修正或解释并交回具体事实，复核受影响的义务，当前 Story 和适用独立结果继续核对。多 CU 的已归属差距由原单元承担，共享设计问题回父层；只设计没有施工授权。已有 Goal 从直接交付命令续办时使用返回的原 Goal 入口。[Story 反馈及接续](../../../docs/operations/goal-mode-runbook.md#story-交付与原责任方续办)

Story 的原生收件和已启用同包正式专业检查发现实际可修的稿件差距时，在原 Goal 的同一 Story 任务中送达原稿件作者，继续收件和核末版。需要有权工程或设计责任方订正时沿原 `publication_feedback` 与处理回应；程序异常、超时、缺证和当前已知独立意见保持各自实际续办条件。已有同单、实际权限、原取消与截止不因首稿未接收或再次检查而变化。

交验由协调器核对最终候选上的全部适用承诺、真实检查及独立证据，父层保留组合义务。条件满足即可完成，完整判词可从原件读取。单项核验可交回真实正证或反证，待证项保留具体缺口。发布仍读取各自的发布门禁。

检查工具内部的具体 timeout、真实 native 输出卡死清理、用户取消/截止、独立上下文、写保护、owner/fence 和原件绑定继续生效。作者可写实现/测试输入，不写正式结果、截图、PASS 或完成记录。

## 启动、观察与恢复

1. 先读 [host-harness-readiness](../../reference/host-harness-readiness.md)、[harness-cli-cwd](../../reference/harness-cli-cwd.md) 与 [personal-setup-gate](../../reference/personal-setup-gate.md)，采用实际 activeAdapter。
2. 需要设备时走 [device-policy-gate](../../reference/device-policy-gate.md)；绝不要让用户把 PIN 发到对话里。PIN 只能由用户在真实 TTY 登记，不代输或猜解锁。`code=device_policy_unset` 才询问配置；非 JSON/命令失败保留真实错误，不冒充未配置。
4. `goal-mode-entry --prepare-run --run-mode attended` 或 `--next` 读原任务的运输选择。确认无人值守时自动交给原 `goal-runner --detach`，原 run、CU、签发和截止继续有效，主会话按回执等待。有人在场时执行返回的完整 `execute_command`，用 `observe_command` 观察已绑定请求，用 `interrupt_command` 中断准确执行；交回后继续原 `next_command`。执行命令只启动已签专用执行器。后台确实无法启动且同 adapter 可以在会话内执行时，回执会给出前台接续并注明依赖会话存活。

重复 execute/report 幂等，报告 `passed` 只是本次真实调用结果，正常退出/hook 放行也不裁决交付。未知外部任务先等待真实交回/退出或受控回收事实，不伪造 end；租约过期不证明已停止。条件恢复或用户明确继续后由公共入口接原请求，只补受影响部分；同条件自动重入不重复执行。已完成请求默认只读状态，不能因升级重新开工。

原 run 推进期间，主会话只领取、运行或观察准确命令。受管文件的业务改动由已获写权的执行请求完成。前台看到 `FAIL` 时只等待或汇报。签发、原生进程绑定和交回继续核用途、写权、截止及 owner/epoch。前后差异用于定位内容变化，证实越权才进入越权处置。无关并发改动不挡交回。签发输入或相关产物变化时保留当前字节，按受影响验收项交原责任方重核；涉及验收、契约或蓝图时，对照原用户请求与已受理更正后重签。

发现 framework 问题：不改消费者 `framework/` 发布件；登记具体问题与影响，继续所有不依赖它的授权工作，必需缺口交协调器保全等待，不命令整单 HALT。“继续不依赖它的工作”不授予主会话业务写入。

主会话接手：只有框架自身故障让正式路径走不通时，主会话才可接手施工。先沿 run 的事件与 owner 确认原作者已结束或释放写权，同一工作区不能有两个作者并发写；只在原有授权内做，真实用户授权、硬预算、设备权限、取消和只观察约束照旧有效。接手后主会话就是作者，它和它派的子代理都不能签独立验收；编译、UT、真机结果落到所属需求目录（即席加 `--owner-feature <需求或 CU>`），由同候选的独立方按包身份、步骤和断言决定是否采信。汇报分开写产品做到哪、正式 Goal 停在哪（附状态里的第一手失败原因）、接手证据能证明什么，并注明“未经独立核验”；接手不改正式 run 的未完成结论。依赖只在 `framework/harness` 安装，不能在宿主根安装 runtime。

## 汇报

报告原请求/工作单元、实际作者/工具/独核调用、当前未完项和解除条件、下一原生执行请求、run 与原件路径。作者已结束、检查未完、等待条件和业务完成分别说明。`activity` 的调用/耗时不是额度或完成率；只读状态不偷偷写 next/cache。

后台 launcher 的有界启动握手区分 ready/terminal/alive_timeout/failed，pid/目录不是健康证明；alive_timeout 不表示失败或允许杀进程。在原主会话先报告任务、回执时间与 run ID，再执行回执 `wait_command`（`goal-status --wait --json`）；默认单次观察60分钟，原请求终态/需外界处理时提前返回，心跳与子 CU 结束不作整项交付。显式正数 `--timeout-ms` 可改长短；到期按返回 `cursor` 用 `--after` 接续原 run，不签任务失败、不终止或重启后台。观察随终端关闭而结束时，下次会话用原 run ID/游标核对。无 `run_end` 时按运行器写出的匹配进度/心跳、真实同机锁/PID和既有3分钟观察新鲜度判孤儿，不用观察者刷新续命；跨机/缺可靠锁保持未知并有界等待，活着安静不冒认死亡。90分钟接管门不变，不另起任务或固定短睡眠。读取失败、取消、后台失败、等待条件及交付终点分别回报；观察不恢复或停止任务。完整交付已授权时持续跟踪原请求，Stop hook/原生 Goal/进程退出只触发共同协调器。不要把已授权命令推给用户，也不另建轮询或私有 phase 循环。具体命令见 [goal-mode-operations](../../reference/goal-mode-operations.md)。

收到 `attention` 时先报告原因；仅当 `WAITING_EXTERNAL` / `STALLED` 的返回提示确认同机运行器仍存活且可续等，才在同一主会话用返回游标执行 `--after <cursor>` 续等原请求。`changed` 时先读新状态，尚在运行时用新返回的游标执行 `--after <cursor>` 续等，不签交付完成。
