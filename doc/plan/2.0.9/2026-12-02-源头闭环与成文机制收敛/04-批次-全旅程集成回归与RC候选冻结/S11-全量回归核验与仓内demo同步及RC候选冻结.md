# S11 全量回归核验与仓内demo同步及RC候选冻结

修订 4 · 2026-12-03 · 强化交接档 · 所属批次：`04-批次-全旅程集成回归与RC候选冻结`。对应规格 `R08`–`R10`、`T3`、`T5`（锚点 `A1`–`A6`；`AGENTS.md §5 & §7`）。

**开工裁定（2026-12-04）。** 设计者已核准 S36；用户接受固定包 U1 作为已知限制。现在可执行本卡，门禁齐备后交回签冻结。[本轮裁定](../评审意见/2026-12-04-014917-S46至S48复评与S11开工裁定.md)

## 1. 必读输入

- [合流树与冻结前置](../00-实施方案.md#执行者当前范围)：01–03 批必修项复评通过，06 批候选相关整改已合入验证，08–10 批取得 S36 设计者核准。07 批单独收口。
- [AGENTS.md §5 维护预算与 §7 Extension 安装与发布](../../../../../AGENTS.md#7-extension-安装与发布) 及 [维护操作 §3–§4](../../../../release/维护操作.md)
- 文件现状：`extensions/devops/manifest.yaml`、`demo/doc/extensions/`、`test/regression/mechanism-budget.yaml`

## 2. 已定决定

1. **递增候选号并同步仓内 `demo`（`AGENTS.md §7`）**：
   - 将 `extensions/devops/manifest.yaml` 版本更新为 `2.0.9-rc.1`；
   - 通过维护前台 `python test/scripts/publish_to_demo.py --source extensions/devops --target demo` 将 `2.0.9-rc.1` 装入仓内 `demo`，完成 `framework-init` 与 `/story adapt`（更新 `demo/doc/extensions/devops/knowledge/manifest.yaml` 的 `adapted_for` 游标，核实 `demo/doc/extensions/devops/.adapt/` 临时报告未入 Git、业务知识正文与宿主根受管段无意外漂移）。
2. **更新预算台账并做全量门禁冻结核验（`AGENTS.md §5`）**：
   - 凭用户对本 Plan 的预算批准与设计者对 `>150%` 延续包的具名复核，在 `test/regression/mechanism-budget.yaml` 更新 `release.id: "2.0.9"`、实测 `release.control_g` 及 `plan_approvals`/`confirmations` 记录（保留 `1806aa59` 起点与 `G4250` 原始分母不重置，不放宽任何分类 `interim_ceiling`）；
   - 执行全量离线 `pytest`、全量 `check_failure_modes.py`、`check_framework_drift.py`、S40 复评确认的无写入安装核验与 `budget_report.py`，全部保存证据至 `output/evidence/2.0.9-rc1-freeze/`，提交并固定唯一受测 Git SHA。

## 3. 实现设计落点

插件清单版本字段（`data`）、仓内 `demo` 同步安装及预算台账登记。

## 4. 文件动作

- `extensions/devops/manifest.yaml`：版本更新为 `2.0.9-rc.1`。
- `demo/doc/extensions/**`（及受管宿主桥）：经 `publish_to_demo.py` 同源同步并更新 `adapted_for: "2.0.9-rc.1"`。
- `test/regression/mechanism-budget.yaml`：按批准额度与实测端点登记 `2.0.9` 控制线与具名复核记录。

## 5. 保持与退出

- **保持**：保持 `demo/framework/` 零本地补丁（`check_framework_drift.py` 退出 `0`）、`demo` 既有四类业务知识与模拟对接完整可用、8 项历史确定性防线全绿。
- **退出**：确认 `drafts.mjs`、`cmdChapter`、`template-adjustments.md`、`isFirstAnswerDraft`、`knowledge.mjs` 1.1 回退分支在 `extensions/` 与已装 `demo/doc/extensions/devops/base/` 中均已同步清退。

## 6. 完成条件

1. S40 的只读安装回执与该候选的插件身份、启用态及宿主桥相符，`check_framework_drift.py` 退出 `0`；
2. 全量离线 `pytest` 0 失败、`check_failure_modes.py` 台账全部有效条目 0 FAIL，委派项单列、`test_mechanism_budget.py` 通过且总有效行较 `2.0.8` tag（`3c034cf8`，`20,067` 行）实质净减；
3. `extensions/` 与 `demo/` 已提交固定，工作区 `git status --porcelain` 干净。

## 7. 验证入口

先对仓内 demo 运行 S40 已验的无写入只读安装入口（经原生 `inspectInstanceExtensions`，不触发 `extension.ts` 清理分支），保留 JSON 并核安装身份、启用态、宿主桥及诊断，再执行以下仓根命令。

```powershell
node extensions/devops/base/skills/story-adaptation/scripts/entries.mjs --project-root demo --action check
python test/scripts/check_framework_drift.py
python test/scripts/check_failure_modes.py
python test/scripts/verify.py full
python test/scripts/verify.py assembly
python -m pytest -q test/tools/cli
python test/scripts/budget_report.py --base 2.0.8 --to HEAD --out output/evidence/2.0.9-rc1-freeze/diff-from-208rc4.md
python test/scripts/budget_report.py --package 2.0.1-完整适配 --to HEAD --out output/evidence/2.0.9-rc1-freeze/package-report.md
```

## 8. 预期结果

- 上述验证入口全部退出 `0`，证据完整落入 `output/evidence/2.0.9-rc1-freeze/`；
- 本步预计产品预算：`G1 / X1`；**完成后必须暂停，交设计者签收冻结候选并等待用户明确授权启动 05 批真实 CLI**。

## 9. 执行者交回位置

在本批的 `实施反馈/YYYY-MM-DD-HHmmss-S11-RC1候选冻结-交回.md` 提交交回，写明候选所在 checkout、分支及完整受测 SHA、实际适配和各门禁原件的位置。若在独立 checkout 实施，把交回文件或其可定位的路径和提交号登记到共享工作区本批的 `实施反馈/`，使设计者从总方案即可找到。遇到阻塞时在同一入口说明最后成功的动作、失败回执及能继续的工作。
