# `generic` · Skill `framework-init` profile addendum

适合没有专用 Profile 的工程。初始化只写平台名、工程名、客户端清单和默认路径，不写任何工具链设置，也不写 `architecture`。

- **源码位置**：模块卡、`src/`、`app/` 和工程根下的源码会自动识别。放在别处的（例如 `server/`），初始化结束时提示一次，用 `/catalog-bootstrap` 在模块卡里登记 `package_path` 并提交即可。
- **构建和测试**：本 Profile 不提供编译、单测和真机能力，对应阶段默认关闭。需要时由团队自己的 Profile 提供。
- **文档骨架**：做具体任务要写架构说明或模块卡时，取 `framework/profiles/generic/doc-skeletons/`。
- **个人设置**：只记录本机使用的客户端，不探测 DevEco。
