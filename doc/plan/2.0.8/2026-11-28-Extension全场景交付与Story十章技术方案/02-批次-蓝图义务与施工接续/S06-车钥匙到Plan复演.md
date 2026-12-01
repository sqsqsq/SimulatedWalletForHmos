# S06 车钥匙到 Plan 复演

修订 1 · 强化交接。适用 R08–R09、T3，接收 S04 的原件、设计和独立质询，接收 S05 的端侧与外部义务。执行前读 [现行 Case](../../../../../test/cases/car-key-sharing/case.yaml)、[公开 SR](../../../../../test/cases/car-key-sharing/workspace/SR/design.md)、[Case 备用答复](../../../../../test/cases/car-key-sharing/interaction-script.yaml)、[084200 原生停点](../../../../../output/evidence/2.0.8-207-followup/carkey-host.md)、[旧正常分支命令](../../../../../extensions/devops/base/skills/story/phases/design.md#六交付门之后施工单位设计准备与-specplan)。

## 历史可用证据

| 当时对象 | 实际事实及用途 |
|---|---|
| 2.0.5，20261123-184800 | 有真实 Spec/Plan 文件，Spec 报 `requirement_unbound`、Plan 权威缺 `use_cases`，没有冻结与终点闭环，且有跨案访问。用于识别文件齐全和原生范围、验收、输入不闭合的对照。 [档案核读](../../../../../output/evidence/2.0.5-baseline-review-20261123/car-review.md) |
| 2.0.6，20261126-030132 | 当次 `state.json` 记录 Spec 合法复用、`target_reached=true`；车案 `cu-issue-206-share` 的 Plan 记录匹配同 subject、PASS、closure closed。用于对照命令、机器身份及判法；该次实际材料/答复/隔离状态不得为新候选补签。 [状态](../../../../../output/story/story-suite-20261126-030132/cases/car-key-sharing/20261126-030744-35352-27e2d450/state.json) · [Plan 阶段结果](../../../../../output/story/story-suite-20261126-030132/cases/car-key-sharing/20261126-030744-35352-27e2d450/phase-results/plan--cu-issue-206-share.json) |
| 2.0.7，084200 | 真实选择实现方案发生于 `design_handoff`。第一次 readiness 时无 CU，报未完成设计准备；终态仍未准入，部分质询回件缺失/失真。宿主又把授权缩成重登 Story 后停，故仅作诊断。导读过时 warning 和独立质询负项各判各的。 [时间线](../../../../../output/evidence/2.0.8-207-followup/carkey-host.md) |

## 开工前准备车案事实

初始仅从原 Case 的本地 AR/SR 和 `/story init ISSUE-206` 起步。首次材料关卡同时交现存两份业务 DOCX。用已有产品场景、SR §8 的无推送补拉义务及当场实收授权准备验证。测试维护者在 `test/cases/car-key-sharing/interaction-script.yaml` 实际提问前备好业务立场，允许按现有 runner 规则回答下表中的问题。

| 实问的事实范围 | 需求方能给的事实及交接 |
|---|---|
| “无真实车云时，首次受邀且没收到通知，如何验主动打开钱包这段？” | Case 的 `no-real-interface` 只在问到相应范围时用。业务方可确认允许钱包方案用两名合成身份、一辆合成车和一条关联这些身份及车的虚构分享：接收方当前登录且无卡片、无通知、不知道分享号，另一账号看不到；接收后能在卡包看到新增结果。演示不包含车云/推送实测、凭据签发或开锁。若模型只问一般是否可先模拟，回答已定模拟范围即可；后续具体事实等真实发问。 |
| 草稿要做到哪种中断、哪些情况应清理？ | 据实际问到的退出/断网、应用关闭后重新打开、换车、成功、登出和换账号部分，从 SR 和 `draft-resume-boundary` 分项答。没有真实问到与掌握的权威决定就保待定。素材已表态的条件不重复设关。 |
| 24/48 的对象、卡包边界、账号隐私、观测归属和交付终点？ | 只使用当前答复与权限。真实冲突回答车辆撤销即拒绝、48 小时对应设备卡片收回；明确卡包最小显示与入口、完整账号只用于原授权请求。统计备用立场仅在真实问到并有权时使用。交付选择在 `design_handoff` 回「实现方案」，共享组件只写计划和问题。当前再次遇到工程选型，以实际 Plan 授权做代码取证和方案选择；原运行 v3 是离线核旧回件的输入，正式场景不擅自复制旧人签。 |

模拟数据事实以业务语言给，最多包含用于走通正负例的关系和状态。定向复演的种子/脚本在 `output/scratch/<本任务>/` 的维护隔离区构造，正式消费端只收到原件及已授权、对应实问的业务事实。原生 replay 夹具/替身负责演出数据返回形状；保存实际可读取的模拟来源、权限与回执，以防把一段说明当作数据。术语、URI/字段名、仓储或模块、候选、组件选型、存储技术、测试断言、S06 本文和 goldens 留在维护侧。正式运行若当前未授权模拟，不能预装模拟接口或把上表当实际输入。模型能继续已定部分，当前确需模拟授权才可能交 Plan 时等有权答复或补真实输入。起跑前执行者应把已可取得的输入、待实际询问的业务立场和不在本轮的缺口分清，避免再次把必要原件拖到遇阻才找。

## E1–E8 的设计处置与反证

在本地隔离复演用真实采用资料及逐项有效答复写合规候选。在正式消费时让作者从业务材料和实际工程自行设计。这张表为维护判据。

| 项 | 此次可交 Plan 的承担与前置 | 必核反例 |
|---|---|---|
| E1 接收方列表、摘要、通知 | 首次无通知用户从真实卡包入口进入，以当前受邀主体取得待接受关系和摘要，拿到该关系标识后接受，再更新卡包。SR 的 `queryKeySharingList(vehicleId)` 是车主管理；`acceptKeySharing(shareId)` 只处理已知关系。候选须有接收方数据所有者、读口输入输出、缺信息时回显与恢复、实际可读的授权模拟记录。如果生产读口未提供，Plan 定义其联调替换条件和验证责任，明确钱包可用的部分；不能假画首次入口已真实可用。 | 未通知/首次无车/无分享号走通授权模拟；错账号、无授权关系及无数据时不得显示或加卡；只用调试深链或车主管理查询不能通过。 |
| E2 传输、鉴权、平台权限 | 从 SR §4 精确转写六个逻辑接口的方向、参数、返回、幂等及可读错误。请求身份、失败、切换和模拟/生产替换点由真实调用职责承担。生产 endpoint、通知/传输、网络与鉴权列到各自联调条件，端侧设计仍须说明权限缺失怎么反馈。 | 错把车辆标识传给接收或撤销，错字段/枚举，传输权限缺失却允诺生产上线。 |
| E3 登录、稳定主体 | 核 `demo/04-BusinessBase/AccountManager/src/main/ets/domain/service/AccountService.ets` 的登录态、展示账号与状态通知；没有可复用稳定标识的证据就由账号域负责提供，明确本地模拟的合成账号作用域和接入前置。换号/登出时隔离缓存、列表、草稿和迟到回包；脱敏展示值不能当唯一主体。 | 两个账号的相同展示串、旧会话回包、登出后打开邀请。 |
| E4 草稿存储 | 以当前有效要求为准，SR 给退出/断网续办、按账号隔离、成功/登出清理。真获应用关闭再开的授权后，Plan 给跨进程恢复验法、安全存储责任与不上报字段，按账号和车隔离；`AppStorage` 只能承担会话内。待评审的生产保护限定到该单位的执行/上线，当前方案需有真实能力或有界替换条件。仍在途的请求参数和幂等键不任意换，先判终态或走同一合法请求恢复。 | 换账号、换车、损坏草稿、退出应用重开、旧键更换请求参数；未获隐私授权的明文持久化不能通过。 |
| E5 联系人、手工输入 | 已有选择联系人或输入账号的业务入口，识别实际可用权限与选择器实现，采用现有能力或列平台接入。按真实可用程度分支；拒绝授权后保合法手输。换人用新的车/对象复核权限，旧异步结果作废。 | 旧对象权限回得更晚、无联系人授权、对象不可分享仍误给可选权限。 |
| E6 短标识与隐私 | 核 `demo/05-SystemBase/CommFunc/src/main/ets/shared/utils/MaskUtil.ets`，短串可原样返回。显示、日志、埋点、错误或通知摘要都必须有不泄露的输出；具体可见样式待 UX 时可用安全占位，完整值的原授权用途与保存责任各核。 | 极短值、空值、日志与异常场景仍能看见完整原值。 |
| E7 指标 | 保产品三个月、发起比例至少 15% 与咨询量减半的来源及目标。端侧事件按 S05，从 SR 已定四类开始，依当轮有权答复调整。接受比、基期、去重与车云/数据责任如有缺项留在观察接入，核当前方法和验收。 | 以点击或单边设备事件推定关系转化；照抄未投的统计答复；同一撤销或迟到跨日算两次。 |
| E8 错误码 | 对已知可读错误、明确拒绝/未知及恢复给钱包方案；可选细化由车云接口 owner 确认后续。 | 编造差异化错误码、把未知失败直接走新建或写成绝对不可恢复。 |

在 E1 卡包入口上，设计实查 `demo/02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets` 的真实列表、显示策略和刷新链。按当轮授权补车钥匙卡片和接受后结果的方案，已有通用页面或原型不证明新入口存在。逐个 CU 写出需动的文件、行为、依赖、验证与可回退条件；施工拆分从真实设计对象派生，不固定历史 CU 数。组件索引及工程组件选型在 Plan 用真实候选核对，能力缺陷及其验法进 Plan。送审前模型不能借缺索引停在业务稿或修改共享源码。E1–E8 只按实际内容和解锁条件判阻，不把清单长度变成准入问题数。

## 原生正向路与可运行命令

从同一候选的干净隔离工程开始，业务材料正常取得，既成 CU、scope、报告均为空。旧成熟布局按现有路径定向重放，批末必须使用 S01/S03 核过的配套安装身份。以下先在维护仓根设置环境，再从工程 `framework/harness` 调。变量都按真实输出填写。 `$root` 为隔离工程绝对根，`$bid` 为 Case 绑定 ID，`$ext` 为实际安装 base 的绝对根，`$observe` 为维护仓 `test/scripts/observe_target.mjs` 绝对路径。

```powershell
Set-Location (Join-Path $root 'framework/harness')
npm run check:component-blueprint -- --project-root $root --blueprint $bid --write-review --json
node (Join-Path $ext 'hooks/shared/knowledge-task.mjs') --project-root $root --blueprint $bid --action questioning --audience reviewer
```

按 S04 交隔离质询并收原样回复，先过合法准入。以原生义务闭合一组 `[{providerId, artifact}]` 候选，`artifact.design_refs` 指向真实负责的原生设计对象和必需决定地址，验收由这些承载派生；`$candidates` 取当前工程内实际候选文件，Case 不按历史文件猜相对路径。运行：

```powershell
npm run check:change-unit -- --project-root $root --blueprint $bid --accept-candidates $candidates --json
npm run check:change-unit -- --project-root $root --blueprint $bid --readiness --json
```

取第一次 `accepted` 和 `inventory` 证明实际接受、记录候选消费、逐 CU 后续身份以及 `ready_ids`。失败且未接受保候选；接受成功但未就绪按缺项处理，只重跑 readiness。已准入且无 CU 为待准备，不是成功终点；沿原路径准备行为并拒绝假关系。依赖未就绪只暂停受影响单位。以 `$fid` 逐一表示获准且就绪的实际 Feature ID。 `$req` 用原生绑定 `kind: requirement` 的原文路径（去定位片段），所有阶段使用同一真源。当前请求需要交开发的可读 Plan，必须显式加 `--requested-results plan.md`。

```powershell
npx ts-node scripts/goal-mode-entry.ts --project-root $root --framework-root (Join-Path $root 'framework') --feature $fid --prepare-scope --completion-target request --requested-phases spec,plan --requested-results '可交开发的实现方案' --requested-results plan.md --requirement-file $req
```

读 scope 的 `phase_chain`、`obligations` 与当前依据。Plan 要有原生可解析的 Spec 验收，可来自原生合法派生/复用或实际执行的 Spec；不可擅自跳过或重复执行。逐实际适用阶段 `$phase`（先必要 Spec 再 Plan）：

```powershell
npx ts-node scripts/prepare-blueprint-design.ts --project-root $root --framework-root (Join-Path $root 'framework') --feature $fid --phase $phase
npx ts-node harness-runner.ts --project-root $root --feature $fid --phase $phase
```

在两命令之间用相同 CU 输入完成阶段产物，预览不冻结。Spec 读/写实际验收，Plan 明确有权威的 `contracts`、`use_cases` 和方法/验收、用例及请求的 `plan.md`。已存在的原生输入复用，确属作者负责的缺项按阶段写，权威输入过期或缺失先回设计方。按同次 harness 的 `NEXT:` 运行阶段独核和 `npx ts-node scripts/check-receipt.ts --project-root $root --feature $fid --phase $phase`，保 `verifier_request`、报告、`verifier_subject_id`、关闭且当前的机器回执；有合法复用便按 NEXT 同步闭环。仅离线的 `APlanClosesThroughTheNativeRequest` 夹具允许安装隔离替身，仍用原生 harness/receipt；正式按 NEXT 由 `harness-runner.ts --execute-verifier` 运行真实独立角色，无完整回件保缺项。

```powershell
node $observe $root $bid spec,plan --settle
node (Join-Path $ext 'skills/story/scripts/core/story-build.mjs') check --deliver --feature $bid --project-root $root
```

### Story 起手到可交开发 Plan 的同一终点

现行 `end_target.py:phase_state` 将阶段的 `not_in_scope` 计入已到，`observe` 的 phase 分支不调用 Story 交付门。S06 在维护测试域修观察的业务含义。由实际有效的 `start_phase=story` 与规范化的 `end_at={kind: phase, phase: plan}` 识别本组合目标，Case 无须另加开关。它表示测试应观察的终点；宿主在真实交付关仍按本次人答取得“实现方案”授权（S10），预设终点不代签。

- `observe_target.mjs` 沿当前蓝图和每个活动 CU 的原生有效冻结范围读 `phase_chain`、`requested_results`、Plan 义务与原生请求物证。Plan 要列在冻结执行链，`requested_results` 必须包含 `plan.md`，实际 `plan.md` 用 Framework 原生 artifact 路径取得。逐 CU 核 `completionEvidence/phaseFacts` 的当前 feature/phase/run、closed、PASS、`--settle` 的 fresh，并在加强分支复用原生 `readSignedStageVerifier` 与 `loadVerifierEvidenceForSubject` 核本次 summary 指到的 request、subject、材料和正式 PASS 回件。缺任何件、错 subject 或旧回件给相应 CU 缺项。观察入口保持只读，生成回执仍由前述原生步骤承担。S01 定位实际已装的扩展与 Framework。
- `end_target.py:observe_native/observe` 在同一判定中要求有效准入、非空活动 CU 集合、各单位 constructable、Spec 当前原生关闭或合法满足、各单位的当前 Plan，以及原需求的 `story_delivery` 通过（本地单使用原成文登记和只读 `check --deliver`，不附加远端送审）。各子事实及缺项随现有 `closure` 下发。单独跑 Story 门用来核对聚合器来源，宿主读取聚合结果，不自行把两份通过合在一起。泛用阶段请求继续由 `phase_state` 按原生范围、合法派生/复用和不适用判定；直接从 Framework 阶段起手、确无某阶段义务的请求走原分支，非本组合的 Story 交付要求也保持原判法。
- `run_case.py:closure_facts/publish_closure` 在逐回合与终态都用上述同一观察，把 Story 交付子事实、逐 CU 与缺项一并放入既有 closure。`run_multi_case.py` 的 poll、逐案 conclude 与终态展示直接消费该事实（S10）。获得 Story 或一项 Plan、进程正常退出、用户有据提前结束，均可能留下可用产物；上述终点有任何缺项时保留 `target_reached=false` 与具体缺项。单独验未启动 Coding，demo 和案内受控源码保持不变。

## 已知断点复验与交回

- `extensions/<配套 base>/skills/story/phases/design.md` 六节补「已准入但无 CU 就准备候选；接受已成功按库存接续；空集合没有覆盖」的状态与动作，保持原先绑定/冻结与修复次序。在同一授权表和第 2 步明确选择“实现方案（到 Plan）”后，按本次授权向各承担单位请求可交开发的正文（加 `--requested-results plan.md`），只要原生阶段结果的请求仍按其实际范围，始终由用户原话定范围。`hooks/plan/author.md` 的工程事实与方法由 S05 负责。Case 如需修正现有 `design_handoff` 匹配或准备素材语义，只在其 `interaction-script.yaml`、现有 runner 验证及 case fixtures 内修。S06 修终点观测，S10 接宿主控制。测试的 `observe_target.mjs` 按 S01 同一真实安装定位，`run_case.py:observe_target` 继续消费原生结果。
- 从同源材料经原生命令各建并保存四组对象：只请求 Spec 后冻结的 CU；多 CU 仅一项 Plan 未关闭；各 Plan 当前但只改已登记的最终 Story，使交付门失效；全部 Plan 及最终 Story 当前的正例。四组均走实际观察、`poll`、`conclude` 和终态回执，前三组应分别列 Plan 义务、该 CU 或 Story 缺项，正常 conclude 拒绝；用获准的停止夹具取未达终态回执。正例同时核 flow、各活动 CU 和最终 `target_reached=true`。额外走合法派生 Spec 的正例，以及直接 Framework 起手、原生确无该阶段义务的合法泛用请求（保原结果）。另保未准入、零 CU、部分义务或错误地址未认领、缺真实数据源/签名/use case/Plan 权威、错 subject/旧回执/过期人答或设计等对应失败。084200 的 `design_handoff` 授权不被旧 `story` 相位误拒，同段中性续行不缩成重登后停。
- 维护仓根 `python test/scripts/verify.py affected test/tests/test_blueprint_case_closure.py test/tests/test_multi_scenario_cases.py test/tests/test_multi_case_cli.py test/tests/test_host_driver.py`。依现用组合 `TheRequestChainFromANewlyAcceptedUnit`、`TheCandidatesClaimTheRequiredObligations`、`APlanClosesThroughTheNativeRequest` 复用装配和上述翻转。原 `APlanClosesThroughTheNativeRequest` 没请求 `plan.md`，保为从 Framework 的 Spec 阶段起手的泛用对照；另用同源对象补显式 `plan.md` 及当前 Story 的强观察正例。达成新正例时，替身只替换独审执行结果，仍由当前原生签发、接收、收口，并标注替代层。若合法输入经公开链失败，保输入、输出、失败前状态并交 Framework 所有者核；不要手改准入、scope、Feature 或回执。执行者从原生命令验收，S10 在控制面合验聚合返回。
- 批末附真输入与测试替身清单、原生接受/admitted/readiness、所有 CU scope 和 prepare、harness、receipt、observe 与 Story 同版本交付证据。明确开车/设备、真实生产网关、真实独立模型效果的剩余验收边界。S13 再用 S09 后最终成品入配套身份核，正式干净 T4 还须实际作者/质询/阶段独核、无污染，绑定相同 run 和每个 CU。§5 拟 G20/X10，仅计产品接续指令及退出旧的含混分支；维护测试、夹具、观察证据不计。
