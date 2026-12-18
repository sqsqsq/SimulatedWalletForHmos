# 旧视觉配置的迁移说明

此页用于理解已集成宿主上的旧设置。`spec.visual_handoff_enforcement`、`spec.ui_spec_enforcement`、`spec.visual_sources` 和 `coding.visual_parity_enforcement` 来自旧阶段视觉交接。新版初始化采用实际 profile 的工具配置。只要有权修改宿主配置，就可移除不再使用的旧视觉键，其余项目设置保留。

新版通过原请求读取用户参考图和可核验的界面要求。需要设计时，由独立方从真实来源形成可观察预期。本次候选在已授权设备或适用工具上核对，报告引用实际截图、控件树或结果。入口、升级范围和历史说明见 [迁移说明](../MIGRATION.md) 与 [项目入口](operations/project-entry.md)。
