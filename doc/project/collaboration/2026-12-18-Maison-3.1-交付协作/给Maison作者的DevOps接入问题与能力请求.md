# Maison 3.1 与 DevOps 协作 · 业务稿交付的四项能力请求与接口确认

Maison 团队好，

我们正在把 DevOps 的需求入口、设计、施工和交付调度交还 Maison。用户说“开发这张单”时，Maison 按实际工作选路。内网还要求为部分需求生成一份给业务人员看的 `AR/story.md`。它和工程实现依据同一份原始要求和已确认的决定，不向工程追加要求。DevOps 负责业务文体、项目知识、内网材料及渠道对接。

**最希望先验证的是第 4 项的人改保护和第 3 项的成稿独审。** 我们复用了发布分支的零 CU 用例。模拟作者只写一个标题，协调器就返回 `local`。在这份稿件上追加一行人工文字，再次交付时重新派了作者，追加的文字被覆盖。第一次返回符合现有机械校验，业务含义的独立审查是我们的新增诉求。第二次暴露了写作前的人改保护缺口。两项都可以在现有用例上单独复现。

本次核对的是 [Br_release_3.1.0 的发布记录](https://github.com/sqsqsq/agent-maison/blob/68b14434dbf1522a627d4366bd5caa24e67bf7d4/RELEASE-NOTES-v3.1.0.md)所列构建源 `8a754522`。我们从该提交重建，包内清单摘要与收据一致，1,140 个文件逐项核过。以下源码链接固定到该提交。复现用本地夹具和模拟作者，未连真实需求系统。 这里的 AR 指内网开发需求单，CU 是施工单元，Story 是需求目录下给业务评审人阅读的说明。

## 希望 Maison 提供的四项能力

| 发生在哪一步 | 希望得到的结果 | DevOps 承担什么 |
|---|---|---|
| 1. 原需求分档后 | 统一调用所选写作提供方，传原需求编号和实际档位，按返回结果调度 | 判断本单是否写 Story，维护全部企业成文规则 |
| 2. 特别简单的需求也要交稿 | 保持真实工作深度，在无蓝图时也能给作者有效依据 | 依据本单事实组织与改动相称的业务说明 |
| 3. 交稿前核对业务含义 | 独立读者能看到该看的内容，退稿能阻止本版正式交付 | 提供读者任务、审查依据和业务反例 |
| 4. 原稿被人修改后再次交付 | 在重派作者写入前，能认出未处理的修改并保住它 | 解释改稿差异，区分文字修订与业务决定 |

### 1. 由 Maison 调用写作入口，DevOps 判断是否成文

**希望的分工。** Maison 负责受理、分档和执行。对已启用 DevOps 的开发请求，请在原需求编号和实际工作档位确定后，统一调用 DevOps 的写作入口。DevOps 判断本单需不需要 Story。Maison 只需识别决定，不需要解析企业单号、维护分档与成文的对照表或理解规则的业务原因。

**现有机制为什么接不上。** [受理入口](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/automatic-request.ts#L217-L245)先受理用户意图再取外部材料。同一条[已受理的消息](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/request-intake.ts#L187-L221)不能在分档后重新解释。[协调器](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L298-L304)遇到无意图或 `publication=none` 会直接跳过。[现有写作知识和回传动作](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/docs/evolution/extension-protocol-v1.md#L189-L203)分别服务于已经派出的作者和准备写回的平台，都不能在这个跳过决定之前回答“要不要写”。

**请提供或指出通用的调用位置。** 在原请求决定跳过写作或派出作者之前，请让已选提供方取得原需求编号和最终档位。外部单用本次指认的原单号，本地用原需求标识，不用子 CU 编号代替。结果只需区分“本单需要本地稿”和“本单免写”。应写时沿现有流程复用同版成果或派受限作者，免写时不派作者。调用失败不能当作免写。若已有公开入口，请给出一次调用及返回示例。

用户只要取件时，到取件为止。明确索要文稿、明确排除写稿和没有提到文稿是不同委托，须保留原意。冲突沿原请求澄清。DevOps 的成文答复不授予外写许可，归档或送审仍由 Maison 核实同单授权。

**联验。** 选两个同为小型、均未提写稿的开发请求，一个为 AR，一个为非 AR。两次均进入 DevOps，前者交本地稿，后者可免写。再把非 AR 换成中型，按插件规则交稿。三次均不上传。全程不向 Maison 配置 AR 前缀规则，不要求用户追加“写 Story”。

### 2. 特别简单的 AR 保持原有工作深度

**现有行为。** [分档](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/execution-scope.ts#L32-L51)给 trivial 选择无蓝图路径。[受管入口](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L3154-L3173)在该档要求 Story 时进入 WAITING，提示改用小型设计或撤回要求。[写作依据](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L165-L206)仍从蓝图及其绑定读取。只去掉等待分支，作者也拿不到合法输入。

**请求。** 保持 `trivial`（微型）工程路径，在本次改动对象与验收预期明确后、正式交付前，给受限作者一份可用的输入。原始要求及后续裁决取自本单已核的用户消息与采用材料，改动对象取自原生已确认的工程范围，预期取自本次可验证的行为要求。缺少决定时，回原请求澄清。请指出沿现有调度在哪一步能取得这些输入。无需为写稿创建空蓝图、空 CU 或虚构验收编号，也无需新增一套调度。

**对照。** 微型 AR 与同规模的非 AR 做同样的小改动，前者交本地稿，后者可免稿。两者工程深度不变，且用户均未授权外写。

### 3. 成稿后、正式交付前接收独立审查的结论

**现有行为。** [蓝图评审稿校验](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L196-L206)发生在业务稿诞生之前。业务作者交回后，[协调器](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L401-L438)核写入范围、非空正文、字节和输入稳定性，随后可以返回 local 或回传。回传脚本既不经过本地交付分支，也不能承担从读稿到退回作者的完整工作。即使上传字节完全一致，文义也可能有误。

**请求。** 能否复用原生的独立执行和收件能力，在每一版正文正式交给本地用户或写入远端之前，让启用该能力的项目提交本版审查任务？Maison 只需控制读者与作者隔离、按任务提供限定材料，收回绑定正文与依据版本的判词。通过才能放行。否决或未审完时保留原报告、问题位置和下一位处理者。换稿后旧结论不能代签。

DevOps 提供判据、读者任务和业务材料的分段方式。例如先只给首章及所引图，留原答后再读后文和核源。章节数、审稿文体和具体业务判断留给插件。表达错误退作者。正式依据有问题时，回到原有权设计流程，读者不能直接改决定。

**对照。** 本单已确认“扣款后等待对端补写，不得再次下单”，业务稿误写“再次下单”。读者能独立指出出处和误导后果，原作者收到否决，本版没有正式 local 结论或远端写入。修稿后核对新版本。已送审的稿件再次修订，旧判词不能放行新稿。只用入库成功或渠道读回不能判这条通过。

### 4. 在重新派作者前识别并保全未处理的人改

**复现。** 基于 [design-publication.unit.test.ts 的零 CU 完整设计用例](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/tests/unit/design-publication.unit.test.ts#L822-L885)。原用例及其断言保持不变。在最后一个断言后、清理临时工程前，取返回的 document 路径，保持请求、设计、插件和模拟作者不变，额外调用两次 `deliverDesignPublication(input, 'direct', author)`。测试名为“零 CU 完整设计须准入，业务稿取得整份同版评审而且仅本地交付”。以下是等价的最小复现，在该用例最后一条断言后、`finally` 之前加入。只在测试临时工程执行。上游开发仓的 `harness` 目录可用 `npm test -- --filter design-publication` 选择该套件。我们实际定向执行了该用例。

```ts
const fileToCheck = path.resolve(root, full.document!);
const same = await deliverDesignPublication(input, 'direct', author);
console.log(same.status, calls);
const note = '\n人工修订仅供试验\n';
fs.appendFileSync(fileToCheck, note, 'utf8');
const edited = await deliverDesignPublication(input, 'direct', author);
console.log(edited.status, calls, fs.readFileSync(fileToCheck, 'utf8').includes(note));
```

| 输入 | 调用前后作者累计次数 | 结果 |
|---|---|---|
| 原用例结束 | 2 | 原断言通过。正文只有标题“账本交付”及换行 |
| 原样再次交付 | 2 → 2 | local，原稿复用 |
| 追加一行模拟人工文字后再次交付 | 2 → 3 | local，41 字节变回 15 字节，新增文字消失 |

[重派条件](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L401-L421)将输入变化和当前正文摘要变化都送到作者。原用例的模拟作者每次都写同一标题。这次对照证实，协调器在未处置人改时允许再次写入。真实作者会如何处理这段文字仍需实测。归档脚本此时尚未执行。

**请求。** 请先比对 draft 中的路径、摘要、输入依据和当前文件。内容和依据都不变则复用。若正文已偏离上次记录，哪怕设计也同时改变，先保住当前文件，返回等待处理的原因与原请求续办位置，暂不重派写入。摘要只能说明文件变过，不能推断是谁改的。

DevOps 负责对照被评版本、当前稿与来稿。由原请求的有权人决定保留、合并或放弃哪些改动，涉及业务变化时先修正式依据。请说明沿哪个原生入口交回处置结果、如何按已确认版本恢复写作或核验。对更早的评审稿，若 Maison 只保留引用，请明确哪一方能在送审时取得并保存对应原件。

**对照。** 重放上表最后一行，处置前作者调用数保持 2，人工文字仍在，未获处置的稿件不能外发。有权人确认保留人改后，续办应保住该行，再分别核新版审查和外写许可。只改正式依据、当前文件仍等于上次作者稿时，仍能按原流程修订。另请分别验证受管与归档路径，本次对照只覆盖 `direct/local`。

## 请确认四个现有接口的适用范围

下面几项请先指到公开入口、调用示例或测试。能用现有能力完成的部分，我们直接接入。若某项由宿主自管，请说明 Maison 认到哪一步为止。

| 要验证的动作 | 目前能证明什么 | 请帮忙确认 |
|---|---|---|
| 5. 主动刷新同一单的外部材料 | [取材复用](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-source-acquisition.ts#L192-L202)可在本地绑定有效时直接返回。对普通续办这是正确行为 | 用户明确要求“重新取这张单的最新材料”时，如何把新批次送回同一在途请求？哪些结果可复用，哪些需重核？DevOps 负责取回和比较。刷新不更新覆盖许可 |
| 6. 单份 Markdown 以外的交付 | [写界](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L261-L278)保护单个文档。[回执核验](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/design-publication.ts#L239-L246)只覆盖本次正文载荷 | 用户明确要求可编辑图源或渠道必交设计附件时，何处能授权独立动作并接收逐件结果？正文成功、必交附件失败时，需分别报告，不能判整单已提交。作者仍只写正文 |
| 7. 设计采用的知识传到工程独核 | [知识装配](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/utils/knowledge-context.ts#L194-L205)区分作者与其他角色。[工作单元签发](https://github.com/sqsqsq/agent-maison/blob/8a75452264fcd23c571ee73fd42e987d2f1d09b0/harness/scripts/goal-phase-runtime.ts#L4115-L4118)仅为作者追加这段扩展输入 | 请用一条已采纳的项目规约示范，独核者从哪份正式输入追到原文及实际责任对象？请分别走 Goal 单结果无 CU 和多 CU。DevOps 自行核实际代码与反例，不要求向所有人重复广播 |
| 8. 交付结果和活动记录 | 原生调用记录有活动数据，受限业务作者只可写正文 | 对直接工作和受管运行，哪一处公开结果可核本单身份、实际开始和完成时间、复用及未执行？哪个原生角色在什么时点能读到这些事实？我们负责写项目统计与 Git 归属，不请 Maison 管理我们的账本 |

## 双方怎样一起验

建议先用已有完整设计的本地用例验证第 4、3 项，再单独验第 1、2 项。外部写入先用模拟提供方，未经授权零写入。保留同一请求的输入、调用次数、实际文档和正式返回，明确每次究竟验到哪一步。

我们会自行处理旧 Spec/Plan 绑定退出、插件安装与接入、写作知识、业务检查方法、对接脚本及测试迁移。内网平台负责证明条件写和写后查询能力。正常流程不要求绕过必交件，也不需要为 Story 新建并行调度器。

请按第 1–8 项分别回复。已有能力请给入口和最小示例。需改造的请说明适合由哪一方承担、能用什么结果验收。暂不支持的请标明限制，方便我们据此安排联验和旧实现退出。
