# 部件设计 · 知识要求（设计作者）

读者：按 `/component-design` 写蓝图的设计作者。直接作者在目标工程 `framework/harness` 运行 `npm run check:component-blueprint -- --project-root "<宿主根>" --blueprint "<id>" --prepare-design`（按实际来源重复传 `--requirement-source` / `--material-source`）；受管调用直接读取原生签发的 `extension_preparation`。独立补查知识时运行：

```
node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <工程根> --blueprint <蓝图 id> --action discovery --audience author
node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <工程根> --blueprint <蓝图 id> --action design --audience author
```

## 共同设计要讲清的关系

蓝图是共同设计的唯一权威，Story、施工单位与设计参考投影都从这里取；业务评审与历史意见由 Story 与原件承担，不在这张表里另立消费者。**工作顺序：先按目标知识 manifest 取得实际命中条目、适用条件、工程事实与模式 → 核实际采用原件、`doc-refresh.md` 材料决定及最新有效答复 → 「沿真实操作从触发走到用户可见结果和最终权威。逐个找出改变状态的一方。分别说清允许什么、什么会使结果更坏、谁能恢复，以及验收如何观察。遇到当期结果有两种合法解释时，说明各自依据、会改变谁的动作，请当前有权者裁决。」 → 写到对应设计对象及共同验收 → 送当前候选质询。** 动笔前从采用原件正向查对本端行为，写完从设计反查每项承诺由哪句原话承担；同一义务挂到现有原生流程、关系、契约或决定地址。准入之前逐类核：

- **目标与规则**：业务目标（量化指标、配额、时限）与关键规则写进承担它的设计对象或原生决定，沿「触发 → 实体／参数 → 负责方 → 结果 → 恢复 → 验收」落实，读者不翻原件也读得到数值与条件；来源指针只说明出处。
- **跨方状态与认知边界**：对跨方动作写清触发条件、已发生的副作用、谁先知道哪种结果、本端展示与可操作/禁止动作范围、谁负责如何恢复，以及何种权威证据证明原请求已终结，再安排共同验收覆盖各承担者。**外部执行与本端展示/限制可同时成立**：外部负责后续补偿或补写，不免除本端在途展示、禁止重复下单/重试与可观测恢复义务。
- **四类结果与恢复**：明确区分**正常受限**、**明确失败**、**已产生部分副作用**与**请求结果未知**。**现态不能证明某次在途写已结束**：未知态遇到无法证明原请求终结的“查无记录”仍保留未决；只有当前请求、主体、对象、参数与真实幂等协议同时满足时，恢复才可复用原键（丢了原身份的是新请求）。没有查询、回调或幂等约定时，由设计保留条件、责任人与当期影响，不为画完整流程发明端口，也不把示例号或模拟串登记成项目事实。可选原因字段缺失不能反转必填布尔判据。
- **数据的生产与消费**：页面或下游用到的每个字段写清生产者、到达接口或事件与消费者；入口 → 身份 → 列表或详情 → 字段链断裂处登记缺口，不把接口或字段名存在当作链路成立。
- **未定与冲突**：分别标明**已定**、**已决排除**（附权属与原话出处）、**临时授权**（写明原话、对象与期限）、**模拟边界**（仅用于局部验证，不能证明真实端到端可达）与**实质未决**（保蓝图 gap、负责方与解锁条件）。已有有效裁决直接继承；在首次成文前遇原件口径冲突或须有权人裁决时，先按原件查明有权方并集中问一次：**「当前哪一步存在两种不同结果，各有什么依据，决定会改变谁的动作？」** 有权答复按原会话原话、出处与适用范围直接落进蓝图权威字段 `decisions_and_gaps.decisions` / `gaps` 与原答出处 `provenance`，再更新蓝图、图与验收（`story-cli decide` 仅回答 `state.json` 中激活的 `pending_question`，不用于 S3 蓝图质询或原件冲突；明确外部待定只限受影响动作；已知事实、研发取舍直接处理，不得默认选边或留待下游首次交接重问）。
- **工程现状与外部依赖**：**先查工程已声明什么、真实入口能做什么，再按当前场景选择。**已声明依赖、可调用入口与已有业务封装逐项查实，不以“不新增依赖”笼统否决现有能力；本部件新写代码、页面、内部登记与取号归工程落实，外部不足或只能模拟而影响验收的登记承载缺口并写明负责方与解除条件；**拒绝把调用示例当作真实授权**。
- **统计与结算设计**：**指标仅源于 PRD/SR/SE 或有权业务裁决，项目规约给适用方法。** 每项埋点明细（`story_details` `kind: event`）正文先写清所数对象、分子与分母（适用时）、统计窗口、排除条件、终态权威与取数责任，再写端侧所知阶段事件、触发/结果分支、产生位置，以及尝试去重与迟到/跨日归属方案，具体事件表头与列集由当前激活的项目上报知识决定（不固定机制列名；合法纯外部取数写清归属与条件，无本端点位不硬造表）；点位名按真实项目登记，搜实有封装、方法与语义后才认“已有”，无则注明新增与登记负责方。结果远端才知道时同时写本端可观测性、所缺关联/终态资料及外部承担方；无依据比率保持待定。`evidence_refs` 写可解析的蓝图设计对象地址承担归属（材料出处写在正文或 provenance，不用自然语言标签冒充归属）；部分待定时已定点位仍用 `kind: event` 关联承担对象与实际 gap，标明待定部分及解锁条件；施工单位 Plan 落实具体事件编号、登记文件、上报方法、允许字段白名单与失败隔离。
- **人读图与阅读导引**：时序与角色图由原生按蓝图的步骤与同名派生结论生成；送审前由 `review --prepare` 生成的同版评审投影确认流程步骤、参与方、先后、责任边及 `generated_graphs` 均能实际读出（不把空流程标题或手拼指纹带进质询，指纹由准备/准入链路自动计算）。`review_summary.reader_guide` 若已写出，修订设计后须同步刷新其 `source_digest` 与章节指向，缺失时按设计字段展示；有预检阻断先修蓝图，不在无有效报告时重派或未准入就进入成文。
- **跨视图一致**：同一业务边界、已决排除与未决条件在需求条目、视图节点、`contracts`、`acceptance` 与 `decisions_and_gaps` 中须指向同一口径；收到质询阻断时先核清触发条件、证据与实际业务后果，从最早承担决定改起并同步所有受影响对象，不止步于单行改字。

## 知识怎样进蓝图

- **项目事实**：设计用到的现有模块、能力、字段与上报渠道，按事实原文写进来源发现的事实，保留出处；缺的事实写明向谁取得。
  现状怎么取、结论怎么写见 `<ext>/devops/base/skills/story/reference/evidence-rules.md`，来源发现之前读。
- **规约**：每份规约是一个域。与本需求相关的域逐条判断：适用的写明落在哪个设计对象上，不适用的写出使它不适用的需求条件；整域都碰不到写一条域级的不涉及与理由。有争议、要豁免或定不下来的，登记成原生决定或缺口（豁免要有真实授权、理由与补偿），条目指向它。
- **设计模式**：单元怎么切、信号从哪来按 `<ext>/devops/base/skills/story/reference/knowledge/protocol.md`「设计模式」。只在业务单元出现了这个模式的候选信号时判断：选中写条件与理由，并在承担每个角色的设计对象上写角色；有信号却不用写反证；没有候选信号的模式不判。
- **判断的来源**：你依据材料作出的判断保持推断来源；人签过的裁决引用人的原话与记录位置。
- **设计对象的出处**：设计对象的 `provenance.source_ref` 指它所依据的登记材料、`doc-refresh.md` 决定、有效人答或工程文件；本次授权内形成的设计记录放在蓝图目录（`blueprint/`）下，设计对象可以引它。承载 typed 内容、被原生要求设计权威的那个对象，按真实依据声明 `evidence_strength`，其余对象保持原来的来源与强度；设计对象之间的关系写成原生的 design_refs、关系与决定。外部接口与上游保证仍以原件和负责方确认为准。**外部负责建设但对本端输入、校验、状态、时序或失败处理施加约束的条件，不得因建设在外部就丢弃，须写入受影响本端设计对象与共同验收**。对影响交互或界面行为的每个已采用 UX 原型，按具体出处 `source_id@version + 叶子路径` 与 `doc-refresh.md` 材料决定核定采用或排除后绑定到实际承担它的具体设计对象（将该原件路径写入对象 `provenance.source_ref`，同一文件用于多处操作时由对应设计对象邻文说明各次含义，并在多原件场景下通过 `current_scope_items` 与 `requirement_traceability` 精确映射到对应节点/关系；共享原型可对应多个具体对象，同一对象亦可承接多个原件）；禁止仅在材料库标为采用却只笼统挂在总览根节点或无设计对象承接，禁止跨出处按摘要推断适用性，也不得把明确排除或不适用库存图片转为需求项。
- **施工义务**：适用的规约落到真正承担它的设计对象或契约实体上；每个施工单位的契约再把它承担的义务写到实体上，知识正文留在知识文件里。设计覆盖实际要改的每个业务与宿主模块；在宿主模块里只加一条路由或入口也是改动，写进改动边界。

来源发现阶段已成立的判断直接承接到设计，设计中出现新的对象时回到知识任务核一遍相关知识。
蓝图里某类对象（埋点、配置、数据策略）还空着，要按业务材料与适用知识判断：本需求涉及就在蓝图设计它，确实不涉及写出本需求的具体条件。登记了缺口的义务仍要在设计里表达受影响的路径，缺口说明的是外部未决，当前阶段能设计的部分照常设计。
准入之前双向核来源（知识任务第 1 块列出候选采用的每份原件）：先逐份读原件，条件、行为、边界、异常与责任各找到承担它的设计对象，没有承担者的落实成对象或登记原生缺口，没有验收编号不是略过的理由；再逐个设计对象回原件、工程事实与人签核出处，材料事实、人签与你的推断分开——**已决排除与未决待定必须分列**，仍未决的写成未决、不写成定案。`AR/story-src/.positioning.json` 等定位侧车仅作范围定位线索。

## 知识在蓝图里的写法

形态以 `<ext>/devops/base/skills/story/contracts/knowledge-application.schema.json` 为准。

**知识输入身份**：知识任务第 3 块给出这一轮的 `knowledge_context`，原样写进 `discovery.inputs.knowledge_context`。它记设计收到的是哪一版知识；知识之后增删或改了，重取任务，核受影响的事实与设计对象，原生修订后换成新的一份。

**适用性写成原生事实**（`discovery.facts`），一份知识一条，`provenance.source_ref` 指知识文件：

```yaml
- fact_id: knowledge-retention
  subject: knowledge:retention
  value:
    knowledge_kind: constraints
    items:
      - {unit: RET-01, outcome: applied, rationale: 本需求在处理过程中保存临时记录，处理完成后清除, target_refs: [view:logical/node:record-store]}
      - {units: [RET-02, RET-04], outcome: not_applicable, rationale: 本需求不导出也不跨端同步记录}
      - {unit: RET-03, outcome: pending, rationale: 保留期限等运营定, target_refs: [view:logical/node:record-store, decision:retention-period]}
  provenance: {source_kind: knowledge, source_ref: <ext>/devops/knowledge/constraints/<规约文件>.md, observed_at: 2026-10-30T08:00:00Z, evidence_strength: inferred, extraction_method: read_and_apply}
- fact_id: knowledge-export
  subject: knowledge:export
  value: {knowledge_kind: constraints, outcome: not_applicable, rationale: 本需求没有任何对外导出}
  provenance: {source_kind: knowledge, source_ref: <ext>/devops/knowledge/constraints/<另一份规约>.md, observed_at: 2026-10-30T08:00:00Z, evidence_strength: inferred, extraction_method: read_and_apply}
- fact_id: knowledge-branching
  subject: knowledge:branching
  value: {knowledge_kind: patterns, outcome: selected, rationale: 刷新有三条以上互斥分支，各分支的前置检查不同}
  provenance: {source_kind: knowledge, source_ref: <ext>/devops/knowledge/design-patterns/<模式文件>.md, observed_at: 2026-10-30T08:00:00Z, evidence_strength: inferred, extraction_method: read_and_apply}
```

- 相关域的 `items` 覆盖这份规约的每条：`applied` 的 `target_refs` 列承担它的设计对象地址；`not_applicable` 的理由写本需求哪个条件不成立，同一域内多条因同一事实不适用时可用互斥组项 `{units: [...], outcome: not_applicable, rationale: ...}`（省略 `target_refs` 或写 `[]`，不可与单项 `unit` 混写、不可重复或遮蔽例外）；`pending` 指向登记它的原生决定或缺口，已知受影响的设计对象一并列上——施工单位按设计对象接收它；只列决定或缺口表示承担对象还没定，每个施工单位都收到它去核。`rationale` 写本需求的具体事实，不抄规约原文。
- 用到的项目事实照常写成事实，`provenance.source_ref` 指事实文件（用到某一面或某一篇写 `#<面名>`）。

**义务与角色写在承担它的设计对象上**：

```yaml
nodes:
  - node_id: record-store
    must:
      - {text: 处理完成后清除临时记录, source_ref: "<ext>/devops/knowledge/constraints/<规约文件>.md#RET-01", verify: ut}
    pattern_roles:
      - {pattern_ref: <ext>/devops/knowledge/design-patterns/<模式文件>.md, role: 协调者}
```

`must.source_ref` 指适用的那一条规约条目，`text` 写这个对象在本需求里具体做什么，`verify` 按规约声明的执行体定；`pattern_roles.role` 取模式声明的角色。

- 适用条目与义务两头对上：条目 `target_refs` 里的每个设计对象都写出自这一条的 `must`，挂 `must` 的对象都列在那一条的 `target_refs` 里。处置以「（评审动作）」开头的条目由评审承接，不写 `must`。
- 承担者是做这件事的节点、运行数据流、关系或契约；整份蓝图、整个视图只划范围，不承担义务与角色。
- 选中的模式，它在 frontmatter `roles` 里声明的每个角色都要有承担者，`optional_roles` 按需求用；角色可以分在不同施工单位的设计对象上，各单位承接落在自己设计引用内的那些。
- **共同验收**：适用条目要求的可观察行为，在承担它的设计对象上写成原生验收（`acceptance.criteria` / `boundaries`），`knowledge_refs` 列与 `must.source_ref` 同一条目引用；验收要能观察、能判断，并覆盖这条义务的全部实际承担者。共享义务可以在共同承担的契约或节点上写一次验收，由实际引用它的施工单位取得，不按节点复制；依赖闭包不等于某个施工单位的施工责任，别把别处承担的事写成它的本责。统计指标、事件与资源义务一样在质询之前写成对象上的验收、`must` 与真实的事件明细。零 CU、只交业务送审的同样以这份共同验收为准：Story 只取它写的可观察结果，不临时补技术设计；实际施工单位复用共同验收，只做有据的局部细化。A 调用 B 时，B 自己的义务留在 B，A 要满足的调用条件写在 A 的 `must` 与验收上。

## 局部写操作四态（`operation_outcomes`）

有外部或持久化写副作用的操作，按真实权威只在一个稳定 owner 上登记 `operation_outcomes[]`（无写副作用可不写）：

| 写操作情形 | 唯一挂载位置与定位 |
|---|---|
| 有原生外部 wire DTO 的跨边界写入 | `contracts[i].operation_outcomes`，以 `contract:<id>` + `operation_id` 定位；`contracts[i].operation` 与权威 DTO 原样比对 |
| 原生触发成立且已有 runtime flow mutation | `design_views[runtime].runtime_data_flows[i].mutations[j].operation_outcomes`，以 `view:runtime/flow:<id>` + `mutation_id` 定位 |
| 无外部 DTO、无需 runtime flow 的本端持久化写 | `decisions_and_gaps.decisions[i].operation_outcomes`，单数 `target_ref` 指实际责任节点 `view:<v>/node:<n>` |

每项含 `{operation_id, source_refs[], authority_ref, outcomes[]}`；`outcomes` 须显式列齐 `success`、`rejected`、`partial_side_effect`、`unknown_timeout` 四种唯一 `kind` 与 `applicability`（`applies` / `not_applicable`）。**证实为外部契约写入的必须挂 `contracts[].operation_outcomes`，不得错挂到 `runtime_data_flows[].mutations[].operation_outcomes`；只有 `authority_ref` 时不能推定存在外部写入或替代指定 owner；无副作用读取保持可用。**适用分支必填 `visible_result`、`allowed_actions[]`、`forbidden_actions[]`、`recovery_owner`、`authority_source`，禁止动作与允许动作及验收要求互斥；外部未定标明 `open_decision` / `gap` 并只承诺本端动作。

## 原生字段放不下的精确内容

已形成的设计对象（节点、运行数据流、契约）里，原生字段有等价位置的写在原生字段；原生字段表达不了的精确内容——数据的有效期与清理、配置项取值、埋点统计口径与点位、专项设计——写进蓝图顶层的 `story_details`，经原生修订生效：

```yaml
story_details:
  - {id: detail-<稳定标识>, kind: data_policy, title: <条目标题>, body: "<Markdown：仅按原文或已核事实写精确值、来源、关系与业务语义>", evidence_refs: ["<所属设计对象稳定地址与依据>"]}
```

`kind` 按内容取 `data_policy`、`configuration`、`event` 或 `special_design`（上例以 `data_policy` 示范）。

原生字段已经表达的不重复写进 `body`。埋点（`event`）一项明细是一个指标：`title` 写指标名，`evidence_refs` 写承担它的可解析蓝图设计对象地址，`body` 按 PRD/SE 与激活的上报知识写定义、分子与分母（适用时）、观察窗口、结算时机、取数方、随事件带什么、去重责任及具体事件口径，具体列表字段与表头由当前激活的项目知识决定（合法纯外部取数写清归属与条件，无本端点位不硬造表）；外部待定单列，已定义务仍落位。没有统计需求、也没有适用的上报义务时不写埋点明细。配置与埋点投进 Story 附录；数据策略与专项设计由成文作者按读者要回答的问题组织，精确值、来源、关系与业务语义与这里一致。还没形成施工值的写明由哪个阶段定。

## 端云接口的转写与独立质询
SE 文档里的接口设计格式不固定：读懂采用的 SR 原文，转写成 `blueprint/contracts/se-interfaces.yaml`，本部件的字段映射写同目录 `mappings.yaml`，蓝图契约用 `source_ref` 指向它们。来源包括采用的 SR 原文和接口负责方有记录的逐项确认；来源没给的登记缺口。转写的权威来自原文，映射是本部件的设计，蓝图是共同设计；三者对不上时先回原文判哪一侧错，再改错的那一侧。写法与改法见 `<ext>/devops/base/skills/story/reference/evidence-rules.md`「5. 端云接口转写成契约来源」。候选写好后交主执行者派独立质询，按质询回复修订；登记质询时原回答与你的修订分开写，改了设计内容的交质询方复核修后对象。

**质询处置分界**：确属外部责任方尚未提供的接口、平台封装或云端能力，且蓝图已标清缺什么、责任方是谁、解锁哪一步及本端受限态保护动作的，记为 `open_decision`（允许带缺口进入 Story 业务送审）；本端材料已给或本端职责内可定的核心流程缺失、写操作四态（明确成功 / 明确拒绝 / 部分副作用 / 结果未知与恢复者）混同、指标分子分母偷换或前后矛盾，一律记为 `blocker`（成文前必须修回蓝图并复核清零）。
