# code-review 阶段详细流程（条件加载：执行对应 Step 时读）

> 入口见 [`code-review`](../feature/code-review/SKILL.md)。先读共享方法；只有本次需要报告检查或正式交付时才加载对应包装，不要求通读所有正式流程。

## 共享审查方法

1. 确定目标 diff/提交/文件和基线，区分新增问题与原有问题。读目标文件的实际内容，并沿被改入口的调用方、依赖、数据写入/读取和错误处理追踪影响；不以 diff 摘要替代阅读。
2. 按目标模块读取架构、catalog、术语、conventions 与 profile 易错知识；资料只作适用依据，不能用索引标题代替源码。模块画像用于定位职责与邻接依赖，惯例按下节核对。
3. 执行本页「Step 2 审查子维度」的适用项。正式调用以绑定的 contracts/acceptance 为对照；独立审查以用户目标、实际接口/调用者和现有有效规则为依据。缺失的设计/编译/视觉证据明确列未验证，不为凑齐维度补造材料或运行无关工具。
4. 每个发现说明具体触发、行为后果、代码位置与最小修复方向；按实际影响定级，假设性改进不升为阻断。结论注明已读范围、基线和验证缺口。只审查就交付结论，要求机器报告才执行正式报告结构检查；两者不改产品或测试。

## 界面变更审查

按原请求、参考图和实际 diff 核对控件、布局、资源引用与用户操作。静态证据可定位明显缺陷，运行表现引用可读的当前候选原件。把有证据的差距与建议写进审查结论。

## 工程惯例核对（文件存在时）

输入参数是**目标文件集合**：独立审查来自本次 diff/提交/文件范围；Feature 模式由规范化 `contracts.files` 提供，不以 diff 缩小正式范围。普通方法审查核对适用条目并在结论引用依据；以下声明/完整台账要求仅用于正式 Feature 或机器报告。
按 `paths.conventions`（缺失键使用框架默认值）读取全文，独立于 plan 的声明逐条执行：

1. 判适用性，再核对目标代码是否符合；gate 索引卡不重判，固定 `GATE_DELEGATED`。
2. 对 `contracts.conventions_applied` 核对“声明 vs 实现”；每个 planned location 须按完整路径段命中目标文件。
3. CU 有所引蓝图时，蓝图 convention facts 中的 id 必须已声明，或在台账明确判 `NOT_APPLICABLE`；不得无声丢弃设计依据。
4. 适用条目必须打开 Golden Example；文件不存在或 `#symbol` 文本找不到 → WARN，不做 hash/drift。
5. 仅新代码条目：未跟踪/未提交行为新；`git blame` 日期 ≥ 生效日为新，早于生效日为 legacy。
   legacy 违反只列 INFO advisory；无 blame/无历史记 `NOT_ASSESSED` advisory，不得阻断。

报告追加「工程惯例覆盖台账」：每个 `##` id 恰一行，列为 `惯例 id | 判定 | 依据`。
判定仅 `PASS / VIOLATION / GATE_DELEGATED / NOT_APPLICABLE / NOT_ASSESSED`；
VIOLATION 必须在问题清单有引用同 id 与范例路径的条目（legacy 违反仍用 VIOLATION，但问题严重级别仅 INFO）。
文件不存在且无声明不产出台账；文件缺失但声明非空必须报告悬空契约，不得按未启用跳过。
review 只能建议将重复意见升格为惯例，写入仍由 `/conventions-bootstrap` 逐条确认。

## Step 2 审查子维度完整检查项

**2.1 架构与资源**：按适用 architecture/profile 核查 import/模块依赖与内部分层，核对真实出口和资源 key。项目没有声明 `architecture` 时不自拟分层，用户点名的架构规则按项目说明、lint 和源码逐处判断，缺依据的列为缺证。正式范围另对照 `contracts.files`；已有机器结果可复用，未编译只能给静态结论。

**2.2 接口与数据一致性**：沿调用者核对字段、可空性、类型/enum、方法签名、异步返回和组件 Props，检查错误传播、旧消费者兼容及持久数据影响。有适用 `data_models` / `interfaces` / `components` 契约时再逐项对照。

**2.3 编码与工程惯例**：依当前语言/profile 核查命名、类型、资源、异步处理和适用惯例；不将 ArkTS 限制套给其它语言，不把单纯风格偏好当产品缺陷。

**2.4 业务逻辑与边界**：沿正常、空值/边界、异常、重复操作、并发/状态恢复路径核查返回值和副作用；预期取自用户要求或现有有效依据。有适用 acceptance/plan 时核对其范围内场景；仅实现推测不能声称完整验收通过。

**2.5 数据责任**：核查读写所有权、状态一致性、失败时是否遗留部分写入及模拟数据隔离；按项目真实架构判断，不强造 Repository 层。

完整检查清单：`framework/profiles/<project_profile.name>/skills/code-review/templates/review-checklist.md`。

## 报告

记录审查对象、实际读取的候选范围、逐条发现、可回到原件的证据和关闭条件。适用但无法核实的行为写明缺少的证据。手工专项交回审查结论，在完整 Goal 中由共同施工循环把差距交原作者。

## 组件资产审查（若启用）

读取 [组件资产 SSOT](../../docs/concepts/component-assets.md)、index/catalog 摘要、候选 live 调用点与全部目标源码，核对蓝图决定、合同选型和实际实现是否一致。语义重复由普通独立 Review 结合调用点判断；同一组件包装 ≥2 给 WARN 建议 evolve，不做文本匹配 gate。新共享导出须登记且适用静态项无 fail/unknown；存量 unknown 不阻断，私有 custom 不要求登记，uncurated 仅建议增量策展。三个静态项不代表渲染或真机能力。

**当前范围与延后裁决**：消费共享目标简报的“本次延后”及原 ref-elements 来源；note 是 spec 理由，不是用户原文排除。范围已经明确而意见相反时更正 review 报告，实现违约由 coding 恢复原契约；只有登记错误、定义缺口或目标变化才回原设计/spec 责任方。defer 不豁免真实功能/数据缺陷，按当前严格度披露债务与发布状态。
