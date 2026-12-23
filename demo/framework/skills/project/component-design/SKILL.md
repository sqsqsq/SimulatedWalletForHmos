---

name: component-design
description: Create or continue component design using the unified request envelope. Trivial changes keep their direct path and any Story obligation. Small requests use a compact form of the same blueprint and its review document; medium/complex handoff retains admitted design and applicable CU readiness. Complete only the requested work; never enter the P2 selector, Goal Mode or P3 closure.
---

# Component design（创建或继续部件设计）

> **用户确认 UX**：[user-confirmation-ux.md](../../reference/user-confirmation-ux.md) · `design.formality_routing` / `spec.terminology`（术语消歧确认） **P3 设计输入与职责边界**：见 [蓝图设计输入](../../../docs/concepts/blueprint-design-inputs.md)，只完成请求指定的设计工作，不自动进入施工。
> 统一前门先复用已有依据。仅在未解决的语义缺口影响设计或交付时沿适用确认点处理，分类格式缺口可继续。其余步骤沿用所调 Skill 的确认点。

**需要部件设计的请求统一经过这里，外框先按统一前门确定。** 组织侧把这个活动称为 **Story Design**；Maison 侧唯一 canonical 设计产物是**部件演进蓝图**（Component Evolution Blueprint）。

本 Skill 只编排 P1 蓝图内部工作流与 P2 设计准备段，自身不直接写 canonical CU、不启动 Goal Mode。

拆分或修订 CU 时，作者须明确选择 `design_refs`，并包含所有 touches 目标。整批活动 CU 必须认领与组装同源的必需设计义务：变更视图里的变更节点与 runtime flow、每条关系和契约、仍需交付的决定，以及每条当前需求的蓝图承载。每项至少一个责任 CU；不要求每个单元重复认领，跨 CU 的关系通常由消费方承担本侧证据。接受、修订和 readiness 会列出未认领的地址，作者据此修正候选，不能等到组装时才处理。

未变且仅供理解的依赖、消费者、相邻场景不列为本单元交付选择；但它们若已声明变更或承载当前需求，须由适当 CU 显式认领。依赖闭包仍由机器按需解析校验，不回写引用或分配负责人，也不按验收编号裁剪已选内容。已有 CU 的归属错误通过原内容修订入口处理，不能静默删引用或手改 canonical。

## 触发条件

- “新需求 / 要改这个功能 / 这个 Story 怎么做 / 建部件设计 / Story Design / 继续设计 / 查看或质询蓝图 / 调和蓝图”
- `/component-design <blueprint-id>`

## 先读请求与已有产物

设计用户入口统一为 `/component-design`。按 `blueprint_id` 和配置的 `paths.features_dir` 读取同一演进工作区的 canonical 蓝图、已有 CU 及其引用；复用既有 resolver，不另建登记或模式字段。先明确用户本次需要的结果，再从尚未完成的步骤继续：

- 新建需要设计的需求：先消费下方统一前门；短设计沿原请求完成，获准完整交付且需要完整设计时，沿原蓝图准入、首次 CU 分解与 readiness。
- 已有草稿未 admitted：继续未完成的来源、设计和检查；用户只要求局部操作时到此结束。
- 查看、解释、检查或评审：读取当前设计，复用 P1 质询与既有 publication/feedback 接缝。**只读请求不修改 canonical 设计**，发现问题先报告；不得因已有蓝图就自动执行调和。
- 仅查询业务 Story 是否仍是独立审读过的版本或当前交付状态：持有本单 `request_file` 时，在 `framework/harness` 执行 `npm run --silent check:component-blueprint -- --project-root "<宿主绝对路径>" --request-file "<项目相对原请求路径>" --publication-status --json`。按 `publication.review.current` 及 `review.required` 回答独审适用性，整体完成度另读 `publication.complete`。不执行准备、交付或 Goal 续跑，不受理新的问话为本单更正。[只读查询入口](../../../docs/operations/project-entry.md#story-同版状态只读查询)
- 仅刷新评审稿：按蓝图及有效 CU 用 `check:component-blueprint --write-review --json` 重建成稿并实际打开。图题沿图 `label` 润色，真实变化返回负责的原字段并按原流程修订核验。
- 仅重入、查看或重跑 checker **不增加 revision**。新事实、被接受的权威裁决或冲突解决才按 P1 调和规则形成正式修订；意见、建议与未接受反馈不自动升 revision。下游由各自权责重新派生。
- 用户要求完成设计交接且蓝图已 admitted：0 CU 从第 3 步首次分解；已有 CU 复用并在第 4 步
  派生 readiness，**不重复创建 CU**。仅指针漂移由框架原位升版；同一未完成活动 CU 无运行或已停住时经 consumer 同 ID 内容修订，running 返回 busy；完成后新增工作或拆分/合并/迁移才新建 ID。

已有设计的局部请求不重走新需求判定或来源物化；涉及新独立请求时仍消费统一前门事实与真实来源。
局部操作不强制跑完分解和交接，不选择 CU、不启动 Goal Mode/P3。

## 先消费统一前门（第 0 步）

完整规则与判例只在 [project-entry.md](../../../docs/operations/project-entry.md)。所有产品修改先核原始请求、已确认范围、已有预期/设计及实际源码，在首次选路、设计写入或产品写入前，把七项值、具体理由和可读路径发在正常可见助手文本。起步需要完整设计时，先取得 admitted 设计与真实 CU 准入再施工。未知须说明所缺依据，获准完整开发时沿原入口继续设计准备。只有影响正确交付、查证后仍无法解决的业务决定才沿原确认点求解。

- **原请求入口**。前门主 Agent 根据真实用户原话指认单据和稿件原意。直接用 `check:component-blueprint --prepare-source --session-ref <原生用户来源> --design-intent <JSON> --json`，受管新开入口使用同样的证据，字段和实例见 [统一入口](../../../docs/operations/project-entry.md)。未提稿件为 `unspecified`，明确拒绝稿件才是 `none`，明确要稿为 `local`，获准同单归档为 `archive`。用户只说不上传时仍可按项目规则成文。用户正文可直接写出单号，也可用成对的行内引号或反引号只包住单号。整句引文、包含单号的行内代码命令、代码块和块引用都不能作为取材依据。归档另须有未引用的“归档”或“送审”。读取 `source_refs` 和 `material_sources`，在同一原生对话公开七项、理由和本批实际文件出处，再继续同一个 request 或 Goal。根据本单已核来源、实际规模和宿主选择准备适用的企业规则决定。规则启用的普通本地请求也消费该决定，即使没有 `design_intent`。
- **设计终点与施工待批**。普通“做设计”沿原交付终点，原话明确“只做设计”“不要实现”等止步限制才提交 `design_only: true`。只有用户明确要求未经批准不能开工，才提交 `construction_waits_for_approval: true`。归档待批只暂停归档，独立且已获授权的施工沿原请求继续。同单用户明确批准施工时提交 `construction_waits_for_approval: false`，省略该字段沿用原值。提交更正时外层 `--session-ref` 可省略或仍传原请求引用，更正引用放在 `--design-intent` JSON 的 `session_ref`。
- **本单需要 Story**。消费协调器准备的本单决定，核对写作提供方、正文位置及缺失项。仅实际需要归档时检查回传绑定。特别简单的直接修改保留原档位，按前门返回的 `publication.output_root`、`publication.document` 和 `steps` 执行。有施工前归档依赖时执行 `publication.construction_command`，即普通交付命令附 `--publication-before-construction`，获得实际读回 `archived` 或有效的 `released` 后继续获准工程动作。用户要求施工待批时按前门先取得真实批准。适用工程检查完成后、本单答复前执行普通 `publication.command` 收尾。短蓝图正式绑定或完整设计准入后可用同一普通命令 `npm run check:component-blueprint -- --project-root <宿主根> --blueprint <本单ID> --request-file <原请求路径> --deliver-publication --json`（在 `framework/harness` 执行），受管 Goal 沿原工作循环协调。只交本地稿不需要回传绑定。用户之后批准、更正或撤回时先回原请求入口用同单的较新真实原话更新原意及有效授权，再续办原交付命令或原 Goal。[前台调用](../../../docs/operations/project-entry.md#前台调用取材与归档)
- **本单需要图形等配套资源**。专用业务稿作者按本次签发的正文和专业资源写域工作；已签专业工具按需使用，受管 DSH 通过 `story_tool(binding_id, input, output)` 调用，并查看本次实际图像或可靠查看件，必要时修正确切编辑源后重新生成。作者交回 `ready` 时注明实际正文、资源、图源与查看关系，协调器按宿主采用的 `write_paths` 和实际实物核正式交付集合。工具成功、正文存在或作者漏列资源都不能代替必要实物核对。原请求的工程义务继续从原有依据读，只有明确授权的归档子集外写。[专业资源和工具](../../../docs/operations/component-design-host-adaptation.md#73-含图等专业资源的本地交付)
- **本单成文原件**。使用原请求真实指认的适用参考图和已核 `publication_sources`，按本次签发的实际路径只读查阅；普通来源链接不授予写权或外传权。仅供成文的原件缺失或换版时按当前稿件及有效来源核对，直接办理沿原 `--prepare-source --request-file <原请求路径>` 恢复外部取材，仍在办理的 Goal 沿原入口接续。已完成历史 Goal 的交付事实保留，需要重新交付时按新需求办理。项目只为成文提供的 Word 等文件不进入无关工程独立文本预期。仍属工程参考的真实来源按原工程职责核验。[成文原件与续接](../../../docs/operations/component-design-host-adaptation.md#成文原件的指定与续办)
- **本单收件与正式专业校验**。实际 ready 后由协调器核末版正文、资源、引用、必要编辑关系和写域。收件发现可修稿件问题时保留实物并交回原作者，修后按当前实物重新收件。宿主已显式采用同包 `story.validate@1` 时，由协调器对当前有效稿执行正式专业检查，作者按需自查；实际专业反例同样回原作者。脚本异常、超时、缺材料或无效回报沿实际条件继续，不伪造稿件错误或通过。对正式规则、设计或工程有证据的异议按原权责交回。需要独立审读时，机器检查通过不关闭未解决的独立意见。[收件和末版检查](../../../docs/operations/component-design-host-adaptation.md#75-首稿收件与正式专业终稿校验)
- **本单需整稿独审或有未了问题**。真实用户要求或已采用规则的 `review_required` 生效时，业务稿及必要资源就绪后由独立只读角色审当前整稿，覆盖原始依据、业务含义和必要实际图像。适用结论通过后才签收或首次外写。稿件作者可以保留写作中断的半稿，交回无法自行解决的实际问题。独立反例默认交原稿作者处理；真正涉及工程或正式设计的责任问题由原请求有权方处理。直接无 Goal 收到 `needs_owner` 时，主 Agent 完整消费 `findings`、反馈 ID 和原请求，按实际原件调查、修正或有据解释，再以 `--publication-response` 续原交付命令。纯缺证的 `waiting` 先取得必要证据；已经受管时沿原 Goal 续接，由原工作循环运输意见、处理事实和复核，不并发另派。[原请求续办](../../../docs/operations/project-entry.md#story-问题交回与续办)

用户明确升/降档、豁免或验证限制优先，须核真实 user 原文与请求关联；保留真实失败、授权及硬预算。无用户固定选择仅凭新依据双向调整，不能改说法或删除 FAIL 降档。特别简单无新增设计文件/CU，转直接 compile/架构及适用 request 能力，本 Skill 不强建蓝图。**小型写改动点、可检验验收、已知文件与必要局部选择，保留原身份及来源。同一 renderer 由蓝图生成八章。小型和中型单结果由原作者继续同一请求。** 首次授权设计准备与同一 check/request 的核源、inline 稳定原文底稿、只读不落盘边界见 [蓝图设计输入](../../../docs/concepts/blueprint-design-inputs.md#小型请求的首次准备与消费)；首次已有 check 用 `--session-ref` 准备真实 component-design request，只有授权机器来源写入才加 `--prepare-source`，后续 `--request-file` 默认只读重验；短结构通过不冒充完整 admitted。

本节取代 M7“每项正式需求一律完整交接/不设档位”的现行适用范围，M7 历史裁决和已完成产物不改写。只使用同一蓝图协议，不恢复 lite 或新增可手填档位状态。

- **设计写入前准备**。新写或修订蓝图时，在 P1 事实发现及首次写作前执行。受管作者使用本次签发的 `extension_preparation`、知识正文与来源。直接完整设计先在 `framework/harness` 运行 `npm run check:component-blueprint -- --project-root "<宿主根>" --blueprint "<blueprint-id>" --prepare-design --session-ref "<原生会话>#<user-id>" --json`。在写首稿前保存返回的 `request_file` 和 `canonical_path`；已有原请求用 `--request-file <项目相对路径>` 接续。传入已知需求原件 `--requirement-source <项目相对文件>` 和显式补充材料 `--material-source <项目相对文件>`，两项均可重复。本次明确排除的动作可用 `--skip-extension-action <能力ID:绑定ID>`。纯查看沿原只读路径，也可用兼容查询 `--design-knowledge`。
- **读取与取用**。读取返回的知识正文和适用来源。超内联预算时按路径分段读取。打开每条已发放动作的资源，按其适用条件、本次请求和现有写入权限处理，按实际情况交回结果或缺口。
- **实际交回**。用已绑定 ID 定位 `canonical_path` 并写本次正式草稿。对参加本次处理的绑定，在原作者交回中按准备输出的 `extension-result` 格式逐条记录实际结果。JSON 输出在 `extension_preparation.author_instructions` 中给出同一格式。受管会话将结果放入原交回的 `details`。同一 checker 派生同版八章，按 `--write-review` 显式重建。

## 支持范围（诚实声明）

`hmos-app` 提供 App 专用 design lens。没有专用 lens 的项目用通用视图和契约表达实际设计，保留原始来源、机器蓝图和同版八章。工具缺口按实际需求说明。

## 完整设计路径

### 1. 需求源物化（seam：requirement-source-materialization，宿主 → Maison）

宿主适配器按前门提供的不透明单据定位取材，脱敏后落盘至本请求的项目目录。Maison 核可解析的 `source_ref`、原始字节 `source_sha256`、`provenance` 与 `authority`。
保留上游 `unspecified`，原用户明确要求据此单做设计即确认用途。沿第 0 步取材，用下列命令单独验证已物化的清单。

```bash
cd framework/harness
npm run check:component-blueprint -- --project-root <宿主根> --blueprint <blueprint-id> \
  --materialization <物化输入.json>
```

- 契约 schema：`framework/harness/schemas/requirement-source-materialization.schema.json`
- 每项进入蓝图的当前需求须形成合法 `currentScopeItem`。宿主或外部 provider 使用 `requirement-source-materialization@1`，直接人工、inline 或本地文件由蓝图 builder 规范化为同一形状。
- 两条路径均须保留项目内可解析的原件、原始字节哈希与真实权威；缺来源时报告带 owner 和解除条件的阻断。
- 声明哈希与原字节不符，或同一 `item_id` 指向不同字节时，拒绝并报告双方。
- 最小示例与适配细则见[宿主适配指南](../../../docs/operations/component-design-host-adaptation.md)。

### 2. 蓝图发现 / 设计 / 质询 / 调和 → admitted

先读项目根 AGENTS.md（Claude 为 CLAUDE.md）的「component-design 设计前知识」，按配置路径打开 catalog、glossary、architecture 及相关模块 CodeGraph；无图回源码。由需求原文 term/alias 发现的候选须带易混项、反例和关联画像，字面命中不代替消歧，无命中继续探索完整索引。大文件按原路径分批读，未读完如实说明。可选设计知识按前述准备入口消费，原文与引用沿既有事实和权威链使用。

调用 [P1 蓝图内部工作流](../../reference/app-component-blueprint-workflow.md) 的既有流程，含组件资产读取、live 检索、decision 与 optional provider 可用性裁决；CU design_refs 引用选型，Feature 仅投影。术语消歧（`spec.terminology`，实际选择写 `terminology_mapping`）与架构影响决策（`architecture_impact`，一条一项）在此裁决一次，spec/plan 只投影；changed development 节点须填获准模块 `module`。
current-facts-discovery 前解析 `paths.conventions`（缺失用框架默认值）；文件存在时完整读取，在实际采用处的 `verification_refs` 引真实标题。`conventions-knowledge` 未启用记 `available=false + not_applicable`，显式配置却不可读记 `unknown|degraded`，不得声称已消费。

按 [P1 工作流 §2](../../reference/app-component-blueprint-workflow.md#2-写入同一蓝图) 完成 4+1、typed 设计和实际需要的图。作者在原会话按[作者预检](../../reference/app-component-blueprint-workflow.md#作者预检)检查草案与已有候选，随后按 [P1 §4](../../reference/app-component-blueprint-workflow.md#4-设计对照准入与调和)生成同版八章，给独立方对照其已从原始来源形成的预期。App lens 和设计对照用中文，代码和 API 名可保留。

运行器用真实用户来源启动独立预期，首签只读原始用户材料及真实明确指认的规范。在同版蓝图和八章可读后，同一独立职责对照设计，并从本次实际签发的 `extension_verifier_knowledge` 中回读宿主当前选用的工程公共知识。按真实适用性处理，优先关联实际受影响的已有预期编号；设计差距确无对应编号时，交回 `knowledge_findings`，含本次已签知识原件 `knowledge_ref: {path,sha256}`、实际 `design_ref`、`difference` 和 `close_condition`。该发现交原有权作者核对、修正或据原件提出异议，原用户编号和正式设计权责保持。实际设计修复正式发布后，按受影响设计与已签知识重新核已有独立对照的适用性，需要时由现役独立对照角色复核；此前已送达并仍适用的意见不重复派发。只需重建人读稿时，从原请求执行现有 checker。[工程独核知识契约](../../../docs/evolution/extension-protocol-v1.md#工程独立核验的共享知识)

```bash
npm run check:component-blueprint -- --project-root "<宿主根>" --blueprint "<blueprint-id>" --request-file "<原请求路径>" --write-review --json
```

作者从原始需求提取用户可观察结果；需求指定某个对象时，验收须区分本次对象正确与对象错误却看似成功，并连起产生、交接及消费依据，不在路由/日志暴露敏感完整值。失败返回按原文与既有路由说明本轮边界，原图沿来源交到施工/视觉验收。独立方对照原文用反例核对当前义务、观察通道和产品设计是否自洽，核上下游取得同一本次对象。测试入口、数据前置与断言强度沿既有 CU 和独立验收落实。修订只复核机器按设计变化、来源依赖及仍未关闭的阻断和未决项列出的范围，交回实际评过的条目；机器沿独立原件复用未变项，具体新证据可重开旧结论。checker 由原 owner 执行，评审读 UTF-8 结果与必要证据，不重复运行、转码或写临时结果；格式缺口局部返修，保留其它有效结论及真实否定。

### 3. 按交付边界分解候选（经 P2 设计准备子流程）

确有多个可独立交付和验收的结果时，首次分解沿既有 P2 准入。一个结果以原请求身份继续。已有 CU 按实际授权复用。
本 Skill 调用 [P2 设计准备段](../change-unit-progression/SKILL.md) 交接设计。设计作者按 [CU 候选输入](../../reference/app-component-blueprint-workflow.md#cu-候选输入)编写 `<features_dir>/<blueprint_id>/blueprint/change-unit-candidates.json`，路径来自 `paths.features_dir`。受管运行经 runtime 接收，直接调用时在 `framework/harness` 执行下列命令。`--accept-candidates` 的相对路径按 `--project-root` 解析，临时件归属见[边界细则](../../reference/consumer-framework-boundary.md#材料归属与临时文件清理)。
```bash
npm run check:change-unit -- --project-root <host> --blueprint <blueprint-id> --accept-candidates "<features_dir>/<blueprint_id>/blueprint/change-unit-candidates.json" --json
npm run check:change-unit -- --project-root <host> --blueprint <blueprint-id> --readiness --json
```

命令接受成功后立即删除本次候选文件，即使后续 readiness 未就绪或文档物化失败；拒绝时保留供修复，清理失败只提示、不撤销接受结果。已有 CU 或接受成功但未就绪时只用 `--readiness`，不重复接受。结果分别报告 accepted ids/paths、readiness/perUnit/原因、人读文档与 canonical Feature id；readiness 含既有指针调和、确定设计投影/Feature 映射与文档物化副作用；纯 status/authorityGap 仍只读。内部实现见 [`change-unit-design-preparation.ts`](../../../harness/scripts/utils/change-unit-design-preparation.ts)，宿主无需 import TS 或写交接脚本。

1. 入口 = admitted blueprint —— **canonical CU 数量为 0 是合法入口**；
2. 分解作者依已确认需求与准入设计提出**临时候选**（内存 / 临时报告），按交付事实选择边界，执行候选输入指引的三个问题；
3. **只有 consumer validator** 可以接受候选：校验 schema、canonical identity、设计闭包、
   provenance 与来源权威后，**原子**写出本批实际接受的 canonical `change-unit@1`。任一候选不通过则整批拒绝，定位可判定的契约缺口，交原责任方补据或合并；
4. 重复接受 **fail-closed**：目标 canonical 路径已存在即拒绝；未完成内容修订使用独立 consumer 接点，资格/恢复见[蓝图设计输入](../../../docs/concepts/blueprint-design-inputs.md#未完成-cu-内容修订)，不直接覆盖；
5. 派生 design gate / readiness；派生前把 carry-forward 通过且内容未变的 CU 蓝图指针
   原位升到当前 revision，输出 `blueprintRefs.bumped / skipped` 及跳过原因；`blueprintRefs.busy` 有值＝另一执行者正在写入、本次未写也无 readiness 结论，等它结束后重跑，不改设计内容。既有 CU 不先跑 `check:change-unit`、直接派生；它报 `change_unit_blueprint_ref_stale` 即指这次框架自动升版，不是修 CU（不要手改 change-unit.yaml 或抄 sha256）。

默认先尝试一个 CU。实际独立交付、消费或明确分批验收存在边界时，可以提交多个 CU。

### 4. Readiness 与后续施工入口（终点）

派生全部未退役 CU（含已完成旧 CU）的设计可施工门与 readiness；原 constructable 项只读检查 canonical typed 内容，absent 列补设计责任，invalid 按原原因 blocked；用例/映射确有未决时交原责任方，不反校验蓝图或重启旧 CU；已授权的原 writer 在 CU 接受后发布确定映射，readiness 沿原 writer 准备当前缺失/等价 typed 投影与 Feature 映射，不猜归属、不覆盖冲突；纯 status/authorityGap 只读。Feature 无安全刷新依据保留旧文件，canonical 合法指针照升；真正 canonical/I/O 失败按原事务。输出设计交付结果与下一步建议：

- 施工：[`/change-unit-progression`](../change-unit-progression/SKILL.md)
- 闭环：[`/component-closure`](../component-closure/SKILL.md)

**边界（BLOCKER）**：本 Skill 自身**停在设计交接**：不进入 P2 selector、施工循环或 P3 closure，不选择 CU，也不因直接设计请求启动施工 run。用户已授权完整实现时，原始请求已由同一 Goal runtime 受管；runtime 调用本设计职责，按当前检查和授权进入同一施工循环，在真实多 CU 时选择已就绪的单元；全部适用CU完成后，原root仍须达到请求实际部件终点，消费原writer正式closure与适用装配/独核证据，不用只读evaluate代签，不要求主会话先做完设计才启动后台。仅设计请求仍到自身终点结束（[入口边界](../../../docs/operations/project-entry.md)）。独立对照的具体发现随原责任方处理和候选验收。蓝图及其派生验收、契约的变动由原设计责任方对照用户来源和已受理更正，核对操作条件、预期结果与验收层级，再由原 writer 签发。独立方按原始来源及经核实关联本请求的用户裁决订正受影响的原编号，保留其余共同要求。发现未经授权删项或降低预期时，列出原文、条目和差异，保留原义务。具体写界和恢复见 [design-repair-unattended.md](../../reference/design-repair-unattended.md)。

### 5. 完整设计的本地人读文档与可选宿主接入

完整设计的评审交付（含仅定稿蓝图、尚无 CU）默认包含同目录 `component-blueprint.review.md`，已有 canonical CU 同页展示拆分与风险验收。**本次改了 canonical 蓝图/CU 内容，结束前必须执行 `check:component-blueprint --write-review --json`**（草稿、质询写回、局部修改、新增/替代同规则）；CU 仍经既有 consumer 接受。

生成、刷新或检查文档时，按 [P1 工作流第 5 节](../../reference/app-component-blueprint-workflow.md#5-写作检查与本地交付) 核八章阅读、图、分支终态和恢复表。首次质询先从用户来源确定动作、对象和可观察结果，再用这些预期对照八章正文。返修先核源，再核受影响正文、图及消费者。机器检查与文档生成分别报告，明示业务行为的更改按原授权边界处理。最后链接当前文档并列仍待处理的设计缺口。

- **publication（Maison → 宿主，按本单要求）**：完整设计的人读评审投影 `derived_from` 绑定当前准入蓝图与有效 CU，使用 `--projection <path>` 核验证据。需要 Story 时，受限作者按本单规模读真实依据，微型使用原请求的已核原话、改动对象和可观察预期，短设计使用已绑定 YAML 与验收，完整设计使用 YAML 与整份同版评审稿。业务文稿及其资源不建立新的工程承诺。回传仅在协调器核本单明确授权后发生，分别报告本地稿及正式资源、实际归档正文和应传附件读回与各自未完成项。[宿主交付协议](../../../docs/operations/component-design-host-adaptation.md#7-story-类扩展的职责映射)
- **feedback（宿主 → Maison，optional）**：结构化评审反馈必须区分**意见 / 事实补充 / 建议 / 授权裁决**四类。只有同时具备 `authority`、`source_revision` 与明确 `decision` 语义的 `authoritative_ruling` 才能进入 `decided_with_authority`。**校验只判候选资格，不代表已被 接受**——是否接受由蓝图 write owner 裁决；被接受的事实补充与授权裁决才按既有 reconciliation 生成**新** revision，**不得回写旧 revision**；意见与建议永不触发 revision 递进。契约 schema `framework/harness/schemas/blueprint-review-feedback.schema.json`；校验：`--feedback <path>`。

## 完成边界

局部操作完成只报告本次结果及剩余缺口。小型终点为原 request 绑定的短蓝图及同版八章；随后仅在原实现授权内继续能力调用。新事实需升级时在同一路径/ID 扩充适用设计。只有真实多结果才按正式准入接受 CU，保留成果/基线/真实 FAIL，用户固定外框不暗中升级。在途用户减少流程/验证须回原范围修订核真实原文，不另建 request 清账。

设计交接包含通过适用检查的蓝图及同版八章。多结果还须有正式 CU、清楚的设计引用与依赖，施工继续按实际授权和 readiness。

**合法 `component-blueprint@1` 的判据不含 CU 数量**。 `admitted blueprint + 0 CU` 可进入设计准备子流程。完整设计交付才要求 CU。

本结果只代表**设计阶段**完成，不代表 Change Unit 已施工或 Component closure 已成立。

真实宿主进入条件与缺失路由见 [准入与回灌契约](../../reference/real-host-admission-and-feedback.md)。
