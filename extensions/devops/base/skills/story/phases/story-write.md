# 给能决定是否接受这次变化的人写稿

打开签发的原话、有效原件、已有稿和本单实际规则出处（含随单送达的清单与启用规约，按[项目依据读法](../reference/knowledge/protocol.md)在可读范围内核本案适用性与例外，不把不适用条目当硬要求）。先按原件分清**预期行为、已确认的工程选择、当前有限演示、还缺什么**；未确认的产品选择回原责任方，不自行定死业务档位或默认行为。先以可执行的真实主路串起读者需要的条件，再补改变判断的分支，就近交代事实、条件和例外，按[十章合同](../contracts/story-chapters.json)逐章查漏，不按章重复投递长段落，也不给需求增加原件没有的目标、参与方、页面、指标或例外。

只写签发指定的正文路径（默认 `AR/story.md`）及本轮获准的资源写域。已有稿先对照本轮变化，逐处保护有效人工修改与仍成立的事实；两边改到同一处且依据相抵，保住原文并指出位置、影响与待裁定方。

- **按规模取据**：微型单（`trivial`）只据真实原话、已核材料与当前目标区分事实与预期，不编造蓝图或施工单元；短设计按本单绑定验收编号回设计核条件与例外；完整设计与多单元从范围与来源追溯视图节点、运行流及 `acceptance`，多单元在原请求合交一稿。
- **按真实适用项展开**：遵循[十章合同](../contracts/story-chapters.json)十章分工与各章 `guide`、`boundary`；小节用本案真实业务对象和动作命名，指标、上线、事件、埋点与恢复只写真正适用项，不凑占位表。附录核实际适用的规约判定、采用原件版本/摘要与作用，不按全部知识名称点名。

## 同次写作中的图面与配套资源

从实际阅读宽度反查每张图的分流、责任交接、失败后的去向和最后结果。图义错误先改正式源；正式图源已能独立读懂就保留原图。太宽先减少重复步骤，太长按读者动作分图。需要重排时，按[如何组织图面](../reference/svg.md#如何组织图面)复用已授权的查看入口与同图增强工具在本次获准写域内制作同义图和查看件，同宽对读后随本稿交回；没有可用渲染入口时只核图源并交代未实看部分，不下载新依赖、不设图数阈值、不要求所有图转 SVG，也**不在本次受管写作中运行 `view / update` 或另办独立更新**。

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

逐章以陌生读者能作出的决定试读，并用同一合同的 `verdicts.chapter_dimensions` 核全篇；合并近似段落前保住唯一条件、数值、依据与恢复责任。纯正文及必需事实就绪后按宿主签发回报唯一终答（含配套资源时一并回报 `document / resources / editor_sources / view_paths`）；发现需原责任方裁决的实质依据冲突或阻塞缺证时保留已有半稿按签发协议交回原责任方。不调用外部平台、归档脚本或越界改写其他文件。
