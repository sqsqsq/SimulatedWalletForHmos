# AgentMaison

AgentMaison 帮助 AI 在你的工程里完成软件需求。你可以交给它一项功能，也可以只让它编译、审查代码、补测试或在设备上复现问题。

> 订单提交后网络超时，用户再点一次会生成两笔订单。请修复这个问题，保留重试入口，补上回归测试，并说明怎样确认最终只有一笔订单。

完整交付时，Maison 会让独立核验方对照你的原话检查修改后的实际行为。编译成功、按钮暂时变灰，都无法单独证明只有一笔订单。如果发现重复订单，具体操作和结果会交回作者返修。如果查不到订单记录，报告会指出这项验证缺了什么。

[一次需求如何交付](docs/overview.md) · [升级到 3.1.0](MIGRATION.md) · [文档导航](docs/README.md)

## 第一次接入

1. 将经过校验的 AgentMaison 发布 ZIP 解压到工程根目录。包里已包含 `framework/`，解压后应能看到 `framework/skills/` 和 `framework/harness/`。已有旧版时先按[升级指南](MIGRATION.md)处理。
2. 用 AI 客户端打开**工程根目录**，在对话中发送下面这句话。

   > 请阅读并执行 `framework/skills/project/framework-init/SKILL.md`，先说明将为这个工程生成或修改哪些文件。

3. 确认工程类型、客户端和写入范围。初始化会生成或更新 `framework.config.json`、`doc/` 下的项目资料和客户端入口。查看摘要中的依赖安装和项目检查结果。需要手动安装 Maison 运行依赖时，只在 `framework/harness/` 下执行 `npm install`。
4. 试着说“只编译工程，失败时给出第一处错误，不改代码”。核对返回的工程、命令和结果。

目前提供 `hmos-app` 和 `generic` 两种[工程配置](profiles/README.md)。工程配置决定可用的构建和测试能力，[客户端适配器](agents/README.md)决定怎样调用 Skill、怎样接续会话。项目自身的工具链需要另外准备。

如果想从命令行核对编译结果，在工程根目录执行下面的命令。将占位符替换为工程根目录的绝对路径。

```bash
cd framework/harness
npm run compile -- --project-root "<工程根目录绝对路径>" --json
```

## 按你需要的结果提问

通常可以直接说出目标、限制和验收方式。不同客户端对自然语言的识别有差异，选错入口时可以直接指定 Skill。

| 你可以这样说 | Skill | 应该看到的结果 |
|---|---|---|
| 先给我设计方案，暂时不要改代码 | `component-design` | 设计蓝图和可阅读的方案 |
| 实现这个需求，按附件中的交互逐项验证 | `goal-mode` | 实际改动、核验结果及未完成项 |
| 按原需求核验现有版本，只报告差距 | `goal-mode` 只核验 | 当前版本的证据、反例或缺口 |
| 只编译当前工程 | `coding` | 实际编译结果 |
| 只审查订单模块的重试逻辑 | `code-review` | 有位置和触发条件的审查意见 |
| 给这个函数补边界用例并运行 | `business-ut` | 用例改动和逐例运行结果 |
| 在测试机上重现这个问题并截图 | `device-testing` | 实际步骤、断言和界面原件 |

专项请求到指定的结果就结束。要让 Maison 接着修复并核验，请把目标和允许修改的范围一起说清楚。

从脚本驱动完整需求时，有人在场通过 `--next` 领取并实际运行返回的 `execute_command`，交回后按 `next_command` 继续。只有已签请求已在外部实际执行并取得原始结果，才在请求指定位置写入实际结果，并用返回的 `--report-result` 命令提交。无人值守用 `goal-runner --detach`。[运行与恢复](docs/operations/goal-mode-runbook.md)

## 接入团队自己的业务要求

用 `/extension install <本地包目录>` 选装独立分发的插件。例如，团队可以接入单据系统，约定哪些需求要附业务说明和图件。你仍然可以说“开发 AR-123”。需要写回外部系统时，另行明确授权和目标单据。[了解插件接入](docs/concepts/extensibility.md)

## 判断交付是否可用

完整需求从需求首页进入本次运行的 `goal-report.md`，查看每项要求的结论和引用的原件。专项任务看本次返回的报告路径。重点核对检查是否真正运行、测的是哪个版本、还有哪些场景没测到。

设备、账号、外部系统和执行权限由工程提供。缺少必要条件时，相应结果仍待核实。独立核验也可能遗漏问题。详见[能力边界](docs/overview.md#能力边界)。

## Profile skill asset protocol

维护工程模板时，按 [Skill 资产协议](skills/README.md#profile-skill-asset-protocol) 查找对应工程类型的资源。
