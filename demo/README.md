# SimulatedWalletForHmos

本仓库具有**双重身份**：

1. **HarmonyOS 钱包应用工程** — 可编译运行，含 `01-Product/`、`02-Feature/` 等模块与业务文档（`doc/`，其中 `doc/features/<feature>/` 扁平归档该 feature 的全部产物：PRD / design / contracts / acceptance / review-report / test-plan 等）。
2. **`framework/` 通用框架的宿主仓库** — `framework/` 目录为可单独拆出、供其它工程以 **git submodule** 复用的 Skill + Harness + phase-rules + agent adapters；说明见 [framework/README.md](framework/README.md)。

---

## 新克隆后

若使用 submodule 拉取：

```bash
git submodule update --init --recursive
```

在 AI agent 中接入或更新 framework 配置：执行 **`/framework-init`**（或阅读 [framework/skills/project/framework-init/SKILL.md](framework/skills/project/framework-init/SKILL.md)）。

---

## 文档与约束入口

- 本实例全局指令（Claude Code）：[CLAUDE.md](CLAUDE.md)
- 架构与模块 SSOT：`doc/architecture.md`、`doc/module-catalog.yaml`、`doc/glossary.yaml`
- Harness 全链路说明：[doc/Harness全链路验证说明.md](doc/Harness全链路验证说明.md)
- 框架静态使用说明：[framework/README.md](framework/README.md)
- 框架升级与迁移：[framework/MIGRATION.md](framework/MIGRATION.md)

---

## Skill 索引

见 [framework/skills/README.md](framework/skills/README.md)。
