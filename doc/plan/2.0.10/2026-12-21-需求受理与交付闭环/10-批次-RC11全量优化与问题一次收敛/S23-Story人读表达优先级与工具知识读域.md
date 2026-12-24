# S23　Story 人读表达优先级与工具知识读域

[批次](00-批次方案.md) · [总方案与 Checklist 映射](../00-实施方案.md) · W06、07 · 承接 `OPT-A01`–`OPT-A09`、`OPT-B03`（写审去重）、`REG-07/08`（实跑护航）、`BUG-06`、`BUG-07`、`UP-03` · B1–B8（`@64`）、D3、E6

本案没有正式 Story，使用历史缺口和已签实物设计对照，不给 035800 追认成文成绩。

**原件**　相对 `extensions/devops/base/` 查 `skills/story/phases/story-write.md`、`skills/story/phases/story-review.md`、`skills/story/reference/svg.md`、`skills/story/contracts/story-chapters.json`、`hooks/blueprint/story-tool.mjs`。测试查 `test/tests/test_s03_story_and_svg.py`、`test/tests/test_s04_review_and_publish.py`。

## 1. 先查签发，再改写前定位

story-chapters.json 的 publication.rule_refs 已含章合同和 svg.md。story-doc.mjs 给出规则，story-policy.mjs 将其与知识引用合并。先从宿主 publicationToolGrant.read_paths 追到工具实际 inputs，分别记录获准、传入、已查阅。保留原有签发，禁止再建全盘扫描。

保留 story-tool.mjs 的 classifyScratchInputs 已有清单识别、inputMap 路径匹配和前置元数据解析。若授权已有而 inputs 漏传，在工具调用处补齐当前真正需要的文件。知识条目沿 knowledge.mjs 已有的条目、分篇和分面解析语义定位，仅处理输入中已有字节，不调用会另行遍历项目的入口。deriveBlueprintAndKnowledgeSummary 保留蓝图定位、启用状态和真实标题层级（含三级及更深标题、表内条目和尾部例外）。buildPrewriteScratchMarkdown 的写前输出只给当前问题、可打开的出处和未决项。复用合同 questions，不抄全章规则、知识正文或整份标题树。未传入、无权和未启用分开报，不用默认正文掩盖漏传。

## 2. 作者从读者问题组织，独审反查决定

- story-write.md 先按十章合同找本章要回答的问题、真实材料和决定。短关系可用 ASCII，跨方时序用 Mermaid，多分支或回路影响辨认时按 svg.md 做语义重排，保留同号源和正式交付物。多条件多去向拆表，短并列用列表，单一结论用短段。保留原图的真实贡献、来源、切换及编号。撤销按段落行数判退。每章只放帮助读者作判断的内容。
- story-review.md 从原件和实际稿反查。逐章沿合同核完整性，再跨章追同一决定。第 4 章能否解释备选、失败和终止，第 5 章能否查每个条件下的去向，只是两处对照。适用规约、材料贡献或工程决定在蓝图中漏掉，按已有责任方回报，禁止作者自行补出工程事实。已有决定但表达遗漏才退作者。
- 连接 [图面方法](../../../../../extensions/devops/base/skills/story/reference/svg.md)。有视觉且可读时看同版实际画面并记录 display。无视觉按 source 核关系、条件与落点，注明未目视。要求实看且缺实际画面时保留缺证，不把读源算成看图，不拿页面运行截图代替文档图。

## 3. 验收

- 在 `test/tests/test_s03_story_and_svg.py` 与 `test/tests/test_s04_review_and_publish.py` 新增测试：
1. 从真实规则返回、授权到实际工具输入，依次对照完整输入、撤去传入、启用项换版、深层标题和缺例外。手传齐全文件只验解析。断言能打开的实际位置与未签文件未被读取。
2. 对照同一决定在原件、工程、人读稿和图源中的去向。分别移除一个分支、替换一张图、漏登一个适用约束，核发现交回谁。结构测试不签阅读效果，后续授权实跑按 B 域逐章及整稿复评。

**实施判断与交回**　预计 `G 45–95 / X 25–55`。首测运行 `python -m pytest test/tests/test_s03_story_and_svg.py test/tests/test_s04_review_and_publish.py -q`。按步提交后进入 `S24`。
