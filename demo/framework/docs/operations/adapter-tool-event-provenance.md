# Adapter 工具事件原件

支持结构化事件的 adapter 由 CLI 提供调用与终态记录。调用原件保留在当前执行目录，用于诊断实际工具运行、异常和终态。

| Adapter | 事件来源 |
|---|---|
| Claude Code、CodeAgent | Stream JSON 中的工具调用、运行状态和终态 |
| Cursor | Stream JSON 中的结束状态 |
| Codex | JSON 终态与用量 |
| Chrys、OpenCode、DeepSeek Harness | 各自的 CLI 输出和原生会话 |

启用 `structured_events` 时分别保存 stdout 的 `agent-events.jsonl`、stderr 的 `agent-stderr.log` 和便于阅读的 `agent-output.log`。按原始事件解析工具记录。

独立验收沿工作单元的用户原始来源、同一候选的原生工具结果和实际图片。图片经当前 adapter 的附件或原生读取能力打开。调用事件只记录动作发生。应核对的图片无法读取时，记录对应承诺的证据缺口。
