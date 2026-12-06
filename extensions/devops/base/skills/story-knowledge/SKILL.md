---
name: story-knowledge
description: 进入一个 Feature 阶段或蓝图设计动作之前，取当前动作的知识任务——激活知识原文、已成立的知识判断与义务、本次完成条件与缺口。
---

# story-knowledge — 动作前取知识任务

读者：进入 Feature 阶段或蓝图设计动作的主 agent。时机：阶段作业开始之前（manifest 的 phase_bindings 把本 Skill 登记在每个 Feature 阶段之前）；蓝图的来源发现与设计之前由设计作者调用；蓝图独立质询的首读顺序、八问与定向复核归 Framework `/component-design` 与 P1 §4，主执行者调用本工具取得并存好核源任务、候选摘要、有效人答绑定与原生质询范围。`<ext>` 取工程 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`）。

| 场景 | 命令 |
|---|---|
| Feature 阶段（spec / plan / coding / review / ut / testing） | `node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <工程根> --feature <当前 Feature id> --action <当前阶段> --audience author [--out <工程内相对路径>]` |
| 正式冻结 CU 执行范围（替代手拼内联脚本） | `node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <工程根> --feature <当前 Feature id> --freeze-scope` |
| 蓝图来源发现与设计 | `node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <工程根> --blueprint <蓝图 id> --action discovery --audience author`（写设计时 `--action design`） |
| 蓝图独立质询（主执行者取并存好候选/任务/回复绑定） | `node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <工程根> --blueprint <蓝图 id> --action questioning --audience reviewer` |

Feature id 与阶段取当前阶段上下文里 Framework 给出的原生值，蓝图 id 取本次设计请求里的值。

输出分六块（质询任务另有第 7 块派审与留存）。完整读完再动手：CU 分支在第 1 块先看阶段、请求产物、全部验收条件和边界与承担对象，第 3 块看承接义务与约束原句，关联 Story 与知识原文只给有效版本与精确小节定位——先看本 CU 决定、已选义务及影响当前决策的约束原文与有效出处（必须打开读），其余激活库存在遇争议或追溯时按需查。蓝图 `discovery` 做来源与初判，`design` 承接同一有效版本的已有判断、仅展开新增、变化、争议与当前所需原文，首次 `questioning` 保留完整索引与适用原文；平铺 Feature 首次无判断时保初判。第 5 块是本次完成条件，第 6 块的缺口交给其中写明的责任方；发现设计漏判了某份知识，交设计负责方补判，不在本动作改共同结论。`.usage-input.json` 只填宿主与模型，不作已读或冻结证明。

退出 1 时 stderr 写明对象、缺口与责任，按它交给责任方或向人说明；退出 2 是参数或依赖问题，修正调用后重取。判断与落点写在本动作自己的产物里。作者取 Feature 阶段的正式任务（不是预览）同时记下这一阶段的开始（使用记录 begin），所以在读知识与动手之前取；审查者取任务、取预览都不记。

## 范围未冻结时

**先读知识，写入前再绑定**：已有蓝图与施工单位身份时，即使执行范围尚未冻结，直接调用 `knowledge-task.mjs` 也会先送达本 CU 的项目事实、适用规约、设计模式与关联原文（标题带「预览，执行范围未冻结」，不记阶段开始）；**准备把义务落到真实接口、验收编号或契约实体前**，仍须完成本阶段投影准备与范围绑定——仅 `spec`/`plan` 缺本阶段投影时跑 `prepare-blueprint-design` 核对并投影，范围未冻结时执行 `--freeze-scope` 锁定 `execution-scope.json`（当前固定版 Maison 3.1.0 interactive 尚未在写入前自动产出冻结绑定），随后调用 `node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <工程根> --feature <Feature id> --action <阶段> --audience author --out <工程内相对路径>` 取得绑定原生选中输入的正式任务包，打开输出文件读毕再动笔；范围已冻结及 `coding`/`review`/`ut`/`testing` 沿同一完整命令直接取正式任务。

标题带「预览，执行范围未冻结」的任务可先读知识与设计约束，但不作为正式写入契约/接口的绑定依据；已获准开始本阶段时在写入前依次执行：

1. 尚无范围候选：按 Framework 的 `framework/skills/reference/goal-mode-operations.md` 跑 `goal-mode-entry --prepare-scope`。
2. 施工单位缺本阶段投影（spec 的 `acceptance.yaml`、plan 的 `contracts.yaml`/`use-cases.yaml`）：在 `framework/harness` 下跑 `npx ts-node scripts/prepare-blueprint-design.ts --feature <Feature id> --phase <spec|plan> --project-root <工程根>`。
3. 冻结范围：`node <ext>/devops/base/hooks/shared/knowledge-task.mjs --project-root <工程根> --feature <Feature id> --freeze-scope`（返回 `frozen`/`reused` 后重取正式任务；返回他态按 `checks` 交回责任方，不为冻结提前跑完整阶段 harness）。

任务正文较大时加 `--out <工程内相对路径>` 直接以 UTF-8 落盘，拒绝工程外绝对路径或 `..` 逃逸。

## spec 的需求正文

无 run 的 spec 按范围候选记下的需求来源文件恢复原文并核对。候选是用 inline 需求生成的、没有来源文件时，任务退出 1 并说明缺口：带上与生成候选时同一份的原文重取，`--requirement-file <文件>` 或 `--requirement <原文>`。来源在冻结后变了会报 stale，交回范围负责方，不换一份需求顶上。
