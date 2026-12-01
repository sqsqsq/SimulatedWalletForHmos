# DevOps 业务知识独立审查报告

- **审查对象**：`e:\Project\SimulatedWalletForHmos\demo\doc\extensions\devops\knowledge\`（激活清单 `manifest.yaml`，共 13 份）
- **知识摘要（`knowledge.digest`）**：`sha256:46dae774f85b6ec7`
- **同用途线索（`knowledge.sameUse`）**：`groups: []`（已完成逐份异名同义交叉核对）
- **审查基准**：`knowledge-review.md`、`knowledge-adaptation.md`、`knowledge-topics.md`、`protocol.md` 及目标工程 `demo/` 源码与架构文档
- **审查结论**：**通过（接收，仅含非阻断 `WARN` 建议，无 `FAIL`、`blocking: []`、`unreviewed: []`）**

---

## 一、独立判断（直接基于目标仓源码与架构文档）

### 1.1 正常业务需求：「在钱包主模块新增一个『非本机卡管理入口与状态说明页』（含复用共享主题色/卡片容器、敏感字段日志脱敏、埋点与可观测评估、以及判断是否采用流程编排或页面交互模式）」

1. **承担者与模块边界**
   - **页面本体、入口触发与读模型归属 `02-Feature/WalletMain`**：
     - 参考 `doc/architecture.md:91-97`、`doc/module-catalog.yaml:143-188`、`02-Feature/WalletMain/src/main/ets/presentation/pages/CardPackPage.ets:107-138`、`AddCardEntryPage.ets:36-85` 与 `ManageNonLocalSheet.ets:1-48`，钱包卡包/添卡及现有的非本机卡管理（`ManageNonLocalSheet`）与 `CardRepository.getNonLocalCardCount()`（`CardRepository.ets:46-48`，当前固定返回 `0`）均位于 `WalletMain`。新增「非本机卡管理入口与状态说明页」的页面组件、`@Builder` 导出（`02-Feature/WalletMain/src/main/ets/index.ets:1-9`）及状态数据读取应落在 `WalletMain`。
     - 跨页取栈：二级 `NavDestination` 内通过 `NavPathContext.stack().pushPath(...)` / `pop()`（`05-SystemBase/CommFunc/src/main/ets/shared/navigation/NavPathContext.ets:8-20`；`CardPackPage.ets:38,51,87,142`、`AddCardEntryPage.ets:89`）。若入口位于 `HomeTabPage`，可使用 `@Link navPathStack`（`HomeTabPage.ets:18,62,74,80`）；若入口位于 `MineTabPage`（`Phone/pages/index.ets:67` 未传 `navPathStack`），需依赖宿主已 `NavPathContext.attach` 后调用 `NavPathContext.stack()`。
   - **宿主路由注册边界仍在 `01-Product/Phone`**：
     - `01-Product/Phone/src/main/ets/pages/index.ets:7-21,82` 持有全局唯一 `@Entry` 与 `Navigation(this.navPathStack)`，在 `aboutToAppear()` 调用 `NavPathContext.attach(this.navPathStack)`，并通过 `.navDestination(this.navDestinationMap)` 手工硬编码路由名到 `WalletMain` builder（当前仅 `'CardPackPage'` 与 `'AddCardEntryPage'`）。
     - `02-Feature/WalletMain/src/main/module.json5:1-9` 未引用 `route_map.json`（尽管 `02-Feature/WalletMain/src/main/resources/base/profile/route_map.json` 文件存在）。因此新增二级页必须在 `Phone/src/main/ets/pages/index.ets` 的 `navDestinationMap` 增加分支，同时在 `WalletMain/src/main/ets/index.ets` 导出新 `@Builder`。
   - **跨层依赖边界**：
     - 依据 `framework.config.json:18-86` 与 `doc/architecture.md:50-68`，`02-Feature/WalletMain` 可依赖 `04-BusinessBase/AccountManager`、`05-SystemBase/CommUI`、`05-SystemBase/CommFunc`，禁止依赖 `01-Product/Phone`，跨模块引用须经各模块 `src/main/ets/index.ets`。

2. **可复用能力与真实源码现状**
   - **共享卡片容器与主题色（`05-SystemBase/CommUI`）**：
     - `05-SystemBase/CommUI/src/main/ets/index.ets:1-25` 导出 `SectionCard`、`ActionListItem`、`showToast`、`CommColors` 及 9 个 `Maison*` 组件（`maison_ui_kit/`）。
     - **真实采用现状差异**：`WalletMain` 仅在 `CardPackPage.ets:2`、`AddCardEntryPage.ets:2`、`MineTabPage.ets:2` 实际使用了 `SectionCard` 与 `showToast`；`ActionListItem`、`CommColors`（`CommColors.ets:2-5`，`PRIMARY_BLUE='#0A59F7'`、`TEXT_PRIMARY='#182431'`）及 `Maison*` 在业务侧尚无调用。且 `CommUI/src/main/resources/base/element/color.json` 定义的是 `comm_primary_blue`（`#0A59F7`）、`comm_bg_page`（`#F1F3F5`）、`comm_bg_card`（`#FFFFFF`），而 `WalletMain/src/main/resources/base/element/color.json` 另行维护了 `brand_primary`（`#007DFF`）、`bg_page`（`#F2F2F2`）、`bg_surface`（`#FFFFFF`）。`Phone/src/main/resources/` 仅用于壳层（`Phone/color.json`、`zh_CN/string.json`、`dark/color.json`），不得被业务模块引用。
   - **敏感字段日志与脱敏现状（`05-SystemBase/CommFunc` & `AccountManager`）**：
     - `CommFunc` 导出 `Logger`（`Logger.ets:3-16`，封装 `@kit.PerformanceAnalysisKit` 的 `hilog`，统一 `DOMAIN = 0xD001000`）与 `MaskUtil`（`MaskUtil.ets:1-17`，`maskPhone` 对 `length <= 7` 原样返回、否则保留前 3 后 4；`maskAccount` 对 `length <= 4` 原样返回、否则保留前 2 后 2）。
     - **源码现实缺口**：全仓业务代码目前均未调用 `Logger` 或 `MaskUtil`（`PhoneAbility.ets:4,7,14,20` 直接使用原生 `hilog` 且 `DOMAIN = 0x0000`；`AccountService.ets:50,80` 硬编码 `'*****6790@**.com'`）。若新页面涉及卡号/设备标识/账号等敏感字段，进入日志/埋点/UI 展示前须做排除或脱敏，对短标识或卡号类字段需注意 `MaskUtil` 的长度阈值与语义边界；且日志脱敏不得替代未来真实对端协议所需的原始业务标识。
   - **权限与系统能力现状**：
     - `01-Product/Phone/src/main/module.json5` 及所有 HAR 的 `module.json5` **均未声明任何 `requestPermissions`**（无网络、蓝牙、NFC 或设备标识权限）；`Phone` 仅声明 `deviceTypes: ["phone"]`、`PhoneAbility`（`exported: true`）与 `PhoneBackupAbility`（`type: backup`，`backup_config.json` 为 `allowToBackupRestore: true`）。当前非本机卡能力仅为本地静态/Mock（`ManageNonLocalSheet.ets` 空态、`CardRepository.getNonLocalCardCount()` 返回 `0`），无真实端云/蓝牙/穿戴实现。
   - **埋点与可观测封装现状（`05-SystemBase/CommFunc/src/main/ets/shared/ha/`）**：
     - `CommFunc/src/main/ets/index.ets:7-16` 导出 `WalletHAManager`、`WalletHAEventID`、`WalletFuncResult`、`WalletHAReportBaseCBuilder`、`WalletHAReportForVOCBuilder`、`WalletHAReportForChartCBuilder`。
     - 源码行为：`WalletHAReportForChartCBuilder.ets:10-39` 以 `domain='WalletHA'`、`name=eventID`、`eventType=STATISTIC` 调用 `hiAppEvent.write`，并写入 `WalletEventID = '${funcIDValue}_${subFuncIDValue}'`；`WalletHAReportForVOCBuilder.ets:10-36` 以 `name=WalletHAEventID.Wallet_COMMON`、`eventType=BEHAVIOR`、`FuncID='VOC'` 调用 `hiAppEvent.write`；`WalletHAManager.log*AndReport`（`WalletHAManager.ets:19-32`）先调 `Logger.*` 再发 VOC。失败异步记录 `Logger.error`，不阻塞业务。
     - **现状与评估结论**：目前业务侧零调用，`WalletHAEventID.ets` 仅定义 `Wallet_COMMON = 'Wallet_COMMON'`，仓内无正式流程/步骤/内码登记表及 BI 实现。若「非本机卡管理入口与状态说明页」仅打开本地说明页并读取本地 Mock 数量、无多步业务结果或运维成功率指标需求，则不应硬套 Chart 统计或虚构 BI 事件，仅在有异常/关键状态定位需求时使用 `Logger`（或明确不涉及）。

3. **模式采用判断（`DecisionTree` vs `PageInteractionManager`）**
   - **承载依赖现状**：`libs/framework-1.0.0.har` 声明在 `demo/oh-package.json5:9`、`Phone/oh-package.json5:13`、`WalletMain/oh-package.json5:12` 中，导出 `DecisionTree`/`DecisionTreeBuilderV2`（`DecisionTree.d.ets`）与 `PageInteractionManager`/`PageInteractionBuilderV3`/`DefaultPageInteractionContext`（`PageInteraction.d.ets`），但**全仓 `.ets` 源码中零导入、零采用实例**。
   - **业务信号判断**：
     - **流程编排（`DecisionTree`）**：不适用。该需求是入口跳转 + 展示非本机卡管理入口与状态说明，属于线性单步查询与展示，不存在「多条业务分支、每分支多步且各有失败恢复处理」的结构信号。
     - **页面交互（`PageInteractionManager`）**：不适用。页面无多步异步回执相互驱动、无等待用户输入后回调续跑的状态机链条，属于简单展示与导航入口，套用动作表会徒增间接层。

### 1.2 邻近条件变化需求：「仅在已有页面内新增一个静态说明文案按钮（无新路由、无远端调用、无敏感数据）」

- **承担者**：仅在 `02-Feature/WalletMain` 目标已有页面/组件内修改，不触及 `01-Product/Phone`（无新路由、不改 `navDestinationMap`）、`AccountManager`、`CommFunc` 或新依赖。
- **规则与模式裁决**：
  - 无敏感数据：不触发 `MaskUtil` 脱敏与个人数据流转义务。
  - 无远端调用与数据结构变更：不命中端云兼容、环境恢复（无新缓存/新功能入口写操作）及功耗高频调用评估。
  - 文案资源与交付：新增静态用户可见文案应查重后写入 `02-Feature/WalletMain/src/main/resources/base/element/string.json`（不写中文硬编码）并纳入待翻译清单跟踪；同时因涉及 UI 变更，仍需遵守 RTL 镜像方向参数检查。
  - 埋点与模式：纯静态文案与样式/说明按钮不改变业务结果、无多分支流程或异步交互链，明确**不适用** `event-tracking`（无需 Chart/BI）、`DecisionTree` 与 `PageInteractionManager`。

---

## 二、逐份审查结论（13 份）

> 以下按指定顺序逐份对照源码、四维标准（`granularity`、`fact_use`、`duplication`、`coding_boundary`）、两类测试需求及 1.x 退出载体清理情况进行核查。全文未检出任何 `spec` / `review.md` / `D 编号` 等旧 1.x 退出载体残留。

1. **`devops/knowledge/facts/component-profile.md`**
   - 核查结论：4 维均为 `PASS`。§1 明确部件别称与手机侧产品边界；§2 严格区分产品范围约定与源码现状（仅 `PhoneAbility` `exported: true` 与 `PhoneBackupAbility` `exported: false`，无 HTTP/RPC、元服务、H5、NFC/蓝牙调用代码），无虚构权限或对端语义，与 `engineering-capabilities.md` 无实质重复。

2. **`devops/knowledge/facts/engineering-capabilities.md`**
   - 核查结论：`granularity`、`duplication`、`coding_boundary` 为 `PASS`；`fact_use` 为 `WARN`（非阻断）。
   - 依据：§1 准确指明 `Phone/pages/index.ets` 的 `navDestinationMap` 三处改动及 `route_map.json` 未被引用的真实情况；§2-§5 覆盖 `Repository`、`AppStorage`/`*Constants`、`HomeConstants`、`Logger`、`MaskUtil`（含 `<=7`/`<=4` 原样返回边界）；§6 准确列出 `CommUI` `color.json`（`comm_*`）、`CommColors`、`SectionCard`（附 `AddCardEntryPage.ets` 采用证据），并明确业务不得查 `Phone/src/main/resources/`；§7 准确区分 `libs/framework-1.0.0.har` 与根目录 `framework/`。
   - 建议完善（`WARN`）：§4-§6 可补充指出 `Logger`、`MaskUtil`、`ActionListItem`、`CommColors` 及 `Maison*` 当前在业务模块尚无实际调用方（`PhoneAbility.ets` 仍用原生 `hilog`，`AccountService.ets` 仍硬编码脱敏串），并提示 `WalletMain/src/main/resources/base/element/color.json` 另存有 `#007DFF`/`#F2F2F2` 等模块色值，便于消费方区分现状与复用口径。

3. **`devops/knowledge/facts/event-tracking.md`**
   - 核查结论：4 维均为 `PASS`。上篇清楚区分指标/事件分类/业务目标，§2 明确排除纯文案/样式/资源类需求（可直接裁定邻近需求不适用）；下篇 §4 准确还原 `WalletHAManager`、`WalletHAReportForChartCBuilder`（`WalletEventID = FuncID_SubFuncID`、`STATISTIC`）、`WalletHAReportForVOCBuilder`（`FuncID = 'VOC'`、`BEHAVIOR`）、`WalletHAEventID.Wallet_COMMON` 及当前零业务调用现状，且明确标注 10 位内码规范为 Demo 拟定、BI 为未实现差距。与 `observability.md` 边界清晰。

4. **`devops/knowledge/constraints/compatibility-checklist.md`**
   - 核查结论：4 维均为 `PASS`。`COMPAT-01`（数据结构四问）与 `COMPAT-02`（错误码含纯新增边界）命中条件明确、可核，无旧 1.x 退出载体残留，对本轮两个本地/静态需求均能明确判为不命中。

5. **`devops/knowledge/constraints/deliverables.md`**
   - 核查结论：4 维均为 `PASS`。`DLV-01` 正确衔接 `RES-02`（不重复），如实登记 `<待补充：翻译提交流程>`；`DLV-02` 明确区分「对外开放」与内部页面/端调云端，并以 `（评审动作）` + 人工验证落地（与 `protocol.md` §六一致），对「非本机卡管理入口与状态说明页」能准确判为命中 `DLV-01`、不命中 `DLV-02`。

6. **`devops/knowledge/constraints/dfx-baseline.md`**
   - 核查结论：`granularity`、`duplication`、`coding_boundary` 为 `PASS`；`fact_use` 为 `WARN`（非阻断）。基线值表均诚实标注 `<待补充：以本仓性能基线为准>` 且禁止臆造数值；`DFX-01`、`DFX-02`（含新增预置文案资源亦计入增量的落法说明）对两条检查需求皆可精准裁决。仅标题含 `RAM` 而条目与基线表未单列内存评估说明，建议补注 `WARN` 提示。

7. **`devops/knowledge/constraints/env-exceptions.md`**
   - 核查结论：4 维均为 `PASS`。准确区分预期/非预期/环境异常三类；`ENV-01`、`ENV-02` 分别约束本地状态清除恢复与新入口/写操作防重入，能有效指导「非本机卡管理入口与状态说明页」的防连点设计，且邻近静态按钮需求不误触发。

8. **`devops/knowledge/constraints/observability.md`**
   - 核查结论：4 维均为 `PASS`。5 条独立义务（`OBS-02`、`OBS-03`、`OBS-05`、`OBS-06`、`OBS-07`）均不与 `event-tracking.md` 重复；`OBS-02`/`OBS-03` 探针正则中的 `WalletHAManager.log*AndReport`、`vocBuilder`、`chartBuilder`、`setWalletEventDesc`、`Logger.info|error|debug` 与 `CommFunc` 源码完全一致；`OBS-07` 防止无依据自造 BI 点位。

9. **`devops/knowledge/constraints/resource-usage.md`**
   - 核查结论：`granularity`、`duplication`、`coding_boundary` 为 `PASS`；`fact_use` 为 `WARN`（非阻断）。
   - 依据：图片分级复用（`RES-01`）与字符串中文完全一致复用（`RES-02`）结构清晰，且与 `DLV-01` 分工明确。
   - 建议完善（`WARN`）：① `RES-02` 要求「中英文齐备」，但目标仓 `WalletMain`、`AccountManager`、`CommUI`、`CommFunc` 当前均只有 `base/element/string.json`（仅 `Phone` 另有 `zh_CN`），全仓尚无 `en_US` 资源目录约定，需明确是否仅作规范差距登记；② 本文档仅覆盖图片与字符串，未涵盖共享主题色（`CommUI` `comm_*` vs `WalletMain/color.json`）与共享组件（`SectionCard`/`ActionListItem`）的复用优先级及新增色值例外判据，下游需回查 `engineering-capabilities.md` §6 补全颜色复用判断。

10. **`devops/knowledge/constraints/security-privacy.md`**
    - 核查结论：`granularity`、`duplication`、`coding_boundary` 为 `PASS`；`fact_use` 为 `WARN`（非阻断）。
    - 依据：`SEC-01` 严格区分授权业务对端所需的原始身份与展示/日志/埋点/持久化脱敏，不改变业务对端语义，未虚构受保护持久化封装或权限，并在附注指向 `engineering-capabilities.md` 敏感数据处理边界。
    - 建议完善（`WARN`）：正文「覆盖面」提及「敏感权限申请」，但 `SEC-01` 条目正文与验证未显式列出权限声明核查（如核对 `Phone/src/main/module.json5` `requestPermissions` 与最小权限协议依据），后续涉及蓝牙/NFC/网络等权限需求时建议补足对应处置描述。

11. **`devops/knowledge/constraints/ux-consistency.md`**
    - 核查结论：`granularity`、`duplication` 为 `PASS`；`fact_use` 与 `coding_boundary` 为 `WARN`（非阻断）。
    - 依据：`UX-01` 聚焦 RTL 镜像触发条件、模型正则探针（`absent_regex:\b(left|right)\s*:`）与阿语实机走查，对两条 UI 需求均可直接判定。
    - 建议完善（`WARN`）：① 附注中 `Localized` API 12+、`Position`/`Edges`、`.direction()` 对 `Column` 行为等细节偏 ArkUI API 用法说明，略触及编码规范边界；② 目标仓 `PhoneAbility.ets:12` 已设 `COLOR_MODE_NOT_SET` 且 `Phone/resources/dark/` 存在，而当前仅覆盖 RTL，缺少深浅色/字体缩放等配置现状与缺口说明。

12. **`devops/knowledge/design-patterns/decision-tree.md`**
    - 核查结论：4 维均为 `PASS`。`roles`（`[节点表, 步骤枚举, 上下文, 构建与启动]`）与 `coordinator_role`（`构建与启动`）合法；§4 与 §6 对 `DecisionTreeBuilderV2`、`DecisionTreeNode`（`root`/`nonLeaf`/`leaf`/`nextNodes`）、`BaseStateMachine.fireEvents` 的行为描述与 `libs/framework-1.0.0.har` 内 `DecisionTree.d.ets` / `StateMachine.d.ets` 完全一致；§9 诚实说明仓内尚无采用该模式的存量实现，未做无采用证据的模式断言；§2 明确排除线性单步场景，可准确指导两条检查需求判为不适用。

13. **`devops/knowledge/design-patterns/page-interaction.md`**
    - 核查结论：4 维均为 `PASS`。`roles`（`[动作表, 动作枚举, 交互封装, 上下文, 页面组件]`）与 `coordinator_role`（`交互封装`）合法；§4 与 §6 对 `PageInteractionBuilderV3`、`PageInteractionManager.doOperator`、`PageOperator`、`DefaultPageInteractionContext`、`Interaction.nextNodes` 的行为描述与 `libs/framework-1.0.0.har` 内 `PageInteraction.d.ets` 完全一致；§9 如实说明仅 `WalletMain` 与 `Phone` 的 `oh-package.json5` 声明 `framework` 依赖、全仓 `.ets` 源码尚无 `PageInteraction` 采用实例；§2 明确排除简单独立按钮与纯 UI 状态切换，能对两条检查需求准确判为不适用。

---

## 三、机器核对块

```yaml
knowledge_review:
  digest: "sha256:46dae774f85b6ec7"
  executor: "独立只读子代理（Gemini 4 Neon, conversationId: 362e077d-309f-499b-b9cb-6d11e81d4586）"
  files:
    - path: "devops/knowledge/facts/component-profile.md"
      granularity:
        verdict: PASS
        evidence: "符合 facts×facets 结构，含 2 个二级分面（部件申明、交互方清单），按职责边界与六类交互方归并。"
      fact_use:
        verdict: PASS
        evidence: "准确引用 Phone/src/main/module.json5 的 PhoneAbility(exported=true) 与 PhoneBackupAbility(exported=false)，明确区分产品范围约定与源码暂无 HTTP/元服务/H5/NFC/蓝牙实现的现状。"
      duplication:
        verdict: PASS
        evidence: "与 engineering-capabilities.md 等无实质正文重复，仅以 Phone module.json5 佐证第 5 类交互方现状。"
      coding_boundary:
        verdict: PASS
        evidence: "全文仅陈述部件边界与交互方现状，无语言写法、命名或 lint 规范。"
    - path: "devops/knowledge/facts/engineering-capabilities.md"
      granularity:
        verdict: PASS
        evidence: "符合 facts×facets 结构，按对外入口与页面导航、数据存储、配置项、本地日志、敏感数据处理、资源、依赖变更 7 个高频查找分面组织。"
      fact_use:
        verdict: WARN
        evidence: "路由三处改点与 route_map.json 未被引用、Logger/MaskUtil(<=7/<=4边界)、CommUI color.json 与 SectionCard(AddCardEntryPage.ets 实证)、Phone 资源排除及 libs/framework-1.0.0.har 区分均属实；建议补充 Logger/MaskUtil/ActionListItem/CommColors/Maison* 当前零业务调用现状及 WalletMain color.json(#007DFF/#F2F2F2) 与 CommUI(#0A59F7/#F1F3F5) 差异。"
      duplication:
        verdict: PASS
        evidence: "与 security-privacy.md、resource-usage.md 分工明确，分别承载实现入口与约束义务。"
      coding_boundary:
        verdict: PASS
        evidence: "索引项目封装、资源键与分层入口边界，未引入语言或代码格式 lint 规范。"
    - path: "devops/knowledge/facts/event-tracking.md"
      granularity:
        verdict: PASS
        evidence: "符合 facts×halves 结构，上篇面向蓝图设计、下篇面向 plan/coding/review，职责与角色拆解清晰。"
      fact_use:
        verdict: PASS
        evidence: "准确还原 CommFunc/src/main/ets/shared/ha/ 中 WalletHAManager、Chart/VOC Builder、WalletEventID=FuncID_SubFuncID、hiAppEvent.write、WalletHAEventID.Wallet_COMMON 及零业务调用现状，并明确标注 Demo 拟定编号与 BI 未实现差距。"
      duplication:
        verdict: PASS
        evidence: "与 observability.md 各守其界，本文件写方法与 SDK 事实，规约文件写检查义务。"
      coding_boundary:
        verdict: PASS
        evidence: "约定集中在结算去重、渠道隔离与编码分配纪律，未混入通用 ArkTS 编码规范。"
    - path: "devops/knowledge/constraints/compatibility-checklist.md"
      granularity:
        verdict: PASS
        evidence: "符合 constraints×entries 结构，归并为 COMPAT-01 与 COMPAT-02 两条，附注边界清晰。"
      fact_use:
        verdict: PASS
        evidence: "字段四问与错误码含纯新增边界可直接指导改动分析与未命中排除，无 1.x 旧载体残留。"
      duplication:
        verdict: PASS
        evidence: "翻译完整性明确指向资料交付域 DLV-01，不与 deliverables.md 或 observability.md 重复。"
      coding_boundary:
        verdict: PASS
        evidence: "仅约束端云数据结构与错误码语义兼容，不含编码实现细节。"
    - path: "devops/knowledge/constraints/deliverables.md"
      granularity:
        verdict: PASS
        evidence: "符合 constraints×entries 结构，归并 DLV-01（翻译字符串）与 DLV-02（对外开放文档归档），未强压独立义务。"
      fact_use:
        verdict: PASS
        evidence: "DLV-01 与 DLV-02 如实标记待补充流程/归档位置，明确界定内部页面与对外开放边界，DLV-02 正确采用（评审动作）与人工验证。"
      duplication:
        verdict: PASS
        evidence: "附注显式划分与 resource-usage.md RES-02 的职责边界（是否新增 vs 新增后翻译跟踪闭环）。"
      coding_boundary:
        verdict: PASS
        evidence: "仅约束代码外协作与交付留痕，无编码写法要求。"
    - path: "devops/knowledge/constraints/dfx-baseline.md"
      granularity:
        verdict: PASS
        evidence: "符合 constraints×entries 结构，含基线表与 DFX-01、DFX-02 两条约束。"
      fact_use:
        verdict: WARN
        evidence: "基线值表均诚实留空为待补充且禁臆造数值，DFX-01/DFX-02 可准确评估调用频次与新增资源体积（含文案资源键）；但标题含 RAM 而表与条目均未说明内存评估口径或待补充项。"
      duplication:
        verdict: PASS
        evidence: "与 resource-usage.md（资源选型优先级）边界清晰，此处只管体积增量量化与高频功耗评估。"
      coding_boundary:
        verdict: PASS
        evidence: "无语言写法、命名或样式 lint 内容。"
    - path: "devops/knowledge/constraints/env-exceptions.md"
      granularity:
        verdict: PASS
        evidence: "符合 constraints×entries 结构，区分三类异常并收敛为 ENV-01 与 ENV-02 两条跨需求环境约束。"
      fact_use:
        verdict: PASS
        evidence: "清晰覆盖清缓存/清数据自恢复与新入口/写操作防重入，可用于指导新入口防抖并准确排除纯静态文案按钮。"
      duplication:
        verdict: PASS
        evidence: "不复述具体业务预期异常或单页报错处理，与其它约束文件无重复。"
      coding_boundary:
        verdict: PASS
        evidence: "聚焦用户调整设备环境或重复触发的恢复与幂等义务，不含编码风格规范。"
    - path: "devops/knowledge/constraints/observability.md"
      granularity:
        verdict: PASS
        evidence: "符合 constraints×entries 结构，设 domain=OBS，5 条独立义务（OBS-02/03/05/06/07）覆盖定位、指标、协议、编码、BI 依据。"
      fact_use:
        verdict: PASS
        evidence: "OBS-02/03 探针中的 WalletHAManager.log*AndReport、vocBuilder、chartBuilder、setWalletEventDesc、Logger.* 与 CommFunc/src/main/ets/shared/ha/ 源码符号一致，且明确阻止无需求依据补造 BI。"
      duplication:
        verdict: PASS
        evidence: "显式将渠道/参数/SDK 细节引向 event-tracking.md，将敏感数据安全引向 security-privacy.md，无跨文件重写。"
      coding_boundary:
        verdict: PASS
        evidence: "约束可观测覆盖与验证义务，不涉及代码排版与语法规范。"
    - path: "devops/knowledge/constraints/resource-usage.md"
      granularity:
        verdict: PASS
        evidence: "符合 constraints×entries 结构，设 domain=RES，包含 RES-01 与 RES-02 两条。"
      fact_use:
        verdict: WARN
        evidence: "图片分级与字符串中文完全一致复用可指导常规开发；但存在两处非阻断不足：1) RES-02 要求「中英文齐备」，而 WalletMain 等模块当前仅有 base/element/string.json、全仓无 en_US 目录；2) 未涵盖共享主题色（CommUI comm_* 与 WalletMain color.json）及共享组件复用原则，需回查 engineering-capabilities.md §6。"
      duplication:
        verdict: PASS
        evidence: "与 deliverables.md DLV-01（翻译跟踪）及 dfx-baseline.md DFX-02（ROM 体积量化）职责界限清晰。"
      coding_boundary:
        verdict: PASS
        evidence: "仅约束资源复用优先级与查重义务，未写入编码规范内容。"
    - path: "devops/knowledge/constraints/security-privacy.md"
      granularity:
        verdict: PASS
        evidence: "符合 constraints×entries 结构，将敏感数据跨业务对端、展示/日志/埋点出口及持久化义务归纳为红线 SEC-01。"
      fact_use:
        verdict: WARN
        evidence: "严格区分授权业务对端原始身份与展示/日志脱敏，未改变业务对端语义或虚构受保护存储，且正确引用 engineering-capabilities.md 脱敏封装边界；但覆盖面提及「敏感权限申请」，SEC-01 条目处置与验证未显式包含权限声明（如 module.json5 requestPermissions）核查。"
      duplication:
        verdict: PASS
        evidence: "脱敏封装与长度边界留给 engineering-capabilities.md，本文件专注数据流向与安全红线，无重复。"
      coding_boundary:
        verdict: PASS
        evidence: "约束敏感数据处理语义与安全验证，不涉编码格式或 lint 规则。"
    - path: "devops/knowledge/constraints/ux-consistency.md"
      granularity:
        verdict: PASS
        evidence: "符合 constraints×entries 结构，聚焦 RTL 镜像一致性条目 UX-01。"
      fact_use:
        verdict: WARN
        evidence: "UX-01 触发条件、探针与阿语实机验证可执行；但目标仓 PhoneAbility.ets 已设 COLOR_MODE_NOT_SET 且存在 Phone/resources/dark/，当前未说明深浅色与字体缩放的适用范围或待补基线。"
      duplication:
        verdict: PASS
        evidence: "与其他 12 份文件无实质重复。"
      coding_boundary:
        verdict: WARN
        evidence: "落法附注中 Localized(API 12+)、Position/Edges、Column .direction() 行为及 TextAlign.Start/End 属于偏 ArkUI API 写法提示，接近编码规范边界（虽聚焦 RTL 平台易错点）。"
    - path: "devops/knowledge/design-patterns/decision-tree.md"
      granularity:
        verdict: PASS
        evidence: "符合 patterns×halves 结构，roles 与 coordinator_role 完整合规，上下篇按选型与落地清晰分段。"
      fact_use:
        verdict: PASS
        evidence: "SDK 行为事实与 libs/framework-1.0.0.har 中 DecisionTree.d.ets / StateMachine.d.ets 一致；§9 如实写明 WalletMain 仅声明 framework 依赖、仓内尚无存量采用实例，§2 反例可准确将本次两项检查需求判为不适用。"
      duplication:
        verdict: PASS
        evidence: "与 page-interaction.md 分担流程分支编排与页面交互编排，各自明确交接边界，无重复。"
      coding_boundary:
        verdict: PASS
        evidence: "§7 为状态机框架与架构边界纪律（单 root、leaf 收尾、不直持仓储），非语言风格或 lint 规范。"
    - path: "devops/knowledge/design-patterns/page-interaction.md"
      granularity:
        verdict: PASS
        evidence: "符合 patterns×halves 结构，roles 与 coordinator_role 完整合规，上下篇按选型与落地清晰分段。"
      fact_use:
        verdict: PASS
        evidence: "SDK 行为事实与 libs/framework-1.0.0.har 中 PageInteraction.d.ets 一致；§9 如实写明仅 WalletMain 与 Phone 声明 framework 依赖、全仓 .ets 尚无采用实例，§2 可准确指导两项检查需求判为不适用。"
      duplication:
        verdict: PASS
        evidence: "与 decision-tree.md 互补且各自独立判断，无交叉重复。"
      coding_boundary:
        verdict: PASS
        evidence: "§7 为动作表等待停机与回调续跑纪律，未混入通用 ArkTS 编码或 lint 规范。"
  blocking: []
  unreviewed: []
```
