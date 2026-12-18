# hmos-app 真机执行补充

HarmonyOS / OpenHarmony 验证使用当前设备的 hdc、Hylyre 和实际安装的 HAP。具名测试见 [request CLI](../../../../docs/operations/request-harness.md)，设备选择、解锁和不可逆操作沿 [设备策略](../../../../skills/reference/device-policy-gate.md)。

## 当前构建与装机

- 当前候选按所选 product 和 build mode 构建。只采用同模块、同输出目录、同 basename 的 signed/unsigned 配对。signed 陈旧或配对不可核实时保留缺证。正常增量保留并行，装机所需主应用构建使用 `--no-daemon`。
- 构建记录 `device-test-build.result.json`，装机记录 `device-test-install.meta.json` 与 `hdc-app-install.log`。有适用的同次成功构建记录、路径、完整 SHA256 和有效配对时可复用。选定包要与设备安装身份对账。
- 只核验设备已装应用时，定位原授权 bundle 和设备，从已装对象取得身份，保持原安装。只核验源码候选时，只有原用户明确允许构建及覆盖安装，并能绑定包与设备，才用同一候选构建包取证。授权未知、相抵或对象无法绑定时报告缺证。即便通过设备门，核验已装对象也不得安装或替换。原请求明确要求设备 UT 并授权覆盖同一应用包时可装载同候选的测试模块。授权仅限主应用或禁止附装时仍保留该项缺证。
- 版本预检读取工程 `AppScope/app.json5` 的 `versionCode` 与设备实际安装记录。降级、签名和冲突先读实际日志并说明原因。卸载、清数据、换包等沿用户授权，`HARNESS_DEVICE_TEST_UNINSTALL_BEFORE_INSTALL` 可允许卸载，`HARNESS_DEVICE_TEST_UNINSTALL_KEEP_DATA` 可加 `-k` 保留数据。
- DevEco / hvigor 配置来自 `framework.local.json > toolchain`。可用 `HARNESS_DEVICE_TEST_PRODUCT` 和 `HARNESS_DEVICE_TEST_BUILD_MODE` 显式选定构建维度。真实失败先读同次构建、配对及装机日志。

## 执行输入

通过具名测试 `--test-plan` 或 `inputs.test_plan` 选择执行计划。现有 [计划模板](templates/test-plan-hylyre-template.md) 用「测试用例清单」和七列表头。步骤列使用裸 JSON，多个步骤用分号隔开。每例有唯一编号、真实步骤及明确预期，预期由 `wait_for`、`wait_gone` 或 `assert_toast` 等原生断言核对。`by_text` 显式使用 `exact` 或 `contains`。

具名请求和工作单元内联计划的新执行都由框架逐例尝试冷启动。冷启动不清数据，也不保证停在哪个业务页面。`precondition` 供说明，不会自动导航或承接上一例的页面。可以直接观察实际已具备的状态，需要先到达别处时自行选择本例的操作。即席单会话 `--plan` 另按连续用例校验导航。

参考 [Hylyre 步骤字段](reference/hylyre-planned-step-fields.md)。图和设计中的对象可供定位；缓存和设备 dump 只提供 selector 候选。先用本次原生结果核实际命中和行为。应用或工具无法提供的状态、数据或采集能力，在该例报告实际缺口。

## 原生结果与取图

请求工具运行前准备 Hylyre。最低版本 `0.5.0`，trace schema `0.4-p0`，结果协议 `hylyre.step-outcome/1`。兼容的中文状态不能代替原生记录。每步读取 `outcome.status` 和相应的 `outcome.failure`、`outcome.cause`、`outcome.reason`。选择器按 `selector.request`、`selector.resolution` 核对。设备离线、依赖或能力异常保留实际原因，业务断言按当时的观察定性。

报告按用例提供 `native-trace.json`、`native-report.md`、执行日志和可用的 `ui-dump.json`、`ui-texts.txt`、`screenshot.png`。有操作的用例还自动记录最后一个操作前的 `before-ui-dump.json`、`before-ui-texts.txt`、`before-screenshot.png`，末屏是操作之后的画面。`script-report.json` 列出操作、两屏路径和对比。无操作时只取末屏。具名测试交回真实工具结果和原件，版式由发起方核实。工作单元交由独立方从用户原话、真实参考图及同一候选的原件判断。

工作单元的作者可在交回 JSON 的 `tools` 选 `testing`，提供 `device_plan` 或 `test_plan`。框架按原授权在当时的候选上运行并把原件路径送回作者会话。独立方核对已取得的原件，只选择仍缺的实际观察。可见结果引用操作之后的原件，参考图来源引用对应状态的末屏截图。改动候选后，旧原件可供定位，按新候选核验。

## 即席导航与观察

`cd framework/harness && npm run adhoc-device-test -- --bundle <id> --steps "…"` 可准备步骤。复杂导航写到准备结果指定的宿主路径，用 `npm run lint-adhoc-steps -- --file <path>` 校验，再用 `--steps-file <path>` 执行。实际执行默认冷启动，明确需要保留导航栈时用 `--continue-session`。用 `--dump-ui-only` 或 `--observe-ui` 观察界面，`npm run summarize-adhoc-dump -- --file <dump-ui.json>` 汇总。目标确需当前包且已有安装授权时，可用 `--install-current-build`。步骤和报告在宿主内落盘。

即席步骤使用原生键和 selector，如 `{"touch":{"by_text":"…","match":"exact"}}`。`wait` 用 `seconds`，`wait_for` 用 `timeout`。在执行完导航后获取观察。应用快照根目录默认 `doc/app-snapshot-cache/`，页面保存由工具写入 `pages/`，应用元数据和 `framework.config.json → tools.hylyre.bundle_abilities` 提供启动信息。遇到 `ADHOC_UI_RESET_RECOMMENDED=1` 时先按原授权恢复已知起始状态。一般导航的实际结果只证明已经观察到的行为。

### 环境变量（摘要）

| 变量 | 含义 |
|------|------|
| `HYLYRE_APP_STORE_DIR` | 由 harness 注入（绝对路径），指向快照根目录 |
| `HARNESS_HDC_EXE` / `HDC_EXE` | hdc 可执行文件**绝对路径**（Claude Code CLI 等子进程 PATH 不含 toolchains 时推荐显式设置） |
| `HYLYRE_PYTHON` / `HYLYRE_HOME` | 用户可选覆盖解释器 / venv |
| `HARNESS_HDC_TARGET` | 透传设备序列号（`--device-sn`） |
| `HARNESS_HYLYRE_RUN_TIMEOUT_MS` | 覆盖 `run` 默认 30 分钟超时 |
| `HARNESS_HYLYRE_PAGE_SAVE_TIMEOUT_MS` | `hylyre app page save`（run 后自动快照）等待上限，默认 60000ms |
| `HARNESS_HYLYRE_PAGE_SAVE_NAMES` | run 后按逗号分隔的 page slug 列表逐个 `app page save`（优先于 `HARNESS_HYLYRE_PAGE_SAVE_NAME`） |
| `HARNESS_HYLYRE_PAGE_SAVE_NAME` | 单 page slug（旧；多名时用 `HARNESS_HYLYRE_PAGE_SAVE_NAMES`） |
| `HARNESS_DEVICE_TEST_COLD_RESTART` | `1`/`0` 覆盖 `tools.hylyre.cold_restart_before_run`（testing 阶段跑前 force-stop + aa start） |
| `HARNESS_HYLYRE_PIP_TIMEOUT_MS` | 覆盖首次 `pip install` 默认 600s |

### 宿主准备与故障

默认使用 `.hylyre/venv`，按已安装发布件的 Hylyre vendor 源码与 manifest 对齐。首次安装或版本变更读取同次 `hylyre-doctor.log` 和 `hylyre-ready.meta.json`。可使用 `tools.hylyre.pypi_extra_index_url` 追加可用索引。已另指定 `HYLYRE_PYTHON` 时由该解释器环境提供相应版本。更详细的原件与诊断见 [Hylyre 宿主诊断](../../../../skills/feature/device-testing/reference/hylyre-host-preflight.md)。
