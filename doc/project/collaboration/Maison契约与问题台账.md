# Maison 现行契约与未关闭问题台账（现状）

- **当前维护版本线**：`story-2.0`（在研候选：`DevOps 2.0.10-rc.10 → 2.0.10-rc.11`，配套 `Maison 3.1.0`）
- **配对历史归档**：已废弃的协议快照与已解决/已撤回问题按版本（含 RC 号）统一归入 [Maison契约与问题历史归档.md](Maison契约与问题历史归档.md)，**本页只保留当前生效契约与尚未关闭的事项**。

> [!IMPORTANT]
> **维护与写 `Plan` 前硬门禁**
> 1. **唯一现行契约真源**：只认当前已同步进 `demo/framework/` 的发布件（身份核 `demo/framework/RELEASE-MANIFEST.json`，现行协议唯一读 [extension-protocol-v1.md](../../../demo/framework/docs/evolution/extension-protocol-v1.md)）。
> 2. **设计者写 `Spec / Plan` 前必查必拉**：制定或修订方案前，必须先核本页全部未关闭项，并在线只读检查 `sqsqsq/agent-maison` 对应 Issue 最新回复与目标分支（`Br_release_3.1.0`）最新提交。**凡上游已合入修复或新增公开接口的，必须先拉取构建包并按 [维护操作 §5](../../release/维护操作.md#5-framework-接入操作流程) 更新 `demo/framework` 与 [framework-under-test.json](../../../test/config/framework-under-test.json)，在最新宿主实物上设计，严禁基于过期框架写绕行方案。**
> 3. **结转与复发规则**：某事项完成“上游合入 + `demo/framework` 同步 + 本仓同版验证通过（且远端 Issue 已获准收口）”或“已证伪/撤回”后，在当次版本（或 RC 轮次）收口时迁入[历史归档](Maison契约与问题历史归档.md)对应版本/RC 节下；若后续 RC 复发，重新立入本页并注明 `[复发自 <原版本/RC> · 上次漏判原因]`。对外创建、评论或关闭 GitHub Issue 须按 [Maison-Issue协作.md](Maison-Issue协作.md) 取得用户明确授权。

---

## 一、当前生效 Maison 契约基线

| 字段 | 当前生效值 | 核验依据与能力范围 |
|---|---|---|
| **Maison 版本 / 分支** | `3.1.0`（`Br_release_3.1.0`） | 配套 `story-2.0` 分支（`story` 分支 `3.2.0` 尚未切换） |
| **上游 `source_commit`** | **`b0396522cfa6dee18d5e6607269c81cd948c7a75`**（`2026-12-23T11:31Z`） | 由官方 `scripts/pack-release.mjs` 打包（1,151 个内容文件，`manifest_sha256: 801ae1f2b788...`，零本地框架补丁） |
| **本仓实装与测试固定指针** | 安装提交 **`be35db880`**，Framework 子树 **`e339202ced93636501d7bbf076ed4c14f71a5342`**，固定指针见 [framework-under-test.json](../../../test/config/framework-under-test.json) | 相对 `2.0.10-rc.10` 实跑时的 `837623e0`（`999e6be74` / `4b607474`）更新 9 个框架文件：合入 `#6`（`7e2886e4`）、`#7`（`b0396522`）、`d91fb72d`（Scope 更正恢复授权）、`fafacf8d`（Windows 子进程模块路径） |
| **现行协议唯一入口** | [demo/framework/docs/evolution/extension-protocol-v1.md](../../../demo/framework/docs/evolution/extension-protocol-v1.md) | 含 `story.publication_requirement@1`、`story.local_tool@1`、`story.validate@1`、`story.review@1`（图义 `source` / 视觉 `display` 分离）、`--publication-status` 只读查稿及 `extension inspect --readonly --json` 实例只读查询 |

---

## 二、当前未关闭跨仓问题与诉求（按版本/RC 追踪）

### 2.1 上游已修复并已同步进 `demo/framework` · 待 `2.0.10-rc.11` 实跑复验后关单

| 台账 ID | 远端 Issue | 发现版本 | 问题简述 | 当前状态（`b0396522`） | 关闭条件（达标后迁入历史归档） |
|---|---|---|---|---|---|
| **M-1** | **[Issue #6](https://github.com/sqsqsq/agent-maison/issues/6)**（open） | `2.0.10-rc.8`（`rc.10` 复现） | attended Goal `--next` 待配对命令刷改 `request.json` 摘要，致同候选重复编译且 `work-unit-verifier` 反例回件（如 `rc.10` `i7` 的 2 条反例）因工具调用号失配被丢弃 | **`rc.11` `225200` 实跑部分核销（2/3）**：① 同候选仅受管编译 1 次（`i4`/`i5` 各 1 次，后续 10 次 `--next` 0 重编、`request.json` 摘要恒定）；③ 无设备保持 14 项 `missing_evidence`；② 因独核 `defects=[]` 未触发反例回派分支 | 待 `BUG-15` 激活独核反例检出后同轮验证条件 ②（可修缺陷单条 `work_unit_evidence` 回派 `work-unit-author`）→ 获用户授权回帖关闭 #6 |
| **M-5** | **[Issue #5](https://github.com/sqsqsq/agent-maison/issues/5)**（open） | `2.0.10-rc.5` | 受管 Story 独审区分图义核验（`basis:"source"`）与视觉呈现（`basis:"display"`），以及无 Goal 按 `request_file` 只读查询出版审读适用性（`--publication-status`） | **上游 `f8e98461` + `b5d5fc02/89f21e39` 已实装进 `demo`**（`rc.11` `225200` 因 `M-6` + 无设备未走到成文） | 在离线受管 Story 终点用例（如 `auto-topup` / `--deliver-publication`）跑通受管 Story 写作、纯文本/视觉读者逐图审读与 `--publication-status` 同版查稿 → 获准在 #5 原帖回传收口 |

### 2.2 本仓已锁定、`b0396522` 仍存在 · 已外发咨询或待裁定协同项

| 台账 ID | 远端状态 | 发现版本 | 问题简述与宿主源码定位 | 影响评估 | 本地拟稿与下一步动作 |
|---|---|---|---|---|---|
| **M-6** | **[Issue #8](https://github.com/sqsqsq/agent-maison/issues/8)**（open，2026-12-24 已提单并[补发 `rc.11` 实跑证据](https://github.com/sqsqsq/agent-maison/issues/8#issuecomment-8029637626)） | RC.10 后对照；**`rc.11` `225200` 真实复现** | `b0396522` 的 `request-intake.ts:351–365、454–469` 使简短补料答复（如 `225200` Turn 2 `"本单的材料就这些。"`）未进 `relatedUsers`，同轮后续未补新关联用户消息的 15 次 `--next` 持续过滤 `23:00:08` 的公开七项判档（注：`225200` 同时叠加了 `SKILL.md:12` 未先调 `--prepare-source` 取 `source_refs` 致判档引用工作区路径触发 `automatic-request.ts:499` K6 重置，本仓先修入口顺序，但短答后的 `belongs()` 过滤本身仍无公开 CLI 绕行路径） | **阻断短答补料后非 `AR*` 单的规模核定与 Story 义务**：`design-publication.ts:266` 将 `publication.json` 置为 `mode:"none", reason:"本单外部原件的实际规模尚未核定。"` | 已将 `225200` 脱敏实跑时序补发至 [#8 评论](https://github.com/sqsqsq/agent-maison/issues/8#issuecomment-8029637626)；等待上游答复与修复后同版复验 |
| **M-10** | **[Issue #9](https://github.com/sqsqsq/agent-maison/issues/9)**（open，2026-12-24 已提单并按用户确认收敛范围） | `2026-12-24` 用户权威纠偏 | **首次开发与需求增量更新（`mode="local"`）的 Story 生成时机被推迟到编码之后**：协议时点名为 `component-design.after_design_completion@1`，但 Goal 模式 `goal-phase-runtime.ts:3408-3421` 仅对 `designOnly` 或 `mode==="archive"` 在编码前成文，把正常需求开发与 `--supersede` 需求增量更新的 `mode==="local"` 全部推迟到所有编码+UT+真机测试 `COMPLETED` 后的 `closeout`；非 Goal 模式 `design-delivery-entry.ts:130-135` 亦把 `local` 的 `publication.command` 排在 `:132` `compile` 之后（注：原附带的“宿主新增自动归档策略字段”已按 `H-06 / H-71` 主动从 #9 撤回——外部 `AR*` 单首次成文静默归档纯属 DevOps 内部机制，人和宿主无需感知） | **P0 致命缺陷**：① 违背“首次开发与 `/story update` 需求更新均应在蓝图准入完成后、编码开始前生成并独审 Story”的产品核心要求；② 无真机离线环境下完整开发 Goal 永远走不到 `closeout`（且 `direct-design-publication.ts:100-109` 禁止对 Goal 所属请求从外部调 `--deliver-publication`），导致必交单全程 0 份 `AR/story.md` | 已同步更新远端 **[Issue #9](https://github.com/sqsqsq/agent-maison/issues/9)**（本地核定稿见 [2026-12-24-Story编码前成文与归档确认时机及运行器止损.md](2026-12-24-Story编码前成文与归档确认时机及运行器止损.md)），并在本仓落地 DevOps 内部 `publish --archive --initial-silent` 与 `/story update` 需求更新全链衔接 |
| **M-8** | **双侧拆分处置（可选项待核）** | `2.0.10-rc.10` | **工程设计人读可见性与模板一致性三点**：<br>① 对 `decided_with_authority` 核已登记字符串路径和真实结论片段（**本仓 `rc.11` S22 已自解，`225200` 达成 `8/8` 闭合**）；<br>② `blueprint-review-projection.ts:547-601` 生成人读 `component-blueprint.review.md` 时折叠丢弃了 `knowledge_refs` 精确锚点、12 条十位埋点内码表与 DTO 字段明细（`225200` 复现）；<br>③ `profiles/hmos-app/skills/coding` 内联模板 7 处示范 `.padding({left:16,right:16})` 与目标仓 `UX-01` 方向规约反向冲突 | ① 已解决；② 影响人读 `.review.md` 对精确知识锚点与埋点内码表的直接查阅；③ 模板示例反向示范 | ② 与 ③ 暂留观察（注：原 `M-7` `hylyre` 离线依赖耗时与 `M-9` 无设备重派耗时经核定属本地测试环境预热与观察者及时停机职责，按 `H-06` 撤回不上推） |

### 2.3 暂缓观察项（当前 `3.1.0` 不提 Issue，跨版本适配前复查）

| 台账 ID | 观察版本 | 事项 | 当前结论 |
|---|---|---|---|
| **M-3** | `2.0.10-rc.8+` | `sameExtensionVerifierKnowledge` 仅比对直签入口页摘要，不含二级 `devops/knowledge/manifest.yaml` 闭包 | 符合直签协议；由 DevOps 在 `rc.11` 强制独核角色开卷读启用清单并在适配游标核摘要 |
| **M-4②③** | `2.0.10-rc.8+` | `framework-access.mjs` 对 CU 逻辑身份/退役集合与 Goal 已接受活动结算摘要的内部只读加载 | `3.1.0` 下只读运行稳定，不整包提泛化接口请求；待 `story` 分支 `3.2.0` 适配时按最小缺口评估 |
