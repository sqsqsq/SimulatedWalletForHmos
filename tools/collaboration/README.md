# 跨宿主协作与收件

**两位设计者先看[哪些工作交给助手](#哪些工作交给助手)。** 已有任务时先找同版回件。默认不启动 Codex 或 Antigravity 原生子代理，例外须用户当次明确批准。DSH 受阻时只暂停依赖它的判断，继续已授权的其他工作。

先按[项目契约](../../AGENTS.md#1-工作入口与所有权)核工程、角色与本次写权。本手册只给维护者使用。

**先核原会话。** 同名会话可能属于不同工程、分支或工作树。核本次目标、受托人、工程根、授权、已有消息和最后交回。能打开窗口、请求已入队、原会话已收到、对方已完成，是四个不同的结果。

## 哪些工作交给助手

**复杂任务先分出能独立拿回结果的工作，再开始大范围阅读。** Astra 和 Carbon 都直接使用 DSH。先明确要作的决定、涉及的版本和同伴已查过的范围。能独立查清的部分，从查找原件到提出结论一起交给助手。两位设计者同时做需要亲自判断的部分。

| 何时开始 | 可以直接交 DSH 的完整工作 | 设计者接回后做什么 |
|---|---|---|
| 收到诉求、准备澄清 | 还原原话、举例与历次裁定，沿产品入口追到首次分歧，区分事实、推断和需要人定的取舍 | 复核关键原话，合并真有分歧的问题。技术事实先查清，不让用户代查 |
| 定规格、选方案 | 查公开协议、已有命令、原生产物和真实调用，比较复用、删除及最小改造。另一位助手从反面寻找合法替代或失败场景 | 亲核能推翻方案的接口、写权和接收结果，决定由哪一层负责。跨设计者分歧按[共同设计](#两位设计者如何交接)解决 |
| 写实施方案、处理质疑 | 拟文件职责、调用顺序、删留对照、受影响出口和首验场景。让没看过讨论的助手只拿拟交稿试读，指出第一处需要猜的参数 | 主笔确认接口和失败续办，回写唯一生效位置。开发、测试实现和提交仍交获准执行者 |
| 排障与阅读长记录 | 按候选重建时间线，核生产者、接收者、异常与正常对照。独立核实缺证究竟是未启动、漏采、合法跳过还是确实受阻 | 核最早失效处和原始回件，决定改实现、改装置或撤销误判。没有新授权不补跑 |
| 交回与复评 | 对账提交、源与实装，按角色查签发、实际输入、产物、人改和相邻功能。另一路从原始目标找四方共同漏项，或检查断言是否自证 | 独立定预期，核阻塞证据及修正后会否破坏合法路径，决定放行范围。复评只追受影响的旧结论 |
| 整理资料、协作和发布前 | 草拟说明、图表文字、反例、上游咨询和回复，盲查链接、术语、不同入口是否矛盾。按实际反馈标注哪些承诺仍未证 | 核公开范围、最终措辞和授权。对外动作、最终设计、签收与发布决策不能委托助手代办 |

**选通道取决于谁来找证据。** 原件位置已知、需要并行交叉分析，走[ACP 摘录](#直接使用仓内工具)。需要沿多个文件自行检索且允许读取时，优先用[headless 只读](#headless-单次任务)或指定的 DSH 桌面调查会话。不能委托的资料留在原处。若有不涉及该资料的独立问题，只传这个问题。授权某个模型不等于可以外传内网材料、日志或凭据。

**把模型用在不同判断上。** 例如调查应否请求上游支持，可让 Flash 沿实际调用找公开结果，Qwen 比较由谁负责，GLM 用换版、撤回或未签收推翻候选方案，MiniMax 以陌生接手者身份试读交接稿。一个助手可以把同一条链查到底。互不依赖的问题并行查。有分歧时再定向补证。短问题、同版同用途已有可信回件、选料比直接核查更费时的工作由设计者直接办。不给派发数量或订阅用量定指标。

**只把改变决定的内容带回主会话。** 派发时说明原问题、版本、可用资料、允许动作和要判别的结果。接回时先看结论、原件位置、最强反例和缺证。把输入与回件成对放在双方能访问的本轮工作目录，注明版本、来源和覆盖范围，草稿与长对照留在文件里。同伴拿路径就能核关键原件，前提没变就直接复用。要独立反证时先不给对方结论。证据矛盾时只补缺失的调用方、生产方或特例，不转发整份对话，不靠多数投票裁定。

## 先选工作，再选模型

以下助手分工只管维护协作。调查旧案、质疑设计和阅读已有稿不产生消费实验证据。若要让模型按插件实际取材、写稿、看图、审读、改稿或收尾来验证能力，任何宿主的派发人都先按[统一实跑基准](../../test/TEST.md#flash-evidence)选 DSH DeepSeek V4.1 Flash。不得把助手默认型号、同名其他快照、父会话身份或桌面显示当作受测角色的执行证明。

| 要做什么 | 如何选择 | 拿到什么才算完成 |
|---|---|---|
| 研究设计，独立复核 | Codex 的 Astra 与 AntiGravity 的 Carbon 是共同设计者。按授权与额度分主笔和复核，分别核实实际原件和最强反例 | 同一版本的事实、分歧、取舍和可复验结论 |
| 调查、对照或反证 | 按[可用组合](#本机四个优先使用的-dsh-助手)和材料许可选择。原生子代理的当次例外以用户明确授权为准，仍须符合宿主选型规则 | 原件位置、交付物与独立判断。委托独审不含返修 |
| 开发、测试实现、返修 | 由获准的 Neon 在指定工程与会话执行，档位按[维护契约](../../AGENTS.md#开始工作)。两位设计者和 DSH 助手不接管开发。历史例外按当时范围留证 | 交回、实际提交及接收方能取得的文件和证据 |

这里的四个组合用于从外部发起调查。DSH 会话内部能否再委派，按该会话的宿主约定和本次授权判断。被测模型另按测试配置选择。

只有显式启用 Loop、双方已合法绑定且具备实际投递能力时，才按 Loop 的行动权和步骤登记接续。普通协作在原工程、原会话查收结果。不能因自动通道缺席就换人。

### 两位设计者如何交接

**先分清是共同设计，还是请人核实一件事。** Astra 与 Carbon 都是设计者。任何一方都可以发起问题、主持讨论、拟定完整方案、独立复审或提议放弃原路线。发起会话的人负责让工作继续，不因此取得对方方案的默认裁决权。邀请同伴时随原问题交本页位置、已派范围、版本与可复用的回件路径。对方可以自己派助手补查，优先覆盖另一条使用路径或推翻已有假设。除非要做明确的独立对照，双方不重复派同一份调查。

- **第一次讨论先交原问题。** 给出用户要获得的结果、明确取舍、真实权限、工程与可用原件，区分事实、猜想和示例。已有方案可供查阅，标明哪些仍可推翻。需要独立发现时先分别形成判断，再交换草案。不要把自己的拆分、候选答案、目录、反例数或字数上限作为对方思考的边界。
- **允许改变问题。** 对方发现原假设不成立、另有人受影响或有更简单路径时，先核它会改变什么决定。可以让提出者主笔替代方案。谁主笔由材料掌握和问题所需决定，另一方在同一版本上独立检视。只约定写入归属，防止双方同时覆盖同一份稿。
- **谈分歧时讲后果。** 双方用相同委托、权限、成本和验收条件比较。各自指出什么证据能推翻自己的判断，回到原件或真实接收路径求证。支持、反对和未证都能写入当前方案或评审，保留最终选择与被舍弃方案的理由。影响用户取舍又无法自行核实的分歧，集中交用户裁定。小事不强求两轮或一致投票。
- **只对真正改变设计的地方再讨论。** 涉及能力取舍、权限或验收的异议，要把依据、影响与替代办法送回原线程，继续讨论直至双方认可同一做法，或留下确需用户决定的分歧。现有接口做不到时，比较改变接口、请求上游支持与本地替代的效果。主笔单方写入文档或对方未回复，都不能记作共识。重复核对、计数、找出处交 DSH。不需要再发“请赞同”或用预定数量的反例证明讨论完成。共同认可不能替代用户授权或实际验证。

例如，可以直接问对方：“用户要在不打开仓库的情况下判断一项软件需求可否交付。历次成品在这里，你认为我们把什么问题定义错了？你会怎样设计？” 如果对方认为丢失发生在原始设计形成前，就沿那个判断核实，不能要求它只在写作页里找补救办法。

**收件只约定传递方式。** 桌面标记用于辨认会话，不规定正文结构。长稿可保存在双方可读的本轮目录，读实物和依据，不以短答代替。核实际工程、分支、在途修改和允许动作。父会话仍在等调查，不能登记最终交回。在原有工作稿或交回中简记 DSH 查了什么、回件位置、采用或纠正了哪些判断。会话号与型号留在原回件，不另抄一份。不能假设某个会话结束后另一端自动唤醒。禁止传递内网材料、个人凭据、无关会话与私有思考。

## 本机四个优先使用的 DSH 助手

按需要完成的思考来分配。表里的强度指工作难度。本机 ACP 分别选中这四个型号后，`session/set_config_option` 回显都未提供 `reasoning_effort`。不要声称设置了 High 或 Max。上下文标称容量不保证读懂长材料。以下按任务分工使用，不作模型间能力等价或排名承诺。

| 助手与 ACP 参数 | 思考强度和使用场景 | 需要交出的证据 |
|---|---|---|
| 百炼 DeepSeek V4.1 Flash 1214 · `bailian deepseek-v4.1-flash-1214` | 轻量至中等。高频定向取证、跨文件比对、默认入口与分支追踪、独立计数、版本定位 | 原件位置、调用顺序、分歧与未查范围。涉及多方语义冲突时把证据交给另一组 |
| 火山 MiniMax M4 · `volcengine MiniMax-M4` | 中等至深入。长材料归并、陌生读者盲审、正文图表与状态对照、跨章节找遗漏和误判 | 读者会采取的动作、证据原句、受影响章节和合法对照。盲审先读被审件，避免先看作者答案 |
| 火山 GLM5.4 · `volcengine zhipu/glm-5.4` | 深入反证。检查权限、并发、回执、断联续办、恢复、版本失效，以及多个条件同时变化的最短失败路径 | 争议条件、第一次错误决定、可观察后果、合法分支和最小修正 |
| 火山 Qwen4-Max · `volcengine qwen4-max` | 深入综合。跨模块设计、历史归因、多方案取舍、迁移顺序与退化影响 | 备选设计的相同评价维度、保留和退出职责、实际接口、限制和能推翻选择的反例 |

## 用 DSH 并行取证

并行调查由设计者直接启动独立 DSH 会话。用 `dsh --version` 与实际 profile 帮助核当前能力。本机在 `0.3.0-rc.4` 验过不同型号的 ACP 并行回件，以及 headless 从指定文件集自主检索、读取和返回证据。外部指定的四个会话与 DSH 内部子代理是两种选择，前者不能证明后者可用。

### 直接使用仓内工具

在仓库根目录用 Python 3 和可用的 `dsh`。每个 ACP 进程只接一个明确授权的摘录，从 UTF-8 标准输入读取，独立任务由调用端并行启动。下面示例读取预先选定的原文，保留版本、原路径和定位。派发前抽看每段首尾，确认行号属于对应文件，标题下实际有内容。需要同时追几个调用者时用 headless 自查，别把整份仓库或上轮结论塞进摘录。

```powershell
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
'用户要求仅取件。若随后仍开始写稿，最早要核哪个入口？' |
    python -X utf8 tools/collaboration/dsh-acp.py bailian deepseek-v4.1-flash-1214 '【取件核对-本轮序号】'
```

[dsh-acp.py](dsh-acp.py) 单次读取一组相关问题和原文摘录。选型按上表同时传供应商与模型。脚本把选型和会话发到标准错误，只把匹配的终答 JSON 写到标准输出。两位设计者都可在独立进程中并行调用。把标准输出重定向到各自的本地文件，避免大段回显占据主会话。以下示例要求本轮目录已存在、输入已核准、结果路径未使用。Windows PowerShell 5.1 的 `>` 默认写 UTF-16LE，两种宿主都显式给输入输出指定 UTF-8。

```powershell
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$work = 'output/scratch/<本次目录>'
$answer = Join-Path $work '核源-01.json'
if (Test-Path -LiteralPath $answer) { throw '先检查上次结果' }
Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $work '核源-01.md') |
    python -X utf8 tools/collaboration/dsh-acp.py volcengine zhipu/glm-5.4 '【核源-01】' |
    Set-Content -LiteralPath $answer -Encoding UTF8 -ErrorAction Stop
if ($LASTEXITCODE -ne 0) { throw '按标准错误中的会话核原调用，勿重发' }
$receipt = Get-Content -Raw -Encoding utf8 -LiteralPath $answer | ConvertFrom-Json
$receipt.session
$receipt.answer.Substring(0, [Math]::Min(180, $receipt.answer.Length))
```

空文件也可能是重定向刚开始。先等进程结束，再核该会话的终答，不能只看文件出现。摘录模式拒绝工具和递归委派。多路任务直接开多个独立 ACP 会话。DSH 内部再派还要符合其自身规则、用户授权与项目允许型号的交集。没有可核组合就从设计者侧并行启动独立会话。不能把其他 Flash 快照当成已经选中 1214。

该工具适合只读摘录讨论，不授权模型查仓。客户端不提供文件和终端能力，拒绝权限请求，观察到工具调用即不签收。超时参数 `--timeout` 按秒计，默认 300。中断或返回非零先核原会话，不自动再发。终答匹配只能证明收到了答复，仍要对照原件。

### ACP 的选型与接回

本机 ACP 配置在 `%USERPROFILE%\.dsh\profiles\acp\cordis.patch.yml`。模型目录由 desktop 的 `llm-pi-ai.config.providers` 提供。

| 在核什么 | 本机经验 |
|---|---|
| 主会话默认值 | `agent-default-model` 与 `acp` 各有默认值。两处都从 desktop 的 `agent-default-model.config` 取供应商和型号。只改第一处时实际 `session/new` 仍选了独立账号 |
| 内部子代理 | 核 `tool-subagent.config.modelSelection` 和 desktop 的 `subagent-model-selection-settings`。后者原来不在 ACP 配置内，需要以 `insert` 装入 |
| 允许范围 | 主会话的自定义目录与内部子代理白名单分开核。当前可用项以实际会话为准。不要复制桌面权限、界面插件和凭据 |

本机一次性同步的目录和子代理名单与调查分工不同。desktop 改动后，重新比对上述配置与新会话回显。只在本机筛选配置字段，不转发整份 dump。显式选择上表组合，不能从显示名、默认账号或过往型号推断。

[脚本](dsh-acp.py)保留实测协议。`session/new` 返回分组型号，`session/set_config_option` 选定，`session/prompt` 按请求号和会话收件。

只拼本次 `agent_message_chunk`，核 `end_turn`、本次标记和非空答复。临时只读配置不会更改共享默认值。空目录不等于物理隔离。

### headless 单次任务

**需要助手自己检索文件时优先用这条路径。** 先核资料可委托。敏感范围不明时，在本轮工作目录单独放可共享的最小资料集，保留来源和版本。不要复制凭据、整份配置、含无关人的日志或整个工作区。工作目录便于限定任务，不是保密沙箱。仅允许分析摘录时用 ACP。

本机 `0.3.0-rc.4` 的 headless 支持只读模式，不能假设它和 ACP、desktop 默认用同一模型。先用 `dsh --profile headless --help` 核参数，按需用临时 `--patch` 只覆盖本进程的 `agent-default-model`。例如用百炼 Flash 1214 做静态调查时，可在材料目录外的本轮目录放以下 `flash.yml`。其他获准组合见[选型表](#本机四个优先使用的-dsh-助手)。

```yaml
- id: agent-default-model
  name: '@deepseek-ai/dsh-agent-default-model'
  config:
    provider: bailian
    model: deepseek-v4.1-flash-1214
```

从仓根运行。下例假定本次目录中已有授权的 `inputs`、提问文件 `question.md` 和临时选型文件。提问交清所需结果、对象版本、允许读取的目录，说明禁止改写、外发、执行被查程序和递归派工。要求直接给关键原件定位和未查范围。

```powershell
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$work = (Resolve-Path -LiteralPath 'output/scratch/<本次目录>').Path
$overlay = Join-Path $work 'flash.yml'
$answer = Join-Path $work 'read-01.jsonl'
if (Test-Path -LiteralPath $answer) { throw '先核实已有回件' }
$question = Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $work 'question.md')
Push-Location -LiteralPath (Join-Path $work 'inputs')
try {
    $model = dsh --profile headless --patch $overlay --dump-config |
        Select-String '^- id: agent-default-model$' -Context 0,4
    $selected = $model.Context.PostContext | Where-Object { $_ -match '^    (provider|model):' }
    if ($selected -notcontains '    provider: bailian' -or
        $selected -notcontains '    model: deepseek-v4.1-flash-1214') { throw '未核到指定配置' }
    $question | dsh --profile headless --patch $overlay --json --permission-mode read-only --approval-policy never - |
        Set-Content -LiteralPath $answer -Encoding UTF8 -ErrorAction Stop
    if ($LASTEXITCODE -ne 0) { throw '先查本次会话，勿重复投递' }
} finally { Pop-Location }
$events = Get-Content -Encoding utf8 -LiteralPath $answer |
    ForEach-Object { $_ | ConvertFrom-Json } |
    Where-Object { $_.type -in 'session','final' }
if ($events.Count -ne 2 -or !$events[0].sessionId -or
    $events[1].reason.kind -ne 'completed' -or !$events[1].text) { throw '尚无完整交回' }
$events[0].sessionId
$events[1].text
```

先等进程退出再解析，写到一半的 JSON 行不能判为失败。一个任务用一个未占用的输出文件。首次使用或调查受阻时再查该会话实际读取的文件和工具状态，确认读取成功、没有越界。只取必要结果，不将原始事件流、完整配置或思考片段带回对话。配置只证明选型意图。要核 ACP 选型用会话回显，证明产品消费行为仍须单独获准并按 TEST 核实际执行。

## 打开窗口与发送

1. **启动。** 读当前可用的 `computer-use` 技能。按它的 Initialize 在持久 Node REPL 里加载该插件安装目录下的 `scripts/computer-use-client.mjs`，调用 `setupComputerUseRuntime({globals: globalThis})`。

   首次操作前读 `sky.documentation("guidance")` 和 `sky.documentation("confirmations")`，接口不清再读 `api`。版本目录不能写死。内核因空闲重置会使本次代码未执行，重新初始化后重新选窗口。
2. **选择。** `sky.list_apps()` 或 `sky.list_windows()` 返回当前对象。只查看目标应用。按应用、工程和目标会话唯一匹配，使用返回的对象取得窗口并读取状态。不要沿用历史窗口句柄、元素号或截图坐标。窗口标题缩略或会话自动命名时用工程和已发送标记复核。
3. **防串话。** 依次确认会话、项目目录、分支、实际模型、供应商、当前没有其他任务在生成。检查输入框的文字、附件和待发队列。已有用户草稿时保留原状。窗口属于同一工程不代表可以把讨论发到开发会话。用户正在操作、锁屏或出现权限弹窗时停止输入。
4. **每次只做一个动作。** 观察 → 聚焦输入框 → 重读焦点和空稿 → `sky.type_text` 写入本次完整正文 → 重读实际文字并逐字比对 → 点击当前“发送” → 重读用户气泡和本轮状态。

   每个箭头后刷新 `sky.get_window_state`，采用最新窗口对象。不能盲发回车。输入或点击超时先查原消息，不能重发。
5. **接回。** 保留本次标记、会话、模型和消息身份。只取目标消息之后的正式答复，检查要求的实际子项是否完整。在原工作稿或交回里记已收到和未完成项，不另造调度状态。

### 两个应用的定位差异

| 检查点 | DSH | AntiGravity |
|---|---|---|
| 原会话线索 | “项目DevOps架构文档梳理与评审”，核工程 SimulatedWalletForHmos | “Maison 插件 DevOps 方案挑战”，核项目和既有标记。若当前是另一位审查者或 Neon 的会话，先找到获准的讨论线程 |
| 模型 | “选择模型，当前…” → “模型与推理等级” → “模型 …” → 选项的上级供应商及选中状态。独立账号与云厂商同名模型不能混用 | 核 `Project`、`Branch` 及 `Select model, current: Gemini Carbon High`。只看到默认应用标题不够 |
| 草稿与发送 | “发消息或创建任务…”与“发送消息”。空文本有时带换行。输入后控件值可能延迟更新 | `Message input` 可能是 ComboBox。空白时文本范围可能返回控件名，同时应见空白占位，值为空，无附件。填入后语音按钮处变成 `Send message` |
| 在途与结束 | “停止生成”表明仍在执行。队列、父任务已派、工具有输出均不能证明子项完成 | `Cancel (Ctrl+D)` 或 `Agent working` 仍在执行。新回复可能流式出现，须等本次答复完整、停止按钮消失，再核该回复的复制或评价控件。旧回复也有这些控件 |
| 恢复 | 若为了派工切换过型号，确认当前无新任务且没有用户介入后才恢复原选择 | 优先回原讨论线程。保留原开发会话的模型、草稿和权限，不修改全局设置 |

### 确认是否已经完成

发送后先并行推进自己的设计。只需等结果时，优先等已有只读接收命令。没有可用接收命令时，保持本轮活动，在等待间隔后只读目标线程的状态。开始可隔十几秒，长时间生成改为约一分钟。状态未变不反复抓全文或截图。每次等待后重新核目标会话，当前用户指令优先。

- **DSH 桌面收件。** [wait-dsh-reply.py](wait-dsh-reply.py) 只读取本次显式指定的会话。先核对工程、会话和本次标记，确认 Python 可用 zstandard。此命令只读，不派发。格式变化或无法定位时回界面核实。
- **AntiGravity 的接收方式。** 在目标线程找到完整标记和本条用户消息，确认其后的 `Agent said` 属于本次，再读已完成的可见答复。列表父项和子项可能重复呈现同一段文字，只取一个层次，保留正式答复里的代码、表格和限制。

  不采集思考、隐藏字段或无关会话。长答复若界面折叠或虚拟滚动，展开并核头尾后才视为完整。

```powershell
# 在项目根执行。用已经在界面看见的本轮标记或消息 ID 代入，二选一。
$receiver = 'tools/collaboration/wait-dsh-reply.py'
$session = '已核实的会话目录\session.v4.jsonl.zstd'
python -X utf8 $receiver --session $session --marker '【本轮唯一标记】' --timeout 1800
python -X utf8 $receiver --session $session --message-id '本轮用户消息ID' --include-children --timeout 1800
```

接收脚本按 `source.kind=user` 的真实 `user/message` 锁定消息与 turn，只认这轮 `turn/end` 的 `reason.kind=completed` 和最后一条公开 `assistant/message`。

`agent/turn-stopping` 可能早于正式结束。`--include-children` 只核该次父请求登记的直接子项，需再比派工数量、实际子项、回答和缺答。未登记或下一轮追加的任务另核。队列、超时、歧义、中断、等待输入、完成但缺终答都不能算完成。超时继续查同一 ID。

**主动感知的实际边界。** 当前 Codex 回合可以等进程或定时回看并继续复核。等待进程被中断不等于外部任务停止。Codex 回合已结束后，这些命令不能自动唤醒它。接回时先看上一条派工的身份和最后一条正式结果，再决定是否需要新工作。

### Windows 常见故障

先按当前插件的恢复说明处理。遇到 `Windows Computer Use Sky runtime is unavailable` 时，区分插件运行时未装入与应用没开。

若技能和当前授权允许另用 Windows 辅助功能，可用 PowerShell 的 `UIAutomationClient` 读取目标窗口。不能绕过审批、锁屏、用户中断或工具拒绝，也不直接启动插件特权进程。以下是只读定位示例，不自动输入或提交。

```powershell
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$windows = @(Get-Process -Name 'DeepSeek Harness' |
    Where-Object { $_.MainWindowHandle -ne 0 -and
        $_.MainWindowTitle -eq '项目DevOps架构文档梳理与评审 — DeepSeek Harness' })
if ($windows.Count -ne 1) { throw '目标窗口不唯一或标题已变' }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($windows[0].MainWindowHandle)
$elements = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants,
    [System.Windows.Automation.Condition]::TrueCondition)
$elements | Where-Object { $_.Current.Name -match '^(选择模型，当前|停止生成|发送消息$)' } |
    ForEach-Object { $_.Current.Name }
```

最小化或刚切会话时，辅助树可能为空或滞后。恢复窗口再取新树。`ValuePattern.SetValue` 返回并不保证编辑器收到了输入。重查 `ValuePattern`、`TextPattern`、占位和发送按钮。草稿已经出现时不要再粘贴。

若必须使用系统文字输入，逐次核实前台窗口、编辑框焦点与原草稿，输入后再独立确认全文和目标。输入不完整、焦点变化或原草稿无法区分时不提交。无可靠入口就报告受阻，继续不依赖该答复的工作。

### Windows 上只收 Carbon 本轮短答

按桌面技能与本机权限选择可用方式。能读到公开文本时无需截图。长分析优先写进双方可读的文件。界面只负责核对会话、发送、接收分歧与最终立场。需要看实际画面或文本不可用时才取必要区域。

[Get-CarbonReply.ps1](Get-CarbonReply.ps1) 只读指定窗口的辅助功能文本，不操作输入框。调用前独立核对完整工程和会话。窗口标题来自当次进程，不能把显示的省略号手工补全。请求和答复使用不同的唯一开头，答复首段用普通文本。按实际窗口标题和标记代入。

```powershell
$target = @(Get-Process -Name Antigravity | Where-Object {
    $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -like 'Maison 插件 DevOps 方案挑战*'
})
if ($target.Count -ne 1) { throw '请先核对目标窗口' }
./tools/collaboration/Get-CarbonReply.ps1 -WindowTitle $target[0].MainWindowTitle -Project SimulatedWalletForHmos -Marker '【共同设计 C31】' -ReplyMarker '【C31完成】' -WaitSeconds 180
```

脚本只返回本轮匹配的首段片段或等待状态。若提示未见唯一答复，先核助手进程是否仍在运行，再核回件是否齐全。界面上的阶段性发言不能证明调查已结束。父会话等子项、窗口换线程、输入框有草稿、缺少标记和已完结须分别判断。窗口状态和型号选择器只供定位，不证明子任务身份。看不到完整轮次、答复被拆成多个控件或原文未按标记开头时，回原线程核实，不自动补发。复核时读实际文件，必要时查后续公开段落。

## 收到意见后

先核本次身份和实物。助手说“没找到”时，查它读了哪些原件。例如只读命令入口可能漏掉生成结果的函数。补查只交仍可能改变结论的部分，保留原答与更正依据，新输入和回件另存。同一次请求状态不明先查原调用。按已有委托处理。收件本身不授予改码、真实 CLI、发布或对外发送权限。
