# Story Extension 使用指南

Story Extension 把同一份需求交给两类读者。业务人员从 Story 看懂用户会遇到什么，工程师依据已确认的需求、设计与验收条件开发和验证。

| 你要做什么 | 从哪里开始 |
|---|---|
| **正式版 1.9.9** | 搭配 Framework 3.0.0。安装和操作请读 [1.9.9 使用指南](https://github.com/sqsqsq/SimulatedWalletForHmos/blob/89c384b2f6e1c345f110a803c3ed583564ee8d7d/README.md)及 [1.9.9 发布说明](doc/release/1.9.9.md)。 |
| 查看 2.x 接入方法 | [使用与接入](doc/project/collaboration/2026-12-03-对外说明/Story-Extension-2.x-完整介绍.md) · [需求交付流程](doc/project/collaboration/2026-12-03-对外说明/需求交付流程.md)。**2.x 未发布。** [2.0.9 已冻结](doc/spec/2.0.9/00-版本范围.md)，2.0.10 正在适配，旧插件不能直接装入新的 Maison 发布件。 |
| 查找历史行为 | 按[版本规划](doc/spec/版本规划.md)找到对应提交。旧的 2.x 操作说明可在本仓用 `git show 2.0.9-frozen:README.md` 回查。 |

## 项目资料索引

| 读者要解决的问题 | 维护位置 |
|---|---|
| 全景图 | [总图 · 可放大](doc/project/maintenance/2026-12-18-全景图/DevOps交付全景.svg) · [按交付过程读四张局部图](doc/DevOps能力与架构全景.md#全景图) |
| 设计目标 | [项目目标和职责](doc/DevOps能力与架构全景.md#设计目标) · [2.0.10 本轮决定](doc/spec/2.0.10/draft/2026-12-17-从用户委托到真实交付的实现设计.md#入口决定) · [术语](GLOSSARY.md) |
| 软件实现设计 | [按问题查模块、接收者和验证证据](doc/plan/2.0.10/00-软件实现设计.md)（2.0.10 设计稿） |
| 评价标准 | [2.0.9 @59 原件，59 项](test/regression/extension-acceptance.md) · [2.0.10 迁移对照](doc/spec/2.0.10/draft/2026-12-17-项目资料与验收迁移.md#三评价标准如何迁不偷换结果)（尚未定版） |
| 当前做到哪里，有哪些实际限制 | [版本规划](doc/spec/版本规划.md) · [发布记录](doc/release/) · [诊断](doc/diagnosis/) |
| 为什么作出这些选择 | [演进记录](doc/EVOLUTION.md) · [维护经验](doc/LESSONS.md) · [历史归档](doc/archive/README.md) |
| 怎样向 Maison 对齐能力 | [给 Maison 作者的问题与复现](doc/project/collaboration/2026-12-18-Maison-3.1-交付协作/给Maison作者的DevOps接入问题与能力请求.md) · [当时的接入协议](doc/project/collaboration/2026-12-04-上游资料与接入协议/) · [现行原生协议](demo/framework/docs/evolution/extension-protocol-v1.md) |
| 如何分工和发行 | [共建方案](doc/project/collaboration/2026-10-20-Maison共建讨论/README.md) · [演进汇报](doc/project/collaboration/2026-10-15-Framework与Extension演进/README.md) · [协作资料](doc/project/collaboration/) |
| 查早期用户诉求、能力和方法 | [1.x 目标态](doc/project/maintenance/2026-12-15-1.x目标态.md) · [历版功能来源](doc/project/maintenance/2026-11-23-历版功能来源与待裁定清单.md) · [维护资料](doc/project/maintenance/) · [三版问卷](doc/project/survey/2026-11-01-问卷调查/) |

## 维护者入口

从[工程契约](AGENTS.md)看职责与交回要求。各版[需求规格](doc/spec/)写交付结果，[实施设计](doc/plan/)说明如何实现。验证看[测试规程](test/TEST.md)、[评价标准](test/regression/extension-acceptance.md)和[维护操作](doc/release/维护操作.md)。历史标准保留对应版本的评分与原判。

| 维护时要判断什么 | 入口 |
|---|---|
| 谁接需求、怎样交给写作者和工程师 | [设计议程](doc/spec/2.0.10/draft/2026-12-17-从用户委托到真实交付的实现设计.md) · [入口推演](doc/plan/2.0.10/2026-12-17-Maison入口与提示词实现推演.md) · [成文与知识](doc/plan/2.0.10/2026-12-17-业务稿与工程知识的交接设计.md) |
| 怎样保留人改、核对回传和验收 | [变更与验收设计](doc/plan/2.0.10/2026-12-18-变更保全与验收迁移设计.md) · [资料与标准迁移](doc/spec/2.0.10/draft/2026-12-17-项目资料与验收迁移.md) |
