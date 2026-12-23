# Goal Mode 运维细则

设备准备沿同一 [device-policy-gate](device-policy-gate.md) 自跑。自动确认弹窗/解锁只限实际出现的弹窗及已登记策略允许的动作；不得绕过设备锁或传递执行权限，PIN 不在对话获取或代输。
仅当框架实际尝试输入后执行/复验失败，才按设备门规则烧毁该凭据版本；探测、未执行或环境故障不得冒充密码失败。

执行契约见 [goal-mode Skill](../project/goal-mode/SKILL.md)，当前事实见 assess/status；本页只说明原有入口与恢复操作。命令由 Agent 执行，不把可恢复的框架故障转成用户手工命令。

## 可执行命令（从实例工程的 framework/harness 目录运行）

有人/无人执行复用同一完成协调器和各工作单元专用作者：

- 有人在场使用 `goal-mode-entry.ts --prepare-run --run-mode attended`。按返回的 `--next` 领取并运行 `execute_command`，已绑定时运行 `observe_command`。接到有原件的交回后按 `next_command` 继续。`interrupt_command` 只中断同一绑定。
- 用户原话明确无人值守时，即使从上述入口准备或续接，也由程序接回原 `goal-runner.ts --detach` 路径。首份已签请求由后台沿原 owner 执行，取得真实交回后接同一 run。依据 `startup` 和 `wait_command` 的原件持续观察。仅在能确认后台未启动且同 adapter 有专用执行命令时使用返回的会话接续，依赖当前会话继续存活。
- 已核实的无人值守原话在同一完整交付内授权自动设计修复，会话接续仍有效。直接取得的其他可信自主授权经 `--authorize-autonomy` 转交，运输继续遵从原用户选择。日志、`never` 配置和 Agent 自写说明不构成授权。
- 仅当用户明示绝对截止时传 --user-deadline-at <UTC ISO-8601>。接回未完任务沿用原截止，不因重启、后继或换运输重置。
- 公开 check/compile 按适用义务调用；--phase 选择工具检查族，不能要求先生成同名作者或旧阶段闭环。普通只读 assess 默认不写 next.json；显式需要投影才传 --write。

原 SID 只从该调用真实结构化流取得：Codex exec resume <准确ID>、Claude --resume <准确ID>、DSH --session-id <准确ID>。不猜 latest/last，不把 root/CU 或独核串入同一原生上下文。SID 缺失/失效或权限改变时，用当前原请求、输入、成果与反馈重建本单元专用上下文并披露，不能回主会话代施工。

### 只核验的启动命令

`--completion-target verification` 只交独立核验结论。反例保留原件和关闭条件，运行器不派施工作者或自动返修。选 `review`、`ut` 或 `testing` 只指定检查方法。源码审查和 UT 按实际源码及已获准的检查取证。

**保留设备上的已装应用。** 用户原请求应明确只核验已装对象，提供包名、设备限制、要做的动作和应观察的结果。例如 `设备核验授权：保留现有安装`、`应用包名：com.example.app`、`设备序列号：LAB-EXAMPLE-01`。以下命令核验原授权设备上的已装对象。

```sh
npx ts-node scripts/goal-mode-entry.ts --prepare-run --run-mode attended --project-root "<宿主根>" --feature verify-installed --requirement-file doc/requirements/verify-installed.md --adapter "<当前adapter>" --completion-target verification --requested-phases testing
```

**核验源码候选并获准覆盖安装。** 用户须在原请求正文明确授权构建与覆盖安装，并说明应用包、设备限制、要做的动作和应观察的结果。一种写法是 `设备核验授权：构建并覆盖安装当前候选`，另列 `应用包名：com.example.app`、`设备序列号：LAB-EXAMPLE-01`。设备必须按原请求和既有设备策略唯一核定。作者或核验者的转述和附件说明不能提供该授权。确认真实授权后，首次签发用以下命令。

```sh
npx ts-node scripts/goal-mode-entry.ts --prepare-run --run-mode attended --project-root "<宿主根>" --feature verify-source --requirement-file doc/requirements/verify-source.md --adapter "<当前adapter>" --completion-target verification --requested-phases testing --verify-built-candidate-with-install
```

明确获准的源码真机核验会按既有构建工具准备同一候选。参数、检查组合、包名和设备标识各自都不能授予覆盖。存在相抵限制、对象无法绑定或必要权限缺失时保留相应缺证。已装对象的 UI 或 UT 需要替换安装才能运行时同样报告缺证。仅在原请求同时明确要求设备 UT 和授权覆盖同一应用包时，才可装载该候选的测试模块。若授权仅限主应用或禁止附装，则该设备 UT 记缺证。覆盖安装也不授予卸载或清数据。

只要求设备 UT 时，上述源码核验命令用 `--requested-phases ut`。工程确需设备且原文已授权用同一包和设备执行该 UT 时，运行器会安排本候选的构建和设备 UT。本机 UT 沿本机工具执行。

有人在场时使用返回的 `--next` 领取。有明确无人值守授权时，首次启动把同一请求、核验范围与适用参数交给 `goal-runner.ts --detach`。续接用原 run 的 `--next` 或 `--resume`，读取原签发授权。

## 停机后继续

收到 `attention` 时先报告原因；仅当 `WAITING_EXTERNAL` / `STALLED` 的返回提示确认同机运行器仍存活且可续等，才在同一主会话用返回游标执行 `--after <cursor>` 续等原请求。`changed` 时先读新状态，尚在运行时用新返回的游标执行 `--after <cursor>` 续等，不签交付完成。

重新发起原请求会先读原 active run、当前范围和真实结果。未知条件未变时保持同一等待，不新增作者、工具、run 或事件；实际 producer/对象/授权条件恢复后重新接入原 run，只补受影响部分。不能把 meta mtime、时间经过或取消终态当业务改善。

原运行因外部条件停机时，先按停因核实恢复事实。例如通过 `device-policy.ts --check --json` 和 HDC 核对原授权设备与策略。确认原授权和截止仍有效、原调用已结束且没有未核实进程后，用 `goal-runner.ts --feature <原请求> --resume <原run> --force-resume` 显式补取尚未执行的证据，沿用原权限和截止。请求取消或时限到期时查看保留结果，缺授权时交原授权方，进程未结或不明时先观察并对账。

真实 no_progress_guard 的相同差额保持暂停；明确继续使用原入口的 --force-resume 或受管会话 --force-takeover，仍须真实授权、原生停止确认、owner/fencing、写保护和原用户截止。已完成交付的新需求或明确重新交付按现 successor/范围修订契约处理，不用新目录洗掉失败。

run-control.json 的 epoch、原 request、invoke_id、accepted report 与进程绑定仍是原恢复依据。只对精确 owner/PID/root 中断；不能碰其它任务、伪写 native end 或把未确认 quiesce 算结束。手工改 events、正式报告、manifest 身份或证据不构成恢复。

前台持原 run、请求和游标观察，可统筹当前工作、转交用户补充和授权，并按返回的续接命令承接交回。产品、契约、测试和证据由各自有写权的受管请求处理。签发到绑定、绑定到交回的差异供责任方核对，缺可信快照或出现冲突时保留原件并报告改动时段。快照不指认具体写者。

## 活性与工具期限

框架无默认作者总时长/总调用额度。真实用户截止和取消继续生效；具体构建、设备 UT、provider 操作保留公开期限。原生调用无真实 stdout/stderr 增长且未观测终态时，静默窗口为 max(90分钟, 现有公开单工具期限+45分钟检查余量)。heartbeat/续租不刷新它；持续真实输出不受该窗口的总时长限制。中断保留未知、原流、成果和准确 SID，不能判产品失败或完成。

具体工具已观测终态后沿原有短清理宽限确认退出。长任务用原生异步等待/观察，不以一层 shell 包一层来改变取消身份。进度显示实际 calls/active_ms、当前活性与当前处置；费用未知保未知，不把历史预算剩余额度展示为当前授权。

## 设备、凭据和 adapter

先读取 adapter/config/profile 实际能力和当前可信模型钉；可用性、可解析与业务验收通过分别报告。能力缺口交原 producer，继续不依赖它的授权工作；确无可做工作才等待。Claude/Codex/DSH 都经相同 executor 和 containment，独立质询/核验保持真实独立。

设备安装、真机测试/截图和 PIN 由既有 device readiness/credential gate 处理。不能自行猜密码、绕门、重置设备或复制秘密。DSH 使用同一 DSH_HOME 中真实 headless 路由的已保存凭据或正式环境来源；子工具可能过滤 KEY/PASSWORD/SECRET/TOKEN，不假设它会透传。框架不读取或复制凭据；缺凭据按真实外部条件恢复。模型与视觉 provider 只用当前 adapter 支持的明确钉值，不编造替代能力。

框架 HALT/报错说明本次原件与影响；授权工作仍由共同协调器继续。缺正式完成、部件装配或 release 证据时保持具体未完项，不能以全部 CU 绿、作者退出0或六检查族 PASS 代签原终点。

## 模型选择与费用授权

前台 agent 先判断用户是否在本次任务中明确指定运行模型（业务正文提及模型不算）。对照当前 adapter/provider 的实际模型清单校对缩写、错字或原生别名为正式完整 ID；唯一时直接校对，歧义才列候选请用户确定。启动摘要显示原输入和最终正式 ID、provider、推理设置。框架只精确匹配正式 ID，不模糊匹配、不试发候选。

显式选择通过 manifest 的 `adapter_model_pin: {adapter,value,provider?,reasoning_effort?,config_source?,route_identity?}` 或 `--adapter-model <完整ID> --adapter-provider <路由> [--adapter-reasoning <设置>] [--adapter-model-config <原生配置路径>]` 转交。模型 ID 中的斜杠保持原样。DSH 无显式模型参数时，从前台 agent shell 的 `DSH_SESSION_ID/DSH_HOME/DSH_PROFILE_DIR` 自动定位准确会话，复用启动时最后一个 `request/header` 及实际 profile 的 `cordis.patch.yml`；不要求人工猜测 seq，不默认取 desktop。三个 `--frontend-request-*` 参数保留为覆盖手段，原生配置来源须准确；Codex 请求 ID 为 turn_id。缺准确来源时保全等待，不从 lastUsed、最近会话、模型自称或后台默认值补齐。

DSH 非秘密来源声明摘要保存在既有 pin 的 `route_identity`，最终 dump-config 必须与它一致；同路径 endpoint 改变也不可静默接受；被 home 级覆盖的旧声明或无关模型改变不影响既有任务。补绑在锁内重读 manifest，既有截止时间等身份漂移须先处置；本次只授权模型字段。历史替代来源不授权新调用。

DSH 内置 `deepseek-official/deepseek-account` 未在 profile 声明时，以实际 DSH 版本、provider、model 和生效的非秘密 endpoint 计算同一 pin 的路由身份；原生选择、版本与请求核对仍生效。profile 自定义路由继续核对来源声明。detach 子进程保留父进程已经捕获的 pin，当前配置只供核对，不重新授权 endpoint。视觉新建/接回统一裁决，显式改选可在同一锁内与主 pin 一起更新；OpenCode 的前台导出配置目录是来源定位参数，不是要求重复型号的改选参数。

前台自动捕获仅供新任务或无 pin 的旧任务绑定；已有任务接回及业务后继保持原 pin，不以 UI 改选触发换模型或起后继。仅在接续裁决确认需要绑定时冻结该来源，忽略无需使用的前台选择。

主模型唯一真源是 manifest.adapter_model_pin。作者、质询、核验、格式修复、重试与恢复均消费自己的冻结绑定。仅 UI 改选不改变任务；任务明确改选沿既有 --override-manifest 入口，保留成果，重新签发尚未执行的旧绑定请求，排除旧 provider/推理设置的 SID 和能力缓存。原生辅助小模型保留前台原行为。

DSH 以 headless 启动，后台模型来源与前台最终生效值一致：同名声明以 home 级 `cordis.patch.yml` 为准，前台 profile 的其他配置照常加载，再施加框架权限及模型补丁。付费前以最终 --dump-config 核对 provider/model、baseURL/apiKeyEnv/contextWindow/input。凭据由 DSH 原生读取，框架不复制凭据；MISSING_CREDENTIAL 按既有硬失败交回。approved_models 已停用，每次启动提示一次后忽略任何旧值，不自动替代、不重探候选。

当前原生能力不足或无法准确回放时，在付费前等待；实际同类原生主模型字段失配时立即取消并停止后续派发。启动参数、配置核对和请求身份观察分别报告；只有响应后可见的身份不能保证此前零误扣。

原生来源路径约定：DSH 为 `DSH_HOME/profiles/<profile>/cordis.patch.yml`（`config_source` 只填这个前台 profile 文件，同一 home 下的 `DSH_HOME/cordis.patch.yml` 由框架按原生优先级一并读取），Codex 为 `CODEX_HOME/config.toml`，Claude 为 `CLAUDE_CONFIG_DIR/settings.json`，OpenCode 当前为 `<home>/.config/opencode`。OpenCode 可从准确 session 的原生 export JSON 读取指定消息 ID 的 provider/model/variant；需同时提供前台原生配置目录。额外配置层无法准确绑定时先等待。独立视觉 pin 可在原有 `adapter/model` 中补充 `provider/reasoning_effort/config_source`，运输复用同一组字段，不继承主模型的路由。
