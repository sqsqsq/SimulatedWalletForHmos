---
derived_from:
  artifact: component-blueprint@1
  component_id: WalletForHMOS
  blueprint_id: AR90006
  revision: 2
  source_fingerprint: sha256:7898b5fec94d386d170a3315d5b4cd77f64c46cfcba9ab802127ae791924c83c
  artifact_sha256: sha256:7d7df48d906159711ffdb21cd7312171ce94044a5d6350a60f703cef801bee81
  change_units: []
projection: component-blueprint-review@13
---

# 交通卡自动充值（钱包端）

<a id="design-626c75657072696e743a41523930303036"></a>
> 尚未补写评审说明；正文按当前已有字段展示。

阅读入口：先阅读方案、旅程、关键流程和交付安排；类型、方法、完整分支与验收全文见同文档的[技术与追溯参考](#reference)。

<a id="summary"></a>
## 1 方案摘要

在钱包端为交通卡增加自动充值的签约入口、签约页与管理页：用户选门限与面额、同意免密扣款协议并经支付部件验证后，由交通卡云建立签约关系；此后余额低于门限时，交通卡云判定并创建订单、支付部件按免密协议完成扣款，端侧只展示状态与记录、改档位与关闭。判定、下单与扣款都在服务端，端侧不发起自动充值动作。

<a id="background"></a>
## 2 背景、目标与边界

交通卡余额用尽只有在闸机前才发现，用户被迫在人流中充值，是交通卡投诉最高的场景；问题在触发时机而不是充值操作本身。

**当前问题**：用户没有理由在余额还够时主动打开钱包，手工充值无法解决「想起来充值」这件事；本需求把这件事从用户身上移到已签约系统。

**方案定位**：本单是交通卡自动充值的钱包端承载（SR90006 下唯一的端侧 AR）：签约入口与交互、状态与记录展示、改档位与解约，全量端侧能力；交通卡云的判定与下单、支付部件的免密与扣款、运营配置下发都不属本单。

**目标**：签约用户的闸机余额不足发生率下降到万分之五以下

**成功衡量**：

- 签约用户余额不足发生率 &lt; 0.05%（口径与取数方由产品/数据侧定义，端侧不产出该指标）

**目标**：签约转化率不低于交通卡月活的 8%

**成功衡量**：

- 签约转化率 ≥ 8%（分母为交通卡月活，取数在运营/数据侧）

**本次范围**

- 交通卡详情页的自动充值入口行与状态展示
- 签约页（门限/面额/协议/开启）与免密验证衔接
- 管理页（状态、当前策略、最近记录、改档位、关闭、停用重签）
- 端侧数据层（5 个接口的 Repository 与模型、演示 Mock）
- 免网缓存与签约暂存
- 功能开关的端侧消费
- 阶段定位记录与卡号脱敏展示

**不做什么**

- 门限判定、订单创建与停用（交通卡云），以及免密协议与扣款实现（支付部件）
- 免密协议与扣款实现（支付部件）
- 运营管理台的开关与档位配置页面（属管理台）
- 按日期/行程预约充值、多张卡共用签约、家庭成员代充（RR 第 7 节）
- 余额提醒（RR90007 另单）
- 充值记录按月份筛选与导出（会议 T9：归属未定、导出本期不做）

<a id="terms"></a>
## 3 术语

**交通卡**：交通卡是本部件卡证票券中的一类卡，展示与生命周期管理在 WalletMain；本需求只做它的自动充值签约与管理，不做发卡与扣款

**自动充值**：签约后由交通卡云在余额低于门限时自动完成充值；触发与扣款在服务端，端侧只有签约入口、签约交互与状态展示

**免密扣款**：用户签约时同意的一次授权：之后由系统按条件自动扣款；授权界面与扣款由支付部件承担，钱包不保存支付凭据，单笔上限与所选面额一致

**门限**：触发门限：服务端记录的余额低于该值时才自动充值；档位 5/10/20/30 元，用户签约时单选、签约后可改

<a id="journey"></a>
## 4 用户旅程与界面

### scenario-signup-journey

1. 在交通卡详情页点「自动充值」入口行；卡云确认生效或停用时进管理；确认为未签约才按开关与支付能力展示新签入口；未实名点入口即引导实名。状态未知时提示可重查，暂缓新签
2. 选门限与面额、阅读并勾选免密扣款协议；按钮在勾选后可点；档位来自 getAutoTopupPolicy
3. 在支付验证界面确认开通；支付部件拉起验证并返回授权或取消
4. 无；调用 createAutoTopupContract；已有生效签约时返回既有 contractNo 并转管理页
5. 返回详情页；入口行显示已开启与当前门限面额
6. 进入管理页查看记录、改门限面额或关闭；展示状态与记录；改档位走 update，关闭走 cancel

**未登录/未实名用户**：入口可见，点击即引导实名；成功后进入签约页，有同账号同卡旧选择时回填。演示态以未登录近似未实名；AC-R1 已按 d-acr1 定案，真实实名能力待 g-account-realname

**已有生效签约的用户**：进管理页而不是签约页，不重复签约

### scenario-manage

1. 点入口行或从详情页进入管理页；调用 getAutoTopupStatus 展示状态与记录
2. 修改门限并保存（面额入口待 g-amount-verify 解锁）；只改门限直接 update；面额变更的验证要求待定，解锁前不提供入口
3. 点关闭自动充值并确认；调用 cancelAutoTopupContract，成功后清除缓存
4. 查看停用原因；展示停用横幅与原因并提供重新签约开启

**开关关闭时的已签约用户**：入口仍显示，管理页动作照常

**连续失败被停用的用户**：顶部停用横幅与失败原因，可重新签约

**SectionCard**：未记录

**ActionListItem**：未记录

<a id="solution"></a>
## 5 整体方案

表达自动充值的业务实体、状态与端云操作边界：端侧只有签约入口、签约交互与状态展示，判定与扣款全部在服务端

四个业务实体（AutoTopupPolicy、AutoTopupContract、AutoTopupStatus、AutoTopupRecord）与两个能力（签约、管理）；五个端云操作（getAutoTopupPolicy、createAutoTopupContract、updateAutoTopupContract、getAutoTopupStatus、cancelAutoTopupContract）；签约状态枚举 none/active/disabled，记录结果 success/failed/pending（充值中由云侧补写）。

WalletMain 新增 data/model/auto-topup 五个模型、data/repository/AutoTopupRepository、domain/service/AutoTopupService、domain/service/AutoTopupPaymentVerifier、三个 presentation 页面、shared/constant/AutoTopupConstants 与 AutoTopupChartCodes、资源键；Phone 增加 TransitCardDetailPage、AutoTopupSignupPage、AutoTopupManagePage 三个路由映射；CardPackPage 的卡列表项增加进入详情页。

<a id="flows"></a>
## 6 关键流程

### 签约与建约

用户从交通卡详情页进入签约页，取策略、选档位、经支付部件免密验证后调用建约接口；成功发布已开启状态，验证取消或明确建约失败留在签约页并保留选择；建约结果未知先查询交通卡云，查到生效转管理，未确认继续提示。

1. 自动充值入口行：先按当前 accountId + cardId 查卡云状态。已生效或停用去管理页，确认为未签才按新签条件分流；其他条件满足时未实名点入口即引导实名；未知提示待确认并允许重查
2. 签约页：AutoTopupService.getPolicy(accountId, cardId) 取档位与协议文案；不可签约时按 unsignableReason 给出提示
3. 点「同意并开启」：已完成实名且两档和协议齐备，才拉起免密验证。
4. AutoTopupService.startSignup(draft)：暂存用户所选门限与面额（AutoTopupConstants 键），随后请求支付部件免密验证
5. 验证返回授权：AutoTopupService.createContract(accountId, cardId, agreementNo, thresholdCents, amountCents) → AutoTopupRepository.createContract(...)（演示态由本地 Mock 应答）
6. create 返回 contractNo 且 existed=false：写入免网缓存并发布 publication-contract；签约页关闭回到入口行的已开启态
7. create 返回 contractNo 且 existed=true（该卡已有生效签约）：不新建、不重复提示，直接转管理页并按发布结果刷新
8. create 明确失败：保留选择，提示失败；无响应时提示待确认并重查本卡签约状态，两种情况均不写缓存、不发布

### 管理页状态与改档位、解约

进入管理页取状态与最近记录；改门限调用 update（面额变更的验证要求待定，解锁前面额入口不提供）、关闭调用 cancel；成功后清缓存并发布状态，失败保留原展示值并提示。

1. 管理页 aboutToAppear：AutoTopupService.getStatus(accountId, cardId) → AutoTopupRepository.getStatus(...)
2. 状态渲染：卡云确认 contractStatus=none 后再按开通条件回签约页；active 展示当前策略与记录；disabled 展示停用横幅与原因；查询无结果时提示待确认
3. 改门限：AutoTopupService.updateContract(contractNo, thresholdCents, amountCents)；已定只改门限不需要重新免密验证
4. 改面额：是否需要重新免密验证待定（gap g-amount-verify）；解锁前管理页不提供面额修改入口或置为不可用，待定不实现为已定分支
5. 关闭：AutoTopupService.cancelContract(contractNo) → 成功后清除免网缓存并发布 publication-cancel
6. 任一步失败：保留原展示值并提示，不写缓存、不发布

<a id="data"></a>
## 7 数据与存储

**自动充值签约与状态**：签约关系、当前策略（门限/面额）、最近充值记录与连续失败/停用状态；端侧只读写自己的免网缓存与签约暂存，签约关系本体由交通卡云持久化。

**隔离**：按账号与按卡双重区分（SR 第 3 节）：缓存与暂存的值是按 cardId 的映射，只在当前账号会话内可见；演示工程尚无去标识 accountId，见 gap g-account-id，当前只能以「演示单账号 + 按卡区分 + 退出登录清除」近似。

**有效期**：免网缓存与暂存在账号会话期内有效；退出登录即清除；缓存不参与备份恢复。云侧数据的保留期由交通卡云定义。

**清理**：解约成功后清除缓存；退出登录清除缓存与暂存；系统清除数据后按云侧重新取数。

**安全**：缓存只留 contractNo、门限、面额、状态，不含 agreementNo、卡号与支付参数；记录与页面的卡号用 MaskUtil.maskAccount 生成展示值。工程没有受保护持久化封装，本需求不新增。

<a id="decisions"></a>
## 8 关键取舍

<a id="design-6465636973696f6e3a642d63617272792d77616c6c65746d61696e"></a>
### d-carry-walletmain

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 页面、服务、仓储、常量与埋点登记都放 WalletMain，路由装配放 Phone，不新增模块。|
| 理由 | 交通卡自动充值属于卡证票券在手机上的展示与生命周期管理，工程内对应 feature 面只有 WalletMain；AccountManager 只承载账号域，不放业务页与仓储 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 新建独立的交通卡 feature 模块 | 本工程只有一个 feature 面，新增模块要改架构 DSL 与构建装配，收益不足<br>引入模块集合变更与依赖重签 |
| 把页面与仓储放进 AccountManager | 账号域只承载登录态与档案，不放卡证业务页与仓储<br>破坏账号域职责与层间依赖方向 |

<a id="design-6465636973696f6e3a642d6e6f2d636172642d64657461696c"></a>
### d-no-card-detail

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 新建交通卡详情页承载余额与自动充值入口行，并从卡包列表进入。|
| 理由 | 工程内检索交通卡详情页零命中，交通卡只是卡种枚举；本需求要的入口行必须挂在详情页上，因此新建 TransitCardDetailPage 而不是把入口塞进卡包列表 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 把自动充值入口塞进卡包列表 | 需求写明入口在交通卡详情页、余额行之下、充值记录之上<br>入口状态无法按卡展示，与需求页面归属不符 |

<a id="design-6465636973696f6e3a642d70616765732d726f757465"></a>
### d-pages-route

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 按工程既有三处注册页面：页面文件导出 builder、WalletMain index.ets 导出、Phone navDestinationMap 加名字分支。|
| 理由 | 新增业务页按工程既有三处注册：页面文件导出 builder、WalletMain index.ets 导出、Phone navDestinationMap 加名字分支；不改壳层结构 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 改由 WalletMain 自己持有根 Navigation 或自行创建栈 | 宿主 Phone 持有唯一 Navigation 并在根页 attach 全局栈，业务模块不实现壳<br>破坏宿主导航与 NavPathContext 约定 |

<a id="design-6465636973696f6e3a642d7265706f7369746f72792d6d6f636b"></a>
### d-repository-mock

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 新建 AutoTopupRepository 承载五个接口形状，演示态以本地 Mock 应答；真实联网在云侧联调时替换实现。|
| 理由 | 工程没有 HTTP/RPC 层，数据一律由模块内 Repository 提供；演示态 AutoTopupRepository 以本地 Mock 应答、形状按 SE 转写，真实联网在云侧联调时替换实现，不改上层服务与页面契约 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 直接在页面里写死数据、不建仓储 | 工程既有页面都从 Repository 取数，且接口形状要与 SE 转写一致<br>页面与数据耦合，联调时要重写页面 |

<a id="design-6465636973696f6e3a642d73746f726167652d6b657973"></a>
### d-storage-keys

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 两个 AppStorage 键放 AutoTopupConstants，按 cardId 映射保存，登出由 clearSession 清除；不参与备份恢复。|
| 理由 | AppStorage 键按工程惯例写在所属模块 \*Constants；缓存键 wallet\_auto\_topup\_contract 与暂存键 wallet\_auto\_topup\_draft 放 AutoTopupConstants，退出登录清除、不参与备份恢复 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 用 PersistentStorage 或本地文件持久化缓存 | 工程没有受保护持久化封装，SR 也要求缓存只作免网展示、不参与备份恢复<br>引入未验证的持久化与安全边界 |

<a id="design-6465636973696f6e3a642d7570646174652d636f6e7472616374"></a>
### d-update-contract

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 改门限/面额走 updateAutoTopupContract，原签约关系不断，不走解约重签。|
| 理由 | SR 四个接口里没有改门限/面额的接口，create 遇既有签约只返回原 contractNo；会上陈静给出 updateAutoTopupContract（入参 contractNo、门限、面额，原签约关系不断），王磊定「就加 update，不走解约重签」。本单据此把改档位设计为 update，并登记 SR 同步修订的缺口 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 端侧先 cancel 再 create | 解约重签中间有空窗，刚好余额掉下去就不会充，且要再拉一次免密验证<br>出现不充值的窗口并让用户多做一次验证 |

<a id="design-6465636973696f6e3a642d616d6f756e742d766572696679"></a>
### d-amount-verify

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 只改门限不需要重新免密验证；面额变更的验证要求待定，解锁前面额修改入口不实现。|
| 理由 | 会上只定了「只改门限不涉及额度、不用验证」（14:16）；面额上调是否要重新验证，刘洋说要与风控确认，王磊明确「先别写死」（14:07-14:08）。因此本单不把任何一种口径写成已定：只改门限免验证、面额变更的验证要求保持待定，登记 gap g-amount-verify；解锁前面额修改入口不实现 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 面额变更一律先重新验证 | 下调是否免验证尚未有风控结论，写成已定等于把未决当结论<br>可能让用户做一次无必要的验证 |
| 面额变更一律不验证 | 支付侧说明面额上调要重新验证，会议也没有否掉这一点<br>可能绕过支付部件的单笔额度校验 |

<a id="design-6465636973696f6e3a642d656e7472792d63616c6c2d73697465"></a>
### d-entry-call-site

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 在 CardPackPage 的卡列表项增加进入交通卡详情页的跳转，并把该文件纳入写集。|
| 理由 | 交通卡详情页是新页面，卡包列表是该卡当前唯一可达入口（CardPackPage 只 push 添卡页，卡堆点击只去卡包）；因此在 CardPackPage 的卡列表项增加进入详情页的 push，并把该文件纳入写集，否则旅程起点不可达 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 只注册路由、不改入口页 | 工程内没有 push 详情页的调用点，旅程起点不可达<br>用户无法从产品路径进入签约或管理 |

<a id="design-6465636973696f6e3a642d6372656174652d756e6b6e6f776e2d7265747279"></a>
### d-create-unknown-retry

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 建约明确失败时提示失败并保留选择；超时显示待确认并先查卡云，查得生效转管理，未能确认则保持待确认。协议号有效期和复用条件仍待对端明确。|
| 理由 | 支付验证之后建约明确失败和无响应应分别处理。会议未定协议号有效期或复用条件，卡云的签约查询才是确认该卡是否生效的依据 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 拿同一 agreementNo 自动重试 | 协议号有效期未定，会议要求不按「十分钟可复用」写<br>自动重试可能用失效协议号或撞上已建约，留下重复签约风险 |

<a id="design-6465636973696f6e3a642d7061796d656e742d73696d"></a>
### d-payment-sim

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 支付免密以本地 AutoTopupPaymentVerifier 承接，真实支付部件接入时替换实现。|
| 理由 | 工程内检索支付/免密零命中，没有支付部件能力；演示态以本地 AutoTopupPaymentVerifier 承接"拉起验证并返回授权/取消"，接口形状按 SR（协议文案 + 协议号，返回授权结果），并登记真实支付能力接入缺口。模拟只覆盖本部件内部验证，不能证明真实端到端可达 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 本期不设计支付验证衔接，等真实支付能力接入再设计 | 签约流程必须先拿授权才能建约，缺这一步整条签约链无法验收<br>无法交付签约能力 |

<a id="design-6465636973696f6e3a642d7265616c6e616d652d73696d"></a>
### d-realname-sim

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 演示态以未登录近似未实名：入口可见，点击即引导登录；返回签约页时有本卡旧选择则回填。|
| 理由 | 工程没有实名能力，AccountManager 只有登录态；演示态以未登录作为「未实名」的近似：入口可见，点击即引导登录；返回签约页时按存量草稿回填。真实实名结果由账号能力提供，登记缺口 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 本期自建实名标记与实名流程 | 实名能力归账号能力，本部件自建会造出第二套身份真源<br>越界并引入与账号域冲突的身份状态 |

<a id="design-6465636973696f6e3a642d7377697463682d736f75726365"></a>
### d-switch-source

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 演示态开关用 AutoTopupConstants 静态常量，生产由运营管理台下发，配置不可用按关闭处理。|
| 理由 | 工程的功能开关是 shared/constant/\*Constants 的 static readonly 布尔；演示态用 AutoTopupConstants.AUTO\_TOPUP\_SIGNUP\_ENTRY\_ENABLED 承接，生产由运营管理台下发（SR 第 1 节），配置不可用按关闭处理 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 本期自建开关配置中心或远程配置拉取 | 配置下发归运营管理台，工程也没有远程配置能力<br>越界并引入未验证的配置通道 |

<a id="design-6465636973696f6e3a642d7265736f7572636573"></a>
### d-resources

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 新增文案按中文原文检索后复用或新增，图标只用系统符号与既有颜色资源，不引入新图片。|
| 理由 | 新增文案按中文原文检索既有资源后决定复用或新增，新增键定义在 WalletMain 的 base/zh\_CN/en\_US string.json；图标只用 sys.symbol 既有符号与既有 color/float 键，不引入新图片 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 为自动充值单独引入一套图标与配色 | 产品要求沿用交通卡详情页现有样式、不新增控件类型<br>视觉不一致且增加包体 |

<a id="design-6465636973696f6e3a642d61637231"></a>
### d-acr1

| 关切 | 结论 |
| --- | --- |
| 选了什么 | AC-R1 按签约情形表口径：未实名用户入口可见，点击即引导实名，实名成功后回签约页，有本卡既有选择时继续保留。|
| 理由 | 需求方 2026-12-04 确认按 9 月 3 日会上口径：未实名用户能看到入口，点击入口即引导实名，完成实名前不能签约；AC-R1「看不到入口」是 v0.3 遗留。本单验收按情形表，BD-2 承接该分支 |

被否方案：

| 方案 | 被否理由/缺陷 |
| --- | --- |
| 维持已归档 RR v1.0 的 AC-R1（未实名用户看不到入口）| 需求方 2026-12-04 明确按会上口径，并指出该句是 v0.3 遗留<br>与签约情形表和会上的用户路径冲突 |

<a id="design-6465636973696f6e3a642d656e7472792d7669736962696c697479"></a>
### d-entry-visibility

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 开关关闭时已签约用户入口仍显示、点进去进管理页，记录/改档位/关闭照常（AC-5）。|
| 理由 | 需求方 2026-12-04 确认：开关只管新签约；已签约用户入口仍显示，点进去进管理页，记录、改档位、关闭照常。这条写入本单验收（AC-5），RR 正文未写，以本决定为准 |

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a642d61677265656d656e742d74657874"></a>
### d-agreement-text

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 协议文案由云侧 agreementText 下发、端侧原样展示，并须写明「单日最多充 300 元」（AC-11）。|
| 理由 | RR90006 v1.1 调整本期单日上限，替代初段保留 200 元的安排；协议文案里写明「单日最多充 300 元」，由云侧 agreementText 下发、端侧原样展示，验收检查这一点（AC-11）|

被否方案：

未记录；不推测被否选择。

<a id="design-6465636973696f6e3a642d7465726d2d6d6f64756c6573"></a>
### d-term-modules

| 关切 | 结论 |
| --- | --- |
| 选了什么 | 四个术语的业务含义按需求方确认；模块归属按现有工程结构定为 WalletMain，待术语台账刷新时登记（gap g-term-modules）。|
| 理由 | 四个业务术语的业务含义由需求方 2026-12-04 确认（按材料里的用法）；模块归属不是需求方的业务裁决，按现有工程结构定为 WalletMain（catalog：卡包/添卡/首页/我的与 feature 内仓储都在该模块），待 glossary 刷新时登记（gap g-term-modules）|

被否方案：

未记录；不推测被否选择。

<a id="recovery"></a>
## 9 失败与恢复

### 签约与建约

**处理**：取策略失败：页面提示不可签约并保留入口（不落签约页）；免密验证取消或失败：留在签约页、不建约、选择保留；验证通过但 create 明确失败：提示签约失败、保留选择。是否能再次办理以及凭据复用条件待支付和卡云约定；create 超时或无响应：提示结果待确认，只重查本卡状态；确认为生效则进管理，无法确认时保持待确认；建约成功但写缓存失败：不影响签约结果，下次进入以云侧查询为准

**重试**：验证取消或明确失败按各自结果处理；建约结果未知时只重查云侧状态，不自动建约、不复用 agreementNo

**进程重建**：缓存是 AppStorage 内存投影、不跨进程存活；进程重建后按当前账号与卡调用 getAutoTopupStatus 重新取数；查询失败时提示状态待确认，允许重查。上次副本只能供参考；卡云确认未签前不开放新签

### 管理页状态与改档位、解约

**处理**：取状态失败：上次缓存仅作参考并提示重查；改门限明确失败：保留原值并提示；改门限或解约超时/无响应：结果未确认，不宣称云侧未变，重新进入管理页以 getAutoTopupStatus 为准（幂等由云侧定义，见 gap g-update-sr-sync）；停用态只读展示原因与重签入口

**重试**：明确失败由用户重新提交；结果未确认不自动重试，先重新进入页面查询云侧状态再决定

**进程重建**：AppStorage 不跨进程：进程重建后重新进入管理页以 getAutoTopupStatus 的结果为准并回填缓存；查询失败展示状态待确认，可重查

边界验收：[BD-1](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d31)；[BD-77](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d3737)；[BD-2](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d32)；[BD-3](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d33)。

边界验收：[BD-5](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d35)；[BD-4](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d34)；[BD-6](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d36)。

<a id="quality"></a>
## 10 质量与安全

**兼容性**：首次接入五个接口，新增字段端侧忽略、既有字段含义不变，不删除旧字段

**安全隐私**：卡号只在展示处脱敏；日志与事件不含卡号、金额明细与支付参数；缓存与暂存按账号隔离并随退出登录清除

**UX 一致性**：新页面在多形态设备与 RTL 下不出错位：方向性间距与对齐用 start/end

**可观测性**：签约与管理六个统计点按项目 Chart/VOC 入口结算，描述带定位信息；不重复记录、不新增与需求无关的统计点位

**资源**：先复用既有字符串与系统图标，确需新增的中英文齐备并跟踪翻译回稿

**性能与功耗**：接口调用只在页面进入与用户动作时发生，无定时任务与轮询；不新增 SDK 依赖

<a id="delivery"></a>
## 11 施工与上线

尚未拆分。

### 文件与目录

```text
├── 01-Product/Phone/src/main/ets/pages/
│   └── index.ets
└── 02-Feature/WalletMain/src/main/
    ├── ets/
    │   ├── data/
    │   │   ├── model/auto-topup/
    │   │   │   ├── AutoTopupContract.ets
    │   │   │   ├── AutoTopupDraft.ets
    │   │   │   ├── AutoTopupPolicy.ets
    │   │   │   ├── AutoTopupRecord.ets
    │   │   │   ├── AutoTopupStatus.ets
    │   │   │   └── AutoTopupVerifyResult.ets
    │   │   └── repository/
    │   │       └── AutoTopupRepository.ets
    │   ├── domain/service/
    │   │   ├── AutoTopupPaymentVerifier.ets
    │   │   └── AutoTopupService.ets
    │   ├── index.ets
    │   ├── presentation/pages/
    │   │   ├── AutoTopupManagePage.ets
    │   │   ├── AutoTopupSignupPage.ets
    │   │   ├── CardPackPage.ets
    │   │   ├── MineTabPage.ets
    │   │   └── TransitCardDetailPage.ets
    │   └── shared/constant/
    │       ├── AutoTopupChartCodes.ets
    │       └── AutoTopupConstants.ets
    └── resources/
        ├── base/element/
        │   └── string.json
        └── en_US/element/
            └── string.json
```

| 上线顺序 | 交付单元 | 配套前提 | 说明 |
| --- | --- | --- | --- |
| 1 | WalletMain | 无 | 签约与建约、管理页状态与解约先联调；本工程以本地 Mock 应答 |
| 2 | 外部前提：交通卡云接口与运营管理台配置 | WalletMain | 外部方按 SR 第 5 节同版本上线开关与档位配置、并开放接口；本单不交付管理台页面。先联调策略与创建，再开放状态查询与解约 |

| 配套方 | 协同关系 |
| --- | --- |
| 交通卡云（SR90006）| 五个接口的权威、判定与订单创建、停用在交通卡云；扣款由支付部件按协议完成；端侧只在页面进入与用户动作时调用 |
| 支付部件 | 免密验证界面与会话由支付部件拉起；钱包只把协议文案与协议号交出去，拿回授权结果，不保存支付凭据 |
| 账号能力 | 登录态与实名结果由账号能力提供；本工程 AccountManager 只有登录态 |

<a id="acceptance"></a>
## 12 验收

### auto-topup-signup

功能结果：[AC-1](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d31)；[AC-2](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d32)；[AC-3](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d33)；[AC-4](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d34)；[AC-5](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d35)；[AC-11](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d3131)。

失败与边界：[BD-1](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d31)；[BD-77](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d3737)；[BD-2](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d32)；[BD-3](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d33)。

### auto-topup-manage

功能结果：[AC-6](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d36)；[AC-7](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d37)；[AC-8](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d38)；[AC-9](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d39)；[AC-10](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d3130)。

失败与边界：[BD-5](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d35)；[BD-4](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d34)；[BD-6](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d36)。

### 签约与建约

功能结果：[AC-15](#design-616363657074616e63653a766965773a72756e74696d652f666c6f773a666c6f772d7369676e75702f63726974657269613a41432d3135)。

### d-signup-page

功能结果：[AC-18](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d706167652f63726974657269613a41432d3138)。

### d-service

功能结果：[AC-12](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f63726974657269613a41432d3132)。

### d-chart-codes

功能结果：[AC-13](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f6465732f63726974657269613a41432d3133)。

### d-repository

功能结果：[AC-17](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f72792f63726974657269613a41432d3137)。

### d-storage

功能结果：[AC-16](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d73746f726167652f63726974657269613a41432d3136)。

### d-resources

功能结果：[AC-14](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d7265736f75726365732f63726974657269613a41432d3134)。

<a id="questions"></a>
## 13 待补问题

### 必须关注的评审问题

- g-account-id 未解除前，多账号隔离只有演示单账号近似
- 支付免密与实名均以本地模拟/登录态近似，真实端到端未验证
- recentRecords 缺失败原因字段，管理页失败原因展示依赖云侧补字段

### 缺口及当前状态

| 问题 | 状态 | 责任方 | 解除条件 |
| --- | --- | --- | --- |
| [g-records-failure-reason](#design-6761703a672d7265636f7264732d6661696c7572652d726561736f6e) | 待决 | 交通卡云（SR90006 设计方）| 云侧在 recentRecords 里给出失败原因字段（或确认 result 携带原因），SR 同步修订；在此之前记录行无法按 RR 展示失败原因 |
| [g-account-id](#design-6761703a672d6163636f756e742d6964) | 待决 | 账号能力（AccountManager 上游）| 账号能力提供稳定的去标识 accountId（或确认隔离键的合法来源）；在此之前缓存与暂存的账号隔离只能用演示单账号近似，不能证明多账号隔离 |
| [g-account-realname](#design-6761703a672d6163636f756e742d7265616c6e616d65) | 待决 | 账号能力 | 账号能力提供实名结果接口后，用真实实名替换未登录近似，并复核 AC-R8 与 BD-2 |
| [g-payment-capability](#design-6761703a672d7061796d656e742d6361706162696c697479) | 待决 | 支付部件（刘洋）| 支付部件免密能力可用并给出接入方式；在此之前演示态只用本地模拟，不声明真实端到端可达 |
| [g-create-outcome](#design-6761703a672d6372656174652d6f7574636f6d65) | 待决 | 支付部件（刘洋）+ 交通卡云（陈静）| 两边对齐协议号有效期与可复用性；若确认可复用，再评估在失败重试中复用同一 agreementNo，避免用户重复走验证 |
| [g-amount-verify](#design-6761703a672d616d6f756e742d766572696679) | 待决 | 支付（刘洋）+ 风控 | 确认面额变更（上调/下调）是否要重新免密验证，并确认验证时如何把新面额作为单笔额度交给支付部件（验证入参、额度更新责任、取消/失败返回）；解锁前面额修改入口不实现 |
| [g-update-sr-sync](#design-6761703a672d7570646174652d73722d73796e63) | 待决 | 交通卡云（陈静）| SR 补上 updateAutoTopupContract（入参、返回、错误结构、幂等）；蓝图契约先按会议确认的签名转写 |
| [g-cu-split](#design-6761703a672d63752d73706c6974) | 待决 | 钱包开发负责人 | 确认 SR 第 2 节两份端侧能力（策略查询与创建签约 / 状态查询与解约）的施工拆分与先后；本设计两份都设计，不删任何一份 |
| [g-term-modules](#design-6761703a672d7465726d2d6d6f64756c6573) | 待决 | 研发（术语台账维护）| 研发按现有工程结构确认四个术语的模块归属并写入 doc/glossary.yaml；确认前本单沿用 catalog 的 WalletMain 归属，业务含义已由需求方确认（人工答复-v2 Q4）|
| [g-component-assets](#design-6761703a672d636f6d706f6e656e742d617373657473) | 待决 | 组件资产策展人（component-catalog-bootstrap）| 工程建立 doc/component-index.yaml 与策划卡后，按五级选型复核本单复用 CommUI 组件与自建页面的取舍 |


<a id="reference"></a>
## 技术与追溯参考

部件 WalletForHMOS · 蓝图 AR90006 · revision 2 · 准入 通过

本文根据 canonical 蓝图与当前施工单元确定性生成，文首保留精确来源身份。是否通过设计交接见 readiness；施工授权、映射与完成结论由原责任阶段确认。可选说明缺失或过期不改变这些结论。

参考保留全部声明；不从名称、目录或数组顺序推断调用、依赖与未声明存储设计。正文的验收链接按来源目标与条目编号定位。

### A 字段与类型

<a id="review-summary-details"></a>
#### 原概述与目标

| 关切 | 设计说明 |
| --- | --- |
| 背景 | 交通卡余额用尽只有在闸机前才发现，用户被迫在人流中充值，是交通卡投诉最高的场景；问题在触发时机而不是充值操作本身。 |
| 问题 | 用户没有理由在余额还够时主动打开钱包，手工充值无法解决「想起来充值」这件事；本需求把这件事从用户身上移到已签约系统。 |
| 本次改变 | 在钱包端为交通卡增加自动充值的签约入口、签约页与管理页：用户选门限与面额、同意免密扣款协议并经支付部件验证后，由交通卡云建立签约关系；此后余额低于门限时，交通卡云判定并创建订单、支付部件按免密协议完成扣款，端侧只展示状态与记录、改档位与关闭。判定、下单与扣款都在服务端，端侧不发起自动充值动作。 |
| 整体定位 | 本单是交通卡自动充值的钱包端承载（SR90006 下唯一的端侧 AR）：签约入口与交互、状态与记录展示、改档位与解约，全量端侧能力；交通卡云的判定与下单、支付部件的免密与扣款、运营配置下发都不属本单。 |
| 范围 | 交通卡详情页的自动充值入口行与状态展示；签约页（门限/面额/协议/开启）与免密验证衔接；管理页（状态、当前策略、最近记录、改档位、关闭、停用重签）；端侧数据层（5 个接口的 Repository 与模型、演示 Mock）；免网缓存与签约暂存；功能开关的端侧消费；阶段定位记录与卡号脱敏展示 |
| 不做什么 | 门限判定、订单创建与停用（交通卡云），以及免密协议与扣款实现（支付部件）；免密协议与扣款实现（支付部件）；运营管理台的开关与档位配置页面（属管理台）；按日期/行程预约充值、多张卡共用签约、家庭成员代充（RR 第 7 节）；余额提醒（RR90007 另单）；充值记录按月份筛选与导出（会议 T9：归属未定、导出本期不做） |

| 目标 | 目标说明 | 成功衡量 |
| --- | --- | --- |
| G1 | 签约用户的闸机余额不足发生率下降到万分之五以下 | 签约用户余额不足发生率 &lt; 0.05%（口径与取数方由产品/数据侧定义，端侧不产出该指标） |
| G2 | 签约转化率不低于交通卡月活的 8% | 签约转化率 ≥ 8%（分母为交通卡月活，取数在运营/数据侧） |

<a id="review-terms"></a>
#### 完整术语

| 术语 | 含义 | 模块 | 易混项 | 确认依据 |
| --- | --- | --- | --- | --- |
| 交通卡 | 交通卡是本部件卡证票券中的一类卡，展示与生命周期管理在 WalletMain；本需求只做它的自动充值签约与管理，不做发卡与扣款 | WalletMain | 银行卡；门禁卡；车钥匙 | doc/module-catalog.yaml |
| 自动充值 | 签约后由交通卡云在余额低于门限时自动完成充值；触发与扣款在服务端，端侧只有签约入口、签约交互与状态展示 | WalletMain | 余额提醒；手工充值 | doc/module-catalog.yaml |
| 免密扣款 | 用户签约时同意的一次授权：之后由系统按条件自动扣款；授权界面与扣款由支付部件承担，钱包不保存支付凭据，单笔上限与所选面额一致 | WalletMain | 手工支付；余额提醒 | doc/module-catalog.yaml |
| 门限 | 触发门限：服务端记录的余额低于该值时才自动充值；档位 5/10/20/30 元，用户签约时单选、签约后可改 | WalletMain | 单日上限；面额 | doc/module-catalog.yaml |

#### 必须关注的评审问题

见正文[必须关注的评审问题](#questions)。

#### 领域模型、字段与枚举

<a id="design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f707570506f6c696379"></a>
内容承载于：[d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365) · 契约设计

#### AutoTopupPolicy · model

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupPolicy.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| signable | boolean | 是 |
| unsignableReason | string | 否 |
| thresholdOptionsCents | number\[\] | 是 |
| amountOptionsCents | number\[\] | 是 |
| dailyLimitCents | number | 是 |
| agreementText | string | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f707570436f6e7472616374"></a>


#### AutoTopupContract · model

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupContract.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| contractNo | string | 是 |
| thresholdCents | number | 是 |
| amountCents | number | 是 |
| contractStatus | AutoTopupContractStatus | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f707570537461747573"></a>


#### AutoTopupStatus · model

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupStatus.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| contractStatus | AutoTopupContractStatus | 是 |
| contractNo | string | 否 |
| thresholdCents | number | 否 |
| amountCents | number | 否 |
| records | AutoTopupRecord\[\] | 是 |
| consecutiveFailures | number | 是 |
| disabledReason | string | 否 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f7075705265636f7264"></a>


#### AutoTopupRecord · model

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupRecord.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| time | string | 是 |
| amountCents | number | 是 |
| result | AutoTopupRecordResult | 是 |
| failReason | string | 否 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f7075704472616674"></a>


#### AutoTopupDraft · model

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupDraft.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| thresholdCents | number | 是 |
| amountCents | number | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d76657269666965722f4175746f546f707570566572696679526573756c74"></a>
内容承载于：[d-payment-verifier](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d7665726966696572) · 契约设计

#### AutoTopupVerifyResult · model

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupVerifyResult.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| status | AutoTopupVerifyStatus | 是 |
| agreementNo | string | 否 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f6465732f4175746f546f7075704368617274436f646573"></a>
内容承载于：[d-chart-codes](#design-766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f646573) · 契约设计

#### AutoTopupChartCodes · constant

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/shared/constant/AutoTopupChartCodes.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| FLOW\_AUTO\_TOPUP | string | 是 |
| STEP\_GET\_POLICY | string | 是 |
| STEP\_VERIFY | string | 是 |
| STEP\_CREATE | string | 是 |
| STEP\_GET\_STATUS | string | 是 |
| STEP\_UPDATE | string | 是 |
| STEP\_CANCEL | string | 是 |
| CODE\_POLICY\_SIGNABLE | string | 是 |
| CODE\_POLICY\_UNSIGNABLE | string | 是 |
| CODE\_POLICY\_FAIL | string | 是 |
| CODE\_VERIFY\_OK | string | 是 |
| CODE\_VERIFY\_CANCEL | string | 是 |
| CODE\_VERIFY\_FAIL | string | 是 |
| CODE\_CREATE\_NEW | string | 是 |
| CODE\_CREATE\_EXISTED | string | 是 |
| CODE\_CREATE\_FAIL | string | 是 |
| CODE\_CREATE\_UNKNOWN | string | 是 |
| CODE\_STATUS\_OK | string | 是 |
| CODE\_STATUS\_FAIL | string | 是 |
| CODE\_UPDATE\_OK | string | 是 |
| CODE\_UPDATE\_FAIL | string | 是 |
| CODE\_CANCEL\_OK | string | 是 |
| CODE\_CANCEL\_FAIL | string | 是 |
| CODE\_UPDATE\_UNKNOWN | string | 是 |
| CODE\_CANCEL\_UNKNOWN | string | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

<a id="design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d73746f726167652f4175746f546f707570436f6e7374616e7473"></a>
内容承载于：[d-storage](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73746f72616765) · 契约设计

#### AutoTopupConstants · constant

模块 未记录；文件 02-Feature/WalletMain/src/main/ets/shared/constant/AutoTopupConstants.ets

| 字段 | 类型 | 必需 |
| --- | --- | --- |
| STORAGE\_AUTO\_TOPUP\_CONTRACT | string | 是 |
| STORAGE\_AUTO\_TOPUP\_DRAFT | string | 是 |
| AUTO\_TOPUP\_SIGNUP\_ENTRY\_ENABLED | boolean | 是 |

未记录：可空；默认值；约束/说明；补充约束；验证引用；来源。

### B 接口与存储明细

#### 本部件实际消费或提供的操作与 DTO

<a id="design-636f6e74726163743a6175746f2d746f7075702d706f6c696379"></a>
#### auto-topup-policy

操作：getAutoTopupPolicy · 1.0 · request；责任方 交通卡云（SR90006 设计方）；需要方 签约页展示与可签约性判定

<a id="design-64746f3a6175746f2d746f7075702d706f6c6963792f726571756573745f64746f"></a>
**请求 DTO：policy-request**

来源：[policy-request](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-request)
验证引用：view:logical/node:auto-topup-signup

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 |
| --- | --- | --- | --- | --- | --- |
| accountId | string | 是 | 否 | 去标识账号；端侧以本账号上下文取得，不使用展示用脱敏串 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-request/fields/0 |
| cardId | string | 是 | 否 | 卡片标识；交通卡详情页当前卡片 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-request/fields/1 |

未记录：默认值；约束；验证引用。

<a id="design-64746f3a6175746f2d746f7075702d706f6c6963792f726573706f6e73655f64746f"></a>
**响应 DTO：policy-response**

来源：[policy-response](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-response)
验证引用：view:logical/node:auto-topup-signup

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 |
| --- | --- | --- | --- | --- | --- |
| signable | boolean | 是 | 否 | 是否可签约；false 时不拉起免密协议 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-response/fields/0 |
| unsignableReason | string | 是 | 是 | 不可签约原因（如未实名）；可签约时为空 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-response/fields/1 |
| thresholdOptions | int\[\] | 是 | 否 | 门限档位（分） | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-response/fields/2 |
| amountOptions | int\[\] | 是 | 否 | 面额档位（分） | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-response/fields/3 |
| dailyLimit | int | 是 | 否 | 单日限额（分） | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-response/fields/4 |
| agreementText | string | 是 | 否 | 协议文案，端侧原样展示 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/policy-response/fields/5 |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| m-policy-account | 直接映射 | accountId | AutoTopupRequest.accountId | 原样透传去标识账号 |
| m-policy-card | 直接映射 | cardId | AutoTopupRequest.cardId | 原样透传当前卡片标识 |
| m-policy-signable | 直接映射 | signable | AutoTopupPolicy.signable | 布尔原样；false 时不拉起免密协议 |
| m-policy-reason | 直接映射 | unsignableReason | AutoTopupPolicy.unsignableReason | 可空，缺失按无原因 |
| m-policy-thresholds | 直接映射 | thresholdOptions | AutoTopupPolicy.thresholdOptionsCents | 分整数数组原样 |
| m-policy-amounts | 直接映射 | amountOptions | AutoTopupPolicy.amountOptionsCents | 分整数数组原样 |
| m-policy-daily | 直接映射 | dailyLimit | AutoTopupPolicy.dailyLimitCents | 分整数原样；签约页说明文案由端侧格式化 |
| m-policy-agreement | 直接映射 | agreementText | AutoTopupPolicy.agreementText | 协议文案原样展示，不拼接 |

错误：无；unavailable：SR 只写「各接口失败时返回卡云统一错误结构（错误码 + 可读信息），本需求不新增错误码」，未给错误码集合与可读信息取值
来源：[get-policy](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/errors/get-policy)
验证：view:logical/node:auto-topup-signup
幂等：只读查询，不产生写；按 accountId + cardId 幂等
来源：[get-policy](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/idempotency/get-policy)
验证：view:logical/node:auto-topup-signup
非功能要求：金额一律以「分」为单位的整数；签名策略不可用时按不可签约处理（SR 第 4 节）
来源：[get-policy](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/nfr/get-policy)
验证：view:logical/node:auto-topup-signup

未记录：默认值；约束；验证引用。

<a id="design-636f6e74726163743a6175746f2d746f7075702d637265617465"></a>
#### auto-topup-create

操作：createAutoTopupContract · 1.0 · request；责任方 交通卡云（SR90006 设计方）；需要方 签约建约与复用既有签约

<a id="design-64746f3a6175746f2d746f7075702d6372656174652f726571756573745f64746f"></a>
**请求 DTO：create-request**

来源：[create-request](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/create-request)
验证引用：view:logical/node:auto-topup-signup

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 |
| --- | --- | --- | --- | --- | --- |
| accountId | string | 是 | 否 | 去标识账号 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/create-request/fields/0 |
| cardId | string | 是 | 否 | 卡片标识 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/create-request/fields/1 |
| agreementNo | string | 是 | 否 | 支付部件返回的协议号；端侧只透传、不持久化 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/create-request/fields/2 |
| threshold | int | 是 | 否 | 门限（分） | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/create-request/fields/3 |
| amount | int | 是 | 否 | 面额（分）；免密单笔上限与之相同 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/create-request/fields/4 |

未记录：默认值；约束；验证引用。

<a id="design-64746f3a6175746f2d746f7075702d6372656174652f726573706f6e73655f64746f"></a>
**响应 DTO：create-response**

来源：[create-response](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/create-response)
验证引用：view:logical/node:auto-topup-signup

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 |
| --- | --- | --- | --- | --- | --- |
| contractNo | string | 是 | 否 | 签约号 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/create-response/fields/0 |
| existed | boolean | 是 | 否 | 是否为既有生效签约；true 时没有新建 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/create-response/fields/1 |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| m-create-account | 直接映射 | accountId | AutoTopupRequest.accountId | 原样透传 |
| m-create-card | 直接映射 | cardId | AutoTopupRequest.cardId | 原样透传 |
| m-create-agreement | 直接映射 | agreementNo | AutoTopupRequest.agreementNo | 只透传内存值，不写入缓存或暂存 |
| m-create-threshold | 直接映射 | threshold | AutoTopupDraft.thresholdCents | 用户所选门限（分） |
| m-create-amount | 直接映射 | amount | AutoTopupDraft.amountCents | 用户所选面额（分） |
| m-create-no | 直接映射 | contractNo | AutoTopupContract.contractNo | 签约号；写入免网缓存 |
| m-create-existed | 直接映射 | existed | AutoTopupSignupResult.existed | true 时转管理页，不提示新建成功 |

错误：无；unavailable：同上：SR 未给 createAutoTopupContract 的错误码与可读信息取值
来源：[create-contract](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/errors/create-contract)
验证：view:logical/node:auto-topup-signup
幂等：以「卡片 + 生效状态」判重：同一卡片已有生效签约时返回既有 contractNo（existed=true），不重复建立
来源：[create-contract](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/idempotency/create-contract)
验证：view:logical/node:auto-topup-signup
非功能要求：金额以分为单位；agreementNo 只透传，不在钱包持久化；创建前必须先拿到用户本人的授权（免密验证通过）
来源：[create-contract](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/nfr/create-contract)
验证：view:logical/node:auto-topup-signup

未记录：默认值；约束；验证引用。

<a id="design-636f6e74726163743a6175746f2d746f7075702d757064617465"></a>
#### auto-topup-update

操作：updateAutoTopupContract · 1.0 · request；责任方 交通卡云（会议确认，SR 待补）；需要方 管理页改门限与面额

<a id="design-64746f3a6175746f2d746f7075702d7570646174652f726571756573745f64746f"></a>
**请求 DTO：update-request**

来源：[update-request](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/update-request)
验证引用：view:logical/node:auto-topup-manage

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 |
| --- | --- | --- | --- | --- | --- |
| contractNo | string | 是 | 否 | 既有签约号 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/update-request/fields/0 |
| threshold | int | 是 | 否 | 新门限（分） | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/update-request/fields/1 |
| amount | int | 是 | 否 | 新面额（分） | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/update-request/fields/2 |

未记录：默认值；约束；验证引用。

<a id="design-64746f3a6175746f2d746f7075702d7570646174652f726573706f6e73655f64746f"></a>
**响应 DTO：update-response**

来源：[update-response](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/update-response)
验证引用：view:logical/node:auto-topup-manage

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| m-update-no | 直接映射 | contractNo | AutoTopupContract.contractNo | 既有签约号 |
| m-update-threshold | 直接映射 | threshold | AutoTopupDraft.thresholdCents | 新门限（分） |
| m-update-amount | 直接映射 | amount | AutoTopupDraft.amountCents | 新面额（分） |
| m-update-ack | default | 无 | AutoTopupContract.contractNo | 响应字段 SD 未给：端侧保留原 contractNo，并在随后 getAutoTopupStatus 查询确认新值生效 |

错误：无；unavailable：会议只确认了入参与「原签约关系不断」，未给错误码；SD 正文尚无该接口
来源：[update-contract](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/errors/update-contract)
验证：view:logical/node:auto-topup-manage
幂等：按 contractNo 更新门限与面额，原签约关系不断；SD 未写幂等约定，端侧以随后的 getAutoTopupStatus 查询确认生效值
来源：[update-contract](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/idempotency/update-contract)
验证：view:logical/node:auto-topup-manage
非功能要求：金额以分为单位；原签约关系不断，不产生解约空窗
来源：[update-contract](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/nfr/update-contract)
验证：view:logical/node:auto-topup-manage

<a id="design-636f6e74726163743a6175746f2d746f7075702d737461747573"></a>
#### auto-topup-status

操作：getAutoTopupStatus · 1.0 · request；责任方 交通卡云（SR90006 设计方）；需要方 管理页状态与最近记录展示

<a id="design-64746f3a6175746f2d746f7075702d7374617475732f726571756573745f64746f"></a>
**请求 DTO：status-request**

来源：[status-request](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-request)
验证引用：view:logical/node:auto-topup-manage

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 |
| --- | --- | --- | --- | --- | --- |
| accountId | string | 是 | 否 | 去标识账号 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-request/fields/0 |
| cardId | string | 是 | 否 | 卡片标识 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-request/fields/1 |

未记录：默认值；约束；验证引用。

<a id="design-64746f3a6175746f2d746f7075702d7374617475732f726573706f6e73655f64746f"></a>
**响应 DTO：status-response**

来源：[status-response](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-response)
验证引用：view:logical/node:auto-topup-manage

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 |
| --- | --- | --- | --- | --- | --- |
| contractStatus | string | 是 | 否 | none / active / disabled | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-response/fields/0 |
| contractNo | string | 是 | 是 | 未签约时为空 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-response/fields/1 |
| threshold | int | 是 | 是 | 当前门限（分），未签约时为空 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-response/fields/2 |
| amount | int | 是 | 是 | 当前面额（分），未签约时为空 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-response/fields/3 |
| recentRecords | object\[\] | 是 | 否 | 最近记录，可为空列表；每项含 time、amount、result | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-response/fields/4 |
| consecutiveFailures | int | 是 | 否 | 连续扣款失败次数 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-response/fields/5 |
| disabledReason | string | 是 | 是 | 停用原因，未停用时为空 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/status-response/fields/6 |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| m-status-account | 直接映射 | accountId | AutoTopupRequest.accountId | 原样透传 |
| m-status-card | 直接映射 | cardId | AutoTopupRequest.cardId | 原样透传 |
| m-status-state | 直接映射 | contractStatus | AutoTopupStatus.contractStatus | 仅当卡云明确返回 none/active/disabled 时映射页面状态；无结果时钱包提示状态待确认 |
| m-status-no | 直接映射 | contractNo | AutoTopupContract.contractNo | 可空，写入免网缓存 |
| m-status-threshold | 推导映射 | threshold | AutoTopupStatus.thresholdCents | 可空：分原样落到状态，页面与缓存用它展示当前门限 |
| m-status-amount | 推导映射 | amount | AutoTopupStatus.amountCents | 可空：分原样落到状态，页面与缓存用它展示当前面额 |
| m-status-records | 推导映射 | recentRecords | AutoTopupStatus.records | 逐项取 time/amount/result；金额分转元展示 |
| m-status-failures | 直接映射 | consecutiveFailures | AutoTopupStatus.consecutiveFailures | 整数原样，用于展示连续失败次数 |
| m-status-disabled | 直接映射 | disabledReason | AutoTopupStatus.disabledReason | 停用横幅文案来源；可空 |

错误：无；unavailable：同上：SR 未给 getAutoTopupStatus 的错误码与可读信息取值
来源：[get-status](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/errors/get-status)
验证：view:logical/node:auto-topup-manage
幂等：只读查询，不产生写；按 contractNo / accountId + cardId 幂等
来源：[get-status](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/idempotency/get-status)
验证：view:logical/node:auto-topup-manage
非功能要求：缓存 wallet\_auto\_topup\_contract 仅用于免网展示，缺失时以云侧查询为准（SR 第 3 节）
来源：[get-status](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/nfr/get-status)
验证：view:logical/node:auto-topup-manage

未记录：默认值；约束；验证引用。

<a id="design-636f6e74726163743a6175746f2d746f7075702d63616e63656c"></a>
#### auto-topup-cancel

操作：cancelAutoTopupContract · 1.0 · request；责任方 交通卡云（SR90006 设计方）；需要方 关闭自动充值

<a id="design-64746f3a6175746f2d746f7075702d63616e63656c2f726571756573745f64746f"></a>
**请求 DTO：cancel-request**

来源：[cancel-request](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/cancel-request)
验证引用：view:logical/node:auto-topup-manage

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 |
| --- | --- | --- | --- | --- | --- |
| contractNo | string | 是 | 否 | 签约号 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/cancel-request/fields/0 |

未记录：默认值；约束；验证引用。

<a id="design-64746f3a6175746f2d746f7075702d63616e63656c2f726573706f6e73655f64746f"></a>
**响应 DTO：cancel-response**

来源：[cancel-response](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/cancel-response)
验证引用：view:logical/node:auto-topup-manage

| 字段 | 类型 | 必需 | 可空 | 语义 | 来源 |
| --- | --- | --- | --- | --- | --- |
| cancelled | boolean | 是 | 否 | 是否已解约 | doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/dtos/cancel-response/fields/0 |

映射：

| 映射 | 类型 | 源字段 | 目标字段 | 规则 |
| --- | --- | --- | --- | --- |
| m-cancel-no | 直接映射 | contractNo | AutoTopupContract.contractNo | 既有签约号 |
| m-cancel-result | 直接映射 | cancelled | AutoTopupCancelResult.cancelled | true 时清除免网缓存并回到未签约态；false 时提示失败并保留原状态 |

错误：无；unavailable：同上：SR 未给 cancelAutoTopupContract 的错误码与可读信息取值
来源：[cancel-contract](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/errors/cancel-contract)
验证：view:logical/node:auto-topup-manage
幂等：解约不回滚进行中的订单，也不撤销已完成订单；SR 未给重复解约的返回约定
来源：[cancel-contract](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/idempotency/cancel-contract)
验证：view:logical/node:auto-topup-manage
非功能要求：解约结果负责最终清理
来源：[cancel-contract](../../../../doc/features/AR90006/blueprint/contracts/se-interfaces.yaml#/nfr/cancel-contract)
验证：view:logical/node:auto-topup-manage

未记录：默认值；约束；验证引用。

内容承载于：[d-detail-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d64657461696c2d70616765) · 契约设计

组件 SectionCard · 页面 · 05-SystemBase/CommUI/src/main/ets/index.ets

未记录

内容承载于：[d-signup-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d70616765) · 契约设计

组件 SectionCard · 页面 · 05-SystemBase/CommUI/src/main/ets/index.ets

未记录

内容承载于：[d-manage-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d6d616e6167652d70616765) · 契约设计

组件 ActionListItem · 页面 · 05-SystemBase/CommUI/src/main/ets/index.ets

未记录

内容承载于：[d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365) · 契约设计

<a id="design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f70757053657276696365"></a>
接口 AutoTopupService · 未记录 / 未记录 · 02-Feature/WalletMain/src/main/ets/domain/service/AutoTopupService.ets

| 方法 | 参数 | 返回 | 异步 |
| --- | --- | --- | --- |
| getPolicy | accountId: string；cardId: string | Promise&lt;AutoTopupPolicy&gt; | 是 |
| startSignup | draft: AutoTopupDraft | Promise&lt;AutoTopupDraft&gt; | 是 |
| createContract | accountId: string；cardId: string；agreementNo: string；thresholdCents: number；amountCents: number | Promise&lt;AutoTopupContract&gt; | 是 |
| updateContract | contractNo: string；thresholdCents: number；amountCents: number | Promise&lt;void&gt; | 是 |
| getStatus | accountId: string；cardId: string | Promise&lt;AutoTopupStatus&gt; | 是 |
| cancelContract | contractNo: string | Promise&lt;boolean&gt; | 是 |
| clearSession | 无 | void | 否 |

未记录：职责/失败语义。

内容承载于：[d-payment-verifier](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d7665726966696572) · 契约设计

<a id="design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d76657269666965722f4175746f546f7075705061796d656e745665726966696572"></a>
接口 AutoTopupPaymentVerifier · 未记录 / 未记录 · 02-Feature/WalletMain/src/main/ets/domain/service/AutoTopupPaymentVerifier.ets

| 方法 | 参数 | 返回 | 异步 |
| --- | --- | --- | --- |
| isAvailable | 无 | boolean | 否 |
| verify | agreementText: string；agreementNo: string；amountCents: number | Promise&lt;AutoTopupVerifyResult&gt; | 是 |

未记录：职责/失败语义。

内容承载于：[d-chart-codes](#design-766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f646573) · 契约设计

内容承载于：[d-repository](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f7279) · 契约设计

<a id="design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f72792f4175746f546f7075705265706f7369746f7279"></a>
接口 AutoTopupRepository · 未记录 / 未记录 · 02-Feature/WalletMain/src/main/ets/data/repository/AutoTopupRepository.ets

| 方法 | 参数 | 返回 | 异步 |
| --- | --- | --- | --- |
| getPolicy | accountId: string；cardId: string | Promise&lt;AutoTopupPolicy&gt; | 是 |
| createContract | accountId: string；cardId: string；agreementNo: string；thresholdCents: number；amountCents: number | Promise&lt;AutoTopupContract&gt; | 是 |
| updateContract | contractNo: string；thresholdCents: number；amountCents: number | Promise&lt;void&gt; | 是 |
| getStatus | accountId: string；cardId: string | Promise&lt;AutoTopupStatus&gt; | 是 |
| cancelContract | contractNo: string | Promise&lt;boolean&gt; | 是 |

未记录：职责/失败语义。

内容承载于：[d-storage](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73746f72616765) · 契约设计

内容承载于：[d-resources](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265736f7572636573) · 契约设计

内容承载于：[d-phone-route](#design-766965773a646576656c6f706d656e742f6e6f64653a642d70686f6e652d726f757465) · 契约设计

#### 运行流与状态明细

<a id="design-766965773a72756e74696d652f666c6f773a666c6f772d7369676e7570"></a>
##### 签约与建约

数据域：domain-auto-topup；契约：contract:auto-topup-policy；contract:auto-topup-create；contract:auto-topup-status；开发责任：view:development/node:d-service

触发：

| 类型 | 时机 | 幂等 |
| --- | --- | --- |
| 页面挂载 | 用户从交通卡详情页点自动充值入口或直接进入签约页 | 按 accountId + cardId 幂等查询策略；重复进入不产生写 |
| user\_action | 用户点「同意并开启自动充值」 | 按钮在请求进行中禁用；建约以「卡片 + 生效签约」判重，重复提交返回既有 contractNo |

首次加载：initial-load-signup · 进入详情页先用 getAutoTopupStatus 判当前签约态（决定卡云已确认状态或本地待确认提示与去向），进入签约页再调 getAutoTopupPolicy 取可签约性与档位；演示态由本地 Mock 应答，形状与 SE 转写一致；责任方 AutoTopupService；范围 policy + 端侧暂存的门限与面额；新鲜度 每次进入页面重新查询；策略不可用按不可签约处理

权威状态：view:deployment/node:deploy-transit-cloud；持久化 view:deployment/node:deploy-transit-cloud；投影/缓存 view:development/node:d-storage；调和 签约关系与余额判定以交通卡云为准；端侧缓存只作免网展示，进入页面以 getAutoTopupStatus 对齐，缓存缺失或与云侧不一致时以云侧为准
状态责任方：view:development/node:d-service；状态 idle；loadingPolicy；resultUnconfirmed；signingUp；verifying；creating；active；failed；cancelled

写入与发布：

| 写入 | 类型 | 持久化 | 发布 | 恢复 |
| --- | --- | --- | --- | --- |
| mutation-create | remote | view:deployment/node:deploy-transit-cloud | publication:publication-contract | recovery:recovery-signup |

| 发布 | 载荷 |
| --- | --- |
| publication-contract | 见载荷字段表 |

发布 publication-contract 的载荷字段：

| 字段 | 内容 |
| --- | --- |
| contractNo | 签约号 |
| contractStatus | active |
| thresholdCents | 门限（分） |
| amountCents | 面额（分） |

订阅与消费者：

未声明订阅。

| 消费者 | 首次加载 | 更新 |
| --- | --- | --- |
| consumer-entry | initial-load:initial-load-signup | publication:publication-contract |
| consumer-manage | initial-load:initial-load-signup | publication:publication-contract |

失败与恢复：recovery-signup

| 恢复关切 | 处理 |
| --- | --- |
| 失败处理 | 取策略失败：页面提示不可签约并保留入口（不落签约页）；免密验证取消或失败：留在签约页、不建约、选择保留；验证通过但 create 明确失败：提示签约失败、保留选择。是否能再次办理以及凭据复用条件待支付和卡云约定；create 超时或无响应：提示结果待确认，只重查本卡状态；确认为生效则进管理，无法确认时保持待确认；建约成功但写缓存失败：不影响签约结果，下次进入以云侧查询为准 |
| 重试 | 验证取消或明确失败按各自结果处理；建约结果未知时只重查云侧状态，不自动建约、不复用 agreementNo |
| 进程重建 | 缓存是 AppStorage 内存投影、不跨进程存活；进程重建后按当前账号与卡调用 getAutoTopupStatus 重新取数；查询失败时提示状态待确认，允许重查。上次副本只能供参考；卡云确认未签前不开放新签 |

生命周期：

| 场景 | 覆盖裁决 | 依据 |
| --- | --- | --- |
| 冷启动 | 已覆盖 | view:runtime/flow:flow-signup |
| 热恢复 | 已覆盖 | view:runtime/flow:flow-signup |
| 页面挂载 | 已覆盖 | view:runtime/flow:flow-signup |
| 页面卸载 | 已覆盖 | view:runtime/flow:flow-signup |
| 账号切换 | 已覆盖 | view:development/node:d-storage |
| 进程重建 | 已覆盖 | view:development/node:d-storage |
| 后台写入 | 不适用 | view:runtime/flow:flow-signup |

验证关注：acceptance:auto-topup-signup/AC:[AC-3](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d33)；acceptance:auto-topup-signup/AC:[AC-4](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d34)

未记录：触发；时机；快照/语义；消费语义；处理。

<a id="design-766965773a72756e74696d652f666c6f773a666c6f772d6d616e616765"></a>
##### 管理页状态与改档位、解约

数据域：domain-auto-topup；契约：contract:auto-topup-status；contract:auto-topup-update；contract:auto-topup-cancel；开发责任：view:development/node:d-service

触发：

| 类型 | 时机 | 幂等 |
| --- | --- | --- |
| 页面挂载 | 进入管理页 | 只读查询，按 contractNo 幂等 |
| user\_action | 用户提交改门限/面额或关闭自动充值 | 按钮在请求进行中禁用；解约重复提交不改变结果，改档位以最终值生效 |

首次加载：initial-load-manage · 进入管理页调用 getAutoTopupStatus 取状态、当前策略与最近记录；责任方 AutoTopupService；范围 status + records；新鲜度 每次进入页面重新查询；失败时可引用上次缓存并标为待确认，用户可重查

权威状态：view:deployment/node:deploy-transit-cloud；持久化 view:deployment/node:deploy-transit-cloud；投影/缓存 view:development/node:d-storage；调和 管理页每次进入调用 getAutoTopupStatus；缓存与云侧不一致时以云侧为准并覆盖缓存
状态责任方：view:development/node:d-service；状态 loading；active；disabled；updating；cancelling；error

写入与发布：

| 写入 | 类型 | 持久化 | 发布 | 恢复 |
| --- | --- | --- | --- | --- |
| mutation-update | remote | view:deployment/node:deploy-transit-cloud | publication:publication-update | recovery:recovery-manage |
| mutation-cancel | remote | view:deployment/node:deploy-transit-cloud | publication:publication-cancel | recovery:recovery-manage |

| 发布 | 载荷 |
| --- | --- |
| publication-update | 见载荷字段表 |
| publication-cancel | 见载荷字段表 |

发布 publication-update 的载荷字段：

| 字段 | 内容 |
| --- | --- |
| contractNo | 签约号 |
| thresholdCents | 门限（分） |
| amountCents | 面额（分） |

发布 publication-cancel 的载荷字段：

| 字段 | 内容 |
| --- | --- |
| cancelled | 解约结果 |

订阅与消费者：

未声明订阅。

| 消费者 | 首次加载 | 更新 |
| --- | --- | --- |
| consumer-manage-page | initial-load:initial-load-manage | publication:publication-update |
| consumer-entry-after-cancel | initial-load:initial-load-manage | publication:publication-cancel |

失败与恢复：recovery-manage

| 恢复关切 | 处理 |
| --- | --- |
| 失败处理 | 取状态失败：上次缓存仅作参考并提示重查；改门限明确失败：保留原值并提示；改门限或解约超时/无响应：结果未确认，不宣称云侧未变，重新进入管理页以 getAutoTopupStatus 为准（幂等由云侧定义，见 gap g-update-sr-sync）；停用态只读展示原因与重签入口 |
| 重试 | 明确失败由用户重新提交；结果未确认不自动重试，先重新进入页面查询云侧状态再决定 |
| 进程重建 | AppStorage 不跨进程：进程重建后重新进入管理页以 getAutoTopupStatus 的结果为准并回填缓存；查询失败展示状态待确认，可重查 |

生命周期：

| 场景 | 覆盖裁决 | 依据 |
| --- | --- | --- |
| 冷启动 | 已覆盖 | view:runtime/flow:flow-manage |
| 热恢复 | 已覆盖 | view:runtime/flow:flow-manage |
| 页面挂载 | 已覆盖 | view:runtime/flow:flow-manage |
| 页面卸载 | 已覆盖 | view:runtime/flow:flow-manage |
| 账号切换 | 已覆盖 | view:development/node:d-storage |
| 进程重建 | 已覆盖 | view:development/node:d-storage |
| 后台写入 | 不适用 | view:runtime/flow:flow-manage |

验证关注：view:logical/node:auto-topup-manage；acceptance:auto-topup-manage/AC:[AC-9](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d39)

未记录：触发；时机；快照/语义；消费语义；处理。

内容承载于：[签约与建约](#design-766965773a72756e74696d652f666c6f773a666c6f772d7369676e7570) · 契约设计

#### 施工状态与有序步骤

状态 未记录；持有者 未记录；作用域 未记录；责任方 未记录

| 顺序 | 行为 |
| --- | --- |
| 1 | 自动充值入口行：先按当前 accountId + cardId 查卡云状态。已生效或停用去管理页，确认为未签才按新签条件分流；其他条件满足时未实名点入口即引导实名；未知提示待确认并允许重查 |
| 2 | 签约页：AutoTopupService.getPolicy(accountId, cardId) 取档位与协议文案；不可签约时按 unsignableReason 给出提示 |
| 3 | 点「同意并开启」：已完成实名且两档和协议齐备，才拉起免密验证。 |
| 4 | AutoTopupService.startSignup(draft)：暂存用户所选门限与面额（AutoTopupConstants 键），随后请求支付部件免密验证 |
| 5 | 验证返回授权：AutoTopupService.createContract(accountId, cardId, agreementNo, thresholdCents, amountCents) → AutoTopupRepository.createContract(...)（演示态由本地 Mock 应答） |
| 6 | create 返回 contractNo 且 existed=false：写入免网缓存并发布 publication-contract；签约页关闭回到入口行的已开启态 |
| 7 | create 返回 contractNo 且 existed=true（该卡已有生效签约）：不新建、不重复提示，直接转管理页并按发布结果刷新 |
| 8 | create 明确失败：保留选择，提示失败；无响应时提示待确认并重查本卡签约状态，两种情况均不写缓存、不发布 |

生命周期触发：页面挂载；页面卸载

内容承载于：[管理页状态与改档位、解约](#design-766965773a72756e74696d652f666c6f773a666c6f772d6d616e616765) · 契约设计

#### 施工状态与有序步骤

状态 未记录；持有者 未记录；作用域 未记录；责任方 未记录

| 顺序 | 行为 |
| --- | --- |
| 1 | 管理页 aboutToAppear：AutoTopupService.getStatus(accountId, cardId) → AutoTopupRepository.getStatus(...) |
| 2 | 状态渲染：卡云确认 contractStatus=none 后再按开通条件回签约页；active 展示当前策略与记录；disabled 展示停用横幅与原因；查询无结果时提示待确认 |
| 3 | 改门限：AutoTopupService.updateContract(contractNo, thresholdCents, amountCents)；已定只改门限不需要重新免密验证 |
| 4 | 改面额：是否需要重新免密验证待定（gap g-amount-verify）；解锁前管理页不提供面额修改入口或置为不可用，待定不实现为已定分支 |
| 5 | 关闭：AutoTopupService.cancelContract(contractNo) → 成功后清除免网缓存并发布 publication-cancel |
| 6 | 任一步失败：保留原展示值并提示，不写缓存、不发布 |

生命周期触发：页面挂载

### C 完整验收

内容承载于：[auto-topup-signup](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e7570) · 验收设计

<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d31"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d32"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d33"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d34"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d35"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d3131"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d31"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d3737"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d32"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d33"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-1 | P0 / — | 未实名用户从详情页点入口即被引导实名，完成后进入签约页继续办理。已有本账号本卡选择时回填。演示态以未登录近似未实名。 | 1. 以未实名态打开详情，确认入口可见后点击；演示态用未登录模拟。<br>2. 核对点击即进入实名引导；此时未拉起支付验证且未建约。<br>3. 完成实名后进入签约页；预置本账号本卡草稿的测试同时核对旧选择回填。<br>4. 选定两档并勾协议，点击开启进入免密验证。 | 引导发生在点击详情入口时。实名成功后可继续签约，有本卡旧选择时保留。 | 单测与真机；UT：入口可见性与回填后的选中态 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-2 | P0 / — | 签约页门限四档与面额三档单选、协议未勾选时「同意并开启自动充值」不可点；勾选后可点并进入免密验证 | 1. 进入签约页，未勾选协议时点开启<br>2. 勾选协议后再点开启<br>3. 核对请求参数 threshold 与 amount 为用户所选值（分） | 未勾选时按钮不可用且不发请求；勾选后发起免密验证，参数与所选档位一致 | 单元测试；UT：按钮 enabled 条件与选中值透传 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-3 | P0 / — | 免密验证通过后调用 createAutoTopupContract；未取得授权（取消或验证失败）时云侧没有签约记录，用户留在签约页且选择保留 | 1. 模拟验证取消，核对没有 create 调用、页面保留选择<br>2. 模拟验证通过，核对 create 调用一次并带 agreementNo<br>3. 核对成功后入口行显示已开启与门限面额 | 取消时无建约写入且可再次开启；通过时建约一次并进入已开启态 | 单元测试；UT：验证结果分支与建约调用次数 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-4 | P0 / — | 同一张卡已有生效签约时再进入口直接进入管理页，不重复建立签约 | 1. 在已有 active 签约的卡上点入口<br>2. 核对进入管理页而不是签约页<br>3. 核对没有新的 create 调用 | 进入管理页并展示当前策略，没有重复签约 | 单测与真机；UT：existed=true 的分支与目标页面 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-5 | P1 / — | 功能开关关闭时新用户看不到自动充值入口；已签约用户的入口仍显示、点进去进管理页，记录/改档位/关闭照常；支付部件能力不可用时同样隐藏新签约入口 | 1. 置开关为关闭，核对未签约用户看不到入口<br>2. 以已签约用户核对入口仍显示并进管理页<br>3. 核对管理页动作可用<br>4. 置支付能力不可用，核对新签约入口隐藏 | 开关关闭与支付能力不可用都只影响新签约入口，不影响已签约用户的入口与动作 | 单测与真机；UT：入口可见性矩阵（开关 × 签约态） | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-11 | P1 / — | 签约页展示的协议文案由云侧 agreementText 原样给出，且写明「单日最多充 300 元」 | 1. 构造 agreementText 含「单日最多充 300 元」<br>2. 进入签约页核对协议文案原样展示且含该句 | 协议文案与云侧返回一致并含单日上限说明；不含时验收不通过并回云侧补文案 | 单元测试；UT：协议文案来源与关键字 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

边界验收：

| BD | 优先级 | 异常场景 | 处理 | 可见结果/预期 | 分层/关注点 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- |
| BD-1 | P0 | 验证通过后 createAutoTopupContract 失败或超时 | 明确失败提示失败并保留档位，协议号有效期和再次开启规则待确认。超时或无响应时仅允许重查，既不重下建约请求也不复用协议号 | 明确失败时只说明本次建约失败；超时后按云侧状态更新展示，查到生效则去管理，未确认时保留待确认提示 | 单元测试；UT：失败分支无自动重试、无本地写入 | 未登记直接谓词引用 |
| BD-77 | P0 | 清除状态副本并让卡云状态查询失败。 | 钱包可重查本卡状态，卡云确认未签后才检查开通条件，确认生效或停用时进管理。 | 查询未确认期间不显示未开启、不进入新签；重查确认生效后进管理。 | 单测与真机；UT：入口状态未知与明确未签的分流 | 未登记直接谓词引用 |
| BD-2 | P0 | 签约资格满足其余条件，账号未完成实名（点击详情入口时） | 按需求方 Q1：入口可见，点击即引导实名；成功后进入签约页，有同账号同卡旧选择时回填，才能继续办理。 | 实名完成前不建约；回来后选择保留可继续 | 单测与真机；UT：引导路径与选择回填 | 未登记直接谓词引用 |
| BD-3 | P1 | 单日达到充值上限 | 云侧当日不再触发且不计入连续失败；端侧管理页记录照常展示，不展示为失败 | 达到上限当日无新充值，连续失败次数不变 | 单元测试；UT：受限分支的展示与失败计数 | 未登记直接谓词引用 |

内容承载于：[auto-topup-manage](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e616765) · 验收设计

<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d36"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d37"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d38"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d39"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d3130"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d35"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d34"></a>
<a id="design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d36"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-6 | P0 / — | 管理页展示当前签约状态、当前门限与面额与最近充值记录；停用态在横幅显示停用原因，停用时刻待卡云提供权威字段后才显示；单条失败记录的原因在云侧补字段后展示，在此之前不展示、也不以停用原因顶替 | 1. 进入管理页核对状态与当前策略<br>2. 核对最近记录的时间、金额、结果<br>3. 核对单条失败记录在云侧未提供原因字段时不展示原因、也不显示停用原因 | 状态与记录字段与云侧返回一致；停用原因只在停用横幅；单条失败原因等云侧字段到达后再展示 | 单测与真机；UT：记录条目字段与失败原因可见性 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-7 | P0 / — | 连续 3 次扣款失败后管理页顶部显示停用横幅与失败原因，可重新签约开启 | 1. 构造 contractStatus=disabled 与 disabledReason<br>2. 进入管理页核对横幅、原因与重签入口<br>3. 点重新签约开启回到签约流程 | 停用态可见原因且能重新签约；不再展示为已开启 | 单测与真机；UT：disabled 状态的横幅与重签入口 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-8 | P0 / — | 关闭自动充值调用 cancelAutoTopupContract，成功后再进入口回到签约页 | 1. 在管理页点关闭自动充值并确认<br>2. 核对 cancel 调用一次、缓存被清除<br>3. 再次进入入口落在签约页 | 解约成功且不残留已签约状态 | 单元测试；UT：解约调用与状态清理 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-9 | P1 / — | 改门限通过 updateAutoTopupContract 生效且不需要重新免密验证；提交超时按结果未确认处理（不自动重试、重新查询后再决定）；改面额时的验证要求待定（见待定边界），本期不断言 | 1. 只改门限提交，核对不拉起验证且 update 带新门限与新面额<br>2. 重新进入管理页核对当前策略为新值 | 门限改动免验证生效，管理页按云侧状态展示新值 | 单元测试；UT：改门限分支的调用与无验证 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |
| AC-10 | P1 / — | 详情页与管理页页头展示的交通卡号按现有规则脱敏；记录行不含交通卡号；日志与事件不含卡号、金额明细与支付参数 | 1. 核对详情页与管理页页头的交通卡号为 MaskUtil.maskAccount 结果<br>2. 核对记录行不含交通卡号<br>3. 核对 Chart/VOC 事件与必要日志只含去标识账号、卡片类型、阶段、结果分类与拿到的外码 | 卡号不可还原；事件与日志无敏感字段 | 单元测试；UT：展示值与日志字段白名单 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

边界验收：

| BD | 优先级 | 异常场景 | 处理 | 可见结果/预期 | 分层/关注点 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- |
| BD-5 | P1 | 运营商配置不可用 | 按关闭处理：隐藏新签约入口，已签约用户的自动充值照常 | 配置不可用等同开关关闭，不加任何重试或降级页面 | 单元测试；UT：配置不可用分支 | 未登记直接谓词引用 |
| BD-4 | P1 | 扣款成功但写卡未完成（充值中） | 订单保持「充值中」，云侧下次读卡补写；端侧只展示状态，不提供重试、不重复下单 | 记录显示充值中，端侧无重试入口，不产生第二次下单 | 单元测试；UT：状态展示与无重试入口 | 未登记直接谓词引用 |
| BD-6 | P1 | 关闭自动充值提交超时或无响应 | 端侧不声称已关闭或未关闭，不自动重试；用户重新进入页面以 getAutoTopupStatus 为准，幂等由云侧定义 | 超时后入口状态未被端侧改写，重新查询后按云侧状态展示 | 单元测试；UT：超时分支不写缓存、不自动重试 | 未登记直接谓词引用 |

内容承载于：[签约与建约](#design-766965773a72756e74696d652f666c6f773a666c6f772d7369676e7570) · 验收设计

<a id="design-616363657074616e63653a766965773a72756e74696d652f666c6f773a666c6f772d7369676e75702f63726974657269613a41432d3135"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-15 | P1 / — | 签约与状态查询只在页面进入与用户动作时调用，无定时任务与轮询 | 1. 进入签约页并停留，核对只在进入时调用一次<br>2. 连续点击开启，核对请求进行中不重复调用 | 无定时与轮询，重复点击不重复调用 | 单元测试；UT：单位时间内的接口调用次数 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[d-signup-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d70616765) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d706167652f63726974657269613a41432d3138"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-18 | P1 / — | 新页面在 RTL 语言下方向正确：间距与对齐用 start/end，不用 left/right | 1. 检索三个新页面无 left/right 方向参数<br>2. 切成阿语走查入口行、单选区与记录行 | RTL 下无镜像错位或截断 | 单元测试；UT：方向性参数与文本对齐 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f63726974657269613a41432d3132"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-12 | P1 / — | 签约与管理六个统计点按 Chart 结算、一次尝试一次结算、描述带定位信息且不含卡号与支付参数 | 1. 触发一次策略查询与一次建约，核对事件各一条<br>2. 重复回调同一尝试，核对不重复结算<br>3. 核对事件参数不含卡号、金额明细与 agreementNo | 每个统计点每次尝试一条事件，字段仅含协议白名单 | 单元测试；UT：事件次数、结果分类与字段白名单 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[d-chart-codes](#design-766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f646573) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f6465732f63726974657269613a41432d3133"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-13 | P1 / — | 新增事件 ID 与内码登记唯一、复用模板与结果分类，取号前核冲突 | 1. 核对 AutoTopupChartCodes 的流程/步骤/内码常量与事件表一致<br>2. 核对复用了 Wallet\_COMMON 与 WalletFuncResult，未改动既有编码 | 编码与事件表一一对应，无重复占用 | 单元测试；UT：编码常量与已有登记不冲突 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[d-repository](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f7279) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f72792f63726974657269613a41432d3137"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-17 | P1 / — | 新增接口字段端侧只取所需、旧字段含义与可空性不变，云侧多出的字段被忽略 | 1. 用含多余字段的响应解析，核对不报错且业务值正确<br>2. 用缺少可选字段的响应解析，核对按缺席处理<br>3. 进入同一卡片页面后在页面停留并重绘，核实读取共享且不产生重复请求；换卡或用户重查时核实只按当次动作读取 | 字段增减不破坏解析与展示；只在真实入口或明确重查时发送所需请求 | 单元测试；UT：请求/响应模型对多余与缺失字段的处理 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[d-storage](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73746f72616765) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d73746f726167652f63726974657269613a41432d3136"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-16 | P1 / — | 缓存与暂存被系统清除或进程重建后，页面按云侧重新取数并回填，不崩溃不死循环 | 1. 清除应用数据后进入详情页与管理页<br>2. 核对按云侧查询渲染、无异常循环<br>3. 重进签约页核对暂存为空但不报错 | 无缓存时按云侧为准，页面可用 | 单测与真机；UT：清除数据后重进的恢复路径 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

内容承载于：[d-resources](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265736f7572636573) · 验收设计

<a id="design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d7265736f75726365732f63726974657269613a41432d3134"></a>
功能验收：

| AC | 优先级/功能 | 验收标准 | 验证步骤（按序） | 预期 | 分层/关注点 | 已有流程关联 | CU 谓词直接引用 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| AC-14 | P1 / — | 新增文案先复用既有资源，确需新增的键中英文齐备并进待翻译清单；不引入新图片 | 1. 逐个新增文案核中文原文是否已有同字面资源键<br>2. 核对新增键在 base 与 en\_US 都有条目<br>3. 核对本次 diff 没有新增图片文件 | 无重复新增、无缺英文、无新增图片 | 单元测试；UT：资源键复用/新增清单与图片零新增 | 未声明；无 UI 依据时由 spec 不冲突补充 | 未登记直接谓词引用 |

### D 全部用例分支与界面调用

#### 用例、数据边界与分支

设计期未写入 use_cases，将由 plan 按真实义务补充。

### E 施工精确映射

#### 声明文件（完整施工写集）

<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f5472616e7369744361726444657461696c506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f436172645061636b506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4175746f546f7075705369676e7570506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4175746f546f7075704d616e616765506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646f6d61696e2f736572766963652f4175746f546f707570536572766963652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f707570506f6c6963792e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f707570436f6e74726163742e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f7075705374617475732e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f7075705265636f72642e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f70757044726166742e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646f6d61696e2f736572766963652f4175746f546f7075705061796d656e7456657269666965722e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f707570566572696679526573756c742e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4175746f546f7075704368617274436f6465732e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4175746f546f7075705265706f7369746f72792e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4175746f546f707570436f6e7374616e74732e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4d696e65546162506167652e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f737472696e672e6a736f6e"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f656e5f55532f656c656d656e742f737472696e672e6a736f6e"></a>
<a id="design-66696c653a30312d50726f647563742f50686f6e652f7372632f6d61696e2f6574732f70616765732f696e6465782e657473"></a>
<a id="design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f696e6465782e657473"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d64657461696c2d70616765"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d70616765"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d6d616e6167652d70616765"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d7665726966696572"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f646573"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f7279"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d73746f72616765"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d7265736f7572636573"></a>
<a id="design-7772697465733a766965773a646576656c6f706d656e742f6e6f64653a642d70686f6e652d726f757465"></a>
| 文件 | 声明目标 |
| --- | --- |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/TransitCardDetailPage.ets | [d-detail-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d64657461696c2d70616765) |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets | [d-detail-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d64657461696c2d70616765) |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/AutoTopupSignupPage.ets | [d-signup-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d70616765) |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/AutoTopupManagePage.ets | [d-manage-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d6d616e6167652d70616765) |
| 02-Feature/WalletMain/src/main/ets/domain/service/AutoTopupService.ets | [d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365) |
| 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupPolicy.ets | [d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365) |
| 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupContract.ets | [d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365) |
| 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupStatus.ets | [d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365) |
| 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupRecord.ets | [d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365) |
| 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupDraft.ets | [d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365) |
| 02-Feature/WalletMain/src/main/ets/domain/service/AutoTopupPaymentVerifier.ets | [d-payment-verifier](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d7665726966696572) |
| 02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupVerifyResult.ets | [d-payment-verifier](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d7665726966696572) |
| 02-Feature/WalletMain/src/main/ets/shared/constant/AutoTopupChartCodes.ets | [d-chart-codes](#design-766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f646573) |
| 02-Feature/WalletMain/src/main/ets/data/repository/AutoTopupRepository.ets | [d-repository](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f7279) |
| 02-Feature/WalletMain/src/main/ets/shared/constant/AutoTopupConstants.ets | [d-storage](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73746f72616765) |
| 02-Feature/WalletMain/src/main/ets/presentation/pages/MineTabPage.ets | [d-storage](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73746f72616765) |
| 02-Feature/WalletMain/src/main/resources/base/element/string.json | [d-resources](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265736f7572636573) |
| 02-Feature/WalletMain/src/main/resources/en\_US/element/string.json | [d-resources](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265736f7572636573) |
| 01-Product/Phone/src/main/ets/pages/index.ets | [d-phone-route](#design-766965773a646576656c6f706d656e742f6e6f64653a642d70686f6e652d726f757465) |
| 02-Feature/WalletMain/src/main/ets/index.ets | [d-phone-route](#design-766965773a646576656c6f706d656e742f6e6f64653a642d70686f6e652d726f757465) |

#### 文件用途与已声明关联

| 文件 | 已声明用途或关联 |
| --- | --- |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/TransitCardDetailPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f5472616e7369744361726444657461696c506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f436172645061636b506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/AutoTopupSignupPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4175746f546f7075705369676e7570506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/AutoTopupManagePage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4175746f546f7075704d616e616765506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/domain/service/AutoTopupService.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646f6d61696e2f736572766963652f4175746f546f707570536572766963652e657473) | 接口：[AutoTopupService](#design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f70757053657276696365) |
| [02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupPolicy.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f707570506f6c6963792e657473) | 声明模型：[AutoTopupPolicy](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f707570506f6c696379) |
| [02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupContract.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f707570436f6e74726163742e657473) | 声明模型：[AutoTopupContract](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f707570436f6e7472616374) |
| [02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupStatus.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f7075705374617475732e657473) | 声明模型：[AutoTopupStatus](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f707570537461747573) |
| [02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupRecord.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f7075705265636f72642e657473) | 声明模型：[AutoTopupRecord](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f7075705265636f7264) |
| [02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupDraft.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f70757044726166742e657473) | 声明模型：[AutoTopupDraft](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f7075704472616674) |
| [02-Feature/WalletMain/src/main/ets/domain/service/AutoTopupPaymentVerifier.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646f6d61696e2f736572766963652f4175746f546f7075705061796d656e7456657269666965722e657473) | 接口：[AutoTopupPaymentVerifier](#design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d76657269666965722f4175746f546f7075705061796d656e745665726966696572) |
| [02-Feature/WalletMain/src/main/ets/data/model/auto-topup/AutoTopupVerifyResult.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f6d6f64656c2f6175746f2d746f7075702f4175746f546f707570566572696679526573756c742e657473) | 声明模型：[AutoTopupVerifyResult](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d76657269666965722f4175746f546f707570566572696679526573756c74) |
| [02-Feature/WalletMain/src/main/ets/shared/constant/AutoTopupChartCodes.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4175746f546f7075704368617274436f6465732e657473) | 声明模型：[AutoTopupChartCodes](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f6465732f4175746f546f7075704368617274436f646573) |
| [02-Feature/WalletMain/src/main/ets/data/repository/AutoTopupRepository.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f646174612f7265706f7369746f72792f4175746f546f7075705265706f7369746f72792e657473) | 接口：[AutoTopupRepository](#design-696e746572666163653a766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f72792f4175746f546f7075705265706f7369746f7279) |
| [02-Feature/WalletMain/src/main/ets/shared/constant/AutoTopupConstants.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f7368617265642f636f6e7374616e742f4175746f546f707570436f6e7374616e74732e657473) | 声明模型：[AutoTopupConstants](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d73746f726167652f4175746f546f707570436f6e7374616e7473) |
| [02-Feature/WalletMain/src/main/ets/presentation/pages/MineTabPage.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f70726573656e746174696f6e2f70616765732f4d696e65546162506167652e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/resources/base/element/string.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f626173652f656c656d656e742f737472696e672e6a736f6e) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/resources/en\_US/element/string.json](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f7265736f75726365732f656e5f55532f656c656d656e742f737472696e672e6a736f6e) | 未声明用途或接口/模型关联 |
| [01-Product/Phone/src/main/ets/pages/index.ets](#design-66696c653a30312d50726f647563742f50686f6e652f7372632f6d61696e2f6574732f70616765732f696e6465782e657473) | 未声明用途或接口/模型关联 |
| [02-Feature/WalletMain/src/main/ets/index.ets](#design-66696c653a30322d466561747572652f57616c6c65744d61696e2f7372632f6d61696e2f6574732f696e6465782e657473) | 未声明用途或接口/模型关联 |

### F 需求追溯

#### 需求追溯总表

| 需求项 | 类型 | 原始来源 |
| --- | --- | --- |
| req-signup-journey | requirement | doc/features/AR90006/.backups/local/RR/prd-聚合-v2.md#2. 用户旅程 |
| req-screens | requirement | doc/features/AR90006/.backups/local/RR/交通卡自动充值-v1.md#四、界面设计 |
| req-signup-situations | requirement | doc/features/AR90006/.backups/local/RR/prd-聚合-v2.md#5. 签约过程中的几种情形 |
| req-manage-records | requirement | doc/features/AR90006/.backups/local/RR/prd-聚合-v2.md#3. 界面设计 |
| req-product-rules | invariant | doc/features/AR90006/.backups/local/RR/prd-聚合-v2.md#6. 产品规则 |
| req-server-judgement | invariant | doc/features/AR90006/.backups/local/AR/design-聚合-v1.md#上游先写下的几条 |
| req-cloud-interfaces | requirement | doc/features/AR90006/.backups/local/SR/design-聚合-v1.md#3. 接口与数据 |
| req-failure-recovery | requirement | doc/features/AR90006/.backups/local/SR/design-聚合-v1.md#4. 失败与恢复 |
| req-out-of-scope | invariant | doc/features/AR90006/.backups/local/RR/prd-聚合-v2.md#7. 不做什么 |
| req-acceptance | requirement | doc/features/AR90006/.backups/local/RR/prd-聚合-v2.md#8. 验收意图 |
| goal-conversion | goal | doc/features/AR90006/.backups/local/RR/prd-聚合-v2.md#1. 背景与目标 |
| risk-create-unknown | high\_risk | doc/features/AR90006/.backups/local/SR/design-聚合-v1.md#3. 接口与数据 |

- req-signup-journey：[来源](../../../../doc/features/AR90006/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v2.md#2.%20%E7%94%A8%E6%88%B7%E6%97%85%E7%A8%8B)
- req-screens：[来源](../../../../doc/features/AR90006/.backups/local/RR/%E4%BA%A4%E9%80%9A%E5%8D%A1%E8%87%AA%E5%8A%A8%E5%85%85%E5%80%BC-v1.md#%E5%9B%9B%E3%80%81%E7%95%8C%E9%9D%A2%E8%AE%BE%E8%AE%A1)
- req-signup-situations：[来源](../../../../doc/features/AR90006/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v2.md#5.%20%E7%AD%BE%E7%BA%A6%E8%BF%87%E7%A8%8B%E4%B8%AD%E7%9A%84%E5%87%A0%E7%A7%8D%E6%83%85%E5%BD%A2)
- req-manage-records：[来源](../../../../doc/features/AR90006/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v2.md#3.%20%E7%95%8C%E9%9D%A2%E8%AE%BE%E8%AE%A1)
- req-product-rules：[来源](../../../../doc/features/AR90006/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v2.md#6.%20%E4%BA%A7%E5%93%81%E8%A7%84%E5%88%99)
- req-server-judgement：[来源](../../../../doc/features/AR90006/.backups/local/AR/design-%E8%81%9A%E5%90%88-v1.md#%E4%B8%8A%E6%B8%B8%E5%85%88%E5%86%99%E4%B8%8B%E7%9A%84%E5%87%A0%E6%9D%A1)
- req-cloud-interfaces：[来源](../../../../doc/features/AR90006/.backups/local/SR/design-%E8%81%9A%E5%90%88-v1.md#3.%20%E6%8E%A5%E5%8F%A3%E4%B8%8E%E6%95%B0%E6%8D%AE)
- req-failure-recovery：[来源](../../../../doc/features/AR90006/.backups/local/SR/design-%E8%81%9A%E5%90%88-v1.md#4.%20%E5%A4%B1%E8%B4%A5%E4%B8%8E%E6%81%A2%E5%A4%8D)
- req-out-of-scope：[来源](../../../../doc/features/AR90006/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v2.md#7.%20%E4%B8%8D%E5%81%9A%E4%BB%80%E4%B9%88)
- req-acceptance：[来源](../../../../doc/features/AR90006/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v2.md#8.%20%E9%AA%8C%E6%94%B6%E6%84%8F%E5%9B%BE)
- goal-conversion：[来源](../../../../doc/features/AR90006/.backups/local/RR/prd-%E8%81%9A%E5%90%88-v2.md#1.%20%E8%83%8C%E6%99%AF%E4%B8%8E%E7%9B%AE%E6%A0%87)
- risk-create-unknown：[来源](../../../../doc/features/AR90006/.backups/local/SR/design-%E8%81%9A%E5%90%88-v1.md#3.%20%E6%8E%A5%E5%8F%A3%E4%B8%8E%E6%95%B0%E6%8D%AE)

| 需求项 | 蓝图登记地址 | 当前 CU 直接引用 |
| --- | --- | --- |
| req-signup-journey | [scenario-signup-journey](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d7369676e75702d6a6f75726e6579) | 无 CU 直接引用 |
| req-signup-journey | [auto-topup-signup](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e7570) | 无 CU 直接引用 |
| req-signup-journey | [签约与建约](#design-766965773a72756e74696d652f666c6f773a666c6f772d7369676e7570) | 无 CU 直接引用 |
| req-signup-journey | [d-signup-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d70616765) | 无 CU 直接引用 |
| req-screens | [d-detail-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d64657461696c2d70616765) | 无 CU 直接引用 |
| req-screens | [d-signup-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d70616765) | 无 CU 直接引用 |
| req-screens | [d-manage-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d6d616e6167652d70616765) | 无 CU 直接引用 |
| req-signup-situations | [scenario-signup-journey](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d7369676e75702d6a6f75726e6579) | 无 CU 直接引用 |
| req-signup-situations | [auto-topup-signup](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e7570) | 无 CU 直接引用 |
| req-signup-situations | [签约与建约](#design-766965773a72756e74696d652f666c6f773a666c6f772d7369676e7570) | 无 CU 直接引用 |
| req-manage-records | [scenario-manage](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6d616e616765) | 无 CU 直接引用 |
| req-manage-records | [auto-topup-manage](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e616765) | 无 CU 直接引用 |
| req-manage-records | [d-manage-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d6d616e6167652d70616765) | 无 CU 直接引用 |
| req-product-rules | [auto-topup-models](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d6f64656c73) | 无 CU 直接引用 |
| req-product-rules | [auto-topup-policy](#design-636f6e74726163743a6175746f2d746f7075702d706f6c696379) | 无 CU 直接引用 |
| req-product-rules | [d-amount-verify](#design-6465636973696f6e3a642d616d6f756e742d766572696679) | 无 CU 直接引用 |
| req-server-judgement | [auto-topup-signup](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e7570) | 无 CU 直接引用 |
| req-server-judgement | [deploy-transit-cloud](#design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d7472616e7369742d636c6f7564) | 无 CU 直接引用 |
| req-cloud-interfaces | [auto-topup-policy](#design-636f6e74726163743a6175746f2d746f7075702d706f6c696379) | 无 CU 直接引用 |
| req-cloud-interfaces | [auto-topup-create](#design-636f6e74726163743a6175746f2d746f7075702d637265617465) | 无 CU 直接引用 |
| req-cloud-interfaces | [auto-topup-update](#design-636f6e74726163743a6175746f2d746f7075702d757064617465) | 无 CU 直接引用 |
| req-cloud-interfaces | [auto-topup-status](#design-636f6e74726163743a6175746f2d746f7075702d737461747573) | 无 CU 直接引用 |
| req-cloud-interfaces | [auto-topup-cancel](#design-636f6e74726163743a6175746f2d746f7075702d63616e63656c) | 无 CU 直接引用 |
| req-cloud-interfaces | [d-repository](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f7279) | 无 CU 直接引用 |
| req-failure-recovery | [签约与建约](#design-766965773a72756e74696d652f666c6f773a666c6f772d7369676e7570) | 无 CU 直接引用 |
| req-failure-recovery | [管理页状态与改档位、解约](#design-766965773a72756e74696d652f666c6f773a666c6f772d6d616e616765) | 无 CU 直接引用 |
| req-failure-recovery | [d-create-unknown-retry](#design-6465636973696f6e3a642d6372656174652d756e6b6e6f776e2d7265747279) | 无 CU 直接引用 |
| req-out-of-scope | [AR90006](#design-626c75657072696e743a41523930303036) | 无 CU 直接引用 |
| req-acceptance | [scenario-signup-journey](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d7369676e75702d6a6f75726e6579) | 无 CU 直接引用 |
| req-acceptance | [scenario-manage](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6d616e616765) | 无 CU 直接引用 |
| goal-conversion | [AR90006](#design-626c75657072696e743a41523930303036) | 无 CU 直接引用 |
| risk-create-unknown | [签约与建约](#design-766965773a72756e74696d652f666c6f773a666c6f772d7369676e7570) | 无 CU 直接引用 |
| risk-create-unknown | [签约与建约](#design-766965773a72756e74696d652f666c6f773a666c6f772d7369676e7570) | 无 CU 直接引用 |
| risk-create-unknown | [d-create-unknown-retry](#design-6465636973696f6e3a642d6372656174652d756e6b6e6f776e2d7265747279) | 无 CU 直接引用 |

### G 质询、决定与稳定地址

<a id="reader-source-details"></a>
#### 决策精确声明

##### d-carry-walletmain

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-carry-walletmain](#design-6465636973696f6e3a642d63617272792d77616c6c65746d61696e) |
| 类型 | module\_boundary |
| 状态 | 已据证回答 |
| 责任方 | 钱包客户端设计（WalletMain） |

##### d-no-card-detail

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-no-card-detail](#design-6465636973696f6e3a642d6e6f2d636172642d64657461696c) |
| 类型 | capability\_seam |
| 状态 | 已据证回答 |
| 责任方 | 钱包客户端设计（WalletMain） |

##### d-pages-route

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-pages-route](#design-6465636973696f6e3a642d70616765732d726f757465) |
| 类型 | navigation |
| 状态 | 已据证回答 |
| 责任方 | Phone（壳层开发） |

##### d-repository-mock

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-repository-mock](#design-6465636973696f6e3a642d7265706f7369746f72792d6d6f636b) |
| 类型 | capability\_seam |
| 状态 | 已据证回答 |
| 责任方 | WalletMain（钱包客户端开发） |

##### d-storage-keys

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-storage-keys](#design-6465636973696f6e3a642d73746f726167652d6b657973) |
| 类型 | data\_policy |
| 状态 | 已据证回答 |
| 责任方 | WalletMain（钱包客户端开发） |

##### d-update-contract

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-update-contract](#design-6465636973696f6e3a642d7570646174652d636f6e7472616374) |
| 类型 | contract\_choice |
| 状态 | 已授权裁决 |
| 责任方 | 交通卡云（陈静）+ 产品（王磊） |

##### d-amount-verify

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-amount-verify](#design-6465636973696f6e3a642d616d6f756e742d766572696679) |
| 类型 | flow\_choice |
| 状态 | 待决 |
| 责任方 | 支付（刘洋）+ 风控 |

##### d-entry-call-site

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-entry-call-site](#design-6465636973696f6e3a642d656e7472792d63616c6c2d73697465) |
| 类型 | navigation |
| 状态 | 已据证回答 |
| 责任方 | WalletMain（钱包客户端开发） |

##### d-create-unknown-retry

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-create-unknown-retry](#design-6465636973696f6e3a642d6372656174652d756e6b6e6f776e2d7265747279) |
| 类型 | failure\_semantics |
| 状态 | 已据证回答 |
| 责任方 | 钱包客户端设计（WalletMain） |

##### d-payment-sim

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-payment-sim](#design-6465636973696f6e3a642d7061796d656e742d73696d) |
| 类型 | simulation\_boundary |
| 状态 | 已据证回答 |
| 责任方 | WalletMain（钱包客户端开发） |

##### d-realname-sim

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-realname-sim](#design-6465636973696f6e3a642d7265616c6e616d652d73696d) |
| 类型 | simulation\_boundary |
| 状态 | 已据证回答 |
| 责任方 | WalletMain（钱包客户端开发） |

##### d-switch-source

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-switch-source](#design-6465636973696f6e3a642d7377697463682d736f75726365) |
| 类型 | feature\_flags |
| 状态 | 已据证回答 |
| 责任方 | 运营管理台（外部）+ WalletMain |

##### d-resources

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-resources](#design-6465636973696f6e3a642d7265736f7572636573) |
| 类型 | resource\_choice |
| 状态 | 已据证回答 |
| 责任方 | WalletMain（钱包客户端开发） |

##### d-acr1

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-acr1](#design-6465636973696f6e3a642d61637231) |
| 类型 | acceptance\_choice |
| 状态 | 已授权裁决 |
| 责任方 | 需求方（本单）+ 产品（王磊） |

##### d-entry-visibility

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-entry-visibility](#design-6465636973696f6e3a642d656e7472792d7669736962696c697479) |
| 类型 | acceptance\_choice |
| 状态 | 已授权裁决 |
| 责任方 | 需求方（本单）+ 产品（王磊） |

##### d-agreement-text

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-agreement-text](#design-6465636973696f6e3a642d61677265656d656e742d74657874) |
| 类型 | contract\_choice |
| 状态 | 已授权裁决 |
| 责任方 | 需求方（本单）+ 交通卡云 |

##### d-term-modules

| 关切 | 声明 |
| --- | --- |
| 正文解释 | [d-term-modules](#design-6465636973696f6e3a642d7465726d2d6d6f64756c6573) |
| 类型 | terminology |
| 状态 | 已据证回答 |
| 责任方 | 研发（术语台账维护） |

<a id="review-quality"></a>
#### 质量属性与数据生命周期

| 要求 | 类别 | 要求说明 | 落点 | 来源 | 验证引用 |
| --- | --- | --- | --- | --- | --- |
| QA-compat | 兼容性 | 首次接入五个接口，新增字段端侧忽略、既有字段含义不变，不删除旧字段 | AutoTopupRepository 的请求/响应模型只取本需求用到的字段，其余不解析 | doc/extensions/devops/knowledge/constraints/compatibility-checklist.md#COMPAT-01 | view:development/node:d-repository |
| QA-security | 安全隐私 | 卡号只在展示处脱敏；日志与事件不含卡号、金额明细与支付参数；缓存与暂存按账号隔离并随退出登录清除 | MaskUtil.maskAccount 用于卡号展示；Chart/VOC 事件与必要日志的字段白名单为 {accountId(去标识), cardType, stage, resultClass, 外码}；AutoTopupConstants 的两个键在退出登录时由 clearSession 清除 | doc/extensions/devops/knowledge/constraints/security-privacy.md#SEC-01 | acceptance:auto-topup-manage/AC:[AC-10](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d3130)；view:development/node:d-storage |
| QA-ux | UX 一致性 | 新页面在多形态设备与 RTL 下不出错位：方向性间距与对齐用 start/end | 三个新页面的布局参数使用 start/end 与 TextAlign.Start/End | doc/extensions/devops/knowledge/constraints/ux-consistency.md#UX-01 | view:development/node:d-signup-page |
| QA-observability | 可观测性 | 签约与管理六个统计点按项目 Chart/VOC 入口结算，描述带定位信息；不重复记录、不新增与需求无关的统计点位 | AutoTopupService 在取策略、免密验证、建约、取状态、改档位、解约节点按 AutoTopupChartCodes 结算；必要时用 Logger 记本地日志 | doc/extensions/devops/knowledge/constraints/observability.md#OBS-02 | view:development/node:d-service；detail-events |
| QA-resource | 资源 | 先复用既有字符串与系统图标，确需新增的中英文齐备并跟踪翻译回稿 | 复用 WalletMain 既有中文完全一致的键；新增键定义在 base/zh\_CN/en\_US string.json；图标只用 sys.symbol | doc/extensions/devops/knowledge/constraints/resource-usage.md#RES-02 | view:development/node:d-resources |
| QA-dfx | 性能与功耗 | 接口调用只在页面进入与用户动作时发生，无定时任务与轮询；不新增 SDK 依赖 | 每次进入页面各查一次策略/状态；写操作只由用户点击触发 | doc/extensions/devops/knowledge/constraints/dfx-baseline.md#DFX-01 | view:runtime/flow:flow-signup；view:runtime/flow:flow-manage |

<a id="review-data-domains"></a>
#### 数据用途与生命周期

| 数据域 | 用途 | 有效期 | 隔离 | 清理 | 安全 | 使用流 |
| --- | --- | --- | --- | --- | --- | --- |
| domain-auto-topup | 签约关系、当前策略（门限/面额）、最近充值记录与连续失败/停用状态；端侧只读写自己的免网缓存与签约暂存，签约关系本体由交通卡云持久化。 | 免网缓存与暂存在账号会话期内有效；退出登录即清除；缓存不参与备份恢复。云侧数据的保留期由交通卡云定义。 | 按账号与按卡双重区分（SR 第 3 节）：缓存与暂存的值是按 cardId 的映射，只在当前账号会话内可见；演示工程尚无去标识 accountId，见 gap g-account-id，当前只能以「演示单账号 + 按卡区分 + 退出登录清除」近似。 | 解约成功后清除缓存；退出登录清除缓存与暂存；系统清除数据后按云侧重新取数。 | 缓存只留 contractNo、门限、面额、状态，不含 agreementNo、卡号与支付参数；记录与页面的卡号用 MaskUtil.maskAccount 生成展示值。工程没有受保护持久化封装，本需求不新增。 | 签约与建约；管理页状态与改档位、解约 |

#### 风险、缺口与诊断

准入 通过；切片 AR90006:story-reference；阻塞 无

<a id="design-6761703a672d7265636f7264732d6661696c7572652d726561736f6e"></a><a id="design-6761703a672d6163636f756e742d6964"></a><a id="design-6761703a672d6163636f756e742d7265616c6e616d65"></a><a id="design-6761703a672d7061796d656e742d6361706162696c697479"></a><a id="design-6761703a672d6372656174652d6f7574636f6d65"></a><a id="design-6761703a672d616d6f756e742d766572696679"></a><a id="design-6761703a672d7570646174652d73722d73796e63"></a><a id="design-6761703a672d63752d73706c6974"></a><a id="design-6761703a672d7465726d2d6d6f64756c6573"></a><a id="design-6761703a672d636f6d706f6e656e742d617373657473"></a>
| 缺口 | 状态 | 责任方 | 需要方 | 解除条件 |
| --- | --- | --- | --- | --- |
| g-records-failure-reason | 待决 | 交通卡云（SR90006 设计方） | 联调前：卡云补齐单条失败记录契约 | 云侧在 recentRecords 里给出失败原因字段（或确认 result 携带原因），SR 同步修订；在此之前记录行无法按 RR 展示失败原因 |
| g-account-id | 待决 | 账号能力（AccountManager 上游） | 生产联调前：多账号隔离 | 账号能力提供稳定的去标识 accountId（或确认隔离键的合法来源）；在此之前缓存与暂存的账号隔离只能用演示单账号近似，不能证明多账号隔离 |
| g-account-realname | 待决 | 账号能力 | 真实实名能力接入（联调前） | 账号能力提供实名结果接口后，用真实实名替换未登录近似，并复核 AC-R8 与 BD-2 |
| g-payment-capability | 待决 | 支付部件（刘洋） | 真实支付免密接入（联调前） | 支付部件免密能力可用并给出接入方式；在此之前演示态只用本地模拟，不声明真实端到端可达 |
| g-create-outcome | 待决 | 支付部件（刘洋）+ 交通卡云（陈静） | 协议号有效期确认后（联调前） | 两边对齐协议号有效期与可复用性；若确认可复用，再评估在失败重试中复用同一 agreementNo，避免用户重复走验证 |
| g-amount-verify | 待决 | 支付（刘洋）+ 风控 | 开放面额修改前：支付验证策略 | 确认面额变更（上调/下调）是否要重新免密验证，并确认验证时如何把新面额作为单笔额度交给支付部件（验证入参、额度更新责任、取消/失败返回）；解锁前面额修改入口不实现 |
| g-update-sr-sync | 待决 | 交通卡云（陈静） | 联调前 | SR 补上 updateAutoTopupContract（入参、返回、错误结构、幂等）；蓝图契约先按会议确认的签名转写 |
| g-cu-split | 待决 | 钱包开发负责人 | 施工单位设计准备时 | 确认 SR 第 2 节两份端侧能力（策略查询与创建签约 / 状态查询与解约）的施工拆分与先后；本设计两份都设计，不删任何一份 |
| g-term-modules | 待决 | 研发（术语台账维护） | doc/glossary.yaml 下次刷新时 | 研发按现有工程结构确认四个术语的模块归属并写入 doc/glossary.yaml；确认前本单沿用 catalog 的 WalletMain 归属，业务含义已由需求方确认（人工答复-v2 Q4） |
| g-component-assets | 待决 | 组件资产策展人（component-catalog-bootstrap） | 后续组件资产自举时 | 工程建立 doc/component-index.yaml 与策划卡后，按五级选型复核本单复用 CommUI 组件与自建页面的取舍 |

| 风险/待决项 | 主责说明 | 状态 | 责任方 |
| --- | --- | --- | --- |
| d-amount-verify | [d-amount-verify](#design-6465636973696f6e3a642d616d6f756e742d766572696679) | 待决 | 支付（刘洋）+ 风控 |

#### 来源不可用与降级影响

| 来源能力 | 可用 | 实际处置 |
| --- | --- | --- |
| conventions-knowledge | 否 | 不适用 |
| component-assets | 否 | 待确认 |

#### 设计内容与表达诊断（非阻断）

- $.review\_summary.reader\_guide：尚未补写评审说明；按当前设计字段展示。

#### App 根问题

| 问题 | 回答 | 裁决 | 依据 |
| --- | --- | --- | --- |
| 模块边界是什么？ | 页面、服务与仓储都落 WalletMain（02-Feature），路由装配落 Phone；不新增模块，AccountManager 仍只承载账号域 | 已据证回答 | doc/module-catalog.yaml#modules\[name=WalletMain\]；view:development/node:d-service |
| 哪些能力通过接缝消费？ | 端侧对交通卡云的接缝是 AutoTopupRepository（5 个方法，形状按 SE 转写）；对支付部件的接缝是 AutoTopupPaymentVerifier（演示为本地模拟）；本端不判定是否该扣款 | 已据证回答 | view:development/node:d-repository；view:development/node:d-service；gap:g-payment-capability |
| 功能开关如何影响本切片？ | 开关 AUTO\_TOPUP\_SIGNUP\_ENTRY\_ENABLED 演示态为静态常量，生产由运营下发；关闭只隐藏新签约入口，已签约用户入口与动作照常 | 已据证回答 | decision:d-switch-source；acceptance:auto-topup-signup/AC:AC-5 |
| 谁生产、谁消费数据？ | 签约关系与状态由交通卡云生产；端侧缓存 wallet\_auto\_topup\_contract 是投影，消费者是详情页入口行与管理页；暂存 wallet\_auto\_topup\_draft 由签约页写、签约页读 | 已据证回答 | view:runtime/flow:flow-signup；view:development/node:d-storage |
| 生命周期有哪些触发？ | 页面进入触发策略/状态查询；用户点击触发建约、改档位、解约；没有后台定时与自动重试 | 已据证回答 | view:runtime/flow:flow-signup；view:runtime/flow:flow-manage |
| 谁拥有状态？ | 签约关系与余额判定的 owner 是交通卡云；端侧 AutoTopupService 只持有页面会话状态（idle/loading/signing/active/disabled），缓存是投影不是权威 | 已据证回答 | view:runtime/flow:flow-signup；view:deployment/node:deploy-transit-cloud |
| 如何初始化？ | NavPathContext 由宿主 Phone 在根页 attach；页面进入即取数据，不依赖模块初始化顺序；常量与缓存键在首次访问时惰性读写 | 已据证回答 | 01-Product/Phone/src/main/ets/pages/index.ets；view:development/node:d-storage |
| 如何发布与订阅？ | 端侧不用订阅机制：签约/改档位/解约成功后由页面重新取状态（发布 → 页面消费者），解约后清缓存；事件类通知不引入 | 已据证回答 | view:runtime/flow:flow-manage |
| 界面如何刷新？ | 页面状态用 @State 驱动，写操作完成或失败后回到同一页面刷新；记录与策略以云侧查询结果为准 | 已据证回答 | view:runtime/flow:flow-manage；view:logical/node:auto-topup-manage |
| 进程如何恢复？ | AppStorage 只跨页面、不跨进程：进程重建后按当前账号与卡重新查询云侧状态并回填缓存；缓存缺失且未取得卡云结果时，入口显示状态待确认、可重查；卡云确认未签约后才允许新签；不自动重试任何写操作 | 已据证回答 | view:development/node:d-storage；view:runtime/flow:flow-signup |

#### 独立质询处理结果

缺少可核验的关联调用原件；仅展示蓝图已有未决项，不能判定历史关闭或撤回。

未记录仍未关闭或待人决定的质询事项。

#### 编号速查

| 编号 | 类别 | 主责来源 |
| --- | --- | --- |
| AC-1 | 功能验收 | [AC-1](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d31) |
| AC-2 | 功能验收 | [AC-2](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d32) |
| AC-3 | 功能验收 | [AC-3](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d33) |
| AC-4 | 功能验收 | [AC-4](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d34) |
| AC-5 | 功能验收 | [AC-5](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d35) |
| AC-11 | 功能验收 | [AC-11](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f63726974657269613a41432d3131) |
| BD-1 | 边界验收 | [BD-1](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d31) |
| BD-77 | 边界验收 | [BD-77](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d3737) |
| BD-2 | 边界验收 | [BD-2](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d32) |
| BD-3 | 边界验收 | [BD-3](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e75702f626f756e6461726965733a42442d33) |
| AC-6 | 功能验收 | [AC-6](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d36) |
| AC-7 | 功能验收 | [AC-7](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d37) |
| AC-8 | 功能验收 | [AC-8](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d38) |
| AC-9 | 功能验收 | [AC-9](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d39) |
| AC-10 | 功能验收 | [AC-10](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f63726974657269613a41432d3130) |
| BD-5 | 边界验收 | [BD-5](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d35) |
| BD-4 | 边界验收 | [BD-4](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d34) |
| BD-6 | 边界验收 | [BD-6](#design-616363657074616e63653a766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e6167652f626f756e6461726965733a42442d36) |
| AC-15 | 功能验收 | [AC-15](#design-616363657074616e63653a766965773a72756e74696d652f666c6f773a666c6f772d7369676e75702f63726974657269613a41432d3135) |
| AC-18 | 功能验收 | [AC-18](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d706167652f63726974657269613a41432d3138) |
| AC-12 | 功能验收 | [AC-12](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f63726974657269613a41432d3132) |
| AutoTopupPolicy | 领域模型 | [AutoTopupPolicy](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f707570506f6c696379) |
| AutoTopupContract | 领域模型 | [AutoTopupContract](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f707570436f6e7472616374) |
| AutoTopupStatus | 领域模型 | [AutoTopupStatus](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f707570537461747573) |
| AutoTopupRecord | 领域模型 | [AutoTopupRecord](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f7075705265636f7264) |
| AutoTopupDraft | 领域模型 | [AutoTopupDraft](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d736572766963652f4175746f546f7075704472616674) |
| AutoTopupVerifyResult | 领域模型 | [AutoTopupVerifyResult](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d76657269666965722f4175746f546f707570566572696679526573756c74) |
| AC-13 | 功能验收 | [AC-13](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f6465732f63726974657269613a41432d3133) |
| AutoTopupChartCodes | 领域模型 | [AutoTopupChartCodes](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f6465732f4175746f546f7075704368617274436f646573) |
| AC-17 | 功能验收 | [AC-17](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f72792f63726974657269613a41432d3137) |
| AC-16 | 功能验收 | [AC-16](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d73746f726167652f63726974657269613a41432d3136) |
| AutoTopupConstants | 领域模型 | [AutoTopupConstants](#design-6d6f64656c3a766965773a646576656c6f706d656e742f6e6f64653a642d73746f726167652f4175746f546f707570436f6e7374616e7473) |
| AC-14 | 功能验收 | [AC-14](#design-616363657074616e63653a766965773a646576656c6f706d656e742f6e6f64653a642d7265736f75726365732f63726974657269613a41432d3134) |

#### 稳定设计地址

- blueprint:AR90006：[AR90006](#design-626c75657072696e743a41523930303036)
- view:logical：[逻辑视图](#design-766965773a6c6f676963616c)
- view:logical/node:auto-topup-models：[auto-topup-models](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d6f64656c73)
- view:logical/node:auto-topup-signup：[auto-topup-signup](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e7570)
- view:logical/node:auto-topup-manage：[auto-topup-manage](#design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e616765)
- view:runtime：[运行时视图](#design-766965773a72756e74696d65)
- view:runtime/node:rt-session：[rt-session](#design-766965773a72756e74696d652f6e6f64653a72742d73657373696f6e)
- view:runtime/node:rt-cache-projection：[rt-cache-projection](#design-766965773a72756e74696d652f6e6f64653a72742d63616368652d70726f6a656374696f6e)
- view:runtime/flow:flow-signup：[签约与建约](#design-766965773a72756e74696d652f666c6f773a666c6f772d7369676e7570)
- view:runtime/flow:flow-manage：[管理页状态与改档位、解约](#design-766965773a72756e74696d652f666c6f773a666c6f772d6d616e616765)
- view:development：[开发视图](#design-766965773a646576656c6f706d656e74)
- view:development/node:d-detail-page：[d-detail-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d64657461696c2d70616765)
- view:development/node:d-signup-page：[d-signup-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d70616765)
- view:development/node:d-manage-page：[d-manage-page](#design-766965773a646576656c6f706d656e742f6e6f64653a642d6d616e6167652d70616765)
- view:development/node:d-service：[d-service](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365)
- view:development/node:d-payment-verifier：[d-payment-verifier](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d7665726966696572)
- view:development/node:d-chart-codes：[d-chart-codes](#design-766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f646573)
- view:development/node:d-repository：[d-repository](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f7279)
- view:development/node:d-storage：[d-storage](#design-766965773a646576656c6f706d656e742f6e6f64653a642d73746f72616765)
- view:development/node:d-resources：[d-resources](#design-766965773a646576656c6f706d656e742f6e6f64653a642d7265736f7572636573)
- view:development/node:d-phone-route：[d-phone-route](#design-766965773a646576656c6f706d656e742f6e6f64653a642d70686f6e652d726f757465)
- view:deployment：[部署视图](#design-766965773a6465706c6f796d656e74)
- view:deployment/node:deploy-phone：[deploy-phone](#design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d70686f6e65)
- view:deployment/node:deploy-walletmain：[deploy-walletmain](#design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d77616c6c65746d61696e)
- view:deployment/node:deploy-transit-cloud：[deploy-transit-cloud](#design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d7472616e7369742d636c6f7564)
- view:deployment/node:deploy-payment：[deploy-payment](#design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d7061796d656e74)
- view:deployment/node:deploy-ops：[deploy-ops](#design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d6f7073)
- view:scenarios：[场景视图](#design-766965773a7363656e6172696f73)
- view:scenarios/node:scenario-signup-journey：[scenario-signup-journey](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d7369676e75702d6a6f75726e6579)
- view:scenarios/node:scenario-manage：[scenario-manage](#design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6d616e616765)
- relation:rel-signup-journey：[rel-signup-journey](#design-72656c6174696f6e3a72656c2d7369676e75702d6a6f75726e6579)
- relation:rel-manage-journey：[rel-manage-journey](#design-72656c6174696f6e3a72656c2d6d616e6167652d6a6f75726e6579)
- relation:rel-signup-runtime：[rel-signup-runtime](#design-72656c6174696f6e3a72656c2d7369676e75702d72756e74696d65)
- relation:rel-manage-runtime：[rel-manage-runtime](#design-72656c6174696f6e3a72656c2d6d616e6167652d72756e74696d65)
- relation:rel-service-flow：[rel-service-flow](#design-72656c6174696f6e3a72656c2d736572766963652d666c6f77)
- relation:rel-repo-contract：[rel-repo-contract](#design-72656c6174696f6e3a72656c2d7265706f2d636f6e7472616374)
- relation:rel-signup-page：[rel-signup-page](#design-72656c6174696f6e3a72656c2d7369676e75702d70616765)
- relation:rel-deploy：[rel-deploy](#design-72656c6174696f6e3a72656c2d6465706c6f79)
- relation:rel-route：[rel-route](#design-72656c6174696f6e3a72656c2d726f757465)
- relation:rel-service-manage-flow：[rel-service-manage-flow](#design-72656c6174696f6e3a72656c2d736572766963652d6d616e6167652d666c6f77)
- relation:rel-manage-page-flow：[rel-manage-page-flow](#design-72656c6174696f6e3a72656c2d6d616e6167652d706167652d666c6f77)
- relation:rel-detail-entry：[rel-detail-entry](#design-72656c6174696f6e3a72656c2d64657461696c2d656e747279)
- relation:rel-repo-policy：[rel-repo-policy](#design-72656c6174696f6e3a72656c2d7265706f2d706f6c696379)
- relation:rel-repo-status：[rel-repo-status](#design-72656c6174696f6e3a72656c2d7265706f2d737461747573)
- relation:rel-repo-update：[rel-repo-update](#design-72656c6174696f6e3a72656c2d7265706f2d757064617465)
- relation:rel-repo-cancel：[rel-repo-cancel](#design-72656c6174696f6e3a72656c2d7265706f2d63616e63656c)
- relation:rel-verifier-flow：[rel-verifier-flow](#design-72656c6174696f6e3a72656c2d76657269666965722d666c6f77)
- relation:rel-codes-service：[rel-codes-service](#design-72656c6174696f6e3a72656c2d636f6465732d73657276696365)
- relation:rel-deploy-signup：[rel-deploy-signup](#design-72656c6174696f6e3a72656c2d6465706c6f792d7369676e7570)
- relation:rel-deploy-manage：[rel-deploy-manage](#design-72656c6174696f6e3a72656c2d6465706c6f792d6d616e616765)
- decision:d-carry-walletmain：[d-carry-walletmain](#design-6465636973696f6e3a642d63617272792d77616c6c65746d61696e)
- decision:d-no-card-detail：[d-no-card-detail](#design-6465636973696f6e3a642d6e6f2d636172642d64657461696c)
- decision:d-pages-route：[d-pages-route](#design-6465636973696f6e3a642d70616765732d726f757465)
- decision:d-repository-mock：[d-repository-mock](#design-6465636973696f6e3a642d7265706f7369746f72792d6d6f636b)
- decision:d-storage-keys：[d-storage-keys](#design-6465636973696f6e3a642d73746f726167652d6b657973)
- decision:d-update-contract：[d-update-contract](#design-6465636973696f6e3a642d7570646174652d636f6e7472616374)
- decision:d-amount-verify：[d-amount-verify](#design-6465636973696f6e3a642d616d6f756e742d766572696679)
- decision:d-entry-call-site：[d-entry-call-site](#design-6465636973696f6e3a642d656e7472792d63616c6c2d73697465)
- decision:d-create-unknown-retry：[d-create-unknown-retry](#design-6465636973696f6e3a642d6372656174652d756e6b6e6f776e2d7265747279)
- decision:d-payment-sim：[d-payment-sim](#design-6465636973696f6e3a642d7061796d656e742d73696d)
- decision:d-realname-sim：[d-realname-sim](#design-6465636973696f6e3a642d7265616c6e616d652d73696d)
- decision:d-switch-source：[d-switch-source](#design-6465636973696f6e3a642d7377697463682d736f75726365)
- decision:d-resources：[d-resources](#design-6465636973696f6e3a642d7265736f7572636573)
- decision:d-acr1：[d-acr1](#design-6465636973696f6e3a642d61637231)
- decision:d-entry-visibility：[d-entry-visibility](#design-6465636973696f6e3a642d656e7472792d7669736962696c697479)
- decision:d-agreement-text：[d-agreement-text](#design-6465636973696f6e3a642d61677265656d656e742d74657874)
- decision:d-term-modules：[d-term-modules](#design-6465636973696f6e3a642d7465726d2d6d6f64756c6573)
- gap:g-records-failure-reason：[g-records-failure-reason](#design-6761703a672d7265636f7264732d6661696c7572652d726561736f6e)
- gap:g-account-id：[g-account-id](#design-6761703a672d6163636f756e742d6964)
- gap:g-account-realname：[g-account-realname](#design-6761703a672d6163636f756e742d7265616c6e616d65)
- gap:g-payment-capability：[g-payment-capability](#design-6761703a672d7061796d656e742d6361706162696c697479)
- gap:g-create-outcome：[g-create-outcome](#design-6761703a672d6372656174652d6f7574636f6d65)
- gap:g-amount-verify：[g-amount-verify](#design-6761703a672d616d6f756e742d766572696679)
- gap:g-update-sr-sync：[g-update-sr-sync](#design-6761703a672d7570646174652d73722d73796e63)
- gap:g-cu-split：[g-cu-split](#design-6761703a672d63752d73706c6974)
- gap:g-term-modules：[g-term-modules](#design-6761703a672d7465726d2d6d6f64756c6573)
- gap:g-component-assets：[g-component-assets](#design-6761703a672d636f6d706f6e656e742d617373657473)
- contract:auto-topup-policy：[auto-topup-policy](#design-636f6e74726163743a6175746f2d746f7075702d706f6c696379)
- contract:auto-topup-create：[auto-topup-create](#design-636f6e74726163743a6175746f2d746f7075702d637265617465)
- contract:auto-topup-update：[auto-topup-update](#design-636f6e74726163743a6175746f2d746f7075702d757064617465)
- contract:auto-topup-status：[auto-topup-status](#design-636f6e74726163743a6175746f2d746f7075702d737461747573)
- contract:auto-topup-cancel：[auto-topup-cancel](#design-636f6e74726163743a6175746f2d746f7075702d63616e63656c)

通过 /component-design 提出意见。

### H 4+1 与章节对照

| 建模视图 | 正文阅读位置 |
| --- | --- |
| 场景（+1） | [用户旅程与界面](#journey)、[验收](#acceptance) |
| 逻辑 | [整体方案](#solution)、[数据与存储](#data) |
| 运行时 | [关键流程](#flows)、[失败与恢复](#recovery) |
| 开发 | [整体方案](#solution)、[施工与上线](#delivery) |
| 部署 | [质量与安全](#quality)、[施工与上线](#delivery) |

#### 场景视图（+1）

<a id="design-766965773a7363656e6172696f73"></a>
表达目标用户、前提、旅程与人群差异，并追到逻辑、运行、开发与部署视图

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | 用户只能手工充值；余额用尽在闸机前才发现。 | 一次签约后由系统自动充值；签约、管理、停用重签三条路径都有明确去向。 | 新增自动充值旅程与管理路径 |

<a id="design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d7369676e75702d6a6f75726e6579"></a><a id="design-766965773a7363656e6172696f732f6e6f64653a7363656e6172696f2d6d616e616765"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 |
| --- | --- | --- | --- |
| scenario-signup-journey | — / 钱包客户端设计（WalletMain） | 不存在 | 六步旅程：详情页入口 → 签约页选门限面额并同意协议 → 免密验证 → 建约 → 已开启态 → 管理页查看记录/改档位/关闭 |
| scenario-manage | — / 钱包客户端设计（WalletMain） | 不存在 | 管理：查看状态与记录、改门限面额、关闭；停用后看原因并重签 |

未记录：依据。

#### 逻辑视图

<a id="design-766965773a6c6f676963616c"></a>
表达自动充值的业务实体、状态与端云操作边界：端侧只有签约入口、签约交互与状态展示，判定与扣款全部在服务端

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | 工程内没有自动充值的任何实体与操作：交通卡只是卡种数据（CardRepository 的 c2），没有签约、状态、记录或档位概念；测试（交付回流件）与评审意见均未进入本设计来源。 | 四个业务实体（AutoTopupPolicy、AutoTopupContract、AutoTopupStatus、AutoTopupRecord）与两个能力（签约、管理）；五个端云操作（getAutoTopupPolicy、createAutoTopupContract、updateAutoTopupContract、getAutoTopupStatus、cancelAutoTopupContract）；签约状态枚举 none/active/disabled，记录结果 success/failed/pending（充值中由云侧补写）。 | 新增实体、状态枚举与五个端云操作；端侧新增从入口到签约结果、从管理页到改档位/解约的两条业务链。 |

<a id="design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d6f64656c73"></a><a id="design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d7369676e7570"></a><a id="design-766965773a6c6f676963616c2f6e6f64653a6175746f2d746f7075702d6d616e616765"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 |
| --- | --- | --- | --- |
| auto-topup-models | — / 钱包客户端设计（WalletMain） | 无 | AutoTopupPolicy{signable, unsignableReason, thresholdOptionsCents\[\], amountOptionsCents\[\], dailyLimitCents, agreementText}；AutoTopupContract{contractNo, thresholdCents, amountCents, contractStatus}；AutoTopupStatus{contractStatus, contractNo?, thresholdCents?, amountCents?, records\[\], consecutiveFailures, disabledReason?}；AutoTopupRecord{time, amountCents, result, failReason?}；AutoTopupDraft{thresholdCents, amountCents} |
| auto-topup-signup | — / 钱包客户端设计（WalletMain） | 无签约能力；入口行与签约页都不存在 | 入口可见性（开关 × 签约态 × 可签约性 × 支付能力可用性）→ 未实名点入口先去实名，返回签约页，已有本账号本卡选择继续保留 → 签约页选择四档门限和三档面额，勾选协议 → 点开启 → 免密验证（支付部件）→ createAutoTopupContract（含既有签约复用）→ 已开启态；验证取消或失败时留在签约页且选择保留 |
| auto-topup-manage | — / 钱包客户端设计（WalletMain） | 无管理能力；充值记录没有既有模型 | 管理页展示当前签约状态与当前策略、最近充值记录（单条失败原因待云侧字段，到达前不展示；停用原因在停用横幅）；动作：改门限（updateAutoTopupContract）、关闭自动充值（cancelAutoTopupContract）、停用后重新签约；页头交通卡号用 MaskUtil.maskAccount 脱敏展示 |

未记录：依据。

#### 运行时视图

<a id="design-766965773a72756e74696d65"></a>
表达签约与管理两条运行链：触发、首次加载、权威与状态、写入与发布、消费、失败恢复

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | 没有自动充值的运行链；页面只从本地仓储取静态数据，没有任何云侧交互。 | 两条运行链：flow-signup（进入签约页→取策略→选档→免密验证→建约→发布已开启→管理页消费者）与 flow-manage（进入管理页→取状态→改档位/解约→发布→页面刷新）。 | 新增两条运行链与它们的失败恢复；新增免网缓存作为投影。 |

<a id="design-766965773a72756e74696d652f6e6f64653a72742d73657373696f6e"></a><a id="design-766965773a72756e74696d652f6e6f64653a72742d63616368652d70726f6a656374696f6e"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 | 依据 |
| --- | --- | --- | --- | --- |
| rt-session | — / WalletMain（钱包客户端开发） | 没有自动充值的运行时会话状态：页面进入只读本地仓储数据 | AutoTopupService 持有页面会话状态：idle → loadingPolicy → signingUp → verifying → creating → active&#124;failed&#124;cancelled；管理页 loading → active&#124;disabled → updating&#124;cancelling → active，超时/无响应进入 resultUnconfirmed（不判成功或失败，重新查询云侧后再定）；每次写操作完成或失败后由页面重新取状态，不跨页共享订阅 | view:runtime/flow:flow-signup；view:runtime/flow:flow-manage；decision:d-create-unknown-retry |
| rt-cache-projection | — / WalletMain（钱包客户端开发） | 无投影：页面每次只读仓储，没有跨页可见的签约状态 | 免网缓存 wallet\_auto\_topup\_contract 作为云侧状态的投影供入口行与管理页消费；进入页面即用云侧查询覆盖，缺失以云侧为准；解约成功后清除 | view:development/node:d-storage；gap:g-account-id |

#### 开发视图

<a id="design-766965773a646576656c6f706d656e74"></a>
表达实际落点：WalletMain 内新增模型、仓储、服务、支付验证衔接、三个页面、常量与埋点登记；Phone 增加三条路由映射，卡包列表增加进入详情页的入口

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | WalletMain 只有 CardRepository/HomeRepository/MineRepository 与首页/卡包/添卡页面；Phone 的 navDestinationMap 只映射 CardPackPage 与 AddCardEntryPage，卡包列表只 push 添卡页。 | WalletMain 新增 data/model/auto-topup 五个模型、data/repository/AutoTopupRepository、domain/service/AutoTopupService、domain/service/AutoTopupPaymentVerifier、三个 presentation 页面、shared/constant/AutoTopupConstants 与 AutoTopupChartCodes、资源键；Phone 增加 TransitCardDetailPage、AutoTopupSignupPage、AutoTopupManagePage 三个路由映射；CardPackPage 的卡列表项增加进入详情页。 | 新增 14 个文件、修改 4 个既有文件（Phone 路由、WalletMain 导出、CardPackPage、MineTabPage），不新增模块、不改动既有依赖边。 |

<a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d64657461696c2d70616765"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d7369676e75702d70616765"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d6d616e6167652d70616765"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d73657276696365"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d7061796d656e742d7665726966696572"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d63686172742d636f646573"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d7265706f7369746f7279"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d73746f72616765"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d7265736f7572636573"></a><a id="design-766965773a646576656c6f706d656e742f6e6f64653a642d70686f6e652d726f757465"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 | 依据 |
| --- | --- | --- | --- | --- |
| d-detail-page | WalletMain / WalletMain（钱包客户端开发） | 无交通卡详情页；余额与入口行都不存在 | 新建 TransitCardDetailPage：余额卡（余额与卡面取自卡包既有演示数据，卡号脱敏展示；真实余额数据源不在本单）、自动充值入口行（卡云已确认态与状态待确认提示）；已生效或停用进入管理，确认为未签时再查开关与支付能力，关闭或能力不可用时隐藏新签入口。云侧未确认前提示重查，暂缓新签。本单不新建交易记录页，充值记录在本单由管理页展示 | view:logical/node:auto-topup-signup；decision:d-no-card-detail；decision:d-entry-call-site；decision:d-entry-visibility |
| d-signup-page | WalletMain / WalletMain（钱包客户端开发） | 无签约页 | 新建 AutoTopupSignupPage：门限四档单选、面额三档单选、协议勾选（协议文案来自 agreementText，含单日上限说明）、「同意并开启自动充值」按钮联动；未实名/已签约/验证失败三种情形各有去向 | view:logical/node:auto-topup-signup；view:runtime/flow:flow-signup；decision:d-payment-sim；decision:d-acr1 |
| d-manage-page | WalletMain / WalletMain（钱包客户端开发） | 无管理页 | 新建 AutoTopupManagePage：顶部状态（已开启/停用横幅）与当前策略、最近记录列表（单条失败原因待云侧字段，到达前不展示）、修改门限入口（面额入口待 g-amount-verify 解锁后提供）、关闭自动充值、停用后重新签约；记录卡号脱敏展示 | view:logical/node:auto-topup-manage；view:runtime/flow:flow-manage；gap:g-records-failure-reason |
| d-service | WalletMain / WalletMain（钱包客户端开发） | 无自动充值服务；WalletMain 内没有 domain/service 层实现（既有页面直接调用 Repository） | 新建 AutoTopupService：getPolicy/createContract/updateContract/getStatus/cancelContract，负责策略与状态读取、暂存、缓存、阶段记录，并把支付部件验证与云侧调用串起来 | view:runtime/flow:flow-signup；view:runtime/flow:flow-manage；contract:auto-topup-create |
| d-payment-verifier | WalletMain / WalletMain（钱包客户端开发） | 工程没有支付/免密能力（检索零命中），签约无法真实拉起验证界面 | 新建 AutoTopupPaymentVerifier：把协议文案与协议号交给支付部件（演示为本地实现）并返回授权结果或取消；接口形状为 verify(agreementText, agreementNo, amountCents) → Promise&lt;AutoTopupVerifyResult&gt;，结果为 authorized/cancelled/failed；真实支付部件接入时替换实现，不改上层服务与页面 | view:runtime/flow:flow-signup；decision:d-payment-sim；gap:g-payment-capability |
| d-chart-codes | WalletMain / WalletMain（钱包客户端开发） | 仓内没有流程/步骤/内码登记文件，业务代码没有 Chart 调用 | 新建 AutoTopupChartCodes：流程号 001（自动充值）、六个步骤号与十位内码常量，结果分类复用 WalletFuncResult；登记前核冲突，取号与语义见 story\_details 的埋点明细 | view:development/node:d-service；view:development/node:d-chart-codes |
| d-repository | WalletMain / WalletMain（钱包客户端开发） | WalletMain 只有 CardRepository/HomeRepository/MineRepository，没有交通卡云接口调用；无网络层 | 新建 AutoTopupRepository：按 SE 转写实现 5 个方法的请求/响应形状；演示态以本地 Mock 应答（与接口同形），真实联网实现待云侧联调时接入 | contract:auto-topup-policy；contract:auto-topup-create；contract:auto-topup-status；decision:d-repository-mock |
| d-storage | WalletMain / WalletMain（钱包客户端开发） | 无自动充值缓存与暂存；AccountManager 有 AppStorage 登录态但没有去标识账号 ID | AutoTopupConstants 定义 wallet\_auto\_topup\_contract（Record&lt;cardId, {contractNo, 门限, 面额, 状态}&gt;，免网展示）与 wallet\_auto\_topup\_draft（Record&lt;cardId, {门限, 面额}&gt; 暂存）；MineTabPage 的登出处理调用 AutoTopupService.clearSession() 清两个键；缺失时以云侧查询为准；不参与备份恢复 | view:runtime/flow:flow-signup；decision:d-storage-keys；decision:d-entry-call-site；gap:g-account-id |
| d-resources | WalletMain / WalletMain（钱包客户端开发） | WalletMain 已有 app.string/app.color/app.float 资源；无自动充值文案 | 新增或复用自动充值入口行、签约页、管理页、停用横幅与 Toast 文案；图标沿用 sys.symbol，不引入新图片；新增字符串中英文齐备并登记待翻译清单 | view:development/node:d-signup-page；decision:d-resources |
| d-phone-route | Phone / Phone（壳层开发） | navDestinationMap 只映射 CardPackPage 与 AddCardEntryPage；新增页面要改三处（页面 builder、模块 index 导出、宿主名字分支） | navDestinationMap 增加 TransitCardDetailPage、AutoTopupSignupPage、AutoTopupManagePage 三个名字分支；WalletMain index.ets 导出对应 builder | decision:d-pages-route；view:development/node:d-detail-page |

```mermaid
flowchart TD
  n1["d-detail-page"]
  n2["d-signup-page"]
  n3["d-manage-page"]
  n4["d-service"]
  n5["d-payment-verifier"]
  n6["d-chart-codes"]
  n7["d-repository"]
  n8["d-storage"]
  n9["d-resources"]
  n10["d-phone-route"]
  n6 -->|provides-codes-to| n4
```

#### 部署视图

<a id="design-766965773a6465706c6f796d656e74"></a>
表达实际运行落点与外部责任：本部件是手机应用（Phone HAP + WalletMain HAR），外部参与方只记当前事实

| 适用性 | 本次影响 | 当前 | 目标 | 变化/依据 |
| --- | --- | --- | --- | --- |
| 适用 | 有变化 | Phone HAP 装载 WalletMain HAR；交通卡云、支付部件与运营管理台在工程内都没有接入代码，均为外部责任方。 | 同一运行拓扑不变；本需求把自动充值的页面与数据能力放进 WalletMain，仍由 Phone 装配；云侧接口、支付免密与运营开关分别由外部承担。 | WalletMain 增加页面与数据能力；外部三方的交互面新增自动充值接口与免密验证。 |

<a id="design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d70686f6e65"></a><a id="design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d77616c6c65746d61696e"></a><a id="design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d7472616e7369742d636c6f7564"></a><a id="design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d7061796d656e74"></a><a id="design-766965773a6465706c6f796d656e742f6e6f64653a6465706c6f792d6f7073"></a>
| 设计对象 | 模块/责任方 | 当前 | 目标 |
| --- | --- | --- | --- |
| deploy-phone | Phone / Phone（壳层） | PhoneAbility 加载 pages/index，根 Navigation + 双 Tab；navDestination 映射两个业务页 | 同一壳层增加三个 navDestination 名字分支；运行形态与进程模型不变 |
| deploy-walletmain | WalletMain / WalletMain | WalletMain HAR 提供首页/我的/卡包/添卡页面与本地仓储 | 新增交通卡详情、签约、管理三个页面与自动充值服务/仓储/常量 |
| deploy-transit-cloud | — / 交通卡云（外部） | 签约关系、余额判定、订单与停用的唯一真源 | 签约关系、余额判定、订单与停用的唯一真源 |
| deploy-payment | — / 支付部件（外部） | 本工程未接入；免密验证由支付部件承担（SR 第 1 节） | 本工程未接入；免密验证由支付部件承担（SR 第 1 节） |
| deploy-ops | — / 运营管理台（外部） | 配置下发方：功能开关与门限/面额档位 | 配置下发方：功能开关与门限/面额档位 |

未记录：依据。

#### 本部件落点与外部参与方

| 参与方 | 职责 | 输入 | 输出 | 不负责范围 | 失败影响 |
| --- | --- | --- | --- | --- | --- |
| deploy-phone | 应用壳、根导航与路由映射；多 HAR 装配 | 用户点击入口与页面跳转 | 页面栈与目标页面 | 业务数据、签约判定与扣款 | 路由未注册时点入口无响应，签约与管理页面不可达 |
| deploy-walletmain | 签约入口与签约交互；状态与记录展示；端侧缓存与暂存 | 用户动作；云侧接口返回；支付部件授权结果 | 签约请求；状态页面与提示 | 门限判定、订单创建与扣款；免密协议与支付凭据 | WalletMain 不可用时钱包主功能不可用；自动充值页面不可达 |
| deploy-transit-cloud | 门限判定；订单创建；连续失败停用；签约关系持久化 | 钱包的 5 个接口调用；余额上报 | 签约、触发与订单结果（扣款结果由支付部件给出） | 端侧页面与交互；支付免密协议 | 云侧不可用时入口与页面只能展示缓存并以失败提示收场，不产生本地建约 |
| deploy-payment | 免密协议签约；单笔额度校验；按协议完成扣款 | 协议文案与协议号；用户当场确认 | 授权结果（协议号） | 改变签约关系；重复扣款 | 支付能力不可用时隐藏新签约入口（SR 第 5 节）；本工程以本地模拟承接，真实端到端未验证 |
| deploy-ops | 下发开关与档位；配置不可用时按关闭处理 | 运营配置 | 开关与档位 | 钱包端页面（本需求不交付管理台页面） | 配置不可用按关闭处理：隐藏新签约入口，已签约用户照常 |

#### 外部契约与关系的本侧责任

| 契约 | 责任方 | 本侧需要方 | 认领 CU |
| --- | --- | --- | --- |
| auto-topup-policy | 交通卡云（SR90006 设计方） | 签约页展示与可签约性判定 | 无 CU 直接引用 |
| auto-topup-create | 交通卡云（SR90006 设计方） | 签约建约与复用既有签约 | 无 CU 直接引用 |
| auto-topup-update | 交通卡云（会议确认，SR 待补） | 管理页改门限与面额 | 无 CU 直接引用 |
| auto-topup-status | 交通卡云（SR90006 设计方） | 管理页状态与最近记录展示 | 无 CU 直接引用 |
| auto-topup-cancel | 交通卡云（SR90006 设计方） | 关闭自动充值 | 无 CU 直接引用 |

#### 各视图的显式联系

<a id="design-72656c6174696f6e3a72656c2d7369676e75702d6a6f75726e6579"></a><a id="design-72656c6174696f6e3a72656c2d6d616e6167652d6a6f75726e6579"></a><a id="design-72656c6174696f6e3a72656c2d7369676e75702d72756e74696d65"></a><a id="design-72656c6174696f6e3a72656c2d6d616e6167652d72756e74696d65"></a><a id="design-72656c6174696f6e3a72656c2d736572766963652d666c6f77"></a><a id="design-72656c6174696f6e3a72656c2d7265706f2d636f6e7472616374"></a><a id="design-72656c6174696f6e3a72656c2d7369676e75702d70616765"></a><a id="design-72656c6174696f6e3a72656c2d6465706c6f79"></a><a id="design-72656c6174696f6e3a72656c2d726f757465"></a><a id="design-72656c6174696f6e3a72656c2d736572766963652d6d616e6167652d666c6f77"></a><a id="design-72656c6174696f6e3a72656c2d6d616e6167652d706167652d666c6f77"></a><a id="design-72656c6174696f6e3a72656c2d64657461696c2d656e747279"></a><a id="design-72656c6174696f6e3a72656c2d7265706f2d706f6c696379"></a><a id="design-72656c6174696f6e3a72656c2d7265706f2d737461747573"></a><a id="design-72656c6174696f6e3a72656c2d7265706f2d757064617465"></a><a id="design-72656c6174696f6e3a72656c2d7265706f2d63616e63656c"></a><a id="design-72656c6174696f6e3a72656c2d76657269666965722d666c6f77"></a><a id="design-72656c6174696f6e3a72656c2d636f6465732d73657276696365"></a><a id="design-72656c6174696f6e3a72656c2d6465706c6f792d7369676e7570"></a><a id="design-72656c6174696f6e3a72656c2d6465706c6f792d6d616e616765"></a>
| 关系 | 起点 | 终点 | 类型 | 责任方 | 认领 CU |
| --- | --- | --- | --- | --- | --- |
| rel-signup-journey | view:scenarios/node:scenario-signup-journey | view:logical/node:auto-topup-signup | scenario-realized-by | 钱包客户端设计（WalletMain） | 无 CU 直接引用 |
| rel-manage-journey | view:scenarios/node:scenario-manage | view:logical/node:auto-topup-manage | scenario-realized-by | 钱包客户端设计（WalletMain） | 无 CU 直接引用 |
| rel-signup-runtime | view:runtime/flow:flow-signup | view:logical/node:auto-topup-signup | flow-orchestrates | 钱包客户端设计（WalletMain） | 无 CU 直接引用 |
| rel-manage-runtime | view:runtime/flow:flow-manage | view:logical/node:auto-topup-manage | flow-orchestrates | 钱包客户端设计（WalletMain） | 无 CU 直接引用 |
| rel-service-flow | view:development/node:d-service | view:runtime/flow:flow-signup | 实现 | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-repo-contract | view:development/node:d-repository | contract:auto-topup-create | 实现 | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-signup-page | view:development/node:d-signup-page | view:runtime/flow:flow-signup | hosts-flow | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-deploy | view:development/node:d-detail-page | view:deployment/node:deploy-walletmain | deployed-in | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-route | view:development/node:d-phone-route | view:deployment/node:deploy-phone | deployed-in | Phone（壳层开发） | 无 CU 直接引用 |
| rel-service-manage-flow | view:development/node:d-service | view:runtime/flow:flow-manage | 实现 | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-manage-page-flow | view:development/node:d-manage-page | view:runtime/flow:flow-manage | hosts-flow | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-detail-entry | view:development/node:d-detail-page | view:runtime/flow:flow-signup | entry-to-flow | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-repo-policy | view:development/node:d-repository | contract:auto-topup-policy | 实现 | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-repo-status | view:development/node:d-repository | contract:auto-topup-status | 实现 | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-repo-update | view:development/node:d-repository | contract:auto-topup-update | 实现 | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-repo-cancel | view:development/node:d-repository | contract:auto-topup-cancel | 实现 | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-verifier-flow | view:development/node:d-payment-verifier | view:runtime/flow:flow-signup | participates-in | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-codes-service | view:development/node:d-chart-codes | view:development/node:d-service | provides-codes-to | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-deploy-signup | view:development/node:d-signup-page | view:deployment/node:deploy-walletmain | deployed-in | WalletMain（钱包客户端开发） | 无 CU 直接引用 |
| rel-deploy-manage | view:development/node:d-manage-page | view:deployment/node:deploy-walletmain | deployed-in | WalletMain（钱包客户端开发） | 无 CU 直接引用 |

```mermaid
flowchart LR
  n1["scenario-signup-journey（场景）"]
  n2["auto-topup-signup（逻辑）"]
  n3["scenario-manage（场景）"]
  n4["auto-topup-manage（逻辑）"]
  n5["签约与建约（运行）"]
  n6["管理页状态与改档位、解约（运行）"]
  n7["d-service（开发）"]
  n8["d-repository（开发）"]
  n9["auto-topup-create"]
  n10["d-signup-page（开发）"]
  n11["d-detail-page（开发）"]
  n12["deploy-walletmain（部署）"]
  n13["d-phone-route（开发）"]
  n14["deploy-phone（部署）"]
  n15["d-manage-page（开发）"]
  n16["auto-topup-policy"]
  n17["auto-topup-status"]
  n18["auto-topup-update"]
  n19["auto-topup-cancel"]
  n20["d-payment-verifier（开发）"]
  n21["d-chart-codes（开发）"]
  n1 -->|scenario-realized-by| n2
  n3 -->|scenario-realized-by| n4
  n5 -->|flow-orchestrates| n2
  n6 -->|flow-orchestrates| n4
  n7 -->|实现| n5
  n8 -->|实现| n9
  n10 -->|hosts-flow| n5
  n11 -->|deployed-in| n12
  n13 -->|deployed-in| n14
  n7 -->|实现| n6
  n15 -->|hosts-flow| n6
  n11 -->|entry-to-flow| n5
  n8 -->|实现| n16
  n8 -->|实现| n17
  n8 -->|实现| n18
  n8 -->|实现| n19
  n20 -->|participates-in| n5
  n21 -->|provides-codes-to| n7
  n10 -->|deployed-in| n12
  n15 -->|deployed-in| n12
```

##### scenario-signup-journey

| 旅程步骤 | 阶段 | 前置条件 | 用户动作 | 系统行为 |
| --- | --- | --- | --- | --- |
| J1 | 入口 | 交通卡已在卡包 | 在交通卡详情页点「自动充值」入口行 | 卡云确认生效或停用时进管理；确认为未签约才按开关与支付能力展示新签入口；未实名点入口即引导实名。状态未知时提示可重查，暂缓新签 |
| J2 | 签约页 | 可签约 | 选门限与面额、阅读并勾选免密扣款协议 | 按钮在勾选后可点；档位来自 getAutoTopupPolicy |
| J3 | 免密验证 | 已点开启 | 在支付验证界面确认开通 | 支付部件拉起验证并返回授权或取消 |
| J4 | 建约 | 验证通过 | 无 | 调用 createAutoTopupContract；已有生效签约时返回既有 contractNo 并转管理页 |
| J5 | 已开启 | 建约成功 | 返回详情页 | 入口行显示已开启与当前门限面额 |
| J6 | 管理 | 已签约 | 进入管理页查看记录、改门限面额或关闭 | 展示状态与记录；改档位走 update，关闭走 cancel |

| 适用人群/路径 | 差异 |
| --- | --- |
| 未登录/未实名用户 | 入口可见，点击即引导实名；成功后进入签约页，有同账号同卡旧选择时回填。演示态以未登录近似未实名；AC-R1 已按 d-acr1 定案，真实实名能力待 g-account-realname |
| 已有生效签约的用户 | 进管理页而不是签约页，不重复签约 |

| 逻辑对象/契约 | 运行流 | 开发落点 | 部署落点 |
| --- | --- | --- | --- |
| view:logical/node:auto-topup-signup | view:runtime/flow:flow-signup | view:development/node:d-signup-page | view:deployment/node:deploy-walletmain；view:deployment/node:deploy-payment |

##### scenario-manage

| 旅程步骤 | 阶段 | 前置条件 | 用户动作 | 系统行为 |
| --- | --- | --- | --- | --- |
| M1 | 进入 | 已签约 | 点入口行或从详情页进入管理页 | 调用 getAutoTopupStatus 展示状态与记录 |
| M2 | 改档位 | 已签约 | 修改门限并保存（面额入口待 g-amount-verify 解锁） | 只改门限直接 update；面额变更的验证要求待定，解锁前不提供入口 |
| M3 | 关闭 | 已签约 | 点关闭自动充值并确认 | 调用 cancelAutoTopupContract，成功后清除缓存 |
| M4 | 停用 | contractStatus=disabled | 查看停用原因 | 展示停用横幅与原因并提供重新签约开启 |

| 适用人群/路径 | 差异 |
| --- | --- |
| 开关关闭时的已签约用户 | 入口仍显示，管理页动作照常 |
| 连续失败被停用的用户 | 顶部停用横幅与失败原因，可重新签约 |

| 逻辑对象/契约 | 运行流 | 开发落点 | 部署落点 |
| --- | --- | --- | --- |
| view:logical/node:auto-topup-manage | view:runtime/flow:flow-manage | view:development/node:d-manage-page | view:deployment/node:deploy-walletmain；view:deployment/node:deploy-transit-cloud |
