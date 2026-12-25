# Story Extension 使用指南

DevOps 是 Maison 的可选 Story Extension。它帮助 Agent 在选方案前取得材料、企业要求和项目事实。工程人员据正式决定实施与验收。需要 Story 时，业务人员还能用同一份依据读懂变化、例外和下一步。免写稿也能使用取材和知识能力。

| 你要做什么 | 从哪里开始 |
|---|---|
| **正式版 1.9.9** | 搭配 Framework 3.0.0。安装和操作请读 [1.9.9 使用指南](https://github.com/sqsqsq/SimulatedWalletForHmos/blob/89c384b2f6e1c345f110a803c3ed583564ee8d7d/README.md)及 [1.9.9 发布说明](doc/release/1.9.9.md)。 |
| **2.x 适配（未发布）** | 在 `story-2.0` 分支，配套 Maison 3.1.0。先查[环境与可用范围](doc/project/collaboration/2026-12-03-对外说明/Story-Extension-2.x-完整介绍.md)，再按[交付流程](doc/project/collaboration/2026-12-03-对外说明/需求交付流程.md)区分取材、开发、初稿和归档。 |
| **3.0 开发中** | `story` 面向 Maison 3.2.0。查[已确认的规格](doc/spec/3.0.0/2026-12-23-DevOps三层架构与需求交付.md)及[配套状态](doc/spec/版本规划.md#当前维护)。开发源是 3.0.0-rc.1，demo 和测试固定输入仍是 2.0.10-rc.8／Maison 3.1.0，不能据此判断 3.2.0 已接通。 |
| 接手在途工作 | 从[当前维护](doc/spec/版本规划.md#当前维护)找到最新授权、评审和交回。用[维护契约](AGENTS.md)核角色与可写范围。 |
| 查找历史行为 | 按[版本规划](doc/spec/版本规划.md)找到对应提交。旧的 2.x 操作说明可在本仓用 `git show 2.0.9-frozen:README.md` 回查。 |

## 三层怎样配合

| 使用者 | 提供或维护什么 | 实际例子 |
|---|---|---|
| 外网开发者 | 插件清单与 `base/`，含取材、知识查用、Story 十章、图文、审读和渠道交接方法 | 如何区分受理与最终成功，怎样设计指标、说明分母和去重 |
| 内网发行方 | 集成基础包，在同一插件内加 `adapters/`，随完整包交企业规则、公共知识和系统接入 | 哪些字段必须上报、哪些不得外发 |
| 目标工程 | 选择是否安装和启用，按需适配生成 `knowledge/`，自持私有配置、凭据和业务资产 | 本工程使用哪个 SDK、哪个回调可用、封装是否已自动发送 |

按 3.0 目标，宿主可只用基础包办理本地事务。启用完整包后，首个适用请求就要取得强制政策判断，选择稍后适配仍可工作。升级遇到已有关闭值时保留并说明冲突。见[安装与升级](doc/release/维护操作.md#3-维护者本地安装与适配接续入口)及[双来源知识](doc/DevOps能力与架构全景.md#知识从哪里进入落在哪里)。

## 项目资料索引

**[打开交付判断图](doc/project/maintenance/交付判断图.html)**　下载后可离线切换条件。它用同一项工作演示哪些部分可以继续、哪些需要补证。只需核对单个结论，可直接查下表。

先找用户期待的结果，再分别查实现和验收。


```mermaid
flowchart TD
    U["用户诉求与真实工作"] --> T["设计目标｜行为与产物"]
    T --> A["架构全景｜分工与依赖"]
    A --> I["软件实现设计｜接口与协作"]
    T --> C["评价标准｜判据与证据"]
    I --> P["需求方案｜取舍与替换"]
    C -->|约定怎样辨别效果| P
    P --> R["实际选择、产物与成本"]
    R --> E["独立评价｜定位第一次偏离"]
    C --> E
    E -.->|生效或实现偏差| I
    E -.->|职责缺口| A
    classDef source fill:#e2f5ed,stroke:#207263,color:#163e38
    class T,C source
```

**新会话从[当前维护](doc/spec/版本规划.md#当前维护)找到唯一在办需求。** 先用用户结果确定要查的职责，再沿本次进入的模块读到第一个实际接收者。以补料为例，几份资料分别回答以下问题。

| 谁在做什么决定 | 怎样用资料 | 什么会改变决定 |
|---|---|---|
| 设计者定范围 | 从[原始要求](doc/DevOps原始诉求.md)和[目标 A](doc/DevOps设计目标.md#goal-a)识别办理需求单与无单直改的差别 | 按单先确认范围、核实到件再判档。原话已说明范围时直接办理，无单微改不凭空建单 |
| 设计者定交接 | 从[架构分工](doc/DevOps能力与架构全景.md#本次委托走到哪里)定位主会话，再看[调用](doc/DevOps软件实现设计.md#独立操作的调用与回件)和[首次输入](doc/project/maintenance/软件实现设计/模型任务设计.md#最终交给模型的任务由什么组成) | 只给后置作者补料说明，主会话可能已经分析了错误的版本。先改实际选路处 |
| 实现者接手 | 用当次规格和负责步骤定位现有源码，再从安装后的项目入口和真实权限走一次 | 开关未选、给错角色、文件换版分别处理。旧逻辑承担的用途在接收端有据才退出 |
| 评审者独立判断 | 先用[A5](doc/DevOps评价标准.md#a5-材料充分性)建立预期，再对照首次决定、正式接收与未证部分 | 预填分类跳过了用户首次选择，只能说明后段。换成已答复、不补和只取件，判断能否适时停止 |

原话与有效裁定决定目标，目标决定分工与判据。接口变化修实现设计，投递变化修任务设计，版本方案只写本次差距、替换和验证。测试规程负责取证。历史回件用来解释曾经漏判的原因，不作为另一个执行入口。

| 读者要解决的问题 | 维护位置 |
|---|---|
| 用户的原始要求 | [原话、补充和演变](doc/DevOps原始诉求.md)。按对象与时间查证，有冲突时以最近的明确决定为准，整理意见不自动成为要求 |
| 设计目标 | [功能、产物与消费模型行为](doc/DevOps设计目标.md) |
| 架构设计 | [DevOps 能力与架构全景](doc/DevOps能力与架构全景.md) · [放大总图](doc/project/maintenance/2026-12-18-全景图/DevOps交付全景.svg) |
| 软件实现设计 | [目标目录](doc/DevOps软件实现设计.md#目标目录) · [分层与业务对象](doc/DevOps软件实现设计.md#运行结构) · [按流程查接口](doc/DevOps软件实现设计.md#从请求到交回的文件调用表) · [模型任务详设](doc/project/maintenance/软件实现设计/模型任务设计.md) · [24 项事故逐项推演](doc/project/maintenance/2026-12-18-24项事故反事实推演.md) |
| 知识怎样进入需求和工程 | [规格与方案的实际载体](doc/DevOps软件实现设计.md#规格和实施方案怎样进到-cu) · [看到、理解、应用、传递](doc/DevOps软件实现设计.md#同一条知识如何穿过各角色) |
| 设计基础和跨功能退化 | [总体复核与取舍](doc/project/maintenance/Maison-3.1-适配研究/2026-12-18-项目设计基准复核.md) · [跨功能设计基准](doc/DevOps软件实现设计.md#devops-能力之间怎样共同验收) · [签发组成](doc/project/maintenance/软件实现设计/模型任务设计.md#最终交给模型的任务由什么组成) · [同轮评价](doc/DevOps评价标准.md#怎样判断局部优化是否稳定) |
| 评价标准 | [Story 十章](doc/DevOps评价标准.md#b2-完整业务与用户旅程) · [Spec 和 Plan](doc/DevOps评价标准.md#四工程规格与实施方案的内容标准) · [图文与阅读质量](doc/DevOps评价标准.md#图文与阅读质量) · [模型行为与三轴评价](doc/DevOps评价标准.md#二判定与证据) |
| 当前做到哪里，有哪些实际限制 | [版本规划](doc/spec/版本规划.md) · [发布记录](doc/release/) · [诊断](doc/diagnosis/) |
| 为什么作出这些选择 | [演进记录](doc/EVOLUTION.md) · [维护经验](doc/LESSONS.md) · [历史归档](doc/archive/README.md) |
| 怎样向 Maison 对齐能力 | [3.2 目标与 3.1 现场](doc/DevOps软件实现设计.md#接口是否真的接通) · [Maison Issue 协作](doc/project/collaboration/Maison-Issue协作.md) · [3.1 的五项联验结论](doc/project/collaboration/2026-12-18-Maison-3.1-交付协作/给Maison作者的DevOps接入问题与能力请求.md) · [当时的接入协议](doc/project/collaboration/2026-12-04-上游资料与接入协议/) · [当前固定包协议](demo/framework/docs/evolution/extension-protocol-v1.md) |
| 如何分工和发行 | [组合包与宿主资产](doc/release/维护操作.md#73-内网交接) · [共建分工与版本线](doc/project/collaboration/2026-10-20-Maison共建讨论/README.md) · [演进汇报](doc/project/collaboration/2026-10-15-Framework与Extension演进/README.md) · [协作资料](doc/project/collaboration/) |
| 查早期用户诉求、能力和方法 | [1.x 目标态](doc/project/maintenance/2026-12-15-1.x目标态.md) · [历版功能来源](doc/project/maintenance/2026-11-23-历版功能来源与待裁定清单.md) · [维护资料](doc/project/maintenance/) · [三版问卷](doc/project/survey/2026-11-01-问卷调查/) |

## 维护者入口

从[八项维护工作](AGENTS.md#八项维护工作)选择本次要交的结果。设计者先定[关键决定](AGENTS.md#维护设计者)，实现者[核实真实路径](AGENTS.md#维护实现者)，评审者[独立判断](AGENTS.md#独立评审)。

| 现在要解决什么 | 在哪一步作决定 | 从哪里取证 |
|---|---|---|
| 需求说得很笼统，或双方对同一个词理解不同 | `start` 调查，`ask` 澄清 | [原始诉求](doc/DevOps原始诉求.md)、[术语](GLOSSARY.md)、[历史经验](doc/LESSONS.md) |
| 确定该交什么、谁负责和怎样验收 | `spec`、`plan` | [需求规格](doc/spec/)、[实施方案](doc/plan/)和[项目设计核对](doc/DevOps软件实现设计.md#方案确认前) |
| 接续工作、质疑方案或交回成果 | `exec`、`handback` | [当前任务与裁定](doc/spec/版本规划.md#当前维护)、[实际收件](tools/collaboration/README.md) |
| 判断能否通过、收口或发布 | `review`、`release` | [评价标准](doc/DevOps评价标准.md)、[测试规程](test/TEST.md)、[候选与发布](doc/release/维护操作.md#7-候选实装与发布) |

```mermaid
flowchart TB
    A["原委托与有效决定"] --> P["用户应得到什么"]
    B["目标、架构与评价标准"] --> P
    C["本次规格与方案"] --> Q{"对照预期<br/>最早在哪里偏离？"}
    P --> Q
    D["实际安装与接收结果"] --> Q
    Q -->|决定漏项| E["修需求、设计或方案"]
    Q -->|实现偏离| F["改出错的实现"]
    Q -->|验证失真| G["修验法，保留有效证据"]
    Q -->|等价可用| H["沿用成果"]
    E & F & G --> J["按权限修正<br/>复验原错和合法例外"]
    classDef expect fill:#e7f1ff,stroke:#3569ac,color:#15365c
    classDef keep fill:#e1f4e9,stroke:#28825a,color:#16452d
    class P,Q expect
    class H keep
```

按[项目依据](AGENTS.md#怎样使用项目依据)核事实。若只是说明过时，在写权内更新说明。缺证只暂停相关判断，缺权就把原件、影响和改法交给负责人。

| 需要进一步查证的事实 | 入口 |
|---|---|
| Maison 3.1 哪些能力已有、哪些待对接 | [适配研究](doc/project/maintenance/Maison-3.1-适配研究/README.md) · [入口与交付边界](doc/project/maintenance/Maison-3.1-适配研究/2026-12-17-需求入口与交付边界讨论.md) · [资料迁移与取证记录](doc/project/maintenance/Maison-3.1-适配研究/2026-12-17-资料迁移与取证记录.md) |
| 什么时候找 Carbon、DSH 或 Neon，怎样在原会话接回结果 | [跨宿主协作与收件](tools/collaboration/README.md) |
