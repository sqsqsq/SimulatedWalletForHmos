# Framework 全景介绍

> 当前架构与验收边界见 [architecture.md](architecture.md)。
> **文档角色**：面向**没接触过本 framework**的同事 / 跨部门协作者的**对外讲解**材料。
>
> **不是**：使用手册（使用手册见 [`../README.md`](../README.md) 与各 [`../skills/*/SKILL.md`](../skills/)）；
>
> **读完之后你会知道**：我们为什么要做这个 framework、它解决什么问题、怎么接入、常见问题与当前使用边界。
>
> **维护规则**：本文是跨 Skill 的综述材料，不承担字段级 changelog（版本发布摘要随正式发布单独提供，迁移见 [`../MIGRATION.md`](../MIGRATION.md)）。文档新鲜度由 [`DOC_INVENTORY.yaml`](DOC_INVENTORY.yaml) + harness `--phase docs` 跟踪。

---

## 目录

- [一、为什么做这个 framework](#一为什么做这个-framework)
- [二、framework 全貌与使用方式](#二framework-全貌与使用方式)
- [三、常见问题与解决方案](#三常见问题与解决方案)
- [四、使用边界与已知局限](#四使用边界与已知局限)
- [附录 · 关键文件索引](#附录--关键文件索引)

---

## 一、为什么做这个 framework

### 1.1 背景：要解决什么问题

在"**真实大型工程 + 弱模型 + 业务专有术语**"的约束下，AI 辅助开发面临的不是"能不能用"，而是"**用起来能不能不出事故**"。具体表现为三重挑战：

| #   | 挑战                          | 典型表现                                                                                                                                |
| --- | ----------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| C1  | **弱模型** + 超大代码仓        | 上下文 200K 量级；工程数十万 LOC；**单个一级模块都装不进上下文**                                                                         |
| C2  | **业务专有术语** 的字面相似陷阱 | 自然语言术语（如行业内"刷卡 / 卡管理 / 我的"）和模块名字面相似但归属不同；AI 没有业务先验，只能按字面相似度猜                              |
| C3  | **过程产物质量抖动**           | 同一份 Prompt + 同一份输入，不同模型产出质量差异大；弱模型还会**吞字反转语义**（"不要覆盖" 吞成 "要覆盖"），语法仍通顺、语义完全相反         |

这三项叠加的直接后果：

- 自然语言需求 → AI 选错模块 → spec / plan / coding 内部都对得上，但整条链路都在错的方向上往下走
- 写代码时因上下文缺失频繁跑偏，到 code review 阶段才发现
- UT 覆盖率看起来 80%+，线上一遇业务流程异常就炸（"声明覆盖"陷阱：`expect(list.length > 0)` 能过，业务流完全没跑）
- 凭直觉"加强校验"而不控制边界，架构文档被每个 feature 改动污染成变更日志

### 1.2 设计目标与核心约束

做 framework 时强行画了几条红线，这些红线**反过来决定了 framework 的形态**：

1. **按需装配上下文** —— 最初以 200K 上下文中辅助资源不超过 30K 为设计目标。本版按实际模型和任务装配资源，为需求与证据留足空间。
2. **框架资源本地可用** —— 规约、检索和执行协调器使用本地工程资源；模型调用及外部 provider 依当前配置和服务可用性。
3. **必须显式可审** —— AI 的每一步决策过程都可以被人类快速复查，禁止"黑盒告诉你答案"
4. **模型无关 / 厂商无关 / IDE 无关** —— Spec 是 YAML、Prompt 是 Markdown、脚本是 TypeScript，不绑定任何 agent / 任何 IDE / 任何模型；同一套资产可在任意已接入的宿主中运行（接入方式见 [`agents/README.md`](../agents/README.md)）
5. **显式对抗字面相似 > 更强大的检索** —— 字面相似陷阱只能靠"显式枚举反例"对抗，不能靠相似度算掉（embedding 会把意思相反但字面相近的术语算得很近，反而助长误映射）

#### 1.2.1 四条总设计原则

1. **效率优先**：效率是质量的一部分。在满足用户目标、确定性正确性、安全与数据完整性以及用户明确要求后，以更少的挂钟时间、token、模型轮次、工具调用和重复验证完成工作；不为过程证据完美、绝对防篡改或假设风险牺牲交付效率。速度与准确度的边界缺少真实数据时，先采用覆盖已知风险的最小验证并披露缺口，再依据真实宿主反馈迭代；不为寻找理论最优先造比较实验或额外机制。
2. **简单优先**：用最少的概念、状态和规则解决已经发生的问题；优先复用既有 SSOT、裁决与恢复通道，不为假设中的未来场景新增平行机制。新增复杂度必须证明不可避免。
3. **回退重签**：**允许发现、自动回退、重新签发；禁止原地自我授权。** 下游阶段可以发现上游遗漏，但权限、范围或契约的扩展必须回到权责所属阶段重新裁决，再由 runner 产生新一代权威状态；旧代只失效或被 supersede，不被原地改写洗白。无人值守只改变回退是否自动执行，不降低这条边界。
4. **协作可恢复**：AgentMaison 将 agent 视为可能犯错的协作者，而非需要持续对抗的攻击者；优先保证 AI 稳定推进并通过独立 review、测试与最终验收产出高水准结果，不追求 100% 自动化或过程文件绝对防篡改。证据、缓存或状态被误改时应丢弃、重建或回责任阶段重跑，不为此引入常态钥匙、签名、receipt 或人工确认；硬门禁只保留给真实秘密、不可逆操作、明确人类授权和硬预算。

四者共同约束 framework 演进：先问“怎样以最低成本达到足够准确”，再问“能否用已有机制更简单地完成”，然后判断“这是回到权责阶段重新签发，还是下游正在给自己授权”，最后判断“这是必须对抗的真实高风险，还是应靠恢复与真实反馈吸收的协作失误”。

四条原则在新建需求上的交付口径如下。用户原文、参考图和真实裁决决定承诺；单元作者可在已有授权内修订派生设计、实现和测试。范围、权限、用户明确承诺或其他单元、团队依赖的契约发生变化时，仍由有权方决定。独立方应先从用户来源写出可区分读法的观察，再在同一最终候选上核验。每项承诺按满足、有可核对的反例或缺必需证据处置。需要修正时，差距、证据和关闭条件一起交回能处理的作者。整单核验包含适用通读；通读发现的确定性错误、真实越权、硬预算失守或已承诺完成与自动恢复确定性失败，即使没有承诺编号也保持未完成并交回作者，其余只作建议。用户明示时限、取消及工具、设备和写入保护继续生效。

独立方可能遗漏要求、误读来源或选择不足以区分真实结果的证据。当前工具职责、完成规则与验证边界见[执行架构](architecture.md#2-总图与执行循环)。

### 1.3 交付如何推进

用户原话、指定原文和参考图给出本次承诺。特别简单的任务直接修改。进入设计时，`component-design` 交付可施工的机器蓝图与同版八章。一个结果沿原请求施工，确有多个可单独交付及验证的结果时，按设计关系接受和推进 Change Unit。

`goal-mode` 维持同一请求、负责人和完成判定。正式施工由专用作者会话承担负责人职责，可按需自查，请独立方核验全部或部分承诺，也可拿原件质疑一项已满足的结论。独立方依据用户来源和当前原件判断。结论、差距、原件位置与关闭条件回到负责人，由它决定接下来怎么做。

交验覆盖最终候选上的全部适用承诺和实际检查，独立性与父层组合义务照常生效。有人在场时，主会话可统筹、通过下一步领取执行和反馈，业务写权仍归专用作者。无人值守由运行器推进原请求。两种方式保留原授权、截止和有效结果。

### 1.3.1 默认 workflow 按实际工作选择方法

[默认工作流](../workflows/obligation-driven.workflow.yaml) 登记项目检查与可用的施工和验证方法。作者根据当前设计、依赖和实际条件安排施工、编译、审查和适用的测试。项目维护的目录、术语、Code Graph 和文档检查可以各自执行。

### 1.3.2 四层扩展：framework → profile → workflow → 实例 extensions

除「Spec / Skill / Harness」三层外，运行时还有 **四层叠加扩展模型**（争权顺序：**后者覆盖前者**）：

```
framework 默认 → project_profile → active_workflow YAML → doc/extensions（实例根）
```

| 层 | 物理位置 | 职责 |
|----|----------|------|
| **framework 核心** | `skills/`、`specs/`、`harness/` | 通用阶段流程与脚本门禁 |
| **profile** | `profiles/<name>/` | 宿主 toolchain（如 hmos-app 的 hvigor/hdc/Hylyre）、phase-rules overlay、Skill addendum |
| **workflow** | `workflows/*.yaml` | 阶段声明与输入依赖（默认 obligation-driven；旧定义仅供恢复） |
| **instance extension** | 实例根 `doc/extensions/` | 宿主登记，包内业务 Skill、知识、lifecycle hooks、MCP 产物与时点绑定 |

实现入口：`profile-loader.ts`、`extension-loader.ts`、`capability-registry.ts`。协议 SSOT 见 [`concepts/extensibility.md`](concepts/extensibility.md)。

### 1.4 演进里程碑

framework 经历了多波演进。本节只回溯历史设计和已出现的能力变化。

| 波次                      | 核心主题            | 主要交付                                                                                                                                              |
| ------------------------- | ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| **初建**                  | 三层骨架            | `skills/` + `specs/phase-rules/` + `harness/` 首版；6 个阶段 Skill 打通端到端                                                                          |
| **第一波**                | 弱模型友好          | **三阶段 Scope 守门**（spec 声明 / plan 继承 / coding diff 比对）；**宿主语言**易错手册（由 profile 提供；如 `hmos-app` 为 ArkTS）+ 逐文件 lint                                                   |
| **第二波**                | 术语守门            | `module-catalog.yaml` + `glossary.yaml` 双 SSOT；spec 新增术语映射表 Step 1.5；三道 BLOCKER 防线                                                       |
| **第二三波**              | catalog-bootstrap 自举        | `/catalog-bootstrap` / `/glossary-bootstrap` 建档流程；护栏 A–D；种子词技术词 allowlist                                                                |
| **通用化**                | framework 脱耦      | 从原宿主工程剥离出 `framework/` 作为独立资产；架构 DSL 化（分层可配置）；[`agent adapter`](../agents/README.md) 插件化；`framework-init` Skill |
| **架构文档收窄**          | 边界划清            | `architecture.md` 改为**架构级契约文档**（只记 `dsl_change`/`module_set_change`/`responsibility_rewrite` 三类事件），不再承担 feature 级变更日志       |
| **UT 分层 v2 → v2.1**     | 刻骨教训            | v2 强制抽 `UseCase` 类 + `Port` 接口 → 简单 feature 翻车；v2.1 回退为**规约驱动**（UseCase 降级为 YAML 规约，代码形态 coding 自选）                   |
| **v2.2 真实编译/真机（hmos-app）**    | 假 PASS 三道护栏    | `coding_hvigor_build` / `ut_hvigor_build` / `ut_hvigor_test`（适用能力下须提供真实构建或执行结果）；源码变化按实际验收与授权影响复核                     |
| **v2.3 工具链识别（hmos-app）**       | DevEco 适配         | DevEco Studio 路径配置化、`detect-deveco.ts` 自动检测；`ut_hvigor_test` 改用 `genOnDeviceTestHap` + `hdc install` + `hdc shell aa test`                |
| **v2.4 文档体系**         | 对外材料长期化      | `framework/docs/` 文档树 + `DOC_INVENTORY.yaml` + `--phase docs` 自动检查文档新鲜度（即本目录）                                                       |
| **当前交付核验** | 结果缺证或提前停步 | 原始用户来源和当前候选由独立方核验。已绑定会话的 Stop hook 可读取同一 Goal 的结果与续接信息。见 [适配器说明](../agents/README.md) |
| **init 体检脚本化**       | 反 LLM 幻觉         | 10 项 `check-init.ts` 全脚本化；`--phase init --adapter <name>`；init-diff Hallucination Ban |
| **v2.5 可扩展**           | workflow + 实例扩展 | `workflows/spec-driven.workflow.yaml`；全局 `--phase extensions`；`doc/extensions/` manifest + lifecycle hooks；`render-agents-md` 桥接扩展 Skill |
| **v3.1 extension 2.0** | 宿主输入通道 | `/extension` 管理按插件组织的业务 Skill 和时点绑定，负责本地产物准备与 M7 接缝取用 |
| **Profile 宿主解耦（2.0）** | 根目录中性化        | `profiles/hmos-app` / `generic`；`capability-registry` 按 profile 调度 `coding.compile` / `device_test.*`；宿主模板迁入 profile addendum |
| **v2.6 compat**           | 升级撞墙过渡        | `doc/features/<feature>/compat.yaml` 可过期降级；`npm run backfill:context`；见 [`evolution/compat-protocol-v1.md`](evolution/compat-protocol-v1.md) |
| **v2.7 hvigor 加速 + product 自动探测（hmos-app）** | hvigor 命令拼装 BLOCKER 与编译性能 | `profiles/hmos-app/harness/hvigor-runner.ts` 装配 flag；`detectProduct`；详见 [`profiles/hmos-app-harness-toolchain.md`](profiles/hmos-app-harness-toolchain.md) |
| **v2.8 Stop hook 跨会话隔离** | CLI 重启 / 多任务切换 | `state_machine.{grace_period_minutes, ttl_hours}`；`evaluateSessionStaleness`；`--clear-state`；[`operations/harness-runbook.md `10`](operations/harness-runbook.md) |
| **Stop hook 逃生阀（弱模型死锁）** | 未闭环阶段反复"继续"→ 空回复死循环 | `state_machine.max_consecutive_blocks`（默认 3）；连续 N 次「同一组 blocker + harness 未重跑 + 零进展」后 hook `exit 0` 放行 + 二选一提示，交还用户；放行不改 verdict/receipt、不绕过闭环；与 goal 模式 `shouldHaltNoProgress` 同语义 |
| **v2.8.1 全局阶段豁免**     | init 中途被 hook 拦截 | `isGlobalPhase` skip；全局 phase 不参与 feature 闭环判据 |
| **v2.8.2 多问题决策结构化** | framework-init 多个 y/n 并排 | Step 0.3.4 结构化收集；`multi-question single-y Ban` |
| **v2.8.3 弱模型 tool-call 兜底** | init 渲染 entry-file 卡死 | `render-agents-md.mjs` 升为首选路径；`tool-call retry-loop Ban` |
| **reports 外置**            | feature 产物与 framework 发布件分离 | `paths.reports_dir_pattern` → 默认 `doc/features/<feature>/<phase>/reports/` |
| **v2.9 Karpathy 四原则**    | Agent 行为 + 探索量化 | [`agent-behavioral-principles.md`](../skills/reference/agent-behavioral-principles.md)；`context-exploration.md` schema **1.1.0**；verifier `behavior_*` 维度 |
| **v2.10 exploration_strategy** | 大仓深度探索      | plan/coding **default-on subagent**；spec/review/ut **复合评分**；`sequential` 等价路径 |
| **Hylyre 真机闭环（2.0）**  | device-testing 端到端      | `device_test.build` / `install` / `run`；Maison vendor 源码树 + venv（运行时代码兼容外部 legacy wheel）；标准 feature + 即席 `_adhoc`（`npm run adhoc-device-test`） |
| **v3.1 merge-framework-config** | UPDATE 补缺       | `merge-framework-config.mjs` 字段级「只补缺不覆盖」；含 `tools.hylyre.*` |
| **v3.2–v3.4 确认 UX**     | 全 Skill 统一确认   | [`user-confirmation-ux.md`](../skills/reference/user-confirmation-ux.md) + registry schema 2.0；adapter interaction-renderer；`check-skills-confirmation-ux.ts` |
| **早期视觉验收** | 随真实来源与候选核对 | 早期自动评级与专用视觉链由独立方直接读取原图及真机截图的当前做法替代。 |
| **发布 3.0.0 · 机器事实唯一** | 删掉「签字放行」本身 | **人签质量通行证整体退役**（`confirmed_by` 家族不再影响任何裁决，停等点按机器事实重投影为责任阶段回修）；**Goal 运行时归一**（单一 `GoalPhaseRuntime` + run 出生契约 + `run_base_sha` write-once + run-control fencing）；**Skill 契约化 + assess 调和循环**（`contract.yaml`、`next.json` 为投影、`assurance` 取代 depth、verifier 能力化三态 + 短 request）；**反假 PASS 证据链**（负面裁决阻断、上游裁决门、closure attestation、证据身份绑定）；**testing 证据收编**（Hylyre StepResult v1 三轴 + `execution_channel`）；**一次减法**（强制 UI kit 撤销，产品组件归属唯一归宿主）；**运行时与宿主 Git/hash 解耦** |

更多「**形态 / 宿主**默认假设」的剥离方向见 [`modality-framework-roadmap.md`](modality-framework-roadmap.md)。

**最重要的两条经验**（演进到今天才明白的）：

1. **"做 framework 最大的风险不是做不出来，是做多了"** —— v2 把端口/适配器架构硬塞进简单 feature，简单场景被强抽出 UseCase + Port，framework 会**系统性地诱导后续 feature 重复犯错**。v2.1 删除多条硬规则，新增 3 条，才把路走正。
2. **"显式对抗字面相似" > "更强大的检索"** —— 在 L1（Domain Glossary）/ L2（Module Catalog）/ L3（Repo Map）/ L4（Embedding RAG）/ L5（Symbol Graph）五种方案里，真正解决术语误映射的是 L1+L2 而不是 L4+L5；embedding 会把字面相似词算得很近，反而助长错误。详见 [`concepts/terminology-guarding.md`](concepts/terminology-guarding.md)。

---

## 二、framework 全貌与使用方式

### 2.1 总览图

```
目标工程根
├── framework/                      ← Maison 已验证发布件的落盘目录
│   ├── README.md                     入门 + 命令清单
│   ├── MIGRATION.md                  升级 / 迁移指引
│   ├── RELEASE-NOTES-v*.md           大版本发布说明
│   ├── docs/                         对外讲解 + 演进材料（本目录）
│   ├── skills/                       入口和专业方法（framework-init · catalog-bootstrap+glossary · spec/plan/coding/code-review/business-ut/device-testing）
│   ├── specs/phase-rules/            阶段级规约 YAML
│   ├── profiles/                     宿主 profile（hmos-app / generic）：toolchain provider + overlay
│   ├── workflows/                    workflow DAG（默认 obligation-driven.workflow.yaml）
│   ├── harness/                      验证层：check-*.ts + verify-*.md + harness-runner.ts
│   ├── agents/                       可插拔 adapter（Claude / Cursor / generic）
│   └── templates/                    AGENTS.md.template 等实例化模板
│
├── 全局入口 Markdown（文件名因 adapter 而异）   ← 由 adapter 生成
├── framework.config.json           ← 架构 DSL + project_profile + 路径 + adapter + 工具链
├── doc/
│   ├── architecture.md             ← 架构级 SSOT（只记架构级变更）
│   ├── extensions/                 ← 可选：实例扩展（宿主登记及插件子目录）
│   ├── module-catalog.yaml         ← 模块画像 SSOT
│   ├── glossary.yaml               ← 业务术语 SSOT
│   └── features/<feature>/         ← 原请求工作区、运行原件和适用的 CU 目录
├── adapter 产物目录（.claude/ · .cursor/ 等）  ← slash / 跳板 / rules / hooks
└── 业务代码                         ← 按 architecture.md 的层级组织
```

### 2.2 公开入口

| 用户要做什么 | 入口 | 交回内容 |
|---|---|---|
| 首次接入或升级 | `framework-init` | 配置与当前 adapter 的原生入口 |
| 设计并交回 | `component-design` | 源自原请求的蓝图及同版八章 |
| 完整交付或按原请求独立核验现有对象 | `goal-mode` | 当前候选实际核验、剩余差距及续点 |
| 已知的局部实现、修复、编译 | `coding` | 受权修改与实际编译结果 |
| 按范围审查 | `code-review` | 可定位的发现与核验依据 |
| 跑或维护指定单测 | `business-ut` | 实际用例、结果或缺口 |
| 具名实机操作 | `device-testing` | 当前包和实际用例的步骤、断言、截图及控件树 |

### 2.3 蓝图、施工与验收证据

通用蓝图承载当前工程、方案责任、原始承诺、契约与可执行用例。支持专用 lens 的 profile 可以用领域视角补齐真实约束。需求和 CU 消费现行设计，不用阶段稿或三份施工中间文件充当输入引用。`compile`、专项 request 和工具原件记录真实执行。独立方核对用户点名的页面布局、重要控件与相对位置，并按用户实际要求核查动作后的观察。缺设备、能力或原件时定位缺口，其他可做工作照常进行。

### 2.4 可插拔 Agent Adapter

不同宿主对「如何加载指令、如何触发命令」约定不同，但 Skill **正文唯一 SSOT** 仍在 `framework/skills/`。差异由 `framework/agents/<adapter>/` 封装——**对照表、路径与 Layer 3 行为**只维护在 [`agents/README.md`](../agents/README.md)。

**新增 adapter**：在 `framework/agents/<name>/` 下建目录、按 `adapter-schema.yaml` 写 `adapter.yaml`、放模板。Skill 本身无需改一行。

### 2.5 关键能力拆解

#### A. 架构 DSL 与 project_profile

`framework.config.json → architecture` 声明工程的分层（外层 + 内层）+ 依赖矩阵；`project_profile.name` 选择宿主 profile（默认 `hmos-app`）。编译与具名专项按 profile 调度实际宿主 capability，工作单元读取本次工具原件。

- 极简 3 层 App：改 `outer_layers` / `module_inner_layers` 即可，framework 核心一行不改
- 元规则不可配：依赖方向自上而下、层级图须为 DAG、跨模块只许通过 `cross_module_exports_file`
- 详见 [`../profiles/README.md`](../profiles/README.md) 与 [`concepts/extensibility.md`](concepts/extensibility.md)

#### B. 术语表 + 模块画像（自然语言 → 技术模块）

详见 [`concepts/terminology-guarding.md`](concepts/terminology-guarding.md)。

#### C. 工作单元的写域

原请求授权、同源设计及适用 CU 的职责共同确定产品和测试输入的允许修改范围。运行器派发前核对实际能力、可写目录和受保护的原件，沿调用事实检测与归因越权写入。共享设计或外部契约修改交原责任方，影响用户授权的动作先取得真实批准。

#### D. 按行为风险选择 UT 和现场验证

工具消费实际候选、已验证输入及原始观察。单测可独立证明适合在隔离条件下判定的结果。需要真实安装、设备行为或视觉检查的承诺，须用对应实物和原件取得当前证据。方法说明见 [业务级 UT](../skills/feature/business-ut/SKILL.md)。

#### E. 从承诺到实证

```text
原始需求和有效裁决 → 独立预期及可观察的关闭条件
                       ↓
同源设计与适用 CU → 当前候选 → 真实工具和独立取证 → 共同处置
```

设计投影的验收、测试计划、代码引用和日志仍可说明如何施工、实际执行了什么。必要结果以用户来源和同一候选上的证据核实。证据须支持共同要求和一种完整的有据读法才可判满足。共同要求被违反或所有有据读法均被实证排除时记反例。执行未发生、对象失配或必要原件不存在计缺证。

### 2.6 使用方式（发布件唯一集成）

Maison 在源仓完成 pack/release verify，交付 `framework-<semver>.zip`。接入方在目标工程根解压，得到 `framework/`，然后执行 `/framework-init` 完成 `npm install`、S3 `run-global-phases` 与 harness 验证；DevEco 路径由 personal setup 写入 `framework.local.json`。详见 [`../MIGRATION.md`](../MIGRATION.md)。

升级时备份并移出旧 `framework/`，将新的已验证发布 ZIP 解压到工程根，再运行 `/framework-init UPDATE`。宿主是否使用 Git、是否 add/stage/commit、HEAD 是否仍是旧版本均不是 Maison 前置；package version/source_commit/manifest SHA 用于非阻断身份呈现。framework 不是 Git submodule，也不支持第二种 Git 布局。

#### 日常需求

从宿主自然语言入口提出原始需求、参考材料和希望得到的结果。特别简单的工作直接修改并执行适用检查。走设计链时，作者交同版机器蓝图和八章人读稿，独立方从原始来源提可观察预期并对照设计一次。单结果按原请求施工；有多个独立交付结果时按正式 CU 的依赖与安全中间态推进。两种施工共用当前候选验收与原生作者回交。结果按实际被验的需求或 CU 落在 `<步骤>/reports/<执行>/`，需求根的 `README.md` 在每次结果落盘后重建，从这里可点到作者预计安排、实跑结果、未验项和独立结论。

用户可授权专项核验或只观察结果。被动 `--observe` 只读取，主动只核验会执行授权取证并报告真实结果，不触发自动修复。完整入口和宿主产物见 [统一入口](operations/project-entry.md)。

需求进行中，真实用户裁决可以订正受影响的承诺。只有独立方在设计对照时明确确认这条补充不影响任何承诺，才可沿用同一候选上的结论。原候选和原件仍须有效。影响未说明时沿原核验要求。交付后的更正作为新请求提出，只核验本次改动。查询或续跑旧请求时，交付结果和当时的有效裁决仍可查，并说明相应新消息未并入。原结论只适用于交付时的候选。候选变化后如需重验，另发请求。

### 2.7 为什么这个 framework 是"工程级资产"

> 你可以把它看成一套**给 AI 的"企业规约"** —— 把对软件研发的经验、约定、红线、追溯要求，从"人脑隐性知识"转成了 **机器可读 + 机器可验 + 模型无关**的显式契约。新同事接手、新模型上线、新工程接入，都按同一套流程走，不会"每个 AI 一个风格"。

---

## 三、常见问题与解决方案

以下是实践中最频繁遇到的痛点 + 当前 framework 的解法。

### 3.1 Scope creep（AI 擅自扩大改动范围）

**症状**：AI 顺手改了无关模块；review 阶段才发现 git diff 范围远超预期。

**根因**是实际写域没有从原请求、正式 CU 或授权变更中得到核对，施工者按“相关性”猜测。

动作前从当前工作单元解析并落实真实写域；作者只能在获准范围修实现和测试输入。涉及共享、外部或授权变化时回实际责任方。发现越界时记录主体、影响和恢复条件，保全未受影响的成果。

落地可查 [调用写界](../harness/scripts/utils/phase-write-boundary.ts) 与 [设计授权](operations/project-entry.md)。

### 3.2 术语误映射（"字面相似但语义不同"）

详见 [`concepts/terminology-guarding.md`](concepts/terminology-guarding.md)。

### 3.3 UT 的"声明覆盖陷阱"

**症状**：UT 报告 80%+ 覆盖率，但线上一遇业务流异常就炸。打开看，UT 写成了 `expect(repo.getList().length > 0)` —— 业务流程完全没跑。

**根因**：UT 变成了"数据接口测试"，而不是"业务流端到端驱动"。

**解法**：详见 [`skills/business-ut.md`](skills/business-ut.md) 的业务入口与测试方法。

### 3.4 UI mock 泥潭

**症状**：为了让 UT 能跑 onClick → Navigation → Toast 这一连串 UI 副作用，造了一堆 `FakeNavPathStack` / `FakePromptAction`。SDK 一升级全红。

**根因**：ArkTS 的 `@Component struct` 是编译期语法糖，hypium 下无法实例化；试图在 UT 里验证 UI 交互是反人性的。

**解法（彻底禁 UI import）**：详见 [`skills/business-ut.md`](skills/business-ut.md) 的业务与设备分工。

### 3.5 UT "假 PASS"（v2.2 三道护栏）

**症状**：弱模型生成的 UT 大量 `tsc` 编译不过、或 hvigor 报错、或在没设备的 CI 上"无设备 → SKIP → PASS"，但 harness 全绿。

**根因**：v2.1 之前 harness 只做静态结构扫描，缺少"真编译 / 真运行"出口。

**历史解法（v2.2，随后引入profile解耦）**：下表保留防假PASS的规则来源；当前严重度/处置以真实检查报告和共同处置为准，不从旧阶段身份推写权。

| 规则                  | 落点                                                                 | 严重度  | 触发逻辑                                                                                                |
| --------------------- | -------------------------------------------------------------------- | ------- | ------------------------------------------------------------------------------------------------------- |
| `ut_tsc_compiles`     | `check-ut.ts` + profile `ts-compile.ts`（hmos-app 经 shim 亦可从根 `scripts/utils/ts-compile.ts` 导入） | BLOCKER | TypeScript Compiler API 对 `*.test.ets` 做 `noEmit` 扫描；零 Error 才通过                               |
| `coding_hvigor_build` | `check-coding.ts` → **`capability-registry`** → `profiles/<name>/harness/hvigor-runner.ts` | BLOCKER | 对每个业务模块跑 `assembleHap`；解析 ArkTS:ERROR / TSxxxx 即 FAIL；工具链缺失也是 FAIL（不 SKIP）       |
| `ut_hvigor_build`     | `check-ut.ts` → profile `hvigor-runner.ts`                           | BLOCKER | 对 `<module>@ohosTest` 跑 `assembleHap`；兜底 tsc 漏过的跨文件类型违约                                  |
| `ut_hvigor_test`      | `check-ut.ts` → profile `hdc-runner.ts`                              | BLOCKER | `genOnDeviceTestHap` + `hdc install` + `hdc shell aa test`；解析 hypium `OHOS_REPORT_RESULT`            |
| `ut_no_src_mutation`  | `check-ut.ts` + `scripts/utils/closure-attestation.ts` | 复核提示 | 保留真实写入归因及受检源码变化，按现授权和风险分级复核；同unit作者可合法修实现与测试输入，实际工具/独核不能越权改源码或正式结果。旧版按阶段漂移一律FAIL/回coding的规则已退役 |

**调度模型**：根 `check-coding` / `check-ut` / `check-device-request` 只做编排；宿主 toolchain 由 **`project_profile`** 注册 capability（`coding.compile`、`ut.compile`、`ut.run`、`device_test.*`），经 **`capability-registry.ts`** 动态加载 `profiles/<name>/harness/providers/*`。generic profile 可声明 SKIP，脚本层返回 SKIP 而非假 PASS。

**历史配套与现职责**：

- 保留“真编译、真运行、读原日志”的方法；当前Agent通过框架compile/check执行，不裸调宿主工具或把未执行当PASS，环境失败和产品失败分别归因。
- v2.2曾把business-ut“不修改业务源码”升级HARD STOP。当前同unit专用作者可在真实授权内修实现和测试输入；测试工具与独立核验不能修改正式结果、自签PASS或越权。
- 原verifier防“为测试便利掩盖缺陷”的教训仍有效：核对真实契约、行为、断言与写入归因，不能只因helper名字/目录或phase标签判违规。

### 3.6 弱模型吞字反转语义

**症状**：同一份模板，弱模型落地后关键词"不 / 禁 / 严 / 仅"经常被吞掉，语法仍通顺，语义完全反转。

**示例**：

| 原文                      | 落地                  | 后果                  |
| ------------------------- | --------------------- | --------------------- |
| "本 Skill **不**会覆盖" | "本 Skill 会覆盖"   | 下次重跑毁资产        |
| "**严禁**未确认前覆盖"  | "未确认前覆盖"      | 绕过人工门禁          |
| "**禁止**逆向依赖"      | "允许逆向依赖"      | 架构契约失效          |

**根因**：中文"不"字单字吞掉后语法仍然通顺，无法被语法校验发现；让 LLM "重写整段模板长文本"就会给它吞字机会。

**现有做法**：adapter 拷贝、`render-agents-md.mjs` 占位符渲染、`merge-framework-config.mjs` 等由脚本完成，初始化按 `check-init.ts` 核对相关产物。交付时独立方读取原始来源及实际观察；对模型编写的内容仍须核对原始否定、限定及适用条件。

### 3.7 过度架构化（v2 UseCase 翻车）

详见 [`skills/business-ut.md`](skills/business-ut.md) 的行为与接口说明。

**教训（值得记到墓志铭上）**：

> 做 framework 时最怕的不是功能不够，是把某种架构风格强塞进所有场景。

### 3.8 架构文档被 feature 级变更污染

**症状**：`doc/architecture.md` 被每一个 feature 改动拿来追加一行变更记录，几个月后变成了 git blame 的彩色版 —— 每一行都跟当前架构没关系。

**解法**：

- plan.md 新增**"架构影响声明"**章节，必填 `architecture_impact ∈ {none, dsl_change, module_set_change, responsibility_rewrite}`
- 只有后三种才触发 architecture.md 更新；`impact: none` 是 90% 场景的缺省值
- `check-plan.ts` 的 `checkDesignToArchitecture` 按 `impact` 字段条件式 SKIP
- architecture.md 定位收窄为**架构级契约文档**；模块职责 / 公共能力 / 易混点移到 `module-catalog.yaml`

### 3.9 端到端"一键完成"的误区

**症状**：期望 `harness-runner` 能一键跑完 spec → plan → coding → review → UT → testing。

**历史背景与现解法**：旧版checker/AI prompt生成器只负责每步检查与材料装配，曾由各阶段AI与人工推进；这解释了当时“一次harness命令不等于端到端开发”的教训。当前checker仍是工具，Goal内核实际调用各工作单元专用会话及真实独立核验，按当前差额持续到原请求终点。模型无关来自adapter/统一输入输出，不是“不调用模型”；阶段回执、作者退出或全部检查族跑过都不替代同一完成评估及正式原件。

---

## 四、使用边界与已知局限

### 4.1 已知局限（3.1.0）

| 类别 | 边界与使用建议 |
| --- | --- |
| 工程术语和架构 | 种子资料不足以覆盖真实工程，需在项目中维护术语、模块归属和真实依赖，并按统一入口明确本次范围。 |
| 独立核验质量 | 模型可能遗漏来源、误读判据或选择不足的观察。对关键行为核对原承诺、实际证据与未完成项。 |
| 检查范围 | 编译或 UT 仅证明实际运行的检查，界面效果按相应动作及观察确认。精确要求执行具名 UT 清单时用单阶段专项的 `--test-target`。 |
| Profile 和设备能力 | 本版提供 `hmos-app` 和 `generic`；设备检查及安装取决于 profile 的实际能力、工程环境和真实用户授权。未提供的执行通道保留缺口。 |
| 内容比较 | 普通内容影响按当前 HEAD 与工作区；历史区间可显式传 `HARNESS_DIFF_BASE_REF`。实际检查仍依本次候选及对应输入。 |
| 写保护和协作 | 适配器的原生工具权限及守卫有实际覆盖范围。DSH 受管模式限制本次调用的文件范围与命令通道，受权构建、测试和外部普通进程仍按所在执行环境的权限运行。 |
| 本版实证范围 | 工程编译、局部审查、补测及实机验证入口已实现。四类自然语言请求尚未经过本次正式包的完整真实宿主验收；完整应用交付、多端及多 CU 全面验证尚未达成。具体产品仍按本次请求的实际验收交回。 |
| 旧需求升级 | 新版适用于新建需求。继续旧版 Feature 时，按用户选择保留记录、清理对应旧 Feature 并从原始需求重新发起。 |

可执行入口见 [Goal 手册](operations/goal-mode-runbook.md) 与 [统一入口](operations/project-entry.md)。

---

## 附录 · 关键文件索引

### 顶层入口

- [`../README.md`](../README.md) · framework 静态使用说明
- [`../skills/README.md`](../skills/README.md) · Skill 索引
- [`../MIGRATION.md`](../MIGRATION.md) · 升级与迁移说明
- 正式发布说明随版本单独提供。

### 核心 SSOT（实例工程侧）

- `framework.config.json` · 架构 DSL + `project_profile` + 路径 + adapter + 工具链
- `doc/architecture.md` · 架构级契约文档
- `doc/module-catalog.yaml` · 模块画像 SSOT
- `doc/glossary.yaml` · 业务术语 SSOT
- `doc/extensions/` · 可选实例扩展（宿主登记及各插件的清单与资源）

### Skill 正文

- [`../skills/project/framework-init/SKILL.md`](../skills/project/framework-init/SKILL.md)
- [`../skills/project/extension/SKILL.md`](../skills/project/extension/SKILL.md)
- [`../skills/project/catalog-bootstrap/SKILL.md`](../skills/project/catalog-bootstrap/SKILL.md)
- [`../skills/project/component-design/SKILL.md`](../skills/project/component-design/SKILL.md)
- [`../skills/project/goal-mode/SKILL.md`](../skills/project/goal-mode/SKILL.md)
- [`../skills/feature/coding/SKILL.md`](../skills/feature/coding/SKILL.md)
- [`../skills/feature/code-review/SKILL.md`](../skills/feature/code-review/SKILL.md)
- [`../skills/feature/business-ut/SKILL.md`](../skills/feature/business-ut/SKILL.md)
- [`../skills/feature/device-testing/SKILL.md`](../skills/feature/device-testing/SKILL.md)

### 规约与门禁

- [`../specs/phase-rules/`](../specs/phase-rules/) · **11** 份阶段规约 YAML（含 extensions / init / docs 等全局 phase）
- [`../harness/scripts/`](../harness/scripts/) · 脚本 Harness
- [`../harness/prompts/`](../harness/prompts/) · AI Harness prompt
- [`../skills/reference/agent-behavioral-principles.md`](../skills/reference/agent-behavioral-principles.md) · Karpathy 四原则 SSOT
- [`../profiles/README.md`](../profiles/README.md) · profile 宿主解耦说明

### 同目录深读

- [`concepts/terminology-guarding.md`](concepts/terminology-guarding.md) · 术语守门：为什么 catalog + glossary 比 RAG 更直打问题
- [`concepts/extensibility.md`](concepts/extensibility.md) · 四层扩展模型（framework → profile → workflow → extensions）
- [`concepts/acceptance-layering.md`](concepts/acceptance-layering.md) · acceptance `ut_layer` / `device_focus` 与 UT / 真机分工
- [`evolution/compat-protocol-v1.md`](evolution/compat-protocol-v1.md) · 存量 feature 升级过渡协议
- [`skills/business-ut.md`](skills/business-ut.md) · 业务测试方法、预期来源与实际执行结果
- [`profiles/hmos-app-harness-toolchain.md`](profiles/hmos-app-harness-toolchain.md) · hmos-app hvigor / hdc / Hylyre 能力链
- [`operations/harness-runbook.md`](operations/harness-runbook.md) · Harness（默认 **11** 项 phase / spec-driven DAG）的命令、报告、排错速查

---

## 历史维护记录（2026-09-03 · 3.0.0）

以下为 3.0.0 当时的执行与升级口径。3.1.0 的入口、独立证据和迁移以本篇现行章节及 [MIGRATION](../MIGRATION.md) 为准。

**3.0.0 当时新增/变更**：

- **人签放行通道全部关闭**：`confirmed_by` / `human_confirmed` / `visual-confirm` 等 confirmation receipt 只读可审计，不再影响 verdict、phase 推进或完成判定；停等 run 恢复时按当前机器事实重投影为责任阶段 repair / capability defer / 明确诊断——补签与 resume 都不能把 FAIL 改成 PASS。
- **Goal 单一运行时**：attended 与 detached 共用 `GoalPhaseRuntime`；新 run 须同时具备 `manifest.json` 与唯一 `run_created`，含 coding/ut 的链出生冻结 `manifest.run_base_sha`（write-once）；`run-control.json` 持有 epoch 与 owner，**不要删除或重置它来「解锁」**。
- **Skill 契约与保证等级**：`skills/feature/<skill>/contract.yaml` 声明 inputs/capabilities/produces/checks；`next.json` 是 `assess@1` 的投影不可手改；`depth` 家族删除，改用 `assurance` + `capability_resolutions`（summary 1.3）；verifier 按能力三态启用，投递改短 request JSON。
- **testing 执行通道**：顶层 `test-plan.md` 每条 TC 必须声明 `execution_channel`（`hylyre | visual | manual:<gap_class> | provider:<capability-id>`）；known manual gap / inactive provider 才是 `unsupported_gap`，其余非法 manual/provider 在跑机前失败；派生器无 skip 决策权；证据消费改 Hylyre StepResult v1 三轴（execution / verification / evidence）。
- **强制 UI kit 已撤销**：`profiles/hmos-app/ui-kit/**`、kit 目标目录配置、ui-spec `block` 字段与全部 `ui_kit_*` check 删除；selector 回归裸 ui-spec 节点 id；盲档结构地板改由「ui-spec P0 节点 → visual-parity → contracts.components → contracts.files」组件所有权链承接。
- **运行时与宿主 Git/hash 解耦**：不再生产 `framework_integrity` / 逐文件漂移结论，`integrity.drift_allowlist` 读取即忽略；宿主是不是 Git 仓、是否 clean 均不影响任何裁决；包 hash 仍由 `release:pack` / `release:verify` 与显式 updater 守住。
- **`docs/vendor/**` 不再进发布件**（vendor 交接材料，不参与运行）。

**3.0.0 当时沿用**：

- **Profile 解耦**：`project_profile` 下宿主实现包括 `harness/ut-host-impl.ts`、`harness/coding-host-rules.ts`、`hvigor-runner.ts`、`hdc-runner.ts` 等；根 `check-ut` / `check-coding` / `check-device-request` 经 **`capability-registry.ts`** 调度，generic profile 可 SKIP。
- **Hylyre 真机**：device-testing `device_test.build` / `install` / `run`；标准 feature + 即席 `_adhoc`（`npm run adhoc-device-test`）；报告默认 `doc/features/<feature>/testing/reports/<ts>/hylyre/`。
- **Agent 行为 + 探索**：[`agent-behavioral-principles.md`](../skills/reference/agent-behavioral-principles.md)；`context-exploration.md` schema **1.1.0**；`exploration_strategy` 复合评分 / subagent 默认路径。
- **确认 UX**：[`user-confirmation-ux.md`](../skills/reference/user-confirmation-ux.md) + registry schema 2.0；adapter **interaction-renderer** 统一注入。
- **reports 外置**：`paths.reports_dir_pattern` 默认 `doc/features/<feature>/<phase>/reports/`。
- **升级工具**：`merge-framework-config.mjs` 字段级补缺；`compat.yaml` + `npm run backfill:context` 过渡存量 feature。
- **Framework-init**：`framework.config.json` 在 **S3 执行** 落盘，须早于 `render-agents-md`；`render-agents-md.mjs` 为弱模型首选渲染路径。
- **acceptance 分层 SSOT**：`acceptance.yaml` 的 `ut_layer` + `device_focus`；`device-testing-todo.md` 已废弃。

---

## 一句话总结

Maison 通过统一入口、原始来源、适用检查和独立核验，让授权内的设计、施工、反馈与实际产品交付保持一致。

<!--
  last-synced: 3.1.0 (统一请求、独立核验、升级与现行能力边界)
  Skill 与中台文档路径变更后同步维护同步段落（doc_freshness）。
-->
