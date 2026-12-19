# Maison 3.1 与 DevOps 的交付协作请求

Maison 团队好，

我们希望用户只说一次“开发 AR-123”，就能沿 Maison 的正常流程完成开发和验证，并按企业要求拿到一份本地 `AR/story.md`。只有用户明确要求归档时，DevOps 才把这份稿件上传到需求系统。

Maison 负责受理、分档、正式设计与质询、施工、独立核验和交付调度。DevOps 负责企业成文规则、项目知识、写稿和审稿方法、取材及平台脚本。业务 Story 写给人看，与工程实现共用正式依据，不产生新的工程要求。`component-blueprint.review.md` 继续由 Maison 维护。

我们依据 [Br_release_3.1.0 的发布记录](https://github.com/sqsqsq/agent-maison/blob/68b14434dbf1522a627d4366bd5caa24e67bf7d4/RELEASE-NOTES-v3.1.0.md)核对了构建源 `8a754522`。下文链接均指这份构建。前三项涉及成文决定、微型路径和独审调度。第四项说明生成 Story 时配套文件的实际写入需求。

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

如果微型开发请求本身还明确要求由 Maison 一并归档，请说明怎样指认无蓝图的本单依据。当前[归档载荷](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L24-L49)中的设计类型只有 `compact` 和 `full`。DevOps 不应自行伪造这两个类型。

**联验。** 分别核直接办理和受管路径的微型需求。应写时取得本地稿，工程规模保持微型。再给出一个明确包含归档的开发请求，只有该请求进入平台脚本。

## 3　成稿后、正式交付前接收独立判断

设计质询通过时，Story 还没有写出。即使设计明确“已扣款，等服务方补写”，稿件仍可能误写“再次下单”。[当前协调器](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L401-L438)校验写界、文件摘要和输入稳定性后即可返回本地结果，或进入外写。回传脚本无法覆盖只交本地稿的情况。

我们复用[零施工单元的原生用例](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/tests/unit/design-publication.unit.test.ts#L822-L885)做过隔离对照。模拟作者只写标题和换行就能取得 `local`。它只能证明文件交回，未涉及真实平台和真实作者。

**请复用原有独立执行和收件能力。** 对启用独审的项目，作者交回后、正式本地签收和首次外写之前，安排独立角色执行插件提供的读稿任务。同一轮只需接一份完整意见。正文、实际引用图、采用依据和审查范围一起确定结论的适用版本。

- 通过且对象未变可沿用。未完成时续原任务，已有否决先收件再修。
- 文字或图义错误交回作者。读者依已确认的决定核稿，不承担第二次设计质询。缺少判定依据时标明未查范围。修订后核新稿，旧结论不能代签。
- 章节、材料读序和业务反例由 DevOps 自己维护。无需框架按章派发、解锁或记分。

**联验。** 在上述用例让独立读者否决错稿。核本地正式成功和首次外写均未发生，原作者能取得完整意见。修正后同一请求可继续，同版查询不重复派发。

## 4　让插件在本地交付前生成本单需要的配套文件

一份 Story 只有一个正文，但撰写和交付过程中还会产生其他文件。旧流程中，模型写业务内容，DevOps 脚本按稿件提取可编辑图源、维护正文内的图形视图和本地查看文件，独立读者交回意见。即使用户只要本地稿，这些操作也可能发生。

**当前限制已经定位。** [专用作者的授权](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L261-L278)对 `document` 使用 `match: exact`，并在整个工程内比较调用前后的可观察变化。[交回时](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L401-L424)出现正文之外的文件变化，即使在本单 `AR/` 目录下，也不能按正常正文签收。把写操作放进作者调用的脚本不改变这个结果。仅本地交付时也不会执行归档动作。

我们用这份发布代码的[写入判定函数](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/agents/shared/work-unit-write-authority.cjs#L13-L39)只读检查了一次历史需求留存的 40 条 `AR/` 文件路径。指定 `AR/story.md` 为正文时，只有这条路径获准，其他 39 条均不在本次作者写界内。历史文件分属不同环节，已有原件只读不受影响。我们不请求把 39 条路径全部开放给作者。

**希望支持的最小交接**是在同一请求中，正文写完后、独立读者接稿前，让 DevOps 处理本单必要的配套文件。正文作者仍只写指定 Markdown。由 Maison 给插件这次正文的路径、版本及获准写入范围。DevOps 按实际需要生成资源，交回对应的文件、所属正文版本和处理结果。如果视图切换会更新正文中的引用，请给本次操作相应的正文写权，并以处理后的最终正文和资源一起交给第 3 项的读者。若现有机制可以承载，请给出对应的调用位置和例子。

| 何时 | 谁写，写在哪里 |
|---|---|
| 取材与设计 | 已有输入、采用依据、会议记录和设计稿沿各自入口产生。正文作者只读 |
| 成文与配套处理 | 正文内直接写 Mermaid。需要外置资源时，DevOps 在获准范围生成 `AR/story-src/figures/*.mmd`、同图 `AR/figures/*.svg`、本地查看文件及必要的派生文件 |
| 独审与签收 | 独立角色交自己的意见，协调器接收。旧版任务、登记和备份不交正文作者代写 |

**联验。** 同一需求分别只写正文、写正文后生成配套件。两种都要能完成本地交付且不上传。只读已有材料不报越界。作者改动来源或插件写到另一单仍应拒绝。正文或相关图变化后，读者须看到同一版实物。

## DevOps 自己负责的部分

独立 `/story` 命令继续走现有 Skill 和客户端桥，保留显式命令与自然语言两种用法。仅 `init` 改为取材即止。业务更新、归档前备份、上传、恢复和必要附件的处理由 DevOps 负责。若本次开发已经由 Maison 调度归档，沿原生动作返回结果，同一操作只执行一次。项目知识、写作方法、审查判据和同单纠错也由插件负责。

请按 1–4 项分别说明可复用的入口、需要改动的位置和联验方式。
