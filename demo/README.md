# SimulatedWalletForHmos

本仓库具有**双重身份**：

1. **HarmonyOS 钱包应用工程** — 可编译运行，含 `01-Product/`、`02-Feature/` 等模块与 `doc/` 下的业务文档。需求阶段回执保存在 `doc/features/<feature>/<phase>/`，阶段报告保存在该阶段的 `reports/` 子目录。路径以[工程配置](framework.config.json)为准。
2. **Story Extension 的消费工程** — 仓内 `framework/` 是 AgentMaison Framework 发布件。在工程根打开 AI 会话，用 `/story help` 查看已装插件的用法。入口见 [Story Skill](doc/extensions/devops/base/skills/story/SKILL.md)，版本见[插件清单](doc/extensions/devops/manifest.yaml)，可能是待验收的候选版。

---

## 新克隆后

在 AI agent 中接入或更新 framework 配置：执行 **`/framework-init`**（或阅读 [framework/skills/project/framework-init/SKILL.md](framework/skills/project/framework-init/SKILL.md)）。

仅从维护仓 checkout 使用本目录的维护者可查阅[维护环境准备](../doc/release/维护操作.md#1-维护环境准备)恢复 Demo 依赖。

---

## 文档与约束入口

- 本实例全局指令（Claude Code）：[CLAUDE.md](CLAUDE.md)
- 架构与模块 SSOT：`doc/architecture.md`、`doc/module-catalog.yaml`、`doc/glossary.yaml`
- Framework Harness 操作：[Harness Runbook](framework/docs/operations/harness-runbook.md)
- 框架静态使用说明：[framework/README.md](framework/README.md)
- 框架升级与迁移：[framework/MIGRATION.md](framework/MIGRATION.md)

---

## Skill 索引

见 [framework/skills/README.md](framework/skills/README.md)。
