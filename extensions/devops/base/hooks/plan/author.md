# plan 阶段 · 扩展要求（写之前读这一页）

> **写前入口（三种进入方式；作者不自制卡）**：
> 先取本阶段原生派发所指的请求、已采用输入和义务，跟完续块，再按当前身份交本阶段实物与验收。
> 1. **经 Story 前台派发的 CU**：先核父运行与当前持有者，通过 `story-cli dispatch --feature <FID> --phase plan [--story-feature <AR>]` 取本次返回路径与 `<cu>/context/cu-obligations-plan.md`（及全部续块）。按当前 owner 的 `requested_results` / `required_outputs` 分流：仅当获准含 `spec.md` 双稿且尚无同源 fresh Spec 闭合或原生复用时先走 Spec；合法仅请求 Plan 时直接使用原生已解析的 typed 验收与设计输入，不强补 `spec.md`。已冻结直接读正式绑定（缺 `contracts.yaml`/`use-cases.yaml` 时从绑定设计跑 `prepare-blueprint-design.ts --phase plan` 而不重冻）；未准备候选按 `next_public_command` 走 `goal-mode-entry.ts --prepare-scope`，完整开发由 `--prepare-run --run-mode attended` 出生冻结，独立无 run 请求用 `knowledge-task.mjs --freeze-scope`。
> 2. **裸原生 CU（含合法无 Story 的 B7）**：直读本次原生绑定原件、当前 CU 原生验收与契约及设计来源；需动态汇集时调只读 `knowledge-task.mjs --project-root <根> --feature <FID> --action plan --read-obligations`（按实际「必读原件」读取，不改 usage 计时）。
> 3. **普通非 CU Feature**：直读当前原生请求、验收与契约，以及原生装配的 `knowledge_context`/`knowledge_facts` 正文与义务（不改 usage 计时）。
> Facts 1.1：`schema_version: "1.1"` 为字符串；互斥身份（Feature 用 `feature` + `frozen_scope_fingerprint`，run 用 `feature` + `run_id`）与 `established_by`（建基线或仅记本阶段 delta）直接读原生归属。

设计里的知识判断（CU 蓝图的适用性事实与设计对象上的角色；非 CU 维护 Feature 契约里的 `knowledge_facts`）由你落到契约实体上。
非 CU 维护 Feature 的契约同时记这一轮的知识输入身份：把当前生效的 `knowledge_context` 原样写在契约顶层。
下游不重做适用性与选型，它们读**实体上的 `must`** 与**实体上的 `pattern_roles`**——挂错或没挂，下游零注入。

## 一、读哪几样

| 来源 | 拿什么 |
|---|---|
| 阶段义务与当期短请求 | CU 读 `<cu>/context/cu-obligations-plan.md` 中所列的**当期短请求原件路径**与义务项（或裸原生 `--read-obligations` / 原生绑定）、关联 Story 摘要（有才有）、本单位承接规约与模式角色、完整 AC 条目，再按知识定位读命中原件；非 CU 读 `knowledge_facts` 与已送达知识正文 |
| 本施工单位的验收依据（原生 binding 或 resolved acceptance） | 按当前原生绑定读：仅当原生绑定为物理产物时读该绑定文件；原生派生时直接读原生 resolved acceptance / 义务摘要里的 AC 条目与绑定来源，磁盘残留旧文件不得取代当前 binding，**不虚构本地 `acceptance.yaml`** |
| 蓝图里本单位承担的设计对象与 `story_details` | 专项设计与精确明细（配置、埋点、数据策略）——落到承担它的方法与实体上；埋点明细（`kind: event`）在 plan.md「宿主扩展（可选）」的「埋点」小节用一张逐点表落实：表头维持独立的「统计点」「责任方法」两列，每个统计点每种结果一行，责任方法写契约里的「接口 class.方法 name」，其余列按激活的上报知识写出何时算一次（含尝试去重与迟到/跨日口径）、允许上报的隐私字段白名单（脱敏展示字段须独立核准，超出白名单不得上报）、上报失败隔离（抛错/超时/重投不改业务返回与用户态）、登记负责方、验证责任与有效验收编号（可引原生 resolved acceptance，缺失或无效回蓝图/Spec 补）；这一次没有 plan.md 时，上述内容写进承担它的方法 `description` 与有效验收条目。事件编号、登记文件与一次结算由本单位按上报知识定，工程里还没有登记文件就新建；只有编号须由他方分配而拿不到时，写明受影响的统计点并交设计负责方 |

关联 Story 的已定表达是讲给需求评审人的表达与已交付承诺，原生设计是施工权威：适用的表达可以复用；Story 与设计矛盾时按设计写并报出来，交回 Story 作者；承诺要变的交设计负责方。

## 二、设计要证明它履行得了需求

从每条实际业务关系出发定实体、接口、状态与验证方式，然后自核：前一步的输出够不够后一步用；恢复路径能不能找回它需要的输入；
展示用的值与业务身份能不能各自履职；所有约束能不能同时成立。**实体名字齐全不等于做得到**：说复用已有能力，要给出真实的定义与调用位置，
并核它确实承载本需求的业务对象、状态与数据——通用页面、文件或方法签名不算；入口、数据、状态、调用、返回、清理与验证逐项落到真实通路。
外部能力尚未就绪时，依据当前蓝图、有效验收、项目事实与适用规约，写清本期获准的实现、可用边界、缺口责任方和解锁条件。将本端已承诺且可达的分支落到契约实体和方案：说明触发条件、结果与可验证行为，按实际义务写清恢复、隔离或清理。实现引用须有工程依据。本 CU 承接统计点时，依激活知识把每种适用结果落实到实际构造、结算责任和验证。
仍开着的决定限制到的部分写成条件、标出议题，与它无关的已定部分照常设计。反向再看一遍：已经适用的业务步骤有没有漏掉该挂的义务。
改了共同边界、外部契约或设计取舍的，回 component-design 修订，不在 plan 里自行改写共同设计；收尾核 `plan.md` 与契约说的是同一套设计。

## 三、契约里怎么挂

**适用条目落成 `must`**，挂在真正做这件事的实体上，`source_ref` 指出自的规约条目：

```yaml
interfaces:
  - class: RecordStore
    file: src/main/ets/data/RecordStore.ets
    methods:
      - name: finishProcess
        must:
          - text: 处理完成时清除本次写入的临时记录
            source_ref: "<ext>/devops/knowledge/constraints/<规约文件>.md#RET-01"
            verify: ut
```

- `must` 只挂五处：`data_models[].fields[]`、`interfaces[].methods[]`、`components[]` 及其 `state[]`、`resource_keys.<模块>.<分类>[]` 的资源条目。`files` 是预测的实现文件（路径字符串）：给实现定位的线索，不是写授权，实现落到别的文件照样成立；它不承载义务。
- `source_ref` 照抄适用规约判断列的条目引用（`<知识文件>#<编号>`）；`text` 写本次要落实成什么，不复述规约原文；不是某条规约要求的业务规则写在实体自己的描述里，不挂 `must`。
- `verify` 按规约声明的执行体定：含「实机」写 `ut` / `device` / `both`；只有「模型」（或加「构建」）写 `review`；「人工」不挂 `must`。
- **选中模式的角色**写在真实承担它的 `components` / `interfaces` / `data_models` 实体上：`pattern_roles: [{pattern_ref, role}]`，
  `pattern_ref` 照抄选中模式的引用路径，`role` 取蓝图里落在本单位的角色，实现文件取实体自己的 `file`。
- 设计用到的每个方法都在 `interfaces[].methods[]` 声明；实体按原生身份认——接口是 `class`，方法、字段、状态、数据模型与组件是 `name`，义务与角色地址如 `interfaces.RecordStore.finishProcess`；`use-cases.yaml` 只引用契约里声明过的方法与 `acceptance.yaml` 或原生 resolved acceptance 里存在的验收编号。

## 四、宿主扩展章怎么写

仅当原生 `required_outputs` 要求交付 `plan.md` 时（typed-only 不补写，承接仍在契约里），按**依据三态**处理「宿主扩展（可选）」章：
1. **确有适用规约、选中模式或本 CU 统计点**：**必须写该章及对应小节（缺章/缺节即错）**，不得写成“是否新开发宿主适配”；
2. **有效依据齐全且已确认确无上述义务**：允许省略该章（若已写仍核结构与合法引用）；
3. **配置、知识或统计投影未解析**：保留实因与未执行项、已知义务照核，不得以空集合当确无义务省略。

从原生 resolved acceptance、实体 `must`/角色和承担点位出发写清下表（别章已完整表述的可准确指回，不涉及的项不建空小节）：

| 小节 | 写什么 | 从哪取 |
|---|---|---|
| 项目知识复用 | 每类新增能力复用了哪个真实入口、做什么、替换边界或未复用理由 | 工程事实与实现设计 |
| 规约落实到实体 | 每条适用规约落实成什么、承担实体、对应有效验收编号与验证责任 | 契约 `must` 与有效验收 |
| 设计模式选型与角色 | 选中模式的角色、承担实体与协作；不选或不承担的说明 | 蓝图模式事实、`pattern_roles` |
| 埋点 | 按指标组织的逐点表（见第一节）、尝试/结算/登记承担者；无本端点位时写清外部结算方、条件与未决边界，遇未解析对象指出对应明细 | 蓝图埋点明细与上报知识 |

- **施工深度贯通例（接续 Spec 同承诺）**：复用工程既有 `SyncClient.submit`，缺「按键查终态」接口列缺口交网关负责方；拟建 `SyncCoordinator.commit`（挂 `must`）与 `DraftStore.savePending/clear` 按状态机角色协作管理草稿；参数/开关校验失败在提交前一步可知，端云超时在查证回执一步可知，分别按契约实体与验收编号核单测和失败恢复。

## 五、跑哪条命令

入口与冻结顺序按页首及本 CU 短请求/义务卡。正式绑定就绪后：
`cd framework/harness && npx ts-node harness-runner.ts --phase plan --feature <Feature id>`（按原生 NEXT 跑 `--execute-verifier` 后，再跑 `harness-runner.ts --sync-closure --phase plan --feature <Feature id>` 收口并核 `disposition`）。写完通读 `plan.md` 与契约，找错字、乱码与两处不一致；针对 verifier 的修改分类记入 `plan/notes.md`。
写 plan 时发现 spec 的现状结论与仓不符：先修正 spec 再继续 plan，不在 plan 里另写一套现状。

## 六、门禁会拦什么

- `must` 挂在实体顶层、允许之外的集合或 `files` 上；`resource_keys` 不是「模块 → 分类 → 资源列表」的两层结构。
- `must.source_ref` 缺失或不是激活规约的条目；`must.text` 缺失；`verify` 不是四个取值之一或与执行体不符；义务出自的条目不是本单位承接的适用条目。
- 本单位承接的适用条目在契约里没有实体扛着。
- `pattern_roles` 的模式不是激活模式、角色不是模式声明的、模式不是本单位承接的选中模式，或角色在蓝图里由别的施工单位承担；本单位承担的角色没有实体承担。
- 设计里的知识判断本身有缺口（相关域漏判、知识输入已变、落点失效）：交设计负责方。
- 蓝图埋点明细里的统计点在逐点表里没有行；含显式「结果」列却留空、结果行没写责任方法，或它不是契约声明的方法。
- 按 `required_outputs` 交付 `plan.md` 时：按第四节三态分流（确有义务却缺章或缺小节即阻断，未解析项保留实因与前置）；规约小节写到设计没判断过的编号；逐点表不在「埋点」小节里。
- 同 subject 的 `maison-verifier-result:v1` 首报不可被换内容覆盖（C08）；通用用例验收结构、章节格式与阶段阻断归 Maison 原生 `check-receipt` 与 `--sync-closure` 核验。
