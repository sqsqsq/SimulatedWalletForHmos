# DevOps 软件实现设计

**DevOps 交给模型两类能力。** 一类帮它用好项目知识，把原始要求落实到设计、实现和验证。另一类处理需求系统的材料、业务稿、变更、归档与恢复。两类能力共享同一份需求依据。即使本单免写 Story，工程知识仍要起作用。

本页描述目标目录和接口。目录中的文件和函数签名供实现时使用，不能据此认定已安装或可直接调用。当前依据为 [Maison 发布包](../demo/framework/RELEASE-MANIFEST.json#L4)和[公开协议](../demo/framework/docs/evolution/extension-protocol-v1.md#L149)。接口分成三类。**原生已提供**说明宿主具备能力，**DevOps 改造**说明插件还要完成接线，**待上游**说明仅改插件无法覆盖该入口。插件实际是否运行另取证。旧实现与验证原件见[适配研究](project/maintenance/Maison-3.1-适配研究/README.md)。

| 接手时先回答的问题 | 去哪里找 |
|---|---|
| 做成什么、怎样分工、如何验收 | [设计目标](DevOps设计目标.md) · [架构全景](DevOps能力与架构全景.md) · [评价标准](DevOps评价标准.md) |
| 应该有哪些文件，谁能读写谁 | [目标目录](#目标目录) · [依赖方向](#运行结构) · [业务对象](#数据由谁持有) |
| 怎样用知识完成一次开发 | [整单调用](#从请求到交回的文件调用表) · [规格与方案的落点](#规格和实施方案怎样进到-cu) · [知识四要点](#同一条知识如何穿过各角色) |
| 怎样写稿、改稿、归档、恢复 | [写作与独审](#impl-b) · [变更](#impl-e) · [备份与重传](#impl-f) |
| 哪一段话要在什么时候改变哪次选择 | [模型任务设计](project/maintenance/软件实现设计/模型任务设计.md)。这是本文的提示词详设，按接收者写原句、反例和反馈，不另定义业务流程 |
| 如何改一处并判断原有能力仍在 | [局部优化的设计基准](#局部优化的设计基准) · [长任务分工](project/maintenance/软件实现设计/模型任务设计.md#一次只集中解决一个相互依赖的问题) |

## 目标目录

部署仍沿用**两层一桥**。插件包内只放可在不同项目使用的方法和脚本。目标仓持有项目知识、系统对接及本单实物。客户端桥由 Maison 物化。下面第一棵树就是插件要交的文件。“待接”指出仍需上游提供调用位置的文件。其他文件也要按[接入核对表](#接口是否真的接通)核实际安装和生效情况。

```text
extensions/devops/
├─ manifest.yaml                          公布 Skill、绑定、资源和默认选择
└─ base/
   ├─ hooks/                              Maison 按时点选择的入口
   │  ├─ blueprint/
   │  │  ├─ fetch-source.mjs              原生来源请求 → 取材
   │  │  ├─ author.md                     设计发现前查项目知识
   │  │  └─ archive-story.mjs             原生归档请求 → 备份、上传、读回
   │  ├─ coding/author.md                 工程作者如何找到本单义务
   │  ├─ review/author.md                 本轮代码自查的项目差异
   │  ├─ ut/author.md                     可区分错误与合法例外的输入
   │  └─ testing/author.md                真实环境的观察点
   ├─ skills/
   │  ├─ story/
   │  │  ├─ SKILL.md                      显式调用和自然语言的操作选择
   │  │  ├─ scripts/core/story-cli.mjs     解析操作、调用模块、统一返回
   │  │  ├─ phases/
   │  │  │  ├─ meeting-read.md            从会议原文识别决定和未决
   │  │  │  ├─ story-write.md             受限业务作者的写作方法
   │  │  │  └─ update.md                  接收变化并判断影响
   │  │  ├─ contracts/
   │  │  │  ├─ story-chapters.json        作者、读者、结构检查共用章合同
   │  │  │  └─ usage.json                 随仓使用记录的既有格式
   │  │  ├─ rules/inbox_import.md         目录、原件和采用规则
   │  │  └─ reference/
   │  │     ├─ knowledge/protocol.md      知识分类、读法和适用条件
   │  │     └─ svg.md                     同图增强与回切方法
   │  ├─ story-adaptation/
   │  │  ├─ SKILL.md                      首装或升级
   │  │  ├─ reference/                    knowledge-adaptation.md、knowledge-topics.md
   │  │  │                                knowledge-review.md、upgrade-changes.md
   │  │  └─ scripts/                      entries.mjs、adapt-scan.mjs
   │  └─ story-stats/
   │     ├─ SKILL.md                      解释已有账本和 Git 事实
   │     ├─ scripts/stats.py              只读统计
   │     └─ templates/report.md           人读报告
   ├─ rules/story-reader-rules.yaml       成稿语义独审判据（待接）
   └─ lib/                                同一能力供 Skill 与宿主入口共用
      ├─ source/
      │  ├─ materials.mjs                 来源批次、转换、采用及图的归属
      │  └─ docx-svg.py                   文档内图形转换
      ├─ knowledge/
      │  ├─ knowledge.mjs                 读取启用清单、原件及格式
      │  └─ knowledge-task.mjs            按角色、对象返回本次原文定位
      ├─ story/
      │  ├─ policy.mjs                    判断本单应写或免写（待接）
      │  ├─ story-doc.mjs                 解析章、正文和引用
      │  ├─ figures.mjs                   识别图、保存与切换同源视图
      │  ├─ story-check.mjs               一次返回本稿可确定的结构问题
      │  └─ reader-review-task.mjs        组装本次独读输入（待接）
      ├─ change/update.mjs                取变化、比对、修订归属和本地撤回
      ├─ delivery/publish.mjs             归档与恢复共用的版本、备份定位和读回
      ├─ usage/usage.mjs                  在真实工作交回时记账
      └─ shared/
         ├─ paths.mjs                     解析获准工程、需求和本次相对路径
         └─ yaml.mjs                      解析知识和已获准的 YAML 原件
```

**为什么这样分。** 首次取件、开发取材、更新都要读取同一来源，当前却会牵出整单导航。把可复用逻辑从 `scripts/core` 和 `hooks/shared` 收到 `lib`，只保留一份。公开 Skill 和已有命令入口尽量原位保留。函数只在一个模块使用就留在该模块，不为每个类型创建文件。`lib` 不增加服务、会话、调度器、状态机或额外账本。变更目录时同步改内部引用和资源定位，源文件移入后不再保留旧路径副本。测试和历史兼容证据留在维护仓。

```text
目标工程/
├─ <扩展目录>/devops/
│  ├─ manifest.yaml、base/               Maison 安装的插件副本
│  ├─ knowledge/
│  │  ├─ manifest.yaml                   项目知识位置只在这里登记
│  │  ├─ facts/                          工程事实和真实用法
│  │  ├─ constraints/                    适用规约、限制与例外
│  │  └─ design-patterns/                角色、协作和采用条件
│  ├─ adapters/skills/feedback/SKILL.md   可选的环境反馈入口
│  └─ adapters/scripts/                  目标仓负责，插件不含凭据
│     ├─ story.js、dirs.js                受权操作和目标路径
│     ├─ fetch.js、archive.js、restore.js 读单、先备份后上传、备份重传
│     └─ mcp.js、token.js                平台调用和进程内鉴权
├─ <需求目录>/<原需求身份>/              按宿主实际给出的路径解析
│  ├─ blueprint/                         Maison 的机器设计与同版评审稿
│  ├─ <施工单元>/change-unit.yaml         仅在实际拆分时存在
│  ├─ AR/story.md                        这一单的人读业务稿
│  ├─ AR/story-src/                      图源、publish.json 和 publish-history/
│  └─ .backups/cloud/                    覆盖前从需求系统取得的原文件
└─ doc/usage.json                        使用记录，由获权接收者写入
```

第二棵树只示意所有权。取材目录、需求目录和正文位置服从宿主传来的有效路径，不能拿外部单号猜物理路径。本地需求也可以有 `AR/`。取件、正式设计、当前稿、远端备份不能互相覆盖。

## 运行结构

### 一次请求穿过哪些层

```mermaid
flowchart TD
    H["Maison 请求和任务签发"]
    U["用户与主模型"]
    subgraph Entry["接入层"]
      M["manifest.yaml 与 hooks"]
      S["SKILL.md 与 story-cli"]
    end
    subgraph Method["任务层"]
      A["设计和工程作者页"]
      B["写作、独读与更新方法"]
    end
    subgraph Domain["业务层"]
      K["来源与知识"]
      W["文稿、图与变更"]
      F["归档、恢复与用量"]
    end
    subgraph Infra["资源与对接层"]
      P["获权路径与原件读取"]
      T["目标仓知识与业务适配器"]
    end
    H --> M
    U --> S
    M --> A
    M --> B
    S --> B
    S --> K
    S --> F
    M --> K
    M --> F
    A --> K
    B --> W
    W --> K
    W --> P
    K --> T
    F --> T
    F --> P
    classDef entry fill:#dceaff,stroke:#4274a6,color:#14365b
    classDef work fill:#e1f5ed,stroke:#368575,color:#144438
    class M,S entry
    class K,W,F work
```

从上往下是**使用关系**。Markdown 由模型读取，箭头不代表 Markdown 可执行函数。受限写作者只读交给它的材料并写获准正文。主模型或被授权的 action 才能运行相应写操作。

| 层 | 决定什么 | 下层允许依赖什么 |
|---|---|---|
| 接入 | 选择本次操作、身份和写权。宿主已有授权沿用 | 只把本动作所需的输入交给业务模块。不得在每个入口各判一次是否成文 |
| 任务 | 告诉角色当前要判断什么、依据在哪、结果交给谁 | 同一作者只接收本职方法。模型决定含义、冲突和表达。脚本不能把已读或有字段当作已经理解 |
| 业务 | 处理材料、知识、文稿、图、变化、传输和使用事实 | 由调用者传入来源及被操作对象。业务库不导入 Skill、CLI、宿主私有模块、旧阶段状态或入口脚本 |
| 资源与对接 | 定位原件，取得目标仓数据，在对接进程中执行获权读写 | 只返回本次事实、文件或错误。不反向调用业务流程，不能自行启用其他入口 |

### 数据由谁持有

这些对象说明接口需要携带的含义，优先使用已有原件和内存参数。除原生正式产物、已有备份和记录外，不按表创建文件。

| 业务对象 | 如何认定是同一件 | 谁能改变，谁读取 |
|---|---|---|
| 需求与执行范围 | 原请求、实际用户决定、原需求标识、工作深度和本次授权 | Maison 持有。DevOps 只回答业务问题，不从已有目录反推权限 |
| 材料与知识 | 批次中实际路径、原件版本、采用范围，或清单中启用原文的出处与条件 | 取材与项目维护者给原件。设计作者判适用，工程与质询者可独立追原文 |
| 设计与施工单元 | 正式蓝图版本、目标对象，适用时加 CU 和引用 | 设计者和 Maison 发布。Story 和工程各取所需，不相互派生承诺 |
| 业务稿及读者意见 | 正文、实际依据、关联图和被审版。意见指到原件和具体误导 | 作者写稿，独立角色交评价。只有原协调者接收判词，稿面意见不改变设计 |
| 变更 | 新原件或用户原话、所针对版本及实际影响 | 作者处理表达，正式决定由有权方处理。只修影响面 |
| 归档与备份 | 单号、远端目标、被覆盖的原文件与本次写入结果 | 目标适配器写备份、上传和读回。restore 读取同一次覆盖前的备份 |
| 使用事实 | 需求、实际工作轮次、执行对象和正式结果 | 原接收方记本次，统计只读。重放或复用不多计 |

### 从请求到交回的文件调用表

| 用户想做什么 | 入口与主要模块 | 结果与终点 |
|---|---|---|
| 首装、更新插件或切换知识 | Maison 安装 → `story-adaptation` → `entries / adapt-scan` | 当前工程可用的入口、项目知识和业务对接 |
| 只取材料 | 显式 `/story init` 调 `materials.acquire`。Maison 接受只取外部单时用 `source_only`，经 `fetch-source.mjs` 调同一读取能力 | 只返回本批，已走原生取材就不再调用一次 init |
| 开发需求 | Maison 受理、取材和判档 → DevOps 给本地成文决定。设计与工程按本次范围使用项目知识 | 由 Maison 持有后续任务。无蓝图直接处理、单结果设计、多 CU 分别走下方的工程入口 |
| 写本地稿 | 成文判断 → 写作指引 → 正文 → 按需处理配套文件 → 独立读者 | 本地稿通过后交付。无归档授权不写远端 |
| 已有稿收到意见 | 当前作者修订或 `/story update` → `update` → 受影响的正式成果 | 纯表达直接改稿。业务决定变更回设计。产品内独审退修沿原调用 |
| 归档或恢复 | 用户直接要求时由 `/story` 入口调用 `publish`。原生请求的归档由 `archive-story.mjs` 交同一模块。上传由 `archive.js` 执行，恢复用 `restore.js` | 归档上传指定稿，恢复上传覆盖前备份。每次授权只执行一次 |
| 反馈工具使用问题 | `/story feedback` → 目标仓可选的反馈 Skill | 不需创建需求。无服务明确告知，未发送不报实收 |
| 查使用情况 | `/story stats` → `stats.py` → 报告 | 只读账本和 Git，未取到的事实单列 |

## 模块合同

下文函数名用于约定模块边界，参数表示调用方必须给出的事实。除明确标注的原生接口外，均是 DevOps 目标内部接口，不是要求 Maison 增加同名 API。现有函数的旧参数不能直接套用。脚本返回实际结果或指出具体缺项、影响和可继续的动作。模型只补需要判断的部分。

<a id="impl-h"></a>
### H　安装与知识适配

**独立 Story 操作。** [清单](../extensions/devops/manifest.yaml#L6)以 `provides.skills.story` 注册主 Skill，Maison 物化[客户端桥](../demo/.dsh/skills/story/SKILL.md)。桥用 `prepare-skill` 定位已启用的安装件，模型读[主 Skill](../extensions/devops/base/skills/story/SKILL.md#L17)并按参数或实际意图选操作。显式命令和自然语言都可以进入。模型直接选择或由 Maison 引导，执行的仍是同一项 DevOps 能力。无需逐条注册子命令或重新走需求受理、蓝图和写作。

| 主 Skill 识别到的操作 | 执行位置与终点 |
|---|---|
| `/story init` 或只取这张单 | 唯一改变的命令语义。只取材料，交本批即止 |
| `/story update` 或按业务意见更新 | `update.md` 与 `update.mjs` 同步受影响成果，修改决定按原权威处理 |
| `/story archive` 或将当前稿上传 | `story-cli` 的 `publish --archive` 调用 F，使用指定的本地稿 |
| `/story restore` 或把备份恢复到需求系统 | `publish --restore` 调用 F，使用对应的本地备份 |
| `/story adapt`、`/story stats`、`/story feedback` 及同义请求 | 分别转适配 Skill、统计 Skill、环境已有反馈入口。保持原有职责 |

普通开发仍由 Maison 受理。独立操作由主 Skill 办理。插件桥解决发现与加载，不能扩大正在执行的受限任务的权限。项目入口摘要帮助模型找到相关方法，无须把命令语法复制成 Maison 的业务规则。

| 宿主实际时点 | 绑定及读取者 | 插件要交什么 |
|---|---|---|
| `project.entry@1` | knowledge 指向 `skills/story/phases/update.md`。宿主在[项目入口](../demo/framework/harness/scripts/utils/knowledge-context.ts#L104)显示位置和摘要 | 摘要写“已有单收到新材料或业务意见，用 /story update 同步。只拉材料用 /story init”。让模型在选路前能看见。索引本身不执行更新 |
| `project.entry@1` 的知识索引 | knowledge 指向 `skills/story/reference/knowledge/protocol.md`。摘要写“直接修改项目代码前，以改动对象查本项目启用的事实、规约和模式” | 只供主模型发现方法。独立检查者是否取得同一依据单独核实 |
| `component-design.before_source_binding@1` | action → `hooks/blueprint/fetch-source.mjs` | 目标仓取件和本批来源。只处理被选中的外部单 |
| `component-design.before_discovery@1` | knowledge → `hooks/blueprint/author.md` | 设计作者在发现前取得读法和可直接打开的清单位置 |
| `component-design.after_design_completion@1` | 同一包的 knowledge → `skills/story/phases/story-write.md`，action → `hooks/blueprint/archive-story.mjs`，`document: AR/story.md` | 提供正文写法和本地目标。只交本地稿不调用上传。此时点不能负责决定稍早是否跳过写作 |
| `feature.before_phase_work@1` | 按实际方法选择 `hooks/{coding,review,ut,testing}/author.md` | 一位作者可同时收到多页。每页只交本方法独有内容。无项目差异的页与绑定一起撤，不能靠空页占位 |

只使用[公开时点](../demo/framework/docs/evolution/extension-protocol-v1.md#L149)。插件不重建阶段机，取消通用 Spec、Plan 的作者绑定、六种旧 overlay 和重复生命周期检查。旧要求须先按 D 找到下游。**待接通**的成文判断和成稿独审不伪装成现有时点。

**适配。** `entries.mjs` 对照已安装版本、选择、实际桥和资源，输出哪些能用。`adapt-scan.mjs` 比较工程、既有清单和人工变更，给适配者待复核范围。`knowledge-topics.md` 帮助选择问题，`knowledge-adaptation.md` 指导写事实、规约与模式，`knowledge-review.md` 核反例，`upgrade-changes.md` 只在升级时读。适配模型更新目标仓，复读成功再更新原有适配记录。升级保留禁用选择与人改。能安装、已启用、能对接、已获本次写授权分别判断。

<a id="impl-a"></a>
### A　取材与采用

```mermaid
flowchart TD
    I["只取材料"] --> C["story-cli"]
    D["开发时绑定来源"] --> H["fetch-source"]
    U["要求更新材料"] --> V["update"]
    C --> M["materials"]
    H --> M
    V --> M
    M --> F["目标仓 fetch.js"]
    F --> R["原件、版本、可读稿和缺件"]
    R -->|取件| E["用户取得本批，结束"]
    R -->|开发| B["Maison 绑定本单来源"]
    R -->|更新| X["比较旧批与新批"]
```

| 接口 | 输入与处理 | 输出和第一位接收者 |
|---|---|---|
| `story-cli.mjs` 的 `init` | 用户指定的来源和本次目录，调用 `materials.acquire`。本地目录沿 `inbox_import.md` 递归、保相对路径，不联网 | 返回原件位置和缺项即停止。不得借用会创建阶段状态的旧 `next` |
| `fetch-source.mjs` | 读原生 `project_root/plugin_id/locator/request_ref/blueprint_id/component_id/material_dir`。同样调用 `acquire`，所有本批文件以宿主给的目录为准 | 按[取材协议](../demo/framework/docs/evolution/extension-protocol-v1.md#L198)交 `materialization`、`material_sources`，可证才附 `remote_baseline`。Maison 读实际路径和摘要，辅助缺件单列 |
| `materials.acquire(source, destination)` | 外部单经 `adapters/scripts/story.js` 调 `fetch.js`，以目标进程权限读原单和关联原件。本地输入直接读原件。`docx-svg.py` 只做需要的文档图转换 | 回原件、可读稿、图片位置、版本及未读原因。只引用已有内容时保原始身份，不从重名文件推断同版 |

**纯取件的两种调用。** 用户直接调用 `/story init AR-123`，插件解析真实参数，只给读取层本次目录。用户通过 [Maison 前门](../demo/framework/docs/operations/project-entry.md#L9)说“只取 AR-123 的材料”时，主模型保留原始消息，选同单外部来源并给 `source_only: true`、`publication: none`。本次已有宿主指定目录时，`fetch-source.mjs` 只在该目录交件，不再调用 CLI 的 `next` 或新建一套需求状态。普通开发没有 `source_only`，即使原话没提写稿也须继续处理本单成文判断。
| `materials.resolveAdoptedMaterials(batch, selection)` | 模型先按用途核来源。会议只在有材料时读 `meeting-read.md`，保话题、原话和纠偏。脚本只认明确选择与原件的关系 | 采用内容和排除依据交设计者。旧归档回流和评审意见交更新，不能自动成为需求正文 |

<a id="impl-c"></a>
### C　业务决定如何进入正式依据

用户、需求系统或工程事实可以改变结论，判断权不属于脚本。主模型先从可读工程和材料消除事实问题，再把影响同一结果的未决选择合并交有权方。用户的原话留在原请求。业务变化回正式设计。稿面表达回作者。Maison 组织蓝图质询及同版设计评审稿，DevOps 不再生产独立的业务表态件或额外准入状态。

<a id="impl-d"></a>
### D　知识选用与工程交接

#### 规格和实施方案怎样进到 CU

**原 Spec 的工作是把需求变为可观察的行为和验收。原 Plan 的工作是把行为分配给真实的工程对象和协作关系。** 这两个决定在进入施工前仍然需要成立。当前 [Maison 迁移合同](../demo/framework/MIGRATION.md#L5)改变了产物的形态、生产位置和读取时机。不要恢复旧目录作为插件必须经过的中间站。

| 原来要解决的问题 | 现在实际保存在哪里 | 后续在哪一次决定中使用 |
|---|---|---|
| 谁提出、要解决什么、哪些决定有效 | 原请求和材料。适用完整设计时，蓝图 `discovery.inputs.current_scope_items` 与 `discovery.requirement_traceability` 将当前要求定位到设计对象 | 设计者据来源确定范围。独立预期从原用户材料建立，不能从作者的清单倒推出全部要求 |
| Spec 的场景、边界、通过条件 | `blueprint/component-blueprint.yaml` 的相应 `design_views[].nodes[]` 或 `runtime_data_flows[]` 上的 `acceptance`，包括适用的 `criteria`、`boundaries`。有相应场景时保留 `use_cases` | 设计质询、施工作者及适用验证用同一条件。验收步骤、预期、层次和反例须能区别两种真实结果 |
| Plan 的实现责任 | 蓝图开发节点的职责与 `contracts`，实际文件、方法、数据和接口。运行顺序、状态变化、失败及恢复放在对应运行流与关系。局部实现选择由获权作者结合代码落实 | 工程作者按实际调用者修改，检查者能从责任对象追到最后一次读取或写入。不能因少了一份文档就把关键取舍留成“自行处理” |
| 给人核对的设计 | Maison 从同版蓝图及已接受 CU 生成 `blueprint/component-blueprint.review.md`。[八章示例](../demo/framework/docs/operations/samples/blueprint-review-projection.valid.md)的场景、验收见第 2、8 章，分工、时序、开发、部署与拆分见第 3–7 章 | 参与者核实设计。发现错误改正式依据再生成。它不承载第二份业务决定，不能替代 Story |
| 多个可独立验收的交付结果 | 临时 `blueprint/change-unit-candidates.json` 经[原生接受](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3002)后才有 `<change_unit_id>/change-unit.yaml`。`purpose/requires/provides/target_predicates` 说清本单元交付，`design_refs/touches` 指向具体设计和影响面 | 按本单元 `verification_refs` 和谓词里的验收引用核行为。`preserved_invariants/safe_intermediate_state` 说明单独落地时不能破坏什么。共同结果回原请求组合核验 |
| 点名要交的独立规格或实施方案 | 使用本次获准的文件位置和实际对象，按[内容标准](DevOps评价标准.md#四工程规格与实施方案的内容标准)交可独立使用的 Spec、Plan | 其存在与否按委托核。不能声称原生总会生成两份文件，也不能用八章稿自动抵销用户点名的产品 |

**同一设计的三种分发方式。**

```mermaid
flowchart TD
    R["原始要求与本单决定"] --> Q{"本单实际深度"}
    Q -->|微型无蓝图| M["原请求、工程范围与预期"]
    Q -->|需要设计| B["component-blueprint.yaml"]
    B -->|单结果| S["选择有内容的设计目标"]
    B -->|多个独立结果| C["正式 change-unit.yaml"]
    C -->|按 design_refs| T["选择本单元的设计目标"]
    S --> P["运行时合并验收、契约和用例"]
    T --> P
    M --> W["施工作者与实际候选"]
    P --> W
    R --> I["独立形成预期"]
    W --> V["工具结果与独立判断"]
    I --> V
    V -->|工程偏差| W
    V -->|依据有误| R
```

- **设计后单一结果。** [selectBlueprintRequestContent](../demo/framework/harness/scripts/utils/blueprint-skill-projection.ts#L440)取含 `acceptance/contracts/use_cases` 的节点与流，合并为可用内容。[短设计样例](../demo/framework/harness/schemas/examples/compact-blueprint.yaml#L22)已把目标、责任、验收步骤、预期和 `contracts.files` 放在同一设计对象，无需虚构 CU。
- **多个结果。** [selectBlueprintSkillContent](../demo/framework/harness/scripts/utils/blueprint-skill-projection.ts#L504)只解本单元的 `design_refs`。仅保留[不能从原设计重建的局部映射](../demo/framework/harness/scripts/utils/blueprint-skill-projection.ts#L84)。若某必要节点没有被单元引用，改设计引用与责任归属，不能靠给所有人复制完整知识库纠正。父请求核[组合结果](../demo/framework/harness/scripts/utils/work-unit-completion.ts#L1791)。
- **微型。** [公开入口](../demo/framework/docs/operations/project-entry.md#L73)默认直接修改。主模型通过[项目知识索引](#impl-h)先读 `knowledge/protocol.md` 对应读法和实际启用清单，按改动对象打开相关原文。只有实际派出工程作者时才依赖 `feature.before_phase_work@1` 的 coding 指引。两条路径都不等蓝图。对照第一次修改和实际调用，不能用另一条路径收到指引代证。

**哪些东西不落盘。** [工作单元运行时](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3893)给作者原件位置、设计路径和适用的 CU 正文。[currentProjection](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3958)按当前版本计算，返回 `acceptance`、`contracts`、`useCases` 等运行时对象。[作者扩展准备](../demo/framework/harness/scripts/goal-phase-runtime.ts#L4072)取得其中的契约上下文，不能推定每位角色收到全部正文。没有默认的 `spec/spec.md`、`plan/plan.md` 或三份阶段 YAML。方案粒度要靠正式设计和实际工程验证，不靠文件名。

#### 从原生样例看规格和实施决定

下表只摘取[随包短蓝图样例](../demo/framework/harness/schemas/examples/compact-blueprint.yaml#L22)中的内容。它展示当前格式的读取位置，不能证明已运行本插件。

| 接手者的疑问 | 到哪里读 | 样例中实际拿到的答案 |
|---|---|---|
| 要改什么，什么不能变 | `development` 视图中 `change` 节点的 `current_state / target_state` | 空标题返回“未命名”，已有非空标题保持原样 |
| 怎么证明行为正确 | 同节点 `verification_refs` 指向 `AC-1`。看 `acceptance.criteria` 的步骤、预期和 `ut_layer` | 对空串和非空串分别调用，原有值必须保持。该例指定单元验证 |
| 谁在哪里改 | 同节点 `owner` 和 `contracts.files` | 责任是 `title-owner`，文件是 `entry/src/main/ets/title/Title.ets`。方法体由工程作者结合当前代码确定 |
| 如果涉及多个模块呢 | [完整设计样例第七章](../demo/framework/docs/operations/samples/blueprint-review-projection.valid.md#L272)及对应正式 CU | 账目先持久化再发布快照，刷新失败保留旧快照。报表按月读取，失败不改账目。不能把缺失的顺序、失败责任留给某个 CU 作者猜 |

所以旧 Plan 中“放在哪个文件”可以直接由契约承载，“为什么这样分工、调用次序、谁判断结果”需要由正式设计的节点、运行流和关系表达。`contracts.files` 只有一个路径时，它并没有替作者完成这些决定。当前接口允许推导输入，**没有自动迁移旧 Plan 内容**。凡会改变协作、授权、业务结果或验法的空白，都要回对应设计位置补齐。在既定条件内可等价替换的实现细节留给工程作者。

#### 同一条知识如何穿过各角色

用“业务对端需要授权身份，日志不能暴露原值”说明四个动作。该例来自[项目规约](../demo/doc/extensions/devops/knowledge/constraints/security-privacy.md#L19)。插件通用文件只写判断方法。

| 时机和动作 | 实际承担文件与接口 | 本单中要改变的选择，如何发现遗漏 |
|---|---|---|
| **看到**。选择数据用法之前 | `knowledge.mjs` 读目标仓 `knowledge/manifest.yaml` 的启用项和 `kind/form/applies_when`。`knowledge-task.mjs` 提供 `listKnowledge(projectRoot, subject)`，返回适用候选、原文位置和缺件。`blueprint/author.md` 给设计者读法 | 从用途定位身份保护条目和工程现有能力。指针须打开，未启用不当成已读。清单未提供某项时仍须保用户已明确的行为 |
| **理解**。决定是否采用 | `reference/knowledge/protocol.md` 区分事实、规约和模式。作者读规约原文与 [MaskUtil](../demo/05-SystemBase/CommFunc/src/main/ets/shared/utils/MaskUtil.ets#L11) 的真实返回，核例外和冲突 | 短标识可能原样返回，展示处理不能替代请求身份。不能单凭“使用脱敏函数”下结论。模式也要先判断触发与例外 |
| **应用**。写正式设计及验收 | 由设计作者将责任放到真实开发节点、接口、数据出口和相应验收。`acceptance.criteria` 写能观察的结果，`contracts` 说明改动对象和签名，有协作时由实际节点和关系承担角色 | 请求向有权对端交所需身份。观察性输出避开原值。验收既查请求身份仍能正确区分对象，也查短值没有泄出。后续工程可以采用不同的合法做法 |
| **传递**。分配、实施、独核 | 共同设计按上表选取。同一工程作者从 `coding/author.md` 取真实出口，从 `review/author.md` 查同一数据的其他去向，`ut/author.md` 给相邻输入，`testing/author.md` 给设备侧观察方法。只装入适用方法 | [目标方法](../demo/05-SystemBase/CommFunc/src/main/ets/shared/ha/WalletHAManager.ets#L19)的同一描述还会流向日志和 VOC。核请求与两个接收方实得。漏掉任何实际承诺都能指出缺的是哪条依据或哪个实现出口。相同证据有效便复用 |

**如何接上查询。** `knowledge-task.mjs` 是给已获权角色使用的只读查询，输入目标根及当前职责，先给可读索引，按本次明确选择返回条目位置和完整适用条件，不读取旧阶段目录。没有执行脚本权限时按同一清单直接读原文。事实用调用证据决定，规约用条件和例外决定，模式用真实协作决定。脚本不靠关键词替作者决定采用或排除。

**谁真正拿到输入。** [受管工程签发](../demo/framework/harness/scripts/goal-phase-runtime.ts#L4115)只在作者分支准备扩展页。独核者可用正式设计与原预期，不自动获得作者知识全文。若某项项目约束只在作者页里，独核并不能据此判定。先把适用条件、可观察结果和出处补到负责设计对象，核实际独核请求能否取得。仍缺公开读口才上报具体缺口。`currentProjection()` 是宿主内部实现，不能作为提示词要求作者调用的接口。

**不可原样搬的合同。** [旧扩展结构](../extensions/devops/base/skills/story/contracts/knowledge-application.schema.json#L2)把适用性写入 `discovery.facts[].value`。当前[蓝图结构](../demo/framework/harness/schemas/app-component-blueprint.schema.json#L50)明确禁止 `discovery.facts`。应撤掉旧写入、校验和依赖这个字段的派词。按实际读取登记可用的 `discovery.inputs.knowledge_assets`。涉及已获权的稳定决定时，按[原生闭合规则](../demo/framework/harness/scripts/utils/component-closure-knowledge.ts#L43)核 `decisions_and_gaps.decisions[].knowledge_refs` 指回既有结论。不能把旧验收条目的同名字段当成该接口，更不能把本单纠错自动写成跨需求规则。

旧 `must`、`pattern_roles` 所表达的义务和协作要保留在当前正式实体、行为关系和可区别的验收里。只把旧键粘到允许扩展的对象上没有读取者。CU 只用[公开结构](../demo/framework/harness/schemas/change-unit.schema.json#L7)，不得自造字段。核验时从来源独立判定预期，不能按知识名称出现次数计分。


#### 原有阶段指令由谁接替

| 原来交给模型的内容 | 新的写入位置和具体结果 | 下游消费证据 |
|---|---|---|
| “在 Spec 承接知识条目” | `hooks/blueprint/author.md` 让设计者核条目适用条件，把能观察的行为和相反条件写入实际责任对象的验收。微型直接以原要求和真实行为为准 | 同一已采用约束能改变一条实际预期，合法例外能通过。不能要求工程作者找不存在的规格文件 |
| “在 Plan 给实体加 must、pattern_roles” | 在设计节点保负责对象、契约、写入和交互关系。先由事实决定是否需要该模式。只有 CU 真正承担时才用 `design_refs` 引用，谓词的 `verification_refs` 关联已有验收 ID | [原生投影校验](../demo/framework/harness/scripts/utils/blueprint-skill-projection.ts#L733)能发现部分映射问题。映射正确仍须用实际角色交接验证业务含义 |
| “coding 读 contracts.yaml，矛盾回 plan” | 同时替换[静态作者页](../extensions/devops/base/hooks/coding/author.md#L7)与[动态知识输出](../extensions/devops/base/hooks/shared/knowledge-task.mjs#L644)。只交原请求、已签发的设计位置、单元和可用知识位置。设计冲突回原设计责任方 | 从安装件核合并后的作者任务。按原行为和相反输入走到最终接收方。不能让消费模型调用宿主私有函数或自己制造缺失阶段 |
| “每个旧阶段重新验一遍知识” | 既有审查、单测和设备验证按承诺分别取证，正式工程独核使用来源、有效设计、独立预期和真实工具结果 | 相同候选和有效证据可沿用。若设计漏了知识导致核验也看不到该条件，先修负责设计与独立取证的输入，不向所有角色广播整库 |
**证据如何进入后续工具。** 可验证的结果写在 `acceptance.criteria`，按本条实际验证范围给 `verification_steps`、`expected_result` 和适用的 `ut_layer`。请求绑定蓝图后，[工具取材](../demo/framework/harness/scripts/utils/automatic-request.ts#L609)读取对应内容。[requiredTools](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3977)把验收、显式指定、可用性和授权放在一起选择 UT 或设备检查。指定字段不会凭空赋予设备权限。独立检查者从[原始预期和正式设计](../demo/framework/harness/scripts/utils/work-unit-construction.ts#L582)核实现。它没有收到某份作者页时，不能假定已经读过。缺少能决定结果的原件时说明漏验范围，不再加一套知识审查。

<a id="impl-b"></a>
### B　成文与独立读稿

```mermaid
flowchart TD
    O["原需求与实际规模"] --> D{"DevOps 成文判断"}
    D -->|免写| E["返回原请求"]
    D -->|需要| R["Maison 给目标与正式依据"]
    R --> A["作者写 story.md"]
    A --> T["按需生成配套件并核对最终稿"]
    T --> J["独立读者用稿和核源"]
    J -->|表达或图义错误| A
    J -->|依据有误| K["原设计责任方"]
    K --> R
    J -->|同版通过| L["本地业务稿可交付"]
```

#### 本地成文和远端授权分开处理

Maison 已经支持在首次受理时明确给 `publication=local`。这能处理从一开始就要求本地稿的请求。企业规则依赖实际规模，而规模可能在取材后才确定。项目入口的一段文字无法保证所有请求都在合适时机经过判断。

**目标调用次序。** 先保留原请求中“未提到、明确要稿、明确排除”的真实意思和独立的外写授权。确认原单与规模后，沿本单已选提供方调用 `policy.decideStory`。结果只决定是否有本地稿。Maison 将它用于直接路径和受管路径的派写、复用与收尾。它不是对已受理用户消息的二次解释，不允许将“未提到”直接等同于拒绝。只取件不进该分支。

| 输入 | 本地稿 | 远端动作 |
|---|---|---|
| “开发 AR-123”，任何档位 | 应写，按原需求交一份，微型不升档 | 无 |
| 未点名文稿的非 AR 开发 | 微型、小型可免，中型和复杂写 | 无 |
| “只给 ISSUE-206 一份本地 Story” | 用已确认依据写，达到所托终点即停 | 无 |
| “把 AR-123 的这份 Story 归档” | 交独立归档操作，使用用户指定的已有稿和有效结论，不重新成文 | 明确的同单授权交 F。已有受管操作在途时按原操作接续 |
| 用户明确排除写稿却与必交要求冲突 | 插件说明本单冲突，原请求处理实际分歧 | 不推定授权 |

**待上游。** [同一消息不能改解释](../demo/framework/harness/scripts/utils/request-intake.ts#L218)。[受管计划](../demo/framework/harness/scripts/goal-phase-runtime.ts#L2786)在作者之前取得，`none` 可能在[收尾选择](../demo/framework/harness/scripts/goal-phase-runtime.ts#L894)就被排除，[协调器本身](../demo/framework/harness/scripts/utils/design-publication.ts#L303)也会先跳过。前置决定需要覆盖两处及微型直接路径，不能仅改作者页。`after_design_completion@1` 的知识与动作绑定要配对，本地模式可按[已有选择](../demo/framework/harness/scripts/utils/design-publication.ts#L105)使用动作上的文档位置，不执行上传。绑定缺失或未调用不能算免写。

| 时点、负责人 | 接口与输入 | 输出和后继动作 |
|---|---|---|
| 确认本地稿的范围 | `policy.decideStory(originalId, scale, intent)` 只处理本地稿决定。用户单独要求归档时沿已有对象办理 | 将是否需要本地稿及理由交还 Maison。不能签发任务、改变工程深度或授予外写权限 |
| 受限写作者 | `story-write.md` 与 `story-chapters.json` 接本单采用原件、有效决定、适用设计和验收、目标路径与写权。按[十章读者任务](DevOps评价标准.md#b2-完整业务与用户旅程)表达同一份需求 | 只写获准的 `AR/story.md`。不创建审查任务、不登记阶段、不调用归档。每个 CU 不重复产稿 |
| 配套文件处理 | 专用作者交回后，由 DevOps 获权动作调用 `figures.formalFigures(document)`、`figureAssetInfo` 和必要的 `switchView`。只处理本单当前稿要求的资源 | 只含内嵌 Mermaid 时可不写旁件。独立图源、SVG、视图入口按实际需要生成。以最终同版稿和图送独审，未见画面只签源码范围 |
| 结构检查 | `story-doc.parseDocument(text, chapters)` 只解析。`story-check.storyCheck(document, chapters, assets, applicableIds)` 只比较当前实物 | 返回可定位的结构、图链接和验收引用问题。无正式验收编号时不编造。不得读取阶段状态或替独立读者判语义 |
| 交付前独立审查 | `reader-review-task.mjs` 给本版正文、图、实际原件位置、读者规则和报告去向。独立读者先走读，再从原件反查能选对动作、能验出错误两种证据 | 同版意见一次交 Maison。作者只改表达，依据错回原设计者。原调用先收否决再修订，未审完不可认作通过。没有独立接收位置时标未接通，不回挂旧私有派发 |

#### 专用作者一次能写什么

[原生写界](../demo/framework/harness/scripts/utils/design-publication.ts#L261)按 `action.document` 指定的**一条完整路径**授权。这里是 `AR/story.md`。可以多次修改同一正文，复用已经存在的材料和图片。它没有授予整个 `AR/`、`story-src/` 或需求目录的写权。独立 Skill、取材、审查和归档动作各有自己的执行时机。

- **授权与实际检查。** [签发给作者的指令](../demo/framework/harness/scripts/utils/design-publication.ts#L404)明确只交这份正文。调用方在工程范围内取快照。收件优先比较实际绑定与交回，缺绑定快照时比较调用前与交回。新增、删除、内容或类型变化都会进入差异。另一路脚本在同一窗口写出文件，也可能使该次交回失败。按路径计算，不按文件扩展名或是谁创建来分类。
- **检查的限度。** [快照](../demo/framework/harness/scripts/utils/phase-write-boundary.ts#L78)排除依赖、构建缓存和部分宿主自管的运行输出。单看净差异不能认定操作系统禁止了每次写入，也不能判明是谁改的。[受管调用](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3836)还核可取得的工具写入轨迹。临时文件写完删除、调用子进程、放在排除目录都不授予额外权限。
- **旧调用的具体冲突。** [旧 project](../extensions/devops/base/skills/story/scripts/core/story-cli.mjs#L248)除正文外会同步 `.mmd` 和切换入口。它不能原样塞进受限作者任务。原型、原件、会议纠偏和设计已在写作前产生时只读。完整分类见[40 份文件的核对](project/maintenance/Maison-3.1-适配研究/2026-12-17-业务稿与工程知识的交接设计.md#旧稿的中间文件与新作者写界)。

#### 交稿前后由谁写

| 时点 | 生产者和写入内容 | 下游凭什么继续 |
|---|---|---|
| 作者启动前 | 取材、会议、设计各自产出有效原件与决定，只交本版可用位置。旧导航状态不作为新稿输入 | 受限作者能打开正文依据。不可把补造旧工作文件当成写稿前置 |
| 作者执行期间 | 只写 `AR/story.md`。在正文内写正式 Mermaid。解析、结构核对只返回结果，不生成索引、镜像、启动器或收件记录 | 先核原生调用范围和输入稳定性。正文还未取得业务独审结论 |
| 正文交回后、独读前 | 目标为 DevOps 按获准的同单范围生成必要配套件。`figures` 处理图源及切换入口。增强图由有权角色制作。原生当前从写界核对直接到本地返回或回传，缺少这次正式交接 | 传入本单、当前正文路径和摘要、获准输出范围。返回本版实际资源及其引用关系。若切换要改正文引用，须同时获准修改正文。改后重新核定最终正文身份后再审，不能沿旧摘要签收。无旁件时直接独审 |
| 独读和签收 | 独立读者只交本人意见。Maison 持有调度和收件，DevOps 沿实际接收者保留必要的登记、引用与版本原件 | 新稿与有效图、依据、判词同版。旧任务和回执不要求正文作者写第二份 |
| 后续独立操作 | 更新只写受影响稿件和本轮必要记录。备份、平台写入和读回由 F 处理。记账由 I 处理 | 一次受托操作对应一份实际结果，不随写作提前启动 |

对 Maison 的第四项诉求只涉及配套处理与最终同版交接，不要求开放整个目录或代管 DevOps 的中间文件。

**签收前必须绑定实际被审对象。** 作者交稿只证明文件可取。独立读者看见正文、实际关联图和适用依据后，交回同版意见。当前[交回分支](../demo/framework/harness/scripts/utils/design-publication.ts#L401)没有这个独立接收位置。相同版本再次进入时，先查已有调用和有效结论，不能从 `state.draft` 或本地摘要相同推断审查通过。修订后重新核受影响的对象。普通文字反馈由作者直接处理，未引入人工审批环节。

<a id="impl-e"></a>
### E　更新与撤回

| 用户意图 | 由谁接收，怎么改 | 明确的结束条件 |
|---|---|---|
| “这句改成处理中” | 当前作者依据原话、现稿和原决定修订。沿同一业务条件检查图、说明和验收。无新来源不重新取单 | 交已改稿和受影响位置。业务决定不变，工程无新任务 |
| “上游变了”或收到业务评审意见 | 自然语言或 `/story update` 用 `update.md`。`updateInputs` 取用户指明的变化。`updatePrepare` 对照新旧来源和有效决定。出现不同来稿才核被评版本 | 返回已变、仍有效、冲突和缺件。继续原请求可以复用原件，主动刷新须能证明本次确实取得新版 |
| 新意见改变业务行为 | `updateFeedback` 给原请求提供本轮事实和影响，正式设计由原责任人调和。按实际影响更新稿件和工程依据，`updateClose` 只核本次涉及的成果 | 未被采纳的意见保持原话。已改、待处理、保持项分开。只更新不自动授权施工或上传 |
| 撤回本轮本地更新 | `updateRestore` 比较写入前、本轮写后和当前字节，先定保留正文，再保其引用图和人改 | 本地稿与图可重新使用。此操作不访问远端恢复接口 |

在稿件独审中收到的否决沿原写作调用返修。工程核验的否决沿工作单元返修。两者都不额外启动一次 `update`。

<a id="impl-f"></a>
### F　归档与恢复

**两个脚本共用一份备份。** 假设单据当前正文是 A，本地 Story 是 B。执行 `archive` 后，本地留有 A，远端是 B。用户要求 `restore` 时，取刚才保存的 A 重新上传，远端回到 A，本地工作稿仍是 B。

```mermaid
sequenceDiagram
    participant P as publish.mjs
    participant A as archive.js
    participant R as restore.js
    participant L as 本地备份
    participant S as 需求系统
    P->>A: 本单和获准的本地稿 B
    A->>S: 读取现有正文
    S-->>A: A
    A->>L: 保存 A 并记录备份位置
    A->>S: 上传 B
    S-->>A: 读回 B
    A-->>P: 归档结果和备份关联
    P->>R: 用户明确要求恢复这次归档
    R->>L: 取这次覆盖前的 A
    R->>S: 上传 A
    S-->>R: 读回 A
    R-->>P: 恢复结果
```

- **独立归档。** 用户说“把 AR-123 现在这份稿归档”或直接调用 `/story archive AR-123`，经现有桥和主 Skill 进入 `story-cli publish --archive`。核同单、所选稿件、有效审查及覆盖权限后，由 `publish.mjs` 调用目标适配器。操作不要求重新派作者、重建蓝图或把用户命令翻译成一条新的原生消息。
- **开发请求已包含归档。** Maison 按自己的受理合同核本单 `publication=archive`，`archive-story.mjs` 将[原生参数](../demo/framework/docs/evolution/extension-protocol-v1.md#L198)交给同一上传实现。已在途的原生操作沿该调用查结果，不因收到同一委托再从独立入口发一遍。
- **先备份再上传。** [archive.js](../demo/doc/extensions/devops/adapters/scripts/archive.js#L55) 的 `archiveOne` 读需求系统当前正文。将要覆盖已有文件时，先保存原文件到 `.backups/cloud/`，把路径与摘要关联到本次归档的既有记录。备份未成功不能覆盖。首次没有旧正文就没有可恢复的旧件。远端已是相同内容时免写，不制造一次新覆盖。上传后读回核对。只有平台必交或明确点名的附件才另办，不能拿正文回执代签。
- **恢复入口。** 用户要求 `/story restore` 时，`publish.mjs` 从同单最近一次可证覆盖或用户点名的那次归档取得备份。由 [restore.js](../demo/doc/extensions/devops/adapters/scripts/restore.js#L30) 的 `restoreOne` 核本地备份，重传这份文件并读回。恢复不重新写 Story，不拿当前工作稿当备份，也不回滚其他附件。备份缺失或对端另有修改，只报告实际冲突。
- **重复进入。** 先查[原生待完成操作](../demo/framework/harness/scripts/utils/design-publication.ts#L390)。同稿同基线仍可能以 `recover_only=false` 再调一次，适配器先核该操作是否已写，不能把 false 理解成必须重写。`recover_only=true` 时只查此前那次结果。已写且读回一致就补回执，确定未写按协议返回 `not_written`，版本冲突返回 `version_conflict` 及当前版本，未知不重发。这与用户主动恢复旧件是两种操作。
- **正文与附件。** 由 DevOps 对应本次授权逐件备份、上传、读回。正文已写而必交附件失败，就保留正文的成功结果，只补未完成件。[原生回执](../demo/framework/harness/scripts/utils/design-publication.ts#L239)只关联指定载荷和正文读回。受管归档在本次必交件完成前不得写出可被当作最终成功的原生回执。备份路径和逐件进度只留在已有渠道记录。

**哪份记录负责查回这次备份。** 沿用 [readPublishHistory](../extensions/devops/base/skills/story/scripts/core/publish.mjs#L311) 读取的 `AR/story-src/publish.json` 和 `publish-history/`。`publish.mjs` 准备本次操作，按单据、`archive.id` 和目标项交给目标仓脚本。`archive.js` 记录 `before.path/sha256`、`written_at` 和同件 `readback`，`restore.js` 在同次关联上留下恢复读回。`publish.mjs` 只从确实发生覆盖的历史中定位备份，不能按目录最新时间猜。只有准备或备份而无实际覆盖证据，先查原操作。[下一次取材](../demo/doc/extensions/devops/adapters/scripts/fetch.js#L61)仍要区分己方上传与新来源。这个记录只描述平台操作，不决定整单是否完成。

恢复准备时比较三种结果。远端已是 A，直接查证。远端仍是此次覆盖后的 B，当前许可有效才上传 A。远端另有修改时保住双方，不默认覆盖。若本次授权明确指向更早备份，先核本次所指操作和现远端。不得把备份路径或私有历史字段塞进原生回执。

**已有稿按原件归档。** 受管交付协调器的[重派条件](../demo/framework/harness/scripts/utils/design-publication.ts#L401)和[原生归档意图的文字检查](../demo/framework/harness/scripts/utils/request-intake.ts#L138)只解释该路径的行为。不能用它们判断独立 Skill 命令能否执行。用户指定已修订稿时，独立入口核当前稿的实际交付资格。过期的审查结果不能代签新稿，也不能为通过检查擅自再生成一版。

**工具反馈。** [主 Skill 的反馈分支](../extensions/devops/base/skills/story/SKILL.md#L23)接用户原话，转读目标环境的 `adapters/skills/feedback/SKILL.md`，由该环境交服务并返回是否收到。服务未配置就说明未发送。它与评审意见更新、设计质询互不代替。

<a id="impl-g"></a>
### G　任务交接与纠错

**模型能把错误带到下一个步骤，也能把已经纠正的决定带过去。** 关键在于下一位实际读什么。脚本能够确定的身份、范围、时序和对象复用，直接从现有请求与正式回件读取。事实对本案的意义和适用性由模型判断。

| 偏离发生处 | 谁修、修哪一件 | 怎样防止下一步重犯 |
|---|---|---|
| 原件没进来，或条件没被采用 | 取材方修材料定位，设计者修正式决定和关联验收 | 重新取得本单有效版本，再交受影响的稿件和施工单元 |
| 设计正确，稿面误导 | 作者修正文和相同条件下的图、异常与验收 | 审稿者从同版原件找整稿漏项，核上一处实错及相反条件，保未改的合法表达 |
| 实现与正式承诺不符 | 原生独核选证、运行工具，回给工程作者实际结果及缺口 | 核同一个行为的其他出口与相邻合法输入，错误判据允许以原件提出异议 |

### 提示词生效路径

[模型任务设计](project/maintenance/软件实现设计/模型任务设计.md)维护每个任务的关键原句和对照，不把维护说明拼进产品。追踪顺序是已安装资源、实际选择、最终签发、真正读取、第一次判断、最后结果。未选到改绑定，定位打不开改资源，读过仍误判改决定方法，收了否决仍交付则修原生接收。只有本单有效的反馈向后传，不建跨需求学习机制。

#### 一次改动如何取得证据

1. **核首次决定。** 设计者对照[工作单元签发](../demo/framework/harness/scripts/goal-phase-runtime.ts#L4115)中组合后的输入和当前调用原件。先看实际角色、安装版本、选中的方法、正文与指针，再按[取证规程](../test/TEST.md#65-维护标准与评审)查宿主读取和第一次有后果的动作。没有调用原件时只能确认源码与可能形成的输入。
2. **找独立对照。** 用最新原件确定改变项和保持项的可观察结果。原生独核按[已签范围、独立预期和有效原件](../demo/framework/harness/scripts/utils/work-unit-construction.ts#L562)作判断。若受影响的保持项没有进入本轮合法范围，先看旧证据是否仍适用。不能让独核越权代签，只报告相应缺口。Story 的可读性另外从实际成稿查。
3. **决定是否重做。** 原件未变、同版有效结论仍适用，沿用。实质问题已被验证，回到能修正它的角色。缺少原件或授权，先补所缺的那一件。若上一轮反馈和本轮拟发内容相同、观察结果也没变化，设计者须查为什么上一次没有改变行为，不能照原任务重派。

例如，一个用户只修改了补偿条件。原来已经通过的“正常完成”与它共用一处结果识别。复核时把“已部分生效时谁继续”和“已全部完成时不会再执行”放在同一份成果上判断。若两者的实际发生条件从来没有交汇，就无需借这次更新把整单重新打开。

<a id="impl-i"></a>
### I　使用记录与统计

`usage.mjs` 的 `recordUsage` 由本单有账本写权的主会话在接到正式结果、向用户交回或提交前调用。读取本单活动、对象与正式结果，按原调用去重写 `doc/usage.json`。`stats.py` 只读账本和 Git，`report.md` 组织人读报告。脚本从已有证据取时点和版本，模型解释影响和缺口。业务作者只写正文，不能兼写账本。

#### 先用已有产物和入口取证

| 工作 | 已有起止与结果 | DevOps 的取舍 |
|---|---|---|
| 受管 Goal | [调用事件](../demo/framework/harness/scripts/goal-phase-runtime.ts#L3761)和[当前进度](../demo/framework/harness/scripts/utils/goal-progress.ts#L1082)可按 `run_id`、`invoke_id` 找本轮。正式[结果投影](../demo/framework/harness/scripts/utils/initial-design-delivery.ts#L1381)给 `activity.calls`、`active_ms`、最后调用及交付状态 | 整单优先读已有[活动区间合并结果](../demo/framework/harness/scripts/utils/delivery-origin.ts#L225)，不要再叠加逐调用耗时。签发至收件间隔另列，不冒充模型计算时间。实际通过、等待与复用看本轮实物和正式结论 |
| 普通阶段检查 | [pre_phase 和 post_phase](../demo/framework/specs/lifecycle-hooks-schema.yaml#L17)围绕检查，后者早于报告落盘和是否签发核验的判断 | 可以量检查耗时。作者动笔前的 `feature.before_phase_work` 装配知识、Skill 或 MCP，不能当已执行的计时脚本。两端都不是整项工作的起止 |
| 具名工程工具 | [工作单元工具](../demo/framework/harness/scripts/utils/work-unit-tools.ts#L647)带 `--report-dir`，在 [runner](../demo/framework/harness/harness-runner.ts#L94) 提前进入具名分支。[检查报告](../demo/framework/harness/scripts/utils/request-phase.ts#L416)可核实际产物 | 不走上述普通钩子。优先匹配原调用与报告，只有报告时间就披露缺少起点。多个方法装入同一作者时不按方法重复计轮 |
| 取件、更新、写稿与归档 | 本插件实际动作可以在调用和返回处取证。原生 [local 和回传](../demo/framework/harness/scripts/utils/design-publication.ts#L424) 分别按正文交回与平台读回结果认定 | 能看见一次取件或回传，不能据此推断整个开发时长。受限作者不写账，复用不重记 |

需要实证直接办理及受管运行中谁能在最后一次交回前合法写入账本，不能用报告落盘时间伪造完整时长。补记失败只修记录，不能再次执行业务。

<a id="模块交接时的最小接口"></a>
## 接口是否真的接通

以一次实际接入作对照。下表把改动归到第一个能改变结果的地方。当前插件仍然是旧实现，表中任一行都不能由文档写成或清单通过代签。

| 情况 | DevOps 可以直接处理 | 必须取得的外部结果 |
|---|---|---|
| 发现与取材 | 退出失效阶段和旧导航，接项目索引、`source_only`、正常开发来源绑定 | 受理后实际读到本批原件。显式只取件不改变已有进度 |
| 知识进工程 | 清理旧知识字段和静态、动态两份旧指令，按 D 核真实落点 | 微型、短设计、单结果与多 CU 各看本单输入、实现和取证。原生验收工具按权限可用 |
| 成文决定 | 插件只给业务规则和本地稿结论 | Maison 在最终跳过之前取得结论，直接和受管路径都按同一结论办理 |
| 微型开发及其受管归档 | 作者按本单有效事实写，适配器只认获准文档 | 不生成假蓝图，原生作者和获准归档都能取得无蓝图的依据 |
| 成稿审查 | 单稿结构校验、读者方法与完整意见 | 同一独立判词约束本地正式交付和首次外写。错稿不放行，改后沿原请求接回 |
| 配套处理与独立命令 | 保留已有桥与命令。图源生成、版本关联、归档和附件续传由 DevOps 办理 | 受管正文交回后，正式签收前需给配套处理明确写权，并把同版资源交读者。独立命令不依赖这个新接点 |
| 系统与用量 | 归档前备份、恢复重传、读取已有正式结果 | 真实平台须核覆盖保护、读回和操作查询。直接、受管两类运行都要验证末轮结算写权。demo 模拟不证明内网已接通 |

具体调用问题、源码位置与联验输入见[给 Maison 作者的文档](project/collaboration/2026-12-18-Maison-3.1-交付协作/给Maison作者的DevOps接入问题与能力请求.md)。

## 局部优化的设计基准

**先确定哪一个使用者的哪一次选择必须改变。** 一个文件可能服务许多选择，一次选择也可能跨越多个文件。局部优化以“能独立出错、能从结果验证的行为”划定范围。例如“受理后显示等待”和“确认成功后可以再次操作”可以分别出错，不能用“流程已通”代替两项判断。

项目设计保存长期的责任和结果。每次改动再核实际已安装的候选和曾经成立的行为证据。历史结果与当前目标冲突时，以有权决定为准。只有目标没有实物，记作待实现。只有历史实物没有当前依据，先确认它曾保护的合法行为。**旧错误不能因为一直存在就成为需要保持的基准。**

### 哪些可以换，哪些必须保持

| 决定发生处 | 可以局部替换的实现 | 改后必须仍然成立的相邻行为 | 实际查到哪里 |
|---|---|---|---|
| 取材与范围 A、C | 材料导入、会议读法、来源定位 | 排除外部建设仍保留它对本端的限制。更新一条答复不推翻同段其他决定 | 原话 → 被采用的观点 → 正式设计中的范围、限制与验收 |
| 项目知识 D、H | 清单查询、装配位置、工程用法说明 | 启用的约束改变真实出口，合法例外仍可用。无稿、微型和单一单元不丢依据 | 真实签发 → 决定或代码 → 另一实际接收者与验证结果 |
| 成文与审查 B、G | 章内表达、指引、图形处理、反馈措辞 | 一章更清楚时，其他章节、图、验收和精确值仍给出相容的结果。独立读者仍能发现整稿遗漏 | 原材料与有效决定 → 同版成品 → 读者实际判断、否决和改稿 |
| 更新与归档 E、F | 比对、渲染、读回或重试方法 | 只改表达不改承诺，更新不外写。已归档件不重复发送，恢复仍取得原备份 | 原话 → 获准的稿件版本 → 对端实得及下次打开的本地原件 |
| 执行与接续 G、I | 按需取材、结果复用、记录时机 | 减少轮次仍须完成所有适用工作。已收否决不消失，未复核不冒充已复核。计量不驱动重做 | 本轮授权、最后有效结论、实际调用及结束状态 |

**判定影响面。** 从发生改变的事实或共用代码向下追。只要共用一个决定来源、相同状态、同一个写入对象、同一份模型签发或一项失效条件，就检查这个连接是否受影响。保留确实受影响的相邻行为，其余沿用原证据。若更改的是共享入口，即使只动一行，也要查调用它的独立操作。只改一条作者指引时，也要查同次签发里的其他方法有没有被挤出、矛盾或重复。确定不会改变下游判断处即停止扩大范围。

### 怎样防止同一事故推倒重来

以“外部功能移出本期”为例。旧任务若按整段归属做排除，一句中“谁建设”和“本端该如何响应”可能一起被删。设计者先确定两个互不替代的结果，再检查下面这条已有链路。这里说明如何选择修订位置，例子和历史事故不写入插件。

| 在哪一步首次丢失 | 有权改哪里 | 其余部分怎样保持 |
|---|---|---|
| 同一段会议原话里已有两项决定，采用稿只保留一项 | 核 `meeting-read.md` 的实际安装件、角色和首个决定。已有逐观点规则时，先查是否读到了它，再决定是否替换原句 | 保留外部功能排除。不要在写作、施工和独核页各补同一条提醒 |
| 采用稿完整，蓝图将两个不同结论合为同一个待定 | 修 `blueprint/author.md` 指向的正式决定或职责，查原生质询是否能按来源分别发现 | 范围和行为分别进入对应目标。正文与施工从同一处取得，不让工程反读 Story |
| 蓝图正确，某个单元或一份稿件没收到 | 查对应 `design_refs`、实际作者签发、适用原件和权限，修丢失的那次交接 | 不扩大其他单元范围。单元缺工程责任与稿面漏写分别处理 |
| 已核对正确，再次局部复核时旧结论消失 | 查原生持有的已接收结论、本次签发范围和合并。先修收件方，再谈提示词 | 本轮回答只覆盖获派对象。未受影响的有效结论保留，被新依据推翻的不能沿用 |

**设计和执行的交界。** 设计者在现有方案中写出一个真实输入、原偏差、期望新结果、不可破坏的相邻结果、最早负责位置和能区分两者的证据。实现者可以换内部算法与措辞。如果会改掉既定行为、写权、接口或验收范围，只将该处分歧交回。评审时用同一输入追到下游。不要在项目文件、需求方案、提示词里重复维护完整问题清单。

### 什么情况下结束修订

同一份稿件或候选已经满足正式结果，只有偏好性措辞建议时，记录建议并结束，不为追求“无建议”自动改稿重派。新证据指明实质缺陷、真实用户提出变化，或者改动改变了原有判词的适用依据，才修受影响部分。若接连返修在不同位置暴露同一原因，回到最早共同决定重新定位。若相同输入下只是模型有时做对、有时做错，先按[稳定性评价](DevOps评价标准.md#怎样判断局部优化是否稳定)分开记录，不能继续叠加全局补丁。

## 方案确认前

确认前用[架构](DevOps能力与架构全景.md)核归属，用[目标](DevOps设计目标.md)和[标准](DevOps评价标准.md)核效果。沿上面一条实际路径核可行性，说明被替代实现和旧调用怎样退出、哪些事实仍缺验证。只阻断确实依赖缺口的工作。
