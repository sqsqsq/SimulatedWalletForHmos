# 跨宿主协作与收件

**两位设计者先看[哪些工作交给助手](#哪些工作交给助手)。** 已有任务时先找同版回件。默认不启动 Codex 或 Antigravity 原生子代理，例外须用户当次明确批准。DSH 受阻时只暂停依赖它的判断，继续已授权的其他工作。

先按[项目契约](../../AGENTS.md#1-工作入口与所有权)核工程、角色与本次写权。本手册只给维护者使用。

**先核原会话。** 同名会话可能属于不同工程、分支或工作树。核本次目标、受托人、工程根、授权、已有消息和最后交回。能打开窗口、请求已入队、原会话已收到、对方已完成，是四个不同的结果。

## 哪些工作交给助手

**复杂任务先分出完整认知工作包并行交给 DSH，再开始大范围阅读。** Astra 和 Carbon 都优先通过全局 `dsh` MCP 工具（`dsh_start` / `dsh_wait` / `dsh_followup` / `dsh_cancel`）直接调用 DSH。先明确要作的决定、涉及的版本和同伴已查过的范围，把能独立查清的完整认知链路（自主只读查仓 → 结构化落盘底稿 → 同会话多轮深挖）整体交给助手。两位设计者同时做需要亲自判断的部分。

### 六类完整认知工作包与同会话追问

每项工作包派发时统一给齐四要素：① **要解决的决定与对象版本**；② **工程根 `cwd`**（默认 `investigate` 只读直查）或固定待审文件 `prompt_file`（`blind_excerpt`）；③ **结构化底稿要求**（证据文件路径+行号/锚点、最强反例、缺证边界）；④ **独立落盘路径**（如 `output/scratch/<本轮目录>/<任务>.md`）。主会话仅收紧凑回执，发现争议点或第二层因果时，直接对返回的 `session_id` 调 `dsh_followup` 追问，无需重传前文。

| 工作包类型 | 适合直接交 DSH 的完整任务 | 接到紧凑回执后设计者做什么（含 `dsh_followup` 追问） |
|---|---|---|
| 1. 诉求还原与全链测绘 | 还原原话、举例与历次裁定，沿产品入口直查源码追到首次分歧，区分事实、推断和需要人定的取舍 | 复核关键原话与首次失效点；对存疑分支用 `dsh_followup` 追查调用链上游，合并真有分歧的问题 |
| 2. 规格锚点对账与陌生盲审 | 一路 `investigate` 对账规格锚点与现有接口/基准；另一路 `blind_excerpt`（传 `prompt_file`）扮演陌生读者盲审定稿，指出第一处歧义或缺失前置 | 亲核能推翻方案的接口、写权和接收结果；对盲审指出的歧义点用 `dsh_followup` 追问“换一个边界条件会如何误判” |
| 3. 方案变化台账起草与带仓故障反证 | 一路 `investigate` 起草文件职责、变化台账、删留对照与首验场景；另一路带仓专找权限、并发、断联、换版的最短失败路径 | 主笔裁定模块归属与失败续办；对最强反例用 `dsh_followup` 追查最小修正是否波及相邻入口 |
| 4. 长日志时间线重建 | 在仓根或指定日志目录按候选重建时间线，核生产者、接收者、异常与正常对照，区分未启动、漏采、合法跳过与受阻 | 核最早失效处与原始回件，决定改实现、改装置或撤销误判；对缺证节点用 `dsh_followup` 补查对应事件序号 |
| 5. 交回实装对账与断言自证反查 | 对账提交、`extensions/devops/` 与 `demo/` 实装差异，核角色签发、人改保护与相邻能力；另一路反查测试断言是否自证或照抄实现 | 独立定预期，核阻塞证据及修正会否破坏合法路径；对可疑测试用 `dsh_followup` 构造相反输入验证能否判错 |
| 6. 发版前跨入口矛盾盲查 | 草拟说明/回复，跨 `AGENTS.md`、README、命令帮助、图表与正文盲查断链、术语冲突及未证承诺 | 核公开范围、最终措辞与授权；对外动作、最终设计、签收与发布决策不委托助手代办 |

**选模式取决于是否需要查仓与隔绝源码。**
- **`investigate` 模式（默认主力）**：在目标工程根以 `read-only` + `approval: never` 运行，允许 DSH 自主使用只读检索与文件读取工具完成整包分析。本工程已授权仓库根只读直查源码与工程文档，任务提示词须明示**硬性禁读黑名单**：`~/.dsh/.credentials.yaml`、`~/.codex/` 与 `~/.claude/` 认证文件、`.env*`、含 token/webhook/密钥的配置，以及 `MD/notes/` 下的个人隐私记录。
- **`blind_excerpt` 模式（零工具盲审与受限摘录）**：在持久空隔离目录运行，由桥接器 Python 进程代读 `prompt_file` 并拼入正文；一旦观测到任何 `tool_call` 即时发送 `session/cancel` 拒收。专用于“禁止偷看仓内源码的陌生读者固定稿盲审”和“受限敏感材料的最小脱敏摘录”。

**把模型用在不同判断上。** 例如调查应否请求上游支持，可让 Flash 沿实际调用测绘全链，Qwen 起草多方案与台账比较，GLM 带仓用换版、撤回或未签收构造最短反证路径，MiniMax 用 `blind_excerpt` 试读拟交稿。一个助手可把同一条链查到底；互不依赖的工作包通过 `dsh_start` 一次并行派出。**短问题、单文件立即可核、已有同版可信回件或选料比直接核查更费时的工作由设计者直接办，不机械凑单，也不给派发数量或订阅用量定指标。**

**只把改变决定的内容带回主会话。** 长底稿落盘在双方可读的本轮目录（如 `output/scratch/<本轮目录>/`），同目录自动保存 `<output_path>.meta.json`（含 `session_id`、实际模型、工具调用数与耗时）。同伴拿路径就能核关键原件，前提没变直接复用。要独立反证时先不给对方结论；证据矛盾时按 `session_id` 定向追问或亲核原件，不转发整份对话，不靠多数投票裁定。

## 先选工作，再选模型

以下助手分工只管维护协作。调查旧案、质疑设计和阅读已有稿不产生消费实验证据。若要让模型按插件实际取材、写稿、看图、审读、改稿或收尾来验证能力，任何宿主的派发人都先按[统一实跑基准](../../test/TEST.md#flash-evidence)选 DSH DeepSeek V4.1 Flash。不得把助手默认型号、同名其他快照、父会话身份或桌面显示当作受测角色的执行证明。

| 要做什么 | 如何选择 | 拿到什么才算完成 |
|---|---|---|
| 研究设计，独立复核 | Codex 的 Astra 与 AntiGravity 的 Carbon 是共同设计者。按授权与额度分主笔和复核，分别核实实际原件和最强反例 | 同一版本的事实、分歧、取舍和可复验结论 |
| 调查、对照或反证 | 按[可用组合](#本机四个优先使用的-dsh-助手)通过全局 `dsh` MCP 工具并行派出。原生子代理的当次例外以用户明确授权为准，仍须符合宿主选型规则 | 落盘底稿、原件定位、最强反例与独立判断。委托独审不含返修 |
| 开发、测试实现、返修 | 由获准的 Neon 在指定工程与会话执行，档位按[维护契约](../../AGENTS.md#开始工作)。两位设计者和 DSH 助手不接管开发。历史例外按当时范围留证 | 交回、实际提交及接收方能取得的文件和证据 |

这里的四个组合用于从外部发起调查。DSH 会话内部能否再委派，按该会话的宿主约定（`~/.dsh/AGENTS.md`）和本次授权判断。被测模型另按测试配置选择。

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

| 助手别名与 ACP 参数 | 思考强度和使用场景 | 需要交出的证据 |
|---|---|---|
| `flash` · `bailian` / `deepseek-v4.1-flash-1214` | 轻量至中等。高频定向取证、跨文件比对、默认入口与分支追踪、独立计数、版本定位 | 原件位置、调用顺序、分歧与未查范围。涉及多方语义冲突时把证据交给另一组 |
| `minimax` · `volcengine` / `MiniMax-M4` | 中等至深入。长材料归并、陌生读者盲审、正文图表与状态对照、跨章节找遗漏和误判 | 读者会采取的动作、证据原句、受影响章节和合法对照。盲审用 `blind_excerpt` |
| `glm` · `volcengine` / `zhipu/glm-5.4` | 深入反证。检查权限、并发、回执、断联续办、恢复、版本失效，以及多个条件同时变化的最短失败路径 | 争议条件、第一次错误决定、可观察后果、合法分支和最小修正 |
| `qwen` · `volcengine` / `qwen4-max` | 深入综合。跨模块设计、历史归因、多方案取舍、迁移顺序与退化影响 | 备选设计的相同评价维度、保留和退出职责、实际接口、限制和能推翻选择的反例 |

## 用全局 `dsh` MCP 与 CLI 并行取证

并行调查首选全局 `dsh` MCP 工具（真源：`C:/Users/kangz/.agents/tools/dsh-acp/dsh_acp.py`，已同时挂载到 `~/.codex/config.toml` 与 `~/.gemini/config/mcp_config.json`）。底层由常驻 `DeepSeek Harness.exe --profile acp` 进程（`read-only` + `approval: never` + Windows Job Object）统一管理多会话与选型核验，无需再手工拼接 PowerShell UTF-8 管道或复制 `inputs/` 目录。

### 首选通道：全局 `dsh` MCP 工具

1. **并行派发（`dsh_start`）**：一次传入 1–6 个任务字典，2 秒内立即返回 `job_id` 与各任务 `session_id`（不卡住宿主单次 MCP 超时）。
   - `investigate` 任务（默认）：传 `id`、`assistant`（或 `provider`+`model`）、`cwd`（如 `E:/Project/SimulatedWalletForHmos`）、`prompt`（写明决定目标、结构化输出要求与禁读黑名单）、`output_path`（如 `E:/Project/SimulatedWalletForHmos/output/scratch/<本轮目录>/trace-01.md`）。
   - `blind_excerpt` 任务：传 `mode: "blind_excerpt"`、`prompt`、`prompt_file`（桥接器代读拼入正文）、`output_path`，忽略 `cwd` 并在空隔离目录运行，见 `tool_call` 即时取消拒收。
2. **分段等待与紧凑回执（`dsh_wait`）**：传入 `job_id` 与 `wait_sec`（默认 60，上限 90）。运行中返回实时 `tool_calls` 与 `streamed_chars`；完成后完整正文已落盘到 `output_path`（同目录写 `.meta.json`），仅返回 `≤200` 字 `preview`，避免长底稿挤占主会话上下文。
3. **同会话多轮追问（`dsh_followup`）**：对已有 `session_id` 直接传 `prompt` 与新的 `output_path`（可选切 `model`），在同一上下文深挖第二层；即使桥接进程重启也会自动通过 ACP `session/resume` 恢复会话。同一 `session_id` 运行中拒绝并发追问并返回 `status="busy"`。
4. **中止任务（`dsh_cancel`）**：对仍在运行的批次发 `session/cancel` 返回终态。任何超时、取消或拒收均写 `.meta.json` 保留 `session_id`，**绝不自动重发**。

### 命令行入口（离线脚本与终端批处理）

需要从终端脚本调用时，直接复用同一全局桥接程序 `C:/Users/kangz/.agents/tools/dsh-acp/dsh_acp.py`（不再使用已清退的单仓脚本）：

```powershell
$bridge = 'C:/Users/kangz/.agents/tools/dsh-acp/dsh_acp.py'
# 1) 工程根 read-only 整包调查
python -X utf8 $bridge run --cwd E:/Project/SimulatedWalletForHmos --assistant flash --prompt "追踪某入口全部调用方并按文件:行号列出分歧，严禁读凭据/认证/隐私文件" --output output/scratch/<本轮目录>/trace-01.md

# 2) 零工具纯粹盲审（桥接器代读 prompt-file）
python -X utf8 $bridge excerpt --assistant minimax --prompt "以陌生读者身份指出第一处需要猜的参数" --prompt-file output/scratch/<本轮目录>/draft.md --output output/scratch/<本轮目录>/blind-01.md

# 3) 多任务并发批处理（JSON/JSONL 任务清单）与同会话追问
python -X utf8 $bridge batch output/scratch/<本轮目录>/tasks.json
python -X utf8 $bridge followup --session-id <sid> --prompt "展开第 2 条冲突的真实调用链" --output output/scratch/<本轮目录>/trace-01-fu.md
```

### ACP 与五 Profile 配置现状

本机五个 DSH profile（`desktop`、`acp`、`headless`、`web`、`batch-build`）位于 `%USERPROFILE%\.dsh\profiles\<profile>\cordis.patch.yml`，已统一为同一套 7 模型目录（百炼 `deepseek-v4.1-flash-1214` / `deepseek-v4.1-flash-1017`；火山 `zhipu/glm-5.4`、`moonshot/kimi-k3.1-pro`、`deepseek-v4.1-flash`、`MiniMax-M4`、`qwen4-max`）与同一默认模型 `bailian / deepseek-v4.1-flash-1214`；`desktop`、`acp`、`headless`、`web` 的 `subagent-model-selection-settings` 均已启用并统一为上述 7 模型白名单。

| 在核什么 | 本机规则 |
|---|---|
| 主会话与选型校验 | 桥接器每次新建或 `session/resume` 会话后都调用 `session/set_config_option` 并强核验返回 `currentValue`，失配即标 `model_mismatch` 拒发 |
| 只读直查与禁区 | 工程根只读查仓无需手工复制 `inputs/` 子集；桥接器自动叠加 `sandbox-policy=read-only` + `approval=never` + 拒绝 `session/request_permission`，并配合提示词禁读黑名单保护凭据与隐私 |
| 诊断与脱敏 | `acp` 守护 `stderr` 写入 `~/.dsh/tmp/dsh-acp-bridge/` 并在返回前自动脱敏 `apiKey`/`token`/`secret`/`authorization`/`bearer`/`cookie`/`password`；只筛选配置字段，不转发整份 dump |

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

**本节定时回看仅适用于非 Loop 的跨窗口桌面会话收件；显式启用 `implementation-loop` 时严格按其运行协议结束回合等待通知，禁止模型轮询。**

发送后先并行推进自己的设计。只需等结果时，优先等已有只读接收命令。没有可用接收命令时，保持本轮活动，在等待间隔后只读目标线程的状态。开始可隔十几秒，长时间生成改为约一分钟。状态未变不反复抓全文或截图。每次等待后重新核目标会话，当前用户指令优先。

- **DSH 桌面收件。** [wait-dsh-reply.py](wait-dsh-reply.py) 只读取本次显式指定的会话。先核对工程、会话和本次标记，确认 Python 可用 zstandard。此命令只读，不派发。脚本已按 `\n` 切分 JSONL（防 `\u2028`/`\u2029` 崩溃）、对刷写期半帧 zstd / 瞬态占用超时内重试，且 `--include-children` 取子会话最后一个 turn 的终态。格式变化或无法定位时回界面核实。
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
