# 2.0.9 讨论草案：DevOps 与 Maison 的职责边界及资料纠偏

2026-12-03，维护设计者按用户授权记录。本稿承接本次职责澄清，与[原立项草案](2026-12-02-承接2.0.8正式双案实跑结果.md)并列。核查对象为 Story 开发树 `1c8cd631`，实际集成的 [Maison 3.1.0 发布清单](../../../../demo/framework/RELEASE-MANIFEST.json) 固定源码 `70249c20`。范围限 interactive。此稿记录需求决定和源码调查，三批步骤与派发状态见[2.0.9 总方案](../../../plan/2.0.9/2026-12-02-源头闭环与成文机制收敛/00-实施方案.md)。

## 已确认的决定

| 对象 | 用户已确认的边界 | 应保住的场景 |
|---|---|---|
| 范围说明 | “每单都问整体做还是拆开做”是旧流程。按版本澄清指南与流程图。 | 2.x 材料确认后进原生蓝图；已有授权直行，确需人裁决的范围变化仍可问。1.9.9 使用者仍能取得对应版本的说明。 |
| 六个施工阶段 | 用户选择“全部交 Maison 裁定”。阶段是否阻断以及故障怎样影响阶段结论归 Maison。DevOps 提供 Story 和项目知识的依据、事实、缺口及其影响。 | Spec、Plan、编码、检视、UT、测试各自真正需要的知识仍在决策前送达；必需依据缺失要能被实际负责人看到。 |
| 蓝图独立质询 | 用户选择“统一由 Maison 负责”：任务、派发、首次读序、修订复核与结果合同归 Maison；DevOps 补需求原件、正式人答与适用知识，消费绑定当前蓝图的质询结果。 | 本端真实阻断先回蓝图；合格的外部待决保留责任方和解锁条件。业务 Story 的独立成文审查继续由 DevOps 负责。 |
| 版本与依赖 | 用户选择“本版全面收敛”：文档、六阶段规则、蓝图质询及全部已识别的内部模块调用进入 2.0.9 核对和处置，作为本版冻结条件。 | 按每项业务职责、真实消费者及替换后证据签收，保留已经证实的知识送达、来源、身份、恢复等能力。 |

**用户对接口问题的纠正（原话）**：“应该要反问，devops为啥要使用maison的内部接口，是否是必须的，比如要调用maison已有的校验能力？那为什么必须有devops主动调，而不是maison自己调？关键看合理性和必要性”。

每组调用先回答三个问题：撤掉 DevOps 的主动动作，哪条真实链会缺什么？Maison 在哪一步已经承担，结果对当时消费者是否可得且属于同一对象？DevOps 需要发起该动作，还是只需取得结果？共享函数、独立进程和公开 CLI 可能承担相同动作，也可能有不同返回值或副作用，须沿实际路径区分。没有预先批准新增 32 个接口、全量包装、例外白名单或新调度层。

## 此前核实的事实

1. [演进记录](../../../EVOLUTION.md)记载 2.0.5 撤销独立范围与会议关卡，实施提交 `552f8c90`。[README](../../../../README.md)明示适用于 1.9.9，[交付流程图](https://github.com/sqsqsq/SimulatedWalletForHmos/blob/498182fecbd7f9fd1b4e87f70424aff583415f9e/doc/release/%E9%9C%80%E6%B1%82%E4%BA%A4%E4%BB%98%E6%B5%81%E7%A8%8B.md)仍画旧关卡。[2.x 流程说明](https://github.com/sqsqsq/SimulatedWalletForHmos/blob/498182fecbd7f9fd1b4e87f70424aff583415f9e/doc/release/Story-Extension-2.x-%E5%AE%8C%E6%95%B4%E4%BB%8B%E7%BB%8D.md)和当前 [Story 入口](../../../../extensions/devops/base/skills/story/SKILL.md)给出材料确认和必要问答。
2. [manifest](../../../../extensions/devops/manifest.yaml)分别注册阶段作者知识、六个 post-check 和 verifier 前输入。六个检查将 problems 或主体抛出的异常统一报 BLOCKER；仅 warnings/skipped 走提示。扩展子进程本身启动、超时、输出失败仍由 Maison dispatcher 默认报 MAJOR。Spec overlay 有两条 BLOCKER；Plan 有两条 BLOCKER 加一条 MAJOR，均合入原生 verifier。知识义务的实质对应有独有材料，通用接口质量与一般流程的再次裁定存在重叠。
3. 八问来自 [Maison 蓝图工作流](../../../../demo/framework/skills/reference/app-component-blueprint-workflow.md)，首次验证陌生读者能否从正文讲清方案、取舍、调用分工、存储安全、异常恢复、施工、文件和验收，然后核原件。DevOps 于 `647ee702` 增加隔离首读任务；[当前提取器](../../../../extensions/devops/base/hooks/shared/questioning.mjs)匹配“回答下列八问”和八条编号，失败即抛错；投影锚点与紧随的“技术与追溯参考”标题不符时，首读边界标未成立，技术质询可继续。用户提到的最新 Maison 减重 Plan 原件尚未与本地可核的历史方案对上，具体相容性待该版本原文核对。
4. [加载器](../../../../extensions/devops/base/hooks/shared/framework-access.mjs)从目标工程 framework/harness 注册 ts-node 并按相对模块路径 require。DevOps 全树显式字面量 .module 调用静态去重共 32 个不同路径，其中访问层自身 47 处、26 个路径，另外 7 个 .mjs 使用同一加载器并增加 6 个路径。此数不含传递依赖，不表示一个请求执行了 32 次；蓝图字段的版本合同与内部导出函数依赖分别判断。

## 业务动作核查（一）：先判断由谁发起

**蓝图建立、校验、渲染与质询。** 固定版 [Maison 的 interactive 设计入口](../../../../demo/framework/skills/project/component-design/SKILL.md) 已由设计负责人运行 prepare-design 获取扩展输入、写设计并预检、生成评审稿，由主执行者按[原生工作流](../../../../demo/framework/skills/reference/app-component-blueprint-workflow.md)派独立读者、接回后修订再复核。DevOps 此时提供已采用的原件、稳定版本、实际人答及知识即可。Story 自己接收业务请求时，若蓝图尚未准备，应在已有授权内衔接原生设计入口；“谁引导进入原设计”与“谁自行编排八问、续话、登记和准入”是两件事。当前 [readBlueprint](../../../../extensions/devops/base/hooks/shared/framework-access.mjs) 的多次加载还比较读取期间 canonical 与权威文件是否改变，不可单按重复行数删。目标是读同一蓝图身份对应的原生结果并核 Story 自身材料采用、投影及来源；已有结果若无有效身份、或只对旧 revision 成立，就回原设计负责方。**未证明**固定版 interactive 一定产生可独立取回的完整同候选质询回执；受管设计/Goal 的 writeBackAdmission 不能作为 interactive 已有写回的证据。

**纯 Story 与施工的边界。** Story 交阅读稿可没有施工单位。外部远期待决具备负责人、需用时间、解锁条件且不妨碍理解本期时，已有测试覆盖“草稿、可成文”；真实本端问题或独立质询的 blocker 仍须回原设计处理。Maison 对命中当前施工切片的未知项有自身准入规则，不让 DevOps 重命名、降级或强求整份蓝图施工准入来签业务阅读稿。[原生准入](../../../../demo/framework/harness/scripts/utils/blueprint-admission.ts) · [成文门](../../../../extensions/devops/base/skills/story/scripts/core/flow/routing.py) · [已构造覆盖的边界](../../../../test/tests/test_design_handover.py)

**系统取材与正式反馈。** DevOps 是材料、有效答复与本轮输入的生产者。系统单信封需在发布前校验版本、authority 和原字节；本地来源可直接提供原生 scope item。Maison 已有预蓝图的 `check:component-blueprint --materialization … --json`，应验证能保持“坏信封不发布”后退出私有加载。反馈另论：原生 validator 判候选资格，蓝图 owner 决定是否采纳，DevOps 要证明本轮反馈确实送的是当时那版原话。目前公开 `--feedback` CLI 在固定代码中只返回问题，桥还取候选 rulings/facts；不能用退出码替代候选或采纳。若资格处理完全回 Maison，先核 Story 是否还需要候选本身或只需有身份的接收及采纳结果。与本轮反馈的精确来源关联可保留在 Story，避免只为查询关联决定再校一遍完整蓝图。[材料生产](../../../../extensions/devops/base/skills/story/scripts/core/materials/scope.py) · [原生 CLI](../../../../demo/framework/harness/scripts/check-component-blueprint.ts) · [反馈的实际消费者](../../../../extensions/devops/base/skills/story/scripts/core/flow/update.py)

**CU 就绪、接受与修订。** 执行真正的 accept/readiness/revise 属于获授权的 Maison 设计 owner。现有公开 readiness 输出 inventory、ready_ids 和文档结果，还可能调和引用或物化投影。DevOps 同名 readiness 包装在交付面未找到自身注册以外的调用；可列为退场候选，保留正常使用的原生命令。内容修订仍有实际消费，已确认的 CU 不能靠“再接受一次”修订；固定版公开文档指向原生 reviseChangeUnitContent API，未找到等价公开 CLI。应从明确的设计修订交接验证原 owner 能在 interactive 接手并写回，DevOps 再读新版本与受影响单位；切换前保留该合法场景。[原生命令行为](../../../../demo/framework/harness/scripts/check-change-unit.ts) · [文档化的修订方式](../../../../demo/framework/docs/concepts/blueprint-design-inputs.md) · [现行接续](../../../../extensions/devops/base/skills/story/phases/design.md)

## 业务动作核查（二）：阶段知识、判定与恢复

**冻结之前和写稿之后是两个时点。** Maison 的 `prepare-blueprint-design --phase spec|plan` 负责物化本阶段所需原生投影；这不等于冻结范围。在当前 interactive 作者路径，DevOps 通过 `knowledge-task --freeze-scope` 调原生冻结函数，随后才取正式知识任务。现有 Harness 也会冻结，但位于阶段产物进入检查的时机，不能证明这次调用已经发生在作者写稿前。真实需求是“按确定的 CU 范围写稿”；应先核原生作者入口可否安排准备、冻结并给出可消费结果，再由作者读取同范围的知识。无候选、仅预览、已有合法冻结及更新后范围修订要分别验证。直接删除现在的桥会让部分作者只能拿预览或先写后冻。[原生投影](../../../../demo/framework/harness/scripts/prepare-blueprint-design.ts) · [原生冻结时点](../../../../demo/framework/harness/harness-runner.ts) · [知识任务消费顺序](../../../../extensions/devops/base/skills/story-knowledge/SKILL.md)

**知识由 DevOps 生产，输入选择与产物身份由 Maison 决定。** 当前 Harness 先在进程内解析 selected inputs、再用 SpecLoader 读取本阶段产物。阶段扩展运行在独立子进程；固定版 hook payload 只带 projectRoot、phase、feature、profile、事件和个别诊断，并未给完整 resolvedInputs、本次需求正文、原生检查结果或 diff。因而 DevOps 的 readFeature 才重建同阶段选择并缓存本进程结果。要保留的是绑定当前对象的验收、契约、用例、required_outputs 及来源身份，区别“上游合法复用的输入”和“本阶段确实写出的产物”。优先沿原生上下文找到同轮结果；无 run 的 Spec 还要保留来自文件或显式 inline 正文的真实身份。不能凭同名本地文件替代，也不能仅凭“原生已经算过”删读取。作者动笔前与 verifier 收件时是两个消费者，绑定到了 Skill 只证明入口存在。[原生装配 L1116 起](../../../../demo/framework/harness/harness-runner.ts) · [HookDispatchPayload L23](../../../../demo/framework/harness/hooks-dispatcher.ts) · [readFeature](../../../../extensions/devops/base/hooks/shared/framework-access.mjs) · [Plan 必审集合](../../../../extensions/devops/base/hooks/shared/review-inputs.mjs)

**逐阶段保住什么，按什么条件去掉重复工作。**

| 阶段 | DevOps 有独立来源的材料和事实 | Maison 的职责／直接撤掉的风险 |
|---|---|---|
| Spec | 本 CU 适用规约原文、蓝图义务、验收承接引用 | 原生管验收结构及设计来源。应核 spec.md 与原生选中验收的实际对应是否已有等价检查，单纯章编号格式不宜由扩展封阶段。 |
| Plan | 契约实体的 must、选中模式角色、逐结果统计点、Story 当前承诺、必审知识的实际文件与篇别 | 原生管契约、用例及可施工性的通用核验；移除重复裁定时必须保住扩展依据真实进入原生 verifier。 |
| Coding | 由已激活规约产生的探针依据和实际命中位置 | 原生已计算 Git 基线及变更范围。预测文件、真实改动和缺基线是三种不同证据，当前 hook 没有完整现成集合。 |
| Review | 已确认的规约义务对应到哪些实体与修改点，各点已核/未核及依据 | 原生拥有代码检视与阶段 verdict。仅保留有目标知识依据的覆盖事实，避免做第二次通用代码审查。 |
| UT | 哪些义务需单测、引用哪些已生效验收 | 原生已有 AC 覆盖和 DAG link；验证能对应到具体知识义务之后再撤重复扫用例。 |
| Testing | 哪些已承担义务要设备或其他运行证据、缺的是哪份结果 | 原生拥有测试阶段结论，DevOps 给出本项目证据需求及已见/缺失范围；真实设备未联调保持未测。 |

**禁用 verifier 或没有 request 的路径值得单列。** 原生 checker 先于 post_check；pre_verifier 等钩子先于签发资格判断。只有实际签发时，promptFragments 才进入审查材料和提示；纯告警和 skipped 因此不一定有持久的接收者。现行扩展的五条 Spec/Plan 语义 overlay 能并入提示，报告中的扩展 FAIL 可被原生消费；仅有 overlay 的 ID 不自然成为原生模板规定的必审行。目前仅 Spec/Plan 另核报告形态和扩展行；Plan 的知识判项还绑定实际必审输入。历史首报摘要有保护同 subject 报告不被静默改签的用途（C08），需要先证明 Maison 的原生绑定能覆盖该保护与合规纠错，再处理本地重复登记。六阶段的办结权始终按已裁定的 Maison 所有权设计。[原生签发时序](../../../../demo/framework/harness/harness-runner.ts) · [原生证据判定](../../../../demo/framework/harness/scripts/utils/verifier-evidence.ts) · [扩展侧当前报告校核](../../../../extensions/devops/base/hooks/shared/verifier-report.mjs)

**Q1 已撤回。** 本轮没有找到逐条登记“未独审”的实际消费者。保留既有 Plan 宿主扩展章、实体契约和已签发请求中的知识依据；没有签发请求时按实际发生的行为取证。六阶段结论由 Maison 裁定。

## 业务动作核查（三）：32 个直接模块的去向索引

以下按**主要用途**归组，每个路径记一次；同一模块的其他用途在相应行注明。模块均相对 `framework/harness/`，不带目录的工具名在 `scripts/utils/` 下，根目录模块另标。这里的“保留”指业务场景或输入，不能据此推出必须保留它当前的内部加载方式。

| 业务动作 | 直接模块（去重） | 为什么现在由 DevOps 调；Maison 已做什么 | 撤掉影响与本版主张 |
|---|---|---|---|
| 从当前蓝图开始成文 | `component-blueprint-path.ts`、`scripts/check-component-blueprint.ts` | Story 开始写正文前需要本版蓝图、投影和质询事实。原生设计流程本身已预检、渲染并核 canonical；Story 的 readBlueprint 又加载、校验，访问层还另求一次 admitted。 | 同一次读取的原生校验问题可复用；固定版 evaluateDesignPreparationEntry 再做一次近同校验且枚举 CU，而调用处只取布尔值。先消除此重复，保持当前字节/revision 与投影同源、草稿业务可读性及施工门分开。原生已签结果的跨命令新鲜度仍要证明。 |
| 采用材料与反馈 | `blueprint-requirement-traceability.ts`、`blueprint-host-seams.ts` | 原生解析 scope、source_ref 片段和权威、验证系统源信封及反馈；Story 另有 materials.json、正式人答、采用版本和反馈去向。 | 通用校验归原生；DevOps 提供其拥有的输入并做版本对照。可用原生 materialization；反馈 CLI 文档与实际返回候选 ID 的差异需核。不能删来源绑定或把候选资格当作已采纳。 |
| 质询与复核 | `blueprint-questioning.ts` | DevOps 当前取原生 requiredQuestioningScopes，计算本轮候选身份，再拼首读载体；首次八问再核原件是 Maison 已定的读者流程。 | Maison 组织任务和原读者复核；DevOps 接收绑定本轮候选的结论及必要反馈依据。八问和中文标题的抽取随交接退出；删除前核一次 interactive 首次及修订复核。 |
| 将知识义务挂到本 CU 的真实设计对象 | `blueprint-addressing.ts`、`blueprint-skill-projection.ts` | 原生维护稳定地址、目标关系与 typed 验收投影。DevOps 按实际设计地址找本 CU 所承担的规约、模式、埋点和 Story 摘录；蓝图阶段还可能没有 CU，需对单个目标取共同验收。 | 取用原生已解析的目标、范围及对应验收；由 DevOps 关联知识。当现成投影只有 CU 整体、没有逐目标位置时，先核具体缺口。不能靠拼地址前缀或合并同编号掩盖未归属。 |
| 校验 DevOps 自有知识数据结构 | `lite-json-schema.ts` | 校的是 DevOps 的 knowledge-application.schema.json，而 Maison 调该工具主要校原生合同。 | 这是 DevOps 有理由主动做的结构校验。可寻受支持的通用校验方式，保留激活身份、must、模式角色和错误定位；无需 Maison 替扩展解释项目知识。 |
| 识别活动施工单位、解析 Feature 与蓝图关系 | `feature-identity.js`、`change-unit-path.ts`、`component-closure-inputs.ts` | 原生接受/就绪时给 CU ID、路径与清单，部分对象已经退役。DevOps 的交接、usage、跨需求读取及 update 仍要认回父需求。 | 有同轮 inventory/ready_ids 时消费；独立查询时需要同身份的有效清单，不能用可读文件夹名猜，也不能把平铺 Feature 和 canonical CU 混同。保留零 CU 与退役单位边界。 |
| CU 设计准备、readiness 和内容修订 | `change-unit-design-preparation.ts` | Maison owner 有 accept/readiness 入口。readBlueprint 额外求 admitted；扩展还导出 readiness 包装和 revise 写桥。 | 三个用途分开：去重复 admitted 求值；无生产消费者的 readiness 包装可退，真实原生命令保留；revise 原生写入随有权设计 owner 交接，保留原单位身份及已冻结修订边界。 |
| 锁定施工范围 | `feature-execution-scope.ts` | DevOps 为动笔前取正式知识而触发冻结。Maison Harness 调同函数，但一般在阶段产物核验时；prepare-blueprint-design 负责投影，不等价于冻结。 | 把“何时冻结”放回原生作者流程；已有蓝图/CU 身份即可先送知识；写入接口、验收或契约前须取得 Maison 本阶段选定的对象和范围，再撤仅为取知识主动冻结的入口。避免为取知识先跑一遍完整阶段检查。 |
| 取当前阶段的有效输入和产物 | `feature-track.ts`、`goal-manifest.ts`、`goal-run-creation.ts`、`spec-loader.ts`、`capability-resolution-entry-input.ts`、`capability-resolution.ts`、`runtime-policy.ts`、`workflow-loader.ts`（后者与 spec-loader 的路径分别为根目录 workflow-loader.ts、scripts/utils/spec-loader.ts） | resolveFeature 复算有效范围、track/workflow、能力绑定和输入选择；零 run 的 Spec 还需按文件/inline 原文核绑定。Maison runner 在同轮选好 resolvedInputs 并用 SpecLoader 读取实际产物。 | 能吃同轮原生结果的 hook，应退出重复解析；作者先于 runner、或独立 update/报告路径没有该输入的，逐场景核已有出口。仅消费本 CU 的有效验收/契约/用例及身份，不把继承输入当作已写出的阶段产物，不使用别的 run 猜当前范围。 |
| 更新后知道哪段证据失效、当前还能否收工 | `phase-evidence-manifest.ts`、`verify-feature-completion.ts`、`check-disposition.ts` | 原生 assess/阶段证据计算当前新鲜度、完成与发布阻断、可披露项；DevOps 在 update、usage、阶段收口里展示对应单位和指定阶段链的事实。 | 历史 summary.closed 和当前状态必须分开。先比对公开 assess 的阶段投影、feature_assessment.current_disposition 和指定有序阶段链；公开出口的计算范围、结构或传播失效原因不等价时记录差异。DevOps 可查询，但不另作完成/发布裁定，也不以会写状态的 revalidate 替代只读查询。 |
| 编码阶段定位实际改动和知识探针 | `git-diff.ts`、`diff-scope.ts` | 原生编码/检视/派审已为本阶段取基线、实际改动及审查材料；DevOps 当前重取，以免只看预测文件便判某义务没做。 | 优先消费原生对应范围，DevOps 做项目探针或提供知识依据。当前 hook payload 没有全套文件集合；应保留“仅有预测、缺可靠基线、已知真实改动”的区分。不能把判不了变成失败或通过。 |
| Story 独审看图和保真能力 | `multimodal-probe.ts`、`profile-loader.ts`（根目录）、`fidelity-shared.ts` | 原生 Spec 使用自身 Feature 和执行身份生成保真/能力裁定；Story 独审是独立对象，以本需求采用的原始材料和本版蓝图构造身份。当前 DevOps 算静态参考，不会因配置可看图就证明读者看过图。 | DevOps 保留素材送达和审查结果；核哪些能力事实直接来自当前宿主/原生投递，哪些需要 Maison 对该 Story 对象给出通用裁定。不能借另一个 Spec 的决定、也不能为读取结果去写它的状态。 |
| 安装升级与物化后核验 | `extension-inspect.ts`、`config.ts`（根目录；也被 Feature/报告路径、视觉配置使用） | 安装/物化已归 Maison；entries check 与 adapt-scan 再取启用态、桥、配置与失败原因。已在固定版 demo 上只读运行原生 extension.ts inspect devops --json，拿到 extensionRoot、manifest、enabled 和 8 条桥记录。 | 安装观察可改消费已有 JSON；需保留“宿主根清单 / 插件自己的清单”区别、未安装/不支持的诊断，并迁移发布与测试工具的真实调用者。config 用于报告位置时仍需支持自定义 reports_dir_pattern、尚无报告与 CU 物理目录。 |
| 读取依据、依赖重定位与扩展自写文件 | `project-relative-path.ts` | 原生对蓝图来源、绑定依赖和工程边界各有既定规则；DevOps 另需保护自己 --out 的真实落点。 | 前两项随原生来源与绑定对象消费；输出路径校验是 DevOps 自己写文件的必要责任，应保留真实边界及正常新目录写入，择已有受支持路径能力。不能把“用同一模块”误判为“同一业务调用”。 |

相关源码：[知识判断及原生地址/投影](../../../../extensions/devops/base/hooks/shared/knowledge-application.mjs)、[正式作者任务](../../../../extensions/devops/base/hooks/shared/knowledge-task.mjs)、[读源、差异与阶段身份](../../../../extensions/devops/base/hooks/shared/framework-access.mjs)、[update 消费阶段事实](../../../../extensions/devops/base/skills/story/scripts/core/flow/phase_facts.py)、[编码探针入口](../../../../extensions/devops/base/hooks/coding/post_check.mjs)、[原生只读 assess](../../../../demo/framework/harness/scripts/assess.ts)、[安装核验消费者](../../../../extensions/devops/base/skills/story-adaptation/scripts/entries.mjs)、[原生 inspect JSON](../../../../demo/framework/harness/scripts/extension.ts)。

## 取证和决定边界

- 已核固定源码合同及其生产者/消费者；安装 inspect 已有一次真实只读 JSON 回执。其余以正常 interactive 的源码时序及已有回归为据，尚未运行删除前后的迁移对照或正式模型 CLI。
- 优先可以消除的冗余：同次蓝图读取重复判断准入、DevOps 无实际生产调用的 readiness 包装、安装检查重复直取 inspection 内部实现。分别要保当前字节一致性、原生有副作用的真实 readiness 入口、安装/发布/测试消费方的错误语义。
- 需继续查明的现成承接：当前候选的 interactive 质询结果及关联原回复、动笔前的有效冻结输入、本轮 hook 可取得的原生选中输入、对指定阶段的处置与新鲜度、Story 独审真实视觉能力。只提出业务场景和缺失结果；尚未据此要求新增平台接口或改 Framework。
- 验证时用同一组需求走“本地材料／系统单、纯 Story 零 CU／获准到 CU、首次质询／修订复核、正常阶段派审／未签发、既有冻结／设计变更、跨 CU 及自定义路径”中受改动影响的分支。开发态核对象、字节、时序、送达和故障可见；真实模型是否正确使用输入留正式 CLI。已定的 Maison 所有权与范围不重问。

### 阶段输入这组八个依赖具体在做什么

前表的八项由同一个业务需要串起，保留能力时要逐段找承担者。固定版 [resolveFeature 与 runlessRequirement](../../../../extensions/devops/base/hooks/shared/framework-access.mjs) 可与 [harness-runner 的原生解析](../../../../demo/framework/harness/harness-runner.ts) 按以下顺序对照：

1. `goal-run-creation.ts` 用于识别当前有效范围来源与是否冻结；`feature-track.ts` 读取轨道声明，也负责无 run 时取得原需求绑定；`runtime-policy.ts` 把声明解析为本阶段实际轨道。去掉重建的前提是原生结果给出本次有效范围/身份，而不是拿目录里“最近一轮”充数。
2. `goal-manifest.ts` 在无 run 的 Spec 场景恢复明确传入的原文或需求文件；`capability-resolution.ts` 除选择本阶段绑定外，也检验恢复的原需求是否与已冻结依赖一致。首次使用 inline 原文和从文件恢复有不同输入，不应靠开发者猜一份近似文本。
3. `capability-resolution-entry-input.ts` 组装原生解析的入口，`capability-resolution.ts` 给出 selected input 的状态、值与 binding；`workflow-loader.ts` 提供工作流 schema 版本，用来判定无 run 的 Spec 是否须恢复原需求；`spec-loader.ts` 读取本地已有产物及按本轮输入装配的阶段规格。应追的是消费方最终见到哪份 acceptance/contracts/use_cases、是否还待作者生产、哪一项过期或不可用。是否需要个别模块继续由 DevOps 加载，要在这些结果可取得后判定。

**记录来源与后续验证。** 本轮交叉核了 DevOps 开发源和固定版 Maison 的数据流；原给定理由包括 2.0.0 提交 `43035b62`（接回目标工程原生实现与宿主物化）与 `647ee702`（首次隔离首读）。现阶段的结论是职责判断与替代路径初核，并非已完成迁移或签收。32 个显式依赖已与上表逐项比对，没有遗漏或重复计入；另外 7 个调用文件为 adapt-scan、entries、knowledge-application、knowledge-task、questioning、review-inputs、writing-plan。应随着实际承接结果更新本稿。
