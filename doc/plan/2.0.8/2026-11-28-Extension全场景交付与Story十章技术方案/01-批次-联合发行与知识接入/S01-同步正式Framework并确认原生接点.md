# S01 同步正式 Framework 并确认原生接点

## 70249c20 已完成的接点及待核项

2026-11-30 从 Maison main 固定源码 70249c20，资产 779f2b0c、pin 37f72676、DevOps 映射及原生发布入口 b91af79e。以下历史基线由本段更新。空根上的真实两层安装、verify、四个 prepare-skill 已通过。新 provides.skills 用 ID 到 base/skills/<id>/SKILL.md 的映射。旧桥冲突会列回执，核归属后用原生 materialize --overwrite 指定具体文件；未授权路径保原件。原 demo 配置的 UPDATE rc=0，旧 1.1 清单仍在；按规定清掉旧清单只保 knowledge 后 install rc=1，未生成 host。暂存旧知识、对干净根安装、归位后适配可在隔离工程走通，真实 demo 切换前需落实旧源安全退出和目标对接。此处不新增业务维护者的手工迁移步骤。[严格首升与安装回执](../../../../../output/evidence/maison-70249-devops/README.md)

新版 install 在整包启用时执行 activation.steps 的程序，按 ready 决定运行或复用，repo 步骤须有可重复 undo。它没有按 Skill 名自动调模型的约定。DevOps 这次接入保持四个显式映射，首次完整适配仍经 /story adapt。只在准备动作有真实消费者、可判断 ready 和安全退场时才声明对应步骤；禁止将业务资产的移除作为停用或升版撤回动作。后续从同来源更新保留开关及选择。[上游协议](../../../../../demo/framework/docs/evolution/extension-protocol-v1.md) · [默认安装实测](../../../../../output/evidence/maison-70249-activation/results-default.txt)


修订 4 · 强化交接 · 规格 R01／AC01、AC09a。输入是 [整版规格](../../../../spec/2.0.8/2026-11-28-Extension全场景交付与Story十章技术方案.md)、[S19 原生接点探针](../../../../spec/2.0.7/参考/2026-11-28-知识登记与S19宿主接点核定.md)、根维护契约 §6–§7 和可取得的 Maison 源码提交。本步骤给 S02/S03 可用的确切安装与投递契约。本轮已从本地可用的源码提交完成候选装配和摘要核对；原生组合按下表逐项验。

## 现在能采用的协议和仍欠的接点

2026-11-29 复核两处远端的 `git ls-remote`、当前 demo 清单与测试 pin。本仓分发 main 与 [现用测试 pin](../../../../../test/config/framework-under-test.json) 均是 `ce0da85d96a06ab7283698a2393e3d983eb0818d`，Framework tree `b80eecd2aa67ff514f5fb56b3e6cb29ad8eecafc`、发布清单 source_commit `f9c41f63aaebe5e892ce00214832b4556e824fd4`。Maison 源码 main 是 `56f8389881e3a74a2b9a866dd53ff2ccd15da92e`，其公开最新附件仍是 [v3.0.0](https://github.com/sqsqsq/agent-maison/releases/tag/v3.0.0) 的 manifest JSON 与 zip。这两项分发信息只记录历史基线。现在可从本机已有的源码提交直接集成；发现较新源码提交时记录差异并重新验证受影响接点。

| 接点及源码事实 | 源码集成候选必须通过的对照 |
|---|---|
| 2.0 host/plugin 分离。旧 1.1 根被 `validateExtensionManifestRoot` 标为 `manifest_legacy_layout`。`assertExtensionHostWritable` 同时拒绝「无根清单、根仅有 knowledge/」；例外只含 `.gitignore` 与 `.manifest.lock`。 | 旧 1.x 原样可完成排在第一步的普通 `/framework-init`，无旧机制写入。按指南清除旧根清单和旧正文后，install 在保留旧 knowledge 的根上原生建立 2.0 host；另验空根及原有有效 host 上安装。会拒绝的旧布局给明确回执。 |
| `loadPlugin` 的 `provides.skills` 逐项查插件根 `skills/<id>/SKILL.md`，当前拟安装位置 `devops/base/skills` 将报 `skill_missing`。 | 承载四个 Skill 的正式清单通过实际 loader，并让 `prepare-skill` 从 `devops/base/skills/<id>/SKILL.md` 返回真实原件。拿到已发布的字段和路径语义后核定声明。 |
| `emitInstanceSkillBridge` 中无 ownership 标记进 `untouchedFiles`；损坏或字节与 canonical 不匹配进 `driftedFiles`；普通文件与归属检查保护人工文件。 | 原生安装同一宿主同一路径能识别并接管 1.x 可信旧桥。反例放一个同名手写／旧桥有改动的文件，安装写前保全并指出冲突路径和拥有者。用实际 1.x 源桥而非临时加 ownership 的替身。 |
| `buildAgentsTemplateVars` 把 `bundle.manualSkills` 交给 `formatExtensionSkillSectionMarkdown`，所以桥启用会形成根级手动索引。原生 `materializeEntryFiles` 有受管摘要并核之前正文，方法原文改动可零写；尚未证明可让正式 Story 保桥且从根索引退出、以及可信旧根区块的处理。 | 同工程、有无 Story 的 AGENTS.md 和 CLAUDE.md 实际差异仅含允许的两类导航，每类最多一条。原生准备能实际送达时采用零导航。保其他插件条目、人工字节、CRLF 及无导航变化时零写。执行完整 framework-init、install 和后续 install 检查，不能只调用模板函数。 |
| `sourceForInstall` 对项目内普通目录登记项目相对路径，对外部目录登记绝对 realpath。升版先 `saveStage` 和 `closeEntries`，才判在途请求；同源检查比较 source 和导入类型。部分 loader 诊断及入口跳过可能在已经写入之后才出现在结果里。 | 采用 S02 项目内同一来源从洁净克隆及目录搬迁实升版。完整 install 核坏 Skill、坏或缺阶段资源、同名手写桥都在生产写面前失败。对已安装且版本升高、导航语义不变的包分别在无占用和在途请求时观测实际 I/O。占用返回原版可用、在途材料完整和可重试指令。同版同字节重入另验。 |
| `extension-files.ts::writeExtensionFileAtomic(createOnly=true)` 直接打开最终路径。S03 要同时保护知识原字节、清单原像及源项删除。 | 用正式配套验证 S03 的独占完整发表、受锁清单原像替换和有条件退源，可恢复的临时文件可识别，人工文件不会被当作残件删除。若原生公共能力覆盖不了，缺口交 Maison；S03 保留源项并出具待重试原因。 |
| `component-design.before_discovery@1`、`feature.before_phase_work@1` 和 `harness.pre_verifier@1` 已由隔离实际入口核过。阶段 checker 的 `feature.before_phase_verify@1` 只接 MCP。 | 直接蓝图、受管蓝图、六阶段作者及独审从正式件在自己的时点实际得到方法，随后由 DevOps 把业务知识派生到任务或独审。保持受管原签发权和请求占用边界。 |

源码位置 [manifest schema](https://github.com/sqsqsq/agent-maison/blob/56f8389881e3a74a2b9a866dd53ff2ccd15da92e/specs/instance-extension-manifest.schema.yaml) · [loader](https://github.com/sqsqsq/agent-maison/blob/56f8389881e3a74a2b9a866dd53ff2ccd15da92e/harness/extension-loader.ts) · [install 生命周期](https://github.com/sqsqsq/agent-maison/blob/56f8389881e3a74a2b9a866dd53ff2ccd15da92e/harness/scripts/utils/extension-lifecycle.ts) · [桥生成器](https://github.com/sqsqsq/agent-maison/blob/56f8389881e3a74a2b9a866dd53ff2ccd15da92e/harness/scripts/utils/instance-skill-bridge.ts) · [入口模板变量](https://github.com/sqsqsq/agent-maison/blob/56f8389881e3a74a2b9a866dd53ff2ccd15da92e/harness/scripts/utils/template-renderer.ts) · [物化](https://github.com/sqsqsq/agent-maison/blob/56f8389881e3a74a2b9a866dd53ff2ccd15da92e/harness/scripts/extension.ts)

## 源码资产接入与联合迁移

用户要求本版同时升级 demo 的 Framework。现在可以从 Maison `56f8389881e3a74a2b9a866dd53ff2ccd15da92e` 开始接入并固定资产，在隔离集成 checkout 验证新 Framework 与真实旧 demo 的交界。此前评审接受的负向证据继续约束联合迁移。该源码上的 1.1 清单拒载、旧桥未接管和目录路径不匹配已有证据，应预期旧插件在新宿主上可能不可运行，实际项目级 UPDATE 表现须另取证。Framework 资产与同源测试 pin 现在作为一次交回合入当前工作分支，无需等待 S02/S03 或七项探针全部通过。联合迁移尚未通过时，工作分支标记「Framework 已接入，旧 Story 不可投放」，禁止正式 Case。需要运行上一版时，用保存的原 Git 提交、demo 树及 pin 在独立 checkout 重建上一套可运行组合。[S01 实施交回](实施反馈/2026-11-29-020700-S01-源码候选56f83898原生接点探针与上游缺口-交回.md) · [独立评审](评审意见/2026-11-29-035400-S01源码接点评审与demo切换条件.md)


1. 先在隔离真实业务夹具保旧桥、根级人工与他方受管块，使用同一源码树组装的 framework-init 和原生 extension 命令。用最小、按正式协议声明同名四 Skill 及拟用时点的 DevOps 夹具核宿主能力，夹具中的 Skill 回显各自原件路径。S02/S03 再以实际产品包重复。保存实际 Release Manifest、MIGRATION、schema、目标 adapter、loader、公开命令与输入、原生级别和退出码、写入／保留清单、实际文件和冲突归属。写入证据覆盖命令全程的创建、替换、迁名、删除、重建及实际回读，使用宿主现有诊断能完整覆盖的事件，缺口用系统文件 I/O 跟踪补齐。对根 AGENTS.md／CLAUDE.md 记录路径与事件，另存前后哈希；暂撤再恢复也判有写。任何不匹配按 Maison 公共能力缺口交上游，附最小输入、失败原文和实际事件，由维护者用修正后的源码提交复验受影响入口。已有时点能力按实际消费者复验。
2. 核工作分支与集成 checkout 的 HEAD、`git status --porcelain=v1 --untracked-files=all`、暂存区和 demo 状态，记录被保全的改稿及相关路径的哈希。取当前有效维护基线建立干净的隔离集成 checkout，依环境准备恢复依赖。现有 checkout 的在途文件和已暂存内容留在原位。用干净的 Maison 源码 checkout 核 `git rev-parse HEAD` 等于选定完整 SHA，从其根执行 `node scripts/pack-release.mjs --stage-only --out <独立输出目录>`。用该提交自带的装配/校验规则核 RELEASE-MANIFEST 的 `source_commit`、逐文件 SHA-256、清单旁签和文件全集。[56f83898 已装配的 1285 个文件核对记录](../../../../../output/evidence/2.0.8-framework-source-intake/stage.json)。将核过的完整 `framework/` 目录作为整体同步到隔离 checkout 的 `demo/framework/`。旧树与依赖先移到该 checkout 之外的独占临时位置，校验目录边界后再换入，避免旧发布文件残留。仅恢复新 Harness 所需的依赖，核 `git diff --stat -- demo/framework` 与候选 `MIGRATION.md`，逐文件复核同步结果，执行 `demo/framework/harness` 下的 `npm test`。按路径提交 `demo/framework/` 的增加、替换和删除，提交前核暂存清单只含该子树。记录完整集成提交 SHA、`git rev-parse <集成提交>:demo/framework` 的树 OID 及清单摘要。该提交记为资产提交 A。先确认 A 中完全保留装配结果，随后立即配套测试 pin。
3. 立即同步 `test/config/framework-under-test.json`。其 `release_commit` 填资产提交 A，`framework_path` 填 `demo/framework`，`tree_oid` 填 `git rev-parse <A>:demo/framework` 的实测 OID，`local_patch` 为 `null`，`materialized_adapters` 保测试所需 adapter。使用 `git show <A>:demo/framework/RELEASE-MANIFEST.json` 核实际引用，沿 `load_framework_under_test`、`install_framework_under_test` 在隔离复制的模板上核框架读取同一树，保留 TEST 所定隔离差异，记录旧插件不兼容导致的阻塞。pin 单独按路径提交，与 A 同一次交回到工作分支。若在隔离分支组装，合流保留 A 的对象身份和可达性，并在工作分支复核 pin 及 `demo/framework` 树，确保交回同时含 A、配套 pin 及过渡状态。执行者登记上一套可运行组合所需的 Git 对象。合入时若相同路径出现他人在途修改，保全原件，先解决重叠再合流。
4. S02/S03 在隔离的真实旧 demo 副本上走候选自带的项目级 `/framework-init` UPDATE S1–S4 及联合迁移。记录实际 planner、批准的 adapter 选项和 S3 日志，确认现有 OpenCode、DeepSeek Harness 均实际物化，保住业务设定与 adapters。进入 S3 前检视预计写面，提前保存真旧 demo 中的知识、根文件受管区与人工区、宿主桥、配置与 adapters 的原件及哈希。项目级 UPDATE 若拒载 1.1、报告跳过或部分物化，记录失败阶段、退出码、真实 I/O、可用的 Framework 能力和失效的旧插件入口。若 UPDATE 完成但旧桥无法解析新版 loader，也记录实际打开结果。隔离副本可从记录的 Git 对象重建旧组合以重试，过渡工作分支保留已核的 A 和 pin。禁止手改桥、伪造有效根清单或放宽 loader。按上表把未通过项交给其所有者，以支持实际迁移的源码提交或已签收的正式原生路径复验。发现较新构建时重新装配、固定并复验实际受影响面。S02/S03 通过后提交 demo 配置、宿主物化及联合安装登记，在实际初次切换核 `demo/AGENTS.md` 与 `demo/CLAUDE.md` 的旧知识索引和阶段提示退出，验证保留的人工内容及知识实际送达。
5. 原生核验用候选的 `npx ts-node scripts/extension.ts verify --project-root <目标> --json` 和 `npx ts-node scripts/extension.ts inspect devops --project-root <目标> --json`。以真实 demo 上四个入口可打开、S03 适用知识进入对应生产者和独审、旧根退出及人工资产保全为组合判据，保留上表各反例。用 `python test/scripts/check_framework_drift.py --ref <含 framework/ 的本仓分发对照提交>` 留版本对照和退出码（0 同版，1 异版，2 读取失败）；两个 `3.1.0` 仍可能来自不同源码，`demo/framework` 的 pin 用前一步的 commit:path、tree 与清单核验。同步中途失败只在隔离 checkout 恢复本步写面，从资产提交和基线原件重新获得完整输入，保留失败事件和各次候选身份。过渡组合交回时记录 demo 当前可用与失效的入口，并按根维护契约 §6 登记 Framework 的实际集成身份与验证。联合迁移交回补齐成功 UPDATE 和完整运行证据。

S02 安装提示的结果句由以下分流控制，实际机读字段据正式包回执填入。可信旧桥案例须能真实打开新版才称已完成。另一合法工程的同名入口是业务维护者自有，冲突时反馈「<路径> 归属未确认，已保留。请由该入口的维护者处理冲突后重试同一 install。」安装发行身份缺失或接点未验证时报告具体缺失的身份或未通过的接点。局部 probe 文件名、证据文件组织由执行者决定。

资产接入完成条件为已验证的 Maison 构建、独立 Framework 提交及可核树身份。S01 联合切换结论绑定实际用于 S02/S03 的源码，须证明上表对应契约、本仓集成树与 demo 和 pin 同源，并交出实际 schema、路径、原生时点、错误语义及失败恢复证据。S13 才裁定整版可投放。§5 预算 G0／X0，Framework 与测试 pin 均在计量范围外。

