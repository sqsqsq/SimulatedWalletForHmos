# AgentMaison 使用指南

初次接触 Maison，可以先看[一个重复下单问题如何从提出到复验](overview.md)。准备在自己的项目里试用时，按下面的任务找入口。

## 接入工程

| 我想做什么 | 从这里开始 |
|---|---|
| 第一次安装 | [接入步骤和第一条请求](../README.md#第一次接入) · [初始化 Skill](../skills/project/framework-init/SKILL.md) |
| 替换旧版，处理在途需求和插件 | [升级指南](../MIGRATION.md) |
| 了解客户端支持哪些入口 | [客户端适配器](../agents/README.md) |
| 确认编译、测试和设备能力 | [工程类型](../profiles/README.md) · [运行环境准备](../skills/reference/host-harness-readiness.md) |

## 提出需求和查看结果

| 你现在要做的事 | 对应说明 |
|---|---|
| 选一个合适的入口 | [自然语言示例](../README.md#按你需要的结果提问) · [项目请求规则](operations/project-entry.md) |
| 先出一份可讨论的设计 | [设计与蓝图](../skills/project/component-design/SKILL.md) |
| 完整交付、只核验、查看状态或接续中断的任务 | [Goal 运行手册](operations/goal-mode-runbook.md) |
| 单独审查代码、补测或运行设备用例 | [专项检查手册](operations/request-harness.md) |
| 判断哪些结果可以接收 | [阅读交付结论](overview.md#怎样判断完成) · [能力边界](overview.md#能力边界) |

## 接入团队工具和业务规则

先看[如何选择扩展方式](concepts/extensibility.md)。已有插件包时，直接查看[安装与管理](../skills/project/extension/SKILL.md)。需要开发插件时，参考[扩展接入协议](evolution/extension-protocol-v1.md)和[Story 宿主接入示例](operations/component-design-host-adaptation.md#7-story-类扩展的职责映射)。

## 维护自己的平台

团队要支持官方没有提供的平台，或统一构建内部使用的 Framework，从[新增平台](../profiles/README.md#新增平台)开始。开发在官方开发包里进行，不改业务工程里的 `framework/`。

## 深入了解

[执行架构](architecture.md)解释作者、工具、独立核验方和协调器各自负责什么。[Skill 索引](../skills/README.md)可用于查找具体操作和模板。[文档清单](DOC_INVENTORY.yaml)记录文档与实现的关联。
