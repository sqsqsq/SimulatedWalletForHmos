# S01 测量装置与首测 Case 端点迁移

> **历史方案，仅供追证。** 原执行权限已结束。请从[全量重写实施方案](../../2026-12-19-DevOps全量重写/00-实施方案.md)开始。下文的继续、停点和命令只适用于原版本现场。

> 实施范围和实际评审点见[版本安排](../../../../spec/2.0.10/00-版本范围.md#连续实施与评审边界)。真实 CLI、正式实装与发布另行授权。
> 所属批次：[01-批次-测量迁移与接入取材](00-批次方案.md) · 对应规格锚点：`R1-A1`, `R1-A8`

**S01 的接收场景。** 从本次工具回件识别观察终点。对应[功能清单 F25、F34–F35、F58、F74](../../00-全量功能核查与重写实施方案.md#如何认定全量)。本步在 `6e7541d90、f5d55eda0、ab6c86951、7b22539e8` 已有相应实现或复评证据，仅重验实际变化。后继关系见[批次方案](00-批次方案.md)。

### 接手后从哪里开始

先在 `run_case.observe_target` 传本次 feature、阶段入口、取件前快照、当次事件目录。由 `end_target` 读取实际命令和工具回件。上次运行有成功、本次只打印命令名时，当前不能到达。再让 A 缺失、B 已补，只有同一缺失来源确实补回才消掉 A。用未改变的旧稿和本次发生越权写入分别核实。`phase_state` 沿同一结果给进度，不能自行从文件数量推算。

本地初稿只到结构。正式编号能核则用原请求或准入设计判差集。未准入时交未核，不能从稿件自建预期。加入正式绑定后给同一错号稿，要求从结构已到变为具体编号未达。

**交回边界。** 主持人得到本次达成、缺项、受阻或未知，不能用预置文件或进程结束关闭。实现者可自主合并重复读取、调整内部函数和等义文字。保留原生调用、已确认数据、角色权限和下列正式合同。关键接口无法成立时保留现场，指出受影响步骤。S02 检查安装是否可观测，S03、S05 提供正式输入。

## 1. 必读输入

- `test/scripts/end_target.py`、`test/scripts/observe_target.mjs`、`test/scripts/phase_state.py`、`test/scripts/measure_run.py`、`test/scripts/run_case.py`
- `demo/framework/harness/scripts/utils/work-unit-completion.ts`、`initial-design-delivery.ts`（`L1356-1388`）、`goal-status.ts`（`L125`）、`design-publication.ts`
- `test/cases/car-key-sharing/case.yaml`、`test/cases/car-key-sharing/interaction-script.yaml`、`test/cases/auto-topup/case.yaml`
- [00-版本范围.md](../../../../spec/2.0.10/00-版本范围.md#阶段性-cli-与可比证据)

## 2. 已定决定

1. **只读消费 Maison 3.1 原生完成事实**：观察器不得依赖已退场的 S1–S6 `spec.md`/`plan.md` 阶段文件、不得依赖 `AR/story-src/state.json` 的 `schema: 1` 登记或 `story-cli check --deliver` 来判断工程开发完成，也不得调用任何会写盘或原位升版的原生函数。
2. **新增 3.1 工程闭环终点与纯取件终点，保留蓝图/设计交接诊断终点**：
   - `end_at: {kind: delivery}` 是测试观察目标。先核原请求与本次正式候选，再核本次确有的设计、工程交付对象、验收原件、独核结果和组合结论。没有蓝图或没有拆分时按真实适用范围核，无须补空件。单项证据的有效性与整单结论分开，不能要求所有工具都返回一个同名 `COMPLETED` 字段。
   - `source_only` 依据本次受理、最终有效回件及本次写入差异判定。编号和已支持的目录实参按 `story-cli init` 的身份规则核对，不能只拿命令中的路径字符串和编号比。前一次未取到、用户在同一次尝试中更正后成功，已解决的错误留在度量中，不再挡住本轮交付。只要还有未解决的必需缺件、错误对象或越界写入，后一次成功不能冲掉它。预置输入不算取件，未被改动的历史稿、蓝图和旧运行不算本次副作用。
   - `end_at: {kind: story, delivery: local | submitted}`：脱离旧 `state.json`，`local` 改为只读核 `AR/story.md` 存在非空且 `story-cli check --json` 结构检查通过（并在观测输出中显式标注 `review_verified: false | true`，区分未独审本地初稿与同版已审稿）；`submitted` 核 `AR/story-src/publish.json` 最后确认读回与模拟需求系统正文及当前 `story.md` SHA-256 三方一致。
3. **Case 起手零泄题**：`car-key-sharing` 与 `auto-topup` 的 `prompt` 改为真实用户在 IDE/CLI 中发起的中性自然语言业务请求，不写 `/story init`（因 `/story init` 已变为只取件即停），不点名任何阶段、模块路径、知识文件名或测试判据；`interaction-script.yaml` 中原有的纯业务需求侧答复保持不变。

## 3. 实现落点

### 3.1 `test/scripts/observe_target.mjs` 与 `end_target.py`、`phase_state.py`

- 在 `observe_target.mjs` 中：
  - 从本次真实受理回件取得原单 feature 与官方运行身份，沿已核固定包的 `goal-status` 同源只读投影和原生接纳关系核验。允许直接使用该包导出的同一投影函数。外层 Case 编号、最近目录和维护仓的其他安装都不能替代该身份。发生原生重绑时沿其真实关联认回。
  - 初始设计按原生投影和对应受理意图、完成原件共同判定。固定版只设计完成时也可给出 `complete=true`，且只在只验时写出 `completion_target`。从已有请求与对应的有效 `run_end` 区分只设计、只验和工程结果，不能靠排除两个字符串判成功。按正式绑定找适用单元及其判词，未拆分时核单结果，不要求额外 CU。
  - 移除 `PHASE_DOC = { spec: 'spec.md', plan: 'plan.md' }` 对 3.1 终点的硬性前置阻塞；作者方法按实际签发识别，至多为 `("coding", "ut", "testing")`，兼容历史归档回放解析时对旧 `spec`/`plan` 字符串只给出明确迁移报错或只读标注。
- 在 `end_target.py` 中：
  - `KINDS` 更新为 `("source_only", "blueprint", "design_handoff", "delivery", "story")`（命令行与配置解析对旧 `phase:plan` 给出清晰 `EndAtError` 提示其已由 `blueprint` / `design_handoff` / `delivery` 接替）；
  - 工程终点只认同次原请求的正式交付。初始设计投影须 `complete=true`、`status=COMPLETED` 且实际为工程交付。排除只设计、只验、受阻和旧候选。对应单元和组合结论均要有实际验收原件。退出码 0 也可能是等待。此终点不签 B7、B8 或受管 I8。
  - 更新 `story_delivery()`：去除对 `AR/story-src/state.json` `schema: 1` 的读取，改为读取 `AR/story.md` 字节摘要并调用只读 `story-cli check --json --feature <id> --project-root <root>`，返回 `{ok, review_status, problems}`。
- 在 `phase_state.py` 中：
  - 去掉 `_registered()` 对 `AR/story-src/state.json` 的依赖，按原生观测的 `source_acquired → blueprint → design_handoff → construction → completed` 推导只读进度阶段。
- 在 `measure_run.py` 中：
  - 原生动作按真实发起、结束、产物接收分别取证。脚本名只可作定位线索。决定位置取实际使用依据并作出选择的事件；仅能定位首次工具调用时只报该事实。区分输入增量、上下文快照、缓存和未提供数据。使用已有主子调用关系和计时口径，缺数据不补零。

### 3.2 `test/cases/car-key-sharing/case.yaml` 与 `test/cases/auto-topup/case.yaml`

- **`test/cases/car-key-sharing/case.yaml`**：
  - 以现有 Case 加载器统一接受 `start_phase: intake` 表示从自然语言受理开始，这不是 Maison 新阶段。车案取 `end_at: {kind: delivery}`，保留本地 ISSUE、按需补料和原始四图。
  - `prompt` 改为“请开发 ISSUE-206 数字车钥匙分享需求。”不在首轮代用户提供尚未触发的澄清。
  - `supplements`（`数字车钥匙分享.docx`、`车钥匙接受侧界面说明.docx`，`deliver: on_request`）与 `update_inputs`（供离线/后续核对）原样保留。
- **`test/cases/auto-topup/case.yaml`**：
  - `prompt` 改为“请按需求系统的 AR90006 开发交通卡自动充值，给我一份本地 Story 初稿。”不提示缺哪份材料或应问什么。
  - 同样从 `intake` 开始。初稿观察用 `story:local`，只能判结构初稿。整版跨业务迁移若评工程，另按授权在两版使用相同的 `delivery` 观察终点。保留原更新素材，未经独立授权不继续。

同时迁移 `test/cases/README.md`、Case 加载、`run_multi_case.py` 的受理和观察、`run_case.py` 内部初始化及两案主持说明。不能只改 YAML。保留业务答复，旧 `story_gate` 和固定回合次序不指挥新主持人，只在收到对应实际业务问题时投递。两案仍分开本地与外部来源。

## 4. 文件动作、保持与退出

- **修改**：`test/scripts/end_target.py`、`test/scripts/observe_target.mjs`、`test/scripts/phase_state.py`、`test/scripts/measure_run.py`、`test/scripts/run_case.py`（仅适配新 `end_at` 枚举与 `phase_state` 字段）、`test/cases/car-key-sharing/case.yaml`、`test/cases/auto-topup/case.yaml` 及对应测试脚本单测。
- **保持**：`run_layout.py` 不可变运行目录协议、`output/story/` 永不清理铁律、`interaction-script.yaml` 全部需求侧原话、`measure_run.py` 的 checker 源码读取检测能力。
- **退出**：`end_target.py` 中 `PHASE_RESULTS["spec"/"plan"]`、`is_story_to_plan()` 及 `state.json` `schema: 1` 硬门依赖。

## 5. 完成条件、验证入口与失败处置

- **完成条件**：
  1. 给定构造的 4 类离线工作区夹具（① 仅完成 `/story init` 取件；② 蓝图准入但工作单元未跑 `work-unit-verifier`；③ `work-unit-verifier` 留有 `counterexample`；④ 3.1 `delivery` 完整闭环），`end_target.py` 对 `delivery` 终点在 ①②③ 上均返回 `False` 并指出准确缺口，仅在 ④ 上返回 `True`。
  2. `observe_target.mjs` 运行前后被测目录无任何文件时间戳或内容变化。
  3. 两套 `case.yaml` 通过配置加载与零泄题扫描校验。
- **验证入口**：
  ```powershell
  python -X utf8 test/scripts/verify.py affected test/tests/test_run_measurement.py test/tests/test_multi_case_cli.py test/tests/test_s07_observer_and_harness_chain.py test/tests/test_multi_scenario_cases.py --lane cases
  ```
- **失败处置**：若 `observe_target.mjs` 调用的某个 `demo/framework` 内部工具函数在无运行记录初态抛异常，改为先检查 `goal-runs/` 权威清单存在性再做只读投影，绝不吞掉真实解析失败伪报“已完成”。
