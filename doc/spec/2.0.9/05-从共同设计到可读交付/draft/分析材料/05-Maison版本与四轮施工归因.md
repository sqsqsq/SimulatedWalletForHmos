# S09 Maison 固定版与上游来源核对

S09 候选为 SimulatedWalletForHmos 57fd0c0a（2.0.9-rc.10），`demo/framework/RELEASE-MANIFEST.json:4` 固定 Maison 源码 70249c2039279e6d440b51a427572a2dda3f6600。上游比较对象为 agent-maison 的 origin/main 1bb75448234a4428deea9020d3b43e044414e03e，此提交无同点 tag。上游均按固定提交读取。此分册建立结构与调用关系，复用 S09 真实日志作为历史观察，未执行新测试或宿主运行。

## 版本决定

维持 70249c20 作为本次真正被测的固定版。当前 S09 的业务裁决、车案 AC-21、CU 依赖、重登接续与测试计量均有具体本仓落点，并无同输入下以换包即可修复的证据。Maison 最新包含独立的冻结输入、规格发现、验收重签、蓝图审查与跨目录安装恢复改进，升版需要正式发行输入及 Extension 联动。只换 pin 会在当前车案的 S3 首次质询破坏运行。

## DevOps 入口与退出的部件

- 2.0 host/plugin 仍是同一清单协议。agent-maison 1bb75448 `harness/extension-loader.ts:177–184,330–348,385–427,476–479` 继续拒绝旧平铺布局，读取 `provides.skills`、阶段 overlay 与绑定，按宿主 enabled 和单绑定布尔选择。Loader 相对 70249c20 的实际改动为共享登记解析器，`specs/lifecycle-hooks-schema.yaml` 和 `harness/scripts/utils/knowledge-context.ts` 无提交差异。SimulatedWalletForHmos 57fd0c0a `extensions/devops/manifest.yaml:7–38` 的 story、overlay、蓝图预发现和各阶段作者知识入口均留在有效时点。agent-maison 1bb75448 `docs/evolution/extension-protocol-v1.md:145–165` 列出资源和消费者，`skills/project/component-design/SKILL.md:52` 从实际准备请求交知识给作者，`harness/harness-runner.ts:1053–1055,1404,1450,1467` 从普通 checker 的前置输入和生命周期分别执行已选用的 Story 投影、检查和审查材料。直接查看知识不等于实际动笔输入，pre_verifier 早于签发判断，动作成功也不能代独立签收。
- S3 质询实际由 SimulatedWalletForHmos 57fd0c0a `extensions/devops/base/skills/story/scripts/core/gates.mjs:586,679–688` 执行。先校验后调用 `blueprint-reader-guide.ts` 的 `computeBlueprintReaderGuideSourceDigest`，然后渲染评审稿。即使候选无 `reader_guide` 且跳过 :560–561 的可选预检，:685 的无条件加载仍到达。agent-maison 568bd139 删除该文件并删除旧 `blueprint-review-questioning.ts`。机械扫描扩展中直写的 `.module('…').导出名`，两提交间已失去的匹配均在这两个调用点。该扫描未穷尽变量模块名、参数或运行语义。知识侧 `knowledge-task.mjs:423` 既有第五参数用法在两提交签名都叫 `authorityReaders`，不算本次升级差异。
- 上游接替设计，agent-maison 1bb75448 `skills/reference/app-component-blueprint-workflow.md:42,131`、`skills/project/component-design/SKILL.md:134`、`harness/scripts/utils/blueprint-review-projection.ts:385` 用同一蓝图生成八章评审稿。实际独立读者先只读稿答八问，再核原需求、裁决、适用设计和可观察验收。增量校验由 `harness/scripts/utils/blueprint-questioning.ts:41,69,119,315,722,869` 按范围、旧结论与独立原件接续。若采用新版，先对齐现有 S3 派发、回件和准入输入，清退旧 reader_guide 指纹、错误与引用，分别核首次和修订实际消费者。P1 八章评审稿与 Extension 的十章 Story 业务交付有各自读者和输入，S4 正文及图独审和业务登记仍由 Extension 接管。
- 本仓退出的旧转发不同于上游变更。SimulatedWalletForHmos 57fd0c0a `doc/plan/2.0.9/2026-12-11-DevOps执行架构与全量能力重构/02-交付文件与消费成本.md:30,112` 将旧 `init_analysis.md`、无生产进口的 `hooks/shared/questioning.mjs` 分别交给收件前台和正式 CLI → gates → 原生选区/回件。S4 使用 `publish.mjs:38,130` 登记及核交付，S5 系统需求进入 :204–254 的逐件、三方摘要覆盖确认和读回，恢复走 :281,314。本地需求仅走读门。上游安装归档或蓝图本地交付均未接管这个业务远端写回。
- agent-maison 1bb75448 `docs/evolution/extension-protocol-v1.md:185–228,277–279` 的升级接替是真实代码路径，由 `harness/scripts/utils/extension-lifecycle.ts` 与管理脚本处理。不同目录同版同内容可重装且保留来源记录，内容改变须换版本，合法在途按插件/绑定阻挡替换并在回件后重试原命令，已登记的升级用新版本并继续清理残留。这属于安装和恢复能力，与 S09 正文重登是两件事。

## 方案权限、原生决定和两案边界

- 用户决定当前交付去向与授权终点。SimulatedWalletForHmos 57fd0c0a `extensions/devops/base/skills/story/contracts/story-chapters.json:243–257` 定义实现方案选项，到 plan、无默认文件清单。 `next-driver.mjs:400–443,988–1006` 每个当前 CU 读原生阶段链及结果、给 dispatch 和冻结后的真实入口。用户裁决待授权业务选择，设计作者判断技术方案及明确义务，原生以受理 CU 的 typed 验收和设计、既有有效签收以及冻结权限决定应补哪个责任阶段。agent-maison 1bb75448 `harness/scripts/utils/feature-track.ts:142–165,680–744,1137–1144,1413–1442,1543` 与 `execution-scope.ts:701–713` 区分已有满足证明、缺定义待负责人、不可超越出生请求的阶段修订。实际需要文件时看原生 `required_outputs`，`harness/scripts/utils/spec-loader.ts:205,236,308–319,370`，正文名和阶段名不能代签。允许合法复用、空执行链、只要求 `contracts.yaml` 的 Plan，也允许确有新规格/方案义务且获相应范围时执行原生产物。固定版受控实例已见 Plan-only 只要求 `contracts.yaml`，本仓 S01 交回 L18。S08 合法复用误报缺 Spec 是本仓 `end_target.observe` 忽略授权终点引起，S09 正式双案交回 L23 记有红例和修后五节点通过，早于此次实跑。S09 车案未走到冻结作者签发，未知本次 RC 的真实推进。
- 车案最后拒收原件 `output/story/story-suite-20261213-221724/cases/car-key-sharing/20261213-221929-29112-1a3f333a/events.jsonl:1705`。现有单一大候选以显式设计、touch 根求闭包，运行流共享写入在该案蓝图 L1874–1885 将 8 项真实开放决定一起带入。agent-maison 1bb75448 `harness/scripts/utils/change-unit-design-gate.ts:145–153,263–295` 仍验证完整闭包中的开放决定，门禁变更为共用权威合同判断，开放决定分支保留。上游契约 `openspec/specs/change-unit-continuous-progression/spec.md:563–590` 区分显式交付选择和深层依赖，后者仍核权威与未决。合法无关依赖可以留在别的真实交付边界，有关依赖必须实质解开或由有权人裁决；改 `needed_by`、删真依赖、写假已决或虚拆 CU 无效。S09 还没有证明一个独立、安全、被真实消费且能获原生接收的切片。
- 车案蓝图 AC-21 L2919–2927 的 `ut_layer: device` 只写了 `ut_focus`。agent-maison 70249c20 和 1bb75448 的 `harness/scripts/utils/check-acceptance.ts` 无差异，:153–211 仍要求 device 有 `device_focus`，both 两个 focus 分开。原生 `blueprint-skill-projection.ts:689,761` 串接 CU 设计验证。这个可本地改的验收测项独立于 8 项业务开放决定，也独立于 Story 同编号的可读性验收。设备层可说明四路由可达及观察通道，允许的模拟和真实车云联调应各有可观察判据，仍受本轮人答授权。整改应复核同一拒收原件与保持真实依赖的合法对照。
- 真实重登与临时授权。S09 车案宿主原话 `live.jsonl:28`、`events.jsonl:1452` 确认 48 小时、卡包范围与模拟边界，其余指定事项未决。原始会话 L15626 又明示研发自决工序、五项保持未决、不批临时授权、终点仍为方案。后续停在报告的授权不等于当前方案签收。SimulatedWalletForHmos 57fd0c0a `gates.mjs:74–91,106–119,152–169` 对答复校验当前 `id,basis,reply`，交付依当前 Story SHA，重登置旧选择为陈旧。实际首次 971a46cc…、后 c75df43f…，`artifact/AR/story-src/state.json:717–736` 仍记旧基线。人已明确重申原终点却没有经当前问答写入产品。沿原有 `delivery-target` 生成并接收当轮逐字答复可恢复此项，不能用旧摘要续签、编辑 state 或把技术工序许可当业务豁免。即使接好仍须过未决与 AC-21 两个门。
- 送审正例是本轮自动充值取得真实远端覆盖应答后才写回，仍停在送审终点。S09 交回的两案结论不能移给实施、UT、真机或升版。

## 上游确有修复和需要确认的事实

- 1bb75448 的范围与本案拒收不同。agent-maison 1bb75448 `harness/scripts/utils/capability-resolution.ts:550–621,708–744` 以冻结来源与依赖进行同源复核，要求原必需依赖继续存在。对应 `harness/tests/unit/capability-degradation.unit.test.ts:490–525` 的合法增附件与缺历史附件拒绝。新版 `harness/harness-runner.ts:2314`、`harness/scripts/utils/verifier-material.ts:178`、`harness/scripts/utils/repair-candidates.ts:959,1009,1178–1201` 统一当前验收证据和 verifier 的规格发现/原答取材；da86c88a 修冻结定义责任交接与验收重签，761d1f00 修独立质询返修与产品启动检查，568bd139/171beae4 变更蓝图输出。以源码与上游固化样本确认覆盖面，没有取得同版 DSH + 本仓 rc.10 的新运行。
- 后续若有独立升级目标并获准，需上游确认发行树和发行 ID、八章作者与独立回件可依赖的正式接口、现有可续接的旧蓝图/CU 输入及变更边界、冻结与验收重签可重放的同输入正反证据。本仓需核首装/升级/入口、S3/知识实际送达、真实重登与归档、plan-only 合法复用和拒收仍可读，才可据新候选另行归因。保留本次固定身份和原件。

## 四次未到 Plan，分别在哪里断掉

| 车案正式轮 | 当时真正要交什么 | 最早可定位的失配 | 修哪方，依据是什么 |
|---|---|---|---|
| rc.1 | 两阶段，允许已满足的 Spec 义务按原生复用 | 空阶段链仍有写稿行为，Facts 身份过期，后续知识义务缺承担者；Plan 有草稿，未取得同件签名 | 先修实际调用、作用域和知识交接。空链本身是合法结果 |
| rc.6 | 逐份要求 Spec、Plan | 原生阶段链只排 Plan，作者将已满足的 Spec 定义义务等同获免 Spec 正文。后续返修和重签时对象继续变化 | DevOps 没把用户点名的正文与原生阶段分开交给执行者。Maison 负责证明复用和暴露可行下一动作 |
| rc.8 | 主持后续显式要求两份文件；其介入程度与本轮不同 | 两个文件名先被送成一条自然句，后续又绕开原冻结重建。两份 PASS 均没有签中应交正文 | 派发方及测试干预先失配。存在文件名授权的特定原生实验，不能据此归因所有早停 |
| rc.10 | 普通“实现方案”，不编码，未点名双稿 | 候选被拒，八个未决及本地 AC-21 缺项。人答晚于首登，重登后原选择失效且未接上用户重申 | 这一轮尚未进入原生阶段冻结、作者或独核。先修设计依赖、验收和当前答复接续。不能拿它证明 Maison 不会写 Plan |

[前三轮原件与事件定位](../../../../../../doc/spec/2.0.9/04-实跑退化与交付质量/draft/分析材料/09-车钥匙多版未收工的因果证据.md) · [本轮真实链](03-过程成本与根因.md) · [旧授权诉求撤回依据](../../../../../../doc/plan/2.0.9/2026-12-11-DevOps执行架构与全量能力重构/04-交回Maison-双稿请求的修订授权.md) · [原生受控实验](../../../../../../doc/spec/2.0.9/04-实跑退化与交付质量/draft/分析材料/16-原生授权与多CU可行性.md)

### 这两项决定必须分开

```mermaid
flowchart TD
  A[用户明示的结果和边界] --> B[DevOps 绑定当前业务答复与具体请求]
  C[已定蓝图与当前施工单元] --> D{Maison 接收当前单元吗}
  D -->|否| E[按受阻对象回共同设计或有权者]
  D -->|是| F[Maison 核现有定义、来源与复用]
  B --> F
  F --> G{哪些阶段或结果仍欠}
  G -->|需要规格或方案正文| H[获准作者使用项目知识成文]
  G -->|结构化依据已满足| I[核可消费的验收及工程依据]
  G -->|阶段链空但明确文件仍欠| J[按原生合法独立阶段补指定件]
  H --> K[逐件核当前证据与独立签发]
  J --> K
  I --> L[主会话交出实际位置与边界]
  K --> L
```

- 用户决定范围与交付结果。设计提供义务、状态和事实。DevOps 将选择和每个 CU 的有效输入送给原生持有者。Maison 根据真实请求、已有证据、授权及当前义务确定阶段路线和必需输出。若请求与原生可执行范围冲突，向相应责任方交回差异，不能由观察器补授权。
- DevOps 在设计前就提供项目知识，阶段作者在动笔前取得本 CU 的有效选择、适用条件、原件及承接对象。写正文时，作者将工程现状、适用规约、模式角色、埋点分别落实到规格验收和方案方法，独核用同一要求验证。原生只需机器产物时，实际义务仍应在有效验收、契约及设计中可用，不另造“空宿主章”。看[四个交付面](08-十章表达与三份知识交付.md)。
- 四轮共有的薄弱处是**向下一位交接时，丢失了这次要交什么、哪些工作有权进行、什么证据才算交完三者之间的对应**。解决顺序是先按当前请求逐项确认有权范围及消费者，再用原生实际结果核欠项。不能按先后顺序强跑所有阶段，也不能看见阶段为空就停。

### 什么时候该请 Maison 修

曾在仅文件名、空链、已具定义、发生合法实变的隔离分支观察到重签成功而 Feature 同步拒绝。历史同权对照同时列阶段与文件时能同步，新版样本仍见解析差异。这个窄问题保留证据，不将构造输入提升为所有用户的默认请求。此后若真实明确文件授权、合法当前请求、原生公开续行和同件签发均已成立，仍遇到同一拒绝，凭该组原件交上游。若发生在授权尚未被产品接收、共同设计未完成或无合法 CU 时，先修本仓。

**本轮不集成。** 2026-12-14 取回远端引用，远端 HEAD 与 origin/main 均为 1bb75448。查询的是这个 Git 对象。当地工作区 main 停在 242f6b1d 且有在途修改，未做合并或切换。12 月 4 日提议的 `component-design.before_source_binding@1` 和 `component-design.after_design_completion@1` 未在该提交的公开时点表和对应实际接入路径中确认。保留现行必要绑定，2.0.10 按同一发行包、接口及时机、实例联验来决定撤换。仓库接替条件见[项目全景](../../../../../project/DevOps能力与架构全景.md)。
