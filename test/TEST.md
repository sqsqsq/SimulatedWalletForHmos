# Story 并行 CLI 测试指南

本指南供维护者选例、观察隔离任务、保全原件和评价结果。谁有权操作看[维护契约](../AGENTS.md)，本次可以运行什么看[版本规划](../doc/spec/版本规划.md#当前维护)指向的授权。现有命令和模板描述已固定的 2.x 环境。判断 3.0 的验证范围先按[实际初态](#initial-scope)和[联合取证](#joint-evidence)辨明环境，不能从旧入口可以运行推断目标已接通。

**独立观察者只接收当前 suite 的观察任务和首屏。** 宿主用只读的 `python test/scripts/run_multi_case.py observer-brief --suite-id <ID>` 取得对应内容（上限 150 行）。不要把本指南、立场原文或答案装进任务。见[观察者约定](OBSERVER-BRIEF.md)。

## 按当前任务读取

| 任务 | 最短路径 |
|---|---|
| 启动、恢复或驱动真实 Story CLI | 边界与身份（§0.1–§0.3）→ 选例与起跑（§1.1、§2）→ 观察与回复（§3.1–§3.2、§3.5）→ 收工与回流（§4.1–§4.5）；结束后按 §6 评价（细节缺省再查 §1.2/§2.1/§3.3） |
| 维护脚本或做离线验证 | §5 及本次涉及的运行分支 |
| 评估已有测试、比较历史或对照金样 | §4.3 证据、§6 |
| 制定方案、开工核对、实现或版本评审 | 读 §6.5 和唯一的[项目评价标准](../doc/DevOps评价标准.md)。按适用条目取得原件，核实现与实际运行 |
| 定位 verifier 链路故障 | §5.1；真实 smoke 另按 §5.2 与 §0 的授权边界 |
| 排查真实稿件与审查结论不符 | §6.2 还原证据，§6.3 核审查效果 |
| 回查旧安装的人工试用 | §1.3。当前候选按 §1.2 走隔离装配 |
| 决定测试现场、运行记录、维护证据放哪 | §0.4 |
| 编写或修改 Case | [cases/README.md](cases/README.md) |

命令参数与配置以当前入口及配置文件为准。

## 0. 边界与授权

### 0.1 谁在测什么

- 宿主是外层协调模型，负责测试生命周期、观测和回复；被测模型是隔离 Case 中由 CLI 启动的模型。
- 正式 Case 是组合业务场景；叙述变形只做离线检查。
- 每个 Case 正常上下文只注入自身隔离 workspace、初始任务和已发送交互，不投递 `test/`、`doc/` 维护材料、其他 Case 和历史 suite；但非沙箱运行不宣称操作系统级物理强隔离，实际访问边界以目录/Git 边界校验及实时与终态事件扫描（含 shell、文件读列与 DSH `read_image`，覆盖父会话与独立子会话）为准。

  一旦证实读出或列出本案授权边界之外的内容，对应段即记为受污染并退出正式评价（§6.2），其他 Case 按各自证据独立判定。
- 被测模型自己跑 gate、改产物、管阶段状态；宿主只观测和回话，也不在 demo 里跑 harness。
- Case 的 `end_at` 仅决定外层观察与停止的位置。答复依据是本次原问和独立于停点的真实业务立场。预备问答与金样的额外前提留在维护域。只换停点时，共同运行区间的业务答复、选择含义和权限保持一致。
- 外网可核基础包、陌生工程知识的生成与使用、升级及隔离渠道行为。企业制度、真实接入、内网项目效果及跨工程条件写须有相应授权环境的实证。不得外传内网资料、源码、日志或凭据。

### 0.2 非沙箱授权

CLI 测试一律以非沙箱启动（用户长期授权，每轮不必重新征求）：`start` 传 `--authorize-non-sandbox`，`plan`、`poll`、`reply`、`conclude`、
`finalize` 同样在非沙箱环境跑。驱动器要拉起并探测子进程、读写隔离 workspace、把需求产物回流到维护仓 `doc/features/`、把源码回灌进 demo。
这条只管宿主，不写进 Case prompt。宿主自身的权限层拦下某条命令时请用户放行，不改写命令绕开；绕过去的那一跑不算数。

真实 CLI 只在用户启动或明确授权时运行；重复运行与换场景按本轮方案与用户授权安排。
<a id="flash-evidence"></a>
### 消费能力的验证基准

**无论谁发起，凡是以模型实际做得怎样来验证 DevOps，都只认 DSH 上的 DeepSeek V4.1 Flash。** 包括设计者局部试写、实现者自测、审读者试判、独立复评、子调用与正式 Case。按本次固定的 [CLI 配置](config/test.yaml)核供应方、完整模型标识、实际 profile 和候选版本。当前选中百炼 1017，不能拿其他快照替代或合并比较。每个实际受测角色分别核，不从父会话推断后台作者、读者或工具调用者。

| 工作 | 允许的证据与结论 |
|---|---|
| 维护者调查、设计推演、程序测试、固定回件与看已有实物 | 可用各获准助手。只签结构、接线、内容判断或缺口。由强模型写出范文、读者自行脑补缺引用、脚本回 ready 都不能证明消费行为 |
| 单独获准的局部模型验证 | 复用已有 DSH 入口与冻结安装，给实际角色正常会见到的输入、权限和工具。记录入口差异。只认本次观察到的选择与实物。单独摘录、手补材料、手工给步骤不能证明正式装配送达或独立完成 |
| 正式 Case | 仅按本轮授权从正式入口实跑。按受测角色取得当次签发、首次选择、产物、独立回件、实际签收与成本。按 §6 判断完整效果，用户确认评分 |

在已有方案、交回或评审的相应证据位置写明授权范围、候选和安装、角色、宿主、实际模型及会话或调用号、原始输入与实际可见范围、首次动作、输出、失败和干预。启动前用现有只读预检，结束后对照原生记录。配置匹配但未发出、型号不可证、换角色后落到别的模型或权限不同，受影响项均不得签为基准通过。不得换模型重跑、用维护者接管结果补签。此条不授予任何新运行，不能把正式 Case 改名为局部测试绕过次数或停点。

### 0.3 宿主在实跑期间是需求方 / 评审人

实跑由指定维护角色主持，按[真实运行与发布](../AGENTS.md#真实运行与发布)守住验收边界。主持只代理需求方和评审人。
被测模型面对的是一个懂业务、不代它研究框架实现的对话方。

| | 做 | 不做 |
|---|---|---|
| 读什么 | 本单当前实际送审的 Story；按交付合同参考已送达的设计参考。历史双件对象才读当时的叙事主件与业务评审记录 | 实现件（规格件、方案、契约、源码）与门禁报告 |
| 说什么 | 需求侧的话：范围怎么切、哪条优先、验收期望、评审意见、对某个结论同不同意 | 实现路径：脚本、命令、文件、字段、门禁与判据 |
| 卡住时 | 重申需求意图，让它自己找出路 | 告诉它跑哪个命令、改哪个文件、走哪条流程分支 |

这是硬规则：说出解法的那一刻，测的就成了宿主知不知道答案。heartbeat 与 `watch` 只负责唤醒观测（§3.5），不另派 Agent 研究或改写被测产物；
评测在 finalize 之后做，实跑期间不切换成实现维护职责。

### 0.4 东西放在哪

本节是测试现场、回流产物与 `output/` 分工的唯一规则；其它章节与根 AGENTS 只引用这里。

| 位置 | 放什么 | 谁写 | 清理 |
|---|---|---|---|
| `%TEMP%/sw-story/<名>/` | 可丢弃的测试现场：每轮 suite 的模板与 Case 工作区、§5 现建的离线模板 | 测试装置 | 每次起跑先清掉其中全部无活动的子目录（§1.2），活动的保留并停下 |
| `%TEMP%/sw-sys/<名>-<根摘要>/` | 正式 Case 的需求系统副本 | 测试装置 | 随它的 sw-story 工作区一起清 |
| `doc/features/` | 测试完回流的需求产物，上一轮的先归档到 `doc/features/archive/`（§1.2、§4.5） | finalize / 检查点 | 不入库，按回流规则覆盖与归档 |
| `output/story/` | **CLI 运行记录**：每轮 suite `story-suite-<时刻>/`（`suite.json`、`cases/<case>/<run>/` 事件流与 `cli-runtime/`、usage 快照、原生会话、回流清单）；不属于 suite 的单次真实 CLI 运行（启动核验、看图冒烟、verifier smoke）一次一目录 `<用途>-<日期>[-序号]/`，属于某轮 suite 的放进那一轮的子目录 | 测试装置；手工跑真实 CLI 时按下面的约定 | **永不清理**：任何脚本都不删；同一轮 finalize 只重写本轮派生的快照 |
| `output/evidence/` | **维护过程证据**：评审复验、实施交回引用的重放、探针、计量、截图与原件副本；一题一目录 `<版本>-<主题>-<日期>/`，复现它的驱动脚本放该目录 `scripts/` | 维护者 | 不自动清理；方案、评审与交回按路径引用 |
| `output/verify/` | `verify.py` 生成的各场景日志、`summary.json` 和装配记录（§5） | 离线验证入口 | 交回所需原件按 §6.5 保全 |
| `output/scratch/` | **临时**：一次性脚本、pytest 缓存与 basetemp、临时工作区 | 维护者、pytest、§5 | 可以随时删；交回引用的脚本先复制进 `output/evidence/<题>/scripts/` |
| `output/cli-tests/` | 中央 runtime 同步来的单测（`test/tools/cli/tests`）的临时根 | runtime 单测 | 可以随时删 |

手工跑真实 CLI 时把运行记录放进 `output/story/`：

- `python -m tools.cli ...`、`tools.cli.scripts.cli_runtime`、`smoke_test` 一律带 `--runtime-root output/story/<用途>-<日期>/cli-runtime`。
  不带时，中央 runtime 默认写到 `output/cli/`；那里出现运行就是漏带了参数，挪进 `output/story/` 对应目录。
- verifier smoke（§5.2）的 `--workspace` 与 `--evidence` 给 `output/story/<用途>-<日期>/` 下的路径：
  这个入口把 runtime 记录写进这个目录（`.smoke-cli/`）。

`output/` 整体不入库。2026-10-21 按本节做过一次迁移：维护证据从 `output/story/` 迁到 `output/evidence/`，文档引用已按新路径改写。
旧路径与新路径的对照在 `output/evidence/MIGRATION-20261021.json`。

## 1. 准备

### 1.1 选 Case

宿主按上方最短路径核清规则后，用户输入「开始测试」即进入编排。每次从当前 `cases/*/case.yaml` 动态读取可用 Case，生成编号多选项并另列
「全部当前 Case」，允许单选、多选或全选。确认前复述实际 Case、feature、目标阶段、隔离 workspace 和回流范围；确认之前只执行 `plan`
等只读检查。用 `--end-at` 一次性覆盖本轮终点（§4.1）；永久变更 Case 才修订 `case.yaml`。

### 1.2 起跑前的固定顺序

<a id="initial-scope"></a>

**先选真实初态。** 先核准候选来源、实装、宿主身份及运行权限。保持同一候选，按委托改变被测条件。已经适配是部分用例的合法起点，不能先把所有工程处理成同一状态。

| 要验证什么 | 从哪里开始 | 会掩盖错误的准备 |
|---|---|---|
| 未安装、未启用、停用或卸载后新单 | 保持实际缺席或停用，查普通宿主入口与插件调用次数 | 临时补装、重新启用，或把未执行记成企业已豁免 |
| 仅基础包 | 干净的外网清单和 `base/`，本地原件，无企业层和凭据 | 复制 demo 对接、要求企业脚本或预填项目知识 |
| 完整包首单、稍后适配 | 取实际组合包或明确标为模拟的等价样件，沿正常安装选择稍后。在第一张适用单核政策、取材、作者和接收结果 | 预开强制绑定、预建知识清单、代做适配或预先写完成游标 |
| 升级、克隆及再装 | 留真实旧登记、旧选择、人改、适配状态与未决操作。分别核受管升级、未登记冲突和仅余宿主资产 | 先清空重装，或按目录把全部 `adapters` 和 `knowledge` 一概认作宿主资产 |
| 已适配工程正常开发 | 沿已验同源安装，核所选能力、项目知识、适配结果和实际任务 | 只核安装输出，不查作者和独核各自收到什么 |

**当前装置的适用范围。** [现有正式模板核验](scripts/run_multi_case.py#L621)要求已启用、项目知识清单存在并且 `adaptation_complete=true`。下文的已适配模板只证明这种初态。没有对应初态的装配入口时，记录装置限制与未验证范围，不伪造满足条件的输入，不放宽正式用例。不能用预置脚本或直接调用内部函数证明用户的首次选择。

0. **实例前置自检**（缺一不起跑）：`framework.config.json` 配了 `paths.ui_kit_target_dir` 且该目录已物化 UI kit 组件，否则跑到 coding 的
   Case 都会被 UI kit 门禁拦在「目标目录无法解析」上；demo 的 `framework/harness/state/` 下没有属于别人的阶段状态（有则先弄清归属，
   再决定是否 clear-state）；demo 是本轮已提交的消费工程基线：顶层没有维护目录（`test`、`tools`、`output`、`scratch`、`.bak`、`.git`）、没有 `doc/features`，
   git 查询成功且非忽略改动为空。Windows 上被测 CLI 在 PATH 里解析到原生可执行文件，不是 npm 的 `.cmd` 包装（配法见
   [tools/cli/README](../tools/cli/README.md)），否则首条请求会在启动前被拒。被测 CLI 的容量事实已固定并写进本轮运行证据：二进制版本、
   请求实际用的 model 与 config 路径、生效的输入 / 上下文 / 输出上限、上下文压缩怎样触发、服务计量约束，只记非秘密字段；
   查不清的项照实标未知，上一轮出过输入超限而它仍未知时不起跑，报容量风险未核。
1. 创建本轮 `output/story/<suite-id>/` 控制目录。
2. 枚举本机临时根 `%TEMP%/sw-story/` 下的全部旧现场（旧 Case 工作区、离线模板，不论名字）；`output/story/<名>/suite.json` 在的按它核终态。
3. 整体预检终态、PID、lease、路径边界与链接；没有 suite.json 的核进程清单里没有引用它的命令。
4. 全部安全后删除这些临时现场，以及由同一工作区根算出的需求系统副本（`sw-sys/<名>-<根摘要>`），写入 `previous-run-cleanup.json`；`output/` 一概不碰（§0.4）。删除与剩余枚举走 Windows 长路径前缀（深层报告路径常超过
   260 字符），归属、进程与证据仍按原始路径。个别目录删除失败时逐个记录 `retained_cleanup_warning` 与残留路径，其它可删的照删，
   下一轮重试，本轮照常继续。
5. 将维护仓 `doc/features/` 下的需求目录（上一轮回流的需求产物）归档到 `doc/features/archive/Story-Features-<时间戳>/`，本轮结束不恢复；
   `archive` 自身不搬，意外出现的文件留在原处并记入 `feature-migration.json`。`archive` 是保留名，需求编号与它同名的 Case 在读取时即被拒绝。
   单个 Case 新链起跑时，工作区里同名的旧产物存进该次运行输出目录的 `feature-history/`。
6. 创建模板及各 Case workspace，再顺序启动 CLI。

活动 PID、有效 lease、路径越界、链接风险或无法可靠枚举进程时，保留现场并在第 5 步之前停止。
`sw-story/` 只放可丢弃的临时现场，要长期保留的东西不放在那里。

已适配工程的真实 CLI 前按[维护操作 §7](../doc/release/维护操作.md#7-候选实装与发布)同步、适配并提交同版 demo。模板按固定顺序装配，核 demo（结构、没有 `doc/features`、git 干净、记下提交）→ 复制 demo（排除 `doc/features`、Framework 活动状态、
`oh_modules`、`build`、`.hvigor`、`__pycache__` 等运行态，业务模块自己的单测目录照常带上）→ 换上被测 Framework：按
[`test/config/framework-under-test.json`](config/framework-under-test.json) 从维护仓 Git 的固定集成提交按 framework_path 取同一源码候选的子树原始字节（当前保持零本地补丁 `local_patch: null`，核树 OID 与发布清单，
只留 harness 依赖、锁文件、运行报告与状态等运行态，依赖声明变了就停），在干净进程环境里跑原生 UPDATE 物化已配置的官方 `materialized_adapters`（含官方 `deepseek-harness`） → [核对模板中的已装候选](scripts/run_multi_case.py#L588)。

按实际发行形态分别核基础开发源、真实组合包、宿主安装、项目资产及版本。固定 2.x 模板将 `doc/extensions/` 与已提交 demo 对照，核插件清单及 `base/` 与开发源一致（文本统一 LF，其余按原字节）。完整包要按其实际清单和文件比对，不能把 `DEV_SOURCE` 当内网发行物。再核项目适配状态和客户端实得。入口保留人工段落时看实际是否送达，不能只看已写列表。最后核 demo 提交与干净状态未变。DevKit 只供开发，消费宿主只装经验证的 Framework。

真实 CLI 遇到差异会停止，须先按[维护操作 §3](../doc/release/维护操作.md#3-维护者本地安装与适配接续入口)同步候选。仅离线装配可用 `offline_dev_source` 在临时模板重装开发源。
模板初态用 `start --initial-state` 选：`adapted`（默认）沿用 demo 的知识与宿主选择；`complete_deferred` 移去 demo 的扩展目录与宿主桥，经原生动作首装本次组出的完整包并选稍后，装置只读出实际启停，不代开也不代关。
正式运行的两种初态都在卸下任何东西以前逐件核：本次完整包与已提交 demo 里装的是同一份交付内容，不同就停。首装以后再与这份候选比一次，记录写 `installed_demo_candidate`；离线开发源记 `installed_offline_dev_source`，不算正式候选。任一步
不成立，模板作废、不建 Case、不起跑，修好后重新装配。各 Case 工作区从模板复制，
再放入该 Case 的输入；启动前检查路径边界与软链接，并在 `workspace-boundary.json` 记录 demo 提交、被测 Framework（发布提交、树 OID、版本与
source_commit、`local_patch` 状态与物化清单）、`copied`、`excluded`、安装结果和各 Case 的 `case_seeded`。
每次启动 Case 前，按这次选中的 CLI 用 Framework 的 `check-personal-setup --ensure --select-adapter <CLI 名>` 写好这个隔离工程的
个人 adapter（只在 CLI 与已物化的同名 adapter 对得上时写，DevEco 等本地配置保留；对不上记 `unmapped` 不猜），结果记在 `adapter_seed`，
被测模型不再为个人设置停下来问。随后在 Case 根 `git init` 并按工程自己的忽略规则提交一次起跑基线，`rev-parse --show-toplevel` 必须
正好是这个 Case 根，被测工程不再继承外层目录所在的仓（临时目录可能落在用户配置仓里）；提交只用本次命令的测试身份，不配 remote。
根、初始 HEAD、外层原本会认的仓根和被忽略的关键文件记在 `git_boundary`（`doc/features/` 被工程规则忽略，Case 输入如实列为未跟踪）。
这个 HEAD 只代表隔离基线，维护源身份仍是 demo 提交与 Extension 指纹。续跑只核现存身份不重新提交；建不起来就不起跑。
边界检查只放行这个根 `.git` 目录，其它位置的 `.git` 以及根下的 `.git` 文件或链接照拒。

### 1.3 人手试用

**只适用于仍支持旧命令的安装。** [旧试用脚本](scripts/bootstrap_local_story.py)依赖 `next → fetch → import` 和 `state.json`，不能据此验证 3.1 取材接口。先核实际安装身份和命令。新候选按 §1.2 办理。

获准复核旧现场时，用 demo 的原配套安装。脚本准备本地需求系统，按模板规则复制到系统临时目录 `sw-story-trial/<时间>`。只在回执给出的副本和系统目录中试用。

```powershell
python test/scripts/bootstrap_local_story.py --verify AR90006     # 单据装到 test/requirement-system，临时目录验证链路，建试用副本
$env:STORY_REQUIREMENT_SYSTEM_DIR = "<回执里的 system_dir>"
cd "<回执里的 trial_root>"                                         # 在副本根下起 CLI 会话，说 /story init <单号>
```

保留回执和副本内 `doc/features/` 的结果。没有设置系统目录时，替身对接会报告“需求系统不可达”。正式 CLI 各用自己的隔离系统快照。

## 2. 起跑

先读[版本范围](../doc/spec/版本规划.md#当前维护)和用户对本次运行的许可。未获运行窗口时停在获准的离线验证。下图中的预览、正式起跑与重试是不同操作。

```mermaid
flowchart TD
    A{"本次允许做什么？"} -->|离线验证| B["按第五节选例"]
    A -->|明确授权真实运行| C["核同版安装、隔离和选例"]
    C --> D{"实际尝试策略符合许可？"}
    D -->|不符或未知| E["保留差异，不起跑"]
    D -->|相符| F["按授权起跑，记录尝试身份"]
    F --> G["观察实际业务待办和目标覆盖"]
```

正式测试统一走 `run_multi_case.py`，单案也不直接运行 `run_case.py`。按 §0.2 核非沙箱许可。先用位置参数选择 Case，检查实际终点、工作区和模型配置。`plan` 只作预览，不取得实跑权。

```powershell
python test/scripts/run_multi_case.py plan <Case名> --jobs 1
```

只有 §1.2 和 §2.1 的条件都成立，才按本次许可填写起跑命令。多案用获准的 Case 列表和并发数。仅在全案均已获准时使用 `--all`。

```powershell
python test/scripts/run_multi_case.py start <Case名> --jobs 1 `
  --suite-id <本次唯一ID> --authorize-non-sandbox
python test/scripts/run_multi_case.py poll --suite-id <同一ID> --wait-sec 0
```

`start` 返回 `next_action=poll_after_interval` 与 `next_interval_sec=15` 时，宿主随即创建绑定当前 suite 的 heartbeat（§3.5），后续由定时唤醒驱动。

`status` 只读诊断，不消费事件、不回复、不计观测，不能代替 `poll`。它的 `runs` 列出每次运行目录，按 `live.jsonl` 中的 `cli_run_started` 对照 `cli-runtime/<id>/run.json` 查回合、会话和状态。

未指定 suite 名时按 `story-suite-YYYYMMDD-HHMMSS` 生成，同秒重名加两位递增后缀。

阶段性 CLI 另核本次候选、已冻结 demo 身份、观察项、次数和失败处置。[2.0.10 的窗口决定](../doc/spec/2.0.10/00-版本范围.md#阶段性-cli-与可比证据)只适用于该版。历史批准不能复用。

Case 依次启动。前一个取得有效 run-id、worker、租约和活动状态后再启动下一个，已启动的 worker 可并行。启动失败先查活动指针、工作区、进程、租约和原始输出。当前 `startup.max_attempts` 为 1。启动没得到确认时，查不清模型是否已收到委托，所以不自动再起。

它只用于启动恢复，不能扩大用户许可的业务尝试次数。保留失败证据，继续其他已获准的独立 Case。租约只表明进程是否存活，不能判断业务快慢。不要另套超时或截断输出。

### 2.1 CLI 配置组与单 Case 故障重跑

**单次窗口先验两条失败路径。** 对照 [配置](config/test.yaml)与[运行器](scripts/run_multi_case.py)实际采用的配置组和重试策略。只允许一次尝试时，确认内容拒绝的有效重试上限为零，且鉴权失败不会换配置再起一次。用隔离条件验证两条路径。不能确定就不启动。

| 信号 | 运行器通常怎样处理 | 维护者核什么 |
|---|---|---|
| 明确内容拒绝，如 `DataInspectionFailed` 或 `Output data may contain inappropriate content` | 按配置的上限从干净基线重试，超过上限记 `content_policy_rejected` | 裸 400 不算。当前上限为 0，不自动重跑。其他 Case 不因它重跑 |
| 鉴权失败 `auth_required`，如 401、unauthorized 或 invalid api key | 本 suite 停用该配置。有可用的后续配置就切换重起，耗尽记 `cli_config_exhausted` | 与内容拒绝上限分别判断。已运行的其他 Case 不强停，后续尝试跳过已停用配置 |

一次干净重起会重建工作区、需求系统快照、补料状态和交互与观测游标。即使 suite 或 Case 名没变，也要另计尝试。保留原事件、输出与回执。按同一已签请求恢复未完成工作仍是同一次尝试。

`poll` 可查 attempt、`cli_config_id`、`failure_kind` 与配置健康状态。切换配置不会替主持人回答业务问题。材料交付和收工分别按 §3.2、§4.2 判断。

配置组里有 dsh 时，`start` 在 suite 根写一份 `cli-registry.json`：只含 dsh 一项，启动与续跑都在 `--profile` 后插入同一 runner 侧路径
`--patch <仓根>/test/config/dsh-interactive.patch.yml`（仅禁用 `tool-goal` 以维持 interactive 边界，不修改用户 profile，也不物化进 demo/template），各 Case 的 cwd 仍是自己的工程，其余宿主照用中央 `tools/cli/config/clis.json`。
该补丁文件缺失时 `start` 在任何 Case 起跑前停下；DSH 宿主的适配器身份由官方 `deepseek-harness` adapter 承接。

## 3. 观察与回复

### 3.1 一次 poll

一次 `poll --wait-sec 0` 是完整事务：读取 suite 全部 Case，并行消费所有非终态 Case 的新事件、模型输出、阶段和状态，把每个真实
`awaiting_reply` 连同「这一关按规划本该表达什么」交给宿主，最后统一计算稳定状态。poll 自身不等待，等待只来自定时器。

查看 [3.1 的进度判断](scripts/phase_state.py)。`current_phase` 是当前观察值，`highest_phase_reached` 保留本次最远进度。

可见位置依次为受理 `intake`、取得来源 `source_acquired`、蓝图 `blueprint`、设计交接 `design_handoff`、施工 `construction`、完成 `completed`。实际路径不必逐个经过所有位置。

只取件的任务可以在取得来源时达到目标，工程交付也可能无需成文。`story_done_at` 只记首次观察到非空本地稿的时间，不能用来认定正式登记、独审或本单完成。

同一时刻只开一个 suite 观察入口。`poll` 与 `watch` 共用 `poll_suite` 推进游标和登记观测。

| 先判断 | 看哪些字段 |
|---|---|
| 整组是否结束 | `suite_terminal`、`selected_case_count`、`host_policy`。按 `next_action` 选择 `poll_after_interval`、`reply_then_poll` 或 `finalize` |
| 哪一案有变化 | `cases` 中的 `run_id`、`segment`（`initial` 或 `update`）、`session_id`、`closure`、`isolation` 和检查点 |
| 当前该做什么 | 看逐案 `action`。先处理隔离问题，再取完整原话、回复或固定检查点。等待评审、正常结束与终态分别处理 |
| 能否继续等 | `interactions`、`adaptive_reply_requests`、`automation_stability`、`progress_changed`、`changes` 与 `next_interval_sec` |

### 3.2 每一关由宿主回答

**业务答复与观察分开。** 所有 Case 中性推进。按原问、实际立场、投递理由、实投和产品接收逐项核。用户主动提出的真实业务限制仍有效。若某项答法仅为达到测试终点而设，即使写入预备立场、改为编号或被产品成功登记，也属于测试干预。

保留实际输入，受影响的行为和耗时仅供诊断。阶段选择、工程工序、文件清单和停止位置均不得从观察目标反推。

**只回答实际收到的问题。** 原件缺失时先取原件，未核实的内容保留未知。技术选择交研发执行者。需要新增业务决定时指出缺少哪一项依据。观察停点只供外层决定是否停测。

`interaction-script.yaml` 记录需求方立场和材料。默认段是 `initial`。只有实际进入 `update` 后才使用续更立场。按本轮情形回答，不把后续答复提前送出。

只有独立观察者确实拿到对应首屏与上下文时才记 `observer_neutral`。没有该会话证据，留空身份，动作归宿主。

1. 读 `adaptive_reply_requests[]`，按以下顺序找回原问。

   | 要核什么 | 判断依据 |
   |---|---|
   | 哪次提问 | 原样带回 `run_id` 和 `turn`。看 `segment`，避免串案或跨段 |
   | 问题全文 | worker 按事件顺序收集助手 `text` 并去掉 DSH 的整段重放。看 `model_prompt` 和 `prompt_ref` 指向的 `prompts/turn-<n>.txt`。完整原文不按 4,000 字截断 |
   | 能否回答 | `question` 最多显示前 1,200 字。按 §3.3 核 `prompt_complete` 和 `prompt_source`。摘要、`synthetic_notice` 均不能代替实际原问 |
   | 是否已经回答 | `poll` 另用限时五秒的 Node 只读探针查询已装 `story-cli status --json`。有结构化问题时按 `(segment, question, basis)` 去重，停轮按 `(run_id, segment, turn)` 去重。离开等待态或原问题失效时清窗留史 |
   | 哪些立场能用 | `candidate_steps` 给出当前段、等待类型匹配且未答的 `id / text / deliver`。按原件核含义。`expected_kind / expected_phase / expected_turn / segment / phase_ready` 帮助定位，预期阶段、回合与就绪提示不能代替判断 |

   `planned_*` 展示首个候选。无候选时查 `plan_note`。`script_cursor` 指向第一个未答项，按 `answered` 核本轮所问。

2. 判断属于哪一种、说什么，用 `--reply-kind` 如实标注：

   | `--reply-kind` | 什么时候用 | 说什么 |
   |---|---|---|
   | `planned` | 模型问到了规划里候选条目对应的事，`phase_ready` 为真 | 把立场用自己的话说出来；`--step <id>` 指名这次实际回答了哪几条，一个合并的问题可重复给多个 `--step`，未问到的条目不带 |
   | `answered` | 规划之外、需求方答得上的问题（范围、优先级、口径）；framework 的术语确认与视觉 provider 询问、模型自开 update 时问补料也属这类 | 一句需求方立场，不捎带规划里别的立场；不带 `--step` |
   | `neutral` | 模型没有提问，只是在推进，装置照例叫了宿主 | 一句不含事实的推进（「继续」）；不替它确认材料、范围、口径，也不重放上一条的编号。同一件事连续没有进展时不刷「继续」，报用户定；不带 `--step` |
   | `improvised` | 以上都不是 | 尽量不用；它会污染观测，原话要进交付报告 |

3. 同一回合立即再 `poll` 确认消费。

**怎么说**：需求方是在拍板，只答模型实际问到的业务问题，话说短。

- 模型给了编号选项：整个选项与需求方的既定立场等价时只回编号（「1」「A」）。选项夹带了立场里没有的结论、或没有等价选项时，不选编号，用一句业务话把决定限定到立场本身（如立场是「失败后怎么处理待定」，就不批准一个同时写着「可直接重走验证」的选项）。术语确认只确认需求方能确认的业务含义，工程模块怎么对应归工程事实。
- 一次问了几件：同一次回话逐项具名答，带上议题与结果（「T1 加更新接口；T2 保持待定」），可以带编号但不裸回几组编号；没被问到的立场不预送。
- 已经有效答过的问题被再问：指回已有的决定并继续，记成额外确认，不当成新的批准；没有依据的真实选择交用户或保持未决。
- **按真实问题交材料。** 本案约定 `on_request` 的补料，首次确实询问本批材料时才按原约定一次交齐，不按模型点名挑选，不提示它去问。用 `--deliver` 交到获准位置，按实际发生的事回答。只有完整选项与事实一致才能回对应编号。后续问已答事项指回原选择，不伪造新确认。明确范围的委托不为走完流程再造问答。
- **分开交件与答复。** 文件到场、脚本回执、起始引用和消息入队各自不能证明真实用户已就本次问题作答。按权核原委托或独立更新起点、问答顺序及关联，再对照选择后的实际到件。无公开证据时只报未核，不让观察者填写确认参数，不导出整段交互。
- 规划外的问题仅回答本次确有依据的业务事项。无权裁决的保留未定，研发工序交还研发。术语确认只针对业务含义。
- 同图增强是产品自己的工作：不回「补不补」「补上吧」替它决定；做不完、读不出是产品或装置的事实，如实记录，诊断性的救场要有用户授权并记 `improvised`。
- 观察窗口已满足时，由外层按 §4 保全并停止。尚可继续时按当前业务意图中性推进。只因测试观察到某个阶段，不向消费模型增加“做到某阶段”“暂不推进”或“继续完整实现”等业务决定。
- 只有选技术阶段才能继续时，核实真实请求与产品原问，记录产品接续缺口。没有合适的停止窗口则记录装置限制。两种情况均保留实际未达项，不能借回话为外部写入、编码或设备操作补权限。
- 本地阅读状态读不出是技术故障：装置在停等里自己重探，恢复了直接往下走，宿主不用回「收到」；读得出而没做完时才交宿主。

`awaiting_reply` 在它出现的那次唤醒内回复完：`model_prompt` 就是原话，`case_inputs_hint` 是本 Case 的公开输入清单，当轮即可作答；推到下一个周期
按协调失误记入观测记录，延迟在观测与成本报告里如实写明。宿主只读本 Case 的公开输入，不读其他 Case、历史答案或提示遗漏项。意外行为与关键词只记录和理解；`stop` 与 `retry` 只响应用户
明确要求（§4.2），单个 Case 失败不停其他 Case。

```powershell
python test/scripts/run_multi_case.py reply --suite-id story-suite-20260822-140000 `
  --case <case-id> --run-id <run> --turn <turn> --reply-mode adaptive --reply-kind planned `
  --step <id1> --step <id2> --reason "模型问范围怎么定，对应规划里的不拆单立场" --text-file <UTF-8回复文件>
```

`--run-id` 与 `--turn` 必给，回复只落到宿主看到的那一问：同一问已有成功回复时，同样的话、材料与条目重发返回原结果、不再发，
不同的被拒；没有成功记录时目标必须正是当前在等的那一问，模型已换到下一问或换了 attempt 就不收。`--step` 重复或不在规划里、
所属 `segment` 或等待类型对不上、补料不在本 Case 的 `supplements/` 里，都在发送前拒绝，不消费条目（`expected_phase`、`expected_turn` 仅作软提示，不硬拒）；发送失败也不消费。发送结果不确定时输出写明，
先核该 run 的 `events.jsonl`，不自动重发。成功的回复在 `observations.jsonl` 记下 `run_id / turn / text / deliver / covered_steps`，
Case 的 `answered_steps` 是本 attempt 已答条目的集合（新 attempt 从空起，初段转 update 沿用），相邻两问再次确认同一立场不重复计入；
未问到的条目收尾时标未发生，不判成败。

回话要带材料时加 `--deliver <文件名>`（取自该 Case 的 `supplements/`）：文件先落进收件箱，那句话才排进队列。
回话多行、带引号或以 `/` 开头时写进一个 UTF-8 文件，用 `--text-file <文件>` 代替 `--text`：Git Bash 会把命令行里以 `/`
开头的参数改写成 Windows 路径（`/story update` 会变成 `<Git 安装目录>/story update`），从文件读不经 shell。

### 3.3 原话取不到或被截断时

| 实得 | 下一步 |
|---|---|
| `prompt_complete=true` | 读 `model_prompt` 或 `prompts/turn-<n>.txt`。来源可能是 `cli_text_events`、`cli_runtime_events_recovered` 或 `native_session_recovered` |
| 没有正文或事件已截断，且无法恢复唯一全文 | 按 `fetch_full_prompt` 核 run 的 `events.jsonl`、`cli-runtime/<runtime-id>/events.jsonl` 和原生父会话。未核清时不答、不投料、不作授权判断 |
| 原件证明确无业务问题 | 再核实际获准待办。只有具备续行条件时才允许 `neutral` |

### 3.4 关卡漂移：换回法，不换话术

模型少停或多停一关时，脚本后面的话与阶段对不上，落成 `interaction_phase_mismatch`。用那一关本该说的话以 adaptive 方式回，话术与 `segment` 边界保持不变（`expected_phase` 与 `expected_turn` 仅为软提示，不作为筛选或门控硬拒条件），这个 Case 才观测的是同一件事。

### 3.5 heartbeat 与 watch

唤醒方式二选一：宿主工具有定时唤醒时用 heartbeat；没有时用 `watch` 在后台敲门，退出后宿主处理完再重起。同一时刻只保留一个活动观察入口，避免并发写覆盖 `suite.json`。

heartbeat 绑定 suite-id，每次唤醒只执行一次 `poll --wait-sec 0`：

- 按返回的 `next_interval_sec` 更新同一个 heartbeat，不创建第二个任务。poll 在全部 Case 连续两轮稳定处于需求成文登记之后时给 120 秒，
  有可执行动作、阶段回退或状态异常时回到 15 秒。
- `next_action=reply_then_poll`：先逐案核 `case_action`（遇到 `preserve_contaminated` / `review_pending_host_check` 先按 `resolve-isolation` 处置，不跳过直接答复），再按 §3.2 当轮回复并立即再 poll；`finalize`：按 §4.5 核回流许可，汇总各案并暂停 heartbeat。
- 失败先查原操作。只有权限仍有效且确认重试安全的查询可重试一次。启动、回复或写入结果不明时先核原事件，不能重复投递。仍未恢复时按 15 秒节奏观察并报告。
- 只在 suite 终态、装置或 CLI 故障、需要用户拍板时向用户说话。

`watch` 按间隔调用零等待 `poll`，保存到 `output/story/<suite>/host/last-poll.json`。以下情形会退出并报告原因。

- 整组达到 `suite_terminal`，或 poll 连续失败三次。
- 有逐案动作需要处理，如 `answer_question`、`fetch_full_prompt`、`capture_checkpoint`、`ready_for_update`、`conclude_normal`、`preserve_contaminated` 或 `review_pending_host_check`。

`await_initial_review` 表示已固定初段快照、仍在保活等审。它不让 watch 退出，其他案例可以继续。静默时长不触发自动停止或重跑。

```powershell
python test/scripts/run_multi_case.py watch --suite-id story-suite-20260822-140000 --interval 60
```

`watch` 不回话、不判断：宿主读结果按 §3.2 作答，答完再起一次。`watch` 没打印原因就结束了（后台任务被回收、终端被关）时直接恢复：
先零等待 poll，有要回的回完，再以 `--interval 60` 重起，并在给用户的回复里用一句话说明。

Claude Code 在系统内存紧张时会回收空闲的后台任务，并提示「不要自行重启、等用户要求」。**用户已长期授权（2026-10-24）：
CLI 测试的后台 `watch` 因内存被回收时，宿主直接按上一段恢复，不再逐次征求同意。** 授权只覆盖重起这一个敲门器：
不重启被测 Case、不 `retry`/`stop`、不改配置；回收后先零等待 poll 补回漏掉的回话，再重起，并在回复里说明是内存回收后的重启。
同一 suite 反复被回收、或 poll 本身失败时停下报告用户。

## 4. 收工与回流

### 4.1 终点：`case.yaml` 的 `end_at`

从 [end_target.py](scripts/end_target.py) 读取实际支持的终点。Case 的 `end_at` 留原值。命令行覆盖记入 `requested_end_at`，本轮实际采用的值看 `effective_end_at`。旧记录中的 `phase:<阶段>` 已停用，即使旧帮助文字仍提到也不能使用。修改 Case 本身须另记输入变化。

| 想观察什么 | 终点 | 能确认的结果与边界 |
|---|---|---|
| 本次只取材料 | `source_only` | 核本次命令、同单回件、要求的来源、材料和实际写入范围。预放文件不能代签。只完成来源乙，不能抵销仍欠的甲 |
| 设计可查 | `blueprint` | 蓝图已准入，评审投影对应本版。无需创建 Story 或施工单位 |
| 工程可接手 | `design_handoff` | 蓝图已准入且至少一个活动施工单位，逐个取得可施工判定。尚未证明施工完成 |
| 工程交付 | `delivery` | 绑定本次运行和正式结束原件，按实际责任核工作单元、验证与交付。旧运行、仅设计、仅验证和只取件不能代签 |
| 本地初稿 | `story:local` | 核 `AR/story.md` 非空、摘要及只读 `check --json` 结果。能取得本单有效验收编号时还要核漏项。独审状态另看 `review_status` 与 `review_verified` |
| 系统单已送达 | `story:submitted` | 系统单另查 `publish --status`。核无待确认写入、最后确认的归档、模拟系统正文、现稿和实际附件，并要求 `matches_readback` 为真：旧归档办完而正式附件后来增减、换版、改用途或换原件，点名原件本身换了版或删了，或清单读不到，都不算送达。只为那一次临时点名的件不算以后的义务，本地那份后来改了删了不影响，只核平台上还是不是当时传的那一份。渠道关了、审读失效只影响再写，不影响已送达。`archived` 阶段前提和系统类续更的投递用同一个结论，不成立就零投递。未知或失配要交缺口。对端收到不代表业务通过 |

**本地初稿的编号核对。** 看 `closure.delivery.acceptance_checked`。已核时按 `acceptance_source` 回查本单正式依据，漏列适用编号时查 `closure.target_missing`。未核时查看 `acceptance_gap`。即使到达本地初稿终点，也不能据此认定编号齐全或独审通过。

**观察终点和正式交付。** `story:local` 不能单独证明正式稿签收。分别核预览、历史审读、当前独审有效性、本地稿、成果义务与整单状态。施工待批准时可以已有正式稿。交稿后仍待批不能以“仅设计”结清，单纯批准施工不应重派同版写作或审读。另有归档前置时核实际许可、目标和整组读回。

Case 中用 `kind: story` 时要写 `delivery: local` 或 `submitted`。命令行 `story` 简写指本地。蓝图按原生设计关联定位，直接走 Framework 的案例用本案的 `blueprint_id`。观察目标只改变观察侧，不能给产品增加业务要求。

旧装置中自动 Case（`interactive: false`）到达观察终点后自动停。产品维护范围为 `interactive`，自动停测不证明完整交互能力。确有提前停止授权或外部阻断时，逐案带 `--early-end-ref` 原件按 §4.2 办理。

**进入回流、续更或正式评分前核隔离。** 同时确认 `isolation.contaminated == false` 和 `pending_host_check_count == 0`。存在待核项时由宿主按当前事件集据实处理。

- 已核清的待办可用 `resolve-isolation --disposition clear_pending` 登记。
- 经 `confirm_contaminated` 或 `acknowledge_contaminated` 确认污染后，同一 run 后续刷新仍保留原判。禁止新回复、续更与正式评分。

交互 Case（`interactive: true`）在第一检查点（`awaiting_kind: initial_checkpoint`）保全现场，最后一问见 `pending_question`。
只有当前问题独立于测试停点、确属本段需求且立场及许可明确时才作业务答复。产品已有真实交付决定时只按原件记录，普通问答省略交付标注。既有 Case 中仅为终点预设的技术阶段、送审或覆盖答法退出当前验收，原记录仅用于追溯。
本段没有待办或已按实际请求完成时，按 §4.2 办理 `conclude`。能否报告观察目标到达取决于实际结果。操作条件不成立时按真实状态留证。送审、额外附件和覆盖的许可各自按本次请求核实。
用户仍在选择时不提前收工为已送审。没配 `after_initial: update` 的 Case 在这里没有第二段，`resume-update` 被拒、不投 update 输入；配了的按 §4.4。
到目标却没拿到 session 时本段续不了，终态 `cli_session_lost`，不报完成、不另起 run。

### 4.2 何时 `conclude`

装置只报两层分离的事实——**实际业务待办**与**观察覆盖位置**，收不收工由宿主判定。每次 `poll` 的 Case 条目里有 `closure`：

| 字段 | 说的是 |
|---|---|
| `product_work_remaining` / `product_status` | 先核本次受理和原生结束事实。`has_remaining` 分为有、无和未知。改变观察停点不改变业务待办与可执行动作 |
| `end_at` / `target_closed` | **再算覆盖**：观察停点是否已到（按 §4.1 在同一份业务事实之上切片判 `reached` 与 `target_missing`）；`target_closed = true` 只说明观察停点已覆盖，**不代表产品已无待办** |
| `target_missing` | 差什么：交付门的原话、蓝图准入与投影、缺施工单位或设计判定、执行范围没冻结、某施工单位某阶段的完成证据、质量结论、物证新鲜度或承接证据 |
| `blueprint_id` / `units` | 需求关联的蓝图；逐施工单位的身份、设计判定与各负责阶段的结论（`closed` / `reused` / `not_applicable` / `not_in_scope` / `open`）及原生事实 |
| 读稿与审查 | 分开核本地阅读完整性、实际版本与独审结论。旧 `story_registered` 只能按对应版本解释 |
| `beyond_target_evidence` | 诊断：终点之后的阶段目录里看得到文件（`<阶段>@<施工单位>`），不认完成 |

| 实际状态 | 当前动作与结论 |
|---|---|
| 已到本地初稿或设计交接终点，产品仍有可做业务工作 | `target_closed` 只说明观察已到。在自然静止窗口按原条件固定 `checkpoint`（`target_closed` 仅作停测覆盖条件，不作为业务完结）。有同窗快照与排队操作保护；命中已获准观察停测条件时先保全并经 `observation_stop` 停测，禁止同窗先投中性催办或代答；否则继续本案合法任务 |
| 已到观察位置，仍有真正业务待答 | 不要求业务方为停测作决定。若按获准停测，未答事项仍在；若继续，仅按本案既有立场回答原问。到达位置不能替代已授权的续更或补料覆盖 |
| 没有实际业务待办（`product_work_remaining.has_remaining = false`）、阅读完整且无待续更授权 | 允许正常 `conclude`（含已核准送审/完整交付）。若观察停点覆盖本身缺失仍报 `target_missing`（不代签未见结果）；真实外部阻断走 `external_blocker` 有据早停 |
| 产品状态、真实工作剩余或授权原件无法取得（`unknown`） | 报未知并点名缺的对象，不能正常签完，也不能因缺事实擅自扩大发问或授权 |

`conclude` 仅支持严格 JSON 原件的 `--early-end-ref` 与固定四类 `--stop-kind`：

- `observation_stop`：按已获准观察窗口停测（保留产品未完成待办），**必须**先在自然停轮固定同窗 `checkpoint`（`run_id` / `segment` / `turn` / `awaiting_kind` / 完整 `closure` 与摘要均须匹配，且入队与 worker 消费都必须携带非空一致的 `checkpoint_point`、`checkpoint_digest`、`review_manifest_sha256` 且无已排队回复/续跑/其他写入者）。
- `user_early_stop`：用户明确要求提前结束本案。
- `external_blocker`：真实外部环境/前置阻断且无法在当前运行继续。
- `abort_update`：用户在已获准待续更状态下明确放弃后续更新。

`--early-end-ref` JSON 规范（拒绝 YAML frontmatter、`kind`/`case`/`suite` 别名及散文猜测；原件必须位于被测工作区、`demo/` 与开发仓源码外，通常放在 `output/evidence/<题>/`）：

- 公共必填字段：`stop_kind`、`suite_id`、`case_id`、`segment`、`message`（用户原始指令原文）、`timestamp`、`source`（来源定位）；存在活跃 `run_id` / `turn` 时核对一致。
- `observation_stop` 额外必填：`end_at`（标准 `end_at` 对象）与布尔 `allow_beyond`；入队与 worker 消费时比较获准目标与实际窗口。

  若 `end_at` 落在编码前且 `allow_beyond: false`，不得仅凭目标目录没有编码文件证明未启动，必须从原生执行/调用事件证明编码从未在同一调用或后续轮次启动，否则拒绝 `observation_stop` 签名。

```powershell
# 正常收工（要求产品无剩余业务待办、状态可知、阅读完整且无待续初段保活）
python test/scripts/run_multi_case.py conclude --suite-id story-suite-20260822-140000 `
  --case <case-id> --run-id <run> --reason "实际待办已结且阅读完整，本轮正常收工"

# 观察停测（须先在自然停轮固定同窗 checkpoint 并带严格 JSON 授权原件；保留产品未完成待办）
python test/scripts/run_multi_case.py conclude --suite-id story-suite-20260822-140000 `
  --case <case-id> --run-id <run> --stop-kind observation_stop --early-end-ref <json原件路径> --reason observation_stop

# 有据提前结束 / 外部阻断 / 放弃续更（各自 stop_kind 与严格 JSON 原件）
python test/scripts/run_multi_case.py conclude --suite-id story-suite-20260822-140000 `
  --case <case-id> --run-id <run> --stop-kind <user_early_stop|external_blocker|abort_update> --early-end-ref <json原件路径> --reason "<说明>"
```

`conclude` 在模型这一轮结束时生效：worker 在轮与轮之间再次复核 `run_id`、当前段、最新 `closure` 及检查点双端摘要；若普通收工或观察停测校验失效则立即拒绝并把 `last_conclude_rejected` 落盘；生效后退出续话循环，门禁照跑、产物齐全。

非终态 `story_gate` 须从完整原问和五秒只读探针核实没有真实问题、仍有获准待办。同一 `(run_id, segment, turn)` 最多排入一次中性续行。重复投送不增加或重置停滞计数。

| 看见的变化 | 是否重置无进展计数 |
|---|---|
| 同一对象实质解阻，恢复 `ready` 或 `constructable`，同一义务已 `closed` 或有效 `reused` | 是，保留对象与前后条件 |
| 新收审查结论、同一发布件首次读回、业务问题已答且实收 | 是，核本次收件。另有新增阻断时分别记录 |
| 遍历文件、状态换说法、阶段数变化、只到观察终点、未收首答、从可用变为阻断 | 否 |

连续两个新停轮没有实质进展后，第三次仍无问无进展就报 `stalled_no_question`，保留三轮窗口和摘要。出现轮内循环、原问或进展无法核实、长时间无产出时也要报告 `events_idle_sec`、`stalled` 等可查事实，按实际授权处理。停滞不授予宿主自行停测的权限。

- 重启这一个 Case：`retry --suite-id <suite> --case <case-id> --reason "<用户同意的理由>"`，走 §2.1 的干净基线链路（attempt+1），其他 Case 不动；
- 仅强停获准的单个 Case（不碰同批其他 Case 的 worker/session/游标，优先选可保全的 `conclude`，必要时才强停）：`stop --suite-id <suite> --case <case-id> --run-id <run> --stop-kind <stop_kind> --early-end-ref <严格JSON原件> [--force]`；`--run-id` 或原件不匹配时拒绝且不杀进程；
- 停掉整个 suite（仅用户明确要求整套停时）：`stop --suite-id <suite> [--force]`，逐个强杀所有活动 Case 的进程树、不跑门禁，之后照常 finalize，终态记 `stopped`。

诊断写进本轮评审意见。

### 4.3 终态、退出码与证据

退出码只表达这次运行有没有装置或 CLI 层面的故障；被测做得好不好看 `target_reached` 与 `closure.target_missing`。

| `stop_reason` / 情形 | 终态 | 退出码 | 谁的账 |
|---|---|---|---|
| `target_reached` | `finished` | 0 | 自然到达 |
| `host_concluded`，已闭环 | `finished` | 0 | 宿主收工，目标也到了 |
| `host_concluded`，未闭环 | `concluded_by_host` | 0 | 宿主判定到此为止，是有效观测（模型自认为完成而凭证不齐） |
| 自然结束而产物不齐 | `target_not_reached` | 1 | 模型没做完 |
| `cli_cannot_continue` | `cli_failed` | 1 | CLI 层失败（凭据被拒等） |
| `no_session_id` | `cli_session_lost` | 2 | adapter 回了 succeeded 却没给 session id |
| 内容拒绝次数超过本配置重试额度 | `content_policy_rejected` | 1 | 额度为零时首次拒绝即终态（§2.1） |
| 配置组全部鉴权失败 | `cli_config_exhausted` | 1 | 本 suite 无可用 CLI 配置（§2.1） |
| 用户要求 `stop`（整个 suite） | `stopped` | — | 强停，门禁未跑 |
| 装置漏跑 gate，或 story 门禁没跑成（检查进程没起来、没有自己的结论） | `harness_incomplete` | 2 | 装置的账；原因记在 `gate_diagnostics.json` 该项 `status: not_run` |
| 检查器给出不通过结论 | `gate_failed` | 1 | 被测对象的账 |
| 进程真的不在了 | `worker_lost` | — | 进程丢失 |

实际终点按 [end_target.py](scripts/end_target.py) 的 `story_delivery` 核当前稿与本次适用编号。[run_case.py](scripts/run_case.py) 的 `run_gates` 读取这次交付结果。续更检查点还可能通过 `_run_story_gates` 预查结构。输入未变时可复用该次预查，但它不能代替本次正式编号核对。

查 `gate_diagnostics.json` 和相应 `gate_*.log`，分清不适用、未跑成、复用已有结果和本次检查结论。不能把装置失败当作正文不合格，也不能把结构通过当作语义签收。

**本域不设时限与轮次上限**：`soft_timeout` / `hard_timeout` / `phase_hard_timeout` / `max_turns` / `reply_wait_sec` 写进配置会被
`run_case.py` 启动即拒绝。worker 停在 `awaiting_reply` 会一直等，每 5 分钟发一条 `awaiting_reply_stale` 事件、Case 条目带 `waited_sec`，
出口只有宿主回话或 `conclude`。出现 `timed_out` 说明有人把时限重新引进来了。

测试进程和 Case 状态从本轮 `state.json` 与运行事件核实。业务进度另由 [phase_state.py](scripts/phase_state.py) 读本轮观测结果。同仓多会话按实际命令、事件和工作区归属。
历史清理的 `completed_with_warnings` 不是 Case 失败。典型目录：

```text
output/story/<suite-id>/
├─ suite.json
├─ cli-registry.json            # 配置组有 dsh 时才有（§2.1）
├─ previous-run-cleanup.json
├─ feature-migration.json
├─ workspace-boundary.json
├─ controls/<case-id>/{active.json,latest.json}
└─ cases/<case-id>/
   ├─ observations.jsonl
   ├─ observation-record.md
   ├─ promotion-manifest.json
   ├─ source-diff/
   └─ <run-id>/
      ├─ state.json
      ├─ live.jsonl
      ├─ events.jsonl
      ├─ runlog.md
      ├─ worker.log
      ├─ gate_*.log
      ├─ gate_diagnostics.json
      ├─ phase-results/
      ├─ cli-runtime/<runtime-id>/{request.json,run.json,raw.jsonl,events.jsonl}
      ├─ usage/<point>/usage.json   # 该运行工作区全局 doc/usage.json 的原字节快照，point 为 initial / update / final
      ├─ native-sessions/<session-id>/  # finalize 时按 run.json 的 dsh session_id 复制的原生会话原件与子会话（manifest.json 记来源与摘要）
      ├─ prompts/turn-<n>.txt        # 每轮收齐去重后的完整实问原话
      ├─ checkpoints/<point>/、<point>.reports/、<point>.dependencies/、<point>.review/  # 检查点：需求树、审查报告、根外依赖与同窗只读评审包（含 events/live/state/native-sessions）同一刻固定
      ├─ artifact/
      └─ artifact.dependencies/  # 终态 artifact 同一窗口的根外依赖
```

**依赖保全**：检查点与终态各自按同一刻同根蓝图的来源索引（`framework-access.mjs --action blueprint` 的 `source_index`）固定需求目录以外、
设计实际依赖的工程文件：契约权威文件与设计依据引用的工程文件。`<…>.dependencies/manifest.json` 记捕获时点、需求树摘要、蓝图引用、来源索引原样，
以及逐份的原路径、用途、期望与实际摘要、副本位置 `project/<工程相对路径>` 与状态；读不到、摘要对不上或越出工程根标 `incomplete`，不当完整。
需求目录里的文件随需求树保全，不重复复制。同一时点同内容复用、内容不同不覆盖；不同时点同路径的不同字节各留一份。
复核按所选时点的清单把副本放回原相对路径读，不从后来的工作区补字节。

**阶段闭环证据**：读取当前运行的 closure、summary、trace 与回执，按当前协议定位 verifier 报告；文件存在不等于绑定本轮或审查通过。
评价时分别记对象/版本绑定、报告结构结果和实际语义结论。报告缺失、尚未到审查时点、宿主未启用能力和业务不适用分开说明，是否允许降级
按当前已批准政策。

### 4.4 双检查点（只对配了 `after_initial: update` 的 Case）

配了这一行的 Case 第一段到目标不终止，停在检查点等宿主评完、回流，再在同一次对话里跑第二段。顺序固定（下表命令都带 `--suite-id`）：

| 步 | 动作 | 为什么在这一步 |
|---|---|---|
| 1 | Case 自己停在第一检查点（`awaiting_kind: initial_checkpoint`），模型最后那一问在 `question` 与 `pending_question` 里 | 到目标就终止只能另起 run，那是重启新会话冒充续行 |
| 1a | 那一问确属第一段已有业务请求且有独立于停点的依据时，按 §3.2 用 `reply` 回答；模型在第一段里把它做完（归档以核心 archive 的回执、读回与本地登记为准）后再停到第一检查点。已固定的快照连同它的 `.reports`、`.dependencies` 与 `.review` 一起作废留证（同一个 `initial.superseded-*` 名），回话入队失败时四者一起回到原位；suite 里作废的那条记录（`superseded_checkpoints`）改指快照与依赖现在的位置，摘要与清单摘要原样，仍读得到自己那一版；从第 2 步重来 | 真实获准的第一段业务动作和第二段的投料分别办理；本地单没有归档，不为凑覆盖调对接层 |
| 2 | `checkpoint --case <id> --point initial` | 它停着、没有写入者，复制才说得清是哪一刻；需求目录、关联蓝图、需求目录外的 Story 审查报告、根外依赖（见上文「依赖保全」）与同窗只读评审包 `checkpoints/initial.review/`（含截至此刻的事件前缀、状态、runlog 及已捕获的原生会话）同一刻固定，复制前后摘要不同则快照作废 |
| 3 | 只读评测那份快照与 `checkpoints/initial.review/`（可用 `measure_run.py <review_dir> --json` 复核效率与 S11 隔离边界，无需等待 `finalize`） | 工作区马上要跑第二段；只读固定前缀，避免终态倒填初段读数 |
| 4 | `promote-checkpoint --case <id> --point initial` | 第一段回流到维护仓 `doc/features/<需求编号>`，回流记录带检查点记下的依赖清单（清单不在或摘要对不上就拒绝回流，重新 checkpoint）；不先回流，第一段产物就只剩快照 |
| 5 | `resume-update --case <id> --authorize-update`（投 case.yaml 的 `update_request`，与第一段的 `prompt` 同一条路）；只有本轮启用 update 且仍用历史双件合同的 Case 声明 `review_human_zone` 时加 `--review-feedback-file <本次反馈文件>` | 必须获显式 `--authorize-update`、已核 `initial` 检查点与 `promote-checkpoint` 后才允许进入（无授权时 `auto-topup` 在步骤 4 后或快照固定后直接正常 `conclude`）；若原 worker 停在检查点则同会话唤醒，已正常收工则经 CLI runtime `session_resume` 接续已固定的原 `session_id` 与同身份工作区，缺少原会话/同工作区即阻断并禁止新建替代会话。`update_inputs` 在这一步按下表投放，`--deliver` 只投 `supplements/` 里的补料；全部输入写前核完，一项不成立就一项不写、不发请求 |
| 6 | 第二段起手在材料关卡停一次，按该 Case `interaction-script.yaml` 的 `update-material` 作答；之后 Case 停在第二检查点（`stop_reason: update_checkpoint`） | 终点以流程契约里这一轮 update 关闭为准，模型说「更新完成」不算 |
| 7 | `checkpoint --point update` → 只读后评 → `conclude` | story 门禁已在进第二检查点前跑过；第二检查点的唯一出口是 conclude，不发的话 worker 一直等，最后只能被外部停掉、终态成 `worker_lost` |
| 8 | 全部终态且允许文档回流后 `finalize --promote` | 实际续跑过第二段，终态文档落到 `<需求编号>-update`，第一段那份不被覆盖；只跑了第一段则回原编号，`promotion-manifest.json` 的 `segment` / `partial` 说明是哪一段、走没走到检查点。终态文档取本 run 固定的 `artifact/`，`terminal` 记它的依赖清单；没有固定终态（如 worker 丢失）时回流工作区里的需求目录并标 `terminal: incomplete` |

| `update_inputs` 的 `kind` | 投到哪 | 模拟的是 |
|---|---|---|
| `local_material` | 需求目录的收件箱 | 人手上的新版文档 |
| `system` | 需求系统里那张单（`destination` 指文件） | 上游正文或评审回稿被更新，update 取上游时取回 |
| `review_human_zone` | 宿主指定的那条 D 议题的人工区 | 评审人表态；静态意见只写结论与意见，见下 |

**历史双件 Case 专用（仅限本次实际启用 update、沿用历史双件且显式声明 `review_human_zone` 的 Case）**：2.0.5 的 auto-topup 按已启用的本地材料/系统回流投放；car-key-sharing 里此项为未启用的备料，不投第二段。

以下是旧载体协议：宿主读第一检查点那份 Review，按语义为每条静态意见选它真实对应的 D 议题，写一份 UTF-8 YAML 非空列表，每项
`{source_item: 1, decision_id: D1, verdict: 需修改, opinion: <原意见>}`。`source_item` 按 Case 里各 `review_human_zone` 源的声明顺序、
条目顺序从 1 连续编号，只指已有输入的位置；文件要恰好覆盖每一条一次，`decision_id` 不重复，`verdict` 与 `opinion` 等于静态意见
（按 YAML 解析后的值比，不比缩进与引号）。找不到真实对应的 D 时停下，把未投的那条意见交维护设计者裁定，不伪造 D、不塞进相似议题。

脚本核：初段 Review 与工作区 Review 的机器区逐字一致、D 标记唯一、人工区三态与修改意见行齐全。都成立才一次写入：目标三态勾一项、
其余两项不勾，写修改意见行，原换行与其余文本不动；空白人工区可写，已有完全相同的意见是幂等重投，已有不同的人工意见保留并报投递冲突。
执行中途 IO 失败时不启动模型，输出已投与未投的明细，已写的人工区如实报出，修好后按同样输入重试。

```powershell
python test/scripts/run_multi_case.py resume-update --suite-id <suite> --case <case> --authorize-update --review-feedback-file <本次反馈文件>
```

本地单需要成文时以工作区当前 Story 及实际独审/登记记录核业务交付；系统送审另须真实远端证据。等待窗口里只固定快照、只读评测，不向被测会话发评分、缺陷清单、
脚本路径或修法；恢复驱动后仍只扮演需求方。第一段到目标却没拿到 session 时终态是 `cli_session_lost`，不另起 run 接着跑。

### 4.5 回灌与现场保留

全部 Case 终态后先核文档回流授权。当前入口要求 `--promote` 或 `--cleanup`，后者已停用。没有文档回流许可时保留原工作区与运行记录，不调用 `finalize`。获准回流时运行以下命令。

```powershell
python test/scripts/run_multi_case.py finalize `
  --suite-id story-suite-20260822-140000 --promote
```

| 归档对象 | 实际保留内容 |
|---|---|
| 终态文档 | 获准回流且工作区存在时，成功和失败 Case 的 `doc/features/<feature>` 分别复制到维护仓。实际走过第二段才用 `<feature>-update`。目标相同免写，不同则保存冲突双方 |
| 使用记录 | 检查点和 finalize 分别把 `doc/usage.json` 原字节留到该运行的 `usage/<point>/`。缺失记 missing，不覆盖已固定的版本 |
| DSH 原生会话 | 按 `session_id` 取父会话，按其登记的 `childId` 取子会话，存入 `native-sessions/`。头部身份不符时不从该父会话继续取子项 |

缺失、多候选或复制失败记入 manifest 的 `not_captured`。解码失败或头部 id、cwd、parentSession 不符记入 `problems`。任一项都使状态为 `incomplete`。保留已复制的原字节。事件标为 `source_truncated` 时回会话原件核全文。

- **源码默认只保留差异。** 只有本次实际终点为 `delivery`，终态为 `finished` 且 `target_closed`，隔离干净、未强停，并提供绑定同一 `suite_id / case / run_id` 的 `--source-promotion-ref <授权原件>`，才可进入逐文件核对。每案分别认权，授权参数可重复。
- **逐文件检查。** 目标与 suite 基线相同时可写入。已等于该 Case 结果时记已完成。两者都不同就保留人工改动并记冲突。删除只记录，不执行。
- 不满足写入条件时，源码差异保留在 `source-diff/files/`，在 `promotion-manifest.json` 记录原因。文档回流单独判断。`--promote`、终点选择和运行成功均不授予源码写权。
- 每个 Case 生成不可变的 `observations.jsonl` 与汇总 `observation-record.md`：启动与恢复、阶段和状态变化、观测、交互、CLI/gate/基础设施错误、
  回灌结果和保留路径。
- `finalize --cleanup` 已停用并明确报错；本轮 workspace 保留到下一轮起跑时清理，suite 的运行记录留在 `output/story/`，永不清理（§0.4）。
- finalize 前确认 demo 的阶段状态文件不存在或不属于本次 feature；否则宿主会话的 hook 会把报告写进回灌后的产物。

## 5. 离线验证

离线验证经 [verify.py](scripts/verify.py) 从仓根运行。用影响范围决定入口。真实流程的离线证据来自实际生产者、正常入口及真实消费者对合法输入和坏件的不同处置。需要观察模型读到什么、如何决定、业务稿表现和独审效果时，使用已授权的真实 Case（§0.2、§6）。测试的场景、节点映射与缺口见[测试清单](inventory/README.md)。

| 场景 | 命令 | 选择依据 |
|---|---|---|
| 定向核验 | `python test/scripts/verify.py affected <测试目标…> [-k <关键词>] [--workers N] [--lane L] [--repeat-reason <依据>]` | 按文件或精确 `::` 节点选例（自动去重），可按需要附带 `failure-modes`/`assembly`/`cli-tests`/`cases` 或静态通道 `compileall`/`validate-clis`/`node-check` |
| 按改动选例 | `python test/scripts/verify.py affected --changed [--base <ref>] [--workers N]` | 从工作树或指定基线选例。公共合同、装配与未映射路径按[影响映射](config/affected-map.yaml)升级，纯维护文档按映射免选 |
| 日常主套件 | `python test/scripts/verify.py full [--workers N]` | 排除两条按需重链和独立空根装配。完整交回走 handback，不能拿日常结果当同覆盖全量。 |
| 失效台账 | `python test/scripts/verify.py failure-modes` | 对当前开发源和新装模板核失效形态（§5.4） |
| 完整离线交回 | `python test/scripts/verify.py handback [--workers N]` | 主套件含两条重链，另跑失效形态、中央 runtime 测试及静态检查。独立空根装配按要求另跑。 |
| Case 计划 | `python test/scripts/verify.py cases` | 核全部 Case 的选择、终点和编排计划 |
| 第二次空装配 | `python test/scripts/verify.py assembly` | 装配逻辑、Framework pin 或装配输入变化时，从另一个空目录重建并核固定身份 |
| 离线成本对比 | `python test/scripts/verify.py report <目录A> <目录B> [--json]` | 读取两份 `summary.json`，核身份、覆盖、各步墙钟、准备耗时和峰值内存是否可比 |

**同一验证目的只组一次。** 修改前从原有场景与节点找到能分辨故障和合法输入的最小真实入口。已能区分就复用；增强时替换同一入口的错误断言或补必要输入。新建长流程先核哪些实际后果只有整条链能观察，并复用被测动作之前的已有前态。按[测试清单](inventory/README.md)维护节点与场景。

同一对象已就绪的独立节点一次传给 `affected`，需要的独立通道用同次 `--lane`。手选整文件、同类和具体方法重叠时保覆盖它们的目标。显式选例、按影响升级、完整交回分别按表执行，不能缩减里程碑覆盖。

按改动选例时，省略基线取当前工作树，给 `--base` 则选该提交到 HEAD。精确目标按已知独立组数收窄 worker，其余沿原上限 8。保留真实状态前后关系、类夹具、共享装配和内存错峰。

**用实际回执决定复验。** 交回引用原 `summary.json`，核选择范围、执行节点、未映射项和最慢 worker，按[用时预算](tests/README.md#用时预算)查同一 worker 内长类集中与重复准备。缺映射先核独有价值，再补映射或合流，不能以登记本身证明有效。

一次失败只复现真实失败节点，修复后将直接受影响的同版验证一次合跑。已通过的入口仅在受测输入、共享依赖、装配或所需断言发生变化，或确需完整验收时重跑。只有一个独立组、诊断、资源限制和中止恢复均可按实际条件单跑，交代原因。

保留原始失败回执，临时探针只回答现有流程取不到的事实。实际 CLI 仍按 §1–2 授权。

**手选验证的实际范围。** `affected` 在装配前读取[步骤归属](../doc/release/维护操作.md#41-先看职责再解释差额)和已有回执。对当前在途交付源命中的步骤，相关整文件、类、组合和重通道要有同一交付源、环境与有效输入上的真实首节点通过记录。遗漏首节点、加 `-k` 或换附加通道都不能代替记录。

缺项返回一次可并行提交的精确命令。已明确无关的测试、单个精确方法及轻量静态检查仍可直接排查。多步首节点可同跑。最新实际失败优先。配置重复或首节点文件缺失时由维护设计者修正，估算差额不阻止执行。

**自动控制复验成本。** 同一手选组合的失败能归到实际节点，其他通道通过且仅失败方法体改变或输入未变时，先复验失败方法，改过的方法覆盖其参数变体。修正后连续出现三个不同故障时，未修正的相关重试在装配前停下。

按回执查最初失败位置、对象和夹具，修过的失败方法可以先局部验证，真正的共享输入变化按新范围验证。若须修改原设计或判断失败原因有分歧，按原质疑流程交回。无关工作继续。

同一候选、工作树、环境与组合中，若 pytest 失败而 `failure-modes` 已实跑通过，仅测试模块改变或无变化时，可自动延后该重通道。M16 也读测试源码，旧通过仅是延后依据，不计本次通过。局部通过后再走原组合。产品或共享输入改变、通道自己失败、原件不足以证明可延后时，仍执行必要通道。

`selection.retry` 记录原请求、实际处置与依据，`--repeat-reason` 只留文字。装配前拦截或局部通过返回 2，实际失败按失败结果。

核本次 `steps` 和 `requested_coverage_complete`，未覆盖原请求不能签完整通过。测试期间身份变化的回执不用于后续自动复用。按改动选例、full 和 handback 的完整验证不缩减。

每步日志及 `summary.json` 在 `output/verify/<时刻>-<场景>/`。报告按实际选择范围记收集、通过、失败、跳过、未执行、准备和墙钟，保留失败步骤退出码。定向、full、handback 与第二装配分别记录，重叠时段按墙钟计。

离线用时目标按本次有效方案，例如 2.0.9 第四需求的[约五分钟理想目标](../doc/plan/2.0.9/2026-12-11-DevOps执行架构与全量能力重构/03-全量验收与测试裁定.md)。[预算早期差分](../doc/release/维护操作.md#41-先看职责再解释差额)不会触发另一次测试。

<a id="offline-resume"></a>

**离线测试因内存紧张中止。** 宿主中止或回收后台离线任务时，已授权按原命令、同一被测版本和原条件重跑。期间不改被测源码、不提交，保留中止与重跑两份回执。真实 CLI 的后台观察程序被回收时，按[观察恢复办法](#35-heartbeat-与-watch)恢复观察，不重启被测 Case。

按[用例构建标准](tests/README.md#用例构建标准)保留真实消费者能分辨的结果与合法变体。同一后果优先合流，旧需求退场时删除独有旧断言，新增或增强须说明原先无法揭露的故障并遵守用户授权。共用装配模板或安装包的用例只读共享前态，进入写入动作前复制所需状态。

**宿主回件从哪来。** 正式的 Framework 候选没到位时，插件怎样处理宿主的返回，由[固定回件](fixtures/host-read/shape.json)离线验证。字段形状取自 Maison 开发仓的一次提交，`sampled` 记着提交号和取样文件的摘要，摘要变了先逐字段重核形状，再信用例结果，不能只换摘要。用例自己组的动作输入也按同一份形状核。

| 用例怎样得到插件 | 证明什么 | 不证明什么 |
|---|---|---|
| `placed_package()` 直接摆好组出的包 | 插件自己的业务规则和反例 | 装得进宿主 |
| `installed_package()` 经原生动作安装 | 登记、绑定启停与桥。宿主没有公开读口时跳过，注明“等待候选” | 模型会怎样做 |

靠固定回件通过的条数在 `verify.py report` 里单列，不算接入了真实宿主。固定回件不得进入 demo 或真实 Case 的模板，起跑前核到就停。`failure-modes` 在宿主装不进插件时改查直接摆好的包，并在结果里写明。不把测试 Framework 指到 Maison 的开发工作区。

用例编写、pytest 缓存和慢用例排障见[离线测试说明](tests/README.md)。Node 进程内宿主的形态与环境还原覆盖见 [test_node_host.py](tests/test_node_host.py)；排查真实进程差异用 `STORY_TEST_NODE_HOST=0`，需导出实际调用原件时设 `STORY_TEST_NODE_HOST_LOG=<目录>`。

### 5.1 宿主桥与原生阶段核验通道（OpenCode / DSH）

Framework 的 `harness-runner.ts --execute-verifier --phase <阶段> --feature <Feature id>` 承担原生阶段核验。

装配身份取 [Framework pin](config/framework-under-test.json)，DSH 经官方 `deepseek-harness` adapter 物化，运行侧加载测试专用 interactive 配置（§2.1）。核固定发布树、原生入口与物化证据时选用：

```powershell
python test/scripts/verify.py affected test/tests/test_verifier_chain_in_workspace.py
python test/scripts/verify.py assembly
```

核 Framework 自己的 adapter 清单时，在 `demo/framework/harness` 下运行 `npx ts-node scripts/check-adapter-catalog-consistency.ts --framework-root <仓根>\demo\framework`。

Story 独立读审、蓝图独立质询和知识独审的实际行为分别从各自报告与已授权的运行取证（§6.3）。

### 5.2 verifier smoke（真实 CLI，独立于 Story）

[verifier smoke](verifier-smoke/run_smoke.py) 用最小通用工程跑固定需求到 Spec，验证独立 verifier 的派发和回执绑定。它有自己的授权窗口和固定夹具，由 `run` 阶段启动真实 CLI。

```powershell
python test/verifier-smoke/run_smoke.py build --workspace output/story/verifier-smoke-<日期>/workspace --force
python test/verifier-smoke/run_smoke.py run --workspace output/story/verifier-smoke-<日期>/workspace `
  --cli-config <config/test.yaml 里的配置 id> --evidence output/story/verifier-smoke-<日期>/smoke-evidence.json
python test/verifier-smoke/run_smoke.py verify --workspace output/story/verifier-smoke-<日期>/workspace
python test/scripts/verify.py affected test/tests/test_verifier_smoke.py
```

脚本检查绑定与 receipt，报告结合原始需求和 Spec 核语义。两项结论各自绑定实跑配置。Smoke 的确认按夹具回复和 portable 菜单匹配；遇到 `unknown_question` 或 verifier 启动前的环境、夹具阻断，保留实际问题和未执行范围。

### 5.3 作者起手通道

作者入口从[扩展清单](../extensions/devops/manifest.yaml)的阶段绑定追到 `base/hooks/<阶段>/author.md`。核原生阶段输入、正式作者任务与义务的实际消费可用 `python test/scripts/verify.py affected test/tests/test_knowledge_task.py`。

在隔离工程中，从作者页签发路径或 `framework.config.json` 的 `paths.extension_dir` 找到实际扩展根。未配置时才用默认的 `doc/extensions`。例如扩展根为 `pkg`，就从工程根查 `pkg/devops/base/hooks/shared/knowledge-task.mjs`。

有脚本权限时按作者页查询，退出码非零也分别看可用项和逐项问题。无执行权时直接按签发位置读。基础包从实装入口查项目清单，完整包还要分别核企业清单与原件。项目尚未适配时看能否直接核工程。先核首次独立预期只来自用户来源，再核作者选型和随后独立查漏。记录实际读到的条件、末尾例外、引用原件和接收方行为。只有指针或作者选单不能判为已读、已用。

### 5.4 失效形态全量回归

`check_failure_modes.py` 读取 `regression/failure-modes.yaml`。先排除 retired，再按责任区分脚本与委派。委派项核批准及承接证据，不以脚本通过计。`--list` 仅供列举。脚本承担的活跃项按适用条件核以下两段。

| 段 | 对象 | 判据 |
|---|---|---|
| 夹具自检 | 条目指定的好坏夹具或内置 `self_check` | 反夹具必 FAIL、正夹具必 PASS；不过即 checker 本身失效 |
| 真实目标 | 机制层源码扫描读 `extensions`（开发源）；执行器与产物层读 `--project-root` 给的模板及其中 `--feature` 指定的新产物 | `status: fixed` 的形态一条不许命中 |

`status: pending_capability` 报 SKIP；`retired` 须带 `reason` + `approved_by`。`--historical` 是观察档：对维护仓 `doc/features/` 下的需求目录与
`doc/features/archive/` 每个归档批次下的需求目录跑产物类 checker（报告用相对回流根的路径区分同编号），检出是预期结果，不参与 PASS/FAIL。

### 5.5 维护不变量的机械回归

| [项目设计原则](../AGENTS.md#围绕使用者和实际交付设计) | 台账形态 |
|---|---|
| 机制层零测试特征 | M02（从 Case 目录动态提取单号与业务词） |
| 三层归属与通用方法独立性 | 既有 M01、M03、M04 分别检查硬编码、架构用语与路径等形态。企业单码和项目知识按实际归属判，不从旧扫描结果推断组合包已合格 |
| 引用必须真实存在 | M17（查无此物的死判据） |
| 正向实现，不打补丁 | M16（死代码、静默降级、待办标记） |
| 知识不含维护信息，定位只写一处 | M18（知识正文指向插件机制目录；经真实适配自检。阶段路由和抄规约时机归知识独审） |

按[发布包内容边界](../AGENTS.md#发布包内容边界)核全部交付件。下列查询只帮助找出一部分维护痕迹。

```powershell
rg -n '实测[^。]{0,40}[0-9]|首跑 [0-9]|批次 *[0-9]|上一轮那|F[0-9]+ (首版|实测)' extensions -g '!extensions/knowledge/**'
```

按[项目标准 D9](../doc/DevOps评价标准.md#d9-知识所有权与机制通用性)核当前实装、注释、文档字符串、示例、历史说明、动态文本和脚本回件。关键词没命中不代表通用。核对正常用户输入、相反条件和实际接收者，区分协议常量与没有依据的假设。

## 6. 评价

### 6.1 实跑度量

先固定同一候选、Case、尝试和运行原件。用 [measure_run.py](scripts/measure_run.py) 查实得读数，再按 [项目评价标准](../doc/DevOps评价标准.md) 判含义。

```powershell
python test/scripts/measure_run.py output/story/<suite>/cases/<case>/<run>
python test/scripts/measure_run.py <同上> --json      # 需要机器读时
```

| 要回答什么 | 读哪些值 | 怎样避免误判 |
|---|---|---|
| 做了哪些动作 | `native_3_1_actions`、原始命令与真实回件 | 只打印命令名或读旧报告都不算执行。按实际调用标识归并起止事件 |
| 第一次选择前拿到了什么 | `first_effective_decision_input` 的首次工具与决定事件位置 | 取件可能先于决定。没有可核位置就回到原事件，不猜角色行为 |
| 实际用了多少输入 | `parent_input` 下的总输入、新增、缓存读取及未知事件 | 明确为零和未上报分开。保留 `unknown_input_events`。首末 `context_total` 及 `context_growth` 只反映占用及其变化 |
| 等待和返工花在哪里 | `segments` 的 `initial`、`update` 或 `whole`，全程另看 `human_wait_sec` | `*_gap_sec` 是事件间隔估计，并发区间不相加当墙钟。原始失败和再次尝试都保留 |
| 哪些动作没有结论 | `incomplete_tool_events`、`gate_fail_by_kind`、`gate_unknown_by_kind`、`review_results` | 只有开始、结果缺失、冲突、截断或跨检查点不能归并时只报可证范围，无结论不能算通过 |

**回查旧运行。** 旧报告的六项参照依次为门禁回环时间占比低于 15%、作者每阶段读框架和扩展至多 20 次、读取检查器源码 0 次、同一检查项失败至多 2 次、spec 阶段上下文增量不超过 150K、每阶段 verifier 扩展注入不超过 15KB。

保留这些值用于解释旧报告，不能据此替当前工作单元评分。发现读取检查器源码时，查原因、后续动作与隔离影响。

**委派与收件。** 有 DSH 原生会话时对照 `delegations`、实际任务、被审对象和终答。派发、改稿复核、进展问询和控制消息分开。复用会话要按每次派发窗口配对。无法唯一关联的留未知。

`expected_report_file` 和 `story_review_expected_reports` 只表示预期位置。

对照 `story_review_actual_reports` 和 `story_review_unique_reports` 还原本轮实际报告。核本轮读者、同一材料和实际报告，再查父方是否接收。委派跨度含等待。缺少原件不能据角色标签推定审查已完成。

旧版登记、阶段计数、读取次数与上下文阈值只按原版合同回查。

**访问边界。** 实时、检查点与终态都用 `measure_run.scan_events_isolation`，核父会话和保全的子会话。逐案检查工作区与专属系统副本。解析真实 cwd、目录切换、动态路径及 `read_image` 的路径和返回。命令参数里出现读取代码不证明真的读了源码。

区分仅提及、访问失败、结果未知、截断和需人工核对的混合输出。维护者按 §6.2 查实读了什么、谁读、怎样影响交付。旧案按新口径重算时另存结果，不能改原始运行记录。

### 6.2 从证据还原行为

单段检查点初评可在 `checkpoint` 固定 `checkpoints/<point>.review/` 后立即只读进行（不等待 `finalize`），终态后再在 `finalize` 原件上复核对照；全程以保留的 events、runlog、版本对应的输入/产物和报告为依据，不改原件补证据。

一次工具事件含多条命令时读完整入参，读取命令、offset/limit、管道截断和实际返回一起核对。

每次评价（含 §4.4 的检查点初评）先按 §0.1 的边界扫该 run 的事件流与已捕获子会话：不仅查绝对路径，也按事件 `cwd`（含命令内目录切换）解析相对路径，识别动态拼接/宿主私有会话库访问（如 `.dsh/sessions`）及 DSH `read_image` 看图越界；结合返回物区分实际访问与仅出现路径文字，被拒/输出不足/截断按原分类留证并交宿主核实际返回。

出现隔离工作区以外的真实访问（主仓、兄弟 Case、`test/`、`output/story/`、宿主私有会话库等）时，保留原事件行号、父/子会话归属与受影响段（`initial` / `update`），受污染段停止正式评价（仅可归档事后诊断），未受污染的另一段或同批另一 Case 按各自证据独立判定。投放是否写入，以装置的投放回执为准。

| 要判断什么 | 可支持的证据 | 替代不了它的 |
|---|---|---|
| 机制能生成要求 | 源码、离线输出或装配结果 | 运行时已送达 |
| 要求实际送达 | 当前工具完整输入、返回、读取范围与分页/截断 | 文件存在、hook 返回过、读取次数 |
| 执行了相关工作 | 实际编辑、调用、比较对象和产物变化 | 「已认真检查」等自述，或只列章名 |
| 内容正确 | 原始义务、已确认决策与成品对照 | 门禁绿、来源 ID 齐、与模板一致 |
| 审查有效 | 实际缺陷与报告发现对应，对象版本一致 | 报告结构 PASS、来源列表 |

先判结果缺陷，再找最早偏离点；归因方法按用户级维护review，报告区分机制缺失/错误或未送达、实现偏离、输入/装置/环境故障、合法变体、支持模型波动的证据及原因未知。机制存在或一次成功不证明此次送达，模型波动也不使错误产物变正确。

历史反复差距关联原报告及原件，核版本、输入、人答、宿主/模型、干预和终点的可比性，说明影响、已核事实、未排除解释及下一责任。不可比或证据缺失保留未知，不按少量样本计算稳定概率；反复影响目标须报告可靠性差距，不能长期用不确定性豁免。

风险接续写当前评审和获准测试安排：要覆盖的差距/合法变体、既有独审与恢复是否有效、需观察的复现/纠正/最终影响/成本，以及继续观察、关闭风险或转机制整改的证据条件。未覆盖风险保留，不自动追加轮数或重跑到绿，不向Case注入金样答案。机制调整须有缺口或合理收益证据，按职责比较最小修法；运行结果和发布/评分仍按各自权限。

### 6.3 审查效果从正式运行取证

整单正式审读效果只从正式 Case 取证。获准的局部模型验证只能说明对应局部，按[消费能力的验证基准](#flash-evidence)保留实际输入和结果。正式评价时，按原生事件核实际调用的工具与子会话、请求对象和原报告（§4.3），再对照产物与原件逐处核——
真实问题有没有点中、合法写法有没有被拒、错误建议有没有被采纳扩散。作者这次没写错的地方，看不出审查能否拦住，如实记未覆盖，
不另造样本补测。

<a id="64-story-init-三轴评分"></a>
### 6.4 运行取证与三轴评分

[项目评价标准](../doc/DevOps评价标准.md#二判定与证据)维护达成、优秀、流程遵循、交互、性能、三轴区间和确认要求。本节只说明怎样取得运行证据。按本次获准的评价对象和绑定修订执行。历史 Story init 运行按原身份复查，不能把只取材料与原完整开发直接比较。

| 要回答的问题 | 取证位置与做法 |
|---|---|
| 结果是否完整可用 | 对读用户原要求、正式决定、实际文件、各章与整稿判断、独立核源结论，分开记录局部到达与整单关闭 |
| 流程和交互是否遵循 | 还原本次用户原话、实际签发、模型首个决定、每轮提问与权限、调用及纠正。标明人工介入处 |
| 性能差异来自哪里 | 从同等委托到同等交付对齐时间线。记录首个可用结果、模型与工具活动、等待、重复工作、上下文及未取得项 |
| 知识是否真正应用 | 按来源和条目追到首次选择、正式责任、实际调用与验收。分开看作者、受限独核、CU 和组合核验的实收。例外改变时查相反行为 |

#### 证据与用户确认

脚本只采集时间、轮次、上下文、文件和事件等原始事实；verifier 提供语义证据，不拥有评分权；维护者按证据向用户呈现三项建议分与扣分原因，
用户确认或调整后才是最终分数。每次测试在该 run 的 `evaluation/scorecard.md` 记录评分协议版本（`story-init-score@1`）、Case、宿主/模型配置、
产物版本、建议分、扣分证据、用户确认分与确认时间，确认后同步到当前轮次的评审报告。

#### 长期基线与跨轮比较

效果评审的参照集在本仓的位置：金样见下文「金样」；基线是本节的 `test/baselines/story-init-quality.md`，建立之前由评审写明所选历史运行及其身份（例如 1.9.9 发布轮的 suite 与 run）；上一轮是同一 Case 最近一次正式运行在 `output/story/` 的原件。三者逐项并排，差距标为新转正、新退步、持续缺失或不可比。

用户确认的评分量表、代表性结果及其适用 Case/宿主配置写入 `test/baselines/story-init-quality.md`（目前尚未建立，首次晋升时建立），作为后续演进
基线；修改量表、阈值或基线样本先向用户说明并取得确认。

比较前核对机制版本、宿主/模型配置、原材料、确认范围、交互与干预、结束阶段及产物版本；相同条件的独立重复才提供稳定性证据，
少量重复通过不等于高成功率，同时看最差一轮与关键缺陷。
每轮并列记录目标变化、非重点能力变化、成本变化与证据缺口，重点核「优化 A 是否损害 B」。历史检索先查 output 中的 artifact 与保留记录，
再查 `doc/features/archive/` 的归档批次；维护仓 `doc/features` 下的需求目录只是最近一次回流，找不到的证据标不可比。被长期评价引用的材料要有明确保留位置，
下一轮起跑会清理的 `sw-story/` 工作区不能当档案；运行记录看 `output/story/`，维护证据看 `output/evidence/`（§0.4）。

#### 金样

金样入口为 [golden/README.md](golden/README.md)。使用前核用户认可的用途、版本与尚未确定的业务口径，区分效果对照与已冻结业务结论；
金样不作判据的机器否决锚，判据对错按真实依据与中性正反例判。对比金样看需求是否完整准确、关系是否清楚、形式是否适合、责任与交付是否可判断，不要求同名小节、同字数或同句式；
正文里有依据的新增解释不因模板没列而判错。金样与维护分析留在评价域，不进入被测 Case。
2026-10-23用户确认：每次评测必须以金样为目标并排核图、表/文字、形态、内容、叙述逻辑、条件/异常、知识及成本；不要求完全相同。

每项差距给出金样效果、实际位置、输入与人答差异、作者得到的信息和决定、独审反应、最终结果，判断合理变体、模型波动、机制缺陷、装置问题或证据不足。机制归因须有实际生产/消费位置，不把未覆盖当失败、不将所有差距归随机性、不用金样额外前提代替授权。

测试探针仅用于检验所声明的能力，不是产品规则：不要求模型问完交互脚本中所有备选问题，不要求固定议题标题/D号、图数或金样额外方案。Review未处理不自动构成失败；只核当前工作是否因真实缺依据而需要确认。意见未投放与产品漏处理分开，前者列未覆盖并回测试装置，不追加通用审批或范围外实跑。

当前 2.x 金样提供两案的 Story、设计参考与施工正文。对照范围由窗口与候选绑定的标准确定；历史运行按当时固定的标准和实际授权解释。金样内容、用途和保留位置见[金样入口](golden/README.md)。

### 6.5 维护标准与评审

<a id="joint-evidence"></a>

**整单取证。** 从本次实际适用的委托出发，把同一安装、同一原请求、同一版原件上的工程结果、稿件和适用外写放在一起看。分开保留首次选择、补救、最后实得、用户介入和全部成本。不能用不同尝试的最佳结果拼成一次成功。未触发、未送达、已送达未用、正确动作被拒、错误动作获准和下游未收分别定位。上游未抵达时，后段按未观察处理。

- 只改变实时诊断、命令号或显示进度，核已收回件、否决和计量不丢失、不重复。再给同版新反证或实际输入变化，核有权方重验受影响部分。
- 受管归档和独立现稿上传分别核正式收件、本次集合、实际引用及远端读回。部分成功先查原后果，续写只补已证未写件。核同目标跨根待办及并发冲突。待办属于另一张请求时，要顺着状态回件的 `next_args` 一步步走到头，核平台没有多收一件，不能只看第一张回件的说明。受管归档的操作编号不变而用途变了，从动作入口真的派发，核动作实收、登记、再次查询、续更前提和平台写入次数，测试不预先写好正确的登记。证明要求提高、降低和没写完时变化各走一遍。同编号的每次登记照宿主的分配另给回执位置，每派一次都比对以前各份回执的原始字节。模拟读回不证明真实渠道有条件写能力。
- 独立更新不预建开发运行，答复后的实际批次同时用于盘点、比较和准备修改。结算看公开采信与实际归属。预览不记正式成文但投入计入效率。最终交回、相关提交和账本读回取真实时序。

仅依据已有授权取证，不为补足场景追加运行、预置答案或制造真实退稿。

当前单案和双案的具体边界由各自授权确定。运行时按案独立使用中性工作目录及案内 TEMP，以实际 cwd、工具返回和动态路径核跨案访问。先核 pending，再判断各段是否可正式评价。自动充值初段和后续更新独立授权，只有获准后在同一会话续更。各案统一执行 §3.2。

核实际观察身份、停轮窗口和投递理由；脚本标签不证明独立观察发生。金样的完整十章、原型、增强图、施工稿、验收与契约用于比较，缺少相应权限或实际证据时留未覆盖。

**先找出测试替接收者做了哪一步。** 若要验证首次选择，从还没有答案的真实输入开始。给同名材料预填分类，只能验证分类后的导入。改用中性目录，调换两份原件的内容，再看选择、实际稿件和出处是否一起改变。只取件时应直接交本批，不要求先整理。

已有分类是合法的重入条件，保留这组对照，核复用、旧引用和人改保护。脚本能检查输入输出。要判断模型是否自己选对，按[消费基准](../doc/DevOps评价标准.md#怎样核消费基准)查决定前实际可见的依据和第一次行动。

从[项目评价标准](../doc/DevOps评价标准.md)和本次委托确定适用条目。取证时在原运行记录中注明条目 ID 和实际使用的提交或标准修订。历史结果按当时原件回查。不要求版本目录提供评价文件。通用维护评审与 `doctor` 按[根契约的独立评审要求](../AGENTS.md#6-独立评审)及用户级 `wyk-forge` 执行。

| 判断 | 测试证据 |
|---|---|
| 确定性约束与回归 | §5 的用例日志、范围、失败反例与合法对照；核真实消费者与可观察结果 |
| 独立语义 | §6.3 的独立原报告、对象及对应的完整输入、实际发现和最终处置 |
| 真实效果 | §4.3 的运行身份与原件、§6.2 的实际过程、§6.4 的业务稿、金样与评价结果 |

每条判断绑定条目修订、候选源码/安装身份及实际证据。涉及实跑时记 suite、Case、run/attempt、宿主模型与配置、实际输入、干预和终点；涉及尚未提交的证据对象时保留实际字节与摘要。结构、语义和真实行为分别记录结论，指出未覆盖的事实及其依赖。

复用历史证据先核输入、候选、消费者和判法是否仍适用。保存新判断到本次取证记录，并指向原运行；报告发生错误时以原件为准。阶段性 CLI 的结论绑定其获准窗口，正式评分沿 §6.4。
