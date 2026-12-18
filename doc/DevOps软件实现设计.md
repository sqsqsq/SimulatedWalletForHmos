# DevOps 软件实现设计

**从调用者判断一条规则有没有用。** 以“开发一张有上游材料的需求单，随后按评审意见更新并归档”为例。第一次调用由 Maison 受理，DevOps 有三种工作方式。Skill 处理用户直接要求的操作，脚本取回或写入实物，提示词在模型负责某项决定时提供方法和本案依据。三者共用同一批原件和已确认的决定。本文规定它们如何协作。

## 一份设计，三个查阅入口

本页维护全局调用顺序、接口和责任。下面三份附录按问题分工，软件分层见下图。先读本页确定责任，再按需要查其中一份。文件变化改对应附录。谁在何时调用谁发生变化，同步改本页。

| 需要回答的问题 | 查阅位置 | 与本页怎样接上 |
|---|---|---|
| 一件材料、正文、图或回执是谁写的，谁还在读 | [01 业务文件和脚本接口](project/maintenance/软件实现设计/01-业务流程与交付文件.md) | 从入口命令沿导出函数追到写入位置和最后读取者。它还记录旧版副作用，供决定哪些实现可留 |
| 一个文件放进插件后，究竟能否被选中和执行 | [02 装配与知识文件](project/maintenance/软件实现设计/02-插件装配与知识文件.md) | 查清单、桥、绑定、装配器、知识和规则。登记不证明调用 |
| 已经选中并交给模型，为什么仍会漏做 | [03 决策输入与修正](project/maintenance/软件实现设计/03-模型任务装配与审查纠错.md) | 查实际任务原句、预期选择、对照输入、失效时改哪一处。产品规则只在真正装入的文件实现 |

[架构全景](DevOps能力与架构全景.md)规定职责归属，[设计目标](DevOps设计目标.md)规定使用者应拿到的结果，[评价标准](DevOps评价标准.md)独立评价。维护文档均不作为终端模型的运行输入。下文把当前可核的实现、计划替换的位置和未接通的接口分开。读到“拟”时不能假定文件或接口已经存在。

## 运行结构

**设计取舍。** 让模型能在第一次相关决定前取得可靠依据，工作中能发现和修正偏差，遇到不同条件能独立选用正确做法。先复用现有任务与工具，用一份完整、无重复的任务作对照。按需读材料或拆分派发要看是否实际减少误判与返工。详见[长任务如何取舍](project/maintenance/软件实现设计/03-模型任务装配与审查纠错.md#先定位长任务为什么漏做)。

### 一次请求穿过哪些层

实线表示调用或取材，虚线表示交回和纠正。图里用实际文件标出各层落点。Maison 持原请求，目标仓持知识和外部对接。业务脚本不派工程任务，提示词不取得额外写权。

```mermaid
flowchart TB
    M["goal-phase-runtime.ts"]
    subgraph P["DevOps 插件"]
      direction TB
      R["manifest.yaml / SKILL.md"]
      S["materials / update / publish"]
      T["author.md / story-write.md"]
      V["story-check / review"]
      R -->|命令与授权| S
      R -->|知识绑定| T
      S -->|同版事实和位置| T
      S -->|工具实得| V
    end
    C["模型 · 作者或核验者"]
    D["目标仓与业务系统"]
    M -->|选中入口| R
    T -->|绑定正文或按需取材| C
    S <-->|按权限读写| D
    C <-->|查据或写本次成果| D
    C -.->|交稿、举证或提出异议| M
    D -.->|当前实物| V
    V -.->|给原生协调者或当前调用者| M
    M -.->|原件和待解决的问题| C
    classDef host fill:#e8effc,stroke:#4166a9,color:#173562
    classDef role fill:#e2f5ed,stroke:#207263,color:#163e38
    class M host
    class C,D role
```

### 从请求到交回的文件调用表

下表按发生时机排列。`base/` 指 [插件开发源](../extensions/devops/base/)，目标仓真正执行的是安装目录中被选中的副本。各条入口的位置见[清单](../extensions/devops/manifest.yaml)与[原生协议](../demo/framework/docs/evolution/extension-protocol-v1.md#L189)。箭头左侧是本次调用者，右侧是结果的实际接收者。裸文件名均在下方所链目录中。

| 时点与目标 | 调用者 → 文件及接口 | 输入、内部处理与输出 | 接收者和替换决定 |
|---|---|---|---|
| ① 安装后第一次选路 | Maison → [插件清单](../extensions/devops/manifest.yaml) → 客户端桥 → [SKILL.md](../extensions/devops/base/skills/story/SKILL.md) | `provides.skills.story` 定位正文，`prepare-skill` 核对启用状态，本次显式参数交模型。拟用 `project.entry@1` 的摘要让模型在加载前知道怎样处理已有单变化 | 主模型区分开发、取件、更新、归档。移除 `SKILL.md` 的 S1–S6 串行总控。普通开发直接走原请求，旧 `next-driver.mjs` 不再拥有整单 |
| ② 用户只取材料 | `/story init` → [story-cli.mjs](../extensions/devops/base/skills/story/scripts/core/story-cli.mjs) → 目标仓 [story.js](../demo/doc/extensions/devops/adapters/scripts/story.js) 和 [fetch.js](../demo/doc/extensions/devops/adapters/scripts/fetch.js) 的读取部分（拟改） | 单号、批准的批次目录 → 取详情、关联来源、正文及附件，回本批实际路径、版本、缺件。将读取与旧 `fetchUpstream` 写共享索引的部分拆开 | 用户取得原件即结束。不要调用 `driveNext`，不要覆盖已采用来源或启动施工 |
| ③ 正式开发需要外部原件 | [design-source-acquisition.ts](../demo/framework/harness/scripts/utils/design-source-acquisition.ts#L192) → `component-design.before_source_binding@1` → 拟新增 `base/hooks/blueprint/fetch-source.mjs` → ② 的同一读取能力 | 宿主提供 `locator/request_ref/blueprint_id/component_id/material_dir` 及项目和插件身份。按指定批次交 `materialization`、`material_sources`，有据才交 `remote_baseline`，缺项分列。凭据在目标进程 | Maison 验收原件并绑定本次请求。本地材料直接沿请求进入。旧 [materials.mjs](../extensions/devops/base/skills/story/scripts/core/materials.mjs) 仅保导入、转换、图片及采用能力，不维护第二份原生请求 |
| ④ 选方案、写蓝图之前 | [首次设计任务](../demo/framework/harness/scripts/utils/initial-design-delivery.ts#L921) → `component-design.before_discovery@1` → [blueprint/author.md](../extensions/devops/base/hooks/blueprint/author.md) → [目标仓知识清单](../demo/doc/extensions/devops/knowledge/manifest.yaml) | 已采用原件、真问题、工程用法与适用条目 → 设计作者查事实和例外，写到实际场景、责任节点、契约、验收。删除按旧义务解析器先造“已选知识”才准读原件的启动指令 | Maison 接收正式设计并质询，生成 `component-blueprint.review.md`。旧 [gates.mjs](../extensions/devops/base/skills/story/scripts/core/gates.mjs) 的 `prepareQuestioning/receiveQuestioning/admitAndPublishBlueprint` 随原生接替退出 |
| ⑤ 原需求号和规模确定，尚未决定跳过写作 | Maison 需调用 DevOps 的成文判断（待接通） | 原单标识、真实规模、用户对稿件的意思 → DevOps 只答是否需要本地稿及依据。按原需求判断一次。微型不强造蓝图 | 返回给 Maison 选择复用、派作者或免写。现有 `after_design_completion` 已晚，不能把判断放进只有作者才读到的 `story-write.md`。不预造绑定名 |
| ⑥ 本单应写，正式依据可用 | [design-publication.ts](../demo/framework/harness/scripts/utils/design-publication.ts#L324) → 拟接 `component-design.after_design_completion@1` 的 knowledge → [story-write.md](../extensions/devops/base/skills/story/phases/story-write.md) → [story-chapters.json](../extensions/devops/base/skills/story/contracts/story-chapters.json) | 宿主传目标路径、写权、原件与适用设计。写作页说明如何组织整稿，章合同只保每章问题与表达选择。作者输出 `AR/story.md`，必要流程图可直接写 Mermaid | 受限作者交给协调器。移除旧页中自建现场、发起审查、登记和调用渠道的要求。原生输入还不覆盖微型，实际清单尚缺成对绑定 |
| ⑦ 本地签收与外写之前 | 拟由 Maison 交当前稿给独立角色。DevOps 复用 [story-check.mjs](../extensions/devops/base/skills/story/scripts/core/story-check.mjs) 的 `storyCheck`、[figures.mjs](../extensions/devops/base/skills/story/scripts/core/figures.mjs) 的 `formalFigures`、[读者任务](../extensions/devops/base/hooks/shared/reader-review-task.mjs) 与[读者规则](../extensions/devops/base/rules/story-reader-rules.yaml) | 先将结构检查对旧状态文件的读取剥离，按实际输入核章、链接、图和引用，回一次问题清单。读者用同版稿、图和原件独立判断，正式报告交宿主。图源若需另写，须由已有获权动作完成 | 调度、接收及退修待接通。DevOps 只组装任务内容。本版只由 Maison 签收。独审否决移交原调用，表达退原作者，依据退设计者，不经 update 重派。旧 [review.mjs](../extensions/devops/base/skills/story/scripts/core/review.mjs) 的同版否决、未收先查与复用语义和反例保留。旧运行按原版处理，新入口未接通先标缺口，不双审双签 |
| ⑧ 有效工程决定进入施工 | Maison 按正式设计或 CU 计算本轮工作 → [goal-phase-runtime.ts](../demo/framework/harness/scripts/goal-phase-runtime.ts#L4072) → [coding](../extensions/devops/base/hooks/coding/author.md)、[review](../extensions/devops/base/hooks/review/author.md)、[ut](../extensions/devops/base/hooks/ut/author.md)、[testing](../extensions/devops/base/hooks/testing/author.md) 作者页 | 受权范围、设计位置、原始依据及实际方法 → 同一工程作者取得所需差异，交代码和自验。页的适用性以最终选择为准，不能按四份文件推导四次派发 | [原生工作单元执行器](../demo/framework/harness/scripts/utils/work-unit-construction.ts#L1247) 交独核者选证，执行工具后把偏差退给原工程作者。退出旧 `spec/plan` 绑定，工程不从 Story 新增义务 |
| ⑨ 用户提出修订、上游更新或业务评审意见到达 | 直接改表述由当前作者继续。需同步多个成果时，主模型 → [update.md](../extensions/devops/base/skills/story/phases/update.md) 与 [update.mjs](../extensions/devops/base/skills/story/scripts/core/update.mjs) | 成稿独审和工程核验的否决沿 ⑦⑧ 的原调用返修，不另起更新。新来源或多稿才取 `updateInputs/updatePrepare` 的差异。`updateFeedback` 所需有效业务意见回原设计。`updateClose` 查实际修订，`updateRestore` 仅撤本轮本地变化 | 交作者局部修订或回设计责任方。沿 ⑥⑦ 或 ⑧ 复核受影响项。保留原件和未变成果，更新不自动上传 |
| ⑩ 获准归档 | Maison 核权 → 拟接 `after_design_completion` 的 action `base/hooks/blueprint/archive-story.mjs` → 目标仓 [archive.js](../demo/doc/extensions/devops/adapters/scripts/archive.js) | 接收 `document.path/sha256`、`locator`、`baseline`、`design`、`receipt_path`、`recover_only` 等。改造旧 `archiveOne` 的输入，按本单执行或查询，再从需求系统读回并关联原操作 | 回 `status` 及 `receipt` 路径，协调器核 `readback`。现有 `publish.json` 不能冒充新回执。既有附件责任逐件核实，不能扩写作者窗口 |
| ⑪ 每次实际交回 | 原接收者 → [usage.mjs](../extensions/devops/base/skills/story/scripts/core/usage.mjs) 的 `recordUsage`（拟替换旧阶段取数） | 用本轮权威起止、结果、复用及现有账本更新需求归属，不从最后修改时间猜开始 | 具备账本写权时结算。`story-stats` 只读账与 Git。入账失败不重派业务 |

上表描述调用关系，⑤ 只依赖原单与规模，⑥ 与 ⑧ 分别由原生调度决定时机。序号供定位，不能让模型照表逐步执行。② 和 ③ 不得为同一取材目的重复请求。归档脚本从既有本地稿起步，无须再走一遍成文。


### 哪一方发出下一条消息

以一条同时需要成稿和施工的需求为例。下图展示目标交接。正式设计可按实际档位简化，写作和施工的先后由原生请求决定。两边都读正式依据，工程不从 Story 派生任务。

```mermaid
sequenceDiagram
    participant M as Maison
    participant D as DevOps
    participant A as 当前作者
    participant R as 独立核验者
    M->>D: 原需求、来源和当前职责
    D-->>M: 原件、适用知识和可取回的位置
    M->>A: 设计任务、原义、约束与交付条件
    A->>D: 遇到适用条件，取具体原件和例外
    D-->>A: 本次可用事实或缺件
    A-->>M: 正式决定、责任对象与验法
    Note over M,D: 现状无意图可跳过，有意图缺绑定会等待
    M->>D: 待接通，跳过前交原需求编号与规模
    D-->>M: 应写及写作依据，或免写理由
    opt 本单应写
      M->>A: 同版依据和正文写权
      A-->>M: 业务稿
      Note over M,R: 现状只核写界与版本即可本地交付或回传
      M->>R: 待接通，两处出口前交整稿、图和核源条件
      R-->>M: 业务判断、实质问题与未查项
      alt 依据有误
        M-->>A: 原设计者处理后更新受影响成果
      else 表达有误
        M-->>A: 作者修稿，按新稿再核
      else 通过
        M-->>D: 待接通，按同版结论和许可办理交付
      end
    end
    opt 已有有效工程依据且原生允许继续
      M->>A: 按正式决定分配工程工作
      A-->>M: 候选与自验
      M->>R: 同一候选和验收依据
      R-->>M: 提出要查的行为与所需证据
      M->>R: 执行工具，交回原始结果和未查范围
      R-->>M: 对同一候选独立裁定
      M-->>A: 交回结果或带证据纠偏
    end
```

图中的“当前作者”随职责切换。按目标设计，收到否决后要修正并复验，未解决的实质问题会阻止对应交付。目前 Story 两个出口都缺这一步。只取件直接返回原件，已有合格稿单独归档直接核版本与授权。正常路径上，消费者可以自主选择等价实现、阅读顺序和证据形式。能否开下一项工作由真实依赖决定。

### 数据由谁持有

| 对象 | 唯一有权的生产者及可用结果 | 消费时必须区别 |
|---|---|---|
| 请求、原始材料、用户决定 | 用户给真实目标和许可。平台给原始单据。插件取回原件并保留来源，原生请求绑定本次实际使用的依据 | 需求标识与蓝图、CU、调用标识不同。已取得与已采用不同，能访问外部单不等于获准写入 |
| 正式设计、工程义务 | 设计者依原件确定结果、范围、权限与验收。按真实工作深度持有原请求、短设计、完整设计或 CU 的正式内容 | 档位不由插件重算。正式要求与支撑附件分开。独立工作的实际终点不从相关工作反推 |
| Story、独立意见、图源 | 作者只写获准的目标。独立读者保留自己的判断与依据，图形处理者保同版来源 | 作者交回、内容合格、同版接收、正式外发分别核。一个阶段的成功不能代签另一阶段 |
| 外部对象与使用记录 | 目标适配器交平台原始读回结果。原生协调者持操作及当前结论。记录器只记有据的实际活动 | 本地状态不是远端收件证据。重复查询、重试、真正重做和历史复用分别认定 |

## 模块合同

每个字母是同组目标、职责和判据的定位符。不同职责可以共用一个文件，不能各自再判断一遍同一事实。实际导出、参数和读写路径见两份文件分册。

<a id="impl-h"></a>
### H　安装与知识适配

[目标 H](DevOps设计目标.md#goal-h) · [判据 H](DevOps评价标准.md#criteria-h) · [插件装配文件](project/maintenance/软件实现设计/02-插件装配与知识文件.md)

`manifest.yaml` 声明可用资源。客户端按目标工程实际安装选择准备技能，先读已装入口，再按本次动作取说明或执行脚本。`story-adaptation` 查已有知识、对接和用户修改。适配者只依真实工程补事实，`adapt-scan.mjs` 回读后才更新游标。`entries.mjs` 核入口与桥，不生成第二套宿主文件。

同版换内容、真正升版、只复制新目录的结果不同。先查安装选择与缺项，再核资源字节和实际调用。新增入口不能偷偷启用外写，既有禁用选择要保留。升级冲突保两方文件。若清单拒装，先在清单处处理，不能归因为模型没听懂。

<a id="impl-a"></a>
### A　取材与采用

[目标 A](DevOps设计目标.md#goal-a) · [判据 A](DevOps评价标准.md#criteria-a) · [原件处理](project/maintenance/软件实现设计/01-业务流程与交付文件.md#入口取材与共同设计)

入口把“只取一批资料”和“把资料用于本次开发”分开。共用目标端的详情、父单、正文和附件读取。输入是本次工程、单号、目标目录和已取得的实际权限。凭据留在目标进程。输出列成功取得的原件、版本、来源角色、辅助缺件与原因。读取失败不能报空材料。

- 只取件写本批原件与取件说明，不碰原生请求、在途稿或工程状态。正式取材由当前请求调用，按指定 `material_dir` 落盘，交 `materialization` 和 `material_sources`。原生核本批实际路径与摘要，取得可证远端基线时才交 `remote_baseline`。
- 本地导入按完整相对路径和来源版本认件。`materials.mjs` 管原件、转换、图片及采用关系。模型读文本、图和会议原义，判断适用范围。脚本按有效采用关系送达原件，不能从扩展名、目录或最新时间推导权威。独立质询和全文核验仍能沿疑点查到同批未采用原件。
- 旧 `next` 会初始化现场，旧 `fetchUpstream` 会回看既有发布记录并写工作流文件。接替纯取件时，只复用下层读取和脱敏能力，不能直接转调这两条完整路径。

<a id="impl-c"></a>
### C　裁决与反馈

[目标 C](DevOps设计目标.md#goal-c) · [判据 C](DevOps评价标准.md#criteria-c)

把原话定位到本次对象和有效范围，先合并同题证据，再由有权人决定。保存实际问题、选项、原话和适用对象。输入变化后只重开已失效的问题。相同字面答复可能属于新问题，先核当前待答。旧 `gates.mjs` 的登记只说明旧现场如何工作，新正式设计决定应沿原生请求及同版反馈由设计者接收。

接到反馈，先区分事实纠错、业务取舍和文字意见。前两类回原件或有权决定，后者交稿件作者。下一位收到原决定、改变的范围与保持项。未被正式采纳的意见留原文，不能作为新增工作下派。

<a id="impl-b"></a>
### B　成文与独立读稿

[目标 B](DevOps设计目标.md#goal-b) · [判据 B](DevOps评价标准.md#criteria-b) · [成文、图与读者文件](project/maintenance/软件实现设计/01-业务流程与交付文件.md#业务成文图与独立读者)

1. **先判断是否应写。** Maison 给本次原需求标识、真实工作档位与已明确的用户意图。DevOps 解释企业单号与适用规则。应写才派受限作者或复用同版成果。免写不建空稿。只是取件不进入该判断。这个判断不能藏在只有已派作者才读得到的写作页里。
2. **再组装正式输入。** 受限作者先读写作知识和真实材料。微型保留真实档位，Maison 按原生流程选择成文时机。正式交付前须取得已确认的要求、改动对象和预期。短设计核绑定验收。完整设计读准入内容及同版评审稿。后一种输入不能猜给前一种。具体可写路径由绑定的 `document` 解析，通常为 `AR/story.md`。
3. **读者核查。** 同一独立任务检查每章的阅读用途和全篇关系，再从真实输入反查整稿都没写出的承诺。一次交回已知问题和未查范围。先收否决，表达退作者，依据错误回 C。改稿按新对象认定，不能沿旧通过放行。详见[怎样防止漏一处改一处](project/maintenance/软件实现设计/03-模型任务装配与审查纠错.md#成稿怎么审)。
4. **图与改稿。** 正式图用可编辑的 Mermaid。需要增强时保留同图源、SVG 与依赖。看不到画面只签已查的源码。用户直接给作者的改稿意见按 E 办理。

**谁能在需求目录写文件。** Maison 自己、DevOps 的不同动作和受派的专用作者各有授权。[正文位置](../demo/framework/harness/scripts/utils/design-publication.ts#L210)由需求目录及绑定指定，排除蓝图、报告、原件等范围。[本次写界](../demo/framework/harness/scripts/utils/design-publication.ts#L261)对单一路径用 `match: exact`，[签发与交回](../demo/framework/harness/scripts/utils/design-publication.ts#L404)限制作者只交正文，比较前后快照，对捕获的其他文件变化返回等待。它能拒收越界的结果，不能据此声称操作系统阻止了写入或会自动撤销。该约束也不能推及所有插件动作。

**具体怎么算。** [快照比较](../demo/framework/harness/scripts/utils/phase-write-boundary.ts#L82)以实际绑定快照为先，否则取调用前快照，比较交回时可观察到的路径、类型和内容摘要。它看净变化，不统计需求目录历史累计文件数。新增一份可见的 `AR/story-src/figures/a.mmd` 与只改正文是两个不同结果。已有旁件只读且未变不会因此违规。构建缓存、运行输出等有明确排除项，空目录、仅改时间或窗口内改后还原也不能从净差异识别。快照不提供逐次写操作的作者归因。

旧主会话可走 [Story 命令](../extensions/devops/base/skills/story/SKILL.md)和独立图形操作。[现有清单](../demo/doc/extensions/devops/manifest.yaml)尚未成对接入新版写作知识和回传动作。历史多文件写入先核角色、绑定和具体调用。只有在同一个 `design-publication-author` 窗口内写了旁件仍被正式接收，才足以质疑这项检查。若只需要内嵌 Mermaid，正文就能交付。确需独立图源或增强图时，先查同单有权的关联动作和同版核验位置。

**待接通。** 默认跳过前的成文判断、无蓝图的成文依据和交付前独审需要 Maison 协作。审查内容、顺序和反馈写法归 DevOps。

<a id="impl-d"></a>
### D　知识选用与工程交接

[目标 D](DevOps设计目标.md#goal-d) · [判据 D](DevOps评价标准.md#criteria-d) · [知识和装配文件](project/maintenance/软件实现设计/02-插件装配与知识文件.md)

### 规格和实施方案怎样进到 CU

先核 [Maison 迁移合同](../demo/framework/MIGRATION.md#L5)。当前包取消了通用 Spec、Plan 阶段和阶段产出目录。**单元文件给出本单元的任务、归属和验法，部件蓝图给出它依赖的设计，实际授权与项目代码限定具体实现。** 只读任何一个文件，都会丢掉一部分依据。

| 决定及原有用途 | 正式承载位置 | 谁生产、怎样进入下一步 |
|---|---|---|
| 原委托与实质预期 | 用户原话、附件、裁决。需求身份与本单元身份分开 | [独立预期提取](../demo/framework/harness/scripts/utils/independent-request-observations.ts#L528)先从来源判断初态、动作、结果，随后对照设计分配实际责任。它提供发现整份设计漏项的独立来源 |
| 原 Spec 里的行为、范围、验收 | `<features_dir>/<blueprint_id>/blueprint/component-blueprint.yaml` 的场景、规则、验收、边界和用例。单元内看 `purpose/preconditions/requires/provides/target_predicates` | 设计作者先在共同设计里确定，再把可独立验收的一部分指给对应 CU。用户点名要规格时另按[规格内容标准](DevOps评价标准.md#spec评工程师和验收者是否理解同一项承诺)交可读稿 |
| 原 Plan 里需要事先确定的协作、方法与数据 | 同一蓝图中的职责节点、关系、契约、运行流程、写入及恢复决定。CU 用 `component_blueprint_ref` 和 `design_refs` 指到本版对象，`touches` 标影响面 | 确实改变外部行为、跨单元协作或验证的设计先定。蓝图能推导的映射不抄一遍。[construction_mapping](../demo/framework/harness/scripts/utils/blueprint-skill-projection.ts#L84)只补不能还原的本地映射，不能拿它塞整篇计划 |
| 单元衔接与验证 | `preserved_invariants`、`safe_intermediate_state`、`verification_refs`、`blockers` 和实际提供、依赖关系 | 证明只完成此单元时能安全保留什么、交给谁和怎么验。不能按文件夹数量拆分。共同效果由原请求做组合验收 |
| 具体内部实现和点名方案 | 当前工程代码、实际签发范围和真实候选。调用者、签名、文件、读写与测试要能在实物上找到 | 工程作者可选内部等价实现。若选法改变合同，退设计确认。若委托明确要一份 Plan，就在获准位置交[可实施方案](DevOps评价标准.md#plan评接手者能否据此实施验证和返修)，不能声称平台会自动补文档 |

**落盘次序。** [设计作者](../demo/framework/harness/scripts/utils/initial-design-delivery.ts#L952)只在有多个可独立交付结果时提出 `blueprint/change-unit-candidates.json`。[受管接收](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3002)或[直接设计入口](../demo/framework/skills/project/component-design/SKILL.md#L97)校验候选，通过后才有 `<features_dir>/<blueprint_id>/<change_unit_id>/change-unit.yaml`。字段见[正式合同](../demo/framework/harness/schemas/change-unit.schema.json#L7)。Maison 从正式蓝图与单元生成 `blueprint/component-blueprint.review.md`，第七章解释怎么拆，第八章说明怎样验。投影不持有另一份决定。单一结果沿原请求，微型沿其实际范围，不虚构 CU。

**施工读取。** [实际签发](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3893)把用户原件位置、蓝图和八章稿路径及本单元正文交给作者。[currentProjection](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3958)从当前蓝图和单元引用现算适用的验收、契约与用例。单一结果走 `selectBlueprintRequestContent`，有单元走 `selectBlueprintSkillContent`。工程扩展取得其中适用的 [contracts](../demo/framework/harness/scripts/goal-phase-runtime.ts#L4072)，不能推定整份投影自动内联给每位角色。旧作者页中“先找 spec/plan/契约 YAML”的指令随旧阶段退出。实际写权以当前任务为准。组合结果沿[原生完成判断](../demo/framework/harness/scripts/utils/work-unit-completion.ts#L1791)核实。

**用随包样例试走。** [账目设计第七章](../demo/framework/docs/operations/samples/blueprint-review-projection.valid.md#L272)把刷新与报表分开。刷新方先持久化、后发布快照，失败保持旧快照。只有这个单元也能恢复账页。报表方按月读取，失败不改账目。若只说“实现刷新”，就漏了先后顺序和失败时的不变项。工程作者必须能从设计引用找到这一顺序，核验者可模拟持久化失败检查可见快照。这是随包样例，不能当作当前插件的多 CU 实跑成绩。

目标工程登记知识文件和启用状态。插件按每份原件的 `kind`、`form` 和 `applies_when` 给出适用理由与路径。设计者判命中和例外，正式决定落到责任对象。工程作者沿真实对象读取来自正式设计或请求的契约与验收，核验者独立检查。仅展示知识名称不能给下游增加要求。

| 输入类型 | 在设计中改变什么 | 查到哪里才算被用到 |
|---|---|---|
| 项目事实 | 校正已有能力、调用方式与限制 | 实际函数能处理的参数、返回与边界。例如短账号经展示脱敏函数仍可能原样返回 |
| 规约 | 明确触发条件、强制力、例外和验证 | 查看协议请求与每个观察性出口实际收到的值。不能把原始身份发进日志，也不能擅改获准的业务身份 |
| 模式 | 决定采用、调整或拒绝。给责任方、交接和依赖 | 对照真正的调用顺序、等待与取消。简单场景不用为了角色齐全引入空实现 |
| 指标及专项事实 | 区分业务目标、统计口径、原有或新增点位、各结果何时可知 | 查责任方法、事件 ID、内外码、结果分类、描述、去重及迟到归属。沿真实结果验证调用次数 |

作者与独核者按各自任务取证。指引是否送达，要看真实签发与首次选择。业务行为是否正确，要看最后接收者实际得到什么。

[现行工程方法](../demo/framework/workflows/obligation-driven.workflow.yaml#L6)为 coding、review、ut、testing。旧 spec、plan 已无同名通用阶段，规格、方案及其验收责任随正式设计和点名产物传递。[作者指引](../demo/framework/harness/scripts/goal-phase-runtime.ts#L4115)按当前方法选择并合入工作单元。指引帮助作者在决定前用对知识。核验沿已有审查和测试看这个决定在实物上是否成立。

例如短账号在目标仓的[处理函数](../demo/05-SystemBase/CommFunc/src/main/ets/shared/utils/MaskUtil.ets#L11)里可能原样返回，而[同一个描述](../demo/05-SystemBase/CommFunc/src/main/ets/shared/ha/WalletHAManager.ets#L19)又传向多个观察出口。先让作者根据用途保留业务请求所需身份、保护观察值。在现有 UT 或审查里用同一输入核真实出口，能沿用的证据直接沿用。[工程独核](../demo/framework/harness/scripts/utils/work-unit-construction.ts#L582)已有原始要求、设计和独立预期。只有正式依据不足以判断某个条件时，才定位相关项目原文。无需在每个阶段重读知识库或新增专项审查。维护评审需要追首次读取时点，也不要求产品每轮记录一份阅读证明。

<a id="impl-e"></a>
### E　更新与撤回

[目标 E](DevOps设计目标.md#goal-e) · [判据 E](DevOps评价标准.md#criteria-e)

用户对写作模型说“这里改成处理中，补上谁来通知”时，作者沿当前稿、原决定和适用的写作方法直接修受影响部分。纯表达变更不重新取单、不重走设计、不要求用户额外确认。若意见改变责任或验收，按 C 确认正式决定后更新受影响成果。已有独审按新稿实际变化复核，保留未变范围。

**同一更新能力，两种入口。** 用户可直接发 `/story update <编号>`。用户说“上游方案换了，更新这单”时，主模型按项目入口索引找到同一 Skill。更新沿用现有 [update](../extensions/devops/base/skills/story/phases/update.md) 的来源差异、影响判断和增量修改方法。只改表达时直接取其中有关方法。带新原件、回稿或需要核多个产物时才走相应更新步骤。Skill 不接管 Maison 的请求进度。

1. [清单](../extensions/devops/manifest.yaml#L6)登记 `story` 与文件路径，`update` 是 [Skill 正文](../extensions/devops/base/skills/story/SKILL.md#L20)里的子命令。[桥生成器](../demo/framework/harness/scripts/utils/instance-skill-bridge.ts#L287)只给通用名称和描述。正文里有更新说明，但选技能前看不到。建议由 DevOps 用已有 [project.entry@1 索引](../demo/framework/harness/scripts/utils/knowledge-context.ts#L104)关联更新指引，[随宿主入口生成](../demo/framework/harness/scripts/utils/template-renderer.ts#L200)供模型选路的摘要。拟写「已有需求收到新材料、评审意见或要求同步时，用 /story update 处理受影响内容。只取材料用 /story init」。保留当前桥的准备步骤，不手改生成文件。
2. 自然语言匹配由实际消费模型完成，索引本身不执行命令。分别以自然语言、显式命令和只查进度验证第一动作。当前 demo 尚未声明这条索引，旧阶段绑定还有安装问题，不能从桥存在推定真实宿主已命中。
3. 主动刷新才核远端新批次。新原件交原请求办理采用与修订，旧原件、自己的回传和新要求分开。普通续办可以复用有效输入。只收到一个改词意见，无需构造批次。已收到独立来稿、底稿不一或发现现场另改时，才比较相应原件，避免覆盖无法判定的内容。

撤回核实际 `owned_before`、`owned_after` 与当前文件。先决定保留哪版正文，再核引用图和依赖版本，实际打开、切换、编辑。

<a id="impl-f"></a>
### F　归档脚本与远端回退

[目标 F](DevOps设计目标.md#goal-f) · [判据 F](DevOps评价标准.md#criteria-f)

**归档。** 用户要求把指定本地稿上传到需求系统。模型只需辨认本单、意图与目标，脚本负责版本检查、传输、读回和报告。正常开发不自动上传。用户口头说“送审”且明确指上传时，沿归档办理，不能据此推定另有审批、评审完成或新增审查阶段。

| 入口 | 现行文件及作用 | 与其他操作的分界 |
|---|---|---|
| `/story archive` | [publish.mjs](../extensions/devops/base/skills/story/scripts/core/publish.mjs) 的 `prepareArchive` 核本地版本及获准件，目标仓 [archive.js](../demo/doc/extensions/devops/adapters/scripts/archive.js) 的 `archiveOne` 将正文写到本单 `design.md` 并读回，`finalizeArchive` 核结果 | 只有平台要求或用户点名时才另交已有的同版设计参考。上传设计参考不使 DevOps 取得设计质询权。普通正文归档不上传整个目录 |
| 归档写后断联 | 按原操作核远端实得。已写只补读回，未知不得冒报，已完成件不重写 | 这是对同次写入的查证。重新提交本地新稿需要核新的对象和授权 |
| `/story update` | `updateInputs/updatePrepare/updateFeedback` 接新材料和意见，按 E 处理。`updateRestore` 只处理本轮可撤销的本地变化 | 评审意见是来源变化的一种。更新与本地撤回都不授予远端写权 |
| 旧 `/story restore` | 旧 `prepareRestore` → 目标仓 [restore.js](../demo/doc/extensions/devops/adapters/scripts/restore.js) 的 `restoreOne` → `finalizeRestore`。仅在另有明确回退委托时，用可证备份恢复曾被覆盖的远端正文 | 保留旧能力的实际定义，不能泛化成归档后的必经步骤。正文还原不动已交附件。只要仍有读取者，就保留相应备份 |

原生归档回执当前只证明一个 `document` 的读回，设计稿摘要不能代签附件。对接方需证明多件结果、覆盖保护和原操作查询后才能退出旧保护。

<a id="impl-g"></a>
### G　任务交接与纠错

[目标 G](DevOps设计目标.md#goal-g) · [判据 G](DevOps评价标准.md#criteria-g)

从当前原生请求查实际持有者。查看、制备、执行、接收和最终交付分别判断。已派发先等原调用或查终态。待核的用户原话与已验实物同时返回，不能只凭空的错误列表说全部完成。只有所属责任人能写入业务结果。正式报告绑定实际被审对象，检查者不能改写作者稿，作者也不能替检查者造回执。

发现异常时先核最小事实。一个 binding 已声明却根本没有有效消费者，改装载与调用边界。完整正文已经送达但作者选择错，查判断语句和原例。真实否决已产生却仍被接受，查收件和复用条件。各自只有一个负责位置，不能一律在入口追加提醒。

在一次需求内，把已证实的错误连同成立条件和反例送回下一个相关决定，优先用原请求、现有报告或正式设计承载。同单按最新决定继续，反馈不随插件进入下一单。详见[怎样让纠正留得下来](project/maintenance/软件实现设计/03-模型任务装配与审查纠错.md#纠正怎样留到下一次选择)。

<a id="impl-i"></a>
### I　使用记录与统计

[目标 I](DevOps设计目标.md#goal-i) · [判据 I](DevOps评价标准.md#criteria-i)

`usage.mjs` 按实际工作记录开始、完成和归属，`story-stats` 从随仓记录和 Git 查询事实，再由模型解释投入与限制。活动存在、工作完成、统计已入账是三件事。把真实开始和正式结果关联到同一轮，重放或复用不重复结算。没有可靠起点保留缺口。合并提交和多个需求共用的数字说明重叠，不能相加冒充净投入。

### 先用已有产物和入口取证

| 工作 | 已有起止与结果 | DevOps 的取舍 |
|---|---|---|
| 受管 Goal | [调用事件](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3761)和[当前进度](../demo/framework/harness/scripts/utils/goal-progress.ts#L1082)可按 `run_id`、`invoke_id` 找本轮。正式[结果投影](../demo/framework/harness/scripts/utils/initial-design-delivery.ts#L1381)给 `activity.calls`、`active_ms`、最后调用及交付状态 | 整单优先读已有[活动区间合并结果](../demo/framework/harness/scripts/utils/delivery-origin.ts#L225)，不要再叠加逐调用耗时。签发至收件间隔另列，不冒充模型计算时间。实际通过、等待与复用看本轮实物和正式结论 |
| 普通阶段检查 | [pre_phase 和 post_phase](../demo/framework/specs/lifecycle-hooks-schema.yaml#L17)围绕检查，后者早于报告落盘和是否签发核验的判断 | 可以量检查耗时。作者动笔前的 `feature.before_phase_work` 装配知识、Skill 或 MCP，不能当已执行的计时脚本。两端都不是整项工作的起止 |
| 具名工程工具 | [工作单元工具](../demo/framework/harness/scripts/utils/work-unit-tools.ts#L647)带 `--report-dir`，在 [runner](../demo/framework/harness/harness-runner.ts#L94) 提前进入具名分支。[检查报告](../demo/framework/harness/scripts/utils/request-phase.ts#L416)可核实际产物 | 不走上述普通钩子。优先匹配原调用与报告，只有报告时间就披露缺少起点。多个方法装入同一作者时不按方法重复计轮 |
| 取件、更新、写稿与归档 | 本插件实际动作可以在调用和返回处取证。原生 [local 和回传](../demo/framework/harness/scripts/utils/design-publication.ts#L424) 分别按正文交回与平台读回结果认定 | 能看见一次取件或回传，不能据此推断整个开发时长。受限作者不写账，复用不重记 |

建议由当前有账本写权、实际接收上述结果的一方在正常交回或提交前调用已有记录能力。先验直接办理、受管执行、等待后继续、同版复用和最后一轮。核结果能否公开读取、写权和结算时机是否同时具备。缺起点不猜，记账失败只补账。先沿这些入口验证，暂无依据要求统一新增钩子。

## 提示词生效路径

**每一条提示词都要找到一个实际接收者和一项可能因此改变的选择。** 读维护仓里的文字，只能证明打算说什么。下面沿真实装配次序查发生了什么。

[模型任务装配与审查纠错](project/maintenance/软件实现设计/03-模型任务装配与审查纠错.md)给出每次实际签发、按需读取和回送的文件接口、关键措辞和失效条件。它与前两份文件分册共同组成本文的实现设计。

| 决定发生前 | 哪一份内容起作用 | 要查什么实际结果 |
|---|---|---|
| 主会话选择动作 | 用户原话、宿主入口、安装后的 Skill、当前持有者的真实返回 | 第一个调用是否只做获准的事。查询不能偷偷写，纯取件不能启动开发 |
| 设计者采纳依据 | 本批原件与人答，设计发现前的知识、原生设计任务 | 哪一项事实改变了边界、责任、例外和验收。不能从清单存在推定已读 |
| 受限作者写稿 | 本次实际签发中的目标路径、允许的写集、写作知识、原请求、材料与验收 | 首次落笔是否有据。能否从主路径反查已发生的副作用和恢复责任。写作失败与未调入口分开 |
| 独立读者核稿 | 同版完整业务稿、可用图、各章职责和独立可查的原件。初判不受作者答案提示 | 每章能否被使用，跨章是否冲突，有没有整稿漏掉的要求，正式否决是否阻止错误版本交付 |
| 工程作者与核验者 | 当前工作单元实际合入的各页、原生规则、绑定的原件与检查范围 | 一次签发只保留一份共同职责。长文核末项，指针核实读。作者路径不能代证独核路径 |
| 等待、失败和续办 | 原请求、此次调用身份、原任务、最后有效结论与恢复条件 | 续办从缺口继续，未派才派，已收不重收，发错对象不能改用另一份结果抵消 |

**用差异证明指令是否有用。** 固定角色、输入、权限和模型配置，只改一个条件。比如用户已得到“已受理”但尚不知最终结果，检查作者能否区分反馈与完成。再把条件改为确已终结，检查是否错误要求继续等待。保留原句、实际签发全文、读取时点、首个判断、交回原件和下游动作。若两组都靠维护者追加解释才正确，首次提示仍不够。不能用出现次数、关键词或作者复述证明理解。无真实行为证据时只判结构或语义。

## 方案确认前

设计者与检视者对每项需求沿同一真实例子完成以下核对，把结论写回该需求的现有方案。范围小就只核涉及部分，不另建一套审批表。

1. **目标。** 指到 A–I 的相关用户结果和判据。说明改动让谁在哪一步做得更好，哪些原有行为必须保持。
2. **架构。** 对照[全景](DevOps能力与架构全景.md#全景图)判职责归属。先查实际平台能否完成，说明为什么要在这里改。不要增加第二位事实持有者。
3. **实现。** 按本页与文件分册，从实际安装入口查到第一次错误选择、关键输入、调用、写入、最后读取和恢复。指出实际触发条件、权限及失效条件。缺消费者时给出处置，不把未提供的接口当成已存在。
4. **效果。** 用原故障和相邻合法输入走一遍。说明什么证据能区分旧错和修复，独立检查者如何发现漏项，性能要比较什么。未实测标清范围和验证入口。
5. **调整。** 在原方案中明确哪条设计继续用、哪条须调整、哪项依赖外部能力。列出旧入口、状态、提示和专测何时退出。若目标、归属、真实交接或判据仍矛盾，修正相关设计后才确认受影响部分。实施后按真实调用更新文件分册，不能把本次设想预标为已生效。

例如收到“业务稿漏了结果未知时的处理”。原件里根本没有恢复依据，先回 A、C 补证。正式决定有、作者任务里没有，核 B 的输入装配。作者实读却遗漏，改其判断任务，再核独立读者能否发现。如果读者已否决、成稿仍被交出，修 G 的收件。四种现象表面相似，落点和验法不同。
