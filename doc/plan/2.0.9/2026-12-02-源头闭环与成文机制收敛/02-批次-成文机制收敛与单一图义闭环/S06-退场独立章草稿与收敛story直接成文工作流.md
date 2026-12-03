# S06 退场独立章草稿与收敛story直接成文工作流

修订 2 · 2026-12-02 · 强化交接档 · 所属批次：`02-批次-成文机制收敛与单一图义闭环`。对应规格 `R04`、`R08`（锚点 `A2`、`A5`；标准 `B4@8`、`B6@4`）。

**已放行。** 随步修正已匹配本 CU 但映射小节无正文时的提示，保留成文门拒绝与 CU 缺口，核有内容、无关及命中但缺失的三种正常分流。随 S08 组合评审；见[本轮评审 R1](../评审意见/2026-12-03-003100-S16至S18独立复评与S06放行.md)。

## 1. 必读输入

- [2.0.9 整版规格 §4.2 `R04` 与 §4.4 `R08`](../../../../spec/2.0.9/2026-12-02-源头闭环与成文机制收敛.md) 与 [四维纠偏 D4-1/D4-4](../../../../spec/2.0.9/参考/2026-12-02-全草稿四维反审视与纠偏定案.md)
- 源码现状：`extensions/devops/base/skills/story/scripts/core/story/{drafts.mjs,chapter.mjs,chapter-contract.mjs,context.mjs,check.mjs,language.mjs,appendix.mjs,figure-reading.mjs,story-inputs.mjs}`、`extensions/devops/base/skills/story/scripts/core/story-build.mjs`、`extensions/devops/base/skills/story/scripts/core/flow/routing.py`（`L118–123`、`L185–207`）、`extensions/devops/base/skills/story/{SKILL.md,phases/story-write.md}`

## 2. 已定决定（含强化交接关键句与合法分流对）

1. **严格按 4 步 expand–contract 顺序退场 `drafts.mjs` 与 `chapter` 命令（防 `M16`/`R03` 与模块崩溃）**：
   - **第 1 步（迁共用工具）**：将 `story/drafts.mjs` 中的 `SHELL` 与 `shellArg` 原样迁入 `story/context.mjs`，同步更新 `story/figure-reading.mjs:18`、`story/story-inputs.mjs:11`、`story-build.mjs:44` 与 `story/chapter.mjs` 的导入路径；
   - **第 2 步（保章内判据、改接续定位）**：保留 `story/chapter.mjs` 中的章内检查函数 `chapterProblems`（供 `story/check.mjs:9,242` 继续调用）并把 `nextSteps` 改为直接根据 `AR/story.md` 当前 `<!-- 待写 -->` 章节、章节合同读者问题、`story-template.md` 与 `story-inputs` 输出下一步指引；
   - **第 3 步（删旧实现与死导出）**：删除整个 `story/drafts.mjs` 文件；从 `story/chapter.mjs` 与 `story-build.mjs` 删除 `cmdChapter`、`stripDraft`、`writeDrafts` 及 `COMMANDS` 中的 `chapter` 条目；同步从 `story/chapter-contract.mjs` 删除仅被 `drafts.mjs` 调用的无消费者导出 `chapterSeedRows` 与 `missingPickedSeeds`（防止触发 `M16-patch-residue` BLOCKER）；
   - **第 4 步（清悬空文案）**：全面清理 `flow/routing.py`（`STORY_STAGE_ORDER` 与 `story_stage_step`）、`story/check.mjs`（`L119, 233`）、`story-build.mjs`、`skills/story/SKILL.md`（`L3, 53, 71`）与 `skills/story/phases/story-write.md` 中所有 `drafts/`、`章草稿`、`story-build chapter --from` 字样（防止触发 `R03-author-chain-dangling`）。
2. **复用 `story-build project` 幂等同步 + 只读 `story-build check --draft` 分态检查（不新增 `sync` 子命令名）**：
   - `story-build project`（`cmdProject`）：对已存在的 `AR/story.md` 按序幂等执行 `switchView(featureRoot, 'prepare')`（为正式 Mermaid 图块建源 ID）→ `projectAppendix`（重投第 10 章机器区并守 `zoneHandEdited`）→ `renumberStory`（重编标题与图题序号，容忍未动笔章节保留 `<!-- 待写 -->`）；`number` 子命令保留兼容现有调用与幂等单测；
   - `story-build check`（纯只读检查）：新增可选布尔参数 `--draft`——当传 `--draft` 时，允许尚未动笔的章节保留初始 `<!-- 待写 -->` 占位，仅对已动笔章节做完整章内结构、语言红线、图片与附录机器区检查；**不传 `--draft` 的默认 `story-build check`、`review --action prepare`、`registration-check` 与 `check --deliver` 100% 阻断任何残留 `<!-- 待写 -->`**。
3. **`language.mjs` 与 `appendix.mjs` 精准退火（守住 `S05`/`P07`/`P08`/`S06`）**：
   - `story/language.mjs`：原封保留激活规约编号（如 `SEC-01`）、真实工程代码标识符（如 `applicationId`、`user_id`、`ShareDraftStore`、方法调用 `load()`、成员引用 `WalletHAManager.chartBuilder`）、仓内文件路径（除附录材料清单外）与未归档内部坐标拦截；放宽纯中文、自然业务短语、合法业务产品名与版本号反引号（如 `` `待接受` ``、`` `充值中` ``、`` `iPhone` ``、`` `HarmonyOS` ``、`` `3.6.0` `` — S21 纠偏口径，交付实现由 [S27](S27-直写续写图义保全与独审回件修复.md) 计量一次），删除 5 个硬编码括号标签词表；
   - `story/appendix.mjs`：保留空节与 `{{...}}` 模板占位符拦截（守 `S06`），删除 `TBD/略/待补充` 有限枚举词表（敷衍待定交 Story 独立读者语义阻断）。
4. **关键提示词定句（写入 `phases/story-write.md` 顶部与第五节，不改语义）**：
   > **直接成文与断点续写**：`story-build skeleton` 在 `AR/story.md` 铺好固定十章标题、`<!-- 待写 -->` 续写标记与第 10 章附录机器区。写完 `story-template.md` 映射卡后，直接在 `AR/story.md` 按业务关系替换对应章节的 `<!-- 待写 -->`（不动附录 `<!-- story-build:... -->` 机器注释区）。撰写中途随时运行 `story-build project` 幂等同步正式图块编号、附录机器投影与章节序号，并用 `story-build check --draft` 检查已写章节；十章全部写完并完成回看后，运行不带 `--draft` 的 `story-build check` 与 `review --action prepare` 定稿。
5. **合法输入分流对**：
   - **输入 A（撰写中增量检查）**：`AR/story.md` 第 1–5 章已写完（正文中含 `` `充值结果确认中` `` 中文反引号），第 6–9 章仍为 `<!-- 待写 -->` → `story-build project` 正常投影编号且不报错，`story-build check --draft` 退出 `0`；而运行默认 `story-build check` 或 `review --action prepare` 明确报出第 6–9 章残留 `<!-- 待写 -->` 并退出 `1`。
   - **输入 B（红线违规）**：第 5 章正文出现代码标识符 `` `ShareDraftStore` `` 或激活规约号 `SEC-01`，或手改了附录 `<!-- story-build:begin/end -->` 机器区 → 无论 `check --draft` 还是默认 `check` 均准确报错拦截。

## 3. 实现设计落点

混合落点：成文核心脚本（`scripts_mjs`）、Python 阶段路由文案（`scripts_py`）与成文 Skill 指令（`prompts_md`）。

## 4. 文件动作

- `extensions/devops/base/skills/story/contracts/story-chapters.json`：在本步退出草稿写入方时，同次移除 `update_files.editable` 的 `AR/story-src/drafts/**`，以现有 update 回归核直接成文后的快照与撤回。

- `extensions/devops/base/skills/story/scripts/core/story/context.mjs`：迁入并导出 `SHELL`、`shellArg`。
- `extensions/devops/base/skills/story/scripts/core/story/{figure-reading.mjs,story-inputs.mjs}`：将 `shellArg` 导入源改为 `./context.mjs`，`story-inputs.mjs` 去除草稿路径依赖。
- **删除** `extensions/devops/base/skills/story/scripts/core/story/drafts.mjs`。
- `extensions/devops/base/skills/story/scripts/core/story/chapter.mjs` 与 `chapter-contract.mjs`：删除 `cmdChapter`、`stripDraft`、`chapterSeedRows`、`missingPickedSeeds`；保留 `chapterProblems` 与基于 `AR/story.md` 的 `nextSteps`。
- `extensions/devops/base/skills/story/scripts/core/{story-build.mjs,story/check.mjs}`：移除 `chapter` 子命令，升级 `cmdProject`，在 `check.mjs` 实现 `--draft` 仅放过未写章初始 `<!-- 待写 -->` 而默认 `check` 全拦。
- `extensions/devops/base/skills/story/scripts/core/story/{language.mjs,appendix.mjs}`：放宽纯中文反引号，退括号标签与 `TBD/略` 词表，保留代码词/规约号/路径/空节/`{{...}}` 拦截。
- `extensions/devops/base/skills/story/scripts/core/flow/routing.py`、`skills/story/{SKILL.md,phases/story-write.md}`：同步为直接编辑 `AR/story.md` + `project` + `check --draft` 正向指令（精简冗余段落使 `scripts_py` 本步再净减 `~8` 行）。
- `test/tests/{test_story_build.py,test_story_inputs.py,test_story_update.py,test_adapt_ownership.py,test_adapt_source_kinds.py,test_in_place_adapt_and_distribution.py,test_verifier_report_protocol.py}`：清退专测 `drafts/` 与 `story-build chapter` 的旧用例，迁移保留章内判据、机器区保护、编号幂等与 `--draft`/定稿门边界单测。

## 5. 保持与退出

- **保持**：保留 `skeleton` 十章锚、`<!-- 待写 -->` 续写、`zoneHandEdited` 附录机器区保护、`number` 幂等编号、以及 `S05`/`P07`/`P08`/`S06` 确定性拦截。
- **退出**：完整退出 `AR/story-src/drafts/`、`story/drafts.mjs`、`story-build chapter`、`chapterSeedRows`/`missingPickedSeeds`、纯中文反引号禁令、5 个括号标签词表及 `TBD/略` 枚举词表。

## 6. 完成条件

1. `story/drafts.mjs` 已删除，`story-build` 无 `chapter` 子命令；
2. `python test/scripts/check_failure_modes.py` 中 `M16`、`R03`、`S05`、`S06`、`P07`、`P08` 全部通过（`0 FAIL`）；
3. `project` 重复执行两次字节完全幂等；`check --draft` 与默认 `check`/`review --action prepare` 对 `<!-- 待写 -->` 的分流完全符合第 2 节。

## 7. 验证入口

```powershell
python -m pytest test/tests/test_story_build.py test/tests/test_story_inputs.py test/tests/test_writing_flow.py test/tests/test_mechanism_budget.py -o cache_dir=output/scratch/2.0.9-s06/.pytest_cache
python test/scripts/check_failure_modes.py
python test/scripts/budget_report.py --base 2.0.8 --to HEAD
```

## 8. 预期结果

- 单测与失效形态检查通过，`scripts_mjs` 与 `prompts_md` 大幅净减；
- 本步预计预算：`G92 / X435`（净减约 `343` 有效行，其中 `scripts_py` 净 `-8` 行）。
