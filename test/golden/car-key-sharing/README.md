# 数字车钥匙分享 · 2.0.9 金样

这份维护参照覆盖 [车钥匙 Case](../../cases/car-key-sharing/case.yaml) 到 Spec 和 Plan 的范围。它以 RC1 运行 `20261204-045431-25364-409038c9` 的真实材料、人工答复和施工单位为底本，由维护设计者补足车钥匙业务表达、验收和施工接点。

| 读者 | 直接入口 |
|---|---|
| 需求评审 | [十章 Story](AR/story.md)，直接显示交接、范围、操作、状态、恢复及上线图 |
| 蓝图核对 | [规范蓝图](blueprint/component-blueprint.yaml) · [原生评审投影](blueprint/component-blueprint.review.md) · [接口约定](blueprint/contracts/se-interfaces.yaml) |
| 施工 | [施工单位](cu-key-sharing/change-unit.yaml) · [Spec](cu-key-sharing/spec/spec.md) · [Plan](cu-key-sharing/plan/plan.md) · [验收](cu-key-sharing/acceptance.yaml) · [契约](cu-key-sharing/contracts.yaml) |
| 原始决定 | [第一轮正式人答](AR/story-src/answers/人工答复-v1.md) · [第二轮正式人答](AR/story-src/answers/人工答复-v2.md) · [原系统设计](../../cases/car-key-sharing/workspace/SR/design.md) |

## 采用依据与效果边界

- 创建阶段协调车厂云预签发，成功建立待接受关系。对方主动添加后，设备下发成功才出现生效钥匙。端侧模拟验证与真实跨设备、通知、凭据和车辆动作分别取证。
- 车云确认撤销时车辆侧立即拒绝，48 小时用于设备卡片收回。管理页状态以车云回读为准。长期离线强制收卡待车厂。转分享待安全评审。
- 钱包当前工程没有受保护的持久化封装，也没有已证的生产作用域。真实草稿只在进程内续办，合成夹具按正式人答在测试隔离验证跨重启同键。生产跨进程由安全、账号平台与车云共同解锁。依据见 [已有工程能力](../../../demo/doc/extensions/devops/knowledge/facts/engineering-capabilities.md) 和 [SEC-01](../../../demo/doc/extensions/devops/knowledge/constraints/security-privacy.md)。
- 施工单位保留 35 条 AC、4 条 BD。Spec 逐条给操作和结果，Plan 逐条指实现承担者。仓储、交互、资源和数据契约挂载规约义务，设置页承接 page-interaction 五个角色。
- 当前 Case 的四张合成界面设计图由 `test/cases/car-key-sharing/visual-sources/` 的 HTML 原型导出，PNG 与两份补料 Word 中的 `word/media/` 逐字节一致。金样引用同源的 [设置](ux-reference/share-setup.png)、[管理](ux-reference/share-manage.png)、[接受](ux-reference/accept-page.png) 和 [详情](ux-reference/key-card-detail.png) 设计参考，正文在 §5.1–5.3 展示这些页面原型，业务图在相应位置说明状态与跨方责任。图中的样例数据和按钮用于理解设计材料，实际状态及操作按业务规则验收。

## 隔离复核

从跟踪文件独立重建时，先复制同源 `demo/` 到隔离工程并恢复其 Framework 运行依赖。建 `doc/features/ISSUE-206`，从 Case 的 `workspace/SR/design.md` 复制原系统设计，从 `supplements/` 复制两份 Word 到 `inbox/`，在 `inbox/.classify.json` 把「数字车钥匙分享」标为 RR，把「车钥匙接受侧界面说明」标为 UX。先放入本目录的正式人答，再用已装 Extension 的 `import_sources.py --feature ISSUE-206` 导入。用本目录 [scope-items.json](blueprint/scope-items.json) 跑同一命令的 `--scope` 输入，恢复材料索引、导入版本与需求条目。

然后覆盖本目录的 `blueprint/`、`cu-key-sharing/`、`AR/story.md`、`AR/story-src/figures/` 和 `AR/figures/`。把 Story 的 Case 原件链接对应到 `inbox/数字车钥匙分享.docx`、`SR/design.md`、`inbox/车钥匙接受侧界面说明.docx`。阅读稿按导入登记对应 `.backups/local/{RR/prd-聚合-v1.md,SR/design-直接-v1.md,UX/README-聚合-v1.md}`。在隔离副本把正文 `../ux-reference/` 的四个图链接映射到该次 `materials.json` 登记的同字节图，已有未采用标记用 `import_sources.py --caption-image <工程相对路径> --used` 更新。核设置、管理、接受和详情各在相应页面段可见。通过 `canonicalStoryBytes` 或在隔离工程中执行 `story-build view --mode mermaid` 还原正式图形态。金样保留同 ID 的 SVG 阅读形态，缺独立图审回执的图仍需按产品流程另行验收。

复核 RC1 的历史材料登记、写作卡、已读原件或阶段行为时，可用该运行的 `artifact` 做独立比对。本次 Story 登记前检查复用了该捕获的材料索引和写作卡基线。历史冻结、verifier 闭环和评分回执须查各自原始运行。

- Maison `check:component-blueprint --write-review` 与 `check:change-unit` 通过。当前导读和旅程、分工两张图随原生投影显示。
- 产品 `story-build project` 从蓝图重投两项附录机器区。按原生材料路径核对 `story-build check --registering` 通过，确认十章、当前投影、正式图源和材料承接。SVG 过产品结构检查，并渲染比对跨方方向、未知态和卡片收回边界。
- 调用真实 Spec、Plan 扩展 `post_check` 均通过；删除 Spec 治理章和 Plan「列表回读」点位分别可复现拒绝。本目录保留整理后的来源与产物。实际阶段请求、冻结记录、独立 verifier 原件、阶段闭环和目标设备运行由真实验收提供。
