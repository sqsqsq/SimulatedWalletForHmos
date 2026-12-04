# S13 自动充值解耦同会话update实跑与三轴效果评议准备

修订 2 · 2026-12-02 · 强化交接档 · 所属批次：`05-批次-正式双案初段与解耦同会话update实跑`（含整版实跑取证收口）。对应规格 `R09`、`R10`、`T4`（锚点 `A5`、`A6`；标准 `E1`–`E6`、`G4@11`、`I8@10`）。

## 1. 必读输入

- S12 产出的 `auto-topup` 干净 `initial` 检查点与活会话（及 `car-key-sharing` 初段运行结果）
- [2.0.9 整版规格 `R09`、`T4`](../../../../spec/2.0.9/2026-12-02-源头闭环与成文机制收敛.md)、[TEST.md §6.2–§6.5](../../../../../test/TEST.md#64-story-init-三轴评分) 与 [1.9.9 审定金样](../../../../../test/golden/README.md)

## 2. 已定决定

1. **解耦执行 `auto-topup` 同会话 `/story update`**：
   - 只要 S12 中 `auto-topup` 初段已核干净（同时满足 `isolation.contaminated == false`、无宿主确认污染登记，且 `pending_host_check_count == 0` 或当前事件集已由宿主 `resolve-isolation --disposition clear_pending` 核清）并完成 `checkpoint` → `promote-checkpoint` 保全，不等待 `car-key-sharing` 是否跑完，直接在 `auto-topup` 原会话（同一 `--patch test/config/dsh-interactive.patch.yml` 配置）投放获准的 `update` 请求与改版评审输入（200→300 元改版及人工改稿）；
   - 核实完整行为链：取材与 `inputs` 补料确认 → `prepare --result documents` 建立 `before/` 快照与共同底稿 `B` → 业务规则变更先修订蓝图升 revision 再三方合并 `AR/story.md`（保住人工有效改动）→ 写齐含「不变项与理由」表的 `update-notes.md`（`AC15`）→ 按影响独立复核 → `story` 重新登记、系统送审同件读回与 `update --action close` 收口（另在隔离副本核 `restore` 本地撤回保护）。
2. **整理三轴评分原始事实与 1.9.9 金样并排对照材料**：
   - 在各 run 的 `evaluation/scorecard.md` 按 `story-init-score@1` 采集完整时间拆分、轮次、工具/子代理调用、图片与 SVG 审阅原件、知识四段链路证据，以及 S21/S24/S39 移交的真实业务观察点（`auto-topup` 按 `RR90006/prd.md` 第 12 行核签约用户的闸机余额不足发生率下降到万分之五以下与签约转化率不低于交通卡月活的 8% 之可结算定义、事件去重、跨日/取消归属、数据缺口判定及 200→300 元改版同步，真实运营指标达标另需运营数据；`car-key-sharing` 迟到回包与未知结果恢复、隐私白名单与逐结果埋点结算；两案真实草稿/独审/下游回件的图示与义务落点），并与 [1.9.9 金样](../../../../../test/golden/README.md) 及 2026-12-01/2.0.8 上一轮逐维并排（标明新转正、新退步、持续缺失或不可比），交维护设计者独立复评并向用户提交建议分（未经用户确认不宣称达到评分目标）。

## 3. 实现设计落点

同会话 `/story update` 真实运行取证与三轴效果评议数据包（`output/story/` 与 `output/evidence/2.0.9-cli/`）。

## 4. 文件动作

- `output/story/<suite-id>/cases/auto-topup/**`：保存 `update` 段完整原生事件、前后快照、读回回执与 `update` 检查点。
- `output/story/<suite-id>/cases/*/evaluation/scorecard.md` 与 `output/evidence/2.0.9-cli/summary/`：保存两案初段 + `auto-topup` `update` 的完整度量、59 项 `@43` 覆盖矩阵及金样对照表。

## 5. 保持与退出

- **保持**：全程不修改 `extensions/`、`demo/` 或 `test/` 被测代码；保留外部未验证项（内网真实服务、真机/云端联调、Maison 上游单阶段漂移死循环）的诚实未测标注。
- **退出**：无代码退出。

## 6. 完成条件

1. `auto-topup` `update` 段在已核干净（`isolation.contaminated == false` 且 `pending_host_check_count == 0` 或当前事件集已核清、无宿主确认污染登记）下完成蓝图先改、三方合并、独审复核、重新归档读回与 `closed` 收口；
2. 两案 `scorecard.md` 与 `@43` 59 项证据表齐备。

## 7. 验证入口

```powershell
python test/scripts/run_multi_case.py status --suite-dir output/story/<suite-id>
```

## 8. 预期结果

- 连续 8 版未实测的同会话 `/story update` 取得完整干净真实行为证据；产品预算 `G0 / X0`；**完成后停下，交维护设计者做整版独立效果终审并请用户确认三轴评分与正式 `2.0.9` 发布决定**。
