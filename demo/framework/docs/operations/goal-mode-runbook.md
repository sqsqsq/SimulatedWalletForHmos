# Goal Mode 运行手册

同一原请求持续到其真实终点。正式施工负责人决定授权内怎么推进，协调器发送受管工具及独立核验请求、交回原件并计算完成。原始请求、root/CU/request 的专用作者、真实检查和独立核验共用现有 run/owner/request 原件。有人在场可由前台统筹，业务写权和完成判定沿原请求执行。

## 入口与原件

使用 [统一入口](project-entry.md) 和 [Goal Mode 操作命令](../../skills/reference/goal-mode-operations.md)。在实例 framework/harness 运行原 goal-mode-entry / goal-runner，不创建第二运行器或状态库。请求范围、已签发 execution_scope、现有输入绑定与原完成终点不因新会话重新选择。

有人在场时领取原 request 后读取原件、执行返回的 `execute_command`，交回后按 `next_command` 接续。已签请求在外部实际执行并取得原始结果时，才用 `--report-result` 提交；观察和中断沿返回的原命令。无人执行 --detach，消费返回 startup 的有界启动确认：alive_timeout 保留 child 并报告尚未就绪，早退保留 detach.log，不等另一个心跳来制造健康结论。--attach-created、--resume、manifest、--run-id 必须指向同一 run。

新完整正式请求先按原始需求进入受管设计；canonical CU 尚不存在时不造平面 Feature/scope。初始设计、真实独立质询、正式发布、CU readiness、所有适用 CU 与原部件终点由同一 root 协调器持续处理。设计 ready、select_one 或子 run 出生均不是交付。

原请求需要 Story 时，受管流程使用前门按真实规模、宿主选择和用户原话准备的同一交付决定。微型请求保持微型，以实际改动依据成文；真实多 CU 请求按父层统一交付。纯本地稿和归档并行要求通常在实际工程收尾核对，只有原请求确有施工先决条件时才等待首次归档读回或批准。已有 Goal 的稿件及归档等待均沿原 Goal 续接。[本单 Story 交付](project-entry.md#本单-story-交付决定)

从宿主 `framework/harness` 调用 `npx ts-node scripts/goal-runner.ts --project-root <宿主根> --feature <原请求id> --requirement-file doc/requirements/request.md --adapter <当前adapter> --dry-run` 可先看同一入口的下一步、范围与已知缺口。需求路径相对宿主根；fresh 完整交付不要求先有 feature.yaml。dry-run 不签发设计、不创建真实 run、不启动模型或子进程；确认入口后沿原授权去掉 `--dry-run` 进入同一 runtime。

### 只核验

两种只核验都用 `--completion-target verification`。独立方从原用户来源判断所选对象的实际满足、反例或缺证，交回原件与可观察关闭条件。运行器不派施工作者，也不自动返修。

- **核验源码候选**。可核对源码并运行原授权覆盖的检查。需要构建并覆盖安装应用时，原用户须明确授权这两项动作并点名应用包，受权设备须能够唯一核定。首次签发加 `--verify-built-candidate-with-install`，核准后以同一候选的构建、实际装机和设备原件取证。仅选择 compile、UT 或 testing，或仅有包名和设备，都不足以授权覆盖。
- **只做设备 UT**。原用户明确要求设备 UT 并授权本候选在同一应用包和设备上的安装时，可用 `--requested-phases ut --verify-built-candidate-with-install`。按工程 profile 运行获准的构建及设备 UT。仅本机 UT 不触发设备操作，用户只授权主应用时设备 UT 保留缺证。
- **核验设备已装对象**。按原授权绑定实际设备及已装包，保留当前安装。UI 用例和设备 UT 都不得以换包来补证。源码候选缺安装授权、绑定不确定、已有授权相抵，或用例必须替换已装对象才能执行时，保留该项缺证，继续其余适用检查。装载源码候选的设备 UT 需要原请求明确要求该项检查并授权覆盖同一应用包。授权仅限主应用或禁止附装时，该设备 UT 记缺证。覆盖安装不授予卸载或清数据。

操作样例见 [Goal Mode 只核验命令](../../skills/reference/goal-mode-operations.md#只核验的启动命令)。只需运行具名专项时，使用 [request CLI](request-harness.md)。

在 Goal 中，负责人自查和独立选证都沿已有获准范围核对本次明确选择的单测文件。越界文件会被拒收，可改选；合法子集照常运行。未指定文件时沿用适用的默认目标。终判前给独立方原文点名的文件及原句，并列本候选可核实跑和未确认实跑的文件。纯文字里的必跑或排除要求由独立方结合这些事实判断，Goal 完成读口不逐文件保证纯文字要求。需要精确执行一份具名清单时，用单阶段专项的 `--test-target`。

文件目标、测试写入、设备用例、测试计划、阶段请求文件和专项报告目录的命令行参数只用于具名专项。Goal 新建及续跑不接受这组参数。续跑沿用原签发的范围和原件。

## 当前差额与反馈

readCurrentDispositionInput 组装当前适用义务、真实工具结果和独立发现，resolveCurrentDisposition 是唯一处置。assess、NEXT、report、status、progress 与 Feature/CU/component/release 消费同一结果；瞬时 currentResults/disposition 可在本次调用透传，不另存第二完成状态。

正式施工由专用作者承担负责人职责，自行安排授权内的设计细化、实现、测试和调查。可请求当前候选的全部或局部独立核验，对已满足项给出有据异议，并按交回的实际结果决定后续。检查沿原请求及写权执行，正式报告、截图与独立判词由各自的实际产生者交回。[作者交回字段](../../skills/project/goal-mode/SKILL.md#唯一协调循环)

### Story 交付与原责任方续办

本单需要 Story 且独审要求生效时，实际成稿 ready 后由原 Goal 签发独立只读整稿读者。已有设计质询及工程验证可提供实际输入；正式稿件须有同一实际稿及必要资源的适用独立结论。作者在本单写界内修正可据实处理的差距，需由工程或正式设计责任方调查时交回 `needs_owner`、问题、证据及可验证关闭条件。仅缺必需观察时优先补证。

协调器从原 `publication.json` 的实际未了反馈沿原工作循环交给有权责任方。微型和普通单结果使用原实施或设计责任；父层复杂请求按正式契约及原写域定位对应的既有 CU，公共契约回父层。即使原单元已经通过工程验收，本次有据新差距仍交其原有权方调查。已有通过、原件与未受影响的组合结果继续保留。

收到反馈的原责任方根据本次实际问题完成获准调查、修正或解释，提交可核依据，经受影响的已有独立预期或适用检查复验。具体的处理事实和原件进入原 Story 作者的下一次写作，适用时由独立方核当前实际结果。此过程不要求替代原请求、创建新的施工单元或手工重写出版记录。只设计任务保留实际授权的设计终点。

有人在场时使用原 run 返回的 `next_command`、`execute_command` 和交回入口；无人值守由同一后台 Goal 自动接续。已有 Goal 从直接出版命令接收的补答仍待原责任方核实，按返回的原 Goal 入口继续核实与复验；提交不关闭问题。合法撤销可选稿件且无成文规则冲突时，原循环不再派发旧稿件反馈，独立成立的工程反例继续办理。旧远端操作的真实效果仍按实际证据判断，撤回不授予新写权限。确需用户裁决或出现外部依赖缺口时，保留实际问题和解除条件，条件满足后沿原 run 恢复。原截止及其有效授权不随会话重置。[独审与两条入口示例](component-design-host-adaptation.md#74-整稿独立审读与原请求接续)

有效结论、当前差距、原件位置和实际失败原因回到原负责人。一个读取故障或环境缺口只影响相关结果。负责人可以继续获准的工作，或在取得新依据后继续调查；无法推进时保留具体未完项和解除条件。交验覆盖适用的全部承诺，并复用当前仍有效的证据。

独核读取前次公开结论、真实 diff/依赖、当前源与完整拒修原文。作者拒修是论据而非结案；新拒修补入实际材料并更换 subject，不重跑无影响工具/作者，旧请求保留。相同有效材料复用原独核，变化材料不得借历史 PASS。

## 恢复与控制

设备执行使用最低 Hylyre 0.5.0，正式 trace schema 为 `0.4-p0`，`result_protocol` 为 `hylyre.step-outcome/1`。StepResult 从 `outcome.status` 读取状态；失败原因读取嵌套的 `outcome.failure`、`outcome.cause`、`outcome.reason`，选择器请求与实际解析分别读取 `selector.request`、`selector.resolution`。保留原 trace 与截图，不能把平面字段或工具退出码替代步骤验收。

已有同候选真机原件时，独立方按实际动作时点读回[执行及证据](../../skills/reference/device-testing-workflow-detail.md#执行及证据)，优先补取缺失观察。具名真机报告沿其原 `--request-file` 定位。

普通重发先接原 active run。真实 no_progress_guard 表示可比验证已完成且验收无改善；旧重复报告、元数据变化、同条件重入不能购买新窗口。明确继续沿原 force-resume/force-takeover 与授权/owner/写保护处理；原未完用户截止不重置。

框架默认 budget/max_turns/阶段重试或回退数/总墙钟均不再控制新 run。仅显式 --user-deadline-at UTC 约束用户截止；取消、真实原生终态、具体工具期限、设备门、native stdout/stderr 静默保护和 fenced writer 保留。静默窗口为 max(90分钟, 现有公开Hvigor构建或设备UT期限+45分钟检查余量)；2小时配置对应165分钟，6小时对应405分钟。heartbeat/lease不延长该窗口；持续真实输出不受总时长限制。未确认停止/超时结果保持未知和可续，不可伪 seal。

run-control epoch 与真实 request/accepted report 防重复和旧 owner 迟报。强制接管先确认精确旧绑定停止；缺失/不可核实绑定不得扩大授权。只清理目标 owner/PID/root，保 events、run-control、manifest、requests、原生流和合法成果。没有本次真实 grant 的调用截止保持未知，不能从历史默认 timeout 猜当前截止。

## 状态与终点

活性（原调用是否运行/结束）与业务完成分开显示。events-only 历史可读并展示 elapsed/activity，但缺 manifest/原件时业务未知；读取错误不能签 PASS。calls/active_ms 是统计，不是配额。历史 budget 仅可标注历史。

启动时在原主会话报告任务、`started_at` 和 run ID，随后执行 detach 回执的 `wait_command`，或 `npx ts-node scripts/goal-status.ts --feature <原请求id> --run-id <原run> --wait --json`。该命令单次默认观察60分钟，在原请求终态或需外界处理时提前返回；显式正数 `--timeout-ms <毫秒>` 可调长或调短本段。到期返回 `timeout`、最近状态及绑定 `cursor`，用 `--after <cursor>` 接续同一请求，不签任务失败、不停止或重启后台。初次无游标且仍在运行时建立基线后等待，心跳、子 CU 结束或普通阶段不重复唤醒模型；观察进程随终端退出后，下次会话仍用原 run ID/游标核对。无 `run_end` 时沿既有 goal-progress 的3分钟观察新鲜度及匹配同机锁/PID判孤儿，观察者刷新不续命；跨机或可靠锁缺失保持未知并有界等待，活着但安静不冒认死亡。90分钟锁接管阈值不变。只读观察不停止后台进程，不自动 force-resume。`--watch` 保留终端每两秒重画用途。Claude、Codex、OpenCode、deepseek-harness、CodeAgent、Cursor、chrys 和 generic 均消费同一公共 status/回执协议；前台工具续等、stdout 展示与主动回报的覆盖范围按各客户端实测记录。CodeAgent 内网、chrys、generic 和 Cursor 的真实前台体验须分别记录，不能由其它客户端代签。初始设计的 `last_invocation.call_status=passed` 只表示正常交回；`result_usable`、`questioning.blockers/open_decisions` 和原件 `source` 分别说明结果可消费性与业务结论，下一责任方由当前 disposition 决定。机器读取加 `--json`，观察不得另派作者或重置 run。

已收到活着的 `WAITING_EXTERNAL` / `STALLED` 后，用返回的游标显式续等，同一关注状态不重复返回；新障碍、需人工处理、孤儿或终态仍及时报告。原障碍解除或切到健康后继时返回 `changed` 及新游标，沿新游标继续等待；不带确认信息的旧游标仍先报告关注状态。

DSH `invoke_end.usage` 只合计本次调用原生 step_end，按 session/turn/step 去重；新增 `input_tokens` 与 `observed_cache_read_tokens` 分开，后者仅合计实际公开的缓存字段。部分缺失通过 `missing_reason` 说明，全缺失保持 null；中断仅计已观测步骤，不推费用、不因缺计数停机。其它 adapter 保留既有用量采集口径，字节、逻辑输入及缓存读取均不等于新增计费 token。

Feature/CU 需要适用义务和正式完成原件；部件还需其装配及正式 closure 原件，release 使用同一事实的发布条件。全部 CU 完成或 evaluate 条件绿不代签 component：原机器 writer 正式写出、重读校验后才可使用。普通完成与发布就绪分开，未知保持未知。

**需求首页与结果位置。** 结果按实际被验的需求或 CU 落在 `<需求>[/<CU>]/<步骤>/reports/<执行>/`，步骤取 compile、ut、testing、review：Goal 工具用 `<run_id>-<invoke_id>`，具名专项用 `request-<id>`，点名的即席用 `adhoc-<时间>`。结果落盘后重建需求根的 `README.md`，列设计与作者预计安排、单结果作者交回的施工中派生调整（逐条注明来自哪次交回；可核实的已生效单结果蓝图修订同步相应生成稿，前像不匹配或无法同步时保留原稿并报告）、各 run 的状态和停止原因、逐执行的方式／是否实跑／结果／受测身份及用例行（本次没有用例选到的验收记“本次未测”，不算失败）、独立结论（承诺满足／反例／缺证计数，通读缺陷与建议计数）。首页只作导航，不是完成依据；整页每次重建，手改会被覆盖。报告树与首页不计入候选身份，同级测试源码、计划和断言仍计入；profile 认定为每次构建按模板重写的生成文件不计入，内容不符模板的同名文件照算。被 Git 忽略的文件只在单需求按 Git 口径列出的产品层清单和作者改动两处不计入；需求下的测试输入目录和 CU 声明的写入范围整体计入，不按 Git 忽略过滤；项目不是 Git 仓库或 Git 不可用时不做这项过滤。

**交付报告与独立调用失败。** 每次 Goal 交回同时写 `goal-report.json` 与同源 `goal-report.md`。独立预期、设计对照或候选核验调用失败且尚未恢复时，状态文字、两份报告和首页给出同一句第一手原因：角色、invoke_id、退出码、调用诊断原文，以及设计稿是否已交回、施工作者是否已启动。

**主会话接手与即席归属。** 框架自身故障使正式路径走不通时，按 [Goal Skill](../../skills/project/goal-mode/SKILL.md) 的接手条件处理：接手者不能签独立验收，结果落到需求目录并注明“未经独立核验”，原正式 run 保持未完成。`npm run adhoc-device-test -- … --owner-feature <已有需求或 CU>` 写进该单元 `testing/reports/adhoc-<时间>/` 并刷新首页；不点名仍进 `_adhoc`，运行器不猜当前需求。即席结果供诊断。正式判词引用与受测对象绑定且已登记的原件。

## Adapter 与现场边界

Codex、Claude、DSH 只准确续接本单元原生ID；会话不存在或权限改变时重建专用上下文并披露。独核不继承作者SID。DSH使用真实headless profile/路由凭据，框架不复制秘密，不假定工具shell透传凭据。设备/PIN/安装/截图都沿原 device gate。

本次请求明确只授权受管执行时，在原始 manifest 的 `unattended` 中设置 `managed_execution_only: true`。仅已验证的 DSH 后台组合支持这一授权。负责人仍可编辑、读取、检索和协作，项目检查通过现有受管工具提交。该会话不提供普通终端或即席命令。设备就绪和策略内恢复由受管入口处理。应用安装、设备 UT 和应用级真机检查各受原授权约束，检查失败不授予设备维护权限。未选择受管执行时，负责人可在原授权内沿用本地命令和即席自查。

DSH 受管调用及其原生助手按本次授权读取工程、参考图、项目指引和已公开原件。普通搜索保留项目导航，私密配置、其它运行的控制资料和未经授权的根外路径不会随搜索或自动指引进入会话。读写模式、审批和会话续接沿原有配置。项目构建与测试仍会执行获准的工程代码。

受管单元作者有正式产品写域且取得已签发的用户 PNG/JPEG 原图时，可用原生 `crop_image` 按原始像素坐标裁切，可选缩放，保存 PNG 到获准产品路径。替换既有 PNG 时须提供匹配当前文件的摘要。独立方保持只读，该工具也不能用来改写原图或范围外文件。

## DeepSeek Harness（dsh）

受管 DSH 继续用标准 `--profile headless`，保留原生模型路由、凭据来源及精确 SID 续接。同一物理 profile 文件只加载一次；如果冻结模型来自另一前台 profile，框架在显式来源前后应用同一精确 settings 覆盖，并在对应角色补丁之后接入读取守卫。覆盖只关闭 ID 为 `subagent-model-selection-settings` 且名称为 `@deepseek-ai/dsh-tool-subagent/model-selection-settings` 的已知设置。普通宿主运行仍使用原生设置，可按原有授权选择子代理模型。

受管作者使用 `workspace-write/never`，独审使用 `read-only/never`。启动前检查最终有效的角色权限、读取范围、原生工具与进程内委派，并核对本次冻结模型。未知的活动组件、剩余违规重复项或模型配置不符会以 `provider_authorization_unsupported` 拒绝，给出角色、安全可披露的组件身份与恢复条件。请核对实际 headless、home 及前台配置层，恢复签发所需的有效组合后沿原 Goal 或原请求继续。诊断中的定向 YAML 供本地核实或反馈给 Maison；若已有适用的本次受管专用覆盖入口，可以经宿主授权选择使用。

3.1.0 本轮修复分别在隔离的 DSH `0.3.0-rc.2` 和 `0.3.0-rc.4` 上使用原生 `--dump-config` 验证 28 组配置。每版作者与独审合计有 16 组通过受管预检并在模型启动点拦截，12 组按预期在预检拒绝。默认配置、同源和不同前台配置、物理别名、双来源续接参数及非法组件、原生层重复插入、权限和路由冲突均纳入核对，隔离配置原件未改变。两版均未发起真实模型请求，实际运行及业务交付仍待联验。支持范围以具体版本和实际验证组合为准。

独立方沿本次获准的原生模型与只读上下文读取原始参考图和用例截图。需要截图而当前能力无法打开时，仅把该项报告为缺证。

DSH 视觉只采信退出 0 的最后一条完整 `final.text`，不要求额外的 turn_end；每张本次图片均须有 `read_image` 调用及其成功结果，能力错误、漏图和残缺终稿沿现有 unavailable/invalid 返回。身份回显、图片哈希、逐屏载荷与工作区变化继续走现有校验。

2026-11-06 实测桌面 `0.2.2-rc.1`：默认内置 `deepseek-official / deepseek-flash / high` 路由读取随机图与仓内截图成功；较早 overlay 的不同模型被最后视觉 patch 覆盖，原生会话确认只读权限，项目文件清单与哈希不变。该版 `read_image` 的参数为 `file_path`。 工具面结论以本次已验证的实际配置组合为界；模型来源若新增 MCP 或扩展工具，应重新验证组合，不承诺任意扩展自动具有只读约束。同一真实 stdout 经修正后的正式消费入口回放通过身份、图像哈希、观察载荷和随机颜色核对；没有为重算投影再次购买看图调用。随后开发在独立工程经 Windows guardian 成功写入指定文件，原生记录仍为 `danger-full-access/never`。

目标模型的图像/上下文上限未在本次可见非秘密元数据中声明，记为未知；不静默卸载图片或切换模型。凭据仅由 DSH 自己解析；本轮按用户约束未读取、复制或哈希凭据文件，因此未验证其前后哈希。DSH 正常会话、附件和日志会落盘，不宣称进程零写入。模型/认证不可用时如实披露，保留开发能力，不伪造视觉通过。实测详情见开发验收记录，不能扩称宿主业务已交付。

以上操作按当前适配器及实际工具能力执行。历史 CLI 验证仅对应当时的启动、运输与会话环境；实际产品交付见本次独立判词和对应候选原件。
