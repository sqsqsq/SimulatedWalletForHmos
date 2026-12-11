# spec 阶段 · 扩展要求（写之前读这一页）

> **写前入口（三种进入方式；作者不自制卡）**：
> 1. **经 Story 前台派发的 CU**：由 `story-cli dispatch --feature <FID> --phase spec [--story-feature <AR>]` 单点制备，按本次返回的短请求路径（`cu-requirement.md`，≤3000 B）与 `<cu>/context/cu-obligations-spec.md`（每块 ≤4096 B，含首块及全部续块）直接读取。未冻结时先走原生 `goal-mode-entry.ts --prepare-scope`，写前跑 `fidelity-intent-init.ts --feature <FID> --requirement-file <本次返回的短请求路径>`，按需跑 `prepare-blueprint-design.ts --phase spec` 与唯一 `--freeze-scope`，重读正式绑定再写。
> 2. **裸原生 CU（含合法无 Story 的 B7）**：直读本次原生绑定原件、`contracts.yaml`/验收与设计来源；需要动态汇集时调只读 `knowledge-task.mjs --project-root <根> --feature <FID> --action spec --read-obligations`（按输出中实际「必读原件」读取，不改 usage 计时）。
> 3. **普通非 CU Feature**：直读当前原生请求、验收与契约，以及原生装配的 `knowledge_context`/`knowledge_facts` 正文与义务（不改 usage 计时）。
> Facts 1.1：`schema_version: "1.1"` 为字符串；范围持有者、互斥身份（Feature 写 `feature` + `frozen_scope_fingerprint`，run 写 `feature` + `run_id`）与 `established_by` 直接读原生归属或 `--read-obligations` 输出（仅记本阶段 delta；工时按闭合时刻自动结算）。

## 你在写什么

spec 是这个施工单位的需求规格：补清本单位的行为、边界与验收。知识的适用性已经在设计里——CU 在蓝图的适用性事实，
非 CU 的维护 Feature 在它契约的 `knowledge_facts`。阶段义务卡与当前知识义务列出本单位承接的适用条目与各自的理由、落点；spec 不重判，
把它们要求的行为与验证责任写进验收。判断站不住（不适用的依据回查不到事实、落点不对）时交设计负责方修订，不在 spec 里改判。

关联 Story 的已定表达（由当期短请求或 `knowledge-task` 给出原件定位与小节摘要，有才有）按定位打开原件读：适用的表达可以复用，与原生设计矛盾时按设计写并报出来，Story 的错交回 Story 作者；在已定表达上补本单位的局部细节是合法细化；共同设计或用户可见承诺要变的，交设计负责方经原生修订，不在本阶段改判。

## 验收怎么承接适用条目

施工单位的验收先看蓝图：承担对象带了验收且原生复用或派生时，沿用原生 resolved acceptance 与蓝图可读投影，不虚构不存在的本地 `acceptance.yaml`；仅做有据的局部细化（补条件、补边界场景），已声明的共同内容不改；蓝图没有验收投影的，由你按下面写出物理 `acceptance.yaml`。共同取舍要变的交设计负责方。非施工单位的维护 Feature 照下面写。

本单位承接的每条适用条目（`outcome: applied`；处置以「（评审动作）」开头的不产生代码要求，不建验收），
`acceptance.yaml` 里至少一条 criteria 写出它要求的可观察行为与验证责任，并用 `knowledge_refs` 列它：

```yaml
criteria:
  - id: AC-012
    scenario: 处理完成后
    expected: 临时记录已清除，重新打开页面看不到上一次的内容
    knowledge_refs: ["<ext>/devops/knowledge/constraints/<规约文件>.md#RET-01"]
```

- `knowledge_refs` 照抄阶段义务卡或适用条目判断列的条目引用（`<知识文件>#<编号>`）：同编号的规约可能来自不同文件，下游按文件与编号一起认。
- 一条 criteria 可以承接几条规约；同一规约在不同场景（正常、边界、异常恢复）各写一条 criteria。
- 验证责任与知识声明的执行体一致：要实机证据的规约，验收写得出实机上怎么判。
- 编号出现不等于承接：条件与结果说不清、只把规约换句话说一遍，都算没承接。

## 宿主扩展治理项怎么写

仅当原生 `required_outputs` 要求生成 `spec.md` 时，写模板末尾「宿主扩展治理项」讲清本单位怎样落实知识判断与技术约定；不要求 `spec.md` 时不补写，承接仍在验收条目里。总表逐项写是否涉及与出处，涉及的按小节写（不涉及的写「否」和理由、不建空小节）：

| 小节 | 写什么 | 从哪取 |
|---|---|---|
| 技术约定 | 本单位接口的新增、复用与变更，工程里现在的实现，数据约束与依赖边界 | 蓝图契约、`blueprint/contracts/` 下的转写与映射、工程事实 |
| 规约 | 逐条写判定、本单位的要求、业务落点与对应验收编号；不适用的写理由 | 蓝图/契约的知识适用判断与本单位义务；`acceptance.yaml` 或原生 resolved acceptance |
| 设计模式 | 设计判断过的模式的选与不选及理由，本单位承担的角色 | 蓝图的模式适用性事实与角色 |
| 项目事实复用 | 复用了什么、为什么适用、缺什么 | 蓝图事实与工程来源 |

- 每行回答本单位怎么落实（同一件事只写一处，不把整份蓝图搬进单个施工单位；判断以蓝图为准，要改交设计负责方）。
- **施工深度贯通例（单一端云/存储/配置承诺）**：入口依赖 `SyncClient`（须先核会话态与配置开关默认/旧版兼容）；按四态展开：明确成功时展示新态并清理本地草稿（禁止重复提交）；明确拒绝时按权威原因保留并提示，允许用户修正重提（禁止吞错假成功）；部分副作用（如远端已写但本地未落或部分成功）写清可见态、允许补偿/对账与禁止覆盖，定好恢复者；结果未知与超时保留草稿并标「结果未知」，允许先查终态后再解锁、禁止同键并发重提；各适用分支写清可见结果与权威出处，正反验收分别归属业务接口与端侧存储负责方。

## 写字的几条

- **数值要标来源与测量对象**：阈值、时长、次数写明来自上游约束、本工程设定还是平台基线，条件与量的是什么一并写清；材料没给的数值不冠以上游约束。
- **说「已有」要核到真实的定义与调用**：通用页面、文件或方法签名不证明已有具体业务对象、状态与数据通路；计划中的能力与工程事实分开写。
- **改变外部状态的操作**（创建、修改、关闭、撤销）按蓝图 `operation_outcomes` 四态（**明确成功、明确拒绝、部分副作用、结果未知与超时**）分别写清适用分支的可见结果、允许动作、禁止动作、恢复者与权威出处：未知不当失败，写清以谁的状态为准、怎样查证、何时允许再操作、怎样避免重复副作用；部分副作用写清补偿/对账或恢复出口；不适用某态时按蓝图理由标不适用；协议缺查询或幂等依据时写明缺口与责任方，不编造接口。纯本地计算且无持久化副作用时不必套四态。
- **承诺与工程现状不符**（能力没有、页面不存在、字段缺失）时，正文写明差距并交需求或设计负责方，不用模拟或降级悄悄顶替。
- **未决的保持未决**：仍开着的选择，正文只写确定的共同要求，依赖它的行为与验收写成条件，不替人选一边；「占位」「待定」「候选」「先模拟」都不是选边的授权。
- 写完通读一遍，找错字、乱码与断句。

## 跑哪条命令

入口与冻结顺序按页首及本 CU 短请求/义务卡。正式绑定就绪后：
`cd framework/harness && npx ts-node harness-runner.ts --phase spec --feature <Feature id>`（需执行已签 verifier 时跑 `--execute-verifier --phase spec --feature <Feature id>`，随后 `harness-runner.ts --sync-closure --phase spec --feature <Feature id>` 收口并查同一 owner 的 `disposition`）。本单位有设计之外的新增工程事实要写时，取证与结论写法见
[`evidence-rules.md`](../../skills/story/reference/evidence-rules.md)。

## 门禁会拦什么

- 本单位承接的适用条目没有验收条目承接；`knowledge_refs` 列的不是激活规约的条目，或不是本单位承接的适用条目；`knowledge_refs` 不是条目引用列表，或还写着旧的 `knowledge_rule` / `knowledge_decision_id`。
- 设计里的知识判断本身有缺口（相关域漏判、知识输入已变、落点失效）：交设计负责方。
- 按 `required_outputs` 交付 `spec.md` 时：没有「宿主扩展治理项」章；本单位承接适用规约或选中模式却缺对应小节；规约小节写到设计没判断过的编号；引用的验收编号在当前验收依据里没有。
- 同 subject 的 `maison-verifier-result:v1` 首报不可被换内容覆盖（C08）；通用验收结构、章节格式与阶段阻断归 Maison 原生 `check-receipt` 与 `--sync-closure` 核验。
