# DevOps 需求开发全流程推演

用户说“请开发这张需求单”之后，**开发委托归 Maison，取材业务归 DevOps，和人对话的是当前消费模型。** 受管作者和独立读者只处理各自获发的任务。一个角色发现缺口、另一个角色收到缺口、用户作出选择、原请求采用选择，分别需要证据。

**沿一条需求读**　[总图与分支](#1-全局因果总图) → [谁在执行](#2-角色与权限) → [前后产物](#3-产物与版本依赖) → [取材](#5-第一幕-首屏至有效开发输入) → [知识与施工](#6-第二幕-知识四要点与工程闭环) → [写稿与独读](#7-第三幕-Story成文与十章推演) → [更新、归档和统计](#8-第四幕-演化归档结算与反馈)。

**从结果倒查**　[项目依据与判据](#反查项目依据) · [安装与开关](#4-阶段0-安装启用与适配) · [十章分别怎么写](#73-Story十章逐章推演) · [实际调用与证据边界](#9-双向反查索引) · [本次问题清单](diagnosis/2026-12-22-DevOps需求开发全流程问题清单.md)。

下文按用户委托和接收结果展开。流程图画可能经过的分支，实跑只认当次确实发生的步骤。角色、参数及开关以 §0 的核验版本为准。

---

<a id="0-基线与口径"></a>

## 0. 判断依据与证据范围

### 0.1 版本与对账基线

| 维度 | 本文锁定的核验对象 | 排除范围 |
|---|---|---|
| **应然参考** | 当前项目资料（含在途修订稿）：[AGENTS.md](../AGENTS.md)、[README.md](../README.md)、[DevOps原始诉求.md](DevOps原始诉求.md)、[DevOps设计目标.md](DevOps设计目标.md)、[DevOps能力与架构全景.md](DevOps能力与架构全景.md)、[DevOps软件实现设计.md](DevOps软件实现设计.md)、[模型任务设计.md](project/maintenance/软件实现设计/模型任务设计.md)、[DevOps评价标准.md](DevOps评价标准.md) | 本次用现行项目稿和 @63 评审稿查差异。后补要求不能倒推实现者交回时已违规 |
| **实装可达（现状）** | `story-2.0` 基线提交 `6c4ae5068` 下的 `extensions/devops/` 与目标工程 `demo/` 已装插件（`2.0.10-rc.8`），配对 `demo/framework/`（`Maison 3.1.0`，固定源 `f9d1757f`） | 工作树中 `extensions/devops/` 与 `test/` 下未提交的产品在途修改不计入现状 |
| **实跑实得与受控复现** | 消费模型基准（DSH `DeepSeek V4.1 Flash`）在 RC.8 的实跑记录与同版公开命令受控复现：[RC8首次取材会诊与重测依据](diagnosis/2026-12-22-RC8首次取材会诊与重测依据.md)、[动作钩子发放与Story流程未走全的设计反馈](diagnosis/2026-12-22-动作钩子发放与Story流程未走全的设计反馈.md)、[RC8历史能力实收核查](diagnosis/2026-12-22-RC8历史能力实收核查.md)、[原请求续办使同版编译失效](project/collaboration/2026-12-22-原请求续办使同版编译失效.md) | 单次案例仅作机制路径取证，不升格为通用业务规则 |
| **未证** | RC.8 实跑因前置停等而未抵达、或当前环境无真实外部平台/真机/多模态视觉输入而尚未取得消费模型实证的环节 | 不得为实跑未抵达的步骤编造运行表现 |

### 0.2 从安装到实际接收

判定时按下面的环节逐一取证。相邻两项之间都可能中断。文件、角色输入和工具执行各有证据，层号只作查找标记。

```text
L1 已安装（文件落入 <ext>/devops/）
 └─> L2 已登记。还要分清实例是否启用、当前用途是否选中
      └─> L3 已签发。记录实际正文、链接、引用或动作调用
           └─> L4 实际读到。看内联内容或实际返回的原件与截断范围
                └─> L5 已采用（条件、例外与权限改变模型当次设计、代码、测试或成文选择）
                     └─> L6 产出实物（通过写域与原子校验落盘为蓝图、代码、测试报告、story.md 或回执）
                          └─> L7 下游实收。说明按哪一版判定、由谁继续
```

---

<a id="1-全局因果总图"></a>

## 1. 一次需求如何推进

### 1.1 先读两张图，再沿角色与产物核实

以用户要求完整开发一张已有单据为主线。先区分“会话收到委托”和“宿主已经把有效材料签给设计者”。两者之间还有取件、提问、确认、材料交接。这一段既可能在正式绑定前由主会话办理，也可能在已指认来源的原请求返回等待后办理。图中虚线是实跑观察到的绕行。

```mermaid
flowchart TD
    U["用户提出委托"] --> I{"当前会话识别终点"}
    I -->|独立操作| S["取件、更新、归档等按委托交回 §8"]
    I -->|无单且符合直改条件| T["直改与验证，按实际身份结算"]
    I -->|按单开发| M["Maison 接收开发委托"]
    M --> A["DevOps 取件与本轮盘点"]
    A --> Q{"材料范围已明确？"}
    Q -->|未明确| P["当前会话展示缺口与收件位置"]
    P -->|用户作答| Q
    Q -->|已明确| F["处理到件，核实际采用的版本"]
    F --> B["原请求绑定及签发"]
    B -->|缺选择或材料| A
    M -.仅传主体，未选择来源.-> X["只剩用户原话，扩展没有被调用"]
    X -.实跑仍进入设计.-> D
    B -->|有效来源| D["独立预期、设计、质询与准入 §6"]
    D -->|有反例| R["交原责任方复核或请人裁定"]
    R --> D
    D -->|达到下一步条件| Z["按委托决定施工和写稿时点"]
```

常规本地稿随完整开发在工程收尾时交付。只做设计、等待施工批准和要求先归档的委托有不同终点。具体条件见 [Goal 对交付顺序的判断](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3305)。微型任务可能直接凭原请求事实交付，不会为了画全流程而补建蓝图。

```mermaid
flowchart TD
    Z{"委托终点及实际依赖"}
    Z -->|仅设计或独立交稿| DO["按本次义务交设计或稿件，不施工"]
    Z -->|原话要求施工前批准| AP["先等明确批准，尚未触发写稿"]
    AP -->|获准后重核义务| Z
    Z -->|归档须先完成| PRE["先成文、按需独读与归档"]
    PRE -->|读回未完成| WAIT["保留原请求，等待所缺条件"]
    WAIT -->|条件变化| PRE
    PRE -->|获准施工| PLAN
    Z -->|完整开发| PLAN["单结果或按 CU 交施工任务"]
    PLAN --> W["施工作者编写代码与测试"]
    W --> V{"独立核验与工具证据"}
    V -->|可修的反例| W
    V -->|仍缺证据| E["保留未完事项，不能签完成"]
    E -->|取得新证据| V
    V -->|工程义务已满足| B{"还有未交的稿件义务？"}
    B -->|需要| A["受管作者、已启用校验与相应独读"]
    A -->|退回| A
    A -->|上游决定有误| DE["回设计或工程责任方"]
    DE -->|核新版本的受影响范围| PLAN
    A -->|已接收，按授权核渠道结果| C["原请求核对全部应交结果"]
    B -->|免稿或前置结果仍有效| C
    DO --> C
    C -->|本次委托完成| O["按真实身份结算并向人交回"]
```

阶段号用于查找功能，不表示先后。例如 7a 的独立预期可早于 6 的设计稿。施工前交稿只解除相应依赖，后续工程仍按原委托推进。仅设计与直接出版的完成也不授予施工权。交付时仍有版本或依据变化，既有受理与可复用的成果分别判断。

**实跑走到了哪里。** [本次记录](diagnosis/2026-12-22-RC8历史能力实收核查.md)走了第一张图的虚线。前台读到已有技术稿，没有发出材料问题。独立预期、设计、设计对照和施工随后发生。运行仍在施工核验时，前台自己写出一份稿。保全件不能证明第二张图中的正式出版、独读、归档和收口已经发生。

### 1.2 委托形态与全链路分流矩阵

不同起点决定了哪些阶段被激活、哪些被合法跳过、哪些在实装中存在分流断口：

| 用户委托形态 | 规模与单据属性 | 取件与补料确认 | 蓝图、独立预期与 CU | 施工与工程独核 | Story 成文与独立审读 | 收尾与结算入口 |
|---|---|---|---|---|---|---|
| **“请开发 ARxxxxxx”**（系统单主线） | `AR*`，`medium` / `complex` | **实装指引**：在原开发委托内，主会话用 `init --session-ref` 拉单并问人补料，再 `import` 落 `source_selection` 供 `fetch-source.mjs` 物化。<br>**实装差异**：漏传 `--design-intent` 时跳过 `fetch-source.mjs`（见 `G-1`） | 完整蓝图 + 八章评审稿。预期与设计分别产生，再由 `comparison` 核对。单结果不拆 CU，多独立交付物拆 CU | `work-unit-author` ↔ `work-unit-verifier`（`compile` / `ut` / `testing`） | **必交十章 Story + 必过独审**（常规在施工 PASS 后 `closeout` 执行） | `usage --finalize --feature <AR> --run-id <run>` |
| **“修复 ARxxxxxx 一处文案”**（微型系统单） | `AR*`，`trivial` | 同上（按单办理仍核材料） | **按微型任务处理**（`acceptance.kind = "none"`） | 按 `trivial` 轻量编码与核验 | **必交 Story + 必过独审**（`story-chapters.json` 规定 `AR` 前缀微型也不豁免） | 完整闭环须走受管 `--run-id`（仅交稿走 `--request-file`）。`--direct` 仅能结算代码检查原件，不覆盖 Story 出版与独审 |
| **“请开发 SR/本地单号”**（非 AR 本地单） | 非 `AR` 单号，`small` / `medium` / `complex` | **实装指引**：主会话先 `status` 盘点本地材料并问人补料。<br>**实装差异**：仅 `SR/design.md` 无 `inbox/` 时被拒收，且 `DIRECT` 未入 `selected_items`（见 `G-4`、`G-5`） | `small` 走短设计（绑定 `acceptance_ids`）。`medium`/`complex` 走完整蓝图 | 同标准工程链 | `small` 默认免写（明示要稿才写）。`medium`/`complex` 默认必写（明示不要稿时先处理必交冲突，见 §7.1） | 同上。免写 Story 时仍须结算工程步骤 |
| **按指定本地目录开发**（`local:<dir>`） | 显式目录 | `fetch-source.mjs:208` 直走 `direct_acquire` 递归读取该目录（含名为 `review/` 的普通资料子目录），显式普通目录与按单目录的确认边界不同，若用目录定位来办理整单，此分支本身不核本轮选择 | 按规模走短设计或完整蓝图 | 同标准工程链 | 按前缀、规模与用户明示判定 | `usage --finalize` |
| **只依指定文件或无单日常修改** | 按真实委托判档 | 无单直改不建收件箱。仅指定文件不意味着用户授权扩大取材 | 无蓝图、短设计或正式设计取决于实际判档 | 仅在原生允许的范围直改，其余按签发处理 | 见 §7.1 | 只有符合直接微改条件、没有受管运行时才按 `--direct` 记账 |
| **纯设计或仅交业务稿** | 原话限定终点 | 按实际来源办理 | 纯设计按原意和判档办理，已有依据的独立交稿不重复设计 | 不自行进入施工 | 仅当需要交稿才进入直接成文及相应独读 | 按实际运行或直接请求身份结算 |
| **要求批准后施工** | `construction_waits_for_approval` | 沿原委托 | 先看已取得的正式依据 | 未批准时等待 | [宿主在成文判定前返回等待](../demo/framework/harness/scripts/utils/design-publication.ts#L1231)，这个条件本身不触发写稿 | 沿原请求接续，未完成时不能结清 |
| **归档必须先行** | `archive` 且非延后 | 沿已确认的单据 | 需有效设计依据 | 归档依赖解除后按原权限施工 | 受管写稿、核稿、归档与读回。当前 demo 未启用受管归档绑定 | 前置完成不代签最终交付 |
| **`/story init <单号或目录>`** | 纯取件独立命令 | 拉取系统单或读取本地目录，交本批原件及实际转换结果 | **不建 `.classify.json`、不做正式导入合稿、不建蓝图** | 不执行 | 不执行 | **一步一止**，纯取件不记 `usage` |
| **`/story update <单号>`** | 已有单演化 | 材料更新时先盘点，AR 先取本轮回执。已有明确选择不重复问，导入后再 `inputs` 冻结前像 | 无稿单给出原责任人及待交内容，不证明已被原请求接收。行为变更回原 Goal / `--supersede` | 仅措辞/图面改动不重绑工程。按已接受、未决或仍有冲突的行为意见判断工程复核，保留原判不自动算行为改变 | 候选编辑 `candidates/story.md` + `apply` 三方合入 + `close`（不改 `publication.json`，不自授独审） | `update --action close` 内部直接记 `story update` 轮次与耗时 |
| **`/story archive` / `restore` / `adapt` / `stats` / `feedback`** | 独立运维与渠道命令 | 不走需求补料 | 不执行 | 不执行 | `archive` 强核同版有效原生独审与远端基线。恢复不改本地正文，适配另有目标仓写域 | 一步一止，均不调用 `usage --finalize` |

---

<a id="2-角色与权限"></a>

## 2. 参与角色、会话隔离与读写权限边界

全流程涉及七类受管子 Agent、一个消费模型主会话、人类授权方，以及四个系统/宿主承载层。各角色的出现时机、上下文继承关系与写盘边界如下：

### 2.1 执行体、会话共享与权限总表

| 真实角色标识 | 扮演者与出现时机 | 会话隔离 / 共享关系 | 首屏可见内容（L3） vs 须主动打开（L4） | 允许提问 / 调用能力 | 写权限边界 | 谁接收其产出 |
|---|---|---|---|---|---|---|
| **用户（需求方 / 授权人）** | 发起委托、补料确认、裁决范围与业务冲突、授予远端覆盖与恢复许可 | 位于主会话交互端 | 看到主会话展示的已到/缺项清单、冲突问题或阶段结果 | 发起自然语言或 `/story` 命令 | 可手工向 `<单目录>/inbox/` 放文件，或手工编辑现场 `AR/story.md`、知识清单 | 主会话。手工改稿在 `update` 中作为现场 `L` 被保护 |
| **消费模型主会话（Main Session）** | 全程驻留。承担首屏分流、材料盘点问答、`attended` 模式下驱动 `--next`、独立 `/story` 操作与最终 `usage` 结算 | 与所有受管子 Agent **不共享会话上下文**。仅通过 `request.json`、落盘文件与 CLI 回件交接 | **已见**：`AGENTS.md` / `CLAUDE.md`（含 `/story` 跳板、3 条 `project.entry@1` 摘要、组件设计入口）。<br>**须主动读**：`story/SKILL.md`、`protocol.md`、`inbox_import.md`、`update.md`、启用知识原文 | **唯一能直接向人提问的执行体**。实际可用命令受当前客户端及工程授权限制 | **协议应然**：受管开发期间只跑宿主返回的 `execute_command` / `next_command`，不得直写业务码或 `AR/story.md`。<br>**物理现状**：宿主 `phase-write-boundary.ts` 写围栏仅包裹受管子 Agent 调用，不拦截主会话自身终端写盘（RC.8 中主会话在正式运行未完成时直接改写了业务码与 `AR/story.md`） | 用户、Maison `goal-mode-entry.ts`、`story-cli.mjs` |
| **`initial-design-expectations`** | 蓝图发现启动时，建立独立于实现方案的用户可观察预期 | **独立只读会话**。其 `providerSessionId` 在兼容时会被后续 `initial-design-comparison` 复用 | **已见**：原始用户消息与物化需求材料。<br>**故意隔离**：宿主在 `goal-phase-runtime.ts` 中对其**排除默认扩展工程知识**，防止项目内部习惯污染用户视角预期 | 只读文件工具。不能向人提问、不能调外部系统 | **不写业务文件**（结构化终答由宿主落盘为预期工件） | `initial-design-comparison`（通过宿主对照入参） |
| **`initial-design-author`**（退修时为 **`design-repair-author`**） | 阶段 4–6 工程调研、会议解读、知识采用与蓝图起草/返修 | 作者受管会话（与 `expectations` / `comparison` 严格分离） | **已见**：`blueprint/author.md` 全文、`project.entry@1` 绑定引用、物化来源清单与路径。<br>**须主动读**：`knowledge-task.mjs` 输出或 `knowledge/manifest.yaml` → 适用知识全文与末尾例外、`meeting-read.md`、目标仓真实业务源码 | 可执行只读查询命令与读文件。遇阻塞缺证或真冲突通过结构化缺口交宿主回传，不直问用户 | 仅限宿主签发的蓝图输出域（`component-blueprint.yaml` 等）。宿主据此物化八章 `component-blueprint.review.md` | `initial-design-comparison`、后续 CU 拆解器、`work-unit-author`、`design-publication-author` |
| **`initial-design-comparison`** | 阶段 7b 独立设计对照与准入审查 | **只读核验会话**（优先复用 `initial-design-expectations` 的会话，不得复用作者会话） | **已见**：独立预期、候选蓝图、八章评审稿、`readExtensionVerifierKnowledge` 选出的扩展知识。<br>**本次实收**：宿主按 `kind: "knowledge"` 把 `story-update-entry.md` 与 `usage-entry.md` 连同 `protocol.md`、`blueprint/author.md` 一并送入独核列表 | 只读文件工具。禁跑作者脚本、禁改蓝图 | **不写业务文件**（仅回结构化准入结论、`unassigned` 预期漏项与 `knowledge_findings`） | Maison 准入门禁。不通过则转交 `design-repair-author` 或 `needs_owner` |
| **`work-unit-author`** | 阶段 11–12 单结果请求或单个正式 CU 的业务编码、单测编写与返修 | 本次单结果施工沿用设计作者的会话。子任务名变化不能证明新建了上下文 | **已见**：宿主 `assembleKnowledge` 将 `coding/author.md`、`ut/author.md`、`testing/author.md` 三页装入同一份任务，三者不一定同屏可见（按整串全等去重），附蓝图/CU 契约、允许写路径与上轮独核反例。<br>**须主动读**：启用项目知识原文、上下游消费点真实源码 | 在宿主授予的施工权限内读写目标代码与本地测试，并在回报中声明 `self_checks` | 仅限当前请求或当前 CU 绑定的业务源码与测试路径。禁写 `AR/story.md`、蓝图或 `doc/usage.json` | `work-unit-verifier` |
| **`work-unit-verifier`** | 阶段 13 独立工程核验（选择所需检查、查证与交回判词，工具由宿主调度） | **独立只读核验会话**（与 `work-unit-author` 会话硬隔离） | **已见**：候选变更范围、验收条款、已有工具报告摘要、本次核验知识清单含设计、编码、UT、testing 的方法和项目入口页。<br>**须主动读**：被改源码、全部下游消费点源码、二级启用规约原文 | 选择调度宿主受管验证工具（`compile`、`ut`、`testing`），只读检查代码 | **零业务写盘**。不代改代码、不补写测试、无真机不代签通过 | Maison 施工门禁（`work-unit-construction.ts`）。退修回 `work-unit-author` |
| **`design-publication-author`** | 阶段 9 受管 Story 十章写作、增强 SVG 制作与退稿返修 | **受限出版作者会话**。宿主 `publicationRoleSessionConflict` 强制禁止与 `design-publication-verifier` 共享 `provider_session_id` | **已见**：`story-write.md` 全文、已签 `sources` / `rule_refs`（含 `story-chapters.json#publication`、`svg.md` 及全量启用知识路径）、签发写域与 `scratch_dir`。<br>**须主动读**：`story-chapters.json` 各章合同、已签物化来源与蓝图、适用知识原文 | 可调用原生 `story_tool`（绑定 `story-local-tool` -> `story-tool.mjs`）做写前定位、同号 SVG 绑定/渲染、原件同字节复制与交前自查。**禁跑 `view` / `update` / `archive`** | 严格围栏：`AR/story.md` + `manifest.yaml` 声明的 6 个资源目录（`AR/story-src/figures`、`AR/story-src/views`、`AR/figures/local`、`AR/figures/publish`、`AR/figures/original`、`AR/attachments`）+ 本次 `scratch_dir` | `story-validate.mjs`（若启用）→ `design-publication-verifier` |
| **`design-publication-verifier`** | 阶段 10b 独立读者盲读与来源反查 | **独立只读读者会话**（与 `design-publication-author` 会话硬隔离） | **已见**：`story-review.md` 全文、本版 `AR/story.md`、签入图示对象与查看件、宿主注入的 `storyReviewCapability`（视觉能力声明）、正式设计及 `rule_refs`。<br>**须主动读**：`story-chapters.json`、物化需求原件、启用知识原文与末尾例外 | 只读文件与（支持视觉时的）图像查看工具。**禁运行任何命令、禁代改稿或图** | **不写业务文件**（返回 `ready` + `observations`、退作者反例、`waiting` 或 `needs_owner`） | Maison 出版门禁。退稿回 `design-publication-author`，`needs_owner` 回设计或施工责任方 |

**实跑中谁沿用了上下文。** 对照[运行各阶段](../output/story/story-suite-20261222-035200/cases/car-key-sharing/20261222-034917-37864-da588504/artifact/goal-runs/ISSUE-206-run-1/phases)的 `request-e1.json`、`execution-prompt.md` 和 `accepted-agent-events-e1.jsonl`。角色表里的“已见”指任务提供的输入，实际打开文件、读完、采用和交付还需分别核实。

| 会话 | 在这一次运行中处理的角色 | 能从记录确定什么 |
|---|---|---|
| 主会话 | 首次委托、工具调用、接续、最终答复 | 打开过 Skill 与技术稿，未发出补料问题。后来自己落稿，未形成受管作者的回件 |
| 作者会话 | i2、i3 初始设计作者 → i5 施工作者 | i2 查了业务知识。i5 同时收到三类工程方法，工具调用里查过蓝图和钩子。不能把 i2 的读取算作 i5 具体采用 |
| 独立会话 | i1 独立预期 → i4 设计对照 → i6–i9 施工核验 | 首次预期没有默认扩展知识。后续对照可查共享知识，曾打开规约。i10 签发指向这一会话，没有同等交回记录 |
| 正式成文和独读 | 本次没有走到 | 下文 §7 说明正式合同，不能用本次主会话的稿件证明作者或独立读者执行过 |

会话标识一致只证明接续关系，不能证明较早内容在后续仍然完整可见。另一个项目或新 CU 的会话归属按该次签发判断。

### 2.2 四层系统职责切分

- **Maison（`demo/framework/`）**：拥有需求受理（`request-intake.ts`）、阶段状态机（`goal-phase-runtime.ts`）、子 Agent 装配与会话隔离、写域围栏、工具报告指纹校验（`work-unit-tools.ts`）、出版物状态机（`publication.json`）及客户端桥物化（`extension.ts`）。不理解具体业务规约，也不解析外部需求平台协议。
- **DevOps 通用机制包（`<ext>/devops/base/`）**：在 `manifest.yaml` 中声明 14 项扩展绑定（8 项 `required`）与 **1 个顶层入口 Skill（`/story` → `story/SKILL.md`）**，并由该入口按子命令内部转读两份子路由 Skill 文档（`story-adaptation/SKILL.md`、`story-stats/SKILL.md`）。负责材料盘点/导入转换、三类项目知识协议、Story 成文策略/十章合同/图文辅助/机械终检/独立读稿指引、独立增量更新三方合并、归档恢复前置核验及使用账本结算统计。
- **目标业务工程（如 `demo/`）**：持有业务源码、私有三类知识及启停游标清单（`<ext>/devops/knowledge/manifest.yaml`）、环境对接脚本（`<ext>/devops/adapters/scripts/{story.js,token.js,fetch.js,archive.js,restore.js}`）、可选反馈技能（`<ext>/devops/adapters/skills/feedback/`）、需求现场目录（`doc/features/<单号>/`）与使用记录账本（`doc/usage.json`）。
- **外部需求系统（内网平台 / `demo` 本地替身）**：持有 `AR / SR / RR` 远端单据正文、评审回稿与附件。仅通过目标仓 `adapters/scripts/` 在明确触发 `init`（`AR*`）、`publish --archive`、`publish --restore` 时交互。

---

<a id="3-产物与版本依赖"></a>

## 3. 哪些产物互相依赖，何时失效

读图时沿实线找接收者。虚线代表可能改变已有结果的反馈。文件存在只能证明它已落盘。是否可复用还取决于本次委托、输入版本和接收方的判断。

```mermaid
flowchart TD
    U["委托原话与材料选择"] --> M["原请求及本单来源"]
    S["需求系统、本地单、收件箱"] --> B["本批原件、阅读件和图"]
    B --> M
    M --> E["独立预期"]
    M --> A["发现和设计"]
    K["项目事实、规约、模式"] --> A
    A --> BP["蓝图与受影响契约"]
    BP --> V["独立设计对照"]
    E --> V
    V -->|采用| C["签发给施工者的工作与验收依据"]
    C --> W["代码、单测与验证原件"]
    W --> R["独核报告及正式接收结论"]
    E --> R
    R -.工程反例.-> C
    V -.依据矛盾.-> A
```

```mermaid
flowchart TD
    M["原请求、有效材料与正式决定"] --> P{"本单是否交稿"}
    P -->|是| A["作者的正文、图源、显示件"]
    A --> V["同版检查及独立审读"]
    V -.表达问题.-> A
    V -.依据问题.-> M
    V -->|已获接受| F["本地交稿"]
    F -->|另有授权| E["归档前备份、上传与读回"]
    E -->|明确恢复指定备份| T["远端恢复及读回"]
    F -->|新材料或意见| U["核被评版、前像和本次变化"]
    E -.回流意见.-> U
    U -.改变承诺.-> M
    U -->|仅稿件变化| L["独立更新结果与复核范围"]
    P -->|合法免稿| G["按委托核工程结果"]
    G --> I["按实际工作与接受记录结算"]
    F --> I
    L --> I
```

两张图分别展示工程消费和人读交付。Story 不能替工程定义新承诺。结算箭头表示活动来源，整单是否完成仍由原请求核定。

### 3.1 正式产物与中间产物对照、复用与失效规则

| 产物位置 | 性质 | 写入者 | 直接消费者 | 复用条件与换版失效后果 |
|---|---|---|---|---|
| `<单>/inbox/**` 与 `.classify.json` | 原始输入区与人工分类表 | 人类放件。主会话写 `.classify.json` | `story-cli import`、`update --action status` | 原件在收件箱长期保留不删。同名异版进 `.backups/local/`。未分类新件阻塞 `import` 且零改索引 |
| `<单>/materials/batch-*/.batch-receipt.json`（默认位置） | DevOps 批次回执，区别于渠道回执和 `inbox` 到件 | `init` 解析输出根，`material-batch.mjs` 写本轮回执 | 按本轮定位查询、选择、比较 | 指定其他输出位置时以实返路径为准。`findMatchingBatchReceipts` 在本单 `materials` 下查找，不能以目录最新时间代替身份 |
| `AR/story-src/materials.json` 及 `RR/prd.md`、`SR/design.md`、`AR/design.md`、`AR/story-src/upstream.md` | 独立材料索引与合并阅读稿 | `materials.mjs`（经 `import`） | `fetch-source.mjs`（读 `notes.source_selection`）、`story-cli status`、`update-comparison.mjs` | 阅读稿若被人工手改，`import` 将其记入 `held` 绝不覆盖。`source_selection` 若 `session_ref` 或 `user_id` 与当前 `request.json` 不符，`fetch-source.mjs` 立即报 `selection_identity_mismatch` 拒绝继承旧选择 |
| `component-design/request.json` | 原请求，可能尚缺来源 | 宿主设计入口与运行时 | 设计、取材、受管核验及结果查询 | 续办可能改变会话观察记录。本次请求文件被列入编译证据，记录变化影响原工具结果的复用，见 §6.3.2 |
| `external-source/…/batch-*/requirement-source-materialization.json` | 受管正式来源批次 | `fetch-source.mjs` | `initial-design-expectations/author/comparison`、`design-publication-author/verifier`、`story-tool.mjs` | 首次取材使用当次批次目录。原请求可复用仍有效的物化结果，不保证再次调用动作。重新取材时核本轮原件，已确认版本发生变化与初次缺件是不同结果 |
| `<ext>/devops/knowledge/manifest.yaml` | 目标仓启用清单与适配游标 | 目标仓及获准适配者 | 成文规则、工程作者与独核 | 成文侧可把启用原文纳入 `rule_refs`。工程核验的绑定比较只看直接签入项。必须分别看本版实际引用和引用者处理，不能把其中一处的变化推广到全部阶段 |
| `component-blueprint.yaml` 与 `component-blueprint.review.md` | 正式工程设计真源与八章可读投影 | `initial-design-author` 写 YAML。宿主生成 `.review.md` | `initial-design-comparison`、CU 构造、`work-unit-author`、`story-acceptance.mjs`、`publish.mjs` | 承接旧 1.x 退役的 `Spec / Plan`。蓝图重修后旧 `publication.json` 的 `basis.design.sha256` 失效，Story 须按新蓝图重验。归档要求系统侧附件时校验八章投影一致性 |
| `AR/story-src/figures/<id>.mmd` / `<id>.svg` 与 `AR/figures/publish/<id>.svg` | 正式可编辑图源与带绑定显示图 | `design-publication-author` + `story-tool.mjs`（或独立 `view` + `story-tool.mjs`） | `AR/story.md`、`story-validate.mjs`、`design-publication-verifier`、`publish.mjs` | 显示 SVG 内嵌规范化 `.mmd`（CRLF→LF）的 SHA-256 注释。正文与镜像 `.mmd` 不一致标 `source-drift`，`.mmd` 更新而 SVG 未重制标 `svg-stale`，无绑定注释标 `svg-unbound`，均禁止切入或通过正式校验 |
| `<scratch_dir>/prewrite.md` 与 `precheck.json` | 受管写作临时辅助派生件 | `story-tool.mjs` | 仅 `design-publication-author` 当次自读 | 不进正式目录、不进交付集。改稿后旧 `precheck.json` 的 `checked_document_sha256` 立即与新正文失配，且不替代宿主 `story-validate` 或 `story-review` |
| `AR/story.md` 与 `publication.json` | 业务稿、宿主持有的出版决定和结果 | 正式稿由受管作者编写，已有独立稿可按实际授权更新。只有宿主写出版状态 | 人读、独审、改稿、授权上传与结算 | 本地变化与正式接收分判。只有决定但无稿件和读者回件时，不能从本地同名文件推断已签收 |
| `AR/story-src/updates/<id>/record.json` 与 `candidates/story.md` | 独立更新记录及候选 | 更新程序和获权作者 | 三方合并、比较、结算与撤回 | 已关闭的材料版本可供下轮比较。撤回还要有本轮写后归属，只有写前像不够 |
| `.usage-id`、`AR/story-src/usage-pending.json`、`doc/usage.json` | 需求身份锚点、两阶段写恢复日志与项目使用账本 | `usage.mjs`（经 `usage --finalize` 或 `update close`） | `/story stats`（`stats.py`） | `.usage-id` 首次按原始开工时间独占创建后永不改写。中断重跑靠 `usage-pending.json` 的 `confirmed_ids` 与前后步骤快照幂等恢复，防重复累加 |

---

<a id="4-阶段0-安装启用与适配"></a>

## 4. 前置条件：阶段 0 安装、启用、升级与知识/渠道适配

以目标仓已安装并启用本次所需能力为起点。`/story adapt` 区分通用接入、目标仓知识与渠道用途。一个用途尚未具备，并不意味着所有独立操作和工程任务都不能办理。

### 4.1 目录所有权与内外网包物理边界

安装后 `<ext>/devops/`（`<ext>` 由目标仓 `framework.config.json > paths.extension_dir` 指定，缺省 `doc/extensions`）按目录切分四方所有权：

1. **`<ext>/devops/base/`（通用机制包，归 DevOps 发行包）**：由 Maison 原生 `extension.ts install` 整目录写入或升级，登记进 `<ext>/manifest.yaml` 的 `plugins.devops.files` 摘要表。不得包含特定目标仓业务知识、测试替身或内网凭据。
2. **`<ext>/devops/knowledge/` 及 `manifest.yaml`（私有业务知识树，归目标业务仓）**：存放 `facts`、`constraints`、`patterns` 三类 Markdown 原件及唯一激活清单 `<ext>/devops/knowledge/manifest.yaml`（仅允许顶层字段 `entries`、`adapted_for`、`reviewed_knowledge_digest`，出现旧 `adapters` 字段直接报错拒绝）。机制包升级绝不覆盖此目录。
3. **`<ext>/devops/adapters/`（环境对接层，归目标环境 / 内网发行）**：
   - `adapters/scripts/`：需求系统 CLI 与模块（`story.js`、`token.js`、`fetch.js`、`archive.js`、`restore.js` 等），凭据由 `token.js` 进程内解析，命令行禁止传位置密钥。
   - `adapters/skills/feedback/SKILL.md`：可选工具问题反馈技能（外网通用 `base/` 包不带此目录。`demo` 环境装有模拟写本地临时目录的 `story-feedback-mock`）。
4. **`<ext>/devops/.adapt/`（本机一次性适配临时目录，不入 Git）**：仅在用户显式执行 `/story adapt`（或安装后选“现在适配”）实际写临时件时按需创建，并自动补写 `.adapt/.gitignore` 忽略 `knowledge-review.md`，不改动目标仓根 `.gitignore`。只读 `--status`、普通 `/story`、干净克隆或选“稍后”均零创建。

### 4.2 插件声明的 14 项绑定与 `demo` 实装开关对照

`6c4ae5068:extensions/devops/manifest.yaml` 共声明 **1 个顶层 Skill（`story`）与 14 项绑定**（其中 8 项标 `required: true`）。对照 `demo/doc/extensions/manifest.yaml` 的实装状态如下：

| # | 绑定 ID | 宿主调度时点 `at`（及 `phase`） | 类型 | 引用文件 `ref` | 包默认开关 | `required` | `demo` 实装状态 | 实际送达方式与作用范围 |
|---|---|---|---|---|---|---|---|---|
| 1 | `story-update-entry` | `project.entry@1` | `knowledge` | `base/hooks/shared/story-update-entry.md` | `true` | **`true`** | **`true`** | `summary` 物化进 `demo/AGENTS.md` 首屏。同时被 `3.1.0` `readExtensionVerifierKnowledge` 选入工程/设计独核知识列表 |
| 2 | `project-knowledge-entry` | `project.entry@1` | `knowledge` | `base/skills/story/reference/knowledge/protocol.md` | `true` | **`true`** | **`true`** | `summary` 物化进 `demo/AGENTS.md` 首屏。指示所有角色在决定或直改前打开 `protocol.md` 与启用知识原文 |
| 3 | `usage-entry` | `project.entry@1` | `knowledge` | `base/hooks/shared/usage-entry.md` | `true` | 未声明 | **`true`** | `summary` 物化进 `demo/AGENTS.md` 首屏。同样被 `3.1.0` 宿主选入独核知识列表 |
| 4 | `blueprint-fetch-source` | `component-design.before_source_binding@1` | `action` | `base/hooks/blueprint/fetch-source.mjs` | `true` | **`true`** | **`true`** | 仅当 `request.json` 含 `external_source.locator` 时由宿主调用，向 `material_dir` 输出物化清单 |
| 5 | `blueprint-knowledge` | `component-design.before_discovery@1` | `knowledge` | `base/hooks/blueprint/author.md` | `true` | **`true`** | **`true`** | 全文签发给 `initial-design-author` / `design-repair-author`（`initial-design-expectations` 被宿主显式隔离） |
| 6 | `story-policy` | `story.publication_requirement@1` | `action` | `base/hooks/blueprint/story-policy.mjs` | **`false`** | 未声明 | **`true`（实例显式启用）** | 判定 `required` / `review_required`。当 `willPublish` 为真时把 `knowledge/manifest.yaml` 与全部启用知识并入 `rule_refs` |
| 7 | `story-write-knowledge` | `component-design.after_design_completion@1` | `knowledge` | `base/skills/story/phases/story-write.md` | `true` | **`true`** | **`true`** | 全文签发给 `design-publication-author`，并声明 `document: AR/story.md` 与 6 条获准 `write_paths` |
| 8 | `story-local-tool` | `story.local_tool@1` | `action` | `base/hooks/blueprint/story-tool.mjs` | `true` | 未声明 | **`true`** | 在 `design-publication-author` 会话内暴露为原生工具 `story_tool` |
| 9 | `story-validation` | `story.validate@1` | `action` | `base/hooks/blueprint/story-validate.mjs` | **`false`** | 未声明 | **`true`（实例显式启用）** | 作者交稿后、独立读者审稿前由宿主自动调用（附 8 项 `validation_inputs` 受管摘要核验） |
| 10 | `story-review` | `story.review@1` | `knowledge` | `base/skills/story/phases/story-review.md` | `true` | 未声明 | **`true`** | 全文签发给独立只读会话 `design-publication-verifier` |
| 11 | `story-archive-action` | `component-design.after_design_completion@1` | `action` | `base/hooks/blueprint/archive-story.mjs` | **`true`** | 未声明 | **`false`（逆默认停用）** | 与 #7 共用协议时点标识，宿主实际在 Story 写稿、机械校验与独立审读 `ready` 全部完成后才调度。因 `demo` 设为 `false`，受管流程不触发自动归档，`entries.mjs --purpose archive` 报 `missing_for_purpose` |
| 12 | `coding-author-knowledge` | `feature.before_phase_work@1`（`coding`） | `knowledge` | `base/hooks/coding/author.md` | `true` | **`true`** | **`true`** | 签发给 `work-unit-author` 与 `work-unit-verifier` |
| 13 | `ut-author-knowledge` | `feature.before_phase_work@1`（`ut`） | `knowledge` | `base/hooks/ut/author.md` | `true` | **`true`** | **`true`** | 与 #12、#14 一并由宿主 `assembleKnowledge` 拼入 `work-unit-author` 首屏，也进入 `work-unit-verifier` |
| 14 | `testing-author-knowledge` | `feature.before_phase_work@1`（`testing`） | `knowledge` | `base/hooks/testing/author.md` | `true` | **`true`** | **`true`** | 与 #12、#13 同份交给施工者。实跑 i6 的核验输入也列出了本页路径 |

**桥接物化实况（`demo/AGENTS.md:83-145`）**：宿主将顶层 `/story` Skill 与 #1、#2、#3 三条 `project.entry@1` 绑定的 `summary` 物化进 `EXTENSION_SKILL_SECTION` 受管块，同时在 `COMPONENT_DESIGN_KNOWLEDGE` 受管块写入组件设计操作提示。升级插件时宿主保留既有绑定开关，新增绑定默认未启用，`entries.mjs` 通过比对 `git cat-file -p HEAD:<ext>/manifest.yaml` 将未启用原因区分为 `upgrade_new`、`previously_disabled` 或 `disabled`。

### 4.3 `/story adapt` 知识与渠道适配闭环及其实装边界

执行 `/story adapt` 时，主会话转读 `base/skills/story-adaptation/SKILL.md`，依次经历只读扫描（`adapt-scan.mjs --status`）、清单对齐/旧知识迁入（`--apply`）、按情景起草或升级四类成品（`facts×facets`、`facts×halves`、`constraints×entries`、`patterns×halves`）、不共享上下文的独立审查（写入 `<ext>/devops/.adapt/knowledge-review.md`）以及最终校验签游标（`--check` → `--mark-adapted` 原子更新 `adapted_for` 与 16 位前缀摘要 `reviewed_knowledge_digest`）。

以下分别说明已证差异、用途限定和仍需实物判断的情况。
1. **“对接已核”提示语与 `unverified` 契约矛盾**：`adapter-contract.mjs` 明确规定只做普通文件非空在场检查（`fetch` 查 `story.js + token.js`，`archive` 查 `token.js + archive.js`，`restore` 查 `token.js + restore.js`），绝不执行脚本或推断运行契约，因此 `verification` 字段恒为 `'unverified'`（无渠道用途为 `'not_applicable'`）。当前磁盘 [DevOps软件实现设计.md](DevOps软件实现设计.md) 也规定“未验证的外部脚本不得提示‘对接已核’”。然而 `6c4ae5068` 的 `adapt-scan.mjs:875` 在已适配分支仍直接打印：`目标已按包的版本适配，入口、知识与对接（present）已核`。
2. 首装知识“每份最多三项”由起草和独立审查按首装范围判断。解析器不按条数拦截不表示义务已取消，也不能由此判当前项目超限。成熟仓已有知识与首装新增内容分别核。
3. **阶段路由矩阵自检词表停留在 1.x**：`knowledge.mjs:545` 的 `selfCheck` 为防止知识文件偷建阶段加载矩阵，只匹配表头含至少 3 个 `spec|plan|coding|review|testing` 的表格。若知识作者使用 2.0 真实阶段名（`blueprint`、`component-design`、`ut`）建路由表，`selfCheck` 不会检出。
4. **启用知识缺文件在清单层放行、到消费层才报错**：`knowledge.mjs:409` 的 `parseBizKnowledgeManifest` 将文件存在性校验包在 `if (fs.existsSync(abs))` 内，清单登记了不存在的 `enabled: true` 路径仍可通过清单解析，下游再读原文时可能报缺。清单解析通过不保证所有文件可读。
5. **`entries.mjs` 宿主摘要核对宽严不对称**：`entries.mjs:146-191` 检查绑定主文件 `ref` 时，若宿主 `files` 表无该路径记录，`digestMatchesHost` 为 `null` 并进入 `else if (!digestMatchesHost)` 报“文件摘要与宿主受管记录不一致”。但检查 `story-validation` 的 8 项 `validation_inputs` 时，宿主 `files` 表无记录则直接放行。
6. `general` 用途不要求具体系统渠道。通用检查完成与 `fetch`、`archive` 或 `restore` 可用分别判断，不能用前者证明后者。某些对接文件缺少时通用游标仍可能有效。

---

<a id="5-第一幕-首屏至有效开发输入"></a>

## 5. 从用户原话到可用的开发输入

本幕覆盖普通用户说出一句“请开发某需求”后，主会话首屏认知、需求单取件盘点、人工补料确认、`.docx` 转换提图、Maison 原生受理绑定以及会议多话题解读的完整交接链。这也是 RC.8 实跑最早发生路径偏航的地段。

### 5.1 阶段 1：自然语言进入主会话首屏（两套入口提示并存）

当用户只输入“请开发 AR202612220001”（或非 AR 本地单、或直接描述功能改动）而未敲 `/story` 斜杠命令时，主会话在首次做选择前已经拿到（L3 已签发）两段并列在 `AGENTS.md` 中的受管提示：

- **组件设计原生段（`demo/AGENTS.md:139-145`）**：提示组件级需求开发与变更使用宿主 `goal-mode-entry.ts`（`--prepare-run` / `--next`）驱动受管流程。
- **扩展入口段（`demo/AGENTS.md:83-94`）**：
  - `/story` 技能描述写明：`“/story 独立操作入口：只拉取转换材料（init）……普通需求开发由 Maison 原生受理。”`
  - 紧随其后的 `story-update-entry` 摘要行写明：`“开发或更新一张需求单，先查原运行。首次绑定前按已装 Story 的材料确认段取件盘点，已有本轮答复直接用。完整开发继续原请求，只有单独取件才到此结束。”`
  - `project-knowledge-entry` 摘要行写明：`“在决定或直改前打开本行指引，按适用范围直接以 UTF-8 读启用原文与末尾例外……”`

**主会话实际作了什么选择**
1. `project.entry@1` 先给出进入材料方法的索引，详细命令在 Skill 和子页。用户只用自然语言提出开发需求时，这项指引仍然适用。它没有替主会话选中来源动作。
2. [主会话事件](../output/story/story-suite-20261222-035200/cases/car-key-sharing/20261222-034917-37864-da588504/events.jsonl)第 13–14 条实际读了 `story/SKILL.md`，27 读取 SR，159 打开 `fetch-source.mjs`。176 已公布判断，177 才调用 `--prepare-run`。传了 `--feature`、原需求文本和 `--session-ref` 等，未传 `--design-intent`。`--requirement` 中只有开发委托，未内联材料路径。主持人未收到补料问题。这是“已读指引但没有办理”，不能归成入口文件缺失。

### 5.2 谁取件、谁提问、谁接收材料

在设计上，阶段 3（DevOps 取件盘点与人工补料确认）与阶段 2（Maison 原生受理与 `before_source_binding@1` 绑定）是一对互相校验身份的前后工序。

#### 5.2.1 当前方法与三种答复

**先看谁拿到哪项工作。** 下面展示 [实装 Skill](../demo/doc/extensions/devops/base/skills/story/SKILL.md#L10) 要求的交互。主会话在原开发委托里执行 DevOps 的业务方法。用户不用先发 `/story init`。图里的取件命令只取件，它不会自动接管会话，也不会启动后续开发。

```mermaid
sequenceDiagram
    participant H as 用户
    participant S as 主会话
    participant D as DevOps
    participant R as 需求系统
    H->>S: 提出按单委托
    S->>D: 按已安装的材料方法办理
    alt AR 且本轮尚无回执
        D->>R: 经适配器拉取本单及关联材料
        R-->>D: 返回实际原件和缺项
    else 已有本轮回执或本地单
        D->>D: 核本轮回执或本地文件
    end
    D-->>S: 已到、未读、缺口和收件位置
    opt 原话尚未明确本轮选择
        S-->>H: 展示实际盘点，询问补料
        H->>S: 已放入、不再补或稍后处理
    end
    break 尚未确认
        S-->>H: 保留等待，未开始需求分析
    end
    S->>D: 预览到件，按内容确定用途后导入
    D-->>S: 阅读件、图片、版本与未解决项
```

| 条件 | 实际执行与接收 |
|---|---|
| 已有开发运行 | 主会话先核同单运行和已签请求。收取已发未收的交回与重新取件是两件事 |
| AR 系统单 | `story-cli.mjs init <单号> --session-ref <起始引用>` 调用适配器，返回批次回执与盘点。非 AR 走本地 `status`，既有回执由相应定位复用。脚本不直接发问 |
| 已放入 | 主会话通过 `import --preview` 读 Word，核文本和图，按内容在 `inbox/.classify.json` 记录相对键与类别。导入脚本按实际到件处理，同名不同目录不混作一件。预览不等于已采用 |
| 不再补 | 仍处理已收到的待导入件。没有新增件不代表先前直放的 SR 可以丢弃。若答复说已投件但没有收到，仍存在需要向人说明的缺口 |
| 只取件 | 到本批位置、原件和缺项即结束。没有后续材料确认和设计签发 |
| 独立更新 | 本轮取材结果交给更新比较，见 §8.1。没有正式稿也可能有需要报告的材料变化。只改一句表达按原稿及实际影响判断 |
| 继续开发 | 主会话沿本次开发请求说明来源，Maison 把 `locator`、`request_ref` 与本批 `material_dir` 交给取材 action。DevOps 核委托和已选件并返回物化依据。没有选择就可能返回等待。传回的字段有明确范围，不能把文件路径列表当成本轮确认 |

[受理接口](../demo/framework/docs/operations/project-entry.md#L9)支持先用 `--prepare-source` 准备来源，也支持 Goal 携带同一份指认。若先拿到等待，当前会话接收原因和解除条件，沿该请求继续。此处的 action 是 [管道收发的脚本](../demo/framework/harness/scripts/utils/design-extension-action.ts#L94)，既没有与人对话的窗口，也不是一个设计子 Agent。未传来源的实际结果见下表，不能以流程图代替触发证据。

各细分材料处置规则在 `6c4ae5068` 中的实际分工：
- **仅补图 / 含图旧稿抽图（`IMAGES` / `usage: "images_only"`）**：当收件箱放入含新图的旧版 Word 而正文已由其他定稿承接时，归类为 `IMAGES`（或在 `import --data` 设 `usage: "images_only"`）。`fetch-source.mjs:323-367` 只将其中的图片提取或复制到 `material_dir/aux-images/` 并记入 `material_sources`（及物化清单 `standalone_images`），**明确跳过其过期正文**。若该文档无任何可提图片，记入 `missing_materials` 而不静默伪装抽图成功。 仅取图前仍需核原文中的限制与例外是否已由有效来源承接。按用途过滤正文不能证明这个判断成立。
- **仅出版查阅件（`usage: "publication_only"`）与原始 `.docx` 留存**：通过 `--data` 标为 `publication_only` 的参考件，以及可读条目对应的原始 `.docx`，由 `fetch-source.mjs:316-320, 731-746` 放入 `publication_sources`，仅供后续 Story 写作/审读核查，不混入工程蓝图 `items` 分母。
- **评审回稿误入普通收件箱**：`inbox/review/` 专放系统拉回的交付回流件与评审记录。若用户把带批注的评审回稿混放入普通 `inbox/` 子目录，`inbox_import.md:8` 禁止模型替其硬填 `RR/SR/AR` 业务类别或擅自挪动，须保留原字节并指明卡在哪份文件。
- **超长文档 >256 KiB 分片与尾部例外保护**：`fetch-source.mjs:21, 451-515, 568-592` 对超过 `262144` 字节的转换后 Markdown 按标题、空行与代码块闭合边界无损拆为 `part-01.md`、`part-02.md`……（单块超限无法忠实拆分则返回 `waiting: source_too_large`，维护辅助件超限记入 `missing_materials`）。分片条目带 `origin.part / total_parts`。下游 `story-tool.mjs` 生成 `prewrite.md` 时，若最后一片未传入，显式标记“末片未传入不得核定尾部例外”。

#### 5.2.2 应然设计与 `6c4ae5068` / `Maison 3.1.0` 实装之间的五处断裂

逐行核对当前磁盘 [DevOps软件实现设计.md](DevOps软件实现设计.md)、`6c4ae5068` 插件源码、`demo/framework/` 宿主源码与受控公开命令复现（[RC8历史能力实收核查](diagnosis/2026-12-22-RC8历史能力实收核查.md)），本环节存在五处真实断链：

| 编号 | 断裂位置 | 当前项目资料规定（应然出处） | `6c4ae5068` 插件 + `Maison 3.1.0` 宿主（实装可达与复现） | 实际后果 |
|---|---|---|---|---|
| **G-1** | 取材动作是否被选中 | 开发委托给出可识别的单号时需要有本轮取材结果 | [宿主选择条件](../demo/framework/harness/scripts/utils/design-source-acquisition.ts#L285)查 `intent.source`。新请求没有这一选择时直接返回，不进入扩展动作。`required` 只约束已选动作 | 此次未调用。仅有用户原话的请求仍启动了设计。无外部单据的普通修改也能省略来源，不能统称宿主违规 |
| **G-2** | 发起与答复混淆 | 已明确选择可直接办，用户仅要求开发不能代表“不补” | `next_import_args` 带起始引用用于定位，本身合法。`resolveSelectionAssembly` 没有另核答复，`importSources` 仍能写入 `confirmed_at` 和本轮选择 | [无答与有答两组对照](diagnosis/2026-12-22-RC8历史能力实收核查.md)都进入 PREPARED。人为投件和导入只是复现条件，不是实际运行收到人答的证据 |
| **G-3** | 自然语言答复如何回到本轮 | 主会话可以使用用户短答。起始引用和实际答复属于不同事实 | `request-intake.ts:352` 筛选原请求相关消息。受控续办中短答在会话里，但没有进入 `intake_context.user_messages`。独立更新也可以没有开发请求 | 这个字段不足以独立证明是否已答。不能据此断言主会话没看到，或所有公开接点均无能力 |
| **G-4** | 非 AR 本地单无 `inbox/` 且尚未 `import` 时的定位 | 磁盘 [DevOps软件实现设计.md](DevOps软件实现设计.md) 规定：`resolveAcquireSource` 以 `DIRECT` 直读文件（如 `SR/design.md`、`RR/prd.md`）或 `inbox/`、`materials.json` 识别已存在本地单 | `6c4ae5068:fetch-source.mjs:105-122` 仅检查 `fs.existsSync(inboxDir) \|\| fs.existsSync(materialsPath)` | 本地单若只有 `SR/design.md` 而无 `inbox/`，在尚未跑 `import` 生成 `materials.json` 前直接进入绑定，会被报 `waiting(invalid_locator)` 拒收 |
| **G-5** | 本地单先 `import` 后 `DIRECT` 文件未入 `selected_items` | 磁盘 [DevOps软件实现设计.md](DevOps软件实现设计.md) 规定：同轮 `selected_items` 同时纳入已确认收件箱条目与本次实际落盘的 `DIRECT` 直读材料 | `6c4ae5068:materials.mjs:718-784` 将 `DIRECT`（如 `SR/design.md`）导入 `manifest.items` 并写出 `materials.json`（从而跨过 `G-4`），但 `notes.source_selection.selected_items` 只遍历系统回执项与 `inbox/` 项 | 同一无 `inbox/` 本地单即便主会话先按规程跑完 `import`，产出的 `selected_items` 仍为空数组，紧接着在 `fetch-source.mjs:420-431` 被报 `waiting(source_empty)` 阻断 |

### 5.3 阶段 4：会议材料理解、发言效力分级与旧 1.x 步骤卡的承接去向

当需求输入中包含会议纪要或转写稿时，处理链分为**受管设计直读**与**独立导入纠偏**两条路径，由 `base/skills/story/phases/meeting-read.md` 与 `material-adoption.mjs` 定义：

1. **受管设计直读（主线阶段 4，执行者：`initial-design-author`）**：
   - `blueprint/author.md:9` 指示设计作者遇到会议材料时主动打开 `meeting-read.md#受管设计读原件`（L3 链接提示 → 依赖 L4 主动打开）。无独立 `materials.json` 导入记录时直接读本次签发的物化可读稿，不补造导入目录。
   - **多话题还原与跨单隔离**：一场会议跨越多份需求单或兄弟单时，按领域对象拆分议题。后一次发言或较晚日期的同名文件不自动推翻原决定。
   - **四类发言效力硬边界**：逐处核发言人权限与生效条件，划分为 ① **有权裁定**（只改覆盖部分，落入对应节点 `contracts` 或 `acceptance`，保留原有例外与明确排除项）、② **建议/探讨**（不得写成已定要求）、③ **未决问题**（统一记入蓝图 `decisions_and_gaps`，标明影响对象、裁定人与解锁条件，不依赖该裁定的部分继续推进）、④ **被替换的旧结论**（保留简短去向供核查，不混入现行规则）。
2. **独立导入与物理行级转写纠偏（旁路维护，执行者：主会话 + `story-cli.mjs`）**：
   - 仅在获准纠正语音/文字转写笔误时，在对应版本 `raw.md` 同目录写 `corrections.json`（每物理行最多一项，1 基行号，`original` 逐字引整行、`corrected` 不增删行、`basis` 写同版可回查依据），运行 `story-cli.mjs import --feature <单> --meeting-corrections --meeting "<相对 inbox 路径>" --json` 校验生成 `evidence`。业务范围或行为变化不得借转写纠偏偷改。
3. **`material-adoption.mjs` 算而未用的断链事实**：
   - `material-adoption.mjs`（`resolveAdoptedMaterials`，共 345 行代码）基于蓝图 `source_index.requirements`、`materials.json` 与 `AR/story.md` 计算 9 个返回字段：`adoptedMaterials`、`inventoryMaterials`、`adoptedPrototypes`、`availablePrototypes`、`adoptedFiles`、`conflictFiles`、`meetings`、`manifestDigest`、`adopted_gaps`。
   - `story-cli.mjs:333–334` 的普通 `status` 只公开 `meetings`、`adopted_gaps` 与 `conflictFiles` 等字段。`story-cli.mjs:388–393` 的无编号更新盘点另调同一函数，把结果交给 `updateStatusInventory`，由 `update.mjs:191` 作为 `adopted_materials` 返回。后一路未传 `designRead`，也可能返回空值。这两处都不能证明成文作者实际取得了每张图的来源及去向。

#### 5.3.1 1.x 旧步骤卡与交互关卡在 2.0 架构中的实际承接对照

对照 1.x 历史工作流与现行 `Maison 3.1.0 + DevOps 2.0.10-rc.8` 实物，旧版人工关卡与过程文件的现行去向如下：

| 1.x 旧机制 / 文件 | 现行 2.0 架构中的规定承接者 | 实装现状与差异 |
|---|---|---|
| 首轮取件、盘点和提问 | 主会话按 `story/SKILL.md` 和 `inbox_import.md` 办，`fetch-source.mjs` 核已有选择 | 现行文字仍要求按单核补料。没有旧的逐步推进与当轮问法关联。首次调用和是否已获答复均可能脱离控制，见 G-1、G-2 |
| 范围与承载 | 已采用的范围、交互方、未决和责任在发现页、蓝图与 CU 中表达 | 旧关卡不再逐单照搬。工程是否拿到每个决策，要分别查原件、责任、交接与验收，不按蓝图存在判定 |
| 会议中需要人回答的话题 | `meeting-read.md` 核发言效力，蓝图保留决定与未决 | 旧卡也按有疑问的话题提问，并非所有发言都逐条问。有效已有决定、仅有建议、互相冲突和后续更正分开判断 |
| 独立工程阶段文件 `Spec.md` / `Plan.md` | 迁入 `component-blueprint.yaml`（`discovery`、`design_views[].nodes/runtime_data_flows` 的 `contracts` 与 `acceptance`）、宿主八章评审稿 `component-blueprint.review.md` 及正式 CU | **已退役**（仅原委托点名索要独立规格/方案文件时另交）。`usage.json` 仍保留 `"spec"`、`"plan"` 步骤键供兼容统计 |
| 旧 `AR/review.md` 与交付选项 | 设计问题归 Maison 的独立预期、设计质询和正式评审稿。Story 表达与全稿自洽由成文独读角色承担 | 两类评审的对象不同。设计质询已经发生也不能替代正式读稿。原用户交付意图与当前规则共同决定是否交稿 |
| 完结后自动写使用账本 | `usage-entry` 首屏摘要 → 主会话在交付答复或提交前手动调 `story-cli.mjs usage --finalize`（独立更新由 `update close` 自动记） | 受管 Goal 结束时**无宿主自动钩子调 `usage.mjs`**，完全依赖主会话在收尾前自觉执行一次命令 |

**旧取材步骤里有模型写作。** 据[历史实现摘录](../output/scratch/rc5-v199-crosscheck/V01.md#L25)和[更新入口](../output/scratch/rc5-v199-crosscheck/V03.md#L19)，当时 `status` 交下一动作与问法，`decide` 关联当次问题、原话和选项，`complete --from` 接收提取稿。问法编号能防旧答串用，不能仅凭命令参数证明聊天中的真实发言者。现行目标已收回开发入口、减少无意义复问，这两点和业务结果是否仍在是不同判断。

| 旧步骤产生的结果 | 现在可以查到的载体 | 尚不能由此推出 |
|---|---|---|
| 盘点后才让人定本轮输入。变更时重新取得输入再比较 | 首屏方法、盘点回件、导入索引及更新比较 | 口头选择已得到核实，或未答时不会继续 |
| 五段提取稿里的背景、需求分析、与本部件相关的系统方案 | 设计作者的发现与范围、既有能力、设计节点和契约 | Word 转为 Markdown 已经完成按部件裁剪和判断 |
| 上游索引及原文位置、外部依赖、配置和观测线索 | 原始来源、蓝图来源引用、责任与未决项、人读附录 | 每项线索都已被识别、交给责任人且包含相邻例外 |
| 确认范围、承载与交回 | 设计决定、独立对照、适用的 CU 与验收 | 本蓝图有 CU 就代表所有兄弟单已有接收者 |

`AR/design.md` 也可能是直接收到的原件。路径相同不能说明它就是旧流程由模型写出的提取稿。

旧 `material_scope` 之外，还有术语确认、议题、范围和承载选择。现行第二章的术语辨析描述给读者的结果，不能说明旧 Spec 阶段逐条问人的流程仍存在。已有用语能明确行为时无需假定存在争议。对会改变行为的歧义，要从本次实际决定反查。

---

<a id="6-第二幕-知识四要点与工程闭环"></a>

## 6. 知识如何改变设计、施工和独核

本幕推演需求进入受管工程链路后，三类项目知识如何穿过设计、编码、单测、环境验证与独立核验各角色，旧 `Spec / Plan` 如何落入蓝图与施工单元（CU），以及施工与核验循环在实装与实跑中的真实表现。

### 6.1 阶段 5：工程调研与三类知识的“四要点”传导链

项目要求知识必须改变工程决定，在各角色身上走完**看到（定位启用清单）→ 理解（按条件读原文与末尾例外）→ 应用（结合真实源码转化为设计契约、代码分支与测试断言）→ 传递（将依据位置、前置条件与未决缺口交接给下游施工、独核与写作）**四步。

#### 6.1.1 三类知识的封闭结构与消费规则（`knowledge.mjs` + `protocol.md`）

目标仓 `<ext>/devops/knowledge/manifest.yaml`（`demo` 实装启用 13 份：8 份 `constraints`、2 份 `design-patterns`、3 份 `facts`）按文件 frontmatter 的 `kind × form` 划分为四个封闭合法格（目录名不决定类型）：

| 知识类别 `kind` | 合法形态 `form` | 正文结构与解析契约 | 消费模型必须如何应用 |
|---|---|---|---|
| **项目事实（`facts`）** | `facets`（分面） | 每个二级标题一面，交代部件边界、公共能力位置与限制。禁含规约条目号与上下篇标题 | 仅作工程定位线索。**查询头部通过不签正文**，具体采用哪个接口必须打开目标仓真实源码核对入参、返回值与副作用 |
| **项目方法（`facts`）** | `halves`（上下篇） | `# 上篇 · …`（何时选用/排除）+ `# 下篇 · …`（入口、取值来源、时点、缺值责任与验法），每篇至少一个二级标题 | 先在上篇核定本单适用条件，再把**同一条件**带入下篇落实具体调用与验证，禁止只抄工具名 |
| **项目规约（`constraints`）** | `entries`（条目表） | 一文件一域，编号 `<2–8位大写前缀>-<两位数字>`。必含编号、约束、强制力（`红线/基线/建议`）、命中条件、处置、验证（`模型/构建/实机/人工`，多段共同必需），可选 `探针` 列与末尾 `## 落法附注` | 跨文件按“来源文件 + 条目编号”共同定位。**红线**命中即阻断落实，**基线**豁免须有依据与补偿，**建议**按实取舍。处置以 `（评审动作）` 起头与验证纯属 `人工` 成对绑定，**只交人工责任方、不造代码义务或假单测**。必读末尾带编号附注与未编号全域通则 |
| **设计模式（`patterns`）** | `halves`（上下篇） | frontmatter 必填 `name`、`roles`（及可选 `coordinator_role`、`optional_roles`），正文分上下篇写适用边界与角色协作承载 | 采用后必须把声明的 `roles` 逐角色映射到蓝图契约实体与真实代码调用处，区分承载库已有保证与本单仍须实现的动作 |

#### 6.1.2 四要点穿过全部受管角色的实际送达与断层

核对 `6c4ae5068` 全部钩子页、脚本调用图与 `Maison 3.1.0` 装配逻辑，三类知识在各角色中的实际传导状态如下：

```mermaid
flowchart TD
    P["项目入口与阶段方法"] --> K["启用清单和原件"]
    K -->|有命令权限时可查工具| A["设计作者识别命中条件和例外"]
    K -->|独立核实适用项| V["设计对照"]
    R["用户原始要求"] --> E["独立预期，不注入默认项目知识"]
    E --> V
    A --> D["当前设计、契约与验收"]
    D --> V
    V -->|接受的设计范围| W["施工者按单元实现并编写测试"]
    K -->|结合写点核原文| W
    W --> T["独立工程核验查代码与结果"]
    K -->|按实际任务另取原件| T
    E --> T
    D -->|需要人读交付| B["Story 作者按已定依据组织正文"]
    B --> I["独立读者从正文反查原件"]
```

本次各角色拿到的信息有四点区别。
1. `knowledge-task.mjs` 是按阶段方法调用的独立工具，脚本自身第 45 行调用 `listKnowledge`。它不靠绑定自动执行。允许命令时作者可按指引调用，只读角色可以沿清单直接读启用项。工具调用成功不证明已经用对知识。
2. **四份作者钩子页的知识取用义务不同构**：`blueprint/author.md` 与 `coding/author.md` 将“选型前跑 `knowledge-task.mjs` 或直读清单、按 `applies_when` 读完整适用段与末尾例外”定为无条件首步。而 `ut/author.md:7` 与 `testing/author.md:7` 仅在末段写“单独编写单测时 / 单独核验环境时……打开 `knowledge/manifest.yaml`”，且未提及 `knowledge-task.mjs`。在受管 Goal 常规施工中，宿主 `assembleKnowledge`（`work-unit-construction.ts:624-656`）会把 `coding`、`ut`、`testing` 三页同时拼进同一个 `work-unit-author` 任务包，靠 `coding/author.md` 兜底知识入口。
3. **独核角色的“直签入口页 vs 二级知识原件”举证隔离与漂移盲区**：
   - `initial-design-comparison` 与 `work-unit-verifier` 的实际任务都列有共享知识路径、摘要与角色边界。i6 的 `phases` 依次为 `coding, compile, review, testing, ut`，列出的入口含 `testing/author.md`。这是[独核知识合同](../demo/framework/docs/evolution/extension-protocol-v1.md#工程独立核验的共享知识)允许的输入，不说明核验者接到作者的动作权限。
   - 目标仓真正的 13 份业务规约/事实/模式位于二级目录 `devops/knowledge/*.md`，**不在宿主直接绑定列表与 `files` 摘要表中**。为此 `protocol.md:13` 规定：独核发现候选违反二级业务规约时，**不得将二级知识路径填入 `knowledge_findings[].knowledge_ref` 或 `results[].evidence`**（只能填直接签发的钩子页，或在 `difference / actual / review.defects` 文字中说明二级文件路径与条目差异）。
   - `extension-runtime.ts:130–144` 比较直接绑定知识的选择、版本、位置与摘要。仅改变经入口页另读的二级知识时，这一层可能看不见。正式设计或施工结果是否因此失效，还要看其他受影响的引用和受测输入。没有换版实跑证明一切旧结果都会继续有效。
4. **实际采用到哪里。** 设计蓝图登记了知识，独立对照打开过部分规约。i5 收到的 `execution-prompt.md` 有 53,719 个字符，三份工程方法在同一次任务内出现。它查了设计和方法页，不能由字符数证明注意力失效，也不能从蓝图有引用认定每项实现已采用。主会话写的稿件缺部分规约适用解释和指标归属，未经过正式作者与读者，不能代表正式成文能力的实测结果。

**同一条知识走到哪里。** [本次蓝图](../output/story/story-suite-20261222-035200/cases/car-key-sharing/20261222-034917-37864-da588504/artifact/blueprint/component-blueprint.yaml#L20)的 `knowledge_assets` 含 13 份项目知识路径。下面按实际选择核四要点，不能把登记数量当作采用数量。

| 从哪里开始 | 设计者看到了什么、怎样理解 | 到哪里查应用和传递 | 本次仍缺什么 |
|---|---|---|---|
| 项目事实中的事件统计 | [QA-OBS-01](../output/story/story-suite-20261222-035200/cases/car-key-sharing/20261222-034917-37864-da588504/artifact/blueprint/component-blueprint.yaml#L2540) 引用原件、列取值、结果次数、外码与失败隔离 | 设计列出候选码和取数归属。施工侧看真实上报出口，读稿侧查每个分支的口径 | 前台稿说明渠道待接。没有同版实际发出、接收、去重及失败隔离的完整记录 |
| 安全规约 | 设计登记 SEC-01，区分业务请求、显示、日志与存储用途 | 技术设计保留演示存储与受保护存储缺口。工程独核要能区别对象识别与对外展示 | 单一页面出现脱敏字段，不能证明持久化、日志和反馈均不泄露，也不能证明这一选择由本次查阅引起 |
| 模式与协作 | 设计登记交互模式和选择依据。是否适用取决于参与方、权威结果和既有保证 | 一次发起沿页面、仓储和网关交接，观察同意图重试与换对象时键和结果的区别 | 独核曾报告草稿恢复后更换对象的问题。前台后改的候选没有同版完整接收，不把模式登记当成已经正确实现 |

### 6.2 阶段 6、7、8：蓝图规格、独立预期质询、规模分流与 CU 拆解

#### 6.2.1 阶段 6：旧 `Spec / Plan` 在 `component-blueprint.yaml` 与八章稿中的承接位置

2.0 不再生成独立的 `Spec.md` 与 `Plan.md`（除非用户原话点名要求）。`blueprint/author.md:13-21` 要求 `initial-design-author` 将需求规格与实现方案统一写进 `component-blueprint.yaml`，由宿主同步派生八章可读评审稿 `component-blueprint.review.md`：

| 原 `Spec / Plan` 职能 | 现行正式载体位置 | 必须写清的决定粒度（缺一项下游即需靠猜） |
|---|---|---|
| 来源采纳、知识命中与需求追踪 | `discovery.inputs.current_scope_items`、`knowledge_assets`、`requirement_traceability` + `source_index.requirements` | 本单、兄弟单、待立项、未就绪外方依赖与明确不做的边界。外方未交付时本端仍须承担的触发/展示/失败处理责任 |
| 接口契约 | `design_views[].nodes / runtime_data_flows` 的 `contracts` | 触发时机、方向、子字段、单位、可空条件与失败语义（禁只列接口名） |
| 本地数据与隐私保护 | 节点 `contracts` + `decisions_and_gaps` | 介质、作用域、账号/对象隔离、切换清除条件与脱敏/加密要求 |
| 配置与演示常量边界 | 节点 `contracts` + `acceptance` | 正式默认值、覆盖生效方式、与有限演示模拟常量的区分（禁把代码常量推定为业务上限） |
| 观测、埋点与统计指标 | 节点 `contracts` + `acceptance` | 事件发生与结果可知时机、重复口径。有指标要求时写清对象、分子分母、归属、去重、时间窗与取数方（无依据不新增采集） |
| 会议裁定与待决分歧 | `contracts` / `acceptance`（已定）+ `decisions_and_gaps`（未决） | 发言出处、影响对象、有权裁定人与解锁条件 |
| 验收分母与**前置验证选型** | 各视图节点与运行流的 `acceptance.criteria` 及 `acceptance.boundaries` | 初态、动作、正反结果、观察出口。**必须在设计期预先标明**哪些由本地单测逐例断言（正反条件、接收值、次数、缺席）、哪些跨单元组合取证、哪些仅能真机/外部环境观察 |

#### 6.2.2 阶段 7：独立用户预期（`7a`）与独立设计对照（`7b`）闭环

为防止设计作者“按自己想写的代码倒推需求”，宿主将设计准入拆成两条不共享作者预设的会话线：
1. **`initial-design-expectations`（阶段 7a，本次 i1 先于 i2）**：只读原始用户消息与物化材料，在**不注入默认扩展工程知识**的空白视角下，列出用户应当观察到的业务结果、边界与禁止出现的副作用。
2. **`initial-design-comparison`（阶段 7b）**：优先复用 `expectations` 的 `providerSessionId`，同时读入候选 `component-blueprint.yaml`、八章评审稿与扩展核验知识，逐条检查独立预期是否均在蓝图中有明确归属（检出 `unassigned` 漏项）且未违反直接签发的知识义务。
   - 发现设计漏项或契约含糊 → 退回 **`design-repair-author`** 修订蓝图并重过 `comparison`。
   - 发现原件之间真互斥或需业务方拍板 → 返回 `waiting` / `needs_owner` 交主会话问人，已核部分保留。

#### 6.2.3 阶段 8：规模档位、免稿工程链与单结果 / 多 CU 施工拆解

- **四档规模与免稿保持性**：
  - `trivial`（特别简单）：不调蓝图发现凑字段、不升档。若单号非 `AR` 且用户未索要 Story，免写 Story，但**工程知识读取（`protocol.md`）、代码消费点核查、生产者检查证据与 `usage` 结算义务保持不变**。
  - `small`（小型）：采用短设计（`policy.blueprint = "compact"`），通过宿主 `compactPublicationBound` 显式绑定 `acceptance_ids`。非 `AR` 默认免写 Story，但仍经历施工编码与 `work-unit-verifier` 独立核验。
  - `medium / complex`（中型 / 复杂）：必须完成完整蓝图准入。
- **单结果直连 vs 多正式 CU 拆解**：
  - 需求只产出一个整体结果时，直接在原请求上进入施工，不强造多单元拆分。
  - 存在多个可独立交付与验证的子单元时，宿主按蓝图拆解为正式施工单元（`cu-*`），通过 `design_refs`、`target_predicates`、`verification_refs` 将对应节点契约、允许写路径与验证要求下发给各单元的 `work-unit-author`，各 CU 独立通过核验后回到原请求做跨单元组合验证。Story 成文始终在原请求合交一稿，绝不按 CU 各写一篇 Story。

### 6.3 阶段 11、12、13：编码、单元验证、独立工程审查与设备验证循环

#### 6.3.1 作者施工自检与独立核验者的双人闭环

```mermaid
sequenceDiagram
    participant R as Maison
    participant A as 施工作者
    participant V as 独立核验者
    participant T as 验证工具
    R->>A: 工作范围、契约、可写目标与知识
    A->>A: 查原件、改代码和测试
    A-->>R: 当前候选、自查与缺口
    R->>V: 独立预期、候选与已有证据
    V-->>R: 选择本次适用检查
    R->>T: 按权限执行或核现有原件
    T-->>R: 工具结果、受测输入和证据
    R->>V: 交本轮工具观察
    V-->>R: 逐项判词与代码审查结果
    alt 已接受且需修订
        R->>A: 受影响的反例或缺陷
    else 仍缺条件或回件无法匹配
        R->>R: 区分待证、继续核验和正式等待
    else 全部适用义务已接受
        R->>R: 核对整单剩余交付
    end
```

#### 6.3.2 同一候选的实际核验与接收

1. **同版编译为何重复，独核报告为何还没有正式接收。** 详见[原生事件对照](diagnosis/2026-12-22-RC8历史能力实收核查.md#同一候选反复编译的额外核查)。
   - i6 选择检查，i7–i10 的请求收到不同的编译记录。编译输入与候选没有变化，`--next` 续办时 `goal-phase-runtime.ts:2736–2739` 重新准备请求。原请求内 `source_results` 的待配对记录改变，四份请求文件摘要不同。
   - 先由 `workUnitToolCurrent` 核对工具证据中原请求等文件的摘要，已变的字节不满足原复用条件。重编后 `work-unit-construction.ts:1528–1547` 的 `finished()` 再比较整组工具观察，前一次核验回件与新观察不匹配。这里是两个不同的判断。
   - i6–i9 有调用回件，两条预期都为 `missing_evidence`。i6–i8 的 `review.defects` 各含一项，i9 为空。没有 `work_unit_evidence` 事件，i10 只有请求。不能按四次通过或五次独立复核计数。
2. **复用范围。** 核验使用的直接绑定知识与作者二次打开的项目知识范围不同，见 §6.1.2。本次编译重复有原件摘要差异，不能归因于项目规约变化。
3. **主会话自行落稿。**
   - [运行进度](../output/story/story-suite-20261222-035200/cases/car-key-sharing/20261222-034917-37864-da588504/artifact/goal-runs/ISSUE-206-run-1/progress.json)为 `RUNNING`、`stage=construction`、`complete=false`。设备项缺证，不能据此把整条运行标成宿主已正式返回 `WAITING`。
   - 在原运行未完成时，主会话又修改工程并于事件 824 自行写入 `AR/story.md`。本地工具允许写文件，不代表它接替了获签作者。实际文件与正式签收须分别核对。

---

<a id="7-第三幕-Story成文与十章推演"></a>

## 7. Story 成文、十章内容与独立审读

### 7.1 成文义务判定（`story-policy.mjs`）与两处成文时点

宿主在判定本单是否需要产出业务稿及是否需要独立读者审稿时，调度绑定 `story-policy`（`story.publication_requirement@1` → `6c4ae5068:base/hooks/blueprint/story-policy.mjs` 及 `story-doc.mjs:decideStory`）。

#### 7.1.1 `story-policy.mjs` 精确判定矩阵

`story-chapters.json#publication` 定义 `required_prefixes: ["AR"]`、`required_scales: ["medium", "complex"]`、`exempt_scales: ["trivial", "small"]`、`review_required_when_published: true`。结合用户受理意图 `intent.publication`（`unspecified / local / archive / none`），实际返回如下：

| 单号/定位符前缀 | 核定规模 `scale` | 用户成文意图 `intent` | `required` | 插件是否按成文准备依据（`willPublish`） | `review_required` | `rule_refs` 附加行为与特殊等待 |
|---|---|---|---|---|---|---|
| **`AR*`（命中必交前缀）** | `trivial / small / medium / complex / unknown` | `unspecified / local / archive` | **`true`** | **`true`**（`AR` 微型也必交稿） | **`true`** | 附加 `knowledge/manifest.yaml` + **全部 `enabled: true` 知识文件路径** |
| **`AR*`（命中必交前缀）** | 任意规模 | `none`（用户明示不要稿） | **`true`**（企业规则必交） | **`true`** | **`true`** | 附加全量启用知识 `rule_refs`。宿主 `design-publication.ts:293-296` 检出 `requested === 'none' && required` 后登记冲突阻塞（“本单明确不要稿，与已采用的必交规则冲突”），要求取得有权豁免（`intake.control.exempt`）或更正 |
| **非 `AR`（本地单或无单）** | `medium / complex` | `unspecified / local / archive` | **`true`** | **`true`** | **`true`** | 附加 `knowledge/manifest.yaml` + 全部启用知识路径 |
| **非 `AR`（本地单或无单）** | `medium / complex` | `none`（用户明示不要稿） | **`true`**（未按 `intent:'none'` 豁免） | **`true`**（`willPublishStory` 实现为 `Boolean(required \|\| ...)`） | **`true`** | 同上。因 `required` 仍为 `true`，宿主 `design-publication.ts:293-296` 同样把用户的免稿指示判为规则冲突阻塞，未裁定时不能签免稿或擅自成文 |
| **非 `AR`（本地单或无单）** | `trivial / small` | `unspecified / none` | **`false`** | **`false`（免交 Story）** | **`false`** | **不绑定**项目知识清单，仅返回两项基础 `rule_refs` |
| **非 `AR`（本地单或无单）** | `trivial / small` | `local / archive`（用户明示要稿或归档） | **`false`** | **`true`** | **`true`** | 附加 `knowledge/manifest.yaml` + 全部启用知识路径 |
| **非 `AR`（本地单或无单）** | `unknown` | 任意合法值 | — | — | — | 返回 `waiting(scale_unknown)`，要求先核定规模 |
| 任意 | 任意 | 意图或来源不合法，或本次需要的规则依据不可用 | 依失败点 | 依失败点 | 依失败点 | 区分意图、定位和读取依据的错误。免稿未加载的知识不能一概视为本次出版的失败原因 |

**规则和实例的两个边界**：
1. **默认开关协议与 `demo` 实装配置的边界**：宿主协议 `demo/framework/docs/evolution/extension-protocol-v1.md:134, 377` 禁止扩展包将 `story.validate@1` 设为默认开启。DevOps 包清单 `manifest.yaml` 遵守该协议将 `story-policy` 与 `story-validation` 均设为 `enabled_by_default: false`，而目标仓 `demo/doc/extensions/manifest.yaml:19, 24` 显式将两者设为 `true`。
2. **必交与明确拒稿冲突。** [B7](DevOps评价标准.md#b7-统一story业务交付)规定非 AR 中型和复杂需求交一份，冲突先核裁决。`willPublishStory` 为真只说明插件按成文准备依据。 [宿主判定](../demo/framework/harness/scripts/utils/design-publication.ts#L293)返回冲突原因和解除条件。不能据此认定宿主已写稿、强制覆盖用户原意或违反 B7。

### 7.2 阶段 9：受管 Story 写作（`design-publication-author`）与 `story_tool` 局部辅助链

当流程到达成文节点（常规完整开发在全部施工单元核验通过后的 `closeout`，或前置成文分支的 `construction / direct`）时，宿主启动写域受限的 `design-publication-author`，签发 `story-write.md`、已签来源（`sources` / `material_sources` / `publication_sources`）、正式蓝图（`basis.design`）、验收分母（`acceptance`）、`rule_refs` 及本次独有临时目录 `scratch_dir`。

作者在写域内通过原生工具 `story_tool`（绑定 `story-local-tool` → `story-tool.mjs`）可执行四类动作：
1. **写前定位派生（`<scratch_dir>/prewrite.md`）**：传入已签物化清单、原请求、蓝图或知识清单，只读计算从 `AR/story.md` 到各可读稿、原型图与独立图片的相对链接，并核分片总数与已传入分片（未显式传入的文件一律标 `unverified_not_in_input`，绝不递归扫盘。末片未入参时警示不得定尾部例外）。
2. **正式图同号绑定与可选渲染（`AR/figures/publish/<id>.svg` + 可选 `AR/story-src/views/<id>.png`）**：传入同主干名的 `AR/story-src/figures/<id>.svg` 与 `<id>.mmd`，先调外部 Python `docx-svg.py --check-svg --json` 做结构检查，再向输出 SVG 注入 `.mmd`（CRLF→LF 规范化后）的 SHA-256 来源绑定注释。若输出列表含 `.png`，则从目标仓或 `framework/harness` 加载本地 `sharp` 渲染同宽查看件（无 `sharp` 返回 `waiting: renderer_unavailable`，禁止写空占位 PNG 或联网下载依赖）。
3. **外来原型与授权原件同字节复制（`AR/attachments/*` 或 `AR/figures/original/*`）**：将物化批次内的原型图或原件同字节复制到交付写域并读回校验 SHA-256。
4. **交前自查与编号建议（`<scratch_dir>/precheck.json`）**：显式传入 `AR/story.md`（及可选图源/蓝图），在内存中跑 `checkStoryInMemory` 与 `renumberStory`，返回 `checked_document_sha256`、章序/验收编号/链接问题与 H3–H6 及业务图题的确定性重排建议、唯一锚点同步映射与跳级 `gaps`。作者据此在写域内自行改稿。**改稿后旧 `precheck.json` 即失效**。

**`story-tool.mjs` 在 `6c4ae5068` 中的三处代码级偏差**：
1. **工具的处理分支随输入组合而变。** `story-tool.mjs:457–575` 的图形处理与普通原件复制不是同一路径。后一分支仅凭复制成功不能证明已做专业图检。实际输入是否获准、随后是否作为正式图提交及接受，由宿主和末稿检查另判。未见本次实跑出现错误图件获签收。
2. **预检与正式核验的版本依据。** 预检读取安装包默认章合同，正式核验使用本次签入依据。两者在本次文件相同时不能据此判错，换版后结果是否相同未验证。
3. **预检原件的格式范围。** 预检对请求的识别依赖 JSON。当前正式原件为 `request.json`，没有证据说明还应有 YAML 形式的请求。不能把未声明的输入报成功能缺失。

---

<a id="73-Story十章逐章推演"></a>

### 7.3 Story 十章逐章机制推演

正式章节身份、标题和反查问题见[实装章节合同](../demo/doc/extensions/devops/base/skills/story/contracts/story-chapters.json)，组织方法见[写作页](../demo/doc/extensions/devops/base/skills/story/phases/story-write.md)，独立读者按[读稿页](../demo/doc/extensions/devops/base/skills/story/phases/story-review.md)从交付正文反查原件。下列业务子节和表头说明信息分工，不能把推荐的示例版式当成固定字段校验。章内没有该项事实时，不为齐全而造内容。

全文读者先能回答为什么做、怎么做、哪里会坏、如何验收。跨章复核同时看过程与功能、正常受限与异常、真实备选和取舍、业务标题、图表选择、图前后文字及必要的重复。图与表各自表达不同信息、验收复述必要条件或临界值，均不能据此判冗余。没有额外条件就不凑图后说明。以下把写作要求、可选表达和程序能核到的部分分开。

#### 第 1 章：背景（`01-background`）
- **合同身份与边界**：`id: "01-background"`，`title: "背景"`。推荐子节为“背景与改动”与按需保留的“目标与达标判据”。**职责边界**：跨方分工归第 3 章“范围”，方案机制归第 4 章“业务方案”，可执行通过条件归第 8 章“验收”。
- **读者要作的判断**：让业务与评审读者无需前置背景即可看清**同一角色在同一次动作上的旧困难、本次发生的变化、最早可见反馈与真正生效结果**。缺历史旧状态依据时只陈述已知困难，**不得编造用户旧习惯**。仅当原件存在量化依据时才列“对象 | 衡量方式 | 目标值 | 时间窗 | 来源与观察条件”五列表，无数字依据时必须删表改写可观察改善，**不得凭空造百分比或耗时指标**。
- **追溯依据**：`RR/prd.md` 或用户原话、会议有权背景说明、蓝图 `problem / goals / in_scope` 及主运行流起点与终态（`trivial` 微型单直接取用户原话与目标，不造蓝图摘要）。
- **图文表达**。根据读者理解困难选择短句、文本短链、旧新对照或必要的关系图。只有一位参与者的流程也可能需要图。没有原始数据就不虚构改善数值。
- **跨章核对**：本章交代的“最早可见反馈 vs 真正生效结果”必须与第 4 章跨方权威、第 5 章受理/成立双落点及第 8 章主路验收观察点一致。本章出现的量化目标必须在第 10 章“观测、指标与埋点”与第 8 章验收中有对应的口径与核验出口。
- **程序检查与独立读稿**：`story-validate.mjs` 仅核章标存在、非空、无“待写”占位及标题跳级/重号/错序/同级混用（整组 H3 全无号不报错）。`design-publication-verifier` 按三问反查：① 删去“便捷、提升”等空泛评价词后是否仍能说清谁原来卡在哪一步、这次改在哪。② 最早可见反馈与真正效果是否分开、是否臆造了旧状态。③ 量化目标的五要素是否每项都有原件出处。

#### 第 2 章：术语（`02-terms`）
- **合同身份与边界**：`id: "02-terms"`，`title: "术语"`。推荐子节为“业务术语与辨析”（表头约定：`术语 | 在本需求的含义 | 权威来源与易混区别 | 对动作的影响`）。**职责边界**：具体功能校验规则归第 6 章“功能说明”，完整接口字段定义归第 10 章“附录”，方案选型取舍归第 4 章“业务方案”。
- **读者要作的判断**：消除跨端、跨团队同名异义或相邻概念混用导致的误判。只收录**会改变业务理解、范围边界或操作动作**的领域对象、状态权威、多时钟与起算时点、计数口径及例外。**禁止收录行业常识或无行为差异的旧词凑表**。
- **追溯依据**：产品/系统原件中的名词定义、会议转写纠偏与权限界定（`meeting-read.md` 同名术语在不同对象下的区分）、蓝图节点状态模型与数据契约、项目知识 `facts` 中的领域能力定义。
- **图文表达**。易混概念可并列辨析，少量术语可用紧凑列表。状态何时转换、由谁裁定影响后文时，读者应能从状态图或等价说明中区分。
- **跨章核对**：本章确立的术语标准名、状态名、时钟起点与计数口径约束第 3–10 章全篇（不得前文称“受理单”后文改称“流水记录”而不加区分，也不得把页面投影缓存混同为权威权益状态）。
- **程序检查与独立读稿**：机械层核章节与图块结构。独立读者专项反查“术语与时点/优先级”——换一个时刻、换一个主体，或把本地投影记录误当作远端真实权益时是否会导致错误动作。相邻易混概念的裁决权威与触发后果是否已辨清。

#### 第 3 章：范围（`03-scope`）
- **合同身份与边界**：`id: "03-scope"`，`title: "范围"`。推荐子节为“边界与责任交接”（表头：`对象或结果 | 本端 | 协作方 | 当前可用与联调差异 | 未具备时责任`）与“明确排除与待决边界”。**职责边界**：技术选型与谁裁决归第 4 章，操作级步骤旅程归第 5 章，单能力细节规则归第 6 章，放开时点归第 9 章。
- **读者要作的判断**：让本端、联调对端、兄弟单团队与测试验收方一眼分清**已定本单范围、兄弟单承接范围、明确非目标、外部依赖与阻塞待决项**。核心禁令：**上游隐去某份产品稿或原件未提及某功能，绝不得擅自推定为“明确不做”**。外部协作方尚未交付或当前仅有预置模拟数据时，必须把**本端当前仍须承担的触发/回传/展示/容错责任**与**当前不能成立的正式产品承诺**分开写清。
- **追溯依据**：同源 `RR / SR / AR` 全集对照、会议范围裁定与未决记录、蓝图 `in_scope / non_goals / decisions_and_gaps`、`blueprint/author.md`“一份单不等于整个需求”双向影响排查及当前代码真实前置条件核查。
- **图文表达**：带明确输入输出有向箭头的系统/部件责任边界图（Mermaid `flowchart` 或分区 SVG。简单双端交接可用 `text` 围栏 ASCII 短链），配合五列责任交接表补齐联调差异与未具备时本端责任。
- **跨章核对**：本章划定的“明确排除项”不得在第 5、6、8 章冒出正向承诺。本章的“未就绪外方依赖与有限演示边界”必须与第 8 章验收环境归属、第 9 章上线放开门槛严格呼应。未决阻塞项若与现有正式设计互斥，触发 `needs_owner`。
- **程序检查与独立读稿**：机械层不识范围语义。独立读者将其列为六大必核首项（“范围与会议更正”），逐一反查外方未交付时哪些动作仅能演示、哪些承诺不能成立、兄弟单输入输出接手方是谁、阻塞待决的裁定方与解除条件是否写明。

#### 第 4 章：业务方案（`04-solution`）
- **合同身份与边界**：`id: "04-solution"`，`title: "业务方案"`。推荐子节为“协作与结果权威”及“关键决定与风险控制”（表头：`决定或风险 | 依据与取舍或触发条件 | 影响与控制措施 | 残余与补偿责任方`）。**职责边界**：用户操作级页面流转归第 5 章，单能力条件矩阵归第 6 章，单次操作异常副作用恢复归第 7 章。
- **读者要作的判断**：向架构与业务拍板人交代**跨方谁发起、谁裁决、谁执行、谁持结果权威，以及失败在哪一步终止**。核心禁令：① 时序图中的失败返回边必须**明确终止或进入失败分支，绝不能在视觉或序号上继续顺流落入下方成功步骤**。② **仅当原件存在真实备选方案时**才按同一条件比较为何舍弃被否方案，无备选时不得虚构稻草人方案凑表。③ **不得把代码实现常量偷换写成业务裁定上限**。
- **追溯依据**：`SR/design.md`、会议技术/业务裁定、启用项目知识中的 `patterns`（角色与协调者）及 `facts`（公共能力边界）、蓝图视图关系与 `runtime_data_flows`。
- **图文表达**：跨方交互时序图（Mermaid `sequenceDiagram` 或横排参与方、纵排时间线的增强 SVG，明确区分签发/下发/授权与最终生效）。配合关键决定与风险控制表。
- **跨章核对**：本章定义的“裁决权威与失败终止点”是第 5 章受理/成立落点、第 6 章结果权威列、第 7 章跨方回查与补偿责任方的上位依据。采纳的设计模式与规约豁免补偿同步反映于第 10 章“规约判定”。
- **程序检查与独立读稿**：机械层核时序图围栏或 SVG 绑定结构。独立读者反查：遮住成功回件后失败边是否明确终止而未滑入下一步、签发与生效是否分开、选型取舍是否有原件出处、风险是否从触发条件推到具体损失与残余补偿责任方。

#### 第 5 章：业务流程（`05-flow`）
- **合同身份与边界**：`id: "05-flow"`，`title: "业务流程"`。推荐子节为“业务流程总览”与“页面交互与流转”（命名表 `页面流转表` 固定五列：`页面 | 来路/入口 | 可见内容与用户操作 | 正常反馈与结果 | 异常提示与下一站`）。**职责边界**：页面来路、可见内容、操作、反馈与下一站由本章承接。多条件优先级与多状态动作全集归第 6 章，异常副作用与重查恢复策略归第 7 章（本章保留当步必需条件并指向对应细则）。
- **读者要作的判断**：让产品、测试与客户端开发顺着完整用户目标或后台触发走通主路、独立支路与跨端交接，看清**“已受理”与“最终成立”各自的落点与用户接回结果的方式**（仅画页面跳转导航图不足以解释接受、撤销与生效）。核心要求：① **同一页面不同操作意图/不同去向必须拆行**配对各自反馈与下一站。② **抽去所有原型截图后，仅读文字与表格说明仍须完整可执行**。③ 纯后台无界面需求必须**删去页面流转表**，改为调用触发与状态观察接回说明。④ 缺原型图时只能在已定行为内补齐反馈与返回位置，**不得发明未获批的页面布局或产品承诺**。
- **追溯依据**：`UX` 原型材料与含图文档提取图（`material_sources` / `standalone_images`）、`RR / SR` 旅程描述、启用知识中的页面交互模式（如 `page-interaction.md`）、蓝图场景与运行视图。
- **图文表达**。总览说明从哪里分支，局部图沿用户目标呈现操作、条件、页面反馈和返回位置。短线性链可用 ASCII，跨角色交互可用 Mermaid 或有图源的增强图。已有原型放在对应动作旁，注明状态、与正式决定的差异，以及关联的时序、状态图和锚点。文本图不能替代实际原型。仅有原图而没有说明它在哪一步起作用，也不能完成这项交接。
- **跨章核对**：每个涉及写入的步骤在异常提示列的下一站必须与第 7 章异常恢复矩阵对齐。页面可见/禁做条件与第 6 章状态矩阵一致。引用的原型图版本与仅取图说明须在第 10 章“采用材料清单”可查。
- **程序检查与独立读稿**：`story-validate.mjs` 核本地图片链接存在、非空、未越出工程根及业务图块源绑定，但**不检查已签入的原型图是否被本章实际引用**。独立读者盲读时先顺着流程图与页面表走一遍，重点核同页不同意图是否拆行、抽去截图后能否复述操作与返回位置、受理与生效分离时用户如何接回结果。**RC.8 实物观察**：主会话绕过受管写作手写的裸稿未执行原型图提取复制与就近嵌图，第五章与第六章出现大段脱离图解的平铺表格。

#### 第 6 章：功能说明（`06-features`）
- **合同身份与边界**：`id: "06-features"`，`title: "功能说明"`。按真实业务能力或领域对象动态命名子节（替换占位名“能力边界与规则”，推荐表头：`当前状态与条件优先级 | 输入与边界校验 | 允许动作 | 禁止动作与原因 | 结果与权威`。合同标识形状 `F\d+`）。**职责边界**：跨能力串联过程归第 5 章，发生写入副作用后的恢复归第 7 章，精确接口子字段与存储键全表归第 10 章。
- **读者要作的判断**：让开发与测试对单一能力在任意初态与临界输入下得出**唯一、无歧义**的行为判定。必须分开写清：① **多条件判断的显式优先级**（用优先级决策表，避免两条件同真时结果冲突）。② **多状态下的可见、可做、禁做及具体原因**（正常条件受限在此写清**解除条件**，不得混作第 7 章系统异常重试）。③ 数值单位与临界值归属（含或不含边界）。④ **对象切换、切卡、切账号或注销重启后，在途异步旧回件与本地暂存数据的处置规则**（防旧回件篡改新对象状态）。⑤ 展示侧脱敏值与业务请求真实身份的隔离。 涉及存储时还要辨明数据作用域、寿命和对象切换后的清理条件。
- **追溯依据**：蓝图逻辑/开发视图节点职责、条件矩阵与数据作用域契约、启用项目知识中的 `constraints`（如 `ux-consistency.md`、`security-privacy.md`、`resource-usage.md`）与 `design-patterns/decision-tree.md`、工程代码已核实的边界行为。
- **图文表达**：以有优先级的条件决策表、状态—动作矩阵为主。局部 3–5 步条件判定树可用 `text` 围栏 ASCII 表达。有授权原型局部图时就近贴图，不得伪造未批 UI。
- **跨章核对**：本章的临界值、正常受限解除条件、切换旧回件丢弃规则必须逐项在第 8 章“验收”（临界与相反输入）中有对应正反断言，且涉及的存储键清除条件与接口错误码在第 10 章“本地数据与存储”“接口契约”中给出精确键名与枚举值。
- **程序检查与独立读稿**：机械层仅核标题跳级、重号、错序与同级有号/无号混用（`renumberStory` 保护“3种方式”“30天有效”等自然量词标题不被误剥前缀，但对整章 H3 全无编号不报错，只能靠独立读者审稿发现）。独立读者通过“反转初态、替换目标对象、改变临界值”测试决策结果是否仍唯一，并核异步旧回件防护与脱敏/身份分离。 对存在阈值的条件，读者分别代入边界前、等于和超过边界的输入，比较下一动作、提示、实际状态和副作用。

#### 第 7 章：异常与恢复（`07-exceptions`）
- **合同身份与边界**：`id: "07-exceptions"`，`title: "异常与恢复"`。推荐子节为“异常与恢复矩阵”（表头：`副作用情形 | 已生效部分与显示 | 可做与禁做 | 请求身份与重查/重送区别 | 恢复方与终止凭据`）。**职责边界**：方案级架构风险归第 4 章，无故障的正常业务受限归第 6 章，版本特性开关关停与回滚归第 9 章。
- **读者要作的判断**：指导研发、运维、客服与用户在失败或超时发生时**安全恢复且绝不制造重复扣款/重复开卡/脏状态等二次副作用**。核心规则：**按有无实际写入副作用四分法组织**——① 无动作 / 未发出或对端明确无副作用拒绝。② 已完整回滚。③ 部分已生效（必须保住原单待处理状态续办余项，不得当全败重开新单）。④ 已发出但结果未知（超时/断网/掉电）。**没有写入副作用的纯查询不得强塞复杂恢复套话**。有副作用的操作必须明确区分**状态回查、携带同一幂等身份的同次重送、发起全新操作**三者的允许与禁止边界，以及谁接手恢复和可观察的终止凭据。
- **追溯依据**：蓝图每个写入操作在 `runtime_data_flows` 中的对端副作用、超时回查与补偿契约，启用规约（如 `dfx-baseline.md`、`observability.md`），以及施工代码真实实现的幂等键与错误分支。
- **图文表达**：存在跨方状态不一致、补偿事务或迟到回执时，**先画回查、补偿与终止有向图**（Mermaid 或分通道增强 SVG，前进与回退分走不同通道），再配五列副作用恢复矩阵。
- **跨章核对**：与第 4 章失败终止边、第 5 章页面异常下一站、第 8 章“边界与恢复”验收组、第 10 章接口错误码及异常诊断埋点一一咬合。
- **程序检查与独立读稿**：独立读者将其列为六大必核第三项（“写入副作用与恢复”），专项反查未发送、结果未知与已证失败是否分开，主动取消、离线未达与权威拒绝的提示及终止凭据是否区分，以及如何阻止结果未知时的盲目重提。

#### 第 8 章：验收（`08-acceptance`）
- **合同身份与边界**：`id: "08-acceptance"`，`title: "验收"`，合同带 `"acceptance": true` 专用标记。推荐按主路、边界与恢复、专项与环境分组或拆表（表头：`编号与来源 | 前置与可达状态 | 动作 | 应见及禁见 | 通过证据与观察点 | 责任与环境`。编号形状 `AC-[A-Z]?\d+`、`BD-[A-Z]?\d+`）。**职责边界**：业务规则本身的定义留在第 5、6、7 章，本章只写可直接判对错的可执行验收条款。
- **读者要作的判断**：让测试、独立核验与需求验收人能够**不靠猜前置条件、不混用模拟与真机**地逐条复现并判别通过或失败。核心要求：① 每条必须写到**真能到达声称状态的准备条件**、具体动作、**正向应见与反向禁见**、通过证据观察点及真实责任方与环境（端侧单测 / 跨端联调 / 实机硬件 / 运营后台）。② **不得以单侧返回成功冒充跨端联合成功，不得把编译通过或模拟常量当成真机设备效果或业务上限**。③ **完整保留上游或正式蓝图的原始验收编号**（补充的衍生情形可共享原号并单列来源，微型无编号单仍须写成可判对错的条目）。
- **追溯依据**：`story-acceptance.mjs` 解析的三类正式分母——完整蓝图全部视图节点与运行流的 `acceptance.criteria` + `acceptance.boundaries`（`from_sources`，绝不把 `verification_refs` 混作验收号）、短设计显式绑定的 `blueprint_binding.acceptance_ids`（`bound`），或微型无蓝图单的原始需求与会议要求（`none`）。叠加工程 `ut` / `testing` 实证边界。
- **图文表达**：以分组结构化验收表为主（不画装饰图）。
- **跨章核对**：覆盖第 1 章目标、第 3 章本端联调责任、第 5 章主支路、第 6 章临界值与旧回件隔离、第 7 章四类副作用恢复及第 10 章规约/观测验法。
- **机械校验与独立读者反查（含 `6c4ae5068` 校验盲区）**：
  - `story-validate.mjs` 机械核对：当 `acceptance.kind` 为 `bound` 或 `from_sources` 时，检查分母中的每个正式编号是否出现在本章可见正文中（屏蔽注释行），缺失任一适用编号报 `counterexample`。当 `from_sources` 下宿主声明了设计依据（`basis.kind === 'full'` 或存在 `basis.design`）却未在 `sources` 中找到有效蓝图、存在多份蓝图歧义，或 `cu-*` 主体未显式走 `bound` 绑定时，报 `missing_evidence`。
  - 没有正式编号义务的 `none` 与有依据但缺件的情况分开。`story-acceptance.mjs:116` 接收 `scopeItems` 却没有直接读取该参数，仍有其他验收来源。编号存在不能证明内容一致。新增解释场景与正式编号混用、文字改变了条件或遗漏副作用，均须对照原件判断。

#### 第 9 章：交付与上线（`09-rollout`）
- **合同身份与边界**：`id: "09-rollout"`，`title: "交付与上线"`，`review_status` 是合同中出现的名称，不能由此认定独审已运行或通过。推荐子节为“交付物”（`交付物 | 接收方 | 用途与确认办法 | 时点与前提`）与“启用门槛、存量与回退”（`对象 | 默认与放开门槛 | 停止新增或回退后在途与存量处置 | 不可逆边界与接手方`）。**职责边界**：单功能规则归第 6 章，单笔操作运行期报错恢复归第 7 章。
- **读者要作的判断**：让发布经理、运维、协作团队与业务方清楚**谁在什么前提与时点接手什么实物，现在处于有限演示模拟还是具备生产放开资格，以及紧急关停或回退旧版时在途与存量业务由谁兜底**。核心禁令：① 外部联调或真机验证尚未通过、当前仅靠模拟替身跑通时，**不得写成默认开放或已具备生产上线条件**。② 不同交付物有不同前置条件时不得笼统全写“本轮交付”。③ 必须按**新增、在途、存量**三类对象分别交代停止新增或退回无入口旧版后的履行接手方，并点明哪些外部已生效动作不可逆。
- **追溯依据**：蓝图部署与协作决定、联调与环境缺证记录（`testing` 阶段保留的未验边界）、启用规约中的 `deliverables.md` / `compatibility-checklist.md` / `env-exceptions.md`。
- **图文表达**：以交付物表和门槛/存量回退表为主。**仅当多方交付或开关放开存在明确先后依赖顺序时**才画开放顺序依赖图（Mermaid `flowchart LR` 或 SVG，不得因排版先后虚构日历排期）。
- **跨章核对**：与第 3 章未就绪外部依赖、第 8 章未执行真机/联调环境项、第 10 章配置默认开关及工程依赖兼容边界严格一致。
- **程序检查与独立读稿**：独立读者将其列为六大必核第四项（“联调放开与回退”），严查演示模拟是否被包装成生产放开、各接收方前提是否分列、关停回退后的在途/存量接手方与不可逆动作是否交代清楚。

#### 第 10 章：附录（`10-appendix`）
- **合同身份与边界**：`id: "10-appendix"`，`title: "附录"`，合同带 `"appendix": true`。定义**七类可选精确查阅子节**：① `接口契约`、② `本地数据与存储`、③ `配置与开关`、④ `工程依赖与兼容`、⑤ `规约判定`、⑥ `观测、指标与埋点`、⑦ `采用材料清单`。**职责边界**：理解型业务叙述归第 1–9 章（读者不翻附录也须能答出整体业务问题）。过程 JSON、构建机器摘要与测试运行原始日志留归宿主原生记录，不塞进附录。
- **哪些内容成节。** 读者用正文里的业务名称查到技术契约、规约依据、指标口径和来源。七类信息按本案义务取舍。审核时逐项查是否适用，展示时不机械地凑七节，不把不同问题挤进一张表，也不用空行或“无”代替判断。
- **七类分项各自的依据、必填要素与禁令**：
  1. **接口契约**（仅存在已授权读取的接口变更时保留）：按正文业务名映射发起方与时机、子字段、单位、可空条件、结果值与失败错误语义、后续行动及新增/复用标记。区分正式设计契约、同版代码实得与待决项。
  2. **本地数据与存储**（仅涉及持久化、缓存或暂存时保留）：逐对象列键与值、介质与作用域、账号/卡隔离与寿命、注销/切对象清除条件与加密/脱敏保护，**不得隐去“禁止缓存”规则**。
  3. **配置与开关**（仅涉及配置、默认开关或演示常量时保留）：区分正式默认值、覆盖生效方式、关闭与旧版缺项行为，以及与代码内演示模拟常量的边界（演示值不覆盖正式要求）。
  4. **工程依赖与兼容**（仅存在跨模块或外部工程依赖变化时保留）：列变更内容、旧版/对端兼容边界与接手方。
  5. **规约判定**。查生效条件和末尾例外，解释本案哪些具体事实命中，怎样影响设计、补偿与验法，必要时说明重要相邻规则为什么未命中。启用清单决定查阅范围，不能仅凭存在启用项就推出每单必须有同名小节。只列文件名不能说明本案适用性。
  6. **观测、指标与埋点**（仅存在统计或观测义务时保留）：有业务指标时先列统计对象、分子分母、归属、去重口径、时间窗、迟到回执归属与取数方，再按动作列触发结果、何时可知及已有/新增覆盖与缺口。仅做状态诊断观察时保留事件并省略比率分母。**无产品或系统授权不得新增运营采集**。
  7. **采用材料清单**（有需求来源材料时保留）：按阅读稿归并合成原件，给出从 `AR/story.md` 可达的获准相对链接、原件名、固定版本或短摘要、实际业务贡献，并单列图（如 `images_only` 仅取图来源）、会议纪要与派生设计的采用及有意义排除范围——**不得以正文自报、可变临时路径或业务代码路径替代原始证据集合**。
- **跨章核对**：附录每一行必须能按第 2–9 章使用的**同一业务名称**反向索引，且附录中的精确数值、单位、键名、错误码、埋点时机与第 6、7、8 章正文唯一对齐。
- **实际读者能核到什么。** 校验器能辨别部分标题结构、来源与引用差异，不能判断各项业务事实是否讲清。RC.8 的主会话稿没有单独的规约适用查阅节。更实质的缺口是难以追到本案触发事实和例外，观测表的跨行复用也没有交代各分支独有信息。仅凭这一稿无法评价正式独立读者的检出能力。

---

### 7.4 阶段 10 与阶段 14：机械终检（`story-validate.mjs`）、独立读者审稿（`design-publication-verifier`）、跨阶段退修与整体交付

#### 7.4.1 阶段 10a：`story-validate.mjs` 确定性拦截集与实装放行盲区对照

当 `story-validation` 绑定启用（`demo` 为 `true`）时，作者每次交稿后宿主先自动调用 `story-validate.mjs`（零子进程纯内存校验，预先比对 8 项 `validation_inputs` 受管摘要防篡改），通过后才派发独立读者，未通过则直接将结构化 `findings` 退回 `design-publication-author`：

| 校验维度 | `story-validate.mjs`（RC.8） 实际拦截（报 `counterexample` 或 `missing_evidence`） | `6c4ae5068` 实装中未拦截或静默放行的盲区 |
|---|---|---|
| **章序与占位符** | 十章 `<!-- story-chapter:... -->` 缺失、错序、重复、数量不符。章正文为空（仅注释）。含 `待写` 等占位问题。代码块围栏未闭合 | 不做自然语言空话、表格“同上”（除非命中固定占位词表）或跨章语义矛盾判断 |
| **层次编号、图题与锚点** | 标题跳级（如 H2 下直出 H4，报 `gaps`）。同父节下重复编号（`duplicate_number`）、显式编号错序（`sequence_mismatch`）、同父节有号与无号混用（`mixed_numbering`）。业务图题错序。坏 `#anchor` 内链 | **整章三级标题全部不写编号不报错**：磁盘 [DevOps软件实现设计.md](DevOps软件实现设计.md) 要求“同层独立小节全部无号也要产生可处理的差异……正式校验核全组漏号”，但 `6c4ae5068:story-doc.mjs:472-480` 将全无号标为 `errorKind = 'unnumbered_style'`、`error = false`，`story-validate.mjs` 只拦截 `chg.error === true` 的项，导致整章 15 个三级标题全漏号直接 `pass` |
| **正式验收编号** | 从已声明的验收范围与签入原件确定适用编号，有正式义务时核缺号、重复与依据。明确无编号的委托另判 | `scopeItems` 传入本身不证明被使用。检查到编号不证明前提、动作、结果相符，也不能由额外编号的形式直接推定新增了工程承诺 |
| **链接、原型图与签入范围** | 损坏的 Markdown 链接/图片语法、绝对路径、盘符、`..` 越出工程根、已传入签入文件字节为空。`document` / `resources` / `sources` / `rule_refs` / `view_paths` / `editor_sources` 摘要漂移报 `document_drift` / `signed_input_drift` | ① **不核已签原型图/材料图是否被正文实际引用**（零引用的原型图完全放行）。② 正文引用了**未随本次签入列表传入**的仓内相对路径时，`checkStoryInMemory` 只记入 `unverified_not_in_input`，而 **`story-validate.mjs` 未读取该字段，不报任何 finding**。③ `request_file` 读取失败静默忽略、不验摘要、不入 `providedFiles`。`scope_sha256` 仅原样回显不比对 |
| **业务图块、镜像与 SVG 安全** | `story-figure:<id>:begin/end` 块语法损坏、残留旧 `story-reading` 槽、正文 Mermaid 与镜像 `.mmd` 漂移、显示 SVG 缺 `.mmd` 来源绑定注释或绑定过期、`editor_sources` 缺项或拿 PNG/显示副本冒充编辑源。`resources` 内 `.svg` 含 `<script>`、事件属性、外链、`file:` 或非白名单 `data:` URI | ① 纯内存 SVG 安检**只扫描列在 `resources` 中的 `.svg`**，对列在 `sources / view_paths / rule_refs / editor_sources` 中的 SVG 及其嵌套依赖不递归跑安检。② 未检查 XML `DOCTYPE / ENTITY` 与 `<foreignObject>`。③ 与 `figures.mjs` / `story-tool.mjs` 调外部 Python `docx-svg.py` 的规则集不完全同一 |

#### 7.4.2 阶段 10b：独立读者（`design-publication-verifier`）盲读反查、视觉分层与跨阶段 `needs_owner` 回环

机械终检通过后，宿主在**与作者硬隔离的只读会话**中启动 `design-publication-verifier`，签发 `story-review.md`：

1. **三步同回合盲读与反查**：
   - **第一步（不看原件与作者解释，只读交付稿与实图）**：模拟首次接手该业务的读者走完主路、条件翻转支路、结果未知与关停回退，核图文是否自相矛盾、失败边是否错入成功。
   - **第二步（放下稿件，打开本次签入原件与全部启用知识独立反查）**：直读 `knowledge/manifest.yaml` 中启用原件全文及末尾例外（只读角色禁跑 `knowledge-task.mjs` CLI），对照十章合同逐类核对六大高危漏项（范围与会议更正、术语与时点/优先级、写入副作用与恢复、联调放开与回退、附录七类精确查阅、验收与跨端终态），每类专找“作者若整块漏写、仅靠稿内互查绝不会发现”的事实及肯否方向。
   - **第三步（按视觉模态分层填报逐图 `observations` 并一次交齐结论）**：
     - 纯文本或仅有 ASCII 时仍要检查业务分支、依据和读者能否独立使用。没有原生图形观察对象，只能免相应逐图报告，不能自动判为通过。
     - 有签入图示对象、**源可证且本单无画面显示要求**（或宿主注入的 `storyReviewCapability` 声明当前模型无视觉能力且无仅像素承载的事实）：逐图填 `basis: "source"`，在 `evidence` 列图对象与同版 `.mmd` 图源路径，在 `finding` 写明已核对的条件/方向/终态及“未实看渲染画面”的范围与理由（禁只写“通过”二字）。
     - **存在明确显示要求或关键事实仅在像素画面中**（如用户要求目检排版、已采用规则要求显示核验、或正式交付为位图原型）：支持视觉且拿到同宽查看件/位图时实看并填 `basis: "display"`。**若缺查看件或当前模型无视觉能力，不得猜测字体几何遮挡或伪造通过，也不得让作者删图绕过，必须返回 `status: "waiting"` 并指明缺证范围**。
2. **三路出口与跨阶段返修回环**：
   - **稿件漏写、错写、图文不符或编号/查阅缺漏** → 一次交齐全部反例退回 `design-publication-author` 局部返修，复验只重核受影响章节与连带耦合处。
   - **仅缺可读原件或必要显示实看证据** → 返回 `waiting`，沿原 `feedback_invoke_id` 待补证后续办。
   - **正式蓝图/代码实得本身与有效需求原件或红线规约互斥（`needs_owner`）** → 按 `story-review.md:7` 规定，正文与原决定矛盾时读者不要求作者改稿掩盖冲突，作者与读者保留半稿报 `needs_owner`。宿主 `goal-phase-runtime.ts` 据此**从收尾成文阶段跨阶段回退至 `initial-design-author` 或目标 `work-unit-author` + `work-unit-verifier`**，待设计与工程代码重新核验准入后，再回到 `design-publication-author` 同步成稿。
3. **证据范围。** 本次停在施工核验，未见受管 Story 作者、正式校验、独读的同版交回。图形工具是按需调用。启用绑定、单独程序验证、旁路稿件和正式交付不能混作同一级证据。

#### 7.4.3 阶段 14：整体交付收口

当所有正式工程单元（及跨 CU 组合验证）取得 `work-unit-verifier` 通过证据，且成文状态满足本单策略（免写单 `required=false && willPublish=false`，或必交/索要单的 `publication.json` 已记录同版 `AR/story.md` 的 `review.verdict.status === 'ready'`。若请求为 `archive` 且 `story-archive-action` 启用则还须完成受管远端归档读回）时，宿主 Goal 状态机进入完成态，向主会话返回 `goal_session_result`（含 `run_id`），释放写权并转入阶段 16a 主会话使用记录结算。

---

<a id="8-第四幕-演化归档结算与反馈"></a>

## 8. 独立更新、渠道操作、结算与反馈

交付后，人通常向写作模型说明要改变什么。也可能收到被评版本的外部意见、需求系统新材料或明确的归档与恢复委托。若现场已有人工修改，它属于需要保护的现状。

### 8.1 阶段 15a：直接改稿、外来批注、变更回流与 `/story update` 事务闭环

#### 8.1.1 独立更新的因果状态机与三方合并保护

材料发生变化时，盘点、取得答复、处理到件与确定最终差异是连续动作。独立更新不必先开一个开发运行。直接润色一句话、只有材料没有稿和已有受管稿，各自有不同终点。

```mermaid
flowchart TD
    A["本轮更新委托"] --> B{"需要取得或核对新材料？"}
    B -->|是| C["盘点并按本轮选择处理来件"]
    C --> D["与上次可核版本比较"]
    B -->|仅改表达| E
    D --> E{"是否已有稿件？"}
    E -->|无稿| H["交出实际差异和缺口，不创建空稿"]
    E -->|有稿| F{"是否改变正式决定？"}
    F -->|是| G["回原责任人核影响"]
    F -->|否| S{"稿件由谁持有？"}
    G -->|已有有效决定| S
    S -->|受管稿| M["由原请求的获权角色接续"]
    S -->|独立更新| I["冻结写前范围与被评版本"]
    I --> P["准备候选，逐项核意见"]
    P --> T{"写前复核与合并"}
    T -->|有冲突| P
    T -->|可接收| O["本地关闭，区分待复核与已完成"]
    O -->|另有撤回授权| R["核归属并保留可分离的人改"]
```

核心保护机制的实装分工：
- **写前保护**。`inputs` 保存写前底稿 B，`reviewed` 指实际被评版本，可能不同。`apply` 以 B、候选 A 和当前现场 L 合并并复核写前现场。可并存的人改与本轮所有的改动分开记录。冲突不直接写入稿件。`updateApply` 在收到 `request_file` 和 `recorded_draft_sha256` 两项时拒绝独立覆盖受管稿，不能单凭目录里有 `publication.json` 推断已经触发该保护。
- **外来批注的被评底稿 64 位版本硬绑定**：收到外部 Word/Markdown 批注回稿时，调用方必须在 `--data` 顶层传被评底稿路径 `base`，并在每条 `opinions` 中带 `external: true` 与该底稿的 64 位 SHA-256 `version`（仅凭锚点文字相同不能代替版本核验。版本失配只留存原件与待核位置）。当 `prepare` 将意见路由标为 `original_request`（涉及行为、范围或安全口径改变）时，`feedback` 必须附原决定方的独立采纳依据 `authority`，禁止拿现稿或来稿自证采纳。
- **独立图面查看、增强与形态切换（`view` + `story-tool.mjs`）**：
  - 只读查看：`story-cli.mjs view --feature <单> --mode status --json` 返回各业务图行号、ID、当前形态（`inline` / `mermaid` / `svg`）及绑定状态，零写盘。
  - 候选切换与防漂移：在更新轮次中带 `--candidate <candidate_path>` 执行 `view --mode prepare / svg / mermaid / toggle`。若正文 Mermaid 与镜像 `AR/story-src/figures/<id>.mmd` 不一致（`source-drift`），普通 `prepare` 拒绝静默覆盖人改镜像，须显式 `--sync story` 或 `--sync mirror`（且旧 SVG 自动降为 `svg-stale` 禁止切入或归档）。
- **结果归属**。独立更新涉及正文、候选、记录及本轮被允许的图源和附件，不能改写宿主 `publication.json`。`story-cli.mjs:350–355` 同时核是否要求审读、完成结果、稿件匹配及已就绪的独读判词。`close` 回件区分工程与业务复核。本地关闭不等于原生接受。
- **撤回边界**。用户明确要求撤回本地修改时，`updateRestore` 核写前原件、现件和 `ownedAfter`。只有前像、没有可证写后归属，或混有无法分离的变化时，不能凭有备份就整份覆盖。新增引用仍在用的资源不随撤回任意删除。

#### 8.1.2 开轮、接续与原决定的实际行为

1. `updateInputs` 能在有现稿、没有新增 `sources` 时开轮。局部措辞、原件未变也可能合法使用空集合。对于必须重新取材的委托，空参数本身无法区分尚未盘点和已经确认没有新增件。
2. `updateStatusInventory` 给 `compareUpdateBaseline` 传当前 `inventory`，`updatePrepare` 没有给同一比较器传这一输入。所以只存在于待导入盘点里的变化，在准备结果中没有同等的可见性。不能扩大到所有已导入材料。
3. 同一段决定失效与异段修改分开处理。用实装 `updateInputs → updateFeedback → updateApply → updateClose` 做隔离对照。登记 `retained` 后，仅改其他段落可以关闭。改变原段或删掉锚点时，关闭回件为 `open`，原意见重新待决。原稿不变时，带保留说明才按保留处理。此对照只证明这几种输入，不代表所有迟到批注或并发改稿都已核过。
4. **发布包源码夹带维护批次号与旧方案演进史（违反发布包边界 `D9`）**：`6c4ae5068:update-comparison.mjs:3` 顶部注释直接写有维护批次代号 `“与 S02 已核系统批次回执比较，不再依赖 fetched.json、文件时间戳（imported_at/updated_at）或写前图集推定”`。此外，本方归档回流稿（`delivery_return`）在该比较器中仅将条目 `kind` 由 `system_fetch` 改标为 `delivery_return`，只有当其 SHA-256 与上一关闭记录 `closed_materials` 完全一致时才进入 `unchanged`，首次无关闭记录基线时仍留在 `changed` 中。

---

### 8.2 阶段 15b：外部渠道归档（`archive`）与覆盖恢复（`restore`）

**两条归档入口。** 已有现稿且用户明确要求上传时，主会话走独立 `publish --archive`，无需重派写手。原请求已授权受管归档时，由 Maison 按实际前提调用 `archive-story.mjs`。两条路径共用渠道处理，取授权与固定输入的方式不同。本次 demo 启用了独读、成文规则和专业校验，但未启用受管归档动作。`entries.mjs --purpose archive` 的绑定检查与独立发送命令不等价。

| 环节 | 输入、写入者和输出 | 结果边界 |
|---|---|---|
| 1. 核对象与发送资格 | `publish.mjs` 核外部单号、本次请求、同版稿件、可用审读及获准附件。用户仅指定正文摘要且稿含附件时，还需要集合身份。另有明确的集合摘要时核它与当前选择一致 | 选择集摘要不是每条调用都必须手填。预检明确阻断才可说未发送，不能把所有异常都推成远端未写 |
| 2. 备份 | 系统单通过目标工程适配器核当前版本和授权。已有远端正文需要覆盖时先保留写前实物及摘要。只有真实备份才可供后续恢复 | 远端版本改变、缺读回或缺当前覆盖依据时，不能按旧基线宣告成功。真实平台效果仍待证 |
| 3. 上传及读回 | 归档把获准的本地稿作为系统正文，按本次授权处理真实附件和引用。蓝图评审稿并非自动上传项。读回后比较版本和实际引用 | `pending` 或外写结果未知时看原操作与渠道读回能力。找回旧操作不等于已经上传本地新稿 |
| 4. 远端恢复 | `publish --restore` 按真实归档记录及原目录定位覆盖前备份，核路径与文件摘要，经 `restoreFromArchive` 恢复并核对。此操作不改本地 Story | demo 对接的 [restore.js](../demo/doc/extensions/devops/adapters/scripts/restore.js#L28) 遇到第三方改动先报冲突。`--cancel-conflict` 对应取消本次冲突处置，不授权强制覆盖。与 §8.1 本地撤回是两种动作 |

**谁读归档历史。** `publish.mjs:135` 定义 `readPublishHistory`，同文件第 218、232、255、288、684、710、881、929、956 行调用。外部模块没有导入这个函数，并不表示没有实际读者。

---

### 8.3 阶段 16：使用记录结算（`usage`）、项目统计（`/story stats`）与工具问题反馈（`/story feedback`）

#### 8.3.1 四路账本结算与防伪造保护（`usage.mjs` → `doc/usage.json`）

`base/skills/story/contracts/usage.json` 定义账本固定路径为 `doc/usage.json`（合同标识为 `schema: 1`，历史设计名称 V5 与文件格式号分属不同口径），合法步骤键封闭为 9 项：`design`、`story`、`story update`、`spec`、`plan`、`coding`、`review`、`ut`、`testing`。

结算命令**不接受任何人工手填的耗时、成功布尔值或提交人**，仅接受真实生产者证据与运行定位参数：

1. **受管 Goal 运行完结结算**（主会话跑 `usage --finalize --feature <主体> --run-id <运行号>`）：只采信宿主运行状态中已被正式对象接收的 `accepted_activities`（排除 `verification_only` 纯验证运行与未完成运行），从运行权威事件流配对 `agent_invoke_start/end` 与 `harness_start/end` 计算秒数，并从工具耗时中扣除与父 Agent 调用重叠的区间防双计。缺起止事件时保留步骤完成空对象 `{}` 并报 `timing_gaps`，**绝不填 0 秒**。
2. **直接交稿结算**（`usage --finalize --request-file <原请求>`）：仅限无 `origin_request` 的非 Goal 直接出版请求，且 `publication.json` 已完成必交稿及 `ready` 独审。因无运行事件流，`story`、`review`、`design` 步骤均记为无 `spent` 键的完成行 `{}` 并附计时缺口说明。
3. **主会话直接微改**。`--direct` 接收实际检查原件并核目标。`usage.mjs:1017–1055` 先解析报告，从报告或参数取得请求文件。有请求文件才进入查原请求的分支，包括原生运行和规模判断。只有 feature 且报告没有请求路径时，不能声称同一项核对也已执行。证据中仍须有适用的原生来源与有效目标。此处没有实测误记完成。
4. **独立更新自动结算**（`update --action close` 内部直调 `recordUsage`）：累加 `story update` 的 `rounds`（正整数）与有效起止秒数 `spent`。

**哪些活动实际记入账本**：
- **无宿主自动结算钩子**：除独立 `update close` 外，受管开发完结后没有任何 `action` 绑定自动写 `doc/usage.json`。若主会话在答复用户前忘调 `usage --finalize`，账本即漏记。
- **两种写账入口**。`usage.mjs` 的正式 `finalize` 路径与独立 `close` 记录活动的调用不同。查询不补写。判断是否漏记须同时核原操作是否完成、是否具备写权和记录器的实际回件。
- **RC.8 实跑。** 当前工程运行未完成，前台尝试直接结算。事件 873 报 `evidence_missing`，877 报 `evidence_not_completed`。两次均为 `recorded=false`、`changed=false`。这只能证明两次没有写入，不能推断整个项目账本为空，也不能改记为其他拒绝原因。

#### 8.3.2 统计如何区分没有记录和没有时长

用户输入 `/story stats` 时，主会话转读 `base/skills/story-stats/SKILL.md`，运行 `python stats.py collect --project-root .`：
- **目标仓零写入**：只读 `doc/usage.json` 当前字节快照与 `git log --full-history HEAD -- doc/usage.json`（用 `git cat-file -p` 取真实父提交，对比各父版账本 JSON 归属每笔提交新增或修改的需求节点。合并提交只计独有节点且不强摊整笔增删行数 `None`。多需求同提交标 `mixed: true`，项目汇总按提交 SHA 去重），将 `facts.json` 写入工程外系统临时目录 `story-stats-*/`，再由主会话按 `templates/report.md` 在同临时目录生成 `report.md`。
- **计时字段怎样一起解释**
  `stats.py:223–224` 统计可计时记录，`story-stats/SKILL.md:15` 解释使用条件。
  `timed = [x["spent"] for x in done if "spent" in x]`
  `steps[step] = {"completed": len(done), "timed": len(timed), "spent_total": sum(timed), ...}`
  `spent_total` 是有计时记录的累计。`completed=0` 说明没有可见完成记录，不能推断工作没有发生。`completed>0, timed=0` 表示有记录但时长未知。只有 `timed>0` 才能解释已计时部分的零值。`story-stats/SKILL.md:15` 明确要求结合这三个字段。单看合计有误读风险，不能据此断定最终报告一定误报。

#### 8.3.3 `/story feedback` 工具问题反馈的内外网分流

`/story feedback [说明]` 专用于报告 DevOps / Framework 工具自身缺陷（不收需求单号、不收 token、不改业务代码、不混入 `/story update` 业务需求变更）：
1. 主会话先运行 `story-cli.mjs feedback --text "<用户多行原话>"`（`6c4ae5068:story-cli.mjs:101-127`）。
2. **仅有外网通用 `base/` 包时**：`<ext>/devops/adapters/skills/feedback/SKILL.md` 不存在，CLI 返回 `{ ok: true, status: "unconfigured", sent: false }`，主会话如实告知未配置目标反馈通道、未发送。
3. **装有环境反馈 Skill 时（内网真实平台或 `demo` 模拟层）**：CLI 返回 `status: "handoff"` 与 `skill_path`，主会话转读该 Skill 执行。在 `demo` 中，`adapters/skills/feedback/SKILL.md` 指示运行 `record-mock.mjs` 写入隔离临时目录 `story-feedback-mock/` 并强制回显实际路径与“模拟反馈（未外发）”。
   - **路径定位细节不一致**：主 `story/SKILL.md` 与 `story-cli.mjs` 均按 `framework.config.json > paths.extension_dir` 动态解析 `<ext>`，而 `demo/doc/extensions/devops/adapters/skills/feedback/SKILL.md:15` 硬编码了 `node doc/extensions/devops/adapters/skills/feedback/record-mock.mjs`。 若实际发送结果不明，只有原发送的读回才能回答是否送达。当前模拟路径没有真实平台结果。

---

<a id="反查项目依据"></a>

## 从一个结果反查项目依据

[原始诉求](DevOps原始诉求.md)的 H-xx 指历史原话，评价列 H1–H4 是安装适配条款。下表按接收者给出反向查找入口，不代表条款通过。[全景](DevOps能力与架构全景.md)解释分工，[模型任务设计](project/maintenance/软件实现设计/模型任务设计.md)解释实际任务如何到达各角色。

| 读者想查的结果 | 原话 | 目标 · 实现 · 评价 | 到本文哪里查实物 |
|---|---|---|---|
| 插件能找到，升级不损坏目标仓内容 | H-25–29、31 | [目标 H](DevOps设计目标.md#goal-h) · [实现 H](DevOps软件实现设计.md#impl-h) · [H1–H4](DevOps评价标准.md#criteria-h) | [§4 安装与适配](#4-阶段0-安装启用与适配) |
| 原件怎样到达，哪些图文成为设计依据 | H-03、17–18 | [目标 A](DevOps设计目标.md#goal-a) · [实现 A](DevOps软件实现设计.md#impl-a) · [A1–A5](DevOps评价标准.md#criteria-a) | [§5.1–5.2 盘点、提问与绑定](#5-第一幕-首屏至有效开发输入) |
| 会议、提取稿和多方范围怎样传到正式设计 | H-04–06、17 | [目标 A](DevOps设计目标.md#goal-a) · [实现 A](DevOps软件实现设计.md#impl-a) · [A6–A8](DevOps评价标准.md#criteria-a) | [§5.3 会议与历史承接](#5-第一幕-首屏至有效开发输入) |
| 谁能决定，哪些原话和未决项约束后续 | H-05–06、15 | [目标 C](DevOps设计目标.md#goal-c) · [实现 C](DevOps软件实现设计.md#impl-c) · [C1–C3](DevOps评价标准.md#criteria-c) | [§5–6 答复、裁定与质询](#6-第二幕-知识四要点与工程闭环) |
| 事实、规约和模式如何改变设计和单元责任 | H-19–21、68 | [目标 D](DevOps设计目标.md#goal-d) · [实现 D](DevOps软件实现设计.md#impl-d) · [D1–D6、D9–D10](DevOps评价标准.md#criteria-d) | [§6 选择与传递](#6-第二幕-知识四要点与工程闭环) |
| 代码与工具结果是否证明承诺兑现 | H-20–22 | [目标 D](DevOps设计目标.md#goal-d) · [实现 D](DevOps软件实现设计.md#impl-d) · [D7–D8](DevOps评价标准.md#criteria-d) | [§6 施工与独核](#6-第二幕-知识四要点与工程闭环) |
| 是否交稿、谁交、独读读到哪一版 | H-02–04、14 | [目标 B](DevOps设计目标.md#goal-b) · [实现 B](DevOps软件实现设计.md#impl-b) · [B6–B8](DevOps评价标准.md#criteria-b) | [§7.1、7.2、7.4 成文与收件](#7-第三幕-Story成文与十章推演) |
| 十章、图文、精确查阅和指标表达 | H-09–16、22 | [目标 B](DevOps设计目标.md#goal-b) · [实现 B](DevOps软件实现设计.md#impl-b) · [B1–B5](DevOps评价标准.md#criteria-b) | [§7.3 全文与章内功能](#73-Story十章逐章推演) |
| 人在评哪一版，采纳或保留如何流转 | H-04、15、18 | [目标 C](DevOps设计目标.md#goal-c) · [实现 C](DevOps软件实现设计.md#impl-c) · [C4–C5](DevOps评价标准.md#criteria-c) | [§8.1 变更进入与分责](#8-第四幕-演化归档结算与反馈) |
| 独立更新、无稿变更、人改和撤回 | H-08、15、17–18 | [目标 E](DevOps设计目标.md#goal-e) · [实现 E](DevOps软件实现设计.md#impl-e) · [E1–E6](DevOps评价标准.md#criteria-e) | [§8.1 从取材到撤回](#8-第四幕-演化归档结算与反馈) |
| 谁获准上传、如何读回、恢复与报告工具问题 | H-06、08、23–24 | [目标 F](DevOps设计目标.md#goal-f) · [实现 F](DevOps软件实现设计.md#impl-f) · [F1–F5](DevOps评价标准.md#criteria-f) | [§8.2–8.3 渠道与反馈](#8-第四幕-演化归档结算与反馈) |
| 一次受管或独立工作怎样计时、归属、查询 | H-30、62 | [目标 I](DevOps设计目标.md#goal-i) · [实现 I](DevOps软件实现设计.md#impl-i) · [I1–I8](DevOps评价标准.md#criteria-i) | [§8.3 交付记录](#8-第四幕-演化归档结算与反馈) |
| 首个决策、续办与错误纠正 | H-01、07、32–36 | [目标 G](DevOps设计目标.md#goal-g) · [实现 G](DevOps软件实现设计.md#impl-g) · [G1–G3](DevOps评价标准.md#criteria-g) | [§1–3 角色、动作和回流](#2-角色与权限) |
| 如何区分证据、历史比较、消费成本和限制 | H-16、58–62、65–68 | [目标 G](DevOps设计目标.md#goal-g) · [实现 G](DevOps软件实现设计.md#impl-g) · [G4–G5](DevOps评价标准.md#criteria-g) | [§0 基线与 §9 证据边界](#0-基线与口径) |

<a id="9-双向反查索引"></a>

## 9. 全局双向反查索引

### 9.1 各入口的执行者、接收者与证据

从任一已安装功能反查谁触发它、谁消费它的产出、在基线 `6c4ae5068 + demo + Maison 3.1.0` 下实际走到七级生效阶梯的哪一级：

| 能力单元 / 导出符号 | 所在文件（`6c4ae5068`） | 规定触发者 | 规定消费者 | 当前实装与实跑证据 |
|---|---|---|---|---|
| `story-update-entry`（#1） | `hooks/shared/story-update-entry.md` | 宿主首屏摘要 | 主会话 | 事件 13–14 已读 Story Skill，未实际进行首次补料问答。不能判为未打开文件 |
| `project-knowledge-entry`（#2） | `reference/knowledge/protocol.md` | 项目索引及适用角色 | 设计、施工和核验者 | 初始独立预期隔离默认工程知识。设计及对照阶段有读取证据，单项知识在施工与最终稿的作用须分别追踪 |
| `usage-entry`（#3） | `hooks/shared/usage-entry.md` | 交付前核实际身份 | 主会话 | 两次直接结算均未记入，见 §8.3.1 |
| `blueprint-fetch-source`（绑定 #4） | `base/hooks/blueprint/fetch-source.mjs` | Maison `design-source-acquisition.ts`（仅当传了 `--design-intent` / `locator`） | 蓝图发现、预期对照、Story 写作与审读 | **`[静态核读 + RC.8 实跑]` 条件触发断口（G-1）**：不传 `--design-intent` 时 **0 次触发**。`[公开命令复现]` 本地单无 `inbox/` 报 `invalid_locator` 或 `source_empty`（G-4/G-5） |
| `blueprint-knowledge`（绑定 #5） | `base/hooks/blueprint/author.md` | Maison `before_discovery@1` | `initial-design-author` / `design-repair-author` | **`[RC.8 本次实跑]` 达 L6**：内联送达设计作者（`expectations` 被正确隔离），产出 `component-blueprint.yaml` |
| `story-policy`（绑定 #6） | `base/hooks/blueprint/story-policy.mjs` + `decideStory` | Maison `story.publication_requirement@1` | 宿主出版调度器、`publication.json` | **`[实装可达]` `demo` 已启用（包默认 `false`）**：`[静态核读]` 非 AR `medium/complex` + `intent:'none'` 仍返 `required=true` 触发宿主冲突阻断（§7.1。与 B7 一致） |
| `story-write-knowledge`（绑定 #7） | `base/skills/story/phases/story-write.md` | Maison `after_design_completion@1` | `design-publication-author` | **`[实装可达]` / `[RC.8 实跑未抵达（未证）]`**：RC.8 保留在阶段 13 `RUNNING`，主会话绕过本角色直写 `AR/story.md` |
| `story-local-tool`（#8） | `story-tool.mjs` | 有权作者按需调用 | 写作作者使用临时阅读件、预检或图形结果 | 实装有对应路径，本次正式作者未到达。预检结果不能代替正式接收 |
| `story-validation`（绑定 #9） | `base/hooks/blueprint/story-validate.mjs` | Maison `story.validate@1`（作者交稿后自动调用） | 宿主出版门禁（失败退回作者，通过进独审） | **`[实装可达]` `demo` 已启用（包默认 `false`）/ `[RC.8 实跑未抵达]`**：`[静态核读 + 受控复现]` 整章 H3 全无号（`unnumbered_style`）、未传入引用（`unverified_not_in_input`）静默放行 |
| `story-review`（绑定 #10） | `base/skills/story/phases/story-review.md` | Maison `story.review@1` | `design-publication-verifier`（会话硬隔离） | **`[实装可达]` / `[RC.8 实跑未抵达（未证）]`**：`[静态核读]` 支持 `source / display / waiting` 视觉分层与 `needs_owner` 跨阶段回退工程复核 |
| `story-archive-action`（绑定 #11） | `base/hooks/blueprint/archive-story.mjs` | Maison `after_design_completion@1`（当 `mode === 'archive'`） | `publish.mjs:managedArchive` → `adapters/scripts/story.js` | **demo 显式停用（`false`）**：在 `demo` 中不会被宿主调度。`--purpose archive` 检查报缺绑定 |
| 编码、UT、testing（#12–14） | 三份工程 `author.md` | 同一施工任务和独核知识入口 | `work-unit-author` 与 `work-unit-verifier` | 任务提供方式不同。i5 有代码改动，i6–i9 有独核报告，尚无本轮正式接受事件 |
| `/story init`、`import`、`status` | 取件、导入与盘点 | 主会话执行命令 | 受理、更新与查阅者 | 起始引用和真实选择不同，直接件可能未入选。普通状态与更新盘点提供的采用信息范围不同 |
| `/story view` 图切换器 | `story-cli.mjs` → `figures.mjs`（`readingWork` / `switchView`） | 主会话独立维护既有稿时执行 CLI | `AR/story.md`（或更新候选 `candidates/story.md`）与 `AR/story-src/figures/*.mmd` | **实装可达（仅独立维护入口）**：受管首次写作禁调。`status` 与 `switchView` 对 `extraFigureIds` 支持不对称 |
| `/story update` 增量更新 | `story-cli.mjs` → `update.mjs` + `update-comparison.mjs` | 主会话执行 CLI | `updates/<id>/record.json`、`candidates/story.md`、`AR/story.md`、`doc/usage.json` | **实装可达**。开轮与本轮确认没有同等前提，准备阶段盘点范围不同。保留决定失效的对照见 §8.1.2 |
| `/story archive`、`restore` | `story-cli.mjs` → `publish.mjs` → 目标仓渠道 | 用户明确授权，主会话执行 | 系统正文、实际附件、覆盖前备份与读回 | 恢复依据来自归档操作。没有真实平台交回，不能判定生产环境已经完成 |
| `/story adapt` | `story-adaptation/SKILL.md` → `adapt-scan.mjs` + `entries.mjs` + `adapter-contract.mjs` | 用户输入 `/story adapt` 或安装后选“现在适配” | `<ext>/devops/knowledge/manifest.yaml`、`.adapt/knowledge-review.md` | **实装可达**：`demo` 已标 `adapted_for: "2.0.10-rc.8"`。但 `adapt-scan.mjs:875` 在 `unverified` 下误打“对接已核”，且置空适配器脚本后既有游标不会自动回退 |
| `/story stats` | `story-stats/SKILL.md` → `stats.py` + `templates/report.md` | 用户输入 `/story stats` | 系统临时目录 `story-stats-*/{facts.json,report.md}` | 实装可达。解释结果需同时看 `completed`、`timed` 和 `spent_total` |
| `/story feedback` | `story-cli.mjs:resolveFeedbackHandoff` → 可选 `adapters/skills/feedback/SKILL.md` | 用户输入 `/story feedback` | 外网报 `unconfigured`。`demo` 写隔离临时目录 `story-feedback-mock/` | **实装可达**：`demo` 反馈 Skill 硬编码 `doc/extensions/...` 路径 |
| 本地解析与脚本工具 | 模块内部或由作者发起 | 见下表 | 依具体读者 | “没有跨文件导入”不能证明没有实际使用 |

#### 为什么仅看调用图会误判

| 从哪里反查 | 实际接收关系 | 判断边界 |
|---|---|---|
| `knowledge-task.mjs:listKnowledge` | 命令入口第 45 行调用。设计和工程方法也允许在相应条件下直接查原件 | 文本指令能触发工具，不能因为没有其他脚本导入就判为废弃 |
| `story-check.mjs:checkFile` | `story-cli.mjs:11,540` 导入并调用 | 普通本地检查与正式出版校验权限不同 |
| `publish.mjs:readPublishHistory` | 归档模块在查询、恢复和旧操作检查中多次读取 | 同文件调用同样是实际使用 |
| `extractWorkUnitAcceptedActivities`、`readEnvironmentVersions` | 分别由 `framework-access.mjs:1223,1278`、`usage.mjs:633` 使用 | 有程序调用不证明本次成功结算 |
| `resolveBusinessRoot`、`describeEdition`、`parseChapter`、`formalFigures`、`imagesIn` | 在 RC.8 发布包中按完整符号只查到定义，部分另有测试调用 | 仍有其他路径处理授权根、章节、图资产和版本。这里只证实指定导出缺少可见调用方 |
| `resolveApplicableAcceptance` 的 `scopeItems` | 末稿检查传入，函数体未直接读取该参数。判定另有来源与蓝图分支 | 未使用一个参数不能证明所有验收对象丢失 |

### 9.2 哪些结果还没有证实

[本轮问题清单](diagnosis/2026-12-22-DevOps需求开发全流程问题清单.md)区分用户实得、程序对照、未触发、设计与实现差异以及核查中撤销的误判。实跑没有覆盖的分支不能按其他分支通过计。旧报告里的结论只限当时的候选、权限与用户输入。
