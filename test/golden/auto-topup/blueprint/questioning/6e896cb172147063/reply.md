isolated: true
provider: "subagent:isolated-reviewer"
candidate_sha256: "sha256:6e896cb172147063e233e5b63d82cc56ee3d2d2c2680e83b2cb35fe70d6371c5"
screens:
  - "现状：钱包现有页面是首页/我的/卡包/添卡，交通卡只是 CardRepository 的卡种 c2，没有详情页、自动充值入口、签约/状态/记录能力（CardRepository 只提供卡种与卡包计数）。"
  - "变化：新增交通卡详情、签约、管理三页，WalletMain 新增自动充值模型/仓储/服务/常量，Phone 的 navDestinationMap 注册三条路由；演示态数据由本地 Mock 应答，签约关系与扣款仍归交通卡云。"
  - "用户得到什么：从详情页入口行看到未开启/已开启/停用，选门限（5/10/20/30 元）与面额（20/50/100 元）、勾协议、过免密验证后签约；管理页看状态与最近记录、改门限/面额、关闭、停用后重签。"
  - "范围：端侧只做入口、签约交互、状态与记录展示、改档位与解约、免网缓存/暂存与开关消费；门限判定、订单、扣款、停用、免密协议与运营管理台不在本单。"
reading:
  - no: 1
    where: "§1 方案摘要（L21-L23）、§5 整体方案（L104-L110）、§6 关键流程（L113-L134）"
    answer: "能：一句话是『判定与扣款全部在服务端，端侧只展示状态与记录、改档位与关闭』；两条链（签约与建约、管理页状态与改档位/解约）与五个端云操作能串起来，页面、service、repository 的归属也能复述。"
    unclear: "§11 开头『尚未拆分』与同节文件树/上线表并列，读者不知道施工到底有没有拆；§8 每张决策表的『选了什么』是『—』、『被否方案』统一『未记录；不推测被否选择』，十分钟能读懂主链，读不到取舍。"
  - no: 2
    where: "§8 关键取舍（L149-L318）"
    answer: "取舍有 12 条：落 WalletMain、新建交通卡详情页、三处路由注册、Repository 本地 Mock、AppStorage 两键、改档位走 update 而非解约重签、面额变化先验证、create 结果未知不自动重试、支付/实名用本地模拟、开关为静态常量、资源先复用；每条都给了理由。"
    unclear: "关键取舍只有选中项与理由，没有备选：每张决策表『选了什么』为空，被否方案统一『未记录』；d-amount-verify 的理由写『刘洋已明确…上调要重新验证』，但正文没有给出处，读者无法核对这条结论是否已定。"
  - no: 3
    where: "§5（L104-L110）、§6（L113-L134）、§7（L136-L147）、§8 d-payment-sim/d-storage-keys"
    answer: "调用链：详情页入口 → 签约页 getPolicy → startSignup 暂存 → 支付部件免密验证 → createContract → 写缓存/发布 → 入口/管理页消费；管理页 getStatus → update（面额变化先验证）/cancel → 清缓存/发布。页面、service、repository、缓存各有归属。"
    unclear: "『谁负责免密验证』只在决策里出现 AutoTopupPaymentVerifier，正文没有它的文件、接口、取消/失败的返回形状；§6 第 3 步的 AutoTopupService.startSignup 在正文别处没有定义（§5/§7 都没给方法清单），读者不知道它是 service 方法还是页面内部步骤；『退出登录清除缓存』没有清除调用点与责任文件。"
  - no: 4
    where: "§7 数据与存储（L136-L147）、§8 d-storage-keys/d-realname-sim"
    answer: "两个键：wallet_auto_topup_contract（contractNo/门限/面额/状态，免网展示）与 wallet_auto_topup_draft（门限/面额）；缓存不含 agreementNo、卡号与支付参数；卡号用 MaskUtil.maskAccount 生成展示值；账号隔离用『演示单账号 + 退出登录清除』近似，g-account-id 未解除；工程无受保护持久化封装，本需求不新增。"
    unclear: "『退出登录清除』没有落点（谁在何时调用）；没有说明缓存的存储介质与生命周期，无法判断 §9 的『进程重建后从免网缓存读回』是否成立；缓存与暂存的区分维度只写到账号，没有写卡，『本账号本卡有效』缺承载字段。"
  - no: 5
    where: "§9 失败与恢复（L320-L341）、§6 第 6 步、d-create-unknown-retry"
    answer: "取策略失败→不落签约页；验证取消/失败→留签约页、保留选择；create 失败/超时→不自动重试、不复用 agreementNo、允许用户重试且重走验证；写缓存失败→不影响签约，下次以云侧为准；管理页各步失败→保留原值/缓存并提示；进程重建→缓存或云侧；停用只读展示原因与重签。"
    unclear: "create 结果未知、重试撞上已建约时，§6 第 5 步只写『关闭回到入口行的已开启态』，与 J4/d-create 说的『据 existed 转管理页』对不上；进程重建『从免网缓存读回』没有说明缓存介质，无法判断是否成立。"
  - no: 6
    where: "§11 施工与上线（L359-L397）、§5 文件清单（L108-L110）"
    answer: "给了文件树与两级上线顺序（WalletMain、运营管理台），按页面/服务/仓储/Mock 可以描述分批，但设计本身没有给出批次边界与每批可运行的最小集。"
    unclear: "§11 第一句就是『尚未拆分』；文件树缺 §5 声明的 data/model/auto-topup 模型与 §8 的支付验证组件；第 2 个『交付单元 运营管理台』与 §2『不做什么』冲突；中间状态是否安全没有说明。"
  - no: 7
    where: "§11 文件与目录（L363-L386）、§5（L108-L110）"
    answer: "会改：Phone index.ets（三条 navDestination 名字分支）、WalletMain index.ets（导出 builder）、三个新页面、AutoTopupService、AutoTopupRepository、AutoTopupConstants、base/en_US 两份 string.json；用途按命名与 §5 可推：页面承载旅程、service 编排、repository 接云/Mock、constants 放开关与键、资源放文案。"
    unclear: "没有逐文件用途表；§5 的四个实体与 §6 的暂存模型、§8 的 AutoTopupPaymentVerifier 不在树里；详情页的余额卡与『充值记录入口』没有数据来源与目标页；入口页（CardPackPage/CardStackSection）如何 push 详情页没有。"
  - no: 8
    where: "§12 验收（L399-L412）、§13 待补问题（L414-L438）"
    answer: "验收分两组：签约 AC-1..AC-5 + BD-1..BD-3，管理 AC-6..AC-10 + BD-4..BD-5；覆盖入口可见性、按钮联动、验证取消、已有签约、开关、停用、改/关、脱敏。"
    unclear: "正文只给 AC/BD 编号与锚点，条目正文不在本节；没有原验收 AC-R1..AC-R9 到设计 AC 的对照。AC-1 把『未实名』换成『未登录』，与 RR AC-R1/AC-R8 的口径关系没说；AC-R2（云侧自动充值）没有端侧验收；g-acceptance-acr1/g-agreement-text 仍是阻塞。"
items:
  - scope_kind: view
    scope_ref: "view:logical"
    question: "四个实体与状态枚举是否足以支撑管理页的『当前门限与面额』展示？"
    answer: >-
      原承诺：逻辑视图把 AutoTopupStatus 定义为含 thresholdCents?/amountCents? 的状态，getAutoTopupStatus 也返回 threshold/amount，AC-6 要求管理页展示『当前门限与面额』。
      可达触发：任何已签约用户进入管理页，或改档位后重新进入核对新值（AC-6/AC-9）。
      实际后果：开发模型 AutoTopupStatus 只有 contractStatus/contractNo/records/consecutiveFailures/disabledReason，没有 thresholdCents/amountCents；AutoTopupService.getStatus 返回 Promise<AutoTopupStatus>，而 m-status-threshold/amount 却映射到 AutoTopupContract；getStatus 不返回 AutoTopupContract，页面拿不到云侧的当前门限/面额，只能退回缓存投影（可能过期），AC-6/AC-9 无法按云侧当前值验收。
      修法：把 thresholdCents/amountCents 加入 AutoTopupStatus 并让 getStatus 返回，或明确 getStatus 返回『状态 + 当前策略』的组合；同时把两条映射的目标字段改正。四个实体与 none/active/disabled、success/failed/pending 本身与 SR 第 3 节一致，五个操作也覆盖了 SR 四接口加会议新增的 update。另 AC-6 的『失败记录显示失败原因』还依赖 g-records-failure-reason（recentRecords 只有 time/amount/result），该缺口已由设计登记为阻塞，此处不重复判 blocker。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L522-L534"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L767-L789"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L870-L878"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1591"
    verification_refs:
      - "acceptance:auto-topup-manage/AC:AC-6"
      - "acceptance:auto-topup-manage/AC:AC-9"
      - "contract:auto-topup-status"
      - "view:logical/node:auto-topup-models"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: view
    scope_ref: "view:runtime"
    question: "两条运行链的事件/上报通道与进程恢复是否与工程现状相符？"
    answer: >-
      原承诺：SR 第 5 节要求『端侧事件只记录去标识账号、卡片类型、阶段和结果分类…上报失败不改变业务结果』，蓝图 §10 承诺『签约与管理关键步骤有定位记录，复用统一 Logger』，阶段记录落在 AutoTopupService。
      可达触发：签约、改档位、解约每次发生，以及进程重建后再次进入页面。
      实际后果：其一，蓝图 story_details 声称『本工程没有 Chart/VOC/BI 上报实现（05-SystemBase/CommFunc/src/main/ets/shared/ha/ 检索零命中）』，但同目录正是 WalletHAManager、WalletHAReportForChartCBuilder、WalletHAReportForVOCBuilder，并由 CommFunc 的 index.ets 导出；event-tracking 知识也写明『当前实现以 05-SystemBase/CommFunc/src/main/ets/shared/ha/ 为准』。设计把已有 Chart/VOC 上报能力当成缺口，用 Logger 替代，且没有按该知识给出事件 ID、内码、结果分类与描述，既违背当前事实，也不满足 SR 的上报语义。其二，App 根问题写『进程重建后从免网缓存读回签约号与档位』，但工程的存储事实是『跨页共享的内存状态用 AppStorage』，AppStorage 不跨进程存活；进程重建后缓存必然缺失，§9 的『从免网缓存读回』不可兑现，只能走『缓存缺失以云侧为准』，应把这条改成进程重建后直接查云侧。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/.backups/local/SR/design-聚合-v1.md#L140"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L352"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1447"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L329"
      - "doc/features/AR90006/blueprint/questioning/6e896cb172147063/candidate.yaml#L4026-L4058"
      - "05-SystemBase/CommFunc/src/main/ets/index.ets#L7-L16"
      - "05-SystemBase/CommFunc/src/main/ets/shared/ha/WalletHAManager.ets#L1-L33"
      - "doc/extensions/devops/knowledge/facts/event-tracking.md#L10-L11"
      - "doc/extensions/devops/knowledge/facts/engineering-capabilities.md#L21-L35"
    verification_refs:
      - "view:runtime/flow:flow-signup"
      - "view:runtime/flow:flow-manage"
      - "view:development/node:d-service"
    owner: "钱包客户端设计（WalletMain）+ WalletMain（钱包客户端开发）"
  - scope_kind: view
    scope_ref: "view:development"
    question: "施工写集、接口清单与清理落点是否完整支撑本单的端侧实现？"
    answer: >-
      原承诺：in_scope 明确含『端侧数据层（5 个接口的 Repository 与模型、演示 Mock）』与『免网缓存与签约暂存』；d-service 声明了五个模型文件，流程使用 AutoTopupService.startSignup 与本地 AutoTopupPaymentVerifier。
      可达触发：施工按参考 §E 的『声明文件（完整施工写集）』开工，以及用户从登录态退出、换卡/多卡进入签约页。
      实际后果：(1) 写集只列 10 个文件，五个模型文件不在其中，施工无法按写集创建其声明的模型；(2) startSignup 不在 AutoTopupService 的五个方法表，AutoTopupPaymentVerifier 没有文件、方法签名与取消/失败返回形状，AC-3 的『验证取消/通过』没有可测接缝；(3)『退出登录时清除』没有清除调用点：AccountService.logout 只清登录三态，MineTabPage 只调用 logout，蓝图又明确『端侧不用订阅机制』，写集也没有可改的 AccountService/MineTabPage；(4) 两个缓存键的值只有 contractNo/门限/面额/状态或门限/面额，没有 cardId/accountId，而流程按 accountId+cardId 读写，换卡或多卡时缓存与暂存互相覆盖，『本账号本卡有效』无法成立；(5) 开发视图 purpose 写『Phone 增加两条路由映射』、delta 写『新增 9 个文件』，与三页路由、五个模型文件的清单不符；(6) 详情页的余额卡与『充值记录入口』没有数据来源与目标页，写集也没有记录页或 CardRepository 改动。
      修法：把五个模型文件、支付验证组件、清除调用点与入口页改动纳入写集；给 verifier 定义方法/返回类型；给缓存/暂存加 cardId（或声明单卡演示边界）；改正两处计数。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1156-L1185"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L870-L878"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L121"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L270"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1439"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1445"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1615-L1619"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1629"
      - "04-BusinessBase/AccountManager/src/main/ets/domain/service/AccountService.ets#L57-L61"
      - "02-Feature/WalletMain/src/main/ets/presentation/pages/MineTabPage.ets#L97"
    verification_refs:
      - "view:development/node:d-service"
      - "view:development/node:d-storage"
      - "view:development/node:d-detail-page"
      - "acceptance:auto-topup-signup/AC:AC-3"
      - "acceptance:auto-topup-manage/AC:AC-8"
    owner: "WalletMain（钱包客户端开发）+ Phone（壳层开发）"
  - scope_kind: view
    scope_ref: "view:deployment"
    question: "外部参与方与上线顺序是否把本单的交付边界说清楚？"
    answer: >-
      部署节点把交通卡云、支付部件、运营管理台都标为外部，职责与失败影响也写了；但 rollout 第 2 行把『运营管理台』写成『交付单元』并 depends_on WalletMain，与本单 non_goals『运营管理台的开关与档位配置页面（属管理台）』及 RR v0.4『属管理台，不属钱包端，本需求不交付它的页面』冲突，应改为外部前提/联调依赖，而不是本单交付单元。第二，deploy-payment 的失败影响写『支付能力不可用时隐藏新签约入口（SR 第 5 节）』，但入口可见性只有『功能开关 × 签约态 × 可签约性』，没有支付能力可用性条件或检测来源；SR 第 5 节确实要求这条，应明确真实接入期由谁判定、演示态是否 not_applicable，否则上线后支付不可用时入口照常显示。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L391"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L462"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1648"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1660"
      - "doc/features/AR90006/RR/prd.md#L115"
      - "doc/features/AR90006/.backups/local/SR/design-聚合-v1.md#L141"
    verification_refs:
      - "view:deployment/node:deploy-ops"
      - "view:deployment/node:deploy-payment"
      - "view:development/node:d-phone-route"
    owner: "钱包客户端设计（WalletMain）+ 运营管理台（外部）"
  - scope_kind: view
    scope_ref: "view:scenarios"
    question: "六步旅程的起点在当前工程里是否可达？"
    answer: >-
      原承诺：旅程 J1『在交通卡详情页点「自动充值」入口行』，RR 也说用户在交通卡详情页看到入口，AC-1/AC-2/AC-4 都从该页开始。
      可达触发：用户从卡包或首页尝试进入交通卡详情。
      实际后果：Phone 的 navDestinationMap 只映射 CardPackPage/AddCardEntryPage；CardPackPage 只 push AddCardEntryPage；卡堆点击只去卡包；写集也没有 CardPackPage/CardStackSection 的修改。新建的 TransitCardDetailPage 只有路由目标，没有 push 调用点，用户无法到达旅程起点，AC-1/AC-2/AC-4 按产品路径不可执行（除非测试直接 push 路由）。
      修法：在卡包/卡堆/首页明确一个 push 入口并把该文件加入写集，或在演示态明确一个可直达的测试入口；同时把 J1 前置的『已登录』删掉或拆成『未登录→引导登录』与『已登录→签约』两条起点，否则与 AC-1 的未登录入口可见互相矛盾。
    disposition: blocker
    evidence_refs:
      - "01-Product/Phone/src/main/ets/pages/index.ets#L15-L21"
      - "02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets#L50-L52"
      - "02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets#L86-L88"
      - "02-Feature/WalletMain/src/main/ets/presentation/components/CardStackSection.ets#L93-L95"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1156-L1185"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1657"
      - "doc/features/AR90006/blueprint/questioning/6e896cb172147063/candidate.yaml#L2246-L2253"
    verification_refs:
      - "acceptance:auto-topup-signup/AC:AC-1"
      - "acceptance:auto-topup-signup/AC:AC-2"
      - "acceptance:auto-topup-signup/AC:AC-4"
      - "view:scenarios/node:scenario-signup-journey"
      - "view:development/node:d-phone-route"
    owner: "Phone（壳层开发）+ WalletMain（钱包客户端开发）"
  - scope_kind: relation
    scope_ref: "relation:rel-signup-journey"
    question: "旅程到逻辑的 realized-by 是否一致，J1 的前置条件是否与 AC-1 相容？"
    answer: >-
      关系方向正确（scenario → logical），旅程六步与 auto-topup-signup 的入口/签约/建约/已开启态一一对应。但 J1 的前置条件写『已登录』『交通卡已在卡包』，而 AC-1 与 d-realname-sim 让未登录用户也看到入口并被引导登录；前置条件与分支冲突。建议删掉 J1 的『已登录』，或拆成『未登录→引导登录』与『已登录→签约』两个起点。关系本身成立，无需改方向。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L81-L86"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1099"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L284"
      - "doc/features/AR90006/blueprint/questioning/6e896cb172147063/candidate.yaml#L2246-L2253"
    verification_refs:
      - "view:scenarios/node:scenario-signup-journey"
      - "view:logical/node:auto-topup-signup"
      - "acceptance:auto-topup-signup/AC:AC-1"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: relation
    scope_ref: "relation:rel-manage-journey"
    question: "管理旅程的停用/重签分支是否落到逻辑节点？"
    answer: >-
      关系正确（scenario-manage → auto-topup-manage），M1-M4 与逻辑节点 target_state 的『状态、当前策略、记录、update/cancel、停用重签』对应。但停用后的『重新签约』只在场景层写了，flow-manage 的 ordered_steps 没有重签步骤；建议在 flow-manage 或 d-manage-page 明确重签回到 flow-signup 的入口。关系本身成立。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L94-L97"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1593"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L130-L134"
    verification_refs:
      - "view:scenarios/node:scenario-manage"
      - "view:logical/node:auto-topup-manage"
      - "view:runtime/flow:flow-manage"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: relation
    scope_ref: "relation:rel-signup-runtime"
    question: "签约运行链是否真的落到 auto-topup-signup 的全部义务？"
    answer: >-
      关系方向正确（flow → logical，flow-orchestrates），flow-signup 的 policy→verify→create→publish 对应逻辑节点的签约能力。但 flow 的 external_contract_refs 只有 policy+create，入口『按签约态去管理页』所需的 getAutoTopupStatus 只在第 1 步的散文里出现，contracts/initial_load 只覆盖 policy（manage 流的 initial_load 才是 status）；建议把入口状态查询纳入 flow-signup 的 initial_load/contracts，或明确入口状态由 flow-manage 承担。另有 existed 分支未接线，见 flow:flow-signup 项。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L117-L124"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1592"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L908"
    verification_refs:
      - "view:runtime/flow:flow-signup"
      - "view:logical/node:auto-topup-signup"
      - "contract:auto-topup-status"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: relation
    scope_ref: "relation:rel-manage-runtime"
    question: "管理运行链是否覆盖改档位/解约的失败与缓存清理？"
    answer: >-
      关系成立（flow-manage → auto-topup-manage）。失败处理『取状态失败展示缓存；改档位失败保留原值；解约失败保持已开启态』与逻辑节点的管理动作对应。但『解约成功后清除缓存』的清除落点与『改档位成功后以云侧确认新值』的数据来源仍不完整：前者没有调用点，后者 AutoTopupStatus 缺 threshold/amount。建议随 view:logical 与 view:development 两项一起修。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L129-L134"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L522-L534"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1629"
    verification_refs:
      - "view:runtime/flow:flow-manage"
      - "view:logical/node:auto-topup-manage"
      - "acceptance:auto-topup-manage/AC:AC-7"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: relation
    scope_ref: "relation:rel-service-flow"
    question: "服务到流的 implements 关系是否完整，是否遗漏管理流？"
    answer: >-
      关系方向正确，AutoTopupService 是 flow-signup 的实现者；但服务同时实现 flow-manage（getStatus/updateContract/cancelContract），关系只声明了 flow-signup；且 flow 里用到的 startSignup 不在服务方法表。建议补 relation:rel-service-manage-flow 或说明单条关系覆盖两条流，并把 startSignup 纳入接口清单。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L121"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L870-L878"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1627"
    verification_refs:
      - "view:development/node:d-service"
      - "view:runtime/flow:flow-signup"
      - "view:runtime/flow:flow-manage"
    owner: "WalletMain（钱包客户端开发）"
  - scope_kind: relation
    scope_ref: "relation:rel-repo-contract"
    question: "仓储到契约的关系只覆盖 create，是否漏了其余四个接口？"
    answer: >-
      关系方向正确（d-repository implements contract:auto-topup-create），仓储声明了 5 个方法，但 relations 只有 create 一条；其余四个接口虽在契约、flow 与 d-repository 的 design_basis 中出现，关系层没有体现。建议按契约逐条补 relation（或说明一条关系代表整体仓储实现），否则按 relation 消费的检查会漏掉 4 个接口。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L885-L893"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1628"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1683"
    verification_refs:
      - "contract:auto-topup-policy"
      - "contract:auto-topup-update"
      - "contract:auto-topup-status"
      - "contract:auto-topup-cancel"
    owner: "WalletMain（钱包客户端开发）"
  - scope_kind: relation
    scope_ref: "relation:rel-signup-page"
    question: "签约页到流的 hosts-flow 是否与页面的实际入口/返回一致？"
    answer: >-
      关系成立（d-signup-page hosts flow-signup），签约页目标态覆盖门限/面额/协议/按钮联动与三种情形。但同一层没有 d-manage-page→flow-manage 的 hosts-flow，也没有详情页→flow-signup 的关系，关系集对两个页面的覆盖不对称。建议补管理页 hosts-flow 与详情页到签约流的入口关系（或在 d-manage-page 的 design_basis 说明）；关系本身成立。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1625-L1626"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1684"
    verification_refs:
      - "view:development/node:d-signup-page"
      - "view:development/node:d-manage-page"
      - "view:runtime/flow:flow-manage"
    owner: "WalletMain（钱包客户端开发）"
  - scope_kind: relation
    scope_ref: "relation:rel-deploy"
    question: "只有详情页声明 deployed-in，其余两个页面是否也落在 WalletMain？"
    answer: >-
      关系成立（d-detail-page deployed-in deploy-walletmain），但签约页、管理页与 service/repository 同样部署在 WalletMain，却只有详情页一条 deployed-in；关系层对部署落点的覆盖不完整。建议把 relation 扩到三个页面/服务，或说明 deploy-walletmain 覆盖全部 WalletMain 节点。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1646"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1624-L1629"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1685"
    verification_refs:
      - "view:deployment/node:deploy-walletmain"
      - "view:development/node:d-signup-page"
      - "view:development/node:d-manage-page"
    owner: "WalletMain（钱包客户端开发）"
  - scope_kind: relation
    scope_ref: "relation:rel-route"
    question: "路由关系是否同时证明了『页面可到达』？"
    answer: >-
      关系方向正确（d-phone-route deployed-in deploy-phone），Phone 的 navDestinationMap 已声明三条名字分支，但注册只是目的地；当前没有 push TransitCardDetailPage 的调用点（Phone 只有 CardPackPage/AddCardEntryPage，CardPackPage 只 push AddCardEntryPage，卡堆点击只去卡包），关系不能证明起点可达。建议补 d-phone-route 与入口页（CardPackPage/CardStackSection）的导航关系，并把入口页改动纳入写集；可达性缺口见 view:scenarios。
    disposition: answered_with_evidence
    evidence_refs:
      - "01-Product/Phone/src/main/ets/pages/index.ets#L15-L21"
      - "02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets#L50-L52"
      - "02-Feature/WalletMain/src/main/ets/presentation/components/CardStackSection.ets#L93-L95"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1645"
    verification_refs:
      - "view:deployment/node:deploy-phone"
      - "view:scenarios/node:scenario-signup-journey"
    owner: "Phone（壳层开发）"
  - scope_kind: flow
    scope_ref: "flow:flow-signup"
    question: "『验证通过后 create 返回既有 contractNo（existed）』这个分支在流程里是否被正确接线？"
    answer: >-
      原承诺：SR 第 4 节『同一张卡已有生效签约时 createAutoTopupContract 返回既有 contractNo，钱包据此转到管理页，不重复建立签约』；scenario J4 也写『已有生效签约时返回既有 contractNo 并转管理页』；d-create-unknown-retry 写重试撞上已建约时『端侧据 existed 进管理页』。
      可达触发：验证通过后 create 因已有签约返回 existed=true（重试竞争，或入口状态未及时对齐）。
      实际后果：flow-signup 的 ordered_steps 第 5 步只写『create 返回 contractNo：写入免网缓存并发布 publication-contract；签约页关闭回到入口行的已开启态』，没有 existed 分支，也没有『转管理页』；实现按流程会把已签约用户留在入口/签约页而不是管理页，与 AC-4 和 J4 不一致。另，入口按签约态去管理页需要 getAutoTopupStatus，但 flow-signup 的 external_contract_refs 只有 policy+create，入口的 status 查询没有合同与步骤归属。
      修法：在 step 5 增加 existed=true → 管理页分支，并把 status 查询纳入入口 initial_load/contracts。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/.backups/local/SR/design-聚合-v1.md#L129-L130"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L84"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L123"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L256"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L685"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1102"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L908"
    verification_refs:
      - "acceptance:auto-topup-signup/AC:AC-4"
      - "view:runtime/flow:flow-signup"
      - "contract:auto-topup-status"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: flow
    scope_ref: "flow:flow-manage"
    question: "『面额变化先免密验证再 update』这条链是否越过了会议裁决，且验证结果是否绑定到新面额？"
    answer: >-
      原承诺：会议 L21-L23 刘洋说面额上调按支付规矩要重新验证、下调待风控确认；王磊明确『那调高要不要重新验证，等刘洋这边的结论，先别写死』。会议 L45 只确认『只改门限不涉及额度，不用验证』。
      可达触发：任何已签约用户改面额（AC-9）。
      实际后果：d-amount-verify 把『上调要重新验证』当成已明确结论，并把『面额变化（上调或下调）一律先免密验证』写成本单口径；AC-9 又以 P1 断言『面额变化（上调或下调）需要重新免密验证』。这违反了会议『先别写死』的裁决，且只登记了下调的 g-amount-down，没有把上调的待决也登记。第二，验证接口形状只有『协议文案 + 协议号，返回授权结果』，没有新面额入参；updateAutoTopupContract 的入参也只有 contractNo/threshold/amount，验证结果与支付部件的单笔额度如何随新面额更新没有设计，验证成了只调用不消费的副作用。
      修法：把上调/下调都作为 open decision（或按会议恢复待决），AC-9 只断言已定部分；明确验证结果与 update/支付额度的衔接（若 update 不改支付额度，需说明由支付部件在验证时自行更新并给出依据），并给验证接口定义新面额入参与取消/失败返回。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/AR/story-src/meetings/交通卡澄清会记录-0903/23fdc64d/raw.md#L21-L23"
      - "doc/features/AR90006/AR/story-src/meetings/交通卡澄清会记录-0903/23fdc64d/raw.md#L45"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L242"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L270"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L876"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1129"
    verification_refs:
      - "acceptance:auto-topup-manage/AC:AC-9"
      - "contract:auto-topup-update"
      - "gap:g-amount-down"
      - "view:runtime/flow:flow-manage"
    owner: "钱包客户端设计（WalletMain）+ 支付/风控（待裁决）"
  - scope_kind: terminology
    scope_ref: "terminology:current_scope_items"
    question: "current_scope_items 引用的业务名词是否都有可核的术语事实，且术语归属与需求原文一致？"
    answer: >-
      四条术语事实（交通卡/自动充值/免密扣款/门限）的含义与 RR/SR 对齐：交通卡『展示与生命周期管理在 WalletMain』，门限『服务端记录的余额低于该值时才自动充值』，自动充值『触发与扣款在服务端』。但 (1) 免密扣款的 canonical_module 写成 WalletMain，而同一含义说『授权界面与扣款由支付部件承担，钱包不保存支付凭据』，归属与含义自相矛盾；应标为支付部件（外部），或明确 WalletMain 只承载签约交互。(2) current_scope_items 里的『未实名』没有术语事实，而它在 RR 里有两种互斥口径（AC-R1『看不到入口』vs 情形表『入口可见、引导实名』），设计又用『未登录』近似，术语层无法区分；建议补『未实名』并写明当前演示口径与待决 g-acceptance-acr1。(3) 面额/单日上限/停用也在范围内但没有术语事实；doc/glossary.yaml 里没有这四条，它们只是蓝图本地定义，若不打算更新 glossary，应标为 blueprint-local，避免被当作 SSOT。(4) current_scope_items 的 source_ref 用的是 .backups/local/RR/prd-聚合-v2.md，而本轮当前阅读稿是 RR/prd.md（除图片链接外内容相同）；建议统一到当前阅读稿，避免两处真源。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L474-L477"
      - "doc/features/AR90006/RR/prd.md#L52"
      - "doc/features/AR90006/RR/prd.md#L80"
      - "doc/features/AR90006/RR/prd.md#L87"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L284"
      - "doc/glossary.yaml"
    verification_refs:
      - "view:logical/node:auto-topup-signup"
      - "view:scenarios/node:scenario-signup-journey"
      - "gap:g-acceptance-acr1"
    owner: "钱包客户端设计（WalletMain）"
findings:
  - "原验收条目到设计验收的归属没有登记：requirement_traceability 的 req-acceptance 只指向 scenario 节点，没有 AC-R1..AC-R9 → AC-1..AC-10 的对照（review F 节 L1264-L1265）。后果：无法核 AC-R2（余额低于门限自动充值，属云侧）由谁验证、AC-R8（实名后续办）是否只由 AC-1 的登录近似代理，以及 AC-R1 与情形表的冲突关闭后哪条 AC 承接。另 g-agreement-text 要求『协议文案写明单日最多充 200 元』，但 AC-1..AC-10 没有一条断言协议文案内容；若由云侧 agreementText 保证，应标明验证责任方，否则端侧无法验收。建议补一张原验收→设计 AC/BD→验证通道的对照表，并标出云侧/外部验证项。"
  - "12 条决策没有『选了什么』与『被否方案』：正文每张决策表的选中项是『—』，被否方案统一『未记录；不推测被否选择』（review L155-L318）。理由字段能说明为什么选，但读者无法核对是否漏掉更简单的替代；建议在每条 decision 的 rationale 或独立字段补选中项与被否方案（至少对 d-carry-walletmain、d-no-card-detail、d-update-contract、d-amount-verify、d-create-unknown-retry 五条）。"
  - "交付文件计数与写集不一致：开发视图 purpose 写『Phone 增加两条路由映射』，delta 写『新增 9 个文件』，而正文与参考列出三页路由、五个模型文件、两个 string.json 与两处 index 改动（review L1615-L1619、L1156-L1185）。后果：读者会低估写集、漏掉模型；建议改正两处计数并以 §E 写集为准。"