> [!WARNING]
> **[已废弃 · 2026-12-04 早期改造背景]** 现行完整 Story 扩展契约与问题状态唯一见 `demo/framework/docs/evolution/extension-protocol-v1.md` 与 [Maison契约与问题台账](../Maison契约与问题台账.md)。

# devops 插件适配 Maison 3.1.0 的改动需求

对象：devops（原 story）插件的开发人员。
对应版本：Maison 3.1.0（尚未发布，测试包另给）。
本文只讲插件要做什么、做到什么算完成；字段的完整定义以随附的协议文档为准。

## 1　为什么要改

已定的方向：插件只保留两块，**内网平台操作**（取单、上送、读回）和**内网信息**（业务文体、宿主知识）。入口、设计、质询、评审稿都归 Maison。

Maison 3.1.0 为此新增了两个时点，让插件在这两处被调用：

- 设计开始前，按用户点名的单号**取材**；
- 设计完成后，按用户要求**写业务稿并归档**。

另外，3.1.0 的评审稿改成了八章人读稿，质询结果移出了蓝图。现版插件有两处直接依赖旧形状，装上 3.1.0 就会坏，见第 6 节。

## 2　改完后用户怎么用

| | 现在 | 改完后 |
|---|---|---|
| 入口 | `/story init`、`/story archive` 等 | Maison 自己的入口，例如 `/component-design <蓝图ID> 用 devops 的单号 <单号> 做设计并归档`，或 Goal 入口无人值守 |
| 取材 | 模型先取 token，再调取数脚本 | Maison 前门调插件的取材脚本，模型不碰 token |
| 设计、质询、评审稿 | 插件编排并加门禁 | Maison 完成，插件不参与 |
| 业务稿 `AR/story.md` | 插件逐章流水线 | Maison 派一个只能写这一个文件的写作者，按插件提供的写作说明写 |
| 归档 | 用户走交付选择或 `/story archive` | 用户在请求里明说“归档／送审”才归档；没说就不写业务稿、不上传 |
| 归档与施工的顺序 | — | 用户要求归档并实现时，首次读回成功后才开工 |

## 3　要新接的三条绑定

清单写法（照随附样例 `design-story-example/manifest.yaml`）：

```yaml
framework_compat: ">=3.1.0"
bindings:
  fetch-source:
    at: component-design.before_source_binding@1
    kind: action
    ref: <包内取材脚本>.mjs
    enabled_by_default: true
  story-writing:
    at: component-design.after_design_completion@1
    kind: knowledge
    ref: <包内写作说明>.md
    enabled_by_default: true
  archive-story:
    at: component-design.after_design_completion@1
    kind: action
    ref: <包内归档脚本>.mjs
    document: AR/story.md
    enabled_by_default: true
```

### 3.1　取材脚本

把现有取数逻辑包成一个 `.mjs`，默认导出一个函数，收一个对象、返回一个对象（可异步）。

- **收到**：`project_root`、`plugin_id`、`locator`（用户原话里的单号，Maison 不解释）、`request_ref`、`blueprint_id`、`component_id`、`material_dir`。
- **要做**：
  - 把原始需求和辅助材料写进 `material_dir`。这个目录每次调用都是新的空目录，重试不会留下上次的文件。
  - 在同一目录写物化清单 `materialization.json`，格式见 `framework/harness/schemas/requirement-source-materialization.schema.json`。每个条目带工程相对路径 `source_ref`、原始字节摘要 `source_sha256`（`sha256:` 加 64 位十六进制）、出处和 `authority`。上游没分类的单保持 `unspecified`，不要替它定级。
- **返回**：`{status:"success", materialization, material_sources, remote_baseline:{revision, sha256}}`；辅助材料缺失时加 `missing_materials:[{kind, reason}]`，不要因为缺辅助材料整体失败。
- **注意**：`remote_baseline` 是之后归档的写前基线。不返回它，本单的归档会一直等待。

### 3.2　写作说明

由现有 `story-write.md` 和章节合同改成一份 Markdown，可链接包内模板。

- 读它的是 Maison 派出的写作者（模型）。写作者同时会读：原请求、取回的材料、蓝图 YAML、本单验收；完整设计还会读整份同版评审稿。
- 写作者只能写清单里 `document` 指向的那一个文件。
- 说明里不要依赖评审稿的标题和锚点，不要要求写作者调脚本、访问平台或读凭据。

### 3.3　归档脚本

把现有上送、备份、读回包成一个 `.mjs`，接口形式同取材脚本。

- **收到**：`project_root`、`feature_dir`、`locator`、`blueprint_id`、`component_id`、`request_file`、`design`、`document:{path, sha256}`、`baseline:{revision, sha256}`、`receipt_path`、`recover_only`。
- **正常调用要做**（按顺序）：
  1. 取远端当前版本，与 `baseline` 不同就不写，返回 `{status:"waiting", reason:"version_conflict", unlock_condition, remote_version:{revision, sha256}}`；
  2. 备份远端旧正文；
  3. 核本地 `document.path` 的摘要等于 `document.sha256`，再条件写入；
  4. 读回；
  5. 把回执写到 `receipt_path`：原样带上 `locator`、`blueprint_id`、`component_id`、`request_file`、`design`、`document`、`baseline`，再加 `readback:{revision, sha256}`；
  6. 返回 `{status:"success", receipt:<receipt_path>}`。
- **`recover_only:true` 时只查不写**：上次已写成就补回执并返回成功；确认没写返回 `reason:"not_written"`；远端被别人改过返回 `version_conflict`。
- **读回摘要必须等于本地正文摘要**：`readback.sha256` 与 `document.sha256` 不一致，Maison 不认这次归档完成。需求系统如果会改写正文（格式转换、图片处理），脚本要能还原出可比对的字节，做不到请尽早提出。

## 4　硬约束

不满足时 Maison 会拒收清单、判脚本失败，或让请求一直等待。

- 两个脚本必须是包内普通 `.mjs` 文件，不接受硬链接，不能指到包外。
- 取材和归档必须在同一个插件里；每个时点各只有一条启用的 action，归档时点另有且只有一条启用的 knowledge。
- `document` 只能在归档 action 上声明，必须是需求目录内的 `.md`，不能放在 `blueprint`、`goal-runs`、`context`、`reports`、`sources`、`change-units` 下。
- 脚本以子进程运行，工作目录是插件根，继承宿主环境变量，另有 `MAISON_EXTENSION_ROOT` 指向插件根。
- 结果由函数返回，不要自己往 stdout 打印；日志、原始异常、凭据不能进结果、材料和回执。结果不超过 64 KB。
- 失败返回 `{status:"waiting"|"failed", reason, unlock_condition}`。`reason` 是短错误码（小写字母开头，只含小写字母、数字、`_`、`-`，最长 64）；`unlock_condition` 是给人看的解除条件，不超过 500 字，不含地址和凭据。
- 摘要有两种写法，别混：物化清单条目的 `source_sha256` 带 `sha256:` 前缀；`remote_baseline`、`baseline`、`document`、`readback`、`remote_version` 里的摘要是 64 位小写十六进制，不带前缀。
- 凭据由脚本自己从宿主安全设施取。不经模型、不走命令行参数、不写用户配置。
- 单次调用最长 30 分钟，这是防挂死的兜底；用户给了更早的截止以截止为准，用户取消时进程会被直接结束。请给每次网络请求单独设超时，平台不通时尽快返回带原因的 `waiting`。
- 进程可能在写入中途被结束，所以归档必须能靠 `recover_only` 查清“写没写成”，不能重复覆盖。

## 5　要撤掉的内容

| 现有内容 | 处理 |
|---|---|
| `/story init`、`design`、`update`、`archive`、`restore` 的编排，`story_flow` 状态机，材料收件轮次，交付选择，阶段停点 | 删。入口改为 Maison 自己的入口 |
| 六阶段的 `pre_phase`、`post_check`、`pre_verifier` 共 18 条绑定，6 份规则覆盖 | 删。脚本异常不再影响 Maison 的检查结果 |
| 蓝图作者和评审钩子、独立八问、Story 读者独审，含 `hooks/shared/questioning.mjs` | 删。通用设计要求已并入 Maison 的蓝图指引 |
| 蓝图里的 `story_details` 私有块、`storyExpression`、Story 视图切换、施工期回写 `AR/story.md` | 删 |
| 通过 `framework-access.mjs` 直接加载 Maison 内部模块（现有 32 个） | 删。只用公开命令、时点和发布产物 |
| 模型读 token 再当参数传 | 删，改为脚本自取 |
| “未准入的草稿可先成文送审” | 删。归档等短设计正式绑定或完整设计准入之后 |
| 评审人对设计的反馈登记 | 删。改走 Maison 已有的 `blueprint-review-feedback@1`，经 `--feedback` 交回同版设计 |
| 项目知识、`story-knowledge` | 可留，只作可选知识（`component-design.before_discovery@1`、`feature.before_phase_work@1`），不带脚本、不阻断 |

2.0.9 里新加的“蓝图独立质询成文门、CU 派审、Plan 阶段内闭环”都在上表的删除范围内。

## 6　装上 3.1.0 现在就会坏的两处

都在 `base/hooks/shared/questioning.mjs`，随第 5 节一起删掉即可：

1. `nativeEightQuestions` 到 Maison 的工作流文档里找“回答下列八问”，3.1.0 已经没有这句，会抛错。
2. `firstReadBoundary` 靠评审稿里的 reference 锚点和“技术与追溯参考”标题切正文，3.1.0 的评审稿没有这个锚点，会降级成“首读边界未成立”。

## 7　需要内网同事提供的信息

这些只有内网能答。没有答案时，对应功能只能停在等待，不能上线。

1. **真实取数**：一份脱敏的真实取数结果和一个失败例。说明单据之间怎么关联、正文和附件有哪些字段、有没有版本标识、哪些角色有正式分类权。
2. **管理台、接口设计平台**：各一例脱敏的查询输入和结果，说明用哪种单据键关联、能读到什么、缺失时怎么表示。
3. **写入与凭据**：
   - 生产凭据怎么注入给脚本进程，怎么续期；
   - 需求系统有没有版本号或条件更新；
   - 写结果未知时去哪里查；
   - 保存后正文会不会被改写（关系到第 3.3 节的读回摘要）；
   - 真实取一张带附件的单、上送一次各要多久。

## 8　怎样算改完

在装了 Maison 3.1.0 测试包和新版插件的隔离宿主上，从宿主 Agent 的真实入口发起：

1. **只取材**：“用 devops 的单号 X 做设计”。材料和物化清单落盘，设计正常进行，没有业务稿写作，没有上传。
2. **设计并归档**：“用 devops 的单号 X 做设计并归档”。业务稿只写一次，上传一次，读回摘要与本地正文一致，回执在位。
3. **缺凭据**：取材返回带原因的等待；补上凭据后沿同一请求继续。
4. **远端被别人改过**：返回 `version_conflict`，远端零覆盖；用户确认覆盖后才写。
5. **写后断联**：续办时先查后补回执，远端只被写过一次。
6. **停用插件或用本地需求**：Maison 原流程不受影响，插件脚本零调用。
7. **秘密不外泄**：令牌不出现在模型输入、脚本结果、材料和回执里。
8. **清单干净**：没有第 5 节里要删的绑定和规则覆盖，插件不再加载 Maison 内部模块。

## 9　随本文给的材料

- 协议文档：`framework/docs/evolution/extension-protocol-v1.md`，重点看“设计单据与 Story 的脚本接口”一节。
- 适配指南：`framework/docs/operations/component-design-host-adaptation.md` 第 7 节。
- 入口说明：`framework/docs/operations/project-entry.md`，含各 Agent 平台怎样等待运行几分钟的命令。
- 样例插件 `design-story-example`：三条绑定加两个各约 50 行的脚本，自带模拟需求系统，可直接安装对照。
- Maison 3.1.0 测试包。
