# Framework（多 profile Skill + Harness）

本目录是**与具体业务解耦**的通用资产：阶段规则（`specs/phase-rules`）、全生命周期 Skill（`skills/`）、门禁脚本与 runner（`harness/`）、agent 适配插件（`agents/`）、以及初始化用的模板（`templates/`）。Maison 构建并校验 zip 发布件，业务工程将发布件解压到工程根的 `framework/` 后，用 **Framework 初始化 Skill** 在**实例工程根**生成 `framework.config.json`、`doc/` 骨架与 agent 路由文件。

---

## 能做什么

本版已实现工程编译、局部审查、补测和实机验证入口。四类自然语言请求尚未在本次正式包的真实宿主中完整验收，各客户端能否自动命中对应入口需按本次请求确认。完整应用交付、多端及多 CU 全面验证尚未达成。操作见[项目入口](docs/operations/project-entry.md)，职责和验证边界见[执行架构](docs/architecture.md#2-总图与执行循环)。

- **架构可配置**：外层/内层模块依赖、路径根目录等由实例根的 `framework.config.json` 声明，harness 从配置读取，不绑死某一种层数或层名。
- **按请求确定执行路径**。以下说明完整交付流程的现行入口。特别简单的修改直接用框架工具验证。进入设计的需求交付同版机器蓝图和八章人读稿。原请求和真实 CU 共用施工循环，由独立方对照原始承诺在当前候选上取证。反例和关闭条件交给本单元的原生作者。有人在场时用 `goal-mode-entry --next` 领取请求，实际运行返回的 `execute_command`，交回后按 `next_command` 继续。只有已签请求已在外部实际执行并取得原始结果，才用 `--report-result` 提交该结果。无人值守用 `goal-runner --detach`。专项 review、UT、testing 各按其请求终点结束。[升级后的旧需求处理](MIGRATION.md)
- **多 agent 入口**：通过 `framework/agents/<adapter>/` 插件，把同一套 Skill 按所选客户端约定暴露出来（slash、跳板、全局说明文件等）；**产品与路径对照仅限** [agents/README.md](agents/README.md)。
- **工程类型 profile（project_profile）**：与 adapter 正交，声明在实例根 `framework.config.json` 的 `project_profile`（默认 `hmos-app`）。每套模板位于 [profiles/](profiles/README.md)，可禁用整阶段 harness 或声明能力档位。

### 逻辑分层（目录角色）

不做物理 `framework/core/` 目录重组（避免海量路径字符串迁移）；顶层目录按**逻辑角色**划分如下：

| 目录 | 角色 | 说明 |
|------|------|------|
| `skills/`、`specs/`、`harness/`、`templates/`、`docs/` | **core** | 通用流程、规则、脚本与模板 |
| `profiles/` | **profile-plugin** | 宿主 toolchain / capability / overlay |
| `agents/` | **agent-plugin** | IDE 适配（slash / 跳板 / rules） |
| `workflows/` | **workflow**（可选） | phase DAG YAML，fork 自定义顺序 |
| 实例根 `doc/extensions/` | **instance-extension** | 宿主插件登记，包内 Skill、时点绑定、知识、hooks 和 MCP 产物声明 |

叠加顺序：**framework 默认 → profile → workflow → instance extensions**。详见 [docs/concepts/extensibility.md](docs/concepts/extensibility.md)。

使用 `/extension install` 从本地来源安装所需插件。包清单和资源位于 `doc/extensions/<插件ID>/`，宿主选择位于 `doc/extensions/manifest.yaml`。发布件带有时点表、适配示例和启停自测命令。Story 按实际规模（含微型）交付所需正文及配套成果；项目已采纳的规则可决定成文及独审义务，有独审要求时核当前完整成果，问题回原请求的责任方接续；明确授权同单归档时核实实际远端读回。[Extension 接入协议](docs/evolution/extension-protocol-v1.md) · [Story 宿主接入](docs/operations/component-design-host-adaptation.md#7-story-类扩展的职责映射) · [旧版扩展手工接入](MIGRATION.md#310-实例扩展按插件组织与手工接入)

### Profile 加载顺序

1. `framework.config.json > project_profile.name` 选择 active profile；缺失时兼容回退 `hmos-app`，并输出一次 advisory，提示通过 framework-init UPDATE 补字段。
2. `framework/profiles/<profile>/config-defaults.json` 为配置缺省来源；显式写在实例 `framework.config.json` 的字段不会被 defaults 覆盖。
3. 基础 phase rules 先从 `framework/specs/phase-rules/` 读取，再合并 active profile 的 `phase-rules-overlays/`。
4. 阶段 Skill 主体只保留通用流程；宿主语言、模块格式、toolchain 与 UI/测试细节从 `framework/profiles/<profile>/skills/<skill>/profile-addendum.md` 读取。
5. verifier prompt 先读取 `framework/harness/prompts/verify-<phase>.md`，再拼接 active profile 的 `harness/prompts/verify-<phase>.overlay.md`（若存在）。

---

## Profile skill asset protocol

根 `framework/skills/**/SKILL.md` 中的占位引用 `profile-skill-asset:<skill-id>/<asset_key>` 的**权威解析规则**见 **[`skills/README.md` 同名小节](skills/README.md#profile-skill-asset-protocol)**（单一真相，勿在本文件重复声明路径）。要点：清单 `framework/profiles/<project_profile.name>/skills/skill-assets.yaml` 是 asset 键与相对路径的**唯一声明**；**不要**在根 SKILL 写死 `framework/profiles/<固定 profile>/...`，也**不要**去 `framework/skills/feature/<skill>/templates/` 找 profile 资产——它们在 `framework/profiles/<profile>/skills/<skill>/templates/`。

> 本锚点存在仅为容错：历史上部分 SKILL 把协议链接误写成指向本文件，保留此小节可让这些链接落到真实锚点；新链接请一律指向 `skills/README.md#profile-skill-asset-protocol`。

---

## 如何引入到其它工程

本 framework 通过 **`project_profile`** 区分宿主能力（默认多为 `hmos-app`）；具体 profile 含义见 [文档：profiles](profiles/README.md)。

从 Maison 发布渠道取得同批 `framework-<semver>.zip` 与 `framework-<semver>.manifest.json`，核对 ZIP 摘要、包内 manifest 摘要及来源提交。新接入或升级均将 ZIP 解压到工程根（ZIP 自带顶层 `framework/`）；升级先备份并移出旧 `framework/`，再执行 framework-init UPDATE。版本号相同也按此更新。[同版本身份核对](MIGRATION.md#同版本更新及身份核对)

然后在当前工程所使用的 **AI coding agent** 里触发 **Framework 初始化**（见下一节）。初始化会在**实例根**写出配置与文档骨架，不会把宿主 add/stage/commit 作为 Maison 前置条件。

---

## 初始化入口（framework-init）

**不要**指望单独一个 CLI 脚本替代交互——标准入口是 Skill：

- 正文：[framework/skills/project/framework-init/SKILL.md](skills/project/framework-init/SKILL.md)
- 典型触发方式因 adapter 而异：slash、技能列表、或直接要求按该 Skill 执行；参见 [agents/README.md](agents/README.md)。

初始化会（在用户确认后）写出 `framework.config.json`、`doc/` 骨架、由各 adapter 声明的实例根入口与路由文件等。**具体文件名与目录**只对齐「当前选中的 `adapter_name`」，一覧见 [agents/README.md](agents/README.md)。完成后应按 Skill 指引跑 harness：**按需** `--phase extensions`、`--phase init --adapter <name>`（接入/升级时）、以及全局 `catalog` / `glossary` / `docs` 校验骨架与文档清单。

只做设计用 `component-design`，完整交付流程用 `goal-mode`，本版尚未取得完整应用交付验收。工程编译及已知局部实现用 `coding`，审查、业务 UT 和真机分别用 `code-review`、`business-ut` 和 `device-testing`。框架升级后从原始来源发起新需求。[项目入口](docs/operations/project-entry.md)

**重要**：未跑完 `framework-init` 前，不要执行 catalog-bootstrap … device-testing phase skills；各 Skill 正文开头也写了此前置声明。

---

## 如何告诉 AI 执行初始化 Skill（移植到新工程时必看）

把 `framework/` 移植到新工程后，agent **是否认得**「初始化 Skill」取决于实例根是否已经由 **framework-init** 写出全局入口与其它路由——不同 adapter 的**具体文件名与触发方式**见 [agents/README.md](agents/README.md)。下面按「有没有已完成过一次 init」分两场景（与具体品牌无关）。

### 场景一：工程里已有 `framework/` **且** 实例根已存在由 init 下发的全局入口

任选其一触发即可：

1. **若当前 adapter 提供 slash**：使用其已为 `framework-init` 注册的 slash（模板由 framework-init 下发；名称以 adapter 为准）。
2. **自然语言触发**：
   - 「请执行 framework-init skill」
   - 「按 `framework/skills/project/framework-init/SKILL.md` 接入 framework」
   - 全局入口中的 Skill 路由表已指向 framework-init 时，上述说法通常可被遵守全局约束的 agent 解析。

### 场景二：全新工程——只有 `framework/` 子目录，**尚未**跑过 framework-init

此时 agent 往往**没有**实例根全局指令，必须用**完整路径**显式引导到 framework-init：

```text
请完整读一遍 framework/skills/project/framework-init/SKILL.md，然后按里面的 S1 → S4 严格执行，把这个工程的 framework 初始化跑完。不要省略任何步骤，遇到需要我确认的事情停下来问我。
```

要点：
- **必须给完整路径**，不要让 agent 自己猜。
- 强调「完整读一遍」+「严格按步骤」，防止弱模型只扫开头就动手。
- 强调「需要确认就停下来」，契合 framework-init S2 的 registry 确认设计（`init.materialized_adapters` 多选是 BLOCKER；generic 默认 bundle 由 template 写入，非标 bundle 根须手动编辑 config 后重跑）。

跑完 S1～S4 后，实例根会生成由**物化 adapter 清单** 约定的入口与路由文件（路径见 [agents/README.md](agents/README.md)），以后再进这个工程就回到**场景一**。

### 场景三：连 `framework/` 子目录都没有

按 framework-init S1.1 的规定，先从 Maison 发布渠道取得已验证发布件并解压到工程根，确认 `framework/harness/harness-runner.ts` 存在。然后回到**场景二**的引导语。若发布件缺失，framework-init 会停下提示先完成发布件集成，不会凭空创建 framework 树。

### 万能引导语（三种场景通用）

未来移植到其它工程时，下面这段话可以**直接贴给 AI**，不论当前工程有没有 framework、有没有全局入口文件都适用：

```text
这个工程应已把 Maison 验证过的发布件解压到 framework/（如果没有，请先完成发布件集成再继续）。
请完整阅读 framework/skills/project/framework-init/SKILL.md，按里面的 S1 → S4 严格执行，
完成 framework 在本工程的初始化或升级。涉及架构 DSL、adapter 选择、产物路径等关键决策，
必须停下来让我确认，不要静默写入。
```

这一句话覆盖了：指明入口 SKILL → 规定执行模式 → 预留人工确认点；对任何能读仓库文件、遵守 Skill 约束的 agent 都适用。

---

## 已支持的 agent adapter

**唯一 SSOT**：[framework/agents/README.md](agents/README.md)（含对照表、路径、Layer 3 行为与扩展步骤）。本文件不复制各品牌差异，避免双源。

协议结构见 [framework/agents/adapter-schema.yaml](agents/adapter-schema.yaml)。

DeepSeek Harness 的物化入口与 Goal/headless 使用前提见
[Goal 运行手册](docs/operations/goal-mode-runbook.md#deepseek-harnessdsh)，包括受管执行、获准图片资源处理与本地模型配置。

---

## Harness 常用命令

在实例仓库中，于 `framework/harness` 目录运行项目全局检查。**首次进入前**（包括新克隆、换机器、CI）需先安装 npm 依赖——`framework/harness/` 的 `node_modules/` 与 `package-lock.json` 均不随框架分发（内网 registry 与外网不同，lock 文件本地生成更稳）：

```bash
cd framework/harness
npm install                   # 仅首次或 package.json 变更后执行（Tier_1 详见 framework/skills/reference/host-harness-readiness.md）
npx ts-node harness-runner.ts --list
npx ts-node harness-runner.ts --phase <项目检查>
```

初始化时由 framework-init S3（`harness-install` 任务）自动完成 `npm install`，此处仅作手动说明。工程编译可用 `npm run compile`；具名 review、UT、testing 按 [专项执行手册](docs/operations/request-harness.md) 指定本次请求、目标与权限。

**Framework 自身回归**。源码仓每轮开发、plan 收口和发布在仓根执行 `npm test`，完成一次 typecheck，并行运行所有 unit、profile、有效 fixture 和根工具测试。单例上限 30 秒，整轮上限 30 分钟。契约 fixture 分列在 [hmos-app](profiles/hmos-app/harness/tests/fixtures) 与 [generic](profiles/generic/harness/tests/fixtures)。本地可用 `npm test -- --filter <套件名>` 排错，筛选不写全量证明。消费者发布件的 `npm test` 仍运行 `check:global`。

`npm run candidate:build` 在稳定来源通过根全量，再校验和冒烟同一 zip，证据写入候选 sidecar。`candidate:promote` 核对原构建全量、同一 zip、consumer golden 和发布 plan 门禁。若缺少同源全量证明，重新构建候选。主干已进入下一版本时可用 `--source-root <保留来源>` 选择候选版本及对应发布门禁。详见[发布清单](docs/operations/release-checklist.md)。

catalog-bootstrap 的全局 phase（无 `--feature`）示例：

```bash
npx ts-node harness-runner.ts --phase catalog
npx ts-node harness-runner.ts --phase glossary
```

---

## Skill 索引

见 [framework/skills/README.md](skills/README.md)。

---

## 升级与迁移

见 [framework/MIGRATION.md](MIGRATION.md)。

---

## 贡献指南（framework 维护者）

1. 阶段规则、脚本与 Skill 的正文以本仓库 `framework/` 为 SSOT；合并前应用本仓库绑定的 `project_profile`（及至少一个代表性 feature）跑通关键 phase 的 harness 回归。
2. 新增 adapter：在 `framework/agents/<name>/` 增加目录与 `adapter.yaml`，遵守 `adapter-schema.yaml`；并更新 `agents/README.md` 中的列表与说明。
3. 元服务（`atomic_service`）等扩展位见 `framework/docs/atomic-service-roadmap.md`，避免在通用规则里硬编码单一场景假设。
