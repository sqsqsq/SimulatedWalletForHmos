# Maison 共建方案：谁做什么、东西怎么流转、怎么发版

2026-12-01 的共建分工接替 [07](07-Maison内外网共建协作方案.md)。2026-12-23 按[外网版本线](../../../spec/版本规划.md#版本线与配套)校正取件分支及 3.0 发行边界。§1、§13.3 保留原核验时点。文中 1.x、2.x 为既有内网版本线设计，不能据此推定已建仓、已发布或已有 3.0 内网分支。

## 1. 一页总览

**目标**：鸿蒙、Web、Android 的业务团队在内网用上验证过的同一套 Maison。Framework、Extensions、各平台独立演进，每个组合都有人负责验证和发布，稳定版与新特性版可以同时维护。

发布负责人在内网发布仓集成源码并构建完整发行包，在代表业务工程安装候选、验证首装与升级。业务维护者收到的是这套已验证的组合。

```mermaid
flowchart LR
    subgraph 外网
        FW["Maison 源码仓（盛强）<br/>3.0.x ／ 3.1.0"]
        EXT["Extensions 仓（王义康）<br/>story-1.0 ／ story-2.0"]
    end
    subgraph 内网
        DIST["发布仓 maison-distribution<br/>1.x ／ 2.x<br/>聚合源码、验证、打包"]
        WEB["Web 仓（高云云）"]
        AND["Android 仓（钟玉生）"]
        ADP["对接层仓（待定）"]
        TEST["内网代表业务工程<br/>安装候选并验证"]
        BIZ["使用方业务工程"]
    end
    FW -- Framework 源码快照 --> DIST
    EXT -- Extensions 源码快照 --> DIST
    DIST -- 本线 Framework 包 --> WEB
    DIST -- 本线 Framework 包 --> AND
    WEB -- Profile tag --> DIST
    AND -- Profile tag --> DIST
    ADP -- 对接层 tag --> DIST
    DIST -- 候选包 --> TEST
    TEST -- 测试结果 --> DIST
    DIST -- 已验证发行包 --> BIZ
    BIZ -. 问题由人转述 .-> FW
```

图示为内网四仓 1.x、2.x 共建设计。每轮由一位发布负责人跟进 §7 的四步。

1. 从固定 Maison 源码提交构建 Framework，给平台作者提供基线包，在代表工程跑平台基准。
2. 导入本线 Extensions 源码，在代表工程核配套关系。1.x 走既有安装与适配流程，2.x 导入 DevOps 提供方清单和 `base/`，沿用已选内网对接层。
3. 收 Web、Android Profile 和内网对接层的 tag，按各自目录归属合入源码。
4. 从同一发布提交打完整候选包。各维护者在代表工程验证同一候选，发布负责人收齐结果后发版。

发布仓日常做源码合入与构建；`/extension install` 在代表工程和实际业务工程中运行。版本号约束发生在发行件进入已安装的业务工程时，见 §6。

| 状态（截至 2026-12-01） | 已知事实与适用范围 |
|---|---|
| 已核源码和外网实装 | 2026-12-01 核验时 Maison main 与外网 demo 内 Framework `3.1.0` 的源提交均为 `70249c20`。2026-12-01 的 RC2 装配快照 `1c1b8047` 使用 DevOps 源 `6701be84`，116 份受管文件与源码相符，13 份业务知识保留。现行候选与正式 CLI 状态见[版本规划](../../../spec/版本规划.md)。 |
| 内网待验 | 四仓、两条线和完整包是共建设计。内网实际建仓、打包环境、真实对接层及业务工程首装／升级，须由本轮负责人现场验证。 |
| 平台支持 | 该固定 Maison 提交提供 generic、hmos-app；Web、Android 的 Profile 接入和真实代表工程结果仍待确认，具体支持范围按发行说明。 |

## 2. 人和责任

| 角色 | 人 | 负责 |
|---|---|---|
| Framework 维护者 | 盛强 | 提供所选 Maison 源码提交和升级说明，处理各平台提出的公共能力诉求 |
| Extensions 维护者 | 王义康 | 提供本线扩展源码提交及配套的 Framework 基线。对应分支见 §4 |
| Web 维护者 | 高云云 | `maison-web` 两条线的开发、测试、打 tag；参与全功能测试中 Web 部分 |
| Android 维护者 | 钟玉生 | `maison-android`，职责同上 |
| 对接层维护者 | 待定 | `maison-adapters`：内网需求系统对接层的开发、在真实需求系统上验证、打 tag |
| 发布负责人 | 每条线每轮指定一人；可连任、可轮换；两条线可以是同一人 | 本线的导入、收 tag、打包、基准测试、组织全功能测试、发版、发布说明和交接 |
| 跨部件需求负责人 | 每项需求指定一人 | 一个需求涉及多个部件时，跟进各方直到整体可用 |
| 业务验收人 | 需求方或使用团队 | 提供真实场景，确认效果和已知限制 |
| 黄志强、潘雨晨 | 分工待定（§12） | — |

平台作者自测通过，说明这个平台在作者的工程上可用；发布仓用同一个候选包、同一组场景测试通过，说明这个组合可用。两者都要有，后者由发布负责人负责。

有外网和强模型条件的共建成员，可以向 Framework、Extensions 提交贡献，由所属维护者评审合入。

## 3. 约束

| 约束 | 影响 |
|---|---|
| 内网的代码、文档、日志不能带到外网 | 平台、对接层源码只在内网；需要 Framework 改动时，由人写成文字需求交给盛强 |
| 内网问题由人在内网分析，再用文字转述到外网 | 定位问题归属是内网的工作 |
| Framework 只在内网正式使用，外网用于开发和 Demo | 外网 Demo 跑主要场景，内网验证通过才算能用 |
| Framework、Extensions 由外网维护者开发 | 发布仓里这两部分只通过导入更新，问题回外网修 |
| Framework、Extensions 开发需要强模型 | 公共能力的改动由有外网强模型条件的人来做 |

## 4. 部件与版本线

| 部件 | 负责人 | 源码仓 | 在发布仓的位置 | 怎样进入发布仓 |
|---|---|---|---|---|
| Framework | 盛强 | 外网 Maison 源码仓 | `framework/` | 导入固定源码提交，在发布仓按该提交的规则构建，记录上游与内网构建提交 |
| Web Profile | 高云云 | 内网 `maison-web` | `framework/profiles/web-app/` | 平台 tag |
| Android Profile | 钟玉生 | 内网 `maison-android` | `framework/profiles/android-app/` | 平台 tag |
| DevOps（2.x Extension） | 王义康 | 外网 `SimulatedWalletForHmos` | `extensions/devops/manifest.yaml`、`extensions/devops/base/` | 固定外网 DevOps 源码提交，记其插件版本与配套 Framework |
| 需求系统对接层 | 待定 | 内网 `maison-adapters` | `extensions/devops/adapters/`（2.x） | 按内网 tag 导入，不随外网 DevOps 导入被覆盖 |

Profile 随 Framework 一起打包；Extensions 和对接层随 Maison 发行包一起交付。业务拿到的是一个发行包。Profile 名 `web-app`、`android-app` 是暂定名，正式名由盛强定。

**按配套提交取件。** 既有内网版本线与外网分支的对应关系如下。

| Maison 线 | Framework | Extensions | 内网四个仓的分支 |
|---|---|---|---|
| 1.x 稳定 | 3.0.x（外网 3.0 的维护补丁） | 1.x（`story-1.0` 分支） | `1.x` |
| 2.x | 3.1.0，取 `Br_release_3.1.0` 上核定的提交 | DevOps 2.x（`story-2.0` 分支） | `2.x` |
| DevOps 3.0 目标 | 3.2.0，取 Maison `main` 上实际核准的发行件 | `story` 分支的基础包 | 内网分支及实际支持范围以当地发行记录为准 |

分线后不能从 `story` 直接取 2.x 新候选。业务迁完后是否停止旧线维护，按实际决定和发布说明办理。§5 至 §8 保留既有版本线示例。3.0 的宿主只安装经验证的 Framework，开发用 DevKit 不进入宿主。

## 5. 仓库

### 5.1 发布仓 `maison-distribution`

以下展示 2.x 线的源码布局。1.x 线保留与其 Framework 配套的原有扩展结构。

```text
maison-distribution/                       分支 1.x、2.x
├─ README.md                               发布负责人手册：导入、收 tag、打包、四步
├─ 来源.md                                  每个部件当前来自哪里
├─ framework/                              Framework 源码
│  ├─ package.json、scripts/、harness/、skills/、specs/、agents/ ……   随外网快照
│  ├─ profiles/
│  │  ├─ generic/、hmos-app/                随外网快照
│  │  ├─ web-app/                          来自 maison-web 的 tag
│  │  └─ android-app/                      来自 maison-android 的 tag
│  └─ dist/                                打包输出，不入库
├─ extensions/
│  └─ devops/
│     ├─ manifest.yaml                     提供方清单，声明插件版本、能力与绑定
│     ├─ base/                             固定外网 DevOps 提交的通用机制
│     └─ adapters/                         固定内网 maison-adapters tag 的对接实现
├─ 打包/
│  ├─ pack-maison.ps1（或 .sh）             从当前提交打出 Maison 发行包
│  └─ 模板/安装与升级说明.md
├─ 验证/
│  ├─ 代表工程/hmos-sample/、web-sample/、android-sample/   真实业务代码的副本，测试时复制到 .work/ 并 git init
│  ├─ 场景/基准.md                          代表工程初始化 Framework、安装 DevOps、适配并走一个小需求到 UT
│  ├─ 场景/全功能.md                        三个平台的主要功能、首装、升级、Extensions 全流程
│  └─ 结果/maison-2.1.0-rc.1/              按候选存放：每个场景谁测、结果、日志或截图位置
├─ 发布/
│  ├─ maison-2.1.0.md                      发布说明
│  └─ 本轮交接.md                            当前候选、失败项、下一步
└─ .work/                                  不入库：测试现场
```

2.x 的 `来源.md` 由发布负责人随导入提交更新。以下字段由实际执行者按选定输入和最终构建物填写。

| 记录项 | 应记的身份 |
|---|---|
| Maison 整包 | 本线候选号或正式 tag、发布仓构建提交、最终 ZIP 的 SHA-256 |
| Framework | 上游版本及源码提交；内网构建提交、发布存储位置、Framework ZIP 和 sidecar 的 SHA-256 |
| DevOps | 上游 `extensions/devops/` 源码提交和版本、内网实际打入包的 `manifest.version` |
| 对接与平台 | `maison-adapters` 的 tag／提交；各平台本轮采用的 Profile tag 和所依赖的 Framework 基线 |

| 动作 | 在发布仓更新 | 同次合入保留 |
|---|---|---|
| 导入 Framework | 固定外网提交对应的源码 | 本线已选内网 Profile 的来源与内容 |
| 导入 DevOps | `extensions/devops/manifest.yaml` 和 `base/` | `extensions/devops/adapters/` 及其已选 tag |
| 收平台 tag | 对应的 `framework/profiles/<名>/` | 其他已选平台与 DevOps |
| 收对接层 tag | `extensions/devops/adapters/` | 已选外网 DevOps 机制及其来源记录 |

发布仓拟用 `pack-maison` 组织以下操作。源码导入可以连续提交，冻结候选时才固定本轮发行件。

1. 本线首次构建，或本轮 Framework 源码、随包 Profile 有变化时，从固定的发布仓提交做干净 checkout，确认选定的 Framework 源码和 Profile 均已提交，依所选版本的规则安装打包依赖和 `harness/` 类型检查依赖。在 `framework/` 运行一次 `npm run release:pack`，取得 `dist/framework-<版本>.zip` 及对应的 `.manifest.json`。用同一份文件执行 `npm run release:verify -- --zip "dist/framework-<版本>.zip" --manifest "dist/framework-<版本>.manifest.json"`，核本轮选择的 Profile 已进入包内清单。记录这次构建的提交、ZIP 与 sidecar 的 SHA-256。
2. Framework 输入未变化且已有验证过的构建时，从原发布存储取回那份 ZIP 与 sidecar，核对已记录的摘要。只改 DevOps、只改 adapters 和仅将插件候选转正时，均可按此方式复用。ZIP 和 sidecar 的指纹应与代表工程已验证的那一份一致。
3. 从冻结的发布仓提交取本线配套的 Extensions 源码，与步骤 1 或 2 的原样 Framework 文件按 §6 组装。2.x 记录实际插件号、对接层 tag 和指纹。将完整候选交代表工程验证，再从整包内核对 Framework 文件指纹。正式包及校验值存入团队发布存储。

### 5.2 平台仓 `maison-web`、`maison-android`

协作方式与 Extensions 仓相同：`demo/` 里装着发布仓打出的 Framework 包，作者在 `profile/` 下开发；测试时把 demo 复制成一次性工程，装入开发版再跑。

```text
maison-web/                                分支 1.x、2.x（maison-android 结构相同）
├─ AGENTS.md                               维护约定：同步、开发、测试、交付
├─ 基线.md                                  demo/framework 来自发布仓哪个提交打出的包
├─ profile/web-app/                        开发源，即交付内容
│  ├─ profile.yaml                         识别文件、能力与 provider、设备能力、个人前置
│  ├─ config-defaults.json                 init 写进项目配置的平台默认值
│  ├─ phase-rules-overlays/                spec、plan、coding、ut 等阶段规则的平台补充
│  ├─ skills/                              各阶段 Skill 的平台补充、skill-assets.yaml
│  ├─ harness/                             编译、lint、UT、浏览器测试的 provider
│  │  └─ tests/unit/、tests/fixtures/      平台单元测试和 fixture
│  ├─ doc-skeletons/                       init 生成的架构说明、模块目录骨架
│  └─ templates/agents-md/                 宿主入口文件的平台片段
├─ demo/                                   消费工程：真实 Web 代码＋装好的 Framework
│  ├─ framework/                           只读，只经同步更新
│  ├─ framework.config.json                project_profile 为 web-app
│  └─ 业务代码、宿主入口
├─ test/                                   测试脚本：复制 demo → 用 profile/web-app 换掉副本的 framework/profiles/web-app → 跑
└─ docs/                                   需求、设计、交付记录（每个 tag 一段）
```

| 动作 | 做法 |
|---|---|
| 同步 | 发布仓本线完成第 1 步后，取发布仓打出的 Framework 包，在 `demo/` 里解压替换 `framework/`，执行 framework-init UPDATE，更新 `基线.md`，单独提交 |
| 开发 | 从线分支拉任务分支，修改 `profile/web-app/` |
| 测试 | 端到端测试在 `test/` 的一次性工程里跑；单元测试和 fixture 在发布仓源码的 checkout 里跑（§10） |
| 交付 | 合回线分支，打 tag（如 `web-2.0.3`），在 `docs/` 写交付记录，通知发布负责人 |

### 5.3 对接层仓 `maison-adapters`

```text
maison-adapters/                           分支 1.x、2.x
├─ adapters/                               交付内容：入口、鉴权及内部模块
├─ test/                                   按 Extensions 演进记录里 [对接层] 条目的验证项，在真实需求系统上跑
└─ docs/                                   接口变化与交付记录
```

首个版本从一个已经接通需求系统的业务工程提取。

## 6. 发布物与安装

### 6.1 外网源码、内网插件包与版本

外网 DevOps 交 `extensions/devops/manifest.yaml` 和 `base/`。外网 demo 中的项目知识和模拟对接只供验证。内网发行方将所选基础部分、对应 `adapters/` 和实际清单组为一个插件包。3.0 企业层含单据识别、系统对接、统一政策、公共工程知识与专用操作。清单随实际组合声明绑定，基础包不能引用未交付的企业脚本。项目 `knowledge/` 在目标工程产生，私有配置、凭据和运行件不入包。

**合入源码按提交；安装联验按包编号。** 发布负责人在组候选时核对上次实际分发的内网插件包。只更新其他部件时可沿用原 DevOps 包。DevOps 包内容变了（包括只换内网 adapters）且需装入现有工程联验时，由发布负责人给变更后的插件使用新的版本号，如本轮的下一个 `-rc.N`，将实发号写入提供方 `manifest.yaml`，在版本清单中保留外网来源版本和对接层 tag。单改 Maison 外层 ZIP 名称不能使同源同插件号的不同内容通过升级。相同插件包重装沿用原号。

例如内网已经分发 DevOps `2.0.8`，外网 `base/` 保持原提交，本轮仅更换 adapters tag，可以测试 `2.0.9-rc.1`，获准后转为 `2.0.9`。发布负责人按实际分发历史选择仍可转正的目标号，来源记录继续保留原外网提交。

正式 CLI 使用冻结的 RC。需要修交付内容时，在所属仓修复，发布仓重新集成、递增相应候选号并复测。获准发布时，以上一份通过的 RC 为输入，DevOps 包只将提供方清单的版本字段转为正式号，核其余文件集合和字节一致，并从已测 RC 验证正式包的安装与游标读回。保留被测 RC、正式包两份身份及其对应关系。

**1.x 线的过渡做法**：

- Extensions 1.x 保持现有目录，只能从已经装好 Extensions 的工程执行 adapt，1.x 发行包写明"从已适配的业务仓执行 adapt"。
- 能否直接从发行包目录安装，由王义康核实。
- 1.x 停止维护时，这条过渡路径一起结束。

### 6.2 Maison 发行包

下面是 2.x 的建议发行布局。尖括号取本轮实际版本；支持的 Profile 以已构建的 Framework 清单和本轮验证结果为准。

```text
maison-<整包版本>.zip                     另附整包 SHA-256
└─ maison-<整包版本>/
   ├─ 安装与升级说明.md
   ├─ 发布说明.md、版本清单.md
   ├─ framework-<Framework版本>.zip
   ├─ framework-<Framework版本>.manifest.json
   └─ extensions/devops/                 可直接作为插件来源的目录
      ├─ manifest.yaml                   kind: plugin，实际交付的 devops 版本
      ├─ base/                           外网机制
      └─ adapters/                       内网需求系统对接实现
```

### 6.3 装好后的业务工程（2.x）

```text
<业务工程>/
├─ framework/                            选定的 Framework 构建物
├─ framework.config.json                 项目配置，paths.extension_dir 指定扩展根
├─ .extension-install/devops/            示例：项目内稳定的插件来源目录
├─ <所选宿主的 Story 桥>                  Framework 按提供方声明物化
└─ doc/extensions/                       以下为默认扩展根，实际取工程配置
   ├─ manifest.yaml                      kind: host，记录来源、启停、绑定选择及受管文件指纹
   └─ devops/
      ├─ manifest.yaml                   kind: plugin，已安装的提供方清单
      ├─ base/
      ├─ adapters/
      ├─ knowledge/                      业务工程维护的知识正文
      │  └─ manifest.yaml                登记路径、启停、次序、adapted_for 和已审摘要
      └─ .adapt/                         显式适配按需创建，本机临时件由目录内 .gitignore 忽略
```

业务知识及独审报告不随插件发行。空扩展根首次原生安装可建立宿主清单；用户选择的宿主获得同一个 `/story` 入口，`/story adapt` 是其子命令。

### 6.4 首装与升级

**DevOps 3.0 目标。** 由工程选择是否安装和启用。首装跟随已验证的 Framework 初始化，启用完整包即可使用适用政策，项目适配可稍后执行。按登记归属升级受管企业文件，保宿主资产、人改、旧选择及未决写入。已有关闭值即使原因未知也不擅开或判免。只在获准适配时整理知识。具体见[安装范围](../../../release/维护操作.md#install-scope)。下表是既有 1.x、2.x 的入口与迁移条件，不适用于 3.0 旧仓升级。

以下操作由业务维护者在接入分支执行，内网验证时由发布负责人在代表工程副本走同一流程。先核发行包 SHA-256 与本轮支持范围。将发行包里的 `extensions/devops/` 放在工程内稳定的来源目录，例如 `.extension-install/devops/`；后续用相同目录提供新版。

| 现场 | 操作 | 验到哪里 |
|---|---|---|
| 新业务仓接入 | 解压 Framework，执行 `/framework-init`，选定宿主并填本机必要配置。执行 `/extension install .extension-install/devops`，随后从生成的桥进入 `/story adapt` 完成首次知识和对接适配。 | 从实际宿主打开 Story，核其指向已装插件。适配完成后从业务知识清单读回版本、启停与已审摘要。 |
| 1.x 首次迁入 2.x | 先提交接入基线或备份旧扩展根和旧宿主桥，保全知识、业务规则、对接实现及在途需求所需文件；确认旧资产可以从原线或备份取回后，清理旧扩展根，仅留 `knowledge/`。业务自有规则仍放业务职责位置。发行包已带同名 adapters 时，由内网对接层维护者比较旧实现与发行件，按其仓的正常修订流程处理仍需保留的差异。按当前迁移约定在保留知识的根下建立初始宿主清单（三行字段分别为 `schema_version: "2.0"`、`kind: host`、`plugins: {}`），更新 Framework 并运行 `/framework-init`。再从稳定来源执行原生安装；旧桥若报归属冲突，只对核实的旧路径授权替换。执行 `/story adapt` 迁入符合 DevOps 定义的知识。 | 同名桥到达新插件，核迁入知识正文、登记与读回结果。1.x 在途需求仍在原线做完。 |
| 既有 2.x 只更新 DevOps | 把完整新插件包解到已登记的来源位置，移去来源中已退出的旧包文件，执行同一条 `/extension install .extension-install/devops`。Maison 按文件归属升级机制与随包对接并刷新桥；遇本地改写冲突按回执处理。需要处理适配待办或推进业务游标时，进入 `/story adapt`。 | 核已装插件号、对接脚本、业务知识和宿主选择。仅版本待更新且本机有同摘要有效报告时复用报告、读回新游标。 |
| 同轮也更新 Framework | 先换本轮 Framework，执行 `/framework-init` 的 UPDATE，再按本轮 DevOps 是否变更执行相应步骤。 | 代表工程用本次配套组合从真实宿主进入需求流程。 |

## 7. 一轮发版的四步

```mermaid
sequenceDiagram
    participant FW as 盛强／Maison 源码仓
    participant EXT as 王义康／DevOps 源码仓
    participant DIST as 发布负责人／内网发布仓
    participant COMP as 平台和对接层作者／各部件仓
    participant TEST as 代表业务工程
    participant BIZ as 业务维护者
    FW->>DIST: ① 固定 Framework 源码提交与升级说明
    DIST->>TEST: 构建 Framework，验证本线平台基准
    DIST->>COMP: 提供本轮 Framework 基线包
    EXT->>DIST: ② 固定本线 Extensions 源码提交与配套基线
    DIST->>TEST: 按本线入口验证 Framework 和 Extensions 组合
    COMP->>DIST: ③ Profile 与 adapters 的 tag、依赖与自测结果
    DIST->>TEST: ④ 冻结发布提交，组装完整候选包
    TEST-->>DIST: 各作者交首装、升级、业务场景结果及候选身份
    DIST->>BIZ: 获准发布的完整包、版本清单与安装说明
```

### 第 1 步：导入 Framework，作为本轮起点

| 项 | 内容 |
|---|---|
| 谁 | 盛强带入快照，发布负责人执行 |
| 在哪 | 既有两线分别取 Framework 3.0.x 与 3.1.0 的核定基线，按 §4 核配套 |
| 做什么 | 导入固定 Maison 源码提交并记录上游身份，按 §5.1 构建、校验 Framework。把同一份构建物交代表工程运行平台基准，保留内网构建提交、Profile 和结果 |
| 产出 | 基准结果（哪些通过；哪些因 Extensions、Profile 还没适配而失败，各归谁）；本线的 Framework 包 |
| 交给谁 | Framework 包和基准结果交平台作者、对接层维护者，用于同步；基准结果交王义康 |
| 完成 | 本线已切到新 Framework，基准结果已记录并通知到人 |

### 第 2 步：导入 Extensions

| 项 | 内容 |
|---|---|
| 谁 | 王义康交付已适配的固定源码提交及配套基线，发布负责人导入 |
| 在哪 | 外网对应分支（`story-1.0` 或 `story-2.0`）→ 发布仓同一条线 |
| 做什么 | 1.x 导入原有 Extensions 布局，用已经安装 Extensions 的代表工程走本线既有适配流程，核 Story 入口与 Framework 基线。2.x 导入提供方清单和 `base/`，保留已选内网 `adapters/`，在代表工程运行原生安装并核配套结果。两线都更新来源记录；组合和验证对象相同时可引用第 1 步结果 |
| 产出 | 第二份基准结果 |
| 完成 | 本线的 Framework 和 Extensions 组合已确定，基准结果已记录 |

### 第 3 步：收平台和对接层的 tag

| 项 | 内容 |
|---|---|
| 谁 | 高云云、钟玉生、对接层维护者，可以同时进行；发布负责人收 tag |
| 前提 | 部件作者已按第 1 步的 Framework 包完成同步（§5.2）。第 1 步完成就可以开始；只有依赖 Extensions 新能力的部分才需要等第 2 步 |
| 做什么 | 作者打 tag 交付；发布负责人把 tag 里的交付目录整份复制到发布仓的对应位置，更新 `来源.md` 并提交 |
| 合入检查 | 复制的内容与 tag 一致；作者的 `基线.md` 与本线当前提交一致，不一致时请作者在当前组合上重跑；在发布仓 `framework/harness` 跑 Framework 自带测试（含平台 fixture）；跑该部件的基准场景 |
| 完成 | `来源.md` 已记录新 tag，合入检查通过 |

### 第 4 步：全功能测试与发布

| 项 | 内容 |
|---|---|
| 谁 | 发布负责人组织；平台作者测各自平台，发布负责人测鸿蒙、首装和升级 |
| 做什么 | 冻结本轮输入并标记发布仓候选提交。发布负责人按 §5.1 组装完整包，交各维护者在代表工程按本线入口验证。两线均在声明支持的平台验证主要业务场景、适用的首次接入与在用版本升级。2.x 的正式 CLI 使用冻结的 RC，覆盖 DevOps 流程。结果与候选指纹一起入 `验证/结果/` |
| 失败 | 按归属修复。交付内容变更则新建候选并复验受影响场景；同件重跑沿用原号，已验且输入相同的结果可引用 |
| 产出 | 发布负责人从最后通过的组合转正。2.x DevOps 按 §6.1 核仅版本字段变化并验证升级，记录被测 RC 与正式插件号。两线都沿用经过验证的 Framework ZIP 与 sidecar，记录发布仓提交、Framework 构建与部件来源，打 Maison 正式 tag 并记录正式包 SHA-256 |
| 完成 | 发布负责人将已核正式包、支持范围和升级说明交业务维护者，能由版本清单追溯到同一候选的代表工程结果 |

### 从哪步开始

| 这轮变了什么 | 从哪步开始 |
|---|---|
| Framework 新版本或补丁 | 第 1 步 |
| 只有 Extensions 新版本或补丁 | 第 2 步 |
| 只有 Web、Android 或对接层的功能或修复 | 第 3 步 |
| 只有打包或安装说明出错 | 第 4 步（§9.2） |

以下两条操作以 2.x 为例。

**外网只更新 DevOps。** 王义康交新源码提交，发布负责人从第 2 步导入 `manifest.yaml` 和 `base/`，核原内网 adapters tag 和文件未变；按 §5.1 取用原 Framework ZIP 与 sidecar，核摘要后从本轮发布提交组装候选包。在已装旧插件的代表工程同源安装，核新版 Story 能调用原对接、业务知识仍可读。第 4 步通过后，业务维护者按 §6.4 用正式包升级。

**内网只更新 adapters。** 对接层维护者交新 tag，发布负责人从第 3 步更新 `adapters/`，沿用并记录原外网 DevOps 提交与 Framework 构建。按 §5.1 取用原 Framework ZIP 与 sidecar 并核摘要。按 §6.1 选可转正版本，给实际变化的插件包分配候选号。在代表工程用原来源运行 `/extension install`，核新对接已生效，业务知识正文、启停和次序保留；涉及真实内网服务的场景由内网验证。发布后，已装业务仓从同一来源升级到新的正式插件号。

一轮还没走完又来了新 Framework：候选尚未冻结时，由发布负责人决定回第 1 步还是留到下一轮；已冻结时留到下一轮。

## 8. 并行

### 8.1 1.x 和 2.x 同时进行
以下版本号用于说明两条线如何并行。

```mermaid
flowchart TB
    subgraph L1["1.x 线：maison-1.3.1 补丁轮"]
        A3["③ Web 在 1.x 修复，打 web-1.0.4"] --> A4["④ 按影响测试，发 maison-1.3.1"]
    end
    subgraph L2["2.x 线：maison-2.1.0 升级轮"]
        B1["① 导入 Framework 3.1.0，基准测试"] --> B2["② 导入 DevOps 2.x，基准测试"] --> B3["③ 收 Web、Android、对接层 2.x tag"] --> B4["④ 全功能测试，发 maison-2.1.0"]
    end
```

- 两条线的分支、来源、基准结果、候选和发布负责人各自独立；同一人可以同时负责两条线。
- Framework 3.0.x 与 `story-1.0` 补丁进 1.x 线，Framework 3.1.0 与 `story-2.0` 的对应改动进 2.x 线。`story` 的 3.0 改动另核配套与授权。
- **跨线修复**：修复者在一条线上交付修复时，写明另一条线是否也需要。需要的，按另一条线的代码在那条线也交付一次；不需要的，写明原因。2.x 的新功能默认留在 2.x，需求方要求时，作为 1.x 的一项需求来处理。

### 8.2 同一条线内

- Web、Android、对接层同时做第 3 步，各自交 tag，最后由第 4 步统一验证整个组合。
- 同一平台两人并行：各开任务分支。后合入的人先把已合入的成果合进自己的分支，在平台仓里解决冲突，再合回线分支。打出的 tag 包含两个人的成果。
- 一个平台能发、另一个还没做完：没做完的留在任务分支，本轮 `来源.md` 沿用它的上一个 tag。

## 9. 其他场景

### 9.1 平台需要 Framework 的新能力

1. 平台作者写文字需求：要支持什么、为什么、做到什么程度算可用。内容只写需求，不带内网代码。
2. 由内外网都能访问的人交给盛强，排进 Framework 的版本计划，在外网实现并用外网示例工程验证。Android 的工程拓扑能力就是一例（§10）。
3. 公共能力有可验证的固定源码提交后，从第 1 步进入对应线，记录验证基线。
4. 等待期间，平台作者先做不依赖新能力的部分；依赖新能力的功能，留到新能力就绪后再写进支持范围。

### 9.2 发行包或安装说明本身出错

部件都没有变化时，由发布负责人在发布仓修正 `打包/` 或说明，出补丁版本号（如 `maison-1.3.2`），从第 4 步开始，重跑受影响的安装或升级场景。修复也要检查另一条线是否需要。

### 9.3 发布负责人换人，或候选验证失败

发布负责人随时把本轮状态写进发布仓：`来源.md`、当前候选、`验证/结果/`、`发布/本轮交接.md`（失败项及归属、下一步）。换人时，接手的人从同一个候选和失败记录继续；要换输入的，按 §7 的规则开新候选。

### 9.4 业务报了问题

| 问题出在 | 怎么修 | 回到哪一步 |
|---|---|---|
| 业务自己的知识、规则、配置 | 业务团队修改 | — |
| Web、Android Profile 或对接层 | 部件作者在对应仓、对应线修复，打新 tag | 第 3 步 |
| Framework 或 Extensions | 内网分析的人写清现象、复现条件和期望，交给盛强或王义康；按外网修复提交重新导入并验证 | 第 1 步或第 2 步 |
| 发行包、安装说明 | 发布负责人修正 | 第 4 步 |

定位期间保全业务工程中的 Framework 与 DevOps 已装文件、业务知识和运行现场。只有配置和在途需求能在上一版继续时才回退，否则保持现场并等待已验证的修复版本。

### 9.5 某个部件赶不上本轮

本轮 `来源.md` 沿用它的上一个 tag。如果上一个 tag 与本轮的 Framework 不兼容，发布说明写明本轮不支持该平台，该平台的业务继续使用上一个版本。

### 9.6 外网停止维护旧线

盛强或王义康决定停止为 3.0.x 或 `story-1.0` 出补丁时，发布负责人与需求方商定迁到 2.x 的计划，发布说明写明 1.x 的维护截止时间。

## 10. 需要外网配合的事

| 事项 | 现状与依据 | 谁做 |
|---|---|---|
| Web、Android 的 Profile 接入 | 固定源码提供 generic、hmos-app；待平台作者交 Profile tag 后，在代表工程确认 init 可选、宿主入口和阶段规则可用 | 盛强与平台维护者 |
| 平台测试是否实际执行 | 核本线 Framework 源码测试是否发现所交 Profile 的 fixture，并在结果中列明平台与用例；代表工程另验真实工具链 | 发布负责人、平台维护者；公共测试入口问题交盛强 |
| 内网 Framework 构建 | 外网源码提供 `release:pack` 与 `release:verify`。内网依赖获取、选定 Profile 进包和代表工程验证需在发布仓现场完成 | 发布负责人；公共打包能力问题找盛强 |
| Android 工程拓扑与平台能力 | 对照 Android 代表工程核多仓及二进制依赖；支持时间以实际 Framework 提交和场景验证为准 | 平台维护者与盛强 |
| DevOps 与内网对接 | 2.x 插件布局及原生安装已在外网 demo 验证；内网需从自己的 adapters tag 打完整包并联调真实需求系统 | 王义康、内网对接层维护者与发布负责人 |

Web、Android 在各自代表工程取得本轮组合结果后，由发布负责人列入对应发行版支持范围。

## 11. 先做的事

| 顺序 | 事项 | 负责 | 做完的样子 |
|---|---|---|---|
| 1 | 指定首轮发布负责人和对接层维护者；确认 §4 的版本线对应关系 | 团队；盛强、王义康 | 有名字；对应表确认 |
| 2 | 核 §10 各项 | 盛强、王义康 | 写明哪个版本提供、就绪前怎么试 |
| 3 | 建四个仓和 `1.x`／`2.x` 线；迁入 Web、Android 现有源码和历史；从已接通的业务工程提取对接层 | 高云云、钟玉生、对接层维护者 | 每个部件都能在自己的 demo 或工程上跑通 |
| 4 | 发布仓 1.x 线导入内网当前在用的 Framework、Extensions 源码；在发布仓跑通 `release:pack`；写 `pack-maison`；建鸿蒙代表工程和基准场景集；跑第一次基准测试 | 发布负责人；盛强、王义康带入快照 | 1.x 有了第一份基准结果和第一个 Framework 包 |
| 5 | 1.x 出第一个 Maison 发行包，在一个真实鸿蒙业务工程验证本线既有接入与适配，发行包独立安装能力按 §6.1 核实 | 发布负责人 | 第一个正式版本和发布说明 |
| 6 | 2.x 线选定 Framework 与 DevOps 固定源码基线，保留内网 adapters，开始第 1、2 步，筹备代表工程以核原生安装、同源升级与适配 | 王义康；发布负责人 | 有来源记录、构建物和首轮组合基准；内网待验项有负责方 |

## 12. 还没定的事

| 事项 | 由谁定 |
|---|---|
| 首轮发布负责人 | 团队 |
| 对接层维护者，以及从哪个业务工程提取首个版本 | 团队 |
| Web、Android Profile 的正式名称 | 盛强 |
| 首个内网 DevOps 组合采用的 adapters tag、候选提交与真实需求系统验收结果 | 对接层维护者、发布负责人与业务验收人 |
| 基准场景集、全功能场景集的具体内容 | 首轮发布负责人与部件作者 |
| 1.x 何时停止维护 | 需求方与发布负责人，看业务迁移进度 |
| 黄志强、潘雨晨的分工；做公共能力需要外网和强模型条件 | 团队 |
| lite、review 增强由谁做（属 Framework 公共能力，在外网开发） | 团队与盛强 |

## 13. 讨论与修订依据

各轮原稿：07 原件 `a043c874`；本文各版 `f7123b78`、`0f9c1f24`、`0b63ac57`、`63cc1293`。另一会话的交接见 [09](09-会话交接-共建诉求场景与精简边界.md)。

### 13.1 用户诉求与纠正

| 日期 | 用户诉求或纠正（引号内为原话） | 带来的决定 |
|---|---|---|
| 11-04 | 当前讨论"缺少一个让人看懂的描述"，"有些设计没有考虑真实情况，过于理想化"；内网体系、发布流程太重，Profile 被当成插件；内网现状是手工把发布件拷进业务仓 | 新写替代 07 的方案，读者是共建成员，开头放一页总览 |
| 11-05 | "你设计的走向了过于简单的极端，没有充分考虑实际场景的复杂度"；必须覆盖：fwk 新版本更新发布仓并基准测试、ext 适配合入并基准测试、profile 从发布仓取 fwk 开发后提交、发布仓全功能测试并发布，"上述 1-4 可能同时并行发生在 maison 的 1.x（稳定发布分支）、2.x（新特性开发分支）" | 分仓、两条线、四步发版（§4、§7、§8） |
| 11-05 | "发布仓不应该归档 zip 实体，而是源码，要发布还是走发布仓的打包流程"；"发布仓是一个聚合态的 Maision 全功能代码仓，它本身不直接演进特性，但是要提供源码管理、功能验证、打包发布的能力"；profile 与 framework 的协作"类似当前 story 跟 framework 的协作"；story 后续也同步源码到发布仓；对接层作为内网部件随包发布 | 发布仓聚合源码并打包（§5.1）；平台仓带 demo（§5.2）；对接层仓（§5.3） |
| 11-05 | 改造 Extensions 为 knowledge、adapters、base，明确可替换的交付内容以及业务资产归属 | 当时讨论目录归属；业务安装方式现按 §6 的插件协议 |
| 11-23 | 外网交机制，内网导入时保留 adapters；业务仓接收同一内网发行的机制和对接 | 归属继续有效，DevOps 2.x 的提供方清单、安装与适配分工按 §6 |
| 12-01 | 内网发布仓集成源码并从自己的提交发布。正式 CLI 使用冻结的 RC，正式号留给发布流程 | §5–7 区分源码集成、代表工程安装与业务升级，并记录整包、插件和部件各自的身份 |
| 11-05 | "文档里不要叫 story 吧，应该是 extensions"；"文档有多轮迭代的打补丁问题，请重新整理" | 部件统称 Extensions；本文整体重写 |

### 13.2 被更正的判断

| 曾经的判断 | 问题 | 现在的做法 |
|---|---|---|
| 内网一个仓，共用 `main` 打 tag | 一个平台能发、另一个还有未完成内容时，tag 会把未完成内容带上；也没有稳定线和新特性线的并行 | 分仓，两条线，各部件各自打 tag（§5、§8） |
| 没改的平台只验能装上、能 init | Framework 变了，平台源码不变也可能受影响 | 基准场景覆盖所有平台，第 4 步用同一候选包验证（§7） |
| 作者在自己工程上测过就写进版本记录 | 没有人对组合的结果负责 | 发布仓有代表工程和场景，由发布负责人负责（§2、§7） |
| 内网后加的 Profile 会被 Framework 升级覆盖，需要核上游校验清单怎么处理附加文件 | 推错了对象 | 发布仓随源码打包，Profile 进入包内校验清单（§5.1） |
| 07 要求每版三平台全验 | 夸大了 07，07 允许按影响复验 | 补丁轮按影响缩小范围（§7） |
| 固定一位发布负责人 | 用户原话："这个不是关键，理论上共建团队的任何人都可以轮值负责" | 每条线每轮指定一人，交接靠发布仓里的记录（§2、§9.3） |
| 发布仓归档上游 Framework ZIP 和 Demo | 用户要求发布仓放源码，并由它自己打包 | §5.1 |
| 平台从上游 ZIP 手工组装自测工程 | 与 Extensions 已在用的协作方式不一致 | 平台仓带 demo，按发布仓打出的包同步（§5.2） |
| Extensions 以正式 Demo 作为发布形态 | Demo 用于集成验证 | 从外网固定提交取提供方清单和 base，内网加入选定对接层后交付（§6.1） |
| 业务仓首次如何生成知识 | 项目知识需反映真实工程 | 首次 adapt 从目标证据起步，业务维护者持有正文和登记 |
| 机制、开关和知识共用根 manifest | 2.x 各有所有者 | host 清单记插件选择，devops 清单声明能力，业务知识清单记启停、游标与摘要（§6.3） |

### 13.3 核到的事实

2026-12-01 按 Maison 远端 main 固定提交 `70249c2039279e6d440b51a427572a2dda3f6600`、本仓 RC2 装配快照 `1c1b8047` 及当时规范核对。外网实装和内网方案分别留证。

| 事实 | 来源 |
|---|---|
| Profile 位于 `framework/profiles/<id>/`，由 profile.yaml、规则 overlay、harness provider 和 Skill 补充组成 | Maison `profiles/README.md`、`profiles/hmos-app/` |
| 此次固定提交含 generic、hmos-app 两个 Profile 实现；Web、Android 的正式接入仍需取得版本与代表工程结果 | [Maison profiles（固定提交）](https://github.com/sqsqsq/agent-maison/tree/70249c2039279e6d440b51a427572a2dda3f6600/profiles) |
| Framework 打包按目录收集文件；版本取自 `package.json`，构建标识取打包所在仓的 HEAD；输出到 `dist/` | Maison `scripts/pack-release.mjs`、`scripts/release-pack-rules.mjs` |
| 发布件带逐文件校验清单；`framework/harness/node_modules` 不随包，由 framework-init 安装 | Maison `harness/scripts/utils/framework-integrity.ts`、`demo/framework/README.md` |
| demo 内 Framework 版本为 3.1.0，source_commit 与当日 Maison main 相符；原生扩展协议支持 host／plugin 两层清单及按声明物化桥 | [Framework 身份](../../../../demo/framework/RELEASE-MANIFEST.json) · [原生协议](../../../../demo/framework/docs/evolution/extension-protocol-v1.md) |
| RC2 装配快照 `1c1b8047` 的 demo 从稳定来源装入源提交 `6701be84` 的 DevOps 2.0.8-rc.2，知识游标与已审摘要随适配读回 | 在固定快照查 `extensions/devops/manifest.yaml`、`demo/doc/extensions/manifest.yaml` 与 `demo/doc/extensions/devops/knowledge/manifest.yaml`；现行候选见[版本规划](../../../spec/版本规划.md) |
| 仓内隔离用例分别覆盖复制布局下的两轮外网导入保留 adapters，以及业务原生同源安装升级与资产保全。内网发布仓组包、代表工程从实际发行物安装及真实需求系统调用均待现场验收 | [组合回归](../../../../test/tests/test_in_place_adapt_and_distribution.py) · [维护操作 §3](../../../release/维护操作.md) |

本次流程修订依据[内网发布流程独立评审](评审意见/2026-12-01-08内网发布流程独立评审.md)，覆盖同一 Framework 构建复用、只更新 adapters 的转正规则和两条版本线的安装入口。

### 13.4 与 07 的取舍

| 07 | 本文 | 原因 |
|---|---|---|
| 三仓 | 四仓（增加对接层仓） | 用户决定对接层作为内网部件随包发布 |
| 发布仓 `inputs/` 归档原包，`components/` 存已接纳快照，平台回交时三方比较 | 发布仓保存源码，部件 tag 整份替换对应目录 | 发布仓是聚合源码仓；整份替换之后不需要三方比较 |
| 平台仓用 `dependencies.json` 记录依赖 | 平台仓用 `demo/` 加 `基线.md` | 沿用 Extensions 已在用的协作方式 |
| 九类分支 | 两条长期线＋任务分支＋tag | 1.x、2.x 并行是主干 |
| 当值轮换与交接制度 | 每条线每轮指定一人，交接靠发布仓里的记录 | 保留责任和交接，省去制度 |
| 合入验证、发行验证 | 基准测试、合入检查、全功能测试 | 对应四步的具体时点 |
| assembly、dist 发行装配 | `pack-maison` 加 Framework 自带的打包命令 | 复用 Framework 打包，发布仓只负责组装 |

### 13.5 场景覆盖

| 场景 | 来源 | 本文 |
|---|---|---|
| Framework 新版本作为起点，基准测试 | 用户 1 | §7 第 1 步 |
| Extensions 适配合入，基准测试 | 用户 2 | §7 第 2 步 |
| Profile 从发布仓取 Framework 开发，交回 | 用户 3 | §5.2、§7 第 3 步 |
| 全功能测试并发布 | 用户 4 | §7 第 4 步 |
| 1—4 在 1.x、2.x 并行 | 用户 5 | §4、§8.1 |
| Framework 已到，Extensions 未适配 | 09 §5 | §7 第 1、2 步，第 3 步可先开始 |
| 同名 Framework 不同构建 | 09 §5 | §5.1（`来源.md` 记外网提交；发布仓打的包以发布仓提交为构建标识） |
| 只有 Web 做普通功能 | 09 §5 | §7"从哪步开始"、§8.2 |
| 两人并行改同一平台 | 09 §5 | §8.2 |
| Web 可发，Android 有未完成内容 | 09 §5 | §5.2、§8.2 |
| 平台基于 F0 开发，集成时已是 F1 | 09 §5 | §7 第 3 步合入检查 |
| 平台需要公共能力 | 09 §5 | §9.1 |
| Framework 升级期间稳定版报错 | 09 §5 | §8.1 |
| 一个修复影响多个分支 | 09 §5 | §8.1 跨线修复 |
| 发行装配或安装说明出错 | 09 §5 | §9.2 |
| Profile 未变，Framework 变了 | 09 §5 | §7 第 1 步基准、第 4 步 |
| 目标工程首次安装 | 09 §5 | §6.4 |
| 旧工程升级，保留知识、规则、对接 | 09 §5 | §6.1、§6.4 |
| 1.x 在途需求遇到 2.x | 09 §5 | §6.4 |
| 发布负责人换人，候选验证失败 | 09 §5 | §9.3 |
| 问题未定位，或上游不修旧线 | 09 §5 | §9.4、§9.6 |
| 一个平台暂不能进入新版 | 09 §5 | §9.5 |
