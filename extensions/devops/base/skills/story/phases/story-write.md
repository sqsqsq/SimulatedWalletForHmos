# 给能决定是否接受这次变化的人写稿

用本次原话、已确认决定和可读原件，找出用户要独立办成的几件事。每次沿一件事走到真正结果，把改变行动的条件放在动作旁。不同角色、前提或去向难以一眼配对时拆开讲。先按[十章合同](../contracts/story-chapters.json)取本章的用途、边界和反问，再按关系选用示意；随单送达的知识清单与启用原件按[项目依据读法](../reference/knowledge/protocol.md)按需直读原文与末尾例外，只有适用且经本单正式采用的内容才写入稿件。主句说业务，确切字段可从附录同名条目查到。已有决定与实际实现冲突时保留两者的区别，不从实现反推需求。

**首次落笔示范（中性可替换，不给其他需求加功能）**：某人提交申请，页面显示“已收到”只说明受理，对方确认后才显示办成；提交前离开可以重填，已提交但未收到结果时先查原申请。若本案没有独立确认过程，直接说完成，连同等待分支一起省略。同页存在不同操作去向时按意图分行；每张图前先交代读者要辨认的关系，图外只补连线读不出的条件与结果；正文用不查代码就能判断的业务主句，对应接口字段、键、配置与口径移入附录同名分项。

**必须分辨的情形（只写本案适用分支，禁止凭例造承诺）**：
- **四类事实分开**：明确区分**预期行为、已确认工程选择、当前有限演示、还缺什么**；未确认的产品选择交回原责任方，不自定档位或默认行为。
- **能否再提交看副作用**：正常限制写解除条件（留在功能说明）；已回滚且允许重试才可再办；部分已生效先处理余项；发出后结果未知沿同一身份先查结果。
- **上线与回退分层**：区分可联调/演示、允许正式放开、停止新增与退回无入口旧版后如何接住存量及不可逆边界。
- **冲突与写域边界**：只写签发指定正文路径（默认 `AR/story.md`）与本轮获准资源写域；已有稿逐处保护有效人改。收到独审退回或发现差异时，稿件误述由原作者据原件改；若**正式设计或原决定本身与有效原件冲突**，保留现稿与证据，按签发协议交 `needs_owner` 由原责任方裁决，不擅改设计或绕过裁定。

- **按规模取据**：微型单（`trivial`）只据真实原话、已核材料与当前目标区分事实与预期，不编造蓝图或施工单元；短设计按本单绑定验收编号回设计核条件与例外；完整设计与多单元从范围与来源追溯视图节点、运行流及 `acceptance`，多单元在原请求合交一稿。

## 写前定位与交前自查（受管临时辅助）

原生 `story_tool` 可用时，可沿本次签发原文中的工具绑定 `story-local-tool` 与本调用核准的临时目录 `<scratch_dir>` 取得两类只读派生视图（输出任意 `.md` 或 `.json` 文件名于 `<scratch_dir>/` 下；**不写入正式目录、不进交付清单、不替代宿主收件或独立审读**）：

- **写前定位视图（`<scratch_dir>/prewrite.md`）**：多份材料或深层目录难以直接算相对链接时，传入签入的物化清单、原请求、正式设计或知识清单路径：`story_tool("story-local-tool", ["<物化清单>", "<原请求或知识清单>"], ["<scratch_dir>/prewrite.md"])`。工具按签发正文所在目录计算到各阅读件与图的相对链接并列原件版本与编号；未传入的文件标为 `unverified_not_in_input`，绝不递归读未传入文件。短原话可直接读，无需强调。
- **交前结构自查（`<scratch_dir>/precheck.json`）**：交稿前或改稿后，传入当前正文及本次要比的正式依据或图源：`story_tool("story-local-tool", ["<签发正文>", "<原请求或蓝图>", "<图源.mmd>"], ["<scratch_dir>/precheck.json"])`。返回 `checked_document_sha256`、`checked_inputs`、章序/验收编号/图文引用差异与 `unverified_scope`。**自查后再改稿会使旧报告失效**；工具不可用时按已签原件直核并保留未核范围。

## 同次写作中的图面与配套资源

按[如何组织图面](../reference/svg.md#如何组织图面)区分普通正式图、同图增强与外来原型，从实际阅读宽度反查每张图的分流、责任交接、失败去向与最后结果。图义错误先改正式源；正式图源已能独立读懂就保留原图。太宽先减少重复步骤，太长按读者动作分图。需要重排时在本次获准写域内制作同义图与查看件，同宽对读后随本稿交回；没有可用渲染入口时只核图源并交代未实看部分，不下载新依赖、不设图数阈值、不要求所有图转 SVG，也**不在本次受管写作中运行 `view / update` 或另办独立更新**。

- 签发正文路径去掉末尾 `/AR/story.md` 即为下例目录前缀（仍从工程根起算）。以图号 `flow` 为例，在正文中按同号图块引用（图片替代文字可用有意义的业务图名，目标相对 `AR/story.md`）：

```text
<!-- story-figure:flow:begin -->
![业务流程总览](figures/publish/flow.svg)
<!-- story-figure:flow:end -->
```

  同时保留正式 Mermaid 原文在 `<前缀>/AR/story-src/figures/flow.mmd`、可编辑增强稿在 `<前缀>/AR/story-src/figures/flow.svg`。

- **原生 `story_tool` 可用时**：在同次许可内调用 `story_tool("story-local-tool", ["<前缀>/AR/story-src/figures/flow.svg", "<前缀>/AR/story-src/figures/flow.mmd"], ["<前缀>/AR/figures/publish/flow.svg", "<前缀>/AR/story-src/views/flow.png"])` 一次生成带图源绑定的正式显示副本与 PNG 查看件（实际目录前缀与图号按本次实物替换；已走原生工具时不要再重复跑命令行）。
- **其他具备命令执行权且无原生 `story_tool` 的客户端**：以工程根为 `cwd`，直接调用本次工具绑定的实际脚本（`<ext>/devops/base/hooks/blueprint/story-tool.mjs`），传真实 `--output-root <前缀>`，两个编辑源各传一次 `--input`，显示副本和 PNG 各传一次 `--output`，并把本次签发获准写域内需要落盘的确切文件各传一次 `--allowed-write`（取不到本次签发写域范围时禁止执行工具写入）：

```text
node "<ext>/devops/base/hooks/blueprint/story-tool.mjs" --output-root "<前缀>" --input "<前缀>/AR/story-src/figures/flow.svg" --input "<前缀>/AR/story-src/figures/flow.mmd" --output "<前缀>/AR/figures/publish/flow.svg" --output "<前缀>/AR/story-src/views/flow.png" --allowed-write "<前缀>/AR/figures/publish/flow.svg" --allowed-write "<前缀>/AR/story-src/views/flow.png"
```

- 原型或授权随稿原件副本经同一工具同字节复制到 `AR/attachments/`；不随稿的本地增强图或只读原件副本放 `AR/figures/local/`、`AR/figures/original/`。显示副本和 PNG 不得反充 `editor_sources`。无本地渲染器时保留正式 Mermaid 或已有已核图并交代未实看范围，不写占位图或越界目录。

## 交稿前反查与终答

全篇交稿前反向从正式来源、采用材料和必要验收找整类遗漏，再选一条改变判断的真实条件跨章追到功能、恢复、验收与附录唯一精确值；用同一合同的 `verdicts.chapter_dimensions` 核全篇，不把作者自列标题或编号当作完整范围。纯正文及必需事实就绪后按宿主签发回报唯一终答（含配套资源时一并回报 `document / resources / editor_sources / view_paths`）；发现需原责任方裁决的实质依据冲突或阻塞缺证时保留已有半稿按签发协议回报 `needs_owner`。不调用外部平台、归档脚本或越界改写其他文件。
