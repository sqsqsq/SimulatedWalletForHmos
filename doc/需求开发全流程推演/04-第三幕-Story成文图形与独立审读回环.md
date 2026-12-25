# 第三幕：Story 成文触发、图形辅助与独立审读退修回环

[返回需求开发全流程推演总览](../DevOps需求开发全流程推演.md) · 十章静态内容合同与工具规格见[软件实现设计/04](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md)

<a id="7-第三幕-Story成文与十章推演"></a>

## 7. Story 成文、十章可达性与独立审读回环

### 7.1 成文义务判定与编码前签发的两个衔接点

宿主先通过 `story.publication_requirement@1`（`story-policy.mjs`）在请求准备阶段核定本单是否必交 Story 与独立审读，再在 `component-design.after_design_completion@1` 时点装配写作知识（`story-write.md`）、终检（`story-validate.mjs`）、独立审读（`story.review@1`）与归档动作（`archive-story.mjs`）（全前缀×规模×意图的完整判定矩阵见 [软件实现设计 · 成文判定矩阵](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#本地成文和远端授权分开处理)）：
1. **微型直改或仅要本地稿路径**：不经过完整蓝图施工时，根据原请求受理身份、规模（`trivial`）与用户成文意图判定成文义务；【目标合同】应在**动码前（或纯交稿不施工时）**签发受管写作者（【当前宿主 `b0396522`】`design-delivery-entry.ts:130–135` 仍把非 Goal `local` 成文的 `publication.command` 排在 `:132` `compile` 之后，无 `closeout` 节点，已并入 [Issue #9](https://github.com/sqsqsq/agent-maison/issues/9)）。
2. **蓝图准入后、编码开始前节点（`component-design.after_design_completion@1`）**：无论是首次需求开发还是 `/story update` 需求增量更新（`--supersede`），在蓝图与独立对照准入后、进入 `coding` 施工前，宿主依据已核定的 `publication.json`（含 `story-policy.mjs` 返回的章合同、`svg.md`、启用知识清单及原件 `rule_refs`）派发受管成文与同版独审。
   - **【当前宿主两项待解阻断（`b0396522`）】**：① 非 `AR*` 单若因简短补料答复未进 `relatedUsers`（`request-intake.ts:352,466`）或七项判档未引用物化 `source_ref`（`automatic-request.ts:499`）导致 `policy.selected === 'unknown'`，宿主在 `design-publication.ts:266` 会先将 `publication.json` 置为 `mode: "none"` 报“本单外部原件的实际规模尚未核定”（本仓先修 `--prepare-source -> source_refs` 引用顺序，短答跨轮过滤待 [Issue #8](https://github.com/sqsqsq/agent-maison/issues/8)）；② `goal-phase-runtime.ts:3408` 当前仅对 `designOnly` 或 `mode === 'archive'` 在编码前执行 `runPublication`，把首次开发与需求增量更新中 `unspecified` 升级所得的 `mode === 'local'` 推迟到施工 `COMPLETED` 后的 `closeout`（待 [Issue #9](https://github.com/sqsqsq/agent-maison/issues/9)）。

### 7.2 阶段 9：受管作者（`design-publication-author`）与 `story_tool` 局部交互链

宿主在隔离写域（默认 `AR/story.md` 及配套正式图目录）内签发 `design-publication-author`。作者不接触维护 CLI，仅通过受管 `story_tool` 完成三步局部闭环（工具输入输出契约见 [同一工具分两条用途](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#从十章到全稿)）：
1. **写前定位**：传入已签物化清单或请求 JSON，在本次临时 scratch 生成到阅读件的相对链接、项目标识与已知正式编号索引（未签入文件仅标 `unverified_not_in_input`，不扩权读取）。
2. **制图与原件复制**：将确需增强空间或跨方泳道关系的 Mermaid 源（`AR/story-src/figures/*.mmd`）连同增强 SVG 送入 `story_tool` 执行安全校验、源哈希戳绑定与同源资源落盘，或一对一复制已授权原型截图到 `AR/figures/`。
3. **交前自查**：将当前 `AR/story.md` 转出结构自查视图，修正缺章、错号、断链或遗漏的正式验收号后再向宿主交回末稿。

<a id="73-Story十章逐章推演"></a>

### 7.3 Story 十章上游输入与跨章耦合动态索引

十章各自的合同身份、推荐表头、非编造禁令与附录七类分项细则，统一在 [软件实现设计 · 十章逐章合同边界](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#73-Story十章逐章推演) 单点维护。下表仅给出动态流转中**“哪一章消费上游哪份产物、改了它牵动哪几章失效”**：

| 章节 | 上游决定性输入来源 | 变更时联动失效的下游章节 | 逐章静态合同与检验分工（唯一维护处） |
|---|---|---|---|
| **1 背景** | 原话／`RR`、会议背景说明、蓝图 `problem / goals` | 第 4 章权威、第 5 章受理／生效双落点、第 8 章主路观察点、第 10 章指标分母 | [04a · 第 1 章背景](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-1-章背景01-background) |
| **2 术语** | 原件名词、会议纠偏、蓝图状态模型、知识 `facts` | **第 3–10 章全篇标准命名、时钟起算点与计数口径** | [04a · 第 2 章术语](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-2-章术语02-terms) |
| **3 范围** | `RR/SR/AR` 对照、会议范围裁定、蓝图 `in_scope / non_goals / decisions_and_gaps` | 第 5/6/8 章不得冒出已排除承诺；第 8/9 章环境与放开门槛同步变化 | [04a · 第 3 章范围](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-3-章范围03-scope) |
| **4 业务方案** | `SR`、会议选型裁定、知识 `patterns/facts`、蓝图 `runtime_data_flows` | 第 5 章落点、第 6 章结果权威、第 7 章回查补偿方、第 10 章规约判定 | [04a · 第 4 章业务方案](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-4-章业务方案04-solution) |
| **5 业务流程** | `UX` 原型与提取图、`RR/SR` 旅程、页面交互模式、蓝图场景 | 第 6 章可见／禁做状态、第 7 章页面异常下一站、第 10 章采用材料图清单 | [04a · 第 5 章业务流程](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-5-章业务流程05-flow) |
| **6 功能说明** | 蓝图节点条件矩阵与数据作用域、启用 `constraints/decision-tree` | 第 8 章临界值与旧回件正反断言、第 10 章存储清除键与接口错误码 | [04a · 第 6 章功能说明](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-6-章功能说明06-features) |
| **7 异常与恢复** | 蓝图写入流副作用与超时补偿契约、`dfx/observability` 规约、代码幂等键 | 第 4 章失败边、第 5 章异常提示、第 8 章边界恢复组、第 10 章错误码与诊断事件 | [04a · 第 7 章异常与恢复](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-7-章异常与恢复07-exceptions) |
| **8 验收** | `story-acceptance.mjs` 提取的正式分母（`from_sources / bound / none`）、蓝图验收条件与待验边界（施工后 `/story update` 或换版复核可补实证） | 反向约束第 1/3/5/6/7/10 章所有正向承诺与限制的可复现性 | [04a · 第 8 章验收](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-8-章验收08-acceptance) |
| **9 交付与上线** | 蓝图部署协作、上线兼容规约与环境前置边界（施工后改稿可补实测未验记录） | 第 3 章外部依赖、第 8 章环境归属、第 10 章默认开关与依赖兼容 | [04a · 第 9 章交付与上线](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-9-章交付与上线09-rollout) |
| **10 附录** | 蓝图契约、存储与配置、命中规约、指标口径、`materials.json` 原件版本 | 按第 2–9 章同一业务名反向提供精确技术值与同版原件可追溯链接 | [04a · 第 10 章附录](../软件实现设计/04a-Story成文规则与十章内容合同-B1.md#第-10-章附录10-appendix) |

### 7.4 阶段 10 与阶段 14：只读终检、独立审读与跨阶段 `needs_owner` 退修回环

```mermaid
flowchart TD
    A["design-publication-author 交回末稿与正式图"] --> V1["宿主原生收件 checkHandback<br/>核写域、资源完整性与身份"]
    V1 -->|"越界或缺资源"| A
    V1 -->|"通过且实例启用 story.validate@1"| V2["story-validate.mjs 只读终检<br/>核章序、编号、链接、正式验收号与 SVG 安全"]
    V2 -->|"counterexample（可修结构/漏号反例）"| A
    V2 -->|"通过（或未启用校验）且要求独审"| V3["design-publication-verifier（独立会话只读）<br/>盲读走主支路 → 回源核六类整项遗漏 → 逐图交 source/display 观察"]
    V3 -->|"稿件表达误导或漏事实"| A
    V3 -->|"正式设计与有效原件本身冲突（story-review.md:27）"| NO["报 needs_owner：宿主先退回同一 author 会话复核（design-publication.ts:1848），<br/>作者确认报 needs_owner 后才跨阶段退原设计责任方（禁止读者或作者擅改蓝图）"]
    V3 -->|"缺必需视觉画面或外部待补依据"| WT["报 waiting / missing_evidence 停等保留现稿"]
    V3 -->|"必审范围齐全且同版通过"| Done["阶段 14：宿主签收 publication.json<br/>（AR* 首次成文由 DevOps 内部静默备份+归档读回；update 提示人工确认，随后进入 coding）"]
```

- **视觉与纯文本读者的能力分流**：自 Maison `f9d1757f` 起（当前已装 `b0396522`，`story-review-observations.ts:300–321`）宿主接收层区分图义与画面观察：当独立读者具备视觉能力且图像或查看件在本次可读范围内时，按 [独立读稿契约](../软件实现设计/04b-Story写域图形增强与独立读稿契约-B2.md#先选读法再决定图形和审查方式) 必须实看同版画面并填报 `basis: "display"`；当角色仅有纯文本能力（或该图仅有 Mermaid/SVG 文本源而无可读画面文件）且无显式 `display_required` 时，凭 `basis: "source"` 核清业务图义并如实注明未目视范围；位图或有目检义务却缺实看条件时如实停在 `waiting`（关于 RC.8 `story-validate` 只读漏号与材料覆盖校验退化的核定见 [问题核定 #32–#36](../diagnosis/2026-12-22-全流程问题三类四分核定与Maison诉求清单.md)）。
