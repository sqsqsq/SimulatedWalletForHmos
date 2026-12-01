# S38 仓内 demo 安装、知识独审与提交

**当前落盘合同。** [S40](../01-批次-联合发行与知识接入/S40-临时独审与业务知识适配游标.md)按 22:15 用户裁定接替本卡原报告和游标位置；以前的已验对象仅供历史还原。


**交付对象是当前工作分支的一次实际安装提交。** 起点 `860cf4e2` 上 `HEAD:demo/doc/extensions` 与上一轮是同一棵旧树，宿主清单为 1.1、版本为 2.0.7；保留该 Git 对象作恢复基线。Framework 资产、测试 pin 与 DevOps 发行源已接入 Maison 70249c20。沿用已测的四步、内外网包归属及旧桥逐项确认，立即领取本卡。独立 checkout 可以用于施工，最后须把验过的提交合回当前工作分支。[上次复评及副本边界](../评审意见/2026-11-30-184600-S36及S37与仓内demo交回复评.md) · [S02 安装职责](S02-DevOps原生安装与运行入口迁移.md) · [S03 迁移职责](S03-知识清单迁移与实际投递.md)

| 顺序与负责人 | 执行动作 | 留给下一位的原件 |
|---|---|---|
| 1 执行者固定旧现场 | 在仓根记录 HEAD、分支、工作区及暂存区状态；按授权范围保护在途修改。固定 demo 的旧根清单、13 件知识的相对路径与文件 SHA-256、旧报告及其 Git blob、适配游标、usage、各宿主桥、根文件人工区与对接身份。旧报告在清理前保存在扩展根外的证据目录。首升清理工作树时可将旧 .adapt 原件暂存到根外，先保留原提交和索引，不提前提交删除。若在审查前中断，可由同一备份和旧提交恢复；新正本验过后才合并提交旧路径删除。核 demo 配置和实际 pin，包源取同一候选的 `extensions/devops/`，按 S02 组装到稳定来源 `.extension-install/devops`；demo 对接取本仓经核的环境夹具，逐项与旧 demo 对齐。外网通用包本体只含 manifest 与 base。保留未归属冲突原件。 | 基线提交、13 件前像清单、报告与受保护资产原像、当前同源部署输入。 |
| 2 执行者安装到将被提交的 demo | 用已经验证的路线 B：在 demo 按已定首升范围清旧并保留知识；建立下列 host；在 demo 根按原项目配置及现用 adapters 执行 framework-init UPDATE；由稳定的项目相对源原生 install DevOps 2.0.8。对全部受支持宿主核 install/inspect 的冲突及文件归属；只按回执列出并授权的旧桥执行 materialize --overwrite，保其他受管件与手写区。再跑 verify，分别 prepare 四个 Skill 并实际读对应入口。保全正确的 host、插件清单、绑定、桥路径和读回。 | `demo/doc/extensions/manifest.yaml` 为 enabled 的 2.0 host，`demo/doc/extensions/devops/manifest.yaml` 为同源 2.0.8 plugin；四个 Skill 从已装 devops/base 取得。核 AGENTS.md 和 CLAUDE.md 的旧知识表/六阶段旧提示退出及人工区保全。 |
| 3 执行者迁移、独立读者审查 | 在上述安装树选“现在适配”；若 S39 尚未接入，沿已验证的显式 /story adapt 进入同一已装 Skill，并在交回标出调用方式。对照迁移前后 13 件的路径、字节、启停及次序；无关文件、目标业务改动优先保护。取 --status 的当前 digest 和有序 files，按下方独审合同发给独立只读者。收到 blocking/FAIL 时改有问题的业务知识、重取 digest 并重审受影响项。 | 实际独立读者返回的原文、读者身份、源证据、审查版本和最终 13 项范围。迁移必须原字节可追；审查引起的正文修改与原始搬迁分列。 |
| 4 执行者验收、退旧、提交 | 将有效独审原样落到 `demo/doc/extensions/devops/knowledge-review.md`；从已装脚本依次 --check、--mark-adapted、--status，核当前知识摘要、报告 valid、无待登记、对接就位、`devops/adaptation.yaml` 中 adapted_for 为 2.0.8。此后才撤 `demo/doc/extensions/.adapt/knowledge-review.md` 旧索引及已安全迁出的旧源；遇后到修改或无关文件分别保留。核新旧临时目录忽略，新正式报告可跟踪。按路径提交并合回目标分支；从该提交干净检出重跑 status/verify/四 Skill，查归档包含新报告且不含旧 .adapt。 | **工作分支提交 SHA 和 demo 子树 OID**，清单、独审、游标、四桥和 Git 归档读回；汇总随同一候选交回。若克隆复验暴露问题，修正后重新固定提交。 |

业务仓第一次升级所建的 `demo/doc/extensions/manifest.yaml`：

```yaml
schema_version: "2.0"
kind: host
plugins: {}
```

### 知识独审的输入和判据

独审由执行者在迁移完成后即刻安排。使用不共享知识作者上下文的只读 Sol 或既有独立审查会话，提供目标工程、正常业务需求、同一份激活清单、知识原文和 --status 实际摘要。读者从工程先作业务判断，再核 13 份知识的粒度、用途、重复、编码边界和实质遗漏，每一项给可指认的依据。按 [知识独审合同](../../../../../extensions/devops/base/skills/story-adaptation/reference/knowledge-review.md) 收取单一 knowledge_review 块，核 digest、实际 devops/knowledge/... 文件集合和审查者身份；有 FAIL、blocking 或 unreviewed 时不签。传输时保留原文与原始回件；历史报告或构造报告不能改摘要充作新审。这个独审属于已授权的 demo 安装交付，可先于 S39 和正式双案执行。

**提交核对。** 在仓根比较基线与提交的 `git diff --name-status <基线>..<提交> -- demo`，从 `git show <提交>:demo/doc/extensions/devops/knowledge-review.md` 和私有游标取实际字节，对照同件独审/状态回执；用 `git ls-tree -r <提交> -- demo/doc/extensions` 核两层清单、13 件知识、新报告及旧临时文件退出。安装时的模拟对接须仍能实际取用。测试域若仍将当前 demo 固定成旧目录，当前消费断言改核新位置，旧布局回归改取已保留的旧 Git 对象。将 S12 适用的定向回归、合流后的装配与 handback 结果如实列出；其余脏文件不得夹带。S38 单独交回，不等正式 Case 或发布；S36 的已关用例无需重新定向执行。本卡写面属 demo、测试和证据，预计产品 G0/X0。
