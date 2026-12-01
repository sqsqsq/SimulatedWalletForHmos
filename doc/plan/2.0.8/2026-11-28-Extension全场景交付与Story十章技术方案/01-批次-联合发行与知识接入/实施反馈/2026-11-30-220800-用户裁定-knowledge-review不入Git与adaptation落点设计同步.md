# 用户裁定与机制核实同步说明（knowledge-review.md 归回 devops/.adapt/ 由插件自管忽略 + adapted_for 并入 knowledge/manifest.yaml）

- **记录时间**：2026-11-30 22:15（更新自 22:08 初稿，纳入用户最终拍板）
- **记录人**：维护执行者（分支 `story`，当前 HEAD `952163f4`）
- **转交对象**：维护设计者（请据此修订 2.0.8 Spec / S02 / S03 / S38 / S12 方案，落定后由执行者统一实施清理与验证）

## 1. 用户最终裁定（两项已定决策）

### 裁定 1：`knowledge-review.md` 回到 `devops/.adapt/`，且其 `.gitignore` 规则必须由 `devops` 插件自身机制生成（不得依赖仓内 `demo/.gitignore` 手补）

1. **产物定位**：`knowledge-review.md` 是一次性 `story adapt` 过程审查产物，不纳入 Git 归档，落盘路径归回 `<ext>/devops/.adapt/knowledge-review.md`。
2. **忽略规则归属（消除对 `demo/.gitignore` 的过拟合）**：
   - 用户指出：忽略规则若落在 `demo/.gitignore`（含执行者 S38 时对 `demo/.gitignore` 手补 `/doc/extensions/.adapt/`）属于对 `demo` 过拟合，内网业务仓并没有手工加上的规则；必须由 `devops` 插件本身在任意目标业务仓自动生成忽略规则。
   - **源码核实可用原生接点**：`demo/framework/harness/scripts/utils/extension-lifecycle.ts:200-206` 已在 `extension.ts install` 时读取插件 `manifest.yaml > activation.steps`（`scope: local`）的 `outputs` 列表，自动写入目标仓 `<ext>/.gitignore` 的 `# plugin: devops` 托管区（`/<plugin>/<output>`）。
   - 建议设计者在方案中直接通过 `extensions/devops/manifest.yaml > activation.steps[prepare-adapt].outputs`（声明 `.adapt` 目录或同时声明 `.adapt/install-input.json` 与 `.adapt/knowledge-review.md`，需核对 Maison `extension-activation` 对目录/文件 `outputs` 与停用清理边界）让任意内外网业务仓在原生 `install` 时即自动忽略 `devops/.adapt/`；同时撤掉 `demo/.gitignore` 中手补的 `/doc/extensions/.adapt/`，并检查 `adapt-scan.mjs` 的 `missingGitignoreLines` 是否不再向项目根 `.gitignore` 重复写 `/<ext>/devops/.adapt/`。
3. **同步契约收敛**：
   - 从 `demo/` Git 跟踪中移除 `demo/doc/extensions/devops/knowledge-review.md`；
   - `adapt-scan.mjs --mark-adapted` 仍强制核验本机 `devops/.adapt/knowledge-review.md` 存在且匹配当前知识摘要、无 `FAIL`/`blocking`；
   - `--status` / 干净克隆只读检查在已适配（`adapted_for == version`）且无本轮待审变更时，不因 `devops/.adapt/knowledge-review.md` 被忽略缺席而报错；
   - S03 为“受跟踪正式报告迁移与干净克隆读回”新增的 `--migrate-report` 等专用逻辑及对应测试随新方案评估退场（可净减机制预算）。

### 裁定 2：取消独立的 `devops/adaptation.yaml`，将 `adapted_for` 游标移入 `devops/knowledge/manifest.yaml`

1. **为何不写入 `devops/manifest.yaml`**（已核 Maison `70249c20` 源码并向用户确认）：
   - `instance-extension-manifest.schema.yaml:50-53` 对 `kind: plugin` 声明 `additionalProperties: false`；
   - `doc/extensions/manifest.yaml > plugins.devops.files` 强制登记含 `manifest.yaml` 在内的全量 64 位 SHA-256，`verify`/`prepare-skill` 与升版均严格校验；改写 `devops/manifest.yaml` 会触发 schema 报错、指纹漂移及升版冲突/游标丢失。
2. **用户拍板落点**：同意取消独立的 `devops/adaptation.yaml`，把 `adapted_for`（及如仍需的适配元字段）移入业务仓自有的 **`devops/knowledge/manifest.yaml`**（归目标仓所有，跨包升级不被 Maison 覆盖）。
3. **需设计者在方案中补齐的边界**：
   - `devops/knowledge/manifest.yaml` 的 schema 与解析器（`extensions/devops/base/hooks/shared/knowledge.mjs`、`adapt-scan.mjs`、`test/scripts/run_multi_case.py`、`test/tests/test_verifier_chain_in_workspace.py` 等所有消费者）同步读写 `adapted_for`；
   - 若某极简业务仓暂未建立知识文档但执行了 `story adapt`，确认 `devops/knowledge/manifest.yaml` 是否允许 `entries: []` + `adapted_for: "<ver>"`；
   - `demo/doc/extensions/devops/adaptation.yaml` 同步退场，并更新 S02/S03/S38/S39/S12 方案与历史夹具测试。

## 2. 执行者当前停点

- 在设计者据此更新 2.0.8 方案前，执行者保持 `952163f4` 提交不动，不擅自修改 `extensions/` 契约与已签收基线；待方案修订到位后立即按新方案统一实施清理、退场与验证。
