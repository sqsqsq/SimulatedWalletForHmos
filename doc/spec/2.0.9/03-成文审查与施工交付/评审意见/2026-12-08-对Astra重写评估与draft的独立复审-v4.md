# 2.0.9 第三需求独立评审 v4：对 Astra 重写评估交回与现行 draft 的审定及封口裁决

- **审查序号与类型**：本对象第 5 次审查（Carbon 第 4 版独立评审 v4）；审查对象为 Astra 提交的 [给 Carbon 的重写可行性与完整性交回](./2026-12-07-给Carbon的DevOps重写可行性与完整性交回.md)、[能力承接表](./2026-12-07-Carbon重写评估-能力承接表.md)、[历史问题因果对照](./2026-12-07-Carbon重写评估-历史问题因果对照.md)、更新版 [立项草案 draft](../draft/2026-12-07-成文审查与施工交付.md) 及离线核查证据 [checks.json](../../../../../output/evidence/2.0.9-carbon-v3-review/checks.json)。
- **评审角色**：维护设计者独立终审（Carbon），2026-12-08。
- **证据边界**：只读核对 `demo/framework/`（Maison 3.1.0 `70249c20`）、`extensions/devops/`（`48a1de9d`）、`demo/doc/extensions/`、`test/scripts/` 及 `output/evidence/2.0.9-carbon-v3-review/` 全部脚本与数据。未改动产品代码、draft 或测试，未启动 CLI。

---

## 0. 结论先行：Astra 的「排雷取证」有真价值，但「方案与角色落位」不合格

**直接回答「Astra 的方案还有没有问题」：有四个根本问题——严格来说，Astra 至今还没有写出重写方案。**

1. **角色错位，把画施工图的职责反推给评审方**：用户已经拍板「同意整体重写、SVG 采用双重判据、adapt 保留 1.x→2.x 知识迁移、demo adapters 允许改内部逻辑」。Astra 身为维护设计者，本应据此把 `draft` 升格为目标态正式 `Spec` 与分批 `Plan`；但它交回的是一份针对 v3 评审草图的反向审查（R1–R8），并在文末要求评审方 Carbon 先替它补齐接口对账后它才编制正式设计。来回踢球只会空耗轮次。
2. **更新后的 `draft` 内部「新旧精神分裂」，主体仍是旧 15 项最小补丁**：Astra 在 `draft` 第 13 行和第 119–148 行补入了用户重写裁定与边界复核，却原封保留了旧正文——第 47 行仍写「按能实际改变的结果**收窄方案**」，第 67 行仍写「**这次值得保留的最小变动**是……不增加通用字段、脚本或门」，第 31 行仍写走「**现有**阶段作者绑定」（即已证伪的 `story-knowledge/SKILL.md` 跳板），第 76 行仍在修 `report_unreceived` 缺 `--reader` 参数，第 101 行仍保留 `enhance_figures` 第 3 行协议，**全文对「如何清退 29.1 万字沉积提示词」「如何按渐进式加载压降 435k–845k 上下文」「如何处置 114 个文件与 Py/JS 双栈」只字未提**。照这份 `draft` 往下走，必然退化回第四轮局部打补丁。
3. **借「防父代写作弊」死保 50–75 KB 双份全文回传（R3 伪防御）**：Astra 以「父会话也能算磁盘文件 SHA，短回执防不住父代写」为由拒绝退场双份全文。经核 DSH `adapter.yaml`（`tool_event_provenance: none`），公开完成通知本就无加密文件写入签名——父模型若真要代写作弊，在现行规则下同样可以自己写磁盘再在聊天贴一遍，**双份全文对父代写的防御力同样为零**，唯一真实效果是每轮给父会话灌入 50–75 KB 废载荷。
4. **193 条历史台账存在「逐条堆分支导致代码复胖」的风险**：《能力承接表》穷举 `@48` 59 项 + 旧 76/43/15 项对防漏很有用，但把大量应由单一机制或模型语义覆盖的场景标为缺口；若不立下「用测试判例验场景、绝不为每条历史条款单加代码分支与禁令句」的硬约束，新 Plan 极易重新膨胀回两三万行。

**同时必须实事求是肯定**：Astra 在 R1–R8 和 `output/evidence/2.0.9-carbon-v3-review/` 中做的源码级静态排雷**非常扎实，抓出了 v3 架构草图中 6 个真实的平台接缝偏差与隐藏根因**（特别是查明「把 74 KB `AR/story.md` 传给 CU 当 `--requirement-file` 反而导致原生 Spec 视觉检查扫出 0 张原型图」以及「`story_details` 顶层改动会触发 `selectQuestioningScopes` 33/33 全选」）。

**为彻底终结拉锯，下文第 2 节将 R1–R8 的全部真缺口一次性给出闭合的工程定案。Astra 无需再等任何前置交回，应直接按「v3 架构底座 + 本 v4 第 2 节定案」废除旧补丁 draft，编写第三需求正式 `Spec` 与分批 `Plan`。**

---

## 1. Astra 现行方案包的四处硬伤核查明细

| 问题位置 | 查实的冲突或缺陷事实 | 必须纠正的方式 |
|---|---|---|
| [draft L13 vs L31, L47, L67, L76, L101, L146](../draft/2026-12-07-成文审查与施工交付.md#L13) | 同一份文档同时宣称「用户同意整体重写」与「收窄方案」「保留最小变动」「沿用现有阶段绑定」「修 `report_unreceived` 缺参」「保留映射卡与 `enhance_figures`」；无渐进加载预算、无文件退场表、无提示词重写设计。 | **停止在旧 draft 上叠段落**。直接新建正式第三需求 `Spec`（目标态规格）与 `Plan`（架构、接口、任务卡预算与 114 文件迁移台账），将旧 draft 封存归档。 |
| [给 Carbon 的交回 L39–43](./2026-12-07-给Carbon的DevOps重写可行性与完整性交回.md#L39)（R3 双份全文） | 源码 [deepseek-harness/adapter.yaml L36–38](../../../../../demo/framework/agents/deepseek-harness/adapter.yaml#L36) 明确 `tool_event_provenance: none`。不读私有 `.zstd` 会话库时，双份全文与短 JSON 回执都无法在产品脚本内用密码学证明「非父代写」；RC6 车案 3 次双份不一致父会话照样消费。 | **坚决退出聊天+磁盘双份全文**。产品侧用「原样 `task.md` + 子代理写盘 + ≤200 B JSON 回执 + 脚本核报告头 `contentKey` 与文件 SHA」防串版与残缺；防代写作弊归**测试域 `measure_run.py` 离线核验 `native-sessions` 写盘事件**。 |
| [给 Carbon 的交回 L85](./2026-12-07-给Carbon的DevOps重写可行性与完整性交回.md#L85)（交接停点） | 要求评审方 Carbon 先交回修订接口与能力对账，设计者才编制正式设计。 | 按 `wyk-forge` 角色分工，正式 `Spec` 与 `Plan` 由维护设计者 Astra 编制；本评审第 2 节已把所有争议接缝一次性拍清，不再多跑一轮空转交回。 |
| [能力承接表 L14–78](./2026-12-07-Carbon重写评估-能力承接表.md#L14) | 20 项标「仅结构」、5 项标「未交代」，部分条目隐含要求在脚本内为各种文本/流程变体再造专门状态。 | 在正式 Plan 中强制区分：**代码机制只建通用骨架**（单一状态记录、两级哈希、原生钩子记账、三方比对），其余场景覆盖律用**精简任务卡语义 + 离线判例测试**承担，严禁按条目数堆砌特判分支。 |

---

## 2. 对 Astra R1–R8 真发现的采纳与一次性封口工程定案

以下 6 项经源码核查确认属实，直接作为 v3 目标态图纸的**正式修正补丁**（Astra 写 Spec/Plan 时直接采用）：

### 2.1 【重大根因采纳】CU 停止灌入 74 KB 整篇 `AR/story.md`，改传 ≤3 KB `cu-requirement.md`（闭合 `draft` L131–140 & R6）

- **核实真相**：现行 [delivery.mjs L41](../../../../../extensions/devops/base/skills/story/scripts/core/story/delivery.mjs#L41) 将整篇 `AR/story.md`（车案 73,980 B）作为 `--requirement-file` 传给 Maison，不仅把十章全文塞进 `work-unit-author` 提示词，而且因为原生图片提取器 `extractExistingRequirementPathRefs`（`fidelity-shared.ts:1409-1428`，由 [spec-visual-handoff-check.ts L619](../../../../../demo/framework/profiles/hmos-app/harness/spec-visual-handoff-check.ts#L619) 调用）正则硬编码要求路径以 `doc/features/` 开头，而 `AR/story.md` 内部使用的是相对 `AR/` 的短路径，导致扫出 **0 张图片**（直接造成 RC6 Spec `visual_reference absent`）！Astra 在 `cu-source-check.mjs` 中已实测：改传包含 `doc/features/<id>/.../*.png` 项目相对路径的短请求，原生立即准确识别出 **4 张**原型。唯一阻碍是测试观察脚本 [observe_target.mjs L465–488](../../../../../test/scripts/observe_target.mjs#L465)（及 `test_blueprint_case_closure.py:2527`）硬编码断言了 `--requirement-file` 路径必须等于 `AR/story.md`。
- **目标态定案**：
  1. S6 准备每个活动 CU 时，由脚本从蓝图与已登记 Story 派生一份 **≤3 KB 的 `<cu>/cu-requirement.md`**（含：绑定的 `story_sha256`、`blueprint_revision`、本 CU 负责的业务边界/验收编号/写操作结果约束、采用材料与人答路径、**以 `doc/features/...` 开头的本 CU UX 原型列表**），将其传给 `--requirement-file`。
  2. 同批修改测试域 `observe_target.mjs:465` 与对应断言，改为校验 `cu-requirement.md` 存在、字节匹配且其绑定的 `story_sha256` 与已登记 `AR/story.md` 完全一致。**一步同时削掉 71 KB CU 无效上下文并修复原生 Spec 视觉输入！**

### 2.2 【平台时序修正】Maison 蓝图与 CU 双稿（`spec.md` + `plan.md`）的真实副作用命令链（闭合 R2）

Astra 指出 v3 §3.1–3.2 把只读校验命令画成了写盘命令、且漏了已有 `acceptance.yaml` 时 `prepare-scope` 跳过 `spec` 的分支，**完全属实**。正式 Plan 按以下精确真实时序落盘：

1. **S3 蓝图创建、增量质询与准入链**：
   - **来源校验**：DevOps 生成 `blueprint/requirement-source-materialization.json`，调 `check:component-blueprint --blueprint <id> --materialization <json>`（只读核验 SHA 一致）；
   - **知识准备与作者写盘**：调 `check:component-blueprint --blueprint <id> --prepare-design` 装载 `component-design.before_discovery@1`（`hooks/blueprint/author.md`）；**由蓝图作者直接写/更新 `component-blueprint.yaml`**（修订时由作者升 `revision`）；
   - **增量质询与准入写回**：`questioning.mjs` 对首轮候选调原生 `requiredQuestioningScopes`，对有前轮基线的修订候选调原生 `selectQuestioningScopes`（触及全局字段时合法全审，局部改动时只审命中 scope，不作“恒 ≤5 KB”假承诺）；独立质询子代理写 `reply.md` 并回短 JSON 回执，调原生 `applyIndependentQuestioningOutput`（内部调 `mergeIndependentQuestioningResult` 合并未变项并原子写回 `review_summary.questioning`）；若有权威人答裁决，先经 `--feedback <json>` 校验信封再由作者按 P1 规则升 `revision` 合入，并按原生 `deriveBlueprintAdmission` 同源写回 `admission`；
   - **投影与准入判定**：调 `--reader-guide-digest` + `--write-review --json` 原子写出 `.review.md`；`framework-access.mjs` 调原生 `checkCanonicalComponentBlueprint` 确认 `admission.status === 'pass'` 且零 `blocker` 后解锁 S4。
2. **S6 CU 双稿（`spec.md` + `plan.md`）生产、Verifier 签发与关闭链**：
   - `demo/framework.config.json` 保持默认 `strict`（Plan Verifier 原生即为 `required`；若目标仓显式配了 `balanced`，在范围/配置层保留 Plan Verifier，绝不在未签发 `verifier-request.json` 时裸调 `--execute-verifier`）；
   - 先跑 `goal-mode-entry.ts --prepare-scope --completion-target request --requested-phases spec,plan --requested-results spec.md,plan.md --requirement-file <cu-requirement.md>`；
   - **处理 `acceptance.yaml` 已存在导致 `phase_chain` 只排 `['plan']` 的原生分支**（`execution-scope.ts:610-619`）：若本次授权要求交付 `spec.md` 而 `spec/reports/summary.json` 尚未 `closed`（且无有效同源 Spec reuse），推进器**先显式驱动 `spec` 单阶段闭环**，再驱动 `plan` 闭环；每一阶段严格走同一执行 owner 的标准四步：
     `① prepare-blueprint-design.ts --phase <p> + 生成 cu-obligations-<p>.md（≤4KB，前50行直出义务，单行≤160字）` → `② 阶段作者写 <p>.md（直绑 hooks/<p>/author.md）` → `③ harness-runner.ts --phase <p>（冻结范围、跑 post_check[透传 MAISON_GOAL_RUN_ID + MAISON_GOAL_ATTEMPT]、跑 pre_verifier[≤3KB表] 并由 Step 4 签发 verifier-request.json）` → `④ harness-runner.ts --execute-verifier --phase <p> 紧接 --sync-closure --phase <p>`；
   - **施工中途改蓝图的顺序铁律**：若在 S6 发现上游设计缺口需改蓝图，若已有旧冻结必须**先在改权威源之前**按原生 `--correction-init` / 范围更新流程转交，随后升版蓝图 → **强制回 S4 增量同步并重登 Story + 刷新 `cu-requirement.md`** → 再在同一有效绑定下重跑受影响阶段。

### 2.3 【挂点与判界修正】写操作四态改挂局部对象，区分机械核对与语义核查（闭合 R4）

- **避免 33/33 全局质询退化**：源码 [blueprint-questioning.ts L333–340, L440–455](../../../../../demo/framework/harness/scripts/utils/blueprint-questioning.ts#L440) 显示，`selectQuestioningScopes` 的 `authorities` 只细粒度追踪 `decisions_and_gaps.{decisions,gaps}`、`contracts`、`discovery.facts`、`quality_attributes`、`data_domains` 及 `design_views`，而 `story_details` 留在 `global(doc)` 内，一改就会回退 33/33 全选。因此写操作四态（成功 / 明确拒绝 / 部分副作用 / 结果未知）**不放进 `story_details`**，改为挂在蓝图已受细粒度追踪的对象上——外部写操作挂在对应 `contracts[]` 或 `design_views[runtime].runtime_data_flows[].mutations[]`，业务状态裁决挂在 `decisions_and_gaps.decisions[]`（带 `target_refs`），由脚本按稳定 ID 提取投影至 Story §7/§10 与 `cu-obligations`，使单个写操作修订只重开关联 flow/contract/decision 的质询域；无外部或持久化副作用的简单动作无需填四态。
- **严守机械与语义边界**：脚本只做可确证的机械检查（写操作结果分支非空、Story 投影与蓝图同源、显式标记 `forbid_retry: true` 的未知/在途态未在验收表写成直接重发原动作、Plan 埋点表覆盖该 CU 各结果分支且责任方法在 `contracts.yaml` 真实存在）；至于「72 小时从服务端发出起算而非本地首次看到」「两个叠加条件的优先级」「十位内码是否符合目标仓 `event-tracking.md` 事实」等业务与项目语义，明确交由蓝图质询、Story 独立读者与阶段 Verifier 对照权威原句裁定，不写通用词法硬门。

### 2.4 【产品标准对齐】SVG 采用用户已定「双重判据」（闭合 R5）

替换 v3「按四类强制画否则逐图写豁免句」的做法，严格按用户 12-07 裁定定稿：
1. **成文先做 + 四类找候选**：作者写 `AR/story.md` 时，以「三方交接、双计时、异常恢复、跨端迁移」作为识别候选提示；凡存在具体阅读困难（如多路回边拥挤、跨方时限与状态交织）且同图图形化增强（吸收 Mermaid + 紧邻正文已采用的条件、时限与权责，不增删或篡改业务事实）能改善阅读的，作者当场制作同 ID `AR/figures/<ID>.svg` 并过 `docx-svg.py` XML/引用安检；**顺次清楚的简单图直接保留 Mermaid，无需写任何豁免句**。
2. **独立读者复核与必做兜底**：Story 独立读者逐处审长段与全部图（若源图缺事实或关系画错，判 `MAJOR` 退原作者修 Mermaid 与正文，不靠美化遮丑）；若源图语义正确但排布难追、而作者漏做增强，读者在报告结构化待办点名该图 ID 为**必做增强项**——一旦触发必做，未完成同 ID SVG 及独立复核前 `publish --register` 硬阻断（不得再填 `none` 跳过）。宿主能实看 SVG 图面则核视觉排布并记 `rendered_view`；宿主 `readImage` 若不支持 SVG（设计定稿前跑 1 次 2 分钟宿主小探针确认），则核 SVG 结构/坐标分区与语义保真并如实标注视觉未实看层级。

### 2.5 【保全与幂等对齐】两级 `materialKey`、跨阶段自动 `usage`、1.x 知识迁移、demo adapters 与只读 `status`（闭合 R1、R3 后半、R6、R7、R8）

1. **两级审查哈希与 `C08` 极简闭合（R3）**：
   - `review.mjs` 采用 ≤25 行两级哈希树：`textKey` 聚合正式 Mermaid 态 `story.md`、蓝图 SHA、采用材料/会议/人答 SHA、任务与章合同判据 SHA（任一变化须全篇复核并核销旧发现）；`figureAssets[id]` 记录该图 `.svg` SHA（`textKey` 不变、仅 `.svg` 重绘时只做单图复核，免重审全文）；
   - 关于 `C08`（同 `subject` 首报结论防覆盖）：核 `verifier-evidence.ts:6-27` 可见 Maison 交互态已于 2026-09-03 明确放弃同 `subject` 防篡改（仅在 `--execute-verifier` 独立进程留档 `independent-<target>` 副本）。因此**彻底删除 558 行 `verifier-report.mjs` + `review-inputs.mjs` 自定义 4 键 YAML 报告协议**；若仍需保留 `C08` 回归保护，仅在 `post_check` 用 ≤15 行核对原生 `independent-<target>` 留档副本或首报 SHA 即可，绝不改动 Maison 原生报告格式。
2. **`usage` I1–I8 完整覆盖且模型零手跑（R6）**：`usage.mjs`（~250 行）完整保留 `.usage-id` 重启隔离、`.usage-state.json` 两阶段去重事务、文件原子锁、坏记录保护与模型自报身份；Story 步骤与经 `story next` 发卡的阶段在无 `starts[step]` 时自动记 `begin`，**包括不经 `story-cli` 的纯原生六阶段在内，统一在推进/收口/`stats` 刷新时扫描各阶段原生 `summary.json` 的 `closure_status === 'closed'` 与 `closed_at` 自动补记完成行**（缺起点者如实记 `timing_gap: true`，绝不伪造开始时间），完美衔接 `/story stats` 六问与混合 Git 归属。
3. **`adapt` 1.x→2.x 知识迁移原封保留（R6，用户 12-08 裁定）**：核 [adapt-scan.mjs L442–537](../../../../../extensions/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs#L442)（`classifyKnowledgeDoc`、`scanKnowledgeDocs`、`syncBizKnowledgeManifest`、`pendingKnowledgeState`），现行 1.x `doc/extensions/knowledge/` → 2.x `doc/extensions/devops/knowledge/` 的扫描、迁移与清单合并总共仅 **96 行纯 Node `fs` 代码**，且与已退役历史参数解耦。精简 `adapt-scan.mjs` 时**原封保留这 96 行**并用含 1.9.9 旧目录夹具的单测锁死幂等性。
4. **demo adapters 同批改写（R1，用户 12-08 裁定）**：重做 `base/` 时同批更新 `demo/doc/extensions/devops/adapters/scripts/fetch.js`（改读新发布台账/备份契约，解耦旧 `story-flow.json` 字段），按 `fetch/archive/restore` 外部行为、覆盖前备份、部分上传失败恢复与读回一致性验收。
5. **只读查询与推进分离 + 公开入口保全（R8 & 承接表）**：
   - `story-cli status --json` 定义为**纯只读、零写盘、零计时副作用**（供观察者轮询、会话重入与 `adapt --status`）；`story-cli next` / `decide` / `publish` 才推进状态，且 `state.json` 明确记录人答绑定的提问摘要、选项与原话，写后失败重试幂等不重问、已上传成功件不重传；
   - `SKILL.md` 保留 `/story help` 公开子命令与 `B7` 非 `AR` 小需求免写 Story 直通路径；
   - 统一口径：消除的是 **Py↔JS 双栈状态机双向互调**（保留单向调用 `docx-svg.py`、`stats.py` 及原生 CLI）；离线单测耗时目标统一为 `≤120s`；代码预算严格按 `AGENTS.md §5` `budget_report.py` 统计并增报全库消费可见字数（目标 ≤85,000 字）；观察者 `OBSERVER-BRIEF.md` 中的案情事实（如车案 48 小时）严守「被问到才答、不预塞给消费模型」，交通卡 `update` 仍按用户明确授权里程碑投递。

---

## 3. 下一范围（明确责任人，不再往返踢球）

1. **前置 · 维护设计者（Astra）直接交付正式 `Spec` 与分批 `Plan`**：
   - 停止修补旧 15 项 `draft`，停止要求评审方代写接口对账；
   - 最多做 **1 次 2 分钟只读宿主探针**（核清 DSH `readImage` 是否直接支持 `.svg`，锁定图审证据层级）；
   - 按「v3 §1–§4 目标态架构与 114→73 文件五分类框架 + 本 v4 §2 的 6 项精确修正」直接编制第三需求正式 `Spec` 与分批 `Plan`（含 CLI/状态真值表、数据 Schema、各步 ≤2–4 KB 任务卡模板与消费字数预算、114 文件一对一承接变化台账、测试去措辞锁与 `OBSERVER-BRIEF.md` 批次），按 `AGENTS.md §5` 登记重写与退场预算。
2. **评审点 1（图纸签收）**：正式 `Spec` 与 `Plan` 成文后，由用户或独立评审一次性核验「旧沉积是否真退、6 处平台接缝是否按 v4 §2 落准、是否有复胖特判分支」，通过后签发执行者（Neon）按批实施。
3. **实施与里程碑验收（Neon 实施 → 观察者 `ds4.1flash` 主持 CLI）**：按批完成重构与 `<120s` 离线单测换血，同步仓内 `demo` 并冻结新 RC 与评价标准版本，实跑双案初段及获准后的交通卡 `/story update` 验收实际交付效果与墙钟。
