# DevOps 历史已解决优化诉求与问题归档（按版本/RC 记录）

- **配对现状入口**：当前尚未关闭的所有正向优化诉求（`OPT`）、退化重实现（`REG`）、具体缺陷（`BUG`）与上游协同项（`UP`）唯一查 [DevOps现状优化与问题Checklist.md](DevOps现状优化与问题Checklist.md)。
- **归档准入规则**：
  1. **`OPT` 与 `REG`**：**仅在用户本人审阅真实运行效果并明确授权关闭后**，方可迁入本文件对应版本/RC 章节；未经用户授权关闭的 `OPT / REG`（哪怕已离线绿测或初步实跑）一律留在现状 Checklist。
  2. **`BUG`**：经设计者（Astra / Carbon）在独立评审中核实修复提交、正反回归测试及接收端实得证据后正式关闭，归入对应 `rc.x` 章节。
  3. **复发追踪**：若本归档中的条目在后续版本/RC 再次出现，须重新迁回现状 Checklist，保留原 ID 或关联本页归档号，并写明上次漏判原因。

---

## 一、`2.0.10-rc.11`（2026-12-24 · 开发源 `81f1098ca` / 实装 `11624e776`，配套 `Maison 3.1.0@b0396522`）

- **正向优化 `OPT` 与退化重实现 `REG` 归档数**：**`0` 项**（全部 21 项 `OPT-*` 与 9 项 `REG-*` 已完成 `S21–S25` + `R1–R4` 代码与离线正反回归验证，按关闭权限硬分离原则保留在现状 Checklist，仅限用户本人审阅真实 Flash 实跑效果后授权关闭）。
- **已验证关闭的上游协同项 `UP`（1 项）**：
  - **`UP-02`（`M-4①` / [Maison Issue #7](https://github.com/sqsqsq/agent-maison/issues/7)）**：`5eb193d81` / `81f1098ca` 切换至公开零写盘 `extension -- inspect <ability> --project-root <root> --readonly --json` 并删除 `extension-inspect.ts` 内部加载，五场景离线复验与主仓 `demo/` 实检全绿，已获用户授权[回帖并正式关单](https://github.com/sqsqsq/agent-maison/issues/7#issuecomment-8023784172)。
- **设计者独立评审核实已关闭 `BUG`（13 项，详见 [RC.11 独立评审](../plan/2.0.10/2026-12-21-需求受理与交付闭环/评审意见/2026-12-24-RC11第10批S21至S25独立评审.md)）**：

| 原问题编号 | 缺陷简述 | 修复提交与独立核验证据 | 关闭人 |
|---|---|---|---|
| **BUG-01** | `story-cli.mjs` 与 `adapt-scan.mjs` 残留 `RETIRED_COMMANDS / RETIRED_FLAGS` 及旧参数专名枚举（违反 `D9`） | `5eb193d81` 删除退役专名表，改为写前现行允许参数白名单硬拒；53 个发布文件全扫零命中，`test_in_place_adapt_and_distribution.py` 与 `test_neutral_knowledge.py` 通过 | 设计者（Carbon 独审关闭） |
| **BUG-02** | 发布包多处夹带 `OLD_MSG / OLD_CONTRACT`、`story-flow.json / story-reading`、`inspectInstanceExtensions` 及维护者括号批注（违反 `D9`） | `5eb193d81`、`9571973f6`、`81f1098ca`（含 `R3` `entries.mjs` 与 `publish.mjs:462`）全交付树清零，改用现行合同 `unsupported_src_state`；53 文件地毯式扫描零命中，`failure-modes` `W01` 通过 | 设计者（Carbon 独审关闭） |
| **BUG-03** | `material-batch.mjs` 未公开放宽参数 `allowHistorical` 及 `usage.mjs` 测试环境锁等待覆盖 `USAGE_LOCK_WAIT_MS` | `5eb193d81` 删除 `allowHistorical` 与 `USAGE_LOCK_WAIT_MS`，`test_usage.py` 改为真实 10s 持锁超时对照，同时保留有真实预检消费者的 `adapt-scan --dry-run` | 设计者（Carbon 独审关闭） |
| **BUG-04** | `story/SKILL.md` 硬编码宿主内部脚本路径 `goal-mode-entry.ts`（违反 `H-07`） | `20591097d` 清退内部 `.ts` 硬编码，改指公开 `project-entry.md` 与 `goal-mode` Skill 并保留 `--design-intent` 参数样例；`test_s01 / test_s06` 通过 | 设计者（Carbon 独审关闭） |
| **BUG-05** | 工程知识入口摘要空泛、阶段页缺蓝图尾部定位、`protocol.md` `knowledge_ref` 键名歧义、`knowledge.mjs` 多条带子标题附注漏归属 | `2f9daab17`、`81f1098ca`（`R2`）重写四阶段摘要与双视角阶段页、落地 `coding/author.md` 蓝图三步定位法、对齐 `component-closure-knowledge.ts` 精确锚点与 `{ path, sha256 }`、`SEC-01/COMPAT-02` 附注完整合并归属；`test_s03 / test_s05` 通过 | 设计者（Carbon 独审关闭） |
| **BUG-06** | `story-tool.mjs` 写前定位未输出章合同 `questions`、深层标题、表条目与尾部例外分流 | `ee59c74ad`、`81f1098ca` 纯内存 `parseKnowledgeText`（零额外全盘扫描）输出章 `questions`、深层标题、表条目、尾部例外及 `verified_in_input / unverified_not_in_input / disabled` 分流；`test_s03 / test_s04` 通过 | 设计者（Carbon 独审关闭） |
| **BUG-07** | `story-review.md` 未链 `svg.md`、将能力式看图错写为“存在显示要求才看”且漏第 4/5 章反查 | `ee59c74ad` 补 `svg.md` 链接、修正为能力式看图规则（`display / source / waiting`）并补齐八类反查；`test_s03 / test_s04` 通过 | 设计者（Carbon 独审关闭） |
| **BUG-08** | `story-cli.mjs import` `--retire` 在 `--scope` 前分发，冲突组合可能先触发撤件 | `20591097d` 在任何读写分发前统一执行 `checkImportOpConflict` 五类子操作互斥校验，保留 `materializeScope`；`test_s02` 通过 | 设计者（Carbon 独审关闭） |
| **BUG-09** | `framework-access.mjs` 直载宿主内部 `extension-inspect.ts` | `5eb193d81`、`81f1098ca` 切换至公开 `extension -- inspect --readonly --json` 并删除内部加载；五场景零清理测试全绿 | 设计者（Carbon 独审关闭） |
| **BUG-10** | `measure_run.py` 把非维护仓父目录 `glob` 等正常探索误判为 `confirmed_access` 污染 | `401512e73` 按规范化真实 `REPO_ROOT` 与实际返回内容判定，在 `035800` 原始运行目录实测事件 118/120 准确归入 `external_non_repo`（`contaminated=False`，原日志零修改） | 设计者（Carbon 独审关闭） |
| **BUG-11** | `run_multi_case.py` 文档与源码回流门禁不统一、回流缺事件/异常 fail-open、`status` 写 `native-sessions/`、缺污染归因字段 | `401512e73`、`81f1098ca`（`R4`）统一文档与源码回流门禁并 fail-closed、`status` 传 `readonly=True` 严格零写盘、`resolve-isolation` 增 `--cause / --leak-vector`；`test_multi_scenario_cases.py` 与 `test_s07` 全绿 | 设计者（Carbon 独审关闭） |
| **BUG-12** | `test_s02` 缺裸单号/短子串 `origin` 自签反例及 `test_s06` 存量 `origin` 更新对偶断言、`test_run_measurement` 停在旧污染口径、`node-map.yaml` 未映射新节点 | `20591097d`、`401512e73`、`81f1098ca`（`R1/R4`）补齐正反对偶测试并完成 `node-map.yaml` 全量映射（`170/170 mapped, unmapped=0`）；`verify.py handback` 全绿 | 设计者（Carbon 独审关闭） |
| **BUG-13** | 子进程调用 Python 可能生成 `.pyc` 缓存及测试扫描工作区共享缓存误报 | `5eb193d81`、`9571973f6` 统一传 `python -B`，核实 `extensions/devops` 与 `demo/doc/extensions/devops` 53 文件零 `.pyc` | 设计者（Carbon 独审关闭） |

---

## 二、`2.0.10-rc.10`（2026-12-23 · 开发源 `9a3adf468` / 实装 `7d6bdd577`）

- **正向优化 `OPT` 与退化重实现 `REG` 归档数**：**`0` 项**（`REG-02` 无 `inbox` 起手、`REG-03` `DIRECT` 原稿物化签入、`OPT-C01` 根入口零业务知识列表注入已在 `rc.10` 实跑初步达成，按权限规则保留在现状 Checklist 待用户整单验收授权关闭）。
- **设计者核实已关闭 `BUG`（5 项，源自 [RC9 独立评审](../../doc/plan/2.0.10/2026-12-21-需求受理与交付闭环/评审意见/2026-12-23-020000-RC9四批八步独立评审.md) 并在 `rc.10` 按原交回限定范围记载，其他用户目标仍开放）**：

| 原问题编号 | 缺陷简述 | 修复提交与验证证据 | 关闭人 |
|---|---|---|---|
| **RC9-R01** | 测试起跑预检与受管角色模型路由核对参数失配，阻断 `story-suite` 正式起跑 | `9a3adf468` 修复并在 `story-suite-20261223-035800` 起跑预检一次通过（父会话与双受管子会话均正常绑定 `deepseek-v4.1-flash`） | 设计者（Carbon 核实） |
| **RC9-R02** | demo 知识适配游标与候选不同版 | 7d6bdd577 完成同版实装与适配，035800 起跑通过 | Neon 交回，复核限定为适配身份 |
| **RC9-R03** | 首屏缺来源参数、更新盘点与目录身份处理 | 9a3adf468 及[定点交回](../../doc/plan/2.0.10/2026-12-21-需求受理与交付闭环/09-批次-安装渠道结算与候选交回/实施反馈/2026-12-23-RC9独立评审返修与rc10候选交回.md)记录。首屏实际带入来源，不代表已问人，REG-01 继续开放 | Neon 交回，限定原定点 |
| **RC9-R04** | 直接结算误认未完运行的状态 | 9a3adf468 的实际结算反例与离线对照。无调用不证明无旁路 | 按原交回限定范围 |
| **RC9-R05** | SVG 安检误杀可见文字与漏检外来对象，缩进代码误认标题，蓝图请求字段读取不准 | 9a3adf468 的成文工具与检查对照。未签正式作者或独读效果 | 按原交回限定范围 |

> D9 维护说明残留另见现状 BUG-01、BUG-02。以上逐条校正原评审编号，不关闭 OPT 或 REG。

---

## 二、`2.0.10-rc.1 ～ 2.0.10-rc.9`（2026-12-19 ～ 2026-12-22）

| 原问题编号 | 类别 | 缺陷简述 | 修复提交与验证证据 | 关闭人 |
|---|---|---|---|---|
| **52项-#49 (部分)** | `BUG` | `publish_to_demo.py` 安装时预先生成临时 `.adapt/install-input.json`、注册多余 `story-knowledge/adaptation/stats` 宿主桥及残留本地私有 verifier 模板 | `2.0.10` 重写基线 + `7d6bdd577` 实装核验：仅注册唯一 `story` 桥，非交互待续零 `.adapt/` 写入，19 个旧本地框架补丁文件全数退场 | 设计者（Astra / Carbon 核实） |
| **52项-#14** | `BUG` | `usage-entry` 与 `story-update-entry` 直接指向完整操作 `SKILL.md` / `update.md`，被宿主 `readExtensionVerifierKnowledge` 整篇送入工程独核造成操作指令污染 | `72485babc` / `7a4bc1d92` 改为指向中立边界页 `base/hooks/shared/story-update-entry.md` 与 `usage-entry.md`；`rc.10` `i3/i6` 签发全文核实零操作命令污染 | 设计者（Astra / Carbon 核实） |
| **52项-#51 (首批)** | `BUG` | `framework-access.mjs` 不必要地通过 `native.module` 加载宿主内部 `config.ts`、`project-relative-path.ts`、`blueprint-review-materialization.ts` 及保留零调用的 `resolveBusinessRoot` | `72485babc` 已清退上述 4 项内部模块直载与悬空函数（内部模块数由 19 降至 15；剩余 `extension-inspect` 转由现状 `BUG-09` 接 `b0396522` 继续清退） | 设计者（Astra / Carbon 核实） |

---

## 三、`1.9.9` 正式发布基线（`story-1.0@89c384b2` · 配套 `Framework 3.0.0`）

- `1.9.9` 周期内经用户验收发布的完整历史闭环记录保留于 [doc/release/1.9.9.md](../release/1.9.9.md) 与 `story-1.0` 分支，不与 `2.x`（`Maison 3.1.0`）混算；凡 `2.x` 重写过程中发生相对 `1.9.9` 的体验或能力回退，均在现状 Checklist 的 `REG-01..REG-09` 中按 `2.x` 架构重新追踪，直至用户本人确认恢复达标后方可归入本档后续版本节。
