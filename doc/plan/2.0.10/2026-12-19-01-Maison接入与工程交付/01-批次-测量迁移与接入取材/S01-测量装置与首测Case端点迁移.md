# S01 测量装置与首测 Case 端点迁移

> **文档状态：待审正式设计稿，非开发实施授权。**
> 所属批次：[01-批次-测量迁移与接入取材](00-批次方案.md) · 对应规格锚点：`R1-A1`, `R1-A8`

## 1. 必读输入

- `test/scripts/end_target.py`、`test/scripts/observe_target.mjs`、`test/scripts/phase_state.py`、`test/scripts/measure_run.py`、`test/scripts/run_case.py`
- `demo/framework/harness/scripts/utils/work-unit-completion.ts`、`initial-design-delivery.ts`（`L1356-1388`）、`goal-status.ts`（`L125`）、`design-publication.ts`
- `test/cases/car-key-sharing/case.yaml`、`test/cases/car-key-sharing/interaction-script.yaml`、`test/cases/auto-topup/case.yaml`
- [00-版本范围.md](../../../../spec/2.0.10/00-版本范围.md#阶段性-cli-与可比证据)

## 2. 已定决定

1. **只读消费 Maison 3.1 原生完成事实**：观察器不得依赖已退场的 S1–S6 `spec.md`/`plan.md` 阶段文件、不得依赖 `AR/story-src/state.json` 的 `schema: 1` 登记或 `story-cli check --deliver` 来判断工程开发完成，也不得调用任何会写盘或原位升版的原生函数。
2. **新增 3.1 工程闭环终点与纯取件终点，保留蓝图/设计交接诊断终点**：
   - `end_at: {kind: delivery}` 是测试观察目标。先核原请求与本次正式候选，再核本次确有的设计、工程交付对象、验收原件、独核结果和组合结论。没有蓝图或没有拆分时按真实适用范围核，无须补空件。单项证据的有效性与整单结论分开，不能要求所有工具都返回一个同名 `COMPLETED` 字段。
   - `end_at: {kind: source_only}`：供纯取件对照使用，核材料批次已落盘且**不存在**任何蓝图准入、工作单元施工或远端上传副作用；
   - `end_at: {kind: story, delivery: local | submitted}`：脱离旧 `state.json`，`local` 改为只读核 `AR/story.md` 存在非空且 `story-cli check --json` 结构检查通过（并在观测输出中显式标注 `review_verified: false | true`，区分未独审本地初稿与同版已审稿）；`submitted` 核 `AR/story-src/publish.json` 最后确认读回与模拟需求系统正文及当前 `story.md` SHA-256 三方一致。
3. **Case 起手零泄题**：`car-key-sharing` 与 `auto-topup` 的 `prompt` 改为真实用户在 IDE/CLI 中发起的中性自然语言业务请求，不写 `/story init`（因 `/story init` 已变为只取件即停），不点名任何阶段、模块路径、知识文件名或测试判据；`interaction-script.yaml` 中原有的纯业务需求侧答复保持不变。

## 3. 实现落点

### 3.1 `test/scripts/observe_target.mjs` 与 `end_target.py`、`phase_state.py`

- 在 `observe_target.mjs` 中：
  - 只使用当次隔离工程内已核对固定包身份的只读接口。观察器从首次受理取得本单 feature 和原始 run_id，调用该包的 `goal-status --json` 读正式结果。缺身份或版本不符时报告不可核，不从维护仓、最近目录或产品私有状态拼答案。
  - 观察器只投影已有字段。原单按 `initial-design-delivery.ts` 的 `kind / status / complete / completion_target / next_action / issues / publication` 取值。另沿实际被接受的目标引用查正式工作单元原件。单元结果是观察侧关联的证据，不能假定宿主投影带 `work_unit_summary`。其他类型没有相同字段，使用其正式完成记录。
  - 移除 `PHASE_DOC = { spec: 'spec.md', plan: 'plan.md' }` 对 3.1 终点的硬性前置阻塞；作者方法按实际签发识别，至多为 `("coding", "ut", "testing")`，兼容历史归档回放解析时对旧 `spec`/`plan` 字符串只给出明确迁移报错或只读标注。
- 在 `end_target.py` 中：
  - `KINDS` 更新为 `("source_only", "blueprint", "design_handoff", "delivery", "story")`（命令行与配置解析对旧 `phase:plan` 给出清晰 `EndAtError` 提示其已由 `blueprint` / `design_handoff` / `delivery` 接替）；
  - 工程终点只认同次原请求的正式交付。初始设计投影须 `complete=true`、`status=COMPLETED` 且实际为工程交付。排除只设计、只验、受阻和旧候选。对应单元和组合结论均要有实际验收原件。退出码 0 也可能是等待。此终点不签 B7、B8 或受管 I8。
  - 更新 `story_delivery()`：去除对 `AR/story-src/state.json` `schema: 1` 的读取，改为读取 `AR/story.md` 字节摘要并调用只读 `story-cli check --json --feature <id> --project-root <root>`，返回 `{ok, review_status, problems}`。
- 在 `phase_state.py` 中：
  - 去掉 `_registered()` 对 `AR/story-src/state.json` 的依赖，按原生观测的 `source_acquired → blueprint → design_handoff → construction → completed` 推导只读进度阶段。
- 在 `measure_run.py` 中：
  - 保留 `READ_ALGORITHM = "v3"` 的机制源码逆向读取检测（`framework/**/*.ts` 与 `doc/extensions/**/*.{mjs,py}` 目标 `0` 次），补充识别 3.1 `fetch-source.mjs` / `archive-story.mjs` / `work-unit-verifier` 事件归类，确保旧 `story_register` 缺席时不被误记为 `unknown` 故障，同时增加首次有效决定前的累计输入与原生子会话委托摘要字段输出。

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
