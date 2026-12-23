# Framework 发版自检清单

官方源码仓发布前的 BLOCKER 与可选项。一次发布产出两份 ZIP，各带同名外侧清单：业务工程用的 `framework-<semver>.zip`，团队开发自有平台用的 `framework-devkit-<semver>.zip`。

| 谁 | 工作目录 | 依赖装在 |
|---|---|---|
| 官方维护者（本清单） | 源码仓根 | 源码仓根和 `harness/` |
| 下游共建仓 | 仓内 `devkit/`，步骤见包内 `DEVKIT.md` | `devkit/` 和 `devkit/harness/` |
| 业务工程 | 工程根 | 只有 `framework/harness/` |

## 自动（BLOCKER）

1. **Harness 回归**

   ```bash
   npm run release:all
   ```

   发布链从仓根运行一次 `npm test`，执行 typecheck、全部 unit、profile、有效 fixture 和根工具测试。每轮开发和 plan 收口使用同一入口。本地排错可按套件名筛选，例如 `npm test -- --filter runner-layout-smoke`，筛选不写全量证明。下面的 pack/verify 命令用于分步诊断，完整发布链已经包含它们。

   Framework 通过校验和冒烟后，发布链从同一提交打出 DevKit，再到临时的普通 Git 仓里当一次下游：只用这份 ZIP，原样执行 `DEVKIT.md` 的命令（只给变量赋值）建仓、克隆、开发样例平台、跑一次完整构建，然后装进业务工程编译，并单独升级插件。这些命令按 Windows 自带的 PowerShell 写，正式发布在 Windows 上跑。其他系统会改走等价步骤，并提示手册的命令未验证。产出的 Framework 除样例平台外须与官方逐字节一致。两件都通过才一起写入 `dist/`。这一段另含一次独立全量，总时长约为单次全量的两到三倍。

2. **Plan 版本门禁 + 维护者 CHANGELOG（dev-only）**

   ```bash
   npm run release:check-plans    # --release：当前窗口 plan 须全完成或已顺延
   npm run release:changelog      # 生成 MAINTAINER-CHANGELOG.md
   ```

   开发期轻量校验（非发布阻断）：`node scripts/check-plan-version.mjs`

3. **发布包规则 + 内容验收**

   ```bash
   npm install          # 根目录，拉取 archiver / extract-zip（仅 maison 发版用）
   npm run release:verify
   ```

4. **产出正式 zip**

   ```bash
   npm run release:pack
   ```

   检查 `dist/framework-<version>.zip` 和 `dist/framework-<version>.manifest.json`（sidecar，不进 zip）。

   DevKit 单独出包用 `node scripts/pack-devkit.mjs`。它只认已提交的内容：有暂存未提交的改动、必要文件没入库或被仓内 `.gitignore` 忽略时拒绝出包。

5. **dry-run 抽查（可选）**

   ```bash
   npm run release:pack -- --dry-run
   ```

6. **layout 烟测（已纳入 `harness` unit：`runner-layout-smoke`）**

   - standalone：`--phase docs` 报告写入 `harness/reports/`，不得出现 `framework/harness/reports/`
   - consumer：可用 `npm run release:pack -- --stage-only` 产出 `dist/release-staging/framework/` 作 fixture 来源

7. **版本窗口切换（发布后）**

   ```bash
   npm run release:version -- bump --patch   # 或 --minor / --major
   ```

   bump 前须已通过 `release:check-plans`；随后补 `RELEASE-NOTES-v<上一版本>.md`。

## 中间候选与正式晋升

```bash
npm run candidate:build
npm run candidate:promote -- --evaluator-report <consumer-golden-report.json> --golden-contract <选定的场外契约>
# 主干已前进时，指定保留的候选来源；该来源的 package.json 决定候选版本
npm run candidate:promote -- --source-root <受测隔离副本> --evaluator-report <consumer-golden-report.json> --golden-contract <选定的场外契约>
```

构建候选要求来源已全部提交。先运行一次根 `npm test`，全绿后打包，再以同一 zip 完成包校验与消费者 lifecycle smoke，最后从同一提交打 DevKit 并独立验证。冒烟验证临时宿主安装、克隆、覆盖升级和全局检查。恢复与交付由真实宿主任务验证。候选 sidecar 记录构建全量起止输入、通过计数、源码身份和同一 zip 身份。`candidate.devkit` 绑定同批 DevKit 的摘要。`complete` 表示候选构建、smoke 和 DevKit 独立验证都已完成。

在隔离宿主安装候选 zip，用原需求及附件发起回归。消费者维护者在场外先按用户来源确定正式评估契约，回归结束后将其交给包内评估器。每条观察写出原始来源及能区分产品行为的事实。评估器按事实和独立方实际引用的本次用例原件匹配。要核对布局的观察标记 `screenshot: true`。

```json
{
  "observations": [
    {
      "id": "opens_expected_surface",
      "source_ref": "doc/requirements/example.md",
      "screenshot": true,
      "facts": [
        { "kind": "action", "operation": "touch", "control_id": "open-summary" },
        { "kind": "presence", "control_id": "extra-control", "present": false },
        { "kind": "visible_text", "text": "Summary", "present": true }
      ]
    }
  ]
}
```

消费者在 `framework/harness/` 目录使用已安装的依赖运行下列命令。本次工程、契约和输出路径使用绝对路径。候选的 manifest SHA 取自构建时的 `in-zip manifest sha`。此评估与临时消费者冒烟分别记录，须核对与受测 ZIP 属同一身份。

```text
npx ts-node scripts/consumer-golden/evaluate.ts --project-root "<宿主绝对路径>" --feature <需求标识> --run-id <运行标识> --contract "<场外契约绝对路径>" --expected-manifest-sha <候选manifest摘要> --out "<评估报告绝对路径>"
```

每条观察须有独立满足结论和同一候选同一用例的可核事实。原生动作检查实际选中的控件与已执行的操作，原生出现/消失检查真实断言。可见文字检查用例结束时的控件树文字投影。每项至少用一个正向出现或可见事实识别状态。要求截图时，须由末态可见文字或最后一次操作之后的原生出现断言确认截图对应的状态，独立方也须引用该截图。中间断言可单独作为观察。晋升读取发布负责人选定的场外契约，核对评估报告的契约摘要与观察集合。

晋升核对构建时绑定的全量通过证明、zip SHA、包内 manifest、consumer golden 和发布 plan 门禁。旧候选仅有日常结果、缺少证明或证明与候选不匹配时重新构建。候选来源按既有打包规则生成发布文件清单，与原 zip 的版本和各文件字节核对。主干进入下一版本时，可指定对应版本且发布内容一致的保留来源，用于检查发布 plan 门禁。DevKit 缺失，或它的字节、清单与绑定的身份不同，也不能晋升。

只有全量、同 zip smoke、golden 和包身份均通过，且仅发布 plan 门禁未过时，候选才标记为 `eligible`。门禁通过后重新执行晋升，把宿主已验收的 zip 和同批 DevKit 原样换进 `dist/`。中途有文件被占用时，上一套正式件会放回原位，两份候选也都还在，解除占用后直接重试。消费者 `framework/harness` 的 `npm test` 仍为 `check:global`。

## 人工（可选）

在获准的消费者工程：

1. 将 `dist/framework-<version>.zip` 解压到工程外的空目录，用解压出来的部署工具预览，核对两份构建身份和差异：

   ```bash
   node <解压目录>/framework/harness/scripts/init-deploy.mjs --project-root <工程根> --manifest dist/framework-<version>.manifest.json --zip dist/framework-<version>.zip
   ```

2. 加 `--execute` 部署，再运行 [framework-init](../../skills/project/framework-init/SKILL.md)。重复执行两者都应报告没有改动。
3. 按项目需要安装及检查：

   ```bash
   cd framework/harness && npm install
   npx ts-node harness-runner.ts --phase catalog
   ```

## 排除规则 SSOT

[`scripts/release-excludes.json`](../../scripts/release-excludes.json)

## 消费者 init / setup smoke（编排化重构后）

在解压 zip 后的消费者工程：

1. **项目 init**

   ```bash
   cd framework/harness && npx ts-node scripts/init-orchestrate.ts --scope project --project-root <实例根>
   ```

   确认 stdout 为合法 `InitTaskPlan` JSON，`questions` 只含定不下来的事，`changes` 与随后的实际写入一致（S1 零写盘：重复执行前后 config mtime 不变，除非用户已批准 S3；宿主 `.gitignore` 任何阶段都不被读写）。

2. **个人 setup**（每位开发者一次）

   ```bash
   cd framework/harness && npx ts-node scripts/check-personal-setup.ts --json --ensure --project-root <实例根>
   # 多 adapter 或 DevEco：再按 personal-setup-gate 走 personal orchestrate
   ```

   确认生成 `framework.local.json`（个人级本地配置）且 **未** 修改 `materialized_adapters` 以外的项目文件。

3. **原请求入口**

   ```bash
   cd framework/harness && npm run goal -- --project-root <实例根> --feature smoke-request --requirement "验证已初始化工程的原请求入口" --dry-run
   ```

   用已物化的适配器预览原请求，核对返回的来源和入口。预览前后正式需求目录相同。单一物化适配器缺个人配置时，前一步的 `--ensure` 可自动准备 local。

4. **legacy config 迁移**（UPDATE）：`agent_adapter` / DevEco installPath 外迁到 local + `materialized_adapters` 写入项目 config（`migrate-config` 任务）。

## 交互层 smoke（v4.0+）

在 framework 仓根执行（**Phase A 源模板 + Phase B 消费者 tmpdir smoke**）：

```bash
cd framework/harness && npx ts-node scripts/smoke-interaction-renderer.ts
```

对已跑 **项目 init + personal setup** 的消费者工程，可只验实例产物：

```bash
npx ts-node framework/harness/scripts/smoke-interaction-renderer.ts --project-root <实例根>
```

断言（Phase B consumer smoke 覆盖）：

- `.claude/rules/interaction-renderer.md` 存在
- `.claude/rules/widget-options/` 与 `confirmation-ux.md` **不存在**
- UPDATE `deprecated_artifacts_cleaned` 清理旧产物（tmpdir 内模拟）
- generic + 自定义 `paths.agent_bundle_root`（如 `.codex`）时 renderer 落在 `.codex/rules/`，非默认 `.agents/rules/`

## 原生交互检查（可选）

在已获准的真实消费者工程中，按当前 adapter 运行与本次发布有关的初始化、个人配置、原始请求入口、必要的授权交互及请求继续或状态观察。按实际取得的原件分别记录这些能力。具体产品交付和 consumer golden 仍按对应受测候选与原始来源核验。

## 相关命令

| 命令 | 说明 |
|------|------|
| `npm run release:pack` | 产出 Framework 的 zip + manifest |
| `node scripts/pack-devkit.mjs [--out <目录>]` | 从已提交内容产出 DevKit 的 zip + manifest |
| `node scripts/verify-devkit.mjs --zip <DevKit> --manifest <清单> --framework <同批 Framework>` | 当一次下游，独立验证 DevKit |
| `npm run release:pack -- --dry-run` | 只统计 include/exclude |
| `npm run release:pack -- --out D:/releases` | 指定输出目录 |
| `npm run release:check-plans` | plan 版本发布门禁（`--release`） |
| `npm run release:changelog` | 生成 `MAINTAINER-CHANGELOG.md` |
| `npm run release:version -- status` | 当前版本窗口与 plan 统计 |
| `npm run release:version -- bump --patch` | 推进 patch（minor/major 同理） |
| `npm run release:verify` | 规则单测 + plan 版本 + 临时目录打包/解压/断言 |
