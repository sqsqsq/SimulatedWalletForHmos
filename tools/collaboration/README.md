# 跨宿主协作与收件

这是维护者的操作手册。只在调查、讨论、交回和独立检视时打开，不装入 DevOps 插件，不发送给需求消费模型。用户当前授权、[项目契约](../../AGENTS.md)和本机模型列表优先。下文的会话名是本机定位线索，不是授权凭据。

## 先选工作，再选模型

| 工作 | 本项目默认负责者 | 交出的内容与边界 |
|---|---|---|
| 查原话、历史事故、版本差异、接口与反例 | DeepSeek Harness（DSH） | 交基线、原文位置、实得、相反例与未查范围。按本机供应商分组核型号，定向取证可用火山或蓝区百炼 DeepSeek，资料交叉核查可用火山 MiniMax，复杂接口可用 GLM，跨材料比较可用 Qwen |
| 研究、方案主笔、替代方案、失效推演 | AntiGravity 的 Gemini Carbon | 由主设计者给问题、事实和边界，Carbon 交具体设计、最反对的前提、能使方案失败的最小输入、可替换实现、代价与证伪办法。用脱敏情境讨论即可时，不给工程读写任务 |
| 归因、设计取舍、独立终审 | Codex 主设计者 Astra | 核关键原件与最终接收者，裁定意见，整合设计。调查、计数、盲读和接口追踪优先给 DSH，按用户级约定默认不开 Sol、Luna 或其他 Codex 子代理 |
| 具体需求实施、测试、返修和提交 | 用户指定的 AntiGravity Neon（High） | 仅在另有开发授权时交给指定工程和会话。Carbon、DSH 和 Codex 都不接管这项工作 |

先给每件事一个本轮唯一标记，例如“【项目复核 日期-主题-序号】”。正文写清基线、允许读取的资料、要反驳的问题、禁写范围、返回形式和结束条件。调查和讨论可并行。若第二次讨论依赖调查，只发已核实的差异。不要把整段会话、用户私有原件、内网材料、模型思考或凭据复制到另一个供应商。

## 用 DSH 并行取证

独立任务优先各开一个 ACP 进程和新会话。需要旧讨论上下文才走桌面。单次固定配置也可用 headless。本机实测版本 `0.3.0-rc.2`。两种命令行各跑过两路并发，分别取得各自的会话、终态和答案。这里验证的是分开调用的 DSH 会话，未验证 DSH 内部递归派工。直接复用现有进程和标准输入输出，无需常驻服务。

### 直接使用仓内工具

在仓库根目录用 Python 3 和可用的 `dsh`。每个 ACP 进程只接一个明确授权的摘录，从 UTF-8 标准输入读取，独立任务由调用端并行启动。示例只传一行无敏感信息的设计问题。项目实际任务须先选准原文和行号，避免把上轮结论当作原件。

```powershell
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
'用户要求仅取件。若随后仍开始写稿，最早要核哪个入口？' |
    python -X utf8 tools/collaboration/dsh-acp.py volcengine deepseek-v4.1-flash '【取件核对-本轮序号】'
```

[dsh-acp.py](dsh-acp.py) 使用临时空目录和只读覆盖，核对当前会话的供应商、型号，向标准错误输出本次标记和会话句柄，只向标准输出交回已匹配的最终正文和身份。要换百炼就同时换为 `bailian deepseek-v4.1-flash-1017`。给调查者与独审者分别选原始依据，独审不附调查结论。多个进程按各自句柄等待，不共享上下文。任务进行中可并行处理别的设计工作。

该工具适合只读摘录讨论，不授权模型查仓。客户端不提供文件和终端能力，拒绝权限请求，观察到工具调用即不签收。超时参数 `--timeout` 按秒计，默认 300。中断或返回非零先核原会话，不自动再发。终答匹配只能证明收到了答复，仍要对照原件。

### ACP 的选型与接回

本机用户配置在 `%USERPROFILE%\.dsh\profiles\acp\cordis.patch.yml`。desktop 的 `llm-pi-ai.config.providers` 提供模型目录。`agent-default-model` 和 `acp` **各有默认值**，两处都从 desktop 的 `agent-default-model.config` 取供应商和模型。只改第一处时，实际 `session/new` 仍选中了独立账号。子代理选型用 `tool-subagent.config.modelSelection` 和 desktop 的 `subagent-model-selection-settings`，后者在 ACP 原配置里不存在，须通过 `insert` 装入。主会话七个自定义型号和子代理允许的两个型号是两份不同范围。不要复制桌面权限、界面插件和凭据。

本次是一次性同步。desktop 改动后，重新比对上述配置与新会话回显。仅在本机筛选配置字段，不转发整份 dump。实测默认火山方舟 MiniMax M4。定向取证用蓝区百炼 `bailian / deepseek-v4.1-flash-1017` 或火山方舟 `volcengine / deepseek-v4.1-flash`。不要用显示名称猜账号。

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

### 不依赖本机脚本的状态查询

下面是只读的 PowerShell 示例，适用于当前版本能列出无障碍文本的两个桌面应用。先在界面核准唯一目标窗口、工程和线程，再代入本轮实际窗口标题和标记。执行一次只返回一个观察结果。空白、未载入、重复标记或会话改变时，回原窗口核对，不能自动补发。截图、控件 ID 和完整提示词都不用反复返回。

```powershell
function Get-DesignDiscussionStatus {
    param(
        [ValidateSet('Antigravity','DeepSeek Harness')][string]$Application,
        [Parameter(Mandatory)][string]$WindowTitle,
        [Parameter(Mandatory)][string]$Marker
    )
    Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
    $matchesFound = @(Get-Process -Name $Application -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -ceq $WindowTitle })
    if ($matchesFound.Count -ne 1) { return '窗口已变或不唯一' }
    $window = [System.Windows.Automation.AutomationElement]::FromHandle($matchesFound[0].MainWindowHandle)
    $items = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants,
        [System.Windows.Automation.Condition]::TrueCondition)
    $sent = @()
    $buttons = @()
    for ($i=0; $i -lt $items.Count; $i++) {
        $c = $items[$i].Current
        if ($c.ControlType -eq [System.Windows.Automation.ControlType]::Text -and
            $c.Name.StartsWith($Marker)) { $sent += $i }
        if ($c.ControlType -eq [System.Windows.Automation.ControlType]::Button) {
            $buttons += $c.Name
        }
    }
    if ($sent.Count -ne 1) { return '重新核对目标消息与回显' }
    if ($buttons -contains '停止生成' -or $buttons -contains 'Cancel (Ctrl+D)') {
        return '当前线程仍有任务运行'
    }
    return '核对本轮终答、失败或等待，不能据此宣布完成'
}
```

调用时传入刚读到的标题，不能将包含省略号的显示名自行补全。例程只区分仍在运行和需要复核，故意不从按钮推断成功。若窗口的辅助树已缓存、标题尚未刷新或模型重试，须结合本轮实际终答。DSH 的事件结束证据优先于按钮状态。

## 收到意见后

调查者给来源，讨论者给反例，维护设计者重新打开原件核实。把事实、推论、否决的备选和仍未实测的结果分开。报告说“已经做了”时，还要按本次授权核真实差异。讨论意见不会触发版本立项、产品改动、真实 CLI、提交发布或对外发送。
