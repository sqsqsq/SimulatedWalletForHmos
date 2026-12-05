isolated: true
provider: "subagent:isolated-reviewer"
candidate_sha256: "sha256:2073735579b1cdf1e2ef210cc857b811a2d84bd9b37b505ca0875bcee7748264"
reviewed_round: 5
items:
  - scope_kind: view
    scope_ref: "view:logical"
    question: "扣款责任、实名引导时机与逻辑视图是否已同步，是否有新引入的不一致？"
    answer: >-
      实名引导时机的逻辑视图已改：auto-topup-signup 的 target 现在写『未实名时显示需实名提示但档位仍可选；点开启时若无实名则先引导实名，回来保留选择』（review L1936），与 AC-1（review L1281）、BD-2（review L1293）、flow-signup 第 3 步（review L125）一致；逻辑实体与状态枚举未变，没有新引入的逻辑冲突。
      扣款责任在逻辑侧也需看全局 scope：review_summary 的 non_goals 仍写『门限判定、订单创建、扣款与停用（交通卡云）』（review L58，参考 L573），与 SR 第 1 节『交通卡云＝门限判定、订单创建、失败停用；支付部件＝免密协议和扣款』及本单已改的 summary（review L23）冲突；这是全局职责表述，放在 view:deployment 项下判 blocker，逻辑实体本身不动。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1936"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1281"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1293"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L125"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L58"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L573"
    verification_refs:
      - "view:logical/node:auto-topup-signup"
      - "acceptance:auto-topup-signup/AC:AC-1"
      - "acceptance:auto-topup-signup/BD:BD-2"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: view
    scope_ref: "view:runtime"
    question: "运行时视图的状态与失败恢复是否与『超时＝结果未确认』修订一致，有无新引入？"
    answer: >-
      运行时视图的失败恢复已按结果未确认修订：flow-manage 的 failure_recovery 写『改门限明确失败：保留原值并提示；改门限或解约超时/无响应：结果未确认，不宣称云侧未变，重新进入管理页以 getAutoTopupStatus 为准（幂等由云侧定义，见 gap g-update-sr-sync）』（review L406/L1208），重试写『明确失败由用户重新提交；结果未确认不自动重试，先重新进入页面查询云侧状态再决定』（review L408/L1209）。
      残留（非阻断）：rt-session 的 target 仍写管理页 loading → active|disabled → updating|cancelling → 回到 active（review L1953），没有单列『结果未确认』状态；flow-manage 的 state_owner 有 error，可由页面用 error/提示 + 重新查询承接。建议在 rt-session 补一个 resultUnconfirmed（或 error→重新查询）状态，避免读者以为超时也回 active；不影响失败恢复的语义。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L406"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1208"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L408"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1209"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1953"
    verification_refs:
      - "view:runtime/flow:flow-manage"
      - "view:runtime/node:rt-session"
      - "gap:g-update-sr-sync"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: view
    scope_ref: "view:scenarios"
    question: "实名/登录引导时机在场景视图中是否已从『点入口即引导』改为『选完档位、点开启时引导』？"
    answer: >-
      原承诺：用户进入签约页可先选门限/面额并看到需实名提示，点『同意并开启』时才引导登录/实名，回来保留选择（AC-1 L1281、BD-2 L1293、flow-signup L125、logical L1936 已改）。
      可达触发：未登录/未实名用户从详情页进入签约页。
      实际后果：review 的路径变体仍写『入口可见，点进去先引导登录（演示态以未登录近似未实名），完成后回到签约页、此前选择保留』（review L88、L2118），d-realname-sim 的选了什么/理由也仍写『入口可见、点进去先引导登录，登录回来保留选择』（review L306-L307）。这两处仍是旧时序：在进入签约页前就引导，用户还没有选择，『此前选择保留』再次失去对象，正是 Story review 判 fail 的问题。
      修法：把路径变体与 d-realname-sim 改为『入口可见，进入签约页可先选档位并看到需实名提示；点「同意并开启」时先引导登录/实名，回来保留选择』；场景与决策同 AC-1/BD-2 对齐。这是必须修，阻断点不是逻辑/流程本身，而是场景与决策仍描述旧行为。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L88"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L2118"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L306-L307"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1281"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1293"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L125"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1936"
    verification_refs:
      - "view:scenarios/node:scenario-signup-journey"
      - "acceptance:auto-topup-signup/AC:AC-1"
      - "acceptance:auto-topup-signup/BD:BD-2"
      - "decision:d-realname-sim"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: view
    scope_ref: "view:deployment"
    question: "扣款责任是否已从交通卡云改到支付部件，部署节点与全局 scope 是否一致？"
    answer: >-
      部分闭合：部署节点已改——deploy-transit-cloud 的职责为『门限判定；订单创建；连续失败停用；签约关系持久化』，输出为『签约、触发与订单结果（扣款结果由支付部件给出）』（review L2020）；deploy-payment 的职责含『按协议完成扣款』（review L2021）；summary 也已改为『交通卡云判定并创建订单、支付部件按免密协议完成扣款』（review L23）。
      原承诺：SR 第 1 节职责表『交通卡云＝门限判定、订单创建、失败停用；支付部件＝免密协议和扣款』。
      可达触发：评审/施工阅读本单的『不做什么』与部署协同表。
      实际后果：review_summary.non_goals 仍写『门限判定、订单创建、扣款与停用（交通卡云）』（review L58、L573），部署协同表仍写『五个接口的权威与判定、扣款、停用都在云侧』（review L480），positioning 仍写『云侧判定与扣款』（review L32）。三处仍把扣款归到交通卡云/云侧，与已改的 summary、部署节点和 SR 第 1 节冲突；Story review 的扣款责任问题在全局 scope 与部署协同描述上仍未闭合。
      修法：non_goals 改为『门限判定、订单创建、停用（交通卡云）；免密协议与扣款实现（支付部件）』；协同表改为『交通卡云的权威与判定、订单创建、停用；扣款由支付部件按协议完成』；positioning 的『云侧判定与扣款』改为『交通卡云判定并下单、支付部件扣款』。
    disposition: blocker
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L23"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L58"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L573"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L480"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L32"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L2020"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L2021"
    verification_refs:
      - "view:deployment/node:deploy-transit-cloud"
      - "view:deployment/node:deploy-payment"
      - "blueprint:AR90006"
    owner: "钱包客户端设计（WalletMain）+ 交通卡云（SR90006 设计方）"
  - scope_kind: flow
    scope_ref: "flow:flow-signup"
    question: "签约流的实名/登录引导是否已移到『点同意并开启』之后，且与 AC-1/BD-2 一致？"
    answer: >-
      已闭合：flow-signup 的第 3 步改为『点「同意并开启」：若账号未实名或未登录，先引导完成，回来保留选择；完成后再拉起免密验证』（review L125），签约页仍先选门限/面额（review L82），逻辑 target 也改为『未实名提示但档位可选，点开启才引导』（review L1936）。AC-1 改为『进入签约页可先选档位；点开启时被引导登录或实名，回来选择仍在』（review L1281），BD-2 同步为『点开启提交时引导』（review L1293）。流程与验收一致，没有新引入。
      残留：场景路径变体与 d-realname-sim 仍是旧时序（review L88、L306-L307），属 view:scenarios 的 blocker，不在本流重复判。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L125"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L82"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1936"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1281"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1293"
    verification_refs:
      - "view:runtime/flow:flow-signup"
      - "acceptance:auto-topup-signup/AC:AC-1"
      - "acceptance:auto-topup-signup/BD:BD-2"
    owner: "钱包客户端设计（WalletMain）"
  - scope_kind: flow
    scope_ref: "flow:flow-manage"
    question: "改门限/解约超时是否已按结果未确认处理，验收是否同步？"
    answer: >-
      已闭合（核心）：flow-manage 的 failure_recovery 区分『明确失败』与『超时/无响应＝结果未确认』——明确失败保留原值并提示；超时/无响应不宣称云侧未变，重新进入以 getAutoTopupStatus 为准，幂等由云侧定义并指向 gap g-update-sr-sync（review L406、L1208）；retry 明确失败由用户重提，结果未确认不自动重试、先重新查询（review L408、L1209）；AC-9 已写『提交超时按结果未确认处理（不自动重试、重新查询后再决定）』（review L1312）。
      残留（非阻断）：AC-8（解约）仍只断言成功路径（review L1311），AC-6（管理页展示）也没有超时/未确认的断言（review L1309）——结果未确认只在 failure_recovery 与 AC-9（改门限）被验证，解约超时没有对应验收。建议给 AC-8 增加『cancel 超时→不宣称失败、不自动重试、重进查询』的边界，或新增一条 BD；这是验收覆盖建议，不影响已改的失败恢复语义。
    disposition: answered_with_evidence
    evidence_refs:
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L406"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1208"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L408"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1209"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1312"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1311"
      - "doc/features/AR90006/blueprint/component-blueprint.review.md#L1309"
    verification_refs:
      - "view:runtime/flow:flow-manage"
      - "acceptance:auto-topup-manage/AC:AC-9"
      - "acceptance:auto-topup-manage/AC:AC-8"
      - "gap:g-update-sr-sync"
    owner: "钱包客户端设计（WalletMain）"
reused_scopes:
  - "view:development"
  - "relation:rel-signup-journey"
  - "relation:rel-manage-journey"
  - "relation:rel-signup-runtime"
  - "relation:rel-manage-runtime"
  - "relation:rel-service-flow"
  - "relation:rel-repo-contract"
  - "relation:rel-signup-page"
  - "relation:rel-deploy"
  - "relation:rel-route"
  - "relation:rel-service-manage-flow"
  - "relation:rel-manage-page-flow"
  - "relation:rel-detail-entry"
  - "relation:rel-repo-policy"
  - "relation:rel-repo-status"
  - "relation:rel-repo-update"
  - "relation:rel-repo-cancel"
  - "relation:rel-verifier-flow"
  - "relation:rel-codes-service"
  - "relation:rel-deploy-signup"
  - "relation:rel-deploy-manage"
  - "terminology:current_scope_items"
findings:
  - "d-realname-sim 仍是旧时序：review L306-L307 写『入口可见、点进去先引导登录，登录回来保留选择』，与 AC-1/BD-2/flow 的新『进入签约页先选档位、点开启才引导』冲突；view:scenarios 的 blocker 已覆盖路径变体，本决策文字也应同步。"
  - "解约超时缺验收：failure_recovery（review L406/L1208）已写结果未确认，但 AC-8（review L1311）只测成功、AC-6（review L1309）只测展示；建议给 AC-8 加超时边界或新增 BD。"
  - "positioning 仍写『云侧判定与扣款』（review L32）：虽未点名交通卡云，但与『支付部件扣款』的修订不一致；deployment blocker 已覆盖 non_goals/协同表，此处一并改更清楚。"
  - "rt-session 状态未列结果未确认：review L1953 的管理页状态为 loading → active|disabled → updating|cancelling → 回到 active；超时/无响应在 failure_recovery 里是重新查询，建议补 resultUnconfirmed 或明确 error→重新查询。"