isolated: true
provider: "subagent:isolated-reviewer"
candidate_sha256: "sha256:bd6c96357b7ce2f8895340dbc2b72db2304ae73f1c8268a86f4e7b2967d760e4"
reviewed_round: 2
items:
  - scope_kind: view
    scope_ref: "view:logical"
    question: "AutoTopupStatus 缺 thresholdCents/amountCents、getStatus 拿不到当前策略的问题是否闭环？"
    answer: >-
      已闭合：AutoTopupStatus 模型新增 thresholdCents/amountCents（可空，review L601-L613）；m-status-threshold / m-status-amount 改指向 AutoTopupStatus.thresholdCents / amountCents（review L899-L900）；AutoTopupService.getStatus 的返回类型现在能承载当前策略，AC-6 的『当前门限与面额』与 AC-9 的『管理页按云侧状态展示新值』都有来源（review L1260、L1263）。AC-9 已只断言门限，面额部分改为待定，与 d-amount-verify 的 open_decision 一致。AC-6 的失败原因仍依赖已登记的 g-records-failure-reason，不重复判 blocker。
      残留：AC-11（协议文案含『单日最多充 200 元』）实际是签约页行为，却被挂在 auto-topup-manage 的验收（review L1252、L1264），签约页验收列表（review L485）没有 AC-11；这是验收归属/引用问题，见 view:development。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L601-L613"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L899-L900"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1260-L1264"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L485"
    verification_refs:
      - "acceptance:auto-topup-manage/AC:AC-6"
      - "acceptance:auto-topup-manage/AC:AC-9"
      - "contract:auto-topup-status"
      - "view:logical/node:auto-topup-models"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: view
    scope_ref: "view:runtime"
    question: "HA 上报是否已按仓内 CommFunc 落地，进程重建是否改为云侧？"
    answer: >-
      已闭合：detail-events 改为 WalletHAManager Chart/VOC（六个统计点、结果分类、描述白名单，登记文件 AutoTopupChartCodes；candidate L4466-L4483），不再声称 shared/ha 零命中；进程重建改为『AppStorage 不跨进程、按 getAutoTopupStatus 重新取数』（review L399；candidate L1351-L1352），与工程『跨页共享的内存状态用 AppStorage』一致。
      仍有两处非阻断残留：其一，§10 与 QA-observability/QA-security 仍写『复用统一 Logger』（review L422、L1599-L1601），detail-events 已走 Chart/VOC，质量属性未同步；其二，事件表『取策略』的可签约/不可签约两个结果共用内码 0701010000/STEP_SUCCESS（candidate L4476），内码不能区分两个结果，按 event-tracking §5/§7 应扩展内码或明确以描述区分。这两条放在 findings。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L422"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L399"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1599-L1601"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L1351-L1352"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4466-L4483"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4476"
      - "05-SystemBase/CommFunc/src/main/ets/index.ets#L7-L16"
      - "doc/extensions/devops/knowledge/facts/event-tracking.md#L10-L11"
      - "doc/extensions/devops/knowledge/facts/event-tracking.md#L60-L98"
    verification_refs:
      - "view:runtime/flow:flow-signup"
      - "view:runtime/flow:flow-manage"
      - "view:development/node:d-service"
    owner: "钱包客户端设计（WalletMain）+ WalletMain（钱包客户端开发）"
  - scope_kind: view
    scope_ref: "view:development"
    question: "写集、接口、清除落点与卡维度是否完整？"
    answer: >-
      仍有问题/新引入：原承诺：§E 是『声明文件（完整施工写集）』；AutoTopupPaymentVerifier 返回 AutoTopupVerifyResult；AC-11 要求签约页协议文案含『单日最多充 200 元』；AutoTopupChartCodes 是六个统计点的登记文件。
      可达触发：施工按写集创建 verifier 与结果类型；签约页执行 AC-11；事件上报使用 AutoTopupChartCodes。
      实际后果：(1) AutoTopupVerifyResult.ets 在模型与 data_models 中声明、verifier 返回它（review L650-L658、L1005），但不在 §E 写集与文件树，也不在『新增 13 个文件』内（review L1289-L1341、L1850）；施工按写集无法创建该类型，verifier 不能编译。(2) AC-11 定义在 auto-topup-manage（review L1252、L1264），而 d-agreement-text 的 verification_refs 指向 acceptance:auto-topup-signup/AC:AC-11（candidate L4202），签约页验收列表（review L485）没有 AC-11；验收归属与引用都不成立。(3) AutoTopupChartCodes 的字段只有 FLOW + 6 个 STEP（review L664-L677），而 detail-events 每个统计点写『内码（候选，待登记：AutoTopupChartCodes）』（candidate L4474-L4481）；登记文件没有内码常量，施工无值可填。
      已闭合的部分：5 个模型（不含 VerifyResult）、verifier、chart codes、MineTabPage、CardPackPage、cardId 均进入写集；13 个新增 + 4 个修改与写集一致（但写集本身漏了 VerifyResult）；登出清除点 MineTabPage→clearSession 已声明；交易记录入口已从详情页去掉并说明记录在管理页。
      修法：把 AutoTopupVerifyResult.ets 加入 d-payment-verifier 的 contracts.files / §E 与计数；把 AC-11 移到 auto-topup-signup 或修正 decision 引用并让签约页验收包含它；把六个统计点的内码常量加入 AutoTopupChartCodes。卡维度/余额来源/AC-10 重复/组件声明见 findings。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L650-L658"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1005"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1289-L1341"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1850"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1252"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1264"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L485"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L664-L677"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1276-L1279"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1236"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1265"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4202"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4474-L4481"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L2140"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L1604"
    verification_refs:
      - "view:development/node:d-service"
      - "view:development/node:d-payment-verifier"
      - "view:development/node:d-chart-codes"
      - "acceptance:auto-topup-manage/AC:AC-11"
      - "acceptance:auto-topup-manage/AC:AC-10"
    owner: "WalletMain（钱包客户端开发）"
  - scope_kind: view
    scope_ref: "view:deployment"
    question: "rollout 边界与『支付能力不可用隐藏入口』是否闭环？"
    answer: >-
      仍有问题/新引入：rollout 第 2 行已改为『外部前提：交通卡云接口与运营管理台配置』并写明『本单不交付管理台页面』（review L472），与 non_goals 一致；AC-5 已加入『支付部件能力不可用时同样隐藏新签约入口』（review L1235）。
      原承诺：SR 第 5 节要求支付能力不可用时隐藏新签约入口；AC-5 第 4 步要求『置支付能力不可用，核对新签约入口隐藏』。
      可达触发：AC-5 的支付不可用用例；真实接入期支付部件不可用。
      实际后果：设计没有支付能力可用性的来源——AutoTopupConstants 只有 AUTO_TOPUP_SIGNUP_ENTRY_ENABLED（review L689-L691），AutoTopupPaymentVerifier 只有 verify()（review L1005），detail-special-signup 写『支付能力可用性（不可用→隐藏）』（candidate L4493-L4495）但没有可设置/可注入的标志或方法；AC-5 第 4 步无法执行，入口在支付不可用时不会隐藏。
      修法：定义支付可用性来源（常量/verifier 的 availability 方法/配置注入）并在入口可见性使用；或在演示态把该步标 not_applicable、在真实接入期验证并登记到 g-payment-capability。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L472"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1235"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L689-L691"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1005"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1908"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4493-L4495"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4457"
    verification_refs:
      - "acceptance:auto-topup-signup/AC:AC-5"
      - "view:deployment/node:deploy-payment"
      - "gap:g-payment-capability"
    owner: "钱包客户端设计（WalletMain）+ 支付部件（外部）"
  - scope_kind: view
    scope_ref: "view:scenarios"
    question: "J1 起点与前置是否已可达、与 AC-1 相容？"
    answer: >-
      已闭合：J1 前置改为『交通卡已在卡包（未登录时先走引导登录）』（review L1996），不再要求已登录；d-entry-call-site 在 CardPackPage 卡列表项增加进入详情页的 push，CardPackPage 已进入写集（review L255-L266、L1323）；J1 系统行为包含开关/支付不可用/不可签的隐藏或引导（review L1996）。链路 CardPackPage→TransitCardDetailPage 可达。
      仍有两处非阻断残留：路径变体仍写『真实实名口径待产品确认（gap g-acceptance-acr1）』（review L2005、L88），而 d-acr1 已按人工答复 Q1 定案（candidate L4157-L4172），且 g-acceptance-acr1 已不在缺口表（review L508-L517）；M2 仍写『修改门限与面额并保存；改面额先免密验证再 update』（review L2017），与 flow-manage 的『面额入口不实现』冲突，见 flow:flow-manage 与 findings。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L81"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L88"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1996"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L2005"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L2017"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L255-L266"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1323"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L508-L517"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4157-L4172"
    verification_refs:
      - "view:scenarios/node:scenario-signup-journey"
      - "acceptance:auto-topup-signup/AC:AC-1"
      - "decision:d-entry-call-site"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: flow
    scope_ref: "flow:flow-signup"
    question: "existed 分支与入口状态查询是否已接线？"
    answer: >-
      已闭合：external_contract_refs 加入 contract:auto-topup-status（review L1037），initial_load 进入详情页先 getAutoTopupStatus 判签约态、再在签约页 getAutoTopupPolicy（review L1046）；ordered_steps 第 5/6 步拆为 existed=false 回已开启态、existed=true 转管理页（review L123-L124、L1191-L1192），与 J4、AC-4、d-create-unknown-retry 一致。
      残留：initial_load 的 data_scope 仍写『policy + 端侧暂存的门限与面额』（review L1046），未含 status；建议补 status，非阻断。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1037"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1046"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L123-L124"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1191-L1192"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1234"
    verification_refs:
      - "view:runtime/flow:flow-signup"
      - "acceptance:auto-topup-signup/AC:AC-4"
      - "contract:auto-topup-status"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: flow
    scope_ref: "flow:flow-manage"
    question: "面额验证是否已恢复『先别写死』，面额入口是否在 gap 解锁前不实现？"
    answer: >-
      仍有问题：核心已闭合——d-amount-verify 改为 open_decision（candidate L4028-L4050），AC-9 只断言门限（review L1263），gap g-amount-verify 写明验证入参、额度更新责任、取消/失败返回（review L513），ordered_steps 第 4 步写『解锁前管理页不提供面额修改入口或置为不可用』（review L134、L1208）。
      原承诺：同一 gap 与 step 4 要求面额修改入口在解锁前不实现；会议王磊『先别写死』。
      可达触发：施工按 manage page target 建页面；用户按 scenario M2 进入管理页改面额。
      实际后果：scenario M2 仍写『修改门限与面额并保存；只改门限直接 update；改面额先免密验证再 update』（review L2017、L95）；d-manage-page target 仍写『修改门限与面额入口』（review L1857）；flow description 仍写『面额变化先免密验证』（review L129）。三处仍把未决行为写成已实现，施工可能建出面额入口与未定义的验证链，违反 gap 的『不实现』。
      修法：把 M2、d-manage-page target、flow description 统一改为『本期只改门限；面额入口待 g-amount-verify 解锁后提供』；flow step 4 保留。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L129"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L134"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L245"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L513"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1263"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1857"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L2017"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L95"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4028-L4050"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L1503"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L1700"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L2520"
    verification_refs:
      - "acceptance:auto-topup-manage/AC:AC-9"
      - "gap:g-amount-verify"
      - "view:runtime/flow:flow-manage"
      - "view:development/node:d-manage-page"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: relation
    scope_ref: "relation:rel-service-flow"
    question: "服务到流的覆盖是否已补全（含 manage flow / verifier / codes）？"
    answer: >-
      已闭合：新增 rel-service-manage-flow（d-service→flow-manage）、rel-verifier-flow（d-payment-verifier→flow-signup）、rel-codes-service（d-chart-codes→d-service）、rel-manage-page-flow（d-manage-page→flow-manage）（review L1935-L1943）；方向与端点一致，服务/验证器/埋点登记/管理页都有对应关系。startSignup 与 clearSession 已加入服务接口（review L984-L994），上一轮的『只声明 signup、缺 startSignup』已补全。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1935-L1943"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L984-L994"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L2666-L2771"
    verification_refs:
      - "view:development/node:d-service"
      - "view:runtime/flow:flow-signup"
      - "view:runtime/flow:flow-manage"
    owner: "WalletMain（钱包客户端开发）"
  - scope_kind: relation
    scope_ref: "relation:rel-repo-contract"
    question: "仓储到契约是否已覆盖五个接口？"
    answer: >-
      已闭合：新增 rel-repo-policy、rel-repo-status、rel-repo-update、rel-repo-cancel（review L1938-L1941），加上原 rel-repo-contract（create，review L1931）覆盖五个契约；方向均为 d-repository→contract，与仓储 5 个方法一致（candidate L2079-L2127）。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1931"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1938-L1941"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L2079-L2127"
    verification_refs:
      - "contract:auto-topup-policy"
      - "contract:auto-topup-create"
      - "contract:auto-topup-status"
      - "contract:auto-topup-update"
      - "contract:auto-topup-cancel"
    owner: "WalletMain（钱包客户端开发）"
  - scope_kind: relation
    scope_ref: "relation:rel-route"
    question: "路由关系是否已证明页面可到达？"
    answer: >-
      已闭合：新增 rel-detail-entry（d-detail-page→flow-signup，entry-to-flow，review L1937），d-entry-call-site 在 CardPackPage 卡列表项增加 push，CardPackPage 进入写集（review L255-L266、L1323）；rel-route 仍为 d-phone-route→deploy-phone（review L1934），与新增入口关系共同覆盖『注册 + 调用点』。上一轮的『只有目的地没有 push』已补。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1937"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1934"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L255-L266"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1323"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L2693-L2706"
    verification_refs:
      - "view:deployment/node:deploy-phone"
      - "view:scenarios/node:scenario-signup-journey"
      - "relation:rel-detail-entry"
    owner: "Phone（壳层开发）"
  - scope_kind: relation
    scope_ref: "relation:rel-signup-journey"
    question: "旅程→逻辑关系与 J1 前置是否已一致？"
    answer: >-
      已闭合：J1 前置改为『交通卡已在卡包（未登录时先走引导登录）』（review L1996），不再与 AC-1 的未登录入口可见冲突；relation 方向与端点不变（review L1926）。残留：路径变体仍引用已移除的 g-acceptance-acr1（review L2005），属 view:scenarios 的文本残留，见该条与 findings；关系本身成立。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1926"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1996"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L2005"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L2451-L2452"
    verification_refs:
      - "view:scenarios/node:scenario-signup-journey"
      - "view:logical/node:auto-topup-signup"
      - "acceptance:auto-topup-signup/AC:AC-1"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: relation
    scope_ref: "relation:rel-deploy"
    question: "部署落点是否覆盖三个页面？"
    answer: >-
      已闭合：新增 rel-deploy-signup（d-signup-page→deploy-walletmain）与 rel-deploy-manage（d-manage-page→deploy-walletmain）（review L1944-L1945），加上原 rel-deploy（d-detail-page，review L1933）覆盖三个页面；方向 deployed-in，与 deploy-walletmain 的 target 一致。CardPackPage 的修改也在 d-detail-page 的 files（review L1323），部署落点完整。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1933"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1944-L1945"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1323"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L2785-L2809"
    verification_refs:
      - "view:deployment/node:deploy-walletmain"
      - "view:development/node:d-signup-page"
      - "view:development/node:d-manage-page"
    owner: "WalletMain（钱包客户端开发）"
  - scope_kind: terminology
    scope_ref: "terminology:current_scope_items"
    question: "四个术语的业务含义/模块归属是否与人工答复 Q4 一致、无冒称人签？"
    answer: >-
      已闭合（按答复）：d-term-modules 明确『四个业务术语的业务含义由需求方 2026-12-04 确认；模块归属不是需求方的业务裁决，按现有工程结构定为 WalletMain，待 glossary 刷新时登记 gap g-term-modules』（candidate L4203-L4218）；正文术语表的『确认依据』仍引 catalog（review L553-L556），没有把模块归属写成需求方确认；人工答复 v2 Q4 原话也是『归属 WalletMain 是工程模块归属，不由我定，请研发按现有工程结构决定，我不代签这一句』。上一轮的『冒称人签』已闭合。
      残留：未实名仍不是术语事实，且场景/特殊签约仍引用已移除的 g-acceptance-acr1（review L2005、candidate L4511）；g-term-modules 的 verification_refs 用 term:交通卡 等地址，review 的稳定地址表没有 term: 项（review L1740-L1774）。建议补『未实名』或明确不在术语表，把引用改为 g-account-realname，并把 term: 地址改成 discovery facts 的 JSON Pointer；非阻断。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L553-L556"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L516"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L2005"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1740-L1774"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4203-L4218"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4334-L4351"
      - "doc/features/AR90006/blueprint/questioning/bd6c96357b7ce2f8/candidate.yaml#L4511"
      - "doc/features/AR90006/AR/story-src/answers/人工答复-v2.md"
    verification_refs:
      - "gap:g-term-modules"
      - "view:scenarios/node:scenario-signup-journey"
      - "gap:g-account-realname"
    owner: "研发（术语台账维护）"
reused_scopes:
  - "relation:rel-manage-journey"
  - "relation:rel-signup-runtime"
  - "relation:rel-manage-runtime"
  - "relation:rel-signup-page"
findings:
  - "QA 摘要未同步 HA：正文 §10 与 QA-observability/QA-security 仍写『复用统一 Logger』（review L422、L1599-L1601），detail-events 已走 WalletHAManager Chart/VOC（candidate L4466-L4483）；AC-10 第 2 步仍只核 Logger（review L1236/L1265）。后果：质量属性与事件实现、验收断言不一致；建议把 QA/AC-10 的日志断言改为『Chart/VOC 字段白名单 + 必要时 Logger』。"
  - "事件内码不能区分取策略的两个结果：detail-events『取策略』可签约/不可签约共用 0701010000/STEP_SUCCESS（candidate L4476）；event-tracking §5/§7 要求内码定位具体结果。建议扩展内码或明确只以描述区分，并把内码常量补进 AutoTopupChartCodes。"
  - "g-acceptance-acr1 悬空且与决定矛盾：场景路径变体（review L2005）与 detail-special-signup（candidate L4511）仍写『真实实名口径待产品确认（gap g-acceptance-acr1）』，但 d-acr1 已按人工答复 Q1 定案（candidate L4157-L4172），g-acceptance-acr1 已不在 gap 表（review L508-L517）。建议删除该 gap 引用，改为『AC-R1 按 d-acr1；真实实名待 g-account-realname』。"
  - "卡维度仍是单键：缓存键 wallet_auto_topup_contract 的值含 cardId（candidate L2140、L4433-L4435），但只有一个键，多卡会互相覆盖，『按卡隔离』不成立。若演示单卡，应写明单卡边界；否则改为按卡键或 map。"
  - "详情页余额来源未声明：d-detail-page target『余额取自当前卡数据』（candidate L1604），但写集没有卡余额数据模型/仓储，CardPackPage 只有卡种/卡展示数据。建议明确演示静态值或补数据接缝。"
  - "AC-10 重复与组件声明歧义：AC-10 在 auto-topup-signup 与 auto-topup-manage 两处重复定义（review L1236/L1265，candidate YAML 锚点），验收归属/引用会歧义；SectionCard/ActionListItem 的 components 用 source，review 报 file/name 缺失（review L1276-L1279）。建议 AC-10 只挂 manage（或拆成日志/记录两条），组件补 file/name。"
  - "上一轮 finding 的 AC 对照（已闭合/转 Story）：d-acr1 定 AC-R1 按情形表、BD-2 承接实名分支（candidate L4157-L4172、review L1243）；蓝图层对 AC-R1/R8 已够；完整 AC-R1..R9 → 设计 AC 对照按作者计划在 Story 写，不在本轮蓝图。AC-11 的归属/引用仍见 view:development blocker。"
  - "决策的 conclusion/alternatives 只补了一部分：17 条决策中 d-carry/d-no-card/d-update/d-amount/d-entry-call-site/d-create 有选中项与被否方案；d-pages-route/d-repository-mock/d-storage-keys/d-payment-sim/d-realname-sim/d-resources/d-acr1/d-entry-visibility/d-agreement-text/d-term-modules 仍『选了什么 —/被否方案未记录』（review L155-L388）。上一轮 finding 只部分闭合；建议至少补齐 d-pages-route/d-repository-mock/d-storage-keys/d-acr1。"