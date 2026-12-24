---
name: story-adaptation
description: /story adapt——在已安装 `<ext>/devops/base/` 的业务工程内就地完成业务知识清单、本机临时独审报告、对接层核验与适配游标记录。所有权由目录表达：机制包在 `<ext>/devops/base/`，对接实现在 `<ext>/devops/adapters/scripts/{story.js,token.js}` 与可选 `<ext>/devops/adapters/skills/feedback/SKILL.md`，业务知识、启停清单与持久游标（`adapted_for`、`reviewed_knowledge_digest`）统一在 `<ext>/devops/knowledge/manifest.yaml`，一次性独审报告放在插件忽略目录 `<ext>/devops/.adapt/knowledge-review.md`。
---

# story adapt — 业务工程内就地安装与升级

对照当前工程和安装的实际要求，先列哪些决定会受影响。查清单启用选择、当前知识的依据与例外、实际能用的对接。已满足且没有新义务就保留原文。未完成的项指出缺什么、影响哪一步。只在本次获准后才改动目标仓。先在当前业务工程只读运行 `adapt-scan.mjs --status` 核实际工程根、绑定可用性与已登记知识，不把只读查询与 `--apply` 混在一路。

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

先查项目实际采用了哪些能力。要求企业成文时，核对 `story-policy`、同包写作和 `story-review`，需要图形工具时再查 `story-local-tool`，需要正式机械终稿校验时按授权核对 `story-validation`（默认关闭）。按已获授权补齐缺项并重新读取实际选择。未采用规则，不能把没有调用说成已判免写。只用本地稿无需打开归档。

执行 `/extension install` 或升级机制包前，先核对目标工程 `git status --porcelain -uall`，确认无未提交修改会被覆盖；旧仓首迁前保全已有 `knowledge/`。升级前对照旧插件清单与宿主的绑定选择：安装保留旧选择，新增项默认尚未启用。用已装的 `scripts/entries.mjs --project-root <工程根> --action check`（必要时加 `--purpose fetch|local_story|archive|restore|policy|validation|tools|usage`）核对，只对获准启用的缺项逐项执行原生 `extension.ts enable --ability devops --binding <id>` 并复查 `active_bindings`、去重后的宿主桥路径与各 adapter 选择。保留原来停用的项，没有授权时不擅开。

对接层按实际用途仅做普通文件在场检查（`general` 仅核基本安装与项目知识，不要求本地工程具备外部服务；`local_story`、`usage` 等无渠道操作标不适用；`fetch` 核 `story.js` 与 `token.js`，`archive` 核 `token.js` 与 `archive.js`，`restore` 核 `token.js` 与 `restore.js`）。脚本非空（即使仅含注释或帮助文本）最多证明文件存在，不解析源码预测行为、不主动执行未知脚本，也不以 `adapted_for` 将新脚本标为已验；所查渠道的实际有效性仅由真实使用入口（`init`、`publish --archive`、`publish --restore`）的当次参数、回执与读回判定。缺归档不阻塞本地稿、纯取件或另有依据的恢复。首次建档有历史材料时优先沿用旧知识清单登记，无可靠启用依据的候选一律保留原件并列明待确认，不自动标 `enabled: true` 或提前删除旧源。

同会话安装/启用返回后仅在用户选择「现在适配」或显式输入 `/story adapt` 时，才通过 `prepare-skill --plugin devops --skill story` 取得已装 `/story` 入口、按 `/story adapt` 子路由实时运行 `--status` 核当前真源（选择「稍后」、停用、干净克隆或普通 `/story` 均零业务与零临时目录写入）：
- 已适配当前版本（`adapted_for` 等于插件版本且持久 `reviewed_knowledge_digest` 匹配当前知识摘要）、无待登记旧知识或当前结构差异且对接有效时，即使干净克隆缺失本机 `.adapt/knowledge-review.md` 也直接以现状收口；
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
- **已适配、收到版本变更**：走 `knowledge-adaptation.md`「已有知识的升级作者」——按 `--status` 返回的当前知识加载问题、待迁差异与业务影响定向修订，无适用变化且可读时允许零新增；若仅游标落后、当前知识与结构均符合协议且本机 `<ext>/devops/.adapt/knowledge-review.md` 与当前知识摘要一致且有效，直接复用该本机独审报告、无需重审，经 `--check` 与 `--mark-adapted` 更新游标。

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
- 不改动既有需求目录（`doc/features/`）；普通需求开发走原生受理入口，仅取材料走 `/story init`。
