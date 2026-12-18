# Maison 3.1 与 DevOps 的交付协作请求

Maison 团队好，

我们希望用户只说一次“开发 AR-123”，就能沿 Maison 的正常流程完成开发和验证，并按企业要求拿到一份本地 `AR/story.md`。只有用户明确要求归档时，DevOps 才把这份稿件上传到需求系统。

Maison 负责受理、分档、正式设计与质询、施工、独立核验和交付调度。DevOps 负责企业成文规则、项目知识、写稿和审稿方法、取材及平台脚本。业务 Story 写给人看，与工程实现共用正式依据，不产生新的工程要求。`component-blueprint.review.md` 继续由 Maison 维护。

我们依据 [Br_release_3.1.0 的发布记录](https://github.com/sqsqsq/agent-maison/blob/68b14434dbf1522a627d4366bd5caa24e67bf7d4/RELEASE-NOTES-v3.1.0.md)核对了构建源 `8a754522`。下文链接均指这份构建。前三项请求涉及成文决定、微型路径和独审调度。最后两项想确认现有接口怎样处理关联文件与用户指定的稿件。若已有公开路径，给一个最小调用示例就能帮助我们接入。

## 1　让提供方决定本单是否需要 Story

同样是小型开发，用户都没有提写稿。内网单 AR-123 必须交本地 Story，另一份本地小改动可免写。内网编号与规模的对照只在 DevOps 维护。Maison 只需要把原需求标识、实际规模和用户对文稿的原意交给所选提供方。拆成几个施工单元都只判断原需求。

[前门](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/docs/operations/project-entry.md#L9-L19)已经能在受理时选择 `publication=local`。这可以处理一开始就明确要本地稿的请求。难点是首次指认来源时，可能还没取到材料、也没确定规模。若当时按未提写稿选了 `none`，有三处影响。

- [同一用户消息](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/request-intake.ts#L212-L219)受理后不能用不同的解释再提交一次。
- [受管入口](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L2786-L2791)先取得交付计划，`none` 在[收尾选择](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L894-L896)就不会挂写作调用。
- 即使到达[交付协调器](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L298-L320)，无意图或 `none` 也先跳过，之后才选择写作绑定。作者指引来不及改变这个决定。

**请确认能否把用户原意和提供方的本地交付决定分开。** 在原单和规模可用、最终跳过或派写之前，沿[已有绑定选择](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L105-L115)找到本单提供方。外部单按本次来源，本地请求按已启用的适用提供方。直接办理和受管流程消费同一结果。不要求用户再补一句“写 Story”，不改写原消息，不让本地写作决定产生外写权。

只取材料继续用 `source_only`，到取件即止。用户没提写稿时由插件按本单规则判断。用户明确要稿时写本地稿。若用户明确不要稿却与企业必交要求冲突，DevOps 指出分歧，沿原请求澄清。请保留这几种原意，避免用一个 `none` 代表它们。

**联验。** 两个同为小型的请求“开发 AR-123”和“修复本地 ISSUE-206”都调用提供方，前者成文，后者可免。将本地请求换成中型，按插件答复交稿。均不上传。“只拉取 AR-123 的材料”只取件。

## 2　微型需求不升档也能交付

“开发 AR-124，把现有提示中的错字改掉”可能只需直接改动。它仍须交稿。当前有两条路径需要分别确认。

- [特别简单的直接路径](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/docs/operations/project-entry.md#L73-L79)可以直接修改，未必经过受管设计交付。
- [受管路径](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L3154-L3173)在微型要求 Story 时等待升级或撤回。[作者依据](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L165-L206)又从蓝图取得。即使取消等待，输入仍不完整。

**请由 Maison 选择写作时机。** 在正式交付前，让作者取得本单已核的用户要求、补充决定、改动对象、可验证预期和正文写权。保持实际规模，无需空蓝图、空施工单元或假验收编号。

另请确认用户随后明确要求“把 AR-124 归档”时，怎样指认无蓝图的本单依据。当前[归档载荷](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L24-L49)中的设计类型只有 `compact` 和 `full`。DevOps 不应自行伪造这两个类型。

**联验。** 分别核直接办理和受管路径的微型需求。应写时取得本地稿，工程规模保持微型。再单独授权一份归档，只有该单进入平台脚本。

## 3　成稿后、正式交付前接收独立判断

设计质询通过时，Story 还没有写出。即使设计明确“已扣款，等服务方补写”，稿件仍可能误写“再次下单”。[当前协调器](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L401-L438)校验写界、文件摘要和输入稳定性后即可返回本地结果，或进入外写。回传脚本无法覆盖只交本地稿的情况。

我们复用[零施工单元的原生用例](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/tests/unit/design-publication.unit.test.ts#L822-L885)做过隔离对照。模拟作者只写标题和换行就能取得 `local`。它只能证明文件交回，未涉及真实平台和真实作者。

**请复用原有独立执行和收件能力。** 对启用独审的项目，作者交回后、正式本地签收和首次外写之前，安排独立角色执行插件提供的读稿任务。同一轮只需接一份完整意见。正文、实际引用图、采用依据和审查范围一起确定结论的适用版本。

- 通过且对象未变可沿用。未完成时续原任务，已有否决先收件再修。
- 文字或图义错误交回作者。正式依据错误交还设计责任方。修订后按新稿核验，旧结论不能放行新稿。
- 章节、材料读序和业务反例由 DevOps 自己维护。无需框架按章派发、解锁或记分。

**联验。** 在上述用例让独立读者否决错稿。核本地正式成功和首次外写均未发生，原作者能取得完整意见。修正后同一请求可继续，同版查询不重复派发。

## 4　请确认关联图源与必交附件的处理位置

[专用写作授权](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L261-L278)仅匹配指定正文。我们会将普通 Mermaid 留在正文里。确需独立 SVG 或可编辑图源时，请指出哪个已有动作能在作者写作窗口之外取得明确的资源写权，并让独立读者拿到同一版图文。无需放开整个需求目录。

常规归档只上传本地 Story。若平台另行要求设计参考，我们会使用 Maison 已生成的同版设计评审稿。当前[回执比较](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L239-L246)验证单份正文。设计稿摘要能认回版本，不能证明附件送达。**正文已写、必交附件失败时，DevOps 能否自行保留逐件结果，沿同一归档调用只补附件，等必交件齐全才回正式成功？** 请说明怎样续办。我们不要求 Maison 另建附件台账。

## 5　请确认怎样归档用户指定的已有稿件

用户可能先让写作模型改好一段话，再要求“把 AR-123 现在这份稿归档”。[当前重派条件](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L401-L424)在正文与原记录摘要不同时会重新派作者。我们希望先按本单依据核当前稿及独审结论，再上传用户指定版本。请指出获权修订后更新稿件身份、沿原请求复核和归档的入口。普通改稿由作者处理，不要求新增人工审批流程。

还请确认显式命令 `/story archive AR-123` 的支持方式。[当前原话核验](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/request-intake.ts#L138-L148)要求同单号及未被引用的“归档”或“送审”。只有英文命令的原始消息不满足这项文字条件。若已有支持显式命令的入口，请给出例子。我们不会将原命令改写成另一条用户消息。询问用法、引用、否定及异单都不能触发写入。

## DevOps 自己负责的部分

我们会改清单和各角色指引，把原规格与方案内容接到正式蓝图、施工单元和真实验收。业务评审意见、材料更新走 `story update`。`archive` 先把即将覆盖的旧正文备份到本地再上传。`restore` 将那份备份传回原单。它与归档结果未知时的只读查询 `recover_only` 分开。长任务的组织、同单纠错、知识应用和使用记录先用已有能力落实，不请求新增阶段或独立调度器。

请按 1–5 项回复已有的公开入口和最小示例。若需要改造，请指出由哪一方改、什么结果可以联验。
