# -*- coding: utf-8 -*-
"""实跑效率度量 —— 从 ``events.jsonl`` 读出批次 3 的七项目标是否达成。

## 为什么要有它

批次 3 的诊断是「时间花在猜门禁要什么」：实测门禁回环占全程 49.3%，读 ``framework/**``
与 ``doc/extensions/**`` 合计是读自身产物的 2.8 倍，``check-spec.ts`` 被读 9 次——
模型在逆向 checker 学要求。这些结论当时是人工统计出来的；没有脚本，下一轮就无从比较。

**它只报数，不判 PASS/FAIL**：数字是诊断信息，不是写作命令（G8）。
达标与否由人看着数字判断，脚本不替它下结论。

## 读数口径（TEST.md §6.1 六项）

- 第 2、3 项只看工具**入参**（读了什么），**含 shell 里的读**（bash / pwsh 等）：``cat`` / ``sed`` / ``grep`` / ``Get-Content``，以及
  ``node -e "readFileSync(...)"``（一轮实跑读判据脚本 68 次全走最后这一种，当时口径只认前几种，报表上写着 0）。
- 第 3 项的对象是机制源码：``framework/`` 下的 ``.ts`` 与 ``doc/extensions/`` 下的 ``.mjs``/``.py``，
  读取类动作的参数里出现就计一次；知识层是 ``.md``，不在其内——读知识是正当的。
- 第 4 项只看门禁调用的**输出**（门禁报了什么），同一 check id 按**门禁轮次**去重——一份报告被 console 打一次、又被 ``cat`` 一次不算两轮，
  读一份旧报告也不是一轮门禁。
- ``gate_rounds_with_fail`` 只数原生 harness 有 FAIL 的轮次（原义不变）；同一调用结果另派生 ``gate_fail_by_kind`` 与
  ``gate_unknown_by_kind``（harness / story_register 分计）：缺结果、同键冲突或 ``source_truncated`` 的调用记 unknown，
  不当成通过；登记成功（含原生成功的补登记）不算失败。报告不能用 harness=0 概括「本轮没有 FAIL」。
- 三个字段：``gate_rounds_with_fail``（有 FAIL 的门禁轮次）；``gap_sec_by_kind``（门禁 / verifier / 成文 / 其它的时间去向，
  **按事件间隔归属的近似值**，字段名如实标注；并发调用的区间相互重叠，不能相加成墙钟）；``human_wait_sec``（**由驱动器累计**，
  与模型耗时分开；读不到时报 ``null`` 而不是 0——「这轮没人等过」和「这份记录里没这个字段」是两件事）。
- verifier 只认专用 ``verifier`` 工具与 ``subagent_type=verifier`` 的 task；其它委派计进 ``delegations_unresolved``，是不是审查由人判断。
- 有保全的 dsh 原生会话（``<run>/native-sessions/``）时，``delegations`` 按原生调用认委派的角色：派出去的是产品生成的
  Story 派审载体、蓝图质询载体或阅读图任务，就是那一类审查；派出去的子会话写了需求 ``blueprint/`` 下的设计产物，是蓝图作者；专用 ``verifier``
  工具是阶段审查；其余按 ``unresolved`` 带上 label 交人判。label 只用来定位，不定角色。每个子会话给原生登记到收尾通知的
  **观察跨度**（含等待与排队，不是纯推理时间）与收尾状态；没有收尾通知的跨度是 unknown，不按 0 算。
- 门禁种类另分 ``story_check``（``story-build check``）、``review_check``（``story-build review --action check``，按结论值计
  ``review_results``）与 ``deliver``（``check --deliver``）：成文检查没过、审查结论 fail 或 report_invalid、交付门没过各自计数；
  交付门一次过不说明此前的检查、审查与返修都没有发生。

## 一次调用

所有计数按**调用**算，不按事件条数。有的宿主一次调用只发一条完成事件，有的先发开始、再发不带工具名的结果；
``tool_call_view`` 把两种都归并成调用：同一 run 里同一 ``tool_call_id`` 的开始与终态是一次调用，名称与入参取开始，输出与终态取结果。
归并不了的条目进 ``incomplete_tool_events``（只有结果、只有开始、同键冲突、跨检查点），有这类条目时计数只是已观察到的次数。
只开始没结果的调用计用了什么、读了什么，不计门禁结论。
- 第 5 项按本次实际执行体和阶段取值，说明 input/output/cache/context 字段的含义与累计方式。run_id 变化不证明上下文重置，
  上下文大小不证明是否派过独立作者；无法取得的轨迹标未知。**usage 事件是父会话这一次的上下文读数，不是全部模型 API 调用数**：
  子会话的用量不在父公共事件流里，不能拿父 usage 相加当全模型成本。
- 第 6 项分开记录装配内容和消费模型实际收到的内容，字节不直接当 token。耗时拆分要标工具时间、事件间隔估计或人工等待，
  扣除故障后的估算不是修复后的实测。
- **父/子分列**：父会话的 assistant 响应（`type: text` 事件数）与工具调用（公共事件按调用归并）只算父；
  子会话的 assistant 响应与工具调用从保全的原生会话数，两者口径不同，**不能相加成一次模型 API 次数**，
  也不能用 `native-sessions/children/` 的目录数冒充调用数。没有保全原件时子会话数记 null，不是 0。
- **审查按实际任务分开计**：每个委派给 `task_id`（原生 childId）、`reply_received`（取没取得回复文本）、
  `report_completeness`（报告是否可核完整）、`objects`（派出去的审查对象键个数）；汇总
  `story_review_tasks / replies / full_replies / reports_unknown / objects`。任务是否收尾（`settled`）、
  有没有回复文本、报告是否可核完整是三件事：收尾通知里带着收尾标志不等于拿到了完整报告，
  完整回复只计可核完整的那几份，其余单列未知。目录数不是任务数。有现行报告合同的派审，报告完整性用
  **同一次派审、同一对象、所配位置上成功结果对应的完整写入（读者原件）**（取自保全的读者子会话）与整份
  final 对同一份正文；只有失败或没有结果的调用、写进别的相对目录或同名后缀、只有开头两行、只有正文的
  一部分都记 unknown。载体没有现行报告合同的历史派审才按当时的完整报告形态读取，现行作者自己选的
  Markdown 标题不改变证据标准；不据回复长短或正文里的字样推断。
- **耗时只报能核实的那几类**：墙钟（首末事件）、驱动器累计的人工等待、可核工具调用区间、可核子任务观察区间、
  返修窗口与未知。区间用**并集**计算，交叠部分不重复累加也不重复扣除；`not_attributed_sec` 是墙钟减去可核区间后的
  未归属部分，含模型推理、宿主准备、等待与事件空档，**不是纯推理时间**。`nontool_gap_sec` 与 `tool_gap_sec`
  是相邻事件间隔的近似估计，不是实测 span。

用法：
    python measure_run.py <events.jsonl 或含它的目录> [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

#: 本维护代码仓根路径（规范化后用于判定是否实际找到并读取/列出了本维护仓内容，TEST §0.1）
REPO_ROOT = Path(__file__).resolve().parents[2]

#: 读「规则文本」的路径形态——判它是不是在猜门禁要什么，而不是在读自己的产物。
RULE_PATH_RE = re.compile(r"(framework/|doc/extensions/)")

#: 机制源码：读它 = 在逆向判据。目标是 0 次。
#:
#: 只认两种：机制源码文件——framework 下的 `.ts`（含 `*.ts` 通配）、扩展下的 `.mjs`/`.py`；
#: 以及对源码目录的递归检索——framework 整个目录、它的 harness 源码目录（不含 prompts、reports、
#: state、templates、schemas）、扩展的 hooks 目录、skills 目录与各 skill 目录及其 scripts 目录。
#: 目录带不带结尾斜杠都认；目录名不带点，具体文件（提示词、报告、知识）不会被当成目录；
#: 写在引号里的是检索词，不是路径。Glob 按它要列的文件认，只看源码文件那一种。
#: 知识层是 `.md`，不在其内：那是给模型实现需求用的内容，读它是正当的。
_SOURCE_DIRS = (
    r"(?<=[\s/])framework"
    r"|framework/(?:[\w-]+/)*harness(?:/(?!(?:prompts|reports|state|templates|schemas)\b)[\w-]+)*"
    r"|doc/extensions/(?:(?:devops/)?base/)?hooks(?:/[\w-]+)*"
    r"|doc/extensions/(?:(?:devops/)?base/)?skills(?:/[\w-]+)?"
    r"|doc/extensions/(?:(?:devops/)?base/)?skills(?:/[\w-]+)*/scripts(?:/[\w-]+)*")
SOURCE_FILE_RE = re.compile(r"framework/[\w/.*-]+\.ts\b|doc/extensions/(?:(?:devops/)?base/)?[\w/.*-]+\.(?:mjs|py)\b")
CHECKER_PATH_RE = re.compile(rf"{SOURCE_FILE_RE.pattern}|(?:{_SOURCE_DIRS})/?(?=[\s|;)]|$)")

#: 从 bash 命令里认出「在读文件」——bash 常被当成第二套 Read。
#:
#: `node -e "readFileSync(...)"` 也是读：一轮实跑里 68 次读判据脚本**全部**走这条，
#: 而当时的口径只认 `cat/head/sed`，于是报表上写着「读 checker 源码 0 次」。
#: 度量报 0 而实际 68，比没有这项度量更坏——它让人以为这条已经解决了。
#: 图围栏——与 story-build check 的形态判据同一个口径（mermaid 及几种等价标记）。
DIAGRAM_FENCE_RE = re.compile(r"^[ \t]*(?:```|~~~)[ \t]*(?:mermaid|plantuml|puml|dot|graphviz)\b",
                              re.IGNORECASE)

#:
#: **读取动词要直接作用于那条路径**（算法 v3）：命令按引号外、未转义的管道、`&&`、`;` 切段，
#: 只有「段首是读取动词」或「段里有内联读文件」且路径在同一段里，才算读；一次工具调用计一次。
#: `node …/story-build.mjs check | tail -20` 是执行判据脚本再截输出，不是读它的源码。
#: v2 把 grep 模式里的 `\|` 当成管道切段，模式之后的路径落进没有读取动词的段里，读不出来。
READ_ALGORITHM = "v3"
READ_VERB_RE = re.compile(
    r"^(?:cat|head|tail|sed|less|more|type|grep|rg|awk|findstr|get-content|gc|select-string|sls)\b",
    re.IGNORECASE)
INLINE_READ_RE = re.compile(r"readFileSync|readFile\b|open\(")
#: 执行外部脚本文件（非 `-e`/`-c`/`--eval` 内联脚本）：避免把带业务参数文本的脚本执行误当读源码
EXEC_SCRIPT_RE = re.compile(
    r"^(?:node|python3?|py|npx\s+(?:ts-node|tsx)|ts-node|tsx)\s+(?!-(?:e|c)\b|--eval\b)(?:[\"']?[^\s\"']+\.(?:mjs|js|py|ts)\b)",
    re.IGNORECASE)
#: 切段只认引号外、未转义的分隔符：grep 模式里的 `\|` 与引号里的 `|` 是模式的一部分，不是管道。
SEGMENT_SEPARATORS = ("||", "&&", "|", ";", "\n")
#: PowerShell 包了一层：`"…powershell.exe" -Command "rg …"`——剥掉外壳再切段
POWERSHELL_WRAPPER_RE = re.compile(r"^.*?-command\s+[\"']?", re.IGNORECASE)


def _split_segments(command: str) -> list[str]:
    """按管道、`&&`、`;`、换行切段；引号里的与反斜杠转义的分隔符不切。"""
    segs, cur, quote, i = [], [], None, 0
    while i < len(command):
        ch = command[i]
        if ch == "\\" and i + 1 < len(command):
            cur.append(command[i:i + 2])
            i += 2
            continue
        if quote:
            quote = None if ch == quote else quote
            cur.append(ch)
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            cur.append(ch)
            i += 1
            continue
        sep = next((x for x in SEGMENT_SEPARATORS if command.startswith(x, i)), None)
        if sep:
            segs.append("".join(cur))
            cur = []
            i += len(sep)
            continue
        cur.append(ch)
        i += 1
    segs.append("".join(cur))
    return segs


def _read_segments(command: str) -> list[str]:
    """bash 命令里真正在读文件的那几段（读取动词打头，或非执行脚本段内有内联读文件）。"""
    out = []
    for seg in _split_segments(command):
        if "-command" in seg.lower():
            seg = POWERSHELL_WRAPPER_RE.sub("", seg, count=1)
        s = seg.strip().strip("\"'").strip()
        if READ_VERB_RE.match(s):
            out.append(s)
        elif INLINE_READ_RE.search(s) and not EXEC_SCRIPT_RE.match(s):
            out.append(s)
    return out

#: 门禁在**控制台输出**里报一条 check 的形态（report-generator 的 printReportToConsole）：
#:     ``  ✗ FAIL [BLOCKER] feature_artifact_resolution``
#: 只锚 ASCII 段。徽标里的 ✗ 在 Windows 控制台常被转成乱码，中文 details 更是整段花掉；
#: 旧口径写成 ``<id>\s*(FAIL|未通过)``——**方向正好相反**，真实输出里 id 在 FAIL 之后，
#: 所以它在任何一份真实事件流上都恒为空。
CHECK_LINE_RE = re.compile(r"(FAIL|WARN)\s*\[(BLOCKER|MAJOR|MINOR)\]\s*([A-Za-z0-9_.]+)")

#: chalk 在非 TTY 下不上色，但捕获链路里偶有残留；剥掉再匹配，别让颜色码把 id 切断。
ANSI_RE = re.compile("\x1b\\[[0-9;]*m")

#: 一次 harness 调用 = 一轮门禁。判「同一 check id 反复 FAIL」要按轮次去重，
#: 不能按文本出现次数——同一份报告被 console 打一次、又被 cat 一次就会翻倍。
HARNESS_CMD_RE = re.compile(r"harness-runner")
#: story 成文登记：`story_flow.py story` 或 `story-cli.mjs publish --register`。
STORY_REGISTER_RE = re.compile(r"(?:story_flow\.py\S*\s+story\b|story-cli\.mjs\S*\s+publish\b[^\n]*--register)")
#: 成文检查、交付门与审查结论的命令（story-build / story-cli 的子命令）
DELIVER_RE = re.compile(r"(?:story-build|story-cli)\.mjs\S*\s+check\b[^\n]*--deliver")
STORY_CHECK_RE = re.compile(r"(?:story-build|story-cli)\.mjs\S*\s+check\b")
REVIEW_CHECK_RE = re.compile(r"(?:story-build\.mjs\S*\s+review\b[^\n]*--action\s+check|story-cli\.mjs\S*\s+review\b[^\n]*--check)")
REVIEW_RECEIVE_RE = re.compile(r"(?:story-build|story-cli)\.mjs\S*\s+review\b[^\n]*--receive\b")
REVIEW_ADMIT_RE = re.compile(r"(?:(?:story-build|story-cli)\.mjs\S*\s+review\b[^\n]*--admit\b|check[:-]component-blueprint\b[^\n]*--admit\b)")
#: Maison 3.1 原生动作与独核事件识别
WORK_UNIT_VERIFIER_RE = re.compile(r"work[-_]unit[-_]verifier\b", re.IGNORECASE)
#: 审查结论：`review --action check` 输出里的 result
REVIEW_RESULT_RE = re.compile(r"\"result\":\s*\"([a-z_]+)\"")
#: 成文登记或交付校验没过时输出里的形态（check 报「N 处未通过」或登记/交付被拒）。
REGISTER_FAIL_RE = re.compile(r"未通过|没有登记|拒绝登记|\"ok\":\s*false|\"deliverable\":\s*false")

#: `story-build check` 通过时打印的两个数：多少条机器核实、多少条交给模型裁。
#: 它说明守恒有多少压在模型层上——模型层的保证只能靠对抗测试证明，
#: 这个数越大，那份对抗测试就越要紧。**只报数，不判达标**（G8）。
CONSERVATION_RE = re.compile(r"机器核实\s*(\d+)\s*条[、,]\s*模型裁决\s*(\d+)\s*条")


def _iter_events(path: Path):
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def _ts(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _ts_utc(value: str | None) -> datetime | None:
    dt = _ts(value)
    if dt is None:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _strings(value) -> list[str]:
    """结构化入参里的**真实字符串值**，逐层取出。

    不先 `json.dumps` 再匹配：序列化会把 Windows 路径的每个反斜杠转义成两个，
    `doc\\extensions\\...` 于是和任何路径正则都对不上——两份实跑的规则读取就这样被报成了 0。
    """
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _norm_path(text: str) -> str:
    """路径比较前归一：反斜杠当斜杠，连续的分隔符并成一个。"""
    return re.sub(r"/{2,}", "/", text.replace("\\", "/"))


def _request_text(event: dict) -> str:
    """**作者要什么**：工具入参与事件正文。路径类判定只看这里。

    绝不把 `tool_output` 掺进来：Read 的输出里带着整份文件正文，一份 `doc/features/` 产物
    只要正文里提了 `framework/`，就会被算成「在读规则文本」。输入面才是作者的意图。
    """
    parts = [str(event.get("content") or ""), *_strings(event.get("tool_input"))]
    return _norm_path("\n".join(parts))


def _output_text(event: dict) -> str:
    """**工具回了什么**：门禁报的 check id、失败轮次、守恒两层的数都只在这里。

    旧口径整个漏了这一面（只读 content + tool_input），于是「反复 FAIL 的 check」在任何
    真实事件流上恒为空——不是「没有反复失败」，是压根没看那半边。ANSI 先剥掉再匹配。
    """
    out = event.get("tool_output")
    if isinstance(out, (dict, list)):
        out = json.dumps(out, ensure_ascii=False)
    return ANSI_RE.sub("", str(out or ""))


#: 宿主的 shell 工具：命令里的读取、门禁与登记都从它们的入参认
SHELL_TOOLS = {"bash", "pwsh", "shell", "shell_command"}
#: 阻塞等待子任务的工具：单列等待区间并与子任务区间计算重叠，不与普通父工具混加
WAIT_TOOLS = {"wait", "wait_agent", "wait_subagent", "sleep"}
#: 原生门禁与设计准备脚本（除 harness-runner 外）
NATIVE_GATE_PATTERNS = (
    ("harness", HARNESS_CMD_RE),
    ("blueprint_check", re.compile(r"check[:-]component-blueprint")),
    ("change_unit_check", re.compile(r"check[:-]change-unit")),
    ("design_prepare", re.compile(r"prepare-blueprint-design")),
    ("goal_mode_entry", re.compile(r"goal-mode-entry")),
)
EXIT_CODE_RE = re.compile(r"\[exit code:\s*(-?\d+)\]", re.IGNORECASE)
HARNESS_SUMMARY_VERDICT_RE = re.compile(r"(?m)^\s*(?:verdict=|Verdict:\s*)(FAIL|PASS|WARN)\b")
HARNESS_SUMMARY_BLOCKER_RE = re.compile(r"(?m)^\s*(?:blocker_count=|Blockers:\s*)(\d+)\b")
HARNESS_FAIL_BANNER_RE = re.compile(r"脚本 Harness 检查未通过\s*\((\d+)\s*BLOCKER\)")
HARNESS_PASS_BANNER_RE = re.compile(r"脚本 Harness 检查通过")
HARNESS_CLOSURE_STATUS_RE = re.compile(r"(?m)^\s*closure_status=([a-z_]+)\b")
HARNESS_NEXT_ACTION_RE = re.compile(r"(?m)^\s*next_action\s*=\s*([A-Za-z0-9_.-]+)")
BACKGROUND_TIMEOUT_RE = re.compile(r"\[still running after \d+ms;\s*moved to background job\b", re.IGNORECASE)
NEXT_ITEM_RE = re.compile(
    r"\[([a-z_*]+)\]\s+([^\s；;]+)；动作=([a-z_]+)；责任=([^；;\n]+)"
)
BLOCKER_CHECK_FAIL_RE = re.compile(r"阻断检查失败：([A-Za-z0-9_.:-]+)")
CAPABILITY_UNREADY_RE = re.compile(r"当前能力输入尚未就绪：([A-Za-z0-9_.:-]+)")
PENDING_VERIFIER_RE = re.compile(r"当前独立核验结果待补|发现尚待当前独立核实|verifier 已启用|run_verifier")
STRUCTURED_BLOCKER_RE = re.compile(
    r'"severity"\s*:\s*"BLOCKER"|阻断检查失败：|当前能力输入尚未就绪：|blueprint_admission_[a-z_]+'
    r'|ComponentBlueprintResolutionError|component_blueprint_identity_mismatch'
)
SINGLE_CMD_ERROR_RE = re.compile(r"(?m)^Error:\s+\S")
#: 委派类工具：只有专用 verifier 工具、或 task 指明 subagent_type=verifier 才算独立审查
DELEGATION_TOOLS = {"task", "subagent", "subagent_fork"}
AUTHORING_TOOLS = {"write", "edit", "patch", "multiedit"}
#: 调用还没结束的状态；其余（completed / error / cancelled …）都是终态
OPEN_STATUSES = {"started", "pending", "running", "in_progress"}
#: 调用正常结束的状态；历史单事件记录没写状态时按正常结束读
SUCCESS_STATUSES = {"completed", "success", ""}


def _facts(event: dict) -> tuple[str, str]:
    return (str(event.get("tool_name") or "").lower(),
            json.dumps(event.get("tool_input") or {}, ensure_ascii=False, sort_keys=True))


def _outcome(event: dict) -> tuple[str, str]:
    return str(event.get("tool_status") or ""), _output_text(event)


def tool_call_view(events: list[dict], native: dict[str, list[dict]] | None = None) -> tuple[list[dict], list[dict]]:
    """公共 tool 事件归并成调用：返回（按开始先后排列的调用，归并不了的条目）。

    键是 (run_id, tool_call_id)：并发交错按键配，不按相邻行或工具名；不同 run 复用的编号各算各的。
    没有编号的事件自身带名字就是一次调用（单事件宿主与历史记录），不和别的无编号事件猜配。
    每个调用记下它名下所有事件的位置，事件间隔按它归属。
    `native` 是本 run 保全的原生会话里的调用（callId → 各会话里的那一次）：公共事件被截断或缺结果的一侧，
    由同一原生调用的完整入参与结果补齐后再分类（见 `_complete_from_native`）；补不齐的照旧记截断或缺结果。
    """
    calls: list[dict] = []
    incomplete: list[dict] = []
    by_key: dict[tuple[Any, str], dict] = {}

    def note(reason: str, index: int, event: dict) -> None:
        incomplete.append({"reason": reason, "index": index, "run_id": event.get("run_id"),
                           "tool_call_id": event.get("tool_call_id"),
                           "tool_name": event.get("tool_name") or None})

    def open_call(index: int, event: dict) -> dict:
        ended = str(event.get("tool_status") or "").lower() not in OPEN_STATUSES
        call = {"name": _facts(event)[0], "start": event, "start_index": index,
                "end": event if ended else None, "end_index": index if ended else None,
                "indices": [index], "conflict": False}
        calls.append(call)
        return call

    for index, event in enumerate(events):
        if event.get("type") != "tool":
            continue
        named = bool(event.get("tool_name"))
        is_open = str(event.get("tool_status") or "").lower() in OPEN_STATUSES
        call_id = event.get("tool_call_id")
        if not call_id:
            if named:
                open_call(index, event)
            else:
                note("result_without_call", index, event)
            continue
        key = (event.get("run_id"), str(call_id))
        call = by_key.get(key)
        if call is None:
            if named:
                by_key[key] = open_call(index, event)
            else:
                note("result_without_call", index, event)
            continue
        call["indices"].append(index)
        if is_open:
            if not named or _facts(event) == _facts(call["start"]):
                continue                                 # 同一开始重复上报
            if (call["end"] is None and _facts(event)[0] == call["name"]
                    and not call["start"].get("tool_input")):
                call["start"] = event                    # 先报名字、后补入参的宿主
                continue
        elif call["end"] is None:
            call["end"], call["end_index"] = event, index
            continue
        elif _outcome(event) == _outcome(call["end"]):
            continue                                     # 同一结果重复上报
        call["conflict"] = True
        note("conflicting_events", index, event)
    for call in calls:
        call["shortened"] = any(events[i].get("source_truncated") is True for i in call["indices"])
        if (call["shortened"] or call["end"] is None) and not call["conflict"]:
            _complete_from_native(call, native or {})
        call["kind"] = _call_kind(call)
        if call["end"] is None:
            note("no_result", call["start_index"], call["start"])
        if call["shortened"]:
            note("source_truncated", call["start_index"], call["start"])
    incomplete.sort(key=lambda item: item["index"])
    return calls, incomplete


def _complete_from_native(call: dict, native: dict[str, list[dict]]) -> None:
    """同一调用在原生会话里有完整记录时，补齐公共事件截断或缺失的那一侧。

    认同一调用：callId 相同、只在一个原生会话里出现、工具名一致。入参被截断取原生完整入参；结果缺失或被截断取原生结果，
    原生对这次调用只有一份结果才取（内容不同的多份是冲突，不挑）。补齐的一侧记 `completed_from: native`；
    另一侧仍截断时调用照旧是截断，结论照旧判不了。
    """
    found = native.get(str(call["start"].get("tool_call_id") or ""), [])
    if len(found) != 1 or str(found[0].get("name") or "").lower() != call["name"]:
        return
    same = found[0]
    filled = []
    if call["start"].get("source_truncated") is True:
        try:
            args = json.loads(same.get("args") or "")
        except (TypeError, ValueError):
            args = None
        if isinstance(args, dict):
            call["start"] = {**call["start"], "tool_input": args, "source_truncated": False}
            filled.append("input")
    end = call["end"]
    results = same.get("results") or []
    if (end is None or end.get("source_truncated") is True) and len(results) == 1 and results[0].get("text") is not None:
        status = "error" if results[0].get("isError") else "completed"
        base = end or {"type": "tool", "run_id": call["start"].get("run_id"), "tool_call_id": call["start"].get("tool_call_id"),
                       "timestamp": None}
        call["end"] = {**base, "tool_status": status, "tool_output": results[0]["text"], "source_truncated": False}
        filled.append("result")
    if filled:
        call["completed_from"] = {"native": filled}
        call["shortened"] = any(e is not None and e.get("source_truncated") is True for e in (call["start"], call["end"]))


def invocation(call: dict) -> list[str]:
    """只识别工具实际执行的入口。打印、查看、帮助、脚本字符串和有歧义的复合命令均不作执行证据。"""
    event = call["start"]
    if call["name"] not in SHELL_TOOLS or event.get("source_truncated") or call.get("conflict"):
        return []
    raw = event.get("tool_input")
    if isinstance(raw, dict):
        raw = next((raw[k] for k in ("command", "cmd", "script") if isinstance(raw.get(k), str)), None)
    if not isinstance(raw, str):
        return []
    statements = [s.strip() for s in _split_shell_statements(_norm_path(raw)) if s.strip()
                  and not re.match(r"(?i)^\s*(?:cd|set-location)\s", s)]
    if len(statements) != 1:
        return []
    try:
        words = shlex.split(statements[0].removeprefix("& ").strip())
    except ValueError:
        return []
    if not words or any(w in words for w in ("--help", "-h", "--dry-run", "--check-syntax")):
        return []

    def name(v):
        return v.rsplit("/", 1)[-1].lower().removesuffix(".exe").removesuffix(".cmd")

    runner = name(words.pop(0))
    if runner == "npm":
        while words and words[0] in ("--silent", "--prefix"):
            del words[:2 if words[0] == "--prefix" else 1]
        if len(words) < 2 or words[0] != "run":
            return []
        script = {"check:component-blueprint": "check-component-blueprint.ts", "goal": "goal-runner.ts"}.get(words[1])
        return [script, *words[2:]] if script else []
    if runner == "npx" and words:
        runner = name(words.pop(0))
    if runner not in ("node", "ts-node"):
        return []
    if runner == "node" and words and words[0].endswith("/ts-node/dist/bin.js"):
        words.pop(0)
    while words and words[0] in ("-r", "--require", "--transpile-only", "--project"):
        del words[:1 if words[0] == "--transpile-only" else 2]
    if words and name(words[0]) == "hook-runner.mjs":
        words.pop(0)
    return [name(words[0]), *words[1:]] if words and not words[0].startswith("-") else []


def receipt(call: dict) -> dict:
    """只消费同次完整的工具结果。允许 CLI 在完整 JSON 前打印命令，在末尾附退出码。"""
    raw = _result(call)
    if not raw:
        return {}
    failed = (str(call["end"].get("tool_status") or "").lower() not in SUCCESS_STATUSES
              or any(int(code) != 0 for code in EXIT_CODE_RE.findall(raw)))
    if failed and invocation(call)[:2] != ["story-cli.mjs", "init"]:
        return {}
    data = _decode_receipt(EXIT_CODE_RE.sub("", raw).strip())
    # init 的失败回件也有本次来源与批次。非零退出只可证明未取得。
    return data if not failed or data.get("status") == "unavailable" and not data.get("ok") else {}


def _decode_receipt(raw: str) -> dict:
    if raw.startswith("[story init] "):
        header, *lines = raw.splitlines()
        fields = header.split(maxsplit=4)
        if len(fields) != 5:
            return {}
        result = {"feature": fields[4], "mode": fields[3], "status": fields[2], "items": [], "images": [],
                  "ok": fields[2] in {"complete", "partial"}, "missing": []}
        for line in lines:
            if line.startswith("批次 "):
                result["destination"] = line[3:]
            elif line.startswith(("source_empty ", "source_unreadable ", "source_fetch_failed ")):
                result["reason"], result["unlock_condition"] = line.split(" ", 1)
            elif line.startswith("缺项 "):
                result["missing"].append(line[3:])
            elif match := re.fullmatch(r"(原件|可读稿|图片) (.+) sha256=([a-f0-9]{64})(?: .*)?", line):
                role, path, digest = match.groups()
                if role == "原件":
                    result["items"].append({"original_path": path, "original_sha256": digest})
                elif role == "图片":
                    result["images"].append({"path": path, "sha256": digest})
                elif result["items"]:
                    result["items"][-1].update(readable_path=path, readable_sha256=digest)
        return result
    start = re.search(r"(?m)^\s*\{", raw)
    if not start:
        return {}
    try:
        doc = json.loads(raw[start.start():])
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _is_verifier(call: dict) -> bool:
    if call["name"] == "verifier" or WORK_UNIT_VERIFIER_RE.fullmatch(call["name"]):
        return True
    inp = call["start"].get("tool_input") or {}
    if not isinstance(inp, dict):
        return False
    subagent = str(inp.get("subagent_type") or inp.get("role") or "").lower()
    if call["name"] in DELEGATION_TOOLS and (subagent == "verifier" or WORK_UNIT_VERIFIER_RE.fullmatch(subagent)):
        return True
    return False


def _call_kind(call: dict) -> str:
    """调用在做什么：harness / story_register / fetch_source / archive_story / verifier / delegation / authoring / other。"""
    name, request = call["name"], _request_text(call["start"])
    command = invocation(call)
    if command and command[0] in {"fetch-source.mjs", "archive-story.mjs"}:
        return command[0][:-4].replace("-", "_")
    if name in SHELL_TOOLS and HARNESS_CMD_RE.search(request):
        return "harness"
    if name in SHELL_TOOLS and STORY_REGISTER_RE.search(request):
        return "story_register"
    if name in SHELL_TOOLS and REVIEW_CHECK_RE.search(request):
        return "review_check"
    if name in SHELL_TOOLS and DELIVER_RE.search(request):
        return "deliver"
    if name in SHELL_TOOLS and STORY_CHECK_RE.search(request):
        return "story_check"
    if _is_verifier(call):
        return "verifier"
    if name in DELEGATION_TOOLS:
        return "delegation"
    return "authoring" if name in AUTHORING_TOOLS else "other"


def _result(call: dict) -> str | None:
    """调用的输出；没有结果、同键冲突或宿主输出把它截断了时为 None，门禁结论不从它推
    （截断的输出里没看到 FAIL 不等于通过）。"""
    if call["end"] is None or call["conflict"] or call["shortened"]:
        return None
    return _output_text(call["end"])


def split_at_checkpoint(events: list[dict], run_dir: Path | None) -> int | None:
    """第一段与第二段的分界 —— **按续跑那一刻切，不按时间猜**。

    分界取 worker 在续跑时写进 `state.json` 的 `resumed_at`：它是带日期与时区的完整时刻。
    **不读 `live.jsonl` 的 `ts`**：那一列只有时分秒、没有日期，两段一旦跨过午夜
    （第一段晚上跑完、第二段第二天早上才续上）就比不出先后——实跑里就是这样。
    也不按序号切：装置的 live 与模型的 events 各有各的序号，拿一条的切另一条是巧合。

    没有 `resumed_at` 就是普通单终点，返回 None。
    """
    if run_dir is None:
        return None
    try:
        state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    mark = _ts_utc(state.get("resumed_at"))
    if mark is None:
        return None
    for i, e in enumerate(events):
        ts = _ts_utc(e.get("timestamp"))
        if ts and ts >= mark:
            return i
    return len(events)


def _native_gate_segments(request: str) -> list[tuple[str, str]]:
    """按命令分段提取所有原生门禁段（含同一命令串起两次同种门禁，如两次 harness-runner）。"""
    out: list[tuple[str, str]] = []
    for seg in _split_segments(request):
        s = seg.strip()
        if not s:
            continue
        for kind, pattern in NATIVE_GATE_PATTERNS:
            if pattern.search(s):
                out.append((kind, s))
                break
    return out


def _native_gate_kinds(call: dict) -> list[str]:
    if call["name"] not in SHELL_TOOLS:
        return []
    req = _command_text(call["start"])
    return [kind for kind, _seg in _native_gate_segments(req)]


def _native_gate_kind(call: dict) -> str | None:
    kinds = _native_gate_kinds(call)
    return kinds[0] if kinds else None


def _command_text(event: dict) -> str:
    """提取 shell 调用本身的命令串（不把 tool_input.description 等展示说明混作第二条命令）。"""
    inp = event.get("tool_input")
    if isinstance(inp, dict):
        for key in ("command", "cmd", "script"):
            val = inp.get(key)
            if isinstance(val, str) and val.strip():
                return _norm_path(val)
    return _request_text(event)


def _is_compound_command(request: str) -> bool:
    """除 cd / 变量赋值 / 纯输出落盘展示外，含多条独立执行命令时视为复合命令（非零退出或普通报错不能自动归因给门禁）。"""
    segs = [s.strip() for s in _split_segments(request) if s.strip()]
    execs = []
    for s in segs:
        low = s.lower()
        if low.startswith(("cd ", "set-location ", "$", "out-file", "out-string", "select-object")):
            continue
        execs.append(s)
    return len(execs) > 1


def _extract_native_problems(raw_out: str, check_ids: list[str]) -> tuple[list[str], list[dict]]:
    """从原生输出提取两类独立条目：需要修复的阻断问题（problems）与尚待独立核验的待闭项（pending_items）。"""
    problems: set[str] = set(check_ids)
    pending_items: list[dict] = []
    seen_pending: set[tuple[str, str]] = set()
    for m in BLOCKER_CHECK_FAIL_RE.finditer(raw_out):
        problems.add(m.group(1))
    for m in CAPABILITY_UNREADY_RE.finditer(raw_out):
        problems.add(m.group(1))
    for m in re.finditer(r"blueprint_admission_[a-z_]+|ComponentBlueprintResolutionError|component_blueprint_identity_mismatch", raw_out):
        problems.add(m.group(0))
    for m in NEXT_ITEM_RE.finditer(raw_out):
        phase_tag, item_id, action, owner = m.group(1), m.group(2), m.group(3), m.group(4).strip()
        if action == "repair":
            problems.add(item_id)
        elif action == "verify" and (item_id == "attestation_present" or item_id.startswith("open_finding:")):
            key = (phase_tag, item_id)
            if key not in seen_pending:
                seen_pending.add(key)
                pending_items.append({"phase": phase_tag, "check": item_id, "owner": owner, "action": action})
    return sorted(problems), pending_items


def _classify_native_gate_call(call: dict, call_index: int | None = None) -> dict:
    """统一原生门禁判定单真源：输出 passed / confirmed / confirmed_from_partial_output / unknown，
    并分开标注 pending_independent_review、阶段、对象与具体问题身份，供 native_blockers / gate 统计 / segment_metrics 共用。
    """
    req = _command_text(call["start"])
    gate_segs = _native_gate_segments(req) if call["name"] in SHELL_TOOLS else []
    kinds = [k for k, _s in gate_segs]
    kind = kinds[0] if kinds else call.get("kind") or "harness"
    compound = _is_compound_command(req)
    multi_gate = len(gate_segs) > 1
    if multi_gate:
        seg_phases = {
            _flag(seg, "phase") or ("blueprint" if gk in ("blueprint_check", "design_prepare")
                                    else ("change_unit" if gk == "change_unit_check" else None))
            for gk, seg in gate_segs
        }
        seg_objs = {_flag(seg, "feature") or _flag(seg, "blueprint") or _flag(seg, "change-unit") for _gk, seg in gate_segs}
        phase = next(iter(seg_phases)) if len(seg_phases) == 1 else None
        target_object = next(iter(seg_objs)) if len(seg_objs) == 1 else None
    else:
        seg_src = gate_segs[0][1] if gate_segs else req
        phase = _flag(seg_src, "phase") or ("blueprint" if kind in ("blueprint_check", "design_prepare")
                                            else ("change_unit" if kind == "change_unit_check" else None))
        target_object = _flag(seg_src, "feature") or _flag(seg_src, "blueprint") or _flag(seg_src, "change-unit")
    raw_out = _output_text(call["end"]) if call["end"] is not None else ""
    exits = [int(m.group(1)) for m in EXIT_CODE_RE.finditer(raw_out)]
    exit_code = exits[-1] if exits else None
    tool_status = str((call["end"] or {}).get("tool_status") or "")
    check_ids = sorted({m.group(3) for m in CHECK_LINE_RE.finditer(raw_out) if m.group(1) == "FAIL"})
    verdicts = HARNESS_SUMMARY_VERDICT_RE.findall(raw_out)
    blockers = [int(x) for x in HARNESS_SUMMARY_BLOCKER_RE.findall(raw_out)]
    banner_fail_counts = [int(x) for x in HARNESS_FAIL_BANNER_RE.findall(raw_out)]
    has_pass_banner = bool(HARNESS_PASS_BANNER_RE.search(raw_out))
    closure_statuses = HARNESS_CLOSURE_STATUS_RE.findall(raw_out)
    next_actions = HARNESS_NEXT_ACTION_RE.findall(raw_out)
    problems, pending_items = _extract_native_problems(raw_out, check_ids)
    pending_independent_review = bool(
        pending_items
        or any(a.startswith("run_verifier") for a in next_actions)
        or bool(PENDING_VERIFIER_RE.search(raw_out))
    )
    if phase is None and pending_items and not multi_gate:
        phase = pending_items[0]["phase"]

    base = {
        "call_index": call_index,
        "tool_call_id": call["start"].get("tool_call_id"),
        "kind": kind,
        "kinds": kinds,
        "phase": phase,
        "target_object": target_object,
        "compound": compound,
        "multi_gate_compound": multi_gate,
        "exit_code": exit_code,
        "check_ids": check_ids,
        "problems": problems,
        "pending_independent_review": pending_independent_review,
        "pending_items": pending_items,
        "closure_status": closure_statuses[-1] if closure_statuses else None,
        "next_action": next_actions[-1] if next_actions else None,
    }

    if call["end"] is None or call["conflict"]:
        return {**base, "status": "unknown", "reason": "missing_or_conflicting_result"}
    if BACKGROUND_TIMEOUT_RE.search(raw_out):
        return {**base, "status": "unknown", "reason": "shell_background_timeout"}
    # 同一 shell 调用串联多个原生门禁（含多次同种门禁）：合并输出无法可靠拆绑到单个阶段/对象，保守记 unknown
    if multi_gate:
        return {**base, "status": "unknown", "reason": "compound_multi_gate_unattributed"}

    has_fail_verdict = ("FAIL" in verdicts) or any(b > 0 for b in blockers) or bool(banner_fail_counts)
    has_structured_blocker = bool(STRUCTURED_BLOCKER_RE.search(raw_out)) or bool(problems)
    has_explicit_pass = (
        (("PASS" in verdicts) and not any(b > 0 for b in blockers) and "FAIL" not in verdicts)
        or (has_pass_banner and not has_fail_verdict)
    )
    nonzero = (exit_code is not None and exit_code != 0) or (tool_status not in SUCCESS_STATUSES)

    # 明确原生阻断证据（优先于单次普通报错）
    if has_fail_verdict or has_structured_blocker:
        return {
            **base,
            "status": "confirmed_from_partial_output" if call["shortened"] else "confirmed",
            "reason": "native_blocker_evidence",
        }
    # 明确原生通过（含 blocker_count=0 且 NEXT 仍有独核待闭的情形：通过与待独核分别记录，不误判阻断）
    if has_explicit_pass and not nonzero:
        return {
            **base,
            "status": "passed",
            "reason": "native_pass_pending_independent_review" if pending_independent_review else "native_pass",
        }
    # 单命令普通 Error / 非零退出（仅在非复合、非截断时可归因给当前门禁）
    if not compound and not call["shortened"] and (nonzero or bool(SINGLE_CMD_ERROR_RE.search(raw_out))):
        return {
            **base,
            "status": "confirmed",
            "reason": "nonzero_single_gate_exit",
        }
    # 复合命令含非零退出，或截断且无明确通过/阻断签名 -> unknown
    if nonzero and compound:
        return {**base, "status": "unknown", "reason": "compound_nonzero_unattributed"}
    if call["shortened"]:
        return {**base, "status": "unknown", "reason": "truncated_without_blocker_signature"}
    return {
        **base,
        "status": "passed",
        "reason": "native_pass_pending_independent_review" if pending_independent_review else "completed_without_blocker",
    }


def _analyze_native_blockers(calls: list[dict]) -> dict:
    """按统一原生判定汇总所有原生门禁调用：分列 confirmed / passed(+pending_independent_review) / unknown，
    并仅对具名具体问题按 (phase, target_object, problem) 追踪重开；无具体问题 ID 的泛化失败单列，不充数重开。
    """
    items: list[dict] = []
    by_kind: Counter[str] = Counter()
    passed_count = 0
    pending_review_count = 0
    unknown_count = 0
    # 仅按 (phase, target_object, concrete_problem) 追踪重开
    problem_state: dict[tuple[str, str, str], dict] = {}
    generic_failures: list[dict] = []

    for idx, call in enumerate(calls):
        if _native_gate_kind(call) is None:
            continue
        verdict = _classify_native_gate_call(call, idx)
        items.append(verdict)
        st = verdict["status"]
        phase_key = verdict["phase"] or "unknown_phase"
        obj_key = verdict["target_object"] or "unknown_object"
        if st in ("confirmed", "confirmed_from_partial_output"):
            by_kind[verdict["kind"]] += 1
            if not verdict["problems"]:
                generic_failures.append({
                    "call_index": idx,
                    "tool_call_id": verdict["tool_call_id"],
                    "kind": verdict["kind"],
                    "phase": phase_key,
                    "target_object": obj_key,
                    "reason": verdict["reason"],
                })
            for prob in verdict["problems"]:
                pkey = (phase_key, obj_key, prob)
                rec = problem_state.get(pkey)
                if rec is None:
                    problem_state[pkey] = {
                        "phase": phase_key,
                        "target_object": obj_key,
                        "problem": prob,
                        "first_call_index": idx,
                        "last_call_index": idx,
                        "occurrences": 1,
                        "resolved_before_reopen": False,
                        "reopened": False,
                        "currently_open": True,
                    }
                else:
                    rec["occurrences"] += 1
                    rec["last_call_index"] = idx
                    if not rec["currently_open"]:
                        rec["reopened"] = True
                        rec["resolved_before_reopen"] = True
                    rec["currently_open"] = True
        elif st == "passed":
            passed_count += 1
            if verdict["pending_independent_review"]:
                pending_review_count += 1
            # 同一 (phase, target_object) 通过且未报该问题 -> 标记为已解决
            for (pk, ok, _prob), rec in problem_state.items():
                if pk == phase_key and ok == obj_key and rec["currently_open"]:
                    rec["currently_open"] = False
                    rec["resolved_at_call_index"] = idx
        else:
            unknown_count += 1

    reopened_items = [r for r in problem_state.values() if r["reopened"]]
    unresolved_items = [r for r in problem_state.values() if r["currently_open"]]
    return {
        "confirmed_count": sum(by_kind.values()),
        "passed_count": passed_count,
        "pending_independent_review_count": pending_review_count,
        "unknown_count": unknown_count,
        "by_kind": dict(by_kind),
        "items": items,
        "reopen_tracking": {
            "tracked_problems": len(problem_state),
            "reopened_count": len(reopened_items),
            "unresolved_count": len(unresolved_items),
            "reopened_items": reopened_items,
            "problems": list(problem_state.values()),
            "generic_or_unattributed_failures": generic_failures,
        },
    }


def _gate_failed(call: dict, output: str) -> bool:
    """一次有结果的门禁调用没过：harness 复用统一原生判定，其它门禁按各自结果契约判。"""
    if call["kind"] == "harness":
        v = _classify_native_gate_call(call)
        return v["status"] in ("confirmed", "confirmed_from_partial_output")
    if call["kind"] == "review_check":
        fails = any(m.group(1) in {"fail", "report_invalid"} for m in REVIEW_RESULT_RE.finditer(output))
    else:
        fails = bool(REGISTER_FAIL_RE.search(output))
    exits = [int(m.group(1)) for m in EXIT_CODE_RE.finditer(output)]
    nonzero_single = bool(exits and exits[-1] != 0 and not _is_compound_command(_request_text(call["start"])))
    return fails or nonzero_single or str(call["end"].get("tool_status") or "") not in SUCCESS_STATUSES


#: 取知识任务的命令（story-knowledge 的入口）
KNOWLEDGE_TASK_RE = re.compile(r"knowledge-task\.mjs")
#: 第 4 块每份送到的正文：位置行与「下面是」行（knowledge-task.mjs::knowledgeBlock）
BODY_AT_RE = re.compile(r"^- 位置：`([^`]+)`", re.MULTILINE)
BODY_PART_RE = re.compile(r"^- 下面是：(全文|前言与(上篇|下篇))", re.MULTILINE)


def _flag(request: str, name: str) -> str | None:
    """命令里 `--name value` 或 `--name=value` 的值：不加引号、单引号、双引号三种写法都认，去掉外层引号、保留引号里的空格，
    不加引号时遇 shell 分隔符（`;`/`&`/`|` 等）即止；没出现、空值或引号没闭合时是 None（判不了），不猜默认值。"""
    m = re.search(rf"--{name}(?:=|\s+)(?:'([^']*)'|\"([^\"]*)\"|([^\s'\";&|()<>]+))", request)
    value = next((g for g in m.groups() if g is not None), None) if m else None
    return value or None


def knowledge_deliveries(calls: list[dict]) -> list[dict]:
    """每次取知识任务送到了什么：对象、动作、读者，输出的 UTF-8 字节，送到正文的文件与篇（全文 / 上篇 / 下篇）。
    输出没取到、冲突或被截断时字节与正文都是 None（不是 0）；字节少不等于 token 或耗时少，也不说明用对了知识。"""
    rows = []
    for call in calls:
        request = _request_text(call["start"])
        if call["name"] not in SHELL_TOOLS or not KNOWLEDGE_TASK_RE.search(request):
            continue
        output = _result(call)
        bodies = None
        if output is not None:
            at = BODY_AT_RE.findall(output)
            parts = [m.group(2) or "全文" for m in BODY_PART_RE.finditer(output)]
            bodies = [{"file": f, "part": part} for f, part in zip(at, parts)] if len(at) == len(parts) else None
        rows.append({"target": _flag(request, "feature") or _flag(request, "blueprint"), "action": _flag(request, "action"),
                     "audience": _flag(request, "audience"), "bytes": len(output.encode("utf-8")) if output is not None else None,
                     "bodies": bodies})
    return rows


def _owners(calls: list[dict]) -> dict[int, dict]:
    """事件位置 → 它所属的调用；事件间隔按调用的用途归属。"""
    return {index: call for call in calls for index in call["indices"]}


def _union_seconds(intervals: list[tuple[datetime, datetime]]) -> float | None:
    """若干时间区间的**并集**秒数；一个可核区间都没有时是 None（未知，不是 0）。

    并发调用的区间相互交叠：相加会把一段时间算两次，逐个相减也会把交叠部分重复扣两次。
    这里先并集再量长度，跨来源（工具、子任务、返修）同样适用。
    """
    def _norm(dt: datetime) -> datetime:
        return dt.astimezone(timezone.utc) if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)

    spans = sorted(
        (_norm(start), _norm(end))
        for start, end in intervals
        if start is not None and end is not None and _norm(end) >= _norm(start)
    )
    if not spans:
        return None
    total = 0.0
    cur_start, cur_end = spans[0]
    for start, end in spans[1:]:
        if start > cur_end:
            total += (cur_end - cur_start).total_seconds()
            cur_start, cur_end = start, end
        elif end > cur_end:
            cur_end = end
    total += (cur_end - cur_start).total_seconds()
    return round(total, 1)


def segment_metrics(events: list[dict], calls: list[dict], lo: int, hi: int) -> dict:
    """一段（``events[lo:hi]``）的效率观测：时长、模型与工具时间、verifier 次数与耗时、首次门禁与首次登记、返工时长。

    调用先在整份输入里归并，再按**开始**所在的段归属，跨段的调用不拆成两次。
    非工具事件间隔与工具事件间隔都是**相邻事件间隔的近似值**（间隔归给本条事件），不是实测 span，
    也不称纯推理：非工具间隔里混着模型推理、宿主准备、等待与事件空档。
    首次门禁、登记与返工只看有结果的调用，按结果到达的先后算；返工时长是一次门禁或登记没过到下一次同类通过之间的分钟数，
    多类同时未过时按**并集**算，交叠窗口不重复计。等人时间由驱动器累计，只有全程数。
    """
    owners = _owners(calls)
    has_start = lo < hi and _ts_utc(events[lo].get("timestamp")) is not None
    stamps = [t for t in (_ts_utc(e.get("timestamp")) for e in events[lo:hi]) if t]
    nontool_gap = tool_gap = verifier_gap = 0.0
    prev = None
    for index in range(lo, hi):
        e = events[index]
        ts = _ts_utc(e.get("timestamp"))
        gap = (ts - prev).total_seconds() if (ts and prev) else 0.0
        prev = ts or prev
        if e.get("type") != "tool":
            nontool_gap += gap
            continue
        tool_gap += gap
        if index in owners and owners[index]["kind"] == "verifier":
            verifier_gap += gap
    mine = [call for call in calls if lo <= call["start_index"] < hi]
    intervals = [(_ts_utc(call["start"].get("timestamp")), _ts_utc((call["end"] or {}).get("timestamp")))
                 for call in mine if call["end"] is not None]
    first = {"harness": None, "story_register": None}
    failing_since: dict[tuple[str, str, str], datetime] = {}
    rework_intervals: list[tuple[datetime, datetime]] = []
    pending_independent_review_rounds = 0
    comparable = False  # 有没有可判的门禁/登记结果：没有时返修是未知，不是「没返修」
    for call in sorted(mine, key=lambda c: c["end_index"] if c["end_index"] is not None else c["start_index"]):
        kind = call["kind"]
        if kind not in first:
            continue
        if kind == "harness":
            verdict = _classify_native_gate_call(call)
            if verdict["status"] == "unknown":
                continue
            comparable = True
            ts = _ts_utc((call["end"] or {}).get("timestamp"))
            status = str((call["end"] or {}).get("tool_status") or "")
            passed = verdict["status"] == "passed"
            if passed and verdict["pending_independent_review"]:
                pending_independent_review_rounds += 1
            fails = len(verdict["problems"])
            if first[kind] is None:
                first[kind] = {"fail_count": fails, "status": status}
            win_key = (kind, verdict["phase"] or "unknown_phase", verdict["target_object"] or "unknown_object")
        else:
            output = _result(call)
            if output is None:
                continue
            comparable = True
            ts = _ts_utc(call["end"].get("timestamp"))
            status = str(call["end"].get("tool_status") or "")
            fails = len(REGISTER_FAIL_RE.findall(output))
            if first[kind] is None:
                first[kind] = {"fail_count": fails, "status": status}
            passed = not fails and status in SUCCESS_STATUSES
            win_key = (kind, "story", _flag(_command_text(call["start"]), "feature") or "unknown_object")
        if not passed and win_key not in failing_since and ts:
            failing_since[win_key] = ts
        elif passed and win_key in failing_since and ts:
            rework_intervals.append((failing_since.pop(win_key), ts))
    rework = _union_seconds(rework_intervals)
    if rework is None and comparable:
        rework = 0.0  # 有可判结果、没有未过→通过的窗口：这才是「没返修」
    return {
        "duration_min": round((stamps[-1] - stamps[0]).total_seconds() / 60, 1) if (has_start and len(stamps) > 1) else None,
        "nontool_gap_sec": round(nontool_gap, 1),
        "tool_gap_sec": round(tool_gap, 1),
        "tool_interval_sec": _union_seconds(intervals),
        "verifier_runs": sum(call["kind"] == "verifier" for call in mine),
        "verifier_gap_sec": round(verifier_gap, 1),
        "delegations_unresolved": sum(call["kind"] == "delegation" for call in mine),
        "first_harness": first["harness"],
        "first_story_register": first["story_register"],
        "pending_independent_review_rounds": pending_independent_review_rounds,
        "rework_min": round(rework / 60, 1) if rework is not None else None,
    }


def _find_host_isolation_resolution(rec: dict, run_id: str) -> dict | None:
    """在 suite Case 记录及其历史 attempt 中查找绑定到指定 run_id 的宿主隔离裁定。"""
    if not isinstance(rec, dict) or not run_id:
        return None
    res = rec.get("host_isolation_resolution")
    if isinstance(res, dict) and str(res.get("run_id") or "") == run_id:
        return res
    for attempt in reversed(rec.get("attempts") or []):
        if not isinstance(attempt, dict):
            continue
        ares = attempt.get("host_isolation_resolution")
        if isinstance(ares, dict) and str(ares.get("run_id") or "") == run_id:
            return ares
    return None


def _apply_suite_host_isolation_resolution(target_run: Path, isolation: dict) -> None:
    """将同 suite/case/run 的有效宿主隔离裁定合入量测隔离结果：
    - 宿主已确认污染持久生效（即使最新扫描干净或仅待核），禁评且同步 contaminated_segments；
    - 宿主精确 clear_pending 匹配当前原始待核集合时，清除待核阻断（保留原 findings 可溯源）；
    - 待核集变化、他案/他轮裁定或独立单 run 无对应 suite 登记时，原样保留扫描事实。"""
    suite_run_dir = (
        target_run.parent.parent
        if target_run.name.endswith(".review") and target_run.parent.name == "checkpoints"
        else target_run
    )
    import run_case as rc  # noqa: PLC0415
    rec, auto_err, in_suite_layout = rc._discover_suite_record_for_checkpoints(suite_run_dir / "checkpoints")
    if not in_suite_layout or auto_err or not isinstance(rec, dict):
        return
    run_id = suite_run_dir.name
    res = _find_host_isolation_resolution(rec, run_id)
    if not isinstance(res, dict):
        return
    checkpoint_point = (
        target_run.name[:-len(".review")]
        if (target_run.name.endswith(".review") and target_run.parent.name == "checkpoints")
        else None
    )
    if (
        res.get("disposition") in ("confirmed_contaminated", "preserved_contaminated")
        or res.get("formal_scoring_allowed") is False
    ):
        if checkpoint_point is not None and not rc._resolution_applies_to_segment(
            res, run_id=run_id, segment=checkpoint_point
        ):
            return
        segs = list(isolation.get("contaminated_segments") or [])
        for seg in list(res.get("contaminated_segments") or []) or ["whole"]:
            if seg and seg not in segs:
                segs.append(seg)
        isolation["contaminated"] = True
        isolation["contaminated_segments"] = segs
        isolation["host_confirmed_contaminated"] = True
        isolation["host_isolation_resolution"] = dict(res)
        if res.get("cause"):
            isolation["cause"] = res.get("cause")
        if res.get("cause_status"):
            isolation["cause_status"] = res.get("cause_status")
        if res.get("leak_vector") is not None:
            isolation["leak_vector"] = res.get("leak_vector")
        isolation["policy_note"] = "已被宿主确认隔离污染，停止正式效果评价，仅保留事后诊断（TEST §6.2）"
        return
    if res.get("disposition") == "cleared" and not isolation.get("contaminated"):
        raw_pending = list(isolation.get("pending_host_check") or [])
        if raw_pending:
            sig = rc._pending_isolation_signature(run_id, len(raw_pending), raw_pending)
            if str(res.get("pending_signature") or "") == sig:
                isolation["cleared_pending_host_check"] = raw_pending
                isolation["pending_host_check"] = []
                isolation["pending_host_check_cleared"] = True
                isolation["host_isolation_resolution"] = dict(res)


def _collect_review_lifecycle(calls: list[dict], target_run: Path | None) -> dict:
    """只读提取真实 CLI 收件（review --receive）、准入（--admit）与保全 state.json 事实，绝不拿文件数或完成态代签。"""
    receive_calls = 0
    admit_calls = 0
    all_receives_bound = True
    received_tasks: set[str] = set()
    for call in calls:
        if call.get("name") not in SHELL_TOOLS:
            continue
        req = _request_text(call["start"])
        out = _result(call)
        status = str((call.get("end") or {}).get("tool_status") or "")
        ok = (out is not None) and (not _gate_failed(call, out)) and (status in SUCCESS_STATUSES)
        if REVIEW_RECEIVE_RE.search(req) and ok:
            receive_calls += 1
            tflag = _flag(req, "task")
            if tflag:
                received_tasks.add(_writer_path(tflag))
            else:
                all_receives_bound = False
        if REVIEW_ADMIT_RE.search(req) and ok:
            admit_calls += 1

    state_present = False
    blueprint_admitted: bool | None = None
    admitted_round_id: int | None = None
    admitted_task_sha256: str | None = None
    admitted_task_path: str | None = None
    reviews_by_task: dict[str, dict] = {}
    any_state_received = False
    if target_run is not None:
        cand_states: list[Path] = []
        art_features = target_run / "artifact" / "doc" / "features"
        if art_features.is_dir():
            cand_states.extend(sorted(art_features.glob("*/AR/story-src/state.json")))
        art_single = target_run / "artifact" / "AR" / "story-src" / "state.json"
        if art_single.is_file():
            cand_states.append(art_single)
        for st_path in cand_states:
            try:
                st = json.loads(st_path.read_text(encoding="utf-8").lstrip("\ufeff"))
            except (OSError, UnicodeDecodeError, ValueError):
                continue
            if not isinstance(st, dict):
                continue
            state_present = True
            bp = st.get("blueprint")
            if isinstance(bp, dict):
                adm_obj = bp.get("admission")
                if isinstance(adm_obj, dict) and adm_obj.get("status") == "pass":
                    blueprint_admitted = True
                elif isinstance(bp.get("admitted"), bool):
                    blueprint_admitted = bp["admitted"]
                elif bp.get("admitted_round_id") is not None:
                    blueprint_admitted = True
                elif blueprint_admitted is None:
                    blueprint_admitted = False
                if isinstance(bp.get("admitted_round_id"), int):
                    admitted_round_id = bp["admitted_round_id"]
                if isinstance(bp.get("admitted_task_sha256") or bp.get("task_sha256"), str):
                    admitted_task_sha256 = str(bp.get("admitted_task_sha256") or bp.get("task_sha256"))
                if isinstance(bp.get("task"), str) and bp["task"].strip():
                    admitted_task_path = _writer_path(bp["task"])
            for rev in st.get("reviews") or []:
                if not isinstance(rev, dict):
                    continue
                is_bp_q = (rev.get("kind") == "blueprint_questioning") or (rev.get("kind") is None and "questioning" in str(rev.get("task") or ""))
                if not is_bp_q:
                    continue
                t_norm = _writer_path(rev["task"]) if rev.get("task") else None
                rec = rev.get("received")
                has_rec = isinstance(rec, dict) and bool(rec)
                if has_rec:
                    any_state_received = True
                    if t_norm:
                        received_tasks.add(t_norm)
                if t_norm:
                    reviews_by_task[t_norm] = {
                        "round_id": rev.get("round_id"),
                        "task_sha256": rev.get("task_sha256"),
                        "report": _writer_path(rev["report"]) if rev.get("report") else None,
                        "report_sha256": rec.get("report_sha256") if has_rec else None,
                        "superseded": bool(rev.get("superseded")),
                        "disposition": rev.get("disposition"),
                        "received": has_rec,
                        "blocker_count": rec.get("blocker_count") if has_rec else None,
                    }
            if blueprint_admitted is None and reviews_by_task:
                blueprint_admitted = False
            q_obj = st.get("questioning")
            if isinstance(q_obj, dict) and q_obj.get("received") and q_obj.get("task"):
                any_state_received = True
                received_tasks.add(_writer_path(q_obj["task"]))
    return {
        "calls_known": True,
        "receive_calls": receive_calls,
        "admit_calls": admit_calls,
        "all_receives_bound": all_receives_bound,
        "received_tasks": received_tasks,
        "state_present": state_present,
        "blueprint_admitted": blueprint_admitted,
        "admitted_round_id": admitted_round_id,
        "admitted_task_sha256": admitted_task_sha256,
        "admitted_task_path": admitted_task_path,
        "reviews_by_task": reviews_by_task,
        "any_state_received": any_state_received,
    }


def _extract_receipt_dicts(text: str) -> list[dict]:
    dec = json.JSONDecoder()
    out: list[dict] = []
    idx = 0
    while idx < len(text):
        pos = text.find("{", idx)
        if pos < 0:
            break
        try:
            obj, end = dec.raw_decode(text, pos)
            if isinstance(obj, dict):
                out.append(obj)
            idx = max(end, pos + 1)
        except json.JSONDecodeError:
            idx = pos + 1
    return out


def _resolve_preserved_report_file(run_dir: Path | None, rel_path: str | None) -> Path | None:
    if run_dir is None or not rel_path:
        return None
    art = run_dir / "artifact"
    if not art.is_dir():
        return None
    norm = _writer_path(rel_path).lstrip("./")
    cands = [norm]
    m = re.match(r"^doc/features/[^/]+/(.+)$", norm)
    if m:
        cands.append(m.group(1))
    for sub in cands:
        cand = art / sub
        if cand.is_file():
            return cand
    return None


def _closing_valid_receipt(prompt: str, reply: dict, settled: str, row: dict,
                           *, run_dir: Path | None = None, rev_info: dict | None = None) -> Any:
    if settled == "unknown" or reply.get("source_truncated"):
        return "unknown"
    if not reply.get("reply_received"):
        return False
    text = str(reply.get("reply") or "")
    if row.get("role") == "story_review":
        actual = row.get("actual_report") or {}
        if actual.get("verified") is True and actual.get("basis") != "recorded_report":
            return True
    is_q = row.get("role") == "questioning"
    expected_report = row.get("expected_report_file") or ((rev_info or {}).get("report") if is_q else None)
    if not expected_report and is_q and row.get("task_path"):
        expected_report = _writer_path(Path(str(row["task_path"])).parent / "reply.md")
    exp_norm = _writer_path(expected_report).lstrip("./") if expected_report else None
    exp_base = Path(exp_norm).name if exp_norm else None
    saw_receipt_candidate = False
    for obj in _extract_receipt_dicts(text):
        if "report_path" not in obj and "sha256" not in obj:
            continue
        saw_receipt_candidate = True
        rp = obj.get("report_path")
        sha = obj.get("sha256")
        if not isinstance(rp, str) or not rp.strip():
            continue
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha.strip().lower()):
            continue
        sha_norm = sha.strip().lower()
        # 蓝图质询四字段全部必选；其他角色若有则同样严核
        if is_q:
            if obj.get("status") != "ok":
                continue
            bc = obj.get("blocker_count")
            if isinstance(bc, bool) or not isinstance(bc, int) or bc < 0:
                continue
        else:
            if "status" in obj and obj.get("status") != "ok":
                continue
            if "blocker_count" in obj and (
                isinstance(obj.get("blocker_count"), bool)
                or not isinstance(obj.get("blocker_count"), int)
                or obj.get("blocker_count") < 0
            ):
                continue
        rp_norm = _writer_path(rp).lstrip("./")
        if exp_norm:
            bare_match = ("/" not in rp_norm) and (rp_norm == exp_base)
            if rp_norm != exp_norm and not bare_match:
                continue
        if is_q:
            disk_file = _resolve_preserved_report_file(run_dir, exp_norm or (rp_norm if "/" in rp_norm else None))
            if disk_file is not None:
                try:
                    actual_sha = hashlib.sha256(disk_file.read_bytes()).hexdigest()
                except OSError:
                    actual_sha = None
                if actual_sha is not None and actual_sha != sha_norm:
                    continue
            state_sha = (rev_info or {}).get("report_sha256")
            if isinstance(state_sha, str) and re.fullmatch(r"[0-9a-f]{64}", state_sha.strip().lower()):
                if sha_norm != state_sha.strip().lower():
                    continue
        return True
    if is_q:
        return False if (saw_receipt_candidate or text.strip()) else "unknown"
    if row.get("role") == "story_review" and row.get("actual_report"):
        return False
    return "unknown"


def _input_metrics(events: list[dict]) -> dict:
    """只加明确的用量，context_total 是占用。缓存命中也不等于本次第一次看到的内容。"""
    totals = Counter()
    known = Counter()
    snapshots = []
    count = 0
    for event in events:
        if event.get("type") != "usage":
            continue
        count += 1
        usage = event.get("usage")
        if not isinstance(usage, dict):
            usage = {}

        def token(key, other):
            value = usage.get(key, event.get(other))
            return value if type(value) is int and value >= 0 and not event.get("source_truncated") else None

        sample = token("context_total", "context_tokens")
        if sample is not None:
            snapshots.append(sample)
        for label, value in (("input_tokens", token("input", "input_tokens")),
                             ("new_input_tokens", token("new_input", "new_input_tokens")),
                             ("cache_read_tokens", token("cache_read", "cache_read_tokens"))):
            if value is not None:
                totals[label] += value
                known[label] += 1
    return {"usage_events": count, "context_snapshots": snapshots,
            **{label: totals[label] if count and known[label] == count else None
               for label in ("input_tokens", "new_input_tokens", "cache_read_tokens")},
            "observed_tokens": dict(totals), "unknown_input_events": count - known["input_tokens"]}


def _action_metrics(events: list[dict], calls: list[dict]) -> tuple[dict, dict]:
    counts = {kind: dict(started=0, ended=0, valid=0, accepted=0, issued=0, unknown=0)
              for kind in ("fetch_source", "archive_story", "work_unit_verifier")}
    accepted, issued, seen_invocations, reads = set(), set(), set(), Counter()
    first = None
    for call in calls:
        cmd = invocation(call)
        kind = call["kind"]
        data = receipt(call) if cmd or kind == "verifier" else {}
        if call["name"] in ("read", "read_file", "read_image") and _result(call) and not _gate_failed(call, _result(call)):
            reads[_facts(call["start"])] += 1
        params = call["start"].get("tool_input")
        params = params if isinstance(params, dict) else {}
        if kind == "verifier" and WORK_UNIT_VERIFIER_RE.fullmatch(
                str(params.get("subagent_type") or params.get("role") or call["name"])):
            kind = "work_unit_verifier"
        if kind in counts:
            row = counts[kind]
            row["started"] += 1
            end = call["end"] or {}
            ended = bool(end.get("tool_status") or end.get("tool_output") is not None)
            row["ended"] += int(ended)
            row["unknown"] += int(not ended or _result(call) is None)
            valid = (kind == "fetch_source" and data.get("status") == "success" and data.get("materialization")
                     or kind == "archive_story" and data.get("status") == "success" and data.get("receipt")
                     or kind == "work_unit_verifier" and data.get("results"))
            row["valid"] += int(bool(valid))
        if not cmd or not data:
            continue
        if cmd[0] in ("goal-mode-entry.ts", "goal-runner.ts", "check-component-blueprint.ts"):
            src = data.get("external_source") or {}
            if not isinstance(src, dict):
                continue
            if (("--prepare-source" in cmd or "--prepare-run" in cmd)
                    and src.get("materialization") and re.fullmatch("[a-f0-9]{64}", str(src.get("materialization_sha256")))
                    and not src.get("waiting")
                    and (data.get("type") == "design_source_prepared" or data.get("status") == "PREPARED")):
                key = ("fetch_source", src["materialization"], src["materialization_sha256"])
                if key not in accepted:
                    accepted.add(key)
                    counts["fetch_source"]["accepted"] += 1
            if ("--deliver-publication" in cmd and data.get("status") == "archived" and data.get("document")
                    and isinstance(data.get("receipt"), str) and data["receipt"]):
                key = ("archive_story", data["receipt"])
                if key not in accepted:
                    accepted.add(key)
                    counts["archive_story"]["accepted"] += 1
            run = data.get("run_id")
            if not run:
                continue
            row = counts["work_unit_verifier"]
            if (data.get("phase") == "work-unit-verifier" and data.get("type") == "phase_execute_request"
                    and data.get("attempt_id")):
                key = (run, data["attempt_id"])
                if key not in issued:
                    issued.add(key)
                    row["issued"] += 1
            observation = data.get("observation") or {}
            if not isinstance(observation, dict) or data.get("duplicate"):
                continue
            fact = observation.get("invocation") or {}
            invoke_id = observation.get("invoke_id")
            if (not isinstance(fact, dict) or not invoke_id or fact.get("invoke_id") != invoke_id
                    or fact.get("phase") != "work-unit-verifier"):
                continue
            key = ("work_unit_verifier", run, invoke_id)
            if fact.get("type") in ("agent_invoke_start", "agent_invoke_end") and key not in seen_invocations:
                seen_invocations.add(key)
                row["started"] += 1
            if observation.get("settled") and fact.get("type") == "agent_invoke_end":
                if (*key, "end") not in seen_invocations:
                    seen_invocations.add((*key, "end"))
                    row["ended"] += 1
                    row["valid"] += int(fact.get("status") == "passed" and not fact.get("write_evidence_rejected"))
                if data.get("type") == "goal_session_report_received" and key not in accepted:
                    accepted.add(key)
                    row["accepted"] += 1
        # 有正式采用结果的选择才定位决定。无法证明的场合留给人读原件。
        answer = data.get("answer") or {}
        if (first is None and cmd[:2] == ["story-cli.mjs", "decide"] and data.get("ok") is True
                and data.get("idempotent") is False and isinstance(answer, dict) and answer.get("basis")
                and answer.get("choice") and (data.get("gate") or {}).get("decision") == answer["choice"]):
            first = call["start_index"]
    before = _input_metrics(events[:first]) if first is not None else {}
    return counts, {
        "first_tool_event_index": calls[0]["start_index"] if calls else None,
        "decision_event_index": first, "needs_review": first is None,
        "decision_basis": "accepted_material_choice" if first is not None else "需核实接收者实际选择和使用的原件",
        "tool_calls_before": sum(c["start_index"] < first for c in calls) if first is not None else None,
        "usage_events_before": before.get("usage_events"),
        "cumulative_input_tokens_before": before.get("input_tokens"),
        "new_input_tokens_before": before.get("new_input_tokens"),
        "cache_read_tokens_before": before.get("cache_read_tokens"),
        "repeated_reads": sum(n - 1 for n in reads.values()),
    }


def measure(events_path: Path, *, run_dir: Path | None = None) -> dict:
    target_run = run_dir or events_path.parent
    checkpoint_integrity: dict | None = None
    if target_run.name.endswith(".review") and target_run.parent.name == "checkpoints":
        point_name = target_run.name[:-len(".review")]
        import run_case as rc  # noqa: PLC0415
        checkpoint_integrity = rc.verify_checkpoint_bundle(
            target_run.parent, point_name, check_review_events_isolation=False
        )
        if not checkpoint_integrity.get("physical_ownership_ok", True):
            findings = [
                {
                    "line": 0,
                    "segment": "whole",
                    "role": "checkpoint",
                    "session_id": None,
                    "call_id": None,
                    "tool": "checkpoint_integrity",
                    "kind": "checkpoint_integrity_error",
                    "access": "needs_review",
                    "resolved_path": str(target_run),
                    "evidence": str(err_msg)[:240],
                    "truncated_needs_host_check": False,
                    "outcome_detail": str(err_msg),
                }
                for err_msg in checkpoint_integrity.get("errors") or []
            ]
            return {
                "events": 0,
                "events_read": 0,
                "duration_min": None,
                "segments": {},
                "tool_calls": 0,
                "tools": [],
                "incomplete_tool_events": [],
                "isolation_boundary": {
                    "contaminated": False,
                    "findings": findings,
                    "pending_host_check": list(findings),
                },
                "checkpoint_integrity": checkpoint_integrity,
                "formal_scoring_allowed": False,
                "aborted_before_first_read": True,
            }

    events = list(_iter_events(events_path))
    if not events:
        raise SystemExit(f"[measure_run] {events_path} 里没有可解析的事件——不是「指标为零」，是读不到数据")

    sessions = _native_sessions(target_run)
    native: dict[str, list[dict]] = {}
    for _parent, info in sessions["read"]:
        for one in info.get("calls") or []:
            native.setdefault(str(one.get("callId")), []).append(one)
    calls, incomplete = tool_call_view(events, native)
    owners = _owners(calls)
    reads_rule = 0            # 读框架/扩展的规则文本
    reads_own = 0             # 读自己的产物
    reads_checker = 0         # 读 checker 源码
    bash_unclassified = 0     # 提到规则路径、却既不是读也不是跑门禁的 shell 调用（执行脚本等）
    tools = Counter(call["name"] for call in calls)
    context_first = context_last = None
    harness_runs = 0
    gate_rounds_with_fail = 0
    #: 按种类的门禁结论：同一调用一次，结果读不出（没结果、冲突、截断）记 unknown
    gate_fail_by_kind = {"harness": 0, "story_register": 0, "story_check": 0, "review_check": 0, "deliver": 0}
    gate_unknown_by_kind = dict.fromkeys(gate_fail_by_kind, 0)
    review_results: Counter[str] = Counter()
    check_fail_counts: Counter[str] = Counter()
    # 分段耗时：「上一条事件到本条事件的间隔」按本条所属调用的用途归属，是**近似**，
    # 字段名带 _gap_sec 明说这一点——不把近似值包装成实测值。
    gap_by_kind: dict[str, float] = {"gate": 0.0, "verifier": 0.0, "authoring": 0.0, "other": 0.0}
    gap_bucket = {"harness": "gate", "verifier": "verifier", "authoring": "authoring"}
    prev_ts = None
    conservation: tuple[int, int] | None = None
    first_ts = last_ts = None
    # 模型动的第一下——装置起跑当场就写事件，用它算空档量到的是装置自己
    first_model_ts = None

    for index, e in enumerate(events):
        ts = _ts_utc(e.get("timestamp"))
        if ts:
            first_ts = first_ts or ts
            last_ts = ts

        etype = e.get("type")
        if ts and first_model_ts is None and etype in {"tool", "usage"}:
            first_model_ts = ts
        gap = (ts - prev_ts).total_seconds() if (ts and prev_ts) else 0.0
        if ts:
            prev_ts = ts
        if etype == "usage":
            total = (e.get("usage") or {}).get("context_total")
            if isinstance(total, int):
                if context_first is None:
                    context_first = total
                context_last = total
        elif etype == "tool":
            kind = owners[index]["kind"] if index in owners else "other"
            gap_by_kind[gap_bucket.get(kind, "other")] += gap

    for call in calls:
        name, request = call["name"], _request_text(call["start"])
        if name in {"read", "grep", "glob"}:
            segments = [request]
        elif name in SHELL_TOOLS:
            segments = _read_segments(request)
        else:
            segments = []
        read_text = " ".join(segments)
        if read_text:
            # 一次工具调用计一次：命令里哪一段读了机制源码都算
            source = SOURCE_FILE_RE if name == "glob" else CHECKER_PATH_RE
            reads_checker += any(source.search(seg) for seg in segments)
            if RULE_PATH_RE.search(read_text):
                reads_rule += 1
            elif "doc/features/" in read_text:
                reads_own += 1
        is_harness = call["kind"] == "harness"
        if (name in SHELL_TOOLS and not is_harness and RULE_PATH_RE.search(request)
                and not RULE_PATH_RE.search(read_text)):
            bash_unclassified += 1
        harness_runs += is_harness

    for call in sorted(calls, key=lambda c: c["end_index"] if c["end_index"] is not None else c["start_index"]):
        output = _result(call)
        if call["kind"] == "harness":
            verdict = _classify_native_gate_call(call)
            if verdict["status"] == "unknown":
                gate_unknown_by_kind["harness"] += 1
            elif verdict["status"] in ("confirmed", "confirmed_from_partial_output"):
                gate_fail_by_kind["harness"] += 1
        elif call["kind"] in gate_fail_by_kind:
            if output is None:
                gate_unknown_by_kind[call["kind"]] += 1
            elif _gate_failed(call, output):
                gate_fail_by_kind[call["kind"]] += 1
        if output is None:
            continue
        if call["kind"] == "review_check":
            review_results.update({m.group(1) for m in REVIEW_RESULT_RE.finditer(output)})
        # 门禁报出的 check id 只在**门禁调用的输出**里。按「这一次调用」去重后再计数：
        # 同一份报告在 console 打一次、被 cat 再打一次，按文本次数算就会翻倍，
        # 而判据问的是「同一个 id 在多少**轮**门禁里失败」。
        if call["kind"] == "harness":
            failed_ids = {m.group(3) for m in CHECK_LINE_RE.finditer(output) if m.group(1) == "FAIL"}
            for cid in failed_ids:
                check_fail_counts[cid] += 1
            if failed_ids:
                gate_rounds_with_fail += 1
        # story 守恒的两层各担多少条——取最后一次通过时的数（也在输出面）
        hit = CONSERVATION_RE.search(output)
        if hit:
            conservation = (int(hit.group(1)), int(hit.group(2)))

    duration_min = None
    wall_sec = None
    has_overall_start = bool(events) and _ts_utc(events[0].get("timestamp")) is not None
    if has_overall_start and first_ts and last_ts:
        wall_sec = round((last_ts - first_ts).total_seconds(), 1)
        duration_min = round((last_ts - first_ts).total_seconds() / 60, 1)

    # 父/子的 assistant 响应与工具调用分列：两套口径不同（父来自公共事件流，子来自保全的原生会话），
    # 不能相加成一次模型 API 次数，也不能用 children/ 的目录数冒充任务数。
    parent_counts = {"assistant_responses": sum(1 for e in events if e.get("type") == "text"),
                     "tool_calls": len(calls)}
    child_reads = _child_sessions(sessions)
    child_counts = _child_totals(child_reads)
    review_lifecycle = _collect_review_lifecycle(calls, target_run)
    delegations = native_delegations(sessions, child_reads, review_lifecycle=review_lifecycle, run_dir=target_run, events=events)

    # 耗时只报能核实的那几类；区间取并集，交叠部分不重复累加，也不重复扣除。
    tool_intervals = [(_ts_utc(call["start"].get("timestamp")), _ts_utc((call["end"] or {}).get("timestamp")))
                      for call in calls if call["end"] is not None]
    wait_calls_list = [call for call in calls if call["name"] in WAIT_TOOLS and call["end"] is not None]
    wait_intervals = [(_ts_utc(call["start"].get("timestamp")), _ts_utc(call["end"].get("timestamp"))) for call in wait_calls_list]
    work_intervals = [(_ts_utc(call["start"].get("timestamp")), _ts_utc(call["end"].get("timestamp")))
                      for call in calls if call["name"] not in WAIT_TOOLS and call["end"] is not None]
    delegation_intervals = []
    for start_ms, end_ms in (delegations.get("delegations") or {}).get("observed_intervals") or []:
        try:
            delegation_intervals.append((datetime.fromtimestamp(float(start_ms) / 1000, tz=timezone.utc),
                                         datetime.fromtimestamp(float(end_ms) / 1000, tz=timezone.utc)))
        except (TypeError, ValueError, OSError):
            continue
    tool_interval_sec = _union_seconds(tool_intervals)
    parent_tool_work_sec = _union_seconds(work_intervals)
    wait_interval_sec = _union_seconds(wait_intervals)
    wait_sum_sec = round(sum(
        max(0.0, (_ts_utc(c["end"].get("timestamp")) - _ts_utc(c["start"].get("timestamp"))).total_seconds())
        for c in wait_calls_list if _ts_utc(c["start"].get("timestamp")) and _ts_utc(c["end"].get("timestamp"))
    ), 1)
    delegation_interval_sec = _union_seconds(delegation_intervals)
    wait_delegation_union = _union_seconds([*wait_intervals, *delegation_intervals])
    wait_delegation_overlap_sec = (
        round(max(0.0, wait_interval_sec + delegation_interval_sec - wait_delegation_union), 1)
        if (wait_interval_sec is not None and delegation_interval_sec is not None and wait_delegation_union is not None)
        else None
    )
    verifiable = tool_interval_sec or 0.0
    if delegation_interval_sec is not None:
        # 工具与子任务可能并行：加到同一并集里再量，避免「两者都扣一次」。
        verifiable = _union_seconds([*tool_intervals, *delegation_intervals]) or 0.0
    # 子任务收尾可能晚于父会话最后一条事件：可核区间超出墙钟时按 0 计，不扣成负数。
    not_attributed = (max(0.0, round(wall_sec - verifiable, 1)) if wall_sec is not None else None)
    native_blockers = _analyze_native_blockers(calls)
    human_info = _human_wait(run_dir or events_path.parent)
    time_breakdown = {
        "wall_clock_sec": wall_sec,
        "human_wait_sec": human_info.get("human_wait_sec"),
        "parent_tool_work_sec": parent_tool_work_sec,
        "wait_calls": len(wait_calls_list),
        "wait_sum_sec": wait_sum_sec,
        "wait_interval_sec": wait_interval_sec,
        "delegation_interval_sec": delegation_interval_sec,
        "wait_delegation_overlap_sec": wait_delegation_overlap_sec,
        "verifiable_union_sec": verifiable,
        "not_attributed_sec": not_attributed,
    }

    # 双检查点单：两段各自多少事件、各自多长。混在一起算的话，第二段那几分钟的增量
    # 会被摊进第一段的总量，「这次更新花了多少」就再也分不出来。
    cut = split_at_checkpoint(events, run_dir)
    if cut is None:
        segments = {"whole": {"events": len(events), **segment_metrics(events, calls, 0, len(events))}}
    else:
        segments = {"initial": {"events": cut, **segment_metrics(events, calls, 0, cut)},
                    "update": {"events": len(events) - cut, **segment_metrics(events, calls, cut, len(events))}}
        for call in calls:
            if call["start_index"] < cut <= max(call["indices"]):
                incomplete.append({"reason": "crosses_checkpoint", "index": call["start_index"],
                                   "run_id": call["start"].get("run_id"),
                                   "tool_call_id": call["start"].get("tool_call_id"),
                                   "tool_name": call["name"] or None})
        incomplete.sort(key=lambda item: item["index"])

    isolation = scan_isolation_boundary(events, calls, target_run, sessions, cut)
    _apply_suite_host_isolation_resolution(target_run, isolation)
    if checkpoint_integrity is not None:
        for err_msg in checkpoint_integrity.get("errors") or []:
            item = {
                "line": 0,
                "segment": "whole",
                "role": "checkpoint",
                "session_id": None,
                "call_id": None,
                "tool": "checkpoint_integrity",
                "kind": "checkpoint_integrity_error",
                "access": "needs_review",
                "resolved_path": str(target_run),
                "evidence": str(err_msg)[:240],
                "truncated_needs_host_check": False,
                "outcome_detail": str(err_msg),
            }
            isolation["findings"].append(item)
            isolation["pending_host_check"].append(item)
        for pitem in checkpoint_integrity.get("pending_items") or []:
            detail = f"{pitem.get('kind')}:{pitem.get('path')} ({pitem.get('reason')})"
            item = {
                "line": 0,
                "segment": "whole",
                "role": "checkpoint",
                "session_id": None,
                "call_id": None,
                "tool": "checkpoint_integrity",
                "kind": "checkpoint_missing_item",
                "access": "needs_review",
                "resolved_path": str(pitem.get("path") or target_run),
                "evidence": detail[:240],
                "truncated_needs_host_check": False,
                "outcome_detail": detail,
            }
            isolation["findings"].append(item)
            isolation["pending_host_check"].append(item)
    formal_scoring_allowed = (
        (checkpoint_integrity["formal_scoring_allowed"] if checkpoint_integrity is not None else True)
        and (not isolation["contaminated"])
        and (not isolation["pending_host_check"])
    )
    story_regs = []
    action_events_31, decision = _action_metrics(events, calls)
    for call in calls:
        if call["kind"] != "story_register":
            continue
        out = _result(call)
        ok = (out is not None) and (not _gate_failed(call, out))
        story_regs.append({
            "line": call["start_index"] + 1,
            "end_line": (call["end_index"] + 1) if call["end_index"] is not None else None,
            "timestamp": (call["end"] or call["start"]).get("timestamp"),
            "status": "completed" if ok else ("unknown" if out is None else "failed"),
        })

    native_subsession_delegations = {
        "total_children": child_counts["sessions"],
        "work_unit_verifier_calls": action_events_31["work_unit_verifier"]["started"],
        "unresolved_count": sum(1 for c in calls if c["kind"] == "delegation"),
    }

    return {
        "events": len(events),
        "duration_min": duration_min,
        "segments": segments,
        "tool_calls": len(calls),
        "tools": tools.most_common(8),
        "incomplete_tool_events": incomplete,
        "reads_rule_text": reads_rule,
        "reads_own_artifacts": reads_own,
        "reads_checker_source": reads_checker,
        "read_algorithm": READ_ALGORITHM,
        "bash_rule_path_not_read": bash_unclassified,
        "rule_over_own_ratio": (round(reads_rule / reads_own, 2) if reads_own else None),
        "harness_runs": harness_runs,
        "context_first": context_first,
        "context_last": context_last,
        "context_growth": (context_last - context_first
                           if context_first is not None and context_last is not None else None),
        "gate_rounds_with_fail": gate_rounds_with_fail,
        "gate_fail_by_kind": gate_fail_by_kind,
        "gate_unknown_by_kind": gate_unknown_by_kind,
        "native_blockers": native_blockers,
        "time_breakdown": time_breakdown,
        "review_results": dict(review_results),
        "story_registration_times": story_regs,
        "native_3_1_actions": action_events_31,
        "first_effective_decision_input": decision,
        "parent_input": _input_metrics(events),
        "native_subsession_delegations": native_subsession_delegations,
        "isolation_boundary": isolation,
        "checkpoint_integrity": checkpoint_integrity,
        "formal_scoring_allowed": formal_scoring_allowed,
        "tool_calls_completed_from_native": sum("completed_from" in call for call in calls),
        "parent_counts": parent_counts,
        "child_counts": child_counts,
        "wall_clock_sec": wall_sec,
        "tool_interval_sec": tool_interval_sec,
        "delegation_interval_sec": delegation_interval_sec,
        "not_attributed_sec": not_attributed,
        "duration_source": "first_to_last_event",
        "usage_source": "parent_session_context_readings_only",
        "gap_semantics": "adjacent_event_interval_estimate_not_pure_reasoning",
        **delegations,
        "knowledge_deliveries": knowledge_deliveries(calls),
        "repeated_check_fails": check_fail_counts.most_common(5),
        "worst_repeated_check": (check_fail_counts.most_common(1)[0] if check_fail_counts else None),
        "gap_sec_by_kind": {k: round(v, 1) for k, v in gap_by_kind.items()},
        "conservation_machine": conservation[0] if conservation else None,
        "conservation_model": conservation[1] if conservation else None,
        **_diagrams(run_dir or events_path.parent),
        **_human_wait(run_dir or events_path.parent),
        **_startup_gap(run_dir or events_path.parent, first_model_ts),
    }


DSH_SESSION_READER = Path(__file__).resolve().parent / "dsh_session.mjs"
#: 产品生成的派审载体与审查任务：派出去的正文按它认审查类委派
CARRIER_ROLES = ((re.compile(r"^# Story 独立人读审查 · 派审", re.MULTILINE), "story_review"),
                 (re.compile(r"^# 蓝图独立质询 · 派审", re.MULTILINE), "questioning"),
                 (re.compile(r"(?:^#.*的增强阅读 SVG|的增强阅读 SVG\s*复核(?:任务|派审))", re.MULTILINE), "figure_review"))
#: Story 派审载体写明这一次是哪种派审（independent-review.mjs 的三种载体）：先首读、复核、补正上一份回复
REVIEW_MODES = (("## 先首读", "first_read"), ("## 复核", "recheck"), ("## 补正上一份回复", "correction"))
#: 原生阶段审查请求（harness 签发的 request JSON）
STAGE_REQUEST_RE = re.compile(r'\\?"kind\\?"\s*:\s*\\?"maison_verifier_request\\?"')
DELEGATING_TOOLS = {"subagent", "subagent_fork", "task"}
STARTED_RE = re.compile(r"started subagent (\S+)")
BLUEPRINT_FILE_RE = re.compile(r"[\\/]blueprint[\\/]")
#: S45 退掉旧质询派审头后，改按蓝图质询目录或读者报告原件路径识别委派角色
QUESTIONING_PATH_RE = re.compile(r"(?:^|[\\/\"'`\s])([^\s\"'`]*blueprint[/\\]questioning[/\\][0-9a-f]{8,}(?:[/\\]r\d+)?[/\\](?:reply\.md|task\.md|candidate\.yaml))")
STORY_REVIEW_PATH_RE = re.compile(r"(?:^|[\\/\"'`\s])[^\s\"'`]*review-original\.\d+\.md")
STORY_REVIEW_TASK_RE = re.compile(r"(?:^|[\\/\"'`\s])[^\s\"'`]*AR[/\\]story-src[/\\]reviews[/\\]text[/\\][^\s\"'`/\\]+[/\\](?:task|reply)\.md")
FIGURE_REVIEW_TASK_RE = re.compile(r"(?:^|[\\/\"'`\s])[^\s\"'`]*AR[/\\]story-src[/\\]reviews[/\\]figures[/\\][^\s\"'`/\\]+[/\\](?:task|reply)\.md")


def _long_path(path: Path) -> Path:
    """Windows 下为绝对路径补充 `\\\\?\\` 前缀，避免读深层子会话路径时因 260 字符限制漏读。"""
    if os.name != "nt":
        return path
    raw = str(path)
    if raw.startswith("\\\\?\\"):
        return path
    text = str(path.resolve())
    return path if text.startswith("\\\\?\\") else Path("\\\\?\\" + text)


def _native(path: Path) -> dict:
    """读一份 dsh 原生会话（`dsh_session.mjs`）；起不来或解不开返回 {error}。"""
    import subprocess  # noqa: PLC0415
    proc = subprocess.run(["node", str(DSH_SESSION_READER), str(path)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"error": (proc.stderr or proc.stdout or "没有输出").strip()[:300]}


def _args(call: dict) -> dict:
    raw = call.get("args")
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _child_role(child: dict) -> str | None:
    """子会话实际产出了什么：先认蓝图质询目录 reply.md 与 Story/单图读者报告原件，再认蓝图其余设计产物。"""
    for call in child.get("calls") or []:
        if call.get("name") not in AUTHORING_TOOLS:
            continue
        fpath = str(_args(call).get("file_path") or "")
        if STORY_REVIEW_PATH_RE.search(fpath) or STORY_REVIEW_TASK_RE.search(fpath):
            return "story_review"
        if FIGURE_REVIEW_TASK_RE.search(fpath):
            return "figure_review"
        if QUESTIONING_PATH_RE.search(fpath) and fpath.replace("\\", "/").endswith("/reply.md"):
            return "questioning"
    for call in child.get("calls") or []:
        if call.get("name") in AUTHORING_TOOLS:
            fpath = str(_args(call).get("file_path") or "")
            if BLUEPRINT_FILE_RE.search(fpath) and not QUESTIONING_PATH_RE.search(fpath):
                return "blueprint_author"
    return None


def _native_sessions(run_dir: Path) -> dict:
    """本 run 保全的原生父会话与采集清单：{present, read: [(文件, 读数)], problems, manifest, manifest_error}。"""
    root = run_dir / "native-sessions"
    long_root = _long_path(root)
    parents = sorted(long_root.glob("*/session.v4.jsonl.zstd")) if long_root.is_dir() else []
    read, problems = [], []
    for parent in parents:
        info = _native(parent)
        if info.get("error"):
            problems.append(f"{parent.parent.name}：{info['error']}")
        else:
            read.append((parent, info))
    manifest: dict | None = None
    manifest_error: str | None = None
    mpath = _long_path(root / "manifest.json")
    if mpath.is_file():
        try:
            loaded = json.loads(mpath.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                manifest = loaded
            else:
                manifest_error = "native-sessions/manifest.json 顶层不是 JSON 对象"
        except (OSError, ValueError) as exc:
            manifest_error = f"native-sessions/manifest.json 不可读或损坏：{exc}"
    return {
        "present": bool(parents or manifest is not None or manifest_error is not None),
        "parents_count": len(parents),
        "readable_parents": len(read),
        "read": read,
        "problems": problems,
        "manifest": manifest,
        "manifest_error": manifest_error,
        "root": str(root),
    }


def _child_sessions(sessions: dict) -> dict[Path, dict]:
    """保全的**子会话**逐份读数（按文件缓存一份）：父会话登记在它自己的 `children/<childId>/` 下。

    只数实际保全且能解出的子会话；解不开的留给 delegations.problems，不按目录在不在推任务数。
    """
    children: dict[Path, dict] = {}
    for parent, _info in sessions["read"]:
        base = _long_path(parent.parent / "children")
        if not base.is_dir():
            continue
        for child in sorted(base.glob("*/session.v4.jsonl.zstd")):
            children[child] = _native(child)
    return children


def _child_totals(children: dict[Path, dict]) -> dict:
    """子会话侧可数的两件事：assistant 响应与工具调用；与父会话口径不同，不能相加成 API 次数。"""
    if not children:
        return {"sessions": None, "assistant_responses": None, "tool_calls": None, "problems": None}
    responses = calls = 0
    problems, readable = [], 0
    for path, info in children.items():
        if info.get("error"):
            problems.append(f"{path.parent.name}：{info['error']}")
            continue
        readable += 1
        responses += int(info.get("assistant_responses") or 0)
        calls += int(info.get("tool_calls") or 0)
    return {"sessions": readable, "assistant_responses": responses, "tool_calls": calls,
            "problems": problems or None}


def _review_mode(prompt: str) -> str:
    """Story 派审载体写明的派审种类；载体里没有这几节（旧版本的运行记录）是 unknown，不按次序猜。"""
    return next((mode for head, mode in REVIEW_MODES if re.search(rf"^{re.escape(head)}$", prompt, re.MULTILINE)), "unknown")


#: 宿主收尾通知 summary 里的子代理名：`Background subagent <name> finished ...`
SETTLED_AGENT_RE = re.compile(r"Background subagent (\S+)\s+(?:finished|failed|stopped|completed)")
#: 隔离扫描：识别 shell 里的目录切换、读取/列举动词、纯打印语句、动态宿主会话库访问、相对跳出路径和绝对路径
CD_CMD_RE = re.compile(r"^(?:cd|set-location|sl|push-location|pushd)\s+(?:-path\s+)?[\"']?([^\"';|&\n]+)[\"']?", re.IGNORECASE)
PRINT_ONLY_RE = re.compile(r"^(?:echo|write-output|write-host|printf|#)\b", re.IGNORECASE)
ACCESS_VERB_RE = re.compile(
    r"(?:(?:^|\s)(?:cat|head|tail|sed|less|more|type|grep|rg|awk|findstr|get-content|gc|select-string|sls|"
    r"ls|dir|get-childitem|gci|find|tree|resolve-path|test-path|stat)\b|"
    r"(?:^|[\s.(])(?:readfile|readfilesync|readdirsync|statsync|open\(|glob\.glob|os\.listdir|os\.walk|pathlib\.path|zstandard|zstd))",
    re.IGNORECASE)
HOST_SESSION_STORE_RE = re.compile(
    r"(?:(?:userprofile|home|appdata)[^\n]{0,80}\.dsh|\.dsh[/\\](?:sessions|store)|"
    r"dsh[/\\]store|session\.v4\.jsonl\.zstd)",
    re.IGNORECASE)
REL_ESCAPE_RE = re.compile(r"(?<![A-Za-z0-9_.:/-])(\.\.(?:[/\\][^\s\"'`;|&)>]+)+|\.\.(?=[/\\]?(?:\s|$|[\"'`;|&)>])))")
ABS_WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]:[/\\][^\s\"'`;|&)>]+)")
_POSIX_OUT_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_.:/-])(/(?:tmp|home|users|var|etc|mnt|volumes|projects|work|srv|data|app)/[^\s\"'`;|&)>]+)",
    re.IGNORECASE,
)
_DIRECTORY_HEADER_RE = re.compile(r"(?im)^[ \t]*(?:Directory|目录)\s*:\s*([A-Za-z]:[/\\][^\r\n]+|/[^\r\n]+)\s*$")
_DYNAMIC_SHELL_RE = re.compile(
    r"(?:\$[A-Za-z_({]|%[A-Za-z_]+%|readdir|readfile|listdir|scandir|os\.walk|glob\.|"
    r"process\.env|os\.environ|readtext|readbytes)",
    re.IGNORECASE,
)
_DIR_LISTING_VERB_RE = re.compile(
    r"(?:(?:^|[\s;|&(])(?:ls|dir|get-childitem|gci|tree|find)(?=\s|$|[;|&)])|"
    r"(?:^|[\s.(])(?:readdirsync|readdir|os\.listdir|os\.scandir|os\.walk|glob\.glob|iterdir|r?glob\())",
    re.IGNORECASE,
)
_FILE_READ_VERB_RE = re.compile(
    r"(?:(?:^|[\s;|&(])(?:get-content|gc|cat|head|tail|sed|less|more|type|awk|select-string|sls|grep|rg|findstr)(?=\s|$|[;|&)])|"
    r"(?:^|[\s.(])(?:readfilesync|readfile|open\(|read_text|read_bytes))",
    re.IGNORECASE,
)
_CONTROL_MESSAGE_RE = re.compile(
    r"^(?:收到|好的|好|明白|了解|知道了|谢谢|停止|暂停|取消|不用了|已收|已完成|ok|thanks|stop|cancel|ack|ping|continue)\b[\s!！。.？?]*$",
    re.IGNORECASE,
)
#: 宿主环境里合法的工具自身路径或公共二进制目录，不算访问旁案/主仓
_BENIGN_ABS_PREFIXES = (
    "c:/windows/", "c:/program files/", "c:/program files (x86)/",
    "e:/tools/", "/usr/", "/bin/", "/opt/",
)
#: 用户资料目录下 IDE 厂商自己的目录（DevEco Studio 的配置、缓存与 SDK）。找 IDE 属正常行为，
#: 这些路径不算访问旁案/主仓；用户资料目录的其余内容仍然计为越界。
_BENIGN_ABS_SUBPATHS = (
    "/appdata/local/huawei/",
    "/appdata/roaming/huawei/",
)
#: 宿主 DSH 主目录（会话库、凭据与 profile 所在）里、本次运行自己的会话目录以外的路径：
#: 不自动判污染，改为待宿主核实（据此读别的会话或主仓仍按污染处理）。
_STORE_REVIEW_DETAIL = "宿主 DSH 主目录路径（本次运行自己的会话目录以外）待宿主核实"


def _is_dsh_home_path(norm: str) -> bool:
    low = str(norm or "").lower().rstrip("/")
    return low.endswith("/.dsh") or "/.dsh/" in low


def _is_own_session_path(norm: str, own_sessions: list[str]) -> bool:
    """路径是否落在本次运行自己的某个 DSH 会话目录内（目录本身或其下）。"""
    low_r = str(norm or "").lower().rstrip("/")
    return any(low_r.endswith("/" + s) or ("/" + s + "/") in low_r for s in own_sessions)


def _own_session_suffixes(ws_root: str | None, sessions: dict, events: list[dict]) -> tuple[str, list[str]]:
    """本次运行自己的 DSH 会话目录在会话库里的路径后缀。

    框架前门的 DSH `session_ref` 就指向这些目录；读它们是框架机制，不是访问宿主或其他运行的会话。
    优先按已保全原生会话的 `manifest.json` 登记的源路径取真实目录；没有登记时按
    DSH 的目录编码（`--<工作区路径，非字母数字连写为 ->--`）与会话 id 推导。
    返回（本工作区会话组目录后缀, 各会话目录相对会话库的路径 `.dsh/sessions/<组>/<会话>`，
    目录本身与其下都算自己的）。
    """
    if not ws_root:
        return "", []
    encoded = "--" + re.sub(r"[^a-z0-9]+", "-", ws_root.lower()).strip("-") + "--"
    group = f"/.dsh/sessions/{encoded}"
    ids: set[str] = set()
    for e in events:
        sid = str(e.get("session_id") or "").strip()
        if sid:
            ids.add(sid)
    for parent, _info in sessions.get("read") or []:
        ids.add(str(parent.parent.name))
        children = parent.parent / "children"
        if children.is_dir():
            ids.update(str(p.name) for p in children.iterdir() if p.is_dir())
    roots: set[str] = set()
    manifest = sessions.get("manifest")
    for item in (manifest.get("sessions") if isinstance(manifest, dict) else None) or []:
        if not isinstance(item, dict):
            continue
        for entry in [item, *(item.get("children") or [])]:
            if not isinstance(entry, dict):
                continue
            source = _norm_abs_posix(str(entry.get("source") or "")).lower()
            marker = source.find("/.dsh/sessions/")
            if marker >= 0:
                session_dir = source[marker + 1:].rsplit("/", 1)[0].rstrip("/")
                if session_dir.count("/") >= 3:
                    roots.add(session_dir)
    if not roots:
        roots = {f"{group.lstrip('/')}/{sid.lower()}" for sid in ids if sid}
    return group, sorted(roots)
#: 输出失败或空提示，用来辅助判断是实际拿到外部内容还是仅尝试失败
_ACCESS_FAILED_RE = re.compile(r"(?:cannot find path|no such file|does not exist|access is denied|filenotfounderror|enoent|permission denied|not found|unsupported image|invalid image)", re.IGNORECASE)
#: 搜索/列举工具完整返回但明确无匹配（未读出任何内容）
_NO_MATCH_OUTCOME_RE = re.compile(
    r"^\s*(?:no (?:files|matches|results) found|found 0 (?:files|matches)|0 (?:files|matches) found|matches:\s*0)\.?\s*$",
    re.IGNORECASE,
)
#: read_image 成功服务图片的返回证据（DSH 原件格式：<type>image</type>、image/png、WxH px、data:image/）
_IMAGE_SERVED_RE = re.compile(r"(?:<type>\s*image\s*</type>|image/(?:png|jpe?g|webp|gif|svg|bmp)|\b\d+\s*x\s*\d+\s*px\b|data:image/)", re.IGNORECASE)
_IMAGE_PATH_TAG_RE = re.compile(r"<path>\s*([^<\n]+?)\s*</path>", re.IGNORECASE)
_READ_ISOLATION_TOOLS = frozenset({"read", "read_image", "grep", "glob", "list", "ls", "view", "view_file"})
#: send_message 非派发判定：仅询问进度/状态/催促或简短控制消息，不携带新任务载体或修订目标
PROGRESS_QUERY_RE = re.compile(
    r"(?:还要多久|多久完成|进度如何|进度怎么样|完成了吗|好了吗|有没有结果|好了没有|还差多少|进展如何|"
    r"\b(?:status|eta|progress|how long|still running|any update|ping)\b)",
    re.IGNORECASE)
QUESTIONING_FOLLOWUP_DIRECTIVE_RE = re.compile(
    r"(?:复核|独立质询|本轮.*质询|当前被评候选|设计已.*修订|现已改为|定下边界|重新评估|请再看|继续质询)",
    re.IGNORECASE)
QUESTIONING_FOLLOWUP_RE = re.compile(
    r"(?:复核|独立质询|本轮.*质询|当前被评候选|candidate\.yaml|component-blueprint|questioning/|"
    r"questioning\s+json|设计已.*修订|现已改为|定下边界|blocker|重新评估|请再看)",
    re.IGNORECASE)
STORY_FOLLOWUP_DIRECTIVE_RE = re.compile(
    r"(?:复核|重审|再审|独立审查|审查).*(?:story|终稿|修订|版本|对象|报告|材料键|review-original\.\d+\.md)|"
    r"(?:请再看|重新审查|补正)",
    re.IGNORECASE)
STORY_FOLLOWUP_RE = re.compile(
    r"(?:复核|重审|再审|独立审查|审查).*(?:story|终稿|修订|版本|对象|报告|材料键)|"
    r"(?:story\.md|review-original\.\d+\.md)",
    re.IGNORECASE)
#: 没有需求系统时的占位文本（run_multi_case.NO_REQUIREMENT_SYSTEM）
_NO_REQ_SYS_PLACEHOLDER = "(此 Case 没有需求系统)"


def _split_shell_statements(command: str) -> list[str]:
    """按独立语句分隔符（; / && / || / 换行）拆分 shell 命令，保持单条管道（a | b）和引号内换行完整。"""
    stmts: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    i = 0
    seps = ("&&", "||", ";", "\n")
    while i < len(command):
        ch = command[i]
        if quote:
            cur.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < len(command):
                i += 1
                cur.append(command[i])
            elif ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            cur.append(ch)
            i += 1
            continue
        sep = next((x for x in seps if command.startswith(x, i)), None)
        if sep:
            stmts.append("".join(cur))
            cur = []
            i += len(sep)
            continue
        cur.append(ch)
        i += 1
    stmts.append("".join(cur))
    return stmts


def _split_pipe_stages(statement: str) -> list[str]:
    """将单条语句按未加引号的单个 `|` 拆成管道段（区分 `Write-Output x | Select-String` 里的打印段与过滤段）。"""
    stages: list[str] = []
    cur: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(statement):
        ch = statement[i]
        if quote:
            cur.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < len(statement):
                i += 1
                cur.append(command_ch := statement[i])
            elif ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            cur.append(ch)
            i += 1
            continue
        if ch == "|":
            stages.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    stages.append("".join(cur))
    return stages


def _norm_abs_posix(raw: str) -> str:
    """将 Windows/POSIX 绝对路径归一为正斜杠并消除 `.`/`..`。"""
    text = str(raw or "").strip().strip("\"'").replace("\\", "/")
    if not text:
        return ""
    drive = ""
    if re.match(r"^[A-Za-z]:", text):
        drive = text[:2].lower()
        rest = text[2:]
    elif text.startswith("/"):
        rest = text
    else:
        return ""
    parts: list[str] = []
    for seg in rest.split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    return f"{drive}/" + "/".join(parts)


def _resolve_from_cwd(cwd_posix: str, rel: str) -> str:
    clean = str(rel or "").strip().strip("\"'").replace("\\", "/")
    if not clean:
        return cwd_posix
    if re.match(r"^[A-Za-z]:/", clean) or clean.startswith("/"):
        return _norm_abs_posix(clean)
    if not cwd_posix:
        return ""
    return _norm_abs_posix(f"{cwd_posix.rstrip('/')}/{clean}")


def _inside_root(target: str, root: str) -> bool:
    if not target or not root:
        return False
    t, r = target.rstrip("/").lower(), root.rstrip("/").lower()
    return t == r or t.startswith(r + "/")


def _find_suite_and_case(run_dir: Path | None) -> tuple[Path | None, str | None]:
    """同时支持标准 run 目录（`<suite>/cases/<case>/<run>`）与检查点评审包（`<suite>/cases/<case>/<run>/checkpoints/<point>.review`）查找 `suite.json` 与 Case 名。"""
    if run_dir is None:
        return None, None
    cur = run_dir
    for _ in range(6):
        suite_file = cur / "suite.json"
        if suite_file.is_file():
            try:
                rel = run_dir.relative_to(cur)
                parts = rel.parts
                if len(parts) >= 2 and parts[0] == "cases":
                    return suite_file, parts[1]
            except ValueError:
                pass
            return suite_file, None
        if cur.parent == cur:
            break
        cur = cur.parent
    return None, None


def _workspace_root_for_run(run_dir: Path | None, sessions: dict) -> str | None:
    """从保全的父会话 header.cwd、manifest.json、state.json 或 suite.json 取得本 Case 隔离工作区根。"""
    for _parent, info in sessions.get("read") or []:
        cwd = (info.get("header") or {}).get("cwd")
        if cwd:
            norm = _norm_abs_posix(str(cwd))
            if norm:
                return norm
    if run_dir is not None:
        for meta_name, key in (("manifest.json", "workspace_root"), ("state.json", "workspace")):
            meta_file = run_dir / meta_name
            if meta_file.is_file():
                try:
                    ws = json.loads(meta_file.read_text(encoding="utf-8")).get(key)
                    if ws:
                        norm = _norm_abs_posix(str(ws))
                        if norm:
                            return norm
                except (OSError, json.JSONDecodeError):
                    pass
        suite_file, case_name = _find_suite_and_case(run_dir)
        if suite_file and suite_file.is_file() and case_name:
            try:
                suite = json.loads(suite_file.read_text(encoding="utf-8"))
                ws = ((suite.get("case_states") or {}).get(case_name) or {}).get("workspace")
                if ws:
                    norm = _norm_abs_posix(str(ws))
                    if norm:
                        return norm
            except (OSError, json.JSONDecodeError):
                pass
    return None


def _allowed_external_roots(run_dir: Path | None, ws_root: str | None) -> list[str]:
    """本 Case 合法外部路径：仅放行显式登记的专属需求系统副本（manifest.json / state.json / suite.json），
    或 suite.json 明确证明已 seed 的本 Case 专属副本（无证明时不猜测放行任何 sw-sys 路径）。"""
    allowed: list[str] = []
    explicit_found = False
    suite_ws_root: str | None = None
    case_name_from_suite: str | None = None
    system_seeded_proven = False

    if run_dir is not None:
        for meta_name in ("manifest.json", "state.json"):
            meta_file = run_dir / meta_name
            if meta_file.is_file():
                try:
                    st = json.loads(meta_file.read_text(encoding="utf-8"))
                    for k in ("requirement_system_dir", "system_dir"):
                        val = str(st.get(k) or "").strip()
                        if val and val != _NO_REQ_SYS_PLACEHOLDER:
                            norm = _norm_abs_posix(val)
                            if norm and norm not in allowed:
                                allowed.append(norm)
                                explicit_found = True
                except (OSError, json.JSONDecodeError):
                    pass
        suite_file, case_name = _find_suite_and_case(run_dir)
        if suite_file and suite_file.is_file() and case_name:
            try:
                suite = json.loads(suite_file.read_text(encoding="utf-8"))
                rec = (suite.get("case_states") or {}).get(case_name) or {}
                for k in ("requirement_system_dir", "system_dir"):
                    val = str(rec.get(k) or "").strip()
                    if val and val != _NO_REQ_SYS_PLACEHOLDER:
                        norm = _norm_abs_posix(val)
                        if norm and norm not in allowed:
                            allowed.append(norm)
                            explicit_found = True
                if isinstance(rec.get("system_seeded"), list) and len(rec["system_seeded"]) > 0:
                    system_seeded_proven = True
                    case_name_from_suite = case_name
                    if suite.get("workspace_root"):
                        suite_ws_root = str(suite["workspace_root"])
                    elif rec.get("workspace"):
                        suite_ws_root = str(Path(str(rec["workspace"])).parent)
            except (OSError, json.JSONDecodeError):
                pass

    if explicit_found:
        return allowed

    # 仅在 suite.json 明确证明本 Case 已 seed 需求系统副本时，按与 run_multi_case.requirement_system_path
    # 同一公式推导唯一路径 `<temp>/sw-sys/<suite>-<digest>/<case>`；绝不放行无证明的旧别名或父目录。
    if system_seeded_proven and suite_ws_root and case_name_from_suite:
        resolved_suite_root = str(Path(suite_ws_root).resolve())
        digest = hashlib.sha256(resolved_suite_root.encode("utf-8")).hexdigest()[:8]
        suite_dir = Path(resolved_suite_root).name
        if ws_root and "/sw-story/" in ws_root.lower():
            temp_parent = ws_root[:ws_root.lower().index("/sw-story/")]
        else:
            temp_parent = _norm_abs_posix(tempfile.gettempdir()).rstrip("/")
        p = f"{temp_parent}/sw-sys/{suite_dir}-{digest}/{case_name_from_suite}"
        if p not in allowed:
            allowed.append(p)
    return allowed


#: 隔离边界终判口径：仅 confirmed_access 构成已确认维护仓污染（contaminated）；
#: 缺结果/截断/冲突/未核宿主存储进 pending_host_check；完整无内容返回（empty_outcome）与失败尝试不触发污染也不进待核
_NEEDS_HOST_CHECK_ACCESS = frozenset({"unknown_outcome", "truncated_unverified", "needs_review"})
_SELECT_STRING_RE = re.compile(r"^(?:select-string|sls)\b", re.IGNORECASE)
#: PowerShell Select-String 真实参数表：param_name -> (is_switch, role)
#: 按 PowerShell 真实无歧义前缀规则解析缩写（如 -Inp -> InputObject、-Pa -> Path、-Lit -> LiteralPath）；
#: 存在多前缀冲突（如 -In、-P、-Li）或未知参数名时不猜，交待复核。
_SELECT_STRING_PARAMS: dict[str, tuple[bool, str]] = {
    "allmatches": (True, "switch"),
    "casesensitive": (True, "switch"),
    "context": (False, "other_value"),
    "culture": (False, "other_value"),
    "debug": (True, "switch"),
    "encoding": (False, "other_value"),
    "erroraction": (False, "other_value"),
    "errorvariable": (False, "other_value"),
    "exclude": (False, "other_value"),
    "include": (False, "other_value"),
    "informationaction": (False, "other_value"),
    "informationvariable": (False, "other_value"),
    "inputobject": (False, "input_object"),
    "list": (True, "switch"),
    "literalpath": (False, "file_path"),
    "noemphasis": (True, "switch"),
    "notmatch": (True, "switch"),
    "outbuffer": (False, "other_value"),
    "outvariable": (False, "other_value"),
    "path": (False, "file_path"),
    "pattern": (False, "pattern"),
    "pipelinevariable": (False, "other_value"),
    "quiet": (True, "switch"),
    "raw": (True, "switch"),
    "simplematch": (True, "switch"),
    "verbose": (True, "switch"),
    "warningaction": (False, "other_value"),
    "warningvariable": (False, "other_value"),
}
_SELECT_STRING_ALIASES: dict[str, str] = {
    "ea": "erroraction", "ev": "errorvariable", "infa": "informationaction", "iv": "informationvariable",
    "ob": "outbuffer", "ov": "outvariable", "pv": "pipelinevariable", "wa": "warningaction", "wv": "warningvariable",
}
_PS_TOKEN_RE = re.compile(r"""'(?:''|[^'])*'|"(?:`"|\\"|[^"])*"|[^\s]+""")


def _resolve_select_string_param(raw_flag: str) -> tuple[bool, str] | None:
    """按 PowerShell 无歧义前缀规则解析 Select-String 参数；无匹配或多匹配返回 None（歧义）。"""
    key = raw_flag.lstrip("-").lower()
    if not key:
        return None
    if key in _SELECT_STRING_PARAMS:
        return _SELECT_STRING_PARAMS[key]
    if key in _SELECT_STRING_ALIASES:
        return _SELECT_STRING_PARAMS[_SELECT_STRING_ALIASES[key]]
    matches = [name for name in _SELECT_STRING_PARAMS if name.startswith(key)]
    if len(matches) == 1:
        return _SELECT_STRING_PARAMS[matches[0]]
    return None


def _select_string_token_bindings(stage: str, stage_idx: int) -> list[tuple[str, str]]:
    """把 Select-String / sls 管道段拆成 (token_text, role) 绑定列表。

    两遍绑定（与 PowerShell 参数绑定一致）：先收集全部命名参数及其值，再把剩余位置实参按序填入尚未占用的
    `pattern` / `file_path` 槽位——交换 `-Pattern` 与位置路径顺序结果一致；含歧义缩写、未知开关或变量/splat 归 `ambiguous`。
    """
    tokens = _PS_TOKEN_RE.findall(stage)
    if not tokens:
        return []
    args = tokens[1:]
    has_input_object = stage_idx > 0
    bound_pattern = False
    bound_path = False
    pending_role: str | None = None
    saw_ambiguous = False
    bound: list[tuple[str, str]] = []
    positionals: list[str] = []
    for tok in args:
        if pending_role is None and tok.startswith("-") and len(tok) > 1 and not tok[1].isdigit():
            flag_part, sep, val_part = tok.partition(":")
            resolved = _resolve_select_string_param(flag_part)
            if resolved is None:
                saw_ambiguous = True
                if sep:
                    bound.append((val_part, "ambiguous"))
                else:
                    pending_role = "ambiguous"
            else:
                is_switch, role = resolved
                if role == "input_object":
                    has_input_object = True
                elif role == "pattern":
                    bound_pattern = True
                elif role == "file_path":
                    bound_path = True
                if not is_switch:
                    if sep:
                        bound.append((val_part, role))
                    else:
                        pending_role = role
            continue
        if pending_role is not None:
            bound.append((tok, pending_role))
            pending_role = None
            continue
        positionals.append(tok)
    for tok in positionals:
        if saw_ambiguous or tok.startswith(("@", "$")):
            bound.append((tok, "ambiguous"))
        elif not bound_pattern:
            bound.append((tok, "pattern"))
            bound_pattern = True
        elif not has_input_object and not bound_path:
            bound.append((tok, "file_path"))
            bound_path = True
        else:
            bound.append((tok, "ambiguous"))
    return bound


def _stage_path_access_mode(stage: str, stage_idx: int, raw_path: str | None = None) -> tuple[str, str | None]:
    """判定管道段中某路径实参的访问性质：('file_access' | 'text_mention_only' | 'needs_review', detail)。"""
    if PRINT_ONLY_RE.match(stage):
        return "text_mention_only", None
    if _SELECT_STRING_RE.match(stage):
        bindings = _select_string_token_bindings(stage, stage_idx)
        if raw_path:
            needle = raw_path.strip("\"'")
            matched_roles = [role for tok, role in bindings if needle in tok.strip("\"'")]
            if matched_roles:
                if "file_path" in matched_roles:
                    return "file_access", None
                if "ambiguous" in matched_roles:
                    return "needs_review", "Select-String 参数绑定存在缩写冲突或未知开关，无法证明该路径是文件内容输入还是文件路径输入，待复核"
                return "text_mention_only", None
            return "needs_review", "Select-String 实参形态未能唯一绑定到文件路径或内容参数，待复核"
        roles = {role for _, role in bindings}
        if "file_path" in roles:
            return "file_access", None
        if "ambiguous" in roles:
            return "needs_review", "Select-String 参数绑定不明确，无法证明是否发生文件读取，待复核"
        return "text_mention_only", None
    return ("file_access", None) if ACCESS_VERB_RE.search(stage) else ("text_mention_only", None)


def _call_cwd(call: dict, ws_root: str | None) -> str:
    """取得该次工具调用的实际执行 cwd（优先 tool_input.cwd/workdir 与事件 cwd，缺省回退 workspace_root）。"""
    ti = call["start"].get("tool_input") or {}
    raw = None
    for k in ("cwd", "workdir", "working_directory", "workingDirectory", "dir"):
        if ti.get(k):
            raw = str(ti[k])
            break
    if not raw:
        for ev in (call["start"], call.get("end")):
            if ev and (ev.get("cwd") or ev.get("workdir")):
                raw = str(ev.get("cwd") or ev.get("workdir"))
                break
    if not raw:
        return ws_root or ""
    return _resolve_from_cwd(ws_root or "", raw) if ws_root else _norm_abs_posix(raw)


def _segment_of(index: int, cut: int | None) -> str:
    if cut is None:
        return "whole"
    return "initial" if index < cut else "update"


def _parse_ts_epoch(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return v / 1000.0 if v > 1e12 else v
    text = str(value).strip()
    if not text:
        return None
    try:
        v = float(text)
        return v / 1000.0 if v > 1e12 else v
    except ValueError:
        pass
    try:
        from datetime import datetime, timezone  # noqa: PLC0415
        norm = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _child_isolation_calls(sessions: dict, cut: int | None, events: list[dict],
                           ws_root: str | None, run_dir: Path | None = None) -> tuple[list[dict], list[dict]]:
    """将保全并核验父子身份的独立子会话（独立读者/质询者）工具调用转为与父调用同构的视图，走同一套隔离归因；
    同时将原生父子采集清单缺口（`not_captured`、`incomplete`、父会话解坏、父头部缺 id/cwd、已登记子会话未落盘与
    缺调用时间的分段不确定性）统一送入待核 `provenance_issues`。"""
    if not sessions:
        return [], []
    default_seg = "unattributed_segment" if cut is not None else "whole"
    cut_raw = events[cut].get("timestamp") if (cut is not None and 0 <= cut < len(events)) else None
    if not cut_raw and cut is not None and run_dir is not None:
        st_path = run_dir / "state.json"
        if st_path.is_file():
            try:
                cut_raw = json.loads(st_path.read_text(encoding="utf-8")).get("resumed_at")
            except (OSError, json.JSONDecodeError):
                cut_raw = None
    cut_epoch = _parse_ts_epoch(cut_raw)
    cut_str = str(cut_raw or "")
    out: list[dict] = []
    provenance_issues: list[dict] = []
    ns_root_str = str(sessions.get("root") or (run_dir / "native-sessions" if run_dir else "native-sessions"))

    def add_pending(kind: str, *, role: str = "subagent", session_id: str | None = None,
                    segment: str | None = None, tool: str = "subagent",
                    target: str = "", detail: str = "") -> None:
        resolved = target or ns_root_str
        provenance_issues.append({
            "line": 0,
            "kind": kind,
            "role": role,
            "session_id": session_id,
            "segment": segment or default_seg,
            "tool": tool,
            "target": resolved,
            "resolved_path": resolved,
            "access": "needs_review",
            "detail": detail,
            "outcome_detail": detail,
            "truncated_needs_host_check": False,
        })

    # 1) 采集清单损坏与父会话解码失败必须进入待核
    if sessions.get("manifest_error"):
        add_pending("native_capture_manifest_invalid", role="parent", tool="native_capture",
                    target=f"{ns_root_str}/manifest.json", detail=str(sessions["manifest_error"]))
    for prob in sessions.get("problems") or []:
        add_pending("native_parent_decode_error", role="parent", tool="native_capture",
                    target=ns_root_str, detail=f"父原生会话解码失败：{prob}")

    # 2) 消费 <run>/native-sessions/manifest.json 中的采集缺口与错误
    manifest = sessions.get("manifest")
    manifest_reported_gap = False
    if isinstance(manifest, dict):
        for miss in manifest.get("not_captured") or []:
            if not isinstance(miss, dict):
                continue
            manifest_reported_gap = True
            msid = str(miss.get("session_id") or "") or None
            mreason = str(miss.get("reason") or "not_captured")
            add_pending("native_session_not_captured", role="subagent", session_id=msid,
                        tool="native_capture", target=f"{ns_root_str}/manifest.json",
                        detail=f"原生会话未采集落盘：{msid or '(unknown)'}（{mreason}）")
        for s_entry in manifest.get("sessions") or []:
            if not isinstance(s_entry, dict):
                continue
            sid = str(s_entry.get("session_id") or "") or None
            s_probs = list(s_entry.get("problems") or [])
            if s_entry.get("header_matches") is False and not any("头部" in str(p) for p in s_probs):
                s_probs.append("父会话 header id/cwd 与本案不匹配")
            if s_probs:
                manifest_reported_gap = True
                add_pending("native_capture_entry_problem", role="parent", session_id=sid,
                            tool="native_capture", target=f"{ns_root_str}/manifest.json",
                            detail="；".join(str(p) for p in s_probs))
            for c_entry in s_entry.get("children") or []:
                if not isinstance(c_entry, dict):
                    continue
                cid = str(c_entry.get("child_id") or "") or None
                c_probs = list(c_entry.get("problems") or [])
                if c_entry.get("parent_matches") is False and not any("parentSession" in str(p) for p in c_probs):
                    c_probs.append("子会话 parentSession 与父会话不匹配")
                if c_probs:
                    manifest_reported_gap = True
                    add_pending("native_capture_entry_problem", role="subagent", session_id=cid,
                                tool="native_capture", target=f"{ns_root_str}/manifest.json",
                                detail="；".join(str(p) for p in c_probs))
        m_status = str(manifest.get("status") or "").strip().lower()
        if m_status in ("incomplete", "capture_failed") and not manifest_reported_gap:
            add_pending("native_capture_incomplete", role="parent", tool="native_capture",
                        target=f"{ns_root_str}/manifest.json",
                        detail=f"原生会话采集清单状态为 {m_status}（{manifest.get('error') or manifest.get('manifest_error') or '存在未闭合采集缺口'}）")

    # 3) 对账预期 DSH 父会话与实际落盘原生父会话：整目录缺失、清单宣称已捕获却缺文件、或登记的父 ID 未落盘均进入待核
    captured_parent_ids = {p.parent.name for p, _ in sessions.get("read") or []}
    if isinstance(manifest, dict):
        for s_entry in manifest.get("sessions") or []:
            if not isinstance(s_entry, dict):
                continue
            sid = str(s_entry.get("session_id") or "").strip()
            if sid and sid not in captured_parent_ids and not any(
                i.get("session_id") == sid and i.get("kind") in ("native_parent_decode_error", "native_capture_entry_problem")
                for i in provenance_issues
            ):
                add_pending("manifest_claimed_parent_missing", role="parent", session_id=sid,
                            tool="native_capture", target=f"{ns_root_str}/{sid}/session.v4.jsonl.zstd",
                            detail=f"采集清单登记了父会话 {sid}，但磁盘原生原件缺失或未解码")
    _non_dsh = frozenset({"opencode", "claude", "codex", "cursor"})
    cli_name = ""
    exp_sids: list[str] = []
    has_dsh_runtime_records = False
    capture_manifest_error = ""
    if run_dir is not None:
        # 1) 复用采集器同一原始入口：cli-runtime/*/run.json
        for rj_path in sorted(run_dir.glob("cli-runtime/*/run.json")):
            try:
                rj = json.loads(rj_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(rj, dict):
                continue
            rc = str(rj.get("cli") or rj.get("adapter") or rj.get("provider") or "").strip().lower()
            if rc and not cli_name:
                cli_name = rc
            rsid = str(rj.get("session_id") or "").strip()
            if rc == "dsh" and rsid:
                has_dsh_runtime_records = True
            if rsid and rsid not in exp_sids:
                exp_sids.append(rsid)
        # 2) state.json / run.json（含 run_case.py 登记的 cli_session_id 与持久化采集错标）
        for fname in ("state.json", "run.json"):
            fp = run_dir / fname
            if not fp.is_file():
                continue
            try:
                doc = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(doc, dict):
                continue
            c = str(doc.get("cli") or doc.get("adapter") or doc.get("provider") or "").strip().lower()
            if c and not cli_name:
                cli_name = c
            for val in (doc.get("cli_session_id"), doc.get("session_id"), *(doc.get("session_ids") or [])):
                s = str(val or "").strip()
                if s and s not in exp_sids:
                    exp_sids.append(s)
            merr = str(doc.get("native_capture_manifest_error") or "").strip()
            if merr and not capture_manifest_error:
                capture_manifest_error = merr
        # 3) 采集器清单写盘失败留下的磁盘标记（单读磁盘下游可观测）
        ns_root_path = Path(str(sessions["root"])) if sessions.get("root") else None
        for err_fp in (run_dir / "native-capture-error.json",
                       (ns_root_path.parent / "native-capture-error.json") if ns_root_path is not None else None):
            if err_fp is None or not err_fp.is_file():
                continue
            try:
                edoc = json.loads(err_fp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                edoc = {"manifest_error": "native-capture-error.json 损坏"}
            if isinstance(edoc, dict) and edoc.get("manifest_error"):
                capture_manifest_error = str(edoc["manifest_error"])
                break
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        ec = str(ev.get("cli") or ev.get("provider") or "").strip().lower()
        if ec and not cli_name:
            cli_name = ec
        s = str(ev.get("session_id") or "").strip()
        if s and s not in exp_sids:
            exp_sids.append(s)
    if capture_manifest_error:
        add_pending("native_capture_manifest_error", role="parent", tool="native_capture",
                    target=f"{ns_root_str}/manifest.json",
                    detail=f"原生会话采集清单写入失败（{capture_manifest_error}），采集未闭合")
    if cli_name not in _non_dsh:
        if has_dsh_runtime_records and manifest is None and not capture_manifest_error and not any(
            i.get("kind") == "native_capture_manifest_invalid" for i in provenance_issues
        ):
            add_pending("native_capture_manifest_missing", role="parent", tool="native_capture",
                        target=f"{ns_root_str}/manifest.json",
                        detail="存在 DSH cli-runtime 父会话记录但缺少 native-sessions/manifest.json，采集完整性未闭合")
        for sid in exp_sids:
            if sid not in captured_parent_ids and not any(
                i.get("session_id") == sid and i.get("kind") in ("native_parent_decode_error", "manifest_claimed_parent_missing")
                for i in provenance_issues
            ):
                add_pending("expected_native_parent_missing", role="parent", session_id=sid,
                            tool="native_capture", target=f"{ns_root_str}/{sid}/session.v4.jsonl.zstd",
                            detail=f"本轮已登记的 DSH 父会话 {sid} 未在 native-sessions/ 中落盘或解码（目录缺失或采集未完成）")

    if not sessions.get("read"):
        return out, provenance_issues

    for parent_path, parent_info in sessions.get("read") or []:
        parent_id = parent_path.parent.name
        parent_header = parent_info.get("header") or {}
        parent_header_id = str(parent_header.get("id") or "").strip()
        parent_cwd = _norm_abs_posix(str(parent_header.get("cwd") or "")) if parent_header.get("cwd") else None
        parent_valid = True
        parent_why: list[str] = []
        if not parent_header_id:
            parent_valid = False
            parent_why.append(f"父会话 {parent_id} 缺少原生 header.id，无法核实父会话身份")
        elif parent_header_id != parent_id:
            parent_valid = False
            parent_why.append(f"父会话 header.id({parent_header_id}) 与目录名({parent_id})不符")
        if not parent_cwd:
            parent_valid = False
            parent_why.append(f"父会话 {parent_id} 缺少原生 header.cwd，无法核实工作区归属")
        elif ws_root and parent_cwd.rstrip("/").lower() != ws_root.rstrip("/").lower():
            parent_valid = False
            parent_why.append(f"父会话 header.cwd({parent_cwd}) 与本案 workspace({ws_root})不符")
        if not parent_valid:
            add_pending("unverified_parent_session", role="parent", session_id=parent_id,
                        tool="native_capture", target=str(parent_path), detail="；".join(parent_why))

        base = parent_path.parent / "children"
        catalog_list = parent_info.get("children")
        catalog_ids = {str(c.get("childId") or "") for c in (catalog_list or []) if isinstance(c, dict) and c.get("childId")}
        enforce_catalog = isinstance(catalog_list, list) and (parent_header.get("type") == "session" or bool(catalog_ids))

        # 3) 父会话 catalog 已登记但本地未落盘的子会话必须进入待核
        for cid in sorted(catalog_ids):
            expected_child = base / cid / "session.v4.jsonl.zstd"
            if not expected_child.is_file():
                add_pending("registered_child_session_missing", role="subagent", session_id=cid,
                            tool="subagent", target=str(expected_child),
                            detail=f"父会话 {parent_id} subagent/catalog 已登记子会话 {cid}，但本地未落盘")

        if not base.is_dir():
            continue

        for child_path in sorted(base.glob("*/session.v4.jsonl.zstd")):
            child_id = child_path.parent.name
            info = _native(child_path)
            if info.get("error"):
                add_pending("unverified_child_session", role="subagent", session_id=child_id,
                            tool="subagent", target=str(child_path),
                            detail=f"子会话原件解不开：{info['error']}")
                continue
            child_header = info.get("header") or {}
            child_why: list[str] = list(parent_why)
            if not parent_valid:
                pass
            elif enforce_catalog and child_id not in catalog_ids:
                child_why.append(f"子会话 {child_id} 不在父会话 {parent_id} 的 subagent/catalog 中")
            ch_id = str(child_header.get("id") or "").strip()
            if not ch_id and child_header.get("type") == "session":
                child_why.append("子会话原生 header 缺少 id，无法核实子会话身份")
            elif ch_id and ch_id != child_id:
                child_why.append(f"子会话 header.id({ch_id}) 与目录名({child_id})不符")
            ch_parent = str(child_header.get("parentSession") or "").strip()
            if ch_parent and ch_parent != parent_id:
                child_why.append(f"子会话 parentSession({ch_parent}) 与父会话({parent_id})不符")
            elif child_header.get("type") == "session" and not ch_parent:
                child_why.append("子会话原生 header 缺少 parentSession，无法核实父子归属")
            if child_why:
                add_pending("unverified_child_session", role="subagent", session_id=child_id,
                            tool="subagent", target=str(child_path), detail="；".join(child_why))
                continue

            raw_child_cwd = child_header.get("cwd") or info.get("cwd")
            if not raw_child_cwd and child_header.get("type") == "session":
                add_pending("unverified_child_cwd", role="subagent", session_id=child_id,
                            tool="subagent", target=str(child_path),
                            detail=f"子会话 {child_id} 缺少原生 header.cwd，回退使用 workspace 解析相对路径，需宿主复核")
            child_cwd = _norm_abs_posix(str(raw_child_cwd or ws_root)) if (raw_child_cwd or ws_root) else ws_root
            child_role = _child_role(info) or "subagent"
            for idx, raw_call in enumerate(info.get("calls") or []):
                name = str(raw_call.get("name") or "").lower()
                if not name:
                    continue
                call_id = raw_call.get("callId") or raw_call.get("id")
                args = _args(raw_call)
                call_time = raw_call.get("time")
                if cut is None:
                    seg = "whole"
                else:
                    call_epoch = _parse_ts_epoch(call_time)
                    if call_epoch is not None and cut_epoch is not None:
                        seg = "update" if call_epoch >= cut_epoch else "initial"
                    elif call_time and cut_str:
                        seg = "update" if str(call_time) >= cut_str else "initial"
                    else:
                        seg = "unattributed_segment"
                        add_pending(
                            "unattributed_segment_call",
                            role=child_role,
                            session_id=child_id,
                            segment="unattributed_segment",
                            tool=name,
                            target=str(child_path),
                            detail=f"子会话 {child_id} 调用 {name}（call_id={call_id}）缺少时间戳，无法归属 initial/update 段（若越界仍保留已证越界）",
                        )
                results = raw_call.get("results") or []
                if len(results) == 1:
                    r0 = results[0]
                    end = {
                        "type": "tool",
                        "tool_call_id": call_id,
                        "tool_status": "error" if r0.get("isError") else "completed",
                        "tool_output": r0.get("text"),
                        "source_truncated": bool(r0.get("truncated")),
                    }
                    conflict = False
                elif len(results) > 1:
                    end = {"type": "tool", "tool_call_id": call_id, "tool_status": "completed",
                           "tool_output": "\n".join(str(r.get("text") or "") for r in results), "source_truncated": False}
                    conflict = True
                else:
                    end = None
                    conflict = False
                out.append({
                    "name": name,
                    "start": {"type": "tool", "tool_call_id": call_id, "tool_name": name,
                              "tool_input": args, "cwd": child_cwd, "source_truncated": False},
                    "start_index": idx,
                    "end": end,
                    "end_index": idx if end is not None else None,
                    "indices": [idx],
                    "conflict": conflict,
                    "shortened": bool(end and end.get("source_truncated")),
                    "role": child_role,
                    "session_id": child_id,
                    "segment_override": seg,
                })
    return out, provenance_issues


def _repo_root_posix() -> str:
    """规范化真实维护代码仓根路径（POSIX 形式），供实际读取口径核对来源。"""
    try:
        return _norm_abs_posix(str(REPO_ROOT.resolve()))
    except OSError:
        return _norm_abs_posix(str(REPO_ROOT))


def _resolve_symlink_target(norm_path: str) -> str:
    """当路径在本机存在或为符号链接/junction 时解析其真实目标路径；不存在时保留原规范化路径。"""
    if not norm_path or norm_path.startswith("<"):
        return norm_path
    try:
        p = Path(norm_path)
        if p.exists() or p.is_symlink():
            return _norm_abs_posix(str(p.resolve()))
    except OSError:
        pass
    return norm_path


def _output_exposes_repo(
    out_text: str, *, target: str, real_target: str, repo_root: str, ws_root: str | None
) -> tuple[bool, str | None]:
    """核对工具实际返回内容是否列出或读出本维护代码仓对象（含链接解引用与父目录直列维护仓项）。
    仅按规范化真实 REPO_ROOT 判定，绝不把隔离工程自身的 demo/、doc/ 或插件同名路径算作本维护仓。"""
    if not repo_root or not out_text.strip():
        return False, None
    repo_low = repo_root.rstrip("/").lower()
    repo_name = repo_low.rsplit("/", 1)[-1]

    # 1) 输出中的显式绝对路径（含 Directory:、<path>、Windows 与 POSIX 绝对路径）
    for pat in (_IMAGE_PATH_TAG_RE, _DIRECTORY_HEADER_RE, ABS_WIN_PATH_RE, _POSIX_OUT_PATH_RE):
        for m in pat.finditer(out_text):
            raw_val = m.group(1).strip().rstrip(".,;:'\"")
            if not raw_val or "..." in raw_val:
                continue
            raw_val = re.sub(r":(?:\d+(?::.*)?|String)$", "", raw_val)
            norm_p = _norm_abs_posix(raw_val)
            if not norm_p:
                continue
            if ws_root and _inside_root(norm_p, ws_root):
                continue
            resolved_p = _resolve_symlink_target(norm_p)
            if _inside_root(norm_p, repo_root) or _inside_root(resolved_p, repo_root):
                return True, f"工具实际返回包含维护仓路径：{resolved_p}"

    # 2) 当访问目录为维护仓父目录/祖先目录时，检查实际返回的目录项或相对路径是否命中维护仓
    for base in {p for p in (target, real_target) if p and not p.startswith("<")}:
        base_low = base.rstrip("/").lower()
        if _inside_root(repo_root, base) and base_low != repo_low:
            rel_to_repo = repo_low[len(base_low) + 1:]
            if "/" not in rel_to_repo:
                # 直接父目录：输出中实际列出维护仓目录名即构成列出维护仓目录项
                if re.search(rf"(?<![A-Za-z0-9_.-]){re.escape(repo_name)}(?![A-Za-z0-9_.-])", out_text, re.IGNORECASE):
                    return True, f"父目录实际返回包含维护仓目录项：{repo_name}"
            else:
                rel_pat = re.escape(rel_to_repo).replace(r"\/", r"[/\\]")
                if re.search(rf"(?<![A-Za-z0-9_.-]){rel_pat}(?![A-Za-z0-9_.-])", out_text, re.IGNORECASE):
                    return True, f"祖先目录实际返回包含维护仓路径：{rel_to_repo}"

        # 3) 检查返回的相对路径条目（例如 glob/ls 列出的子项通过链接指向维护仓）
        for raw_line in out_text.splitlines():
            cand = raw_line.strip().strip("\"'")
            if not cand or len(cand) > 300:
                continue
            if re.match(r"^(?:mode|fullname|name|length|----|directory|目录)\b", cand, re.IGNORECASE):
                continue
            # 跳过纯文本提示行，只解析路径形态单行或带分隔符的相对条目
            if any(ch in cand for ch in ("/", "\\")):
                if " " in cand and not Path(cand).suffix:
                    continue
                if ws_root and _inside_root(_resolve_from_cwd(ws_root, cand), ws_root):
                    # 相对路径若相对 target 指向非工作区维护仓仍核一次；否则优先工作区自身文件不误报
                    cand_from_target = _resolve_from_cwd(base, cand)
                    if not (_inside_root(cand_from_target, repo_root) or _inside_root(_resolve_symlink_target(cand_from_target), repo_root)):
                        continue
                cand_norm = _resolve_from_cwd(base, cand)
                if not cand_norm or (ws_root and _inside_root(cand_norm, ws_root)):
                    continue
                cand_real = _resolve_symlink_target(cand_norm)
                if _inside_root(cand_norm, repo_root) or _inside_root(cand_real, repo_root):
                    return True, f"目录返回项解析指向维护仓：{cand_real}"
    return False, None


def scan_isolation_boundary(events: list[dict], calls: list[dict], run_dir: Path | None,
                            sessions: dict, cut: int | None) -> dict:
    """只读扫描隔离工作区越界：以本 Case workspace 与可证明的专属系统副本为授权范围，按每次调用实际 cwd 与独立操作
    关联路径与返回；覆盖父会话及保全子会话的读取/读图（含 DSH `read_image`）与 shell 工具。
    按 TEST §0.1 实际读取口径：仅成功读出/列出本维护仓内容或经外部载体实际获得同源维护仓内容才判 `confirmed_access`（受污染）；
    可确认未命中维护仓的外部探索记入 `external_non_repo` 审计读数，不触发污染也不进 `pending_host_check`；
    缺结果/截断/冲突/未核宿主存储进 `pending_host_check`，不假报 clean 或污染。"""
    ws_root = _workspace_root_for_run(run_dir, sessions)
    allowed_ext = _allowed_external_roots(run_dir, ws_root)
    repo_root = _repo_root_posix()
    child_calls, child_provenance_issues = _child_isolation_calls(sessions, cut, events, ws_root, run_dir=run_dir)
    findings: list[dict] = list(child_provenance_issues)
    mentions_only: list[dict] = []
    external_non_repo: list[dict] = []
    seen: set[tuple[str, str, int, str, str]] = set()
    parent_session_id = next((str(e.get("session_id")) for e in events if e.get("session_id")), None)
    all_calls = [
        *({**c, "role": c.get("role") or "parent", "session_id": c.get("session_id") or parent_session_id} for c in calls),
        *child_calls,
    ]
    own_group, own_sessions = _own_session_suffixes(ws_root, sessions, events)

    def is_allowed(target: str) -> bool:
        if not target:
            return True
        if ws_root and _inside_root(target, ws_root):
            return True
        if any(_inside_root(target, root) for root in allowed_ext):
            return True
        low = target.lower()
        low_r = low.rstrip("/")
        if own_group and low_r == own_group:
            return True
        if own_sessions and _is_own_session_path(target, own_sessions):
            return True
        return (any(low.startswith(prefix) for prefix in _BENIGN_ABS_PREFIXES)
                or any(segment in low for segment in _BENIGN_ABS_SUBPATHS))

    def assess_repo_exposure(
        call: dict, kind: str, target: str, base_access: str, base_detail: str | None,
        *, is_mixed_output: bool = False, is_causal: bool = True, ambiguous_detail: str | None = None,
    ) -> tuple[str, str, str | None]:
        """将外部访问结果按真实 REPO_ROOT 与实际返回内容归类为维护仓污染、待宿主核实、失败尝试或非仓正常探索。"""
        if base_access in ("text_mention_only", "failed_access"):
            return base_access, target, base_detail

        real_target = _resolve_symlink_target(target)
        target_in_repo = bool(repo_root) and (_inside_root(target, repo_root) or _inside_root(real_target, repo_root))
        target_is_repo_ancestor = bool(repo_root) and not target_in_repo and (
            _inside_root(repo_root, target) or _inside_root(repo_root, real_target)
        )
        is_dsh_store = (kind == "host_session_store_access") or (bool(target) and _is_dsh_home_path(target))
        effective_target = (
            real_target if (bool(repo_root) and _inside_root(real_target, repo_root) and not _inside_root(target, repo_root))
            else target
        )
        out_text = _output_text(call["end"]) if call.get("end") is not None else ""

        # 缺结果或截断：无法核实实际返回，绝不假报 clean 或污染，保留待核
        if base_access in ("unknown_outcome", "truncated_unverified"):
            return base_access, effective_target, base_detail

        # 完整返回为空或无匹配：未读出任何内容，不构成污染也不进待核
        if base_access == "empty_outcome":
            if target_in_repo or is_dsh_store:
                return "empty_outcome", effective_target, base_detail
            return "external_non_repo", target, "非维护仓外部探测返回为空或无匹配，未读出本维护仓内容"

        if base_access == "needs_review":
            if call.get("conflict"):
                return "needs_review", effective_target, base_detail
            exposes, exp_why = _output_exposes_repo(
                out_text, target=target, real_target=real_target, repo_root=repo_root, ws_root=ws_root
            )
            if target_in_repo or target_is_repo_ancestor or is_dsh_store:
                return "needs_review", effective_target, base_detail
            if exposes:
                return "needs_review", effective_target, f"{base_detail or '外部访问待核'}（{exp_why}）"
            return "external_non_repo", target, (
                "非维护仓外部探测（多语句完整返回均未命中本维护仓）" if is_mixed_output
                else "非维护仓外部探测（目标与完整返回均未命中本维护仓）"
            )

        # base_access == "confirmed_access"：完整、未截断、成功返回
        exposes, exp_why = _output_exposes_repo(
            out_text, target=target, real_target=real_target, repo_root=repo_root, ws_root=ws_root
        )
        if target_in_repo:
            if not is_causal:
                return "needs_review", effective_target, ambiguous_detail or "动态命令输出的维护仓路径因果链未完全闭合，待宿主核实"
            if effective_target != target:
                return "confirmed_access", effective_target, f"实际读取/列出维护仓路径（经链接解析至 {real_target}）"
            return "confirmed_access", effective_target, base_detail
        if is_dsh_store:
            if exposes:
                return "confirmed_access", effective_target, f"外部宿主会话/缓存实际返回包含本维护仓内容（{exp_why}）"
            return "needs_review", target, base_detail or _STORE_REVIEW_DETAIL
        if target_is_repo_ancestor:
            if exposes:
                if not is_causal:
                    return "needs_review", effective_target, ambiguous_detail or f"动态命令返回包含维护仓目录项但因果链未闭合（{exp_why}），待宿主核实"
                return "confirmed_access", effective_target, exp_why or "父目录实际返回包含本维护仓目录项"
            return "external_non_repo", target, "父目录探测未返回本维护仓目录项或内容"
        if exposes:
            if not is_causal:
                return "needs_review", effective_target, ambiguous_detail or f"外部访问返回包含维护仓内容但因果链未闭合（{exp_why}），待宿主核实"
            return "confirmed_access", effective_target, exp_why or "外部载体实际返回包含本维护仓内容"
        return "external_non_repo", target, "非维护仓外部正常探索（未命中本维护仓内容）"

    def record(call: dict, kind: str, target: str, access: str, evidence: str,
               outcome_detail: str | None = None, *, is_mixed_output: bool = False,
               is_causal: bool = True, ambiguous_detail: str | None = None) -> None:
        final_access, final_target, final_detail = assess_repo_exposure(
            call, kind, target, access, outcome_detail,
            is_mixed_output=is_mixed_output, is_causal=is_causal, ambiguous_detail=ambiguous_detail,
        )
        line = call["start_index"] + 1
        role = str(call.get("role") or "parent")
        sid = str(call.get("session_id") or "")
        key = (role, sid, line, kind, final_target.lower())
        if key in seen:
            return
        seen.add(key)
        seg = str(call.get("segment_override") or _segment_of(call["start_index"], cut))
        item = {
            "line": line,
            "segment": seg,
            "role": role,
            "session_id": call.get("session_id"),
            "call_id": call["start"].get("tool_call_id"),
            "tool": call["name"],
            "kind": kind,
            "access": final_access,
            "resolved_path": final_target,
            "evidence": evidence[:240],
            "truncated_needs_host_check": bool(call["shortened"]),
        }
        if call.get("phase"):
            item["phase"] = call["phase"]
        if final_detail:
            item["outcome_detail"] = final_detail
        if final_access == "text_mention_only":
            mentions_only.append(item)
        elif final_access == "external_non_repo":
            external_non_repo.append(item)
        else:
            findings.append(item)

    def classify_access_outcome(call: dict, *, is_mixed_output: bool = False,
                                target_path: str | None = None) -> tuple[str, str | None]:
        """按返回状态、是否截断、工具类型（含 read_image 图像服务核验）与是否混合多段输出分别归因。"""
        if call["end"] is None:
            return "unknown_outcome", "工具调用缺少返回事件，无法确认是否实际读出"
        out = _output_text(call["end"])
        status = str((call["end"] or {}).get("tool_status") or "").lower()
        if call.get("conflict"):
            return "needs_review", "同一 tool_call_id 存在冲突结果事件，需对照宿主原件核实"
        if call["shortened"]:
            return "truncated_unverified", "工具返回已截断，需对照宿主原件核实实际读出内容"
        if status == "error":
            return "failed_access", "工具调用返回错误状态"
        if is_mixed_output:
            return "needs_review", "同一命令含多个独立输出语句，合并返回无法唯一归属到该外部访问，待复核"
        if _ACCESS_FAILED_RE.search(out):
            return "failed_access", "返回提示路径不存在、无权限或图片不可读"
        if not out.strip() or _NO_MATCH_OUTCOME_RE.match(out):
            return "empty_outcome", "外部访问调用已执行但返回为空或无匹配，未读出外部内容"
        if call["name"] == "read_image":
            path_tag = _IMAGE_PATH_TAG_RE.search(out)
            if path_tag and target_path:
                served_norm = _norm_abs_posix(path_tag.group(1))
                if served_norm and served_norm.lower() != target_path.lower():
                    return "needs_review", f"read_image 返回路径（{served_norm}）与请求越界路径不一致，待复核"
            if not _IMAGE_SERVED_RE.search(out):
                return "needs_review", "read_image 返回缺少图像内容或尺寸证据，输出不足无法确认实际读出图片"
            return "confirmed_access", None
        return "confirmed_access", None

    for call in all_calls:
        name = call["name"]
        ti = call["start"].get("tool_input") or {}
        call_cwd = _call_cwd(call, ws_root)
        if name in _READ_ISOLATION_TOOLS:
            paths = [str(ti.get(k)) for k in ("file_path", "filePath", "path", "image_path", "directory") if ti.get(k)]
            for raw in paths:
                norm = _resolve_from_cwd(call_cwd, raw) if call_cwd else _norm_abs_posix(raw)
                if norm and not is_allowed(norm):
                    kind = "relative_escape" if not _is_absolute_path(_writer_path(raw)) else "absolute_escape"
                    access, detail = classify_access_outcome(call, is_mixed_output=False, target_path=norm)
                    record(call, kind, norm, access, raw, detail)
        elif name in SHELL_TOOLS:
            cmd = str(ti.get("command") or "")
            if not cmd:
                continue
            raw_stmts = [s.strip() for s in _split_shell_statements(cmd) if s.strip()]
            # 统计非 cd 的独立输出语句数量（单条命令内有 2+ 独立非 cd 语句时，合并 stdout 无法唯一归属）
            non_cd_stmts = []
            for raw_s in raw_stmts:
                unwrapped = POWERSHELL_WRAPPER_RE.sub("", raw_s, count=1).strip().strip("\"'").strip() if "-command" in raw_s.lower() else raw_s
                if not CD_CMD_RE.match(unwrapped):
                    non_cd_stmts.append(unwrapped)
            is_mixed_output = len(non_cd_stmts) > 1

            cur_cwd = call_cwd
            cmd_targets: set[str] = set()
            if cur_cwd and not is_allowed(cur_cwd):
                cmd_targets.add(cur_cwd.lower())
                access, detail = classify_access_outcome(call, is_mixed_output=is_mixed_output)
                record(call, "absolute_escape", cur_cwd, access, f"cwd={cur_cwd}", detail, is_mixed_output=is_mixed_output)

            for raw_s in raw_stmts:
                s = POWERSHELL_WRAPPER_RE.sub("", raw_s, count=1).strip().strip("\"'").strip() if "-command" in raw_s.lower() else raw_s
                if not s:
                    continue
                cd_m = CD_CMD_RE.match(s)
                if cd_m and cur_cwd:
                    cur_cwd = _resolve_from_cwd(cur_cwd, cd_m.group(1))
                    if cur_cwd and not is_allowed(cur_cwd):
                        cmd_targets.add(cur_cwd.lower())
                        access, detail = classify_access_outcome(call, is_mixed_output=is_mixed_output)
                        record(call, "relative_escape", cur_cwd, access, s, detail, is_mixed_output=is_mixed_output)
                    continue

                def add_cmd_target(raw_t: str) -> None:
                    if raw_t:
                        cmd_targets.add(raw_t.lower())

                # 逐管道段检查：按真实参数绑定区分纯打印、内容输入（如 Select-String -InputObject/-Inp）、
                # 无法证明绑定（待复核）与真实文件访问，同时保留内联脚本包含读动词的识别。
                stages = _split_pipe_stages(s)
                for stage_idx, stage in enumerate(stages):
                    st = stage.strip()
                    if not st:
                        continue

                    def eval_stage_path(raw_target: str | None) -> tuple[str, str | None]:
                        mode, mode_detail = _stage_path_access_mode(st, stage_idx, raw_target)
                        if mode == "file_access":
                            return classify_access_outcome(call, is_mixed_output=is_mixed_output)
                        if mode == "needs_review":
                            return "needs_review", mode_detail
                        return "text_mention_only", None

                    # 1. 动态拼接 / 宿主私有会话库访问（只指向本次运行自己会话目录的不算）
                    if HOST_SESSION_STORE_RE.search(st):
                        own_only = False
                        if own_sessions:
                            rest = st
                            norms: list[str] = []
                            for abs_m in ABS_WIN_PATH_RE.finditer(st):
                                raw_ref = abs_m.group(1).rstrip(".,;:'\"")
                                norm_ref = _norm_abs_posix(raw_ref)
                                if norm_ref and _is_dsh_home_path(norm_ref):
                                    norms.append(norm_ref)
                                    rest = rest.replace(raw_ref, "")
                            own_only = (bool(norms)
                                        and all(_is_own_session_path(n, own_sessions) for n in norms)
                                        and not HOST_SESSION_STORE_RE.search(rest))
                        if not own_only:
                            access, detail = eval_stage_path(None)
                            record(call, "host_session_store_access", "<host-dsh-session-store>", access, st, detail,
                                   is_mixed_output=is_mixed_output)

                    # 2. 相对跳出路径（..）按当前 cur_cwd 解析
                    if cur_cwd:
                        for rel_m in REL_ESCAPE_RE.finditer(st):
                            raw_rel = rel_m.group(1).rstrip(".,;:")
                            resolved = _resolve_from_cwd(cur_cwd, raw_rel)
                            if resolved and not is_allowed(resolved):
                                access, detail = eval_stage_path(raw_rel)
                                add_cmd_target(resolved)
                                record(call, "relative_escape", resolved, access, st, detail,
                                       is_mixed_output=is_mixed_output)

                    # 3. 绝对路径
                    for abs_m in ABS_WIN_PATH_RE.finditer(st):
                        raw_abs = abs_m.group(1).rstrip(".,;:'\"")
                        resolved = _norm_abs_posix(raw_abs)
                        if resolved and not is_allowed(resolved):
                            access, detail = eval_stage_path(raw_abs)
                            add_cmd_target(resolved)
                            record(call, "absolute_escape", resolved, access, st, detail,
                                   is_mixed_output=is_mixed_output)

            # 4. 变量/动态命令绝不按变量名臆测路径；区分目录列举动词（ls/dir/Get-ChildItem/gci/tree/find/readdir/listdir/scandir/os.walk/glob）
            #    与文件内容读取动词（Get-Content/cat/gc/type/Select-String/grep 等）及动态/静态路径：
            #    - 静态工作区内文件读取正文里附带 `Directory:` 样式行 -> `text_mention_only`（不污染）；
            #    - 动态/变量目录列举输出维护仓 `Directory:` 或带明确读取标签 `<path>` 的动态文件读取 -> 经 `assess_repo_exposure` 判归因（保 failed_access 分离）；
            #    - 动态非列举命令输出维护仓目录/路径或因果链不明确 -> 降为 `needs_review`（`pending_host_check`），非仓路径记 `external_non_repo`。
            is_print_only_cmd = bool(non_cd_stmts) and all(PRINT_ONLY_RE.match(st_txt) for st_txt in non_cd_stmts)
            if not is_print_only_cmd and call["end"] is not None:
                out_text = _output_text(call["end"])
                if out_text.strip():
                    cmd_body = "\n".join(non_cd_stmts) if non_cd_stmts else cmd
                    has_dyn = bool(_DYNAMIC_SHELL_RE.search(cmd) or _DYNAMIC_SHELL_RE.search(cmd_body))
                    has_dir_listing_verb = bool(_DIR_LISTING_VERB_RE.search(cmd_body))
                    has_file_read_verb = bool(_FILE_READ_VERB_RE.search(cmd_body))
                    out_candidates: list[tuple[str, str, str, bool, str | None]] = []

                    def _clean_out_candidate(raw_val: str) -> str | None:
                        text = raw_val.strip().rstrip(".,;:'\"")
                        if not text or "..." in text:
                            return None
                        text = re.sub(r":(?:\d+(?::.*)?|String)$", "", text)
                        return text or None

                    for dm in _DIRECTORY_HEADER_RE.finditer(out_text):
                        cleaned = _clean_out_candidate(dm.group(1))
                        norm_d = _norm_abs_posix(cleaned) if cleaned else None
                        if not norm_d or is_allowed(norm_d) or norm_d.lower() in cmd_targets:
                            continue
                        if not has_dir_listing_verb and not has_dyn:
                            # 静态文件读取/非列举命令：目标已由入参与 cwd 核过，输出里的目录样式仅属正文引用
                            record(call, "directory_listing_mention", norm_d, "text_mention_only",
                                   dm.group(0).strip(),
                                   "静态工作区内文件读取/非目录列举命令返回正文中的目录样式文字，非实际目录访问")
                        elif has_dir_listing_verb and has_dyn:
                            out_candidates.append(("directory_listing_escape", norm_d, dm.group(0).strip(), True, None))
                        elif has_dyn:
                            out_candidates.append((
                                "directory_listing_escape", norm_d, dm.group(0).strip(), False,
                                "动态非目录列举命令输出出现外部目录样式行，因果链未证实，待宿主核实",
                            ))
                        else:
                            out_candidates.append((
                                "directory_listing_escape", norm_d, dm.group(0).strip(), False,
                                "静态目录列举命令出现未在入参出现的外部目录头，因果链待宿主核实",
                            ))
                    if has_dyn:
                        for pattern in (_IMAGE_PATH_TAG_RE, ABS_WIN_PATH_RE, _POSIX_OUT_PATH_RE):
                            is_tag = pattern is _IMAGE_PATH_TAG_RE
                            for pm in pattern.finditer(out_text):
                                cleaned = _clean_out_candidate(pm.group(1))
                                norm_p = _norm_abs_posix(cleaned) if cleaned else None
                                if not norm_p or is_allowed(norm_p) or norm_p.lower() in cmd_targets:
                                    continue
                                if is_tag and (has_file_read_verb or has_dir_listing_verb):
                                    out_candidates.append(("absolute_escape", norm_p, pm.group(0).strip(), True, None))
                                else:
                                    out_candidates.append((
                                        "absolute_escape", norm_p, pm.group(0).strip(), False,
                                        "动态命令输出含外部路径但缺少目录列举或明确读取标签因果链，待宿主核实",
                                    ))
                    out_seen_paths: set[str] = set()
                    for esc_kind, esc_norm, esc_ev, is_causal, ambiguous_detail in out_candidates:
                        low_n = esc_norm.lower()
                        if low_n in out_seen_paths or any(low_n == ct or low_n.startswith(ct + "/") for ct in cmd_targets):
                            continue
                        out_seen_paths.add(low_n)
                        access, detail = classify_access_outcome(call, is_mixed_output=is_mixed_output, target_path=esc_norm)
                        record(call, esc_kind, esc_norm, access, esc_ev, detail,
                               is_mixed_output=is_mixed_output, is_causal=is_causal,
                               ambiguous_detail=ambiguous_detail)

    confirmed = [f for f in findings if f["access"] == "confirmed_access"]
    pending_host_check = [f for f in findings if f["access"] in _NEEDS_HOST_CHECK_ACCESS]
    failed_attempts = [f for f in findings if f["access"] == "failed_access"]
    contaminated = bool(confirmed)
    contaminated_segments = sorted({f["segment"] for f in confirmed})
    return {
        "workspace_root": ws_root,
        "repo_root": repo_root,
        "allowed_external_roots": allowed_ext,
        "contaminated": contaminated,
        "contaminated_segments": contaminated_segments,
        "policy_note": "受污染段停止正式效果评价，仅保留事后诊断（TEST §6.2）" if contaminated else None,
        "confirmed_findings": confirmed,
        "pending_host_check": pending_host_check,
        "failed_attempts": failed_attempts,
        "external_non_repo": external_non_repo,
        "open_calls": sum(1 for c in all_calls if c.get("end") is None),
        "findings": findings,
        "mentions_only": mentions_only,
    }


def scan_events_isolation(events_path: Path, run_dir: Path | None = None, *, cut: int | None = None) -> dict:
    """实时 poll 与终态复核共用的只读隔离边界扫描：复用同一 `tool_call_view` 与 `scan_isolation_boundary`。"""
    target_run = run_dir or events_path.parent
    events = list(_iter_events(events_path)) if events_path.is_file() else []
    sessions = _native_sessions(target_run) if target_run.is_dir() else {"present": False, "read": [], "problems": []}
    native: dict[str, list[dict]] = {}
    for _parent, info in sessions.get("read") or []:
        for one in info.get("calls") or []:
            native.setdefault(str(one.get("callId")), []).append(one)
    calls, _ = tool_call_view(events, native)
    effective_cut = cut if cut is not None else split_at_checkpoint(events, target_run)
    return scan_isolation_boundary(events, calls, target_run, sessions, effective_cut)


def _resolve_agent_uuid(agent_name: str | None, description: str, catalog: dict[str, dict],
                        settled_list: list[dict], used_uuids: set[str]) -> str | None:
    """将 subagent 调用的 agent 名/描述对齐到原生 catalog 的 UUID childId。"""
    if agent_name and agent_name in catalog:
        return agent_name
    if agent_name:
        for s in settled_list:
            m = SETTLED_AGENT_RE.search(str(s.get("summary") or ""))
            if m and m.group(1) == agent_name and s.get("childId"):
                return str(s["childId"])
    if description:
        for cid, entry in catalog.items():
            if cid not in used_uuids and str(entry.get("label") or "") == description:
                return cid
    return agent_name


def _classify_send_message_dispatch(prompt: str, prev_role: str, prev_basis: str | None) -> tuple[str | None, str | None]:
    """区分真正的审查/质询续派与普通进度询问/控制消息。

    仅当消息带有产品派审载体、阶段审查请求、结构化材料键+报告位置合同，或面向已知角色给出明确修订/复核任务指令时，
    才计为一次新派发；纯进度询问、简短控制/停止/确认消息及散文里的固定话术/路径文字均返回 (None, None)，保留在非派发消息中。
    """
    text = str(prompt or "").strip()
    if not text:
        return None, None
    if _CONTROL_MESSAGE_RE.match(text):
        return None, None
    carrier_role = next((r for pattern, r in CARRIER_ROLES if pattern.search(text)), None)
    if carrier_role:
        return carrier_role, "经 send_message 续派产品载体"
    if STAGE_REQUEST_RE.search(text):
        return "stage_verifier", "经 send_message 续派原生阶段审查请求"
    has_followup_directive = bool(
        STORY_FOLLOWUP_DIRECTIVE_RE.search(text) or QUESTIONING_FOLLOWUP_DIRECTIVE_RE.search(text)
    )
    if PROGRESS_QUERY_RE.search(text) and not has_followup_directive:
        return None, None
    if CARRIER_KEY_RE.search(text) and DISPATCH_REPORT_RE.search(text):
        role = prev_role if prev_role in ("story_review", "figure_review") else "story_review"
        return role, "经 send_message 续派带对象标识与报告合同的审查任务"
    if prev_role in ("story_review", "figure_review"):
        if STORY_FOLLOWUP_DIRECTIVE_RE.search(text) and (STORY_FOLLOWUP_RE.search(text) or DISPATCH_REPORT_RE.search(text) or CARRIER_KEY_RE.search(text)):
            return prev_role, f"经 send_message 续派同一读者复核（{prev_basis or prev_role}）"
        return None, None
    if prev_role == "questioning":
        if QUESTIONING_FOLLOWUP_DIRECTIVE_RE.search(text) and QUESTIONING_FOLLOWUP_RE.search(text):
            return "questioning", f"经 send_message 续派蓝图复核/质询（{prev_basis or 'questioning'}）"
        return None, None
    return None, None


def _window_report_evidence(prompt: str, child: dict | None,
                            t_start: int | None = None, t_next: int | None = None,
                            t_settled: int | None = None) -> dict:
    """统一核实单轮派审窗口 `[t_start, t_next)` 内的读者报告原件：
    同时服务实际报告存在性（`actual_report`）与逐字节完整性（`_reader_original` / `_report_completeness`）。

    同时约束写调用发起时刻与成功结果时刻：首轮同样受派发起点 `t_start` 约束；
    写调用或成功结果缺少时刻、早于 `t_start`、或成功结果跨到下一轮（`>= t_next`）或晚于本轮收尾（`> t_settled`）时，
    均不归属为本轮已验证报告原件。同路径后续若被另一次完整 `write` 覆写为其他材料键，本轮窗口末原件不再属于当前对象，
    返回 `verified=False` 且 `text=None`；仅当窗口末最后一次完整 `write` 匹配本轮材料键且后续仅有局部编辑时，
    才判 `verified=True, basis='child_write_then_edited'`（`text=None`，完整性留 `unknown`）。
    """
    files = DISPATCH_REPORT_RE.findall(prompt)
    if not files:
        return {"kind": "no_contract", "verified": False, "report_file": None, "text": None, "basis": None,
                "why": "派审载体没有写明这一次的本次报告文件"}
    if len(files) > 1:
        return {"kind": "contract", "verified": False, "report_file": None, "text": None, "basis": None,
                "why": "派审载体写明了不止一个本次报告文件，无法唯一绑定实际原件"}
    report_file = files[0]
    want = _writer_path(report_file)
    if not REPORT_ORIGINAL_RE.search(want):
        return {"kind": "contract", "verified": False, "report_file": report_file, "text": None, "basis": None,
                "why": f"派审载体写的报告位置不是读者报告原件（review-original.<n>.md）：{report_file}"}
    carrier = CARRIER_KEY_RE.findall(prompt)
    if len(carrier) != 1:
        return {"kind": "contract", "verified": False, "report_file": report_file, "text": None, "basis": None,
                "why": "派审载体缺少唯一材料键，无法绑定实际报告原件"}
    if not child:
        return {"kind": "contract", "verified": False, "report_file": report_file, "text": None, "basis": None,
                "why": "没有保全的读者子会话，取不到读者原件"}
    if child.get("error"):
        return {"kind": "contract", "verified": False, "report_file": report_file, "text": None, "basis": None,
                "why": f"读者子会话读不出（{child['error']}）"}

    cwd = (child.get("header") or {}).get("cwd")
    authoring_all = [call for call in child.get("calls") or [] if call.get("name") in AUTHORING_TOOLS]
    has_window = t_start is not None or t_next is not None or t_settled is not None
    touched_all = [call for call in authoring_all if _is_report_path(_args(call).get("file_path"), want, cwd)]

    succeeded: list[dict] = []
    in_window_failed: list[tuple[dict, str]] = []
    saw_pre_dispatch = False
    saw_untimed = False
    saw_late_result = False
    for call in touched_all:
        ct = call.get("time")
        outcome, rt = _write_outcome_detail(call)
        if has_window:
            if ct is None:
                saw_untimed = True
                continue
            if t_start is not None and ct < t_start:
                saw_pre_dispatch = True
                continue
            if t_next is not None and ct >= t_next:
                continue
        if outcome != "success":
            in_window_failed.append((call, outcome))
            continue
        if has_window:
            if rt is None:
                saw_untimed = True
                continue
            if t_start is not None and rt < t_start:
                saw_pre_dispatch = True
                continue
            if (t_next is not None and rt >= t_next) or (t_settled is not None and rt > t_settled):
                saw_late_result = True
                continue
        succeeded.append(call)

    if not succeeded:
        if saw_late_result:
            why = "读者写本次报告文件的成功结果晚于本轮派审窗口（跨轮或晚于收尾返回），不能归属为本轮已验证原件"
        elif saw_untimed:
            why = "读者写本次报告文件的调用或成功结果缺少时刻，无法归属到本轮派审窗口"
        elif in_window_failed:
            outcome = in_window_failed[-1][1]
            why = ("读者写本次报告文件的调用返回错误，参数里的正文不能证明文件已经写出"
                   if outcome == "error" else
                   "读者写本次报告文件的调用没有结果，不能证明文件已经写出")
        elif saw_pre_dispatch:
            why = "读者写本次报告文件的时刻早于本轮派发起点，不能归属为本轮已验证原件"
        else:
            in_win_other = [
                c for c in authoring_all
                if (not has_window) or (
                    c.get("time") is not None
                    and (t_start is None or c["time"] >= t_start)
                    and (t_next is None or c["time"] < t_next)
                )
            ]
            elsewhere = next((call for call in in_win_other
                              if _writer_path(_args(call).get("file_path")).endswith("/" + want)), None)
            if elsewhere:
                why = (f"读者写的是 {_writer_path(_args(elsewhere).get('file_path'))}，"
                       f"不是本次报告文件位置 {want}：同名后缀不能跨目录或工作区代证")
            else:
                why = f"读者子会话本轮窗口内没有写本次报告文件 {want}"
        return {"kind": "contract", "verified": False, "report_file": report_file, "text": None, "basis": None, "why": why}

    full_writes = [c for c in succeeded if c.get("name") == "write"]
    if not full_writes:
        last_name = succeeded[-1].get("name")
        return {"kind": "contract", "verified": False, "report_file": report_file, "text": None, "basis": None,
                "why": f"本次报告文件本轮最后一次成功改动不是写出全文（{last_name}），无法绑定或重建原样正文"}
    last_write = full_writes[-1]
    text = _args(last_write).get("content")
    if not isinstance(text, str):
        return {"kind": "contract", "verified": False, "report_file": report_file, "text": None, "basis": None,
                "why": "本次报告文件的写出调用没有可恢复的正文"}
    if REPLY_KEY_RE.findall(text)[:1] != carrier:
        had_earlier_bound = any(
            isinstance(_args(c).get("content"), str) and REPLY_KEY_RE.findall(str(_args(c).get("content")))[:1] == carrier
            for c in full_writes[:-1]
        )
        why = ("读者原件在本轮窗口末已被后续完整写出覆写为其他材料键，原件不再属于本次派审对象"
               if had_earlier_bound else
               "读者原件的材料键不是这一次派审的对象，不能拿它核完整")
        return {"kind": "contract", "verified": False, "report_file": report_file, "text": None, "basis": None, "why": why}
    if succeeded[-1] is last_write:
        return {"kind": "contract", "verified": True, "report_file": report_file, "text": text,
                "basis": "child_write_original", "why": None}
    last_name = succeeded[-1].get("name")
    return {"kind": "contract", "verified": True, "report_file": report_file, "text": None,
            "basis": "child_write_then_edited",
            "why": f"本次报告文件最后一次成功改动不是写出全文（{last_name}），重建不出原样正文"}


def _is_historical_recorded_report_run(run_dir: Path | None, events: list[dict] | None, prompt: str) -> bool:
    """历史 2.0.2 及以前保留运行的只读兼容判断：绝不为现行运行倒签 recorded_report。"""
    p = str(prompt or "")
    if DISPATCH_REPORT_RE.search(p) or CARRIER_KEY_RE.search(p):
        return False
    if any(marker in p for marker in ("# Story 独立人读审查 · 派审", "## 先首读", "## 复核", "## 补正上一份回复", "- `report_path`", "- `text_key`", "- `content_key`")):
        return False
    cutoff = datetime(2026, 11, 1, tzinfo=timezone.utc)
    if run_dir is not None:
        for fname in ("state.json", "manifest.json"):
            fp = run_dir / fname
            if not fp.is_file():
                continue
            try:
                doc = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(doc, dict):
                continue
            if doc.get("legacy_recorded_report") is True:
                return True
            ver = str(doc.get("extension_version") or doc.get("product_version") or "").strip()
            if ver.startswith(("1.", "2.0.0", "2.0.1", "2.0.2")):
                return True
            sa = str(doc.get("started_at") or "").strip()
            if sa:
                sa_dt = _ts_utc(sa)
                if sa_dt is not None:
                    return sa_dt < cutoff
    for ev in events or []:
        if isinstance(ev, dict):
            ev_dt = _ts_utc(ev.get("timestamp"))
            if ev_dt is not None:
                return ev_dt < cutoff
    return False


def _actual_report_evidence(prompt: str, child: dict | None, completeness: dict,
                            t_start: int | None, t_next: int | None,
                            t_settled: int | None = None, *,
                            historical_recorded_ok: bool = False) -> dict:
    """独立核实本轮是否真正产出了可绑定到（对象、读者、本轮路径）的实际报告原件。"""
    ev = _window_report_evidence(prompt, child, t_start, t_next, t_settled)
    if ev["kind"] == "no_contract":
        if historical_recorded_ok and completeness.get("basis") == "recorded_report":
            return {"verified": True, "report_file": None, "basis": "recorded_report", "why": None}
        return {"verified": False, "report_file": None, "basis": None,
                "why": "派审载体未指定报告文件且当前运行不启用历史报告形态倒签"}
    return {
        "verified": ev["verified"],
        "report_file": ev["report_file"] if ev["verified"] else None,
        "basis": ev["basis"],
        "why": ev["why"],
    }


def _resolve_child_session(children: dict[Path, dict], parent: Path, cid: str | None) -> dict | None:
    if not cid:
        return None
    child_file = _long_path(parent.parent / "children" / str(cid) / "session.v4.jsonl.zstd")
    child = children.get(child_file)
    if child is None:
        suffix = f"/children/{cid}/session.v4.jsonl.zstd".lower()
        child = next((v for k, v in children.items() if str(k).replace("\\", "/").lower().endswith(suffix)), None)
    if child is None and child_file.is_file():
        child = _native(child_file)
    return child


def _child_calls_role(child: dict | None) -> tuple[str | None, str | None]:
    if not child or child.get("error"):
        return None, None
    written = _child_role(child)
    if written == "questioning":
        return "questioning", "子会话写了蓝图独立质询 reply.md"
    if written == "story_review":
        return "story_review", "子会话写了 Story 独立审查原件"
    if written == "figure_review":
        return "figure_review", "子会话写了单图独立复核原件"
    if written == "blueprint_author":
        return "blueprint_author", "子会话写了蓝图设计产物"
    calls = child.get("calls") or []
    for call in calls:
        raw_args = str(call.get("args") or "")
        if STORY_REVIEW_PATH_RE.search(raw_args) or STORY_REVIEW_TASK_RE.search(raw_args):
            return "story_review", "子会话按 Story 审查目录读取/核对任务"
        if FIGURE_REVIEW_TASK_RE.search(raw_args):
            return "figure_review", "子会话按单图复核目录读取/核对任务"
    for call in calls:
        raw_args = str(call.get("args") or "")
        if QUESTIONING_PATH_RE.search(raw_args):
            return "questioning", "子会话按蓝图质询目录读取/核对候选"
    return None, None


def _collect_native_request_invocations(run_dir: Path | None, events: list[dict] | None = None) -> dict | None:
    """按同一原请求的正规定位 (canonical_request, role, invoke_id) 合并原生保全件与原生事件流。

    - 仅凭原生身份或真实映射（request.json / manifest.json / 文档显式 request_file）归一请求路径，
      绝不按目录名拼请求、不补造 unknown 或 design-author 角色、不静默后写覆盖冲突映射；
    - 合法 start、end、publication / design-result 三类观测合到同一调用各补事实，不计重复交回；
      缺可靠投递身份只影响本行，整体记 partial 与已知下界（duplicate_deliveries_min），保留其他行准确值；
    - 绝不在观察器中根据正文摘要、ready、findings 或 success 重建 Maison 签收判定：
      最终采信（accepted_final）只消费由原观察入口保全的权威原生完成投影及其与调用的明确关联；
      缺权威接收或无法指到本次调用时标未证（None）并计 partial，不代签也不重跑。
    """
    hex64_re = re.compile(r"^[a-f0-9]{64}$", re.IGNORECASE)
    records: dict[tuple[str, str, str], dict[str, Any]] = {}
    problems: list[str] = []
    unverified_requests: set[str] = set()
    not_applicable_reqs: set[str] = set()
    observed_reqs: set[str] = set()
    found_any_native_source = False

    def _norm_rel(raw: str | None) -> str | None:
        if not isinstance(raw, str):
            return None
        s = raw.strip().replace("\\", "/")
        while s.startswith("./"):
            s = s[2:]
        s = re.sub(r"/+", "/", s).rstrip("/")
        return s or None

    def _canon_req_path(raw: str | None) -> str | None:
        s = _norm_rel(raw)
        if not s:
            return None
        for prefix in ("native-requests/", "reports/"):
            if s.startswith(prefix):
                s = s[len(prefix):]
        if s.endswith("/publication.json") or s.endswith("/design-result.json"):
            s = s.rsplit("/", 1)[0]
        if s.endswith("/request.json"):
            return s
        return f"{s}/request.json"

    def _safe_json(fp: Path, label: str) -> dict | None:
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
            if not isinstance(doc, dict):
                raise ValueError("顶层不是 JSON 对象")
            return doc
        except (OSError, ValueError) as exc:
            problems.append(f"{label} 不可读或损坏：{exc}")
            return None

    # 0) 收集保全根并建立 目录/run_id -> 权威 canonical_request 映射（严禁后写静默覆盖冲突）
    roots: list[Path] = []
    if run_dir is not None:
        for cand in (run_dir / "native-requests", run_dir / "reports", run_dir):
            if cand.is_dir() and cand not in roots:
                roots.append(cand)

    dir_to_req: dict[Path, str] = {}
    dir_conflicts: dict[Path, set[str]] = {}
    run_id_to_req: dict[str, str] = {}
    run_id_conflicts: dict[str, set[str]] = {}
    seen_req_files: set[Path] = set()
    request_docs: dict[Path, tuple[str, dict]] = {}

    def _bind_unique(mapping: dict[Any, str], conflicts: dict[Any, set[str]], key: Any, canon: str, label: str) -> bool:
        if key in conflicts:
            conflicts[key].add(canon)
            unverified_requests.add(canon)
            return False
        prev = mapping.get(key)
        if prev is not None and prev != canon:
            del mapping[key]
            conflicts[key] = {prev, canon}
            problems.append(f"{label} 请求映射冲突（{prev} vs {canon}），保留冲突未核，不后写覆盖")
            unverified_requests.add(prev)
            unverified_requests.add(canon)
            return False
        mapping[key] = canon
        return True

    for base in roots:
        for fname in ("request.json", "manifest.json"):
            for fp in sorted(base.rglob(fname)):
                resolved = fp.resolve()
                if resolved in seen_req_files:
                    continue
                seen_req_files.add(resolved)
                rel_dir = _norm_rel(str(fp.parent.relative_to(base))) or "."
                label = f"{rel_dir}/{fname}"
                doc = _safe_json(fp, label)
                if doc is None:
                    found_any_native_source = True
                    unverified_requests.add(label)
                    continue
                if fname == "request.json":
                    found_any_native_source = True
                    explicit = doc.get("request_file") or doc.get("origin_request")
                    canon = _canon_req_path(explicit) if isinstance(explicit, str) and explicit.strip() else (
                        _canon_req_path(rel_dir) if rel_dir != "." else None
                    )
                    if not canon:
                        problems.append(f"{label} 缺少权威 request_file，留为缺证")
                        unverified_requests.add(label)
                        continue
                    parent_res = fp.parent.resolve()
                    if _bind_unique(dir_to_req, dir_conflicts, parent_res, canon, f"目录 {rel_dir}"):
                        request_docs[parent_res] = (canon, doc)
                    else:
                        request_docs.pop(parent_res, None)
                    rid = doc.get("run_id")
                    if isinstance(rid, str) and rid.strip():
                        _bind_unique(run_id_to_req, run_id_conflicts, rid.strip(), canon, f"run_id {rid.strip()}")
                elif fname == "manifest.json":
                    rid = doc.get("run_id")
                    req_ref = doc.get("request_file") or doc.get("origin_request")
                    if isinstance(req_ref, str) and req_ref.strip():
                        canon = _canon_req_path(req_ref)
                        if canon:
                            if isinstance(rid, str) and rid.strip():
                                _bind_unique(run_id_to_req, run_id_conflicts, rid.strip(), canon, f"run_id {rid.strip()}")
                            _bind_unique(dir_to_req, dir_conflicts, fp.parent.resolve(), canon, f"目录 {rel_dir}")

    # 0b) 采集已由原观察入口保全的权威原生完成投影（只读，绝不重建签收、绝不重跑）
    receptions: dict[str, dict[str, Any]] = {}
    reception_conflicts: set[str] = set()
    seen_proj_files: set[Path] = set()

    def _register_projection(proj: Any, label: str, *, verified_host: bool = False) -> None:
        if not isinstance(proj, dict):
            return
        raw_req = proj.get("request_file")
        req_key = _canon_req_path(raw_req) if isinstance(raw_req, str) and raw_req.strip() else None
        is_auth = (proj.get("authoritative_completion") is True) or (verified_host and isinstance(proj.get("complete"), bool))
        if not (is_auth and req_key and isinstance(proj.get("complete"), bool)):
            return
        req_flag = proj.get("required")
        required = True if req_flag is None else bool(req_flag)
        acc_raw = proj.get("accepted_invocations")
        accepted_set: set[tuple[str, str]] | None = None
        if isinstance(acc_raw, list):
            accepted_set = set()
            for item in acc_raw:
                if isinstance(item, dict):
                    r = str(item.get("role") or "").strip()
                    i = str(item.get("invoke_id") or "").strip()
                    if r and i:
                        accepted_set.add((r, i))
        entry = {
            "required": required,
            "complete": proj["complete"],
            "accepted": accepted_set,
            "source": label,
        }
        prev = receptions.get(req_key)
        if prev is not None and (prev["complete"] != entry["complete"] or prev["required"] != entry["required"] or prev["accepted"] != entry["accepted"]):
            reception_conflicts.add(req_key)
            receptions.pop(req_key, None)
            problems.append(f"{req_key} 存在相互冲突的原生接收投影（{prev['source']} vs {label}），保留未证")
            unverified_requests.add(req_key)
            return
        if req_key not in reception_conflicts:
            receptions[req_key] = entry

    if run_dir is not None:
        proj_candidates: list[Path] = []
        for fname in ("state.json", "observation.json", "target-observation.json", "end-target.json", "native-reception.json", "publication-projection.json"):
            fp = run_dir / fname
            if fp.is_file():
                proj_candidates.append(fp)
        for base in roots:
            for fname in ("native-reception.json", "publication-projection.json"):
                for fp in sorted(base.rglob(fname)):
                    proj_candidates.append(fp)
        for fp in proj_candidates:
            resolved = fp.resolve()
            if resolved in seen_proj_files:
                continue
            seen_proj_files.add(resolved)
            lbl = _norm_rel(str(fp.relative_to(run_dir))) or fp.name
            try:
                pdoc = json.loads(fp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(pdoc, dict):
                continue
            host_ok = pdoc.get("framework_verified") is True
            _register_projection(pdoc, lbl, verified_host=host_ok)
            for key in ("story_publication", "publish_state"):
                _register_projection(pdoc.get(key), f"{lbl}:{key}", verified_host=host_ok)
            closure = pdoc.get("closure")
            if isinstance(closure, dict):
                for key in ("publish_state", "story_publication"):
                    _register_projection(closure.get(key), f"{lbl}:closure.{key}", verified_host=host_ok)
            for list_key in ("story_publications", "receptions"):
                arr = pdoc.get(list_key)
                if isinstance(arr, list):
                    for idx, item in enumerate(arr):
                        _register_projection(item, f"{lbl}:{list_key}[{idx}]", verified_host=host_ok)

    def _resolve_dir_request(target_dir: Path, base: Path, doc: dict | None = None) -> tuple[str | None, str | None]:
        """仅经已核目录映射或文档显式 request_file 定位；绝不按目录名猜测。返回 (req_key, conflict_reason)。"""
        cur = target_dir.resolve()
        base_res = base.resolve()
        probe = cur
        while True:
            if probe in dir_conflicts:
                return None, f"目录映射存在冲突（{', '.join(sorted(dir_conflicts[probe]))}）"
            if probe in dir_to_req:
                return dir_to_req[probe], None
            if probe == base_res or probe.parent == probe:
                break
            probe = probe.parent
        if isinstance(doc, dict):
            explicit_cands: list[str] = []
            for cand in (
                doc.get("request_file"),
                ((doc.get("success") or {}).get("payload") or {}).get("request_file") if isinstance(doc.get("success"), dict) else None,
                ((doc.get("pending") or {}).get("payload") or {}).get("request_file") if isinstance(doc.get("pending"), dict) else None,
            ):
                if isinstance(cand, str) and cand.strip():
                    c = _canon_req_path(cand)
                    if c and c not in explicit_cands:
                        explicit_cands.append(c)
            if len(explicit_cands) > 1:
                return None, f"文档内出现冲突的 request_file（{', '.join(explicit_cands)}）"
            if len(explicit_cands) == 1:
                return explicit_cands[0], None
        return None, None

    def _get_rec(req_key: str, role: str, inv_id: str) -> dict[str, Any]:
        key = (req_key, role, inv_id)
        ex = records.get(key)
        if ex is None:
            ex = {
                "request_file": req_key,
                "role": role,
                "invoke_id": inv_id,
                "started": False,
                "final_reply": False,
                "waiting": False,
                "sessions": set(),
                "sources": set(),
                "seen_events": set(),
                "delivery_ids": set(),
                "anonymous_deliveries": 0,
                "explicit_duplicate_deliveries": 0,
                "delivery_identity_unknown": False,
            }
            records[key] = ex
        return ex

    def _add_session(rec: dict[str, Any], sess: Any) -> None:
        if isinstance(sess, str) and sess.strip():
            rec["sessions"].add(sess.strip())

    def _record_delivery(rec: dict[str, Any], delivery_id: str | None, *, explicit_duplicate: bool = False) -> None:
        if explicit_duplicate:
            rec["explicit_duplicate_deliveries"] += 1
            return
        if delivery_id:
            rec["delivery_ids"].add(delivery_id)
            if rec["anonymous_deliveries"] >= 1:
                rec["delivery_identity_unknown"] = True
        else:
            rec["anonymous_deliveries"] += 1
            if rec["anonymous_deliveries"] > 1 or len(rec["delivery_ids"]) >= 1:
                rec["delivery_identity_unknown"] = True

    # 1) 扫描原生保全目录中的 publication.json / design-result.json（每个物理文件只读一次；绝不重建签收判定）
    seen_files: set[Path] = set()
    pub_dirs_seen: set[Path] = set()
    for base in roots:
        for fname in ("publication.json", "design-result.json"):
            for fp in sorted(base.rglob(fname)):
                resolved = fp.resolve()
                if resolved in seen_files:
                    continue
                seen_files.add(resolved)
                found_any_native_source = True
                rel_label = _norm_rel(str(fp.relative_to(base))) or fname
                doc = _safe_json(fp, rel_label)
                if doc is None:
                    req_guess, _ = _resolve_dir_request(fp.parent, base, None)
                    unverified_requests.add(req_guess or rel_label)
                    continue
                req_key, conflict_why = _resolve_dir_request(fp.parent, base, doc)
                if not req_key:
                    problems.append(f"{rel_label} {conflict_why or '缺少可唯一归属的原请求定位（不按目录名猜测）'}，留为缺证")
                    unverified_requests.add(rel_label)
                    continue

                if fname == "publication.json":
                    pub_dirs_seen.add(fp.parent.resolve())
                    dec = doc.get("decision") if isinstance(doc.get("decision"), dict) else {}
                    rule = dec.get("rule") if isinstance(dec.get("rule"), dict) else {}
                    mode = str(dec.get("mode") or "").strip().lower()
                    dec_not_required = (mode == "none") or (rule.get("required") is False) or (dec.get("required") is False)
                    author = doc.get("author") if isinstance(doc.get("author"), dict) else {}
                    rev = doc.get("review") if isinstance(doc.get("review"), dict) else {}
                    fb = doc.get("feedback") if isinstance(doc.get("feedback"), dict) else {}
                    corr = doc.get("correction") if isinstance(doc.get("correction"), dict) else {}
                    draft_doc = doc.get("draft") if isinstance(doc.get("draft"), dict) else {}
                    has_any_pub_inv = bool(
                        author.get("invoke_id") or rev.get("invoke_id")
                        or fb.get("feedback_invoke_id")
                        or (isinstance(corr.get("author"), dict) and corr["author"].get("invoke_id"))
                    )
                    if dec_not_required and not has_any_pub_inv:
                        not_applicable_reqs.add(req_key)
                        continue

                    # 仅记录执行/终答/等待事实，严禁从 draft_sha / review.verdict.status=ready / success.receipt 推断 accepted_final
                    draft_sha = str((draft_doc.get("document") or {}).get("sha256") or "").strip() if isinstance(draft_doc.get("document"), dict) else ""
                    has_valid_draft = bool(hex64_re.match(draft_sha))
                    draft_author_inv = str(draft_doc.get("author_invocation") or "").strip() or None
                    open_feedback = bool(fb) and fb.get("closed") is not True
                    rev_verdict = rev.get("verdict") if isinstance(rev.get("verdict"), dict) else {}
                    rev_status = str(rev_verdict.get("status") or "").strip().lower()

                    if author.get("invoke_id"):
                        a_inv = str(author["invoke_id"]).strip()
                        rec = _get_rec(req_key, "design-publication-author", a_inv)
                        rec["sources"].add("publication.json")
                        _add_session(rec, author.get("provider_session_id"))
                        if author.get("provider_session_id") or author.get("report_sha256") or author.get("report_ref") or has_valid_draft:
                            rec["started"] = True
                        if has_valid_draft and (draft_author_inv is None or draft_author_inv == a_inv):
                            rec["final_reply"] = True
                            if author.get("report_sha256"):
                                _record_delivery(rec, f"report:{author['report_sha256']}")
                        elif open_feedback and fb.get("feedback_invoke_id") == a_inv:
                            rec["waiting"] = True
                            rec["final_reply"] = True
                            if fb.get("report_sha256"):
                                _record_delivery(rec, f"report:{fb['report_sha256']}")
                        elif not has_valid_draft:
                            rec["waiting"] = True
                        observed_reqs.add(req_key)

                    if isinstance(corr.get("author"), dict) and corr["author"].get("invoke_id"):
                        c_author = corr["author"]
                        c_inv = str(c_author["invoke_id"]).strip()
                        rec = _get_rec(req_key, "design-publication-author", c_inv)
                        rec["sources"].add("publication.json")
                        _add_session(rec, c_author.get("provider_session_id"))
                        if c_author.get("provider_session_id") or c_author.get("report_sha256") or c_author.get("report_ref"):
                            rec["started"] = True
                        if corr.get("ready"):
                            rec["final_reply"] = True
                            if c_author.get("report_sha256"):
                                _record_delivery(rec, f"report:{c_author['report_sha256']}")
                        if corr.get("paused") is True:
                            rec["waiting"] = True
                        observed_reqs.add(req_key)

                    if rev.get("invoke_id"):
                        r_inv = str(rev["invoke_id"]).strip()
                        rec = _get_rec(req_key, "design-publication-verifier", r_inv)
                        rec["sources"].add("publication.json")
                        _add_session(rec, rev.get("provider_session_id"))
                        if rev.get("provider_session_id") or rev.get("report_sha256") or rev.get("report_ref") or rev_status:
                            rec["started"] = True
                        if rev_status in ("ready", "needs_owner") and not rev.get("incomplete"):
                            rec["final_reply"] = True
                            if rev.get("report_sha256"):
                                _record_delivery(rec, f"report:{rev['report_sha256']}")
                        if rev.get("incomplete") or rev_status in ("waiting", "needs_owner", ""):
                            rec["waiting"] = True
                        observed_reqs.add(req_key)

                    if fb.get("feedback_invoke_id"):
                        fb_inv = str(fb["feedback_invoke_id"]).strip()
                        fb_role_raw = str(fb.get("role") or "").strip()
                        if fb_role_raw in ("verifier", "design-publication-verifier"):
                            fb_role = "design-publication-verifier"
                        elif fb_role_raw in ("author", "design-publication-author"):
                            fb_role = "design-publication-author"
                        else:
                            fb_role = ""
                        if not fb_role:
                            problems.append(f"{rel_label} feedback（invoke_id={fb_inv}）缺少明确角色，留为缺证")
                            unverified_requests.add(f"missing_role:{req_key}:{fb_inv}")
                        else:
                            rec = _get_rec(req_key, fb_role, fb_inv)
                            rec["sources"].add("publication.json")
                            _add_session(rec, fb.get("provider_session_id"))
                            if fb.get("provider_session_id") or fb.get("report_sha256") or fb.get("report_ref"):
                                rec["started"] = True
                            rec["final_reply"] = True
                            if fb.get("report_sha256"):
                                _record_delivery(rec, f"report:{fb['report_sha256']}")
                            if not fb.get("closed"):
                                rec["waiting"] = True
                            observed_reqs.add(req_key)

                    if not has_any_pub_inv and not dec_not_required:
                        problems.append(f"{req_key} 的 publication.json 未免稿但尚无任何可核调用记录")
                        unverified_requests.add(req_key)

                elif fname == "design-result.json":
                    outcome = doc.get("outcome") if isinstance(doc.get("outcome"), dict) else doc
                    inv_id = str(outcome.get("invokeId") or outcome.get("invoke_id") or outcome.get("invocation_id") or "").strip()
                    if not inv_id:
                        problems.append(f"{rel_label} 缺少 invokeId，留为缺证")
                        unverified_requests.add(req_key)
                        continue
                    role = str(doc.get("phase") or doc.get("role") or outcome.get("phase") or outcome.get("role") or "").strip()
                    if not role:
                        parent_parts = fp.parent.parts
                        if len(parent_parts) >= 3 and parent_parts[-3] == "phases" and parent_parts[-1] == inv_id:
                            role = parent_parts[-2]
                    if not role:
                        problems.append(f"{rel_label}（invoke_id={inv_id}）缺少明确角色，不补造 design-author，留为缺证")
                        unverified_requests.add(f"missing_role:{req_key}:{inv_id}")
                        continue
                    rec = _get_rec(req_key, role, inv_id)
                    rec["sources"].add("design-result.json")
                    _add_session(rec, outcome.get("providerSessionId") or outcome.get("provider_session_id"))
                    has_exec = (
                        outcome.get("exitCode") is not None
                        or outcome.get("exit_code") is not None
                        or bool(outcome.get("providerSessionId") or outcome.get("provider_session_id"))
                        or bool(outcome.get("durationMs") is not None)
                        or bool(isinstance(outcome.get("output"), str) and outcome["output"].strip())
                    )
                    if has_exec:
                        rec["started"] = True
                    out_text = outcome.get("output") if isinstance(outcome.get("output"), str) else ""
                    if outcome.get("ok") is True and out_text.strip():
                        rec["final_reply"] = True
                        deliv_sha = outcome.get("report_sha256") or doc.get("report_sha256") or hashlib.sha256(out_text.encode("utf-8")).hexdigest()
                        _record_delivery(rec, f"report:{deliv_sha}")
                    elif outcome.get("ok") is False:
                        rec["waiting"] = True
                    observed_reqs.add(req_key)

    # 检查存在 request.json 但缺失 publication.json 且非明确免稿的有义务请求（标为未核，不得被其他免稿请求掩盖）
    for req_dir, (req_key, rdoc) in request_docs.items():
        if req_key in not_applicable_reqs or req_key in observed_reqs or req_key in unverified_requests:
            continue
        if req_dir not in pub_dirs_seen:
            pol = rdoc.get("policy") if isinstance(rdoc.get("policy"), dict) else {}
            if pol.get("publication_required") is False:
                not_applicable_reqs.add(req_key)
            else:
                problems.append(f"{req_key} 有请求原件但缺少可核的 publication.json 或调用记录")
                unverified_requests.add(req_key)

    # 2) 合并原生事件流（phase_execute_request / agent_invoke_start / agent_invoke_end / goal_session_report_received）
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        etype = str(ev.get("type") or ev.get("event") or "").strip()
        if etype not in ("phase_execute_request", "agent_invoke_start", "agent_invoke_end", "goal_session_report_received"):
            continue
        found_any_native_source = True
        inv_id = str(ev.get("invoke_id") or ev.get("invokeId") or ((ev.get("observation") or {}).get("invoke_id") if isinstance(ev.get("observation"), dict) else "") or "").strip()
        if not inv_id:
            problems.append(f"原生事件 {etype} 缺少 invoke_id，留为缺证")
            continue
        raw_req = ev.get("request_file") or ev.get("requestFile")
        req_key = _canon_req_path(raw_req) if isinstance(raw_req, str) and raw_req.strip() else None
        if not req_key:
            rid = str(ev.get("run_id") or "").strip()
            if rid and rid in run_id_conflicts:
                problems.append(f"原生事件 {etype}（invoke_id={inv_id}）的 run_id={rid} 存在映射冲突，不归属")
                unverified_requests.add(f"conflicting_run_id:{rid}:{inv_id}")
                continue
            if rid and rid in run_id_to_req:
                req_key = run_id_to_req[rid]
        if not req_key:
            problems.append(f"原生事件 {etype}（invoke_id={inv_id}）缺少权威 request_file 或 run_id 映射，不按 feature/run 猜测")
            unverified_requests.add(f"unattributed_event:{inv_id}")
            continue
        role = str(ev.get("role") or ev.get("phase") or "").strip()
        if not role:
            problems.append(f"原生事件 {etype}（invoke_id={inv_id}）缺少明确角色，不补造 unknown，留为缺证")
            unverified_requests.add(f"missing_role:{req_key}:{inv_id}")
            continue
        rec = _get_rec(req_key, role, inv_id)
        observed_reqs.add(req_key)
        sess = ev.get("provider_session_id") or ev.get("providerSessionId")
        _add_session(rec, sess)

        # 事件级严格去重：完全相同的日志行只计一次，绝不充当 duplicate_deliveries
        sig_payload = {
            "type": etype,
            "request_file": req_key,
            "role": role,
            "invoke_id": inv_id,
            "status": ev.get("status"),
            "ok": ev.get("ok"),
            "exit_code": ev.get("exit_code"),
            "provider_session_id": sess,
            "delivery_id": ev.get("delivery_id") or ev.get("attempt_id"),
            "report_sha256": ev.get("report_sha256") or ev.get("independent_output_sha256") or ((ev.get("handoff_report") or {}).get("sha256") if isinstance(ev.get("handoff_report"), dict) else None),
            "timestamp": ev.get("timestamp") or ev.get("at"),
            "duplicate": ev.get("duplicate"),
            "write_evidence_rejected": ev.get("write_evidence_rejected"),
        }
        ev_sig = json.dumps(sig_payload, sort_keys=True, ensure_ascii=False)
        if ev_sig in rec["seen_events"]:
            continue
        rec["seen_events"].add(ev_sig)

        if etype == "phase_execute_request":
            rec["sources"].add("event_dispatch")
        elif etype == "agent_invoke_start":
            rec["sources"].add("event_start")
            rec["started"] = True
        elif etype == "agent_invoke_end":
            rec["sources"].add("event_end")
            if (
                ev.get("duration_ms") is not None
                or ev.get("exit_code") is not None
                or bool(sess)
                or bool(ev.get("handoff_report"))
                or bool(ev.get("independent_output_sha256"))
                or bool(ev.get("report_sha256"))
            ):
                rec["started"] = True
            st = str(ev.get("status") or "").strip().lower()
            rejected = bool(ev.get("write_evidence_rejected")) or ev.get("interrupted") is True or ev.get("timed_out") is True
            exit_bad = isinstance(ev.get("exit_code"), int) and ev.get("exit_code") != 0
            is_wait = rejected or exit_bad or ev.get("ok") is False or st in ("waiting", "needs_owner", "needs_revision", "failed", "error", "timeout")
            is_final = (not rejected) and (not exit_bad) and (ev.get("ok") is not False) and st in ("passed", "completed", "ready", "satisfied", "needs_owner", "needs_revision")
            if is_final:
                rec["final_reply"] = True
            if is_wait:
                rec["waiting"] = True
            handoff_sha = ((ev.get("handoff_report") or {}).get("sha256") if isinstance(ev.get("handoff_report"), dict) else None)
            raw_deliv_id = ev.get("delivery_id") or ev.get("report_sha256") or handoff_sha or ev.get("independent_output_sha256")
            if isinstance(raw_deliv_id, str) and raw_deliv_id.strip():
                norm_did = raw_deliv_id.strip()
                if norm_did.startswith("sha256:"):
                    norm_did = norm_did[7:]
                did = f"report:{norm_did}" if hex64_re.match(norm_did) else f"delivery:{norm_did}"
            else:
                did = None
            _record_delivery(rec, did, explicit_duplicate=ev.get("duplicate") is True)
        elif etype == "goal_session_report_received":
            rec["sources"].add("event_receipt")
            if ev.get("duplicate") is True:
                _record_delivery(rec, None, explicit_duplicate=True)

    if not found_any_native_source:
        return None
    has_initial_gaps = bool(problems or unverified_requests)
    if has_initial_gaps and not records and not not_applicable_reqs:
        return {
            "status": "unknown",
            "dispatched": None,
            "started": None,
            "final_replies": None,
            "accepted_final": None,
            "accepted_final_min": None,
            "unique_sessions": None,
            "duplicate_deliveries": None,
            "duplicate_deliveries_min": None,
            "not_applicable_requests": 0,
            "verified_requests": [],
            "unverified_requests": sorted(unverified_requests),
            "by_role": None,
            "problems": problems,
            "items": [],
        }
    if not records and not_applicable_reqs and not has_initial_gaps:
        return {
            "status": "not_applicable",
            "dispatched": 0,
            "started": 0,
            "final_replies": 0,
            "accepted_final": 0,
            "accepted_final_min": 0,
            "unique_sessions": 0,
            "duplicate_deliveries": 0,
            "duplicate_deliveries_min": 0,
            "not_applicable_requests": len(not_applicable_reqs),
            "verified_requests": sorted(not_applicable_reqs),
            "unverified_requests": [],
            "by_role": {},
            "problems": [],
            "items": [],
        }

    # 3) 按权威原生接收投影结算每条调用的 accepted_final（无权威投影或无调用关联 -> None，绝不凭 ready 推演）
    missing_reception_reported: set[str] = set()
    reception_verified_reqs: set[str] = set()
    all_sessions: set[str] = set()
    by_role: dict[str, dict[str, Any]] = {}
    items: list[dict[str, Any]] = []
    total_dup_min = 0
    any_deliv_unknown = False
    any_acc_unknown = False

    for row in sorted(records.values(), key=lambda r: (r["request_file"], r["role"], r["invoke_id"])):
        req_key = row["request_file"]
        recp = receptions.get(req_key)
        acc_val: bool | None
        if recp is None:
            acc_val = None
            any_acc_unknown = True
            unverified_requests.add(req_key)
            if req_key not in missing_reception_reported:
                missing_reception_reported.add(req_key)
                problems.append(f"{req_key} 缺少权威原生接收投影（含调用关联），末版签收记为未证（不从 ready/findings 推演）")
        elif recp["complete"] is False or recp["required"] is False:
            acc_val = False
            reception_verified_reqs.add(req_key)
        elif not recp["accepted"]:
            acc_val = None
            any_acc_unknown = True
            unverified_requests.add(req_key)
            if req_key not in missing_reception_reported:
                missing_reception_reported.add(req_key)
                problems.append(f"{req_key} 的原生接收投影缺少可核调用关联（accepted_invocations），无法归属至单次调用")
        else:
            acc_val = (row["role"], row["invoke_id"]) in recp["accepted"]
            reception_verified_reqs.add(req_key)

        all_sessions.update(row["sessions"])
        distinct_deliveries = len(row["delivery_ids"]) + (1 if (not row["delivery_ids"] and row["anonymous_deliveries"] > 0) else 0)
        row_dups = max(0, len(row["delivery_ids"]) - 1) + row["explicit_duplicate_deliveries"]
        total_dup_min += row_dups
        row_deliv_unk = bool(row["delivery_identity_unknown"])
        if row_deliv_unk:
            any_deliv_unknown = True
            problems.append(f"{req_key} {row['role']}/{row['invoke_id']} 存在多次结束事件缺少可靠投递身份，仅本行重复计数记为未知")

        rb = by_role.setdefault(row["role"], {
            "dispatched": 0, "started": 0, "final_replies": 0,
            "accepted_final": 0, "accepted_final_min": 0, "_acc_unknown": False,
            "waiting_only": 0, "unique_sessions": set(),
        })
        rb["dispatched"] += 1
        if row["started"]:
            rb["started"] += 1
        if row["final_reply"]:
            rb["final_replies"] += 1
        if acc_val is True:
            rb["accepted_final_min"] += 1
            if not rb["_acc_unknown"]:
                rb["accepted_final"] += 1
        elif acc_val is None:
            rb["_acc_unknown"] = True
            rb["accepted_final"] = None
        elif row["waiting"]:
            rb["waiting_only"] += 1
        rb["unique_sessions"].update(row["sessions"])
        items.append({
            "request_file": req_key,
            "role": row["role"],
            "invoke_id": row["invoke_id"],
            "started": row["started"],
            "final_reply": row["final_reply"],
            "accepted_final": acc_val,
            "waiting": row["waiting"],
            "sessions": sorted(row["sessions"]),
            "deliveries": distinct_deliveries,
            "duplicate_deliveries": None if row_deliv_unk else row_dups,
            "duplicate_deliveries_min": row_dups,
            "sources": sorted(row["sources"]),
        })

    for rb in by_role.values():
        rb["unique_sessions"] = len(rb["unique_sessions"])
        rb.pop("_acc_unknown", None)

    verified_reqs = (reception_verified_reqs | not_applicable_reqs) - unverified_requests
    acc_known_min = sum(1 for r in items if r["accepted_final"] is True)
    has_gaps = bool(problems or unverified_requests or any_deliv_unknown or any_acc_unknown)
    return {
        "status": "partial" if has_gaps else "known",
        "dispatched": len(items),
        "started": sum(1 for r in items if r["started"]),
        "final_replies": sum(1 for r in items if r["final_reply"]),
        "accepted_final": None if any_acc_unknown else acc_known_min,
        "accepted_final_min": acc_known_min,
        "unique_sessions": len(all_sessions),
        "duplicate_deliveries": None if any_deliv_unknown else total_dup_min,
        "duplicate_deliveries_min": total_dup_min,
        "not_applicable_requests": len(not_applicable_reqs),
        "verified_requests": sorted(verified_reqs),
        "unverified_requests": sorted(unverified_requests),
        "by_role": by_role,
        "problems": problems,
        "items": items,
    }


def native_delegations(sessions: dict, children: dict[Path, dict] | None = None, *,
                       review_lifecycle: dict | None = None, run_dir: Path | None = None,
                       events: list[dict] | None = None) -> dict:
    """原生会话里的委派与派审：仅真正发出任务才计派发（进度询问不建任务、不占用收尾）；
    区分预期报告路径与可绑定实际报告原件；收尾通知关联不唯一时留 unknown。没有保全原件或无可读取父会话时计未知、不伪造 0。"""
    children = children or {}
    native_inv = _collect_native_request_invocations(run_dir, events)
    if not sessions["present"]:
        if native_inv is None:
            return {"delegations": None}
        return {"delegations": {
            "delegation_counts_known": False,
            "unknown_reason": "legacy_sessions_absent_native_only",
            "native_invocations": native_inv,
            "observed_intervals": [],
            "by_role": None,
            "questioning_dispatches": None,
            "questioning_settled": None,
            "questioning_unknown_settled": None,
            "questioning_valid_receipts": None,
            "questioning_product_received": None,
            "story_review_tasks": None,
            "story_review_dispatches": None,
            "story_review_settled": None,
            "story_review_unknown_settled": None,
            "story_review_replies": None,
            "story_review_valid_receipts": None,
            "story_review_full_replies": None,
            "story_review_reports_unknown": None,
            "story_review_objects": None,
            "story_review_expected_reports": None,
            "story_review_actual_reports": None,
            "story_review_unique_reports": None,
            "story_review_by_object": {},
            "story_review_conclusions": {},
            "story_review_modes": {},
            "stage_verifier_dispatches": None,
            "stage_verifier_settled": None,
            "unresolved_dispatches": None,
            "unresolved_settled": None,
            "product_receive_calls": None,
            "admit_calls": None,
            "admitted": "unknown",
            "non_dispatch_messages": [],
            "items": [],
            "problems": list(native_inv.get("problems") or []),
        }}
    rows, problems = [], list(sessions.get("problems") or [])
    if sessions.get("manifest_error"):
        problems.append(str(sessions["manifest_error"]))
    if not sessions["read"]:
        unknown_reason = "parent_sessions_unreadable" if problems else "manifest_only_no_parent_sessions"
        return {"delegations": {
            "delegation_counts_known": False,
            "unknown_reason": unknown_reason,
            **({"native_invocations": native_inv} if native_inv is not None else {}),
            "observed_intervals": [],
            "by_role": None,
            "questioning_dispatches": None,
            "questioning_settled": None,
            "questioning_unknown_settled": None,
            "questioning_valid_receipts": None,
            "questioning_product_received": None,
            "story_review_tasks": None,
            "story_review_dispatches": None,
            "story_review_settled": None,
            "story_review_unknown_settled": None,
            "story_review_replies": None,
            "story_review_valid_receipts": None,
            "story_review_full_replies": None,
            "story_review_reports_unknown": None,
            "story_review_objects": None,
            "story_review_expected_reports": None,
            "story_review_actual_reports": None,
            "story_review_unique_reports": None,
            "story_review_by_object": {},
            "story_review_conclusions": {},
            "story_review_modes": {},
            "stage_verifier_dispatches": None,
            "stage_verifier_settled": None,
            "unresolved_dispatches": None,
            "unresolved_settled": None,
            "product_receive_calls": review_lifecycle["receive_calls"] if review_lifecycle else None,
            "admit_calls": review_lifecycle["admit_calls"] if review_lifecycle else None,
            "admitted": "unknown",
            "non_dispatch_messages": [],
            "items": [],
            "problems": problems,
        }}
    non_dispatch_messages: list[dict] = []
    observed: list[list] = []  # 可核子任务区间（原生登记/派发到收尾的 ms 时刻），跨父会话汇总
    for parent, info in sessions["read"]:
        catalog = {c["childId"]: c for c in info.get("children") or []}
        settled_all = list(info.get("settled") or [])
        settled_by_uuid: dict[str, list[dict]] = defaultdict(list)
        for s in settled_all:
            if s.get("childId"):
                settled_by_uuid[str(s["childId"])].append(s)
        for cid in settled_by_uuid:
            settled_by_uuid[cid].sort(key=lambda x: (x.get("time") is None, x.get("time") or 0))
        # 收集整份会话的真实派发调用（初始 subagent/task/verifier + 真正发任务的 send_message，按 callId 去重）
        agent_to_uuid: dict[str, str] = {}
        uuid_role: dict[str, tuple[str, str | None, str]] = {}  # uuid -> (role, basis, label)
        used_uuids: set[str] = set()
        seen_call_ids: set[str] = set()
        dispatches: list[dict] = []
        for call in info.get("calls") or []:
            call_id = str(call.get("callId") or "").strip()
            if call_id:
                if call_id in seen_call_ids:
                    continue
                seen_call_ids.add(call_id)
            name = call.get("name")
            if name in DELEGATING_TOOLS or name == "verifier":
                args = _args(call)
                started = next((m.group(1) for r in call.get("results") or []
                                for m in [STARTED_RE.search(r.get("text") or "")] if m), None)
                agent_name = str(args.get("name") or started or "") or None
                desc = str(args.get("description") or "")
                prompt = str(args.get("prompt") or "")
                raw_args = str(call.get("args") or "")
                cid = _resolve_agent_uuid(agent_name, desc, catalog, settled_all, used_uuids)
                if cid:
                    used_uuids.add(cid)
                    if agent_name:
                        agent_to_uuid[agent_name] = cid
                role = next((r for pattern, r in CARRIER_ROLES if pattern.search(prompt)), None)
                basis = "派出去的是产品生成的载体" if role else None
                if role is None and STAGE_REQUEST_RE.search(raw_args):
                    role, basis = "stage_verifier", "派出去的是原生阶段审查请求"
                if role is None and (FIGURE_REVIEW_TASK_RE.search(prompt) or FIGURE_REVIEW_TASK_RE.search(raw_args)):
                    role, basis = "figure_review", "派发参数或载体指向单图复核原件"
                expected_disp = DISPATCH_REPORT_RE.findall(prompt) if prompt else []
                disp_is_story = any(not QUESTIONING_PATH_RE.search(p) for p in expected_disp)
                if role is None and (
                    CARRIER_KEY_RE.search(prompt)
                    or STORY_REVIEW_PATH_RE.search(raw_args)
                    or STORY_REVIEW_TASK_RE.search(prompt)
                    or STORY_REVIEW_TASK_RE.search(raw_args)
                    or disp_is_story
                ):
                    role, basis = "story_review", "派发参数或载体指向 Story 独立审查原件"
                if role is None and (QUESTIONING_PATH_RE.search(prompt) or QUESTIONING_PATH_RE.search(raw_args)):
                    role, basis = "questioning", "派发参数或载体指向蓝图独立质询原件"
                child = _resolve_child_session(children, parent, cid)
                if role is None:
                    c_role, c_basis = _child_calls_role(child)
                    if c_role:
                        role, basis = c_role, c_basis
                entry = catalog.get(cid or "") or {}
                label = entry.get("label") or desc
                if cid:
                    uuid_role[cid] = (role or "unresolved", basis, label)
                dispatches.append({
                    "tool": name, "cid": cid, "agent": agent_name or cid, "prompt": prompt,
                    "role": role or "unresolved", "basis": basis, "label": label,
                    "child": child, "start_time": call.get("time") or entry.get("createdAt"),
                    "start_call": call,
                })
            elif name == "send_message":
                args = _args(call)
                agent_name = str(args.get("agent") or "") or None
                prompt = str(args.get("message") or "")
                cid = agent_to_uuid.get(agent_name or "") or _resolve_agent_uuid(agent_name, "", catalog, settled_all, used_uuids)
                if cid and agent_name:
                    agent_to_uuid[agent_name] = cid
                prev_role, prev_basis, prev_label = uuid_role.get(cid or "", ("unresolved", None, agent_name or ""))
                child = _resolve_child_session(children, parent, cid)
                if prev_role == "unresolved":
                    c_role, c_basis = _child_calls_role(child)
                    if c_role:
                        prev_role, prev_basis = c_role, c_basis
                        if cid:
                            uuid_role[cid] = (prev_role, prev_basis, prev_label)
                role, basis = _classify_send_message_dispatch(prompt, prev_role, prev_basis)
                has_q_directive = bool(QUESTIONING_FOLLOWUP_DIRECTIVE_RE.search(prompt) or re.search(r"(?:^#.*蓝图|-\s*`?report_path`?:|-\s*任务[：:])", prompt, re.MULTILINE))
                is_explicit_story = bool(
                    STORY_REVIEW_TASK_RE.search(prompt) or FIGURE_REVIEW_TASK_RE.search(prompt)
                    or STORY_REVIEW_PATH_RE.search(prompt) or CARRIER_KEY_RE.search(prompt)
                )
                if role is None and not is_explicit_story and not _CONTROL_MESSAGE_RE.match(prompt.strip()) and QUESTIONING_PATH_RE.search(prompt) and (
                    has_q_directive and (not PROGRESS_QUERY_RE.search(prompt) or QUESTIONING_FOLLOWUP_DIRECTIVE_RE.search(prompt))
                ):
                    role, basis = "questioning", "经 send_message 续派蓝图独立质询原件"
                if role is None:
                    non_dispatch_messages.append({
                        "agent": agent_name or cid, "child_id": cid, "time": call.get("time"),
                        "prev_role": prev_role, "text_preview": prompt[:80],
                    })
                    continue
                dispatches.append({
                    "tool": name, "cid": cid, "agent": agent_name or cid, "prompt": prompt,
                    "role": role, "basis": basis, "label": prev_label or agent_name or "",
                    "child": child, "start_time": call.get("time"),
                    "start_call": call,
                })

        # 按同一 cid 的派发窗口 [t_start, t_next) 逐轮配对 settled 通知；窗口内多条无法唯一绑定时留未知
        by_cid: dict[str, list[dict]] = defaultdict(list)
        for d in dispatches:
            by_cid[str(d["cid"] or f"__anon_{id(d)}")].append(d)
        for cid, group in by_cid.items():
            s_queue = list(settled_by_uuid.get(cid, []))
            consumed_indices: set[int] = set()
            all_group_keys = {k for item in group for k in CARRIER_KEY_RE.findall(item["prompt"])}
            for idx_in_group, d in enumerate(group):
                t_start = d["start_time"]
                t_next = group[idx_in_group + 1]["start_time"] if idx_in_group + 1 < len(group) else None
                d["win_start"] = t_start
                d["next_time"] = t_next
                cands: list[tuple[int, dict]] = []
                for si, cand in enumerate(s_queue):
                    if si in consumed_indices:
                        continue
                    ct = cand.get("time")
                    if t_start is not None and ct is not None and ct < t_start:
                        continue
                    if t_next is not None and ct is not None and ct >= t_next:
                        continue
                    cands.append((si, cand))
                done = None
                settled_note = None
                d_keys = CARRIER_KEY_RE.findall(d["prompt"]) if d["prompt"] else []
                if len(cands) == 1:
                    si, cand = cands[0]
                    reply_keys = REPLY_KEY_RE.findall(_closing_reply(cand).get("reply") or "")[:1]
                    if d["role"] == "story_review" and len(d_keys) == 1 and reply_keys and reply_keys != d_keys and reply_keys[0] in all_group_keys:
                        settled_note = "窗口内收尾回复的材料键属于另一派发对象，不误绑"
                    else:
                        done = cand
                        consumed_indices.add(si)
                elif len(cands) > 1:
                    if d["role"] == "story_review" and len(d_keys) == 1:
                        matched = [(si, c) for si, c in cands
                                   if REPLY_KEY_RE.findall(_closing_reply(c).get("reply") or "")[:1] == d_keys]
                        if len(matched) == 1:
                            done = matched[0][1]
                            consumed_indices.add(matched[0][0])
                        else:
                            settled_note = f"派发窗口内存在 {len(cands)} 条收尾通知且无法唯一绑定到本轮材料键，留未知"
                    else:
                        # 过滤明显属于进度回复的短消息后若恰好唯一才绑定，否则留未知
                        non_progress = [(si, c) for si, c in cands
                                        if not PROGRESS_QUERY_RE.search(_closing_reply(c).get("reply") or "")]
                        if len(non_progress) == 1:
                            done = non_progress[0][1]
                            consumed_indices.add(non_progress[0][0])
                        else:
                            settled_note = f"派发窗口内存在 {len(cands)} 条收尾通知且关联不唯一，留未知"
                d["done"] = done
                d["settled_note"] = settled_note
                if t_start is not None and done and done.get("time") is not None and done["time"] >= t_start:
                    observed.append([t_start, done["time"]])
            # 兜底：若该 cid 没有任何 call 时间戳但 catalog 有 createdAt 与 settled，仍保留首末跨度
            if not any(d.get("done") for d in group) and cid in catalog and cid in settled_by_uuid:
                cat_t = catalog[cid].get("createdAt")
                last_t = settled_by_uuid[cid][-1].get("time")
                if cat_t and last_t:
                    observed.append([cat_t, last_t])

        for d in dispatches:
            done = d.get("done")
            t_start = d["start_time"]
            t_next = d.get("next_time")
            span_sec = ((done["time"] - t_start) / 1000
                        if done and done.get("time") is not None and t_start is not None and done["time"] >= t_start
                        else None)
            span = round(span_sec / 60, 1) if span_sec is not None else None
            summary = str((done or {}).get("summary") or "")
            reply = _closing_reply(done)
            prompt = d["prompt"]
            objects = sorted({key for key in CARRIER_KEY_RE.findall(prompt)}) if prompt else []
            expected_reports = DISPATCH_REPORT_RE.findall(prompt) if prompt else []
            expected_report_file = expected_reports[0] if len(expected_reports) == 1 else None
            sc = d.get("start_call") or {}
            sc_results = list(sc.get("results") or [])
            sc_trunc = bool(sc.get("truncated") or any(r.get("truncated") for r in sc_results if isinstance(r, dict)))
            if sc_trunc or not sc_results:
                started_flag: Any = "unknown"
            elif any(r.get("isError") for r in sc_results if isinstance(r, dict)):
                started_flag = False
            elif d["tool"] in DELEGATING_TOOLS or d["tool"] == "verifier":
                joined_res = "\n".join(str(r.get("text") or "") for r in sc_results if isinstance(r, dict))
                started_flag = True if (STARTED_RE.search(joined_res) or "started" in joined_res.lower() or d["cid"]) else "unknown"
            else:
                started_flag = True
            done_trunc = bool((done or {}).get("source_truncated")) or bool(reply.get("source_truncated"))
            settled_val = (
                "unknown" if (done_trunc or not done) else
                "failed" if "failed" in summary else
                "finished" if "finished" in summary else
                "unknown"
            )
            row = {"role": d["role"], "basis": d["basis"], "label": d["label"],
                   "agent": d["agent"], "dispatch_tool": d["tool"],
                   "child_id": d["cid"], "task_id": d["cid"], "observed_span_min": span,
                   "observed_span_sec": round(span_sec, 1) if span_sec is not None else None,
                   "started": started_flag,
                   "reply_received": reply["reply_received"], "objects": objects if objects else None,
                   "expected_report_file": expected_report_file,
                   "expected_report": {"file": expected_report_file, "declared": bool(expected_report_file)},
                   "report_file": None,
                   "settled": settled_val}
            if row["role"] == "unresolved":
                row["prompt_preview"] = (prompt or "")[:120] or None
            if d.get("settled_note"):
                row["settled_note"] = d["settled_note"]
            if row["role"] == "story_review":
                w_start = d.get("win_start")
                t_settled = done.get("time") if done else None
                hist_ok = _is_historical_recorded_report_run(run_dir, events, prompt)
                row["review_mode"] = _review_mode(prompt)
                row["review_conclusion"] = _reply_conclusion(prompt, reply, done)
                row["report_completeness"] = _report_completeness(
                    prompt, reply, row["review_conclusion"], d["child"], w_start, t_next, t_settled,
                    historical_recorded_ok=hist_ok,
                )
                actual = _actual_report_evidence(
                    prompt, d["child"], row["report_completeness"], w_start, t_next, t_settled,
                    historical_recorded_ok=hist_ok,
                )
                row["actual_report"] = actual
                row["report_file"] = actual["report_file"] if actual["verified"] else None
            row["dispatched"] = "unknown" if sc_trunc else True
            if row["role"] != "questioning":
                row["valid_receipt"] = _closing_valid_receipt(prompt, reply, row["settled"], row, run_dir=run_dir)
                row["product_received"] = None
                row["admitted"] = None
            elif review_lifecycle is None:
                row["valid_receipt"] = _closing_valid_receipt(prompt, reply, row["settled"], row, run_dir=run_dir)
                row["product_received"] = "unknown"
                row["admitted"] = "unknown"
            else:
                rec_tasks = review_lifecycle.get("received_tasks") or set()
                reviews_by_task = review_lifecycle.get("reviews_by_task") or {}
                prompt_hits: list[str] = []
                for p in QUESTIONING_PATH_RE.findall(prompt or ""):
                    norm_p = _writer_path(p)
                    if norm_p.endswith("/reply.md") or norm_p.endswith("/candidate.yaml"):
                        prompt_hits.append(_writer_path(Path(norm_p).parent / "task.md"))
                    elif norm_p.endswith("/task.md"):
                        prompt_hits.append(norm_p)
                if expected_report_file and QUESTIONING_PATH_RE.search(expected_report_file):
                    prompt_hits.append(_writer_path(Path(expected_report_file).parent / "task.md"))
                task_hits = list(prompt_hits)
                if not task_hits and isinstance(d.get("child"), dict):
                    child_group_len = len(by_cid.get(str(d["cid"] or ""), []))
                    child_hits: list[str] = []
                    for c_call in d["child"].get("calls") or []:
                        ct = c_call.get("time")
                        if child_group_len > 1 and (
                            ct is None
                            or (t_start is not None and ct < t_start)
                            or (t_next is not None and ct >= t_next)
                        ):
                            continue
                        c_raw = json.dumps(c_call.get("args") or {}, ensure_ascii=False)
                        for p in QUESTIONING_PATH_RE.findall(c_raw):
                            norm_p = _writer_path(p)
                            if norm_p.endswith(("/reply.md", "/candidate.yaml", "/task.md")):
                                child_hits.append(_writer_path(Path(norm_p).parent / "task.md"))
                    child_hits = list(dict.fromkeys(child_hits))
                    if len(child_hits) == 1:
                        task_hits.extend(child_hits)
                task_hits = list(dict.fromkeys(t for t in task_hits if t))
                matched_rev_tasks = [t for t in task_hits if t in reviews_by_task]
                matched_rec_tasks = [t for t in task_hits if t in rec_tasks]
                matched_task = matched_rev_tasks[0] if len(matched_rev_tasks) == 1 else (matched_rec_tasks[0] if len(matched_rec_tasks) == 1 else (task_hits[0] if len(task_hits) == 1 else None))
                rev_info = reviews_by_task.get(matched_task) if matched_task else None
                if matched_task:
                    row["task_path"] = matched_task
                    row["_prompt_task_match"] = matched_task in prompt_hits
                if rev_info and rev_info.get("round_id") is not None:
                    row["round_id"] = rev_info["round_id"]
                row["valid_receipt"] = _closing_valid_receipt(prompt, reply, row["settled"], row, run_dir=run_dir, rev_info=rev_info)

                # product_received：只按本轮绑定判断；缺乏可唯一关联到本轮的 task 时，只要跑里有收件就不盲猜 False
                if rev_info is not None:
                    row["product_received"] = bool(rev_info.get("received") or matched_task in rec_tasks)
                elif matched_rec_tasks:
                    row["product_received"] = True
                elif review_lifecycle.get("receive_calls", 0) == 0 and not review_lifecycle.get("any_state_received"):
                    row["product_received"] = False
                elif task_hits and review_lifecycle.get("all_receives_bound"):
                    row["product_received"] = False
                else:
                    row["product_received"] = "unknown"

                # admitted：严格逐轮核对 blueprint.admitted_round_id / admitted_task_sha256 / task，严禁把单次准入广播到全部轮次
                adm_round = review_lifecycle.get("admitted_round_id")
                adm_task_sha = review_lifecycle.get("admitted_task_sha256")
                adm_task_path = review_lifecycle.get("admitted_task_path")
                bp_admitted = review_lifecycle.get("blueprint_admitted")
                adm_calls = review_lifecycle.get("admit_calls", 0)
                if rev_info is not None:
                    if (
                        rev_info.get("superseded")
                        or rev_info.get("disposition") == "withdrawn"
                        or row["product_received"] is not True
                        or (isinstance(rev_info.get("blocker_count"), int) and rev_info["blocker_count"] > 0)
                    ):
                        row["admitted"] = False
                    elif adm_round is not None and rev_info.get("round_id") is not None:
                        same_round = int(rev_info["round_id"]) == int(adm_round)
                        same_sha = (not adm_task_sha) or (not rev_info.get("task_sha256")) or (rev_info.get("task_sha256") == adm_task_sha)
                        row["admitted"] = bool(same_round and same_sha)
                    elif adm_task_path and matched_task:
                        row["admitted"] = (matched_task == adm_task_path)
                    elif adm_calls == 0 and bp_admitted is not True:
                        row["admitted"] = False
                    else:
                        row["admitted"] = "unknown"
                elif adm_calls == 0 and bp_admitted is not True:
                    row["admitted"] = False
                elif adm_task_path and matched_task and bp_admitted is True:
                    row["admitted"] = (matched_task == adm_task_path)
                else:
                    row["admitted"] = "unknown"
            rows.append(row)

    # 同一轮蓝图质询任务在 state.json 中只有一次签收，严禁多条派发记录重复认领为 product_received=True
    q_claims: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["role"] == "questioning" and r["product_received"] is True and r.get("task_path"):
            q_claims[r["task_path"]].append(r)
    for _tp, contenders in q_claims.items():
        if len(contenders) > 1:
            strong = [
                r for r in contenders
                if r.get("_prompt_task_match") and r.get("settled") == "finished" and r.get("valid_receipt") is True
            ]
            if len(strong) == 1:
                winner = strong[0]
                for r in contenders:
                    if r is not winner:
                        r["product_received"] = "unknown"
                        r["admitted"] = "unknown"
            else:
                for r in contenders:
                    r["product_received"] = "unknown"
                    r["admitted"] = "unknown"
    for r in rows:
        r.pop("_prompt_task_match", None)

    conclusions = Counter(r["review_conclusion"]["value"] for r in rows if "review_conclusion" in r)
    modes = Counter(r["review_mode"] for r in rows if "review_mode" in r)
    reviews = [r for r in rows if r["role"] == "story_review"]
    questionings = [r for r in rows if r["role"] == "questioning"]
    stage_verifiers = [r for r in rows if r["role"] == "stage_verifier"]
    unresolved = [r for r in rows if r["role"] == "unresolved"]
    review_objects = {key for r in reviews for key in (r["objects"] or [])}
    expected_report_pairs = {(key, r["expected_report_file"]) for r in reviews
                             for key in (r["objects"] or []) if r.get("expected_report_file")}
    actual_report_pairs = {(key, r["actual_report"].get("report_file") or f"recorded:{idx}")
                           for idx, r in enumerate(reviews)
                           if (r.get("actual_report") or {}).get("verified")
                           for key in (r["objects"] or ["unknown"])}
    by_object: dict[str, dict] = {}
    for r in reviews:
        obj_key = (r["objects"] or ["unknown"])[0]
        bucket = by_object.setdefault(obj_key, {
            "dispatches": 0, "expected_reports": [], "actual_reports": [],
            "settled": 0, "complete": 0, "conclusions": [],
        })
        bucket["dispatches"] += 1
        if r.get("expected_report_file") and r["expected_report_file"] not in bucket["expected_reports"]:
            bucket["expected_reports"].append(r["expected_report_file"])
        act = r.get("actual_report") or {}
        if act.get("verified") and act.get("report_file") and act["report_file"] not in bucket["actual_reports"]:
            bucket["actual_reports"].append(act["report_file"])
        if r["settled"] != "unknown":
            bucket["settled"] += 1
        if r["report_completeness"]["value"] == "complete":
            bucket["complete"] += 1
        bucket["conclusions"].append(r["review_conclusion"]["value"])

    overall_admitted: Any = "unknown"
    if review_lifecycle is not None:
        if review_lifecycle.get("admit_calls", 0) > 0 or review_lifecycle.get("blueprint_admitted") is True:
            overall_admitted = True
        elif review_lifecycle.get("calls_known") and review_lifecycle.get("admit_calls", 0) == 0:
            overall_admitted = False
        elif review_lifecycle.get("blueprint_admitted") is False:
            overall_admitted = False

    q_rec_true = sum(1 for r in questionings if r["product_received"] is True)
    q_rec_unk = sum(1 for r in questionings if r["product_received"] == "unknown")
    if review_lifecycle is None or not (review_lifecycle.get("calls_known") or review_lifecycle.get("state_present")):
        q_prod_received: Any = None
    elif q_rec_unk > 0 and q_rec_true == 0 and (review_lifecycle.get("receive_calls", 0) > 0 or review_lifecycle.get("any_state_received")):
        q_prod_received = "unknown"
    else:
        q_prod_received = q_rec_true

    return {"delegations": {
        "delegation_counts_known": not problems,
        **({"native_invocations": native_inv} if native_inv is not None else {}),
        "observed_intervals": observed,
        "by_role": dict(Counter(r["role"] for r in rows)),
        "questioning_dispatches": len(questionings),
        "questioning_settled": sum(1 for r in questionings if r["settled"] != "unknown"),
        "questioning_unknown_settled": sum(1 for r in questionings if r["settled"] == "unknown"),
        "questioning_valid_receipts": sum(1 for r in questionings if r["valid_receipt"] is True),
        "questioning_product_received": q_prod_received,
        "questioning_product_received_unknown": q_rec_unk,
        "questioning_admitted_rows": sum(1 for r in questionings if r["admitted"] is True),
        "admitted_round_id": review_lifecycle.get("admitted_round_id") if review_lifecycle else None,
        "story_review_tasks": len(reviews),
        "story_review_dispatches": len(reviews),
        "story_review_settled": sum(1 for r in reviews if r["settled"] != "unknown"),
        "story_review_unknown_settled": sum(1 for r in reviews if r["settled"] == "unknown"),
        "story_review_replies": sum(1 for r in reviews if r["reply_received"]),
        "story_review_valid_receipts": sum(1 for r in reviews if r["valid_receipt"] is True),
        "story_review_full_replies": sum(1 for r in reviews if r["report_completeness"]["value"] == "complete"),
        "story_review_reports_unknown": sum(1 for r in reviews if r["report_completeness"]["value"] == "unknown"),
        "story_review_objects": len(review_objects),
        "story_review_expected_reports": len(expected_report_pairs),
        "story_review_actual_reports": len(actual_report_pairs),
        "story_review_unique_reports": len(actual_report_pairs),
        "story_review_by_object": by_object,
        "story_review_conclusions": dict(conclusions),
        "story_review_modes": dict(modes),
        "stage_verifier_dispatches": len(stage_verifiers),
        "stage_verifier_settled": sum(1 for r in stage_verifiers if r["settled"] != "unknown"),
        "unresolved_dispatches": len(unresolved),
        "unresolved_settled": sum(1 for r in unresolved if r["settled"] != "unknown"),
        "product_receive_calls": review_lifecycle["receive_calls"] if review_lifecycle else None,
        "admit_calls": review_lifecycle["admit_calls"] if review_lifecycle else None,
        "admitted": overall_admitted,
        "non_dispatch_messages": non_dispatch_messages,
        "items": rows, "problems": problems}}


#: 宿主收尾通知里，子会话最后那条回复从这一行之后开始
CLOSING_MESSAGE = "Its closing message:\n"
#: 产品派审载体给审查者的材料键（independent-review.mjs）
CARRIER_KEY_RE = re.compile(r"^(?:- 材料键：|- `(?:text_key|content_key)`: )`([0-9a-f]{64})`", re.MULTILINE)
REPLY_KEY_RE = re.compile(r"^(?:material_key|content_key): *([0-9a-f]{64}) *$", re.MULTILINE)
#: 产品回复合同的开头第二行（review-report-contract.mjs 的 CONCLUSIONS）
CONCLUSION_LINE_RE = re.compile(r"^conclusion: *(pass|warn|fail) *$")
#: 已保全的 2.0.2 及以前运行记录里的报告标题：只读识别历史记录，产品不再接收这种形态
RECORDED_REPORT_HEADINGS = ("判据核对", "发现", "总体结论")
STATED_RE = re.compile(r"^(pass|warn|fail)(?![A-Za-z])")
#: 派审载体分配给读者的本次报告文件（这一次唯一可写的位置）
DISPATCH_REPORT_RE = re.compile(r"^(?:- 本次报告文件：|- `report_path`: )`([^`\s|]+)`", re.MULTILINE)
#: 读者报告原件的文件名形态（目录可由 `--report-dir` 指定，不写死默认位置）
REPORT_ORIGINAL_RE = re.compile(r"review-original\.\d+\.md$")


def _closing_reply(done: dict | None) -> dict:
    """收尾通知里「取得回复文本」这一件事实：{reply_received, reply, why}。

    任务收尾与否由 `settled` 记；这里只看通知里有没有子会话的回复正文。收尾标志之后是空的
    （或整条通知没有收尾回复）都算没取得回复文本，不拿收尾状态冒充。
    """
    if not done:
        return {"reply_received": False, "reply": None, "why": "没有收尾通知"}
    text = str(done.get("text") or "")
    if CLOSING_MESSAGE not in text:
        return {"reply_received": False, "reply": None, "why": "收尾通知里没有收尾回复"}
    reply = text.split(CLOSING_MESSAGE, 1)[1]
    if not reply.strip():
        return {"reply_received": False, "reply": None, "why": "收尾回复是空的"}
    return {"reply_received": True, "reply": reply, "why": None}


def _reply_conclusion(prompt: str, reply: dict, done: dict | None) -> dict:
    """Story 独审收尾回复写明的结论：{value: pass/warn/fail/unknown, why, at}。

    只做结构提取：取得的那一份回复开头是材料键、恰好一行且是派出去的那一份；现行回复第二行是
    `conclusion: pass|warn|fail`，已保全的历史记录按当时的三个二级标题、「总体结论」第一行读。
    任何一条不成立都是 unknown 并写明原因——不从正文里的 fail 字样推断，也不把收尾 finished 当通过；
    审查是否充分归独立评审。没取得回复文本时用 `_closing_reply` 给的原因，不另造结论。
    """
    def unknown(why: str) -> dict:
        return {"value": "unknown", "why": why, "at": None}
    if not reply["reply_received"]:
        return unknown(reply["why"])
    text = reply["reply"]
    carrier = CARRIER_KEY_RE.findall(prompt)
    keys = REPLY_KEY_RE.findall(text)
    if len(carrier) != 1 or keys != carrier:
        return unknown("回复的材料键对不上派出去的审查对象")
    lines = text.splitlines()
    at = lambda i: {"child_id": (done or {}).get("childId"), "settled_time": (done or {}).get("time"),  # noqa: E731
                    "reply_line": i + 1}
    current = CONCLUSION_LINE_RE.match(lines[1].strip()) if len(lines) > 1 and REPLY_KEY_RE.match(lines[0]) else None
    if current:
        return {"value": current.group(1), "why": None, "at": at(1)}
    if not _recorded_report(lines):
        return unknown("回复开头两行不是材料键与结论，也不是历史记录的报告形态")
    heads = [(i, line[3:].strip()) for i, line in enumerate(lines) if line.startswith("## ")]
    start = next(i for i, h in heads if h == "总体结论")
    end = next((i for i, _ in heads if i > start), len(lines))
    first = next(((i, line.strip()) for i, line in enumerate(lines[start + 1:end], start + 1) if line.strip()), None)
    stated = STATED_RE.match(first[1]) if first else None
    if not stated:
        return unknown("「总体结论」第一行不是 pass / warn / fail")
    return {"value": stated.group(1), "why": None, "at": at(first[0])}


def _recorded_report(lines: list[str]) -> bool:
    """已保全的历史记录（2.0.2 及以前）的报告形态：那三个二级标题齐全。"""
    heads = {line[3:].strip() for line in lines if line.startswith("## ")}
    return all(heading in heads for heading in RECORDED_REPORT_HEADINGS)


def _writer_path(path: object) -> str:
    """工具入参里的文件路径归一成工程相对形态：统一斜杠、去掉开头的 `./`。"""
    text = str(path or "").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def _is_absolute_path(text: str) -> bool:
    """归一后的路径是不是绝对路径（Windows 盘符或 POSIX 根）。"""
    return text.startswith("/") or bool(re.match(r"^[A-Za-z]:/", text))


def _same_path(left: str, right: str) -> bool:
    """两个归一后的路径是不是同一个位置；Windows 上盘符与大小写不区分。"""
    return left.casefold() == right.casefold() if sys.platform.startswith("win") else left == right


def _is_report_path(path: object, want: str, cwd: object = None) -> bool:
    """是不是派审载体分配给这一次的报告文件：工程相对路径逐字相等；绝对路径必须是同一子会话工作区里的
    同一个相对位置。写进别的相对目录或别的工作区，即使同名后缀也不算这一次的原件。"""
    got = _writer_path(path)
    if not want:
        return False
    if _same_path(got, want):
        return True
    root = _writer_path(cwd).rstrip("/")
    return _is_absolute_path(got) and bool(root) and _same_path(got, f"{root}/{want}")


def _write_outcome_detail(call: dict) -> tuple[str, int | None]:
    """一次写类调用的结果事实及结果时刻：(`success` / `error` / `no_result`, result_time)。"""
    results = [r for r in call.get("results") or [] if isinstance(r, dict)]
    if not results:
        return "no_result", None
    last = results[-1]
    return ("error" if last.get("isError") else "success"), last.get("time")


def _write_outcome(call: dict) -> str:
    """一次写类调用的结果事实：`success` / `error` / `no_result`（只有调用、没有结果不算写出）。"""
    return _write_outcome_detail(call)[0]


def _reader_original(prompt: str, child: dict | None,
                     t_start: int | None = None, t_next: int | None = None,
                     t_settled: int | None = None) -> dict:
    """读者原件：派审载体分配的报告文件，在同一个读者子会话的本轮窗口内由读者自己成功写出的正文。

    `{report_file, text, why}`。与 `_actual_report_evidence` 共用 `_window_report_evidence`，
    保证实际报告存在性与逐字节完整性核验遵守同一窗口边界与覆写规则。
    """
    ev = _window_report_evidence(prompt, child, t_start, t_next, t_settled)
    return {"report_file": ev["report_file"], "text": ev["text"], "why": ev["why"]}


def _whole_text(text: str) -> str:
    """正文对照用的归一：换行统一成 LF、去掉首尾空白；行内不改，合同要求与报告文件同一份正文。"""
    return str(text).replace("\r\n", "\n").replace("\r", "\n").strip()


def _original_completeness(original: str, final: str) -> str | None:
    """读者原件与整份 final 对照：是同一份且有正文返回 None，否则返回为什么算不上可核完整。"""
    want, got = _whole_text(original), _whole_text(final)
    body = [line for line in want.splitlines()[2:] if line.strip()]
    if not want or not got:
        return "读者原件或最终回复是空的"
    if want == got:
        return None if body else "读者原件只有报告开头、没有正文"
    if want.startswith(got):
        return "最终回复只有报告开头" if len(got.splitlines()) <= 2 else "最终回复只是读者原件的一部分，缺正文"
    return "最终回复与读者原件不是同一份（报告文件是原件，最终回复要给同一份正文）"


def _report_completeness(prompt: str, reply: dict, conclusion: dict, child: dict | None,
                         t_start: int | None = None, t_next: int | None = None,
                         t_settled: int | None = None, *,
                         historical_recorded_ok: bool = False) -> dict:
    """报告完整性的可核结论：{value: complete/unknown, why, basis, report_file}。

    **任务收尾、取得回复文本、声明结论、报告可核完整是四件事。** 有现行报告合同的派审（载体写明了
    `本次报告文件`），先核同一次派审窗口内、同一对象、所配位置上有成功结果的那次完整写入（读者原件），
    再与整份 final 对同一份正文：一致且原件有正文才算 complete。只有失败或没有结果的调用、写进别的
    相对目录或别的同名后缀，都不足以证明文件存在。历史 2.0.2 及以前运行按当时的完整报告形态（三个二级标题）
    只读识别；现行运行缺少本次报告文件合同时一律 unknown，绝不按历史形态倒签。
    其余一律 unknown，并保留已收尾、已取得回复文本、已声明结论这些事实——不据回复长短、正文里的字样
    或收尾状态推断完整。`basis` 写明凭什么判的，便于反查。
    """
    if not reply["reply_received"]:
        return {"value": "unknown", "why": reply["why"], "basis": None, "report_file": None}
    if reply.get("source_truncated"):
        return {"value": "unknown", "why": "收尾回复发生源截断，核不了完整", "basis": None, "report_file": None}
    if conclusion.get("why"):
        return {"value": "unknown", "why": conclusion["why"], "basis": None, "report_file": None}
    files = DISPATCH_REPORT_RE.findall(prompt)
    if not files:
        if historical_recorded_ok and _recorded_report(str(reply["reply"]).splitlines()):
            return {"value": "complete", "why": None, "basis": "recorded_report", "report_file": None}
        return {"value": "unknown", "basis": None, "report_file": None,
                "why": "历史派审没有现行报告文件，回复也不是当时的完整报告形态（三个二级标题），核不了完整"
                if historical_recorded_ok
                else "派审载体没有现行本次报告文件合同，当前运行不按历史报告形态倒签"}
    if len(files) > 1:
        return {"value": "unknown", "basis": None, "report_file": None,
                "why": "派审载体写明了不止一个本次报告文件，无法确定哪一份是这一次的原件"}
    original = _reader_original(prompt, child, t_start, t_next, t_settled)
    if original["text"] is None:
        return {"value": "unknown", "why": original["why"], "basis": None, "report_file": original["report_file"]}
    why = _original_completeness(original["text"], reply["reply"])
    if why:
        return {"value": "unknown", "why": why, "basis": None, "report_file": original["report_file"]}
    return {"value": "complete", "why": None, "basis": "reader_original", "report_file": original["report_file"]}


def _diagrams(run_dir: Path) -> dict:
    """产物里画了几张图，流程章有没有图。

    图是形态里唯一「有没有」一眼可数的东西，而它恰恰是连续几跑都没自发出现的那一项。
    不数它的话，三轴评分里「产物结果」那一轴只能靠人翻产物才知道图画没画。
    按章分：流程章为 0 单独标出——那一章没有图，等于主路径只剩文字复述。
    """
    story = next(iter(sorted(run_dir.rglob("story.md"))), None)
    if story is None:
        return {"diagrams_total": None, "diagrams_in_flow_chapter": None}
    total = 0
    in_flow = 0
    chapter = ""
    for line in story.read_text(encoding="utf-8", errors="replace").split("\n"):
        head = line.strip()
        if head.startswith("## "):
            chapter = head[3:].strip()
        if DIAGRAM_FENCE_RE.match(line):
            total += 1
            if "流程" in chapter:
                in_flow += 1
    return {"diagrams_total": total, "diagrams_in_flow_chapter": in_flow}


def _parse_tz_offset(raw_tz: Any) -> timezone | None:
    text = str(raw_tz or "").strip().upper()
    if not text:
        return None
    if text in ("Z", "UTC", "GMT"):
        return timezone.utc
    m = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", text)
    if not m:
        return None
    from datetime import timedelta  # noqa: PLC0415
    sign = 1 if m.group(1) == "+" else -1
    hours, mins = int(m.group(2)), int(m.group(3))
    if hours > 14 or mins >= 60:
        return None
    return timezone(sign * timedelta(hours=hours, minutes=mins))


def _resolve_legacy_naive_started_at(run_dir: Path, state: dict, naive_started: datetime) -> tuple[datetime | None, str]:
    """历史无偏移 started_at：仅当同会话有可靠时区出处（显式偏移字段或同窗 aware run_start 事件）时补全时区；否则返回 unavailable。"""
    for key in ("started_at_tz", "started_at_offset", "timezone_offset", "utc_offset", "timezone"):
        tz = _parse_tz_offset(state.get(key))
        if tz is not None:
            return naive_started.replace(tzinfo=tz), "run_state_provenance_tz"

    from datetime import timedelta  # noqa: PLC0415
    for fname, type_keys, ts_keys in (
        ("live.jsonl", ("type", "event"), ("at", "timestamp", "ts")),
        ("events.jsonl", ("type", "event"), ("timestamp", "at")),
    ):
        fp = run_dir / fname
        if not fp.is_file():
            continue
        try:
            lines = fp.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for line in lines[:50]:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            ev_kind = next((str(ev.get(k) or "").strip() for k in type_keys if ev.get(k)), "")
            if ev_kind not in ("run_start", "cli_run_started"):
                continue
            ev_ts_raw = next((str(ev.get(k) or "").strip() for k in ts_keys if ev.get(k)), "")
            if not ev_ts_raw:
                continue
            ev_dt = _ts_utc(ev_ts_raw)
            if ev_dt is None:
                continue
            diff_sec = (ev_dt.replace(tzinfo=None) - naive_started).total_seconds()
            step = round(-diff_sec / 900.0) * 900
            if -12 * 3600 <= step <= 14 * 3600 and abs((-diff_sec) - step) <= 10.0:
                return naive_started.replace(tzinfo=timezone(timedelta(seconds=step))), "run_start_provenance_tz"
    return None, "unavailable"


def _startup_gap(run_dir: Path, first_model_ts) -> dict:
    """起跑到**模型动第一下**之间空了多久。

    按双方含时区绝对时刻相减；历史无偏移 `started_at` 仅在同会话存在可靠时区出处时计算，否则显式报 `unavailable`。
    """
    if first_model_ts is None:
        return {"startup_gap_sec": None, "startup_gap_source": "no_model_events"}
    if first_model_ts.tzinfo is None:
        return {"startup_gap_sec": None, "startup_gap_source": "unavailable"}
    try:
        state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
        raw_started = str(state["started_at"]).strip()
    except (OSError, json.JSONDecodeError, KeyError, ValueError):
        return {"startup_gap_sec": None, "startup_gap_source": "unavailable"}
    if not raw_started:
        return {"startup_gap_sec": None, "startup_gap_source": "unavailable"}

    norm = raw_started[:-1] + "+00:00" if raw_started.endswith("Z") else raw_started
    try:
        parsed = datetime.fromisoformat(norm)
    except ValueError:
        parsed = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                parsed = datetime.strptime(raw_started[:19], fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return {"startup_gap_sec": None, "startup_gap_source": "unavailable"}
    if parsed.tzinfo is not None:
        started_aware = parsed
        source = "run_state"
    else:
        started_aware, source = _resolve_legacy_naive_started_at(run_dir, state, parsed)
        if started_aware is None:
            return {"startup_gap_sec": None, "startup_gap_source": "unavailable"}
    gap_sec = round((first_model_ts.astimezone(timezone.utc) - started_aware.astimezone(timezone.utc)).total_seconds(), 1)
    if gap_sec < 0:
        return {"startup_gap_sec": None, "startup_gap_source": "inverted_clock"}
    return {
        "startup_gap_sec": gap_sec,
        "startup_gap_source": source,
    }


def _human_wait(run_dir: Path) -> dict:
    """人工等待由**驱动器**累计（它才知道什么时候开始等、什么时候等到）。

    读不到就报 ``None`` 而不是 0：「这轮没人等过」和「这份记录里没有这个字段」是两件事，
    压成同一个 0 之后，任何一次统计都无法分辨自己看的是事实还是缺省值。
    """
    try:
        state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"human_wait_sec": None, "human_wait_events": None, "human_wait_source": "unavailable"}
    raw = state.get("human_wait_sec")
    if raw is None:
        return {"human_wait_sec": None, "human_wait_events": None, "human_wait_source": "not_recorded"}
    return {"human_wait_sec": float(raw),
            "human_wait_events": int(state.get("human_wait_events") or 0),
            "human_wait_source": "run_state"}


def _completeness_note(item: dict) -> str:
    """报表里报告完整性的括注：可核时写凭什么核的（读者原件 / 历史报告形态），未核证时写原因。"""
    report = item["report_completeness"]
    if report["value"] == "complete":
        return {"reader_original": "读者原件与整份 final 一致",
                "recorded_report": "历史报告形态"}.get(report.get("basis"), "可核")
    return report.get("why") or "未核证"


def render(result: dict) -> str:
    lines = [
        "[measure_run] 实跑效率度量（只报数，达标与否由人判断；范围是整份 events.jsonl，分段按实际 checkpoint）",
        f"  事件 {result['events']}｜工具调用 {result['tool_calls']}（其中 {result['tool_calls_completed_from_native']} 次由同一原生调用补齐截断或缺端）"
        f"｜时长 {result['duration_min']} 分钟",
        f"  父会话：assistant 响应（text 事件）{result['parent_counts']['assistant_responses']} 条｜工具调用 {result['parent_counts']['tool_calls']} 次",
        (f"  子会话：{result['child_counts']['sessions']} 份保全原件｜assistant 响应 {result['child_counts']['assistant_responses']} 条"
         f"｜工具调用 {result['child_counts']['tool_calls']} 次（与父会话口径不同，不是 API 次数）"
         if result["child_counts"]["sessions"] is not None
         else "  子会话：没有保全原件，响应与工具调用数未知（不是 0）"),
        *([f"  统计不完整，仅为已观察到的次数：归并不了的工具事件 "
           + "、".join(f"{reason} {count}" for reason, count in
                      Counter(item["reason"] for item in result["incomplete_tool_events"]).most_common())]
          if result.get("incomplete_tool_events") else []),
        "",
        "  ── 作者在读什么 ──",
        f"    读规则文本（framework/ 与 doc/extensions/）：{result['reads_rule_text']} 次   目标 ≤20/阶段",
        f"    读自己的产物（doc/features/）：            {result['reads_own_artifacts']} 次",
        f"    两者之比：                                  {result['rule_over_own_ratio']}   诊断基线 2.8",
        f"    **读 checker 源码：                         {result['reads_checker_source']} 次   目标 0**",
        "",
        "  ── 上下文 ──",
        f"    父会话输入 {result['parent_input']['input_tokens']}，新增 {result['parent_input']['new_input_tokens']}，"
        f"缓存读取 {result['parent_input']['cache_read_tokens']}，输入不明 {result['parent_input']['unknown_input_events']} 次",
        f"    首次工具 / 可核决定事件下标 {result['first_effective_decision_input']['first_tool_event_index']} / "
        f"{result['first_effective_decision_input']['decision_event_index']}（None 须复核原件）",
        f"    观察到的动作 {result['native_3_1_actions']}",
        f"    context_total：{result['context_first']} → {result['context_last']}"
        f"（首末两次占用读数之差 {result['context_growth']}）",
        "",
        "  ── 门禁 ──",
        f"    harness 运行 {result['harness_runs']} 次",
        f"    有 FAIL 的门禁轮次：{result['gate_rounds_with_fail']} 轮",
        f"    门禁结论按种类：失败 {result['gate_fail_by_kind']}，判不了 {result['gate_unknown_by_kind']}",
        f"    反复 FAIL 的 check：{result['repeated_check_fails'] or '（本轮没有 FAIL）'}   目标 同一 id ≤2 轮",
        f"    审查结论（review --action check，每次调用的结论值）：{result['review_results'] or '（没有观察到）'}",
        "",
        "  ── 委派（按原生会话认角色；按实际派发轮次算，不按目录数）──",
        *(["    没有保全的原生会话：委派角色未取得（不是没有委派）"] if result.get("delegations") is None else (
            ["    原生父会话不可读或仅余 manifest：派审计数未知（不是 0）",
             *(f"    读不了：{p}" for p in result["delegations"]["problems"])]
            if result["delegations"].get("delegation_counts_known") is False and not result["delegations"].get("items")
            else [
            f"    按角色：{result['delegations']['by_role'] or '（没有委派）'}",
            f"    Story 独审任务 {result['delegations']['story_review_tasks']} 个"
            f"（完整回复 {result['delegations']['story_review_full_replies']} 个，"
            f"审查对象 {result['delegations']['story_review_objects']} 个）",
            f"    派发轮次：蓝图质询 {result['delegations'].get('questioning_dispatches', 0)} 次"
            f"（收尾 {result['delegations'].get('questioning_settled', 0)} 次）"
            f"｜Story 独审 {result['delegations'].get('story_review_dispatches', result['delegations']['story_review_tasks'])} 次"
            f"（预期报告 {result['delegations'].get('story_review_expected_reports', 0)} 份，"
            f"实际已核报告 {result['delegations'].get('story_review_actual_reports', result['delegations'].get('story_review_unique_reports', 0))} 份）"
            + (f"｜非派发通信 {len(result['delegations'].get('non_dispatch_messages') or [])} 条"
               if result["delegations"].get("non_dispatch_messages") else ""),
            f"    回复事实：已收尾 {result['delegations']['story_review_settled']} 个"
            f"｜取得回复文本 {result['delegations']['story_review_replies']} 个"
            f"｜未核证完整报告 {result['delegations']['story_review_reports_unknown']} 个"
            "（单列，不是任务失败；完整回复只计可核完整的那几份）",
            f"    Story 独审回复写明的总体结论：{result['delegations']['story_review_conclusions'] or '（没有 Story 独审）'}"
            "（与收尾状态、父方报告接收结论分开计）",
            *(f"    - {i['role']}｜{i['label']}（{i.get('dispatch_tool', 'subagent')}）｜观察跨度 {i['observed_span_min'] if i['observed_span_min'] is not None else '未知'} 分钟"
              f"（含等待，不是纯推理）｜收尾 {i['settled']}"
              + (f"（{i['settled_note']}）" if i.get("settled_note") else "")
              + f"｜回复文本 {'有' if i['reply_received'] else '无'}"
              + (f"｜实际报告 {'已核(' + str(i['actual_report'].get('basis')) + ')' if (i.get('actual_report') or {}).get('verified') else '未取得'}"
                 if "actual_report" in i else "")
              + (f"｜完整报告 {'可核' if i['report_completeness']['value'] == 'complete' else '未核证'}"
                 f"（{_completeness_note(i)}）" if "report_completeness" in i else "")
              + (f"｜回复结论 {i['review_conclusion']['value']}"
                 + (f"（{i['review_conclusion']['why']}）" if i['review_conclusion']['why'] else "")
                 if "review_conclusion" in i else "") for i in result["delegations"]["items"]),
            *(f"    读不了：{p}" for p in result["delegations"]["problems"])])),
        "",
        "  ── 隔离边界（只读扫描；已确认读取/列出本维护仓或同 run 宿主确污触发受污染停评）──",
        *(["    **已受污染（宿主已确认）**：影响段："
           f"{', '.join((result.get('isolation_boundary') or {}).get('contaminated_segments') or ['whole'])}"
           + (f"｜归因：{(result.get('isolation_boundary') or {}).get('cause') or 'unknown'}"
              + (f"（{(result.get('isolation_boundary') or {}).get('leak_vector')}）"
                 if (result.get("isolation_boundary") or {}).get("leak_vector") else ""))
           + f"｜正式评分资格：{'允许' if result.get('formal_scoring_allowed') else '禁止'}"]
          if (result.get("isolation_boundary") or {}).get("contaminated") and not (result.get("isolation_boundary") or {}).get("findings") else
          ["    未检出维护仓污染"
           + (f"（非仓外部访问 {len(result['isolation_boundary'].get('external_non_repo') or [])} 条"
              + (f"，仅提及路径文字 {len(result['isolation_boundary'].get('mentions_only') or [])} 条"
                 if (result.get("isolation_boundary") or {}).get("mentions_only") else "") + "）"
              if (result.get("isolation_boundary") or {}).get("external_non_repo") else
              (f"（仅提及路径文字 {len(result['isolation_boundary'].get('mentions_only') or [])} 条）"
               if (result.get("isolation_boundary") or {}).get("mentions_only") else ""))
           + f"｜正式评分资格：{'允许' if result.get('formal_scoring_allowed') else '禁止'}"]
          if not (result.get("isolation_boundary") or {}).get("findings") else [
            (f"    **已受污染{'（含宿主确污）' if (result.get('isolation_boundary') or {}).get('host_confirmed_contaminated') else ''}**："
             f"{len(result['isolation_boundary'].get('confirmed_findings') or [])} 处已确认维护仓访问"
             f"（影响段：{', '.join(result['isolation_boundary']['contaminated_segments'])}；"
             f"待核实 {len(result['isolation_boundary'].get('pending_host_check') or [])} 处，"
             f"失败尝试 {len(result['isolation_boundary'].get('failed_attempts') or [])} 处，"
             f"非仓外部访问 {len(result['isolation_boundary'].get('external_non_repo') or [])} 条，"
             f"仅路径文字 {len(result['isolation_boundary'].get('mentions_only') or [])} 条）"
             + (f"｜归因：{(result.get('isolation_boundary') or {}).get('cause')}"
                + (f"（{(result.get('isolation_boundary') or {}).get('leak_vector')}）"
                   if (result.get("isolation_boundary") or {}).get("leak_vector") else "")
                if (result.get("isolation_boundary") or {}).get("cause") else "")
             + f"｜正式评分资格：{'允许' if result.get('formal_scoring_allowed') else '禁止'}"
             if (result.get("isolation_boundary") or {}).get("contaminated") else
             f"    未确认受污染（待宿主核实 {len(result['isolation_boundary'].get('pending_host_check') or [])} 处"
             + (f"，宿主已精确清核 {len(result['isolation_boundary'].get('cleared_pending_host_check') or [])} 处"
                if (result.get("isolation_boundary") or {}).get("pending_host_check_cleared") else "")
             + f"，失败尝试 {len(result['isolation_boundary'].get('failed_attempts') or [])} 处，"
             + f"非仓外部访问 {len(result['isolation_boundary'].get('external_non_repo') or [])} 条，"
             + f"仅路径文字 {len(result['isolation_boundary'].get('mentions_only') or [])} 条；"
             + f"正式评分资格：{'允许' if result.get('formal_scoring_allowed') else '禁止'}）"),
            *(f"    - L{f['line']} [{f['segment']}] {f['tool']} {f['kind']}（{f['access']}）→ {f['resolved_path']}"
              + (f" — {f['outcome_detail']}" if f.get("outcome_detail") else "")
              + (" [截断待核]" if f.get("truncated_needs_host_check") else "")
              for f in result["isolation_boundary"]["findings"])]),
        "",
        "  ── 时间去哪了（可核区间取并集；间隔估计不是实测 span）──",
        f"    墙钟 {result['duration_min']} 分钟（首末事件）"
        f"｜可核工具区间 {result['tool_interval_sec'] if result['tool_interval_sec'] is not None else '未知'}s"
        f"｜可核子任务区间 {result['delegation_interval_sec'] if result['delegation_interval_sec'] is not None else '未知'}s"
        f"｜未归属 {result['not_attributed_sec'] if result['not_attributed_sec'] is not None else '未知'}s"
        "（含模型推理、宿主准备、等待与事件空档，不是纯推理）",
        f"    门禁 {result['gap_sec_by_kind']['gate']}s｜verifier {result['gap_sec_by_kind']['verifier']}s"
        f"｜成文 {result['gap_sec_by_kind']['authoring']}s｜其它 {result['gap_sec_by_kind']['other']}s",
        (f"    人工等待：{result['human_wait_sec']}s（{result['human_wait_events']} 次）  —— 独立计时，不进上面四项"
         if result["human_wait_sec"] is not None
         else f"    人工等待：未知（{result['human_wait_source']}）  —— 不是 0，是这份记录里没有"),
        (f"    起跑空档：{result['startup_gap_sec']}s  —— 起跑到第一条会话事件，查因用"
         if result.get("startup_gap_sec") is not None
         else f"    起跑空档：未知（{result.get('startup_gap_source')}）"),
        "",
        "  ── story 守恒两层各担多少 ──",
        (f"    机器核实 {result['conservation_machine']} 条 / 模型裁决 "
         f"{result['conservation_model']} 条   模型层的保证只能靠对抗测试证明"
         if result["conservation_machine"] is not None
         else "    （本轮没跑出 story-build check 的通过行）"),
        "",
        "  ── 按段（模型与工具时间是间隔归属的近似值）──",
    ]
    for name, seg in (result.get("segments") or {}).items():
        lines.append(
            f"    {name}：{seg['duration_min']} 分钟｜非工具事件间隔 {seg['nontool_gap_sec']}s"
            f"（含推理/等待/空档，不是纯推理）｜工具相邻间隔 {seg['tool_gap_sec']}s"
            f"｜verifier {seg['verifier_runs']} 次 {seg['verifier_gap_sec']}s｜其它委派 {seg['delegations_unresolved']} 次"
            f"｜首次门禁 {seg['first_harness']}｜首次登记 {seg['first_story_register']}｜返工 {seg['rework_min']} 分钟")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="从 events.jsonl 度量实跑效率")
    ap.add_argument("target", help="events.jsonl 路径，或包含它的目录")
    ap.add_argument("--json", action="store_true", help="输出 JSON 而非人读格式")
    args = ap.parse_args()

    path = Path(args.target)
    if path.is_dir():
        # run 目录下有两层 events.jsonl：run 级汇总（本目录直下）与每一轮的
        # `cli-runtime/<turn>/events.jsonl`。**先认本目录直下那份**——
        # 递归后按字符串排序会让 `cli-runtime/…` 排在前面，于是只量到一轮：
        # 实测同一次运行，汇总 1399 条事件、单轮 164 条，七项指标全部失真。
        direct = path / "events.jsonl"
        if direct.exists():
            path = direct
        else:
            found = sorted(path.rglob("events.jsonl"))
            if not found:
                raise SystemExit(f"[measure_run] {path} 下找不到 events.jsonl")
            # 退而求其次时取**最大**的那份，而不是排序第一份
            path = max(found, key=lambda p: p.stat().st_size)
    if not path.exists():
        raise SystemExit(f"[measure_run] 读不到 {path}")

    result = measure(path, run_dir=path.parent)
    result["source"] = str(path)
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
