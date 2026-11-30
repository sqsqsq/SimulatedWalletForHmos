# Framework Skills 索引

所有 Skill 均为 Markdown 正文；各 **agent adapter** 决定如何在实例根暴露入口（slash、技能跳板、仅全局说明文件等）。执行某阶段前请**完整阅读**对应 `framework/skills/<scope>/<skill-id>/SKILL.md` 及其引用的 template / reference。

机器可读索引 SSOT：[`skills.index.yaml`](skills.index.yaml)（由 `resolveSkillPath` 消费）。

## Skill 跳板与「单点真相」

当某 adapter 在实例根生成了指向本目录的轻量入口文件时，该文件**只作跳转**：完整规则、BLOCKER、harness 命令与 verifier 要求**一律**以 `framework/skills/<scope>/<skill-id>/SKILL.md`（及同目录 `prompts/`、`templates/`、`reference/`）为准。

- **禁止**在实例根跳板内扩写业务条款或堆叠多级链接，以免与正文 **双源分叉**（agent 只读跳板、漏闸门）。
- **各 adapter 的路径约定、选型建议、跳板守门细则** → 单独写在 [framework/agents/README.md](../agents/README.md)，本索引不赘述。

---

## 硬性前置

**[`framework-init`](project/framework-init/SKILL.md)** 是其它 Maison Skill 的项目就绪前置：实例根须先有有效的 `framework.config.json` 以及初始化约定的目录与入口文件（路径以配置中 `paths` 为准）。只有显式选择/调用 framework-init，或明确接入发布件、创建/补齐/迁移 config、集成新发布件后刷新 adapters 才进入该 Skill；Skill 名称/链接被动出现不触发。普通请求由主 Agent 按正常路径处理，不选择、不读取、不经过 framework-init。

**个人 setup**：无独立 skill 目录；各 feature phase 入口 `--ensure` 内联，SSOT 见 [`reference/personal-setup-gate.md`](reference/personal-setup-gate.md)。

**Harness 运行时前置（Tier_1）**：在 feature phase skill 中执行任何 `harness-runner` / `npx ts-node harness-runner.ts`、或在缺少 harness npm 依赖的前提下执行 `framework/harness/scripts/check-receipt.ts` 等脚本之前，须先满足 **[`reference/host-harness-readiness.md`](reference/host-harness-readiness.md)**（与 framework-init **S3 `harness-install`** 中 Tier_1 等价；init 流程仍须在 S3 **落地执行** `npm install`，而非仅阅读本文）。

**Shell cwd（类型 A 脚本）**：在 shell 中调用 `framework/harness/scripts/*.mjs` 或 `check-receipt.ts` 等独立脚本时，须遵守 **[`reference/harness-cli-cwd.md`](reference/harness-cli-cwd.md)**（尤其 `cd framework/harness && harness-runner` 之后不得在同一 shell 用 `framework/harness/scripts/...` 前缀）。

**用户确认 UX（reference）**：

| 文档 | 说明 |
|------|------|
| [reference/user-confirmation-ux.md](reference/user-confirmation-ux.md) | gate / enum / artifact 渐进增强 SSOT |
| [reference/confirmation-registry.yaml](reference/confirmation-registry.yaml) | 全库确认点登记 |
| [reference/host-harness-readiness.md](reference/host-harness-readiness.md) | harness npm 前置 |
| [reference/consumer-framework-boundary.md](reference/consumer-framework-boundary.md) | 消费者实例的 Maison 发布件边界与写保护 |

**贡献门禁**：修改 Skill 中任何用户确认步骤时，须先更新 `confirmation-registry.yaml`，Skill 正文只链 SSOT（≤10 行），并跑 `cd framework/harness && npm test`（含 `check-skills-confirmation-ux`；**源仓回归**；消费者侧 `npm test` = `check:global`）。

进入阶段 Skill 时还必须读取当前 `project_profile` 的 addendum：

```text
framework/profiles/<project_profile.name>/skills/<skill-id>/profile-addendum.md
```

通用 `SKILL.md` 只描述阶段流程、scope/trace/harness 闸门与中立产物契约；宿主语言、模块格式、编译/测试工具链、UI/设备细节由 profile addendum 与 profile capabilities 决定。

---

## Profile skill asset protocol

根目录 `framework/skills/**/SKILL.md`（及同树 `prompts/`）中可能出现占位引用：

```text
profile-skill-asset:<skill-id>/<asset_key>
```

含义：**不要**在根 SKILL 写死某个具体 `framework/profiles/<固定 profile 名>/...` 物理路径；按下列顺序解析为仓库内真实路径后再打开文件（`asset_key` 对应清单字段名，使用下划线命名，与当前 profile 的 `skills/skill-assets.yaml` 中 `assets` 表一致）：

1. 读取实例根 `framework.config.json > project_profile.name`（未声明时以 harness 加载时的兼容默认为准，见 [`framework/harness/config.ts`](../harness/config.ts)）。
2. 先读取 `paths.extension_dir`（默认 `doc/extensions`）下 manifest；若 `provides.skill_assets.<skill-id>.<asset_key>` 已声明，按 extension 根相对路径安全解析（与 extension loader 的 safeResolve 相同，不得逃出扩展根），该文件优先于 profile。已声明却不可读不能静默回退。
3. extension 未声明时，读取 `framework/profiles/<project_profile.name>/skills/skill-assets.yaml`，在 `assets.<skill-id>.<asset_key>` 取声明的路径：
   - 若以 `framework/` 开头 → 相对仓库根；
   - 否则 → 相对 `framework/profiles/<project_profile.name>/skills/<skill-id>/`。
4. 目标可以是文件或目录；打开前应用 `fs` / IDE 在该路径上解析。

> **解析失败**：如实报告具体清单/路径与读取错误；不能因工具超时猜测不存在，不能越过 extension 覆盖去读同名 profile 文件。可选的 component-design knowledge 使用根 Skill 的条件式文字协议：两份清单均未声明才是合法无资产，不在根 Skill 写必填占位引用。
>
> **解析失败兜底（弱模型 / 工具读超时）**：先明确确认 extension **没有声明这个 key**；若已取得 profile 清单声明的路径，但工具解析或读取超时，可手算 `framework/profiles/<project_profile.name>/skills/<skill-id>/<清单声明的相对路径>` 后直接打开；以 `framework/` 开头的声明仍相对仓库根。未取得声明不能猜路径，extension 已声明但损坏/不可读不能用此兜底静默回退 profile。
>
> **反模式（禁止）**：**不要**因为根 skill 树里恰好有同名 `templates/` 目录（如 `framework/skills/feature/spec/templates/` 下只有通用 `feature-card.md`），就去那里找 profile 资产——profile 模板/示例**只在** `framework/profiles/<profile>/skills/<skill-id>/` 下；根 skill 树的 `templates/` 仅放与 profile 无关的通用骨架（部分目录留有 `_PROFILE-ASSETS-NOT-HERE.md` 面包屑提示）。

脚本门禁：`framework/harness/scripts/check-docs.ts` 的 `profile_skill_assets_resolvable` 会校验 **清单存在**、**清单条目落盘**、**各 `profile-skill-asset:` 引用可在清单中解析且目标落盘**，以及 **各 `framework/skills/**/SKILL.md` 与 `prompts/*.md` 内不存在指向 `framework/skills` 树内缺失目标的相对 Markdown 链接**（不扫描 `templates/`、`reference/` 等示意文件，规则说明见 [`docs-rules.yaml`](../specs/phase-rules/docs-rules.yaml)）。

---

## 阶段列表（按 scope）

### project/ — 项目级（可增长，无序）

| Skill id | 路径 | 摘要 |
|----------|------|------|
| framework-init | [project/framework-init/SKILL.md](project/framework-init/SKILL.md) | 显式选择/调用，或明确接入发布件 / 创建/迁移 config / 刷新 adapters |
| catalog-bootstrap | [project/catalog-bootstrap/SKILL.md](project/catalog-bootstrap/SKILL.md) | `module-catalog.yaml` / `glossary.yaml` |
| code-graph | [project/code-graph/SKILL.md](project/code-graph/SKILL.md) | 模块 `code-graph.yaml` 建图、core 策展与 module-graph 漂移门禁 |
| conventions-bootstrap | [project/conventions-bootstrap/SKILL.md](project/conventions-bootstrap/SKILL.md) | 逐条确认策展可选工程惯例资产 |
| component-design | [project/component-design/SKILL.md](project/component-design/SKILL.md) | **创建或继续部件设计的唯一用户入口**（组织侧称 Story Design）：先消费统一前门判断；特别简单用直接能力；小型在同协议短蓝图完成四样内容、无 CU/独立质询/独立评审；完整设计沿来源 → 准入蓝图 → 按实际交付边界接受 canonical CU → readiness，明确映射由原 writer 复用/生成；局部请求按需结束 |
| change-unit-progression | [project/change-unit-progression/SKILL.md](project/change-unit-progression/SKILL.md) | 设计准备段（0 CU 合法入口）与 Change Unit 单并发连续推进 |
| component-closure | [project/component-closure/SKILL.md](project/component-closure/SKILL.md) | 从蓝图、CU、Feature completion 与既有证据机械派生部件闭环 |
| goal-mode | [project/goal-mode/SKILL.md](project/goal-mode/SKILL.md) | goal-runner 薄入口 |
| extension | [project/extension/SKILL.md](project/extension/SKILL.md) | 实例扩展 init/inspect/add/materialize/verify/adjust 与 M7 输入接缝 |

### feature/ — 需求级（管线顺序由 workflow DAG 决定）

| order | Skill id | 路径 | 摘要 |
|-------|----------|------|------|
| 10 | spec | [feature/spec/SKILL.md](feature/spec/SKILL.md) | spec.md、术语映射与 Scope |
| 20 | plan | [feature/plan/SKILL.md](feature/plan/SKILL.md) | plan.md、contracts |
| 30 | coding | [feature/coding/SKILL.md](feature/coding/SKILL.md) | profile 宿主代码落地 |
| 40 | code-review | [feature/code-review/SKILL.md](feature/code-review/SKILL.md) | 审查报告 |
| 50 | business-ut | [feature/business-ut/SKILL.md](feature/business-ut/SKILL.md) | DAG + profile UT |
| 60 | device-testing | [feature/device-testing/SKILL.md](feature/device-testing/SKILL.md) | 测试计划与报告 |

如需仅做可测性预检与 mock-plan（business-ut 的 Step 1.5/1.6），仍在 **`/business-ut`（Claude Code）或 `business-ut` 跳板（Cursor）** 入口启动，并在用户消息中明确「仅做到 Step 1.5/1.6 后暂停」；SSOT 仍为 business-ut 正文。

---

## Harness

门禁 runner 与脚本位于 [../harness/](../harness/)。默认 **spec-driven** workflow 下合法 phase、`requires` DAG、全局阶段无 `--feature` 等均以 [`../workflows/spec-driven.workflow.yaml`](../workflows/spec-driven.workflow.yaml) 为准；命令行与 CI 范式见 **[`../docs/operations/harness-runbook.md`](../docs/operations/harness-runbook.md)**。各 Skill 的「完成标准」仍以对应 SKILL.md 正文为准。
