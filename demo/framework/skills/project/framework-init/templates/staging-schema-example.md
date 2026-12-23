# 逐项执行用的两个 JSON（S2 → S3）

只在逐项控制、自定义目录、架构约束，或用户自己提供文档内容时使用。其它情况直接用 `--execute --smart-auto`，不产生外部临时文件。

## 1. 生成骨架

```bash
cd framework/harness && npx ts-node scripts/init-orchestrate.ts \
  --scope project --project-root <repo-root> \
  --emit-staging-template --materialized-adapters <客户端,…> [--profile <平台>]
```

stdout 是 `{ "decision": {...}, "context": {...} }`，分别存成 `decision.json` 和 `context.json`，放进 OS 临时目录 `<tmpdir>/framework-init-<stamp>/`。平台、工程名和已有配置已经填好，每个任务的动作也按 S1 的默认动作填好，只改要改的地方。

## 2. decision.json

```json
{
  "schema_version": "1.0",
  "scope": "project",
  "decision_mode": "smart",
  "plan_generated_at": "<S1 InitTaskPlan.generated_at>",
  "materialized_adapters": ["claude"],
  "tasks": [
    { "task_id": "ensure-config", "action": "run" },
    { "task_id": "write-architecture", "action": "skip" },
    { "task_id": "materialize-adapter:claude", "action": "run" }
  ]
}
```

- `materialized_adapters` 必须非空，并和 `context.json` 里的一致。
- 动作只能取该任务 `allowed_actions` 里的值：新内容是 `run` / `skip`，已有文件是 `overwrite` / `keep`。

## 3. context.json

```json
{
  "materializedAdapters": ["claude"],
  "configWritePayload": {
    "project_name": "<工程名>",
    "project_profile": { "name": "<平台>" },
    "materialized_adapters": ["claude"],
    "paths": { "features_dir": "docs/requirements" }
  }
}
```

- 已有配置时，`configWritePayload` 是磁盘配置的完整副本，直接在上面改，没改的字段原样保留。
- 能改的顶层字段：`project_name`、`project_profile`、`materialized_adapters`、`paths`、`architecture`、`project_scale`、`phases_disabled`、`spec`。改动其它字段会被拒绝，包括 `toolchain.preferredProduct`。
- 用户提供的文档内容放 `docWritePayload`：`architecture_md`、`module_catalog`、`glossary_yaml`、`glossary_seed`，按 `paths` 里的位置写。没给内容时已有文件保留不动。给了内容就先备份再换；目录是这一轮才改的、新位置又已有文件时同样保留。
- 不要写 `projectRoot`、`harnessRoot`、`plan`，它们由命令行给出。

## 4. 执行

```bash
cd framework/harness && npx ts-node scripts/init-orchestrate.ts \
  --scope project --project-root <repo-root> --execute \
  --decision-file <abs-temp-dir>/decision.json --context-file <abs-temp-dir>/context.json
```

两个文件都要用绝对路径，不能放在 `framework/harness` 里。执行完删除这个临时目录。
