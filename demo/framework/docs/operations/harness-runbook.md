# Harness 操作手册

用项目检查维护目录、术语、Code Graph 和文档。用具名 request 执行审查、业务 UT 与真机。完整请求的作者、工具和独立结果由 [Goal Mode](goal-mode-runbook.md) 推进。

## 项目检查

在宿主 `framework/harness` 执行。项目路径相对宿主根，可以显式传 `--project-root`。

```powershell
npm run check:global
npx ts-node harness-runner.ts --phase catalog --module Ledger
npx ts-node harness-runner.ts --phase glossary --term Ledger
npx ts-node harness-runner.ts --phase module-graph --module Ledger
npx ts-node harness-runner.ts --phase docs
```

`--phase init --adapter <adapter>` 检查接入条件。扩展通过 `--phase extensions` 校验。`--list` 显示当前工作流的项目检查。带 `--summary` 可读当前结论和报告位置。项目报告默认落 `_global` 的检查报告目录，项目配置仍决定实际路径。

## 编译与专项

```powershell
npm run compile -- --project-root <宿主根> --json
npx ts-node harness-runner.ts --project-root <宿主根> --phase review --prepare-request --target src/ledger.ts
npx ts-node harness-runner.ts --project-root <宿主根> --phase ut --request-file <请求文件> --report-dir <报告目录>
npx ts-node harness-runner.ts --project-root <宿主根> --phase testing --request-file <请求文件> --report-dir <报告目录>
```

可追加 `--architecture-only` 只执行架构检查（项目声明了 `architecture` 才有规则可核，没有声明时如实显示未启用）。准备专项时先检查明确的目标、测试载体与实际写域。沿返回的同一 request 执行，查原生工具产出的报告和日志。实机结果应对应当前包、用例、工具步骤、断言及可取得的快照。具名操作交回工具事实，版式由发起方核实。[专项请求与示例](request-harness.md)

## 报告与恢复

完整交付的工具结果按受测需求或 CU 保存在 `compile/reports`、`ut/reports`、`testing/reports`、`review/reports`。需求首页显示实际动作、结果、剩余缺口和续点，运行详情保存在 `goal-runs/<run-id>`。通用 profile 使用相同请求与报告，编译、UT 或设备能力取自实际 profile。

收到失败时读本次原件。真实编译或断言错误交负责文件或测试的作者。设备、工具链与权限条件缺失时记录未执行的操作及可用续点。仅核验现有对象的 Goal 请求交独立结果，具名工具执行完成只证明该次检查的事实。前台按原请求 `--next` 领取，原请求、期限和已验对象随签发和恢复保留。
