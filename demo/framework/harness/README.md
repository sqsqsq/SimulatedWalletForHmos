# harness

Framework phase harness — scripts、fixture 回归与 profile-aware runner。

## 安装

```bash
cd framework/harness && npm install
```

消费者实例仅在 `framework/harness` 下安装；勿在宿主工程根安装 framework runtime。源码仓开发在仓根运行 `npm run harness:install`，或在源码仓的 `harness/` 下安装。

## 常用命令

| 命令 | 说明 |
|------|------|
| 源码仓根目录 `npm test` | 一次 typecheck，并行运行全部 unit、profile、有效 fixture 和根工具测试 |
| 源码仓根目录 `npm test -- --filter <套件名>` | 本地按套件名的字面子串排错，零命中报错 |
| 源码仓根目录 `npm test -- --profile <平台>` | 该平台目录下的全部单测和 fixture，不算全量 |
| `npm run compile -- --project-root <宿主根> --json` | 工程编译。`--architecture-only` 只核 `architecture` 声明的规则，没有声明时显示未启用 |
| `npm run check:review -- --project-root <宿主根> --target <文件> --prepare-request` | 准备具名审查 |
| `npm run check:ut -- --project-root <宿主根> --test-target <测试文件> --prepare-request` | 准备具名单测 |
| `npm run check:testing -- --project-root <宿主根> --target <项目内源码> --cases <项目内用例说明> --test-plan <项目内执行计划> --prepare-request` | 准备具名真机检查 |
| `npm run goal -- --project-root <宿主根> --feature <请求标识> --requirement-file <原需求> --detach` | 从原请求开始无人值守交付 |
| `npm run check:global` | catalog + glossary + docs |

每例从准备到清理最多 30 秒，整轮最多 30 分钟。开发验收使用无筛选的根命令，报告写入 `harness/reports/test-run/full.json`。`slowestCases` 列出最慢前 30 例，`additionalCasesOver10s` 补列其余超过 10 秒的用例。10 秒是排查阈值，单例硬限仍为 30 秒。消费者发布件的 `framework/harness` 下，`npm test` 运行 `check:global`。开发期 plan、goal 或 OpenSpec 纯文字改动使用相应校验及 diff/LF 检查。

具名检查使用返回的项目相对 `request_file` 和报告目录执行。已有 Goal 沿原运行的 `--next` 或 `--resume` 续接。详细参数见[专项 harness](../docs/operations/request-harness.md)与 [Goal 手册](../docs/operations/goal-mode-runbook.md)。
