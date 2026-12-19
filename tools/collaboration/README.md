# 跨宿主协作与收件

**Astra 和 Carbon 都先读本节再派工。默认不开 Codex 或 AntiGravity 的原生子代理。** 包括 Research、Explore、审稿、后台任务和 Flash 档。当前两位设计者各自承担研究、设计和裁定，需分工时直接调用下列四个 DSH 助手。只有用户明确批准当次原生子代理例外时才可改用。DSH 无法使用就报具体缺口并继续可独立完成的部分，不静默改用 GPT 或 Gemini。

这是维护者的操作手册。只在调查、讨论、交回和独立检视时打开，不装入 DevOps 插件，不发送给需求消费模型。用户当前授权、[项目契约](../../AGENTS.md)和本机模型列表优先。下文的会话名是本机定位线索，不是授权凭据。

## 先选工作，再选模型

| 工作 | 负责者 | 怎么交接 |
|---|---|---|
| 研究、设计、质疑与裁定 | Codex 的 Astra 与 AntiGravity 的 Gemini Carbon 是共同设计者 | 任一人可提出设计、调用 DSH、主笔和否决。另一人独立找反例。按本次额度与工作负荷分配研究量，按实际证据解决分歧 |
| 取证、跨材料分析、反例与独立检视 | 上述两位设计者共用的 DSH 助手 | 按当前供应商、模型和可交材料选型。复杂任务连同前因、接收者、反例和核查范围一起交。允许并行处理多个独立问题。独审不附主笔的结论 |
| 具体需求开发、测试、返修与提交 | 获准的 AntiGravity Neon（High） | 只在用户授权的工程与会话内实施。两位设计者和调查助手都不接管开发 |

### 两位设计者如何交接

1. **从任一端发起。** 核工作目录、分支、基线提交和未提交修改。给出一组相互关联的问题、原始资料路径、可写位置、不得触及的范围、任务唯一标记和交付方式。一次分配完整研究主题，例如同时查材料入口、消费方、遗漏原因、替代实现和反例。不要逐句转发聊天记录。
2. **Carbon 侧。** 直接在已授权工程按路径读原件。用下方同一命令并行调用 DSH，每路使用表中的供应商与型号。长研究写入约定的 `output/scratch/<本次目录>/`，公开终答以约定的答复标记开头，只报路径、影响设计的阻塞、分歧和未查范围。父会话等待时不交终审。Carbon 独立复核 Astra 的修订时要看实际差异，并明确认可与保留意见。
3. **Astra 侧。** 先收短答，按路径打开真正改变设计的证据与分歧，亲核第一次决定和最后接收者。把修订写回已有设计真源，交对方复核同一版本。本机没有面向 Carbon 的 Codex 收件接口时，Carbon 直接把本轮结果写回共享目录，由正在运行的 Astra 会话接回。不得假定聊天结束后能自动唤醒对方。
4. **两端对称。** 一人主笔某份文件时另一人只读检视，双方可以互换。证据不足就指出还差哪次接收或哪份原件。分别给设计是否可执行、宿主是否已接通、实跑是否证明达标三个结论。不能用双方同意替代运行证据。

只有授权给相应供应商的外网材料才能跨宿主传递。内网材料、凭据、非公开思考、无关会话不外发。报告保留实际子项和结果位置即可，不复制整段过程。

## 本机四个优先使用的 DSH 助手

按需要完成的思考来分配。表里的强度指工作难度。本机 ACP 分别选中这四个型号后，`session/set_config_option` 回显都未提供 `reasoning_effort`。不要声称设置了 High 或 Max。上下文标称容量不保证读懂长材料。以下按任务分工使用，不作模型间能力等价或排名承诺。

| 助手与 ACP 参数 | 思考强度和使用场景 | 需要交出的证据 |
|---|---|---|
| 百炼 DeepSeek V4.1 Flash 1214 · `bailian deepseek-v4.1-flash-1214` | 轻量至中等。高频定向取证、跨文件比对、默认入口与分支追踪、独立计数、版本定位 | 原件位置、调用顺序、分歧与未查范围。涉及多方语义冲突时把证据交给另一组 |
| 火山 MiniMax M4 · `volcengine MiniMax-M4` | 中等至深入。长材料归并、陌生读者盲审、正文图表与状态对照、跨章节找遗漏和误判 | 读者会采取的动作、证据原句、受影响章节和合法对照。盲审先读被审件，避免先看作者答案 |
| 火山 GLM5.4 · `volcengine zhipu/glm-5.4` | 深入反证。检查权限、并发、回执、断联续办、恢复、版本失效，以及多个条件同时变化的最短失败路径 | 争议条件、第一次错误决定、可观察后果、合法分支和最小修正 |
| 火山 Qwen4-Max · `volcengine qwen4-max` | 深入综合。跨模块设计、历史归因、多方案取舍、迁移顺序与退化影响 | 备选设计的相同评价维度、保留和退出职责、实际接口、限制和能推翻选择的反例 |

例如一次设计复审可以让 DeepSeek 查真实签发与接收，MiniMax 从缺少背景的角度试读，GLM 推翻错误恢复假设，Qwen 结合实证设计替代路径。主题可以包含多个关联问题，能独立取证的会话并行。已拿到足够证据时无需凑齐四路。

## 用 DSH 并行取证

独立任务优先各开一个 ACP 进程和新会话。需要旧讨论上下文才走桌面。单次固定配置也可用 headless。本机实测版本 `0.3.0-rc.2`。两种命令行各跑过两路并发，分别取得各自的会话、终态和答案。这里验证的是分开调用的 DSH 会话，未验证 DSH 内部递归派工。直接复用现有进程和标准输入输出，无需常驻服务。

### 直接使用仓内工具

在仓库根目录用 Python 3 和可用的 `dsh`。每个 ACP 进程只接一个明确授权的摘录，从 UTF-8 标准输入读取，独立任务由调用端并行启动。示例只传一行无敏感信息的设计问题。项目实际任务须先选准原文和行号，避免把上轮结论当作原件。

```powershell
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
'用户要求仅取件。若随后仍开始写稿，最早要核哪个入口？' |
    python -X utf8 tools/collaboration/dsh-acp.py bailian deepseek-v4.1-flash-1214 '【取件核对-本轮序号】'
```

[dsh-acp.py](dsh-acp.py) 单次读取一组相关问题和原文摘录。选型按上表同时传供应商与模型。脚本把选型和会话发到标准错误，只把匹配的终答 JSON 写到标准输出。两位设计者都可在独立进程中并行调用。把标准输出重定向到各自的本地文件，避免大段回显占据主会话。以下示例要求本轮目录已存在、输入已核准、结果路径未使用。

```powershell
$work = 'output/scratch/<本次目录>'
$answer = Join-Path $work '核源-01.json'
if (Test-Path -LiteralPath $answer) { throw '先检查上次结果' }
Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $work '核源-01.md') |
    python -X utf8 tools/collaboration/dsh-acp.py volcengine zhipu/glm-5.4 '【核源-01】' > $answer
if ($LASTEXITCODE -ne 0) { throw '按标准错误中的会话核原调用，勿重发' }
$receipt = Get-Content -Raw -Encoding utf8 -LiteralPath $answer | ConvertFrom-Json
$receipt.session
$receipt.answer.Substring(0, [Math]::Min(180, $receipt.answer.Length))
```

空文件也可能是重定向刚开始。先等进程结束，再核该会话的终答，不能只看文件出现。摘录模式拒绝工具和递归委派。多路任务直接开多个独立 ACP 会话。只有 DSH 桌面能逐项核实子模型属于上述四个授权组合时，才从 DSH 内部再派发。不能根据主会话型号猜子模型。

该工具适合只读摘录讨论，不授权模型查仓。客户端不提供文件和终端能力，拒绝权限请求，观察到工具调用即不签收。超时参数 `--timeout` 按秒计，默认 300。中断或返回非零先核原会话，不自动再发。终答匹配只能证明收到了答复，仍要对照原件。

### ACP 的选型与接回

本机用户配置在 `%USERPROFILE%\.dsh\profiles\acp\cordis.patch.yml`。desktop 的 `llm-pi-ai.config.providers` 提供模型目录。`agent-default-model` 和 `acp` **各有默认值**，两处都从 desktop 的 `agent-default-model.config` 取供应商和模型。只改第一处时，实际 `session/new` 仍选中了独立账号。子代理选型用 `tool-subagent.config.modelSelection` 和 desktop 的 `subagent-model-selection-settings`，后者在 ACP 原配置里不存在，须通过 `insert` 装入。主会话七个自定义型号和子代理允许的两个型号是两份不同范围。不要复制桌面权限、界面插件和凭据。

本机一次性同步的目录和子代理名单与调查分工不同。desktop 改动后，重新比对上述配置与新会话回显。只在本机筛选配置字段，不转发整份 dump。显式选择上表组合，不能从显示名、默认账号或过往型号推断。

[脚本](dsh-acp.py)保留实测协议。`session/new` 返回分组型号，`session/set_config_option` 选定，`session/prompt` 按请求号和会话收件。只拼本次 `agent_message_chunk`，核 `end_turn`、本次标记和非空答复。临时只读配置不会更改共享默认值。空目录不等于物理隔离。

### headless 单次任务

`dsh --profile headless --json --permission-mode read-only --approval-policy never -` 从标准输入取正文。这个版本没有 `--model` 选项。先核 headless 自己的已装模型和默认值。切换时在 `--json` 前加 `--patch <临时文件>`，只对本进程覆盖 `agent-default-model` 的 `config.provider`、`config.model`。不要改共享默认值或复用旧 `--session-id`。从 `session` 取会话，核进程成功退出、同会话 `final.reason.kind=completed` 及 `final.text`。事件流可能含非终答内容，只提取需要的字段。需要确认实际选型回显时走 ACP。

## 打开窗口与发送

1. **启动。** 读当前可用的 `computer-use` 技能。按它的 Initialize 在持久 Node REPL 里加载该插件安装目录下的 `scripts/computer-use-client.mjs`，调用 `setupComputerUseRuntime({globals: globalThis})`。首次操作前读 `sky.documentation("guidance")` 和 `sky.documentation("confirmations")`，接口不清再读 `api`。版本目录不能写死。内核因空闲重置会使本次代码未执行，重新初始化后重新选窗口。
2. **选择。** `sky.list_apps()` 或 `sky.list_windows()` 返回当前对象。只查看目标应用。按应用、工程和目标会话唯一匹配，使用返回的对象取得窗口并读取状态。不要沿用历史窗口句柄、元素号或截图坐标。窗口标题缩略或会话自动命名时用工程和已发送标记复核。
3. **防串话。** 依次确认会话、项目目录、分支、实际模型、供应商、当前没有其他任务在生成。检查输入框的文字、附件和待发队列。已有用户草稿时保留原状。窗口属于同一工程不代表可以把讨论发到开发会话。用户正在操作、锁屏或出现权限弹窗时停止输入。
4. **每次只做一个动作。** 观察 → 聚焦输入框 → 重读焦点和空稿 → `sky.type_text` 写入本次完整正文 → 重读实际文字并逐字比对 → 点击当前“发送” → 重读用户气泡和本轮状态。每个箭头后刷新 `sky.get_window_state`，采用最新窗口对象。不能盲发回车。输入或点击超时先查原消息，不能重发。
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
- **AntiGravity 的接收方式。** 在目标线程找到完整标记和本条用户消息，确认其后的 `Agent said` 属于本次，再读已完成的可见答复。列表父项和子项可能重复呈现同一段文字，只取一个层次，保留正式答复里的代码、表格和限制。不采集思考、隐藏字段或无关会话。长答复若界面折叠或虚拟滚动，展开并核头尾后才视为完整。

```powershell
# 在项目根执行。用已经在界面看见的本轮标记或消息 ID 代入，二选一。
$receiver = 'tools/collaboration/wait-dsh-reply.py'
$session = '已核实的会话目录\session.v4.jsonl.zstd'
python -X utf8 $receiver --session $session --marker '【本轮唯一标记】' --timeout 1800
python -X utf8 $receiver --session $session --message-id '本轮用户消息ID' --include-children --timeout 1800
```

接收脚本按 `source.kind=user` 的真实 `user/message` 锁定消息与 turn，只认这轮 `turn/end` 的 `reason.kind=completed` 和最后一条公开 `assistant/message`。`agent/turn-stopping` 可能早于正式结束。`--include-children` 只核该次父请求登记的直接子项，需再比派工数量、实际子项、回答和缺答。未登记或下一轮追加的任务另核。队列、超时、歧义、中断、等待输入、完成但缺终答都不能算完成。超时继续查同一 ID。

**主动感知的实际边界。** 当前 Codex 回合可以等进程或定时回看并继续复核。等待进程被中断不等于外部任务停止。Codex 回合已结束后，这些命令不能自动唤醒它。接回时先看上一条派工的身份和最后一条正式结果，再决定是否需要新工作。

### Windows 常见故障

先按当前插件的恢复说明处理。遇到 `Windows Computer Use Sky runtime is unavailable` 时，区分插件运行时未装入与应用没开。若技能和当前授权允许另用 Windows 辅助功能，可用 PowerShell 的 `UIAutomationClient` 读取目标窗口。不能绕过审批、锁屏、用户中断或工具拒绝，也不直接启动插件特权进程。以下是只读定位示例，不自动输入或提交。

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

最小化或刚切会话时，辅助树可能为空或滞后。恢复窗口再取新树。`ValuePattern.SetValue` 返回并不保证编辑器收到了输入。重查 `ValuePattern`、`TextPattern`、占位和发送按钮。草稿已经出现时不要再粘贴。若必须使用系统文字输入，逐次核实前台窗口、编辑框焦点与原草稿，输入后再独立确认全文和目标。输入不完整、焦点变化或原草稿无法区分时不提交。无可靠入口就报告受阻，继续不依赖该答复的工作。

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

脚本只返回本轮匹配的首段片段或等待状态。父会话等子项、窗口换线程、输入框有草稿、缺少标记和已完结须分别判断。窗口状态和型号选择器只供定位，不证明子任务身份。看不到完整轮次、答复被拆成多个控件或原文未按标记开头时，回原线程核实，不自动补发。复核时读实际文件，必要时查后续公开段落。

## 收到意见后

两位设计者复核实际证据，保留尚未解决的分歧。讨论或文稿收件不触发版本立项、产品改动、真实 CLI、发布或对外发送。
