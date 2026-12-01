# S02 开发源目录迁移（`extensions/base/` → `extensions/devops/base/`）与直接消费者/计量对齐交回

- **交付时间**：2026-11-29 05:08
- **对应方案**：[S02-DevOps原生安装与运行入口迁移.md](../S02-DevOps原生安装与运行入口迁移.md)（Plan 修订 4「开发源先切换」）
- **对象提交**：
  - `f17b305c` — `refactor(2.0.8/S02): move development source extensions/base to extensions/devops/base and update direct consumers and canonical metering`（纯目录搬迁 `git mv extensions/base extensions/devops/base` + 直接消费者与规范计量对齐）
  - `618b5052` — `fix(2.0.8/S02): route remaining DEV_SOURCE base lookups in test_in_place_adapt via package_base_dir`（补齐测试文件中 9 处残留 `DEV_SOURCE / "base/..."` 拼接）
- **当前分支状态**：**过渡态（Framework 资产 `56f83898` 已接入 `demo/framework/` 并固定 pin，开发源已切换至 `extensions/devops/base/`；旧 1.1 Story 扩展在 `56f83898` 上不可投放，原可运行组合 `4582583c` / `b80eecd2...` 独立保留）**。

---

## 1. 已完成范围（开发源先切换）

1. **版本控制纯 1:1 搬迁**：在开发分支 `story` 上通过 `git mv extensions/base extensions/devops/base` 整体搬迁全部 117 个交付文件（其中 116 个计入机制预算），原 `extensions/base/` 已不存在，开发树无第二份旧实现、无路径回落。
2. **直接消费者与定位对齐**：
   - 计量器与回归：`test/tests/test_mechanism_budget.py`（`canonical_rel`/`classify_rel` 识别 `devops/base/` 与 `devops/manifest.yaml`，保持知识/适配/演进记录排除规则）、`test/tests/test_budget_report.py`（新增 `DevopsBaseRelocationMetering`，在真实两份 Git 树上验证 1:1 搬迁 `endpoint G=0, X=0`、`invested G=0, X=0`，且真实编辑/删除正常计入 G/X）。
   - 发布器与装配：`test/scripts/publish_to_demo.py`（`package_base_dir()` 优先识别 `devops/base/package-manifest.yaml`；`compose_extension_files()` 动态计算 `base_prefix`）。
   - 影响映射：`test/config/affected-map.yaml`（56 处 `extensions/base/` 路径更新为 `extensions/devops/base/`）。
   - 测试与夹具：`test/tests/test_author_context_entry.py`、`test/tests/test_node_host.py`、`test/tests/test_verify_entry.py`、`test/tests/test_multi_case_cli.py`、`test/tests/test_publish_to_demo.py`、`test/tests/test_in_place_adapt_and_distribution.py`。
   - 仓内检索核对：除历史提交归档引用（`7b117923:extensions/base`、`legacy-preimages.json` 历史摘要表）、搬迁测试反例与文档注释外，`test/`、`extensions/`、`tools/` 中无活动开发树 `extensions/base` 路径残留。

---

## 2. 官方计量与离线验证证据

### 2.1 官方计量（纯搬迁 G0 / X0）

- 证据文件：[budget-report.md](../../../../../../output/evidence/2.0.8-s02/move-check/budget-report.md)
- 命令：`python test/scripts/budget_report.py --base 4582583c --to f17b305c --out output/evidence/2.0.8-s02/move-check`
- 读数：116 个计量文件（摘要 `e2725fe585fd`）、117 个交付文件（摘要 `30834d680db4`），总计 `19936 → 19936`，**`endpoint G=0 / X=0`、`invested G=0 / X=0`、`churn G0 / X0`**，116 个搬迁文件全部记录 `devops/base/... ← base/...` 且 `G=0 / X=0`。

### 2.2 离线验证结果（按对象分层）

| 验证集 | 结果 | 说明 |
|---|---|---|
| `test_budget_report.py` + `test_author_context_entry.py` + `test_node_host.py` + `test_verify_entry.py` | **75 passed, 1 skipped, 67 subtests passed** | 含真实 Git 树 1:1 搬迁 G0/X0 与实改入账断言 |
| `test_contracts_single_source.py` + `test_neutral_knowledge.py` + `test_budget_report.py` + `test_stat_points.py` | **74 passed, 15 subtests passed** | 新源 `extensions/devops/base/` 契约单一真源、中性知识与指标投递全通过 |
| `test_publish_to_demo.py` + `test_in_place_adapt_and_distribution.py`（在 `56f83898` 过渡态下运行） | **39 passed, 30 failed** | 30 个失败全部源于旧 1.1 `entries.mjs` 调用已接入的 Maison `56f83898` 2.0 内部接口（`Cannot read properties of undefined (reading 'map')`），与 S01 报告的过渡态一致；不掩盖，待 Maison 上游插件接点修复后由 S02 原生 `/extension install` 替换 `entries.mjs` |

---

## 3. 尚未执行的 S02 后续范围（受上游 Maison 插件接点阻断）

以下动作严格等待 Maison 上游修复 S01 报告的 6 项插件接点缺口后再实施，本轮不提前删除旧桥或切换 `demo/`：

1. 生成 `extensions/devops/manifest.yaml`（`schema_version: "2.0"`、`kind: plugin`）并退出 `package-manifest.yaml`、`entries.mjs`、`legacy-preimages.json`、`docs.post_check` 与 `adapt-scan.mjs` 旧安装支路。
2. 迁移消费模型实际运行命令路径（`doc/extensions/base/` → `doc/extensions/devops/base/`）与 `paths.mjs` / `usage.py` / `routing.py` / `SKILL.md` / 阶段作者页。
3. 落地 I7 项目根 `.gitignore` 原子追加（`/doc/extensions/devops/.adapt/` 与首升遗留 `/doc/extensions/.adapt/`）与新持久报告 `devops/knowledge-review.md` 归属。
4. 在隔离旧 `9ea602d3` Demo 副本上走真实项目级 UPDATE → 原生 `/extension install .extension-install/devops` → `/story adapt`，验证两份根文件清理与同导航零写后首次签入新版 `demo/`。
