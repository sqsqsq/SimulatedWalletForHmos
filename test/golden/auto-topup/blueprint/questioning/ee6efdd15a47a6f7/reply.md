isolated: true
provider: "subagent:isolated-reviewer"
candidate_sha256: "sha256:ee6efdd15a47a6f7c06a10450c244ec1e92e35c4d3ee4aedab527efd200de076"
reviewed_round: 4
items:
  - scope_kind: view
    scope_ref: "view:development"
    question: "上一轮唯一 blocker（按卡 Record 未落盘）是否闭合，相关 findings 是否处置、有无新引入？"
    answer: >-
      已闭合：d-storage target 已改为 wallet_auto_topup_contract（Record<cardId, {contractNo, 门限, 面额, 状态}>）与 wallet_auto_topup_draft（Record<cardId, {门限, 面额}>）（review L1877；candidate L2199-L2201）；detail-storage-policy 两段也改为 Record<cardId, {contractNo, thresholdCents, amountCents, contractStatus}> / Record<cardId, {thresholdCents, amountCents}>，并写明『按卡一个条目，多卡互不覆盖』『A 卡的选择不会回填到 B 卡』（candidate L4532、L4534）；candidate 全文已出现 Record<；clearSession 仍清两个键。上一轮『单键单值、多卡互相覆盖』的 blocker 已闭合，没有新引入的 blocker。
      本轮相关 findings 的处置：QA-security 已改为 Chart/VOC 字段白名单 + 必要时 Logger（review L1615），上一轮的 QA findings 闭合；d-detail-page target 已点名 AutoTopupPaymentVerifier.isAvailable() 为 false 时隐藏入口行（review L1870；candidate L1603），上一轮的部署 findings 闭合；d-payment-sim / d-realname-sim / d-switch-source / d-resources 已补 conclusion 与 alternatives（review L296-L298、L310-L312、L324-L326、L338-L340），这四个决策闭合。
      仍有非阻断残留：(1) detail-special-signup 仍写『见 gap g-account-realname 与 g-acceptance-acr1』（candidate L4601），而 g-acceptance-acr1 已不在缺口表，正文路径变体已改为 d-acr1 定案（review L88/L2020）；作者声称已改但 candidate 该行未改。(2) data_domains.isolation 仍写『演示单账号 + 退出登录清除』（candidate L4470-L4471），没有写『按卡区分』；story 已写『演示单账号 + 按卡区分 + 退出登录清除』（candidate L4538），data_domains.security 只写 value 字段（L4473）本身仍成立。(3) SectionCard 仍被报『同标识内容不一致』（review L1292）。(4) d-acr1 / d-entry-visibility / d-agreement-text / d-term-modules 仍无 alternatives（review L342-L388）；本轮要求的四个已补，d-acr1 至少可记录『维持 AC-R1』这一被否方案。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1877"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1870"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1615"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L296-L298"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L310-L312"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L324-L326"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L338-L340"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1292"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L342-L388"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L88"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L2020"
      - "doc/features/AR90006/blueprint/questioning/ee6efdd15a47a6f7/candidate.yaml#L2199-L2201"
      - "doc/features/AR90006/blueprint/questioning/ee6efdd15a47a6f7/candidate.yaml#L4532-L4534"
      - "doc/features/AR90006/blueprint/questioning/ee6efdd15a47a6f7/candidate.yaml#L4538"
      - "doc/features/AR90006/blueprint/questioning/ee6efdd15a47a6f7/candidate.yaml#L4601"
      - "doc/features/AR90006/blueprint/questioning/ee6efdd15a47a6f7/candidate.yaml#L4470-L4471"
    verification_refs:
      - "view:development/node:d-storage"
      - "view:development/node:d-payment-verifier"
      - "acceptance:auto-topup-signup/AC:AC-11"
      - "acceptance:auto-topup-manage/AC:AC-10"
    owner: "WalletMain（钱包客户端开发）"
  - scope_kind: view
    scope_ref: "view:deployment"
    question: "上一轮 deployment finding（d-detail-page target 未点名 isAvailable 调用）是否闭合？"
    answer: >-
      已闭合：d-detail-page target 已写『开关关闭且未签约或 AutoTopupPaymentVerifier.isAvailable() 为 false 时隐藏入口行』（review L1870；candidate L1603）；isAvailable(): boolean 在 verifier 接口（review L1022），AC-5 第 4 步仍可注入 false（review L1253）。来源与调用点已连起来，未引入新问题。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1870"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1022"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1253"
      - "doc/features/AR90006/blueprint/questioning/ee6efdd15a47a6f7/candidate.yaml#L1603"
    verification_refs:
      - "acceptance:auto-topup-signup/AC:AC-5"
      - "view:deployment/node:deploy-payment"
      - "gap:g-payment-capability"
    owner: "钱包客户端设计（WalletMain）+ 支付部件（外部）"
reused_scopes:
  - "view:logical"
  - "view:runtime"
  - "view:scenarios"
  - "flow:flow-signup"
  - "flow:flow-manage"
  - "relation:rel-service-flow"
  - "relation:rel-repo-contract"
  - "relation:rel-route"
  - "relation:rel-signup-journey"
  - "relation:rel-deploy"
  - "relation:rel-manage-journey"
  - "relation:rel-signup-runtime"
  - "relation:rel-manage-runtime"
  - "relation:rel-signup-page"
  - "terminology:current_scope_items"
findings:
  - "detail-special-signup 的悬挂 g-acceptance-acr1 未按声称改掉：candidate L4601 仍写『见 gap g-account-realname 与 g-acceptance-acr1』，而该 gap 已不在缺口表；正文路径变体已改（review L88/L2020）。建议删除该引用或改为『AC-R1 由 d-acr1 定案』；非阻断。"
  - "data_domains.isolation 未同步按卡：candidate L4470-L4471 仍写『演示单账号 + 退出登录清除』，没有『按卡区分』；story 已写『演示单账号 + 按卡区分 + 退出登录清除』（candidate L4538）。建议同步，避免 data_domain 摘要与 d-storage/story 不一致；非阻断。"
  - "SectionCard 同标识内容不一致仍在：d-detail-page 与 d-signup-page 都声明 SectionCard（class/file 相同、role 不同），review 的『结构化内容无效或冲突』保留这一条（review L1292）。建议把 role 差异写进不同组件引用或注明复用同一组件；非阻断。"
  - "决策 alternatives 仍缺四条：d-acr1 / d-entry-visibility / d-agreement-text / d-term-modules 仍是『未记录；不推测被否选择』（review L342-L388）；本轮要求的 d-payment-sim / d-realname-sim / d-switch-source / d-resources 已补（review L286-L340）。d-acr1 至少可记录『维持已归档 AC-R1』这一被否方案；非阻断。"