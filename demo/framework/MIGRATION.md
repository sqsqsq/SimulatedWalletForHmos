## 3.1.0 升级与旧需求边界

新版交付链适用于升级后新建的需求。升级前核对本次 ZIP 与同批 sidecar、包内 manifest，备份并移出原 `framework/`，再将 ZIP 解压到工程根并执行 [framework-init UPDATE](skills/project/framework-init/SKILL.md)。依赖安装位置为 `framework/harness/`。若要继续旧版需求，由用户留存所需记录并清理对应的旧 Feature 目录，再用原始需求、附件及有效裁决在新版发起。旧 Feature、旧 run 的迁移与续跑不在本版范围。

- 特别简单的修改走直接检查。进入设计的请求使用同版机器蓝图与八章稿。单结果沿原请求施工，正式 CU 按实际依赖进入同一施工循环。
- 原 `/spec`、`/plan` 和 `harness-runner --phase … --feature …` 功能阶段执行退出。只做设计用 `component-design`，完整交付用 `goal-mode`，已知局部实现或只编译用 `coding`。代码审查、具名业务单测、具名实机操作分别用 `code-review`、`business-ut`、`device-testing`。UPDATE 备份清理可识别的 Maison 旧入口，同名宿主自有指令仍归宿主维护。
- 直接调用时，使用 `--feature` 指明目标、`--requirement-file` 指明原始来源、`--run-mode attended` 准备前台，按返回的 run id `--next`。`--completion-target verification` 只核验源码候选或设备已装对象，不派施工作者也不自动返修。已装对象保留原安装。源码候选需要构建并覆盖安装时，仅在原用户明确授权且包和设备能绑定的情况下，首次签发使用 `--verify-built-candidate-with-install`。单选 compile、UT 或 testing 不授予覆盖，必要权限或证据不足按缺证交回。[只核验命令](skills/reference/goal-mode-operations.md#只核验的启动命令)
- 需求及 CU 由当前蓝图现算验收、契约和适用用例，下游退出 `spec/`、`plan/`、`acceptance.yaml`、`contracts.yaml`、`use-cases.yaml` 的阶段输出接口。专项可继续使用用户明确提供的现有输入。[外部 profile 迁移](docs/operations/component-design-host-adaptation.md)
- 有人在场使用 `goal-mode-entry --prepare-run --run-mode attended`，经 `--next` 领取并实际运行返回的 `execute_command`，交回后按 `next_command` 继续。已签请求在外部实际执行并取得原始结果时，才用 `--report-result` 提交。无人值守使用 `goal-runner --detach`。两个入口共用同一套候选核验、差距回交和停止规则。
- 构建、安装、UT、设备和适用视觉证据须对应当前受测对象。当前原生作者获准继续时，核验差距随原件及关闭条件交回该会话。会话失效且原调用已结束时，按当前候选和有效授权重建专用上下文。
- 原始参考图随来源交独立方，按当前候选同状态截图核对布局、重要控件及相对位置。用户明确要求像素级还原时按原话验收。只跑具名真机用例时交原生步骤、断言、截图和控件树，并说明“工具已执行，版式由发起方核实”。
- 旧视觉档位、视觉 provider 设置与钉选、能力自测和快照缓存、OCR/比图裁决、工具侧视觉认证和视觉债账本退出交付链。升级保留其他配置与凭据。消费者把实际回归条件留在场外，完成原请求后使用新的包内评估器核对包、独立结论与原件。[候选与消费者回归](docs/operations/release-checklist.md#中间候选与正式晋升)
- 当前处置依原始承诺和当前证据给出。显式用户截止使用 `--user-deadline-at <UTC ISO-8601>`，恢复按原截止和实际授权继续。项目维护与专项检查各自按请求终点交回。
- 工程编译、局部审查、补测和实机验证入口已实现。四类自然语言请求尚无本版同包真实宿主完整验收，完整应用交付、多端和多 CU 全面验证尚未达成。客户端自动命中入口时仍须核对实际请求；也可使用现有明确入口。[项目入口](docs/operations/project-entry.md)
- 受管 DSH 执行按本次原请求 `unattended.managed_execution_only: true` 选择，在已签发权限内读写与申请检查。受管施工作者在正式产品写域内可从已签发的用户原图裁切或缩放形成 PNG。[受管工具及权限](docs/operations/goal-mode-runbook.md#adapter-与现场边界)

### 同版本更新及身份核对

旧开发包也可能标为 3.1.0。使用本次正式 ZIP 和同批 sidecar，按 ZIP SHA-256、包内 manifest SHA-256 和 `source_commit` 三个值识别已获准发布件。包内 `RELEASE-MANIFEST.json` 的 `source_commit` 来自实际打包源仓。

例如在 Windows 消费者工程根，用 PowerShell 在备份/替换前比对 ZIP；替换后比对本次包内 manifest 并显示来源提交。

```powershell
$releaseDir = '<已确认的发布文件目录>'
$expected = Get-Content (Join-Path $releaseDir 'framework-3.1.0.manifest.json') -Raw | ConvertFrom-Json
(Get-FileHash -Algorithm SHA256 (Join-Path $releaseDir 'framework-3.1.0.zip')).Hash -eq $expected.sha256
# 完整替换 framework/ 后
(Get-FileHash -Algorithm SHA256 'framework/RELEASE-MANIFEST.json').Hash -eq $expected.inZipManifest.sha256
(Get-Content 'framework/RELEASE-MANIFEST.json' -Raw | ConvertFrom-Json).source_commit
```

两个摘要均须一致，显示的来源提交须与本次发布说明记录一致。已有可读取的 `framework.config.json` 即可进入 UPDATE，版本号相同也适用。初始化 S1 的 `framework_identity` 会显示版本、来源提交、构建时间及包内 sidecar 的 manifest 摘要。该显示用于身份核对，摘要比对仍以实际文件字节为准。

UPDATE 按 S2 实际选择的 adapters 刷新入口，并按已识别的受管旧模板备份清理。确认 S3 的依赖安装、入口物化和全局检查结果，S4 的摘要及备份路径有原件可查。保留内容有差别的宿主自定义入口，按其实际所有权处理；原生 hook 的信任仍由所用 adapter 及用户确认。

以下各批条目保留当时的迁移背景及操作口径，其中包括未发布的中间实现。与上面的本版入口或升级范围不一致时，以本节和当前操作手册为准。

# Framework 升级与迁移说明

## 历史条目：原请求与专项报告的升级

已有 request、Feature 和运行仍沿原引用与报告目录继续。普通内容影响比较使用当前 HEAD 和最终工作区；明确指定的历史区间保留。已受理的真实用户来源通过原绑定接续，未配对的普通工具调用只影响依赖该结果的验收。

升级后按 `gate_fingerprint` 校验各适用阶段。发布版本或该阶段规则 YAML 发生变化时，在原目录完整重跑相应阶段一次，保存旧原件；新指纹和实际输入均稳定时可复用结果。已有专项的旧 hash 按原 writer、报告归属、实际绑定和日志检验。无法验真的历史结论保留为历史，有独立执行原件的条目按其当前适用范围采信。真实失败和欠验仍按原验收项呈现。

旧专项若没有 `gate_fingerprint`，即使版本与规则文件相同，也须沿原目录重验该阶段一次。原设计请求的编译、UT 与设备专项缺少实际模块或构建输入绑定时同样重验。旧报告及其原生记录保留。

## 3.1.0 实例扩展按插件组织与手工接入

3.1.0 读取按插件组织的清单 `2.0`。宿主选择保存在 `doc/extensions/manifest.yaml`（`kind: host`），提供方清单和资源保存在 `doc/extensions/<插件ID>/`（`kind: plugin`）。配置了 `paths.extension_dir` 时，以上路径从该根派生。

升级发布件后，原有平铺扩展资料留在磁盘上。相关检视会提示「旧版扩展未加载，请按需手工整理后重新接入」，普通业务可继续。需要接入旧能力时按下列步骤操作：

1. 等依赖旧路径的在途工作交回。保留原扩展根和项目入口供核对。将旧根另行留存后建立干净的新根，或把 `paths.extension_dir` 改为新的项目相对路径。
2. 由维护者和提供方决定各包的边界。比如把要一起升级的需求核对 Skill 和指南整理到 `design-notes/skills/design-notes/` 与 `design-notes/knowledge/`。该目录根写入 `schema_version: "2.0"`、`kind: plugin`、`name: design-notes` 和 `version`。在 `provides.skills` 下用 `design-notes: skills/design-notes/SKILL.md` 声明手动入口，提供方可选择任意合规的包内目录。在 `bindings.<绑定ID>` 声明需要自动投递的知识或动作，按发布件时点表选择投递位置。也可把一份完整的裸 Skill 直接安装为仅供手动取用的包。
3. 调用 `/extension install <来源目录>`，核对回执、宿主登记和生成入口。可加 `--no-enable`，先检视再选择启用。检查项目入口中的手写引用和旧桥，把仍需访问的旧路径按实际情况改到新包。扩展入口由安装或 `/extension materialize` 刷新。框架初始化仍沿普通 `/framework-init` 流程。
4. 提交宿主清单、插件源码、锁文件、共享产物及扩展根的 `.gitignore`。clone 首次实际使用时按清单准备本地产物，后续就绪时复用。停用、卸载或升级可返回在途请求 ID，待交回后重试回执中的命令。宿主自有材料和已交付业务产物保留。

已按 `2.0` 登记的带清单导入包可直接用 `/extension install <新版目录>` 升级，包括 `source` 记录为另一台机器的绝对路径时。保留原整包启停、仍存在的绑定开关和时点覆盖，成功升级后记录新来源。提供方改动导入内容时须换版本号，正式发布建议递增。合法安装同名插件时，若旧包已删除且目录只剩可确认归属的受管忽略文件、无跟踪文件、手工资料或在途占用，安装可先清理残留，结果见回执。

暂存 `manifest.yaml` 的 SHA-256 匹配宿主登记的 `files["manifest.yaml"]` 时，升级已提交。无论替换备份是否仍在，已装版本照常参与插件准备、阶段与作者投递、入口物化和检视。下次启用、停用、卸载或通过预检的安装会先清理剩余暂存和备份，再继续原操作。若升级尚未提交，仅有暂存时可安装另一版本，或装回已装版本的相同包取消。已有替换备份时，用与原暂存完全相同的包恢复。[处理待升级](docs/evolution/extension-protocol-v1.md#处理待升级)

3.1.0 内测的清单 `2.0` 曾接受 Skill ID 数组。带清单的包由提供方改成 ID 到包内 `SKILL.md` 路径的映射并更换版本，宿主从新版所在目录安装。裸 Skill 的旧数组清单由旧内测框架生成，重装会提示先卸载再安装。若维护者在已装包内补充过声明，卸载前先留存以便重装后恢复。已使用路径映射的裸 Skill 从新目录重装时继续保留生效清单。

安装和普通物化会保留同位置的冲突文件。核对内容后，可授权覆盖确认的当前目标文件，例如 `/extension materialize --overwrite .dsh/skills/story/SKILL.md --overwrite .opencode/skill/story/SKILL.md`。回执给出可直接执行的命令，支持按路径选取。没有受管标记的文件无法仅凭文件名判定归属，已退出目标集的历史桥和不安全目标由维护者手工处理。

旧 1.0 发布格式和早期内测布局中的扩展专用知识字段，统一改为新包的显式时点绑定。例如项目常驻指南用 `project.entry@1`，设计前知识用 `component-design.before_discovery@1`。已有 UX 来源可按读稿和补稿分别选择，关闭补稿可执行 `extension disable ux-behavior-spec fill-missing`。协议含完整样例、阶段覆盖、动态准备和退出命令。[Extension 接入协议](docs/evolution/extension-protocol-v1.md)

### Story 配套插件

3.1.0 内测构建中的 Story 契约已经调整。使用本版发布件和相应新版插件新建请求。提供方更新包内容时同步提升插件版本。

- 本地业务稿的 `document` 从归档 action 移至同包 `component-design.after_design_completion@1` 的 writing knowledge；纯本地包可以省略归档 action。
- 项目需要对未提写稿的请求自动判断成文义务时，添加 `story.publication_requirement@1` 的本地规则 action，提供可核出处并由宿主明确启用。用户原意新增 `unspecified`，明确不要稿才用 `none`。
- 归档采用新的 `basis` 及对应操作和读回结构。适配脚本应接收 `trivial` 微型依据或 `compact` / `full` 正式设计依据，按实际版本和内容摘要核实远端基线及读回。微型无需虚构设计或验收编号。
- 涉及独立图源或派生资源时，以写作知识的 `write_paths` 声明本单文件或专属目录的用途与交付范围，按需声明 `story.local_tool@1` 的专业工具；只写 Markdown 可以仅保留 `document`。本地作者交回当前正文和实际资源，归档 action 按协调器确认的应传附件名称及字节摘要条件写、逐项读回，并核实际远端引用。写作工具不取得平台凭据或归档权限。
- 需要业务稿独审的项目由成文规则返回 `review_required: true`，或由用户明确提出本单要求。提供方可以贡献 `story.review@1` 的专业审读知识；Maison 使用独立只读角色核当前正文及必要真实资源。作者能在未成稿时以 `needs_owner` 交回实际问题；直接原请求责任方按完整反馈处理后使用 `--publication-response` 续同一交付，已受管请求沿原 Goal 自动运输和复核。原请求的已有授权、设计和施工职责保持有效。

新结构、纯本地示例、安装选择和调用入口见 [Extension 接入协议](docs/evolution/extension-protocol-v1.md) 与 [宿主 Story 接入](docs/operations/component-design-host-adaptation.md#7-story-类扩展的职责映射)。

## 3.1.0 初建设计准入与有进展续作（plan d18f6c42）

机器现在维护 admission 整块（含 current_slice 及编号）；新请求在作者动笔前给出编号，作者仅在业务 gap.needed_by 引用。已有编号不换；旧缺编号且 gaps=[] 可由机器补齐，有 gap 则保留原设计声明，不推断关联、不掩盖真实 blocker。全部当前机器问题与独立质询否定一次交原责任方，准入元数据缺失不再误报业务契约未冻结。

初建与设计修订只守原请求总预算及既有无进展规则，不再由局部内容次数提前终止。有进展可继续；同问题且可比实际候选无变化时沿 no_progress_guard 暂停，时间经过不会自动重拉，用户明确继续或真实条件变化沿公开 next/resume 接回，消耗和历史累计。机械恢复不要求手工起审计后继，不修改旧 events/manifest；真实设计、独立性、授权、写界和总预算仍须满足。普通阶段本职停止策略不在本次修改范围。

集成新发布件并沿 framework-init UPDATE 刷新现行指引。a21473 隔离副本验收只到 CU 分解签发，不执行分解、不证明 Feature 完成；既有真实宿主完整交付验收仍未完成。

## 3.1.0 原始正式需求受管与设计施工连续推进（plan f3b8e6a1）

**替代旧策略**：具备 design lens 的新正式完整请求从原始需求进入同一 Goal runtime，不再要求主会话先完成初始设计/CU readiness 才启动。会话沿原 prepare-run/next/report、后台沿 detached 入口推进作者、真实独立质询、检查与 CU 接受/readiness；作者退出或设计 ready 不代表原请求完成，不新增宿主设计回调。

正常 CU run 保持自身身份，以不可变 `delivery_origin` 定位原请求；P2 继续单并发选择/恢复，正常 Feature/CU 的施工、验收和正式 completion 规则保持。**本批原请求终点是全部适用 CU 正式完成**。随后仅按原部件闭环口径只读检查一次并如实披露，不自动修复、写出或收口 P3，不把检查缺口改成 PASS，也不以本请求完成冒称部件闭环通过。直接仅设计、维护、单职责和 generic 保留原终点。

需求原文/来源、adapter、模型/视觉钉、超时与限制沿原字段继承；授权仍来自可信原请求，运输和 origin 不授权限。原请求有效总预算约束设计、质询、修复及各 CU/后继，累计不清零，活动墙钟不嵌套双计。状态和恢复展示当前实际工作，全部适用 CU 正式完成后同请求重入返回重读的原结果。

设计修订后，若尚无该 CU 的 child 且无冻结范围，过时的出生前 scope 候选交原 scope 作者，沿返回的 `--prepare-scope … --overwrite` **整份重算**，再走原严格出生校验；不只换 hash，不重派已合格设计。已有 child/冻结范围仍按原规则处理。本批不提供未开工 child 输入纠错或历史 root 阶段字段 override 迁移。

新 root 的请求动作只保存原输入明确给定的阶段，未给时不注入默认六阶段或 coding；既有起止边界、真实 workflow 与预算含义保持，边界不能反推成用户明确动作。CU 仍按真实请求和原范围解析器准备，用户明确动作、验收设备层、性能待定及视觉义务不因缺工具删除。`--impact-behavior-change` 指最终用户在运行产品上可观察/操作到的变化；内部函数变化或正式分类本身不等于 true，未知不默认 false。

消费者集成新发布件后沿原 framework-init UPDATE 刷新入口和 Skill/adapter 模板；历史 manifest/events、蓝图、CU 与完成证据不人工改写。缺独立质询、后台或工具能力如实披露。开发回归不代表真实 CLI、宿主或设备验收，真实验收须在宿主干净环境另行运行。

## 3.1.0 调用完成识别与链外进度（plan a7b615ff）

视觉探测、设计修复和超时棘轮与正式阶段共用调用完成判据：没有 waiting、failed、跳过或明确失败事实时，退出 0 或已观测完成终态均可进入原后续核验。完成后清理返回非零不再单独否定完成，原退出码照常保留；超时、静默终止、spawn 错误与失败终态仍优先。完成识别不替代答卷判卷、独立质询、设计校验、授权或正式发布。

独立质询完成后仍对当前必需范围给出合法 `blocker` 时，原发布边界拒绝发布并保留范围与理由；`open_decision` 保持既有延期语义。会话链外 `waiting` 不再遮住原阶段已完成的作者调用，恢复沿原验证入口消费当前事务，不重派主阶段作者，也不给 waiting 完成资格。这两处补修沿既有质询/恢复边界执行，不新增状态、检查 ID 或授权。

`goal-status` / `goal-monitor` 的链外工作面、日志、证据与截止改读同一次调用。后台设计修复/核实展示该调用的日志；会话使用已签请求/报告作为证据，无日志时保持 missing，不借旧阶段日志判断停滞。阶段起点、尝试数、总预算和监控熔断不变。

消费者集成新发布件即可，无需手改历史事件或重跑已完成任务。旧 exit0 事件继续兼容；没有完成观测的旧 exit1 不事后推成成功。本批开发对照不替代宿主或真机验收。

## 3.1.0 当前验收事实、必修送达与有界补核（plan c6ae8b4f）

阶段的原始检查/verifier 总判继续保留；当前是否修复、补核、交接或披露统一读取共同处置。原总 PASS、closed 或旧有效回执不能遮住真实本职必修，建议也不因 MAJOR 标签自动升级。旧发现未核当前有效验收反证时，先交原验证方补核；冻结执行、断言、生产调用关系和源码/测试绑定支持有据关闭，不因文档预测落后重跑业务。真实接口、验收或执行条件变化仍须受影响复验。

同阶段任务和诊断随现有 request/prompt 完整送达。引用支持唯一可定位的项目/Feature 相对路径，坏引用保留具体诊断，其余有效引用继续使用。纯补核复用合法下游来源，不改 facts 建立头部，也不宣称其它阶段的阅读是本作者已读。

恢复可从已 settled、对应原 gate PASS 且外层只因待重核旧发现 FAIL 的 invoke 直接补 gate/核实；真实 gate FAIL、负面来源不明或业务输入失效不适用。纯补核/gate/转录不算内容返修，模型调用与墙钟仍累计；必要核实达到总轮数后，无需模型且墙钟允许的 closure/finalizer 可继续，不能启动超额模型调用。runner 不自行提额，既有显式授权和 `--override-manifest` 边界不变。

消费者集成新发布件后沿原 framework-init UPDATE 刷新 Skill bridge、Claude phase-executor/verifier 及生成的 Codex verifier 角色。Codex 作者仍由 Skill/prompt 提供，不新增 phase-executor TOML。历史报告、事件、预算和业务源码不需人工改写；开发回放不代表宿主已验证，原 run 接续仍按实际发布安排执行。

## 3.1.0 完成与发布分立、调用事实与共同授权（plan 6fd6c8c1）

**行为变化（消费者可见）**：

- **普通完成不再被可披露的发布残差撤销。** 视觉/资源轴的软降级（UNVERIFIED/STALE/MISSING）
  与开放视觉债务按披露处理：Feature 完成、`assessFeature.complete`、CU `VALID` 与接续判断
  可以成立；`release_readiness` 仍为 `BLOCKED`，债务保留，轴不会被改写成 PASS。真正必修
  （blocker、明确 hard 视觉、T8 确定性 major、缺少必需文本、真实断言失败、能力/执行缺口、
  证据过期、closure 不完整、已核实且仍适用的发现）继续阻断普通完成。旧的“所有
  `required_for_release` 轴非 PASS 一律挡普通完成”不再成立。
- **run 终态不再用“末尾只算 PARTIAL”作出口。** 全链通过且只剩披露项时，run 收在
  `CHAIN_SLICE_COMPLETED` 并生成正式完成原件；完成原件链条与实际有效范围一致。
- **恢复优先资格不再只认 `phase_halt`。** settled + `harness_end` +
  `phase_verdict(action=halt, failure_kind=framework_bug)` 同样表示“作者已完成、只差验证”，
  恢复只补正式 gate，不新增作者轮；会话报告与后台调用使用同一判据。
- **同调用失败不再重复真机执行。** UT/testing 记录现成的 `goal_invocation` 三元组；同一
  run/phase/attempt、同一执行键、冻结执行事实完整的产品失败会被正式 gate 直接消费，
  FAIL/用例/步骤与候选保持一致。新 attempt、输入变化、`--force-device` 或原设备障碍解除
  仍真跑；成功复用语义不变。
- **后台 `--detach` 的无人值守授权归一。** 首次与 `--resume … --detach`（含 supervisor
  同式重启）在启动入口转换成共同授权输入，并通过既有非持久 `--authorize-autonomy`
  透传给子进程；`--detached-child`、进程 owner、`manifest.unattended`、`approval_mode=never`
  本身不授权。会话 `--authorize-autonomy` 与后台使用同一政策、同一等待条件与截止。
- **设备 testing 先等满足本次真机要求。** Goal 的设备 testing 在实际执行前等待满足需求的
  真机能力；未满足时保留等待与原调用预算，条件解除后沿原 run 继续。非设备请求仍按自己的
  能力要求执行，不因此增加真机要求。
- **前台完整交付的设计修订授权必须明确。** 未带 `--authorize-autonomy` 的前台/会话调用，
  不再从默认 `manifest.unattended`、进程 owner 或 `approval_mode=never` 推断静默改设计授权；
  原需求内需要设计修订时，仍交设计责任方确认，不会静默发布设计修订。

**消费者需要做什么**：一般无需迁移。若外部工具/脚本直接读取旧假设（以
`release_readiness=BLOCKED` 推断 Feature 未完成、以 `run_end=PARTIAL` 推断完成不可签发、
或自行把 `quality_axis_verified` 当普通完成必修），应改为读取完成原件 /
`assessFeature`（Feature 完成）与 `release_readiness`/债务（发布资格）两个结论。
历史原件与事件不改写；旧 plan/verifier 材料继续按既有证据/责任规则处理。

## 3.1.0 会话交接与存量完整交付

公开常驻 stdin 协议及 `--drive-round` 方案退役。旧活跃 stdin 调用不能热换协议：先以旧发布件收尾或按原机制安全停放，再从同一请求及已验证记录迁入。旧无 run 未完成范围由既有 prepare-run 出生/转交入口正式交给 run，保留有效成果和原件，不新建并行施工；旧 completion 原件只读，不补历史事件，不再产生新的无 run/manual_fallback 完整交付。

控制命令只显示原件引用与短状态；完整 instruction、原身份、准确自检命令及原快照保存在本 run 原件。重领先查已有产物，不重做；已归档报告只补正式验证，不伪造 process-settled。按返回的 gate 时限/清理预留设置工具 timeout，或等待同一宿主原生任务句柄终态；不重复 report 催进度，不自造等待器。长日志在本 run 日志路径读取。

完整交付明确全权时，主 Agent 从可信原用户授权在 attended prepare/每次 next/report 重传非持久 `--authorize-autonomy`；新会话先恢复原授权，无可信依据或冲突才询问。默认 never/goal_mode、日志或打印命令不授全权。原目标内设计/CU/必要架构修订仍由设计 owner 独立质询、检查、发布/重绑。默认额度变更沿现有 `--override-manifest`，覆盖前核全部差异；预算批准不授设计权，累计不清零、用户总上限不破、无进展守卫不解除。detached 保留既有完整交付设计授权，默认提额仍须明确不要询问。

## 3.1.0：产物契约、验证缺口与责任修订（7d9c2e41）

用户 2026-10-23 裁决取代 07-16 P0-3 的无差别首触停机。适用 checker 抛异常表示该项未执行/结论未知：保留原必需性及 framework_bug/framework_internal/framework_blocked，以 SKIP 如实报告；必需证据未齐时阶段 INCOMPLETE/open，完成与发布不通过。独立且已授权的工作按真实依赖继续，依赖缺失结论的工作等待；真实产品 FAIL、框架发布件写保护、授权、秘密/不可逆动作及硬预算不变。宿主 Agent 不得改 framework 绕过；修后沿原恢复接口按影响复验，复用仍有效结果，不重置原请求义务或消耗。历史事故记录不改写。

只有明确标注 framework_bug/framework_internal，或 device_blocked/externalBlocked/capability_missing 的未执行缺口，才按其必需性影响完成并沿既有框架或外部等待路径恢复。未分类的旧 BLOCKER SKIP 继续进入 `blocking_skips` 供 verifier 复核，不因 severity 或缺少新标签自动改成 FAIL、INCOMPLETE 或作者返修；旧 PASS 保持兼容。真实 FAIL 保留原责任，n/a 与已披露项保持原语义。

use-cases 的 calls 兼容非空字符串与非空有序字符串列表，内部统一列表并保留全部项及重复；coordinator/ui/trigger 等仍是单值字符串。公共内容入口覆盖文件、supplied、蓝图片段与合并产物，无法无歧义整理的形状反馈原 owner；无需为了升级改写合法旧文件或重签旧哈希。

spec/plan 在合法 Agent 调用准备窗口分别投影 acceptance 与 contracts/use-cases，保留兼容增量；冲突不覆盖，交原阶段或设计 owner。spec/plan 当前结构化检视中的必需验收问题经原 issue-verification、当前材料与真实责任核实派修/有据拒修，不新增 plan 问题文件，不把全部 MAJOR 建议升级。checks 新增可选 acceptance_ids/affected_files；旧合法报告缺字段时保留原发现并回原独立 verifier 补核，显式 acceptance_ids: [] 表示建议。Page 具名定位与 UT 可执行性分开，unit/both 业务义务不降成仅真机。

coding 现在允许对本次实现直接引发的既有测试类型/import/数据/替身作有限兼容修补，有无独立 UT 均适用；既有用例定义和断言须经 `coding_existing_test_preserved` 原样保留，不得新增测试/断言或跳过。新增或改变测试仍归 UT；无法确认真实前置原件时交 UT 核验。旧误派测试字节可由真实 UT 沿晚于误写的有效 manifest 核验采纳，不要求再改一遍；新越权写入仍使其失效。返修保留原 facts 建立者、基线及合法历史源码写入，下游仅添本阶段 delta；真实重建仍回原建立者。

coding 现在可按需产出 `coding/upstream-issues.md`，UT 继续使用 `ut/testability-audit.md`。缺席不新增必需产物或完成义务；有当前具体证据的上游提案通过原 verifier 逐条核实后，沿原候选/范围修订或设计 owner 链处理。编译/测试 FAIL 和未执行检查保留，关闭的 verifier 不自动启用。owner 可按目标引文或经独立核实的当前事实拒修，理由返回原阶段；旧 subject 不能重派，原身份与累计预算不变。旧产物无需补空文件。

实施文件与模块清单现在是预测，不再逐项许可。普通源码、资源和路由接线依据原需求真实边界实施，检查与 review 读取实际改动；公共接口、架构、明确禁止和阶段职责仍保持。正常 CU 接受/修订会先派生既有依赖闭包再验证发布；未决设计不会自动获批。结构台账缺项仅披露，实际结构仍须独立验证。

## 5bddfc4a：交付规则与责任恢复

无人值守完整交付时，原需求内的蓝图/CU与必要架构变更由 runner 交设计 owner 静默修订、隔离质询、检查、发布和重绑后继续；不需要个人 B1 开关，不由 plan/coding 或外层主 Agent 就地自授。有人在场沿原确认流程。改变原需求或实质验收、真实秘密/不可逆外部动作、突破用户总预算或明确禁止仍须用户决定。

正常源码、资源和UT产出按既有所有权承接，阶段门、assess与恢复消费同一证据；coding不提前索取UT文件。缺入口声明回定义方，真实接入错误回coding。静态unknown保留未确认并进入review/适用真机验证，不与已证实fail混判；共享出口库存由框架按源码重建，先刷新再取本次输入，避免框架把自己的刷新误报为输入过期，策展不自动修改。

可信修复候选重开义务时，不用问题出现前的 PASS 补回证明；范围修订后的派修使用原返修窗口，保留候选指纹、拒修依据和原熔断/预算。无稳定 ID 的记录也按权威已声明字段对齐，允许补齐 `entry_symbol` 等不冲突字段，不能改变实质规格或公共契约，私有实施预测不作权限。

## 3.1.0：系统引导设备恢复与 UT 同轮收口

设备门、UT/testing 归因和恢复探针共用未锁屏快照的焦点窗口归属，识别系统开机/升级引导；解锁后重新取样。框架不会代点引导，等待开始即显示人工动作，窗口内解除后先重跑未完成阶段；超时走既有恢复入口。原因未知不宣称排除代码原因，unsigned 包存在也不等于 signed 缺失。

现有 UT execution-key 记录可选携带已签发的 run/phase/attempt 身份。同轮同输入的完整失败可用于正式收口，仍判失败且不重复真跑；旧记录、普通请求、不同身份或恢复请求不沿用失败。解除引导后同键同 attempt 也重新执行。无需迁移历史记录，成功复用不变。

## 3.1.0：宿主恢复、设备诊断与预算交接

阶段是否已满足由现有义务、有效证明和修订/回退事实共同派生；旧 PASS 不再关闭后来新增或重开的修复任务。出生 manifest、历史事件和身份摘要保持原样，不需要手工迁移；普通回退按授权域找到 owner，单职责请求不扩权。正常下游测试文件/报告仍按原产物归属处理。

设计写集需要调整时交设计 owner；无人值守原需求内自动修订蓝图/CU和必要架构配置，真实授权边界不变。资源键误写和已授权漏列仍由 plan 修。共用投影在交接时指出已有文件的实际大小写，不要求新文件预先存在，coding 写域保持严格。

UT 没有返回执行结果时附本次 faultlog/hilog 诊断；未知原因走执行链诊断，明确锁屏走设备恢复，有本应用新增崩溃才进入对应代码诊断。同键同因重复失败提示停止并上报，不把失败当成功复用。设备等待超时真正停放，恢复后先补未完成 UT。

预算耗尽时后继不出生，说明指向现存 run 的 manifest；获准改预算后带 `--override-manifest` 重发同一请求，累计消耗不清零。文本状态也显示原因与墙钟。停机等待不计入，运行会话内合盖/睡眠仍计时；无人值守长跑请接电源并关闭睡眠。

## 3.1.0：需求材料归属与临时候选清理

需求相关材料归所属蓝图/Feature：蓝图临时件放既有 `blueprint/` 内，CU/legacy Feature 临时件放其 `tmp/`；正式产物和已引用证据沿原路径保留，无关需求的一次性诊断放系统临时目录。独立 request、compile、`_adhoc` 报告路径不变，详见[材料归属与清理](skills/reference/consumer-framework-boundary.md#材料归属与临时文件清理)。`check:change-unit --accept-candidates` 接受成功后会删除传入的临时候选文件，即使后续 readiness 未通过；拒绝时保留，清理失败只提示，已接受 CU 后续使用 `--readiness`。新规则不自动迁移或删除历史文件；历史材料按归属与引用情况另行处理。

## 3.1.0 日常入口与独立工程编译

- 集成候选/正式发布件后运行 framework-init UPDATE 刷新宿主入口；review、UT、设备技能描述支持无 Feature 目标，并保留“解锁手机 / 唤醒设备”。Claude 内置 `/review` 别名仍不接管，使用自然语言或项目 `/code-review`。
- 在 `framework/harness` 执行 `npm run compile -- --project-root <宿主根> --json`；只做当前工程级构建，不要求 diff、Feature 或 correction-init，也不接受按模块编译。日志默认写到宿主 `doc/reports/compile/`。
- 显式 adhoc 综合检查的报告和构建日志改到宿主 `doc/reports/_adhoc/`；旧报告保留原处，不移动删除。
- 恢复既有预期的普通维护不自动重开已完成 Feature；旧指针仅在完成记录可信时排除，drift 不影响排除，receipt-only 历史任务仍保留现有归属。显式正式重新交付继续使用原有范围与 successor。
- review、UT、真机用例设计在现有 Skill/reference 中共享方法。只审查、解释或设计用例可直接交付，不要求 Feature、facts 或六章报告；实际写/跑测试或要求 checker 校验报告时继续使用现有 request CLI，正式阶段仍履行原绑定契约与完成义务。
- UT 在第一次写入前消费 prepare 返回的落点、载体与 gaps；原授权覆盖的载体准备继续执行，超出授权才说明并确认。测试预期可引用用户原文或既有有效要求，现状刻画单列。真机用例可从 bug/行为说明推导，验证修复须对应当前构建；导航成功不等于业务预期通过。


本文描述**实例工程**集成新版 Maison 发布件或配置演进时的预期做法。详细操作以 Skill 正文为准。

## 3.1.0：蓝图人读设计文档默认交付与修订同步

供人评审的蓝图交付（含仅定稿蓝图、尚无 CU）默认包含蓝图同目录 `component-blueprint.review.md`（格式 @12），正文按评审问题讲方案，4+1 继续用于建模/质询并在同文档参考对照。业务施工拆分留正文，精确字段、接口、存储、验收、分支、文件授权映射及追溯留参考。旧投影或缺失文档执行 `cd framework/harness` 后运行 `npm run check:component-blueprint -- --project-root <宿主根> --blueprint <id> --write-review` 即可重建，无需改 canonical revision。草稿显示真实准入与缺口；默认 checker 只读输出文档与 reader_guide 诊断。蓝图/CU 内容修改后本次结束前重建，接受、readiness、整批持锁调和及 B1 自动刷新；文档故障不回滚设计或改变业务判定。宿主无需另拼 CU 附件，可选外部归档仍独立。

原字段已可读就直接用，仅改表达优先可选 `review_summary.reader_guide`，不强制每节新建 guide；修改原字段仍是设计修订，会使说明摘要过期，也可能改变整蓝图引用的 CU 摘要。来源引用/图位置与写法见 [P1 写作指引](skills/reference/app-component-blueprint-workflow.md#按评审问题写说明)。原设计 agent 同次完成可渲染草稿、图与说明，复核后运行独立只读 `--reader-guide-digest`，记录 source_digest，先 `--write-review --json`，再派既有独立质询；读者不继承父上下文 YAML/设计摘要，先只读首屏复述现状、变化、结果与范围、正文答八问，完成前不读 YAML，之后按原 scope 核源。八问适用缺口须由作者在一轮定向修订中处理，仍未解决就明确披露、不冒称阅读通过；每次作者修订后按来源变化复核摘要并重渲，既有质询复核都通读当前正文，只核修改行为跨段一致与裁决依据；无需预判最后一轮，不重做八问。草稿不要求先过含质询结果的完整准入；checker FAIL 与 review_document current/refreshed 分别报告，真正解析/来源及其它 BLOCKER 仍按原规则处理。产品非目标与本次只执行设计的阶段状态分开，第8节固定作者开场加 canonical 决策逐项名称/选择/理由/已有被否方案，组件选型标题优先已有 target_ref 目标 label/name，按[组件资产五级选型](docs/concepts/component-assets.md#五级选型)显示中文，custom 无 component_ref 属正常、不报“组件：未记录”，已有引用保留；所选代价仅用已有来源、不反推被否方案缺陷，被否理由/缺陷同值一次、异值分列或分行保留；第13节固定在作者说明后列当前 headless_assumed 术语、review_summary.must_review 与带真实状态的 gaps，导读不遮蔽，不将假定/未决说成已确认/已裁决；摘要施工只链接第 11 节。恢复速查用 guide.prose 的 Markdown 短表，每行带实际 BD 编号和 source_refs，解释发生什么、用户看到什么、数据是否保存、如何继续，不改精确预期或补造行为。同轮 `--write-review --json` 复用既有逐条自身内容/形状规则，以 WARN 指出 canonical acceptance/contracts/use_cases 的路径/缺键；作者按[P1 已发布字段与边界](skills/reference/app-component-blueprint-workflow.md#5-写作检查与本地交付)回原承载修正、重渲，不加别名或自动改数据。该接点不要求 CU/Feature/整图合并/授权判断，不要求补齐空集合、派生身份或 state_management.data/holder 必填；原拆 CU/readiness/阶段检查按原 id/级别保留。feature/source 由派生补写，schema_version 不自动补；最终 use-cases 产物必须有版本，合法分散片段可由其中一个提供，不逐片段强制。蓝图至少一个可消费 use_cases map 片段有非空用例条目数组，而所有片段（包括根 blueprint 直接目标上的片段）均未按原消费者有无判定提供 schema_version 时，只报一条 WARN，定位首个含用例片段并说明整图扫描边界；无用例内容或任一片段供版本（含仅版本片段）不报。不新增版本值/类型检查、不实现合并器；具体 CU 选择、版本冲突仍由原消费链判断，零 WARN 不代表每个 CU 均可派生，不改变 admission/readiness 或原消费级别。artifact schema 只描述兼容身份/形状，用例按适用 profile 已发布的[业务 UT 用例模板](profiles/hmos-app/skills/business-ut/templates/use-cases-schema.md)及原消费规则填写，指引不写死版本值。无 guide 或摘要失效时文首提示并回退当前事实，不加 admission/readiness/运行门禁。生成器不代写、不盖摘要，自动刷新增加模型调用为 0；B1 只改授权草稿，公开摘要命令只读 canonical，框架后续登记的根 provenance 参与摘要。当前 B1 流程保留原摘要、发布后提示需更新，由后续 component-design 复核已发布 canonical 再记录摘要，不扩草稿授权或停止 run。

无图像时仍从评审 Markdown 内 Mermaid 核实现时序的界面步骤/一次跨层交互粒度及衔接，总览例外限旅程/角色关系，仅字号/布局/是否需放大标未核验，不跳过整项图审查。图错章或一段未回答章内问题须指出，段落少本身不失败。写作者按一个界面步骤或一次跨层交互拆实现时序，不把入口到完成视为一件事；一次保存可跨页面、业务对象、Repository、实际 helper/数据库并完整返回，不按方法或 ordered_step 机械拆。成功完成与失败退出分别讲，可在同图分支、不要求两图；例子分为“打开验证码”“提交、保存并显示结果”“结果页点击完成后清栈、首页刷新”三个界面步骤，分别说明、配图，保存链本身不按层拆。调用返回指返回值或回调回到调用方，不包括用户之后点击完成引发的导航返回。保留返回和段间交接。端到端只用于旅程总览/角色关系图，不套实现时序拆分要求，不能把全过程实现图改名总览来豁免；中文意图优先，代码名必要时括注；图前导读并用现有 graph_ids 就近编排，正常预览宽度实读，不以放大或语法通过替代可读验收。界面各写 journey 小节并精确引用对应图片登记单项，角色从已有职责/调用事实解释、类名作对照、方法目录留参考；接口映射须与模型字段一致，不同图中的调用责任须一致，由原作者与既有质询核源；本批不新增机器语义检查。职责只在主责处说明，正文文件落点只用一份目录树，CU 精确范围仍可查。同图首次绘制、后续引用保留图名回链，不设章节优先级，图就近放第 4 节本身不算错误；source_refs 可按 acceptance 对象、三类数组或单项限定编号归属，不必逐 ID 堆来源，不借其它目标同号条目补链接。各节只引用相关来源，设计依据聚合到一个完整参考入口。普通正文汉字间及中文全角标点后多余空格由渲染统一处理，不靠 YAML 字面块规避。决定与 generated_graphs 使用现有 label 写中文名称，稳定 decision_id/graph_id 不变；缺 label 沿原回退，不自动翻译或新增检查。App 根问题与独立质询的回答使用中文，代码/API 名可保留。这些是写作与编排要求，不新增图规模硬门、字段或协议。

发现时把需求中的已有页面或入口对应到实际代码对象：按需核标题资源的实际使用、路由/入口链与相关前序需求，沿既有 facts/provenance 记录依据，不新增页面登记字段。代码用于识别现有对象，不替代目标需求；有充分依据就自主判断，确实无法确定才按既有假定/待确认处理，不能用“否则无法满足”自证。只查本次相关对象，不要求凑齐所有证据或运行编译/设备测试。

主 agent 按 [P1 §4 派发条目](skills/reference/app-component-blueprint-workflow.md#4-质询准入与调和)把通用规则及材料位置写进实际质询任务，明确转达核已有页面/入口证据对应，以及每次修订重渲后的正文通读要求，不依赖质询者自行读 P1，也不附父设计结论或目标样稿。先只读首屏/正文答八问，答完前不读参考区、YAML 或需求原文；之后首次逐条对照本次适用原需求、有效人类裁决、最终设计与验收，沿原报告引原句/出处及设计/验收位置。质询者提删除/收窄明示数据交接、跳转或清栈前，先引原句及适用裁决、说明风险，给兼顾原行为和约束的替代；无法兼顾或缺依据沿已有未决决定/待确认说明，不能直接删后闭项，不把具体交接实现固化为模板。

作者采纳质询意见须核需求与授权，换实现仍须满足原行为；明示数据交接、跳转或清栈同步步骤、旅程、图及数据生命周期，核谁持有/谁接收/交接渠道/何时清理及失败时没有写入标识的情形，不强制明文路由参数。必要偏离沿原待确认承载写明原要求、拟变更、理由和影响，无用户或既有明确授权不得删除或记已裁决，读者建议和作者核对本身均不构成人类授权。返修核旧意见与直接影响的原要求/验收；每次作者修订并重渲后，该轮质询复核都从头读到“技术与追溯参考”之前，只核修改行为在各处一致、无依据推断或待确认处理不冒充已定。无变化且已读当前稿无需重复；复核后再改根契约等并重渲，旧阅读不能代表新稿通过，仍按同一规则复核。不重做完整八问、全需求/源码审查，不新增文件、状态、强制调用轮次、评分或门禁。真实回归保持用户原话术和需求，不手修测试宿主或降低需求来宣称框架通过；派发原文可见时核原文，加密等原因不可见则如实标原文未核验，按质询实际是否引原句、给保需求替代或沿原承载待确认判断，不仅因不可见卡住验收，也不声称已读原文。未发生删减建议不刻意制造，仍核最终设计保留原要求。

物理表结构按已发布根 `contracts[].table_schema` 约定承载，其它结构位置误写仅 WARN 指明实际路径及正确位置，不自动搬数据、不扩节点兼容/别名/schema、不影响 admission/readiness。合法根级双形状不报错位，未声明不告缺失，说明/引用/代码字符串中的同名词不算声明，其它独立 BLOCKER 照旧。

纯 reader_guide 润色只从蓝图目标的 CU/Feature 业务摘要排除该精确子树，文档精确 SHA 与内容仍变化。已有带戳 spec/plan 沿原调和与安全刷新更新来源身份、保留正文与合法补充字节，完整等价依据不足回责任阶段；流程/契约/验收/ordered_steps 真变化不按润色放行。仅补说明从现有 canonical 继续，不重做源码发现、不启动施工。

新需求在设计期给可引用目标写入已有 acceptance/contracts/use_cases，spec/plan 直接消费 typed 投影，只补未声明的本职责内容，叙述文件按 required_outputs 产出。引用目标会整体继承内容：共享目标只放所有引用 CU 都承担的验收/写集/用例，专属验收/files/用例放独占目标；整个 contracts.change_unit 只落 Feature，先复用合法映射或由原 writer 从设计作者临时交回的已定引用确定生成，真实未决项才交 plan；数组按原行身份合并，对象只接受完全相等内容，不逐键拼接。无 ui-spec 依据的 P0 真机验收不编 UI 流程/检查点，spec 取得真实依据后只补缺键，保留原权威预期与现有门禁。存量合法手写产物不强制迁移或静默覆盖。

正常交接不运行 prepare-blueprint-design 提前物化 Feature 文件；spec/plan 消费推导输入并各写本阶段产物。蓝图仍保留设计 facts、验收、模型、接口与 files，change_unit 由 plan 负责且不进入蓝图设计投影；缺有效 Feature 映射仍需 plan。投影带用例时 plan 必须写 use-cases.yaml 供业务 UT，required_outputs 不只看原文件存在。旧 expected_boundary_calls 经共同入口归一到 expected_port_calls，两键冲突诊断。已有带戳文件可沿同一权威对齐合法补充；只有设计/CU 内容未变才仅刷新来源/引用身份并保留补充原字节，真实变化退责任、不 merge。

仅身份刷新必须有可用等价证明：复用已冻结 Feature contracts 的真实 CU 映射绑定，展开 CU 与完整设计目标；acceptance 子集相等不够。缺映射/冻结依据、冻结后阶段文件已变或不能证明完整内容不变时，该 Feature 全部文件保留原字节，合法 canonical CU 指针仍升版，不拖累兄弟 CU。旧 Feature 映射/来源戳沿既有绑定缺口回责任阶段：acceptance 回 spec，contracts/use-cases 回 plan；真正无效的 canonical 设计仍交 design owner。充分证明只更新身份并保留补充，实际 I/O/原子写/校验失败仍按原事务回滚。

SpecLoader 只在本阶段 `required_outputs` 声明的文件上优先读实体：harness 必须检查阶段实际交付，投影不能替代产物；其它输入维持 resolver 已验证/绑定的值，避免旧物理文件覆盖当前设计推导或冻结输入。UT/testing 的用例仍须实际读取 plan 交付的文件。

同一未完成交付的未退役 CU，仅无运行或已停住时支持 consumer 同 ID 内容修订，保留 Feature/目录、框架 revision +1；running/锁竞争 busy，普通再接受仍拒绝覆盖。曾完成现为 INCOMPLETE、成功终局缺投影、损坏记录或退役前身不能走未完成修订；原义务补证据沿原 successor，完成后新工作与拆分/合并/迁移用新 CU。修订后旧业务产物保留，通过既有 cu:feature-binding/合同 binding 缺口回 plan 恢复，保留历史、出生 manifest 与累计预算。

CU 目的、交付与安全中间态在原字段写完整句子，保持职责含义、依赖、写集与身份；已接受 CU 的文字润色也走上述资格与既有 consumer API，不直改 canonical、不写入蓝图 guide。当前没有修订 CLI，既有 `reviseChangeUnitContent` 的临候选与调用示例见[蓝图设计输入](docs/concepts/blueprint-design-inputs.md#未完成-cu-内容修订)，不能用 `--accept-candidates` 覆盖已有单元。

停住的 HALTED/DEFERRED run 只有出生时所绑 canonical CU hash 已变化、且存在原 binding 缺口时，才沿既有 successor 接回 plan；contracts artifact 冻结绑定始终登记实际 canonical CU 依赖。不根据 contracts 内的引用猜出生 hash，不改出生 manifest；普通映射错误和已完成 holder 不据此当作新 CU 内容修订。

蓝图/CU 能力此前未发布；本节是 3.1.0 新能力说明，不提供未发布 CU 旧冻结格式的迁移兼容。3.0.0 通用 Feature/requirement/路径恢复及 derive.codebase 已发布输入的顺序兼容保持。

背景/目标/范围、被否方案、术语含义、旅程、部署参与方/协同、质量/数据生命周期六类表达仍可选，坏形状只 WARN，蓝图 schema 不变。真正缺失每节集中一行，明确未知/不适用分开；有值不能假报“未记录”，false/0 保留，不产空表/整空列，陌生业务键只展一层而非递归 dump。模型字段可选 description/source_ref 保持透传，不授予写权限。文档只读取 canonical 蓝图/CU；readiness 同样检查 canonical 内容，absent 列补设计责任，invalid 按原原因 not-ready。阶段 use-cases 未对齐由原定义缺口/plan 对齐门处理，不反校验蓝图；已删除 pure 模式。

正文不再固定 4+1 顺序。三类确定性图仍分别来自 canonical relations、各分支 expected_phase_seq 相邻项及 contracts 根级 module_dependencies。阶段按起止对去重保留全部分支来源，首分支只具名作展示基准，不假定到 Success 已含完成；模块图保留真实声明与未知依赖模块、不合成冲突并集。复用 flowchart/parser，不从 phases 排列造边。页面清单、集中截图及 journey_steps 完成后去向表不推路由；每张登记图片一次，renderer 不读外部图片字节作新设计/绑定输入。

完整调用在设计期写入 flow contracts.state_management[].ordered_steps（仍为 string[]）：页面→业务对象→Repository→实际 helper/数据库，逐条明确 caller/callee、参数/结果、等待/回调、关键失败和完成/导航/消费者，typed 接口与根存储契约同源。设计 agent 同次生成既有 generated_graphs sequenceDiagram，原 runtime 独立质询核图文一致；graph_id 对应 derived_results.result_id，复用原 revision/指纹/状态，事实变化按原修订重生成。renderer 只校验展示，不从 user_sequence/expected_port_calls 猜调用者，不新建交互字段/schema/独立图真源或每箭头顶层 relation。

默认画旅程总览与角色关系图；只有一两步的简单旅程或一两个角色的简单协作可说明原因省略对应总览，不设机器图数门。两类图由作者按明确旅程顺序及原调用/责任事实写入 generated_graphs，用 graph_ids 就近；中文角色与消息意图在前，类名/方法必要时括注，不猜连线。flowchart 子集仅含 flowchart/graph 方向声明、ASCII id、`id["标签"]`、`-->`、`-->|标签|`，无 `{}`、subgraph 或注释。支持的时序语法及短例见 [P1 图写作](skills/reference/app-component-blueprint-workflow.md#完整调用设计与时序图)。时序图及 relation_refs 缺省/空数组的作者展示图自身超子集/端点/块/坏地址只 WARN，原流程/graph_ids 位置说明原因且不展示、不影响 admission/readiness；有 relation_refs 的关系结构图仍 BLOCKER，真实关系/canonical/契约/来源检查不削弱。缺派生结果或 stale 的时序图提示重建、不展示；缺图不加门也不证明人读完整。根 table_schema 同时读取旧单表及库级 tables[]，保留库名/版本/安全/加密、列 description、主键、约束、升级与来源，约定见[蓝图设计输入](docs/concepts/blueprint-design-inputs.md#存储内容约定)。designOnly 不检查未来 plan.design_ref_mappings 所支撑的 componentProjectionErrors，plan 及后续完整保留原组件映射门。

完整 AC/BD/NFR 与 files、施工精确映射在同文档参考只完整展示一次，正文验收主题与 CU 用来源限定编号/链接保留实际范围；两个目标各自 AC-1 保留。正文标签使用已有可读名称/短 ID，框架状态中文化，锚点/链接目标保留；身份/准入/来源/机制说明集中参考入口，说明缺失/过期提示在文首，不改 API/类型/自由业务状态语义。

已有合法 generated_graphs 无实际展示出口时，每图一条遗漏 WARN，含 canonical 路径、graph_id/可读名称，文本/JSON/评审参考同源提示作者在合适说明小节引用。判断与 renderer 共用解析后生效 sections 的正文放置、对应视图结构参考、未放置时序参考兜底；失效说明中的原始 graph_ids 不算放置，已在任一出口显示则不报。视图不适用或核实未变会提前返回，影响待确认仍可能展示，不能仅凭 relation_refs 非空认定已显示；原 source_view_id、视图存在性与选择条件继续生效。坏图/按原规则过期或缺派生依据的图不重复报遗漏，flowchart 不新增 derived_results 要求。提醒不自动放图或改 canonical，不要求缺图补画、不改兜底，不增加状态、准入或 readiness 门，参考已展示无需复制进正文消 WARN。

新设计沿现有 [P1 写作问题](skills/reference/app-component-blueprint-workflow.md#2-写入同一蓝图) 补深：术语 meaning 由 glossary 说明结合需求提炼，sample_usage 仅作消歧；表级契约与 data_domains.security/既有叙述说明库名/版本、安全/加密、主键唯一、升级与敏感字段。真实失败/中断先核已有 boundaries/failure_recovery，再补确实缺失项，不给 mock 编外部故障；错误/幂等键及涉及跨会话重复卡时的策略/主键明确。quality_attributes 对兼容、安全隐私、UX 深浅色/无障碍、打点、性能给实际结论，不涉及给理由、不凑阈值；App lens/质询也用中文（代码/API 名可保留）。这些是现有写作与质询深化，不增加机器字段/门禁、不削弱原 typed/来源/授权检查；重建旧文档不会自动补缺失设计，真实效果仍需宿主实读。

运行 spec 时的 acceptance 派生也共用目标选取/合并，会更早暴露 contracts/use_cases 的来源或合并冲突及用例坏 schema；这不只影响 readiness，既有 B1/B2 分类与恢复规则不变。

deployment 继续按部件固有平台/进程/独立持久化/外部边界裁决，不随需求切换。外部节点只记 current=target 的当前事实；根级契约和指向外部节点的 relation 由消费 CU 认领本部件侧证据，未消费的外部施工用 gap/blocker 或 coordination/rollout 表达。适用时纯本地场景也引用本部件运行节点。结构图只画已有显式关系、无效图披露原因；代码骨架不入蓝图。字段形状、交接失败与样例见[宿主适配指南](docs/operations/component-design-host-adaptation.md)和[蓝图设计输入](docs/concepts/blueprint-design-inputs.md)。

正文去重只复用已证明同源等价的 DTO/模型/UI/恢复/验收/写集，保留 required/nullable 等差异、来源与每 CU 精确 files；不全局删同值列、不按同名判等。直接数组和业务对象的数组值支持一层扁平记录：业务键值为字符串、数字、布尔值或 null 时，按原顺序逐项显示“键：值”，记录间清楚分隔；仅深层对象/数组成员保留占位，同数组其它扁平成员不丢，不递归展开或特判 errors 别名。标量数组、显式空字符串、null、空集合及原 Markdown 转义/链接保护保持。显式空对象/数组为“无”，false/0 保真，缺项后处理只消费 renderer 标记、不改作者文本；框架枚举按所在字段中文化，API/业务状态原样。隔离 A 保宿主 canonical/CU/图片原样、只验展示；B 明确另存补调用步骤/图的设计变体，不能把 B 增量混入 A 或宣称原样无数据凭空四图。前轮通过记录保留；本轮由用户在 SimulatedWalletForHmos-br 干净基线沿相同话术及任务边界从需求重走原设计路径，不另派写作 agent 产样稿、不修改当前宿主稿或由开发方重置现场；设计专项仍不代表端到端产品已验收。

## 3.1.0：运行配置退出业务内容证据，输入阻塞先回责任阶段（plan 8d4e6a21）

集成 Maison 校验后的发布件即可生效，无须手改旧 run、facts、回执或证据哈希。

- 新闭环只绑定当前需求及其真实来源，不再自动绑定全部历史 run manifest 的 JSON 字节。当前需求哈希算法不变，范围、源码、测试、构建与图像的原绑定继续有效。
- 旧证据先通过完整性与当前业务依据核验，再解释同 feature 权威 run 的自动控制输入；显式业务声明、输出、其它 feature、损坏/缺失 run 不获豁免。旧 evidence 与 facts baseline 保留原记录，缺依据或真实来源变化由责任阶段实际重验。
- 通过 `--visual-adapter <adapter> --visual-model <model> --override-manifest` 授权切换冻结 provider 后，业务输入有效的上游证据可继续复用；testing 必须调用新 provider，旧视觉结论不能代替补验。配置保存不代表 CLI/账号可用，unavailable、invalid 与真实视觉失败仍按原规则处理。
- facts 入场失败且盘面有链内上游缺口时，首次裁决沿既有回退事务给责任阶段执行机会；跨会话 settled 记录不能跳过已失效阶段。真正无进展、授权、写边界和累计硬预算保持原保护。
- 框架/gate 环境更新引起的必要重验仍会发生。本批自动回放覆盖旧证据和实际 provider 调用链；真实模型、账号及真机完成结果由独立宿主 H1 验证。

## 3.1.0：合法修改按写边界归属、外部能力缺席判延迟、返修先复看（行为变化，plan c3f8a2d7）

无须迁移宿主旧 run、旧报告或旧 facts；下列变化在更新发布件后的下一次启动 / 重算时生效。

- **facts 来源归属与运行时写入同一裁决**：facts 的来源 owner 不再只按 profile 声明的源码后缀判断。写边界判给当前实现阶段（coding）源码域的文件——模块包路径内的产品资源（如 `resources/base/element/string.json`），以及同处模块目录的 `README.md`、`oh-package.json5` 这类非源码文件——一律归 coding，coding 施工期间改它们只记"未登记精确 delta"的披露（WARN），不再判 `context_exploration_facts_source_stale` 阻断、逼出只重建 facts 的空转轮。写边界之外的文件行为不变：需求、`acceptance.yaml`、`contracts.yaml`、`context/facts.md` 即便列进 `contracts.files` 也不归 coding，改动仍阻断；不在写边界内的研究来源仍只认源码后缀。spec / plan 阶段还没有冻结施工绑定时，归属与此前逐字相同。
- **外部能力缺席判延迟，不再按产品失败重试**：testing 里视觉 provider 不可用（例如 CLI 登录过期）或 OCR 执行能力缺失，缺席事实沿同一条链传下去，各处只消费、不再各自重判：
  - 视觉绑定带 `repair_owner=capability`；证据义务门 `testing_channel_evidence_obligation`、`p0_coverage_integrity`、`p0_semantic_coverage_integrity` 在阻断来源**全部**是能力缺席时改用与 `visual_diff` 同一投影（`externalBlocked` / `capability_missing`，details 写"视觉能力缺席，非产品失败"）；`testing_run_status` 降为 WARN 并写 `partial_readiness: capability_missing`。只要还有真实产品失败、spec / coding 归属的缺口、无效 provider 证据，或有 P0 AC 没有任何关联用例，这些检查照旧 `FAIL`。
  - `test-report.md`：能力缺席导致未验证的 P0 视觉用例留在分母，表格状态记「跳过」、备注"未验证（能力缺席）"，不进缺陷清单、不算功能轴失败；总体写「有条件达标」+ 暂缓 gap"视觉轴能力缺席（视觉 provider 不可用或 OCR 执行能力缺失）：暂缓，非产品失败"，下一步建议改为恢复能力后重发同一请求。执行状态列仍只有 通过 / 失败 / 阻塞 / 跳过 四值，按状态列统计"跳过"的自写工具需结合备注区分能力缺席。`negative_verdict_closure`、报告裁决词集合不变。
  - 阶段 verdict 为 `INCOMPLETE`，run 终态 `DEFERRED_CAPABILITY_MISSING`（等待外部）。testing 被延迟时（停在本阶段，或它已是链尾）补一条与设备停放同形的 `phase_halt`，停机说明点名缺席的能力。**恢复能力后重新发起同一请求**：接回同一 run、testing 重新入队、由原检查重验，预算跨会话累计。框架不加 provider 探针、不自动探测恢复，也不声称 `external_condition_ready`；重发不受 5 分钟冷却，能力没恢复就重发只会再跑一轮 testing、再停一次。
  - **OCR 缺口的归因变化**：此前 OCR 执行能力缺失按工具链缺口（`toolchain`）判阶段 `FAIL`；现在与 provider 缺席走同一投影，归因变为 `external_block`，阶段裁决变为 `INCOMPLETE`、run 收成 `DEFERRED_CAPABILITY_MISSING`。两者都不盲重试、都不产修复候选；按停机分类统计 OCR 问题的自写工具请改读 `external_block`。
  - 链中段的延迟（下游照常推进）不加停放投影，收尾后恢复仍把该阶段算作已完成，与此前相同。
- **返修先复看再交回（不设门禁）**：coding 返修窗口收到候选（testing **或 review** 来源）且本 run 阶段链含需要设备的阶段时，提示词与 coding / device-testing Skill 要求：影响设备界面或交互的返修，条件具备时交回前须用当前构建复现相关状态并检查修复结果；条件不足时在 `coding/notes.md` 既有交回段记录尝试、障碍与剩余不确定性；同一页面一次有效复看可覆盖多条相关候选。此前该段标为"可选"、只在 testing 来源时给出。复看不替代 review → UT → testing，框架不检查 `_adhoc` 产物、缺诊断文件不阻断；工具入口（`adhoc-device-test --install-current-build` / `--measure-screen` / `--dump-ui-only`）不变。
- **冷却期"原停止说明"只看最近一次停止窗口**：取最新 `phase_halt` 的 `halt_guidance`，没有就取它的 `reason`；同一会话收尾的 `run_end` 不覆盖它；只有之后另起会话的启动期失败（`run_end.error`）才改用该错误。此前会跳过没有指引的新停机、引用更早一次停机的旧指引。
- **金丝雀调用失败附原因**：视觉金丝雀 invoke 非零退出且没有终态错误摘要时，error 追加 stderr 最后一行非空文字（去控制字符，≤500 字），不再只剩 `exitCode`。
- **验收边界**：外部缺席链用宿主真实 testing 产物（provider 缺席 + TC-004/005 失败）经生产 checker / writer 重算，并在脚本化执行器上回放"失败 → 回 coding → 只剩缺席 → 延迟 → 恢复后重发 → 完成"；真机与真实 provider 恢复、返修复看在真机上的效果待宿主实测。

## 3.1.0：延迟只认阶段结论、显式恢复未启动 run 改附着、报告终止轴（行为变化，plan b7d2e9f4）

无须迁移宿主旧 run 或旧报告；下列变化在更新发布件后的下一次启动 / 重算时生效。

- **延迟只认阶段自身结论**：assess 只把 `verdict=INCOMPLETE` 或 `completion_status=deferred` 的阶段摘要判为延迟；`verdict=FAIL` 的摘要即便带外部 blocker（`externalBlocked` / `external_block` / `device_blocked`）也按失败处理，回到该阶段复跑时外部条件随之重评。尚未到达的阶段即便确属延迟（INCOMPLETE），驱动也按链序前进去跑它，不再兜底停成 `framework_bug`。
- **显式 `--resume` 对从未正式开始的 run 改为附着**：目标 run 只有出生事件（没有 `run_start`）且同一接续决策判为重新接入它时，`--resume <run>` 自动改为附着同一 run 并正式开始，前台与 `--detach` 一致（detach 由子进程改写，父进程照常以 `run_start` 握手）；用户给的 `--force-resume` 保留，过期 session owner 仍须它显式接管。其它情况下 events 缺 `run_start` 的拒绝不变，提示区分"只有出生事件：普通方式重新发起或 `--attach-created`"与"文件被替换 / 清空：人工核查"。
- **报告终止轴**：agent 已完成、随后被宽限清理 kill 的调用（`completion_observed=true`），`goal-report` 四轴时间线的终止轴显示 `completed（cleanup，exit=N）`，不再标 `error`，也不再打 `agent observability … exit=N` 告警；超时、真实失败与 `silent_killed` 的诊断照旧，事件字段与计数口径不变。

## 3.1.0：预算有效值、接续冷却、完成输出同源与返修局部诊断（行为变化，plan a2f7c9e4）

无须迁移宿主旧 run、旧报告或旧 next.json；下列变化在更新发布件后的下一次启动 / 重算时生效。

- **后继的预算取本交付周期的已授权值**：后继不再随合同来源整份继承预算。出生时先按事件定本周期最新的授权预算（`run_created` 出生值，或带 `--override-manifest` 写下的预算改写），再在本周期各 run、合同来源与本次出生输入的现有 `manifest.budget` 里取与之同值的那份；本次带 `--override-manifest` 时，被承接 run 上尚未登记的预算改动即作为本次授权。运行期上限仍读本 run 自己的 manifest，与有效值同值。
- **新周期不继承上一周期的追加**：上一次可信完成之后的首个后继取本次出生输入的预算（`--manifest` 给出的预算，否则默认值），不再沿用来源 run 的预算快照。原先只在首次 `--manifest` 里设过、从未再改的 feature 级预算，在新周期需要重新给出。本版之前出生、已继承旧值的后继不追溯修正。
- **未授权的预算改动不生效**：手改 manifest 预算却不带 `--override-manifest`，调高调低都不会被采用；只有现有 manifest 里已找不到最新授权值时，后继才不出生（不建 run、不写事件），按提示带 `--override-manifest` 重新发起，或把 `manifest.budget` 还原为已授权值。旧版本留下的 run 若整个交付周期都没有身份事件（没有 `run_created`，`run_start` 也不带预算摘要），框架无从核验授权值，后继照旧沿用合同来源 run 的预算；周期里只要有一个 run 带预算摘要，就按上面的规则核验。
- **仅预算变化续原 run**：run 停在 `budget_turns` / `budget_wall_clock`，有权者只改了它的预算并带 `--override-manifest` 重新发起同一请求或显式 `--resume`，都接回这个 run 续跑，不再起后继、不再需要 `--force-resume`、不受冷却。叠加真实需求变化、型号变化或范围失效时仍起后继，后继预算取上面的有效值；其它终局原因（如 `no_progress_fuse`）不因预算变化被接回。功能已完成且本次只改了预算时保持停止，要追加内容须写明需求。这样自动接回时若同时传了 `--manifest`：文件只是重复原 run 就按原 run 续跑；文件另带改动则采用文件（文件里没写的字段不重置为默认值），预算取原 run 当前已改的值，统一按 `--override-manifest` 登记改写。
- **显式 `--resume` 的冷却**：`--resume <run>` 只确定目标 run，能否原地恢复看去掉显式旗标后的同一接续决策——判为重新接入该 run 时立即恢复；判为"有变化但不能原地恢复"（起后继）时不等冷却，但仍须 `--force-resume`（例外不变：停机所挂探针已就绪而冻结绑定已失效时，显式 `--resume` 照旧直接改为起后继并承接）；没有任何变化的重复请求照旧冷却。当前两运输在相同输入、授权、事实下按同一 5 分钟冷却与恢复规则处理；旧的有人在场免冷却不再适用，`--force-resume` 也不绕过无变化冷却，真实变化与明确合法恢复仍由原守卫裁决。
- **assess 已完成投影（`assess@1` 取值扩展）**：完成评估已成立（完成记录校验 VALID、义务全覆盖、无后续未终局 run）时，`next.json` 输出 `recommendation.action=feature_completed`、`recommendation.requires_driver_authorization=false`、`feature_completion=VALIDATED`、`run_status_candidate=CHAIN_SLICE_COMPLETED`、`gaps=[]`，渲染为 `authorization=none`；不再推荐 `validate_feature_completion`，也不再列旧缺口。`requires_driver_authorization` 由恒为 `true` 改为布尔，按字面 `true` 解析 `assess.schema.json` 的自写工具须放宽。无 run 上下文时按完成记录所属 run 的执行范围观察缺口，不再落到全工作流链。完成记录存在但校验失败时仍推荐验证；记录缺失时按既有观察推荐回责任阶段。
- **测试报告措辞改为同源**（`test-report.md`）：显式断言（trace `role=assertion` 且 passed）与被 `--skip-assert-expected` 跳过的自然语言预期分开计数，弱化旗标只限定被跳过的部分，带旗标的报告仍不签「达标」；视觉几何 / 内容 / 样式改读授权过滤后的有效视图，内容 / 样式"已复核"要求规范路径 `device-testing/reports/critic-receipt.json` 通过门禁同一结构校验、且其图像 hash 覆盖当前截图、判定未因截图或构建指纹变化而过期；minor 残差在缺陷表记「披露」，不计入"待修复"（缺陷统计表的"数量"因此可能大于各状态列之和）；testing gate 的视觉检查（`visual_diff*`、`visual_reference_viewport`、`runtime_mount_conformance` 等）有真实阻断时，总体结论为"不达标"。visual-diff 门禁的受检屏集合按有效处置取（有效 pass 或授权 minor 的屏都纳入锚点检查）。
- **返修局部诊断（可选，诊断不是验收）**：coding 返修窗口收到真机 testing 报出的候选时，提示词与 coding Skill 给出 `adhoc-device-test` 的诊断入口：`--install-current-build`（以与 testing 同一解析器出包当前工作树并强制装机）、`--measure-screen <screen_id> --feature <f>`（截图 + 布局 + 只读 ui-spec 量测），与既有 `--dump-ui-only` / `--observe-ui` 同用。产物默认落 `doc/features/_adhoc/testing/reports/`，不写正式截图、visual-diff、回执与 testing 报告，不签凭证、不替代 review → UT → testing；testing 照常自行出包装机判定。设备门照旧在首个设备操作前执行；诊断耗时计入本次调用。注意它会改写工程构建输出、替换设备上的应用；可选的 provider 视觉筛查未提供。使用契约：`_adhoc` 只是默认落点，显式 `--dump-ui-out` 不做路径隔离，不要指向正式 feature 目录；`--observe-ui` / 执行解析主 Ability 时会更新同 bundle 共享的 `doc/app-snapshot-cache/<bundle>/app-meta.json` 能力缓存。
- **`--dump-ui-only` 缺省落点变化**：缺省输出由 `doc/app-snapshot-cache/<bundle>/dump-ui-<日期>.json` 改为 `doc/features/_adhoc/testing/reports/dump-ui-<秒级时间戳>.json`（同日多次不再互相覆盖）；按旧路径找 dump 的脚本请改读 stderr `ADHOC_DUMP_UI_PATH=` 或显式传 `--dump-ui-out`。
- **`--repair-notes <文件>`（驱动方修法假设）**：只随显式 `--resume` 生效（fresh 启动带它直接拒绝、不建 run），读一次后注入当前返修窗口的提示词（候选段之后，标明"驱动方假设，非需求"）；不改需求哈希、身份与接续决策，不起后继。要改需求仍用 `--requirement-file`。
- **验收边界（尚未在真实环境验收）**：本节行为的开发仓验证中，设备（hdc 传输面、装前就绪桥）、出包、截图 / 布局取材均为替身；detach 用例是在测试进程内直接调用子进程入口完成的，不是真实 OS 层 detach；返修中断回归用脚本化执行者作真实子进程，只证明 spawn、终止与事件解析。真实 Codex CLI 被杀 / 断流时的中断行为、真机上"返修内装机 → 观察 → 选修法"的反馈链、真实后台 detach 下的预算接回与 `--repair-notes` 传递，均待宿主实测。

## 3.1.0：返修接续、资源预算与视觉裁决

更新 Maison 发布件后，无须迁移或重写宿主旧 run、候选、拒修账本和相关输入快照。中断的返修保留原 request，在同一 run/窗口继续；普通 compile/static PASS 不再代表已完成指定修复。新 `agent_invoke_end` 增加可选 `completion_observed`，旧事件按同一 invoke 的 verdict 回放；正常完成后清理返回非零仍可验证收口。

固定两次产品回退不再是硬停机额度，次数只用于观测和事务序号。总阶段调用与总活跃时长仍跨 resume/successor 累计，可信完成周期边界不变；改 correction 文本或换 run 不刷新总资源，也不扩大授权；signal one-shot 与阶段重试保留基线 per-run 语义。旧 run 若仅因 `backtrack_limit` 终止，且仍属当前交付周期的未完成、未被承接集合并有原硬资源余量，可进入原公开接续入口重评；身份、范围、owner 等其余入口前提仍照常检查，不另加“必须最新一项”的限制。真实预算耗尽、无进展、拒修/反驳及越权边界保留。unknown 相关输入、legacy/provider 候选和 scope replan 没有其它适用熔断时，最坏会耗尽剩余总调用/活跃时长。

结构化且指令完整锚定的 minor 视觉意见只作 WARN 披露，不因旧 `fail/must_fix` 独立拒证、回 coding 或开阻断债务；当前图/build/覆盖/receipt 仍须有效。soft 档合法 provider major 现在落实既定降级策略：记视觉债务并阻断发布，停止旧 blanket fail 带来的 coding 回退。hard major、T8 major、真实 blocker、mixed/未锚定 legacy 指令及缺证均保留原验证与修复/补证路径。provider 不输出 verdict，原意见与证据留存。

## 3.1.0：知识统一送达与维护

现有 goal 作者 prompt、`--prepare-scope` / `--prepare-request` 输出新增知识候选和原文路径；typed verifier 与 legacy 一样读取适用惯例、组件资产和架构材料。实际审查材料变化会改变原 subject，已有 prior-review 沿用政策不变。

更新发布件后经原 framework-init UPDATE 或 extension materialize 刷新 AGENTS/CLAUDE 与已物化入口。manifest **1.0 不会自动获得 1.1 路由**；需要自动送达时，由宿主显式改为 1.1，把知识条目声明为 `{ path: knowledge/example.md, summary: 用途, audience: [review] }`（或 `global`）。1.1 字符串继续面向全部 Feature phase。设计前资料用可选 `provides.skill_assets.component-design.knowledge: knowledge/design.md`，extension 根相对安全解析并优先于 profile 同 key；未声明合法，不需要制造空文件。所有原资产目录保持。

维护时点见[知识读取与维护](docs/concepts/skill-contracts.md#知识读取与维护)：派生刷新默认相关 run 收口后、P3 前且在原授权内；run 内写图仍须 contracts.files。此更新不授权修改活跃宿主 run 的资料或升级其 manifest。

## 3.1.0：按义务执行与旧运行恢复

新请求默认使用 obligation-driven workflow 1.2。正式完整交付从原始需求进入共同 Goal runtime，初始设计与真实独立质询/准入后由 P2 接正常 CU，替代主会话先完成设计才起 run 的旧策略。真实 CU 经 `goal-mode-entry --prepare-scope` 只生成候选、不冻结范围，在正常 run 出生时冻结施工范围；会话经 `--prepare-run --run-mode attended` 和原 `--next / --report-result`，无人值守经 `goal-runner --detach`。共同 runtime 负责正常 CU 的正式 gate/finalizer、责任回退与恢复；全部适用 CU 正式完成后，部件闭环仅按原口径只读检查一次披露，不自动修复或改判；全部可命令 adapter 同形接入，普通作者隔离只安排上下文，必需独立 verifier/质询保持真实独立。局部维护、纯编译、纯设计与专项 request 保留原终点。

- 集成的是 Maison 发布件，宿主 framework/ 不是 submodule；依赖仅在 framework/harness 安装。
- framework-init UPDATE 将旧内置 active_workflow=spec-driven 更新为 obligation-driven；自定义 workflow 保留。UPDATE 沿既有 .framework-backup 备份并清理 change-lite 公共桥接，不删除任何 Feature、CU、run 或报告。
- 非 lite 旧运行仍读取 spec-driven 的原定义与冻结链，预算不重新计算。lite 的 change/exit 执行链、专属 Skill/check/schema 已退役：真正包含 change/exit 的旧运行会在阶段注册校验前明确退出并提示迁移，不映射为 full。保留原 run、预算、Feature/CU 与报告；需要完成该旧运行时使用匹配的旧发布件，或按当前需求经既有范围/接续入口建立新运行，不批量重写历史。
- 现代 Feature/request 中残留的 `track: lite` 会被忽略并提示，按实际义务范围运行；L0 direct 维护入口、通用 JSON Schema 校验与 CU/后继终态能力保留。新 scope 损坏不降级；跨不兼容自定义 workflow/发布件继续使用匹配定义或既有 correction/successor。
- 新 completion 1.2 必须绑定实际出生 execution_scope_fingerprint；旧 1.1 仍用原完整链合同。request 结果不是 Feature/CU 完成凭证。CU 与 Component 继续核对各自目标及组合证据。
- 设备、RDB 与组合场景须以真实宿主证据验收；框架 fixture 和临时 consumer 成功不代表真实设备通过。
- 阶段 evidence 现在区分源码责任：合法 coding/UT 产出可推进此前 Research 观察，测试文件变化不再反向作废 coding/review；未归属源码、需求或 contracts 漂移仍照常 stale。旧 manifest 没有责任字段时不会被猜测洗绿，重跑责任阶段即可生成新证据。相同 UT 覆盖结论重复生成时，`ac-coverage.json` 保持原字节与时间，verifier subject 不因时钟单独换代。
- 下游 capability 缺少由上游阶段生产的输入时，恢复现在读取既有 `SourceAttempt.upstream_producer` 并回实际 owner；没有链内 owner 的 absent 继续作为可诊断输入缺口，不冒充 framework bug。测试自有返修只重跑受影响阶段，真实产品/契约变化与显式重跑仍会扩大必要重验范围。
- `goal-runner --detach` 返回前会做一次最长 10 秒的启动确认，JSON 新增 `startup`：区分 `ready`、快速 `terminal`、`alive_timeout` 与 `failed`。仅 pid/目录不再冒充健康；确认超时不会杀仍活跃 child，早退保留当前日志尾并非零退出。detached `--attach-created` 现在与 `--resume` 一样由共享输入解析锁定既有 run_id，不再生成第二个随机身份。
- 完成后修正改走 successor：`goal-runner --supersede <完成 run>` 在该 supersede 上下文按当前输入重解析出生范围（既往阶段证据经同一核验复用，只跑未覆盖义务的责任阶段），不再整份继承源 run 范围；新 completion 落后继 run 目录，旧原件保留；feature 冻结记录的转交改为追加式 `transfers[]`（旧单值 `transferred_to` 照读）。`--revalidate` 仍只做在途机械重验、不签发 completion；无 run 的 feature 完成先追加范围修订再起新 run，`--supersede` 对它拒绝。已完成 CU 在蓝图升版后由 design-preparation readiness 原位升版指针（契约不变即同一 CU）；completion 的 STALE 裁决词改为评估入口 `assessFeature` 的 uncovered 义务清单。原始需求/施工产物不批量改写；阶段规则变化后的证据重验见下一节。
- 框架发布前以上一版宿主产物为兼容基线：影响已完成产物的规则变更，会在本文件给出可执行的迁移步骤；没有对应条目即表示升级无需宿主动作。

入口细则见 [项目请求](docs/operations/project-entry.md)、[专项 CLI](docs/operations/request-harness.md) 和 [输入协议](docs/concepts/skill-contracts.md)。本节描述迁移行为，不表示当前候选已经正式发布。

## 3.1.0：review 规则变化后的证据重验（c6a3d918）

本批另有一项新增发布就绪投影：spec 的 `fidelity_deferrals` 非空时，任一阶段 summary 均显示 `release_readiness=BLOCKED`，直到 spec 撤掉延后登记；阶段推进与正常完成不受该投影影响。该语义本身无需迁移动作，也不宣称视觉已经验真。它与下述 review gate 指纹变化需要正式重验是两件独立的事。

本批 review 分类/视觉差异规则改变了 gate_fingerprint。旧 completion 原件可以仍是可信历史事实（record=ok），同时当前 review 义务为 uncovered；旧 PASS 不代表新规则已验。保留旧 run 与 completion，不编辑指纹/哈希、不清空报告、不重生成历史产物。

以下从宿主的 `framework/harness/` 执行，`<feature>` 是正常 Feature/CU 身份；先用评估结果核对旧原件是否可信、实际失效的责任阶段与 manifest 路径：

```powershell
npx ts-node scripts/assess.ts --feature <feature> --project-root ../.. --framework-root ..
npx ts-node scripts/goal-status.ts --feature <feature>
```

**在途、尚未完成的 run**：有源码/报告修正后，沿原 run 恢复；仅需机械重验时使用原入口与其真实身份。下例从 review 重验已跑过的下游；遇到真实 FAIL/输入缺口就停，按输出回责任阶段修复。

```powershell
$env:MAISON_GOAL_RUN_ID = "<active-run-id>"
npx ts-node harness-runner.ts --revalidate --feature <feature> --from review
Remove-Item Env:MAISON_GOAL_RUN_ID
```

退出 0 只表示这次脚本/闭环重验完成，**不签发 Feature completion**。读取 `revalidation.json` 和 summary：沿用既往语义审查时会披露 `semantic_not_reverified` / `completed_with_prior_review`；需要新的语义裁决时按正式责任阶段/verifier 执行，不能把机械重验当模型重新验真。

**已有可信完成、现在需要当前有效完成**：明确授权本次升级重验，用原 manifest 的完整 requirement 起 successor；不向旧完成 run 追加“完成”。本批只有 review 指纹失效、其它义务 fresh 时，实际出生链为 review：

```powershell
$gateMigrationManifest = Get-Content "<source-manifest-path>" -Raw | ConvertFrom-Json
npx ts-node scripts/goal-runner.ts --feature <feature> --supersede <completed-run-id> --requirement $gateMigrationManifest.requirement --start review --end review --adapter <active-adapter> --foreground-ok
npx ts-node scripts/goal-status.ts --feature <feature>
```

起止必须符合当前重解析范围；若评估还列出其它失效义务，使用其实际首尾，保留必要下游重验与真实回修，不强截成 review。runner 在本次责任阶段执行、正式 gate/闭环通过后，经既有完成核验生成后继 run 目录中的新 completion，并更新只读投影；旧原件字节不变。以新原件 `verify=VALID` / 评估 `complete=true` 为完成依据，不能仅看阶段 PASS 或 run 的切片状态。

调用与活跃时间照既有预算累计；可信历史完成是否形成交付周期边界仍由原预算规则决定，当前 gate 失效不是篡改历史完成，也不是免费重试许可。失败 run 继续累计和熔断，不能反复换 run 清零。

真实宿主保有历史 Git 对象时继承原 lineage 基线。归档副本缺 `.git` 或旧对象不可达时，先恢复可信仓库历史；无法恢复且操作者明确接受新问责基线时，使用既有 `--supersede <old-run-id> --rebaseline-to <当前 exact HEAD>`，审计只落新 run，不回填旧 SHA。测试快照刻意不含 `.git`：只在临时副本建立实际 Git 基线并显式走该入口，原 `project/` 与旧凭证保持。没有可信基线/授权仍失败，不豁免。

本批在原 3.1.0 快照副本上已验证平铺和 CU 两种 successor 迁移；只重跑 review，复用有效阶段。在途 `--revalidate` 为既有路径，本批未另做该路径的迁移实测。上述命令保留既有孤儿 run 与授权守卫，遇到相关拦截按其正式恢复指引处理。现有闭环允许沿用 prior verifier PASS 时会诚实披露未重新语义审查；测试使用既有 agent/设备调用替身，不替代真实宿主语义验收。成本为责任阶段调用、真实脚本/闭环与最终完成核验；源码/契约变化会增加实际必要重验，不能承诺固定耗时。

## 3.1.0：派生输入基线与 goal 正式收口

- 当前阶段写边界内、归本阶段负责且属于当前解析目标的源码新增/修改，建议在 `context/facts.md` 的 `## phase_delta: <phase>`「路径 | 事实 | 影响」表登记；缺少精确行、只有散文或 `none` 以原 check id 的 MAJOR/WARN 披露，不阻断阶段。工程相对路径、绝对路径、反斜杠和 `./` 等价写法会归一，同名增量节会合并识别；既有阶段 manifest 的 facts 摘要口径保持。入场前已有且未调研、未修改的目标仍按原覆盖规则处理，需求、contracts、配置、不可读或越界来源及未授权源码漂移仍严格拒收。
- 中断调用只有 start、没有 end/owned 时，后继可承接该未撤销 start 的已核 facts context，并再次核当前源码写边界与非源码依赖；旧 start 缺 context、撤销/回退或非源码变化不享受承接。无 run 的独立 Feature 阶段保留授权内源码施工行为，入口与最终 facts 检查共同核既有 source_owners/写边界，不生成假的 admission，不替换原基线 SHA。无需迁移旧 facts 或历史事件。
- hint 仅在真实 TC/导航执行约束、步骤/等待/selector 机器语法或 reset 身份变化时更新并令旧派生过期；纯框架版本升级、说明/诊断/缓存候选变化不一律要求重派生。完整可解释的旧 schema 4 缺辅助字段继续兼容，缺真正源快照或执行语义则沿原派生出口重建。真实变化后须实际重派生并验证，不能只刷新 hint 或改时间自证。
- 最新 coverage/lint/选中与拒绝路径/原 mtime/suggested_fix 在本轮 `script-report.json` 的 `device_test_run.structured.derive_hint`；canonical hint 保存源语义基线，残留诊断不是本轮结果。CLI stdout/独立 `--out <另一文件>` 提供当前完整辅助信息；`--out` 指向 canonical 仍按语义幂等写入并返回完整 stdout。
- goal 执行者中间自检 PASS/open 正常；施工完成后由 runtime gate/finalizer 提交正式收口。旧 `MAISON_GOAL_GATE_HARNESS` flag 不授予正式视觉账本或设备证据写者职责。独立非 goal 阶段保留原收口入口与质量、授权、预算要求。

## 3.1.0：阶段结论与退出码同源，失败检查按保护对象处置（行为变化，plan f7045213）

**先讲后果**：harness 的退出码、控制台结论、合并报告的"裁定"与 `summary.json` 的 `verdict` 现在是同一个结论。
过去"脚本报告判通过、summary 判失败或未完成"时进程**退出码为 0**，现在是**非零**。依赖旧退出码的外部脚本
（CI 卡门、包装脚本）要按 summary 的结论调整预期；goal 模式本来就读 summary，决策不变。

- **退出码从 0 变非零的情形**：报告合法性检查失败但没有阻断级失败（已知实例：review 报告「问题统计」缺严重级别计数，
  `statistics_summary` 是 MAJOR 失败）；能力输入缺口（例如缺需求来源等能力解析为 blocked）使 summary 为 INCOMPLETE 而旧结论为 PASS。
  同一情形下 verifier 不再按"脚本通过"签发 request，full track 不再在未通过的结论上定稿闭环，lite track 不再凭旧结论判闭环。
- **summary 新增 `disclosed_failures`**（被披露的失败清单：id、保护对象、原始严重级别、详情摘录）。有被披露的失败时
  完成标签为 `COMPLETE_WITH_GAPS`（带缺口的完成），**不阻塞完成**；控制台与 goal 报告各列一次。旧 summary 没有这一项照常可读。
- **六个检查从阻断改为披露**（检查照常产出原始 FAIL，只是不再挡阶段通过）：
  - `context_exploration_searches_min`：探索记录自报的"估计搜索次数"偏低；
  - `context_exploration_subagents_used`：深度探索声明了 subagent 模式却没写用了哪些子 agent；
  - `context_exploration_facts_schema_version`：facts 版本标签写错（新建 facts 必须为 1.1；旧 1.0 仅经有效来源 baseline 承接，需重建或来源失效时由 facts 专属出口回责任阶段）；
  - `ut_mock_plan_typed`：mock-plan 预设缺粗类型标注或缺 returns / throws 表达式（独立预校验 `validate:ut-artifact` 仍按原规则报错）；
  - `it_name_has_ac_or_branch_tag`：`it()` 名不以追溯标签开头，需求模式下禁止 `[REG-*]` 的限制一并解除（覆盖仍由 AC 覆盖门裁决）；
  - `schema_version_present`：catalog / glossary 的版本标签为空串。
- **第二批再加四条改为披露**（plan 3abca824，同样照常产出原始 FAIL，只是不再挡阶段通过）：
  - `context_exploration_files_inspected_min`：探索记录自报的文件数低于阈值；
  - `context_exploration_decisions_unlocked`：没列出本次探索解锁的决策；
  - `context_exploration_facts_phase_delta_missing` / `context_exploration_facts_phase_delta_empty`：非建立阶段没写或写空了本阶段增量小节
    （仍须写，无新增写 "none"）。
  后续 38e5a7c2 同时将 `context_exploration_inputs_coverage`、`context_exploration_mode_allowed`、`context_exploration_mode_required`、`context_exploration_subagent_required` 归为披露。必读覆盖读取已核基线和本阶段增量；探索模式只在建立时检查，不要求下游改基线。
  普通 request 的输入检查与结论也消费同一去向表：已披露项保留原始 FAIL 和披露清单，并允许真实 checker 执行；其它 FAIL、阻断 SKIP、来源/身份/新鲜度失败保持原语义。违规钩子仍接收原始失败，verifier 的真实否决不被披露盖过。
  plan 尚在生产施工契约时，写边界保留其工件权限，未获验证的契约不授予编码写域；通过原检查和范围修订后，下游按有效绑定读取。无需手动改冻结范围或填写豁免账本。
- **聚合的运行状态检查**（`coding_run_status`、`testing_run_status`）在同一失败已由源检查表达时，不再重复计入阻断清单、
  `blocker_count` 与重试签名；只由关键跳过或文档缺失引起时照常列出。脚本报告、控制台与合并报告里的阻断计数与 summary 一致。
- **归因**：`ref_elements_excluded` 与 `authoritative_content_aligned` 失败时 goal 归为确定性门禁 / 产物缺失，不再当作代码回归，
  重试提示词不再要求先回退此前的改动。
- **设计权威本身有问题时，goal 不再在当前阶段重试到"无进展"才停**（plan 9c3d7e1a 补全了修复与续跑）：`authoritative_content_aligned`
  判出设计权威投影不可用（details 以 `authority_projection_invalid` 开头），或 Change Unit 施工投影要求回 P1 调和蓝图
  （如 `cu_scope_matches_blueprint`）时，检查结果带 `repair_owner: external`，按两类处理：
  - **蓝图升了版、CU 指针还指着旧 revision**（CU 的阻断项只有 `change_unit_blueprint_ref_stale`）：框架在同一个 run 内把指针原位升版，
    当前阶段原地重评并算一轮内容重试，不新建 run、不需要操作者动作；事件流多一条只作记录的 `design_authority_repair`。
    本 CU 被调和跳过、调和遇到另一执行者持锁（竞争退出）、或该阶段内容重试次数已用完时，落到下一条的停机，说明写明原因；
    竞争退出时等对方结束后重发同一请求即可，不需要改设计内容（锁释放本身不会让 supervisor 唤醒）。
  - **其余情形**：首次即以 `execution_scope_unresolved` 停下并停放（释放 feature 锁，不做进程内等待）。停机说明与 `phase_halt` 事件带
    B1 / B2 原因说明和修复简报（无人值守时按原请求的实际授权派设计方，不以B2标签直接要求人签），
    并挂探针 `design_authority_projectable`。修好（经 readiness 升版）后重新发起同一请求即续跑：冻结的输入绑定仍有效就重新接入同一 run，
    由蓝图派生的绑定已失效就自动起后继，都不需要旗标（有人在场的入口同样如此）；已启用 supervisor 时，无人值守的 run（owner 是进程）
    探针就绪会自动拉起，有人在场的 run（owner 是会话）supervisor 不拉起，由会话重新发起同一请求接入。
  - **无人值守设计责任自动恢复**：原需求内设计/CU/必要架构修订不再要求个人预授权或仅限B1。草稿、隔离质询、完整检查、正式writer、借锁CU内容修订和重绑沿原链；修好后runner自动原地重评或接续后继，预算不清零。旧开关只作读取兼容，真实需求/验收变更、秘密/不可逆动作、用户总上限仍保留确认。
  - **探针就绪算一种变化**（`external_condition_ready`，接续决策的第七种）：对所有带探针的停机（设备、能力预检、候选写回、设计权威）
    都适用，条件修好后无人值守的重发不再等 5 分钟冷却；探针没就绪时只是这一种变化不成立，其它变化与冷却仍按既有规则判断
    （例如框架在 run 内调和时改写过 contracts.yaml，算相关修复变化，重发会立即重新接入并以原因再停）。
  - **supervisor 的重启上限（3 次）改为按任务累计**：起后继之后沿承接关系继续累计、不清零；supervisor 拉起的 `--resume`
    在探针就绪而冻结绑定已失效时会由 runner 改为起后继。
  - `/component-design` 的 readiness 在调和取不到锁时报忙（`ready: false`，`blueprintRefs.busy` 带说明）且不给结论：
    表示另一执行者正在写入，稍后重跑即可。

  手写产物没对齐（漂移）的情形不变，仍由当前阶段修复与重试。操作说明见
  [goal 模式运行手册](docs/operations/goal-mode-runbook.md)「设计权威出问题时」。
- **排除登记在返修授权处也核引文**：`ref-elements.yaml` 里 `disposition: excluded` 的元素，只有 `requirement_quote` 逐字出现在当前需求原文里
  才在 testing 视觉返修中按"需求排除"处理；核验不了（引文不逐字、缺引文、读不到需求原文）时这条排除登记本身不起作用——ui-spec 已声明的元素缺陷照常返修，
  未声明的只披露。之后仍按缺陷方向判定：多出来的内容（`unexpected_render`）自身带的引文逐字出现在当前需求原文里时，照样授权删除。
  宿主若依赖"没有需求原文也能排除"，需让 goal run 或 `fidelity-intent-init --requirement-file` 提供需求原文。
- **summary 不再写 `blocking_warnings`**（plan 3abca824）：新生成的 summary 不再输出这个字段（框架内没有按它做决定的读取方）；
  旧 summary 里的该字段仍可读，仍能通过 schema 与回执校验，不需要迁移。需要这份清单的外部脚本改为读 `summary.script_report`
  指向的脚本报告，在 `checks[]` 里筛 `status` 为 `WARN` 且 `severity` 为 `BLOCKER` 的检查项；控制台输出与合并报告
  （`summary.merged_report`）照常显示这些警告。不要用"字段缺失就当空清单"来兼容——那会把"已停写"误读成"没有警告"。
  阻断级跳过仍在 `blocking_skips`。

## 3.1.0 历史内测：Extension manifest 1.1 与 `/extension`

本节记录早期内测语义，当前宿主使用上文的清单 2.0。内测当时新增 `/extension` 单一管理入口，manifest 1.1 支持 knowledge audience、宿主执行的
`mcp_actions` 与三个 Feature phase binding 槽位。1.0 manifest 继续兼容读取且行为不变；升级不是
强制迁移。

选择升级到 1.1 时：把需物化的 Skill 全量列入 `provides.skills[]`（1.1 不再物化未声明目录），
把 global/phase knowledge 改成对象条目，按需声明 action 与 binding；随后运行 `/extension verify`
和 `/extension materialize`。无 ownership 标记的旧 bridge 继续保留且不接管；MCP server、URL、
token、command、登录配置不得进入 manifest。

**goal 作者前置输入（plan a7c3e9d2）**：goal 模式在作者阶段 prompt 的 `Skill absolute path` 行后注入一句读取指令加
`formatExtensionPhasePrompt` 的输出（本阶段 audience 命中的 knowledge 索引、legacy 字符串、`phase_bindings.<phase>` 三槽），
与 verifier ai-prompt 用同一 formatter；同一份扩展输入同时计入 verifier 审前材料（改 knowledge / audience / 绑定会换 subject，
沿用历史 PASS 时按 `extension_instructions` 与文件路径披露未重审差异）。manifest 1.0 在作者侧不注入：要让作者动笔前看到要求，
须升 1.1 并给 knowledge 声明 audience。manifest 非法时只 `console.warn`「作者前置输入未注入」并指向 `--phase extensions`，不 HALT。
`hooks/<phase>/on_context_load.md` 的片段只在通过 verifier request 资格判定并装配 verifier ai-prompt 时消费（含产品失败诊断轮），
从不进作者上下文；交互模式由行为规约原则 1 第 8 条指引作者读 knowledge。


## 3.1.0：统一产品前门与按规模设计（A/B）

所有产品修改默认先消费 [project-entry.md](docs/operations/project-entry.md) 的唯一四档规则；真实 user 的豁免、升/降档和验证限制优先。正常调研给出有来源的语义事实，机器从同源输入派生外框，不新增分类命令/模型、用户表单、票据或档位注册表。新请求仍用 obligation-driven，四档不恢复已退役 lite。

- 特别简单无需蓝图/CU/设计评审文件，直接修改后用 compile、同一架构判据及适用 review/UT/testing request；专项依最终内容，注释/排版不按路径误触发。已有失败保留，未执行不作 PASS，用户固定外框不自动加重。
- compile/check 接受同一 `--session-ref '<绝对原生transcript路径>#<原始user消息ID>'`，核原件 session/cwd/角色。无 request-file 时原 writer 自动在 reportDir 保存同 schema request.json；自动 prepare 会保存执行派生件，显式 request-file prepare 仍只读，旧调用继续兼容。默认报告位置与完整参数见 [request CLI](docs/operations/request-harness.md)。首次测试写入前的载体/允许写界准备仍保留，不能用假 Feature 或内部脚本绕过。
- 起始基线沿首次真实调查或唯一可重建 reflog；途中 commit/恢复不重置。无关初始 dirty 不吞入，重叠无前像保留 unknown；缺原件/可靠基线仍可编译或检查显式目标，不能签完整 diff 对账或完整 review PASS。不批量改写旧 run、Feature/CU、蓝图或报告。
- 支持的原生编辑 hook 只证明同会话已加载前门规则，补读即可恢复；不保证逐请求语义分类。Shell/脚本/场外进程及未覆盖工具有盲区。客户端真实版本、实证和降级见 [adapter 说明](agents/README.md#前门规则与真实客户端证据)，环境缺认证/程序与未支持分开报告，Codex CLI 不代 Desktop。UPDATE 只刷新已授权 adapter 的项目产物，不绕原生信任、不改全局配置。
- 小型在原路径、同一 component-blueprint@1/schema/checker 写短内容：改动点、可检验验收、已知文件、必要局部选择。共同身份/来源/revision 保留，不补未涉及视图、verified_unchanged 证明或完整选型，不建 CU/独立设计质询/独立评审文件。首次已有蓝图 check 用 `--session-ref` 同次准备真实 component-design request/稳定原文；不先编译或借 review 假 phase。只有授权补 canonical 机器来源才加 `--prepare-source`，后续 `--request-file` 默认只读，不写 canonical/request/source；纯 inline 确需项目内源时，同 writer 保存稳定原文输入底稿，不 hash 可变 request 整文件、不另建需求/设计真源。
- 小型沿原 request 继续实现与验证；review/UT 消费当前蓝图身份及具体验收，旧 revision、裸标签、路径存在与 characterization 不代验收。相关修订只失效受影响断言/绑定；短设计完成、请求完成和完整 admitted/CU/Component 完成分别报告。
- 中型原设计作者同次在既有临时交回给出真实实现/测试映射，CU 接受后原 resolver 填精确身份，原 writer 复用或确定生成唯一 Feature contracts.change_unit。已定映射不再只因缺物理文件安排 plan 模型，不制造 plan PASS/receipt；真正未决项仍回原责任方。候选不搬进蓝图，不凭 touches/文件名猜测试，失败不半写、只读状态不物化。
- 短蓝图升级沿同一路径/ID/revision 扩充适用完整设计、独立质询与准入后接受 CU，保留原验收、代码、基线和有效证据。用户固定外框不暗中加重；在途真实用户调整沿原 run 范围修订核原文及请求关联，保留历史 CU/完成/FAIL，不拆独立 request 清账。用户只说按小型不等于排除 UT/真机；真实产品失败仍失败。复杂多 CU 与原 Component closure/组合证据终点保持。

本节取代下方 M7 历史说明中“正式需求一律完整交接/不设档位”及旧 lite 的现行推荐范围；中型/复杂、已有 CU 和在途责任继续原准入/恢复/完成约束。旧日期、裁决和完成事实保留。消费者仍只集成 Maison 验证发布件到 framework/；本节文档不表示已正式发版或完成真实宿主联合验收。

## 3.1.0：正式需求统一经部件内设计阶段（M7 历史路由记录）

> 现行适用范围见上一节：完整设计要求限定于新外框的中型/复杂及已有 CU；小型采用同协议短蓝图与原 request，无 CU/独立设计质询/独立评审。以下保留原迁移事实，change-lite 不再是新请求入口。

3.1.0 起，**部件演进蓝图从"复杂多变更单元需求才启用的可选路线"重定位为"正式需求必经的
部件内设计阶段"**（组织侧常称 Story Design）。

**什么是正式需求**：有明确交付或验收责任，且拟改变**部件行为、外部契约、数据/NFR、运行语义
或架构责任**的事项；不改变这些语义的纯文档和机械维护除外。

**变化**：

- 新增入口 Skill **`/component-design`**（`framework/skills/project/component-design/SKILL.md`）：
  需求源物化 → 正式性确认 → 蓝图 admitted → 分解 1..N 个 canonical Change Unit → 施工
  readiness。它的终点是**设计交接**，不进入选择器、不启动 Goal Mode、不做部件闭环；
- 原"三条 AND 入口门"（≥2 个 CU、共享部件级决策、单独绿≠整体完成）**不再是进不进蓝图的
  判据**，改为**条件式设计义务**——只在对应事实被发现时触发；
- 蓝图**只有一种协议**：没有 compact/full 档位、没有升级信号、没有升级状态机。内容深度由本次
  演进的真实影响面派生，小正式需求得到薄蓝图并拆出一个 Change Unit；
- 视图新增与 `applicability` **正交**的 `evolution_impact`（`changed` / `verified_unchanged`）：
  前者保持全量义务，后者须带 `unchanged_evidence` 并据此免除 target/delta 与节点义务；蓝图至少
  要有一个 `applicable` + `changed` 视图；
- `/spec` 与 `/change-lite` 在首次冻结施工意图处各加一道**非阻断**的正式性兜底复核，指回
  `/component-design`；**不新增机器 BLOCKER、不改 `track_scoring`**。

**不触发条件（原样保留）**：非正式维护动作继续走既有 L0 / L1 lite；**存量平铺 Feature 原样
有效**——不迁移、不自动转成 Change Unit、不自动 credit completion，也不会被拉进任何部件闭环
聚合。CU-bound 的 lite Feature 复用与 full 完全同一份 `contracts.yaml.change_unit` sidecar，
不需要新格式。

**宿主适配**：Maison 与宿主之间新增三条方向独立的静态接缝——
`requirement-source-materialization`（宿主 → Maison）、`blueprint-review-publication`
（Maison → 宿主）、`blueprint-review-feedback`（宿主 → Maison）。它们的方向、时点、字段、
hash、authority、失败语义、两条最小接入流程、Story 类扩展职责映射、随包样例与验证命令，见
发布件内唯一人读入口
**[`framework/docs/operations/component-design-host-adaptation.md`](docs/operations/component-design-host-adaptation.md)**。
三条接缝的校验都挂在既有 `check:component-blueprint` 上（`--materialization` /
`--projection` / `--feedback`），**没有新增顶层 CLI**。

**处置**：

1. 升级 framework 后跑一次 **`/framework-init` UPDATE**——`/component-design` 的 slash command
   与 skill 跳板是新增产物，只有重新物化 agent 产物后才会出现在实例根（`.claude/commands/`、
   `.cursor/commands/`、`.cac/commands/`、各 bundle 的 skills-bridge）。未物化时仍可直接让
   agent 读 `framework/skills/project/component-design/SKILL.md` 正文进入。
2. 进行中的普通 Feature 无需任何操作。下一项正式需求开始前，先走 `/component-design`；已归属
   某个 `blueprint_id` 的继续原演进工作区。
3. 在途蓝图补 development 节点 `module`（行为变化）：`applicable` + `changed` 的 development
   视图中每个节点都须填 `module`（module-catalog 模块，或本蓝图 `architecture_impact` 决策声明的
   add/move/retire 模块），否则 `check:component-blueprint` 报 `blueprint_node_module_missing`。
   术语确认、模块范围与架构影响改为在蓝图一次裁决（`term:` 事实、touches 派生模块、
   `architecture_impact` 决策），CU-bound spec/plan 只投影、不再二次提问；plan 不再改写 DSL。

**设计入口收敛**：`/app-component-blueprint` 已撤下，创建、继续、查看、质询或调和蓝图统一使用
`/component-design`。P1 协议/checker 与三条接缝不变，内部流程位于
`framework/skills/reference/app-component-blueprint-workflow.md`。只读、重入和重跑 checker 不升
revision；完整交接时才补首次 CU 分解，已有 CU 复用，局部操作不强制交接或自动施工。

UPDATE 的 `cleanup-deprecated` 按已物化 adapter **先备份再移除**旧入口：Cursor 的
`.cursor/commands/app-component-blueprint.md` 与 `.cursor/skills/app-component-blueprint/`、
Claude 的 `.claude/commands/app-component-blueprint.md`、Codeagent 的
`.cac/commands/app-component-blueprint.md`、Codex 的 `.codex/skills/app-component-blueprint/`、
Chrys 的 `.agents/skills/app-component-blueprint/`、OpenCode 的 `.opencode/skill/app-component-blueprint/`、generic 的
`<agent_bundle_root>/skills/app-component-blueprint/`（使用配置路径）。备份在
`.framework-backup/<timestamp>/`，统一入口与无关用户内容保留。跳过清理时旧入口仍存在，
仅更新发布件或重新物化不能视为旧入口已清理。设计知识绑定使用既有
`skill_assets` 指向 `component-design`。


## 3.1.0：默认 receipt/reports 目录模式跟随 `paths.features_dir`（行为变化）

3.1.0 起，未显式配置 `receipt_dir_pattern` / `reports_dir_pattern` 时，默认模式从
`paths.features_dir` 派生（`<features_dir>/<feature>/<phase>` 与
`<features_dir>/<feature>/<phase>/reports`），不再使用固定的字面量 `doc/features/...`。

**触发条件**：实例工程满足以下**全部**条件时行为变化——

1. 自定义了 `paths.features_dir`（非默认 `doc/features`）；
2. `framework.config.json` **磁盘上未显式写入** `receipt_dir_pattern` / `reports_dir_pattern`。

> 边界按“磁盘上是否已有显式 pattern”判定（2026-08-22 更正）：**缺失 pattern 时，
> 3.1 的 normalize 与 framework-init UPDATE 的 BACKFILL 都从 `paths.features_dir` 派生**
> 默认形态；**已有显式 pattern（包括旧版本曾写入的字面量 `doc/features/...`）原样保留**。
> 因此“经过 BACKFILL 的宿主”并不豁免——若 BACKFILL 发生在自定义 features_dir 之后，
> 其派生值同样指向自定义目录。

**影响**：receipt（`phase-completion-receipt.md`）与 harness/report 产物落点从
`doc/features/<feature>/<phase>/...` 搬到 `<features_dir>/<feature>/<phase>/...`。
已闭环 receipt 若在新旧两个位置都被 harness 检查到，可能短暂出现重复/缺失提示；
重跑对应 phase harness 后收敛。

**不触发条件**（原样保留）：显式配置的 pattern 一律原样保留（只替换 `<feature>` /
`<phase>` 占位符、不搬到 features_dir 下）；默认 `doc/features` 宿主行为不变。

**处置**：若要维持旧落点，在 `framework.config.json` 显式写入
`"receipt_dir_pattern": "doc/features/<feature>/<phase>"` 与
`"reports_dir_pattern": "doc/features/<feature>/<phase>/reports"`；否则无需操作，
重跑受影响 phase 即可。

> 同一发版的演进工作区目录契约（`<features_dir>/<blueprint_id>/...`）不产生消费者迁移：
> 该路径形态此前未发布、工作树无真实存量（见 M5A plan §3）。


## 3.0.0：Skill 契约、assess 调和循环与 Goal 单写者

3.0.0 把 phase 合格性与 goal 跨阶段推进收敛为机器契约：

- **资源引用门禁退役**：删除 coding 阶段的 `media_reference_integrity` BLOCKER，补齐此前 `resource_integrity` 的退役；资源引用合法性统一由 `coding_compile` 真实编译承担。升级后，受该静态门禁误报阻断的 feature 重跑 coding harness 即可，无需扩充 `contracts.modules` 或补占位素材。

### contracts.yaml 文件引用闭包（Breaking）

- plan closure 现在把 contracts 中 schema 声明的文件字段解析为内存视图，并要求它们全部属于规范化后的顶层 `contracts.files`。覆盖 data model/interface/component 文件、`resource_keys` 的 `path`/`media`、`navigation.config_files`、HAR build/export 文件和 `prd_to_code_traceability[].key_files`。
- `contracts.files` 是唯一授权集合。文件已存在、与 spec asset 字节相同、由生成器产出或在其他字段出现，都不会自动获得 coding/UI scope 授权；框架也不会写 reference graph/manifest sidecar。
- 升级已有 feature 时，若 `contract_file_reference_closure` 失败，请回到 plan，把诊断中的确需交付路径逐项加入 `contracts.files`，重新生成/关闭 contracts 并重跑 plan harness。不要在 coding 阶段扩写 contracts。

#### navigation 段的 canonical 形态与 `registration_points`（Breaking，消费者需动手两处）

- **navigation 只保留 `config_files`**：3.0 canonical 的 navigation 文件字段唯一——

  ```yaml
  navigation:
    config_files:
      - 02-Feature/CardFeature/src/main/resources/base/profile/main_pages.json
      - 02-Feature/CardFeature/src/main/resources/base/profile/route_map.json
  ```

  语义是"导航注册/配置文件清单"，由真实消费者（hmos-app `page_registration`）塑形；每条路径同样必须列入 `contracts.files`。其它承载文件路径的 navigation 键——含嵌套在 `pages[]`/`routes[]` 之类容器里的形态——一律判 `unconsumed_file_field` BLOCKER。
- **删除 `registration_points`**：该字段全仓无任何消费者，不是旧形态、不做别名归一。请从 contracts.yaml 删除；若确需声明注册文件，改写为 `navigation.config_files`。
- 阶段归属：plan 闭包只裁决路径安全/规范化与 `contracts.files` 授权，**允许**声明 coding 将新建的文件；物理存在性由 coding `file_completeness` 裁决（已授权但未建 → plan PASS、coding FAIL）。同一轮里 hmos-app `page_registration` 也会如实 FAIL（不再以 SKIP 冒充成功）。
- 阶段输入：源码读取目标、profile 测试目标与写入许可现在分别投影。只做 review/UT 不需要伪造 implementation 义务；现存源码仍从冻结 contracts/CU 读取。plan/coding/UT 自己负责创建的已授权文件可在生产者运行前缺席，但后继阶段若仍缺失会 BLOCKER；不要预建空文件或手工补 target/binding。
- 无 run 的 spec 不再从候选猜需求正文：文件需求可由候选绑定的原文件恢复；inline 或旧候选须在 harness 重传同文的 `--requirement` / `--requirement-file`。Goal run 仍只读冻结 manifest，拒绝 CLI 覆盖。

### 无人值守恢复与人签质量通行证退役（Breaking）

- `confirmed_by`、`human_confirmed`、`human_signed`、`visual-confirm` 以及 fidelity/P0 skip/
  conditional review/behavior switch/source mutation/flow contract/runtime fidelity 等旧 confirmation
  receipt 不再影响 verdict、phase advance 或 completion。旧字段和旧文件仍可读取用于审计，但新 writer
  不再生成；不要批量重写宿主历史产物。
- 旧 `AWAITING_HUMAN_REVIEW` run 仅兼容读取。恢复时会按当前机器事实重投影为责任阶段 repair、
  `DEFERRED_CAPABILITY_MISSING`、optional advisory 或明确诊断；不能通过补签/resume 把 FAIL 改成 PASS。
- strict 视觉目标缺少可用 provider 能力时在内容 agent spawn 前进入 capability defer；provider 已声明
  支持但当前 evidence 缺失、stale、伪造、乱序或错误 target 时，testing FAIL 并重跑，不能伪装成缺能力。
- P0 device flow 的 runtime fidelity 改由 hash-bound 的逐 step runtime observation 证明；旧 attestation
  receipt 无效。crop/bbox 改由 source/bbox/tool/hash 确定性复算；旧人名字段无效。
- 下游误写上游产物不会首次永久 HALT：runner 保留字节但失效旧信任，记录 owner/path/pre-post hash，
  然后通过唯一 `backtrack_to_phase` 事务回 owner 全量重验并重签。只有持续并发、不可读、预算耗尽或
  不收敛才进入精确 integrity/fuse 终止。
- `confirmed_by_user` 等普通选择字段改名为中性 `selection_status`/`selection_source`。这类菜单仍可作为
  attended UX，但不是质量凭证；无人值守运行必须从 manifest/config/默认策略得到确定结果。

1. **Summary 升级到 1.2**：phase checker 现在输出机械推导的 `assurance`、`capability_resolutions` 与 versioned closure commit。旧 summary 会被 `assess@1` 标为 `legacy_unverified`，必须重跑对应 harness，不能沿用旧 PASS 推进。
   - 存量 `1.0/1.1` 或缺 `closure_commit` 的 full-track 产物须重跑 phase harness，并让 finalizer/receipt 重新提交 closure；只手改版本号无效。
   - 缺 `assurance` 读取为 `unknown`；它不能满足 `minimum_assurance`。没有最低保证约束时仍会如实呈现，不静默猜成 `full`。
   - harness stdout 在既有 `HARNESS_SUMMARY` 块之外新增有界 `NEXT_STEP` 渲染；每个 outer invocation 最多一次。机器解析仍以 summary/JSON 文件为准，不应抓散文行。


### 3.0.0：能力裁剪与统一保证等级（Breaking）

- `summary.depth`、`quality_depth`、`missing_optional_inputs` 与 goal `minimum_depth_by_phase` 已删除。新 summary 1.2 使用 `assurance`、`capability_resolutions` 与 `capability_resolution_contract_fingerprint`；旧 summary 必须重跑，不提供双字段兼容。
- contract 的 `tiers`、`when`、`satisfies`、input 级 required/optional、`alternatives`、`normalizer` 与 `absent_effect` 已删除。迁移为 input 的有序结构化 `artifact`/`derive` sources，以及 capability 的 `tracks`、`axis`、`applicability_provider_id` 和 `on_missing`。
- `minimum_assurance` 只影响 `assess@1` 的 `insufficient_assurance`；它不能放宽 quality axes、phase closure 或 release。`pruned` 不再改写 quality axes、closure 或 release，而留在 `assurance`、`capability_resolutions` 和 assess 的 `observed.degradations`；仅 `blocked` 能触发质量/完成态收紧。`AxisResolution.reason_code` 已删除，assess degradation 的 `reason_code=capability_pruned` 保留为溯源。
- testing 的 `derive.adhoc-cases` 只读取显式 `--adhoc-cases` 输入；goal requirement 不再被隐式当作 adhoc cases。零个 case，或单个少于两步且没有 expected 的规范化 adhoc 输入，会在 resolver 中保持 `absent`，不会伪装成可满足 fail-policy capability。
- 先前 closed 的 fallback phase 也必须重跑/重新闭环：evidence 绑定项目内 applicability 依赖和每一次实际 source attempt，缺失的高优先级 artifact 后来出现会使旧 closure stale。framework contract 仅以 `capability_resolution_contract_fingerprint` 留在 summary/closure provenance，升级 framework 不会使消费者历史 feature stale。带上游 producer 指针的裁剪只有在阻塞下游 `on_missing: fail` core capability 时才形成 producer 定向的 `pruned` assess gap。
2. **Skill contract 成为运行时输入**：结构化 inputs、capabilities、produces 与 checks 由 `skills/feature/<skill>/contract.yaml` 声明；写边界与 closure 仍由既有 policy/evidence 机制负责。自定义 Skill/phase 需要在对应 Skill 目录补 contract，否则一致性门禁失败。
3. **`next.json` 是投影**：`assess@1` 从 summary/closure/evidence/goal 指纹重算 gap 与一个 recommendation；不要写脚本直接编辑 `next.json`。
4. **Goal 只有一个调和循环**：interactive 与 detached 都进入同一个 `GoalPhaseRuntime`，仅 executor transport（宿主 callback / adapter spawn）不同。runtime 独占 `assess → authorize → one phase → gate/verdict → reassess`；`goal-mode` Skill、宿主与 executor 不再维护下一阶段表或私有 gate。
5. **用户模式改为“有人在场 / 无人值守”**：明确意图不再二次确认，歧义使用 registry `goal.run_mode`；`--detach` 恒为无人值守。

Adapter 作者须按需补 root `goal_capability`：

```yaml
goal_capability:
  mode: external_runner
  in_session_reconcile: false
  phase_context_isolation: false
  supports_resume: false
  handoff: none
```

旧 adapter 可不改：缺失字段按保守默认处理，但不会获得会话内自治或 handoff。`in_session_reconcile=true` 要求 context isolation；handoff 要求 resume。

每个权威 goal run 新增：

- `run-control.json`（`run-control@1`）：持久化单调 epoch 与 process/session owner；
- 原子 handoff mailbox：只允许当前 owner 在 phase 边界消费；
- `phase_verdict.reconcile_observation` 与 `assess_recommendation`：记录调和输入和最终推荐。

所有权变化后，旧 owner 的 event/progress/manifest/phase 写入都会因 fencing 被拒绝。不要删除或重置 `run-control.json` 来“解锁”；session 过期也不会自动转移所有权。恢复应使用协作 handoff，或用户明确的 force takeover/force-resume。

既有 manifest、events、progress、trust ledger 和 `run_id` 不做格式转换；session↔detached handoff 继续使用同一账本。dry-run 不在 `.dry` 外写 `next.json`。

相关说明：[Skill 契约](docs/concepts/skill-contracts.md)、[调和循环](docs/concepts/reconcile-loop.md)、[Goal 运行手册](docs/operations/goal-mode-runbook.md)。
---

### 3.1.0：阶段独立核验统一执行（plan 9e46c71a）

适用性由 profile、workflow 和 evidence policy 决定；模型或运输缺口保留待核义务。完整交付由原 Goal 协调器派核，单阶段按 NEXT 运行 `harness-runner.ts --execute-verifier --phase <phase> --feature <feature>`。现有 request、subject 与绑定报告按原契约读取，尚未交回的阶段可重进原入口。命令与前台模型来源见[独立阶段核验](skills/reference/agents-entry-detail.md#独立阶段核验)。

`framework-init` UPDATE 将备份并删除已退役角色 `.claude/agents/verifier.md`、`.cac/agents/verifier.md`、`.codex/agents/verifier.toml`。可在 `.framework-backup/<stamp>/` 查原字节。当前回执投影为 `verifier.report_path` 和 `verifier.verdict`，旧回执字段仍可读。

### 历史记录：verifier 能力化、短 request 与 summary 1.3（plan a9d4e7c2）

summary 1.3 把 `ai_prompt`、`verifier_subject_id`、`verifier_request` 改为条件字段。签发使用短 JSON，材料仍由 `prompt_path` 定位；subject 绑定材料视图，`prompt_sha256` 用来核对磁盘原件。已闭环的历史产物按原证据契约读取。

---

### 历史记录：3.0.0 verifier 报告即真源，SubagentStop 发布链整体删除（Breaking，plan d2f7a9c4）

**病根**：verifier 结论此前必须由 SubagentStop hook 四方对账后发布成 canonical
`verifier.report.<subject>.json`，check-receipt 只认这一份。而该 hook 在
`MAISON_GOAL_HEADLESS=1` 下一律落 bedside 旁路、不发布——两条规则交集为空。宿主
bc-openCard-1 于 2026-09-04 起的两轮无人值守 goal run，harness `verdict=PASS / blockers=[]`、
verifier 真跑且 PASS，闭环仍永远差最后一步，最终 `closure_wall_repeated` 熔断。同一根病因还有
第二个受害者：codex 等无 hook 的 adapter 自 2026-08-29 起被判 `blocked`，`full` track 事实不可用。

hook 独占发布、四方对账、conflict 状态机、16 种 bedside 分类、结论指纹重算，整体服务于「主 agent
不能伪造 PASS」这一个防篡改目标。按 docs/overview.md §1.2.1 的效率优先原则，这不是高优先级；
而它的 fail-closed 教条把「发布手续失败」判成「检查根本不存在」。本次整体删除。

**机器真源改为 `<reports>/verifier.report.<subject>.md`，写者是调用方。** verifier 子代理行为不变
（只读工具集，回复完整报告，末尾恰好一个终态块）；派发它的 phase executor / 主 agent 把回复
**原样全文**写入 `summary.verifier_report` 指向的路径，再跑 check-receipt。不摘要、不只贴终态块：
正文里的发现是 repair candidates 与多模态审查的输入。

**闭环校验只剩三条**：报告文件在、终态块回显的 subject 等于 `summary.verifier_subject_id`、
`verdict` 与 `blocker_count` 一致。任一不成立的唯一恢复动作是重跑 verifier 并重写报告
（loader 错误码由 10 种减到 4 种）。

**adapter 声明改为一个布尔 `verifier_subagent`**，语义是「宿主实跑观测过该工具能起 verifier
子代理」，与运行模式、发布机制无关。claude / codeagent / codex 已登记；cursor / opencode / chrys /
generic 未登记（共享规则被物化不等于运行时会读取）。未登记 = plan 判
`disabled / adapter_has_no_reviewer`：不生成 request、不重跑、**不阻断**，check-receipt 以 WARN 如实
披露 verifier 轴 `not_reviewed`。

**三种运行模式解析结果完全一致**，verifier 判定不再有任何 `MAISON_GOAL_HEADLESS` 分支。

**报告哈希门删除**：verifier 报告不再进 evidence manifest 保护面；closure attestation 删
`verifier_report_sha256` / `verifier_result_sha256`，只留 `verifier_subject_id`，`schema_version`
升 `1.2`（`1.0` / `1.1` 仍可读）。一份刻意不做防篡改的文件，不能同时充当「改了就 stale」的绊线。

**当时的升级动作（实例工程）：**

1. 重新物化 `.claude/settings.json`（codeagent 为 `.cac/settings.json`）——`SubagentStop` 段已删除；
2. `.claude/hooks/record-verifier-report.mjs`（`.cac/hooks/` 同）由 `/framework-init` UPDATE 的 S3 `cleanup-deprecated` 任务按 adapter 的 `deprecated_artifacts` 声明自动备份到 `.framework-backup/<stamp>/` 后删除，`.claude/settings.json` / `settings.local.json` 内的旧注册一并移除，结果进 run-log 的 `cleanup_results`；跳过该任务则不清理，无须手动删；
3. `framework/harness/state/last-verifier-report.{json,md}` 是运行时状态，已无生产消费者，可保留，无须清理；
4. 重新物化规则跳板与 `.claude/agents/verifier.md`（措辞已更新，工具集与输出格式不变）；
5. 自建 adapter 若已实测能派发 verifier 子代理，在 `adapter.yaml` 写 `verifier_subagent: true`。

**存量产物**：旧 `verifier.report.<subject>.json` 不再被读取，不必清理。已 closed 的阶段不受影响；
被 `--revalidate` 或重跑 harness 带回 open 的阶段，若没有当代 MD 报告，需要重审一次
（一次审查换掉整条代际分派轴——`summary.schema_version` 不再参与 verifier 证据裁决）。

**放弃的准确性**（plan d2f7a9c4 一、放弃项）：报告可被伪造或事后修改而不被机器识别；同 subject
并发不再报 conflict；不再核对子代理身份。兜底靠下游阶段门禁与人；`subject` 仍挡住「旧 PASS 冒充
当前结果」这一真实错误源。

---

### 3.0.0：效率优先闭环——回执退出输入、verifier 一次化、证据按输入复用（Breaking，plan 07a41ec6）

设计原则见 docs/overview.md §1.2.1（效率优先、可复用可带缺口完成但必须诚实标注）。消费者需要知道的变化：

- **回执退出闭环输入**：新闭环只消费 base summary、verifier evidence 与 policy；`summary.closure_status=closed` 提交后才 best-effort 生成 `phase-completion-receipt.md` 只读投影（`receipt_schema: "2.1"`），投影失败只 WARN、不改变闭环，agent 不手填。`receipt_status` / `receipt_path` 仅为旧消费者兼容输出；3.0 之前手写的 legacy 回执（无 receipt_schema）在隔离分支只读兼容、不重写。
- **修正命令删除**：`--correction-check` 与 hook 侧 correction gate 删除；feature 修正不再写 `.current-correction.json`（`--correction-init` 只打印责任阶段），重验统一走 `--revalidate --feature <f> [--from <phase>]`（检查执行器：只重跑脚本门禁并按既有闭环路径收口，FAIL 即停；账本 `<feature>/revalidation.json`；summary readiness_signals 标 `script_revalidated`）。
- **verifier 一次化**：request schema 升为 1.1，subject 按**审前材料视图**（`material_sha256`：phase 输入/产物、verifier 会读的源码/图片、规则、模板、gate 指纹、脚本报告 id/status/severity 投影）派生，模板时间戳不再换代；每个 subject 落 `verifier.material.<subject>.json`。材料未变 → 复用既有报告；材料变了但本 phase 历史已有 PASS → check-receipt 沿用闭环并在 `summary.verifier_closure` 登记 `completed_with_prior_review` 与 `current_material_not_reverified`（WARN `verifier_prior_pass_reused`）；从未 PASS 过仍是 BLOCKER。ai-prompt 瘦身：脚本报告只带非 PASS 项，上游文档与源码只给路径清单；verify-*.md 删可读性/行为项、加跨产物引用核对、输出改"汇总表 + 非 PASS 明细"；verifier 的 WARN/UNKNOWN 本轮不修（记 notes.md），只有 BLOCKER 级 FAIL 触发重审。
- **执行通道三态**：值域 `hylyre | visual | manual:<gap_class> | provider:<capability-id>`。固定 known class 且工具确无原语的 manual、inactive/SKIP provider 归 `unsupported_gap`（留分母、不算 PASS）；裸/未知 manual、未登记 provider、active 但当前无 per-TC producer 的 provider 归跑机前 `invalid_test`。P0 identity 断言由 harness 注入（`checkpoint-injection.json`），不再要求 agent 手写。
- **真机证据按输入复用**：执行键（HAP 摘要 + 注入后派生计划 + 设备/显示环境 + 复位方式 + 工具链版本 + flags）相同，且**最新一条带 execution-key 的真实 attempt** 同键、成功、证据完整时才复用；最新是其他 key 或同键失败就真跑，不回捞任意历史 run。`--force-device` 强制真跑；每个 run 目录落 `execution-key.json`，稳定性按同键分组（含失败轮）写 `reports/stability.json`；TC 行行为内容变化会使派生计划 stale，表外标题/说明不触发。
- **测试报告机器生成**：`test-report.md` 由 harness 从 trace/timing/visual-diff 生成（每轴结论 + 总体 达标/有条件达标/不达标），旧手写报告移到 `testing/notes.legacy-report.md`；review 报告统计表由 checker 自动回写，新增 `review_reference_lint`（path:line 新鲜度与计数自洽，WARN）。
- **漂移分级**：`review_closure_attestation`（testing）与 `ut_no_src_mutation`（UT，review 后改产品代码）不再永久 BLOCKER：按改动类型列出所需的一次复核（文档不复审；测试代码只跑相关测试；逻辑 scoped diff review；布局/资源真机截图或 `--measure`；多类同时变化最终合并 diff review），未做时 WARN 并如实标注；UT 期改产品代码归类为 coding change（`structured.reclassified_as`）。
- **视觉量测**：`--measure --feature <f> [--screen <id>]` 输出 `device-screenshots/measure-<screen>.json`（bounds/间距/重叠/与参考图差值/取色，三轴 geometry/content/style），补 visual-diff.json 的 defects[].note；不改 ui-spec，不改 verdict。无 delegated 视觉 provider 时 region_attest / critic 回执类证明 SKIP（`[no_provider]`）。
- **phase executor 与 NEXT 行**：新增子 agent 模板 `agents/claude/templates/agents/phase-executor.md`（Claude 原生 /goal 路径每阶段最多一个 executor，与 GoalPhaseRuntime 互斥）；harness 输出末尾新增 `NEXT:` 动作行；`--failures-only` 已是默认。
- **summary 新字段**：`verifier_closure`（沿用既往 PASS 时在场）；readiness_signal `script_revalidated`；`device_test_run.structured.execution_key / reused_by_execution_key`。
- **codex review 收敛（2026-09-03）**：回执整体退出新闭环输入与 Stop 判据，只在 closed 后 best-effort 投影；freshness 只看 manifest 自身完整性与输入/产物哈希。subject 派生不含时间、`source_commit_sha` / `worktree_digest`；机器测试报告用权威 run 时间，材料视图纳入最新真机 run trace、visual-diff.json 与 lifecycle fragments。`ut_no_src_mutation` 的 goal/direct 路径统一分级 WARN；TC 行行为字段决定派生新鲜度；执行键只复用最新真实 attempt，稳定性结论需 ≥2 轮同键执行（含失败轮）；inactive provider 是 `unsupported_gap`，active 无 producer 是跑机前 `invalid_test`；completion 重投影保留 P0 gaps，`semantic_not_reverified` 进 readiness_signals；整屏 geometry 须全部元素定位且 PASS；`NEXT:` 一次列出全部 blocker。

### 3.0.0：写边界从归属门禁改为归因诊断（plan 1741b6f2）

写边界原本把三件事绑成一步：发现文件变了、判断谁改的、决定 run 能否继续。后两步不可靠——`specs/artifact-schemas/inventory.yaml` 按定义只描述 skill 叙事产物（明确排除 harness 派生报告），却被拿来审判整个 feature 目录，于是 harness 自己写的 `visual-debt.json` / `visual-debt.md`、`revalidation.json`、各阶段 `notes.md` 全部解析不到 owner，被判 `phase_write_owner_unresolved` 并终结整个 run。宿主 2026-09-04 的 spec 阶段就是这样在 verdict=PASS、blockers 空、产物齐全的情况下停掉的。消费者需要知道的变化：

- **归属信息不足不再是裁决依据**：owner 解析不出（未登记 / 多归属）改为落 `phase_write_observed` 事件（含路径、pre/post 哈希、候选 owner、匹配角色）后继续执行。不再产生 violation、不再 HALT。**不采用文件名排除名单**——名单堵不严，因为阶段 SKILL 要求 agent 在自己进程内跑 `harness-runner.ts`，harness 的写入必然落在归因窗口内。
- **跨阶段写入按既有路径角色分流**：命中 inventory 登记的 **artifact 域**（需求 / 验收 / 契约等）时，既有的"作废本轮证据 + 自动回退 owner 重验"完全不变；只匹配到**产品源码或阶段工作区**的跨阶段写入不再在此抢先回退，交给本就在判它的 checker（`check-coding` 范围门、`ut_no_src_mutation`、`review_closure_attestation`）。写归因跑在 gate 之前，原先的抢先回退会让 07a41ec6 的分级 WARN 永远走不到。
- **归因链自身故障降级**：写边界解析失败、本阶段源码域解析不出、invoke 前后快照失败，一律发 `phase_write_boundary_degraded` 诊断并跳过本阶段写归因，阶段照常出 verdict。缺归因证据不等于产物有问题。
- **源码漂移只裁决一次**：删除 goal 运行时的 `reconcileMutablePhaseSourceDrift` 二次裁决及其强制回退与缺基线 halt；`collectCleanPassIssues` 也不再把"基线在场但对账不符"记成 `attestation_reconciled(needs_fix)`（那会让各阶段全过的 run 仍收在 PARTIAL、退出码 2 且不生成完成凭证——那是第三次阻断，不是披露）。基线**缺失**仍判 needs_fix：那是没有证据，不是有证据且已分级。漂移处置以 checker 的分级 WARN 与所需复核为准；checker 判 BLOCKER 时照常经 assess 走 `backtrack_to_phase`。testing 是链上最后一个阶段时，"未复核"通过本轮 summary 的 readiness signal `post_review_source_drift_unreviewed`（status=`unknown`）披露。
- **退役的 halt_reason**：`phase_write_owner_unresolved`、`phase_write_boundary_unresolved`、`pre_invoke_snapshot_failed`、`post_invoke_snapshot_failed`、`unauthorized_source_mutation`、`goal_post_review_source_mutation_unresolved`、`goal_review_closure_baseline_unavailable` 新 run 不再写入；`testing_write_violation` 早已无产地。注册表条目保留并标 legacy-only，历史 `events.jsonl` 仍可解释，旧事件不改写。
- **放弃了什么**：未登记路径与产品源码域的跨阶段写入不再"即时"阻断，改为留痕加由 checker 稍后裁决，失去一部分早期发现能力。真实编译、测试、验收失败与范围越界的处理一律不变。

### 3.0.x：全 adapter 退役产物清理（UPDATE 行为变化）

- 集成新发布件后执行 `framework-init` UPDATE。`cleanup-deprecated` 检查发布件所有 adapter 的已登记退役项，包括不在本次 `materialized_adapters` 中的历史残留；不会因为当前只选 Cursor 就忽略旧 `.claude`、`.cac`、`.codex` 产物。
- 旧 skill/command 清理路径由各 adapter 的目录声明派生，generic 跟随 `paths.agent_bundle_root`。新增清理 `framework-setup`、`goal-orchestration`、`app-component-blueprint`、`ut-audit`；共享目录内的现行入口和宿主自有文件保留。
- 退役 hook 使用 `deprecated_artifacts[].hook_configs` 声明旧注册所在的 JSON 文件，先备份并移除注册，再删除脚本。此字段用于退役清理；adapter 顶层 `hooks_config` 用于安装当前注册，两者用途不同。配置里仍含脚本引用时保留脚本并记 `blocked`，不猜测改写复合命令；引用解析到工程外的绝对路径（指向别的仓库）不阻断删除本地副本，改记 `warning` 并点名该路径待人工核对。`blocked` / `warning` 都不会把任务判为 `failed`——`failed` 只留给非法 JSON/schema、越界路径等异常。只移除删除脚本后已空的 `hooks/`，不整目录清空。
- 全部备份在 `.framework-backup/<timestamp>/`。非法配置或未能清除的引用都不阻止其他 adapter/旧跳板继续清理，两类都进 S3 run-log 并与成功项一并保留，但任务状态不同：异常（非法 JSON/schema、路径越界等抛错）记 `failed` 并把任务标为 failed；未能清除的引用只记 `blocked`/`warning`，是如实记录的部分结果，不把任务标为 failed。按日志修复旧注册后重跑 UPDATE；不要直接删脚本来消除报错。CREATE 或跳过该任务不清理。

### 3.0.x：可诊断的产品失败照样签发 verifier request（非 Breaking，plan 3a7f9c12 / openspec verifier-repair-diagnostics）

回修候选依赖 verifier 逐条确认，而 verifier request 此前只在脚本 `verdict=PASS` 时签发——于是 review 的负面裁决（`negative_verdict_closure` / `conditional_pass_closure`）与 UT 的真实用例断言失败这两类产品失败，永远拿不到能驱动回修的证据，只能原地重试到预算耗尽。3.0.x 起 harness 对这两类**已复现**的失败照样装配 `ai-prompt.md` 并签发 request。

- **产品裁决一字不改**：`verdict=FAIL`、exit 1、`closure_status=open` 全部保持。verifier 的 PASS 只证明"这份报告可信"，不构成产品通过；失败的 phase 也不要求先闭环。
- **只开两扇门**：review 需 `report_validity=PASS`、BLOCKER FAIL 全为上述两条、无未标注为已确认不适用的 BLOCKER SKIP、无未解析 capability；UT 需编译 PASS、执行 FAIL 且归因 `code_regression`、无其它 BLOCKER FAIL，也无未标注为已确认不适用的 BLOCKER SKIP（3.1.0 起：checker 已确认判据对象不存在的 SKIP 带 `structured.applicability=not_applicable`，不再当"门禁未跑完"阻断诊断；工件缺失/无效、上游阻断、未执行的 SKIP 照旧阻断）。缺源码、坏表、编译/设备/工具链失败、混合失败与 `INCOMPLETE` 一律保持原样（先修输入或环境）。
- **新的 `next_action` 取值 `run_verifier_for_repair`**：不是新阶段、不是新状态机。控制台 `NEXT` 行会给齐 request 路径、报告落盘路径与后续命令。goal 编排下写完报告即回传本轮（外层 runner 会重跑 gate harness 并重算候选，agent **不要**自己再跑一次）；非 goal 才由调用方自己重跑一次本阶段 harness。
- **报告终态口径不变，但现在写明了**：`blocker_count` 只数**本轮 verifier 自己的语义检查**中 severity=BLOCKER 且 status=FAIL 的项数，`verdict=PASS` 当且仅当为 0。确认了 N 条产品缺陷但审查自身无 BLOCKER FAIL 时，正确终态是 `PASS / 0`——不要把产品 FAIL 抄进终态，那会让逐条 confirmed 派生的回修候选整批消失。
- **verifier 报告的机器解析改读正式汇总表**：`verify-*.md` §7.1 的 `| id | status | ... |` 表现在可被机器读取（此前只认 §7.2 的 YAML，而 YAML 按契约只列非 PASS 项，于是所有 PASS 对机器不可见）。旧 YAML 形态继续兼容；同条一致重复去重，**冲突或坏状态一律不采信**（不会选择有利的 PASS），落回既有"未确认/修格式"通道。宿主无需改写历史报告。
- **UT 真实断言失败现在带机器归因**：全部选中模块真跑完、且每个失败模块确实跑出用例并有用例失败、无工具缺失/超时/装机预检阻塞/结构化设备故障时，`ut_hvigor_test` 会带 `failure_kind=code_regression`。环境类失败保持原归因，不会被改判成产品缺陷。
- **消费者需要动手**：重新物化 `.claude/agents/verifier.md`、`phase-executor.md` 与 Stop hook（`.cac` 同），使它们的调用前置由"脚本 PASS 才可调用"改为"harness 签发了 request 才可调用"。未刷新的实例只会继续拒绝在脚本 FAIL 时派发 verifier，即改动前的行为，不会出错。
- **放弃的准确性**：只开放已复现的两类失败，其余可诊断失败仍需新证据才登记；诊断请求不能证明 verifier 诚实读了 FAIL 报告而非盖章放行（兜底是产品裁决不变 + 逐条 confirmed 合取，不是防篡改）；既非正式表格也非旧 YAML 的自由文本报告仍无法采信，须修格式；`code_regression` 由"没有环境证据"反推，某种无结构化证据的真机故障仍可能被误读为产品缺陷——但它只解锁一次语义审查，永不改写产品裁决。

### 3.0.x：视觉终签改绑材料，invoke 级金丝雀回执停产（非 Breaking，plan 8d2b4f60 / openspec vision-evidence-material-binding）

`vl_multimodal` 终签此前把两件事都绑在**一次 agent 调用**上：能力证明（prompt 内嵌金丝雀，答案必须写在终态输出末尾）与材料证据（参考图逐张读取回执）。两条绑定各烧掉整轮：收口轮被 completion probe 杀进程 → 答卷从未产生 → 拒签（宿主 run `20260905T103028Z-79d3fd` spec-i4，三张参考图明明都读过）；closure 轮不重读图 → 回执 partial → 拒签 → `content_retry_exhausted`（run `20260815T070732Z-013297`）。3.0.x 起能力回落 **run 级 preflight 金丝雀**，材料证据改按**内容哈希**寻址。

- **`vision/capability-receipt.json` 停止产出**：类型、读写函数、`invocation_bound` 能力档、`capability_receipt` 事件与 prompt 内嵌金丝雀块整套删除。**盘上残留无害**——已无任何消费者，不影响任何门禁结论，无需迁移动作。preflight 金丝雀的出题/渲染/TTL/采信谓词、completion probe 与独立 visual provider 一字未动。
- **能力条件必须来自实测 probe**：终签要求能力档 `scope=run_probed` **且来源是 probe**（即金丝雀分支写的 `canary_probed_at` 在场）。设了 `vision.image_input_override` 的宿主**拿不到 `vl_multimodal`**：override 分支先返回、根本不读金丝雀，而 preflight 见 override 即跳过探测，本 run 零实测证据。出路是删掉 override 让 preflight 实测一次，或诚实写 `verified: unverified`（软档 WARN 可继续、hard pixel contract 仍 FAIL）。拒签文案不会宣称"实测"。
- **`vision/spec-refs-receipt.json` 升 schema `1.1`，loader 只收 1.1**：删顶层 `invoke_id`，每张图增 `read_at_invoke`。旧 `1.0` 回执一律视同"无回执"——消费面报"尚未生成"、生产面从零重算。**不能靠 `goal_run_id` 作废**：同 run resume 时它恰好等于当前 run，只有版本判据挡得住。**无需迁移脚本**：回执是每轮可重算的派生物，重算成本=一次事件日志解析。
- **跨 invoke 取并集，图变即作废**：同一 run 内先前 invoke 读过的图，只要内容哈希未变就继续采信；图被替换即判 unread、必须重读。closure 轮因此不再被要求逐张重读，提示词里"必须读满"与"产物 FROZEN"的自相矛盾一并删除。跨 run 仍精确等值不复用。
- **同名异路径不再算读**：Read 命中改为规范化完整路径等值（win32 不分大小写）。此前"读了 `tmp/1-home.png`、签了 `ux-reference/1-home.png` 的哈希"是成立的。
- **attended 轮不生产回执**：阶段日志路径按 phase 固定，attended 轮不产生本次调用的工具事件，若照签就会把**上一轮 detached 的**日志配上新图哈希，拼出一张看似崭新的回执。现在 attended 只发 `spec_refs_receipt_produced` 的 `status:'skipped'`+`reason:'attended_no_invoke_audit'`，不写盘、不覆盖既有回执。配套：runtime 拒绝 `attended` executor 配 `process` owner（此前只禁 `session`+`detached`），否则 gate 判不出 attended。
- **拒签文案分四态**：不可达（执行形态/无逐图审计能力）> 未实测（本 run 无 probe 金丝雀）> 尚未生成（回执由 runner 在 invoke 结束后签发，阶段内自跑 harness 的首轮必然还没有它）> 验证不通过（材料核对失败）。**不新增 check id、不改严重度阶梯**。此前"无回执"被一律当成"执行形态不支持"，会在正常首轮教模型自降档。
- **沿用先前 invocation 的读取记录会被披露**：`spec_refs_receipt_produced` 事件带 `carried_over` 计数，`goal-report.md` 多渲染一行 `↳ 参考图读取` 注记（与既有"预算提示""模型核验"同段同写法）。不新增 check/WARN/summary 字段。
- **删掉了事件锚**：不再校验"该 invoke 的最后一条 runner 事件 + 回执文件 sha256 一致"。**放弃的准确性**：agent 在调用窗口内伪造回执不再被顺序信任拆穿；兜底仍是冻结 manifest 重算分母（不可自缩）与逐张哈希核对。其余取舍：能力粒度从"这次调用能看图"退到"这个 run 实测能看图"（run 中途被切到盲模型不当场察觉，兜底为 `pin_verify_mismatch` 告警与 `vision_output_counterevidence` 产物反证）；后续轮改了产物却没重读图仍带签名（图一变即失效）；Windows 上仅大小写不同的两个真实文件被判同一张（NTFS 默认不区分大小写，实际不可构造）；closure 提示词不再提前劝阻，图被替换时多绕一轮。
- **消费者无需动手**：无配置变更、无产物迁移、无模板重新物化。

### 3.0.x：视觉回修候选按严重度分流，同键复用不绕过 golden 采集（非 Breaking，plan 6e4a2c8b / openspec visual-repair-severity-and-golden-reuse）

- **行为变化**：结构化视觉 defect 只有 `severity=major|blocker` 才产 coding 回修候选，`minor` 留在报告 WARN 与视觉债务台账（`needs_fix` 仍阻断 release）、不再消耗回退预算（宿主 run `20260906T143404Z-ab463c` 的两次已用回退均为真实修复，其 12 条 minor 声明差曾以 coding 候选身份错误请求第三次回退，因预算耗尽触发 `backtrack_limit` 停机）；T8 hard 命中被转录成 `minor` 现在由 `visual_diff_finding_transcription` 拦下（hard 合同 FAIL、best_effort WARN，文案给出下限 major）；testing 同键复用时若 `MAISON_GOLDEN_CONTRACT` 生效，`visual_diff_capture` 不再直接记 PASS，而是走既有采集入口只补采集（device_test/UT 不重跑，nav 参数读顶层已回填的 `device-test-run.meta.json`），两分支的 `visual_diff_capture` details 都多一行 `golden_contract=<sha256 前 16 位>|none`。defect schema、回退预算、T8 档位、verifier 模板、golden 夹具、执行键一律未动，消费者无需动手。
- **放弃的准确性**：verifier 误标为 `minor` 的真实产品缺陷本轮不产候选，等下一轮 verifier 或人工升级；只守 hard 档，warn 档 T8 转录成 minor 后不进回修是本意；复用分支不防 `env -u`——代理清掉 golden 变量时框架只能如实写 `golden_contract=none`，由 evaluator 既有的 run 绑定把这种 PASS 判 FAIL。

### 3.0.x：复用轮证据按执行键身份采信，装机复用回传完整摘要，长图参考按顶部一屏推导（非 Breaking，plan 9b2d5e7c / openspec reuse-evidence-binding-and-reference-derivation）

- **复用证据采信口径**：goal 模式下同键复用轮此前写不出 `device-test-evidence.json`（写出门槛要求本轮真装），写出了也过不了采信（要求本轮真装 + run meta 落本 attempt 时间窗，而复用回填的是被复用 run 的冻结 meta）——宿主 run `20260907T063800Z-26c3b0` i2 因此以 `unverifiable_must_fix` 白烧一次 retry。3.0.x 起写出门槛改为"装机事实已知（真装成功或复用同 HAP）∧ 设备执行事实存在（真跑或同键复用）"，doc 增可选字段 `install_reused` / `reused_by_execution_key` / `execution_key` / `reused_run_dir`（schema 仍 1.1，旧 doc 逐字按旧规则校验）；采信端对复用 doc 改核被复用 run 的执行键记录身份（与 `decideReuse` 共用 `isExecutionRecordReusable`：同键、成功、trace 在盘、执行事实冻结件齐；派生统计不齐不是拒绝理由）并跳过 run meta 时间窗，对装机复用改核当前盘上 HAP 的完整摘要（由 `device-test-install.meta.json` 的 hapPath/mtime/size/12 位短指纹 + 文件字节三核算出）。**放弃的准确性**：采信的是记录身份 + 冻结件 + 键相等，不再要求本轮装机与本轮时间——手改冻结件能骗过它；防篡改不是优先级。
- **装机复用摘要**：install provider 的复用分支此前不回传 `hapSha256Full`，执行键的 HAP 输入为 null，代理侧与外层 gate 的键交替、复用被"最新一条是别键"挡住（同一 HAP 一小时内真机跑了四遍）。3.0.x 起复用分支与真装分支同源计算当前 HAP 文件的 64 位 sha256 回传，两路径同键；不做 12 位短指纹回落，不跳过 hap=null 的旧记录（会掩盖较新失败）。**放弃的准确性**：摘要来自当前文件字节，没有任何回落；盘上旧的 null 记录不迁移，最多再导致一次正常真跑。
- **顶部一屏推导**：参考图与设备视口**同宽但更高**（高宽比超出 ×1.15）时不再整屏剔除，改由框架每次把原图顶部 `shot.h` 像素重裁到 `device-testing/device-screenshots/_derived-ref/<ref_id>.top<shotH>.png` 作为比对输入，采集像素度量、delegated provider、检查前置门与 OCR 比对域、spec 前置门五处共用同一判据（`resolveCompareReference`）；宽度不同仍按现状剔除 FAIL/WARN。比对范围只按 ui-spec 声明的归一化 bbox 划分（`y+h ≤ ratio` 内 / `y ≥ ratio` 外 / 跨线或无 bbox 未确定），provider 覆盖预检与 `visual_diff_region_attest` 只要求范围内子集；范围外与未确定的 must_have 元素记**未验证**——`visual_reference_viewport` 出 MINOR WARN 行（含范围外 N / 未确定 M）并新增同 id 的视觉债务来源（清偿只认 testing 侧证据：该 check 缺席或只剩 PASS 行时，须本轮 `visual_diff` PASS 且 `structured.kind==='visual_diff'` 才 closed——参考资产换成单视口图并跑通视觉流水线后转绿；spec 前置门的 PASS 行、SKIP / 缺报告 / 解析失败都不清偿），`visual_diff` details 注"按顶部一屏比对；其余部分未验证"。attest crop 与 refs 回执仍绑原图；`capture_completeness_external` 分母不动。**放弃的准确性**：只覆盖进入态一屏，其余零证据、以 WARN + 债务显式披露而非静默剔除；范围划分只信声明 bbox，声明错位会把元素划错范围（划外＝少验一个，划内＝可能误报缺失）；划内误报的缺失在验真通过后直接成为返修候选，执行者可以按目标拒修并留下理由，裁判可以反驳一轮（defect-review 已退役）；长图若非页顶截取，得到显式 WARN/FAIL。
- **归因**：`hasRuntimeFailureEvidence` 不再把 unverified（证据身份不齐待重采：绑定失败、截图/build 身份不匹配）当失败事实——仅此类 unverified 的 PASS+retry 轮不带 `failure_kind_classified`/blocker_signature；绑定通过且根 case 失败的可信真机证据（含走 unverified 通路的 test_contract 分类）仍算失败事实，`test_contract` 归因照旧持久化；同轮有 harness FAIL 或可信缺陷时归因照旧。
- **消费者无需动手**：无配置变更；`_derived-ref/` 为框架产物，可随 device-screenshots 一并清理。

### 3.0.x：asset 轴 consumer 继承修复、P0 需求完成凭证自本版可达、WARN 视觉缺口不再阻断 release（非 Breaking，plan a3f7c1d9 / openspec completion-native-runtime-and-visual-debt）

宿主 run `20260908T011803Z-deb77f` 六阶段 PASS、真机 P0 13/13、三屏 visual-diff 全 pass 却收 `PARTIAL`、无完成凭证——链尾 `collectCleanPassIssues` 的 11 条全是框架 writer/消费侧缺口，不是产品问题。本版修在产生错误事实的 writer 处，不加字段、不加消费侧特判、不建新机制。

- **asset 轴继承（consumer 布局修复）**：testing 期 asset 轴继承此前在消费者工程恒失败——`resolveAssetAxisInheritance` 用 `detectRepoLayout(projectRoot)` 向上找 `harness-runner.ts`（工程根在它下方，必抛"gate fingerprint 重算异常"），且无条件并入"build fingerprint 链未接入（7.2b pending）"。3.0.x 起按 `inferRepoLayout(projectRoot)` 推断布局；链 3（build）由同一 testing 阶段 `device_test_install` 的 build/install HAP 指纹一致性承担（不一致 → testing FAIL，走不到继承）。同时 `deriveQualityAxes` 对**零映射 check** 的 visual/asset 轴判 `NOT_APPLICABLE`（ut 无 visual 检查、plan/review/ut 无 asset 检查），不再造假 `UNVERIFIED`；testing 期 asset 零检查面例外——那正是继承入口，保持 `UNVERIFIED` 交 `applyAssetAxisInheritance` 接管（继承 PASS / 漂移 STALE / 无 coding summary 保持 UNVERIFIED）。有 check 但全 SKIP（盲档）仍 `UNVERIFIED`。**放弃的准确性**：继承不再单独复核 HAP；HAP↔源码树绑定非密码学，靠 review attestation（源码未漂移）+ B03 ut 出包唯一化间接成立，密码学绑定留 7.2b（3.1.0）。
- **P0 需求完成凭证自本版可达**：完成侧 `runtimeFidelityEvidenceIssue` 此前只认 legacy `runtime_fidelity`（该字段无 writer 生产），native 证据永不满足 → 有 P0 device flow 的需求永远拿不到 `feature-completion.json`。3.0.x 起按 trace 协议三态分派：`dispatchHylyreResult` 判 `v1` → 只核 doc 身份（run/attempt）、`artifact_binding` 在场、testing phase-evidence-manifest 冻结了 evidence 与 trace（schema/绑定/HAP 已由 testing 门禁裁决一次并被 manifest 冻结、`lineage_fresh` 保证未改，完成侧不重算）；`legacy_unsupported` 仅在 doc 带 `runtime_fidelity` 时走原 legacy 校验（过渡）；`unsupported`（缺 `schema_version` / legacy 版本却声明 v1 协议）一律 `needs_fix`，即使带 `runtime_fidelity` 也不回落。**放弃的准确性**：完成侧信任 testing 门禁的 native 校验与冻结 manifest，不做第二次裁决。
- **WARN 视觉缺口不再阻断 release**：视觉债务账本此前 ① 按 check id 归集，而 WARN-only 的 `visual_diff` 结果以 `visual_diff_layout_invariants` 之名落盘（`structured.kind` 仍 `visual_diff`），早先真缺陷轮留下的 BLOCKER 债务永不闭账；② 把 WARN 来源（OCR 未捕获行、静态启发分、顶部一屏外、布局不变量 minor）记为 open 债务并永久阻断 release；③ 每个阶段都用 open 债务压 visual 轴，回退重跑的 coding 被 testing 遗留债务污染。3.0.x 起：`visual_diff` 来源按 `structured.kind` 归集；四态收口——FAIL 或非 MINOR SKIP（盲档整体 SKIP，既有兜底保留）开账/续账，PASS 或 WARN 关账，仅 MINOR SKIP 或缺席保留历史；WARN 仍经 check 结果、summary、`visual_debt_disclosure` 披露，只是不入账、不阻断；B08 给 `visual_reference_viewport` 的特殊清偿条件撤销（来源登记保留，宿主已有条目在下一轮该 check WARN 时按通用规则关账）；债务压 visual 轴只在 testing 期（release point），账本写入仍每阶段执行。**放弃的准确性（用户已授权）**：WARN 级视觉缺口不再阻断 release；FAIL 来源（真缺陷）仍入账阻断，B07 minor 不产候选不受影响。
- **旧 feature 无需整链重跑**：修复前闭环的 feature，其上游 summary 快照里的 visual/asset `UNVERIFIED` 是已落盘事实；不在 goal gate 环境下独立跑 `harness-runner --phase <p> --feature <f>`（full track、verdict PASS、receipt 校验通过）即由既有 `finalizePhaseClosure` 重写该阶段 summary 与 manifest，不跑 agent。是否只重跑 testing 还是整链，按各 feature 的复用事实核对后决定，框架不预设。
- **缺陷用 FAIL、披露用 WARN**：四个靠账本阻断发布的缺陷观察此前用 WARN 承载（`render_visibility_calibrate` 节点在、像素不可见；`asset_placeholder_present` 占位可见≠真素材；`asset_materialization_sanity` 非 brand-critical 违例；`visual_parity_unverified_crop` 非硬像素契约下 crop 未验真），WARN 不再入账后会失去阻断。3.0.x 起它们报 **MAJOR FAIL**（severity 不变、不升 BLOCKER）：phase verdict / summary blockers / 质量轴 hardFails 只数 BLOCKER FAIL，对这四类检查不变（`on_violation` 生命周期 hook 按其 BLOCKER/MAJOR 契约会多收到这四类违例——本仓与 hmos-app profile 未注册任何 on_violation hook，当前无行为差异；将来注册返回 BLOCKER 的 hook，其对这四类的裁决权与对其它 MAJOR FAIL 相同）；账本按四态开账 → testing 期压 visual 轴 → release BLOCKED，与改前一致。披露类来源（静态启发分、OCR 未捕获行、顶部一屏外、多模态降级、软 enforcement 的 `visual_parity`、仅 minor 命中的 `visual_diff`）保持 WARN。**放弃的准确性**：这四类缺陷在 phase report「失败项明细」与 summary 计数里显示为 FAIL 而非 WARN（原本就不阻断 phase，现在仍不阻断）。
- **消费者无需动手**：无配置变更、无 schema 版本变化、账本不迁移；`visual-debt.json` 里旧的 WARN 来源 open 条目会在该 check 下一轮 PASS/WARN 时关账。

### 3.0.x：即席跑机内置设备门 + `device:ready` 独立就绪入口（Breaking，plan c7d2a9e4 / openspec adhoc-device-entry-gate）

即席设备 CLI（`adhoc-device-test`）此前**从未接入设备入口门**：全文只有一行读 `HARNESS_HDC_TARGET`，而普通模式/goal 之外没有任何人注入它；恢复桥又只消费已注入的目标（`未显式指定目标，跳过就绪检查`），于是"凭据登记好了却永远不触发自动解锁"，锁屏上跑即席只会一路撞到 `screen is locked`。同时全仓没有任何"只解锁 / 只确认设备"的命令，解锁只是重跑设备阶段的副作用。3.0.x 起两件事收口：即席三个碰设备分支内置同一道门，另加一个独立就绪入口。

- **行为变化（Breaking）**：即席执行（`--plan` / `--steps-file`）、`--dump-ui-only`、`--observe-ui` 三个分支现在都在**第一个设备命令之前**起设备门（`ensureHylyreReady` 之后；stderr 出现 `ADHOC_PHASE=device_gate`）。此前它在单设备宿主上不问策略、由 hdc 隐式选唯一在线设备直接跑；现在**策略 ok 才跑**，`device_policy_unset` 即 fail-fast、原文透传四选一。**存量用户首次会撞一次四选一**：只想保持原来的手工解锁习惯，跑一条 `npm run device:set -- --manual-unlock` 即可（manual 档=人保证设备可用，框架不碰口令），此后行为与从前一致外加一次 wake+快照（设备已解锁时约 1–3 s）。仅 derive（只给 `--steps`）与用法错误分支不起门。门未通过时不发出任何设备命令，执行/observe 分支落 `error_kind='device_not_ready'` 的 trace placeholder。
- **新命令 `npm run device:ready`**（`npx ts-node scripts/device-policy.ts --ready [--serial <sn>] [--json]`）：把"解锁手机 / 手机准备好了吗"变成一个可点名的动作，不需要 feature、bundle、acceptance 或测试报告。非冻结上下文走与阶段入口**同一道门**（策略 → 解析 → 就绪 → 注入），冻结上下文（goal 注入的子进程）沿用冻结目标与冻结授权、复用运行期恢复，异 `--serial` 直接拒绝且零设备操作。
- **`--ready --json` 与 `--check --json` 同一份两段契约**：判定完成（`ready` / `device_policy_unset` / `ambiguous` / `blocked` / `frozen_target_mismatch`）一律**退出 0**，调用方看 `code`；只有执行失败（凭据库不可读、配置损坏）非零退出且 stdout 无 JSON。JSON 形状：`{ ok, code, serial, target_kind, reused_frozen, notes, reason? }`。人读模式沿用 `0 / 3 / 1`。
- **结果只对本次调用有效**：`ok=true` 表示这次确认了 `serial` 这台目标可用——`target_kind=physical` 才能说"手机已解锁"，`emulator` 是"手机未就绪、已授权模拟器可用"，`unknown` 是"目标可用但未完成真机 attestation"。该命令**不持有托管会话、不跨命令传递目标**（managed 档下起的实例随进程退出即回收），后续即席/正式入口各自起门重解析；notes 里写着这条边界。**要操作 App 就直接跑即席 CLI**（它自带门），不要先 `--ready` 再即席（重复检查，managed 档还会起停两次）。
- **请删掉自写的解锁脚本**：临时补接线用的脚本（直调 `ensureUnlocked` / `buildUnlockDeps` / 硬编码凭据版本、绕过 `collectPolicyStatus` 策略入口）现在没有存在理由，改用 `device:ready` 或即席 CLI。**若它落在 `framework/` 目录下尤须删除**——那里是发布件解压目录，消费者写入违反 consumer-framework-boundary，下次 UPDATE 会被覆盖。
- **未改动**：PIN 仍只能由用户本人在真实 TTY 用 `--enroll` 登记（agent 不代跑、口令不进对话），`ensureDeviceReady` / `runPhaseEntryDeviceGate` 的冻结放行 / `ensureDeviceReadyAtRuntime` / `collectPolicyStatus` / 恢复桥的判定一律未动，即席也没有变成 phase。
- **放弃的准确性**：① 每次即席执行多一次 wake+快照，managed 档下门可能起模拟器实例；② `--ready` 在 managed 档只能证明"能起来并就绪"，随即回收；③ 冻结上下文里的 `--ready` 只做运行期恢复，探测判不出（`unknown`）报 `ok=false, code='blocked'`（"无法确认锁屏状态"）而不放行——独立命令没有后续操作可验证，宁可让人看一眼手机；④ `--ready` 成功不等于此后一直解锁，锁屏超时后仍由既有运行期恢复桥再解一次，不加轮询保活。

## 首选路径：初始化 Skill 的 UPDATE 模式（编排化 · S1–S4）

当实例根已存在 `framework.config.json` 时，再次执行 [`framework-init`](skills/project/framework-init/SKILL.md)（`/framework-init`）进入 **UPDATE** 模式，流程为：

| 步 | 动作 |
|----|------|
| **S1 探测** | `init-orchestrate.ts --scope project` 只读产出 `InitTaskPlan`（**零写盘**） |
| **S2 计划批准** | `init.task_plan` + `init.materialized_adapters` 多选；手动模式用 `init.task_decision`（**禁止 Q1=y**） |
| **S3 执行** | 枚举 decision JSON + context JSON（OS 临时目录绝对路径）→ `init-orchestrate --execute` → preflight + `executeInitPlan` |
| **S4 摘要** | `buildRunSummary(run-log)` |

要点：

1. **项目 config 变更**（架构 DSL、`materialized_adapters`、paths 等）在 S2 收集进 `configWritePayload`，S3 由 executor 写入。
2. **个人 `agent_adapter` 与宿主 IDE 路径**不在项目 init 配置——首次跑 catalog/spec 等阶段时 `check-personal-setup.ts --json --ensure` 内联写入个人级 `framework.local.json`（多 adapter 见 [`personal-setup-gate`](skills/reference/personal-setup-gate.md)）。
3. **增删物化 adapter** 时更新 `materialized_adapters[]` 并重跑 S3；旧 adapter 目录可能残留，列给用户手工处理，**不自动强删**。

日常 framework 版本跟进应走上述 UPDATE 编排，而不是手工散落改多份文件。

---

## framework 控制面写边界（3.0.0 Breaking：runtime Git/hash 家族退场）

原先的做法是：发布件随包下发 `framework/RELEASE-MANIFEST.json`，harness 启动时逐文件 sha256 比对，漂移判 BLOCKER；随后为保护这个事后检查本身，又依次长出 manifest sidecar 自校验、外来文件扫描、真人具名 drift allowlist 与六 subtype 的 halt/恢复矩阵。

它不是安全边界：manifest、sidecar 与被校验文件同处一个可写目录，同一主体能一并修改。范围也被推到最大——2026-08-31 的直接反例：一份**不参与运行**的 vendor 移交文档只少了一个文末空行，hash 事实无误，却让 catalog、testing 与设备执行全部 BLOCKER。

**3.0.0 起改为把写权限从宿主身份拿走，并彻底删除普通运行的 Git 身份裁决**：

- **谁能写由执行环境授予**：host consumer task 对 framework 控制面**物理只读**（task sandbox / 只读挂载 / 受限 OS token + ACL），只有用户或 CI 显式启动的 updater 在升级窗口内临时可写，完成后恢复只读。env、`framework.config.json`、agent 自报身份、当前目录都可伪造，一律不构成身份。
- **无法强隔离时只保留合作式编辑工具守卫**：覆盖 Write/Edit/MultiEdit/NotebookEdit，判定异常 fail-open；shell、脚本、`node -e` 与场外进程不在射程。没有 Git/hash/manifest 查时 detector 兜底。
- **宿主 Git 完全无关**：是否为 Git 仓、tracked/staged/committed/clean、HEAD 是否仍是旧发布件均不影响 Maison init/phase verdict 或 Framework identity。

### 消费者需要动手的地方

- **新运行不再有 framework integrity 结果**：不生产 `framework_integrity`、`framework_control_plane_dirty`，也不保留永久 SKIP/PASS 空壳。旧 summary 的 `framework_drift` / foreign / manifest subtype 仍可只读展示，不批量重写。
- **`framework.config.json` 的放行字段失效**：`integrity.drift_allowlist` 与 `integrity.allow_local_drift` 可为存量配置无损读取保留，但读取即忽略、不能解锁守卫、不能影响 verdict，也不再产生运行时迁移 advisory。请在后续配置维护中删除。
- **包 hash 仍在可信边界**：Maison `release:pack`/`release:verify` 与明确 updater/集成操作保留校验；普通 phase 不读取或重算 per-file manifest。包身份（version / source_commit / built_at / sidecar 声明的 manifest SHA）继续可读，只作展示。
- **`docs/vendor/**` 不再进发布件**：它是与外部 vendor 的交接材料，不参与运行。升级后该目录不会出现在 `framework/` 下。
- **dev/source layout**（framework 自身仓，无包内 manifest）只会显示 identity unknown/SKIP，不影响其 `npm test`；不存在 runtime integrity gate。

## 顶层测试计划新增 `execution_channel`（3.0.0 Breaking）

`test-plan.md`「测试用例清单」表每条 TC 必须声明唯一**执行通道**，值域冻结为 `hylyre | visual | manual:<gap_class> | provider:<capability-id>`。缺列、缺值或非法值都会让 testing FAIL，并要求一次性迁移——harness **不会**按用例名、优先级或步骤散文替你猜通道。

- **为什么**：此前派生器可以自行写 `explicit_skip_tc_ids`。静态门拒绝入口 selector 后，它没有回报"无法编译"，而是把入口 TC 挪进 skip 仍宣称覆盖完整；剩余用例的前置状态随之全部失真，设备停在首页，一整轮执行级联失败。执行责任必须由测试计划作者声明，不能由编译器自行处置。
- **派生器不再有 skip 决策权**：正式派生只编译 `channel=hylyre` 的**全集**，不得新增/删除/改写通道，也不再产出 `explicit_skip_tc_ids`（历史产物仍可读）。任一 `hylyre` case 编译失败——含"首个断言之前没有同 case 的 setup/navigation 动作"——则整份 Hylyre 计划不启动，并回报该 TC 的根因与下一责任阶段。
- **manual/provider 三态**：固定 known class 且当前工具确无原语的 `manual:<gap_class>`、inactive/SKIP provider 为 `unsupported_gap`（留分母、不算 PASS）；裸 `manual`、未知 class、未登记 provider、active 但无 per-TC producer 的 provider 为跑机前 `invalid_test`。框架不接受人工确认、`confirmed_by`、质量 receipt 或 manual resume 把 gap 洗成 PASS。
- **对账按通道精确**：derived/trace/timing 的精确集合只与 `channel=hylyre` 闭合，visual/manual/provider 的 TC 不再被误报成"缺 trace"；报告总分母仍覆盖全部顶层 TC。
- **迁移动作**：在顶层 `test-plan.md` 用例表末尾加一列「执行通道」，逐条填写并进入 plan review。改动任一 TC 的通道都会改变计划 identity，不得在派生或回灌时静默重写。

## selector 静态门恢复开放世界语义（3.0.0）

feature ui-spec 只建模本 feature 新增的页面，首页/卡包/添加卡片等既有入口天然缺席。因此 selector **不在 ui-spec 只给 provenance WARN 并放行**，最终合法性由本轮真机 StepResult 的 selector evidence 裁决。

静态 BLOCKER 收窄为可确定错误：非法 selector/match、正式 `by_text` 缺显式 `match: exact|contains`、ui-spec 已证明的同屏多映射无消歧、`contains` 只命中带 children 的聚合 Text/Row，以及同一 acceptance checkpoint 结构化绑定的 `target_element_id` 与计划 `by_id` 明确不等。框架**不会**把 ui-spec、acceptance 与 contracts 合成第二套 canonical selector registry，也不从散文抽取目标 ID。

---

## goal 无头假 PASS 事故链根治（goal-fakepass-hardening）——四项 Breaking

> 立项动因：bc-openCard 事故（goal 无头链绿灯放行严重残次品）。openspec change
> `goal-fakepass-hardening`；plan e3a9c5d1。

1. **review closure attestation 无 grace window**：check-testing 新 BLOCKER
   `review_closure_attestation`——存量 feature 首次跑新版 testing 前**必须补跑一次
   review 闭环**（`check-receipt --phase review` 通过时自动生成
   `review/reports/review-closure-attestation.json`）。review 后任何产品源码变更（含
   contracts 未登记的新文件/新模块）→ testing FAIL，回跑 review 重审。
2. **goal run 状态枚举重命名**：成功侧不再产出裸 `COMPLETED`——新枚举
   `CHAIN_SLICE_COMPLETED`（仅链切片语义）/
   `DEFERRED_CAPABILITY_MISSING`（强 1:1 意图+缺视觉能力 preflight 终态）。feature 级完成
   只认 `verify-feature-completion`（goal-status 尾行 `feature_status=`）——旧 run 的
   `COMPLETED` 与 `AWAITING_HUMAN_REVIEW` 事件仅保留读取兼容，新 writer 不再生成。
3. **headless 决议账本改 JSONL**：goal 环境阶段闭环强制
   `<phase>/headless-assumptions.jsonl`（schema + registry 完整性 BLOCKER 校验，见
   user-confirmation-ux §9.3）；markdown 降为人读投影。
4. **P0 AC 结构化 checkpoint 强制**：存在 P0 device 交互 AC 的 feature，acceptance.yaml
   须声明 `flows`（有序屏链）与逐 AC `checkpoint`/`requirement_ref`（源片段 sha256 验存）
   ——存量 feature 重跑 spec 时须补齐（check-spec `acceptance_flow_structure` BLOCKER）。
   P0 用例 skip 继续 fail-closed：旧 `p0_skip_waiver` confirmation receipt 只读且不 gate。
   （下面这段 explicit-skip 口径已被 3.0.0 的「顶层测试计划新增 `execution_channel`」一节取代，
   仅保留为历史记录：）~~缺口属于既有 `explicit_skip_tc_ids` 登记时，
   testing 保持 FAIL，但会产出 coding repair candidate，由 goal 回退 coding 修复并重测。~~
   **3.0.0 现行口径**：新计划与派生器禁止写 `explicit_skip_tc_ids`（登记即 BLOCKER），历史登记
   仅只读诊断——保持 testing FAIL 且**零自动 coding candidate**。
   status 为空或未经登记的 trace skip 留在 testing 恢复执行；只有带机器 blocked/failed
   `capability`/`infrastructure` 事实（`outcome.cause` 或 `outcome.failure`）或
   `blocking_class` 信号的外部阻塞才走既有 DEFERRED。
   `await_human_p0_skip` 主动首触 halt 已退役，仅保留历史事件读取兼容。
   此外，每条 `ut_layer=device|both` 的 P0 AC 必须由至少一条 P0 TC 覆盖；把相关 TC
   降为 P1/P2 会由既有 `acceptance_to_test_case` 原地 BLOCKER，不得借降档退出 P0 分母。
   真机命令含 `--skip-assert-expected` 时，报告用例表仍须忠实投影 trace 的逐条状态，
   但测试结论只能声明「不达标」或「有条件达标」，不得声明「达标」。

配套：旧 confirmation receipt/trust registry/credential issuance 机制已退役；安全、法律、密钥、
付款、发布等真正外部权限仍走各自的 external authorization 边界，但不能改写质量事实。

---

## 盲宿主视觉根治（blind-visual-hardening）——四项 Breaking

> 立项动因：bc-openCard 二轮事故（盲宿主线框级 UI 全绿交付「达标可发布」）。openspec change
> `blind-visual-hardening`；plan a9d4c7e2（codex/cursor 四轮 review 定稿）。

1. **负面产品裁决从此阻断闭环与推进**：review 结论「不通过」/testing 结论「不达标」→ 该
   phase BLOCKER FAIL（`negative_verdict_closure`）；下游 phase 启动即消费上游 summary
   机器裁决（`upstream_verdict_gate`：verdict 非 PASS/blocker 未清/证据 stale → BLOCKER）。
   存量 feature 若带未闭环的「不通过」报告，重跑对应上游阶段前不得推进。四个 phase-rules
   yaml 已登记新门禁 → **gate_fingerprint 变更，存量回执按 stale 治理重跑**（预期行为）。
2. **summary schema 1.1**：新增 `report_validity`（报告合法性，独立于产品裁决）+
   `quality_axes`（functional/visual/asset/evidence 四轴对象化，harness 派生非 agent 自报）+
   `release_readiness`/`completion_status` 投影。1.0 summary 兼容读取，但**不作 1.1
   feature-completion 干净依据**（`summary_schema_current` needs_fix——须当前 gate_fingerprint
   下重跑，防历史假 PASS 重入新状态机）。visual/asset 轴 UNVERIFIED（如盲档视觉未验真）
   → `release_readiness=BLOCKED`；可靠能力缺失时投影 capability-missing/deferred，能力具备但证据
   缺失或无效时 FAIL/回修。legacy `human_visual_acceptance` 不再清偿视觉债务，用户反馈进入
   correction/successor run 并由机器证据重验。
3. **盲档素材纪律升级**：`effective_image_input=none` 时 `acquisition: crop` 须满足可信
   消费态（resolved_path + source/bbox/tool/hash provenance 并可确定性复算）否则 spec BLOCKER
   （`blind_crop_prohibition`）；物化进模块 media 的 brand-critical 素材空白/纯色/损坏 →
   coding BLOCKER **档位无关**（`asset_materialization_sanity`）；占位必须为可见语义占位
   （text_avatar/插画框/SymbolGlyph），空白 PNG 一律非法。素材缺供给走 `spec/asset-request.md`
   问人清单（registry `vision.asset_request`）。
4. **UI 需求 spec 前置意图闸扩面**：逐阶段驱动路径（非 goal preflight）同样执行档位三态
   检测（`fidelity_capability_pregate`）——强 pixel 意图+盲模型 → capability defer，出路是配置
   可用 provider 或以新 requirement/correction 改变目标；不能用 receipt 降档。含混意图按冻结输入和
   确定性默认策略解析，不再设置 `vision.blind_tier` 人签动线。

新增非 breaking 能力：视觉债务 SSOT（visual-debt.json+md，open/closed/accepted 三态审计
分立）；确定性视觉反馈（visual-feedback.json，两类信号分立，盲模型的"文本化眼睛"）；
设备渲染可见性 calibrate 观察节点（enforce 升级待实测回灌）。
宿主复验规程见 `docs/operations/blind-host-replay-runbook.md`。

> **⚠ 上述批次曾引入的「盲档可实例化 UI kit」已于 3.0.0 收口前整体撤销**，见下节。


### 3.0.0：撤销强制 Maison UI kit（Breaking，plan e6b3f8d2 t3）

**为什么撤销**：宿主 run 20260825T011950Z-eddfb2 实锤——framework 把一套具体 ArkUI 组件
实现升级成了**强制产品契约**，并要求宿主在 `framework.config.json` 里指定 vendoring 落点。
对守规 agent 这是结构性不可满足：spec 强制声明 kit block、plan 冻结的 contracts 不含 kit、
coding 只读 contracts —— 不 scaffold 就判「未物化」、scaffold 就判「越界」，双输烧尽重试预算。
**产品组件归属唯一归宿主：framework 不得规定宿主源码形态。**

1. **删除的机制**（这些能力/配置/入口不再存在）：
   - `profiles/hmos-app/ui-kit/**`（九个 ArkUI 组件模板 + block 清单）与 scaffolder、
     三段闭环 check、实例锚点模块及其单测；
   - `framework.config.json` 的 `paths` 下 **kit 目标目录配置项**与其四级解析
     （显式配置 → common 层推导 → architecture 推导 → halt）。**存量配置里该键留着无害
     （多余键不报错），但已完全不被读取，建议删除**；
   - ui-spec 组件节点的 `block` 字段（**schema 已删除：继续声明会被判非法字段**）；
   - 全部 `ui_kit_*` check id 与 `ui_kit_conformance` blocking class；
   - 真机缺陷的**锚点漂移**分类（历史 evidence 里的该分类字符串读侧仍可解析，但不再驱动回修）。
2. **selector 契约回归裸 ui-spec 节点**：测试计划的 `by_id` 必须是 ui-spec 声明的
   **组件节点 id**、`by_text` 必须与 ui-spec `text` 精确等值。`maison:<feature>:<screen>:<node>`
   实例锚点语法与其后缀契约已删除。
   **存量影响**：带 `maison:` 前缀 selector 的测试计划、以及产品代码里注入的同款元素 id，
   **须按 ui-spec 节点 id 重新生成**；不重新生成的条目会被判 `test_contract`
   （selector 无 spec 依据），不会被误判成产品缺陷。
3. **页面身份判据换源（行为等价，精度边界更明确）**：视觉采集判断「应用错页」不再靠
   `maison:` 组件 id 前缀，改为复用既有 `visual-diff-nav` 的 **screen identity 声明**：
   只取各屏 `all_of`/`any_of` 的**正向 id**、按**精确 id** 判在场（`none_of` 不作所有权
   证明——它只是「目标页禁入锚点」，不保证该锚属于本应用）。三态语义冻结：目标屏正向 id
   命中=`matched`；目标未命中但**其他已确认屏**（`proposed=false`）正向 id 命中=
   `mismatched`（确定性错页）；`proposed=true` 的未确认候选不作应用页面所有权证据。系统树
   无任何已确认 id（或工程只声明了 text/route）=`probe_failed`（证据不足，不作内容
   正证据）。**建议**：给每个 P0/golden 目标屏都配至少一个 id 锚点，否则错页只能判 probe_failed。
4. **盲档结构地板改由「产品组件所有权链」承接，并收紧为硬地板**：
   ui-spec P0 节点 → `plan/visual-parity.yaml` 的 `components[].contract_component` →
   `contracts.yaml` 的 `components[].name` → 该组件 `file` ∈ `contracts.files`。
   这三项**不受 `coding.visual_parity_enforcement=warn|reachable|off` 降级**
   （复用既有 `visual_parity_coverage`，不新增 check id）：
   - P0 节点缺 `contract_component` → BLOCKER FAIL（含 `enforcement=off`）；
   - P0 mapping 引用的组件在 `contracts.components` 中不存在 → BLOCKER FAIL
     （数组为空时自然无法满足；旧实现反而跳过存在性检查）；
   - P0 mapping 引用组件的 `file` 未列入 `contracts.files` → BLOCKER FAIL。
   非 P0 mapping 与 assets/tokens/结构相似度等**视觉质量项照旧遵守 enforcement**。
   **存量影响**：默认 `warn` 的宿主若此前只写了 P0 节点却没做组件映射，plan 阶段会开始
   BLOCKER——补齐 visual-parity/contracts 映射即可，framework 不规定组件如何实现。
5. **npm script 改名**：`ui-kit:placeholders` → **`asset:placeholders`**
   （素材占位能力保留、与 kit 解耦）；`ui-kit:scaffold` 删除。
6. **保留**：`nav_bar` / `list_row` / `sheet_scaffold` 等词继续作为 ui-spec 的**通用结构
   语义 `type`**，不绑定任何具体组件实现。


---

## Goal run 出生与基线统一（3.0.0）

- 新 run 必须同时具有 `manifest.json` 与唯一 `run_created`；manifest-only/重复或损坏出生事件
  现在判 `CREATION_INCOMPLETE`，不可 resume/attach/supervisor 接管，但不占用同 feature 的
  HALTED/PARTIAL successor 位置。
- 含 `coding`/`ut` 的 chain 在出生时冻结 `manifest.run_base_sha`。goal UI/UT 门禁不再读取
  `HARNESS_DIFF_BASE_REF`；旧 `coding-base.json` 只给没有 `run_created` 的合法 legacy run 读取。
- `run_base_sha` 同 run 不可 override/rebase。自动 successor 继承 lineage baseline；祖先无可信
  基线时须由操作者在 goal runtime 外显式执行
  `--supersede <old-run-id> --rebaseline-to <当前 exact HEAD>` 创建新问责边界。
- 旧 run 无需回填 `run_created` 或 `run_base_sha`，resume 也不会自动补造。若 legacy anchor 已损坏，
  请保留证据并走显式 rebaseline successor，不要编辑旧 manifest/events 洗白。

---

## 视觉闭环二期（visual-capability-truth）——Breaking（随切片滚动登记）

> 立项动因：20260718 宿主 goal run 首次实测——治理层全生效但能力误判/真机基建/回退编排
> 五层新缺陷。openspec change `visual-capability-truth`；plan e9c4a7f3（codex 五轮 review 冻结）。

1. **visual-diff-nav schema 2.0（S2）**：新格式 `{schema_version:"2.0", screens:{<id>:{steps,
   identity}}}`；旧顶层数组格式**兼容可读**（steps-only），写回一律 2.0。`identity` 为页面
   身份锚点（`all_of`/`any_of`/`none_of`，成员 text/id/route；最低强度=≥2 独特文本或 1 个
   强 id/route）。**pixel_1to1 的 P0 屏缺已确认 identity → `visual_diff_capture` BLOCKER
   FAIL**（`proposed: true` 的自动候选不作数——须人工核对后置 false）。迁移/候选生成：
   `cd framework/harness && npm run visual-diff-nav:migrate -- --project-root <宿主根>
   --feature <f> [--apply]`。采集顺序变更：navigate → dump uitree → identity gate →
   screenshot——身份不匹配记 `screen_identity_mismatch`，截图归档 `_mismatch/` 不进正式
   目录、不计 captured（错误页面从此进不了视觉流水线）。
2. **hylyre 中文 UTF-8 round-trip 前置（S2）**：`ensureHylyreReady` 新增真实链路中文
   round-trip（steps→hylyre parser→predicate→stdout 回读逐字符比对），失败 → device
   testing 前置 BLOCKER（toolchain 类）。spawn 链恒注入 `PYTHONUTF8=1`+
   `PYTHONIOENCODING=utf-8`（修复 Windows 下诊断日志中文变 `����` 的管道假象）。
3. **`vl_multimodal` 终签硬化（S3）**：`verified: verified / verified_method: vl_multimodal`
   从此要求信任链齐备——runner 签发的 invocation_bound capability receipt（inline canary
   路径 B）+ 参考图逐张验读回执（结构化工具事件，无解析器 adapter **结构性不可签**）+
   attestation 非 contradicted/evidence_gap；goal 态两张回执还须**属当前 invocation**
   （`MAISON_GOAL_ATTEMPT` 精确匹配——旧 attempt 的互洽回执对不可为本 attempt 产物终签）。
   存量自签 vl_multimodal 在下次 spec harness
   即被拒（出路：有 provenance 能力的 adapter 重签，或按 capability-missing/deferred 诚实投影；
   legacy `human_confirmed` 不再放行）。新增 spec 检查 `vision_output_counterevidence`（U+FFFD 等强证据 →
   BLOCKER + blind-safe 策略降级；缺证 → WARN 同样使签名失效；`source_ref` 须解析到
   已知 reference id 才算映射；**反证缺席最多记 `unverified_clean`——verified attestation
   须正向 provenance（OCR 流在场且全部 UI 文本正向匹配参考文本）+ 终签链全绑定共同铸造**，
   blind-safe 降级的解除仅认 runner supersede 事件（时间在后）或正向验证成立的新 hash
   verified）。终签消费端同步收紧：attestation 必须 verified（unverified_clean 不可签）、
   effective policy 必须 visual、两张回执 invoke **精确等于** `spec-<attempt>` 且带 **runner
   事件锚**（runner 每个 spec invocation 结束后清理并重签发回执，文件 sha256 写入 goal-run
   事件；无事件锚/hash 失配的回执一律拒——agent 伪造回执文件不再可行）、refs 回执须逐张
   覆盖**当前** authoritative 参考图（hash 核对；无参考图=无验证对象不可签）。
4. **goal 态源码变更责任链（S4，3.0.0 替代旧授权链）**：ut/testing 不拥有产品源码；
   发现实际改写时，runner 记录路径、owner 与 pre/post hash，作废本 invocation 及旧 closure，
   保留字节为未受信输入并自动 `backtrack_to_phase:coding` 全量重验。旧 confirmation receipt、
   runner policy、`manifest.pre_authorized_mutations` 或 agent 自写 `approved_by` 均不能把非 owner
   写入洗白；删除文件同样按 write violation 处理。只有重复/不稳定改写、不可读或预算/指纹
   熔断才诚实终止，人工 resume 不重置质量结论。
5. **goal 态 visual ledger 单写者（S5）**：agent 自跑 harness 不再直写
   visual-rounds ledger（写 `goal-runs/<runId>/intermediate-rounds.journal.jsonl`
   proposal——**按 goal run 隔离**，attempt 序号跨 run 重号不再互相污染；runner 顺序
   重放重算后收编；`disposition: journaled` 新枚举）；交互态直写不变。attempt 内中途
   重跑 harness 不再产生孤儿行误熔断（20260718 halt 直接触发器根治）。
6. **vision 信任状态退役（当前版本）**：
   `vision/artifact-attestations.jsonl`、`vision/policy-downgrades.jsonl` 及其 hash-chain、
   supersede、迁移、checkpoint/head/HWM、`vision_lineage` 已全部退出运行时。升级宿主
   **无需迁移或清理**；旧文件即使损坏也不会再被读取、写入或影响路由/恢复。当前视觉能力
   只看本次 probe/capability receipt，`vl_multimodal` 只核本次 capability/reference receipts
   与当次反证结果。旧文件可按普通无消费者文件人工删除。

---

## device visual-diff 缺陷枚举契约（round2）

`visual-diff.json` 每屏新增可选 `defects[]`（正向渲染缺陷枚举：`clipping`|`overlap`|`shape_mismatch`|`missing_render`|`other` + `bbox` + `severity` + `note`）与采集层自动写入的 `edge_tile_divergence`/`edge_over_threshold_tiles`。

- **pass 契约**：`verdict=pass` 屏不得含 blocker/major defect（含则 pixel_1to1 FAIL、否则 WARN）。
- **pixel_1to1 须逐屏枚举**：finalized verdict 的 `defects` 缺失（`undefined`）在 pixel_1to1 下判 **BLOCKER/FAIL**（补 `defects[]`、确无缺陷写 `[]` 即解除），与既有 `reverse_missing` 对称——**消费者旧 `visual-diff.json` 在 pixel_1to1 下会硬挂，须重跑 device-testing（采集层重写 + VL 逐屏枚举 defects）或手动补 `defects[]`**。非 pixel_1to1 不受影响。
- **边缘哨兵**：采集层对 ref/shot 算结构散度，超阈 tile 未被 `defect.bbox` 覆盖且达地板 → WARN（低置信、永不 gate）；若属误报可补对应 `missing_render` defect 的 bbox 或复核该区域。

---

## 构建执行复用与报告分层（execution-reuse-and-report-layering）

本节全部为**消费者无需动手**的行为变化：没有新 env、没有新 CLI、没有新产物格式要迁移；旧记录不带执行键即不参与复用，自然失效。

### UT 一次门禁只出一次 ohosTest 包

同一次 `--phase ut` 里，`ut_hvigor_build` 出的包直接交给 `ut_hvigor_test` 用，test 阶段不再用同参数重跑一次 `genOnDeviceTestHap`。

- **可见变化**：`hvigor-ut-build.<module>.log` 与同名 `.meta.json` 在 test 阶段跑完后**仍是 build 阶段那一份**（此前会被第二次构建覆盖，事后无法证明第一次编译发生过）。
- **不承诺节省量**：「hvigor 命中 cache 只需毫秒」在仓内无任何证据（`HvigorRunResult` 无 cache 字段、诊断不解析该信号），本次确定收回的只是**一次无条件进程 spawn** 与上面那次日志覆盖；真实耗时以宿主实测为准。
- **放弃的准确性**：test 阶段不再顺手重建包。包在两次门禁之间被外力删改时，从「第二次构建重新出包」退化为 `hap_not_found` 报错——判据仍是真实产物在盘。

### UT 执行键复用（新目录 `<reports>/<feature>/ut/<stamp>/ut/`）

UT 装机执行开始沿用 testing 侧既有的执行键复用：输入完全没变、上一轮同键成功且证据齐备时，回填冻结件重算门禁，**不发一条装机/执行 hdc**（`hdc list targets` / `wm size` 这类**设备身份查询**不算执行调用，仍会发生）。

- **新落盘目录**：`doc/features/<feature>/ut/<stamp>/ut/`，内含 `execution-key.json` 与逐模块冻结件 `frozen.ut-result.<module>.json` / `frozen.hdc-test.<module>.log`；顶层同时留一份 `ut-result.<module>.json`。旧 run 目录不带执行键记录，天然不参与复用。
- **整轮键、不做半复用**：HAP 摘要、选中用例集、hvigor invocation fingerprint 三项**按模块名排序逐模块拼接后再 sha256**。任一模块的任一项变 → 整轮真跑。这样 suite 棘轮的「全部模块已执行」判据永远看的是同一轮结果，不会拿到跨轮拼装。
- **四类一律真跑**：本次调用没真的出过包（例如直调 test helper 的路径）、任一输入变、最新同键 attempt 失败、执行事实冻结件缺失、设备身份未知、`--force-device`。
- **`--force-device` 覆盖面**：help 文案由「testing 专属」改为「testing / ut」，语义不变——仍是唯一显式逃生口。
- **`timing_complete` 字段一名两义**：hylyre leg 仍是「timing 覆盖全部 case」，UT leg 是「全部选中模块的结果与 hdc 日志已逐模块冻结」。字段名沿用以免动 testing 侧 schema 与消费者，含义差异见 `execution-key.ts` 的类型注释。
- **每轮都留一条描述自己结局的记录**：UT 在 dispatch **之前**先落一条 `outcome:'started'` 的非成功记录，跑完覆盖成真实结果。跑挂/被杀/抛异常的那轮因此留下的最新记录是非成功的，下一轮不会把更早的成功当成「最新」。

### `hdc-test.log` 改为 `hdc-test.<module>.log`（Breaking：只影响按字面名找日志的人工习惯）

多 ohosTest 模块时旧的固定名会被第二个模块覆盖。现在按模块命名，实际路径见 `ut_hvigor_test` 结果的日志落盘行。若你的脚本或笔记里硬编码了 `hdc-test.log`，改成按 check 结果给出的路径读。

### report-only 对账区分执行事实与派生统计

`--report-reconcile-only` 的 check id（`report_reconcile_only`）、BLOCKER 严重度与「零设备调用」承诺全部不变，缺口分两类处置：

- **执行事实缺口**（哪个包 / 哪台设备 / 哪次 run / 哪些 case 真跑过；含源 meta 本身缺 `reused` 布尔或 `hapBuiltAt`）→ 仍是 **BLOCKER FAIL**。
- **派生统计缺口**（timing 文件缺失或陈旧、pipeline 段耗时、case 耗时行、报告正文与 timing 不符）→ **先重建**（timing 由 trace + meta 重算，报告正文由既有生成器重算），重建后闭合即 PASS；仍不闭合才 `status: WARN`（severity 仍 BLOCKER）+ `failure_kind: derived_statistic_unavailable`，details 明写「该统计项为 UNKNOWN，不构成执行事实结论」。**没有新增 check id、没有新增 CheckStatus 成员。**
- **原始协议缺口不是派生统计缺口**：v1 结果缺 schema 必填（含 `stepResultV1.duration_ms`）仍由冻结 schema 门判 `unsupported_result_protocol`，是 hard。
- **性能类 AC 例外**：test-plan「关联 AC」列写了 `NFR-*`、且该 id 在 spec 的 `acceptance.performance[]` 里声明时，该 TC 的耗时缺口**不接受重建**，留在 hard 桶。两侧任一没写就识别不到，按 soft 处理——这是 spec 书写约定的已知边界，本次**不加新校验**。

### 「没量到」不再写成 `0ms`

`device-test-timing.json` 的 `cases[].duration_ms` 放宽为 `number | null`。legacy `0.3-p0` 日志 cost 分配分支里没有对应 cost 行的 case 记 `null`；报告对应耗时格写空值占位（`—`），不再写假的 `0ms`。**v1（`0.4-p0`）分支一行未改**：`steps=[]` 的 skip case 求和得 `0` 是**正确的 0**，照旧写 `0ms`。`UNKNOWN` 字面量只出现在 check details 与报告备注列，绝不写进被耗时解析读的格子。

### attended 不再被注入无人值守禁问块

attended（session owner 在场、走 executor bridge）的 phase prompt 不再包含 `## Unattended execution` 模式段（headless 声明、`approval_mode`、"MUST NOT stop to ask"、覆盖 phase SKILL 停等、逐门自动决议与 `headless-assumptions` 账本指令），改为一句诚实说明：phase SKILL 的停等确认按原义执行、经 bridge 回传。**完整性红线与确定性检测段两种形态照常注入，正文一字未改。**

顺带纠正 detached 正文里一条失效话术：账本缺行会让 `check-receipt` BLOCKER 判 phase closure 失败——该否决已退役，现改为「账本是审计留痕，不构成授权，也不单独否决 closure」。attended 的 `headless-assumptions.jsonl` 会因此更稀疏，该账本本就无门禁消费者。

---

## 失败归因与 prior review 消费一致（attribution-and-prior-review-consistency）

本节全部为**消费者无需动手**的行为变化：没有新 env、没有新 CLI、没有新分类、没有新状态；旧 run 的相关字段仍可读，只作历史看。

### PASS、无 blocker 且无 runtime 失败事实的轮次不再输出 `failure_kind_classified`

判据由「本轮有 summary」收紧为「本轮有失败」：summary 必须**自己表达失败**（`verdict` 非 `PASS`，或 `blockers` 非空）才算失败事实；缺 `verdict` 的 summary 按 fail-closed 仍算失败。满足收紧条件的轮次，`phase_verdict` 不再带 `failure_kind_classified`，`reconcile_observation.phase_outcome` 不再带 `failure_kind`，也不再合成 blocker 签名。

- **典型现场**：脚本 PASS、零 blocker、`harness_exit=0`、`advance_blocked=true` / `advance_block_reason=closure_open`、`action=retry` 的那一轮。closure 未闭环是**工作流状态**，此前却被 catch-all 标成 `code_regression`，还经 `--resume` 的 continuation 带进下一轮。
- **不是「PASS 就一定没有 kind」**：`hasRuntimeFailureEvidence` 一字未改，仍单独充分——超时、API 错、空产出、操作者中断、`agent_failed`、harness 非零退出、closure 定稿错误、可信缺陷或 unverified 非空，任一在场时 PASS 轮照常输出该字段。按「PASS 就没有 kind」去排障会读错。
- **FAIL / INCOMPLETE 一字未改**，`advance_block_reason` / `assess_recommendation.reason` / blocker 列表照常落盘。
- **放弃的准确性**：无失败事实的那一轮读不到任何 kind 字样，事后排障改看上面三项。这正是 P1-8 立项时接受的代价，本次只是把它从 `advance` 支补齐到 `retry` 支。

### `ui_spec_fidelity_gate` 的归因由 `code_regression` 改 `spec_capture_gap`

该门禁的每个 FAIL 出口（`unreachable` / `not_probed` / `not_yet` / `mismatch`，以及「有视觉能力却没核对原图」）说的都是**验读证据没建立起来**，没有一支指向产品源码。此前落 catch-all 后会触发「查 goal-run 起始 commit 以来改过的文件、先把上一轮改动 revert 掉」的重试指导——对一个缺视觉回执的 spec 阶段是错向指令，改后不再触发。

- **熔断/累计 halt/责任归属全部不变**：`spec_capture_gap` 不在 signature halt、累计 halt 家族与外部重试责任三个集合里，与 `code_regression` 今天的待遇逐字相同；该 blocker 仍是 `agent_fixable`，回喂与签名过滤不变。
- **没有新增分类**：不新增 `FailureKind` 成员、`CheckStatus`、check id 或 blocker schema 字段。B02 的四态措辞继续只做人读文案，留在 blocker 的 `details` / `suggestion` 里逐条回喂。
- **放弃的准确性**：①事件层分不出 `mismatch` 与 `not_probed`，差别只在 `details`/`suggestion`；②归因按 id 落位而非写 `CheckResult.failure_kind`，故这四个出口的 blocker `classification` 仍为空——重试 prompt 里这一条是无标签的 `- ui_spec_fidelity_gate` + details + suggestion，不会出现 `[spec_capture_gap]` 字样；③本次**不**给它加 actionability 注册项，结构性 `unreachable` 仍按 agent 可修重试。

### goal 阶段存档在沿用既往 PASS 时会出现 `verifier.report.md`

以 `completed_with_prior_review` 闭环的 phase，其 run 级存档（`<run>/phases/<phase>/harness/`）此前是 `verifier_evidence: null` + `verifier.report.md: null`——同目录 `summary.json` 副本却写着「沿用既往 PASS 闭环、材料未重审」，只读存档的下游会读成「这阶段根本没有可采信的 verifier 结论」。

- **现在**：存档按「当前 subject 优先，回落 `summary.verifier_closure.reviewed_subject_id`」取第一份验真通过的证据，把**被沿用的那份报告**复制为 `verifier.report.md`，并在 `verifier_evidence` 上置 `reused_from_prior_review: true`。
- **两条反例不变**：当前 subject 自己有验真报告时取当前证据、**不**标沿用；本 phase 从未 PASS 过时存档仍是 null + 文件 null，不会凭空回落到一份 FAIL 或不存在的报告。
- **文件名与快照集合未变**，也没有新增 evidence 校验状态。
- **放弃的准确性**：存档里的 `verifier.report.md` 可能不针对当前材料——靠 `reused_from_prior_review`、同目录 `verifier_closure` 与 `semantic_not_reverified` 三处并陈防误读。goal report 的 MD 正文本就不渲染该字段，本次也不新开渲染面。

### prior review 的复用政策一字未改

`findPriorPassVerifierEvidence` 的择新规则、「从未 PASS 过仍是 BLOCKER」、WARN `verifier_prior_pass_reused` 的 id 与严重度、`current_material_not_reverified` 的 diff 口径、以及非 goal NEXT「先去跑 verifier」与 check-receipt 兜底沿用的先后关系，全部保持原样。

---

## 显式 `evidence_profile: balanced` 现在在 goal/headless 也生效（B05）

**缺省不写该字段的工程零变化**——三个 mode 下仍逐一等值于 strict。此前 `resolveEvidencePolicy` 在 `mode !== 'interactive'` 时直接返回 strict，`config` 参数根本不参与求解：宿主在 `framework.config.json` 里写了 `evidence_profile: "balanced"`，goal 编排的每一轮都被无声丢弃。现在降档只由 config 显式声明触发，与 mode 无关；档位仍写进 `evidence_policy_snapshot.profile_resolved` 与控制台。

声明 balanced 后的代价分**两条范围不同**的轴，不要合并理解：

| 轴 | 范围 | 效果 |
|---|---|---|
| **verifier** | plan / review / ut / testing **四个** phase | 关闭：不签发 request、闭环不要求该轴。**spec / coding 仍 required**（保留集写死为 `{spec, coding}`，`balanced_verifier_retained_phases` 未接线，宿主不可调） |
| **trace** | **全部六个** feature phase（**含仍要求 verifier 的 spec / coding**） | 缺失由 FAIL 降 WARN。**"提供但损坏"仍恒 BLOCKER**——本批同批修好了 legacy 回执路径上的一个洞：过去是否去读磁盘由回执自报的 `trace_json.exists/path` 决定，canonical 路径上一份损坏 trace.json 配一句 `trace_json: {}` 就能在 optional 档下降成 missing WARN。现在**以盘上文件为准**，回执声明只在 canonical 缺席时作兼容回退 |

`receipt` 两档同为 `not_applicable`（07a41ec6 T4 起已退出闭环输入），`exploration` 两档同为 `required`——这两条零变化。脚本门禁、编译/执行、契约闭包、范围与漂移判定、`product_behavior_switch_scan` / `p0_coverage_integrity` / pixel_1to1 等红线**一律不降**。

**policy off 只是"不要求"，不等于"忽略"。** 当前 subject 已有一份验真通过（终态块回显 subject 匹配、verdict 与 blocker_count 自洽）且 verdict ≠ PASS 的 verifier 报告时，即使该 phase 的 verifier 已被关掉，闭环仍照常否决（`verifier_not_pass` BLOCKER），summary 保留 `verifier_subject_id` / `verifier_report` 并把 `next_action` 定为 `fix_verifier_findings_then_rerun_harness`。沿用的前提是**材料身份未变**：该 subject 签发时落盘的材料视图（`verifier.material.<subject>.json`）与本轮重算的材料面在 phase 输入/产物文件哈希、`gate_fingerprint`、脚本报告投影三项上全等。**改 `evidence_profile` 本身不构成材料换代**——档位不在材料面内，所以"strict 轮跑出 FAIL、随后改成 balanced"不会把这份否决洗掉；改了 phase 输入/产物文件才会。（prompt 模板与被审源码这两面在关轴后算不出来，明确排除在比较外：它们变了仍会沿用旧 FAIL，是多否决方向。）**报告缺席或为 PASS 时才是零要求、不阻断**——这正是 balanced 买到的东西。解除一份已记录的 FAIL 需要跑一轮 strict 让 verifier 自己撤回结论；改配置不构成通过。

## plan 三章节可声明「不适用：<依据>」（B05）

`data_model_typed` / `interface_signatures_complete` / `component_tree_per_page` 过去只认代码块，纯逻辑或无新页面的 feature 只能编造一个空 `interface` 过门。现在章节在场且正文含 `不适用：<依据>` 行时：

- `contracts.yaml` 对应集合（`data_models` / `interfaces` / `components`）为空 **且真源可信** → 记 **SKIP**（severity 各自不变），`details` 写明判据来源与作者依据；
- 集合里有条目却写不适用 → **假 n/a**，按各自原 severity 记 **FAIL** 并点名 contracts 条目（两个 BLOCKER 项因此阻断本阶段；`component_tree_per_page` 是 MAJOR，属 check FAIL 而非阶段阻断）；
- **真源不可信一律不接受声明**：`contracts.yaml` 缺失、根节点非 mapping 解析失败、或该集合有 `shape_issues` 留痕（例如 `data_models: {}` 被归空）时落回今天的判定，绝不给 SKIP。

章节本身仍必须在场（由 `required_chapters` 独立要求）；判据只看 contracts 集合是否为空，不推断 contracts 自身有没有漏声明，也不解读 `components[].kind`。

## verify-ut 不再按 expect 数量判 FAIL（B05）

检查 4B 第 5 条改为按"该 `it` 若被错误实现会不会失败 + 是否覆盖该规则的边界/异常"判定：**用单条精确断言完整验证一个纯函数是合法形态**，不再因"只有 1 个 expect"判 BLOCKER FAIL；堆三条 `assertLargerThan(0)` 却对错误实现照样通过的空壳用例仍判 FAIL，"只测 repository 静态数据结构而 acceptance 要求业务流程"这一支保留。

配套给检查 4 第 1 条与 4B 第 2 条各加了适用范围（否则单断言用例仍会被这两条判 FAIL）：

- **纯函数 / 单规则用例**（无 data_boundary 替身、无多阶段状态迁移）：调用序列断言与中间态/终态断言按**不适用**处理，4B 第 2 条的"两类断言"不作要求；
- **流程类用例**（驱动 coordinator / 涉及 data_boundary / 有阶段迁移）：三项要求与两类断言**逐字保留**，判定逻辑不变。

形态由被测对象决定，verifier 按代码判，不接受"我说它是纯函数"。脚本侧 `it_drives_flow` 的 severity/status/判定式**一字未改**（本就是 MAJOR WARN），只是它的建议不再指向数字。

---

## 3.0.x：consumer golden evaluator 加 `--feature`（非 Breaking，plan 4d9c1f72 D7）

`harness/scripts/consumer-golden/evaluate-bc-opencard.ts` 此前把 feature 名写死为 `bc-openCard`，宿主的 feature 目录叫别的名字（例如 `bc-openCard-1`）时，`featureDir`、当前 build 指纹、coding 素材门三处一起读到不存在的路径，`run_binding` 必 FAIL，`candidate:promote` 也就永远拿不到 `verdict=PASS`。

- **新增 `--feature <name>`**（导出 API 同步加可选 `GoldenEvalInput.feature`），贯通全部四个消费点：build 指纹、`featureDir`（goal-runs 事件 / device-testing 证据）、coding `summary.json` 素材门、报告体的 `feature` 字段。
- **默认值仍是 `bc-openCard`**：不传该参数（或传空白）时四处取值与加参数之前**逐字相同**，报告除时间戳外逐字节相等（回归用例见 `harness/tests/unit/consumer-golden.unit.test.ts`）。
- **消费者动作**：宿主 feature 目录名不是 `bc-openCard` 时，跑包内 evaluator 要显式加 `--feature <宿主 feature 目录名>`；`candidate:build` 打印的第 3 步提示已同步带上该参数。名字就是 `bc-openCard` 的宿主无需任何改动。

---

## 3.0.x 索引：六阶段重构 B01–B05（只索引，各节正文见对应小节）

3.0.x 的五批改动各自已有小节，本节**只做索引**，不重复正文。**唯一需要消费者动手的是 B01**；其余四批升级后即生效，无需任何动作。

| 批 | 小节标题（本文件内） | 一句话 | 消费者动作 |
|---|---|---|---|
| B01 | 「3.0.x：可诊断的产品失败照样签发 verifier request（非 Breaking，plan 3a7f9c12 / openspec verifier-repair-diagnostics）」 | review 的负面裁决与 UT 的真实断言失败这两类**已复现**的产品失败，现在照样签发 verifier request 驱动回修；产品裁决（`verdict=FAIL` / exit 1 / `closure_status=open`）一字不改 | **需要动手**：重新物化 `.claude/agents/verifier.md`、`phase-executor.md` 与 Stop hook（`.cac` 同），把调用前置由"脚本 PASS 才可调用"改为"harness 签发了 request 才可调用"。未刷新只会保持改动前行为，不会出错 |
| B02 | 「3.0.x：视觉终签改绑材料，invoke 级金丝雀回执停产（非 Breaking，plan 8d2b4f60 / openspec vision-evidence-material-binding）」 | `vl_multimodal` 的能力证明回落到 run 级 preflight 金丝雀、材料证据改按内容哈希寻址，`vision/capability-receipt.json` 与 `capability_receipt` 事件整套停产 | 无需动手。盘上残留的旧回执文件无消费者、不影响任何门禁结论，不必清理 |
| B03 | 「构建执行复用与报告分层（execution-reuse-and-report-layering）」（含其下四个 `###`：UT 一次出包 / UT 执行键复用 / `hdc-test.<module>.log` / report-only 对账分层 / 「没量到」不写 `0ms` / attended 不再注入无人值守禁问块） | UT 一次门禁只出一次 ohosTest 包；同输入第二次调用按执行键复用冻结件、零装机零执行；report-only 对账把"执行事实"与"派生统计"分成 FAIL / WARN 两桶 | 无需动手。只有"按字面名 `hdc-test.log` 找日志"的人工习惯要改成 `hdc-test.<module>.log` |
| B04 | 「失败归因与 prior review 消费一致（attribution-and-prior-review-consistency）」（含其下四个 `###`） | PASS、无 blocker 且无 runtime 失败事实的轮不再输出 `failure_kind_classified`；`ui_spec_fidelity_gate` 的归因由 `code_regression` 改 `spec_capture_gap`；沿用既往 PASS 的阶段存档会带 `verifier.report.md` | 无需动手。prior review 的复用**政策**一字未改，变的只是呈现与归因 |
| B05 | 「显式 `evidence_profile: balanced` 现在在 goal/headless 也生效（B05）」+「plan 三章节可声明「不适用：\<依据\>」（B05）」+「verify-ut 不再按 expect 数量判 FAIL（B05）」三节 | 显式 balanced 在 goal/headless 与 interactive 同解（**默认仍是 strict**，不写该键行为不变）；plan 三章节可声明「不适用：\<依据\>」；verify-ut 不再按 `expect` 条数硬判 FAIL | 无需动手。想降档才写 `evidence_profile: balanced`；关轴 ≠ 忽略已有负面结论（`verifier_not_pass` 仍拦） |

> **标题层级不齐（已知，不改）**：B01/B02 两节是 `###`（挂在本文件开头 3.0.0 大节之下），B03–B05 是 `##`。本索引按实际层级指路——统一层级会打断已发出的锚点引用，收益为零。

---

## 把 framework 发布件集成到目标工程

Maison 只交付已经过 pack/release verify 的 `framework-<semver>.zip`。在目标工程根解压，得到 `<repo-root>/framework/`；升级时用新发布件镜像覆盖旧目录。不要从源仓直接挑文件复制，也不要采用第二种 Git 布局。

集成完成后，在工程根跑 **`/framework-init`**（S1–S4 编排）。mechanism 任务在 **S3 批准后**由 executor 执行。宿主的 SCM 状态与配置都不参与 init/catalog/其它 phase 裁决：init **不读取、不诊断、不创建、也不修改**宿主 `.gitignore`，也不从 SCM 历史恢复 `framework.config.json`。

| 阶段 | 做的事 |
|------|--------|
| **S1** | 只读 `InitTaskPlan`（`init-orchestrate.ts --scope project`） |
| **S2** | 确认元数据 / 架构 DSL / **`materialized_adapters` 多选**；生成 decision + context JSON |
| **S3** | executor：config merge/写入、adapter 物化、harness-install、全局 phase 等 |
| **S4** | 结构化摘要 + 提醒团队成员跑 **`check-personal-setup --json --ensure（阶段前置门控）`** |

**严禁**：

- 在 S1 探测阶段写 adapter 产物 / config（副作用仅在 S3）。
- 在项目 init 里配置 personal `agent_adapter` 或 DevEco 路径（走 setup → `framework.local.json`）。
- 用 legacy **Q1=y / Step 0.3.4** 文本协议代替 registry widget（已废弃）。
- 把 S3 `run-global-phases` 失败解释为「环境问题」跳过——全局 phase 不依赖外部工具链，失败说明发布件集成不完整、init 未完成或 framework bug。

---

## 本文件与「实例侧迁移说明」的关系

**本 `MIGRATION.md` 留在发布件 `framework/` 内**，供所有接入工程只读参考。

若初始化 Skill 在实例根生成「迁移备忘」或「与当前 config 对齐的检查清单」，那是**针对该工程当前状态**的一次性产物，**不替代**本文的通用约定；二者冲突时以 **Skill 流程 + `framework.config.json` + harness 实际校验** 为准。

---

## 版本变更记录

### 宿主运行边界真值（Windows CLI 选择 · requirement 来源 · 视觉证据可达 · CodeAgent 放行 · v3.0.0）

**适用范围**：升级到修复三次宿主 run（0.138 模型兼容 400 / guardian error 5 / inline canary 误拒签）并放行 CodeAgent 的 framework 版本。

**行为摘要（非破坏性为主，一个可选新字段）**：

1. **Windows 无头 CLI 选择真值**：解析器不再跨 PATH 目录全局偏好 `.exe`；按 `where.exe`/PATH 目录原顺序取首个明确受支持且可 spawn 的形态（`.cmd/.bat` 经 cross-spawn；无扩展名文件必须为原生 PE（MZ）头像，POSIX/ELF shim 不再仅凭存在入选）。若此前依赖“后置 `.exe` 胜出”，实际执行身份可能变化——以 `adapter_probe` 事件的 `resolved_binary` 字段为准核对。
2. **probe/invoke 同一绝对路径**：adapter version probe、视觉金丝雀与正式 phase invoke 复用同一 session 解析结果；`adapter_probe` 事件新增 `resolved_binary` / `resolved_binary_kind` / `shadowed_candidates`（诊断）。旧 CSV/报告解析器如按旧字段消费不受影响（仅新增字段）。
3. **正式 phase invoke 硬失败早停**：child spawn race、guardian containment 建立失败（CreateProcess/Assign/Resume，`[maison-guardian]` + ASCII marker 绑定投影为 `spawn_error`）、CLI/config 参数不兼容、Codex 结构化 `status=400 + invalid_request_error + requires a newer version of Codex`，命中即 `phase_halt(adapter_cli_hard_failure)`（external，零内容 retry、不跑 harness、不伪归因 `spec_file_exists`）。普通内容失败（含无 guardian 诊断的 exit 2）行为不变。
4. **`--requirement-file` 来源保留（新增可选 manifest 字段）**：fresh manifest 新增可选 `requirement_source_files`（项目根相对列表），条件纳入身份哈希；resume 只读冻结值；successor 继承并在显式 file 增量时去重追加。**旧 manifest 无该字段不受影响**（身份哈希条件包含，resume 不误判漂移）。参考图发现改为单一共享集合：需求正文显式图片 ∪ 项目内来源文件直接父目录一层图片（canonical 去重排序），仅并集为空才回退 `ux-reference/`；capability/OCR 预扫/prompt/refs receipt 生产与验证共用同一分母，spec 漏声明任一发现图片将 FAIL。
5. **fidelity-intent SSOT 可选 `requirement_source_files`**：旧 doc 缺字段按 legacy 兼容（不判 corrupt）；在场须为字符串数组。
6. **inline canary 判卷统一 SSOT**：结构化 adapter 读纯 `agent-events.jsonl` 终态、非结构化 adapter 只消费本次 invoke 的 stdout 与退出事实（不再读含 prompt echo 的混合 `agent-output.log`）；能力与可审计性分轴——`tool_event_provenance=none`（如 Codex）即使 canary=tool_read 也不得签 refs receipt/`vl_multimodal`，产物诚实写 `verified: unverified`（best-effort WARN 可继续、hard contract FAIL，门槛不降）。
7. **CodeAgent 放行**：headless 全权限支持集加入 `codeagent`（复用 `--dangerously-skip-permissions`/stdin/stream-json/Read parser）；Chrys 保持拒绝。真实 CLI flag 错误由统一 hard-CLI 早停承接。

**实例升级 checklist**：

1. 升级 framework 后重跑 goal 前，可在 dry-run 观察 `adapter_probe.resolved_binary` 确认 Windows 下实际选中的 CLI 形态与预期一致（多版本共存合法，PATH 首选项即执行身份）。
2. 若使用 `--requirement-file`，新 run 的 manifest 会多出 `requirement_source_files`；**不要手工删除**——它是参考图发现的锚点（来源文件直接父目录一层）。
3. CodeAgent 首次接入建议先 `codeagentcli --help` 记录版本，再做最短 Goal-mode smoke；如遇真实 unknown flag，请保留 stderr 证据（框架会一次停机并据实追加签名，不预猜）。
4. 旧 run `--resume` 无需迁移：无 `requirement_source_files` 字段时发现语义回退到旧两级输入（正文显式路径 + ux-reference 回退），行为不变。

### Skill 层 scope 重构（`project/` + `feature/` · 去数字前缀 · v2.3.0）

**适用范围**：升级到根 `skills/` 按生命周期 scope 分 `project/` / `feature/`、逻辑 skill-id 保持扁平 slug 的 framework 版本。

**行为摘要（BREAKING）**：

旧编号目录（编号前缀形态）已全部扁平化；现行物理 layout 为 `skills/project/{framework-init,catalog-bootstrap}` + `skills/feature/{spec,plan,coding,code-review,business-ut,device-testing}`，逻辑 skill-id 为扁平 slug。详见下方语义 alias 与 [`skills/skills.index.yaml`](skills/skills.index.yaml)。

**现行物理路径（源）**：

| scope | 路径 | 逻辑 skill-id |
|-------|------|---------------|
| project | `skills/project/framework-init/` | `framework-init` |
| project | `skills/project/catalog-bootstrap/` | `catalog-bootstrap` |
| feature | `skills/feature/spec/` … `device-testing/` | `spec` … `device-testing` |

**实例根跳板（物化目录/文件，扁平 id）**：`.cursor/skills/{framework-init,catalog-bootstrap,spec,…}/`、`.claude/commands/{spec,plan,…}.md`、`.agents/skills/{coding,…}/` 等；不再生成编号形态旧目录。

**registry `skill:` 值**：`confirmation-registry.yaml` 全部改为扁平 id；`setup.adapter` / `setup.deveco_path` 的 `skill:` 迁到虚拟 `_personal_setup`（无独立 SKILL 目录）。

**SSOT**：`skills/skills.index.yaml` + harness `resolveSkillPath(id)` 为唯一 id→物理路径解析入口。

**实例升级 checklist**：

1. 集成含本重构的 Maison 已验证发布件。
2. 工程根跑 **`/framework-init` UPDATE**（S1→S4），物化**新扁平跳板名**与 inline 链接。
3. **UPDATE init 自动清理**残留旧跳板（实例根仍使用编号形态或语义旧名 prd-design、requirement-design 等的遗留目录/文件；**不删**现行扁平跳板 spec / plan / coding 等）；删除前备份至 `.framework-backup/<timestamp>/`，可按需回滚。CREATE 模式不删除。
4. profile `skill-assets.yaml` 与扩展 skill 引用改为扁平 slug。
5. **profile 镜像路径保持扁平**：`profiles/<profile>/skills/<skill-id>/`（**不得**含 `project/` 或 `feature/` 嵌套）。

---

### Init 编排化重构（两条入口 · `materialized_adapters` + `framework.local.json`）

**适用范围**：升级到含 `init-orchestrate.ts` / `init-task-planner.ts` 的 framework 版本；实例仍用 legacy 单文件 config（含 `agent_adapter`、project 级 DevEco 路径）。

**行为摘要（BREAKING 面向实例维护者）**：

| 旧 | 新 |
|----|-----|
| 项目 init 选单个 `agent_adapter` | 项目 init 选 **`materialized_adapters[]`**（可多选 claude/cursor/generic） |
| `framework.config.json` 含 `agent_adapter` | 外迁到 **`framework.local.json`**（个人级本地配置） |
| project config 写 `toolchain.devEcoStudio.installPath` | 外迁到 **local**；hmos-app 走 **`check-personal-setup --json --ensure（阶段前置门控）`** + `setup.deveco_path` |
| Step 0.3.4 **Q1=y** 文本 | **`init.task_plan` + `init.task_decision`** widget |
| `check-init` 探测时写 gitignore | 已整体退场：init 不再读写宿主 `.gitignore`（3.0.0） |

**实例升级 checklist**：

1. 集成含编排器的 Maison 已验证发布件。
2. 工程根跑 **`/framework-init` UPDATE**（S1→S4）；S2 确认 `materialized_adapters` 覆盖团队使用的 IDE。
3. S3 应执行 **`migrate-config`**（若 planner 挂载）：自动把 legacy `agent_adapter` / DevEco 路径外迁，并在 project config 写入 `materialized_adapters`。
4. **每位开发者**跑一次 **`check-personal-setup --json --ensure（阶段前置门控）`**，确认 personal `agent_adapter`（仅能从已物化列表选）。
5. `framework.local.json` 是个人级本地配置；是否忽略它由宿主自行在 `.gitignore` 决定（Maison 不代写）。
6. 跑 feature phase 前：`getFrameworkPersonalSetupStatus().source !== 'fallback'`（harness-runner 否则 exit 1）。

**CLI 速查（工程根）**：

```bash
# S1 探测（只读）
cd framework/harness && npx ts-node scripts/init-orchestrate.ts --scope project --project-root <repo-root>

# S3 执行（decision/context 由 Skill S2 写入 OS 临时目录，须绝对路径）
cd framework/harness && npx ts-node scripts/init-orchestrate.ts --scope project --project-root <repo-root> \
  --execute --decision-file "$TMPDIR/framework-init-<stamp>/decision.json" --context-file "$TMPDIR/framework-init-<stamp>/context.json"

# 个人 setup 探测
cd framework/harness && npx ts-node scripts/init-orchestrate.ts --scope personal --project-root <repo-root>
```

**回滚**：保留 `.framework-backup/<UTC>/` 下 config 备份；删除 `framework.local.json` 不会破坏已物化的 `.claude/` / `.cursor/` 产物。

---

### Feature-phase harness 报告外置（`paths.reports_dir_pattern`）

**适用范围**：已将 instance 升级到支持 `paths.reports_dir_pattern` 的 harness；希望 feature 维度脚本报告、`trace.json`、合并报告等与 `doc/features/<feature>/` 同树的工程。

**行为摘要**：

- **`paths.reports_dir_pattern`**（占位符 `<feature>`、`<phase>`）：解析为实例根下目录；推荐默认 **`doc/features/<feature>/<phase>/reports`**。
- **未配置**：harness **回退**写入 **`framework/harness/reports/<feature>/<phase>/`**（与 `_global/` 并存）。
- **`_global` 哨兵**：`init` / `catalog` / `glossary` / `docs` / `extensions` 等全局阶段始终在 **`framework/harness/reports/_global/<phase>/`**，不参与本重写规则。

**实例 checklist**：

1. 跑 `/framework-init` UPDATE；planner 若挂 **`confirm-fields` / `migrate-config`**，在 S2 用 registry 确认；S3 执行 `merge-framework-config` 写入 `paths.reports_dir_pattern`（**非手改 JSON**）。
2. 如需忽略新报告路径，宿主可自行在 `.gitignore` 增加 **`doc/features/*/*/reports/*`**（或等价宽泛规则），并保留 `framework/harness/reports/*` 以对齐全局阶段与遗留布局；这一步由宿主自行决定，init 不代写。
3. 如有历史产物在 `framework/harness/reports/<feature>/`，可选执行下文「Legacy 报告手动迁移」专节（init **不自动搬文件**）。

#### Legacy 报告手动迁移（opt-in · init S3 之后）

> init 只 modernize config，**不搬磁盘文件**。不迁也不影响新 harness 产出路径。

**路径对照**：

| Legacy | 新路径 |
|--------|--------|
| `framework/harness/reports/<feature>/<phase>/*` | `doc/features/<feature>/<phase>/reports/*` |

**不要搬**：`framework/harness/reports/_global/**`、`.gitkeep`

**回执提醒**：若 `phase-completion-receipt.md` 的 `trace_json.path` 仍指 legacy，迁移后需改路径或重跑闭环。

**单 feature 示例（PowerShell，工程根）**：

```powershell
$feature = "hwp-channel"
$legacyRoot = "framework/harness/reports/$feature"
foreach ($phaseDir in Get-ChildItem -LiteralPath $legacyRoot -Directory -ErrorAction SilentlyContinue) {
  $phase = $phaseDir.Name
  $dest = "doc/features/$feature/$phase/reports"
  New-Item -ItemType Directory -Force -Path $dest | Out-Null
  Get-ChildItem -LiteralPath $phaseDir.FullName -Force | ForEach-Object {
    $target = Join-Path $dest $_.Name
    if (Test-Path $target) { Write-Host "skip: $target" }
    else { Move-Item $_.FullName $target }
  }
}
```

#### 一次性搬迁（Bash）

在**仓库根**执行。跳过目录 `_global`；同名目标文件已存在则打印 `skip` 不覆盖。

```bash
#!/usr/bin/env bash
set -euo pipefail
REPORTS_ROOT="${1:-framework/harness/reports}"
FEATURES_ROOT="${2:-doc/features}"

[[ -d "$REPORTS_ROOT" ]] || { echo "missing dir: $REPORTS_ROOT"; exit 1; }

shopt -s nullglob dotglob
for feature_dir in "$REPORTS_ROOT"/*; do
  [[ -d "$feature_dir" ]] || continue
  feature="$(basename "$feature_dir")"
  [[ "$feature" == "_global" ]] && continue

  for phase_dir in "$feature_dir"/*; do
    [[ -d "$phase_dir" ]] || continue
    phase="$(basename "$phase_dir")"
    dest="$FEATURES_ROOT/$feature/$phase/reports"
    mkdir -p "$dest"

    for path in "$phase_dir"/*; do
      [[ -e "$path" ]] || continue
      base="$(basename "$path")"
      if [[ -e "$dest/$base" ]]; then
        echo "skip (exists): $dest/$base"
        continue
      fi
      mv "$path" "$dest/"
    done
  done
done
shopt -u nullglob dotglob
```

#### 一次性搬迁（PowerShell）

```powershell
param(
  [string]$ReportsRoot = "framework/harness/reports",
  [string]$FeaturesRoot = "doc/features"
)
if (-not (Test-Path -LiteralPath $ReportsRoot)) { throw "missing $ReportsRoot" }

Get-ChildItem -LiteralPath $ReportsRoot -Directory | ForEach-Object {
  $feature = $_.Name
  if ($feature -eq "_global") { return }

  Get-ChildItem -LiteralPath $_.FullName -Directory | ForEach-Object {
    $phase = $_.Name
    $dest = Join-Path $FeaturesRoot $feature | Join-Path -ChildPath $phase | Join-Path -ChildPath "reports"
    New-Item -ItemType Directory -Force -Path $dest | Out-Null

    Get-ChildItem -LiteralPath $_.FullName -Force | ForEach-Object {
      $target = Join-Path $dest $_.Name
      if (Test-Path -LiteralPath $target) {
        Write-Host "skip (exists): $target"
      } else {
        Move-Item -LiteralPath $_.FullName -Destination $target
      }
    }
    if (-not (Get-ChildItem -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue)) {
      Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue
    }
  }
  $featurePath = Join-Path $ReportsRoot $feature
  if (-not (Get-ChildItem -LiteralPath $featurePath -Force -ErrorAction SilentlyContinue)) {
    Remove-Item -LiteralPath $featurePath -Force -ErrorAction SilentlyContinue
  }
}
```

**回归**：搬迁后任选 feature 跑一次 `cd framework/harness && npx ts-node harness-runner.ts --phase ut --feature <name> --summary`，确认新报告落在 `doc/features/<feature>/ut/reports/`（或与自定义 pattern 一致）。

### v2.4：framework 自带文档体系 + `--phase docs` 新鲜度门禁

**触发原因**：v2.3 之前，framework 的对外讲解材料散落在实例工程的 `doc/` 下（如 `HarmonyOS-AI研发框架全景介绍.md` / `业务级UT策划.md` 等），随 framework 演进很容易过期且与实例工程语境耦合。v2.4 把这些材料吸纳回 framework 自身，并新增"自动检查文档新鲜度"的 harness 阶段。

**新增 / 调整**：

1. **新增目录 `framework/docs/`**：framework 的对外文档统一归口于此（不是给实例工程看的 README，而是给"接入 framework 的开发者 + 跨部门同事 + 决策者"看的长期演进材料）。子目录约定：
   - `framework/docs/overview.md` — 全景介绍
   - `framework/docs/skills/<n>-<skill-name>.md` — 每个 Skill 的对外讲解（独立于 `framework/skills/<id>/SKILL.md` 的操作步骤）
   - `framework/docs/concepts/*.md` — 跨 Skill 的核心理念（如 `terminology-guarding.md`）
   - `framework/docs/operations/*.md` — 操作手册（如 `harness-runbook.md`）
   - `framework/docs/evolution/` — 占位，未来放跨大版本演进笔记

2. **新增 `framework/docs/DOC_INVENTORY.yaml`**：声明每份对外文档"关心"哪些 framework 内部资产（SKILL.md / phase-rules / harness 脚本 / agent_adapter 模板等）。

3. **新增 `--phase docs` 全局阶段**：
   - 实现：`framework/harness/scripts/check-docs.ts` + `framework/harness/scripts/utils/doc-freshness.ts`
   - 规则：`framework/specs/phase-rules/docs-rules.yaml`
   - 行为：对 inventory 中每份 doc 取 git committer date，对其 `sources[]` 也取 git committer date；任一 source 在 doc 之后改动过 → 报 MAJOR `doc_freshness`（doc 可能已过期）；source 路径在仓库内不存在 → 报 MAJOR `source_paths_resolvable`。
   - 入口：`cd framework/harness && npx ts-node harness-runner.ts --phase docs`（无 `--feature`，与 `catalog` / `glossary` 同为全局阶段）。
   - **不阻塞 CI**：docs phase 设计上不引入 BLOCKER，最高 MAJOR；目的是提醒维护者，而不是卡住业务功能开发。

4. **新增 unit 套件 `tests/unit/doc-freshness.unit.test.ts`**：覆盖 inventory schema 解析、空 sources / 缺失 git history / 多源 stale 等多条分支；接入 `tests/run-unit.ts > SUITES`，`npm test` 自动跑。

5. **`Phase` 类型扩展**：`framework/harness/scripts/utils/types.ts` 的 `Phase` 联合类型新增 `'docs'`；`isGlobalPhase` 同步认领。`harness-runner.ts > VALID_PHASES` 与 `--list` 帮助文本同步更新。

**实例侧迁移要点**：

- 若实例工程的 `doc/` 下仍存有 v2.3 之前从 framework 同步过来的总览类文档（典型文件名：`HarmonyOS-AI研发框架全景介绍.md` / `业务级UT策划.md` / `Harness全链路验证说明.md` / `自然语言到技术模块-演进路线图.md`），**应在升级到 v2.4 后删除**——它们已被 `framework/docs/` 内的对应版本取代。
- 实例工程**自有的**文档（如功能 spec、plan、test-plan、PPT 复盘材料等）**不受影响**，照常留在 `doc/` 下。
- 集成发布件时，确认 `framework/docs/`（包括 `DOC_INVENTORY.yaml`）完整在场。
- 接入 v2.4 后跑一次 `npx ts-node harness-runner.ts --phase docs` 自检；若有 MAJOR，按 [`docs/operations/harness-runbook.md`](docs/operations/harness-runbook.md) §6.4 的对照表处理。

**回归方法**：
- `cd framework/harness && npm test` —— unit 套件应包含 `doc-freshness` 子项且全 PASS。
- `npx ts-node harness-runner.ts --phase docs` —— 主路烟雾，全 PASS 或仅显示已知 MAJOR（说明哪些 doc 该刷新）。
- **与 framework-init 的关系**：完整 `/framework-init` S3 含 `harness-install` 与 `run-global-phases`（catalog / glossary / docs）。用户**无需**在完整跑完初始化后再单独记两条命令自测；只有**未走 Skill 或只做了部分步骤**时，才需要手工补跑。

### v2.3：DevEco Studio 工具链识别 + ohosTest 装机闭环

**触发原因**：v2.2 落地的 `coding_hvigor_build` / `ut_hvigor_build` / `ut_hvigor_test` 三条 BLOCKER 在现代 DevEco Studio (≥ 5.0) 环境下全部以「未找到 hvigor」FAIL —— DevEco 5.0 起不再在工程根生成 `hvigorw.bat` 包装脚本，统一从安装目录调用 hvigor。v2.2 的「先看根 wrapper、再看 PATH」查找链全断。

**升级要点（实例侧需要做的事）**：

1. **DevEco 路径改走 personal setup（编排化重构后）**
   - 形态见 [framework/harness/config.ts](harness/config.ts) `ToolchainConfig`；写入 **`framework.local.json`**（个人级本地配置），**不在** project `framework.config.json`。
   - 推荐：团队成员跑 **`check-personal-setup --json --ensure（阶段前置门控）`**（framework-initb）；hmos-app 用 registry **`setup.deveco_path`** 确认探测候选。
   - 也可手工编辑 `framework.local.json` 后跑 `cd <repo-root> && npx ts-node framework/harness/scripts/detect-deveco.ts --path "<your-path>" --json` 验证（cwd 见 [skills/reference/harness-cli-cwd.md](skills/reference/harness-cli-cwd.md)）。

2. **`coding_hvigor_build` 改为项目级 `assembleApp`**：v2.2 是按 `contracts.modules` 逐个 `assembleHap`，遇到 HAR/HSP 库模块（无 `assembleHap` task）会假阳性。v2.3 改为一次跑 `hvigor assembleApp`（项目级 hook task），覆盖所有产物。**对实例无破坏**，行为更严格而已。

3. **`ut_hvigor_build` 改用 `genOnDeviceTestHap`**：v2.2 调的 `OhosTestCompileArkTS` 是 hvigor 内部 task，CLI 直接拒收。v2.3 改为 `genOnDeviceTestHap`（对外的 hook task），同时跑 ArkTS 编译 + 装包 + 签名。**对实例无破坏**。

4. **`ut_hvigor_test` 改走 hdc + aa test**：v2.2 的 `hvigor test` 在 HAR 库模块上直接报 `TestAbility.ets does not exist`。v2.3 改为 `genOnDeviceTestHap` 出包 → `hdc install -r` → `hdc shell aa test` → 解析 hypium `OHOS_REPORT_RESULT`。**对实例的影响**：以前没跑通过 `ut_hvigor_test` 的工程，v2.3 起才真正能跑通；前提是接好真机/模拟器并配好 `installPath`。

5. **失败诊断细化**：`ut_hvigor_test` 报告 details 会标 `失败阶段：metadata / hap_not_found / install / run / no_pass`，按标签快速定位。

6. **环境变量自动注入**：`hvigor-runner.ts` 会从 `installPath` 派生并注入 `DEVECO_SDK_HOME`、`JAVA_HOME`、`<installPath>/jbr/bin` 入 PATH（已存在的用户值不覆盖）。无须实例侧再单独配。

7. **三个文档默认动作的同步**（v2.2 的 hvigor 命令样例已过时）：
   - coding Step 6.5：编码阶段编译闭环改为「跑 harness `--phase coding` 触发 `coding_hvigor_build`」，不再让 agent 手敲 `hvigorw ...`。
   - business-ut Step 7.5 / 7.6：UT 编译 / 装机闭环同样改为「跑 harness `--phase ut`」，避免 agent 拼错 `hvigor test` 命令。
   - framework-init S3：`harness-install` + `run-global-phases` 含全局 phase；DevEco 路径见 **`check-personal-setup --json --ensure（阶段前置门控）`**（00b）。

**回归方法**：
- 全套：`cd framework/harness && npm test`（条数以 `tests/run-unit.ts` + `tests/run-tests.ts` 为准）。
- 端到端：在 home-page 上跑全 6 阶段 `harness-runner.ts --feature home-page --phase X`，要求真机在线。

### v2.5：workflow、extensions 元阶段、lifecycle hooks、instance_skill_bridge（当前）

适用：已集成包含 `framework/workflows/`、`extension-loader`、`hooks-dispatcher`、`check-extensions` 与 adapter `instance_skill_bridge` 的 Maison 发布件。

**建议在实例 `framework.config.json`（UPDATE diff 确认）补齐：**

| 字段 | 说明 |
|------|------|
| `schema_version` | `"1.1"`（与 `framework/specs/framework.config.schema.json` 对齐） |
| `active_workflow` | 默认 `"spec-driven"` → `framework/workflows/spec-driven.workflow.yaml` |
| `lifecycle_hooks_enabled` | 默认 `true`；`false` 时 harness 跳过 lifecycle hook 派发 |
| `paths.extension_dir` | 默认 `"doc/extensions"` |

**升级后动作**：需要实例扩展时运行 `/extension init` 补缺骨架，再运行 `/extension materialize`
按项目 `materialized_adapters[]` 刷新入口与 bridge；framework-init 不创建 extension skeleton。
最后运行 `/extension verify`。1.0 manifest 可继续原样使用。

> v3.1 起这些字段（含 `state_machine.*`、`paths.state_file` / `receipt_dir_pattern` / `docs_committed`、
> `toolchain.hvigor.*` 等）由 S3 `backfill-config` / merge-framework-config **机器化补缺合并**——见 §v3.1。

详见 [docs/concepts/extensibility.md](docs/concepts/extensibility.md) 与 [docs/evolution/extension-e2e-acceptance.md](docs/evolution/extension-e2e-acceptance.md)。

### v3.1：framework.config.json 字段级"只补缺、不覆盖"合并（merge-framework-config）

**触发原因**：v2.5 之前 framework-init §5.1 在 UPDATE 模式下只有「整文件替换 / 跳过」两档，
新版本 framework 引入新字段（如 `paths.extension_dir`、`paths.state_file`、`state_machine.*`、
`active_workflow`、`lifecycle_hooks_enabled`、`paths.docs_committed`、`toolchain.hvigor.*`）后，
老工程跑 `/framework-init` 无法机器化追平：选 Q1=y 会丢掉用户自定义的 `architecture` /
`project_name` 等字段；选 Q1=n 则新字段全漏。已观察到的真实事故：宿主工程 UPDATE 后仅补上
`project_profile` 单段，其它新字段全部缺失。

**升级后动作**（落在 framework 内，对实例**无破坏**）：

1. 新增 [scripts/utils/config-field-merger.ts](harness/scripts/utils/config-field-merger.ts)
   持有 `BACKFILL_FIELDS` 白名单（SSOT），定义"哪些字段允许在缺失时回填默认值"，
   默认值与 `harness/config.ts` 的 `DEFAULT_PATHS` / `DEFAULT_STATE_MACHINE` 单点对齐。
2. 新增 CLI 工具 [scripts/merge-framework-config.mjs](harness/scripts/merge-framework-config.mjs)：

   ```bash
   # 仅查看缺失字段与合并预览（不写盘）
   cd <repo-root> && node framework/harness/scripts/merge-framework-config.mjs --dry-run

   # 备份原文 → 字段级"只补缺、不覆盖"合并并写回
   cd <repo-root> && node framework/harness/scripts/merge-framework-config.mjs --apply
   ```

   `--apply` 会先把原 `framework.config.json` 备份到
   `<repo>/.framework-backup/<UTC>/framework.config.json`（与 adapter `auto_overwrite`
   机制同槽），再字段级合并写回。
3. `check-init.ts` 第 1 项（`inspect01`）在 POPULATED 时填充 `Inspection.missing_keys`，
   `stdout` 体检表的"诊断"列会追加一句「另有 N 个白名单字段缺失，建议跑
   `merge-framework-config.mjs --apply` 补齐」；`check-init.json` 携带完整字段路径列表。
4. **编排化后**：S1 planner / check-init 第 1 项在 POPULATED 时填充 `missing_keys`；S2 挂 `backfill-config` 任务，S3 executor 调用 merge（**取代** legacy 对话式补齐协议）。

**Framework 维护者侧**——后续若再引入新字段，**只需**：

1. 在 [harness/config.ts](harness/config.ts) `DEFAULT_PATHS` / `DEFAULT_STATE_MACHINE`（或同级常量）
   给出真实默认值；
2. 在 [scripts/utils/config-field-merger.ts](harness/scripts/utils/config-field-merger.ts) 的
   `BACKFILL_FIELDS` 数组追加一条 `{ path, defaultValue, note }`；
3. 在 [templates/framework.config.template.json](templates/framework.config.template.json) skeleton
   一并写入（保持 CREATE 模式与白名单同源）。

老工程下一次 `/framework-init` UPDATE 就会自动机器化追平，**无需**维护者再去 MIGRATION 里
逐条 checklist。

**严禁纳入 BACKFILL**（须 Skill 交互或 confirm pass）：`project_name` / `agent_adapter` /
`architecture.*`（必填）、personal DevEco 路径（**`check-personal-setup --json --ensure（阶段前置门控）`** → `framework.local.json`）、
`prd.*`（opt-in，需手工选 strict/warn/reachable/off 档位）、`atomic_service.*`（预留位）、
`paths.reports_dir_pattern`（行为级变更，经 S2 **`confirm-fields`** / registry 写入）。
legacy 顶层 `project_type` 由 **MIGRATION_RULES**（Pass 2）在 migrate-config 时 modernize。

### v3.3.2：init config 三 pass 同步（BACKFILL + MIGRATION + CONFIRM）

**适用范围**：framework 升级到含 `MIGRATION_RULES` / `CONFIRM_FIELDS` 的 harness 后，老实例
`/framework-init` UPDATE 须机器化 modernize `framework.config.json`，**不要求维护者手改 JSON**。

**三 pass 摘要**（SSOT：[config-field-merger.ts](harness/scripts/utils/config-field-merger.ts)）：

| Pass | 机制 | 典型字段 | init 入口（编排化） |
|------|------|----------|-----------|
| 1 BACKFILL | 只补缺失 key | `paths.state_file`、`state_machine.*`、`toolchain.hvigor.*` | S3 `backfill-config` |
| 2 MIGRATION | modernize 已有 key | `project_type` → `project_profile.sub_variant`；personal 外迁 | S3 `migrate-config` |
| 3 CONFIRM | 行为级变更 | （当前无；`paths.reports_dir_pattern` 已移入 BACKFILL） | — |

**`reports_dir_pattern` 默认值 SSOT**：`config.ts` → `DEFAULT_PATHS.reports_dir_pattern`（`normalizeConfig` 与 BACKFILL 自动注入；极旧磁盘 config 未配置时 `featurePhaseReportsDir` 仍回退 legacy `framework/harness/reports/`）。

1. 镜像覆盖新的 Maison 已验证发布件后跑 `/framework-init` UPDATE（S1→S4）。
2. S1 planner / check-init 查看 `missing_keys` / `migration_keys` / `confirm_keys`。
3. S2 批准 `backfill-config` / `migrate-config` / `confirm-fields` 决策。
4. S3 executor 写回 config（**非手改 JSON**）。
5. （可选）按上文「Legacy 报告手动迁移」搬迁旧报告文件。

**回归**：`cd framework/harness && npm test`（`config-field-merger` + `init-update-policy` 套件）。

**已纳入白名单（v2.x+，`tools.hylyre.*`）**：hmos-app device-testing 真机自动化配置。老实例缺
`tools` 段或缺任一子键时，`merge-framework-config.mjs --apply` 会按
`framework/harness/config.ts` 的 `DEFAULT_HYLYRE_TOOL_CONFIG` 补齐 7 个点分路径（与
`paths.state_file`、`toolchain.hvigor.*` 同级）。CREATE 模式还可由
`framework/profiles/hmos-app/config-defaults.json` 在 init 深度合并时带入整段 `tools.hylyre`。
已有 `hypium_page_name` 等定制值**不会被覆盖**。

**回归方法**：
- 单测：`cd framework/harness && npx ts-node tests/run-unit.ts`，包含
  `Suite [config-field-merger]` 10 用例 + `Suite [init-update-policy]` 的「inspect01 missing_keys」用例。
- 端到端：在缺字段的老工程上 `cd <repo-root> && node framework/harness/scripts/merge-framework-config.mjs --dry-run`
  查看缺失清单，再 `--apply` 验证写回内容（`git diff framework.config.json` 应仅新增白名单字段，
  不动 `architecture` / `project_name` 等敏感段）。

### adapter `update_policy` + `.framework-backup/`（实例侧 hooks/settings 等与 framework 对齐）

适用：已集成新的 Maison 发布件后，老实例的 Claude Code **`hooks`、`settings.json`、verifier 子 agent** 等仍停在旧版本，导致 `npm test`（hook 行为）或其它 harness 契约回归。

**行为摘要**：

- [adapter-schema.yaml](agents/adapter-schema.yaml) 各段可选 `update_policy`：`prompt_if_changed`（**缺省**）或 `auto_overwrite`。Claude adapter 已对 `hooks` / `settings_file` / `commands.subagents` 声明 **`auto_overwrite`**。
- [check-init.ts](harness/scripts/check-init.ts)：体检 **#3 逐文件展开**， stdout / `check-init.json` 中带 `update_policy` 列；`auto_overwrite` 且 POPULATED **不进入** S2 `init.task_decision`（由 S3 `sync-auto-overwrite:*` 自动对齐）。
- **编排化重构后**：机制对齐**不在** check-init PASS 时写盘；须在 S2 批准 S3 任务 `sync-auto-overwrite:*` / `materialize-adapter:<name>`，executor 备份至 `.framework-backup/<UTC>/` 后覆盖。
- `.framework-backup/` 是 init 的本地备份目录；宿主如需忽略它，自行在 `.gitignore` 登记（Maison 不代写）。

**实例 checklist**：

1. 更新 `framework/` 后在实例根重跑 **`/framework-init`** UPDATE（S1→S4），S1 只读产出最新体检表。
2. 若曾对机制文件做过**有意**本地补丁：S2 前阅 drift，或改用 patch 挂载到不会被覆盖的路径；对齐后从 `.framework-backup/<timestamp>/` 取回对比。

### v2.6：框架升级兼容协议（compat）+ context-exploration 回填

适用：framework 升级后为**既有 feature** 增加新的脚本 BLOCKER（典型：Context Exploration Gate）时，需要在**不修改**实例 `framework.config.json` / 不升全局 schema 的前提下完成过渡。

**核心原则**：

- **framework.config.json 不承载任何具体 feature 名或豁免状态**；不出现「compat 段」或 legacy feature 列表。
- **过程态落在 feature 目录**：`doc/features/<feature>/compat.yaml`（约定文件名）。删除/归档 feature 即删除 compat。
- **决策延后到撞墙**：仅当用户对某 `--feature <name> --phase <phase>` 跑 harness 失败时，报告与 suggestion 给出双路径：**回填脚本（推荐）** vs **compat 临时降级**。
- **framework-init**：零接触 compat（无 schema diff、无额外公告条目）。

**compat 行为概要**：

- harness 在写 `script-report.json` 前对 `CheckResult[]` 应用 `applyCompatDowngrade`；全局阶段（`init`/`catalog`/`glossary`/`docs`/`extensions`）与 `feature=_global` **短路**。
- 合法 compat 可将指定 `BLOCKER+FAIL` 降为 `MINOR+WARN`（并在报告增加 `compat_applied`）；`scheduled_backfill_by` 过期则注入 `compat_expired` BLOCKER。
- 字段 SSOT：`framework/specs/feature-compat.schema.yaml`；演进说明：`framework/docs/evolution/compat-protocol-v1.md`。

**回填脚本**：

```bash
cd framework/harness && npm run backfill:context -- --feature <name> --phases spec,plan,coding,review,ut [--dry-run] [--overwrite]
```

成功后若曾使用 compat，请手动删除对应 `compat.yaml`。退出码：`0` 成功，`2` 参数/门禁错误，`3` 存在已存在文件且未 `--overwrite` 的跳过项。

**回归**：`cd framework/harness && npm test`；`npx tsc --noEmit -p tsconfig.json`。

### v2.9：Karpathy 四原则全生命周期 + context-exploration schema 1.1.0

适用：framework 升级后引入 **Agent 行为规约**、Context Exploration **量化 BLOCKER**、verifier **行为审查维度**，以及 profile 级 `exploration-snippets` 宿主路径注入。

**核心变更**：

| 层级 | 资产 | 说明 |
|------|------|------|
| Layer 1 | `framework/skills/reference/agent-behavioral-principles.md` | Research First / Minimum Viable / Surgical / Verify — 各 Skill Research Sub-Phase 强制前读 |
| Layer 2 | `context-exploration.md` schema **1.1.0** | 新增 `source_code_paths` / `exploration_mode` / `decisions_unlocked` + 正文 **Code Facts** 必填段 |
| Layer 2 | `phase-rules/*.yaml` → `exploration_thresholds` | 各阶段差异化阈值（min_source_code_paths、min_code_facts、require_subagent_when_* 等） |
| Layer 2 | `context-exploration.ts` | schema 1.1.0 启用 BLOCKER 量化校验；1.0.0 仍走旧 frontmatter 关键词逻辑 |
| Layer 2 | `profiles/<profile>/harness/exploration-snippets.yaml` | 宿主必查路径 overlay（hmos-app：`.ets`、`module.json5`、`build-profile.json5` 等） |
| Layer 3 | `verify-*.md` | 新增 `behavior_research_grounded` / `behavior_minimum_viable` / `behavior_scope_surgical` / `behavior_verify_loop`；`context_exploration_sufficiency` 升为 BLOCKER |
| 流程 | spec–5 | Context Exploration Gate 升级为独立编号 **Research Sub-Phase** |
| 入口 | `AGENTS.md` / adapter rules | SSOT 表 + §3.7 Agent 行为规约 |

**向后兼容（迁移窗口）**：

- 既有 `context-exploration.md` 若 frontmatter 仍为 **`schema_version: "1.0.0"`**，harness 仅执行 v2.6 及以前的 frontmatter 关键词校验，**不强制**新字段。
- **新写入或主动升级**到 **`schema_version: "1.1.0"`** 的文件，须满足对应 phase 的 `exploration_thresholds`（yaml 未配置时 fallback 到脚本内宽松默认值）。
- 建议：新 feature 自 spec 起直接使用 1.1.0；既有 in-flight feature 可在下一 phase 升级，或继续 1.0.0 直至 feature 归档（不阻塞旧 harness PASS）。

**backfill 行为变更**：

```bash
cd framework/harness && npm run backfill:context -- --feature <name> --phases spec,plan,coding,review,ut [--dry-run] [--overwrite]
```

- 回填模板现为 **schema 1.1.0**，且 **`ready_to_produce: false`**（不再自动设 `true` 放行主产物）。
- 回填成功仅生成**待补全骨架**；须 agent 完成真实探索、填 Code Facts / source_code_paths 后手动设 `ready_to_produce: true`，再跑 harness。
- 脚本对骨架预期未过门禁时 **warn 而非 exit 2**（便于批量生成占位文件）；真正 BLOCKER 在用户/agent 跑 `--phase <phase> --feature <name>` 时触发。

**实例维护者动作**（集成新的 Maison 发布件后）：

1. 阅读 [agent-behavioral-principles.md](skills/reference/agent-behavioral-principles.md)（agent 会话级约束已写入 `AGENTS.md` §3.7）。
2. 可选：对 in-flight feature 的 `context-exploration.md` 升级到 1.1.0 并补全 Code Facts（或依赖 v2.6 compat 临时降级至过期日）。
3. hmos-app 实例：确认发布件包含 `framework/profiles/hmos-app/harness/exploration-snippets.yaml`；无需改 `framework.config.json`。
4. 重跑 `cd framework/harness && npm test`；对受影响 feature 重跑对应 `--phase` harness + verifier。

**零回归保证**：

- 未改 `framework.config.json` schema；compat 协议（v2.6）仍适用。
- verify 新增检查项不改变既有检查项语义；仅增加 fail 面。
- catalog-bootstrap / init 无额外步骤；render `/framework-init` UPDATE 可刷新 `AGENTS.md` / `.cursor/rules/framework.mdc` 中的 §3.7 引用。

**验证**：`cd framework/harness && npm test`；`npx tsc --noEmit -p tsconfig.json`。

### v2.10：exploration_strategy — default-on + 复合评分 + sequential 等价

适用：大型代码库（单模块 10 万+ LOC）下，原 `require_subagent_when_*` 单一计数阈值不足以触发深度探索。

**核心变更**：

| 机制 | 说明 |
|------|------|
| `exploration_strategy` | phase-rules 新段；与 `exploration_thresholds` 并存 |
| plan/coding **default-on** | 默认须 subagent；**L1 trivial**（rename/typo + loc<30 + 单层）可豁免 |
| spec/review/ut **scoring** | 复合评分（module_loc / scope / cross_layer / api_surface / fan_out），≥60 须 subagent |
| frontmatter 变更信号 | `change_intent` / `estimated_loc_delta` / `touches_layers` / `adds_new_exports` |
| sequential 等价 | 无 subagent 时用 `sequential`，量化阈值 × `sequential_multiplier`（默认 2.0） |
| `fan-out-scanner.ts` | 静态估算 in-scope 模块 import fan-out |

**向后兼容**：

- 无 `exploration_strategy` 段 → 回落 v2.9 `require_subagent_when_*` legacy 逻辑
- schema 1.1.0 不变；新 frontmatter 字段 optional（缺失时按非 trivial 处理）

**实例维护者**：

1. 集成发布件后确认 5 个 `phase-rules/*.yaml` 含 `exploration_strategy`
2. 新 feature 的 `context-exploration.md` 填写变更信号 frontmatter
3. plan/coding 默认 `exploration_mode: subagent`；Chrys/generic 用 sequential + 更高量化阈值

**验证**：`cd framework/harness && npm test`

### v3.2：用户确认 UX SSOT + 静态 lint

新增 [framework/skills/reference/user-confirmation-ux.md](skills/reference/user-confirmation-ux.md) 与 [confirmation-registry.yaml](skills/reference/confirmation-registry.yaml)。

**维护者约定**：新增或修改 Skill 中的用户确认步骤时：

1. 先在 `confirmation-registry.yaml` 登记 `id` / `interaction_class`；
2. Skill 正文只链 SSOT（≤10 行），使用 gate/enum/portable 编号；
3. 跑 `cd framework/harness && npm test` —— `check-docs` 阶段会执行 `check-skills-confirmation-ux` BLOCKER。

adapter 可选字段 `user_confirmation`（见 [agents/adapter-schema.yaml](agents/adapter-schema.yaml)）声明 widget 能力；chrys/codemate 等内部 agent 使用 `generic` + `structured_widget: unsupported`。

### v3.3：Claude Code AskUserQuestion（Track B+ · agents 为主）

**动机**：v3.2 在 skills 层写 portable 编号，但 Claude adapter 仅声明模糊的 `native_options`，运行时 agent 常只画 Markdown 表而不调 widget。

**framework 侧变更**（约 7～8 源文件）：

1. [agents/claude/adapter.yaml](agents/claude/adapter.yaml)：`widget_tool_hint: AskUserQuestion`；启用 `rules` → `.claude/rules/`。
2. 新建 [agents/claude/templates/rules/confirmation-ux.md](agents/claude/templates/rules/confirmation-ux.md)（SHOULD 级会话规则）。
3. [agents/claude/templates/commands/framework-init.md](agents/claude/templates/commands/framework-init.md)：`prompts` choice 前置 adapter；正文跳过 Step 0.2.5.1 表格。
4. framework-init **编排化后**：S2 用 registry `init.task_plan` / `init.materialized_adapters` / `init.task_decision`；personal setup 用 **`check-personal-setup --json --ensure（阶段前置门控）`** + `setup.*`（**已取代** legacy Step 0.3.4 / Q1=y）。

**实例维护者**（真实工程移植后）：

```text
/framework-init   # UPDATE；S1 只读体检 → S2 批准 → S3 物化/对齐 adapter 产物
check-personal-setup --json --ensure（阶段前置门控）  # 每位开发者一次；写入 framework.local.json
```

**版本依赖**：slash `prompts` frontmatter 需较新 Claude Code CLI（约 2026-02+）；旧 CLI 忽略 frontmatter 时仍靠 `.claude/rules` + framework-init BLOCKER + portable 编号。

**明确未改**：feature 六阶段 skill 正文、confirmation-registry、user-confirmation-ux 扩写、AGENTS 模板、confirmation lint。

### v3.3.1：init.adapter Widget 固定文案

**动机**：Claude Code 调 `AskUserQuestion` 时 agent 自造 option description，曾出现 `.claude/commands/skills/`（不存在）与 `(Recommended)` 标签；slash 实例未同步时同样走 agent 自由扩写路径。

**framework 侧变更**（约 8 源文件）：

1. 新建 [skills/project/framework-init/templates/adapter-widget-options.md](skills/project/framework-init/templates/adapter-widget-options.md) — 4 条固定 label + UPDATE 1/4 等价脚注 + 反模式。
2. [skills/project/framework-init/SKILL.md](skills/project/framework-init/SKILL.md) §0.2.5.1 **BLOCKER** 逐字引用 SSOT，禁止自造路径。
3. [agents/claude/templates/commands/framework-init.md](agents/claude/templates/commands/framework-init.md) frontmatter label 与 SSOT 对齐。
4. [confirmation-registry.yaml](skills/reference/confirmation-registry.yaml) `init.adapter` 增 `widget_options_ref`；`widget_hint` 改为 `AskUserQuestion | AskQuestion`。
5. [user-confirmation-ux.md](skills/reference/user-confirmation-ux.md)、[agents/README.md](agents/README.md) 反模式 / 误写警示。

**实例维护者验收**（UPDATE init，Q3 覆盖后第二轮 `/framework-init`）：

1. `.claude/commands/framework-init.md` — slash label 与 SSOT 一致，无 `.claude/commands/skills/`。
2. `.claude/rules/confirmation-ux.md` — Track B+ 规则已下发。
3. 若走 agent `AskUserQuestion`：选项 1 含 `.claude/commands`，无 `(Recommended)`；菜单下方可见 1/4 等价脚注。

**验证**：`cd framework/harness && npm test`；`npx ts-node harness-runner.ts --phase docs`。

### v3.4：Claude AskUserQuestion 全覆盖（Track B+ · feature Skills · agents-only）

**动机**：v3.3 仅 init 有 widget BLOCKER；spec / plan / coding / code-review / business-ut / device-testing 的 20 个 registry 确认点仍只有 portable 文本菜单，Claude Code 下 agent 常跳过 `AskUserQuestion`。

**framework 侧变更**（仅 `framework/agents/claude/templates/` + harness lint + 文档；**不改** `framework/skills/**`、**不改**实例 `.claude/**`）：

1. [agents/claude/templates/rules/confirmation-ux.md](agents/claude/templates/rules/confirmation-ux.md) — SHOULD → **BLOCKER**；registry 20 点索引；SSOT 链接按部署后 `.claude/rules/` 路径（`../../framework/skills/...`）。
2. 新建 [agents/claude/templates/rules/widget-options/](agents/claude/templates/rules/widget-options/)（index + skill0–6 共 8 文件）— AskUserQuestion label SSOT。
3. 8 个 Skill slash（`spec` … `glossary-bootstrap`）注入 Widget BLOCKER 段；**不改** `framework-init.md`。
4. [harness/scripts/check-skills-confirmation-ux.ts](harness/scripts/check-skills-confirmation-ux.ts) — 增量 lint Claude templates。

**实例维护者**（集成新发布件后 **自行** UPDATE init；agent 不代写 `.claude/`）：

```text
/framework-init   # UPDATE；S2 init.task_decision 覆盖 rules/commands 漂移项 → S3 物化
```

预期下发：`.claude/rules/confirmation-ux.md`、`.claude/rules/widget-options/*.md`、8 个 skill slash。

验收：confirmation-ux 含 BLOCKER；spec Step 1.5 出现 AskUserQuestion + portable 脚注；init slash 行为不变。

**验证**：`cd framework/harness && npm test`。

### v2.3：`prd`→`spec` / `design`→`plan` 阶段重定位（可选自动迁移）

**语义**：`spec` = 长期需求规格快照；`plan` = 短中生命周期实现计划（`plan.md` 为契约草案，`contracts.yaml` 为机器真源）。

**默认行为变更**（新 feature）：

| 旧 | 新 |
|----|-----|
| `doc/features/<f>/prd/PRD.md` | `doc/features/<f>/spec/spec.md` |
| `doc/features/<f>/design/design.md` | `doc/features/<f>/plan/plan.md` |
| phase id `prd` / `design` | `spec` / `plan` |
| `framework.config.json` 顶层 `"prd": { visual_handoff_* }` | `"spec": { ... }`（同字段名） |
| profile / extension capability `prd.visual_handoff` | `spec.visual_handoff` |

**`framework.config.json` `prd`→`spec` 段**：loader 短期仍读 legacy `prd` 并 WARN；**framework-init UPDATE**（merge 或 overwrite）经 `MIGRATION_RULES` 自动迁键。详见 [`docs/visual-handoff-config-migration.md`](docs/visual-handoff-config-migration.md)。

**只读 alias（≥2 minor 窗口，WARN）**：harness/goal-runner 仍接受 `--phase prd`/`design`、旧路径、旧 check id（`prd_p0_coverage` 等）、extension manifest 旧 phase key；profile/extension 中 legacy capability `prd.visual_handoff` 仍可读（规范化为 `spec.visual_handoff`）。

**`profile-skill-asset:` 旧引用**（`harness/scripts/utils/profile-skill-assets.ts` 自动规范化，无需手改 SKILL 正文）：

| 旧 skill-id | 新 canonical |
|-------------|--------------|
| `prd-design` / `1-prd-design` / `1-spec` | `spec` |
| `requirement-design` / `2-requirement-design` / `2-plan` | `plan` |

**实例根 adapter 跳板（物化目录/文件）**：UPDATE `framework-init` 的 `cleanup-deprecated` 会按 `materialized_adapters` 自动 `backup_delete` 上表所列旧 skill-id 在实例根的遗留跳板（cursor：`.cursor/skills/<id>/`；claude：`.claude/commands/<id>.md`；generic：`<agent_bundle_root>/skills/<id>/`），与编号形态旧跳板一并清理；现行扁平跳板（`spec`、`plan`、`coding` 等）不受影响。备份目录：`.framework-backup/<timestamp>/`。**勿跳过** `cleanup-deprecated`，否则 `prd-design` / `requirement-design` 等会与新版 `spec` / `plan` 并存、易误导。

| 旧 asset_key | 新 canonical |
|--------------|--------------|
| `prd_template` / `example_prd` | `spec_template` / `example_spec` |
| `design_template` / `example_design` | `plan_template` / `example_plan` |
| `examples_prd_mapping` | `examples_spec_mapping` |

**Extension `provides.skill_assets`**（`doc/extensions/manifest.yaml`，与 profile `skill-assets.yaml` 合并）：

- **结构**：`provides.skill_assets.<skill-id>.<asset_key>` → 相对 `doc/extensions/` 的文件路径（与 profile 清单字段语义一致）。
- **优先级**：extension 条目**覆盖** profile 同 `skill-id` + `asset_key`；extension **独有** key 可增补 profile 未声明的资产。
- **引用方式**：SKILL / prompt 仍写 `` `profile-skill-asset:<skill>/<key>` ``；`harness/scripts/utils/profile-skill-assets.ts` 先读 extension 绝对路径，再回退 profile 清单。`check-docs` 的 `profile_skill_assets_resolvable` 校验合并后的解析结果。
- **Schema / 实现**：[`specs/instance-extension-manifest.schema.yaml`](specs/instance-extension-manifest.schema.yaml)、[`harness/extension-loader.ts`](harness/extension-loader.ts)。

```yaml
# doc/extensions/manifest.yaml（片段）
provides:
  skill_assets:
    spec:
      spec_template: assets/host-spec-template.md
      example_spec: assets/example-spec.md
    plan:
      plan_template: assets/host-plan-template.md
```

**推荐迁移**（实例维护者，非强制）：

```bash
# 仓根（dev 工具，不进发布 zip）
node scripts/migrate-feature-phase-paths.mjs --project-root <repo> --dry-run
node scripts/migrate-feature-phase-paths.mjs --project-root <repo>
```

迁移后重跑 `framework-init` UPDATE 刷新 adapter 跳板（`.cursor/skills`、`.claude/commands` 指向 `skills/feature/spec` / `plan`）。

**已知限制（半迁 / 修订旧 feature）**：`context-exploration.md`、`trace.json`、harness `reports/` **不做** legacy `prd/`、`design/` 目录回退（与回执 `phase-completion-receipt.md` 的 `resolveReceiptFilePath` 策略不同，属刻意收窄）。典型触发：framework 升级后仍在旧目录续跑 spec/plan 并重跑 harness → BLOCKER `context_exploration_present`。处理：按报错 suggestion 执行

```bash
cd framework/harness && npm run backfill:context -- --feature <name> --phases spec,plan [--dry-run]
```

或在 canonical 目录（`doc/features/<f>/spec/`、`plan/`）手写/迁移 `context-exploration.md`。全量目录搬迁见上方 `migrate-feature-phase-paths.mjs`；半迁伴生文件需手迁或删 feature 重跑。

术语表：[`docs/concepts/phase-terminology.md`](docs/concepts/phase-terminology.md)。

### v2.2：tsc 静态扫描 + 改源码门禁 + named_handler 放宽（历史）

未在本文记录细节，可在 git log 里搜 `feat(harness): v2.2`。

### 3.1.0 可选组件资产

未生成 component-index 的 Feature 无需补合同；显式生成索引即启用，进行中的页面/UI Feature 须回 plan 补 components.asset_selection。蓝图须补 optional component-assets Seam Card，诚实记录可用性，选型经既有 CU decision refs 投影。配置路径、字段和刷新命令见 [组件资产](docs/concepts/component-assets.md)。

### 3.0.x：report-only 允许同包重装后的已验证执行复用

报告整理不再把“最新装机晚于被复用 run”直接判为时间链断裂。仅当最新执行键记录仍可复用、trace 路径和摘要及完整 HAP 摘要一致时，允许使用早于本次装机的真实执行；build/install 顺序和 run 内部起止顺序仍校验。无需修改宿主时间戳或重跑 UI 用例。

### 3.0.x：bc-openCard 发布回归样本改为已确认三屏

2026-09-09 用户确认以 bc-openCard-1 原始需求为准。随包 bc-opencard.golden-contract.json 固定为添加银行卡收起态、展开态、全部银行页；短信、完成页、卡详情等旧十屏内容及 HomeTab 专项负向采集不再要求。evaluator 检查项 ten_fixed_screens_exact_set 更名为 fixed_screens_exact_set；精确集合、截图/构建/run 绑定、崩溃、素材与未修复缺陷检查继续生效。CLI 的 --feature 参数及其历史默认值不变，当前宿主应显式传 --feature bc-openCard-1。这只调整随包回归样本，不限制其他宿主的页面数量。

## v3.1.0 — e9d49418 交付收口补修

P0 设备义务按 `priority=P0` 与 `ut_layer=device/both` 识别，不再依赖 `linked_flow`。有效 UI 义务需要真实 checkpoint；缺定义回原 spec/设计责任方。`linked_flow` 保持业务用例引用，`acceptance.flows` 可选，声明时按 checkpoint 屏关系核验；不要把缺 UI 定义改成 unsupported_gap，或改写业务用例名迁就屏链。

视觉评审复用已采信观察，由当前严格度重新裁决。新 critic-receipt 在原产物中携带实质提示/构建/导航复用摘要及原输出路径；旧回执缺摘要时正常重评，不回填旧身份或摘要。跨 attempt 的复用如实 unverified，不新增完成阻断。review 首评默认最多600秒、一次不带图的格式纠错最多300秒，仍受原 gate/run 硬预算及有效更小上限约束。单次超时进入既有证据失败重试/熔断，不单凭超时标能力缺失。

spec 规则与 verifier 模板有变化，旧 gate/template 指纹可能失效。沿本文件既有 c6a3d918 正式重验/后继流程，从实际失效的责任阶段开始；本批新增 spec 定义检查时不能固定只从 review 重验。旧快照、完成原件及签名保留，不修改指纹、不登记白名单。干净宿主验收与 c6 t9 共用一次运行，开发回归不代表宿主交付已完成。

P0 device/both 的旧 spec 若未声明 ui_change，须由 spec 责任阶段补足（真实非 UI 写 none，已有界面复用写 reuse_only）；已有 checkpoint 的约束继续核验，不因 UI 未改而丢弃。蓝图投影只核已声明的 checkpoint/屏链，不要求它提前写完 spec 补充内容。快照迁移替身在正式 spec 回调内补材料与当前 facts，再由真实 harness/verifier/closure 重验；原 project 快照不改。

原任务 Git 基线仍可达时应保留，不能把包含本任务全部 UT 的完成后 HEAD 当作“动手前”基线来重验；那会把本任务用例归为存量。host-snapshot 的临时 Git 仅按已知 fixture 作者历史重建 UT 归属，具体边界见其 README，不代表任意丢失 Git 历史的宿主都可自动重建。

## 3.1.0：交付恢复补修（4f8c2a71）

UT 的 L3 审计通过现有候选链交回 coding 或 spec；option_a 仅提请定义裁定，不批准 device-only，也不豁免仍有效的 unit 义务。HAP 的 ohosTest 使用 assembleHap，HAR/HSP 使用 genOnDeviceTestHap；独立 UT request 与正式 UT 共用任务选择，工程级 compile 行为不变。模块实际类型与正式 contracts.format 不一致时按配置缺口处理。

successor 保留暂被上游缺口挡住的必需阶段；定义 owner 可补齐 unknown，代码输入的源/测试分组及有来源调研增补按投影对齐。真实输入漂移仍走原责任恢复，旧 scope/完成凭证不改写。规则或 verifier 模板变化导致旧证据失效时沿现有重验/后继路径处理，不重建旧证据假通过。

缺核验/回执的 closure-only attempt 使用窄提示，受管阶段负责 verifier 与报告，外层不重复派审。明确无人值守完整交付请求采用既有有界监控；未有合法机器恢复路由时准确停放，repair-notes 不承担改道。刷新消费者生成的入口后再检验该指引生效；开发回归、HAP 真机专项与完整宿主交付分别记录，不互相替代。

默认额度变更仍须原请求/单次明确授权及既有 --override-manifest，累计与用户硬上限不变。
