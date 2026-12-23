# Framework 工程初始化 Skill (`framework-init`)

## 适用性（先于任何 init 指令）

**进入条件**（[项目请求边界](../../../docs/operations/project-entry.md)）——只在下列事实之一成立时开始或继续 init：

1. 用户明确选择或调用 framework-init；
2. 用户明确要求首次接入 Maison 发布件；
3. 用户明确要求创建、补齐或迁移 `framework.config.json`；
4. 用户明确要求集成新发布件后刷新 config、adapters 或 materialized artifacts；
5. 当前对话已展示本项目、本发布件、本轮 `InitTaskPlan` 与 adapter 选项，且用户就该**尚未完成**的 S1 给出合法 plan/adapters 批准（裸 `计划=…；adapter=…` 不触发）。

命中 1–4 时直接进入 Tier_1 readiness→S1，**不再询问是否执行 init**；S3 仍须 S2 批准。用户明确取消时只终止当前尚未完成的 init，不产生 S3/报告；同一消息里的其它任务始终由主 Agent 负责。

**本 Skill 不是全局请求路由、preflight 或 public gate。** 不满足上述进入条件的请求由主 Agent 按正常路径处理，不选择、不读取、不经过本 Skill；本 Skill 也不解释、分类、命名或交还这些任务。「先完成 X，再执行 framework-init」由主 Agent 理解顺序——先完成 X，到明确 init 动作时才调用本 Skill。若本 Skill 已被客户端或模型加载而最新消息不满足上述任一进入条件：**立即停止本 Skill，零 init 副作用**——不运行 readiness、S1、planner、harness 或任何 init 工具；不生成、复述或链接 init 结果；不追问是否执行 init，也不要求换一种话术重新调用。

**结果只属于当前 turn（BLOCKER）**：S4 只证明其 `run_log` 中 `started_at`/`finished_at`/`project_root` 对应的那次 S3 run。用户发出下一条消息后，旧 `InitTaskPlan`、run-log、summary 与 S4 只是历史上下文；本 turn 未新建 S3 run/报告时，**禁止**宣称「本轮 init 已完成」、复述旧的 executed/skipped/failed 计数或把旧报告列为本轮产物。task title、历史 Skill 选择与 prior S4 都不自动续入 init。

## 前置声明

- **项目级 init**：在工程根生成或更新 `framework.config.json`、选定客户端的团队入口和必要的 `doc/` 骨架；**不写** `framework.local.json`。
- **个人设置**（本机用哪个客户端、开发工具路径、设备）由各阶段入口 `check-personal-setup.ts --json --ensure` 准备，见 [personal-setup-gate](../../reference/personal-setup-gate.md)。
- 执行前 **`<repo-root>/framework/harness/harness-runner.ts` 必须存在**。没有，或者要换成新的发布件，先做下面的「部署发布件」。
- 架构约束是可选的。用户没有提出时不写 `architecture`，也不为它提问。

## 概述

**只读探测 → 计划批准 → 确定性执行 → 结构化摘要**。能从工程读出来的不问，已经定过的沿用，内容相同的不写。只问 S1 `questions` 里列出的事，选项来自 [confirmation-registry.yaml](../../reference/confirmation-registry.yaml)，提问方式见 [user-confirmation-ux.md](../../reference/user-confirmation-ux.md)。产物写在工程根，不写回 `framework/` 本体。

| 用户要做的 | 走法 |
|------|------|
| 第一次接入 | 部署发布件 → readiness → S1–S4 |
| 换成新的发布件 | 部署发布件 → readiness → S1–S4，沿用已有平台、客户端、目录和自定义内容 |
| 改配置、增减客户端 | readiness → S1–S4 |
| 拉取了同事已经初始化的工程 | readiness → 个人设置，见「团队成员拉取工程后」 |
| 只更新插件 | 用 [`/extension`](../extension/SKILL.md)，不需要部署或初始化 |

---

## 部署发布件

发行方提供 ZIP 和同批的 `framework-<版本>.manifest.json`。查询新版本、下载和核对来源由发行方的工具负责，本 Skill 从拿到这两个文件开始。用户已经手工换好 `framework/` 时跳过本节。

1. 把 ZIP 解压到工程之外的一个**空目录**。
2. 从解压目录里运行，只看不写（只用 Node，不需要先装依赖）：

   ```bash
   node <解压目录>/framework/harness/scripts/init-deploy.mjs \
     --project-root <repo-root> --manifest <同批清单> --zip <发布件.zip>
   ```

3. 把输出里的版本、构建和替换范围告诉用户。输出列出旧目录里自己改过或多出来的文件时，说明它们会留在备份里、不会自动并回，等用户同意；没有这类文件，而用户已经要求部署的，直接继续。
4. 同一条命令加 `--execute`。

- 要不要替换看清单和实际内容，不看版本号。版本号相同但内容不同照样替换；内容一致就不动。
- 旧目录整个移到 `.framework-backup/<时间>/framework`。配置、客户端入口、需求资料和插件都不动，备份区里其它内容也不动。
- 退出码不是 0 就没有部署成功，原因在输出里。处理后再运行同一条命令；换到一半中断的，它会先把旧目录放回再重做。
- 完成后**另起进程**，用新目录里的脚本继续 readiness。放好 `framework/` 不等于初始化完成；后面哪一步失败，修好后从那一步重入，不用重新部署。

---

## 进入 S1 前：Tier_1 readiness（BLOCKER）

`npm install` 会写 `framework/harness/node_modules`，**不属于** S1 只读探测。依赖要求见 [host-harness-readiness.md](../../reference/host-harness-readiness.md) Tier_1。

```bash
cd framework/harness && node scripts/init-readiness.mjs
```

- `ok=true`：进入 S1，S3 不会再装一遍。
- `ok=false`：先说明缺什么，再用输出的 `recommended_cwd`、`recommended_executable`、`recommended_args` 安装，装完重跑本命令，`ok=true` 才继续。只装在 `framework/harness`，这是用户要求的初始化的一部分；用户只要预览时停在这里。
- `ok=false` 时**禁止**运行 `npx ts-node`。它会改用 npx 缓存，掩盖没装好的依赖。
- `npm install` 至少留 5 分钟。超时后重跑本命令看结果，不要假定失败。
- 工作目录规则见 [harness-cli-cwd.md](../../reference/harness-cli-cwd.md)。已经在 `framework/harness` 时不要再 `cd framework/harness`。

---

## S1. 探测（只读 · BLOCKER）

```bash
cd framework/harness && npx ts-node scripts/init-orchestrate.ts --scope project --project-root <repo-root>
```

解析 stdout **`InitTaskPlan` JSON**。这一步不写任何文件。报错时按原因定点修复再重跑；配置文件坏了就修配置，**禁止**当成新工程覆盖。

| 字段 | 内容 |
|------|------|
| `project_profile` / `project_name` | 本轮采用的平台和工程名，`source`、`reason` 是依据 |
| `profile_catalog` / `adapter_catalog` | 可选的平台和客户端，来自当前 `framework/` |
| `questions` | 必须由用户回答的事，空数组就是没有 |
| `changes` | 这一轮会改动的文件：`create`、`update`、`conflict`（默认保持原样，附差异）、`remove`（先备份再移除）。空数组就是已经一致 |
| `tasks` | S3 的任务、依赖和默认动作 |

- 平台依次取用户指定、已有配置、唯一命中的平台标志文件，都定不下来才问。工程名取用户指定、已有配置、平台元数据或 `package.json`，最后用根目录名，从不提问。
- 用户已经说过的直接带上，不反问：`--profile <平台>`、`--sub-variant <子型>`、`--project-name <名字>`、`--materialized-adapters <客户端,…>`。
- 平台或客户端还没定时 `changes` 是空的。有了答案，带上参数再探测一次。
- 定下平台后读 `framework/profiles/<平台>/skills/framework-init/profile-addendum.md`（若存在）。
- 没有 `framework.config.json` 就按新工程处理，**不从任何 SCM 历史、index、stash 或 ref 恢复**。不按目录名推断架构分层。

---

## S2. 计划批准（BLOCKER）

向用户说明：采用的平台、工程名和客户端及依据；`changes` 里会新建、更新、移除和保持原样的文件；`questions` 里的问题。只转述 S1 的结果，不编造。

### S2.1 什么算批准

- 用户这次要求的就是初始化或更新，改动没有超出它，`questions` 也没有待答的：说明之后直接执行。
- 第一次接入，或用户要先看再定：说明和问题合成**一次**确认，答完就执行，不再追加「是否进入 S3」。
- 用户只要预览：停在这里。看过计划不等于同意写入。
- 换平台、减客户端、启用或修改架构约束，用户没有提出就不做。

### S2.2 只问 `questions` 里列出的

| 问题 | 什么时候出现 | 答案怎么带回 |
|------|--------------|--------------|
| `init.project_profile` | 没有平台标志文件命中，或命中不止一个 | `--profile <平台>` |
| **`init.materialized_adapters`** | 团队还没有登记过客户端 | `--materialized-adapters <客户端,…>` |
| **`init.task_decision`** | 有文件和新版模板不同，也分不清有没有人改过 | 默认保持原样；用户同意替换的写进 `--overwrite <路径,…>` |

<!-- adapter-candidates:start -->
`init.materialized_adapters` 是多选，至少 1 项。**选项 = S1 `InitTaskPlan.adapter_catalog[]` 原样渲染**（`value` / `label` / `portable`；禁止写死成员名）。问的是团队要用哪些客户端，不从本机装了什么推断。已经登记过的沿用，不重复询问；用户要增减时，参数里给出完整的新清单。
- **Portable fallback**：`adapter_catalog.length` > `CURSOR_ASKQUESTION_MULTISELECT_MAX`（SSOT：`harness/scripts/utils/adapter-catalog.ts`；见 user-confirmation-ux §4.1）时以编号多选为主，`1..N` 对应 catalog 顺序，逗号分隔；widget 分页或省略。
<!-- adapter-candidates:end -->

### S2.3 用户主动提出时才做

- **逐项控制**：用户想逐个任务决定时，用 **`init.task_plan`** 选方式，再按 S3 的「逐项执行」。
- **自定义目录**：用户给出的目录直接采用，写进 `configWritePayload.paths`（如 `features_dir`、`extension_dir`、`agent_bundle_root`），按「逐项执行」。不用停下来让用户手改配置。
- **架构约束**：按 [prompts/architecture-presets.md](prompts/architecture-presets.md) 起草整套约束，用户看过再写。
- **规模与阶段**：`project_scale`、`phases_disabled` 沿用已有的值，不因为目录还空就降级或关阶段。

### S2.4 留到用时再处理

- Product、编译工具和设备由各阶段入口在第一次用到时处理，初始化不问。多个 Product 都没确认过时走 `init.product_selection`，由 `record-product-selection.ts` 写入；`preferredProduct` **禁止**写进 `configWritePayload`。
- 模块卡、术语和架构说明按后续任务补。初始化只建最小骨架，已有资料不动。

---

## S3. 执行（harness 确定性）

第一次接入和更新都用这条：

```bash
cd framework/harness && npx ts-node scripts/init-orchestrate.ts \
  --scope project --project-root <repo-root> --execute --smart-auto \
  [--profile <平台>] [--materialized-adapters <客户端,…>] [--overwrite <路径,…>]
```

- 没有差异的跳过，会盖掉用户内容的保持原样，其余照写。平台或客户端没有答案时，它列出问题并退出，不写任何文件。
- 替换和移除之前都先备份到 `.framework-backup/<时间>/`。入口文件只更新 Maison 标记的段落，Hook 注册只合并自己的条目，其余内容保留。
- `--overwrite` 只接受初始化管理的具体路径。用户同意哪个写哪个。
- `framework.config.json` 只由 [`config-builder.ts`](../../../harness/scripts/utils/config-builder.ts) 写：以磁盘现有内容为底，只改允许的字段，没提到的和不认识的字段原样保留。

**逐项执行**，用于逐项控制、自定义目录、架构约束，或用户自己提供文档内容。先生成 `decision.json` 与 `context.json`，放进 OS 临时目录改好，再执行：

```bash
npx ts-node scripts/init-orchestrate.ts --scope project --project-root <repo-root> \
  --emit-staging-template --materialized-adapters <客户端,…>
npx ts-node scripts/init-orchestrate.ts --scope project --project-root <repo-root> --execute \
  --decision-file <abs-temp-dir>/decision.json --context-file <abs-temp-dir>/context.json
```

执行前整体预检，不合格时除审计记录外不写任何文件。格式见 [templates/staging-schema-example.md](templates/staging-schema-example.md)。

---

## S4. 摘要（harness 生成）

- S3 的 **stdout** 就是 `buildRunSummary` 摘要，含 `run_log` 与 `summary` 路径，不需要另外运行命令。
- 向用户说清：本轮部署了哪个构建（有部署时）；初始化写了、保持了、移除了哪些文件；还有哪些冲突等用户决定；备份在哪里，失败的从哪一步继续。都以 run-log 为准。
- `npm install` 失败，或 `run-global-phases` 的 catalog、glossary、docs 检查有失败，**不得**宣称初始化完成。说明已经写下什么，修好后重新执行 S3，一致的内容不会重写。
- `cleanup-deprecated` 备份并移除新版不再使用的入口和 Hook 注册，检查范围是发布件里的全部客户端；宿主自己写的同名文件不动。跳过它时如实说明旧入口还在。
- **「必须处理」和「可选下一步」**两节由 harness 输出，原样复述，不自己编。提示某个源码目录没有归属时（例如 `server/`），照它给的办法说明一次：在模块卡里登记 `package_path`，或由平台 Profile 读取构建声明。说明之前，后续阶段不会把那里当成产品源码。
- 改了 `paths.receipt_dir_pattern` 或 `paths.reports_dir_pattern` 时，用 `reconcile-receipt-paths.ts` 预览旧目录里还有哪些报告。
- 逐项执行用过的 OS 临时目录要删除并说明；默认方式没有创建外部临时文件。
- **S4 已闭环（BLOCKER）**：`buildRunSummary` 汇报后 init 编排结束。**禁止**再附编号菜单或 S2 的 registry 脚注，也**禁止**追问「是否现在进入 catalog-bootstrap / spec」。

---

## 团队成员拉取工程后

工程已有 `framework.config.json` 和团队入口时，只准备本机：

1. 跑 readiness，按需在 `framework/harness` 安装依赖。
2. 在 `framework/harness` 运行 `npx ts-node scripts/check-personal-setup.ts --json --ensure --project-root <repo-root>`。有多个客户端可选时用 `setup.adapter` 问一次，加 `--select-adapter <客户端>` 重跑。

结果只写进 `framework.local.json`。不改团队配置，不刷新团队入口。

用 Codex 的成员再跑一次 S1。`.codex/hooks.json` 里是本机绝对路径，换了位置就会列为更新。`changes` 里除它和空目录外没有别的，就执行 S3 生成本机这一份，并说明不要提交它，还要在 Codex 里重新确认信任。还有别的改动说明团队入口和当前 `framework/` 不一致，告诉用户，由负责更新的人处理。

---

## 不能做的（BLOCKER）

- 没有 S2 批准就执行 S3；在 S1 写文件；编造探测或执行结果。
- 覆盖宿主已有的 `doc/` 资料、自定义文本、Hook 或配置，除非用户点名同意。
- 平台缺失、重名或读不成时换一个平台顶替。
- 把没有通过 `validateArchitectureDsl` 的 `architecture` 写进配置；把沿用的约束说成平台默认值。
- 在工程根安装 framework 的依赖；读取、诊断、创建或修改宿主 `.gitignore` 等 SCM 配置。
- 把「好」「继续」当成对多个问题的回答，或让用户用 Q1=y 逐项打字。

## 关联文件

| 类型 | 路径 |
|------|------|
| 部署 / 编排 / 执行 | [init-deploy.mjs](../../../harness/scripts/init-deploy.mjs)、[init-orchestrate.ts](../../../harness/scripts/init-orchestrate.ts)、[init-task-executor.ts](../../../harness/scripts/utils/init-task-executor.ts) |
| 平台与客户端协议 | [profile-schema.yaml](../../../profiles/profile-schema.yaml)、[adapter-schema.yaml](../../../agents/adapter-schema.yaml) |
| 配置字段说明 | [framework.config.template.json](../../../templates/framework.config.template.json) |
| 平台专属模板 | `profile-skill-asset:` 占位符按 [Profile skill asset protocol](../../README.md#profile-skill-asset-protocol) 解析 |

**中文输出。**
