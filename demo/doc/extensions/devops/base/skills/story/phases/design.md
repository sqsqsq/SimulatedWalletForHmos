# `/story` 链 · 交给设计、成文与交付

> 读者：走 `/story` 链的主 agent。时机：本轮材料确认之后，一直到交付选择。每一步做什么由
> `story_flow.py status` 的 `next` 与 `action` 给出，本页讲这些步骤为什么这样走、各自交什么。

## 一、顺序

```
材料确认（本地唯一关卡）
  → component-design 按材料索引登记的版本完成可评审设计与独立质询，生成评审投影
  → 首次质询真实回复到达后：先核被评候选/版本、按性质处理意见，必要时只把满足必要问人条件且当前用户有权回答的问题集中问一次 → 作者据此修订、按影响复核
  → story-build skeleton → 写映射卡 → 直接在 AR/story.md 成文（随时 project / check --draft）→ 回看 → check
  → 独立审查（story-build review：定稿、准备派审载体 → 原样派审、读者直接写报告 → 接收与核结果）→ story_flow.py story 登记
  → check --deliver 交付门 → 交付选择
  →（授权覆盖时）施工单位设计准备 → 各施工单位的 Spec 与 Plan → 最后交接再跑一次交付门
```

`/story` 做到交付门；已有明确授权就按其范围继续，还没指定后续目标时问一次交付选择（授权定义在 SKILL「推进契约」）。业务审批与实施授权分开对待。

## 二、交给设计

材料确认、`status` 给出 `design_blueprint` 时，就进原生 component-design。没有单独的交接命令：材料已经导成当前阅读稿 `RR/prd.md`、`SR/design.md`、`AR/design.md` 等，每个版本留存在 `.backups/local/` 并登记在材料索引（会议在 `AR/story-src/meetings/`），人的答复在生效时就导出在 `AR/story-src/answers/人工答复-v<N>.md`，设计直接读它们。

- **人答原件是必读**：按时间陈列当时的问法、原话与出处，不预判现在哪一句有效。它不取决于你有没有把它写进需求条目或设计引用；选用某一句时按来源对象、权限与当前版本核，答复确实规定了目标或边界时，由蓝图负责方按原话与权限在原生范围里反映，不把模型解释升为人的批准。材料确认的选项只描述材料事实，不是业务裁决。
- **范围与兄弟单**：`status` 里本轮的定位（本单承载什么、同一系统设计下的兄弟单承载什么、协作方与不做项）写进原生范围与边界；两种范围命令都保持这个定位，纯送审允许零 CU：
  - **本次只要 A**：把 B 里本期确实不承担的部分写进需求边界与非目标，蓝图只对本次承担的 A 负责——这是缩小本期业务范围。
  - **要求完整设计 A、B 而先做 A**：蓝图保留 A、B 的全部需求义务与设计，只把 A 对应的施工单位交给本次执行；施工授权按 Framework 原生 CU 授权推进，不因为先做 A 就删掉 B 的设计。
  两条都不要求额外批准，也不由模型选较小范围求完成。真实范围歧义按「首次质询后的集中问答与初始反馈」里的必要问人条件处理。

1. **蓝图与需求同根**：蓝图标识就是需求标识，canonical 蓝图在 `<需求目录>/blueprint/`。组件由原生设计按工程上下文认定，写在蓝图里。已有蓝图按原生规则继续，不重复创建。
2. **需求条目只写真实义务**：需求条目（原生 `current_scope_items`）只写真实的需求、目标、约束与风险，并在设计里追溯。把它们的身份、类别、来源文件与权威写进一个 JSON 文件，跑 `import_sources.py --feature <需求> --scope <条目文件>`：

   ```json
   [
     {"item_id": "request-main", "kind": "requirement", "source": "RR/prd.md#<节>",
      "authority": {"owner": "需求负责人", "formality": "formal_requirement"}},
     {"item_id": "carry-boundary", "kind": "invariant", "source": "AR/story-src/answers/人工答复-v<N>.md",
      "authority": {"owner": "需求负责人", "formality": "formal_requirement"}}
   ]
   ```

   - `source` 是需求相对路径，可带 `#片段`；只能引材料索引 `files` 登记的文件（材料版本的原件、阅读正文与图，人工答复，会议原件、raw、纠偏与阅读件）。当前阅读稿 `RR/prd.md`、收件箱里的原件这类会换版的当前位置可以直接写，脚本把它换成此刻对应的稳定文件（`files` 里那一行的 `reference`），输出的条目指稳定文件，片段照旧。
   - 例子里第二条是人工答复规定了承载边界才写的；人答本身不需要每条都成为条目。
   - `kind` 取 requirement / goal / invariant / high_risk。来源没分类的 `formality` 写 `unspecified`，由人在设计入口确认。
   - 脚本按材料索引补工程相对路径、原始字节摘要与 provenance，输出原生需求条目 `current_scope_items`，蓝图的 `discovery.inputs.current_scope_items` 按它写。
   - 条目来自需求系统取得的来源时，脚本同时写原生来源物化信封 `blueprint/requirement-source-materialization.json` 并过原生来源检查；蓝图还没建立时用 `--component <组件>` 给出原生设计认定的组件。本地来源只输出条目。
   - 失败时什么都不写，按报错补齐后重跑。
3. **支撑材料按真实引用**：背景说明、系统设计里的约束来源、界面图、会议纪要等支撑材料，在用到它的事实、设计对象、决定或合同对象的 provenance 里引用工程相对路径，不为它造需求条目。引用写稳定文件：读的是当前位置时，到 `AR/story-src/materials.json` 的 `files` 里找这个路径那一行，引它 `reference.path` 指的那一份，例如当前稿那一行是

   ```json
   {"path": "RR/prd.md", "source_id": "draft:RR/prd.md", "version": 2, "reference": {"path": ".backups/local/RR/prd-聚合-v2.md", "sha256": "…"}}
   ```

   支撑引用就写 `<需求目录>/.backups/local/RR/prd-聚合-v2.md#<节>`。需求条目与这些引用命中的登记版本，就是设计采用的版本，之后材料换版也仍指这一份；没被引用的材料只能说「设计未见引用」，是有据不用还是漏了依据由质询与审查核。
   合同各段（operation、DTO 与字段、mappings、errors、idempotency、nfr）的 `source_ref` 指你转写的接口契约（`blueprint/contracts/` 下，写法见证据规则「5. 端云接口转写成契约来源」）：它是设计产物，留在原位、不进材料索引，指针与内容由原生逐段核。别的设计对象要指某一段接口契约，就照抄那一段的 `source_ref`；接口的原始出处写在合同对象自身与转写各段的 provenance 里。
4. 之后取得的新版本不自动进入设计：要不要采用由 update 判断，采用就改相应的条目或引用。Story 材料表在同一来源行写清「取得 v2、设计引证 v1」与原因。
5. 设计开始之后真实范围变化：走 `/story update`，由蓝图负责方修订需求条目与边界并重新过质询。

## 三、设计

蓝图由 Framework 的 component-design 建立、质询与调和。请求 `/component-design <蓝图>` 时按本次授权写终点：

- 只到 Story，或还没指定后续目标：写明「完成可评审设计与独立质询，本次不做施工单位准备」，做到生成评审投影为止。
- 已有明确授权到完整设计交接、实现方案或完整实现：写明「完成可评审设计与独立质询；准入后按 change-unit-progression 设计准备段完成施工单位设计准备，不启动施工」。
  蓝图准入了就在首次定稿 Story 之前做完这一段，Story 按准备后的蓝图写；没准入先按草稿成文，施工单位设计准备在准入后按第六节做。

准入由原生判定，草稿也可以成文与业务送审，准入状态与原生问题照实披露：

- 来源是登记的材料与人答原件：业务的条件、行为与责任从原件与人答取，人签以 `AR/story-src/answers/人工答复-v<N>.*` 的导出为准。用到哪份就在相应的条目或 provenance 里引用它。
- 设计动手前取作者的知识任务，入口见 story-knowledge Skill 与 `hooks/blueprint/author.md`。任务给的知识输入身份写进蓝图，知识的适用性写成蓝图事实，适用规约的义务与模式角色写在承担它的设计对象上。
- 原生字段表达不了的精确内容写进 `story_details`，写法见 `hooks/blueprint/author.md`。
- 工程缺项与外部依赖按 `hooks/blueprint/author.md`「工程现状与外部依赖」定责任；端云接口的外部协议转写只收原件或负责方逐项确认的内容，规则见证据规则「5. 端云接口转写成契约来源」。
- **独立质询**：首次质询与定向修订复核的阅读顺序、八问与核源规程归 Framework `/component-design` 与 P1 §4（`app-component-blueprint-workflow.md`）承担；DevOps 只在派发前同步登记材料、正式人答（`AR/story-src/answers/人工答复-v<N>.*`）与项目知识（`--action questioning --audience reviewer`），并在固定版 Maison 3.1.0 interactive 尚未向 Story 暴露绑定同一候选的完整独立回件之前，保留最小同候选证据绑定：
  - **首次质询**：先跑原生 `check:component-blueprint --write-review --json` 生成同版投影 `component-blueprint.review.md`，重取质询任务核对第 7 块给出的当前候选完整 SHA-256、revision、同版投影、任务/回复路径与本轮有效人答绑定，原样存好 `candidate.yaml` 与 `task.md`，按原生 `/component-design` 与 P1 §4 派隔离子代理先首读 `component-blueprint.review.md`、再读 `task.md` 核源并直接写入本次 `reply.md`；
  - **同一读者复核修订**：设计负责方修订并重渲人读稿后，重取新候选的质询任务（取得新 `candidate_sha256` 与 `questioning/<sha16>/` 原件位置），沿前次真实调用会话（如 `send_message`）续话原读者，提供本次 `candidate.yaml`/SHA-256、同版人读稿、`task.md`、前次原回复与本次唯一可写 `reply.md`，按原生 P1 §4 只复核原发现与实际受影响要求；设计、依据与正文均未变且本轮已核时沿用原有效结果；原读者不可续话或原回复不可取时按首次质询另请隔离读者，不继承旧候选回复；
  - **收原件与登记**：核实实际独立调用身份与完整 final 与盘上 `reply.md` 逐字节一致（防摘要、截短或旧候选顶替），处理后据原生 `requiredQuestioningScopes` 与 `parseIndependentQuestioningOutput` 登记 `review_summary.questioning` 并重核原生准入；`blueprint_reader_guide_stale` 单作导读警告，宿主无隔离子代理时停在质询这一步。

### 首次质询后的集中问答与初始反馈

**首次质询的真实回复到达后，先处理这份回复，再决定问不问、走不走反馈**。按时间顺序：
  1. **先核第 7 块给出的候选、任务与回复**：按质询任务第 7 块给的三个位置，把同轮 `candidate.yaml`、`task.md`、`reply.md` 原样收齐。候选与版本以 `candidate.yaml` 的原件为准——盘上任何一份 draft 或当前蓝图都不能单独证明首次质询针对哪一版；三者不齐、目录身份与候选字节对不上或不属于本需求时，回到第 7 块所指的那次质询补取，不按目录排序猜。
  2. **读者提出的问题先查现有依据**：已有有效依据直接用的，按依据处理；只由第三方决定的，把决定方、解锁条件和当期影响写进原生 gap，继续无关工作。
  3. **确需当前用户回答的先集中问**：
     这一组条件称为**必要问人条件**——① 上位依据冲突且现授权不能裁决；② 需要改变原需求真实边界；③ 阻断当前切片且会话用户有权决定。
     形成问法文件之前先处理无权与第三方事项：只有满足这三条且当前用户有权回答的才放进来，已有答案直接复用，第三方才能定的保蓝图 gap、不强问当前用户。
     把这几件写成一份问法文件（每题含 `item_id, question, options, recommend, reason, source_ref`；
     选项与建议来自原件与质询后的分析，`source_ref` 给出处——本轮取得的原件或质询回复的路径），跑
     `story_flow.py status --questions-file <文件>`。脚本校形状后生成**一次集中 `ask`**（不写 flow.gates、不产生已批准状态）；
     status 把本次要问的内容放在 `ask.block`；刚记下部分答复时，直接展示 decide 返回的 `ask_block`。有几题待答就展示几题。
     人回话后 `decide --ask <ask_id> --item <题号> --reply "<原话>"`，问题与选项从已落盘的问法取，记录时不重填；
     先保留有出处的原话，只续问未答的部分；按第 4 步现有 owner 合同分派——仅将其中有权、对象与适用范围明确的决定（含本轮临时授权）交 owner 核定，仍未决定的部分保持 gap。
     确因新事实换题时，先把原问题、依据与为何失效写进当前分析，再换；没有真实新情况就继续原组，不把旧回话套上新题。
  4. **记下原话后，再把有依据的设计反馈连同本次候选交给蓝图负责方**：从本次质询候选与 `reply.md` 取被评对象，把意见按 `phases/update.md`「5 对设计的意见交给蓝图负责方」写成原生 `blueprint-review-feedback@1`，首次落在 `AR/story-src/answers/design-feedback.json`，跑
     `story_flow.py update --action feedback --questioning-candidate <第 7 块给的工程相对候选路径>`。
     `source_revision` 写 `candidate.yaml` 里的实际版本；`evidence_refs` 指向实际原话（`AR/story-src/answers/人工答复-v<N>.*`，或当前实际取得的批注、改稿、转述原件）；有权的临时授权要写出原话、对象与期限。
     权威裁决先把「谁在原件的哪一处，对哪个对象、哪个版本、什么期限作了什么决定」指出来，再随反馈交蓝图负责方核权；没有这句话就按意见、建议或事实补充提交，保留缺口。
     作者自己的计划、Story、报告与质询回复只能随附为技术依据，单独引用不能承担人的授权；空白、不可解析地址、缺失原件与摘要漂移都不具备该裁决资格；事实补充与一般意见沿各自原生要求，不强索人签。
     运输层只认有来源身份的原件（已导出人答、本轮评审输入、材料索引登记的原件与会议原件），不猜说话人、不做子串授权；候选资格由原生判，是否接受由蓝图负责方据原话、权限与对象定。
     问完之后由蓝图原 owner 修订正文，并按原生质询要求交原读者复核——**不拿旧质询报告替新正文**。
  5. **普通表达意见**不改设计：直接按 `phases/update.md` 的编辑步骤改 Story 或草稿，不强行造蓝图反馈。
  Story 审查不补全套技术复审。

蓝图读不出、需求条目与设计依据都没有引用本需求登记的材料、引用了没登记的文件，或投影与当前 revision 对不上时，`status` 停在等设计，成文不起手。蓝图是草稿、未准入不挡成文：准入状态与原生问题由 `skeleton`、独立审查任务与交付门照实带出。只查看、重入或改表达不产生新的设计 revision。
单独核蓝图状态用 `node <ext>/devops/base/hooks/shared/framework-access.mjs --project-root <根> --action blueprint --blueprint <需求> --purpose draft --consume <需求> --summary`：
同一次完整读取与校验，返回准入、引用、问题、投影与消费结果，不带蓝图正文；设计内容读 canonical 蓝图或评审投影。

## 四、成文

成文方法见 [`phases/story-write.md`](story-write.md)。正常 init 先完成本轮有效蓝图设计与质询处置再成文，原生准入与业务稿可读分开：草稿的原生问题涉及的业务事实写成待定或限制，不写成已定；业务决定变了先回蓝图再单向同步 Story，不改 Story 后追着重写蓝图，也不凭旧登记或 CU Plan PASS 报最终 Story 有效。

- 附录的配置与埋点由 `story-build project` 从蓝图投影，要改投影内容就回蓝图修订。
- 附录的端云接口、数据存储与规约由你按蓝图写业务摘要（写法见 `story-write.md` 的附录一行）；写作设计骨架里给这几节写
  `- 依据：`，注明蓝图 revision 与原生地址（如 `contract:<id>`），附录提交时核这些地址指得到当前蓝图的对象。
- 完整技术契约在设计参考——同根蓝图的原生评审投影 `blueprint/component-blueprint.review.md`：你不写它、不搬运全文，设计要改回蓝图。它只在系统要求或本单已请求时随交付，本单读者核对与施工要用的精确事实写在附录，读者手上只有 Story 也查得到。
- 附录里每个类别按三条出处写，不把真实待决压成「不涉及」，也不为它重复向用户再问一次：
  - **已定义务**：按当前蓝图明细与投影成文（涉及而蓝图漏设计时回蓝图补齐）；
  - **部分待决或外部归属**：蓝图未出机器投影、但有外部承担方或未决缺口时，在对应节写明已知事实、归属/待核事项、解锁条件与本需求影响（须对照蓝图明细或未决缺口，留给独立审查核实）；
  - **确实无关**：结合业务材料与适用知识确不涉及时，才写有具体业务依据的不适用说明（不用空节、空标签或占位列表顶替）。术语起始行是蓝图里确认过的术语，解释由你从材料写。
- 材料清单由你写成一张「材料 | 来源 | 贡献」表：一行一份阅读稿，来源列列齐合成它的原件与采用版本，写它贡献了什么，没采纳的写原因（写法见 `story-write.md` 的附录一行）。
- 蓝图 `story_details` 里的专项设计写在讲它的那一章，表达由你组织，精确值、引用与来源与蓝图一致。专项内容本身有错或含混，回蓝图修订，不在 Story 补一段相反的解释，也不留给施工单位改共同设计。

## 五、独立审查、登记与交付

1. **定稿并准备审查**：跑 prepare、接收任何报告之前，先核两件事：① 按 `story-build view --mode status` 记下当前实际处于增强 SVG 的图 ID（`active_svg_ids`），再跑 `story-build view --mode mermaid` 固定盘上正式形态（等审查接收与登记结束后再按已记 ID 逐张 `view --mode svg --id <ID>` 恢复，不自动切换全部增强）；② 按宿主实际可用的工具说明核这一次的派审交接受得了什么。读者要同时满足三条——
   **业务材料只读**、**能写这一次分配给它的报告文件**、**这次调用能返回完整的完成回复**（各宿主下同时满足这三条的只读隔离审查入口均可；
   只收阶段 JSON 请求的阶段 verifier 不是：它不写业务仓的报告文件、也不给这份任务的完成回复）。三条都成立才按核到的情况跑
   `story-build review --action prepare`，有可用读者带 `--reader task`（已有前报或尝试记录时，派审前先按宿主实际续接能力显式选择 `--reader-mode continue` 或 `--reader-mode replace`），有一条不成立带 `--reader unavailable --reader-reason "<实际缺哪条>"`。
   它先把审查对象定成最终版（附录重投、编号、全篇结构检查），再写审查任务 `AR/story-src/review/task.md`，
   定下这一次的材料键、报告目录（默认 `doc/reports/story/<需求>/<材料键前 16 位>/`，与需求目录分开；可用 `--report-dir` 指定，
   首次准备定下后同一份材料一直沿用）与这一份报告的位置，生成派审载体 `AR/story-src/review/dispatch.md`（输出里的 `dispatch_text`）。
   最近一份可消费的报告正是当前材料且是 pass / warn 时输出 `reused`，直接核结果。之后改了任何被审材料，重新 prepare。
2. **派审**：把 `dispatch_text` 原样作为隔离读者的任务交出，不增删、不改写（首次与复核都交本次 prepare 生成的载体；蓝图质询复核消息只用于蓝图）。同父会话复核优先续接原读者（`--reader-mode continue`）；跨父会话恢复、新会话 update 或宿主无法续接时（`--reader-mode replace`），`--reader task` 派新的隔离读者，按新载体先分段首读再全篇核销 `prior_report` 并保留原报告及原读者首答原件。读者只写分配的本次报告文件，其余材料与旧报告只读，完成调用前一次性写入含三行头（`material_key`、`conclusion`、`enhance_figures`）与完整正文的报告并在最终回复原样返回。父作者仅按宿主公开的有权调用回收同一次完成结果，不代写、改键、补字、复制旧报告，**也不读取宿主私有会话存储库**。
   等调用真正结束、拿到完成信号、取得与文件一致的完整最终回复，并核对正文给出了具体判断与依据（仅重复结论词而无事实依据时退回原读者补核）后再接收（启动确认、中途进度与摘要都不是）；调用没结束时报告文件即使已经存在也不接收，先等这次调用结束或接回原读者补齐同一正文，仍拿不到完整正文则如实披露交接未闭合，不进入接收、也不登记。结束后仍无报告按 `report_missing` 重派；格式不合格留在原处，重跑 prepare 交原读者在新位置补正；`--reader task` 被拒时不改投阶段 verifier，按 `--reader unavailable` 重准备或转交可用独立会话。
3. **接收并核结果**：读者这次独立调用结束、报告落盘后，按第 2 步的接收条件重跑 `story-build review --action prepare`
   （对已派审回件的接收始终按派审时记录的 `reader_mode` 核验；若本次 `prepare` 另传了 `--reader-mode`，仅作用于下一次派审载体，不改变对前次已派回件的核验；接收条件不成立时按第 2 步先等或接回，不接收）；接收成功记下原样字节的摘要，之后的改动由此识别。再跑 `story-build review --action check`，
   它只读核审的是不是现在这份、报告是不是原样、读者写的结论是什么：

   | 结果 | 你做什么 |
   |---|---|
   | pass | 登记，交付 |
   | warn（只有非阻断建议） | 读原样报告里的建议作一次处置：指出事实或范围问题的，回它的责任方改；不影响正确与完整的表达偏好可以保留，写一句理由。决定采纳的按实际影响面一次改完，重新 prepare 交读者复核。处置写进交付说明（update 时写 update-notes），登记交付；不为清空建议再改再审 |
   | fail | 读原样报告里的发现，按牵涉的业务决定修：决定来源（材料、人签、蓝图 gap/decision）→ 蓝图里承接它的设计对象（由设计职责按原生规则修订、交原质询者复核）→ Story 与验收，凡写着这项决定的地方一并改到同一结论；只是表达问题的直接改 `AR/story.md`。同一轮的修改集中改完再重新 prepare，按新载体交读者复核 |
   | report_missing | 读者没有写入报告文件（这次调用已结束、确实没写）：按派审载体重新交读者写完整报告，你不代写 |
   | report_unreceived | 报告在、还没接收：**只在读者这次调用已结束且最终回复是同一份完整报告时**重跑 prepare 接收，再 check；调用未结束或回复不完整时按第 2 步先等或接回，不接收、不登记 |
   | report_invalid | 报告开头三行（`material_key` / `conclusion` / `enhance_figures`）不合格或点名未知/重复图 ID 时原报告留在原处，你不补字、不改字；重新 prepare，新载体带着原报告与原因交原读者在 prepare 给出的报告位置补正。最近接收的原件被改或不在时，恢复原样，恢复不了就重新 prepare 交读者给新报告 |
   | subject_stale | 准备之后被审材料变了：重新 prepare，按新载体再派审 |
   | input_invalid | 派审载体缺失或与准备记录对不上时重跑 prepare；准备记录本身读不出时按诊断恢复原记录，不删掉它重来；审查对象缺来源时停下，向人报告缺哪份、向谁取得 |
   | rereview_pending | 已有可消费前报，但正式稿已变更或旧报告须按当前协议重派，且本次 `--reader unavailable`：前报原样保留、Story 未被标为未审，阻断登记、交付与收口；有可用独立读者时以 `--reader task` 重新 prepare 全篇复核 |
   | figure_pending | 全文结论 `pass`/`warn`，但报告第 3 行 `enhance_figures` 点名的正式图尚未全部完成 SVG 与独立单图审：按 `reference/svg.md` 仅补齐点名图（制作者与 `executor` 须隔离；缺独立图审执行体时如实待验并保持 Mermaid 可读），单图 `review-check` 全就绪后原位 `view --mode svg` 并直接登记复用同一份全文回件，不重审全文；若需改图义或新增图则回 Mermaid 改稿并重跑全文复核 |
   | unreviewed | 首次无前报且本次准备时没有可用的独立读者：prepare 已把未审披露写进 Story 交付章，可以登记与交付；不问人要免审授权，交付说明照实写本版未审 |

   最近一份可消费的报告判了 fail、之后还没有新的可消费报告时，结果是 fail（已知必修未复核）；已有前报而正式稿已改或旧报告缺第 3 行时 `--reader unavailable` 进入 `rereview_pending`：两类情形都不标未审、均阻断登记与交付，要等读者按当前协议全篇复核给出新结论。最近一份可消费的 pass / warn 正是当前材料且通过三行头核验时直接复用，换了宿主也不必重审。
4. **登记**：`story_flow.py story`。它核结构检查、这一份的审查结果（pass、warn，或宿主没有审查能力时的 unreviewed）与成文依据
   （蓝图引用、设计采用的来源、知识摘要、材料索引摘要，以及 Story 与写作设计的原始字节指纹），通过后记下新依据。
5. **交付门**：`story-build check --deliver`，核交付的是登记的那一份、依据（含蓝图）没变、审查结果仍可消费。登记或交付门报错时，按报错回到对应步骤。
6. **交付选择**：交付门通过后，已有明确授权就按其范围继续，还没指定后续目标时问一次交付选择，并按停等表记下人的选择：
   - 送审：仅系统需求，走 `/story archive <AR>`，Story 作正文；系统要求设计参考（取材回执 `delivery_requirements.design_reference`）或本单已有交付请求时，再加设计参考（蓝图的原生评审投影原字节）附件；交付集合里的各件都读回一致才登记；
   - 完整设计交接：按第六节第 1 步完成施工单位设计准备，不启动施工，再做第 4 步最后交接；
   - 实现方案：按第六节第 1—4 步，为每个施工单位完成适用的 Spec 与 Plan，止于 Plan（只授权 Spec 或只授权 Plan 的按第六节的表）；
   - 完整实现：在授权范围内接续设计准备，再按 `framework/docs/operations/project-entry.md` 的完整交付入口以本次真实请求接续，由同一完成协调器推进；
     原生没有支持或本扩展没验证过的组合，按原生返回如实说明边界；
   - 暂不推进：停在这里，之后从 `story_flow.py status` 续上。

   Story 是唯一的人读交付件；评审人的批注、改稿与追加经 `/story update` 承接。若用户在交付选择时提出修改意见或补充新的业务决定（而非单纯选择上述动作），禁止手写 `AR/story-src/answers/` 或拿自建设计笔记冒充人答，统一转入 `/story update` 作为本轮评审输入先修订蓝图再同步 Story。你不代填他的意见。

## 六、交付门之后：施工单位设计准备与 Spec/Plan

只在授权覆盖施工单位设计、Spec 或 Plan 时做；只要 Story 的不建施工单位。命令都在 `framework/harness` 下执行，`<根>` 是消费工程根。

**接续原则**：沿本次请求获准的终点工作。只到 Plan 时，把组件缺陷及验法写入方案；原生输入缺失或已变，先回负责方取得同一需求的有效输入。没有合法接续身份，保住原件并停在写入前。

| 已有授权 | 做哪几步 | 第 2 步的 `--requested-phases` 与正文结果 |
|---|---|---|
| 完整设计交接 | 第 1、4 步，不声明阶段请求 | — |
| 只要 Spec | 第 1—4 步 | `spec`（正文加 `--requested-results spec.md`；typed-only 只传原生机器目标名） |
| 只要 Plan | 第 1—4 步 | `plan`（正文加 `--requested-results plan.md`；typed-only 只传原生机器目标名） |
| 实现方案（到 Plan） | 第 1—4 步 | `spec,plan` 且重复传 `--requested-results spec.md --requested-results plan.md` |

1. **施工单位设计准备**（成文前已做完且 `inventory` 非空时跳过）：**已准入但无 CU（`inventory` 为空）是待准备状态，不是成功终点，空集合没有覆盖**——直接准备候选再接受；接受已成功则按 `inventory` 接续，不重复接受。蓝图准入后按 change-unit-progression 设计准备段，把分解候选按原生 `[{providerId, artifact}]` 写进
   `<需求目录>/blueprint/change-unit-candidates.json`。每个候选的 `design_refs` 写它实际承担的设计对象与采用的必需决定；整批候选合起来认领原生派生的必需设计义务，
   依赖由原生派生，别的施工单位的义务不抄进来。原生报 `change_unit_design_closure_incomplete` 时，按它点名的承载选一个真正负责的施工单位认领。
   跑 `npm run check:change-unit -- --project-root <根> --blueprint <蓝图> --accept-candidates <候选文件> --json`：接受成功后原生删除候选文件；被拒时候选保留、不写施工单位，按报错改候选再接受。
   已有施工单位、或接受后未就绪修好之后，跑同一命令的 `--readiness`（替换 `--accept-candidates <候选文件>`）。返回里各字段分开用：
   - `accepted`：这一次接受了哪些施工单位，接受已经生效；之后就绪不成立也不再重复接受。跑 `--readiness` 时它为空是正常的；
   - `inventory`：全部施工单位的身份（`feature_id`、`canonical_path`，含退役的），之后各步的 Feature 标识与目录从这里取，不按业务名拼；若 `inventory` 为空，先按上文准备候选并接受，不得按空集跳过；
   - `status`、`readiness`、`ready_ids`：只有 `ready_ids` 里、且在本次授权内的施工单位往下做。未就绪按 `readiness` 点名的问题修好再跑 `--readiness`，
     返回 busy 时等占用解除再跑；只是评审文档物化失败时按返回的 `rebuildCommand` 重建。
   停在选择施工单位之前，不启动 Goal Mode。
2. **一次声明本次请求**：进入施工路径前先复用 `canonicalStoryBytes` 核对已登记 `AR/story.md` 磁盘物理字节与归一字节一致（若 SVG 视图激活，先 `story-build view --mode mermaid` 并重跑 `story-build check --deliver` 核登记身份与字节，切 SVG 后的后续原生接续同样先做该核对；真实改动走 `/story update`）。再对 `ready_ids` 里获准的每个施工单位跑一次
   `npx ts-node scripts/goal-mode-entry.ts --project-root <根> --framework-root <根>/framework --feature <FID> --prepare-scope --completion-target request --requested-phases <按上表> --requested-results <按上表> --requirement-file <已登记AR/story.md>`。
   `--completion-target` 固定 `request`（不写 `feature`）；`<已登记AR/story.md>` 是交付门核过登记身份的当前 `AR/story.md`，之后各阶段沿同一次绑定，不另造临时需求文件。
   双正文（「实现方案（到 Plan）」）重复传 `--requested-results spec.md --requested-results plan.md`；单篇只传对应阶段与文件名；typed-only 只传实际获准的原生机器目标名。
   要执行哪些阶段、哪些由已有依据复用，照它返回的 `phase_chain` 与 `obligations`：不先单做 Spec 再换范围，也不删链上的阶段；仅对本次未请求独立正文的纯粹前置复用阶段不补跑复用的阶段。原生要求的阶段超出本次授权时，停下照实说明，不自行扩大请求。
   **空链或部分入链未交正文**：冻结 `requested_results` 仍含尚无已核验闭环的获准正文（如 `spec.md`）时，均不跳过该正文阶段；当前范围持有者、实际 `phase_chain` 与 `facts.md` 建立者/身份字段直接按第 3 步从 `knowledge-task.mjs` 第 1 块读取——feature 持有时同一冻结先完成所欠前序正文、Spec 独核与 `--sync-closure`／`disposition` 证据发布再进后续阶段（闭环发布前 `plan` 不得先跑），已转交沿所属 `run/NEXT`；逐阶段执行 `harness-runner.ts --phase <spec|plan>`、`--execute-verifier`、`check-receipt`/`--sync-closure` 与 `framework-access.mjs --action disposition`。
3. **按 `phase_chain` 与获准阶段逐阶段做完**（先读知识、写入前再绑定）：
   - **先读本 CU 知识**：先跑 `node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <根> --feature <FID> --action P --audience author --out <工程内相对路径>` 并打开读毕（范围未冻结时返回带「预览，执行范围未冻结」的只读预览，送达本 CU 项目事实、适用规约、设计模式与归属，**不记 usage、不写 CU**；`spec` 取上篇，`plan` 及后续实现侧按本 CU 归属取下篇；范围已冻结则直接得到正式任务包，跳到写入与核验）；
   - **写入前准备与范围绑定**（仅范围未冻结时）：缺本阶段投影先跑 `npx ts-node scripts/prepare-blueprint-design.ts --feature <FID> --phase P --project-root <根> --framework-root <根>/framework`（Spec 准备 `acceptance.yaml`，Plan 准备 `contracts.yaml` 与 `use-cases.yaml`；原生权威要求但投影缺失时回设计负责方补齐，不解释成“已复用”）；随后跑 `node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <根> --feature <FID> --freeze-scope` 绑定当前原生选中输入（返回 `frozen`/`reused` 后继续，输入变化时旧绑定拒用并交回责任方）；最后以同一命令重取正式任务包（同时记录阶段开始 usage，完整顺序见 [`story-knowledge/SKILL.md`](../../story-knowledge/SKILL.md)「范围未冻结时」）；
   - **写作与核验闭环**：按原生 Spec / Plan Skill 与 `hooks/<阶段>/author.md` 写入本阶段真实产物（准备结果标 `absent` 的由本阶段写，标 `invalid` 或与共同设计冲突的交回设计负责方；**只到 Plan 时不得修改业务源码**，组件缺陷与验证方案写入 Plan），再跑 `npx ts-node harness-runner.ts --project-root <根> --phase P --feature <FID>`，审查与收口照末尾 `NEXT:` 按 [`reference/phase-closure.md`](../reference/phase-closure.md)「闭环」表执行。
   本阶段收口了才进下一阶段；NEXT 要求回到前一阶段时先回去做。
4. **最后交接**：授权范围内的施工单位都做完后再跑一次 `story-build check --deliver`，通过才交回结果；报依据变了按第 5 步处理。
5. **共同设计在这一段变了**（失败处置顺序）：先取 `feature.yaml`、原需求、scope、CU 投影与当前报告对齐同一逻辑身份，再分清受影响施工单位的冻结状态——**未冻结**且已授权时由设计负责方修订并走原生准入、`change-unit-revise`、`--readiness` 与本阶段原生准备，再按第 2—4 步普通接续；
   **已冻结且旧来源仍可验证**且原请求仍有 Plan 义务时，**先在改权威来源前**用 `goal-mode-entry --feature <FID> --prepare-run --adapter <已核可用宿主> --run-mode attended --requirement-file <需求文件>` 转交并记下 `source run ID`（已在合法 attended 请求中则沿用原身份），再由设计负责方修订、交原质询者复核、重新准入并更新同一施工单位；
   随后保全旧阶段输入、按新权威重新准备，原授权仍有真实未完项时以同命令加 `--supersede <source run ID>` 取得 `continuation=successor`（核原文、`requested_results`、必需义务与终点相同），沿其 `--next` 完成契约/回执并消费一次 `scope_revised`，仅止原请求（中断后按原后继 ID 用 `--next` 接回，不重发请求、不写 Feature 完成）；
   **仅上述成功修订后**（含人答改变原承诺后的有效修订），同步 Story 里受影响的章节，`story-build review --action prepare` 交独立读者按当前正式全文与前次发现复核（同父会话优先续接原读者，换读者时沿派审载体分段首读并通读当前全文；已定事实未变的纯结构读或确定性准备、无业务变化时不另派审查），`story_flow.py story` 重新登记并回到第 4 步；未获施工扩权的文档更新只报告施工影响。
   **已失效且无可用转交**（改权威后才事后转交被旧 binding 拒绝）或宿主不支持 attended 时，保留失败与原产物、如实报告缺口并**结束此次接续**，不进入上述同步或第 4 步，不造缺口开 run、不改授权、不手写 `PASS` / 批量改 provenance / 复制旧材料门、不代换宿主或转 headless。若正常输入仍在原生公开入口重现同一错误，交出最小同对象输入、原生错误与正式所有者，不手改内部 scope、feature 或审查状态。

原生报候选 `differs`、要求修订权威或 Goal 权威时，保留原失败与已有产物，把具体请求与报错交设计负责方定合法路径：不加 `--overwrite`、不手改冻结记录，不为绕过报错换运行方式。
原生因当前真实 blocker 拒绝施工时，按它点名的问题回设计负责方；问题解决后形成设计或决定，原缺口留作历史，缺口状态只取原生的 `open_decision`、`blocker`、`not_applicable`。
依赖没满足的施工单位等它的依赖，其余获准的施工单位照常推进。
