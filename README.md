# Story Extension 使用指南

Story Extension 把同一份需求交给两类读者。业务人员从 Story 看懂用户会遇到什么，工程师依据已确认的需求、设计与验收条件开发和验证。

| 你要做什么 | 从哪里开始 |
|---|---|
| **正式版 1.9.9** | 搭配 Framework 3.0.0。安装和操作请读 [1.9.9 使用指南](https://github.com/sqsqsq/SimulatedWalletForHmos/blob/89c384b2f6e1c345f110a803c3ed583564ee8d7d/README.md)及 [1.9.9 发布说明](doc/release/1.9.9.md)。 |
| 查看 2.x 接入方法 | [使用与接入](doc/project/collaboration/2026-12-03-对外说明/Story-Extension-2.x-完整介绍.md) · [需求交付流程](doc/project/collaboration/2026-12-03-对外说明/需求交付流程.md)。**2.x 未发布。** [2.0.9 已冻结](doc/spec/2.0.9/00-版本范围.md)，2.0.10 正在适配，旧插件不能直接装入新的 Maison 发布件。 |
| 查找历史行为 | 按[版本规划](doc/spec/版本规划.md)找到对应提交。旧的 2.x 操作说明可在本仓用 `git show 2.0.9-frozen:README.md` 回查。 |

## 项目资料索引

**先定交付，再沿两条线核对。** 设计目标说明消费模型在什么时候应当能做成什么。架构和软件实现说明怎样让它发生。评价标准独立回答怎样知道做到了。版本方案引用这四份文件，实测发现偏差时，按第一次出错的位置修正。

```mermaid
flowchart TD
    U["用户诉求与真实工作"] --> T["设计目标｜行为与产物"]
    T --> A["架构全景｜分工与依赖"]
    A --> I["软件实现设计｜接口与协作"]
    T --> C["评价标准｜判据与证据"]
    I --> P["需求方案｜沿用、调整与退出"]
    C -->|约定怎样辨别效果| P
    P --> R["实际消费｜选择、产物与成本"]
    R --> E["独立评价｜定位第一次偏离"]
    C --> E
    E -.->|生效或实现偏差| I
    E -.->|职责缺口| A
    classDef source fill:#e2f5ed,stroke:#207263,color:#163e38
    class T,C source
```

例如“审了几轮仍漏掉异常”。从[目标 B](doc/DevOps设计目标.md#goal-b) 和 [G](doc/DevOps设计目标.md#goal-g)核读者与作者各要做成什么。在[架构](doc/DevOps能力与架构全景.md#谁能退回哪一件)分清设计、稿件和工程各归谁改。按[软件实现](doc/project/maintenance/软件实现设计/03-模型任务装配与审查纠错.md#成稿怎么审)查哪份原件在何时交给谁、否决是否送回。最后用[标准](doc/DevOps评价标准.md#怎样评价模型流程与交互)区分首稿漏报与改稿新错。

只改装配就更新实现设计，改了责任边界同时改全景。用户期望有变，先修目标，再复核标准和两层设计。测试规程负责取证，不能以已有用例反推应交范围。

| 读者要解决的问题 | 维护位置 |
|---|---|
| 设计目标 | [功能、产物与消费模型行为](doc/DevOps设计目标.md) |
| 架构设计 | [DevOps 能力与架构全景](doc/DevOps能力与架构全景.md) · [放大总图](doc/project/maintenance/2026-12-18-全景图/DevOps交付全景.svg) |
| 软件实现设计 | [主设计与分层](doc/DevOps软件实现设计.md) · [一次请求的文件调用表](doc/DevOps软件实现设计.md#从请求到交回的文件调用表) · [规格和实施方案怎样进到 CU](doc/DevOps软件实现设计.md#规格和实施方案怎样进到-cu) |
| 实现附录 | [01 从产物查脚本](doc/project/maintenance/软件实现设计/01-业务流程与交付文件.md) · [02 从绑定查接收者](doc/project/maintenance/软件实现设计/02-插件装配与知识文件.md) · [03 从误判查指令和同单纠正](doc/project/maintenance/软件实现设计/03-模型任务装配与审查纠错.md) |
| 评价标准 | [Story 十章](doc/DevOps评价标准.md#b2-完整业务与用户旅程) · [Spec 和 Plan](doc/DevOps评价标准.md#四工程规格与实施方案的内容标准) · [图文与阅读质量](doc/DevOps评价标准.md#图文与阅读质量) · [模型行为与三轴评价](doc/DevOps评价标准.md#二判定与证据) |
| 当前做到哪里，有哪些实际限制 | [版本规划](doc/spec/版本规划.md) · [发布记录](doc/release/) · [诊断](doc/diagnosis/) |
| 为什么作出这些选择 | [演进记录](doc/EVOLUTION.md) · [维护经验](doc/LESSONS.md) · [历史归档](doc/archive/README.md) |
| 怎样向 Maison 对齐能力 | [给 Maison 作者的三项能力请求与图源写入确认](doc/project/collaboration/2026-12-18-Maison-3.1-交付协作/给Maison作者的DevOps接入问题与能力请求.md) · [当时的接入协议](doc/project/collaboration/2026-12-04-上游资料与接入协议/) · [现行原生协议](demo/framework/docs/evolution/extension-protocol-v1.md) |
| 如何分工和发行 | [共建方案](doc/project/collaboration/2026-10-20-Maison共建讨论/README.md) · [演进汇报](doc/project/collaboration/2026-10-15-Framework与Extension演进/README.md) · [协作资料](doc/project/collaboration/) |
| 查早期用户诉求、能力和方法 | [1.x 目标态](doc/project/maintenance/2026-12-15-1.x目标态.md) · [历版功能来源](doc/project/maintenance/2026-11-23-历版功能来源与待裁定清单.md) · [维护资料](doc/project/maintenance/) · [三版问卷](doc/project/survey/2026-11-01-问卷调查/) |

## 维护者入口

每份需求方案在确认前，先按[项目级核对](doc/DevOps软件实现设计.md#方案确认前)说明架构是否合理、现有实现是否生效、哪些需要调整。项目文件维护长期职责与判据。单次改动记在[需求规格](doc/spec/)与[本版改造专题](doc/plan/2.0.10/00-改造专题索引.md)。[维护契约](AGENTS.md)管工作分工，[测试规程](test/TEST.md)管取证与运行，[维护操作](doc/release/维护操作.md)管接入与发布。

| 维护时要判断什么 | 入口 |
|---|---|
| 谁接需求、怎样交给写作者和工程师 | [设计议程](doc/spec/2.0.10/draft/2026-12-17-从用户委托到真实交付的实现设计.md) · [入口推演](doc/plan/2.0.10/2026-12-17-Maison入口与提示词实现推演.md) · [成文与知识](doc/plan/2.0.10/2026-12-17-业务稿与工程知识的交接设计.md) |
| 怎样保留人改、核对回传和验收 | [变更与验收设计](doc/plan/2.0.10/2026-12-18-变更保全与验收迁移设计.md) · [资料与标准迁移](doc/spec/2.0.10/draft/2026-12-17-项目资料与验收迁移.md) |
