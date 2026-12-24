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
| **M-1** | **[Issue #6](https://github.com/sqsqsq/agent-maison/issues/6)**（open） | `2.0.10-rc.8`（`rc.10` 复现） | attended Goal `--next` 待配对命令刷改 `request.json` 摘要，致同候选重复编译且 `work-unit-verifier` 反例回件（如 `rc.10` `i7` 的 2 条反例）因工具调用号失配被丢弃 | **上游 `7e2886e4` 已修，本仓 `demo/framework` 已同步** | 在 `2.0.10-rc.11` DSH 有人值守实跑中确认：① 同候选编译仅执行 1 次；② 独核反例只产 1 次 `work_unit_evidence` 并回派 `work-unit-author`；③ 无设备仍报缺证 → 获用户授权回帖关闭 #6 |
| **M-4①** | **[Issue #7](https://github.com/sqsqsq/agent-maison/issues/7)**（open） | `2.0.10-rc.9` | `extension inspect` 伴随残留清理写盘副作用，扩展自检与适配缺零副作用公开只读检视入口 | **上游 `b0396522` 已修并已同步 `demo`**（本地实测 `extension -- inspect devops --readonly --json` `exit=0`） | 在 `2.0.10-rc.11` 将 `framework-access.mjs` / `adapt-scan.mjs` 的内部模块直载替换为公开 `--readonly --json`、离线验证残留零清理 → 获准回帖关闭 #7 |
| **M-5** | **[Issue #5](https://github.com/sqsqsq/agent-maison/issues/5)**（open） | `2.0.10-rc.5` | 受管 Story 独审区分图义核验（`basis:"source"`）与视觉呈现（`basis:"display"`），以及无 Goal 按 `request_file` 只读查询出版审读适用性（`--publication-status`） | **上游 `f8e98461` + `b5d5fc02/89f21e39` 已实装进 `demo`**（`rc.10` 因前置阻断未走到成文） | 在 `2.0.10-rc.11` 跑通受管 Story 写作、纯文本读者 `basis:"source"` 逐图审读与 `--publication-status` 同版查稿 → 获准在 #5 原帖回传收口 |

### 2.2 本仓已锁定、`b0396522` 仍存在 · 已外发咨询或待裁定协同项

| 台账 ID | 远端状态 | 发现版本 | 问题简述与宿主源码定位 | 影响评估 | 本地拟稿与下一步动作 |
|---|---|---|---|---|---|
| **M-6** | **[Issue #8](https://github.com/sqsqsq/agent-maison/issues/8)**（open，2026-12-24 已提单） | RC.10 后独立程序对照 | `b0396522` 的 request-intake.ts:351–365、454–469 使一部分用户短答后的判断不归原委托。有效判档需要实际物化来源，见 automatic-request.ts:383–388、495–500 | 正常短答后规模可能仍未决，影响成文策略。不是所有选择都失败，后续受理有效判断能够重新计算 | [隔离证据与已发议题记录](2026-12-23-外部单短答续办后七项判档过滤死锁.md)。等待上游答复；本地不改用户原话，不把普通问答交给宿主 |
| **M-8** | **双侧拆分处置（可选项待核）** | `2.0.10-rc.10` | **工程设计人读可见性与模板一致性三点**：<br>① 对 decided_with_authority 核已登记字符串路径和真实结论片段。Markdown 允许完整标题，不要求新增空 ID 标题；<br>② `blueprint-review-projection.ts:547-601` 生成人读 `component-blueprint.review.md` 时折叠丢弃了 `knowledge_assets`、方法 `params/return`、`data_models`（213 行）、`observability` 埋点参数与 703 行契约 DTO，致人读设计评审稿看不到 `plan` 级知识落点；<br>③ `profiles/hmos-app/skills/coding` 内联模板 7 处示范 `.padding({left:16,right:16})` 与目标仓 `UX-01` 方向规约反向冲突 | ① 由本仓 `rc.11` 自解；② 影响人读 `.review.md` 的代码设计可见性；③ 与目标规约存在不同示例，未证造成实际偏差 | 本仓 `rc.11` 先自解 ① 并按目标原件及实际写点复核 ③；② 与 ③ 是否作为体验增强提给 Maison 见 [同份协作核对稿](2026-12-23-外部单短答续办后七项判档过滤死锁.md#附议) 供 Astra 与用户裁定 |
| **M-7** | **可选提优化 Issue** | `2.0.10-rc.10` | `profiles/hmos-app/harness/providers/device-test-request.ts:166 vs :238` 在 `device_policy_unset` 无设备策略时仍先执行 `ensureHylyreReady`（离线 `pip install hylyre` 挂死约 341s）后才走设备门 `SKIP` | 非正确性阻塞，但每次无设备实跑固定空耗近 6 分钟 | 附在协作核对稿末，由用户决定是否顺带提单 |

### 2.3 暂缓观察项（当前 `3.1.0` 不提 Issue，跨版本适配前复查）

| 台账 ID | 观察版本 | 事项 | 当前结论 |
|---|---|---|---|
| **M-3** | `2.0.10-rc.8+` | `sameExtensionVerifierKnowledge` 仅比对直签入口页摘要，不含二级 `devops/knowledge/manifest.yaml` 闭包 | 符合直签协议；由 DevOps 在 `rc.11` 强制独核角色开卷读启用清单并在适配游标核摘要 |
| **M-4②③** | `2.0.10-rc.8+` | `framework-access.mjs` 对 CU 逻辑身份/退役集合与 Goal 已接受活动结算摘要的内部只读加载 | `3.1.0` 下只读运行稳定，不整包提泛化接口请求；待 `story` 分支 `3.2.0` 适配时按最小缺口评估 |
