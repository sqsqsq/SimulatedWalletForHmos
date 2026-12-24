> [!WARNING]
> **[已废弃 · 2026-11-29 早期 `4656115d` 历史缺口记录]** 三项均已解决或改口径归入 [Maison契约与问题历史归档](../collaboration/Maison契约与问题历史归档.md)，不作为现行问题依据。

# AgentMaison 3.1.0 接入 `devops` 扩展包的具体问题清单

**2026-11-30 接入更新。** 下文保留 4656115d 的历史复现。70249c20 支持 provides.skills 的 ID 到包内路径映射；DevOps 的四个 base/skills 入口已实测可用。旧桥改为按冲突文件核对并显式覆盖，默认保留；不带 host 的旧知识根仍需处理。安装后可自动执行清单声明的 activation 命令，DevOps 的完整模型适配仍由 /story adapt 发起。见[当前协议](../../../demo/framework/docs/evolution/extension-protocol-v1.md)与[本次隔离核验](../../../output/evidence/maison-70249-devops/README.md)。


> **核对基线**：`https://github.com/sqsqsq/agent-maison.git` `origin/main` = `4656115d6c950bc51ea45cb11c98ed8ae5a6bff7`（`2026-11-29 10:39:44 -0500`；相对 `56f83898` 新增 7 个提交均未触及扩展加载与桥物化代码）。  
> **前提**：假设 `devops` 扩展包本身是完全正常的 2.0 发行包（顶层 `manifest.yaml` `kind: plugin` + `base/` 目录）。

---

## 0. 已实测跑通的部分

按以下正常接入流程在隔离目标仓实测：
1. 发布正常的 `devops` 扩展包（含 `manifest.yaml` 与 `base/`）；
2. 目标仓首次接入时，人工清理 `doc/extensions/` 下除 `knowledge/` 以外的旧文件，保留空 2.0 宿主清单 `doc/extensions/manifest.yaml`（`schema_version: "2.0"`、`kind: host`、`plugins: {}`），执行 `extension install <devops-pkg>`；
3. 目标仓执行 `/story adapt` 完成知识迁移与后续更新。

在 `4656115d` 上已实测通过：
- 步骤 2 中 `doc/extensions/knowledge/`（13 份知识）原样保留，`doc/extensions/manifest.yaml` 成功注册并使能 `devops` 与全部 25 项 `bindings`；
- `provides.phase_rules_overlays`（6 个阶段）与 25 项 `bindings` 中引用的 `base/...` 插件相对路径全部正常装载，0 报错。

---

## 1. 硬阻断一：`provides.skills` 不支持插件内子路径（`base/skills/<id>/SKILL.md`）

- **源码位置**：`harness/extension-loader.ts` 第 328 行（`loadPlugin`）
  ```ts
  if (provides.skills !== undefined) {
    if (!Array.isArray(provides.skills)) error('provides_skills', 'provides.skills 必须是字符串数组');
    else for (const skillId of new Set(provides.skills)) {
      try {
        if (typeof skillId !== 'string' || !SAFE_SKILL.test(skillId)) throw new Error(`非法 Skill ID：${String(skillId)}`);
        plugin.skills.push({ pluginId: id, skillId, absPath: existingFile(rootDir, `skills/${skillId}/SKILL.md`) });
      } catch (err) { error('skill_missing', (err as Error).message); }
    }
  }
  ```
- **问题说明**：
  - `devops` 扩展包采用 `manifest.yaml` + `base/`（外网通用机制包，升级整树替换）+ `adapters/`（内网环境对接）的分层目录结构，4 个 Skill 位于 `base/skills/{story,story-adaptation,story-knowledge,story-stats}/SKILL.md`。
  - 同一份 `manifest.yaml` 里，`provides.phase_rules_overlays` 与 `bindings.<id>.ref` 都支持填插件相对路径 `base/...`，**唯独 `provides.skills` 只能写字符串 ID 并硬编码查找插件根的 `skills/${skillId}/SKILL.md`**。
- **复现命令与实测结果**：
  ```bash
  npx ts-node scripts/extension.ts install <devops-pkg> --project-root <target> --json
  npx ts-node scripts/extension.ts verify --project-root <target> --json
  ```
  - `install` 虽然写入了全部 117 个文件并在 `doc/extensions/manifest.yaml` 注册使能了 `devops`，但因为 4 个 Skill 未加载，**各宿主桥 `filesWritten: []`（零物化）**；
  - `verify` 返回 `returncode = 1`，报 4 条 `skill_missing`：
    ```text
    devops：引用文件不可用：skills/story/SKILL.md
    devops：引用文件不可用：skills/story-adaptation/SKILL.md
    devops：引用文件不可用：skills/story-knowledge/SKILL.md
    devops：引用文件不可用：skills/story-stats/SKILL.md
    ```
- **期望 / 请确认**：
  - 支持在 `provides.skills` 中声明插件相对路径（例如支持 `{ id: story, path: base/skills/story/SKILL.md }` 或等价写法，省略路径时保持默认 `skills/<id>/SKILL.md`），并让 `loadPlugin`、`prepare-skill`、`emitInstanceSkillBridge` 与 `verify` 统一消费该路径；
  - 若 Maison 协议明确不打算支持 `provides.skills` 子路径、强制要求 Skill 必须直接放在插件根 `skills/<id>/SKILL.md`，也请明确告知，由我们评估调整 `devops` 包目录结构。

---

## 2. 硬阻断二：升级安装时无法自动替换 Maison 自己生成的旧 1.1 宿主桥，反而误判为 `ownership 标记损坏`

- **源码位置**：`harness/scripts/utils/instance-skill-bridge.ts` 第 106–123 行（`readOwnership`）及第 520–530 行（`emitInstanceSkillBridge`）。
- **现象**：旧 1.1 由 Maison 自己生成的桥文件（路径和文件名未变，例如 `.dsh/skills/story/SKILL.md`、`.opencode/skill/story/SKILL.md`）头部带有旧版受管标记：
  ```yaml
  # agent-maison:instance-extension-bridge {"kind":"skill_stub","adapter":"deepseek-harness","bridgeId":"story","sourceRel":"doc/extensions/base/skills/story/SKILL.md"}
  ```
  2.0 的 `readOwnership` 新增了对 `pluginId`、`skillId` 两个字段的必填校验，导致读取上述合法 1.1 桥时返回 `null`；随后 `emitInstanceSkillBridge` 看到文件包含 `# agent-maison:instance-extension-bridge ` 前缀，直接将其误判为 **`driftedFiles`（`ownership 标记损坏，保留不动`）**，拒绝替换桥正文，导致安装后入口仍指向旧的 `doc/extensions/base/skills/...`。
- **期望行为**：桥的文件名和路径并未变化，且该文件本身就是 Maison 1.x 生成的受管桥；安装 2.0 插件时，`emitInstanceSkillBridge` 应识别未遭人工修改的旧 1.1 受管桥并直接就地替换内容为 2.0 桥（同时继续保护真正的人工手写文件或被人工改过的桥），无需用户手工删除旧桥。

---

## 3. 可选优化（不阻塞接入）：`AGENTS.md` / `CLAUDE.md` 根导航

- **源码位置**：`harness/scripts/utils/template-renderer.ts` 第 173–175、200–201 行。
- **现象**：`provides.skills` 声明的手动 Skill 在已有宿主原生桥的情况下，仍会被全量渲染进 `AGENTS.md` / `CLAUDE.md` 的根级表格。如后续可支持按插件/Skill 选择是否写入根导航，可减少根上下文占用（当前不阻塞正常安装）。
