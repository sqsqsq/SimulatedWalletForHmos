# Story Extension 2.x 完整介绍

> **历史说明。** 这里保留原稿当时的入口与操作。请从[目标全景](../project/DevOps能力与架构全景.md)核当前职责，从[版本规划](../spec/版本规划.md)查实际进展。不要照本页的旧交付菜单或阶段命令启动新版需求。

**结论与基线速览**

Story Extension 2.x 是构建于 **AgentMaison Framework 3.1**（通用 AI 研发阶段引擎）之上的需求扩展套件。它将业务需求收敛为“蓝图单源设计、十章 Story 叙事、按授权施工”流水线，分离通用机制、环境适配与业务知识，对底座保持零本地补丁。

本文介绍 2.x 的产品架构与交付流程。正式发布、验收候选与后续安排以[版本规划](../spec/版本规划.md)为准。

---

## 1. 产品定位与设计理念

### 1.1 核心痛点与交付范式

| 维度 | 传统手工交付 | Story Extension 2.x 范式 |
|---|---|---|
| 设计与叙事真源 | 需求、设计、代码与用例各自割裂，口径易漂移 | • 蓝图单源定设计<br>• 十章 Story 单向投影 |
| 规约与知识落地 | 评审会人工凭记忆口头核对 | • 动作前自动注入知识<br>• 义务绑定至设计实体 |
| 人类介入方式 | 频繁开会裁决与手写模板 | • 只在真值表停等拍板<br>• 门禁报错由模型自修 |
| 底座定制策略 | 修改底层脚本打本地补丁 | • 零本地补丁<br>• 仅通过公共扩展点挂载 |

### 1.2 四项核心设计理念

```mermaid
flowchart LR
  P1["唯一真源与单向投影<br/>Blueprint → AR/story.md"] --> R["需求承诺零分裂"]
  P2["模型与脚本能力分工<br/>AI 判语义 · 脚本守门禁"] --> R
  P3["项目知识绑定实体义务<br/>must 与 pattern_roles 落地"] --> R
  P4["对底座零本地补丁<br/>仅挂公共 hooks 与 overlays"] --> R
```

- **唯一设计真源与单向投影**：需求设计只在蓝图定案，面向业务评审的 `AR/story.md` 严禁跳过蓝图修改承诺。
- **AI 判语义与脚本守门禁**：模型负责业务判断、冲突调和与写作，脚本负责状态机、路径校验与数据转换。
- **项目知识强绑定实体**：知识不仅在文档声明适用，还必须把规约义务与模式角色写进承担它的设计与施工实体。
- **零本地补丁约束**：底层通用能力缺陷交回底座维护者修复，扩展层不复制影子调度器。

---

## 2. 底座协同与扩展边界

### 2.1 分层架构与扩展接点

```mermaid
flowchart TB
  subgraph FW["AgentMaison Framework 3.1（通用底座与裁定方）"]
    F1["蓝图设计与独立质询：component-design + 原生质询与修订复核"]
    F2["六阶段引擎与裁定权：spec/plan/coding/review/ut/testing 门禁、裁定与阻断"]
    F3["宿主桥物化与官方独立验证器：framework-init + harness-runner.ts"]
  end

  subgraph EXT["Story Extension 2.x（需求材料、业务成文与知识供给层）"]
    E1["命令编排：/story init · archive · restore · update · adapt · stats · feedback"]
    E2["业务成文与独审：材料确认 → 按授权入蓝图 → 十章 Story 叙事与独立成文审查"]
    E3["知识供给：story-knowledge 动作前送达项目事实、规约与模式依据（不重复裁定六阶段）"]
  end

  subgraph PRJ["目标业务工程（消费仓私有空间）"]
    P1["业务知识：&lt;ext&gt;/devops/knowledge/ 与业务知识清单"]
    P2["环境适配：&lt;ext&gt;/devops/adapters/（scripts & skills）"]
    P3["工程产出：doc/features/ 需求区、业务源码与 doc/usage.json"]
  end

  FW <-->|"插件 manifest.yaml · bindings · phase_rules_overlays"| EXT
  EXT -->|"按清单启停、次序和 applies_when 装载"| P1
  EXT -->|"渲染命令行调用，读取 JSON 回执"| P2
  P2 -->|"取材与归档回流"| P3
```

- **测试宿主隔离参数**：测试运行器仅在启动测试宿主时通过命令行参数禁用 `goal-mode`，该配置不进入业务工程。

### 2.2 职责边界与红线

| 层级 | 负责职责 | 明确不负责 | 变更归属 |
|---|---|---|---|
| **Framework 3.1** | • 通用阶段状态机调度<br>• 宿主桥物化与编码惯例<br>• 独立验证器执行引擎 | • 需求系统拉取与归档<br>• 业务十章叙事合同<br>• 项目三类业务知识 | 必须回上游底座仓库修改 |
| **Story Extension** | • 需求生命周期与停等门<br>• 蓝图与十章 Story 投影<br>• 知识按阶段自动注入 | • 复制影子阶段引擎<br>• 硬编码业务模块专名<br>• 修改业务工程源代码 | 在扩展通用包源码迭代 |
| **目标业务工程** | • 维护三类项目业务知识<br>• 维护环境脚本与反馈接口<br>• 业务代码与用例实现 | • 手改通用机制脚本<br>• 手工修改生成的宿主跳板 | 由业务仓维护团队自主维护 |

---

## 3. 内部架构与功能全景

### 3.1 核心包模块架构

```mermaid
flowchart LR
  subgraph BASE["&lt;ext&gt;/devops/（插件声明与机制）"]
    M["manifest.yaml（2.0 插件清单）<br/>声明 /story · 阶段 bindings · overlays"]
    S["base/skills/<br/>story · story-adaptation<br/>story-knowledge · story-stats"]
    H["base/hooks/<br/>blueprint + 六阶段 author/post_check<br/>shared/*（knowledge-task · gate · story-view）"]
    R["base/rules/<br/>六阶段 *.overlay.yaml<br/>story-reader-rules.yaml"]
  end

  subgraph ADP["&lt;ext&gt;/devops/adapters/（环境对接）"]
    AS["scripts/story.js · scripts/token.js<br/>取材、归档与恢复"]
    AK["skills/feedback/SKILL.md"]
  end

  subgraph KNW["&lt;ext&gt;/devops/knowledge/（业务知识库）"]
    KF["facts/ · constraints/ · design-patterns/"]
  end

  M -->|"注册阶段前置知识与检查"| H
  M -->|"挂载阶段规则覆盖"| R
  S -->|"渲染命令行由模型执行"| AS
  S -->|"薄路由透传问题原话"| AK
  H -->|"读取清单按需装配"| KNW
```

- **环境对接**：内网发行方维护需求系统及反馈对接。外网 Demo 使用独立的测试替身，[1.9.5 对接模块清单](内网adapters架构描述.md)仅供历史追溯。

### 3.2 命令入口与能力矩阵

| 命令入口 | 核心职责 | 适用场景 | 关键产出 |
|---|---|---|---|
| `/story init <单号>` | 起手取材、材料确认与推进 | 系统需求单或本地需求启动 | • `inbox/` 与 `materials.json`<br>• 蓝图、`AR/story.md` 与交付门 |
| `/story archive <AR>` | 校门禁并上传需求系统 | 系统需求单定稿送审归档 | • 远端正文与可选设计参考<br>• 读回校验与发布登记 |
| `/story restore <AR>` | 回退远端 Story 至上次覆盖前 | 归档后需撤销线上正文覆盖 | • 远端正文恢复并读回<br>• 差异报告（不动本地文件） |
| `/story update <单号>` | 承接新料、评审与新决定 | 评审退回或上游变更更新 | • `before/` 三方备份留底<br>• 蓝图与受影响 Story 段落 |
| `/story adapt` | 适配业务知识并核验环境对接 | 已安装插件后按需运行 | • `knowledge/manifest.yaml` 的启停清单、`adapted_for` 与 `reviewed_knowledge_digest`<br>• `.adapt/knowledge-review.md` 本机临时独审 |
| `/story stats` | 汇总需求耗时与提交统计 | 度量流程效率与遗漏缺口 | • 临时目录下的统计报告<br>• 依据 `doc/usage.json` 与 Git |
| `/story feedback [描述]` | 问题反馈薄导航入口 | 使用工具或底座遇到异常 | • 原话转交环境反馈 Skill<br>• 未配置时明示后直接结束 |
| `/story help` | 打印全部子命令速查表 | 快速检索可用入口 | • 标准化命令路由表 |

### 3.3 核心领域载体

| 载体 / 角色 | 物理位置与唯一职责 | 历史退出与核心红线 |
|---|---|---|
| **`Blueprint`（蓝图）** | `blueprint/component-blueprint.yaml`<br>• 共同设计、决定与待决真源 | 替代独立 `decisions.json` 决策账 |
| **`AR/story.md`（Story）** | `AR/story.md`（固定十章十号）<br>• 面向业务评审的唯一交付件 | 旧人类表态件 `AR/review.md` 已退出 |
| **`Knowledge`（知识）** | `<ext>/devops/knowledge/` 三类资产<br>• 跨模块事实、规约与模式 | 编码规范不入知识，归属底座惯例 |
| **`CU`（施工单位）** | 蓝图拆出的代码交付单元<br>• 走底座六阶段完成实现验证 | 纯业务送审需求允许零施工单位 |
| **人类（需求方/评审人）** | 仅在停等真值表节点拍板<br>• 确认材料、裁决冲突与选交付 | 退出范围切分与会议逐条表态关卡 |
| **作者与独立审查者** | 主作者与不共享上下文的独审<br>• 独审蓝图、Story 与六阶段产出 | 严禁父作者改写、截断或代签独审 |

---

## 4. 端到端需求流转

### 4.1 系统单与本地单链路

```mermaid
flowchart TD
  Start(["/story init &lt;编号&gt;"]) --> Branch{"单号前缀"}
  Branch -->|"AR 开头（系统单）"| Fetch["token.js → story.js fetch<br/>拉取 AR/SR/RR 正文进 inbox/"]
  Branch -->|"非 AR（本地单）"| Local["跳过鉴权与系统取材<br/>放入 inbox/ 或 upstream.md"]
  Fetch --> Mat["导入材料与初析"]
  Local --> Mat
  Mat --> Gate1["⏸ 材料关卡（material_scope）"]
  Gate1 --> BP["进入底座 component-design<br/>蓝图设计 + 独立质询"]
  BP --> AskQ{"存在阻断且用户<br/>有权回答的议题？"}
  AskQ -->|"是"| Gate2["⏸ 设计后必要问答"]
  AskQ -->|"否"| Write["十章骨架 story-build skeleton<br/>成文与独立读者审查"]
  Gate2 --> Write
  Write --> DGate{"交付门 check --deliver"}
  DGate -->|"起手已带后续授权"| Exec["按授权推进 CU 六阶段"]
  DGate -->|"未指定后续目标"| Gate3["⏸ 交付选择"]
  Gate3 -->|"送审（仅系统单）"| Arc["/story archive 上传并读回"]
  Gate3 -->|"进施工阶段"| Exec
  Arc -->|"评审意见 / 改稿 / 新料"| Upd["/story update &lt;编号&gt;"]
  Upd --> Merge["三方合并 → 先改蓝图 → 投影 Story"]
  Merge --> DGate
```

- **共用目录与十章合同**：系统单与本地单共用同一工作区目录与十章结构合同。
- **鉴权与终点差异**：系统单凭据由 `token.js` 或本地宿主配置读取（缺失时向用户索取，取材失败即停）；本地单无远端系统，止于仓内 Story 或施工阶段。

### 4.2 人工停等真值表

| 停等节点 | 触发条件与问法来源 | 允许裁决范围 |
|---|---|---|
| **查无此单** | 仅系统单取材失败时确认单号 | 核对并重填正确需求单号 |
| **材料关卡** | `init` 首轮必停；`update` 输入必停 | 确认补料缺口或按现有材料继续 |
| **设计后必要问答** | 质询回来存在权责冲突或边界变更 | 集中一次答复；第三方事项保蓝图待决 |
| **术语确认 / 视觉配置** | 蓝图发现未定术语或询问本机读图能力 | 确认术语登记或记录视觉模型配置 |
| **交付选择** | 过交付门且起手未声明后续目标 | 选送审、设计交接、方案、实现或暂缓 |
| **归档 / 恢复冲突** | 远端正文在拉取后被外部改写或超授权 | 展示远端差异后确认是否覆盖 |
| **更新互斥冲突** | `update` 三方合并出现同段互斥业务承诺 | 人工拍板调和或落蓝图待决项 |
| **首装盘点范围确认** | `/story adapt` 检测到知识库为空时 | 确认起步知识盘点取材边界 |

- **表外自修原则**：真值表之外的门禁报错或自查修稿均由模型按契约自动修复，不打断人工。

---

## 5. 业务叙事与视图切换

### 5.1 蓝图投影与十章契约

```mermaid
flowchart LR
  BP["Blueprint 唯一真源<br/>需求条目 · 对象 · 决定 · 埋点"] -->|"单向投影（禁反向篡改）"| SB["story-build skeleton<br/>十章骨架与来源绑定"]
  SB --> CH["1.背景 → 2.术语 → 3.范围 → 4.业务方案<br/>5.业务流程 → 6.功能说明 → 7.异常与恢复<br/>8.验收 → 9.交付与上线 → 10.附录"]
  CH -->|"正文规则"| P["主叙事零工程标识<br/>按判断选图 / 表 / 短段"]
  CH -->|"附录查阅"| A["精确接口 · 脱敏口径<br/>埋点表 · 规约 · 材料清单"]
```

- **不适用章节处理**：不适用章节保留章号并在原位说明依据，禁止删号或跳号。

### 5.2 增强视图与归档切换

```mermaid
flowchart LR
  MMD["AR/story-src/figures/&lt;ID&gt;.mmd<br/>正式图语义真源"] -->|"复杂分支布局与分区增强"| SVG["AR/figures/&lt;ID&gt;.svg<br/>同 ID 本地增强 SVG"]
  SVG -->|"figure-check.py + 独立读者核图"| CMD["切换视图.cmd（toggle）<br/>切换本地增强阅读视图"]
  CMD -->|"执行 /story archive"| ARC["临时切回 Mermaid 上传<br/>归档完毕恢复本地 SVG"]
```

- **图源唯一原则**：修改图意必须回改 `.mmd` 与对应业务依据，禁止从正文或 SVG 反向修改源。
- **独立视觉核查**：增强图须经独立读者在具备真实看图能力时对照原图核查；若执行体不具备看图能力则显式跳过识图并说明原因。

---

## 6. 项目知识行动闭环

### 6.1 三类知识与四步闭环

```mermaid
flowchart LR
  K["&lt;ext&gt;/devops/knowledge/<br/>manifest.yaml 的 entries<br/>path · enabled · 清单顺序"] -->|"knowledge-task.mjs"| BP["蓝图阶段<br/>判断适用性并写进 discovery.facts"]
  BP -->|"规约挂 must · 模式挂 pattern_roles"| SB["Story 阶段<br/>正文写影响 · 附录出规约表"]
  BP -->|"阶段 bindings 自动注入"| CU["CU 六阶段（spec→testing）<br/>按设计对象与施工契约实体落实"]
  CU -->|"post_check + pre_verifier"| EV["独立验证核对实际落点"]
```

- **拒绝无效声明表**：仅在蓝图或文档列出适用规范清单，而未将义务写进蓝图设计对象与施工契约实体的，判定为无效应用。

### 6.2 知识形态与落点矩阵

| 知识分类与路径 | 合法形态 | 核心作用 | 下游硬落点 |
|---|---|---|---|
| **项目事实** `facts/` | • `facts × facets`（分面）<br>• `facts × halves`（上下篇） | 描述仓库能力、入口与工程用法 | • 蓝图 `provenance.source_ref` 记面/篇<br>• 施工据此定位真实接口 |
| **项目规约** `constraints/` | `constraints × entries` | 定义红线、基线与建议条件条目 | • 蓝图逐条判适用或豁免<br>• 义务落实体 `must` 与 `knowledge_refs` |
| **设计模式** `design-patterns/` | `patterns × halves` | 约束跨模块协作角色与实现骨架 | • 蓝图选型并记理由<br>• 实体绑定 `pattern_roles` |

- **解析分派依据**：框架按 frontmatter 的 `kind × form` 四种合法形态自动分派解析器，不从正文猜结构。

### 6.3 运营指标追踪链

1. **指标定源**：蓝图从产品或系统设计输入明确需回答的业务问题、分子分母、时间窗口、结算时机与归属单位，禁止下游无据自造统计项。
2. **业务投影**：Story 正文交代业务观测结果，附录投影标准化**定义与点位表**。
3. **施工落地**：对应施工单位的 Plan 落实具体采集方法与验证；外部取数或本端不涉及须明写归属方。

---

## 7. 三方发行与增量合并

### 7.1 三方目录与首装适配

```mermaid
flowchart LR
  subgraph SRC["外网发行输入（来自 extensions/devops/）"]
    SBase["manifest.yaml + base/<br/>通用机制"]
  end

  subgraph INT["内网联合发行"]
    IBase["同源 manifest.yaml + base/"]
    IAdp["adapters/（内网维护）"]
  end

  subgraph PRJ["目标业务工程"]
    PBase["原生 /extension install<br/>登记插件并物化 /story"]
    PKnow["&lt;ext&gt;/devops/knowledge/<br/>业务知识及私有清单"]
    PAdapt["按需执行 /story adapt<br/>核知识与对接，完成后登记游标"]
  end

  SBase --> IBase
  IBase --> PBase
  IAdp --> PBase
  PBase --> PAdapt
  PAdapt --> PKnow
```

- **安装入口**：`<ext>` 由目标工程的 `framework.config.json` 中 `paths.extension_dir` 指定，缺省为 `doc/extensions`。目标工程首次接入 Framework 时运行 `/framework-init`，Framework 换版时使用其 UPDATE。仅安装或升级 DevOps 时，在已接入兼容 Framework 的工程中直接运行 `/extension install .extension-install/devops`，指向解包后的稳定目录。斜杠命令在宿主会话输入，维护脚本从相应工程根按当前 shell 的引号规则执行。
- **适配与首升**：原生安装启用后可使用 `/story`，需要适配时执行 `/story adapt`。首装空知识从目标仓盘点取证，经范围确认和独审后登记。旧布局首升先保护原知识与人工文件，依据现行方案处理旧清单和宿主桥，再由适配动作迁入新版知识位置。已适配知识按版本演进定向修订。

### 7.2 评审回流与三方合并

```mermaid
flowchart TD
  U["/story update &lt;编号&gt;"] --> Bak["备份三份活稿至 before/<br/>共同底稿 · 本地 Story · 评审回稿"]
  Bak --> Diff{"比较段落变更性质"}
  Diff -->|"异段文字润色（无冲突）"| Keep["双方修改原位保留<br/>严禁整章重生成覆盖"]
  Diff -->|"涉及范围/接口/验收承诺"| BP["先更新蓝图设计<br/>再单向投影受影响章节"]
  Diff -->|"同段互斥业务承诺"| Human["依据权威调和<br/>仍互斥则 ⏸ 交人裁决或记 gap"]
```

- **回滚与覆盖保护**：若对本轮更新结果不满意，可通过 `update --action restore` 退回开轮前备份快照；远端覆盖冲突未获授权前绝不覆写。

---

## 8. 验证体系与版本依据

### 8.1 三层质量证据边界

| 证据层 | 承担机制与测试套件 | 能证明什么 | 不能代替什么 |
|---|---|---|---|
| **1. 确定性门禁与离线测试** | • 运行门禁：`post_check.mjs`<br>• 构建核验：`story-build check`<br>• 适配核验：`adapt-scan.mjs --check`<br>• `assembly`、`handback`、`failure-modes` 与 `cli-tests` | • 文件布局与十章合同完整<br>• 材料 SHA 与 AST 依赖迁移<br>• 已覆盖的运行器回归与终点判断 | 不能证明模型读懂业务或设计正确 |
| **2. 独立语义审查** | • 蓝图独立质询<br>• Story 独立读者（含看图）<br>• 官方 `harness-runner.ts` 验证器 | • 业务叙事自洽与忠于原件<br>• 知识落实到实体 `must`/角色<br>• 图文与设计一致性 | 单一阶段通过不代表端到端成功 |
| **3. 隔离真实 CLI 实测** | • 隔离区跑指定宿主与模型<br>• 覆盖送审、`update` 与施工 Plan | • 真实模型端到端停等次数<br>• 真实耗时与增量闭环表现 | 外网模拟替身不代替内网真实系统 |

### 8.2 版本与验收依据

| 查询事项 | 记录内容 | 仓内依据 |
|---|---|---|
| **发布与候选** | 当前发布版、冻结候选、正式 CLI 验收进度和后续版本范围 | [版本规划](../spec/版本规划.md) |
| **Framework 与 DevOps 组合** | Framework 发布来源、被测集成身份、本地补丁状态和已装 DevOps 版本 | [Framework 发布清单](../../demo/framework/RELEASE-MANIFEST.json) · [被测 Framework 锁定配置](../../test/config/framework-under-test.json) · [Demo 插件清单](../../demo/doc/extensions/devops/manifest.yaml) |
| **内网实网与反馈服务联调** | 内网发行、实际需求系统与反馈接入由对应责任方验收 | [内外网共建方案](../project/2026-10-20-Maison共建讨论/08-Maison共建方案：谁做什么、东西怎么流转、怎么发版.md) |
