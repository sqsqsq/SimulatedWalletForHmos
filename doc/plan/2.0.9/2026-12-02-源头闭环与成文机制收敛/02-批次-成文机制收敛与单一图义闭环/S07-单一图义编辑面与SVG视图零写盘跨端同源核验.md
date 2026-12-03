# S07 单一图义编辑面与SVG视图零写盘跨端同源核验

修订 2 · 2026-12-02 · 强化交接档 · 所属批次：`02-批次-成文机制收敛与单一图义闭环`。对应规格 `R05`（锚点 `A2`、`A5`；标准 `B3@12`、`G2@9`）。

## 1. 必读输入

- [2.0.9 整版规格 §4.2 `R05`](../../../../spec/2.0.9/2026-12-02-源头闭环与成文机制收敛.md) 与 [四维纠偏 D2-1/D3-1/D4-2](../../../../spec/2.0.9/参考/2026-12-02-全草稿四维反审视与纠偏定案.md)
- 源码现状：`extensions/devops/base/skills/story/scripts/core/story/{figure-view.mjs,figure-reading.mjs,context.mjs,design-source.mjs}`、`extensions/devops/base/skills/story/scripts/core/{story-build.mjs,story_flow.py,flow/state.py}`、`extensions/devops/base/skills/story/reference/svg.md`

## 2. 已定决定（含强化交接关键句与合法分流对）

1. **确立 `AR/story.md` Mermaid 围栏为唯一图义编辑面（消灭双真源静默覆盖）**：
   - 修改 `story/figure-view.mjs`：`AR/story-src/figures/<ID>.mmd` 改为脚本自动维护的**只读派生镜像**。当运行 `switchView(featureRoot, 'prepare')`（由 `story-build project`、`review --action prepare`、`view --mode prepare` 调用）或 `switchView(featureRoot, 'mermaid')` 时：
     - 若图块当前为合法 `form === 'mermaid'`，且其内部 Mermaid 文本与已有 `<ID>.mmd` 不同，**以 `AR/story.md` 当前 Mermaid 正文更新 `<ID>.mmd`**（因 `figure-reading.mjs` 的图审绑定 `<ID>.mmd` 的 SHA-256，更新 `.mmd` 会使对应旧 SVG 图审自动变为 `stale`，天然阻止拿旧 SVG 冒充新图义！）；
     - 若图块当前为合法 `form === 'svg'`，调用 `view --mode mermaid` 时照常从 `<ID>.mmd` 还原 Mermaid 围栏；
     - 保留 `view --mode prepare --id <ID>` 仅用于图块标记内部损坏时从备份 `.mmd` 显式抢修；
   - **不引入无头浏览器转 PNG，不拆 `has_vision` 双分支**：完整保持 1.9.9 纯文本 XML SVG + `figure-check.py` + 独立源码审查闭环。
2. **关键提示词定句（同步改写 `skills/story/reference/svg.md:8-15` 与 `figure-view.mjs` 报错提示，不改语义）**：
   > **唯一图义编辑面**：`AR/story.md` 里的正式 Mermaid 围栏是图义的唯一编辑位置，`AR/story-src/figures/<ID>.mmd` 是 `story-build project` 与 `view` 自动同步的只读派生镜像（供制作同 ID SVG 与绑定图审哈希，禁止直接手改 `.mmd`）。若当前本地处于 SVG 阅读视图（块内为 `![<ID>](figures/<ID>.svg)`），改图义前先运行 `story-build view --mode mermaid` 切回正式 Mermaid 形态，直接修改 `AR/story.md` 里的 Mermaid 围栏后再运行 `story-build project` 同步图源并重做或更新同图 SVG。
3. **抽出 `canonicalStoryBytes` 实现 SVG 视图态跨语言零写盘核验**：
   - 在 `story/figure-view.mjs` 导出纯函数 `canonicalStoryBytes(featureRoot)`：读取盘上 `AR/story.md`，若不含 `form === 'svg'` 图块则直接返回原文件 Buffer；若含合法 `form === 'svg'` 图块，则在**纯内存中**按原文件换行符（`\r\n` 或 `\n`）与 `separateMarks` 规则将其替换为对应 `<ID>.mmd` 的 Mermaid 围栏并返回还原后的 UTF-8 Buffer（若存在坏图块或缺失 `<ID>.mmd`，返回明确 `problems`）；
   - **Node 侧三处统一消费**：`story/context.mjs::ledgerDigestProblems` 对 `AR/story.md` 改算 `canonicalStoryBytes` 的 SHA-256（使 `story/design-source.mjs::storyCurrency` 在跨需求读关联 Story 时处于 SVG 视图态也不误判 `stale`！）；`story-build.mjs` 中纯只读命令 `check`、`basis`、`registration-check` 不再进写盘的 `withView` 切盘两次，直接读内存还原后的正式文本与摘要实现**100% 零写盘**（写盘命令 `project`、`number`、`review --action prepare`、`archive` 保持正式形态保证）；
   - **Python 侧对齐**：从 `story_flow.py` 的 `VIEW_READERS` 移除 `"status"`（保留 `"story"`、`"publish"`、`"update"`）；在 `flow/state.py::registration_drift` 中对 `AR/story.md` 采用与 `canonicalStoryBytes` 完全一致的图块行级内存还原规则计算 SHA-256（严格保留原文件 `\r\n` / `\n` 与标记空行）。
4. **合法输入分流对**：
   - **输入 A（正文改 Mermaid 图）**：`AR/story.md` 中 `fig-xxxxxxxx` 已包标记且原有通过审查的 `fig-xxxxxxxx.svg`；作者直接在 `AR/story.md` 修改该 Mermaid 围栏增加超时未知分支并运行 `story-build project` → 正文新图保留未丢，`fig-xxxxxxxx.mmd` 自动更新为新内容，`fig-xxxxxxxx` 的增强状态自动变为 `stale` 提示重审 SVG。
   - **输入 B（本地处于 SVG 阅读视图态查询与跨 CU 读取）**：成文已登记后切至 `view --mode svg`（盘上 `AR/story.md` 含 `![fig-...](figures/fig-....svg)`，分别测 LF 与 CRLF 两种换行） → 运行 `story_flow.py status`、`story-build check` 与下游 `unitSources` 均报 `current`/无漂移，且盘上 `AR/story.md` 的 mtime 与字节保持 SVG 视图原样不动。

## 3. 实现设计落点

混合落点：图块视图与成文上下文脚本（`scripts_mjs`）、Python 流程入口与漂移核验（`scripts_py`）、SVG 参考文档（`prompts_md`）。

## 4. 文件动作

- `extensions/devops/base/skills/story/scripts/core/story/figure-view.mjs`：将 `prepare`/`mermaid` 改为以 `form === 'mermaid'` 正文同步更新 `.mmd`，新增导出 `canonicalStoryBytes(featureRoot)`，同步更新 `RECOVER` 提示语。
- `extensions/devops/base/skills/story/scripts/core/story/context.mjs`、`check.mjs` 与 `story-build.mjs`：`ledgerDigestProblems` 与只读 `check`/`basis`/`registration-check` 改用内存还原正式文本与字节，脱离 `withView` 写盘副作用。
- `extensions/devops/base/skills/story/scripts/core/{story_flow.py,flow/state.py}`：从 `VIEW_READERS` 移除 `"status"`，在 `state.py::registration_drift` 实现与 `canonicalStoryBytes` 字节对齐的 SVG 图块内存还原哈希（保持 `scripts_py ≤ 6,336`）。
- `extensions/devops/base/skills/story/reference/svg.md`：同步改写第 `8–15` 行唯一编辑面规则。
- `test/tests/{test_figure_view.py,test_writing_flow.py,test_story_build.py}`：更新旧“`.mmd` 覆盖正文改动”单测（`test_figure_view.py:618-622, 669-676`）为“正文 Mermaid 同步更新 `.mmd` 且使旧 SVG 失效”，新增 CRLF + LF + SVG 视图态 Python `registration_drift` 与 Node `ledgerDigestProblems`/`storyCurrency` 同 SHA-256 零写盘对拍测试。

## 5. 保持与退出

- **保持**：保留 `figure-check.py` 纯文本 XML 结构检查、`figure-reading.mjs` 独立源码图审、`archive` 归档必须输出纯正式 Mermaid（不含本地 SVG 链接）及归档后恢复本地 SVG 视图能力。
- **退出**：退出“`.mmd` 静默抹掉 `AR/story.md` Mermaid 修改”与“`story_flow.py status` / 只读 `story-build check` 改写磁盘文件”的副作用。

## 6. 完成条件

1. 修改 `AR/story.md` 已管理 Mermaid 图块后运行 `project`，新图保留且 `.mmd` 更新、旧 SVG 标记为 `stale`；
2. LF 与 CRLF 两种换行格式下，切至 `svg` 视图态运行 `story_flow.py status`、`story-build check` 与 `unitSources` 零写盘且 Python/Node SHA-256 逐位一致；
3. `test_mechanism_budget.py` 通过（核 `scripts_py ≤ 6,336`）。

## 7. 验证入口

```powershell
python -m pytest test/tests/test_figure_view.py test/tests/test_writing_flow.py test/tests/test_story_build.py test/tests/test_mechanism_budget.py -o cache_dir=output/scratch/2.0.9-s07/.pytest_cache
python test/scripts/budget_report.py --base 2.0.8 --to HEAD
```

## 8. 预期结果

- 上述测试全绿，`svg.md` 与 `figure-view.mjs` 无真源冲突表述；
- 本步预计预算：`G58 / X42`（其中 `scripts_py` `12 / 4`，叠加 S02/S06 减量后 `scripts_py` 约 `6,333 ≤ 6,336`）。
