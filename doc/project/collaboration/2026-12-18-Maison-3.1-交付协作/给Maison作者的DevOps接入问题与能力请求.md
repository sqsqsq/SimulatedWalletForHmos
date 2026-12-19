# Maison 3.1 与 DevOps 的交付协作请求

Maison 团队好，

用户说“开发 AR-123”时，我们希望他在同一次请求里拿到工程结果和一份写给人的本地 `AR/story.md`。用户明确要求归档，DevOps 才把指定稿件上传到该需求单。Story 与工程共用同一份需求和正式决定，工程不从 Story 反推要求。

我们按 [3.1 发布记录](https://github.com/sqsqsq/agent-maison/blob/68b14434dbf1522a627d4366bd5caa24e67bf7d4/RELEASE-NOTES-v3.1.0.md) 核对了构建源 `8a754522`。希望确认下表五处调用能否沿现有接口完成。已有入口可用时，请给出调用位置和一个最小示例。确实缺少时，请提供对应的交接能力。

| 编号 | 需要 Maison 做什么 | DevOps 交什么 |
|---|---|---|
| 1 | 确定原单和规模后，在决定不写或派写之前调用所选提供方 | 本单应写、可免或存在冲突的判断及依据 |
| 2 | 让无蓝图的微型请求也能按原规模成文 | 按已确认要求写本地稿，按独立授权处理归档 |
| 3 | 正式交付、首次外写或复用前，接收本版独立审查结论 | 读稿任务、判据、受审对象与修订依据 |
| 4 | 在同一份稿件的写入范围内按需容纳配套件 | 可编辑图源、必要的显示件、最终正文与实际引用关系 |
| 5 | 受管工作最后一次交回前，让启用的插件取得正式结果 | 插件按项目授权结算使用记录 |

前四项沿用原编号。先做 1，按原规模成文（微型走 2），有需要才做 4，再由 3 决定能否交付本地稿或首次外写。第 5 项适用于原请求的实际交付终点，和是否写稿、是否上传无关。

## 1　让提供方在最终跳过前决定是否成文

同是小型开发，“开发 AR-123”应写本地稿，“修复本地 ISSUE-206”可以免写。企业编号规则由 DevOps 维护，Maison 只需传入原需求标识、实际规模和用户对文稿的原意。多个施工单元共享这项决定。

**现有入口能做什么。** [受理入口](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/docs/operations/project-entry.md#L9-L15)能直接表达 `local`、`archive` 或 `none`。已知要稿且能走写作流程时可以直接选 `local`。问题出在用户未提文稿、首次选来源时尚未取到材料或确认规模的请求。

[受理记录](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/request-intake.ts#L212-L220)不能把同一用户消息换种解释再交一次。[受管收尾](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L894-L896)在 `none` 时不安排出版，[协调器](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L298-L320)也会在选写作绑定前返回 `skipped`。于是插件即使有正确的写稿规则，也没有作判断的机会。

**请提供的交接。** 先保留用户未提、明确要稿或明确排除的原意。原单和规模就绪后，沿[已有提供方选择](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L105-L115)取得本单决定，直接与受管流程用同一结果。未收到答复不能算免写。用户明确排除而与必交要求冲突时，插件说明分歧，原请求处理。只取件按 `source_only` 结束。成文决定不产生归档或覆盖许可。

**联验。** 对上述两单分别核提供方收到的编号与规模、返回值和实际稿件。将本地请求改成中型，应写一份。三次都不上传。“只拉取 AR-123 的材料”只取件。

## 2　微型需求无须升档或补造蓝图

“开发 AR-124，改正现有提示中的错字”可以直接修改，仍要交稿。[直接路径](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/docs/operations/project-entry.md#L73-L79)未必进入设计出版流程。[受管路径](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L3154-L3173)遇到微型请求要稿时会等待改档或撤回。单独取消等待也不够，[写作输入](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L165-L206)仍要从蓝图取得。

**请提供的交接。** 由 Maison 选择交稿时机，允许作者拿到原请求、已确认补充、改动对象、可验证的预期和指定正文写权。沿用实际规模，不生成空蓝图、空施工单元或假验收编号。[受管归档载荷](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L24-L49)只表达 `compact` 和 `full`。如果这次微型开发同时明确委托归档，请说明无蓝图的依据和目标怎样绑定到同一请求。DevOps 负责实际上传与读回。

**联验。** 直接和受管路径各用一份应写的微型请求，原规模不变，均交本地稿。再以同一条件加上明确的同单归档委托，只有后者进入归档动作。

## 3　同版独审结果要能改变交付决定

设计已经正确，Story 仍可能把“已扣款，等待补写”说成“重新下单”。蓝图质询无法审查尚未产生的成稿。我们曾用[原生零施工单元用例](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/tests/unit/design-publication.unit.test.ts#L822-L885)做隔离对照，模拟作者只写标题和换行就能取得 `local`。这个结果只说明文件已交回。

[施工入口](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L3154-L3179)就可能安排出版。[当前协调器](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L401-L438)核写界和输入稳定性后可直接返回本地结果或准备外写。DevOps 可以在自己的上传动作里拒绝未审稿，但本地交付和已有回执的复用不会都经过该动作。

**请提供的交接。** 对启用成稿独审的提供方，在最终正文和资源就绪后，调用已有独立执行能力，接回本轮完整意见。只有适用的通过结论才能正式交本地稿或首次外写。已派未收先取原答，实质否决交回有权作者，改稿后再审受影响的结果。独读任务、十章与整篇质量、图义和返修方法都由 DevOps 提供。

[目前的版本比较](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L325-L338)包括绑定的写作文件，不自动追踪其中外链的章合同、独审规则或正文引用图。复用旧稿时也请给提供方核对本次实际依赖的机会。插件返回旧结论是否仍适用及受影响范围。仅变判据可以只重核，不必重写正文。

**联验。** 先否决一份错稿，检查没有本地正式成功或新上传。修正后沿原请求接收一次。再只换同名图或外链判据，正文摘要不变也要核是否可复用。对已发出的旧操作，[只查旧写入](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L367-L398)仍须能执行，不能因缺少新稿审查而妨碍查明旧结果。此时 DevOps 不发起任何新写入。

## 4　同一次成文按需交付配套文件

清晰的内嵌 Mermaid 只要正文就能交付。若一张图的回路容易读错，作者需要结合实际画面和邻文调整表达，可能要交可编辑图源和增强 SVG。仅把 Mermaid 转成另一种格式，不能代替这项判断。

[正文作者的写入范围](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L261-L278)只匹配指定文档。[交回检查](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L401-L424)会拒绝这次调用中额外写出的文件。即使配套件在同一单的 `AR/` 下，或由作者调用脚本写出，限制仍然成立。历史上 `AR/` 下还有取材、设计、更新和备份等环节的文件，它们各有自己的写入时机。仅交本地稿也不会进入归档脚本。

**请允许提供方为同一份正文声明必要的配套范围。** 默认仍只写正文。确有需要时，优先沿用本次成文与返修调用，限定本单目录、文件用途和可写对象，例如 `AR/story-src/figures/*.mmd` 和 `AR/figures/*.svg`。只在必要时更新本次正文的引用。让宿主以处理后的正文及实际依赖的版本交给第 3 项的独立读者，并在复用时核这些依赖。若已有等效的受控写入方式，也可以沿用。

DevOps 负责制图选择、源图与显示件的对应、图链核对和后续更新。不要求开放整个 `AR/`、增加独立制图阶段或为每张图生成副本。本地配套件不自动成为上传附件。

**联验。** 一份只写正文，一份需要增强图，两者都能只交本地稿。只读已有材料不报越界，写到另一单或覆盖原始材料仍应拒绝。返修改图后，独立读者应看到最终稿实际引用的新版。

## 5　让启用的插件在最后一轮交回前取得正式结果

DevOps 有一项使用记录要求，内部编号 I8。最后一轮完成后，即便用户不再发消息、这次也没有 Git 提交，已完成工作和可核实的耗时仍要在本次交回前记入项目的 `doc/usage.json`。若先提交代码，对应的已完成工作应在该次提交前记入。

**最小缺口出现在普通交互流程。** 用户委托开发，按本单规则可免写 Story，也无需归档。最后一个工作单元通过独核，Maison 确认整单结果并返回。此后没有插件命令、下一阶段或下一轮请求。即使主会话另有账本写权并能主动调记录器，也找不到一个由流程保证会调用插件的位置。

| 已核实的入口 | 可以复用的部分 | 缺少什么 |
|---|---|---|
| [项目入口与作者绑定](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/specs/lifecycle-hooks-schema.yaml#L48-L71) | 让主会话发现插件、让作者取得知识 | 前者只物化索引，后者早于最终结果。旧的检查后收口登记已经退役 |
| [检查入口](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/harness-runner.ts#L94-L112)及 [post_phase](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/harness-runner.ts#L150-L158) | 项目检查的过程事实 | 具名请求在前面分流。即使触发检查事件，也早于报告生成，不能签整单完成 |
| [出版收尾](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L894-L896)与[施工完成](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L4213-L4217) | 已发生的本地成稿或归档结果 | 没有出版时没有对应插件动作。只验路径还会跳过出版收尾。归档也可能早于工程完成 |
| [交回结果](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-mode-entry.ts#L665-L672)与[状态查询](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-status.ts#L125-L145) | 可按本次运行取回[交付终点、当前结论和活动量](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/initial-design-delivery.ts#L1365-L1385) | 查询本身应保持只读。能事后查到结果，无法保证最后一次交回前已有执行者调用记录器 |

**请提供或指出一个可保证到达的交接位置。** 只对启用了相应能力的项目，在本次正式结果已经确定、交回调用者之前，由 Maison 调用一次已获授权的插件动作并接收结果。请优先复用已有交回流程，不限定钩子名或内部实现。

- 传入可定位原请求、本次运行、实际交付对象和终点的引用即可。若最终报告尚未落盘，请直接给当次已确定的结果，避免插件等待宿主随后才会写出的文件。多个单元以[原单组合结果](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L4318-L4323)为准，不能靠最后一个子单元推断整单完成。
- 写入只涉及项目授权的用量文件，不扩大正文作者或独核者的权限，不改被审候选。若该文件本身属于[本次候选](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/work-unit-completion.ts#L259-L297)，报告冲突，不擅自排除它。插件超时或记账失败时向调用者报告记录缺口，保留原业务结论。重复交回由插件按同一操作去重。
- 独立运行的 DevOps 命令和不经受管运行的直接修改，由 DevOps 在自己的交回处处理。对于 [Maison 直接交稿](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/direct-design-publication.ts#L39-L74)且没有后续工程的请求，也请说明可在哪里接到这次最终结果。两条路径共享同一结果时不重复记账。

**DevOps 自己负责**从已有事实识别有效工作、计算耗时、区分返修和复用、保存账本、失败补记及 Git 统计。不要求 Maison 理解账本格式、另发开始事件或代为提交代码。

**联验。** 先走一次无归档、无提交、无下一轮的正常开发，核最后一次结果与账本写入的先后。再核多单元合入、只验结束但产品未完成、重复交回和一次账本写失败。预期分别是按原单归集、不误记产品完成、不重复累计、仅补记录不重跑业务。

## 希望得到的回复

请按 1–5 项说明可复用的公开入口和调用示例。确实缺少的部分，请指出需要调整的调用位置、输入和返回。第 3、4 项可以合并实现。第 5 项即使没有 Story 也需要成立。

独立 `/story` 命令与自然语言继续走现有 Skill 和桥。`/story init` 只取件，`/story update` 处理新材料与评审意见。归档前备份、上传、读回和把指定备份重传恢复均由 DevOps 实现。
