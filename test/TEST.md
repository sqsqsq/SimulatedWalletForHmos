# Story 并行 CLI 测试指南

本指南供维护者选择验证入口、驱动隔离 Case、保全运行原件与评价实际结果。项目维护职责和验收要求见 [AGENTS.md](../AGENTS.md)，维护方法沿 [wyk-forge](C:/Users/kangz/.agents/skills/wyk-forge/SKILL.md)。测试指南、评价标准和金样留在维护侧。

维护者按下表查协议。独立观察者只接收当前 suite 的观察任务和对应首屏（`python test/scripts/run_multi_case.py observer-brief --suite-id <ID>`，严格只读且限制 `<=150` 行），不通读本指南；见 [S07](../doc/plan/2.0.9/2026-12-08-成文审查与施工交付/04-批次-综合保全与候选验收/S07-观察者与完整回归.md)。

## 按当前任务读取

| 任务 | 最短路径 |
|---|---|
| 启动、恢复或驱动真实 Story CLI | 边界与身份（§0.1–§0.3）→ 选例与起跑（§1.1、§2）→ 观察与回复（§3.1–§3.2、§3.5）→ 收工与回流（§4.1–§4.5）；结束后按 §6 评价（细节缺省再查 §1.2/§2.1/§3.3） |
| 维护脚本或做离线验证 | §5 及本次涉及的运行分支 |
| 评估已有测试、比较历史或对照金样 | §4.3 证据、§6 |
| 制定/修改维护方案、开工核对、实现或版本评审 | 先读 §6.5、[全量评价标准](regression/extension-acceptance.md)及本版评价标准变更；按条目取得原件，再核具体实现/运行证据 |
| 定位 verifier 链路故障 | §5.1；真实 smoke 另按 §5.2 与 §0 的授权边界 |
| 排查真实稿件与审查结论不符 | §6.2 还原证据，§6.3 核审查效果 |
| 人手试用 `/story` | §1.3 |
| 决定测试现场、运行记录、维护证据放哪 | §0.4 |
| 编写或修改 Case | [cases/README.md](cases/README.md) |

命令参数与配置以当前入口及配置文件为准。

## 0. 边界与授权

### 0.1 谁在测什么

- 宿主是外层协调模型，负责测试生命周期、观测和回复；被测模型是隔离 Case 中由 CLI 启动的模型。
- 正式 Case 是组合业务场景；叙述变形只做离线检查。
- 每个 Case 正常上下文只注入自身隔离 workspace、初始任务和已发送交互，不投递 `test/`、`doc/` 维护材料、其他 Case 和历史 suite；但非沙箱运行不宣称操作系统级物理强隔离，实际访问边界以目录/Git 边界校验及实时与终态事件扫描（含 shell、文件读列与 DSH `read_image`，覆盖父会话与独立子会话）为准。一旦证实读出或列出本案授权边界之外的内容，对应段即记为受污染并退出正式评价（§6.2），其他 Case 按各自证据独立判定。
- 被测模型自己跑 gate、改产物、管阶段状态；宿主只观测和回话，也不在 demo 里跑 harness。
- Case 的 `end_at` 仅决定外层观察与停止的位置。答复依据是本次原问和独立于停点的真实业务立场。预备问答与金样的额外前提留在维护域。只换停点时，共同运行区间的业务答复、选择含义和权限保持一致。
- adapt（story-adaptation）的适配效果由用户在内网真实代码仓验证；本仓测试覆盖安装与升级机制本身。

### 0.2 非沙箱授权

CLI 测试一律以非沙箱启动（用户长期授权，每轮不必重新征求）：`start` 传 `--authorize-non-sandbox`，`plan`、`poll`、`reply`、`conclude`、
`finalize` 同样在非沙箱环境跑。驱动器要拉起并探测子进程、读写隔离 workspace、把需求产物回流到维护仓 `doc/features/`、把源码回灌进 demo。
这条只管宿主，不写进 Case prompt。宿主自身的权限层拦下某条命令时请用户放行，不改写命令绕开；绕过去的那一跑不算数。

真实 CLI 只在用户启动或明确授权时运行；重复运行与换场景按本轮方案与用户授权安排。
模型参与的验证（审查是否判对、作者是否做对、收尾是否被执行等）统一在正式 Case 里取得；维护者不另起样本诊断，也不用自己的会话或子代理代跑。

### 0.3 宿主在实跑期间是需求方 / 评审人

实跑由指定维护角色主持，按[根契约 §6](../AGENTS.md#6-独立评审)守住验收边界。主持只代理需求方和评审人。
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

每轮真实 CLI 前按[维护操作 §7](../doc/release/维护操作.md#7-候选实装与发布)同步、适配并提交同版 demo。模板按固定顺序装配，核 demo（结构、没有 `doc/features`、git 干净、记下提交）→ 复制 demo（排除 `doc/features`、Framework 活动状态、
`oh_modules`、`build`、`.hvigor`、`__pycache__` 等运行态，业务模块自己的单测目录照常带上）→ 换上被测 Framework：按
[`test/config/framework-under-test.json`](config/framework-under-test.json) 从维护仓 Git 的固定集成提交按 framework_path 取同一源码候选的子树原始字节（当前保持零本地补丁 `local_patch: null`，核树 OID 与发布清单，
只留 harness 依赖、锁文件、运行报告与状态等运行态，依赖声明变了就停），在干净进程环境里跑原生 UPDATE 物化已配置的官方 `materialized_adapters`（含官方 `deepseek-harness`） → [核对模板中的已装候选](scripts/run_multi_case.py#L588)。将模板 `doc/extensions/` 与已提交 demo 对照，核 DevOps 插件清单、`base/` 文件集及内容与开发源一致（文本统一 LF，其他按原字节），再核 demo 适配、模板适配状态及宿主入口。最后核 demo 提交与干净状态未变。真实 CLI 遇到差异会停止，须先按[维护操作 §3](../doc/release/维护操作.md#3-维护者本地安装与适配接续入口)同步候选。仅离线装配可用 `offline_dev_source` 在临时模板重装开发源。任一步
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

人手试用在从 demo 复制出的隔离副本里做，用 demo 已装的扩展；记录当前是 CLI 候选提交或正式发布提交。bootstrap 装好本地需求系统、验证链路，
再按模板的复制规则把 demo 复制到系统临时目录的 `sw-story-trial/<时间>`，回执给出路径：

```powershell
python test/scripts/bootstrap_local_story.py --verify AR90006     # 单据装到 test/requirement-system，临时目录验证链路，建试用副本
$env:STORY_REQUIREMENT_SYSTEM_DIR = "<回执里的 system_dir>"
cd "<回执里的 trial_root>"                                         # 在副本根下起 CLI 会话，说 /story init <单号>
```

产物只落在副本的 `doc/features/`，用完自己删；不设这个变量时，副本里的替身对接层报「需求系统不可达」。开发版的试跑走 §1.2 的模板装配。
正式 CLI 测试不用它，每个 Case 用自己的隔离系统快照。

## 2. 起跑

正式测试统一使用 `test/scripts/run_multi_case.py`，只跑一个 Case 也一样，不直接运行 `run_case.py`。以下都在非沙箱环境执行（§0.2）：

```powershell
python test/scripts/run_multi_case.py plan --all --jobs <实际Case数>
python test/scripts/run_multi_case.py start --all --jobs <实际Case数> `
  --suite-id story-suite-20260822-140000 --authorize-non-sandbox
python test/scripts/run_multi_case.py poll --suite-id story-suite-20260822-140000 --wait-sec 0
```

`plan` 只读确认选中的 Case、feature、目标阶段；`start` 起跑并返回 `next_action=poll_after_interval`、`next_interval_sec=15`。宿主随即创建绑定
suite-id 的 heartbeat（§3.5），启动回合可以结束，之后由定时唤醒驱动。`status` 只做只读诊断：不消费事件、不回复、不计观测，不能替代 `poll`；它的 `runs` 给出每个 Case 当前运行目录，以及每一轮 CLI 会话的回合、runtime 目录、session 与状态（由 `live.jsonl` 的 `cli_run_started` 对上 `cli-runtime/<id>/run.json`，对不上如实标出）。不给 `--suite-id` 时套件名是 `story-suite-YYYYMMDD-HHMMSS`，同秒已有就加两位递增后缀。

阶段性真实 CLI 同样走此入口。按本次方案核定候选、冻结 demo 身份，并取得用户单独的运行窗口。由对应批次方案维护 Case、终点、次数、观察项和后续处置。2.0.9 第四需求的唯一一次单案窗口见[第 01 批方案](../doc/plan/2.0.9/2026-12-11-DevOps执行架构与全量能力重构/01-批次-取材与共同设计定稿/00-批次方案.md)。结果按窗口取证，正式里程碑和评分使用各自获准的运行。

Case 严格顺序启动：前一个取得有效 run-id、worker/lease 和活动状态后才启动下一个，启动后的 worker 并行运行。启动失败时检查活动指针、run、
worker、lease、workspace 和原始输出，最多恢复重试 3 次；仍失败则保留完整事实并继续启动其余 Case。启动重试与租约判的是进程起没起来、
还在不在，不是进度快慢。不套外层 timeout 或输出截断管道。

### 2.1 CLI 配置组与单 Case 故障重跑

CLI 宿主按 `config/test.yaml > cli.configurations` 的顺序选，配置条目以该文件为准。配置组只处理 CLI 基础设施失败；材料交付、范围拍板、
关卡回复与 `conclude` 仍由宿主按 §3.2、§4.2 判断，切换配置不自动作答。

| 失败 | 识别 | 当前 Case | 其他 Case |
|---|---|---|---|
| 内容审查 400 | 只认 `DataInspectionFailed` / `Output data may contain inappropriate content` 等明确签名；裸 400 不算 | 保存失败 attempt，同一配置从干净基线重跑一次；再次命中则终态 `content_policy_rejected` | 不停、不重跑 |
| 鉴权 401 | `auth_required`（401 / unauthorized / invalid api key） | 该配置在本 suite 熔断，从干净基线切下一配置；全部耗尽则终态 `cli_config_exhausted` | 已运行的不强杀；后续 attempt 跳过已熔断配置 |

「干净基线」同时重建该 Case 的隔离 workspace、需求系统快照、补料投放状态、交互规划游标和阶段观测游标；失败 attempt 的 artifact、事件、
原始输出与记录保留在本 suite。重跑是原 suite 内的单 Case attempt，回到相同业务起点后仍等宿主逐关回复。`poll` 快照展示 attempt、
`cli_config_id`、`failure_kind` 与配置健康状态，宿主不用手工执行重跑。

配置组里有 dsh 时，`start` 在 suite 根写一份 `cli-registry.json`：只含 dsh 一项，启动与续跑都在 `--profile` 后插入同一 runner 侧路径
`--patch <仓根>/test/config/dsh-interactive.patch.yml`（仅禁用 `tool-goal` 以维持 interactive 边界，不修改用户 profile，也不物化进 demo/template），各 Case 的 cwd 仍是自己的工程，其余宿主照用中央 `tools/cli/config/clis.json`。
该补丁文件缺失时 `start` 在任何 Case 起跑前停下；DSH 宿主的适配器身份由官方 `deepseek-harness` adapter 承接。

## 3. 观察与回复

### 3.1 一次 poll

一次 `poll --wait-sec 0` 是完整事务：读取 suite 全部 Case，并行消费所有非终态 Case 的新事件、模型输出、阶段和状态，把每个真实
`awaiting_reply` 连同「这一关按规划本该表达什么」交给宿主，最后统一计算稳定状态。poll 自身不等待，等待只来自定时器。

阶段不按模型回复文本猜，也不看目录出现没有：从需求流程契约与 worker 每回合发布的原生终点观测（`closure`）推出，依次是 `story`（成文登记之前）、
`design_handoff`（施工单位还没全部可施工）、各原生阶段（所有活动施工单位里最早还没闭环的那个）。`current_phase` 是当前阶段，
`highest_phase_reached` 是本轮到过的最远阶段、不回退（`last_phase` 与 `current_phase` 同值），需求首次成文登记时写入 `story_done_at`。

每次返回 `suite_terminal`、`selected_case_count`、`host_policy`、动态 `cases`、`interactions`、`adaptive_reply_requests`、`automation_stability`、`next_action`
（`poll_after_interval` / `reply_then_poll` / `finalize`）、`progress_changed`、`changes` 与 `next_interval_sec`。每个 Case 条目同时给出当前 `run_id`、`segment`（`initial` / `update`）、`session_id`、聚合终点 `closure`、实时隔离扫描 `isolation`、已固定检查点与派生动作 `action`（`answer_question` / `fetch_full_prompt` / `capture_checkpoint` / `await_initial_review` / `conclude_normal` / `preserve_contaminated` / `wait_progress` / `terminal`）。只有 `poll_suite` 推进游标并登记观测，`poll` 与 `watch` 共用这次更新；正式驱动同一时刻只开一个 suite 观察入口。

### 3.2 每一关由宿主回答

**业务答复与观察分开。** 所有 Case 中性推进。按原问、实际立场、投递理由、实投和产品接收逐项核。用户主动提出的真实业务限制仍有效。若某项答法仅为达到测试终点而设，即使写入预备立场、改为编号或被产品成功登记，也属于测试干预。保留实际输入，受影响的行为和耗时仅供诊断。阶段选择、工程工序、文件清单和停止位置均不得从观察目标反推。

装置不自动应答。宿主遵循固定原则：**按本案已经给出的事实与权限回答当前问题。技术安排由研发依实际工作决定。需要新增业务决定时说明缺少哪一项依据。** `interaction-script.yaml` 记的是需求方在每一关的**立场**和该交出的材料，并按 `segment: update`（缺省 `initial`）隔离初段与续更段立场，宿主按当时情境用自己的话说出那个意思；逐字照抄会在关卡漂移时把后面的话提前送进前面的关卡。独立观察者首屏固定要求：**先核当前回合完整原话。只答本案原件授权你决定的业务事项，依据同一项真实立场答复。技术取舍交研发执行者。当前没有需业务方决定的问题且仍有获准待办时，经外层入口续行。停测由外层按已获准窗口办理。原件不全时先取原件，将未核实事项保留为未知。** 仅当显式持有独立观察者首屏/上下文时才记录 `observer_neutral`；无独立观察者会话时留空观察者会话身份并归因宿主。每一关三步：

1. 读 `adaptive_reply_requests[]`：worker 按真实事件顺序收齐本轮全部助手 `text` 片段并去重 DSH 整段重放（不按 4000 字截断），原文写进 `prompts/turn-<n>.txt`（`prompt_ref`）并透传 `model_prompt`、`prompt_complete`、`prompt_source`；`question` 只是前 1200 字摘要（`question_truncated` 为真时作答前必读完整全文）。`prompt_complete` 为假（源事件截断且无法从 `cli-runtime` 或父原生会话恢复唯一全文）时，装置拒绝答复与投料，先核原件再继续；合成技术待办单列 `synthetic_notice`，不冒充业务原问。`run_id` 与 `turn` 是这一问的身份，回话原样带回；同时 `poll` 运行纯 Node 5 秒只读探针（`story-cli status --json`）核结构化 `(question, basis)`，分别按 `(segment, question, basis)` 与 `(run_id, segment, turn)` 去重，离开等待态或结构化关卡失效时清窗留史。`candidate_steps` 列出**当前段（`initial` 或实际进入的 `update`）**、等待类型一致且还没答过的全部规划条目，每项有 `id / text / deliver / expected_kind / expected_phase / expected_turn / segment / phase_ready`：`expected_phase`、`expected_turn` 与 `phase_ready` 只作软提示展示，不作候选过滤或硬拒条件；是不是这一问、立场等不等价由宿主读完整问题判断。
   `planned_*` 是首个候选的派生展示，没有候选时为空并在 `plan_note` 写明，按 `answered` 只答所问；`script_cursor` 是第一个未答条目的位置；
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
- 材料关卡：模型第一次停在材料关卡，就把该 Case `supplements/` 里 `on_request` 的补料全部 `--deliver` 进收件箱，再只回表示「已放入」的编号；
  之后再问，回表示「材料就这些」的编号。人手上的材料一次交齐，不按模型点名挑着给，也不描述文件里有什么。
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

`prompt_complete` 为真时，`model_prompt`（及 `prompts/turn-<n>.txt`）即是本轮完整原文（`prompt_source` 为 `cli_text_events` / `cli_runtime_events_recovered` / `native_session_recovered`）。当 `prompt_complete` 为假（模型没发 `text` 事件，或事件带 `source_truncated: true` 且 `cli-runtime` 与原生父会话里都找不到唯一完整正文）时，Case 动作会标为 `fetch_full_prompt` 且 `reply` 被拒：先核该 run 的 `events.jsonl`、`cli-runtime/<runtime-id>/events.jsonl` 或原生父会话原件，拿不到原话时不答、不同意、不投料；只有原件证实本轮确无实问时才允许 `neutral`。

### 3.4 关卡漂移：换回法，不换话术

模型少停或多停一关时，脚本后面的话与阶段对不上，落成 `interaction_phase_mismatch`。用那一关本该说的话以 adaptive 方式回，话术与 `segment` 边界保持不变（`expected_phase` 与 `expected_turn` 仅为软提示，不作为筛选或门控硬拒条件），这个 Case 才观测的是同一件事。

### 3.5 heartbeat 与 watch

唤醒方式二选一：宿主工具有定时唤醒时用 heartbeat；没有时用 `watch` 在后台敲门，退出后宿主处理完再重起。同一时刻只保留一个活动观察入口，避免并发写覆盖 `suite.json`。

heartbeat 绑定 suite-id，每次唤醒只执行一次 `poll --wait-sec 0`：

- 按返回的 `next_interval_sec` 更新同一个 heartbeat，不创建第二个任务。poll 在全部 Case 连续两轮稳定处于需求成文登记之后时给 120 秒，
  有可执行动作、阶段回退或状态异常时回到 15 秒。
- `next_action=reply_then_poll`：先逐案核 `case_action`（遇到 `preserve_contaminated` / `review_pending_host_check` 先按 `resolve-isolation` 处置，不跳过直接答复），再按 §3.2 当轮回复并立即再 poll；`finalize`：执行 §4.5 回灌、输出逐 Case 汇总并暂停 heartbeat。
- 命令失败时诊断并重试一次，仍失败则保持 15 秒并报告。
- 只在 suite 终态、装置或 CLI 故障、需要用户拍板时向用户说话。

`watch` 是敲门器，按间隔委托一次零等待 `poll` 并把结果存到 `output/story/<suite>/host/last-poll.json`，仅在 `suite_terminal`、存在可执行逐案动作（`answer_question` / `fetch_full_prompt` / `capture_checkpoint` / `ready_for_update` / `conclude_normal` / `preserve_contaminated` / `review_pending_host_check`）或 poll 连续失败三次时退出并打印原因。已固定初段快照且保活等待评审的 Case（`action: await_initial_review`）**不触发** `watch` 退出，避免阻断或干扰同批另一 Case 的正常提问；`watch` 也不按静默时长自动停止或重跑。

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

测试观察终点来自 `case.yaml` 的 `end_at: {kind, phase?, delivery?}`，一个 Case 一行；`cases/` 属被测输入，改它单独记一笔账。`--end-at`
（`story` / `story:submitted` / `blueprint` / `design_handoff` / `phase:<阶段>`）是命令行 override，记在 suite 记录的 `requested_end_at`，
实际终点记 `effective_end_at`，`end_at` 字段始终回显 `case.yaml` 原值。`phase` 只在 `kind: phase` 时写；`delivery` 只在 `kind: story` 时写，
Case 里必须写明 `local` 或 `submitted`，命令行的 `story` 简写取 `local`。

| kind | 到达的判据（`test/scripts/end_target.py`，只读原生对象） |
|---|---|
| `story` | 需求已登记成文，`story-cli.mjs check --deliver --json` 只读确认当前本地交付与既有独审结论有效；驱动器另经只读 `story-cli status --json` 采集 `product_status` / `publish_state` / `product_work_remaining`（不可得时显式标 `unknown`）。`delivery: submitted` 核产品 `publish_state` 与独立远端回读比对（不一致即标失配；缺新投影或未核实时报未核实/缺失，不伪造授权）。附件要求取有效取材回执，缺少可信声明时报告缺证 |
| `blueprint` | 蓝图已准入，评审投影与这一版有效；不创建 Story、不要求施工单位 |
| `design_handoff` | 蓝图已准入，至少一个活动施工单位，且每个都被原生判为可施工；不要求施工 |
| `phase` | 观察各活动 CU 到指定阶段的实际执行、有效复用或不适用证据。Story 起手还核业务交付。当前请求确需正文时核同件签发；不因 Case 想观察 Plan 就推断两份文件、强制执行链或授权改写。测试想观察的内容未出现要列未覆盖，不得算通过。 |

蓝图取需求流程契约里的设计关联；直接走 Framework 的 Case 在 `case.yaml` 显式写 `blueprint_id`。有一个施工单位没到，整单就没到。
`end_at` 限定驱动器的观察范围，实际核对的 gate 取自已授权工作（需求交付门，加每个施工单位每个负责阶段的 `harness_<阶段>@<施工单位>`）。
自动 Case（`interactive: false`）到达终点后装置自己停；未到终点而确有用户提前停止授权或外部确阻时，必须显式带 `--early-end-ref` 原件有据早停 `conclude`（§4.2），逐 Case 生效。判断是否“已核干净”（能否回流、续更或进入正式评分）必须同时满足 `isolation.contaminated == false`（含无同 run 宿主确认污染登记）与 `pending_host_check_count == 0`（或当前事件集已由宿主经 `resolve-isolation --disposition clear_pending` 核清）；宿主经 `resolve-isolation --disposition confirm_contaminated` / `acknowledge_contaminated` 确认污染后，该裁定在同一 run 后续正常刷新中持续生效，禁止新回复、禁止续更且无正式评分资格。

交互 Case（`interactive: true`）在第一检查点（`awaiting_kind: initial_checkpoint`）保全现场，最后一问见 `pending_question`。
只有当前问题独立于测试停点、确属本段需求且立场及许可明确时才作业务答复。产品已有真实交付决定时只按原件记录，普通问答省略交付标注。既有 Case 中仅为终点预设的技术阶段、送审或覆盖答法退出当前验收，原记录仅用于追溯。
本段没有待办或已按实际请求完成时，按 §4.2 办理 `conclude`。能否报告观察目标到达取决于实际结果。操作条件不成立时按真实状态留证。送审、额外附件和覆盖的许可各自按本次请求核实。
用户仍在选择时不提前收工为已送审。没配 `after_initial: update` 的 Case 在这里没有第二段，`resume-update` 被拒、不投 update 输入；配了的按 §4.4。
到目标却没拿到 session 时本段续不了，终态 `cli_session_lost`，不报完成、不另起 run。

### 4.2 何时 `conclude`

装置只报两层分离的事实——**实际业务待办**与**观察覆盖位置**，收不收工由宿主判定。每次 `poll` 的 Case 条目里有 `closure`：

| 字段 | 说的是 |
|---|---|
| `product_work_remaining` / `product_status` | **先算业务**：实际业务是否仍有待办（`has_remaining: true/false/null`，来自 Story `evaluateStatus.work_remaining` 或原生逐件/请求闭合），与 `end_at` 观察停点解耦；换 `end_at` 不改变产品待办、可行动作与续行资格 |
| `end_at` / `target_closed` | **再算覆盖**：观察停点是否已到（按 §4.1 在同一份业务事实之上切片判 `reached` 与 `target_missing`）；`target_closed = true` 只说明观察停点已覆盖，**不代表产品已无待办** |
| `target_missing` | 差什么：交付门的原话、蓝图准入与投影、缺施工单位或设计判定、执行范围没冻结、某施工单位某阶段的完成证据、质量结论、物证新鲜度或承接证据 |
| `blueprint_id` / `units` | 需求关联的蓝图；逐施工单位的身份、设计判定与各负责阶段的结论（`closed` / `reused` / `not_applicable` / `not_in_scope` / `open`）及原生事实 |
| `story_registered` / `reading` | 需求成文登记过没有；独立本地阅读资格与完整性（`complete` / `not_applicable` / `incomplete`） |
| `beyond_target_evidence` | 诊断：终点之后的阶段目录里看得到文件（`<阶段>@<施工单位>`），不认完成 |

| 实际状态 | 当前动作与结论 |
|---|---|
| Story 本地已登记或 Plan 已签，产品仍有可做业务工作 | `target_closed` 只说明观察已到。在自然静止窗口按原条件固定 `checkpoint`（`target_closed` 仅作停测覆盖条件，不作为业务完结）。有同窗快照与排队操作保护；命中已获准观察停测条件时先保全并经 `observation_stop` 停测，禁止同窗先投中性催办或代答；否则继续本案合法任务 |
| 已到观察位置，仍有真正业务待答 | 不要求业务方为停测作决定。若按获准停测，未答事项仍在；若继续，仅按本案既有立场回答原问。到达位置不能替代已授权的续更或补料覆盖 |
| 没有实际业务待办（`product_work_remaining = false`）、阅读完整且无待续更授权 | 允许正常 `conclude`（含已核准送审/完整交付）。若观察停点覆盖本身缺失仍报 `target_missing`（不代签 Plan）；真实外部阻断走 `external_blocker` 有据早停 |
| 产品状态、真实工作剩余或授权原件无法取得（`unknown`） | 报未知并点名缺的对象，不能正常签完，也不能因缺事实擅自扩大发问或授权 |

`conclude` 仅支持严格 JSON 原件的 `--early-end-ref` 与固定四类 `--stop-kind`：

- `observation_stop`：按已获准观察窗口停测（保留产品未完成待办），**必须**先在自然停轮固定同窗 `checkpoint`（`run_id` / `segment` / `turn` / `awaiting_kind` / 完整 `closure` 与摘要均须匹配，且入队与 worker 消费都必须携带非空一致的 `checkpoint_point`、`checkpoint_digest`、`review_manifest_sha256` 且无已排队回复/续跑/其他写入者）。
- `user_early_stop`：用户明确要求提前结束本案。
- `external_blocker`：真实外部环境/前置阻断且无法在当前运行继续。
- `abort_update`：用户在已获准待续更状态下明确放弃后续更新。

`--early-end-ref` JSON 规范（拒绝 YAML frontmatter、`kind`/`case`/`suite` 别名及散文猜测；原件必须位于被测工作区、`demo/` 与开发仓源码外，通常放在 `output/evidence/<题>/`）：

- 公共必填字段：`stop_kind`、`suite_id`、`case_id`、`segment`、`message`（用户原始指令原文）、`timestamp`、`source`（来源定位）；存在活跃 `run_id` / `turn` 时核对一致。
- `observation_stop` 额外必填：`end_at`（标准 `end_at` 对象）与布尔 `allow_beyond`；入队与 worker 消费时比较获准目标与实际窗口。若 `end_at` 落在编码前且 `allow_beyond: false`，不得仅凭目标目录没有编码文件证明未启动，必须从原生执行/调用事件证明编码从未在同一调用或后续轮次启动，否则拒绝 `observation_stop` 签名。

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

非终态 `story_gate` 经 5 秒纯 Node 状态探针与完整原话确认为无真问且产品仍有可做工作时，同一 `(run_id, segment, turn)` 窗口先去重（重复投送不累加计数也不重置计数），至多入队一次有界中性催办；跨轮仅认**同一责任对象**的有方向实质解阻/收件（如阻塞消除恢复 `ready`/`constructable`、同 CU 同义务从开项转为 `closed` 或有效 `reused`、新收审查结论、同一发布件首次读回、真实业务问题获答并已接收）才重置连续无进展计数（禁止用任意文件遍历、`ready -> blocked`、新增阻断、仅 `target_closed` 翻真、状态同义改写、阶段数变化或未收首答重置；两类变化并存时指认实际推进对象且不掩盖新增阻断）。连续两个无实质进展新停轮后，第 3 个无问无进展停轮派生 `case_action: stalled_no_question` 并停报维护者（保留三轮窗口与摘要）；模型在一轮里陷入循环、无法核真问/进展或长时间无产出（`events_idle_sec` / `stalled`）时，同样按故障向用户报告现象与依据，由用户决定处置（宿主不自行获得停测权限）：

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
| 内容审查第二次拒绝 | `content_policy_rejected` | 1 | 同配置重跑额度耗尽（§2.1） |
| 配置组全部鉴权失败 | `cli_config_exhausted` | 1 | 本 suite 无可用 CLI 配置（§2.1） |
| 用户要求 `stop`（整个 suite） | `stopped` | — | 强停，门禁未跑 |
| 装置漏跑 gate，或 story 门禁没跑成（检查进程没起来、没有自己的结论） | `harness_incomplete` | 2 | 装置的账；原因记在 `gate_diagnostics.json` 该项 `status: not_run` |
| 检查器给出不通过结论 | `gate_failed` | 1 | 被测对象的账 |
| 进程真的不在了 | `worker_lost` | — | 进程丢失 |

story 门禁按产品的阶段顺序跑：先派发 `pre_phase` 的视图钩子把 story 放回正式形态（Mermaid 按源、阅读槽置空），再跑 spec 门禁——
本地阅读图展开时直接读，会读到与登记不同的那一份。`gate_diagnostics.json` 里四种情形分开记：没到达的阶段 `skipped`、检查没跑成 `not_run`、
已闭环只读复核 `pass`（`source: existing_summary`）、harness 自己的结论；完整输出在对应的 `gate_*.log`。

**本域不设时限与轮次上限**：`soft_timeout` / `hard_timeout` / `phase_hard_timeout` / `max_turns` / `reply_wait_sec` 写进配置会被
`run_case.py` 启动即拒绝。worker 停在 `awaiting_reply` 会一直等，每 5 分钟发一条 `awaiting_reply_stale` 事件、Case 条目带 `waited_sec`，
出口只有宿主回话或 `conclude`。出现 `timed_out` 说明有人把时限重新引进来了。

权威状态只来自 `state.json` 和运行事件；同仓多个会话并存时，状态归属以本会话实际执行命令的 transcript 与状态写入事件为证据。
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
| 8 | 全部终态后 `finalize --promote` | 实际续跑过第二段，终态文档落到 `<需求编号>-update`，第一段那份不被覆盖；只跑了第一段则回原编号，`promotion-manifest.json` 的 `segment` / `partial` 说明是哪一段、走没走到检查点。终态文档取本 run 固定的 `artifact/`，`terminal` 记它的依赖清单；没有固定终态（如 worker 丢失）时回流工作区里的需求目录并标 `terminal: incomplete` |

| `update_inputs` 的 `kind` | 投到哪 | 模拟的是 |
|---|---|---|
| `local_material` | 需求目录的收件箱 | 人手上的新版文档 |
| `system` | 需求系统里那张单（`destination` 指文件） | 上游正文或评审回稿被更新，update 取上游时取回 |
| `review_human_zone` | 宿主指定的那条 D 议题的人工区 | 评审人表态；静态意见只写结论与意见，见下 |

**历史双件 Case 专用（仅限本次实际启用 update、沿用历史双件且显式声明 `review_human_zone` 的 Case）**：2.0.5 的 auto-topup 按已启用的本地材料/系统回流投放；car-key-sharing 里此项为未启用的备料，不投第二段。以下是旧载体协议：宿主读第一检查点那份 Review，按语义为每条静态意见选它真实对应的 D 议题，写一份 UTF-8 YAML 非空列表，每项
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

全部 Case 终态后执行：

```powershell
python test/scripts/run_multi_case.py finalize `
  --suite-id story-suite-20260822-140000 --promote
```

- Case 已终态且 workspace 存在就回灌；成功或失败 Case 的 `doc/features/<feature>` 都独立复制到维护仓 `doc/features/`（实际续跑过第二段的
  终态另名 `<feature>-update`，回流身份按实际走到的段落定，不按计划的 `after_initial` 推断），目标已存在时仅内容完全相同视为已回灌，否则保留双方并记录冲突。检查点与 finalize 各把工作区全局 `doc/usage.json` 原字节留到该运行的 `usage/<point>/`，缺失记 missing、已固定的不覆盖。finalize 还把 dsh 原生会话原件（父会话按记录的 session_id，子会话按父会话登记的 childId）复制到 `native-sessions/`。缺失、多候选、复制失败记在 manifest 的 `not_captured`，解不出、头部 id/cwd 或 parentSession 不符记在该会话的 `problems`（父会话头部不符时不采它登记的子会话），任一项都让 `status` 为 `incomplete`：拷到文件不等于取得本次可信原件，已复制的原字节照留；dsh 的 JSON 流会截断长字符串，事件里的 `source_truncated` 标出哪些记录不完整，原样核对以会话原件为准。
- 源码回灌保护（默认只存差异、不碰 demo 源码）：Story / Blueprint / Spec / Plan 终点，以及失败、未闭环、强停或隔离受污染的运行，即使工作区修改了业务源码，也**禁止**触碰 `demo/` 源码，只把差异保留到 `source-diff/files/` 并在 `promotion-manifest.json` 写明阻断原因，同批文档回流不受影响。只有终态干净达成（`finished` + `target_closed`）、隔离干净、终点在 `coding` 及之后阶段、且显式提供绑定同一 `suite_id / case / run_id` 的 `--source-promotion-ref <授权原件>`（可重复）的 Case，才进入按文件的三方检查（目标仍等于 suite 基线时写入，已等于该 Case 结果时记幂等完成，同时不同于两者时保留人工修改并记冲突；删除只记录不执行）。终态成功、`--promote` 或 `--end-at` 本身不授予源码写回权。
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

同一对象已就绪的独立节点一次传给 `affected`，需要的独立通道用同次 `--lane`。手选整文件、同类和具体方法重叠时保覆盖它们的目标。显式选例、按影响升级、完整交回分别按表执行，不能缩减里程碑覆盖。按改动选例时，省略基线取当前工作树，给 `--base` 则选该提交到 HEAD。精确目标按已知独立组数收窄 worker，其余沿原上限 8。保留真实状态前后关系、类夹具、共享装配和内存错峰。

**用实际回执决定复验。** 交回引用原 `summary.json`，核选择范围、执行节点、未映射项和最慢 worker，按[用时预算](tests/README.md#用时预算)查同一 worker 内长类集中与重复准备。缺映射先核独有价值，再补映射或合流，不能以登记本身证明有效。一次失败只复现真实失败节点，修复后将直接受影响的同版验证一次合跑。已通过的入口仅在受测输入、共享依赖、装配或所需断言发生变化，或确需完整验收时重跑。只有一个独立组、诊断、资源限制和中止恢复均可按实际条件单跑，交代原因。保留原始失败回执，临时探针只回答现有流程取不到的事实。实际 CLI 仍按 §1–2 授权。

**手选验证的实际范围。** `affected` 在装配前读取[步骤归属](../doc/release/维护操作.md#41-先看职责再解释差额)和已有回执。对当前在途交付源命中的步骤，相关整文件、类、组合和重通道要有同一交付源、环境与有效输入上的真实首节点通过记录。遗漏首节点、加 `-k` 或换附加通道都不能代替记录。缺项返回一次可并行提交的精确命令。已明确无关的测试、单个精确方法及轻量静态检查仍可直接排查。多步首节点可同跑。最新实际失败优先。配置重复或首节点文件缺失时由维护设计者修正，估算差额不阻止执行。

**自动控制复验成本。** 同一手选组合的失败能归到实际节点，其他通道通过且仅失败方法体改变或输入未变时，先复验失败方法，改过的方法覆盖其参数变体。修正后连续出现三个不同故障时，未修正的相关重试在装配前停下。按回执查最初失败位置、对象和夹具，修过的失败方法可以先局部验证，真正的共享输入变化按新范围验证。若须修改原设计或判断失败原因有分歧，按原质疑流程交回。无关工作继续。

同一候选、工作树、环境与组合中，若 pytest 失败而 `failure-modes` 已实跑通过，仅测试模块改变或无变化时，可自动延后该重通道。M16 也读测试源码，旧通过仅是延后依据，不计本次通过。局部通过后再走原组合。产品或共享输入改变、通道自己失败、原件不足以证明可延后时，仍执行必要通道。

`selection.retry` 记录原请求、实际处置与依据，`--repeat-reason` 只留文字。装配前拦截或局部通过返回 2，实际失败按失败结果。核本次 `steps` 和 `requested_coverage_complete`，未覆盖原请求不能签完整通过。测试期间身份变化的回执不用于后续自动复用。按改动选例、full 和 handback 的完整验证不缩减。

每步日志及 `summary.json` 在 `output/verify/<时刻>-<场景>/`。报告按实际选择范围记收集、通过、失败、跳过、未执行、准备和墙钟，保留失败步骤退出码。定向、full、handback 与第二装配分别记录，重叠时段按墙钟计。离线用时目标按本次有效方案，例如 2.0.9 第四需求的[约五分钟理想目标](../doc/plan/2.0.9/2026-12-11-DevOps执行架构与全量能力重构/03-全量验收与测试裁定.md)。测试因内存紧张或后台回收中止时按[根契约 §5](../AGENTS.md#5-预算与测试)重跑并保留原件。 [预算早期差分](../doc/release/维护操作.md#41-先看职责再解释差额)不会触发另一次测试。

按[用例构建标准](tests/README.md#用例构建标准)保留真实消费者能分辨的结果与合法变体。同一后果优先合流，旧需求退场时删除独有旧断言，新增或增强须说明原先无法揭露的故障并遵守用户授权。共用装配模板或安装包的用例只读共享前态，进入写入动作前复制所需状态。用例编写、pytest 缓存和慢用例排障见[离线测试说明](tests/README.md)。Node 进程内宿主的形态与环境还原覆盖见 [test_node_host.py](tests/test_node_host.py)；排查真实进程差异用 `STORY_TEST_NODE_HOST=0`，需导出实际调用原件时设 `STORY_TEST_NODE_HOST_LOG=<目录>`。

### 5.1 宿主桥与原生阶段核验通道（OpenCode / DSH）

Framework 的 `harness-runner.ts --execute-verifier --phase <阶段> --feature <Feature id>` 承担原生阶段核验。装配身份取 [Framework pin](config/framework-under-test.json)，DSH 经官方 `deepseek-harness` adapter 物化，运行侧加载测试专用 interactive 配置（§2.1）。核固定发布树、原生入口与物化证据时选用：

```powershell
python test/scripts/verify.py affected test/tests/test_verifier_chain_in_workspace.py
python test/scripts/verify.py assembly
```

核 Framework 自己的 adapter 清单时，在 `demo/framework/harness` 下运行 `npx ts-node scripts/check-adapter-catalog-consistency.ts --framework-root <仓根>\demo\framework`。Story 独立读审、蓝图独立质询和知识独审的实际行为分别从各自报告与已授权的运行取证（§6.3）。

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

作者入口从[扩展清单](../extensions/devops/manifest.yaml)的阶段绑定追到 `base/hooks/<阶段>/author.md`。核原生阶段输入、正式作者任务与义务的实际消费可用 `python test/scripts/verify.py affected test/tests/test_knowledge_task.py`。在已物化的隔离工程手工定位知识任务时，按当前阶段作者页选择参数；工程内入口为 `doc/extensions/devops/base/hooks/shared/knowledge-task.mjs`。记录读到的任务与实际生效窗口。

### 5.4 失效形态全量回归

`check_failure_modes.py` 读取 `regression/failure-modes.yaml`。先排除 retired，再按责任区分脚本与委派。委派项核批准及承接证据，不以脚本通过计。`--list` 仅供列举。脚本承担的活跃项按适用条件核以下两段。

| 段 | 对象 | 判据 |
|---|---|---|
| 夹具自检 | 条目指定的好坏夹具或内置 `self_check` | 反夹具必 FAIL、正夹具必 PASS；不过即 checker 本身失效 |
| 真实目标 | 机制层源码扫描读 `extensions`（开发源）；执行器与产物层读 `--project-root` 给的模板及其中 `--feature` 指定的新产物 | `status: fixed` 的形态一条不许命中 |

`status: pending_capability` 报 SKIP；`retired` 须带 `reason` + `approved_by`。`--historical` 是观察档：对维护仓 `doc/features/` 下的需求目录与
`doc/features/archive/` 每个归档批次下的需求目录跑产物类 checker（报告用相对回流根的路径区分同编号），检出是预期结果，不参与 PASS/FAIL。

### 5.5 维护不变量的机械回归

| 不变量（AGENTS §3） | 台账形态 |
|---|---|
| 机制层零测试特征 | M02（从 Case 目录动态提取单号与业务词） |
| 两层一桥（机制层对目标仓零强依赖） | M01（写死域前缀与知识标识）、M03（架构层名）、M04（绝对路径、来源仓与外部工程路径） |
| 引用必须真实存在 | M17（查无此物的死判据） |
| 正向实现，不打补丁 | M16（死代码、静默降级、待办标记） |
| 知识不含维护信息，定位只写一处 | M18（facts 引规约编号、知识指向机制、规约带源码路径、阶段矩阵；经真实 `selfCheck`） |

维护历史混进交付面（实测数字、轮次与批次故事）还没有台账形态，提交前人工扫一次：

```powershell
rg -n '实测[^。]{0,40}[0-9]|首跑 [0-9]|批次 *[0-9]|上一轮那|F[0-9]+ (首版|实测)' extensions -g '!extensions/knowledge/**'
```

扫描面含 Markdown、提示词、注释、docstring 与合同说明，它们都会进入消费模型上下文。机械回归未命中不证明语义通用或架构合理，
仍按 AGENTS §3「机制层零测试特征」做过拟合与职责审视。

## 6. 评价

### 6.1 实跑度量

跑完一轮后，`measure_run.py` 从 `events.jsonl` 读出以下各项；它只报数，达标与否由人看着数字判断，数字不进写作命令或 PASS 条件：

```powershell
python test/scripts/measure_run.py output/story/<suite>/cases/<case>/<run>
python test/scripts/measure_run.py <同上> --json      # 需要机器读时
```

| # | 指标 | 参照目标 |
|---|---|---|
| 1 | 门禁回环时间占比 | < 15% |
| 2 | 作者读 `framework/**` + `doc/extensions/**` | ≤ 20 次/阶段 |
| 3 | 读 checker 源码 | 0 |
| 4 | 同一 check id FAIL 次数 | ≤ 2 |
| 5 | spec 阶段上下文增量 | ≤ 150K |
| 6 | verifier 扩展注入 | ≤ 15KB/阶段 |

`segments` 按段给出（双检查点单分 `initial` / `update`，普通单一段 `whole`）：`duration_min`、`model_gap_sec`、`tool_gap_sec`、`verifier_runs`、
`verifier_gap_sec`、`delegations_unresolved`、`first_harness`、`first_story_register`、`rework_min`；等人时间只有全程数 `human_wait_sec`。各项读数口径见 `measure_run.py` 文件头。

计数按调用：同一 run 里同一调用编号的开始与结果事件归并成一次，名称与入参取开始，输出与终态取结果。
- shell 工具认 bash / pwsh / shell / shell_command。
- verifier 只认专用 `verifier` 工具与 `subagent_type=verifier` 的 task；其它委派记进 `delegations_unresolved`，是不是审查由人判断。
- 首次门禁、登记与返工只看有结果的调用，命令报错也算没过；读一份旧门禁报告不是一轮门禁。
- 归并不了或被宿主输出截断的条目（只有开始、只有结果、同键冲突、跨检查点、`source_truncated`）列在 `incomplete_tool_events`，此时计数只是已观察到的次数；被截断的门禁结果不出结论。
- 门禁结论另按种类给全程数：`gate_fail_by_kind`、`gate_unknown_by_kind`（harness / story_register / story_check / review_check / deliver 分计，没结果、冲突或截断记判不了）；审查结论值另计 `review_results`。公共事件里入参或结果被截断、结果缺失的调用，本 run 保全了 dsh 原生会话时，由同一原生调用（同 callId、只在一个会话里、工具名一致、原生结果只有一份）补齐那一侧再分类计数，补齐次数记 `tool_calls_completed_from_native`；认不出同一调用或原生结果冲突的照旧判不了。`gate_rounds_with_fail` 只数原生 harness，不能用它为 0 概括本轮没有 FAIL；交付门一次过也不说明之前的检查、审查与返修没发生。
- 有保全的 dsh 原生会话时，`delegations` 按原生调用认委派角色：派出去的是产品生成的 Story 派审载体、蓝图质询载体或阅读图任务就是那一类审查，子会话写了需求 `blueprint/` 下的设计产物是蓝图作者，专用 `verifier` 是阶段审查，其余 `unresolved` 带 label 交人判；同一常驻子代理经 `send_message` 复用时，**仅真正发出任务载体或明确修订复核指令才计为派发**（纯进度询问/控制消息记入 `non_dispatch_messages`，既不新建任务也不占用下一轮收尾），按派发窗口逐轮配对收尾通知，窗口内关联不唯一时留 unknown；**指定路径先记预期报告（`expected_report_file` / `story_review_expected_reports`），仅当本轮读者子会话成功写出并绑定同一材料键的原件（或历史前合同 `recorded_report`）才计入实际报告（`story_review_actual_reports` / `story_review_unique_reports`）**；每个子会话/派发轮次给原生登记/派发到收尾通知的观察跨度（含等待，不是纯推理时间）与收尾状态，没有收尾通知的是 unknown。Story 业务审查结论与收尾状态、父方接收结果分开记录，并同时记录成文登记时间。2.0.6 审查对象与报告接收按本版合同取证；旧运行按当时报告协议只读识别。未知/缺原件保 unknown，结构提取不代产品与语义评审。没有保全原件时整项为 null。
- 隔离越界扫描（`isolation_boundary`）以本 Case 真实 `workspace` 与可证明的专属需求系统副本（绝不放行整个 `sw-sys` 父目录或旁案）为授权范围，按工具调用实际 `cwd`（含命令内目录切换）和独立语句/管道段解析相对路径、动态拼接/宿主私有会话库访问（如 `.dsh/sessions`）、绝对路径越界以及 DSH `read_image` 看图工具（配对同一 `tool_call_id` 核实际 `<path>` 与图像服务返回），同时覆盖父会话与保全的独立子会话（读者/质询者各自归因，不互相掩盖或互补）；按 `initial` / `update` 分段标注污染范围，并将带路径的纯打印/说明文字（`mentions_only`）与实际读取/列举严格分开，失败（`failed_access`）、缺返回（`unknown_outcome`）、截断（`truncated_unverified`）与输出不足/混合多语句无法唯一归属返回（`needs_review`）分别标明，不凭混合非空文本断言实际读出。实时 `poll`、检查点评审与终态复核共用同一只读入口 `measure_run.scan_events_isolation`。执行脚本文件本身（非 `-e`/`-c` 内联读取）不因参数文本包含 `open(` / `readFile` 被误计为读取 checker 源码。
- `context_growth` 是首末两次请求的 context_total 读数之差，不是单阶段净上下文。
- `*_gap_sec` 仍是事件间隔估计；并发调用相互重叠，不能相加成墙钟。

旧运行要按新口径看，在评审证据目录另存重投影与重测结果，不改原运行记录。

第 3 项是调查信号：记录作者为何读 checker、读后做了什么，与产物、性能、Knowledge 应用及跨 Case 重复情况一起判断（[根契约 §6](../AGENTS.md#6-独立评审)）。

### 6.2 从证据还原行为

单段检查点初评可在 `checkpoint` 固定 `checkpoints/<point>.review/` 后立即只读进行（不等待 `finalize`），终态后再在 `finalize` 原件上复核对照；全程以保留的 events、runlog、版本对应的输入/产物和报告为依据，不改原件补证据。一次工具事件含多条命令时读完整入参，读取命令、offset/limit、管道截断和实际返回一起核对。

每次评价（含 §4.4 的检查点初评）先按 §0.1 的边界扫该 run 的事件流与已捕获子会话：不仅查绝对路径，也按事件 `cwd`（含命令内目录切换）解析相对路径，识别动态拼接/宿主私有会话库访问（如 `.dsh/sessions`）及 DSH `read_image` 看图越界；结合返回物区分实际访问与仅出现路径文字，被拒/输出不足/截断按原分类留证并交宿主核实际返回。出现隔离工作区以外的真实访问（主仓、兄弟 Case、`test/`、`output/story/`、宿主私有会话库等）时，保留原事件行号、父/子会话归属与受影响段（`initial` / `update`），受污染段停止正式评价（仅可归档事后诊断），未受污染的另一段或同批另一 Case 按各自证据独立判定。投放是否写入，以装置的投放回执为准。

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

审查判没判对，只从正式 Case 取证：按原生事件核实际调用的工具与子会话、请求对象和原报告（§4.3），再对照产物与原件逐处核——
真实问题有没有点中、合法写法有没有被拒、错误建议有没有被采纳扩散。作者这次没写错的地方，看不出审查能否拦住，如实记未覆盖，
不另造样本补测。

### 6.4 Story init 三轴评分

**载体与标准适用说明**：依当前有效整版 Spec、[全量评价标准](regression/extension-acceptance.md)当前修订及当版 `doc/spec/<版本>/评价标准变更.md` 执行（历史运行保持其当时绑定的标准修订，如 2.0.5 绑定 `@33`、2.0.6 绑定 `@34`，历史双件评分对 2.0.4 及以前保持，不换判据重算）。业务评审载体为 Story 与实际需要的设计参考；Story 独审覆盖人读逻辑、图文清晰度与忠实度，全面核源归蓝图原生质询。三轴、90 门槛、用户确认和证据规则不变。

每次获准运行真实 Story init 后评分。评分对象是该次运行的完整结果与过程；评价范围来自本轮已确认目标及需要保持的原有能力（[根契约 §6](../AGENTS.md#6-独立评审)）。

#### 评分项

| 评分项 | 评价对象 | 主要证据 |
|---|---|---|
| 产物结果 | 按本次授权和 B7 核 Story 或合法免写的终点；设计参考按系统合同另核 | 已确认范围与原始材料、最终 decisions、金样的形似/神似、verifier 与人工审阅 |
| 性能 | 从 Story init 开始到可交付结果的完整过程 | 总墙钟、作者/脚本/verifier/返修耗时、循环次数、上下文增长、规则与 checker 读取；人工等待和外部故障单列 |
| Knowledge 应用 | 适用知识在本次需求中的消费结果 | 看到、理解、应用、传递四段证据；用确有适用知识的 Case |

三项各 100 分，不加权、不互相补偿：`90–100` 达到目标；`70–89` 未达目标，记录主要缺口继续优化；`<70` 本次测试失败，回对应所有者定位。
代表性测试三项均达到 90 且经用户确认，才能宣布达到评分目标；已结束轮次保持其用户裁定。

2026-10-23用户确认：性能先消除已证无效循环，不为半小时继续扩机制。未达到性能期望仍如实评分；用户可接受剩余耗时作为版本限制，发布决定与“已达评分目标”分别记录，不因此改写旧分或自动判高分。

#### 评分锚

- **产物结果**：对适用的人读交付，高分表示产物在范围内完整、正确、无编造，详略符合实际需求，决策已定/未定清楚，图文与章节便于评审；
  有明显遗漏、详略失衡或 Review 决策负担时落入 70–89；关键内容大量缺失、矛盾、编造或无法评审时低于 70。字数、表格数、图片数不直接计分。
- **性能**：高分表示主要工作时间接近期望（半小时是期望值）、检查与返修聚焦、上下文和源码读取与任务规模相称；有明显重复检查、无效读取、
  上下文膨胀或远离期望耗时时落入 70–89；多小时反复撞门、错误不收敛或主要时间耗在学习隐藏规则上时低于 70。人工等待与外部故障如实展示、不归责。
- **Knowledge 应用**：高分要求适用知识在正确时机进入正确执行体、形成判断、改变产物并被下游取得；链路成立但个别判断弱时落入 70–89；
  没被看到、只回显名称、关键适用项漏判或传不到下游时低于 70。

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
2026-10-23用户确认：每次评测必须以金样为目标并排核图、表/文字、形态、内容、叙述逻辑、条件/异常、知识及成本；不要求完全相同。每项差距给出金样效果、实际位置、输入与人答差异、作者得到的信息和决定、独审反应、最终结果，判断合理变体、模型波动、机制缺陷、装置问题或证据不足。机制归因须有实际生产/消费位置，不把未覆盖当失败、不将所有差距归随机性、不用金样额外前提代替授权。

测试探针仅用于检验所声明的能力，不是产品规则：不要求模型问完交互脚本中所有备选问题，不要求固定议题标题/D号、图数或金样额外方案。Review未处理不自动构成失败；只核当前工作是否因真实缺依据而需要确认。意见未投放与产品漏处理分开，前者列未覆盖并回测试装置，不追加通用审批或范围外实跑。

当前 2.x 金样提供两案的 Story、设计参考与施工正文。对照范围由窗口与候选绑定的标准确定；历史运行按当时固定的标准和实际授权解释。金样内容、用途和保留位置见[金样入口](golden/README.md)。

### 6.5 维护标准与评审

当前单案和双案的具体边界由各自授权确定。运行时按案独立使用中性工作目录及案内 TEMP，以实际 cwd、工具返回和动态路径核跨案访问。先核 pending，再判断各段是否可正式评价。自动充值初段和后续更新独立授权，只有获准后在同一会话续更。各案统一执行 §3.2。核实际观察身份、停轮窗口和投递理由；脚本标签不证明独立观察发生。金样的完整十章、原型、增强图、施工稿、验收与契约用于比较，缺少相应权限或实际证据时留未覆盖。

从[全量评价标准](regression/extension-acceptance.md)、`doc/spec/<版本>/评价标准变更.md` 及有效需求确定本次条目、采用修订和适用范围。历史运行取当次固定正文或 Git 修订。本节提供标准和测试取证入口，通用维护评审与 `doctor` 按[根契约的独立评审要求](../AGENTS.md#6-独立评审)及用户级 `wyk-forge` 执行。

| 判断 | 测试证据 |
|---|---|
| 确定性约束与回归 | §5 的用例日志、范围、失败反例与合法对照；核真实消费者与可观察结果 |
| 独立语义 | §6.3 的独立原报告、对象及对应的完整输入、实际发现和最终处置 |
| 真实效果 | §4.3 的运行身份与原件、§6.2 的实际过程、§6.4 的业务稿、金样与评价结果 |

每条判断绑定条目修订、候选源码/安装身份及实际证据。涉及实跑时记 suite、Case、run/attempt、宿主模型与配置、实际输入、干预和终点；涉及尚未提交的证据对象时保留实际字节与摘要。结构、语义和真实行为分别记录结论，指出未覆盖的事实及其依赖。复用历史证据先核输入、候选、消费者和判法是否仍适用。保存新判断到本次取证记录，并指向原运行；报告发生错误时以原件为准。阶段性 CLI 的结论绑定其获准窗口，正式评分沿 §6.4。
