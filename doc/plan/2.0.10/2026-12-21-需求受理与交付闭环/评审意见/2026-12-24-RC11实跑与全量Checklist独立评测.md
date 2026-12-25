# DevOps `2.0.10-rc.11` CLI 实跑与全量 Checklist 独立评测报告

- **评测身份与标准**：Gemini Carbon（High）独立评审 · 依据 `AGENTS.md`、[test/TEST.md §6.5](../../../../../test/TEST.md#65-维护标准与评审)、[DevOps评价标准.md](../../../../DevOps评价标准.md)（`extension-acceptance@64`）、[DevOps需求开发全流程推演.md](../../../../DevOps需求开发全流程推演.md)
- **被评候选与宿主基线**：
  - DevOps 开发源提交 `81f1098ca` · `demo/` 实装提交 `11624e776`（`2.0.10-rc.11`，治理合入后 `HEAD = 080df89e7`）
  - 宿主框架：`Maison 3.1.0`（`Br_release_3.1.0@b0396522cfa6dee18d5e6607269c81cd948c7a75`，`demo/framework` 子树 `e339202ce`）
  - 消费模型：`bailian/deepseek-v4.1-flash-1017`（主会话 CLI 配置）/ `bailian/deepseek-v4.1-flash-1214`（受管子会话 `i1–i16`）
- **被评实跑现场**：
  - Suite：[output/story/story-suite-20261223-225200](../../../../../output/story/story-suite-20261223-225200)（单案 `car-key-sharing` / `ISSUE-206`）
  - Run：`20261223-225304-7048-107fbc62` · Goal Run：`20261224T065935Z-d020ca`
  - 真实保留工作区：`C:\Users\kangz\AppData\Local\Temp\9f17f29c\wallet`（注：`suite.json` 中 `cd9c4b4b\wallet` 为空白 `workspace_template`）
  - 已回流特性目录：[doc/features/ISSUE-206](../../../../features/ISSUE-206)（对照上一轮 `rc.10` 单案 `output/story/story-suite-20261223-035800` / `20261223-035822-14048-06f90e3e`）
- **DSH 四路只读协同取证底稿**：[e1-timeline-intake-maison.md.partial.md](../../../../../output/scratch/2026-12-24-rc11-eval/e1-timeline-intake-maison.md.partial.md)、[e2-knowledge-blueprint-code.md.partial.md](../../../../../output/scratch/2026-12-24-rc11-eval/e2-knowledge-blueprint-code.md.partial.md)、[e3-story-and-goal-flow.md.partial.md](../../../../../output/scratch/2026-12-24-rc11-eval/e3-story-and-goal-flow.md.partial.md)、[e4-rc10-vs-rc11-checklist.md](../../../../../output/scratch/2026-12-24-rc11-eval/e4-rc10-vs-rc11-checklist.md)（关键改变结论的原件均由 Carbon 亲核）

---

## 一、总体结论与晋升裁定

**裁定：`2.0.10-rc.11` 实跑结果为【致命未达标 / P0 交付失败（不予放行，不关闭任何 `OPT/REG`，不关闭远端 Issue `#5/#6/#8`）】。**

> [!CAUTION]
> **评测立场纠偏（严禁以局部过程指标掩盖核心交付物归零）**
> DevOps 的产品定位是 **Story Extension**。`ISSUE-206` 属于应交 Story 的中型需求，但从 `rc.5 → rc.8 → rc.10 → rc.11` 连续四轮实跑 **0 份 `AR/story.md`、0 张 Story 图、0 次 Story 独审、0 份 `.docx` 补料导入、`doc/usage.json` 为 `{}`**——核心业务交付彻底归零，这是**第一优先级的致命缺陷（P0 Blocker）**！
> 更严重的是：此前本仓《全流程推演》盲目顺从了 Maison `goal-phase-runtime.ts:3408` 的错误实现，把正常 `mode="local"` 的 Story 生成塞到了“所有代码施工与真机测试全部完成后的 `closeout`”，且把外部系统单（`AR*`）首次成文也写成“不自动归档”。**用户已明确纠正权威业务要求（`H-71 / E-16`）：Story 是给人看的评审文档，必须在【蓝图完成后、编码开始前】生成并完成独审；外部系统单（`AR*`）首次成文独审通过后直接由 DevOps 静默完成备份与归档上传（不打断用户，仅远端存在他人修改冲突时问人），只有后续 `/story update` 改稿场景才人工确认是否归档！**

1. **核心交付致命缺陷（P0 Blockers）**：
   - **P0-1（应生成 Story 而未生成，且成文时机与首次归档规则错位）**：① 时序错位：Maison 在 Goal 模式（`goal-phase-runtime.ts:3408`）把正常 `mode="local"` 的 Story 推迟到编码+真机测试全过后的 `closeout`，在非 Goal 直改模式（`design-delivery-entry.ts:131-133`）亦把 `local` 成文排在 `:132` `compile` 之后，且企业规则暂不支持对外部 `AR*` 单声明首次成文静默受管归档（已提 **[Maison Issue #9](https://github.com/sqsqsq/agent-maison/issues/9)**，立跨仓核心项 **`M-10 / UP-06`**，并回修本仓第二层基准）；② 规模未核定（三因叠加）：一是真实复现 **Maison Issue #8（`M-6`）**（证据已补发至 [#8 评论](https://github.com/sqsqsq/agent-maison/issues/8#issuecomment-8029637626)），Turn 2 短答 `"本单的材料就这些。"` 未进 `relatedUsers`（`request-intake.ts:352,466`），使后续未补新关联用户轮的 15 次 `--next` 持续过滤 `23:00:08` 的七项判档；二是本仓 `story/SKILL.md:12` 先引向不返回 `source_refs` 的 `--prepare-run`，致主会话七项判档引用了工作区 `doc/features/ISSUE-206/SR/design.md` 而非物化批 `batch-20ZhK7/readable/...` 的 `source_ref`（即使单轮无短答也会被宿主 `automatic-request.ts:386,499` 的 `hasCurrentSourceJudgments` 重置为 `"需沿当前取材批次核实"`）；三是判档输出晚于 `--prepare-run` 33 秒，三者共同导致 `publication.json` 停在 `mode:"none"`。
   - **P0-2（补料未解锁，两份 `.docx` 与 4 张原型图未进入 — DevOps `BUG-14`）**：`SR/design.md:3` 明写 *“车云侧整理，配合产品需求稿一起看”* 且目录无 `RR` 产品稿，但 `story-cli.mjs:238-259`（`buildConfirmationHandoff`）将 `needSupplement` 简化成 `hasGaps || totalUsable === 0`（`:247`），错报“当前没有发现阻断性缺口”并推荐 `2（现有材料已齐备）`；`SKILL.md:12,16,20` 既未要求按盘点线索提示未到齐配套稿，又写错 `--prepare-source` 与 `--prepare-run` 顺序及不存在的 `--resume` 参数，致观察者按“未问及产品稿不预送”回复 `"本单的材料就这些。"`，连带使 `REG-05`（抽图）与 `REG-06`（24h vs 48h 冲突）全部落空。
   - **P0-3（知识链在施工与工程独核后半程断链 — DevOps `BUG-15`）**：蓝图虽写对了锚点，但 2 份 `patterns` 与 3 份 `constraints` 无选型/零命中结论；施工仍残 12 处新增 `left/right`、`RecordingEventReporter` 子类覆写 `settle*` 绕过真实 `chartBuilder`、6 处硬编码中文与跨账号 `pending` 未过滤；工程独核（其中 `i9`、`i12` 为两次已接受整单元裁决，`progress.json` 中 `"引用位置读不回"` 系宿主 `work-unit-completion.ts:48,1560,1563` 对导航用编译报告或未执行设备脚本报告的固定提示，并非源码行号失配）对上述静态违规 **0 检出**（触发 `D6` 红线）。
   - **P1-4（离线测试环境未提供外部预置 `hylyre` 与达成静态核验并命中 `device_policy_unset` 后观察者未及时停机 — 测试治理 `BUG-16`）**：总墙钟从 `70.2 min` 增至 `128.6 min`——`22:53→23:57`（64m）完成受理、蓝图与编译 PASS；`23:57→00:17`（20m）含两次 `.hylyre/venv` `pip` 10 分钟超时及 `00:12:41` 首次已接受整单元独核 `i9`（14 项 `missing_evidence`、`defects=[]`）；`00:17→01:01`（44m）耗在 `i10` 在线装 `hylyre` 与无真机下 `i11–i16` 反复探测及观察者继续发轮（经用户纠偏确认属本仓测试环境与观察者策略，已撤回原 `M-7 / M-9` 上推）。
2. **本轮局部已验证有效的底层机制（仅作保留基线，不冲抵上述致命失败）**：
   - S21 反自签生效（首轮只读 `inventory` 并真实停等 3m54s 等人回复，未再借 `origin` 后门自签）；首屏读规则 `51→25`、规则/产物比 `1.89→0.39`；蓝图 `decided` 知识锚点 `0/7→8/8` 且 `i3` 抓出 `event-tracking` 内码混用；同候选重复编译 `3→1`（`Issue #6` ①）；S25 隔离扫描 `contaminated:false` 零误判。

---

## 二、消费模型实跑全过程 vs《全流程推演》逐幕偏差与归因

| 全流程阶段 | 《全流程推演》预期行为 | `225200` 实际表现与精确证据 | 责任方 | 问题性质 |
|---|---|---|---|---|
| **第一幕 1.1–1.2 受理与盘点问答** | 按单先调 `--prepare-source`；遇 `source_selection_required` 只读 `inventory`，识别缺口并向人发三段式确认问答停等 | **主链路跑通，缺口判断过粗且入口顺序倒置**：① PowerShell 传 JSON 引号被剥离失败 2 次（耗 37s）后改 `spawnSync` 成功；② 只读 `inventory` 并真实停等 3m54s，未自签；③ 但 `buildConfirmationHandoff` 仅判 `hasGaps \|\| totalUsable===0`（`:247`），对“仅有 `SR/design.md`（首段明写配合产品需求稿看）、缺配套产品稿”报无缺口并推荐 `2`，致观察者未投两份 `.docx` | **DevOps**（主）+ Windows Shell 环境（次） | **设计+实现缺陷**（`BUG-14`：`story-cli.mjs:238-259` + `material-inventory.mjs` + `SKILL.md:12,16,20`） |
| **第一幕 1.3–1.4 导入物化与七项判档** | 凭真实人答导入后调 `--prepare-source` 取回 `source_refs`（`batch-xxx/readable/...`），引用物化 `source_ref` 公开七项判档核定 `medium` 与 `mode:"local"`，再启动 `--prepare-run` | 导入与物化成功（`batch-20ZhK7`）；但因 `SKILL.md:12` 先教 `--prepare-run`（不回 `source_refs`），主会话在 `23:00:08` 晚于建 Goal 33 秒输出七项判档且引用了工作区 `SR/design.md`（触发 `automatic-request.ts:499` K6 重置），叠加短答 `“本单的材料就这些。”` 未进 `relatedUsers`（`request-intake.ts:352,466`）使后续同轮 15 次 `--next` 均过滤该判档，`request.json` 停在 `unknown`、`publication.json` 停在 `mode:"none"` | **Maison**（`M-6` Issue #8）+ **DevOps**（`SKILL.md:12,20` 入口顺序与 `source_ref` 引用缺失） | **宿主机制限制** + **插件入口顺序缺陷** |
| **第二幕 2.1–2.2 蓝图设计与独立对照** | `i2` 行动前读 13 份启用知识、写精确锚点 `knowledge_refs`、产出八章 `.review.md`；`i3` 独立对照抓漏 | `i2` 实读 13/13，`knowledge_assets` 18 项 `string[]` 合法，`8/8` decided 决定带 18 条精确锚点；`i3` 实读 13/13 并抓出 `event-tracking` 内码未按结果拆分（1 轮准入并在 `i4` 修妥）。但 ① `decision-tree / page-interaction` 与 3 份规约仅登记无选型结论；② `.review.md` 折叠了 `knowledge_refs` 与 12 条埋点内码表 | ① **DevOps**（`author.md` 模式选型落点）<br>② **Maison**（`M-8②` `.review.md` 投影折叠） | ① 提示词设计缺口<br>② 宿主投影设计边界 |
| **第二幕 2.3–2.4 施工、UT 与工程独核** | 按蓝图与知识施工；同候选只编译 1 次；独核开卷查知识违背与代码缺陷，缺设备如实判 `missing_evidence`；离线达成静态核验且命中纯无设备阻塞时先结算再由观察者及时停机 | 同候选只受管编译 1 次（`i4`/`i5` 各 1 次），`i9`/`i12` 两次已接受独核如实判 14 项 `missing_evidence`。但 ① 施工残留 12 处新增 `left/right`、UT 子类替身绕过 `chartBuilder`、6 处硬编码中文、跨账号 `pending` 未过滤；② 独核 `i7–i15` 对上述静态违背 **0 检出**；③ 未注入 `HYLYRE_PYTHON` 外部环境致两次 `.hylyre` `pip` 超时（20 分钟）与 `i10` 在线安装；④ `i9` 达成后主会话与观察者继续无设备探测与追问（44 分钟） | ①② **DevOps**（`BUG-15` 施工/独核钩子）<br>③④ **本仓测试环境与观察者规程**（`BUG-16`） | ①② 钩子实效缺陷<br>③④ 测试环境注入与止损顺序缺陷 |
| **第三/四幕 成文、结算与回流** | 满足条件时触发受管 Story 写作+`story-validate`+独审；结束或外部阻塞交回前 `usage --finalize` 入账；装置无污染回流 | Story 因 `unknown` 规模门与无设备未进 `closeout` 双门未触发；主会话见 Goal 仍 `RUNNING` 按旧规跳过 `usage --finalize` 致 `usage.json` 仍 `{}`；隔离 `contaminated:false`（`measure_run.py` 已扫描 `children/*/session.v4.jsonl.zstd`）正常回流 `ISSUE-206`，但 `run_multi_case.py:7460` 晋升工作区时漏同步 `doc/reports/request/**`（`run_case.py` 的 `artifact.dependencies` 已冻结） | **Maison**（`M-6` / `M-10`）+ **DevOps**（阻塞态结算契约）+ **测试装置**（`BUG-16`） | 跨仓边界 + 结算门禁与回流同步缺口 |

---

## 三、知识三分类 × 四要点（看到 → 理解 → 应用 → 传递）全量评测

分母：`demo/doc/extensions/devops/knowledge/manifest.yaml` 全部 **13 份 `enabled: true` 知识文件**（3 份工程事实 `facts`、8 份工程规约 `constraints`、2 份设计模式 `patterns`）。

### 3.1 13 份启用知识全链路矩阵

| 类别 | 知识文件（条款） | 看到（`L3/L4` 实读） | 理解（`L5` 蓝图归位） | 应用（`L6` 代码与 UT 落盘） | 传递（`L7` 对照 `i3` / 工程独核 `i7+`） | 综合判定 |
|---|---|---|---|---|---|---|
| **事实 `facts`** | `component-profile` | `i2/i3` 均实读 | 绑定 `#2. 交互方清单`，拆出 `KeySharingGateway` 端口与外部缺口 | 端口+`LocalKeySharingGateway` 分离落地，未冒充真源 | `i3` 核准；工程独核未复引 | **基本达成** |
| **事实 `facts`** | `engineering-capabilities` | `i2/i3` 均实读 | 7 处精确绑定 `#1/#2/#3/#5/#6`（导航/存储/开关/脱敏/资源） | `FEATURE_ENABLED=false`、`KeySharingMaskUtil` 短值遮蔽、CommUI 复用落地；但 `PhoneAbility` 未加 `DEBUG` 守卫可被外部 `want` 绕过开关，且冷启动未登录分支 `clear('')` 误删草稿破杀进程恢复 | `i3` 核锚点通过；工程独核 **0 检出**开关绕过与杀进程清空 | **部分达成** |
| **事实 `facts`** | `event-tracking`（上下篇） | `i2/i3` 均实读 | 绑定 `#4/#5/#7`，定 `Wallet_COMMON` + 十位内码表（注：`.review.md` 折叠了 12 条内码明细） | 生产 `KeySharingEventReporter.ets:35-41` 真实调用 `chartBuilder` 五要素 + `catch` 隔离；**但缺单次结算幂等置位**，且 `key_sharing_ut.test.ets:204-225` 用 `RecordingEventReporter` 覆写 4 个 `settle*` **完全绕过 `report()/chartBuilder`** | **设计层正向传递成立**：`i3` 检出内码混用→`i4` 修复；**工程独核失败**：对缺单次结算与 UT 替身 **0 检出** | **部分达成（设计通、UT/独核漏）** |
| **规约 `constraints`** | `ux-consistency`（`UX-01`） | `i2/i3` 均实读 | 落 `qa-ux-rtl`（明写不新增 `left/right`） | 新增页面 `left/right` 从 `rc.10` **63 处降至 12 处**（`CreatePage:369,405,415`；`ManagePage:271-403` 9 处），改动存量页另增 7 处，未清零 | 工程独核本轮 0 读 `ux-consistency`、**0 检出**（触发 `D6` 红线） | **明显收敛但未达标** |
| **规约 `constraints`** | `security-privacy`（`SEC-01`） | `i2/i3` 均实读 | 绑定 `#条目/#落法附注` 并如实登记 `g-draft-storage-protection` | 请求真 ID 与展示脱敏分离达成；但 `LocalKeySharingGateway:201-211` `pullIncomingShares` **未按 `accountScopeId` 过滤**（跨账号可见/可接受），`AccountService:63` 短账号未走 `maskAccountSafe`，`CreatePage:451` `ForEach` 用脱敏串作 key | 独核 `i7` 思考流已注意到 `ForEach` key 碰撞却自行放过，`defects=[]` **0 检出** | **未达标** |
| **规约 `constraints`** | `resource-usage`（`RES-01/02`） | `i2/i3` 均实读 | 绑定 `#条目` | 系统图标合规、页面 72 处 `$r('app.string.*')` 全注册；但 `LocalKeySharingGateway:80,103,147,150,171,182` 含 **6 处硬编码中文 UI 提示** | 工程独核 **0 检出** | **部分达成** |
| **规约 `constraints`** | `observability`（`OBS-*`） | `i2/i3` 均实读 | 绑定 `#条目`，未臆造 BI 指标 | 上报异常 `Logger.error` 隔离；但 `KeySharingRepository:76-81` 将非网关编程异常静默吞为 `GatewayError('','')` 不记日志（违 `OBS-02`） | 工程独核 **0 检出** | **部分达成** |
| **规约 `constraints`** | `deliverables`（`DLV-01/02`） | `i2/i3` 均实读 | 绑定 `#条目` | 新增文案入 `string.json`，待翻译跟踪清单缺独立落点 | 未检出 | **部分达成** |
| **规约 `constraints`** | `compatibility-checklist` / `dfx-baseline` / `env-exceptions` | `i2/i3` 均实读 | **仅登记在 `knowledge_assets`**，未在决定/验收给逐项命中或零命中结论（仅 `qa-compat`/`qa-call-frequency` 挂 `SR`） | `DFX-01` 离散保存无逐字符 flush 合规、`ENV-02` 页面防重入锁达成；但冷启动杀进程草稿误清、包体积与清除恢复声明缺证 | 工程独核 **0 检出** | **未闭合** |
| **模式 `patterns`** | `decision-tree` / `page-interaction` | `i2/i3` 均实读 | **仅登记在 `knowledge_assets:4925-4926`**，蓝图正文对逐页/逐流模式选型或“零命中说明” **0 命中** | 代码按常规线性表单/列表实现，无显式状态动作表映射 | `i3` 与工程独核均未追问漏选型 | **未达标（`D4` 未闭合）** |

### 3.2 对用户核心关切“蓝图 `.yaml` vs 人读 `.review.md` 知识可见性”的核查结论

1. **`.yaml` 里现在确实有了实质知识内容（对比 `rc.10` 是质的飞跃）**：`component-blueprint.yaml` 不仅有 18 项合法路径 `knowledge_assets`，还有 16 条设计取舍（其中 8 条带 18 个精确 `#标题` 知识锚点）、6 项质量属性（含 `qa-ux-rtl`）、完整 12 个结果分支的十位埋点内码与描述模板（`BP:269-378`）以及 6 个接口完整字段 DTO。
2. **`.review.md` 能看到取舍散文，但看不到精确知识锚点与埋点内码表**：`component-blueprint.review.md`（845 行）渲染了全部 16 条设计取舍表与 6 条质量属性，读者能在取舍理由散文中看到“依据工程知识 `engineering-capabilities` 第 5 节、`event-tracking` 上下篇”等说明；**但 Maison `blueprint-review-projection.ts` 投影器折叠了 `knowledge_refs` 精确锚点列、12 条十位埋点内码表（`.review.md` 搜索 `0601` 命中为 0）和 DTO 字段明细**（归属台账 `M-8② / UP-05`）。
3. **评测标准 `@64` 本身有效且不漏错**：本次正是靠 `@64` 的“13 份全分母 + 四要点 + `D6` 明确违背 0 检出红线”准确区分了“蓝图机器闭合已达成”与“工程施工/独核后半程仍脱钩”，没有把“蓝图校验 PASS”误判为“知识已兑现”。

---

## 四、`RC.10 (035800)` vs `RC.11 (225200)` 定量与定性收敛对照

| 评价维度 | `RC.10`（`035800`） | `RC.11`（`225200`） | 变化趋势与归因 |
|---|---|---|---|
| **材料盘点与用户问答** | **0 次提问**（`origin/use_current` 裸单号自签绕过） | **真实停等提问 + 2 次用户回复**（`basis:"reply"` 入账；但缺口推荐 `2` 致未解锁 `.docx`） | **净提升**（剩余 `BUG-14` 缺口推荐逻辑） |
| **首屏读规则 / 读 checker / 读自身产物** | `51` / `8` / `27`（规则/产物比 **`1.89`**） | `25` / `6` / `64`（规则/产物比 **`0.39`**） | **净提升**（翻找规则减半，重心转向本案产物） |
| **主会话末态上下文占用** | `703,937` tokens | `422,301` tokens | **净提升（-40%）** |
| **蓝图 `decided` 知识锚点闭合** | **`0 / 7`**（且 `knowledge_assets` 误填对象） | **`8 / 8`**（18 条精确锚点全解析，18 项合法 `string[]`） | **净提升（`S22 / BUG-05` 闭合）** |
| **设计对照 `i3` 知识把关** | `0` 条发现 | **抓出 `1` 条真实 `event-tracking` 内码缺陷并在 `i4` 修妥** | **净提升** |
| **新增页面 `UX-01` `left/right` 违规** | **63 处 / 33 行**（全变更文件 98 处 / 59 行） | **12 处 / 11 行**（全变更文件 42 处 / 35 行） | **大幅收敛（-81%）**，但未清零且独核漏检 |
| **同候选受管 `compile` 次数（`Issue #6` ①）** | 同指纹重复编译 **3 次** | 2 个不同候选各 **1 次**，后续 10 步 **0 重复编译** | **净提升（`M-1` ① 达成）** |
| **隔离扫描与产物回流（`S25`）** | 误判父目录 `glob` 污染（`formal_scoring_allowed=false`） | **`contaminated=false`**，0 越界，`formal_scoring_allowed=true` | **净提升（`BUG-10/11` 根治）** |
| **墙钟总耗时 / Goal 活跃耗时** | `70.2 min` / `62.7 min` | `128.6 min` / `112.9 min` | **局部劣化（+58.4 min）**：`22:53→23:57`（64m）完成编译 PASS，`23:57→00:17`（20m）含两次 `.hylyre` `pip` 超时与首次整单元独核 `i9`，`00:17→01:01`（44m）耗在 `i10` 在线装 `hylyre` 及无设备持续探测与观察者续轮（归入 `BUG-16` 本地治理） |
| **Story 成文与 `doc/usage.json` 入账** | 无 `AR/story.md`；`usage.json = {}` | 无 `AR/story.md`（受阻于 `M-6` + 无设备）；`usage.json = {}` | **持平未达**（已锁定精确双门根因与离线受管测法） |

---

## 五、跨仓 Maison 问题核对与下一步收敛建议

1. **Maison Issue 状态核定（暂不关单，证据已齐）**：
   - **[Issue #6](https://github.com/sqsqsq/agent-maison/issues/6)（`M-1 / UP-01`）**：3 条关单条件已满足 ①（同候选只编译 1 次）和 ③（无设备保持 `missing_evidence`），条件 ②（独核检出可修反例→单条 `work_unit_evidence`→回派作者修复）因本轮独核 `defects=[]` 未触发；暂保持 `open`，待补强独核知识检出（`BUG-15`）后同轮顺带核销。
   - **[Issue #8](https://github.com/sqsqsq/agent-maison/issues/8)（`M-6 / UP-04`）**：本轮 `225200` 产出了**首份真实 DSH 端到端复现证据**（Turn 2 短答 `"本单的材料就这些。"` 未进 `relatedUsers`，使同轮后续未附新关联用户消息的 15 次 `--next` 持续过滤 `23:00:08` 判档；注：本轮同时叠加了 `SKILL.md:12` 先走 `--prepare-run` 未拿 `source_refs` 导致判档引用工作区 `SR/design.md` 触发 `automatic-request.ts:499` K6 校验），已于 2026-12-24 补充至 [#8 评论](https://github.com/sqsqsq/agent-maison/issues/8#issuecomment-8029637626)。
   - **[Issue #9](https://github.com/sqsqsq/agent-maison/issues/9)（`M-10 / UP-06`）**：已于 2026-12-24 按用户拍板提交，推动正常开发（Goal `goal-phase-runtime.ts:3408` 的 `mode="local"` 与非 Goal `design-delivery-entry.ts:131-133` 的动码后成文）统一在**蓝图完成后、编码开始前**生成并独审 Story，并支持企业规则声明外部系统单（`AR*`）首次成文静默受管归档。
   - **[Issue #5](https://github.com/sqsqsq/agent-maison/issues/5)（`M-5 / UP-03`）**：保持 `open`，待离线受管 Story 用例（如 `auto-topup` / `--deliver-publication`）跑通后回帖收口。
2. **本仓下一步最小高收益修复建议（`rc.12` 机制化收敛方向，先对齐基准再重排批次）**：
   - **修 `BUG-14` 与受理入口顺序（打通 `car-key-sharing` `.docx` 补料与 K6 合规判档）**：① 统一按单开发先调 `check-component-blueprint.ts --prepare-source` 完成盘点确认与导入、取回物化 `source_refs`（`batch-xxx/readable/...`）并引用 `source_refs` 完成七项判档后再调 `goal-mode-entry.ts --prepare-run`（通过 `intakeIdentity` 零重取复用同一 `request.json`）；② `buildConfirmationHandoff` 统计 `items + direct_items` 待导入项与可读原稿中的未到齐配套引用线索（区分 `UX` 与 `IMAGES`，不对微型/无界面单强加固定三角色教条）。
   - **落 `UP-06` 写口权威门禁与首次静默归档衔接**：在 `publish.mjs` 写口机械核验同请求时序用户拒绝/撤回原话、首次未归档态与改稿确认态及同版 `review.current === true` 摘要，启用 `demo` `story-archive-action: true`，并理顺受管已签稿与 `/story update` 的单点权威边界。
   - **修 `BUG-15` + `OPT-D03`（打通五场景工程独核知识检出与权威部分结算门禁）**：① 蓝图阶段将命中规约与模式转化为可测 `AC-*` 或有据不适用结论；② 覆盖 `work-unit-verifier` 全五种阶段组合的启用知识开卷核查与原生 `results[].counterexample` / 四枚举 `review.defects` 映射；③ 外部无设备阻塞仅在已有当前候选整单元独核权威裁决、受管 `compile` 通过、零反例零缺陷且剩余仅为 `ut/testing` 外部缺证时，于主会话交回前结算已证阶段。
   - **修 `BUG-16`（物理清理无效冗余测试、`HYLYRE_PYTHON` 外部干净环境与主会话结算后观察者停机）**：① 物理删除退役 `traffic-card-loss` 及无效冗余测试（同步收口 M16 私有导出符号）；② 通过宿主原生 `HYLYRE_PYTHON` 注入外部预置 `hylyre 0.6.2` 干净环境（工作区零写 `.hylyre`）；③ 待主会话完成阻塞交回与结算后，观察者按外部 `--early-end-ref` 标准 schema 写 `external_blocker` 收工，并补齐 `run_multi_case.py` 的 `doc/reports/request/**` 回流同步。

---

## 六、基准影响核对（按 `AGENTS.md` 门禁）

- **已同步回写的现状追踪文件**：
  1. [doc/spec/DevOps现状优化与问题Checklist.md](../../../../spec/DevOps现状优化与问题Checklist.md)：全量刷新 21 项 `OPT-*`、9 项 `REG-*`、5 项 `UP-*` 的 `2.0.10-rc.11`（`225200`）实跑证据状态（严格保持全部 `OPT/REG` 开启，待用户验收授权），并在第三节新立 `BUG-14`、`BUG-15`、`BUG-16`。
  2. [doc/project/collaboration/Maison契约与问题台账.md](../../../../project/collaboration/Maison契约与问题台账.md)：同步 `M-1 (#6)`、`M-5 (#5)`、`M-6 (#8)`、`M-8`、`M-10 (#9)` 的最新状态，撤回原 `M-7 / M-9` 上推。
- **第二层五组基准修订结论（反向发现先于 `Plan`）**：
  - 按 2026-12-24 用户权威裁定（增补 **`H-71`** 与 **`E-16`**），在编写 `RC.12` 实施方案（修订 7）前先行同步回修 `AGENTS.md:56` 及五组第二层基准（[DevOps原始诉求.md](../../../../DevOps原始诉求.md)、[DevOps设计目标.md](../../../../DevOps设计目标.md)、[DevOps评价标准.md](../../../../DevOps评价标准.md)、[DevOps能力与架构全景.md](../../../../DevOps能力与架构全景.md)、[DevOps需求开发全流程推演.md](../../../../DevOps需求开发全流程推演.md)、[DevOps软件实现设计.md](../../../../DevOps软件实现设计.md)）中关于“Story 统一在蓝图完成后、编码开始前成文”与“外部单首次成文静默归档、仅 `/story update` 人工确认”的全部条款，并同步 `@b0396522`、`#8` `unknown` 规模门及 `needs_owner` 先退作者路径说明。
