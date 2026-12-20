# 升级演进记录

> 读者：执行 `/story adapt` 升级的维护模型。时机：`--apply` 末尾按块列出条目时，逐条在目标仓做完并验证。知识与对接层列晚于目标 `adapted_for` 的条目；目标没有 `adapted_for`（首次安装或从未适配）时从最早一节列起。

按扩展版本分节，每条一行、以块开头，不用子项：

| 块 | 归谁做 | 条目写什么 |
|---|---|---|
| `[知识]` | 按 `reference/knowledge-adaptation.md` 改目标知识 | 协议或约定变了什么、目标知识要改什么、怎样核 |
| `[对接层]` | 目标仓自己的 `<ext>/adapters/` | 扩展调用或读取的命令、参数、stdout、写盘落点与失败语义变了什么，怎样验证 |

跨版本升级按顺序读变更，后续版本替代的旧做法不再执行。知识写法与修复见[四类成品](knowledge-adaptation.md#四类成品的内容标准与拒收对照)，日常使用见[消费读法](../../story/reference/knowledge/protocol.md)。

## 1.9.3

本节是 1.9.3 及以前形成的知识基线，不分小版本：每条一个知识主题及它回答的问题，写法见 `reference/knowledge-topics.md` 的同名一节。目标没有这份知识时，按主题页与方法页的质量判据写一份；不适用的，交回里写明查过哪里、为什么不适用。

- [知识] 部件画像（facts）：本部件是谁、职责边界、与哪些交互方怎样交互。写法见 `knowledge-topics.md`「部件画像」。
- [知识] 工程能力（facts）：设计与编码要复用的项目已有能力在哪、怎样用。写法见 `knowledge-topics.md`「工程能力」。
- [知识] 可观测（constraints）：新增或修改业务流程时，问题定位与统计上报要尽哪些义务。写法见 `knowledge-topics.md`「可观测」。
- [知识] 安全隐私（constraints）：涉及个人数据、权限或对外暴露面时必须守的要求。写法见 `knowledge-topics.md`「安全隐私」。
- [知识] 兼容性（constraints）：改动接口、数据或版本时必须保持的兼容要求。写法见 `knowledge-topics.md`「兼容性」。
- [知识] 环境异常（constraints）：用户调整设备环境引起的异常场景要怎样处理。写法见 `knowledge-topics.md`「环境异常」。
- [知识] 性能与资源引入（constraints）：性能要守的基线，以及引入新开销时要做的评估。写法见 `knowledge-topics.md`「性能与资源引入」。
- [知识] 界面一致性（constraints）：新页面或界面改版时，不同设备形态与显示设置下要保持一致的要求。写法见 `knowledge-topics.md`「界面一致性」。
- [知识] 资源复用（constraints）：界面资源与用户可见文案何时复用、何时可以新增。写法见 `knowledge-topics.md`「资源复用」。
- [知识] 交付事项（constraints）：代码之外阻塞上线或协作、容易遗漏的交付事项。写法见 `knowledge-topics.md`「交付事项」。
- [知识] 流程编排（patterns）：业务流程多分支、各分支多步且各有失败处理时怎样组织结构；目标实际依赖并具备对应承载能力时才写。写法见 `knowledge-topics.md`「流程编排」。
- [知识] 页面交互编排（patterns）：页面内交互多、由业务结果驱动下一个交互时怎样组织结构；目标实际依赖并具备对应承载能力时才写。写法见 `knowledge-topics.md`「页面交互」。

## 1.9.4

- [对接层] 命令 `review` 退出，新增 `fetch <AR单号> <token> --project-root <工程根> --out <本单 inbox>`：只读取回这张单现在关联的 AR / SR / RR 正文与评审回稿，业务文件（`AR/design.md`、`AR/review.md`、Spec、Story、Plan）不写。三份正文写进 `--out`，文件名 `AR-design.md` / `SR-design.md` / `RR-prd.md`，与本地对应文件逐字相同的不落盘；评审回稿写 `AR/story-src/review-feedback.md`；回执写 `AR/story-src/fetched.json`，逐份记 `name`、`label`、`ticket`、`status`、`digest`、`origin`、`bytes`，`status` 取 `fetched`（取到）/ `same`（与本地相同）/ `absent`（系统上没有）/ `failed`（读取故障）之一，有 `failed` 时 `success: false` 并非零退出；stdout 返回 `{ out, fetched, failed, items }`。验证：四态各造一次，`/story update` 读得到回执、`failed` 报为失败，写入范围只有 inbox 与 `AR/story-src/` 下两个文件。

## 1.9.5

- [对接层] 入口 `story.js <init|archive|restore|fetch> <AR单号> <token> [--project-root <abs>] [--out <本单 inbox>]` 两层错误：参数错（缺命令、缺单号、缺 token、非 AR 单号、`fetch` 缺 `--out`）只写 stderr、退出码 1、stdout 不输出 JSON；命令执行出错写 `{ mode, reqNo, success: false, error }`、退出码 1；成功时 stdout 最后一行是 `{ mode, reqNo, success: true, ...命令字段 }`，日志走 stderr。验证：各造一次参数错与执行错，核 stdout 与退出码。
- [对接层] 只有 AR 开头的编号走需求系统，其余编号是本地需求，四条命令都在访问系统之前失败。验证：ISSUE、自定义名、local 开头各跑一次，都不发请求、stdout 无 JSON。
- [对接层] `archive` 覆盖系统正文前，把它备份到需求目录 `.backups/cloud/design-<时刻>.md`，返回的 `backupPath` 是相对需求目录的路径；`restore` 旧版“取 `.backups/cloud/` 最新一份写回系统”的做法已由 2.0.1 恢复准备合同（强制携带完整 `sha256`）替代。需求目录的 `.backups/local/` 归扩展，对接层不写。验证：archive 后多一份备份，restore 按准备合同恢复系统正文，本地业务文件不变；没有线上写入授权时在测试环境核。
- [对接层] 扩展不再生成取材命令：`/story update` 由模型拿 `update --action status` 返回的 `paths`（`project_root`、`inbox`）调用 `fetch`。验证：按 SKILL 的调用写法跑一次 update 取材。
- [知识] spec 与 plan 的埋点设计靠项目上报知识：目标有上报封装的，新建一份上报知识，写渠道与已有自动采集、事件身份与 SDK 映射、结果与字段、编号登记与分配；其他 facts 里讲上报渠道的内容挪进这一份。可观测规约按「定位记录、运维统计点完整、协议字段正确、编码复用与唯一、运营采集要有需求依据」五条基线义务写。验证：拿一个真实需求能写出一个指标的统计点与各字段的值。

## 1.9.6

- [知识] 每份知识的 frontmatter 写 `name`、`kind`、`applies_when`；`applies_when` 写成「什么情况下读：它回答什么」，任务包与审查据它交给读者。`knowledge/README.md` 与 `knowledge/{facts,constraints,design-patterns}/README.md` 从激活清单与目录中删去：其中目标自己加的说明并入相应知识文件。验证：只读检查（方法页「确认与交回」）PASS。
- [知识] 面标题只写 `## <面名>`，去掉 `— confirmed: …`；标着「未确认」的面改写成确定陈述：已核的写上依据位置，依据在别人手里的写明向谁取得什么。知识使用记录按面名引用。
- [知识] 上报知识按「上篇读者 spec、下篇读者 plan、coding、review」分两篇：上篇讲指标、统计点与边界，下篇讲 SDK 行为、角色与结构、怎样用与怎样判完成；指标是由事件结果算出的比率，失败原因是随上报带的字段，耗时只在时延类指标里带。

## 1.9.7

- [知识] 按[四类成品](knowledge-adaptation.md#四类成品的内容标准与拒收对照)逐份核对头部、格式与正文。按实际变化定向修复，保留原有启停与有效内容。
- [知识] 多步推导的项目方法写成 facts × halves（上篇给设计侧、下篇给实现侧）：spec 登记用了上篇的，plan 任务包附它的下篇全文，所以下篇要能单独读懂。
- [知识] 方法型知识里的必须设计项写成具名列，每一行要给具体值；原来合并在一格里的字段拆开。
- [知识] 上报知识写明同一统计点只走一个渠道：进统计的结果走统计上报，定位要用的原因、场景与关键状态写进它的描述字段，不再另报定位事件；定位事件只用于不进统计的过程点。逐结果要给的值里加上描述（固定说法加本次关键值及其来源）。可观测规约的「避免重复记录」同样写明。验证：走查一个统计点，能写出用哪个渠道、描述写什么、日志怎样记。
- [知识] spec 统计点表与 plan 埋点表的列由上报知识给出（机制自 2.0.9 起不再硬性限定「统计点」「责任方法」等固定表头列名，列集与取值来源完全由项目上报知识决定，由独立审查按知识原文核实）：上篇写设计侧埋点要哪些维度，下篇写方案埋点要哪些列与每列的取值来源。验证：按知识写出埋点设计并经独立审查核实。
- [知识] 上报知识下篇逐结果要给的值加「外码来源」：外部错误码取自哪个响应或回调，这种结果拿不到外部错误码写「无」。验证：按知识写 plan 埋点表，每行都有外码来源。
- [对接层] `fetch` 回执 `AR/story-src/fetched.json` 带取材时刻 `fetchedAt`（带时区的 ISO 8601，如 `2026-09-26T08:30:00.000Z`），扩展据它判断这一轮取过上游没有，读不出直接报错。验证：update 取材后回执有 `fetchedAt`，扩展判为本轮已取。

## 1.9.8

本版新增 Cursor 与 `.agents` 两份宿主入口，入口登记改为 target / source 对，均由 `--apply` 写入；目标没有需要人工适配的事项。

## 1.9.9

- [知识] 知识独立审查：已有知识按 `reference/knowledge-review.md` 交独立执行体审一遍——条目粒度与归类、项目事实的用途、跨文件重复、编码规范边界四个维度，问题回各自知识修正。核：`.adapt/knowledge-review.md` 的证据块对得上当前知识摘要、逐份四维结论完整，交回写明审查执行体。
- [知识] 敏感数据的必要业务使用与输出边界，按用途分面核实（业务处理、展示与观察性输出、跨重启存储、缺依据）。目标仓按自己的隐私规范回答：哪些业务身份必须以可识别形式交给哪些对端；展示与日志、事件出口在哪一处排除或脱敏；需要跨重启留存的敏感字段有哪些、保护方式与清除时机的依据是什么；现有脱敏封装对短标识的行为。核：规约条目与项目事实各有回答，没有依据的写成缺口。
- [对接层] `story.js archive` 与 `restore` 读回的系统正文（与附件）和上传内容不一致时（`verified` 不成立），stdout 写 `success: false` 与原因并非零退出，不再报成功。验证：让读回内容与上传不同各跑一次，核退出码与 JSON。
- [对接层] 归档改由核心入口 `story-build archive --feature <AR> --mcp-token <token>` 调对接层的 `archive` 协议（入口路径登记在章节合同 `system_archive_entry`），对接层的参数与回执不变，不需要改。核：用对接层的测试替身跑一次归档，回执字段齐全时登记成功。

## 2.0.0

- [知识] 知识的适用判断由蓝图设计作出：需求级 spec 与 `knowledge-use.yaml` 不再承载判断，设计把判断写进蓝图的知识应用决定，施工单位契约实体上的 `must` 与模式角色承接。目标知识里「替谁作什么判断」或读取时机写着 spec 阶段判断的，改成蓝图设计判断、plan 落实体、检视与测试核，写法见 `knowledge-topics.md` 各主题。核：知识里不再把 spec 写成判断的出处，`/extension inspect` 无报错。
- [知识] 埋点设计落在蓝图的精确明细：一条 `kind: event` 的明细按业务节点与可观察结果组织；plan 的「埋点」小节按项目上报知识给出的列集逐结果落实到契约方法（机制自 2.0.9 起退出固定列名机械匹配，不限定表头列名）。目标的上报或可观测知识若示范了 spec「埋点」一节的写法，改为指向蓝图埋点明细与 plan 埋点小节。核：知识里不再出现 spec 埋点章节作为落点。

## 2.0.1

- [知识] 设计里的知识应用改为一份知识输入身份加原生事实：蓝图 `discovery.inputs.knowledge_context` 记这一轮收到的激活知识，规约一域一条适用性事实（相关域逐条判，整域无关一条域级不涉及），模式只在出现候选信号时判；义务写在承担它的实体上的 `must: [{text, source_ref, verify}]`（`source_ref` 指 `<知识文件>#<编号>`），模式角色写 `pattern_roles: [{pattern_ref, role}]`，验收用 `knowledge_refs` 指条目，`knowledge_application` 决定、`decision_id` 与 `knowledge_rule` / `knowledge_decision_id` 退出。目标知识里示范「每条激活规约写一条决定」「每个模式都判一次」或旧字段写法的，改成上面的做法；一份规约文件就是一个域，跨域混装的条目回到各自的域。核：`/extension inspect` 无报错，知识里不再出现旧字段名。
- [对接层] 命令 `init` 退出：起单与 update 都用 `fetch <AR单号> <token> --project-root <工程根> --out <本单 inbox/fetch-<时刻>>` 取材，对接层不再写 `RR/`、`SR/`、`AR/design.md`、`detail.json`。`--out` 是本次取材批次目录，三份正文（`AR-design.md`、`SR-design.md`、`RR-prd.md`）写进它，并在它下面写 `.receipt.json`：`reqNo`、`parentNo`（SR 单号）、`rrNo`、`fetchedAt` 与逐件 `name`、`role`（AR/SR/RR）、`ticket`、`title`、`status`（fetched / same / absent / failed）、`saved`；导入按回执认来源，关联单号取不到的那一件记 `absent` 与原因。与材料索引 `AR/story-src/materials.json` 里同一来源（`system:<role>:<ticket>`）最新登记的那一版原件逐字相同的，以及 AR 正文与本地 `AR/story.md` 相同的，记 `same`、不落盘（只比最新一版：系统上改回旧内容，这一次取得的是新版本）；`AR/story-src/fetched.json` 照旧写外部当前状态。验证：对一张系统单在空需求目录取材一次，批次目录有三份正文与回执，`story_flow.py init` 后 `import_sources.py --feature <AR>` 把三份登记成各自来源的第 1 版、出当前阅读稿 `RR/prd.md`、`SR/design.md`、`AR/design.md`，批次目录里的原件留着；不改系统内容再取一次，三份都是 `same`、批次目录不留正文。
- [对接层] 归档（`archive`）交付哪几件、各取哪个本地来源，照发布前核对（`story_flow.py publish`）写进取材回执 `AR/story-src/fetched.json` 的 `delivery: {prepared_at, items: [{name, local, digest}]}`，不在对接层里固定三件；`design-review.md` 附件的本地来源是同根蓝图的原生评审投影 `blueprint/component-blueprint.review.md`（不再有 `AR/design-review.md`），按原字节上传、与 fetch 比对；上传前逐项核本地来源此刻的摘要（`sha256:` 加前 16 位十六进制）等于 `digest`，不等就一件不写并报错；回执里没有 `delivery` 就报错要求先做发布前核对。覆盖系统正文前的备份默认存 `<需求目录>/.backups/cloud/design-<时刻>.md`；目标已有约定的备份位置可以保持，只要报告需求目录内的真实相对路径。核：发布前核对之后改一个字再 archive，一件都不写；正常 archive 后三件读回一致、备份落在报告的位置。
- [对接层] 交付要求与远程恢复：`fetch` 写取材回执时带这张单在目标系统上的交付要求 `delivery_requirements: {design_reference: <true|false>}`（系统要不要设计参考附件，按目标系统的合同给；缺这个字段时发布前核报对接层缺口、不发布）。`archive` 只认晚于本次取材（`fetchedAt`）的 `delivery`；真要覆盖系统正文时，写之前先从同一份原正文 UTF-8 字节写备份并计算完整 64 位 SHA-256，写入返回后立刻在取材回执顶层记 `body_write: {target_digest, backup, backup_sha256, written_at}`（首次无旧正文时显式记 `backup: null`，无恢复目标），读回一致再补 `verified_at`，后面的附件失败不撤销它；外部已是本地这一份、跳过写入时不动它。`fetch` 重写取材回执时原样保留已有的 `body_write`。远端恢复与之后的归档登记据它找到最近一次真实覆盖前的原件——正文写了而附件没交完、还没登记归档时也一样。只返回备份路径而不记 `backup_sha256` 及关联的对接层不算适配完成。`restore` 改为只照取材回执里的恢复准备 `restore: {prepared_at, name, local, digest, sha256, external, action}` 执行：强制要求 `sha256` 为合法完整 64 位摘要（裸 64 位十六进制或单个 `sha256:` 前缀），写前一次读取备份字节核完整 `sha256` 与短摘要 `digest` 均匹配且远端正文摘要仍等于 `external`，否则一字不写并报错；`action` 为 `skip` 只读回，`write`/`authorized` 才写正文（不动附件、不再备份）；读回写进回执正文项的 status/digest/checkedAt，读回不一致记 failed（远端可能已被写过）并以非零退出。核：缺 `sha256`、非法摘要、备份换件或远端准备后被改过时 restore 零写入；远端已是目标时不重复写；写后读回不一致报失败；正文写入后附件失败，再 fetch 一次，回执里的 `body_write` 仍在。

## 2.0.4

- [知识] 工程能力（facts）：事实只陈述目标仓的现状，分清仓内已有可复用实现、仓内没有现成封装、平台或外部能力没有依据证实三种情况；没有封装时怎样设计、缺依据时登记什么属于设计作者的动作，不写进事实。目标知识要改：写成设计指令的句子改回现状陈述，按目标源码与平台文档定向修正对能力的结论。核：每条能力描述在目标源码或平台文档里有出处，没有封装的条目只陈述现状、不替平台下结论。
- [知识] 性能与资源引入（constraints）：资源与依赖引入的命中按实际落法判——本次新增的用户可见文案资源属于新增预置资源，复用已有资源或运行时外部提供的数据不算；量化给实际增量与依据，要实现或构建后才能取得的写明取得责任与时机，没有新增图片或 SDK 不等于增量为零。目标知识要改：命中条件与附注按目标工程的资源与依赖形态写，不照搬示例工程的数值。核：拿目标仓的一次新增文案、一次复用资源与一次新增依赖，各对照一遍命中与量化要求。

## 2.0.5

下面几块是待你按目标知识、对接实现判断是否受影响的主题；受影响才改，不受影响的写明查过哪里、为什么不适用。列在这里不表示目标仓已经采用，也不要求在途需求跟着迁移。

- [知识] 蓝图唯一决定：业务决定只登记在原生蓝图——需要人定的进 gap，决定方、要定什么、候选做法与本期影响写在 `owner`、`unlock_condition`；已定决定进 decision。`AR/review.md`、`AR/story-src/decisions.json`、D 编号以及范围、会议裁决关卡与逐项表态表退出，原件与有权原话仍是效力依据。目标知识把人的表态、Review 人工区、决策登记或范围/会议关卡写成决定出处、审批步骤或运行要求的：先回目标规约与原话看那段里有没有这个仓真实的业务审批、权限或验收要求，核得上的保留原文并从目标仓取证；只删掉混进目标知识的 Extension 阶段、路径或已撤载体那一段运行说明，当前做法由已安装机制给出，不换一种写法把阶段与路径再写回知识。核：知识不再把这些退出载体写成决定来源，也不因载体退出要求目标仓删掉真实业务审批、权限或验收；拿一条真实需求按知识走，决定落在 gap 或 decision，依据可追到原件或原话。
- [知识] Story 评审回流：评审人对 Story 批注、直接修改或追加；系统单的交付回流件、评审回稿与历史附件由取材收进 `inbox/review/<取材批次>/`（该批次有自己的回执），本地评审意见与改稿也放这里，材料导入不读它；update 逐处归类为意见、事实补充、建议或授权裁决，保原话与采纳/新议题/不采纳的去向，涉及共同设计的按原生反馈回蓝图。目标知识把 review.md 人工区或逐项勾选表写成评审入口的：先核目标规约里有没有这个仓真实的送审、签署或评审通过要求，能证实的保留；只删掉混进目标知识的 Extension 阶段、路径或已撤载体那一段运行说明（取回落点与 update 的归类由已安装机制给出），不要求目标仓按知识再记一遍 Extension 的操作。核：知识不再要求评审人在 review.md 表态或逐项勾选，也不要求删掉目标仓真实的送审与审批要求；一次真实回流在 update 的原件清单与 update-notes 里找得到原话与处理去向。
- [知识] 原话与知识验收责任：人的答复只在有明确原话依据且回答者有权时才算授权，片段命中、模型映射或选项解释不批准附带内容；规约的共同验收在蓝图设计时形成——义务写在承担它的实体上，验收与义务同源、可观察，由实际承担者取得，施工单位的 spec 复用或按本责深化，Plan 不另造验收。目标知识把「spec 阶段判断/登记验收」或「模型选中一项即人已确认」写成做法的：先核目标规约里这个仓真实的验收、审批与权限要求，能证实的保留；只删掉混进目标知识的 Extension 阶段分工、路径或已撤载体那一段（共同验收在蓝图设计形成、CU 承接由已安装机制给出），不要求目标仓把真实验收改成 Extension 的阶段做法，另按原话核授权。核：知识不再把 spec 写成共同知识判断的出处，也不要求删掉目标仓真实的验收与审批要求；拿一条规约在蓝图找得到承担对象与可观察验收，实际 CU 能取得同源验收。
- [对接层] 交付回流的取材落点与写前保护：`fetch` 在系统上已发布过 Story（`AR/story-src/story-flow.json` 的 `archived` 与 `.backups/published/story.md` 双证成立）或旧 `AR/story-src/fetched.json` 的 `body_write` 表明正文已真实覆盖且尚未登记恢复（部分发布）时，把系统上的本单正文作为被改交付件，连同评审回稿与历史评审附件写进 `inbox/review/<同一取材批次>/`，该批次另写 `.receipt.json`（逐件给系统身份、来源与摘要）；总回执记 `delivery_return: true` 与 `review_out`，返回对象同名字段是这一批的路径。写前须严格读取已有 `story-flow.json` 与 `fetched.json`：首次无回执属正常，但任一已有 JSON 不可读、发布双证冲突（有 `archived` 无发布备份或反之）或 `body_write` 字段残缺/损坏（须含合法 `target_digest`、`written_at` 与本需求 `.backups/cloud/` 备份区内的现存普通备份文件相对路径，或首次无旧正文时的显式 `null`）时，须在改写总/批次回执与本次文件前报错并保留原件、指回既有归档/恢复责任，不得降级为首次 `role: AR` 或覆盖旧回执里的 `body_write`。仅当未发布且无未恢复正文覆盖时，本单正文作 AR 材料走取材批次。`archive` 只照发布前核对写下的 `delivery` 逐件上传，不再有 review.md 附件；硬编码交付件、或把评审回稿与评审附件仍写回 `AR/story-src/` 的实现按这两条改。核：对未发布、已发布、契约损坏、备份缺失、坏回执、部分发布及恢复后再取七种状态分别运行 `fetch` 与下游 `import`/`update`，核前后文件 SHA、角色与落盘目录。

本版流程契约升到 7。旧版（schema 6）的 `AR/story-src/story-flow.json` 由本版脚本明确拒绝接续：按旧版收口就留在原版，要用本版就为新需求另跑 `/story init`；原件、历史使用记录与已有需求目录都不改写。adapt 只安装机制、知识与对接层，不盘点、不迁移在途需求；更早的主题按历史保留。

## 2.0.7

- [对接层] 需求系统脚本组迁入 `<ext>/adapters/scripts/`（固定入口 `story.js`、`token.js` 及同组相对依赖 `fetch.js`、`archive.js`、`restore.js`、`mcp.js`、`dirs.js`），退出 `<ext>/adapters/` 根下平铺调用；`dirs.js` 须按 `--project-root` 或向上查找 `framework.config.json` 定工程根，退出按目录层级猜根的回退。`/story feedback` 可选读取 `<ext>/adapters/skills/feedback/SKILL.md`（归环境拥有者，缺件不阻塞适配与其他命令）。核：从新路径跑 `token.js` 与 `story.js fetch/archive/restore`，核工程根定位、相对依赖与无反馈 Skill 时提示结束。

## 2.0.9

- [知识] 埋点逐结果落地的列集完全由项目知识决定：机制已退出对蓝图埋点明细定义段/「统计点」表头及 `plan.md` 固定两列（「统计点」「责任方法」）的机械校验，改为按原生 `evidence_refs` 核归属并将蓝图明细原文、`plan.md`「埋点」小节、契约方法说明与验收并列交独立审查。目标上报知识里若仍写着「机制只认统计点/责任方法两列」等旧说明，可按项目实际列集清理。核：`/story adapt --scan` 读取本条后，目标知识不再依赖机制固定列名，等义表头与一方法多结果均可由独立审查核对。
- [对接层] 发布/恢复回执与交付回流检查改为消费单一 `schema: 1` 文件 `AR/story-src/publish.json` 与 `AR/story-src/publish-history/*.json`（不再读写 `story-flow.json` / 顶层 `body_write` / `delivery`）。`fetch` 按 `publish.json` 与 `publish-history/` 中同单同件的实际操作先后判定正文归属与 `.backups/published/story.md` 投影义务（以已读回的正文恢复为界，界后无新归档正文 PUT 或读回时按恢复后取材且较旧归档的投影义务结束；界后有新归档正文 PUT 或读回则按交付回流并核对整组投影）；`archive` 按 `archive.items` 逐件核实此刻远端实际内容与 `expected_remote_sha256`，仅在 `mode: "verify_readback"` 时跳过重复写入并实时读回校验，写前备份记入 `item.before`，写入与读回分别记录 `written_at` / `readback` / `error`；`restore` 按 `restore.items['AR-design.md']` 核 `backup.sha256` 与 `observed_remote_sha256` 还原并读回确认。核：用真实部分失败（正文成功、附件失败）、远端被修改后重试触发冲突、恢复后二次准备与再取材、再归档与按批次 `restore` 验证全链及错误码。

## 2.0.10-rc.1

旧版本提到的阶段、知识登记字段和单独实施表只用于辨认历史内容。保留有效的业务约束、编号和例外，按[四类成品](knowledge-adaptation.md#四类成品的内容标准与拒收对照)核正文。工程作者沿正式设计或原委托落实，不把历史操作说明写回目标知识。

- [知识] 插件清单切换至 Maison 3.1 原生时点并按用途分离自检（`general / local_story / archive / policy`），退出旧阶段叠加规则（`provides.phase_rules_overlays` 及 `base/rules/*-rules.overlay.yaml`）与旧阶段绑定；`--apply` 不再改写目标根 `.gitignore`，仅维护 `devops/.adapt/.gitignore`；目标仓 `devops/knowledge/manifest.yaml` 中的人工修订、已停用条目与知识正文零覆盖保留。核：原生 `extension.ts install` 与 `entries.mjs --action check` 无 schema/binding 错误且无旧 overlay 残留，人工改动与停用条目原样保留。
- [对接层] 保留目标仓脚本。只取件使用 `story.js fetch <单号> <凭据> --project-root <根> --batch-dir <目录>`，所有写入含评审回流都限本批。更新仍用原 `--out`。批次回件给 mode、reqNo、out、parentNo、rrNo、items。每件给 name、ticket、role、status，实得件给批内 saved 和完整 sha256，same 给需求目录下可核旧件的 saved 和本次渠道摘要。回流件标 review。来源明示才传 authority、source_kind 及对应字节的 revision。无版本不签基线。升级后用实际批次核写集和读回，旧脚本不支持时先由目标仓补齐。
- [对接层] 退出 `.backups/published/story.md` 第二份发布副本准入要求（存量旧件保留供追证，不再要求新建或补造）：`fetch` 仅凭 `AR/story-src/publish.json` 与 `publish-history/*.json` 推导交付回流与恢复界；`archive` 按本次已授权附件集合逐件以二进制无损读写、备份并读回，并支持非默认业务根（`featureRoot`）与远端受管范围组合摘要（`SHA256(stableStringify([docSha, attachments]))`）。核：归档 A→B 后不补 `.backups/published/story.md` 直接重跑 `fetch` 能识别回流，恢复 A 后再次 `fetch` 不再沿用旧回流标记。
