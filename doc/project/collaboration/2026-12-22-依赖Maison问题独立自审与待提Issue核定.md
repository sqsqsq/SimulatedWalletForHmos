> [!WARNING]
> **[已废弃 · `f9d1757f` 时点历史自审底稿]** 其中 M-1(#6)、M-4①(#7) 已在 `b0396522` 修复同步，M-2 拟稿 B 已撤回，M-4“5 个模块可自退”已被终审修正。**严禁继续引用本页结论**；唯一现行状态查 [Maison契约与问题台账](Maison契约与问题台账.md) 与 [历史归档](Maison契约与问题历史归档.md)。

# 依赖 Maison 问题独立自审与待提 Issue 核定清单

> **状态与权限边界**：本地独立定稿与严苛自审（核验基线：`Br_release_3.1.0@f9d1757f` / `demo/framework`，对照 [Maison Issue 协作规程](Maison-Issue协作.md)）。**未经用户逐条确认并明确授权，绝不向远端 `sqsqsq/agent-maison` 创建或评论任何 Issue。**

---

## 一、严苛自审总表：哪些真是 Maison 缺陷，哪些是能力请求，哪些应自审撤回？

把本轮 RC.8 全流程推演、联验回交与历史协作草稿中**全部 7 项曾疑涉 Maison 的事项**放在宿主源码下逐一反证后，结论非常明确：
- **真正的 Maison 实现缺陷（Bug）只有 1 项（`M-1`）**；
- **非宿主缺陷、但属于公开扩展协议能力边界的咨询／增强请求有 2 项（`M-2` 建议提、`M-4` 可选提）**；
- **已提且主体代码已落地的既有议题 1 项（`Issue #5`）**；
- **经自审证伪、必须撤回或由 DevOps 自行解决的伪诉求有 3 项（严禁推给 Maison）**。

| 序号 | 事项简称 | 自审严格定性 | DevOps 能否合法自解？ | 是否阻塞 2.0.10？ | 建议动作 |
|---|---|---|---|---|---|
| **1 (`M-1`)** | attended `--next` 待配对命令游标改写 `request.json` 摘要，致同版候选四次重编且独核缺陷回件失配（`#19/#20`） | **真缺陷（Maison Bug）** | **不能**。摘要写入、工具复用比对与回件签收全在 `harness/` 核心内，协议禁插件改 `request.json` | **阻塞**施工独核收敛与缺陷回派作者 | **必提 Issue（拟稿 A）** |
| **2 (`M-2`)** | 受管取材与独立 `update` 核实锚点后当轮真实用户短答（如“已放入”）（`#05`） | **非缺陷** → **公开只读能力请求 / 咨询** | 本地可先修成无答失败关闭；但若要求**既不信模型 CLI 自报、又不读宿主私有会话 JSONL**而核验真人短答，则无公开接口可用 | 不阻塞本地先修取材与失败关闭；影响“原生防模型伪造人答”上限 | **建议提能力咨询 Issue（拟稿 B）** |
| **3 (`M-4`)** | 替换 `framework-access.mjs` 中 14 个宿主权威内部模块的公开只读查询口（`#52` 主体） | **非缺陷** → **跨版本解耦增强请求** | 19 个导入中 **5 个可由 DevOps 立即自退**；其余 14 个在 `f9d1757f` 过渡桥下运行正常，但缺无副作用公开 CLI/JSON 替代 | **不阻塞** 2.0.10 当前功能；影响 `3.1 -> 3.2` 升级防断桥 | **可选提解耦增强 Issue（拟稿 C，不含 #5 已覆部分）** |
| **4 (`#5`)** | Story 图义（`source`）与视觉显示（`display`）分离及无 Goal 只读沿用（`#34`） | **既有 Issue [#5](https://github.com/sqsqsq/agent-maison/issues/5)**（主体已解决，余跟进收口） | 主体已在 `f9d1757f` 实装；无 Goal 只读查稿方向上游已在评论 `#7948093901` 回复候选方案 | **不阻塞**当前开发 | **不新提 Issue**（同步复验后在 #5 原帖收口） |
| **5 (`M-3`)** | 工程独核 `sameExtensionVerifierKnowledge` 不含二级业务知识清单闭包（`#15`） | **非缺陷**（直签单文件符合既有协议） | **能自解**。DevOps 可在受管适配状态或签入索引中暴露启用知识集合指纹完成校验 | 不阻塞 | **自审拦截，不提 Issue** |
| **6 (`#02`)** | 按单开发主会话调用 `--prepare-run` 漏传 `--design-intent`（原草稿 [按单开发的来源选择](2026-12-22-按单开发的来源选择.md)） | **非缺陷**（反查证实由 DevOps 自身 `#03` 诱发） | **能自解**。主会话因预判 DevOps `fetch-source` 对无 `inbox/` 单报 `invalid_locator` 才故意绕开 `--design-intent`；显式传参时宿主 100% 正常触发 `WAITING` | 不阻塞宿主，属 DevOps 首要自修项 | **自审撤回/暂缓，严禁作宿主缺陷提 Issue** |
| **7（联验疑点）** | “设计完未立即发 Story”及“`initial-design-author` 未执行 `fetch-source` 动作” | **非缺陷**（对宿主调度时点的误读） | `goal-phase-runtime.ts:3333` 标准本地交付本就在施工完成后的 `closeout` 才发 Story；`before_source_binding@1` 由宿主受理期管道直调，非作者阶段手跑 | 无阻塞（修好取材与 `M-1` 后自然打通） | **自审澄清排除，不提 Issue** |

---

## 二、逐项深度自审：为什么这几项该提、为什么其余必须拦下？

### 2.1 拟稿 A（`M-1`）：唯一经源码与哈希复算坐实的 Maison 真缺陷

- **自审三问**：
  1. **是不是 DevOps 传错了参数或配置？** 否。`compile` 是宿主原生工作单元工具，DevOps 在 `work-unit-verifier` 阶段没有任何钩子写入 `component-design/request.json` 或干预 `workUnitToolCurrent`。
  2. **宿主代码哪一行出了逻辑闭环冲突？**
     - `goal-phase-runtime.ts:2736–2739` 在每次 attended `--next` 续办时重跑 `prepareDesignRequest`；
     - 因 `--next` 命令此刻正在前台终端运行尚未结束，原生会话日志中该工具调用处于未配对态，`request-intake.ts:499–503` 将其拼入 `intake_context.source_results`（`"工具结果尚未配对"`），`automatic-request.ts:442–455` 随即把 `component-design/request.json` 重新落盘；
     - `work-unit-tools.ts:656` 把 `originRequest`（即 `component-design/request.json`）整文件纳入编译 `evidence`，`:435–436`（`workUnitToolCurrent`）逐文件校验整文件 `sha256`；
     - 结果：候选源码（`candidate_sha256`）与编译执行输入（`execution_sha256`）分毫未变，仅因执行 `--next` 这一观察动作本身改变了 `request.json` 的未配对工具序号（已通过 `output/scratch/rc8-end-to-end/reconstruct.py` 对 `i7–i10` 四次完整 SHA-256 逐字节还原证实：`7afa84bab3 -> c2d0d28619 -> 868af7e996 -> 2758588107`），触发连续 4 次重复编译（`i6-tool-1` 至 `i6-tool-1-4`）；
     - 连锁故障：`work-unit-construction.ts:1528–1547` 的 `finished` 校验要求核验回件中的工具调用号集合与本轮 `tools` 完全相等；重编刷新了调用号后，核验者在 `i6–i8` 已经查出的代码缺陷（幂等键作用域问题）因调用号失配永远无法被签收为 `work_unit_evidence` 回派给 `work-unit-author`。
  3. **排除假阳性**：已核查 `work-unit-construction.ts:1505` 传入的 `compileForTesting` 为 `undefined`（`goal-phase-runtime.ts:4497,4535`），排除了“因设备测试缺编译制品绑定而合法触发重编”的可能。
- **自审结论**：**100% 属于 Maison 内部状态复用缺陷，事实与复现链条铁证如山，应作为缺陷 Issue 提交。**

### 2.2 拟稿 B（`M-2`）：坦诚定性为“公开能力咨询／请求”，绝不包装成宿主 Bug

- **自审剥离**：
  1. **Maison 现有行为没有错**：`request-intake.ts:352–367` 的 `refersToRequest` 只把带纠偏词、工程路径或 4 字以上锚点的后续发言收入 `intake_context.user_messages`，是为了防止普通闲聊污染正式设计意图。用户在补料询问后回复“已放入”或“不补了”未被收入 `user_messages`，**不是宿主 Bug**。
  2. **DevOps 自身错误必须先自己认领**：RC.8 中 `materials.mjs:164,172,415` 仅凭发起请求的 `--session-ref` 和脚本运行时间 `nowIso()` 就直接写下 `confirmed_at`（无答复也能签认确认），这是 **DevOps 自己的 `2a` 缺陷**，我们必须先在本地改为无答复纯失败关闭。
  3. **为什么仍有必要向 Maison 咨询／请求最小公开接口？**
     - 失败关闭后，在受管按单开发和无开发请求的独立 `/story update` 两条路径上，脚本需要核实“盘点提示发出之后，确实有一条来自真实用户的回复”（防止消费模型在跳步倾向 `3a` 下自己调 CLI 传 `--choice no_more` 伪造用户已确认）。
     - 宿主内部其实已有原生会话读取器（隔离实验证实按准确引用可区分第 1 条发起委托与第 3 条用户短答），但按协议它属于宿主私有实现，扩展不能越界直读客户端会话存储。
- **自审结论**：**若您希望 2.x 在程序层真正防住消费模型伪造用户补料确认（超越 `1.9.9` 仅靠 CLI 参数信任模型的水平），建议以“公开只读能力咨询／请求”提交；文案中主动声明宿主 `refersToRequest` 设计合理且扩展旧代签问题由我们自修。**

### 2.3 拟稿 C（`M-4`）：为 `3.1 / 3.2` 升级解耦准备的公开只读接口请求（非紧急 Bug）

- **自审剥离**：
  1. 我们先对 `framework-access.mjs` 的 19 个 `native.module(...)` 做了自我清扫：**`config.ts`、`project-relative-path.ts`、`blueprint-requirement-traceability.ts`、`blueprint-review-materialization.ts`、`story-publication-artifacts.ts` 共 5 个模块完全可用公开 `framework.config.json`、公开蓝图 YAML 与本地路径替代**，纯属 DevOps 偷懒，由我们自己清退，绝不向 Maison 伸手。
  2. `design-publication.ts` 相关的无副作用出版状态查询，上游已在 [#5 评论 `#7948093901`](https://github.com/sqsqsq/agent-maison/issues/5#issuecomment-7948093901) 给出候选公开查稿命令方向，**不重复提 Issue**。
  3. 剩余真正缺无副作用公开出口的只有三块最小只读事实：① **零清理/零写盘副作用的扩展安装与桥接状态检视**（现行公开 `extension inspect` 在 `:214-218` 可能执行残留清理，不满足纯只读自检 `H4`）；② **CU 逻辑身份编码、退役 CU 归并与规范蓝图结构化准入状态读取**（现行 `check:component-blueprint --json` 不含结构化对象，退役 CU 无独立只读查询命令）；③ **Goal 运行正式已接受活动与有效运行终点的结算摘要读取**（供 `usage.json` 精确入账，公开 `progress.json` 不含逐活动归属与跨续办血缘）。
- **自审结论**：**不是宿主缺陷，且当前 `3.1.0` 过渡桥可正常工作。是否现在提 Issue 由您按 `story`（3.2.0）演进节奏决定：想尽早彻底拆掉 `framework-access.mjs` 内部模块耦合就提（作为 Enhancement）；想先集中精力收口 `2.0.10` 功能实跑，也可延后到 `3.2.0` 适配前再提。**

### 2.4 自审坚决拦下的 3 项伪诉求（不提 Issue 理由备案）

1. **拦下 `#02`（按单开发未传 `--design-intent`）**：回查 RC.8 主会话事件流 `events 143–177` 证明，主会话已读 `project-entry.md` 并打开了 DevOps 的 `fetch-source.mjs`，是因为看到 `fetch-source.mjs:108,122` 对无 `inbox/` 的 `ISSUE-206` 会报 `invalid_locator`（DevOps 自己的 `#03` 退化缺陷），才故意放弃传 `--design-intent` 绕行。把自身脚本拒收引发的模型绕行推给宿主，在工程上站不住脚。
2. **拦下 `M-3`（二级业务知识清单闭包哈希）**：12-18 联验已知宿主 `extension_verifier_knowledge` 只签直接绑定文件；目标仓 `devops/knowledge/manifest.yaml` 归目标仓与 DevOps 自管，DevOps 在适配状态与核验指引中暴露知识集合摘要即可闭环，无需宿主改签名协议。
3. **拦下 RC.8 联验初期的“设计完未发 Story / 作者未跑 `fetch-source`”两项疑点**：已通过 `goal-phase-runtime.ts:3305–3333` 与 `design-source-acquisition.ts:49,320` 源码确认属宿主正常设计（本地完整交付在 `closeout` 发 Story；取材 action 由宿主管道直调）。

---

## 三、待您确认的公开 Issue 拟稿（已脱敏，可直接发往 `sqsqsq/agent-maison`）

> 以下三份拟稿均已按 [Maison Issue 协作规程](Maison-Issue协作.md) 剥离本机路径、内网信息、内部评分与完整会话转储。您只需拍板发哪几篇（如“只发 A”或“发 A 和 B”），获您明确授权后再执行创建。

### 拟稿 A（必提 · 缺陷 Bug）

- **目标仓库**：`sqsqsq/agent-maison`
- **建议标题**：`[3.1.0] attended Goal 续办时当前命令的待配对记录改写 request.json 摘要，致同版候选重复编译且独核回件失配`
- **正文**：

```markdown
## 现象与影响

在 `Br_release_3.1.0@f9d1757f`（配合 DSH `0.3.0-rc.4`）的 `attended` Goal 运行中，`work-unit-verifier` 首轮选择了 `compile`、`ut`、`testing`：编译执行成功（`executed=true, successful=true`），设备测试因离线环境无真机返回缺证。此后前台会话未修改任何候选代码，仅沿原运行返回命令继续执行 `--next`，连续四轮核验均触发对同一候选的重复编译（调用号依次递增为 `-2`、`-3`、`-4`），且前序独立核验已指出的代码缺陷无法作为 `work_unit_evidence` 正式回派给 `work-unit-author`。

核对四轮交给核验方的工具原件：
1. 四份记录的 `candidate_sha256` 与编译 `binding.execution_sha256` 完全一致；未执行的 `ut`、`testing` 保持原调用号未变。
2. 编译 `evidence` 包含 `component-design/request.json`，四轮中仅该文件的整文件 `sha256` 每次均发生变化。
3. 对照各时点原生工具事件还原 `intake_context.source_results`，四次序列化后的文件摘要与留存记录逐字节吻合：前三次 `request.json` 仅变化了当时正在前台执行的 `--next` 命令自身的序号与调用标识（均记为`工具结果尚未配对`）。

## 最小复现与内部对照

1. **端到端最小复现**：在临时工程中使用能将当前终端调用记入原生会话的 DSH 前台，启动同一 `attended` Goal，令 `work-unit-verifier` 选择一次 `compile` 并保留一项非编译缺证（如无设备）。编译通过后不改候选源码、不改工具选择，按正常顺序执行下一次 `--next`（此时当前终端命令的 `tool_call` 已记入会话、`tool_result` 待命令退出后回填），对比前后两次 `request.json` 的 `intake_context.source_results`、编译复用判定及核验回件接收结果。
2. **函数级最小对照**：对一份当前有效且 `evidence` 含 `request.json` 的已执行编译观察记录，仅改变 `request.json` 内 `intake_context.source_results` 中当前未配对命令的序号/标识（其余需求字段、候选文件与制品均不动），检查 `workUnitToolCurrent` 返回值。另已核实 `work-unit-construction.ts:1505` 该路径传入的 `compileForTesting` 为 `undefined`（`goal-phase-runtime.ts:4497, 4535`），排除了因缺测试制品绑定触发重编的分支。

## 已查源码位置与期望行为

- `harness/scripts/goal-phase-runtime.ts:2736–2739` 在已有 `intake` 的续办路径再次调用 `prepareDesignRequest`；`harness/scripts/utils/request-intake.ts:499–503` 将当前未配对工具调用写入 `source_results`，`automatic-request.ts:442–455` 重写 `request.json`。
- `harness/scripts/utils/work-unit-tools.ts:656–660, 742–745` 将 `request.json` 纳入工具 `evidence`，并在 `:430–436, 674–686` 按整文件字节摘要核对已执行工具能否复用。
- `harness/scripts/utils/work-unit-construction.ts:1528–1547` 将核验回件中的工具观察与本轮排序后的 `tools` 按调用标识比对；重编产生新调用号后，已产出的核验缺陷回件不再满足 `finished` 相等条件，无法落为 `work_unit_evidence` 退回作者返修。

**期望确认与改进**：
1. 在工具证据复用核对中，能否将影响编译的有效输入（需求意图、受测目标、编译配置与制品）与续办命令自身的运行态未配对观察记录解耦，使同一候选与有效输入未变时沿用已通过的编译观察？
2. 恢复同版编译观察复用后，请一并核对 `work-unit-construction.ts:1528–1547` 能正常接收绑定同一候选与有效证据的独立核验缺陷回件（真实缺失的设备证据仍保持待证，不跳过独核或伪造通过）。
```

---

### 拟稿 B（建议提 · 公开只读能力咨询／请求，明确非宿主 Bug）

- **目标仓库**：`sqsqsq/agent-maison`
- **建议标题**：`[3.1.0] 扩展在原请求续办与独立操作中如何只读核实锚点后的当轮真实用户答复？`
- **正文**：

```markdown
## 背景场景（接入能力咨询）

扩展在两类交互中需要区分“发起委托原话”“盘点询问后真实用户作出的简短答复”与“主会话模型自行拼入 CLI 的参数”：
1. **按单受管开发**：主会话经扩展盘点本单材料并向用户展示收件位置后，用户自然回复“已放入”或“不补了”，随后沿原 `--request-file` 继续完成材料导入与来源准备。
2. **无开发运行的独立维护操作**（如独立更新现稿）：没有活动的 `component-design` 请求，同样在盘点询问后收到用户的简短确认答复。

## 隔离对照与现有边界

在 `Br_release_3.1.0@f9d1757f` 隔离工程中，准备同一单号与同一发起消息引用的两组受控原生会话（甲组仅有发起消息“请开发 TASK-17 对应的需求”；乙组在材料询问后增加一条真实用户消息“已放入”）：
- 经公开 `check:component-blueprint --prepare-source` 指认来源并在首次 `WAITING` 后沿原 `--request-file` 续办，甲乙两组 `request.json` 的 `intake_context.user_messages` 均只包含首条发起消息。
- 我们理解 `harness/scripts/utils/request-intake.ts:352–367`（`refersToRequest`）过滤无锚点短答是防止普通对话污染正式设计意图的合理分层，不应放宽设计更正的判定条件；扩展旧实现此前仅凭起始引用和导入执行记为已确认属于扩展自身问题，由我们改为无有效答复凭据时失败关闭。
- 失败关闭后，扩展不直接读取宿主私有会话存储，也不能仅靠主会话模型在命令行转述文本充当宿主已核的用户答复。

## 想请确认的公开能力

1. 现有 `3.1.0` 公开接口是否已支持以当前工程和指定会话锚点（如原 `--request-file` 或起始 `--session-ref` + 询问后位置）为界，只读查询该锚点之后角色为真实用户的消息摘要（消息 ID、时间/顺序与原文）？若有，请告知适用于受管请求与独立操作的调用方式。
2. 若目前尚无公开出口，能否提供一个最小的无副作用只读查询接口（仅返回当前会话锚点后的真实用户发言列表，不含模型思考、工具流或其他会话，跨会话无授权关联时明确返回未核即可）？业务选项含义、文件分类与是否放行导入仍全部由扩展自行判断，无需宿主理解业务规则。
```

---

### 拟稿 C（可选提 · 跨版本解耦公开只读接口建议，非阻塞增强）

- **目标仓库**：`sqsqsq/agent-maison`
- **建议标题**：`[3.1.0/3.2] 扩展退出内部模块直载所需的三项无副作用只读查询接口建议`
- **正文**：

```markdown
## 背景

我们在梳理扩展对 `framework/harness/` 内部模块的过渡只读引用时，已将可通过公开 `framework.config.json`、公开蓝图 YAML 与本地路径计算的部分全部划归扩展自行清退；无 Goal 出版稿件的只读状态查询也已收到 #5 中的候选方向，不再重复申请。

为在后续版本演进中彻底拆掉扩展对 `harness` 内部模块的直接加载，目前仍有三处宿主权威事实缺少无副作用的公开只读 CLI / JSON 查询出口，特此咨询现有公开替代方式或后续支持计划：

1. **零清理副作用的扩展安装与桥接状态只读检视**：扩展自检需要核对当前实例各绑定的启用态、宿主受管文件摘要匹配度及客户端桥接状态，且要求查询过程零写入；现行公开 `extension inspect`（`harness/scripts/extension.ts:214–218`）可能伴随残留清理写盘，`check-extensions.ts` 则仅输出违规项而不返回完整绑定与桥接清单。
2. **规范蓝图准入与 CU 逻辑身份／退役集合只读查询**：现行公开 `check:component-blueprint --json` 不返回结构化蓝图元数据，且缺少对 `cu-*` 逻辑身份路径映射及跨 CU `supersedes` 退役集合（`retiredChangeUnitIds`）的公开只读查询口。
3. **运行已接受活动与有效终点的结算摘要只读查询**：扩展在运行收尾记录实际交付工作量时，需按宿主权威确认的已接受阶段/工作单元活动、原交付运行归属与有效事件终点去重入账，公开 `progress.json` 尚不包含逐项已接受活动归属与历史运行血缘。

若上述任一项已有推荐的零副作用公开命令或 JSON 文件契约，请指明入口，我们将逐项替换现有内部模块引用。
```
