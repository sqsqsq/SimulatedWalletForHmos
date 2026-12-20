---
name: story-adaptation
description: /story adapt——在已安装 `<ext>/devops/base/` 的业务工程内就地完成业务知识清单、本机临时独审报告、对接层核验与适配游标记录。所有权由目录表达：机制包在 `<ext>/devops/base/`，对接实现在 `<ext>/devops/adapters/scripts/{story.js,token.js}` 与可选 `<ext>/devops/adapters/skills/feedback/SKILL.md`，业务知识、启停清单与持久游标（`adapted_for`、`reviewed_knowledge_digest`）统一在 `<ext>/devops/knowledge/manifest.yaml`，一次性独审报告放在插件忽略目录 `<ext>/devops/.adapt/knowledge-review.md`。
---

# story adapt — 业务工程内就地安装与升级

先在当前业务工程只读运行 `adapt-scan.mjs --status` 核实际工程根、绑定可用性与已登记知识，不把只读查询与 `--apply` 混在一路。用项目实际文件决定哪些知识成立并登记；已有知识保留有依据的差异。只有目标知识能被实际入口取得、独审通过且对接已核，再完成本次适配。

路径相对目标工程 `framework.config.json > paths.extension_dir`（缺省 `doc/extensions`）。

## 所有权由目录表达

| 位置 | 归谁 | 说明 |
|---|---|---|
| `<ext>/devops/base/` | 通用机制包 | `/extension install` 整目录更新；含通用机制脚本、规则与引用，不含业务成品样例 |
| `<ext>/devops/adapters/scripts/story.js`、`token.js` | 业务侧 / 内网发行 | 固定需求系统脚本入口（同组模块随迁），adapt 不覆盖；替身与演示样例不进通用机制包 |
| `<ext>/devops/adapters/skills/feedback/SKILL.md` | 业务侧 / 环境拥有者 | 可选使用问题反馈 Skill，adapt 不覆盖；缺件不阻塞适配与其他命令 |
| `<ext>/devops/knowledge/` 与 `manifest.yaml` | 业务目标仓 | 私有业务知识、启停/顺序清单与持久适配游标（`adapted_for`、`reviewed_knowledge_digest`）；首装与升级按 `reference/knowledge-adaptation.md` 与 `reference/knowledge-topics.md` 从目标仓真实文件取证起草或修订 |
| `<ext>/devops/.adapt/` | 插件本机临时工作目录 | 仅在显式执行 `/story adapt`（含安装后选「现在适配」）需要写临时件时按需创建，并确保 `<ext>/devops/.adapt/knowledge-review.md` 被 Git 有效忽略且未被跟踪（缺生效规则时补写 `<ext>/devops/.adapt/.gitignore`）；普通 `/story`、只读 `--status`、干净克隆与「稍后」均不创建 |
| `<ext>/manifest.yaml` | Framework 宿主根清单 | 由 Framework（`/framework-init` 与 `/extension install`）维护插件注册与启停，不手工改写 |
| 宿主入口（Skill 跳板、`AGENTS.md`/`CLAUDE.md`） | Framework | 由 Framework 按插件声明物化（仅暴露顶层 `/story`，由 `/story adapt`、`/story stats` 路由），保护其他所有者的有效入口 |

## 安装、启用后接续与主动维护

执行 `/extension install` 或升级机制包前，先核对目标工程 `git status --porcelain -uall`，确认无未提交修改会被覆盖；旧仓首迁前保全已有 `knowledge/`。

升级前对照旧插件清单与宿主的绑定选择。安装保留旧选择，新增项可能尚未启用。用已装的 `scripts/entries.mjs --project-root <工程根> --action check` 核对。只对获准启用的新增项逐项执行原生 `extension.ts enable --ability devops --binding <id>`。原生启用会重新物化，随后复查 `active_bindings` 和目标宿主的桥。保留原来停用的项。没有升级前记录或授权时，交回未启用的能力和影响。

同会话安装/启用返回后仅在用户选择「现在适配」或显式输入 `/story adapt` 时，才通过 `prepare-skill --plugin devops --skill story` 取得已装 `/story` 入口、按 `/story adapt` 子路由实时运行 `--status` 核当前真源（选择「稍后」、停用、干净克隆或普通 `/story` 均零业务与零临时目录写入）：
- 已适配当前版本（`adapted_for` 等于插件版本且持久 `reviewed_knowledge_digest` 匹配当前知识摘要）、无待登记旧知识/新增演进主题且对接有效时，即使干净克隆缺失本机 `.adapt/knowledge-review.md` 也直接以现状收口；
- 需建档、迁出或差异修订时，在本会话直接沿下方三步执行 `--apply`、知识/独审与 `--check` / `--mark-adapted`；待业务事实、桥覆盖授权或独审时保留现场并报告「插件已启用、适配待续」，无需再发命令重装；
- 独立输入 `/story adapt` 保留用于主动维护与中断恢复。

## 你要做的三件事

### 1 业务适配与清单对齐

在业务工程（仓根或仓内子工程）内直接运行：

```
node <ext>/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs --apply
```

脚本向上找 `framework.config.json` 定位当前业务工程：首次无清单时按内容筛选并独占发布合法旧知识至 `<ext>/devops/knowledge/` 与 `manifest.yaml`（目标优先、忽略无关 Markdown）；已有清单时先按严格布尔契约校验并保持原字节绝不覆盖，无缺项则零写入，确有待补项则仅独占发布目标正文并列出待追加的 `{path, enabled}` 行交知识维护者在编辑器中保留最新顺序与启停后重跑同一 `--apply`；仅按需维护 `<ext>/devops/.adapt/.gitignore` 忽略本机临时工作件，不改写目标根 `.gitignore`；同时核 `doc/usage.json` 合法性，若被项目忽略规则挡住则报冲突来源与影响，不擅自追加反向规则。

### 2 知识适配与独立审查（按情景分流）

写或改知识前按 --apply 返回的状态进入适配方法的对应分支。先读[四类成品](reference/knowledge-adaptation.md#四类成品的内容标准与拒收对照)取得文件头、正文和登记写法，按需查 reference/knowledge-topics.md。

- **首次（正式知识为空）**：走 `knowledge-adaptation.md`「首次安装作者」——从工程配置、入口和一个真实常规业务操作起手，取证、用主题页查漏、一次范围确认后按四格起草起步知识并登记进 `<ext>/devops/knowledge/manifest.yaml`；
- **已有正式知识、缺 `adapted_for`**：走 `knowledge-adaptation.md`「无游标已有知识」——从基线逐主题核已有知识与目标仓真源，保留有效原文、编号与人工决定，只补漏、纠错、消重复，不自行推测游标；
- **已适配、收到版本变更**：走 `knowledge-adaptation.md`「已有知识的升级作者」——按晚于 `adapted_for` 的演进条目与当前加载错误定向修订，无适用变化且可读时允许零新增；若仅游标落后、无新增演进主题且本机 `<ext>/devops/.adapt/knowledge-review.md` 与当前知识摘要一致且有效，直接复用该本机独审报告、无需重审，经 `--check` 与 `--mark-adapted` 更新游标。

知识改完并自查后（若仅版本落后且已具备同摘要有效本机独审报告则直接复用，无需重审），按 `reference/knowledge-review.md` 交独立读者审查，结论原样写进本机忽略目录 `<ext>/devops/.adapt/knowledge-review.md`（一次性适配产物，不入 Git）。对接层核 `<ext>/devops/adapters/scripts/story.js` 与 `token.js` 在真实环境可用；未就位或未验证的在交回里明示，不以测试替身冒充通过。

### 3 校验与记版本

```
node <ext>/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs --check
node <ext>/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs --mark-adapted
```

- `--check` 只读核 `base/` 布局、`<ext>/devops/knowledge/manifest.yaml`、忽略规则与 `doc/usage.json`、知识加载可读性与对接状态；
- `--mark-adapted` 每次均核当次本机普通文件 `<ext>/devops/.adapt/knowledge-review.md`、目标知识读回、宿主入口、待登记与对接就位（持久摘要不替代当次本机报告），全部通过后在写锁与原像保护下原子更新 `<ext>/devops/knowledge/manifest.yaml` 的 `adapted_for` 与 `reviewed_knowledge_digest`（保留顺序、启停与注释；若编辑器正在修改则保守停止，先保存关闭编辑器再重跑）；
- 另起会话查看当前状态跑 `node <ext>/devops/base/skills/story-adaptation/scripts/adapt-scan.mjs --status`（只读）。

## 不做的事

- 脚本不覆盖目标已有 `<ext>/devops/knowledge/` 与 `<ext>/devops/adapters/`、不改动 `framework/`；
- 不自动 stash / commit 用户工作区；
- 不迁移旧版在途需求现场（旧版按旧版收口，新需求走 `/story init`）。
