# Maison 3.1 接入协商｜业务稿的生成、独审与交付

Maison 团队好，

用户说“开发这张单”时，我们希望沿用 Maison 的受理、分档、设计、开发和验证。内网部分需求还须交一份给业务人员阅读的 `AR/story.md`。它依据同一份需求和已确认的决定成文，不给工程新增要求。

核对 [3.1 发布分支的构建记录](https://github.com/sqsqsq/agent-maison/blob/68b14434dbf1522a627d4366bd5caa24e67bf7d4/RELEASE-NOTES-v3.1.0.md)后，我们在构建源 `8a754522` 找到三处需要协调的地方。若已有公开入口，请给出调用位置和最小示例。文末另有一个关于图源写入范围的问题。

## 1. 在决定跳过写作之前，调用已启用的写作提供方

同样是小型开发，用户都没点名要文稿。内网单需要交本地 Story，本地需求则可能免写。业务规则由 DevOps 维护。我们希望用户一次提出开发请求就能办完。

[当前协调器](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L298-L320)在没有交付意图或 `publication=none` 时直接跳过，随后才选择绑定。[现有写作知识和回传动作](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/docs/evolution/extension-protocol-v1.md#L187-L203)在作者获派或回传时才有用，无法影响此前的选择。

**希望在原需求标识和实际规模确定后，先确定提供方，再询问是否成文。** 能否复用[现有选择逻辑](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L105-L115)，有外部来源时按来源插件选择，本地请求按项目已启用的唯一适用提供方选择？这一步只为确定本地成文需求，不执行回传。

请传入原单号或本地需求标识、实际规模和用户对文稿的原意。拆分施工单元后仍按原需求判断。DevOps 负责解释成文规则，返回应写本地稿或免写。没有提写稿与明确排除写稿要能区分。若明确要求与企业规则冲突，DevOps 说明冲突，沿原请求澄清，Maison 无需内置企业规则。调用失败也不能推定免写。外部发送另核原请求授权。

联验时用两份同为小型、未提写稿的开发请求。两份都调用提供方，按各自答复只生成其中一份本地稿，均不上传。只取材料的请求到取件为止。

## 2. 让无蓝图的微型需求也能交本地稿

有些改动只需改一处文案，工程上适合微型路径，企业流程仍要求交稿。[当前受管入口](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L3154-L3173)在微型需求要求 Story 时等待用户改为小型设计或撤回交付要求。[成文依据](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L165-L206)也依赖蓝图和绑定内容。只取消等待仍缺作者输入。

**希望保留微型工程路径，由 Maison 选择适合的写作时机。** 只要在本单正式交付前，作者能取得本次已确认的原要求、补充决定、改动对象和可验证的预期，就能据实成文。输入可直接引用已有材料，无需为写稿生成空蓝图、施工单元或验收编号。

联验时对同一个微型改动分别返回应写与免写。两次都按微型深度办理，只有前者取得本地稿。

## 3. 在成稿交付前组织独立审查，并把问题交回有权修改的人

设计质询完成时，业务稿还没有写出。即使正式设计正确，成稿也可能把“等服务端补写”写成“用户重新下单”。[当前协调器](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L401-L438)核对写入范围、非空正文与输入版本后，可以返回本地成功或准备回传。回传动作覆盖不到只交本地稿的请求。

在本地复用[零施工单元的正式设计用例](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/tests/unit/design-publication.unit.test.ts#L822-L885)时，模拟作者只写标题和换行，协调器就返回了 `local`。这个用例没有连接真实需求系统。

**希望复用 Maison 的独立执行、收件和返修调度能力。** 对启用此项审查的提供方，在作者交回后、本地正式签收或首次外写之前，安排独立角色执行插件提供的审查任务，接收与本版正文和依据对应的结论。

- DevOps 负责审查方法、业务材料、判据和问题定位。Maison 无需理解章节、阅读顺序或业务规则。
- 审查通过才交付。未完成时接续原任务。否决时保留完整意见，表达问题回写作者，依据问题回原设计责任方。修订后按新版本核验。
- 同一稿件、依据和审查范围未变时沿用有效结果。已收的否决不能因换稿而丢失，旧稿通过也不能替新稿签收。

联验时让正式设计明确禁止重复下单，稿件却允许用户再下一单。读者应能指出错误和后果。核对原作者是否拿到意见、错误版本是否同时被挡在本地签收和远端写入之前、改正后能否沿原请求继续。

## 另请确认图源处理和正文归档的边界

我们比对了两份同标 3.1.0 的构建。早期 `70249c20` 的旧插件由主会话和多个脚本分别产出正文、图源、回执和备份。[12 月 4 日加入专用写作者](https://github.com/sqsqsq/agent-maison/commit/be85e562612249f080e31693fc9b8e598c01c291)后，[当前写界](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L261-L278)只授权本次指定的那份 Markdown。我们理解它限制的是这次写作调用，既有图源等文件可以在需求目录中由其他获权动作维护。

**请指出处理关联图源的实际入口。** 正文可直接内嵌 Mermaid。需要同图 SVG 或单独可编辑图源时，插件可由哪个执行者在何时生成，并让读者拿到对应版本？若能沿现有入口完成，请给出最小示例，无需放开整个目录。

归档由脚本把获准的本地正文上传到需求系统。设计质询和设计评审稿由 Maison 负责。仅在平台要求另附已有设计参考时，我们还需确认[单正文读回](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L239-L246)以外的附件结果由哪一方接收。评审意见由 DevOps 当作需求变化处理。

以上三项能力如需改造，请分别说明建议的接入位置和可联验的行为。我们会按你们提供的接口接入，在插件侧完成企业规则、写作与审查方法、取材和更新。
