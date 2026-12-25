# Maison 历史契约快照与已关闭问题归档（按版本/RC 记录）

- **配对现状入口**：当前生效契约与未关闭问题唯一查 [Maison契约与问题台账.md](Maison契约与问题台账.md)。
- **归档规则**：每当一个版本（含候选 RC）结束或切换框架快照，所有**已被新包取代的旧协议快照**及**已完成本仓同版验证关闭、证伪或正式撤回的跨仓事项**按版本/RC 倒序迁入本文件对应章节，确保现状台账零历史堆积。若某已归档问题在后续版本/RC 复发，在现状台账重新立项并回链本页原条目与漏判原因。

---

## 一、`2.0.10-rc.11`（配套 `Maison 3.1.0@b0396522` · 2026-12-24）

### 1.1 本期已完成同版复验并正式关单的跨仓事项

| 原编号 / 远端 Issue | 原始记录文件 | 关闭性质 | 修复提交与本仓同版复验证据 |
|---|---|---|---|
| **M-4① / [Issue #7](https://github.com/sqsqsq/agent-maison/issues/7)**（扩展只读查询实例启停、绑定与桥状态零清理） | [2026-12-22-扩展实例只读检查.md](2026-12-22-扩展实例只读检查.md) | **已解决并关单**（[回传评论](https://github.com/sqsqsq/agent-maison/issues/7#issuecomment-8023784172)，`closed / completed`） | 上游 `b0396522cfa6dee18d5e6607269c81cd948c7a75` 新增 `extension -- inspect [<ability>] --readonly --json`；本仓 `be35db880` 同步 `demo/framework`，`5eb193d81` / `81f1098ca`（实装 `11624e776`）将 `framework-access.mjs:inspectHostExtension` 切换至公开只读 CLI 并彻底删除对内部 `extension-inspect.ts` 的加载；`test_s01::test_s24_public_readonly_inspect_issue7_five_scenarios_and_zero_cleanup` 及主仓 `demo` 实测残留目录零清理（`cleaned: []`）、全量与指定插件绑定一致、正常/停用/单绑定停用/桥损坏四现场全部通过 |

---

## 二、`2.0.10-rc.10`（配套 `Maison 3.1.0@837623e0` · 2026-12-23）

### 1.1 已退场契约基线快照
- **框架身份**：`Maison 3.1.0`，`source_commit: 837623e0dfac63a9bb2650603062fb7a9ff8ce56`（本仓集成提交 `999e6be74`，子树 `4b607474`，固定记录 `f213f3cdc`）。
- **退场原因**：2026-12-23 已由同分支上游 `b0396522`（合入 `#6` 与 `#7` 修复）接替；`story-suite-20261223-035800`（`rc.10` 车钥匙实跑）的历史行为解释仍绑定 `837623e0`。

---

## 二、`2.0.10-rc.8 ～ 2.0.10-rc.9`（配套 `Maison 3.1.0@f9d1757f` · 2026-12-22）

### 2.1 已退场契约基线快照
- **框架身份**：`Maison 3.1.0`，`source_commit: f9d1757f24468dd97398cff90a085450acc809a2`（本仓集成提交 `de727ce18`，子树 `20d9d5e3`，固定记录 `a7d6bbc88`）。
- **关联文档**：`doc/project/collaboration/2026-12-20-Maison受管执行与DSH配置/1222-DevOps联验回交-rc8实跑.md`、`doc/diagnosis/2026-12-22-RC8历史能力实收核查.md`。

### 2.2 本期已撤回或证伪关闭的跨仓事项

| 原编号 / 名称 | 原始记录文件 | 关闭性质 | 关闭依据与最终归宿 |
|---|---|---|---|
| **M-2**（扩展只读核实锚点后本轮用户短答接口咨询） | `2026-12-22-扩展核实本轮用户答复.md`、`2026-12-22-依赖Maison问题独立自审与待提Issue核定.md`（拟稿 B） | **正式撤回** | 用户于 2026-12-22 拍板沿用 `1.9.9` 主会话盘点三段式问答交互，不要求宿主开放私有会话读取口；自审稿中拟稿 B 作废 |
| **#02**（按单开发主会话漏传 `--design-intent` 时的来源回问诉求） | `2026-12-22-按单开发的来源选择.md`、`doc/diagnosis/2026-12-22-RC8首次取材会诊与重测依据.md:108-112` | **自审证伪撤回** | 查核 `RC.8` 事件流证实系 DevOps 旧 `fetch-source.mjs` 对无 `inbox/` 单报 `invalid_locator` 诱发模型绕行；`2.0.10-rc.10` 修好 `#03` 后模型已自主传对 `--design-intent` |
| **联验疑点 1**（Goal 完成蓝图后未立即发 Story 及 `i2` 未手跑 `fetch-source`） | `2026-12-20-Maison受管执行与DSH配置/1222-DevOps联验回交-rc8实跑.md:49-57` | **后半确认（`i2` 取材）、前半重开（见现状台账 `M-10` / [Issue #9](https://github.com/sqsqsq/agent-maison/issues/9)）** | `before_source_binding@1` 确由受理期管道直调；但“本地完整交付排到施工完 `closeout` 才发 Story”于 2026-12-24 经用户权威纠偏（`H-71`）判定为时序缺陷，已在现状台账重立 **`M-10`（[Issue #9](https://github.com/sqsqsq/agent-maison/issues/9)）** 推动移回蓝图完成后、编码开始前 |

---

## 三、`2.0.10-rc.5 ～ 2.0.10-rc.7`（配套 `Maison 3.1.0@7ab78b75 / e2de8090 / 7a7708f7` · 2026-12-20～12-21）

### 3.1 已退场契约基线快照
- **框架身份**：`7a7708f7`（集成 `a8ee5edc`）→ `e2de8090`（集成 `5a58da9b`）→ `7ab78b75`（集成 `bf42249ca` / `5333c89e`）。

### 3.2 本期已验证解决或撤回的跨仓事项

| 原编号 / 名称 | 原始记录文件 | 关闭性质 | 修复提交 / 验证证据 |
|---|---|---|---|
| **M2 / 受管配置白名单拦截**（后台受管角色被 `subagent-model-selection-settings` 拒绝） | `2026-12-20-Maison受管执行与DSH配置/给Maison作者的受管执行配置问题.md`、`1221-Maison回复_DSH受管执行配置与联验方案.md` | **已解决关闭** | 上游 `8961d130` 新增 `agents/deepseek-harness/managed-subagent-model-patch.yaml` 并在 `agent-invoke.ts` 双侧挂载；`e2de8090` 预检及 `RC.8 / RC.10` 真实受管子会话启动验证通过 |
| **12-18 M1**（首次收件失败续办 + `story.validate@1` 终稿专业校验时点） | `2026-12-18-Maison-3.1-交付协作/给Maison作者的DevOps接入问题与能力请求.md` | **已解决关闭** | 上游 `7416116e` 实现并写入正式协议 `§原生收件纠错与正式专业终稿校验`；本仓已绑定 `story-validation` |
| **12-18 M3**（仅出版原件、本地参考图与大 Word 进入 `publication_sources` 同版依据） | 同上 | **已解决关闭** | 上游 `279fef4f` 实现并写入正式协议 |
| **12-18 M4**（工程独立核验共享直接绑定的 `kind: knowledge` 资源） | 同上 | **已解决关闭** | 上游 `aed31989` 实现直签工程知识送达 `initial-design-comparison` 与 `work-unit-verifier` |
| **本地补交材料正式源身份咨询** | `2026-12-21-本地补交材料与正式来源.md` | **正式撤回** | 确认由 DevOps 本地收件箱 `inbox/` 导入与 `fetch-source.mjs` 统一物化签入即可闭环 |

---

## 四、`2.0.10-rc.1 ～ 2.0.10-rc.4`（配套 `Maison 3.1.0@dd32b9a0 / 8a754522` · 2026-12-18～12-20）

### 4.1 已废弃联验包与内置样例
- **废弃资产**：`doc/project/collaboration/2026-12-18-Maison-3.1-交付协作/Maison-3.1.0-Extension-联验-dd32b9a0.zip` 及同名解压子目录（含 `framework-3.1.0-candidate.manifest.json`、`design-story-example@1.2.1`）。
- **废弃说明**：`dd32b9a0` 为早期未晋升联验候选，其接口细节与样例（`1.2.1`）均已被正式 `Br_release_3.1.0` 协议取代，严禁再从该目录取件或参照旧样例字段。

### 4.2 本期已解决或撤回的跨仓事项

| 原编号 / 名称 | 原始记录文件 | 关闭性质 | 修复提交 / 撤回依据 |
|---|---|---|---|
| **12-18 原请求 #1～#4**（提供方自判 Story 成文 `story.publication_requirement@1`、微型单 `trivial` 不升档、正式交付前 `story.review@1` 独审、`story.local_tool@1` 与专用写域） | `2026-12-18-Maison-3.1-交付协作/给Maison作者的DevOps接入问题与能力请求.md` | **已解决关闭** | 在 `dd32b9a0 → 7ab78b75` 全部转正为 `extension-protocol-v1.md` 正式协议接口 |
| **12-18 原请求 #5**（末轮使用记录宿主回调） | 同上 L85–93 | **正式撤回** | 确认无需宿主新增回调，统一由主会话按 `usage-entry` 在向用户交回或相关提交前调 `usage.mjs` 结算 |

---

## 五、`2.0.8 ～ 2.0.9-frozen`（配套 `Maison 3.1.0` 早期 `70249c20 / 69589216 / 108bc1b6` · 2026-11-26～12-04）

### 5.1 已废弃早期协议副本（严禁作为现行依据）
- `doc/project/collaboration/2026-12-04-上游资料与接入协议/extension-protocol-v1.md`（上游 `69589216`，308 行，缺全部 Story 专章且含已退役的 `feature.before_phase_verify@1`）
- `doc/project/collaboration/2026-12-04-上游资料与接入协议/archive/extension-protocol-v1-2026-11-26.md`（上游 `108bc1b6`，257 行）
- `doc/project/collaboration/2026-12-04-上游资料与接入协议/devops插件适配需求-1204.md` 与 `2026-12-04-给Maison团队的DevOps适配答复.md`
- `doc/project/collaboration/2026-12-03-对外说明/` 两份旧快照说明（其中“未接通同版正式独审收件”等早期限制已在 `3.1.0@837623e0+` 解除）

### 5.2 本期已关闭跨仓事项

| 原编号 / 名称 | 原始记录文件 | 关闭性质 | 最终结论 |
|---|---|---|---|
| **11-29 #1**（`provides.skills` 不支持插件内子路径） | `doc/project/maintenance/2026-11-29-AgentMaison扩展接入缺口与复现清单.md` | **已解决关闭** | `70249c20` 起 `extension-loader.ts:149-170` 原生支持 Skill ID 到包内路径映射 |
| **11-29 #2**（旧 1.1 宿主桥自动替换诉求） | 同上 | **改口径关闭** | 正式协议定为旧桥标 `drifted` 默认保留保护，维护者核对后显式 `extension.ts materialize --overwrite` 覆盖 |
| **11-29 #3**（根导航可选隐藏手动 Skill） | 同上 | **非阻断归档** | 属非阻塞体验偏好，现行 3 项中立 `project.entry@1` 摘要已解决根入口膨胀问题 |
