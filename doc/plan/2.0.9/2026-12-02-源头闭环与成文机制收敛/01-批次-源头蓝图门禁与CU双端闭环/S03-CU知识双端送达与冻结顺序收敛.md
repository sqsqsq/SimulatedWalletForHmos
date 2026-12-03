# S03 CU知识双端送达与冻结顺序收敛

修订 3 · 2026-12-02 · 强化交接档 · 所属批次：`01-批次-源头蓝图门禁与CU双端闭环`。对应规格 `R06`、`R09`（锚点 `A3`、`A5`、`A6`；标准 `B5@7`、`D1@6`、`G3@21`）。

## 1. 必读输入

- [2.0.9 整版规格 §4.3 `R06` 与 §4.4 `R09`](../../../../spec/2.0.9/2026-12-02-源头闭环与成文机制收敛.md)
- [总方案 §1.2 第 2 点与变化台账第 4–5 行](../00-实施方案.md)
- 源码现状：`extensions/devops/base/hooks/shared/knowledge-task.mjs`（`L80–165`、`L540–660`）、`extensions/devops/base/hooks/shared/knowledge-application.mjs`（`L490–530`）、`extensions/devops/base/hooks/shared/review-inputs.mjs`（`L70–150`）、`extensions/devops/base/skills/story/scripts/core/story/review-object.mjs`（`L54–85`，只读对照）、`extensions/devops/base/skills/story-knowledge/SKILL.md`、`extensions/devops/base/skills/story/phases/design.md`（`L200–219`）

## 2. 已定决定（含强化交接关键句与合法分流对）

1. **修复 `knowledge-task.mjs` 双端事实断供**：
   - 仅在 CU 的正式知识任务中扩充现有相关集合。用已解析的启用知识与同一份 CU 设计取数。① 将 `knowledge.facts` 中形态为 `facets` 的分面事实纳入集合，按现有投送规则送正文。工程能力、部件定位同为项目事实，是否应用由作者结合 `applies_when` 和当前设计判断。② 对 Plan 及后续使用下篇的动作，复用 `designStatPoints(judged).details` 的归属结果。本 CU 承接了明细时，将启用的 `facts × halves` 纳入集合，沿 `bodyFor` 发本动作对应篇。单凭展示文本 `statDelivery()` 非空不能判定归属。无端侧义务仍可有外部结算提示；无效引用沿已有路径报缺口。显式引用的事实、规约及模式继续沿原路径处理。
   - 2.x 业务清单按 `entries[].path/enabled` 激活知识，解析后登记记录的 `audience` 为 `null`。保留既有阶段筛选和上下篇选择，不引入阶段配置、主题字段、文件名匹配或关键词分类。任务正文与 `documents` 来自同一次装配；Plan Verifier 用同一份审查者任务派生必审项。
2. **支持大输出 `--out <工程内相对路径>` UTF-8 直接落盘**：
   - 在 `knowledge-task.mjs` CLI 入口增加可选 `--out <relPath>` 参数：用工程路径守卫校验路径必须位于 `projectRoot` 内（拒绝绝对路径越界与 `..` 逃逸），以 UTF-8 直接写入目标文件并在 stdout 打印单行落盘路径与字节数摘要；不传 `--out` 时保持原 stdout 输出不变。
3. **统一 CU 准备、冻结与取正式知识任务顺序（去内联 `node -e`）**：
   - 在 `framework-access.mjs`（或 `knowledge-task.mjs` 公开 `--freeze-scope` 辅助选项，复用原生 `ensureFeatureExecutionScopeFrozen`）提供一条干净的命令行冻结入口，替代 `story-knowledge/SKILL.md:24-36` 中易错的手拼 `node -e` 长串；同步改写 `phases/design.md:205-207` 与 `story-knowledge/SKILL.md`。
   - **关键提示词定句（写入 `skills/story-knowledge/SKILL.md` 与 `skills/story/phases/design.md` 施工单位段，不改语义）**：
     > **施工单位动笔前唯一顺序**：先运行 `prepare-blueprint-design` 核对候选范围，确认就绪后执行正式范围冻结命令锁定 `execution-scope.json`，随后调用 `knowledge-task.mjs --action <阶段> --feature <CU> --out <工程内临时或工作路径>` 取得含完整第 3 块契约/统计义务与第 4 块相关知识原文（含上下篇对应的下篇）的正式任务包，读毕再动笔编写本阶段产物。
4. **精准卸下后续 CU 的已收口历史 `update` 必审包袱（严禁改动 `review-object.mjs::comparisonContext`）**：
   - 在 `hooks/shared/review-inputs.mjs::updateInputs`（`L72–83`）首行加入：`if (!flow?.update?.open) return null;`。
   - **架构边界红线**：**不得修改** `story/review-object.mjs::comparisonContext` 读取 `update.last_closed` 的逻辑，确保 Story 独立审查与 `update --action close` 的材料键在收口前后保持一致（守住 `E5@4`）。
5. **合法输入分流对**：
   - **输入 A（车钥匙 CU 含 4 类 `event` 明细 + 历史已有 1 轮 `closed` update）**：执行冻结后调 `knowledge-task.mjs --action plan`（作者与 Verifier 两侧）均包含 `facts/event-tracking.md` 下篇（`chartBuilder`、`settle<结果>`）与 `facts/engineering-capabilities.md`；`reviewInputs('plan')` 不含已 `closed` 的历史 `updates/<rid>/`。
   - **路由对照**：用改名的分面事实确认作者与核验者均取得正文；车案取得本 CU 的埋点下篇。只有他 CU 明细或纯外部结算缺口且没有显式引用时，不触发下篇补送；保留归属诊断、其他显式引用、禁用知识与无关规约/模式的原有处理。蓝图与 Spec 仍按原阶段读上篇。
   - **输入 B（同一需求正处于 `update.open` 尚未收口时跑 CU `plan` 核验）**：`reviewInputs('plan')` 照常包含当前 `open` 轮次的 `before/` 评审输入快照与 `update-notes.md`。

## 3. 实现设计落点

混合落点：Node 钩子共享模块（`hooks_mjs`）与知识/设计阶段指令（`prompts_md`）。

## 4. 文件动作

- `extensions/devops/base/hooks/shared/knowledge-task.mjs`：补 `relatedFiles` 事实纳入规则、CLI `--out <工程内相对路径>` UTF-8 写盘与干净范围冻结调用支持。
- `extensions/devops/base/hooks/shared/review-inputs.mjs`：在 `updateInputs` 首行加 `if (!flow?.update?.open) return null;`。
- `extensions/devops/base/skills/story-knowledge/SKILL.md` 与 `extensions/devops/base/skills/story/phases/design.md`（`L200–219`）：删除内联 `node -e` 片段与矛盾预览动笔说明，统一为第 2 节定死的三步顺序与 `--out` 用法。
- `test/tests/{test_knowledge_task.py,test_knowledge_application.py,test_review_closure.py,test_story_update.py}`：新增双端事实送达、`--out` 正常/越界、已 `closed` vs `open` update 在 CU `reviewInputs` 与 Story `reviewObject` 中的正反对照明细断言。

## 5. 保持与退出

- **保持**：保留他 CU 无关规约/模式正文的裁剪能力、蓝图阶段送上篇与施工阶段送下篇的分工、以及 Story `reviewObject` 对 `last_closed` 的绑定（`E5@4`）。
- **退出**：退出 `story-knowledge/SKILL.md` 手拼内联 `node -e "...ensureFeatureExecutionScopeFrozen..."` 指令；退出 `review-inputs.mjs` 将已 `closed` 历史 `update` 塞入后续每个 CU `examined_inputs` 的行为。

## 6. 完成条件

1. 从未冻结 CU 起步，冻结后核作者正式任务原文、Plan Verifier 实际注入的任务原文及由其派生的必审项。车案两端均有埋点下篇与两个分面事实，必审项标明所送篇别；核第 2 节的路由对照。
2. `--out` 写入工程内文件为合法 UTF-8，传入 `../outside.txt` 或绝对外部路径报错退出非 0 且不创建文件；
3. 已 `closed` 的历史 `update` 不出现在新 CU `reviewInputs('plan')` 中，而 `test_story_update.py` 全套 `E5@4` 断言全绿。

## 7. 验证入口

```powershell
python -m pytest test/tests/test_knowledge_task.py test/tests/test_knowledge_application.py test/tests/test_review_closure.py test/tests/test_story_update.py test/tests/test_mechanism_budget.py -o cache_dir=output/scratch/2.0.9-s03/.pytest_cache
python test/scripts/budget_report.py --base 2.0.8 --to HEAD
```

## 8. 预期结果

- 上述测试全绿；实测打印 `knowledge-task.mjs --action plan` 对车钥匙 CU 的完整输出，确认第 3 块统计点与第 4 块 `event-tracking.md` 下篇齐全；
- 本步预计预算：`G32 / X30`（`hooks_mjs` `20 / 12`，`prompts_md` `12 / 18`）。

修订 3 依据：[执行者原交回](实施反馈/2026-12-02-182300-S01-开工核对与方案反审视质疑-交回.md) · [设计者裁定](评审意见/2026-12-02-182800-S01开工质疑独立评审.md)。
