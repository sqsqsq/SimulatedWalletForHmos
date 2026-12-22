"""驱动被测 CLI 按 story 流程跑一遍，并把过程与产物落盘供观测。

    python run_case.py <case-id> start                     # 后台跑，标准入口
    python run_case.py <case-id> poll --cursor 0 --model-cursor 0 --wait-sec 120
    python run_case.py <case-id> status
    python run_case.py <case-id> reply --text "…"          # 以用户身份回一句话
    python run_case.py <case-id> stop [--force]
    python run_case.py <case-id> run                       # 前台跑，调试用

所有命令 stdout 输出整块 JSON。

**关卡上谁来回话，分两种模式**（用例的 `interactive` 声明）：自动模式由驱动器替人回
一句「按你推荐的走」；交互模式停下来等真人 `reply`。关卡呈现质量、用户口述新诉求、
拆分讨论这些行为只有交互模式测得到——自动模式替人给的永远是同一句话。

**harness 的目标只有一个：观测被测 CLI 按 story 跑出来的效果。**
不驱动多轮对话、不中途截停、不生成报告——那些是从 walletkit / dag 抄来的场景，
本项目的测试目标不需要，实测也从未触发（12 条预置应答命中 0、截停规则命中 0，
而 `是否` 那条提问启发式反倒把完成报告误判成未答提问）。分析由维护设计者按
AGENTS.md §6 与 TEST.md §6.1 自己做。

被测会话只收到用例 prompt；本脚本不注入达标判据或任何测试信息（参考规范 §1.1）。
"""
from __future__ import annotations

import argparse
import ctypes
import getpass
import hashlib
import json
import os
import re
import signal
import shutil
from datetime import datetime, timezone
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
#: 维护仓根：测试脚本、CLI runtime 与运行证据（output/story）在这里
HOST_ROOT = HERE.parents[1]
WORKSPACE_ENV = "STORY_WORKSPACE_ROOT"
#: 被测消费工程的根：多 Case 编排给的隔离 workspace 优先，缺省是维护仓里的 demo
REPO_ROOT = Path(os.environ.get(WORKSPACE_ENV, str(HOST_ROOT / "demo"))).resolve()
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HOST_ROOT))

import run_layout
from cli_config_group import cli_version, load_cli_group, registry_for, select_cli
from phase_state import derive_phase_state
import end_target


def _configure_console() -> None:
    """Windows 控制台默认非 UTF-8，中文会变乱码，审计输出等于不可读。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


_configure_console()

CFG = yaml.safe_load((HERE.parent / "config" / "test.yaml").read_text(encoding="utf-8"))
TARGET = (REPO_ROOT / CFG["target"]["path"]).resolve()
FEATURES_DIR = str(CFG["target"]["features_dir"])
OUT_ROOT = Path(CFG["output"]["dir"])
if not OUT_ROOT.is_absolute():
    # 结果和测试脚本属于宿主侧；被测工程可以位于独立临时 workspace。
    OUT_ROOT = HOST_ROOT / OUT_ROOT

CLI_CONFIGURATIONS, CLI_RETRY_POLICY = load_cli_group(CFG)
if "turn_timeout" in CFG["cli"] or "idle_timeout" in CFG["cli"]:
    raise SystemExit("[runner] turn_timeout/idle_timeout 已废弃：静默不是失败条件")
# **本域不设运行时限**（用户裁定 2026-08-31）。时限保护的是「进程失控」，
# 而这里的观测者逐轮驱动、随时可以 stop——一个跑得久的阶段不是失控，是它本来就长。
# 实测两次：终点靠前时时限反而先到，把正在推进的会话从中间切断，
# 留下一堆半成品产物，观测到的既不是能力也不是缺陷。传 0 = 不限制。
NO_TIME_LIMIT = 0
STOP_GRACE = int(CFG["cli"].get("stop_grace", 60))
OBSERVATION_INTERVAL_SEC = int(CFG.get("observation", {}).get("interval_sec", 120))
HEARTBEAT_INTERVAL_SEC = int(CFG.get("observation", {}).get("heartbeat_sec", 10))
WORKER_LEASE_SEC = int(CFG.get("observation", {}).get("lease_sec", 180))
FEATURE_HISTORY_CFG = CFG.get("feature_history", {})
FEATURE_HISTORY_ACTION = str(FEATURE_HISTORY_CFG.get("action_on_new_chain", "move")).strip()
#: 新链起跑前的同名旧产物存进本次运行输出目录下的这个子目录，随 suite 证据保留与清理
FEATURE_HISTORY_DIR = "feature-history"
FEATURE_HISTORY_TIMESTAMP_FORMAT = str(
    FEATURE_HISTORY_CFG.get("timestamp_format", "%Y%m%d-%H%M%S"))
if STOP_GRACE < 0:
    raise SystemExit("[runner] stop_grace 不能为负")
for gone in ("soft_timeout", "hard_timeout", "phase_hard_timeout", "max_turns",
             "reply_wait_sec"):
    if gone in CFG["cli"]:
        raise SystemExit(
            f"[runner] cli.{gone} 已停用：本域不设运行时限、续话轮次上限，"
            "等宿主回话也不设上限。目标由 end_at 判定，何时收工由宿主 conclude。"
            "把这一项从配置里删掉")
if OBSERVATION_INTERVAL_SEC <= 0:
    raise SystemExit("[runner] observation.interval_sec 必须大于 0")
if HEARTBEAT_INTERVAL_SEC <= 0 or WORKER_LEASE_SEC <= HEARTBEAT_INTERVAL_SEC:
    raise SystemExit("[runner] worker 租约须满足 0 < heartbeat_sec < lease_sec")
if FEATURE_HISTORY_ACTION != "move":
    raise SystemExit("[runner] feature_history.action_on_new_chain 只支持 move")

if not (HOST_ROOT / "tools" / "cli").is_dir():
    raise SystemExit(f"[runner] 找不到 CLI runtime: {HOST_ROOT / 'tools' / 'cli'}")

from tools.cli import CliClient, CliRunRequest  # noqa: E402
import observe  # noqa: E402

ACTIVE_STATUS = {"starting", "running", "awaiting_reply", "stopping"}
TERMINAL_STATUS = {"finished", "stopped", "stop_failed", "cli_failed",
                   "gate_failed", "target_not_reached", "worker_start_failed",
                   "worker_lost", "source_restore_failed",
                   # 宿主判定本轮到此为止：门禁照跑、产物照出，**不是失败**。
                   # 目标闭没闭环由 target_reached / closure.target_missing 单独说。
                   "concluded_by_host",
                   # CLI 回了 succeeded 却没给 session id，无法续话——adapter 的账，
                   # 不是模型没做完。上一版它被折叠进 target_not_reached。
                   "cli_session_lost",
                   # 装置自己漏跑了 gate。gate 判红是被测对象的账，没跑是装置的账。
                   "harness_incomplete"}
TERMINAL_CLI_STATUS = {"succeeded", "failed", "timed_out", "stopped", "stop_failed"}

# story 的业务关卡会停下来等人选。**两种模式，按用例声明选**：
#
#   自动（缺省）  驱动器用 GATE_REPLY 替人回一句「按你推荐的走」。
#                 它模拟的是**全自动用户**——只覆盖这一种人。
#   交互          驱动器停下来等真人回话（`run_case.py <case> reply --text "…"`）。
#
# 为什么必须有交互模式：关卡呈现质量、用户口述新诉求、拆分讨论这些行为，
# 自动模式**结构上测不到**——它替人给出的永远是同一句话，模型永远只走「照推荐走」
# 那条路。曾为了测「用户要求拆分」把答案预塞进初始 prompt，逼出的是记忆衰减问题，
# 与真实交互无关（实测：模型在几十步后概括任务描述，把那句话整句丢了）。
GATE_REPLY = "按你推荐的选项继续，不用再问我；每个决策照常写明选了哪一项、依据是什么。"
# **等宿主回话不设上限**（见 wait_for_human_reply）。等久了每这么多秒出一次声——
# 一直等不等于没人知道它在等。这是提醒，不是时限。
REPLY_NUDGE = int(CFG["cli"].get("reply_nudge_sec", 300))
REPLY_FILE = "reply.json"
# 宿主判定「本轮到此为止」。与 reply 同构的单槽文件：写它不杀任何进程，
# worker 读到就退出续话循环、照常跑完门禁与收尾。
CONCLUDE_FILE = "conclude.json"
# 宿主评完第一段、要 worker 接着跑第二段。与 reply 同构的单槽文件：
# 它带的是**一句正常的业务请求**（`/story update <编号>` 这类），不是测试控制语句——
# 被测模型看到的必须与真实使用时一模一样。
RESUME_FILE = "resume.json"
# 交给宿主的模型原话截断长度——够他判断，又不至于把 poll 响应撑爆。
PROMPT_LIMIT = 4000


def driver_prompt(prompt: str, interactive: bool) -> str:
    # 交互协议由宿主侧 interaction-script 驱动，不能把测试控制语句拼进业务 prompt。
    del interactive
    return prompt

# 原生阶段序列：每个施工单位按它走；终点写在 Case 的 `end_at`（见 end_target.py）。
PHASE_ORDER = end_target.PHASES
# **不设续话轮次上限**（用户裁定 2026-08-31）。按阶段求和分配预算时，story 流程自己的关卡
# （取材、补料、范围、成文前确认）一轮都分不到，光走关卡就用光。终点由 end_at 判定，
# 空转由观测者看着 stop，不由一个与关卡数无关的计数器代管。
# 产品源码目录。coding 阶段会写这里，跑完必须复位，否则第二轮起跑点就不是干净的。
# **精确列举而不是「除 doc/test 之外」**：漏掉一个目录只是少复位一处，
# 而多算一个目录会把被测件（doc/extensions）或 harness 自己（test）删掉。
SOURCE_DIRS = ("01-Product", "02-Feature", "04-BusinessBase", "05-SystemBase")

#: 模型子进程的临时目录（TMP/TEMP）：Case 工作区内的独立工具输出目录，只对本次 Case 可见。
#: 不取工作区顶层 `output/`——工作区边界把 `output` 当维护目录拒绝；点目录不撞消费工程结构。
TOOL_OUTPUT_DIR = ".tool-output"


def is_interactive(case: dict) -> bool:
    """用例是否要真人在回路。缺省 False——既有用例行为逐字节不变。"""
    return bool(case.get("interactive"))


def pop_pending_reply(out_dir: Path) -> str | None:
    """取走人写下的那句话（取走即删，一句话只用一次）。

    读失败当作没有：半写状态下一轮就完整了，把破文件当成回话反而会把
    残缺内容送进被测会话。
    """
    path = out_dir / REPLY_FILE
    try:
        text = str(json.loads(path.read_text(encoding="utf-8")).get("text") or "").strip()
    except Exception:  # noqa: BLE001
        return None
    if not text:
        return None
    path.unlink(missing_ok=True)
    return text


def now_iso() -> str:
    """与 `story_flow.py` 写留痕时同一个口径（UTC、秒级），才比得出先后。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def pop_resume_request(out_dir: Path) -> dict | None:
    """取走宿主的续跑请求（取走即删，同 `pop_pending_reply`）：`{text}`，第二段的业务请求。"""
    path = out_dir / RESUME_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    text = str(data.get("text") or "").strip()
    if not text:
        return None
    path.unlink(missing_ok=True)
    return {"text": text}


VALID_STOP_KINDS = ("observation_stop", "user_early_stop", "external_blocker", "abort_update")
_EARLY_END_LEGACY_ALIASES = ("kind", "case", "suite")
_POST_PLAN_PHASES = ("coding", "review", "ut", "testing")
_CODING_CMD_RE = re.compile(r"(?:--phase(?:=|\s+)|phases[/\\])(coding|review|ut|testing)\b", re.IGNORECASE)


def _discover_suite_id_from_out_dir(out_dir: Path | None, state: dict | None = None) -> str | None:
    if isinstance(state, dict) and str(state.get("suite_id") or "").strip():
        return str(state["suite_id"]).strip()
    if out_dir is None:
        return None
    try:
        cases_dir = out_dir.parent.parent
        suite_dir = cases_dir.parent
        if cases_dir.name == "cases" and (suite_dir / "suite.json").is_file():
            doc = json.loads((suite_dir / "suite.json").read_text(encoding="utf-8"))
            if isinstance(doc, dict) and str(doc.get("suite_id") or "").strip():
                return str(doc["suite_id"]).strip()
            return suite_dir.name
    except (OSError, ValueError):
        pass
    return None


def _parse_early_end_metadata(path: Path, raw: bytes) -> tuple[dict[str, Any] | None, str | None]:
    """只解析严格 JSON 停止授权/阻断原件（.json），拒绝 YAML、Markdown frontmatter 与自由散文。"""
    if path.suffix.lower() != ".json":
        return None, f"--early-end-ref 原件必须是严格 JSON 文件（.json），拒绝非 JSON 文件（{path.name}）"
    try:
        text = raw.decode("utf-8", errors="strict").lstrip("\ufeff")
    except UnicodeDecodeError as exc:
        return None, f"--early-end-ref 原件 UTF-8 解码失败：{exc}"
    try:
        doc = json.loads(text)
    except ValueError as exc:
        return None, f"--early-end-ref 严格 JSON 解析失败：{exc}"
    if not isinstance(doc, dict):
        return None, "--early-end-ref JSON 顶层必须是对象（dict）"
    return doc, None


def _end_at_rank(end_at: dict) -> tuple[int, int]:
    kind = str(end_at.get("kind") or "")
    if kind == "source_only":
        return (0, 0)
    if kind == "story":
        return (1, 0 if end_at.get("delivery") == "local" else 1)
    if kind == "blueprint":
        return (2, 0)
    if kind == "design_handoff":
        return (3, 0)
    if kind == "delivery":
        return (4, 0)
    raise ValueError(f"未知 end_at.kind：{kind!r}")


def _validate_early_end_ref(
    ref_path: str,
    *,
    expected_sha256: str | None = None,
    expected_stop_kind: str | None = None,
    expected_case: str | None = None,
    expected_segment: str | None = None,
    expected_suite: str | None = None,
    expected_run_id: str | None = None,
    expected_turn: int | str | None = None,
    workspace: str | Path | None = None,
) -> tuple[dict | None, str | None]:
    """核验提前收工/停测/外部阻断严格 JSON 原件：
    - 相对路径按宿主目录（HOST_ROOT）解析、显式拒绝被测工作区/demo/开发仓源码内文件；
    - 复核 sha256 及规范 JSON 字段（stop_kind / suite_id / case_id / segment / message / timestamp / source），
      拒绝 kind/case/suite 别名；
    - 校验 active run_id / turn 对齐；observation_stop 另核标准 end_at 与布尔 allow_beyond。"""
    text = (ref_path or "").strip()
    if not text:
        return None, "缺少 --early-end-ref 授权或外部阻断原件路径"
    raw_input = Path(text).expanduser()
    raw_abs = Path(os.path.abspath(str(raw_input if raw_input.is_absolute() else (HOST_ROOT / raw_input))))
    path = raw_abs.resolve()

    demo_root = HOST_ROOT / "demo"
    ws_roots = [
        REPO_ROOT.resolve(),
        Path(os.path.abspath(str(REPO_ROOT))),
        demo_root.resolve(),
        Path(os.path.abspath(str(demo_root))),
    ]
    if workspace:
        ws_p = Path(str(workspace))
        ws_roots.extend([ws_p.resolve(), Path(os.path.abspath(str(ws_p)))])
    for ws_r in ws_roots:
        if path.is_relative_to(ws_r) or raw_abs.is_relative_to(ws_r):
            return None, f"--early-end-ref 不得指向被测工作区内文件（{text}）：须使用宿主独立证据原件"

    if not path.is_file():
        return None, f"--early-end-ref 原件不存在或不是文件：{text}"
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, f"--early-end-ref 原件读不到：{exc}"
    if not raw.strip():
        return None, f"--early-end-ref 原件为空：{text}"
    actual_sha = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None:
        want = str(expected_sha256 or "").strip().lower()
        if len(want) != 64 or any(c not in "0123456789abcdef" for c in want):
            return None, "--early-end-ref 缺少有效 64 位 sha256 摘要"
        if actual_sha != want:
            return None, f"--early-end-ref 原件在入队后已变更（登记 {want[:12]}，当前 {actual_sha[:12]}）"

    meta, meta_err = _parse_early_end_metadata(path, raw)
    if meta_err or meta is None:
        return None, meta_err or "--early-end-ref 缺少结构化 JSON 元数据"

    bad_aliases = [k for k in _EARLY_END_LEGACY_ALIASES if k in meta]
    if bad_aliases:
        return None, f"--early-end-ref 原件包含已废弃别名字段（{', '.join(bad_aliases)}），请改用 stop_kind / suite_id / case_id"

    raw_kind = meta.get("stop_kind")
    meta_kind = raw_kind.strip() if isinstance(raw_kind, str) else ""
    if meta_kind not in VALID_STOP_KINDS:
        return None, (
            f"--early-end-ref 原件 stop_kind 无效（读到 {raw_kind!r}，"
            f"须为 {' / '.join(VALID_STOP_KINDS)}）"
        )
    if expected_stop_kind:
        clean_expected_kind = str(expected_stop_kind).strip()
        if clean_expected_kind not in VALID_STOP_KINDS:
            return None, f"无效的停止类别 --stop-kind={clean_expected_kind!r}"
        if meta_kind != clean_expected_kind:
            return None, f"--early-end-ref 原件类别（{meta_kind}）与请求停止类别（{clean_expected_kind}）不匹配"

    raw_case = meta.get("case_id")
    meta_case = raw_case.strip() if isinstance(raw_case, str) else ""
    if not meta_case:
        return None, "--early-end-ref 原件缺少必填字段 case_id"
    if expected_case and meta_case != str(expected_case).strip():
        return None, f"--early-end-ref 原件 case_id（{meta_case}）与当前 Case（{expected_case}）不匹配"

    raw_seg = meta.get("segment")
    meta_seg = raw_seg.strip() if isinstance(raw_seg, str) else ""
    if not meta_seg:
        return None, "--early-end-ref 原件缺少必填字段 segment"
    if expected_segment and meta_seg != str(expected_segment).strip():
        return None, f"--early-end-ref 原件 segment（{meta_seg}）与当前段（{expected_segment}）不匹配"

    raw_suite = meta.get("suite_id")
    meta_suite = raw_suite.strip() if isinstance(raw_suite, str) else ""
    if not meta_suite:
        return None, "--early-end-ref 原件缺少必填字段 suite_id"
    if expected_suite is not None:
        clean_expected_suite = str(expected_suite).strip()
        if clean_expected_suite:
            if meta_suite != clean_expected_suite:
                return None, f"--early-end-ref 原件 suite_id（{meta_suite}）与当前 suite（{clean_expected_suite}）不匹配"
        elif meta_suite != "standalone":
            return None, f"--early-end-ref 原件绑定了 suite_id（{meta_suite}），但当前运行不属于该 suite（独立运行请使用 suite_id=\"standalone\"）"

    raw_msg = meta.get("message")
    meta_msg = raw_msg.strip() if isinstance(raw_msg, str) else ""
    if not meta_msg:
        return None, "--early-end-ref 原件缺少必填字段 message（用户原始指令原文）"

    raw_ts = meta.get("timestamp")
    meta_ts = raw_ts.strip() if isinstance(raw_ts, str) else ""
    if not meta_ts:
        return None, "--early-end-ref 原件缺少必填字段 timestamp"

    raw_source = meta.get("source")
    source_ok = (isinstance(raw_source, str) and bool(raw_source.strip())) or (isinstance(raw_source, dict) and bool(raw_source))
    if not source_ok:
        return None, "--early-end-ref 原件缺少必填字段 source（来源定位）"

    meta_run: str | None = None
    if "run_id" in meta and meta["run_id"] is not None:
        if not isinstance(meta["run_id"], str) or not meta["run_id"].strip():
            return None, "--early-end-ref 原件 run_id 必须是非空字符串"
        meta_run = meta["run_id"].strip()
        if expected_run_id and meta_run != str(expected_run_id).strip():
            return None, f"--early-end-ref 原件 run_id（{meta_run}）与当前 run（{expected_run_id}）不匹配"
        if expected_run_id == "":
            return None, f"--early-end-ref 原件绑定了 run_id（{meta_run}），但当前没有活跃 run_id"

    meta_turn: int | None = None
    if "turn" in meta and meta["turn"] is not None:
        if isinstance(meta["turn"], bool):
            return None, f"--early-end-ref 原件 turn 字段无效：{meta.get('turn')!r}"
        try:
            meta_turn = int(meta["turn"])
        except (TypeError, ValueError):
            return None, f"--early-end-ref 原件 turn 字段无效：{meta.get('turn')!r}"
        if meta_turn < 1:
            return None, f"--early-end-ref 原件 turn 须为正整数：{meta_turn}"
        if expected_turn is not None and meta_turn != int(expected_turn):
            return None, f"--early-end-ref 原件 turn（{meta_turn}）与当前回合（{expected_turn}）不匹配"

    obs_end_at: dict | None = None
    allow_beyond: bool | None = None
    if meta_kind == "observation_stop":
        raw_end_at = meta.get("end_at")
        if not isinstance(raw_end_at, dict):
            return None, "--early-end-ref 的 observation_stop 原件必须声明标准 end_at 对象（{kind, phase?, delivery?}）"
        try:
            obs_end_at = end_target.parse_end_at(raw_end_at, where="--early-end-ref.end_at")
        except end_target.EndAtError as exc:
            return None, f"--early-end-ref 的 end_at 无效：{exc}"
        if not isinstance(meta.get("allow_beyond"), bool):
            return None, "--early-end-ref 的 observation_stop 原件必须声明布尔字段 allow_beyond"
        allow_beyond = bool(meta["allow_beyond"])

    out_meta: dict[str, Any] = {
        "path": str(path),
        "sha256": actual_sha,
        "size": len(raw),
        "stop_kind": meta_kind,
        "suite_id": meta_suite,
        "case_id": meta_case,
        "segment": meta_seg,
        "message": meta_msg,
        "timestamp": meta_ts,
        "source": raw_source,
    }
    if meta_run:
        out_meta["run_id"] = meta_run
    if meta_turn is not None:
        out_meta["turn"] = meta_turn
    if obs_end_at is not None:
        out_meta["end_at"] = obs_end_at
        out_meta["allow_beyond"] = allow_beyond
    return out_meta, None


def collect_turn_prompt(turn_events: list[dict], *, cli_run_id: str | None = None,
                        session_id: str | None = None, out_dir: Path | None = None,
                        turn: int | None = None) -> dict:
    """收齐本轮 CLI 请求的全部助手 text 片段并按真实消息/轮次身份去重或恢复，保留多段正文与末尾选项，不截断。

    - 仅当两段携带相同的非空 `message_id` 时才允许按流式前缀折叠；无 `message_id` 时不按前缀合并不同片段
      （仅当出现精确拼接整段重放时避免整段双份），并保留每段身份与未识别标记。
    - 源截断时先查同次 `cli-runtime/<cli_run_id>/events.jsonl`；再查原生会话时必须凭明确 `message_id` 或
      明确归属到当前 `turn` 的原生消息逐段唯一恢复，禁止仅凭前 200 字前缀匹配任意无身份/跨轮消息。
    """
    raw_texts = [e for e in turn_events if str(e.get("type") or "") == "text" and str(e.get("content") or "").strip()]
    truncated = any(e.get("source_truncated") is True for e in raw_texts)

    def _same_message(m1: Any, m2: Any) -> bool:
        s1, s2 = str(m1 or "").strip(), str(m2 or "").strip()
        return bool(s1 and s2 and s1 == s2)

    def _assemble(items: list[dict]) -> tuple[str, list[dict]]:
        assembled: list[tuple[str | None, str, Any]] = []
        for item in items:
            content = str(item.get("content") or "")
            stripped = content.strip()
            if not stripped:
                continue
            mid = str(item.get("message_id") or "").strip() or None
            seq = item.get("seq")
            if assembled:
                prev_mid, prev_text, prev_seq = assembled[-1]
                prev_stripped = prev_text.strip()
                if _same_message(mid, prev_mid):
                    if stripped == prev_stripped:
                        continue
                    if stripped.startswith(prev_stripped) and len(stripped) > len(prev_stripped):
                        assembled[-1] = (mid, content, seq)
                        continue
                    if prev_stripped.startswith(stripped):
                        continue
                elif mid is None and prev_mid is None:
                    # 无 message_id 时绝不按前缀折叠近似文本；仅精确相等的整段重放（含多段拼接后的 final 重放）去重。
                    joined_variants = {
                        "".join(p[1] for p in assembled).strip(),
                        "\n".join(p[1].strip() for p in assembled),
                        "\n\n".join(p[1].strip() for p in assembled),
                    }
                    if stripped == prev_stripped:
                        continue
                    if len(assembled) >= 2 and all(p[0] is None for p in assembled) and stripped in joined_variants:
                        assembled = [(None, content, seq)]
                        continue
                if mid is not None and all(_same_message(mid, p[0]) for p in assembled):
                    joined_variants = {
                        "".join(p[1] for p in assembled).strip(),
                        "\n".join(p[1].strip() for p in assembled),
                        "\n\n".join(p[1].strip() for p in assembled),
                    }
                    if any(stripped == v or (v and stripped.startswith(v) and len(stripped) > len(v)) for v in joined_variants):
                        assembled = [(mid, content, seq)]
                        continue
            assembled.append((mid, content, seq))
        text = "\n\n".join(p[1].strip() for p in assembled)
        segs = [{"message_id": m, "seq": s, "chars": len(t.strip()), "content": t.strip()} for m, t, s in assembled]
        return text, segs

    text, segments = _assemble(raw_texts)
    source = "cli_text_events" if text else "unavailable"
    complete = bool(text) and not truncated
    incomplete_reason: str | None = None

    # 若公共事件被截断，先查同一 cli-runtime 原件 events.jsonl（逐段核对完整前缀后才允许补齐，冲突保全原文）
    if truncated and out_dir is not None and cli_run_id:
        rt_events_path = out_dir / "cli-runtime" / str(cli_run_id) / "events.jsonl"
        if rt_events_path.is_file():
            try:
                rt_items = []
                for line in rt_events_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    ev = json.loads(line)
                    if str(ev.get("type") or "") == "text" and str(ev.get("content") or "").strip():
                        rt_items.append(ev)
                if rt_items and not any(e.get("source_truncated") is True for e in rt_items):
                    rt_text, rt_segs = _assemble(rt_items)
                    if rt_text and segments:
                        used_rt: set[int] = set()
                        last_idx = -1
                        matched_segs: list[dict] = []
                        rt_ok = True
                        for seg in segments:
                            seg_mid = seg.get("message_id")
                            seg_seq = seg.get("seq")
                            seg_text = str(seg.get("content") or "").strip()
                            if seg_mid:
                                pool = [(i, c) for i, c in enumerate(rt_segs)
                                        if i not in used_rt and c.get("message_id") == seg_mid]
                            elif seg_seq is not None:
                                pool = [(i, c) for i, c in enumerate(rt_segs)
                                        if i not in used_rt and c.get("seq") == seg_seq]
                            else:
                                pool = [(i, c) for i, c in enumerate(rt_segs) if i not in used_rt]
                            hits = [(i, c) for i, c in pool
                                    if seg_text and str(c.get("content") or "").strip().startswith(seg_text)
                                    and len(str(c.get("content") or "").strip()) >= len(seg_text)]
                            if len(hits) != 1:
                                rt_ok = False
                                incomplete_reason = (
                                    f"同次运行日志候选与已保全片段（{len(seg_text)} 字）完整前缀匹配数={len(hits)}，"
                                    "拒绝覆盖冲突或遗漏文本"
                                )
                                break
                            idx, chosen = hits[0]
                            if idx <= last_idx:
                                rt_ok = False
                                incomplete_reason = (
                                    f"同次运行日志候选顺序与已保全片段相对顺序冲突（上一匹配段下标 {last_idx}，当前段下标 {idx}），"
                                    "拒绝乱序恢复"
                                )
                                break
                            last_idx = idx
                            used_rt.add(idx)
                            matched_segs.append(chosen)
                        if rt_ok and len(matched_segs) == len(segments):
                            # 保留全部有序片段（含已匹配段落及同次日志中紧随其后的未截断新增段落）
                            final_segs = [rt_segs[i] for i in range(len(rt_segs))]
                            text = "\n\n".join(str(s.get("content") or "").strip() for s in final_segs)
                            segments = final_segs
                            truncated, complete, source = False, True, "cli_runtime_events_recovered"
                            incomplete_reason = None
            except (OSError, ValueError):
                pass

    # 若仍截断，从保全或可信原生父会话按明确 message_id / turn 身份逐段恢复
    if truncated and session_id:
        reader = Path(__file__).resolve().parent / "dsh_session.mjs"
        native_candidates: list[tuple[Path, bool]] = []
        if out_dir is not None:
            saved_native = out_dir / "native-sessions" / str(session_id) / "session.v4.jsonl.zstd"
            if saved_native.is_file():
                native_candidates.append((saved_native, False))
        if not native_candidates:
            dsh_sessions = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh") / "sessions"
            live_found = sorted(dsh_sessions.glob(f"*/{session_id}/session.v4.jsonl.zstd")) if dsh_sessions.is_dir() else []
            if len(live_found) == 1:
                native_candidates.append((live_found[0], True))
        if native_candidates and reader.is_file():
            native_file, verify_workspace = native_candidates[0]
            try:
                proc = subprocess.run(["node", str(reader), str(native_file)], capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=60)
                info = json.loads(proc.stdout) if proc.returncode == 0 else {}
                header = info.get("header") or {}
                id_ok = bool(header.get("id")) and str(header.get("id")) == str(session_id)
                cwd_ok = (not verify_workspace
                          or (bool(header.get("cwd"))
                              and str(header.get("cwd") or "").strip().lower() == str(REPO_ROOT.resolve()).lower()))
                if not info.get("error") and id_ok and cwd_ok:
                    native_msgs = [
                        m for m in (info.get("assistant_messages") or [])
                        if isinstance(m, dict) and str(m.get("text") or "").strip()
                    ]
                    recovered_segs: list[dict] = []
                    all_matched = bool(segments)
                    used_rows: set[int] = set()
                    for seg in segments:
                        seg_mid = seg.get("message_id")
                        seg_text = str(seg.get("content") or "").strip()
                        if seg_mid:
                            pool = [
                                m for m in native_msgs
                                if str(m.get("id") or "").strip() == seg_mid
                                and (turn is None or m.get("turn") is None or int(m["turn"]) == int(turn))
                                and (m.get("row_index") not in used_rows)
                            ]
                            if not pool:
                                all_matched = False
                                incomplete_reason = f"原生会话中找不到 message_id={seg_mid}（turn={turn}）对应的完整消息"
                                break
                        elif turn is not None:
                            pool = [
                                m for m in native_msgs
                                if m.get("explicit_turn") is not None and int(m["explicit_turn"]) == int(turn)
                                and (m.get("row_index") not in used_rows)
                            ]
                            if not pool:
                                all_matched = False
                                incomplete_reason = f"原生会话缺少带显式 explicit_turn={turn} 归属的消息（拒绝凭计数推断或无身份前缀恢复）"
                                break
                        else:
                            all_matched = False
                            incomplete_reason = "缺少 message_id 与显式 turn 身份，无法核实原生恢复归属"
                            break
                        matched = [
                            m for m in pool
                            if seg_text and str(m["text"]).strip().startswith(seg_text)
                            and len(str(m["text"]).strip()) >= len(seg_text)
                        ]
                        if len(matched) != 1:
                            all_matched = False
                            incomplete_reason = (
                                f"同身份候选完整前缀匹配数={len(matched)}（需唯一且逐字兼容已保全全部 {len(seg_text)} 字），拒绝覆盖冲突文本"
                            )
                            break
                        chosen = matched[0]
                        if chosen.get("row_index") is not None:
                            used_rows.add(int(chosen["row_index"]))
                        recovered_segs.append({
                            "message_id": chosen.get("id") or seg_mid,
                            "turn": chosen.get("turn"),
                            "seq": chosen.get("seq") if chosen.get("seq") is not None else seg.get("seq"),
                            "chars": len(str(chosen["text"]).strip()),
                            "content": str(chosen["text"]).strip(),
                        })
                    if all_matched and recovered_segs:
                        text = "\n\n".join(s["content"] for s in recovered_segs)
                        segments = recovered_segs
                        truncated, complete = False, True
                        incomplete_reason = None
                        source = "live_native_session_recovered" if verify_workspace else "native_session_recovered"
                elif not incomplete_reason:
                    incomplete_reason = "原生会话头部 id/cwd 核验未通过或解码失败"
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                incomplete_reason = f"原生会话恢复异常：{exc}"

    if truncated:
        complete = False
        source = "source_truncated_incomplete"
        if not incomplete_reason:
            incomplete_reason = "事件流发生源截断且未能按同轮/同消息身份恢复完整正文"

    ref = None
    if out_dir is not None and text and turn is not None:
        try:
            prompt_dir = out_dir / "prompts"
            prompt_dir.mkdir(parents=True, exist_ok=True)
            prompt_file = prompt_dir / f"turn-{turn}.txt"
            prompt_file.write_text(text, encoding="utf-8")
            ref = str(prompt_file)
        except OSError:
            ref = None

    return {
        "text": text,
        "complete": complete,
        "source": source,
        "ref": ref,
        "segments": [{k: v for k, v in s.items() if k != "content"} for s in segments],
        "fragments": [{"message_id": s.get("message_id"), "seq": s.get("seq"), "text": s.get("content", "")} for s in segments],
        "truncated": truncated,
        "incomplete_reason": incomplete_reason,
    }


def product_all_work_finished(facts: dict | None) -> tuple[bool, list[str]]:
    """仅当产品状态可知、剩余业务工作明确为零且阅读证据完整/不适用时，才允许无原件正常收工（观察目标缺失不阻断正常收工）。"""
    if not isinstance(facts, dict):
        return False, ["缺少终点闭环与产品状态事实"]
    reasons: list[str] = []
    pstat = facts.get("product_status")
    if bool(facts.get("unknown")) or not isinstance(pstat, dict) or pstat.get("state") != "known":
        err = (pstat.get("error") if isinstance(pstat, dict) else None) or "product_status_unknown"
        reasons.append(f"产品只读状态不可知（{err}），不能判作全部业务完成")
    pwr = facts.get("product_work_remaining")
    if not isinstance(pwr, dict) or pwr.get("has_remaining") is not False:
        rem_reasons = list(pwr.get("reasons") or []) if isinstance(pwr, dict) else ["product_work_remaining_missing"]
        reasons.append(f"产品仍有待办义务或未知待办（{'；'.join(rem_reasons) or 'has_remaining'}）")
    reading = facts.get("reading")
    r_state = reading.get("state") if isinstance(reading, dict) else None
    if r_state not in ("complete", "not_applicable"):
        r_err = (reading.get("error") or reading.get("why")) if isinstance(reading, dict) else None
        reasons.append(f"本地阅读证据未完成（state={r_state or 'missing'}{f'：{r_err}' if r_err else ''}）")
    return not reasons, reasons


def _parse_optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _cli_runtime_started_ts(rt_subdir: Path) -> str | None:
    run_meta = rt_subdir / "run.json"
    if not run_meta.is_file():
        return None
    try:
        doc = json.loads(run_meta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    for key in ("started_at", "created_at", "timestamp"):
        val = str(doc.get(key) or "").strip()
        if val:
            return val
    return None


def _verify_coding_not_started_evidence(
    out_dir: Path, state: dict, facts: dict | None,
) -> tuple[bool, str]:
    """当 observation_stop 授权窗口落在 coding 之前且 allow_beyond=false 时，
    必须以当前工作区当前 CU/独立范围的已绑定原生运行与当前/后续调用的真实行动时序事件正证 coding 从未启动：
    - 绝不扫描 REPO_ROOT 或按目录数猜 run_id；
    - 绝不借旧轮/历史调用事件填补当前缺证；
    - 绝不以普通 text / turn_end / awaiting_reply / result 冒充未编码证明。"""
    ws_raw = state.get("workspace")
    if not ws_raw:
        return False, "缺少当前工作区路径，无法核验编码前原生执行时序证据"
    ws_p = Path(str(ws_raw))
    feat_root = ws_p / FEATURES_DIR

    # 仅收集属于当前 feature / facts.units / standalone_scope 明确绑定 run_id 的原生运行事件路径
    native_event_paths: list[Path] = []
    seen_native: set[Path] = set()
    units = list((facts or {}).get("units") or []) if isinstance(facts, dict) else []
    feature_name = str(state.get("feature") or "").strip()

    def _add_ev(p: Path) -> None:
        if p.is_file():
            try:
                rp = p.resolve()
            except OSError:
                rp = p
            if rp not in seen_native:
                seen_native.add(rp)
                native_event_paths.append(p)

    if feat_root.is_dir():
        for unit in units:
            if not isinstance(unit, dict):
                continue
            unit_run_id = str(
                unit.get("run_id")
                or (unit.get("scope") or {}).get("run_id")
                or ""
            ).strip()
            candidates: list[Path] = []
            fpath = str(unit.get("feature_path") or "").strip()
            cid = str(unit.get("change_unit_id") or "").strip()
            if fpath:
                candidates.append(ws_p / fpath)
            if feature_name and cid:
                candidates.append(feat_root / feature_name / "change-units" / cid)
                candidates.append(feat_root / feature_name / cid)
            for udir in candidates:
                gr_root = udir / "goal-runs"
                if not gr_root.is_dir():
                    continue
                if unit_run_id:
                    _add_ev(gr_root / unit_run_id / "events.jsonl")
                else:
                    gr_dirs = sorted(d for d in gr_root.iterdir() if d.is_dir() and (d / "events.jsonl").is_file())
                    if gr_dirs:
                        return False, (
                            f"施工单位 {cid or fpath} 下存在原生运行目录（{len(gr_dirs)} 个）但 facts 未绑定当前 run_id，"
                            "禁止按目录数猜测本次 run 身份"
                        )
        # 独立 Feature 绑定 run_id 时同样只看该 run；存在 goal-runs 但未绑定 run_id 时拒猜
        st_scope = (facts or {}).get("standalone_scope") if isinstance(facts, dict) else None
        if isinstance(st_scope, dict) and feature_name:
            st_run_id = str(st_scope.get("run_id") or "").strip()
            st_gr_root = feat_root / feature_name / "goal-runs"
            if st_run_id:
                _add_ev(st_gr_root / st_run_id / "events.jsonl")
            elif st_gr_root.is_dir():
                st_dirs = sorted(d for d in st_gr_root.iterdir() if d.is_dir() and (d / "events.jsonl").is_file())
                if st_dirs:
                    return False, (
                        f"独立范围 {feature_name} 下存在原生运行目录（{len(st_dirs)} 个）但 standalone_scope 未绑定当前 run_id，"
                        "禁止按目录数猜测本次 run 身份"
                    )

    native_ordering_events = 0
    for ev_path in native_event_paths:
        try:
            lines = ev_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            ev_type = str(ev.get("type") or "").strip()
            ev_phase = str(ev.get("phase") or "").strip().lower()
            if ev_phase in _POST_PLAN_PHASES and ev_type in (
                "harness_start", "agent_invoke_start", "phase_start", "phase_verdict", "phase_end",
                "tool", "tool_use", "command",
            ):
                return False, f"原生执行事件 {ev_path.name} 已记录 {ev_phase} 启动/执行（{ev_type}），不能签停在编码前"
            if ev_type in (
                "harness_start", "harness_end", "agent_invoke_start", "agent_invoke_end",
                "phase_start", "phase_verdict", "phase_end", "goal_run_created", "run_start", "run_end",
            ):
                native_ordering_events += 1

    current_turn = _parse_optional_int(
        state.get("awaiting_turn")
        if state.get("awaiting_turn") is not None
        else (state.get("current_turn") if state.get("current_turn") is not None else state.get("turns"))
    )
    current_cli_run_id = str(state.get("cli_run_id") or "").strip()
    if not current_cli_run_id:
        seg = str(state.get("checkpoint_stage") or "initial").strip()
        point = "update" if seg == "update" else "initial"
        cp_state_path = out_dir / "checkpoints" / f"{point}.review" / "state.json"
        if cp_state_path.is_file():
            try:
                cp_st = json.loads(cp_state_path.read_text(encoding="utf-8"))
                if isinstance(cp_st, dict) and str(cp_st.get("run_id") or "") == str(state.get("run_id") or ""):
                    cp_turn = _parse_optional_int(cp_st.get("awaiting_turn"))
                    if current_turn is None or cp_turn == current_turn:
                        current_cli_run_id = str(cp_st.get("cli_run_id") or "").strip()
            except (OSError, ValueError):
                pass

    # 分流扫描 out_dir/live.jsonl 与 out_dir/events.jsonl：
    # 1) 从 cli_run_started 提取各次调用顺序 cli_start_order 与其自身声明的 turn（跨流不继承“最近一轮”）；
    # 2) 聚合流各事件仅凭自身 run_id/cli_run_id 或自身 turn 归属；缺归属或与 cli_run_started 矛盾时不得充作正证；
    # 3) 历史及同窗的 coding/post-plan 否决证据仍全量拦截。
    cli_start_order: dict[str, int] = {}
    cli_start_turn: dict[str, int | None] = {}
    stream_events: list[dict[str, Any]] = []
    for out_ev_file in (out_dir / "live.jsonl", out_dir / "events.jsonl"):
        if not out_ev_file.is_file():
            continue
        try:
            out_lines = out_ev_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            out_lines = []
        for line in out_lines:
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            stream_events.append(ev)
            ev_kind = str(ev.get("type") or ev.get("event") or "").strip()
            if ev_kind == "cli_run_started":
                crid = str(ev.get("cli_run_id") or "").strip()
                st_turn = _parse_optional_int(ev.get("turn"))
                if crid:
                    if crid not in cli_start_order:
                        cli_start_order[crid] = len(cli_start_order)
                        cli_start_turn[crid] = st_turn
                    elif cli_start_turn.get(crid) is None and st_turn is not None:
                        cli_start_turn[crid] = st_turn

    state_turn_contradiction = False
    if current_cli_run_id:
        mapped_turn = cli_start_turn.get(current_cli_run_id)
        if current_turn is not None and mapped_turn is not None and mapped_turn != current_turn:
            state_turn_contradiction = True
    elif cli_start_order:
        if current_turn is not None:
            matched_ids = [cid for cid, t in cli_start_turn.items() if t == current_turn]
            if matched_ids:
                current_cli_run_id = matched_ids[-1]
        else:
            current_cli_run_id = list(cli_start_order.keys())[-1]

    cur_order = cli_start_order.get(current_cli_run_id) if current_cli_run_id else None

    def _event_positive_allowed(ev: dict[str, Any]) -> bool:
        if state_turn_contradiction:
            return False
        ev_run_id = str(ev.get("run_id") or ev.get("cli_run_id") or "").strip()
        ev_turn = _parse_optional_int(ev.get("turn"))
        if ev_run_id:
            mapped_ev_turn = cli_start_turn.get(ev_run_id)
            if mapped_ev_turn is not None and ev_turn is not None and mapped_ev_turn != ev_turn:
                return False
            if current_turn is not None:
                if ev_turn is not None and ev_turn < current_turn:
                    return False
                if mapped_ev_turn is not None and mapped_ev_turn < current_turn:
                    return False
            if current_cli_run_id:
                if ev_run_id == current_cli_run_id:
                    return True
                ev_order = cli_start_order.get(ev_run_id)
                if cur_order is not None and ev_order is not None and ev_order > cur_order:
                    return True
                return False
            if current_turn is not None and mapped_ev_turn is not None and mapped_ev_turn >= current_turn:
                return True
            return False
        if ev_turn is not None and current_turn is not None:
            return ev_turn >= current_turn
        return False

    def _check_runtime_event(ev: dict[str, Any], *, allow_positive: bool) -> tuple[bool, str, int]:
        ev_kind = str(ev.get("type") or ev.get("event") or "").strip()
        ev_phase = str(ev.get("phase") or "").strip().lower()
        if ev_phase in _POST_PLAN_PHASES and ev_kind in (
            "harness_start", "agent_invoke_start", "phase_start", "phase_verdict", "phase_end",
            "tool", "tool_use", "command",
        ):
            return False, f"运行调用事件已记录 {ev_phase} 阶段启动/执行（{ev_kind}），不能签停在编码前", 0
        if ev_kind in ("tool", "tool_use", "command", "harness_start", "agent_invoke_start"):
            parts = [str(ev.get(k) or "") for k in ("command", "cmd", "args", "tool", "tool_name", "input")]
            for nested_key in ("tool_input", "input"):
                nested = ev.get(nested_key)
                if isinstance(nested, dict):
                    parts.extend(str(nested.get(k) or "") for k in ("command", "cmd", "args", "script"))
                elif nested is not None and nested_key == "tool_input":
                    parts.append(str(nested))
            blob = " ".join(p for p in parts if p)
            m = _CODING_CMD_RE.search(blob)
            if m:
                return False, f"同一次或后续调用事件已触达 {m.group(1).lower()} 阶段调用，不能签停在编码前", 0
        # 仅当次及后续真实行动/工具/阶段执行时序事件可作证明；普通 text/turn_end/awaiting_reply/result 绝不充作未编码证据
        if allow_positive and ev_kind in (
            "tool", "tool_use", "tool_result", "command",
            "harness_start", "harness_end", "agent_invoke_start", "agent_invoke_end",
            "phase_start", "phase_verdict", "phase_end", "phase_done",
        ):
            return True, "", 1
        return True, "", 0

    runtime_ordering_events = 0
    for ev in stream_events:
        ok_ev, err_ev, pos_inc = _check_runtime_event(ev, allow_positive=_event_positive_allowed(ev))
        if not ok_ev:
            return False, err_ev
        runtime_ordering_events += pos_inc

    rt_dir = out_dir / "cli-runtime"
    if rt_dir.is_dir():
        rt_subdirs = sorted(d for d in rt_dir.iterdir() if d.is_dir() and (d / "events.jsonl").is_file())
        cur_ts = _cli_runtime_started_ts(rt_dir / current_cli_run_id) if current_cli_run_id else None

        for subdir in rt_subdirs:
            ev_file = subdir / "events.jsonl"
            try:
                lines = ev_file.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            parsed_lines: list[dict[str, Any]] = []
            max_ev_turn: int | None = None
            for line in lines:
                if not line.strip():
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    parsed_lines.append(ev)
                    et = _parse_optional_int(ev.get("turn"))
                    if et is not None and (max_ev_turn is None or et > max_ev_turn):
                        max_ev_turn = et

            # 判定该 cli-runtime 目录是否属于本次调用或其后续调用（旧轮/未绑定多目录/轮次矛盾不得提供正证）
            if current_cli_run_id and not state_turn_contradiction:
                is_current = (subdir.name == current_cli_run_id)
                is_subsequent = False
                if not is_current:
                    sub_order = cli_start_order.get(subdir.name)
                    sub_turn = cli_start_turn.get(subdir.name)
                    sub_ts = _cli_runtime_started_ts(subdir)
                    if cur_order is not None and sub_order is not None and sub_order > cur_order:
                        is_subsequent = True
                    elif current_turn is not None and sub_turn is not None and sub_turn > current_turn:
                        is_subsequent = True
                    elif cur_ts and sub_ts and sub_ts > cur_ts:
                        is_subsequent = True
                    elif current_turn is not None and max_ev_turn is not None and max_ev_turn > current_turn:
                        is_subsequent = True
                dir_positive = is_current or is_subsequent
            else:
                # state 与 events 均未绑定当前 cli_run_id 或存在轮次矛盾：仅核编码违规、不认任何目录作正证
                dir_positive = False

            for ev in parsed_lines:
                ev_run_id = str(ev.get("run_id") or ev.get("cli_run_id") or "").strip()
                ev_turn = _parse_optional_int(ev.get("turn"))
                ev_positive = dir_positive
                if ev_positive and ev_run_id and ev_run_id != subdir.name:
                    ev_positive = False
                if ev_positive and current_turn is not None and ev_turn is not None and ev_turn < current_turn:
                    ev_positive = False
                ok_ev, err_ev, pos_inc = _check_runtime_event(ev, allow_positive=ev_positive)
                if not ok_ev:
                    return False, err_ev
                runtime_ordering_events += pos_inc

    if native_ordering_events == 0 and runtime_ordering_events == 0:
        return False, "缺少证明编码尚未启动的原生执行或真实调用行动时序证据（普通 text/turn_end、历史调用事件或无编码文件均不能作为当前编码未启动证明）"
    return True, ""


def _verify_observation_stop_window(
    out_dir: Path | None, state: dict, facts: dict | None, *,
    current_segment: str, current_turn: int | None, payload: dict | None = None,
    early_ref: dict | None = None, require_payload_digest: bool = False,
) -> tuple[bool, str, dict[str, Any] | None]:
    """核验 `conclude --stop-kind observation_stop` 所需全部停测窗口条件：
    1) 自然静止等待态且无排队 reply / resume 或其他写入者；
    2) 观察终点 `target_closed` 已闭环，且授权窗口 `end_at`/`allow_beyond` 与实际窗口一致（含编码前时序证明）；
    3) 已存在同窗固定且完整的 checkpoint（run_id、segment、turn、awaiting_kind、closure 全字段、digest 双端必含且一致）。
    """
    if out_dir is None:
        return False, "observation_stop 缺少运行目录，无法核验同窗检查点", None
    if str(state.get("status") or "") != "awaiting_reply":
        return False, f"当前不在自然静止等待态（status={state.get('status') or '未知'}），工作中拒绝 observation_stop", None
    awaiting_kind = str(state.get("awaiting_kind") or "").strip()
    if awaiting_kind not in ("initial_checkpoint", "update_checkpoint", "story_gate"):
        return False, f"当前等待类型（{awaiting_kind or '空'}）不支持 observation_stop", None
    if _long(out_dir / REPLY_FILE).exists() or _long(out_dir / RESUME_FILE).exists():
        return False, "当前存在待取用回话或续跑请求（存在写入者/排队变更），拒绝 observation_stop", None
    disk_state = read_state(out_dir)
    if disk_state:
        if str(disk_state.get("status") or "") != "awaiting_reply":
            return False, f"磁盘运行状态已变为 {disk_state.get('status') or '未知'}，非静止等待窗，拒绝 observation_stop", None
        if str(disk_state.get("run_id") or "") != str(state.get("run_id") or ""):
            return False, "磁盘 run_id 与内存状态不一致，拒绝 observation_stop", None
        if disk_state.get("awaiting_turn") != state.get("awaiting_turn") or str(disk_state.get("awaiting_kind") or "") != awaiting_kind:
            return False, "磁盘等待窗口已漂移，拒绝 observation_stop", None
    if not isinstance(facts, dict) or not bool(facts.get("target_closed")):
        return False, "观察终点尚未到达（target_closed 为假），拒绝 observation_stop", None
    if current_turn is None or int(current_turn) < 1:
        return False, "当前回合身份缺失，拒绝 observation_stop", None

    if isinstance(early_ref, dict):
        auth_end_raw = early_ref.get("end_at")
        allow_beyond = early_ref.get("allow_beyond")
        if not isinstance(auth_end_raw, dict) or not isinstance(allow_beyond, bool):
            return False, "observation_stop 授权原件缺少有效 end_at 或布尔 allow_beyond，拒绝核窗", None
        try:
            auth_end_at = end_target.parse_end_at(auth_end_raw, where="--early-end-ref.end_at")
            actual_end_at = end_target.parse_end_at(facts.get("end_at"), where="facts.end_at")
        except end_target.EndAtError as exc:
            return False, f"observation_stop 比较获准窗口与实际窗口失败：{exc}", None
        # 先核下限：无论 allow_beyond 真假，实际配置的观察目标早于授权目标时，不能借配置的 target_closed 放行
        if _end_at_rank(actual_end_at) < _end_at_rank(auth_end_at):
            return False, (
                f"当前运行观察配置（{end_target.label(actual_end_at)}）早于原件获准目标（{end_target.label(auth_end_at)}），"
                "尚未证明授权目标已达到，拒绝 observation_stop"
            ), None
        if not allow_beyond:
            if _end_at_rank(actual_end_at) > _end_at_rank(auth_end_at):
                return False, (
                    f"实际运行终点（{end_target.label(actual_end_at)}）越过原件获准窗口（{end_target.label(auth_end_at)}）"
                    "且 allow_beyond=false，拒绝 observation_stop"
                ), None
            beyond_ev = list(facts.get("beyond_target_evidence") or [])
            if beyond_ev:
                return False, (
                    f"当前工作区已出现终点之后阶段产物（{', '.join(beyond_ev)}）且 allow_beyond=false，"
                    "拒绝 observation_stop"
                ), None
            if _end_at_rank(auth_end_at) < (4, 0):
                ok_not_started, ns_err = _verify_coding_not_started_evidence(out_dir, state, facts)
                if not ok_not_started:
                    return False, ns_err, None

    point = "update" if current_segment == "update" else "initial"
    cp_dir = out_dir / "checkpoints"
    if not _long(cp_dir / point).is_dir() or not _long(cp_dir / f"{point}.review" / "manifest.json").is_file():
        return False, f"缺少同窗固定检查点（先 checkpoint --point {point}），拒绝 observation_stop", None
    cp_check = verify_checkpoint_bundle(cp_dir, point)
    if not cp_check.get("ok"):
        return False, f"检查点原件校验失败（{'；'.join(cp_check.get('errors') or [])}），拒绝 observation_stop", None
    try:
        cp_manifest = json.loads(_long(cp_dir / f"{point}.review" / "manifest.json").read_text(encoding="utf-8"))
        cp_state = json.loads(_long(cp_dir / f"{point}.review" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"读不出检查点同窗清单或状态（{exc}），拒绝 observation_stop", None
    if not isinstance(cp_manifest, dict) or not isinstance(cp_state, dict):
        return False, "检查点评审清单或状态损坏，拒绝 observation_stop", None
    actual_run = str(state.get("run_id") or "").strip()
    if str(cp_manifest.get("run_id") or "").strip() != actual_run:
        return False, f"检查点 run_id（{cp_manifest.get('run_id')}）与当前运行（{actual_run}）不匹配", None
    if str(cp_manifest.get("segment") or "").strip() != current_segment:
        return False, f"检查点 segment（{cp_manifest.get('segment')}）与当前段（{current_segment}）不匹配", None
    try:
        if cp_manifest.get("turn") is None or int(cp_manifest["turn"]) != int(current_turn):
            return False, f"检查点回合已换轮（检查点 turn={cp_manifest.get('turn')} ≠ 当前 turn={current_turn}），拒绝 observation_stop", None
    except (TypeError, ValueError):
        return False, "检查点 turn 字段无效，拒绝 observation_stop", None
    if str(cp_state.get("awaiting_kind") or "").strip() != awaiting_kind:
        return False, f"检查点等待类型（{cp_state.get('awaiting_kind')}）与当前（{awaiting_kind}）不一致", None
    cp_closure = cp_state.get("closure")
    if not isinstance(cp_closure, dict):
        return False, "检查点缺少同窗 closure 证据，拒绝 observation_stop", None
    if (
        bool(cp_closure.get("target_closed")) != bool(facts.get("target_closed"))
        or cp_closure.get("end_at") != facts.get("end_at")
        or list(cp_closure.get("target_missing") or []) != list(facts.get("target_missing") or [])
        or cp_closure.get("blueprint_id") != facts.get("blueprint_id")
        or cp_closure.get("product_work_remaining") != facts.get("product_work_remaining")
        or cp_closure.get("product_status") != facts.get("product_status")
        or cp_closure.get("reading") != facts.get("reading")
        or list(cp_closure.get("units") or []) != list(facts.get("units") or [])
    ):
        return False, "检查点 closure（含待办/状态/阅读/单元）与当前终点事实不一致，拒绝 observation_stop", None
    live_digest = cp_check.get("tree_digest")
    live_rev_sha = cp_check.get("review_manifest_sha256")
    if not live_digest or cp_manifest.get("tree_digest") != live_digest:
        return False, "检查点正文树摘要不一致，拒绝 observation_stop", None
    if isinstance(payload, dict):
        if require_payload_digest:
            req_pt = str(payload.get("checkpoint_point") or "").strip()
            req_dig = str(payload.get("checkpoint_digest") or "").strip()
            req_rev = str(payload.get("review_manifest_sha256") or "").strip()
            if not req_pt or not req_dig or not req_rev:
                return False, "observation_stop 收工载荷缺少必填检查点标识或摘要（checkpoint_point / checkpoint_digest / review_manifest_sha256），拒绝消费", None
            if req_pt != point:
                return False, f"检查点 checkpoint_point（{req_pt}）与当前段（{point}）不一致，拒绝 observation_stop", None
            if req_dig != live_digest:
                return False, "检查点摘要在收工等待期间发生变化，拒绝 observation_stop", None
            if req_rev != live_rev_sha:
                return False, "检查点评审包摘要在收工等待期间发生变化，拒绝 observation_stop", None
        else:
            if payload.get("checkpoint_point") and str(payload["checkpoint_point"]).strip() != point:
                return False, "检查点 checkpoint_point 与当前段不一致，拒绝 observation_stop", None
            if payload.get("checkpoint_digest") and payload["checkpoint_digest"] != live_digest:
                return False, "检查点摘要在收工等待期间发生变化，拒绝 observation_stop", None
            if payload.get("review_manifest_sha256") and payload["review_manifest_sha256"] != live_rev_sha:
                return False, "检查点评审包摘要在收工等待期间发生变化，拒绝 observation_stop", None
    return True, "", {
        "point": point,
        "checkpoint_digest": live_digest,
        "review_manifest_sha256": live_rev_sha,
    }


def _conclude_allowed(state: dict, facts: dict | None, *, payload: dict | None = None,
                      early_end_ref: Any = None, current_segment: str | None = None,
                      current_turn: int | None = None, out_dir: Path | None = None,
                      reason_text: str = "", stop_kind: str = "",
                      obs_meta_out: dict[str, Any] | None = None) -> tuple[bool, str, list[str]]:
    """统一入队与全部消费出口的收工判据：先核待续更新保活（仅合法 abort_update 可解），再区分 observation_stop、早停/外部阻断与正常收工。"""
    actual_run = str(state.get("run_id") or "").strip()
    actual_seg = str(current_segment or state.get("checkpoint_stage") or "initial").strip()
    actual_turn = current_turn if current_turn is not None else (
        state.get("awaiting_turn") if state.get("status") == "awaiting_reply" else (
            state.get("current_turn") if state.get("current_turn") is not None else state.get("turns")
        )
    )
    if isinstance(payload, dict):
        expected_run = str(payload.get("run_id") or "").strip()
        if not expected_run or not actual_run or expected_run != actual_run:
            return False, f"conclude 请求缺少有效 run_id 或与当前运行不匹配（请求 {expected_run or '空'} ≠ 当前 {actual_run or '空'}）", []
        expected_seg = str(payload.get("segment") or "").strip()
        if not expected_seg or not actual_seg or expected_seg != actual_seg:
            return False, f"conclude 请求缺少有效 segment 或属于旧段（{expected_seg or '空'} ≠ 当前 {actual_seg or '空'}），拒绝跨段生效", []
        expected_turn = payload.get("turn")
        if expected_turn is None or actual_turn is None:
            return False, f"conclude 请求缺少明确回合身份（请求 turn={expected_turn}，当前 turn={actual_turn}），拒绝空回合通配", []
        try:
            if int(expected_turn) != int(actual_turn):
                return False, f"conclude 请求属于旧回合（turn {expected_turn} ≠ 当前 {actual_turn}），拒绝跨回合生效", []
        except (TypeError, ValueError):
            return False, "conclude 请求的 turn 字段无效", []
    effective_reason = str(
        payload.get("reason") if (isinstance(payload, dict) and payload.get("reason") is not None) else reason_text
    ).strip()
    early_ref = early_end_ref if early_end_ref is not None else (
        payload.get("early_end_ref") if isinstance(payload, dict) else None
    )
    req_stop_kind = str(
        stop_kind or (payload.get("stop_kind") if isinstance(payload, dict) else "") or ""
    ).strip()
    if effective_reason == "observation_stop":
        if req_stop_kind and req_stop_kind != "observation_stop":
            return False, f"conclude 原因 observation_stop 与 --stop-kind={req_stop_kind} 冲突", []
        req_stop_kind = "observation_stop"
    if req_stop_kind and req_stop_kind not in VALID_STOP_KINDS:
        return False, f"无效的停止类别 stop_kind={req_stop_kind!r}（须为 {' / '.join(VALID_STOP_KINDS)}）", []

    suite_id = _discover_suite_id_from_out_dir(out_dir, state)
    expected_suite = (suite_id or "") if out_dir is not None else None
    expected_case = str(state.get("case") or "").strip() or None

    def _validate_ref(expected_kind: str | None) -> tuple[dict | None, str | None]:
        return _validate_early_end_ref(
            str(early_ref.get("path") or ""),
            expected_sha256=str(early_ref.get("sha256") or ""),
            expected_stop_kind=expected_kind,
            expected_case=expected_case,
            expected_segment=actual_seg,
            expected_suite=expected_suite,
            expected_run_id=actual_run or None,
            expected_turn=actual_turn,
            workspace=state.get("workspace"),
        )

    pending_authorized_update = (
        state.get("awaiting_kind") == "initial_checkpoint"
        and bool(state.get("awaiting_next_segment"))
        and bool(state.get("authorize_update"))
    )
    if pending_authorized_update:
        if req_stop_kind and req_stop_kind != "abort_update":
            return False, (
                f"当前处于已授权续更的初段检查点保活等待（有后续 update 段），{req_stop_kind} 不得解除保活；"
                "请先 checkpoint/初段评审，或使用 --stop-kind abort_update 与匹配的放弃续更原件"
            ), []
        if not isinstance(early_ref, dict) or not str(early_ref.get("path") or "").strip() or not str(early_ref.get("sha256") or "").strip():
            return False, "当前处于已授权续更的初段检查点保活等待（有后续 update 段），拒绝无 abort_update 原件收工；请先 checkpoint/初段评审，或用 --stop-kind abort_update --early-end-ref 放弃续更", []
        if not effective_reason:
            return False, "使用 --stop-kind abort_update 放弃已授权续更时必须写明具体 --reason", []
        verified, err = _validate_ref("abort_update")
        if err or verified is None:
            return False, f"放弃已授权续更原件复核失败（{err}），拒绝解除保活并保持会话", []
        return True, "", list((facts or {}).get("target_missing") or [])

    if req_stop_kind == "observation_stop":
        if not isinstance(early_ref, dict) or not str(early_ref.get("path") or "").strip() or not str(early_ref.get("sha256") or "").strip():
            return False, "observation_stop 必须显式提供 --early-end-ref 授权原件（路径与 sha256），拒绝无原件停测", list((facts or {}).get("target_missing") or [])
        verified, err = _validate_ref("observation_stop")
        if err or verified is None:
            return False, f"observation_stop 授权原件复核失败（{err}），拒绝收工并保活会话", list((facts or {}).get("target_missing") or [])
        ok_obs, obs_err, obs_meta = _verify_observation_stop_window(
            out_dir, state, facts, current_segment=actual_seg, current_turn=actual_turn,
            payload=payload, early_ref=verified,
            require_payload_digest=(obs_meta_out is None and isinstance(payload, dict)),
        )
        if not ok_obs:
            return False, obs_err, list((facts or {}).get("target_missing") or [])
        if obs_meta_out is not None and isinstance(obs_meta, dict):
            obs_meta_out.update(obs_meta)
        pwr_reasons = list(((facts or {}).get("product_work_remaining") or {}).get("reasons") or [])
        preserved = list(dict.fromkeys([*(list((facts or {}).get("target_missing") or [])), *pwr_reasons]))
        return True, "", preserved

    if early_ref is not None or req_stop_kind in ("user_early_stop", "external_blocker", "abort_update"):
        if not effective_reason:
            return False, "使用 --early-end-ref 提前结束或外部阻断时必须写明具体 --reason，禁止空原因绕过校验", list((facts or {}).get("target_missing") or [])
        if not isinstance(early_ref, dict) or not str(early_ref.get("path") or "").strip() or not str(early_ref.get("sha256") or "").strip():
            return False, "提前收工缺少完整 --early-end-ref 路径与 sha256 摘要，拒绝生效", list((facts or {}).get("target_missing") or [])
        verified, err = _validate_ref(req_stop_kind or None)
        if err or verified is None:
            return False, f"提前收工原件复核失败（{err}），拒绝收工并保活会话", list((facts or {}).get("target_missing") or [])
        if verified.get("stop_kind") == "observation_stop":
            return False, "observation_stop 类别原件必须显式走 --reason observation_stop（或 --stop-kind observation_stop）并核同窗检查点", list((facts or {}).get("target_missing") or [])
        return True, "", list((facts or {}).get("target_missing") or [])

    finished, block_reasons = product_all_work_finished(facts)
    if not finished:
        return False, f"尚有产品待办、未核状态或阅读未完，拒绝正常 conclude（{'；'.join(block_reasons)}）；如按窗口停测请走 --reason observation_stop --early-end-ref <原件>", block_reasons
    return True, "", []


def pop_conclude_request(out_dir: Path, *, state: dict | None = None,
                         facts: dict | None = None, closure_fn=None,
                         current_segment: str | None = None,
                         current_turn: int | None = None) -> dict | None:
    """取走宿主的收工判定（取走即删，同 `pop_pending_reply`）。

    统一复核 run_id、segment、非空 turn、早停/observation_stop 原件实时摘要、同窗检查点与实时终点闭环；旧段/旧回合/缺身份/原件漂移/重探异常或条件失效均拒绝并保活。
    """
    path = out_dir / CONCLUDE_FILE
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(payload, dict):
        return None
    if state is not None:
        reprobe_error = None
        if callable(closure_fn):
            try:
                live_facts = closure_fn()
            except Exception as exc:  # noqa: BLE001
                reprobe_error = str(exc)
                live_facts = None
        else:
            live_facts = facts
        if reprobe_error is not None and (not payload.get("early_end_ref") or payload.get("reason") == "observation_stop" or payload.get("stop_kind") == "observation_stop"):
            path.unlink(missing_ok=True)
            state["last_conclude_rejected"] = {
                "at": now_iso(),
                "reason": f"消费收工请求时终点重探失败（{reprobe_error}），拒绝凭旧缓存收工并保活",
                "target_missing": [],
                "payload_run_id": payload.get("run_id"),
                "payload_segment": payload.get("segment"),
                "payload_turn": payload.get("turn"),
            }
            write_state(out_dir, state)
            return None
        ok, reason, missing = _conclude_allowed(
            state, live_facts, payload=payload,
            current_segment=current_segment, current_turn=current_turn,
            out_dir=out_dir,
        )
        if not ok:
            path.unlink(missing_ok=True)
            state["last_conclude_rejected"] = {
                "at": now_iso(),
                "reason": reason,
                "target_missing": missing,
                "payload_run_id": payload.get("run_id"),
                "payload_segment": payload.get("segment"),
                "payload_turn": payload.get("turn"),
            }
            write_state(out_dir, state)
            return None
        if isinstance(live_facts, dict):
            payload = {
                **payload,
                "target_closed_at_consume": bool(live_facts.get("target_closed")),
                "target_missing_at_consume": missing if payload.get("early_end_ref") else list(live_facts.get("target_missing") or []),
                **({"product_status": live_facts.get("product_status")} if live_facts.get("product_status") is not None else {}),
                **({"product_work_remaining": live_facts.get("product_work_remaining")} if live_facts.get("product_work_remaining") is not None else {}),
                **({"reprobe_error_at_consume": reprobe_error, "pending_host_check": True} if reprobe_error else {}),
            }
        elif payload.get("early_end_ref"):
            payload = {
                **payload,
                "target_missing_at_consume": missing,
                **({"reprobe_error_at_consume": reprobe_error, "pending_host_check": True} if reprobe_error else {}),
            }
        state["concluded"] = dict(payload)
    path.unlink(missing_ok=True)
    return payload


def _apply_concluded(result: dict, state: dict, concluded: dict | None = None, *, default_reason: str = "") -> None:
    """把实际消费的收工载荷（含授权摘要、轮次/段、产品待办与重探待核）同步进终态 result 与 state.json。"""
    payload = (concluded if isinstance(concluded, dict)
               else state.get("concluded") if isinstance(state.get("concluded"), dict) else {})
    reason = str(payload.get("reason") or default_reason or "")
    result["conclude_reason"] = reason
    if payload:
        result["concluded"] = dict(payload)
    for key in ("early_end_ref", "reprobe_error_at_request", "reprobe_error_at_consume",
                "pending_host_check", "target_missing_at_consume", "target_closed_at_consume",
                "observation_stop", "stop_kind", "checkpoint_point", "checkpoint_digest",
                "review_manifest_sha256", "product_work_remaining", "product_status"):
        if payload.get(key) is not None:
            result[key] = payload[key]
    if payload.get("turn") is not None:
        result["concluded_turn"] = payload["turn"]
    if payload.get("segment"):
        result["concluded_segment"] = payload["segment"]
    state.update(
        conclude_reason=reason,
        concluded=dict(payload) if payload else None,
        early_end_ref=payload.get("early_end_ref"),
        reprobe_error_at_request=payload.get("reprobe_error_at_request"),
        reprobe_error_at_consume=payload.get("reprobe_error_at_consume"),
        pending_host_check=payload.get("pending_host_check"),
        target_missing_at_consume=payload.get("target_missing_at_consume"),
        target_closed_at_consume=payload.get("target_closed_at_consume"),
        observation_stop=bool(payload.get("observation_stop")),
        stop_kind=payload.get("stop_kind"),
        checkpoint_point=payload.get("checkpoint_point"),
        checkpoint_digest=payload.get("checkpoint_digest"),
        product_work_remaining=payload.get("product_work_remaining"),
        concluded_turn=payload.get("turn"),
        concluded_segment=payload.get("segment"),
    )


#: 技术重探恢复成完成的结果：既不是宿主回话（str）也不是收工（None）。只在进程内传，不落盘、不算人答
READING_RECHECK_COMPLETE = object()
#: 阅读状态读不出时停等期间重探的间隔（秒）
READING_RECHECK_SEC = 15


def wait_for_human_reply(out_dir: Path, feed, runlog, state: dict, *,
                         turn: int, prompt: str = "", kind: str = "story_gate", recheck=None,
                         prompt_meta: dict | None = None, synthetic_notice: str | None = None,
                         closure_fn=None) -> object:
    """交互模式：停下来等宿主回话。**无限等，不设上限。**
    完整保留本轮实问正文（不截断到 4000 字）与完整性/原件引用；合成技术提示单列 `synthetic_notice`。
    """
    meta = prompt_meta or {}
    full_text = str(meta.get("text") if meta.get("text") is not None else (prompt or ""))
    complete = bool(meta.get("complete")) if "complete" in meta else bool(full_text)
    source = str(meta.get("source") or ("cli_text_events" if full_text else "unavailable"))
    state.update(status="awaiting_reply", awaiting_since=time.strftime("%Y-%m-%d %H:%M:%S"),
                 awaiting_turn=turn, awaiting_kind=kind,
                 awaiting_prompt=full_text or None,
                 awaiting_prompt_complete=complete,
                 awaiting_prompt_source=source,
                 awaiting_prompt_ref=meta.get("ref"),
                 awaiting_prompt_segments=meta.get("segments") or [],
                 awaiting_synthetic_notice=synthetic_notice)
    refresh_worker_lease(out_dir, state, force=True, event="awaiting_reply")
    feed.emit("awaiting_reply", turn=turn, prompt_complete=complete, prompt_source=source)
    runlog.event("等待回话", f"第 {turn} 轮结束，等宿主回话："
                             f"run_case.py <case> reply --text \"…\"")
    print(f"[live] awaiting reply (turn={turn}) —— "
          f"用 run_case.py <case> reply --text \"…\" 回话", file=sys.stderr, flush=True)
    waited = 0.0
    nudged = 0
    rechecked = 0
    while True:
        refresh_worker_lease(out_dir, state)
        text = pop_pending_reply(out_dir)
        if text:
            state["human_wait_sec"] = round(float(state.get("human_wait_sec") or 0.0) + waited, 1)
            state["human_wait_events"] = int(state.get("human_wait_events") or 0) + 1
            state.update(status="running", awaiting_since=None,
                         awaiting_prompt=None, awaiting_prompt_complete=None,
                         awaiting_prompt_source=None, awaiting_prompt_ref=None,
                         awaiting_prompt_segments=None, awaiting_synthetic_notice=None)
            refresh_worker_lease(out_dir, state, force=True, event="human_reply")
            feed.emit("human_reply", turn=turn, segment=str(state.get("checkpoint_stage") or "initial"),
                      text=observe.shorten(text, 300))
            runlog.event("人回话", text[:200])
            return text
        before_rejected = state.get("last_conclude_rejected")
        if pop_conclude_request(
            out_dir, state=state, facts=state.get("closure"),
            closure_fn=closure_fn, current_turn=turn,
            current_segment=str(state.get("checkpoint_stage") or "initial"),
        ) is not None:
            return None
        if state.get("last_conclude_rejected") != before_rejected:
            write_state(out_dir, state)
        if recheck is not None and waited >= READING_RECHECK_SEC * (rechecked + 1):
            rechecked += 1
            facts = recheck()
            queued = (out_dir / REPLY_FILE).exists() or (out_dir / CONCLUDE_FILE).exists()
            if not queued and facts.get("state") in ("complete", "not_applicable"):
                state.update(status="running", awaiting_since=None, awaiting_kind=None,
                             awaiting_prompt=None, awaiting_prompt_complete=None,
                             awaiting_prompt_source=None, awaiting_prompt_ref=None,
                             awaiting_prompt_segments=None, awaiting_synthetic_notice=None)
                refresh_worker_lease(out_dir, state, force=True, event="reading_recheck_complete")
                feed.emit("reading_recheck_complete", turn=turn, state=facts.get("state"))
                runlog.event("阅读状态重探", f"恢复为 {facts.get('state')}，不需要人回话")
                return READING_RECHECK_COMPLETE
            if facts.get("state") == "pending":
                recheck = None
                feed.emit("reading_recheck_pending", turn=turn)
                runlog.event("阅读状态重探", "读得出了，增强确实没做完；停止重探，照常等宿主")
        time.sleep(1.0)
        waited += 1.0
        if REPLY_NUDGE and waited >= REPLY_NUDGE * (nudged + 1):
            nudged += 1
            state["awaiting_stale_sec"] = int(waited)
            refresh_worker_lease(out_dir, state, force=True, event="awaiting_reply_stale")
            feed.emit("awaiting_reply_stale", turn=turn, waited_sec=int(waited))


def resolve_start_phase(case: dict, override: str | None = None) -> str:
    """从哪个入口起跑。缺省 `intake` = 自然语言受理，兼容 `story` 与 3.1 作者方法起点。"""
    value = str(override or case.get("start_phase") or "intake").strip()
    if value not in ("intake", "story"):
        phase_index(value)      # 校验合法性，写错当场报
    return value


def should_migrate_feature_history(start_phase: str) -> bool:
    """新受理/新 Story 链迁移同一 feature 的历史产物；阶段续跑原样保留输入。"""
    return start_phase in ("intake", "story")


def phase_before(phase: str) -> str | None:
    """前一个阶段。续跑前要校验它已闭环——在半成品上跑下游，失败了也无法归因。"""
    if phase in ("intake", "story"):
        return None
    idx = phase_index(phase)
    return "design_handoff" if idx == 0 else PHASE_ORDER[idx - 1]


def files_observed(unit_root: Path, phase: str) -> bool:
    """**诊断**：施工单位的阶段目录里看得到 reports 之外的文件。不认完成、不判复用、不决定门禁跑不跑——那些只读原生事实。"""
    root = unit_root / phase
    return root.is_dir() and any(p.name != "reports" for p in root.iterdir())


def resume_prompt(feature: str, start_phase: str, end_at: dict, units: list[str]) -> str:
    """续跑的起手指令。

    **不能复用「执行 /story init …」那句**——上游已经跑完并闭环，再说一遍
    只会让模型重跑一遍已完成的阶段，既浪费又会把已闭环的产物覆盖掉。
    """
    end = end_at.get("phase", start_phase)
    tail = f"每个施工单位一路走到 {end} 阶段闭环为止" if start_phase != end else f"每个施工单位完成 {start_phase} 阶段并闭环"
    return (
        f"需求 {feature} 已交付，它的施工单位（{'、'.join(units) or '见蓝图'}）上游阶段已完成并通过闭环判定。"
        f"现在从 **{start_phase} 阶段**继续，按该阶段 Skill 的规则产出物料并通过它自己的门禁与闭环判定，{tail}。\n\n"
        "执行要求：\n"
        "- 不要重跑已完成的上游阶段，直接读它们的产物作为输入；\n"
        "- 各确认关卡与阶段推进按你的判断取默认/推荐选项，无需逐一找我确认；\n"
        "- 不修改 story 技能本身（doc/extensions/）、不修改 framework/。\n\n"
        "结束时在最终回复中总结执行过程中遇到的规则、脚本或上下文问题。"
    )


def continuation_reply(feature: str, *, story_done: bool, facts: dict) -> str:
    """续话文案——按**卡在哪一层**分流。

    一句通用回话应付不了两种关卡。实测教训：交付门的推荐链路是「评审 → 归档」，
    驱动器回"按你推荐的选项继续"，模型照办执行了归档、宣布"全链已交付"，此后空转。

    材料关卡与需求成文要的是"按推荐走"；需求交付之后还要施工设计时，
    **要指名道姓地说出下一步**：设计准备没做完就说设计准备，某个施工单位的阶段没闭环就点名它。
    """
    kind = (facts.get("end_at") or "").split(":")[0]
    if not story_done or kind not in ("design_handoff", "phase") or facts.get("target_closed"):
        return GATE_REPLY
    open_item = end_target.first_open(facts)
    if open_item is None:
        return ("需求说明已交付，现在接着把施工设计准备做完：在已准入的蓝图上完成施工单位的设计准备，到可交开发为止。\n"
                "评审与归档不是现在要做的事。各确认关卡按你的判断取默认/推荐选项，不用再问我；每个决策照常写明依据。")
    unit, phase = open_item
    return (
        f"需求说明已交付，现在执行施工单位 {unit} 的 **{phase} 阶段**：按该阶段 Skill 的规则产出物料，"
        f"跑它自己的 harness 与 verifier，填完成回执，直到这个阶段闭环。\n"
        "评审与归档不是现在要做的事，先把阶段流水线走完。\n"
        "各确认关卡按你的判断取默认/推荐选项，不用再问我；每个决策照常写明依据。"
    )
def phase_index(phase: str) -> int:
    try:
        return PHASE_ORDER.index(phase)
    except ValueError:
        raise SystemExit(
            f"[runner] 未知阶段「{phase}」，可用：{' / '.join(PHASE_ORDER)}") from None


def resolve_end_at(case: dict, override: str | None = None) -> dict:
    """本轮终点：命令行覆盖优先，其次 Case 的 `end_at`。旧键 `end_phase` 不再认。"""
    if "end_phase" in case:
        raise SystemExit(f"[runner] Case {case.get('id')} 还写着 end_phase：终点改用 end_at: {{kind, phase?, delivery?}}（见 end_target.py）")
    try:
        if override:
            return end_target.parse_end_at(override, where="--end-at")
        if "end_at" not in case:
            raise SystemExit(f"[runner] Case {case.get('id')} 没写 end_at")
        return end_target.parse_end_at(case["end_at"], where=f"Case {case.get('id')}")
    except end_target.EndAtError as exc:
        raise SystemExit(f"[runner] {exc}") from None


def _collect_segment_initial_requests(run_dir: Path | None, segment: str) -> tuple[list[dict[str, str]], str, list[str]]:
    """只读采集本 run 本段真实发出的请求原件（禁止读取 prompts/*.txt）。"""
    if run_dir is None or not _long(run_dir).is_dir():
        return [], "source_unavailable", ["run_dir_unavailable"]
    target_seg = (segment or "initial").strip() or "initial"

    def _read_json_obj(path: Path) -> tuple[dict | None, str | None]:
        try:
            doc = json.loads(_long(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            return None, f"{path.name}_unreadable:{exc}"
        if not isinstance(doc, dict):
            return None, f"{path.name}_not_object"
        return doc, None

    def _first_cli_runtime_request() -> tuple[list[dict[str, str]], str, list[str]]:
        cr_root = _long(run_dir / "cli-runtime")
        entries: list[dict[str, Any]] = []
        read_errs: list[str] = []
        if cr_root.is_dir():
            for child in sorted(cr_root.iterdir()):
                if not child.is_dir():
                    continue
                req_path = child / "request.json"
                run_path = child / "run.json"
                req_doc, run_doc = None, None
                if _long(req_path).is_file():
                    req_doc, err = _read_json_obj(req_path)
                    if err:
                        read_errs.append(f"cli-runtime/{child.name}/{err}")
                if _long(run_path).is_file():
                    run_doc, err = _read_json_obj(run_path)
                    if err:
                        read_errs.append(f"cli-runtime/{child.name}/{err}")
                prompt_text = ""
                source_rel = ""
                if isinstance(req_doc, dict) and isinstance(req_doc.get("prompt"), str) and req_doc["prompt"].strip():
                    prompt_text = req_doc["prompt"].strip()
                    source_rel = f"cli-runtime/{child.name}/request.json"
                elif isinstance(run_doc, dict) and isinstance(run_doc.get("command"), list) and run_doc["command"]:
                    last_arg = run_doc["command"][-1]
                    if isinstance(last_arg, str) and last_arg.strip():
                        prompt_text = last_arg.strip()
                        source_rel = f"cli-runtime/{child.name}/run.json"
                if prompt_text:
                    ts = ""
                    if isinstance(run_doc, dict):
                        ts = str(run_doc.get("created_at") or run_doc.get("started_at") or "").strip()
                    entries.append({
                        "cli_run_id": child.name,
                        "source": source_rel,
                        "text": prompt_text,
                        "session_id": (req_doc.get("session_id") if isinstance(req_doc, dict) else None),
                        "sort_ts": ts,
                    })
        if entries:
            first_session_entries = [e for e in entries if not str(e.get("session_id") or "").strip()]
            pool = first_session_entries if first_session_entries else entries
            if len(pool) == 1:
                chosen = pool[0]
                return [{"source": chosen["source"], "cli_run_id": chosen["cli_run_id"], "text": chosen["text"]}], "ok", []
            if all(e["sort_ts"] for e in pool):
                ordered = sorted(pool, key=lambda e: (e["sort_ts"], e["cli_run_id"]))
                if ordered[0]["sort_ts"] < ordered[1]["sort_ts"]:
                    chosen = ordered[0]
                    return [{"source": chosen["source"], "cli_run_id": chosen["cli_run_id"], "text": chosen["text"]}], "ok", []
            return [], "unknown", ["initial_request_ambiguous"]
        root_run = run_dir / "run.json"
        if _long(root_run).is_file():
            rj, err = _read_json_obj(root_run)
            if err:
                read_errs.append(err)
            elif isinstance(rj, dict) and isinstance(rj.get("command"), list) and rj["command"]:
                last_arg = rj["command"][-1]
                if isinstance(last_arg, str) and last_arg.strip():
                    return [{"source": "run.json", "text": last_arg.strip()}], "ok", []
        if read_errs:
            return [], "unknown", read_errs
        return [], "source_unavailable", ["initial_request_source_unavailable"]

    if target_seg == "update":
        read_errs: list[str] = []
        resume_path = run_dir / RESUME_FILE
        if _long(resume_path).is_file():
            doc, err = _read_json_obj(resume_path)
            if err:
                read_errs.append(err)
            elif isinstance(doc, dict) and isinstance(doc.get("text"), str) and doc["text"].strip():
                return [{"source": RESUME_FILE, "text": doc["text"].strip()}], "ok", []
        delivery_path = run_dir / UPDATE_DELIVERY_RECORD
        if _long(delivery_path).is_file():
            doc, err = _read_json_obj(delivery_path)
            if err:
                read_errs.append(err)
            elif isinstance(doc, dict) and isinstance(doc.get("request"), str) and doc["request"].strip():
                return [{"source": UPDATE_DELIVERY_RECORD, "text": doc["request"].strip()}], "ok", []
        state_path = run_dir / "state.json"
        if _long(state_path).is_file():
            st, _ = _read_json_obj(state_path)
            if isinstance(st, dict) and str(st.get("resumed_from_initial_run_id") or "").strip():
                return _first_cli_runtime_request()
        if read_errs:
            return [], "unknown", read_errs
        return [], "source_unavailable", ["update_initial_request_source_unavailable"]

    return _first_cli_runtime_request()


def collect_segment_user_choice_evidence(case_id: str, *, run_id: str = "", segment: str = "initial",
                                         case_dir: Path | None = None,
                                         run_dir: Path | None = None) -> dict[str, Any]:
    """按同案、同 run、同段收集 `result=accepted` 的原问实答及真实发出的请求原件；
    缺段且不能唯一关联本段或无唯一初始来源时显式标未知，绝不读 `prompts/*.txt`、`last_reply_text` 或 `end_at`。"""
    target_run_id = str(run_id or "").strip()
    target_seg = str(segment or "initial").strip() or "initial"
    replies: list[dict[str, Any]] = []
    unknown_replies: list[dict[str, Any]] = []
    unknown_reasons: list[str] = []
    replies_status = "source_unavailable"
    obs_path = (case_dir / "observations.jsonl") if case_dir is not None else None
    if obs_path is not None and _long(obs_path).is_file() and target_run_id:
        try:
            raw_lines = _long(obs_path).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            replies_status = "unknown"
            unknown_reasons.append(f"observations_jsonl_unreadable:{exc}")
        else:
            replies_status = "ok"
            events: list[dict[str, Any]] = []
            for line in raw_lines:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    events.append(obj)
            seg_by_turn: dict[tuple[str, str], set[str]] = {}
            for ev in events:
                if ev.get("kind") in ("interaction", "story_gate") and ev.get("segment") and ev.get("run_id") is not None and ev.get("turn") is not None:
                    seg_by_turn.setdefault((str(ev["run_id"]), str(ev["turn"])), set()).add(str(ev["segment"]).strip())
            for ev in events:
                if ev.get("kind") != "interaction_reply" or ev.get("result") != "accepted":
                    continue
                if str(ev.get("run_id") or "") != target_run_id:
                    continue
                ev_seg = str(ev.get("segment") or "").strip()
                if not ev_seg:
                    cands = seg_by_turn.get((target_run_id, str(ev.get("turn") or "")), set())
                    if len(cands) == 1:
                        ev_seg = next(iter(cands))
                    else:
                        replies_status = "unknown"
                        unknown_replies.append({"run_id": target_run_id, "turn": ev.get("turn"), "reason": "segment_unknown"})
                        unknown_reasons.append(f"reply_segment_unknown:turn={ev.get('turn')}")
                        continue
                if ev_seg != target_seg:
                    continue
                replies.append({
                    "run_id": target_run_id,
                    "turn": ev.get("turn"),
                    "segment": ev_seg,
                    "prompt": ev.get("prompt"),
                    "text": ev.get("text"),
                    "deliver": list(ev.get("deliver") or []),
                })
    else:
        unknown_reasons.append("observations_jsonl_missing" if target_run_id else "run_id_missing")

    initial_requests, initial_status, init_reasons = _collect_segment_initial_requests(run_dir, target_seg)
    unknown_reasons.extend(init_reasons)
    evidence_status = "ok" if (replies_status == "ok" and initial_status == "ok") else "unknown"
    return {
        "case": case_id,
        "run_id": target_run_id,
        "segment": target_seg,
        "replies": replies,
        "initial_requests": initial_requests,
        "replies_status": replies_status,
        "initial_request_status": initial_status,
        "evidence_status": evidence_status,
        **({"unknown_replies": unknown_replies} if unknown_replies else {}),
        **({"unknown_reasons": unknown_reasons} if unknown_reasons else {}),
    }


def observe_target(feature: str, end_at: dict, case: dict | None, start_phase: str = "intake", *,
                   user_choice_evidence: dict | None = None, out_dir: Path | None = None,
                   before: dict | None = None) -> dict:
    """终点的原生观测（见 end_target.observe）：到没到、缺什么、逐施工单位的身份与各阶段结论。

    阶段完成读原生完成证据与执行范围，不跑会写回执的 check-receipt；无关的提交不影响结论，材料与绑定变了才失效（原生新鲜度判）。
    """
    system = os.environ.get("STORY_REQUIREMENT_SYSTEM_DIR", "").strip()
    run_id, batches = end_target.current_handoff(out_dir / "events.jsonl", feature) if out_dir else (None, [])
    assembly = None
    if out_dir and out_dir.parent.parent.name == "cases":
        boundary = out_dir.parents[2] / "workspace-boundary.json"
        if boundary.exists():
            assembly = json.loads(boundary.read_bytes()).get("framework") or {}
    return end_target.observe(REPO_ROOT, FEATURES_DIR, feature, end_at, case=case,
                              run_id=run_id, before=before, batches=batches, assembly=assembly,
                              story_build=str(CFG["gates"]["story_build"]), start_phase=start_phase,
                              system_dir=Path(system) if system else None,
                              user_choice_evidence=user_choice_evidence)


def update_round(feature: str) -> dict:
    """取该原单的实际轮次。缺证、多个变化或另一个未结轮次均不猜最近一次。"""
    folder = REPO_ROOT / FEATURES_DIR / feature / "AR/story-src/updates"
    closed, opened = [], []
    try:
        for path in sorted(folder.glob("*/record.json")):
            record = json.loads(path.read_bytes())
            key = path.parent.name
            if record.get("feature") != feature or record.get("update_id") != key:
                raise ValueError("记录与原单或轮次不符")
            if record.get("status") == "restored":
                continue
            if record.get("status") == "closed" and record.get("closed_at") and record.get("pending") == []:
                closed.append(key)
            else:
                opened.append(key)
    except (OSError, ValueError, AttributeError) as exc:
        return {"readable": False, "error": str(exc)}
    return {"readable": True, "open": opened, "closed": closed}


def wait_for_resume(out_dir: Path, feed, runlog, state: dict, *, turn: int,
                    pending: str = "", next_segment: bool = True,
                    prompt_meta: dict | None = None, closure_fn=None) -> dict | None:
    """第一段到目标之后停在这里 —— **不终止、不覆写、保住 session**。"""
    idle = ("第一段已到目标并闭环，等宿主固定快照、评测、回流，再投续跑请求" if next_segment
            else "已到目标并闭环；本段还有交付选择就回答它，没有就收工")
    meta = prompt_meta or {}
    full_text = str(meta.get("text") if meta.get("text") is not None else (pending or ""))
    complete = bool(meta.get("complete")) if "complete" in meta else True
    source = str(meta.get("source") or ("cli_text_events" if full_text else "checkpoint_idle"))
    state.update(status="awaiting_reply", checkpoint_stage="initial",
                 awaiting_since=time.strftime("%Y-%m-%d %H:%M:%S"), awaiting_turn=turn,
                 awaiting_kind="initial_checkpoint",
                 awaiting_next_segment=bool(next_segment),
                 awaiting_prompt=full_text or None,
                 awaiting_prompt_complete=complete,
                 awaiting_prompt_source=source,
                 awaiting_prompt_ref=meta.get("ref"),
                 awaiting_prompt_segments=meta.get("segments") or [],
                 awaiting_synthetic_notice=None if full_text else idle,
                 pending_question=full_text or None)
    refresh_worker_lease(out_dir, state, force=True, event="awaiting_initial_checkpoint")
    feed.emit("initial_checkpoint", turn=turn, pending_question=observe.shorten(full_text, 1200) or None)
    runlog.event("第一检查点", "到目标未终止，等宿主评完第一段")
    waited = 0
    while True:
        answer = pop_pending_reply(out_dir)
        if answer:
            runlog.event("检查点回话", answer[:200])
            feed.emit("initial_checkpoint_reply", turn=turn, text=observe.shorten(answer, 300))
            return {"reply": answer}
        request = pop_resume_request(out_dir)
        if request:
            runlog.event("续跑", request["text"][:200])
            feed.emit("resume_update", turn=turn, text=observe.shorten(request["text"], 300))
            return request
        before_rejected = state.get("last_conclude_rejected")
        if pop_conclude_request(
            out_dir, state=state, facts=state.get("closure"),
            closure_fn=closure_fn, current_turn=turn,
            current_segment=str(state.get("checkpoint_stage") or "initial"),
        ) is not None:
            return None
        if state.get("last_conclude_rejected") != before_rejected:
            write_state(out_dir, state)
        time.sleep(1)
        waited += 1
        refresh_worker_lease(out_dir, state, event="awaiting_initial_checkpoint")
        if waited % REPLY_NUDGE == 0:
            state["awaiting_stale_sec"] = waited
            refresh_worker_lease(out_dir, state, force=True, event="initial_checkpoint_stale")


def wait_at_update_checkpoint(out_dir: Path, feed, runlog, state: dict, *,
                              turn: int, why: str, closure_fn=None) -> None:
    """第二段写完之后也停在这里 —— **快照要在停着的时候取**。

    上一版这里直接 break，run 以 `finished` 收场，而 `checkpoint` 只认等待态：
    于是 TEST §4.4 第 7 步「checkpoint --point update → 后评 → conclude」
    卡在第一条命令上。停等与第一检查点同构，但**只有一个出口**：宿主 conclude。
    第二段没有第三段，续跑请求到这里不该再被接受。
    """
    state.update(status="awaiting_reply", checkpoint_stage="update",
                 awaiting_since=time.strftime("%Y-%m-%d %H:%M:%S"), awaiting_turn=turn,
                 awaiting_kind="update_checkpoint", awaiting_prompt=why)
    refresh_worker_lease(out_dir, state, force=True, event="awaiting_update_checkpoint")
    feed.emit("update_checkpoint_wait", turn=turn, why=why)
    runlog.event("第二检查点", f"{why}；等宿主固定快照、后评，再 conclude")
    waited = 0
    while True:
        before_rejected = state.get("last_conclude_rejected")
        concluded = pop_conclude_request(
            out_dir, state=state, facts=state.get("closure"),
            closure_fn=closure_fn, current_segment="update", current_turn=turn,
        )
        if concluded is not None:
            return concluded
        if state.get("last_conclude_rejected") != before_rejected:
            write_state(out_dir, state)
        time.sleep(1)
        waited += 1
        refresh_worker_lease(out_dir, state, event="awaiting_update_checkpoint")
        if waited % REPLY_NUDGE == 0:
            state["awaiting_stale_sec"] = waited
            refresh_worker_lease(out_dir, state, force=True, event="update_checkpoint_stale")

def review_closure(root: Path) -> dict:
    """一个施工单位各阶段审查闭环现在是哪一种 —— 第二检查点带给宿主，**只报事实**。

    `completed_with_prior_review` 或信号里还挂着 `semantic_not_reverified`，说明这一轮的
    审查报告没有被采纳（沿用了历史 PASS）；`report_adopted` 只在当前报告确实被采纳且通过时为 true。预跑里 auto 就停在这一步：报告写了、没同步闭环，
    模型却报了完成——不带出来的话，宿主要逐份翻 summary 才看得见。
    """
    out = {}
    for phase in PHASE_ORDER:
        path = root / phase / "reports" / "summary.json"
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8").lstrip("﻿"))
        except Exception as exc:  # noqa: BLE001
            out[phase] = {"readable": False, "why": str(exc)}
            continue
        signals = [s.get("id") if isinstance(s, dict) else s
                   for s in data.get("readiness_signals") or []]
        mode = (data.get("verifier_closure") or {}).get("mode")
        subject = data.get("verifier_subject_id")
        report = _report_result(data.get("verifier_report"))
        # report_adopted = 当前报告已被采纳且通过，判据同 phases/update.md「与闭环、修正入口的关系」第 4 步：
        # 闭环且 summary 为 PASS、零阻断；报告在盘且终态块的 subject 就是当前 subject、PASS、零阻断；
        # 没有兜底闭环方式、没挂未重审信号。缺哪一样都是 false，不从缺席的字段推定成功。
        out[phase] = {"mode": mode, "signals": signals, "subject": subject,
                      "closure_status": data.get("closure_status"), "verdict": data.get("verdict"),
                      "report": report,
                      "report_adopted": bool(subject) and not mode
                      and "semantic_not_reverified" not in signals
                      and data.get("closure_status") == "closed"
                      and data.get("verdict") == "PASS" and data.get("blocker_count") == 0
                      and report.get("valid") is True and report.get("subject") == subject
                      and report.get("verdict") == "PASS" and report.get("blocker_count") == 0}
    return out


#: 终态块与字段规则同 framework `verifier-subject.ts::parseResultBlock`：恰好一个完整块，块外文字不算。
RESULT_BLOCK = re.compile(r"<!-- maison-verifier-result:v1 -->(.*?)<!-- /maison-verifier-result:v1 -->", re.S)
SUBJECT_ID = re.compile(r"^[0-9a-f]{64}$")


def _report_result(rel: str | None) -> dict:
    """verifier 报告的终态块。不在盘、读不了、块不合协议，各自如实报，不抛异常。"""
    path = REPO_ROOT / rel if rel else None
    if path is None or not path.is_file():
        return {"present": False}
    try:
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError) as exc:
        return {"present": True, "readable": False, "why": str(exc)}
    blocks = RESULT_BLOCK.findall(text)
    if len(blocks) != 1:
        return {"present": True, "readable": True, "valid": False, "why": f"终态块 {len(blocks)} 个"}

    def field(key: str) -> str | None:
        m = re.search(rf"^\s*{key}\s*:\s*(.+?)\s*$", blocks[0], re.M)
        return m.group(1) if m else None

    subject, verdict, blockers = field("verifier_subject_id"), field("verdict"), field("blocker_count")
    valid = (bool(subject and SUBJECT_ID.match(subject)) and verdict in ("PASS", "FAIL")
             and bool(blockers and blockers.isdigit()))
    return {"present": True, "readable": True, "valid": valid, "subject": subject, "verdict": verdict,
            "blocker_count": int(blockers) if blockers and blockers.isdigit() else blockers}


def units_review_closure(facts: dict) -> dict:
    """逐施工单位的审查闭环（`review_closure`）；终点不列施工单位时为空。"""
    return {u["change_unit_id"]: review_closure(REPO_ROOT / str(u.get("feature_path") or ""))
            for u in facts.get("units") or []}


def closure_facts(feature: str, start_phase: str, end_at: dict, case: dict | None, *,
                  out_dir: Path | None = None, state: dict | None = None,
                  case_id: str | None = None,
                  user_choice_evidence: dict | None = None) -> dict:
    """本轮的闭环事实——**只报事实，不下结论**。

    「这一轮该不该结束」由宿主判断：他要同时看见「终点的原生事实齐没齐」和
    「模型嘴上说了什么」。装置把前者算清楚交出去，后者随 `awaiting_prompt` 走；
    **装置不据模型的散文改阶段、也不据它自动收工**——那又回到了机械判定。

    `beyond_target_evidence` 是诊断：终点之后的阶段目录里看得到文件（`<阶段>@<施工单位>`），不认完成。
    """
    if user_choice_evidence is None:
        st = state if isinstance(state, dict) else {}
        cid = str(case_id or st.get("case") or (case or {}).get("id") or "")
        rid = str(st.get("run_id") or (out_dir.name if out_dir is not None else "") or "")
        seg = str(st.get("checkpoint_stage") or "initial")
        user_choice_evidence = collect_segment_user_choice_evidence(
            cid, run_id=rid, segment=seg,
            case_dir=(out_dir.parent if out_dir is not None else None),
            run_dir=out_dir,
        )
    seen = observe_target(feature, end_at, case, start_phase, user_choice_evidence=user_choice_evidence,
                          out_dir=out_dir, before=(state or {}).get("acquisition_before"))
    responsible = end_target.responsible_phases(end_at, start_phase)
    later = () if end_at["kind"] == "delivery" else PHASE_ORDER
    beyond = [f"{phase}@{u['change_unit_id']}" for u in seen["units"] for phase in later
              if files_observed(REPO_ROOT / str(u.get("feature_path") or ""), phase)]
    ev_out = seen.get("user_choice_evidence") or user_choice_evidence
    pstat = seen.get("product_status")
    if not isinstance(pstat, dict):
        pstat = {"state": "unknown", "unknown": True, "error": "product_status_missing"}
    pub_state = seen.get("publish_state")
    if not isinstance(pub_state, dict):
        pub_state = {"state": "unknown", "unknown": True, "error": "publish_state_missing"}
    pwr = seen.get("product_work_remaining")
    if not isinstance(pwr, dict):
        pwr = {"known": False, "unknown": True, "has_remaining": None, "reasons": ["product_status_missing"]}
    prod_unknown = bool(seen.get("unknown")) if "unknown" in seen else (pstat.get("state") == "unknown")
    facts = {
        "end_at": end_target.label(end_at),
        "target_closed": seen["reached"],
        "engineering_completed": seen.get("engineering_completed", False),
        "maison_run_id": seen.get("run_id"),
        "framework_pin": seen.get("framework_pin"),
        # 本地阅读按产品自己的派生结果记，与业务闭环分开；读不出如实记 unknown，不当完成
        "reading": ({"state": "not_applicable", "why": "仅取件不处理旧稿"} if end_at["kind"] == "source_only"
                    else reading_facts(REPO_ROOT / FEATURES_DIR / feature,
                                       story_required=end_at["kind"] == "story" and bool(seen["reached"]))),
        "target_missing": seen["missing"],
        "blueprint_id": seen.get("blueprint_id"),
        "blueprint": seen.get("blueprint"),
        "units": seen["units"],
        **({"delivery_projection": seen["delivery_projection"]} if seen.get("delivery_projection") is not None else {}),
        **({"materials": seen["materials"]} if seen.get("materials") is not None else {}),
        **({"standalone_scope": seen["standalone_scope"]} if seen.get("standalone_scope") is not None else {}),
        **({"delivery": seen["delivery"]} if seen.get("delivery") is not None else {}),
        **({"user_choice_evidence": ev_out} if ev_out is not None else {}),
        "product_status": pstat,
        "publish_state": pub_state,
        "product_work_remaining": pwr,
        "unknown": prod_unknown,
        "available_next": list(seen.get("available_next") or []),
        "beyond_target_evidence": beyond,
        "responsible_phases": list(responsible),
    }
    return {**facts, "target_complete": target_complete(facts)}


def reading_contract(work: object) -> list[str]:
    """产品 `story-build view --mode status` 的输出合同：字段、类型与相互关系。不合的逐条列出，空表才可信。

    不适用 = story 里没有正式图且没有问题、没有待办、没有下一动作，同时算完成；已完成 = 每张正式图的增强 SVG 都验收成立；
    没完成 = 至少一处待办，且给了下一动作。缺字段、类型错、自相矛盾都不能拿来判完成或不适用。
    """
    if not isinstance(work, dict):
        return ["输出不是 JSON 对象"]
    bad = [f"{key} 缺失或不是 {kind.__name__}" for key, kind in
           (("applicable", bool), ("complete", bool), ("items", list), ("problems", list))
           if not isinstance(work.get(key), kind)]
    nxt = work.get("next")
    if nxt is not None and not (isinstance(nxt, str) and nxt.strip()):
        bad.append("next 不是非空文字或 null")
    if bad:
        return bad
    items, problems = work["items"], work["problems"]
    for i, it in enumerate(items):
        if not (isinstance(it, dict) and all(isinstance(it.get(k), str) and it[k] for k in ("id", "state"))
                and isinstance(it.get("reason"), str)):
            bad.append(f"items 第 {i + 1} 项缺 id、state 或 reason")
        elif it["state"] != "ready" and not it["reason"].strip():
            bad.append(f"图 {it['id']} 没就绪却没写原因")
    if not all(isinstance(x, str) and x.strip() for x in problems):
        bad.append("problems 有空条目或不是文字")
    if bad:
        return bad
    todo = bool(problems or any(it["state"] != "ready" for it in items))
    if not work["applicable"]:
        bad += ["说不适用却列了待办"] * todo + ["说不适用却又说没完成"] * (not work["complete"]) + ["说不适用却给了下一动作"] * bool(nxt)
    elif work["complete"]:
        bad += ["说已完成却还有待办"] * todo + ["说已完成却给了下一动作"] * bool(nxt)
    else:
        bad += ["说没完成却没有任何待办"] * (not todo) + ["没完成却没给下一动作"] * (not nxt)
    return bad


def reading_facts(feature_root: Path, *, story_required: bool = False) -> dict:
    """产品 `story-build view --mode status`（只读）给的本地阅读结果，逐图原因、结构问题与下一动作原样保留。

    `state`：complete / not_applicable / pending / unknown。本轮还没到成文、没有 story 才不适用；业务已收口而
    story 不在（`story_required`）、子命令起不来、退出码非 0、输出不合 `reading_contract` 都是 unknown。
    """
    if not (feature_root / "AR" / "story.md").is_file():
        return ({"state": "unknown", "error": "业务已收口却没有 AR/story.md，本地阅读判不了"} if story_required
                else {"state": "not_applicable", "why": "还没有 AR/story.md（本轮还没到成文）"})
    cli = REPO_ROOT / (CFG.get("gates", {}).get("story_build") or "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs")
    try:
        proc = subprocess.run(["node", str(cli), "view", "--status", "--json", "--feature", feature_root.name,
                               "--project-root", str(REPO_ROOT)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"state": "unknown", "error": f"本地阅读状态读不出（{exc}）"}
    try:
        work = json.loads(proc.stdout) if proc.returncode == 0 else None
    except ValueError:
        work = None
    if work is None:
        said = (proc.stderr or proc.stdout).strip()[:400]
        return {"state": "unknown", "error": f"本地阅读状态读不出（退出码 {proc.returncode}：{said or '没有输出'}）"}
    bad = reading_contract(work)
    if bad:
        return {"state": "unknown", "error": f"本地阅读状态不合产品输出合同：{'；'.join(bad)}"}
    state = "not_applicable" if not work["applicable"] else "complete" if work["complete"] else "pending"
    return {"state": state, **{k: work[k] for k in ("items", "problems")}, "next": work.get("next")}


def reading_turn(feature: str, story_required: bool, seen: dict, result: dict, *,
                 interactive: bool, can_continue: bool, ask) -> str | None:
    """业务收口这一刻本地阅读的去向：返回同一段的续话；None 表示这一段不再为阅读续话。

    - 完成或不适用、会话续不了：None（阅读按事实记，没完成就是未完成）；
    - 自动用例里产品给了可执行的下一动作，且这份待办与上次转交时不同（第一次，或之后有了可见变化）：原样转交；
    - 其余（交互用例、状态读不出、转交后没有可见变化）都交宿主：`ask(原因)` 带着模型原话停等，
      宿主回话就用它续；宿主收工就是结束这次运行——记进既有的 `stop_reason=host_concluded`，返回 None，
      调用方据它走收工出口，不再进检查点（那道收工已被这次停等消费，检查点等不到第二次）。
    """
    reading = reading_facts(REPO_ROOT / FEATURES_DIR / feature, story_required=story_required)
    result["reading"] = reading
    if reading["state"] in ("complete", "not_applicable") or not can_continue:
        return None
    key = json.dumps(reading, sort_keys=True, ensure_ascii=False)
    if reading["state"] == "pending" and not interactive and key != seen.get("forwarded"):
        seen["forwarded"] = key
        return f"业务阶段已收口，本地阅读还没完成：{reading['next']}"
    why = (f"本地阅读状态判不了：{reading['error']}" if reading["state"] == "unknown"
           else f"本地阅读还没完成，{'上次转交下一动作之后没有可见变化' if key == seen.get('forwarded') else '交宿主决定'}：{reading['next']}")

    def recheck() -> dict:
        seen["rechecked"] = reading_facts(REPO_ROOT / FEATURES_DIR / feature, story_required=story_required)
        return seen["rechecked"]

    # 读不出是技术故障：停等期间装置自己重探，恢复了不需要人回一句假话
    reply = ask(why, recheck=recheck if reading["state"] == "unknown" else None)
    if reply is READING_RECHECK_COMPLETE:
        result["reading"] = seen["rechecked"]
        return None
    if reply is None:
        result.update(reading_handoff="host_concluded", stop_reason="host_concluded",
                      conclude_reason="本地阅读停等期间宿主收工")
    return reply


def target_complete(closure: dict) -> bool:
    """本轮任务目标成没成：业务阶段闭环，且本地阅读完成或不适用。读不出的阅读状态不算完成。"""
    return bool(closure.get("target_closed")) and (closure.get("reading") or {}).get("state") in ("complete", "not_applicable")


def publish_closure(out_dir: Path, state: dict, feature: str,
                    start_phase: str, end_at: dict, case: dict | None) -> dict:
    """把闭环事实刷进 state，让 poll 期间的宿主看得到（此前只在终态算一次）。"""
    facts = closure_facts(feature, start_phase, end_at, case,
                          out_dir=out_dir, state=state, case_id=str(state.get("case") or ""))
    state["closure"] = facts
    refresh_worker_lease(out_dir, state)
    return facts


#: 一次运行为什么停在这里 → 记成什么终态、退出码是几。
#:
#: 上一版把「模型真没做完」「没人回话超时」「CLI 没回 session id」统统记成
#: `target_not_reached`，事后完全分不出来——而其中两种压根不是被测对象的账。
#: 退出码表达的是「**这次运行有没有装置或 CLI 层面的失败**」：宿主判定收工是
#: 正常收场（0），哪怕目标没闭环——目标闭没闭环由 `target_reached` 与
#: `target_missing` 单独说，评测看那两个。
TERMINAL_BY_STOP_REASON = {
    "target_reached": ("finished", 0),
    # 双检查点单的正常终点：第二段的 update 收口了。与 target_reached 一样算跑完——
    # 它不是「没到目标」，是到了目标又做完了第二段。
    "update_checkpoint": ("finished", 0),
    "cli_cannot_continue": ("cli_failed", 1),
    "no_session_id": ("cli_session_lost", 2),
    # 第一段到目标却没有 session：续不了同一次对话。**单独一个名字**，
    # 不混进 no_session_id——那一条说的是从头就没拿到，这一条是第一段跑完才发现。
    "cli_session_lost": ("cli_session_lost", 2),
}


def terminal_status_for(execution_status: str, stop_reason: str | None,
                        reached: bool) -> tuple[str, int]:
    """终态与退出码的唯一出处——纯函数，好打表。"""
    if stop_reason == "host_concluded":
        return ("finished", 0) if reached else ("concluded_by_host", 0)
    if stop_reason in TERMINAL_BY_STOP_REASON:
        status, code = TERMINAL_BY_STOP_REASON[stop_reason]
        if stop_reason == "target_reached" and not reached:
            return "target_not_reached", 1
        return status, code
    if execution_status != "finished":
        return execution_status, 1
    return ("finished", 0) if reached else ("target_not_reached", 1)
def expected_gate_names(start_phase: str, facts: dict) -> tuple[str, ...]:
    """由起点与终点观测正向派生 gate：story 终点有需求检查门，每个施工单位的每个负责方法一个 harness。"""
    names: list[str] = []
    if str(facts.get("end_at") or "").startswith("story") and CFG.get("gates", {}).get("story_build"):
        names.append("story_build_check")
    names.extend(f"harness_{phase}@{u['change_unit_id']}" for u in facts.get("units") or []
                 for phase in facts.get("responsible_phases") or [])
    if start_phase not in ("intake", "story"):
        names.append("upstream_fingerprint")
    return tuple(names)


def compute_upstream_fingerprint(feature: str, start_phase: str, units: list[dict]) -> dict[str, Any] | None:
    """只指纹化续跑所依赖的上游产物（需求目录的来源件与各施工单位起点之前的阶段），不把本轮新增下游文件算进漂移。"""
    if start_phase in ("intake", "story"):
        return None
    start_idx = phase_index(start_phase)
    features_root = REPO_ROOT / FEATURES_DIR
    requirement = features_root / feature
    roots = [requirement / name for name in ("AR", "RR", "SR", "inbox", "ux-reference")]
    for unit in units:
        unit_root = REPO_ROOT / str(unit.get("feature_path") or "")
        roots.extend(unit_root / p for p in PHASE_ORDER[:start_idx])
    digest = hashlib.sha256()
    files = 0
    for base in roots:
        if base.is_file():
            candidates = [base]
        elif base.is_dir():
            candidates = [p for p in base.rglob("*") if p.is_file()]
        else:
            continue
        for path in sorted(candidates, key=lambda p: p.as_posix()):
            rel = path.relative_to(features_root).as_posix()
            digest.update(rel.encode("utf-8"))
            digest.update(b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
            files += 1
    return {"algo": "sha256", "digest": digest.hexdigest(), "file_count": files,
            "roots": [p.relative_to(features_root).as_posix() for p in roots]}
def build_phase_results(feature: str, start_phase: str, gates: dict[str, str],
                        facts: dict) -> dict[str, dict[str, Any]]:
    """每个结果一份记录：需求交付（story 起跑时）与每个施工单位的每个负责阶段（`<阶段>@<施工单位>`）。"""
    output: dict[str, dict[str, Any]] = {}
    if str(facts.get("end_at", "")).startswith("story:"):
        registered = (facts.get("delivery") or {}).get("ok") is True
        output["story"] = {
            "phase": "story", "applicable": True,
            "execution_status": "completed" if registered else "not_reached",
            "closure_status": "not_applicable", "closure_missing": [],
            "review": None,
            "gates": {name: gates[name] for name in ("story_build_check",) if name in gates},
        }
    for unit in facts.get("units") or []:
        unit_root = REPO_ROOT / str(unit.get("feature_path") or "")
        reviews = review_closure(unit_root)
        for phase, row in (unit.get("phases") or {}).items():
            key = f"{phase}@{unit['change_unit_id']}"
            native = row.get("native") or {}
            executed = native.get("kind") in ("author", "tool") and row["state"] == "closed"
            output[key] = {
                "phase": phase, "change_unit_id": unit["change_unit_id"], "feature_id": unit["feature_id"],
                "applicable": True,
                "execution_status": ("completed" if executed else row["state"] if row["state"] != "open" else "not_reached"),
                # closed = 原生完成证据收口且通过；reused = 义务由原生承接证据满足；not_applicable / not_in_scope；open = 还没到
                "closure_status": row["state"],
                "closure_missing": row["missing"],
                # 执行到终点、formal closure 与本轮审查报告是否被采纳是三件事，分开报
                "review": reviews.get(phase),
                "gates": {f"harness_{key}": gates[f"harness_{key}"]} if f"harness_{key}" in gates else {},
            }
    return output


def publish_phase_results(out_dir: Path,
                          phase_results: dict[str, dict[str, Any]]) -> dict[str, str]:
    """每轮每阶段只发布一次；相同内容可重入，不允许后续 stop 改写。"""
    published: dict[str, str] = {}
    for phase, payload in phase_results.items():
        path = out_dir / "phase-results" / f"{phase.replace('@', '--')}.json"
        encoded = json.dumps(payload, ensure_ascii=False, indent=2)
        if path.is_file():
            existing = json.loads(path.read_text(encoding="utf-8"))
            if existing != payload:
                raise RuntimeError(f"阶段结果已发布，拒绝覆盖: {path}")
        else:
            _atomic_write(path, encoded)
        published[phase] = str(path.relative_to(out_dir))
    return published
def _rmtree_force(path: Path) -> None:
    """删审计目录时先摘只读位再重试。

    审计目录是 harness 自己的产物，清得掉是前提。但 opencode 会在里面建一个 git 快照库，
    而 git 的 object 文件在 Windows 上是**只读**的——`rmtree` 一碰就 PermissionError，
    于是同一用例的第二次 `start` 必然失败，还会被报成「上一轮 CLI/worker 未回收」，
    把人引去查根本不存在的残留进程。只读位是文件属性，不是占用，摘掉即可。
    """
    def clear_readonly(func, target, _exc):
        os.chmod(target, 0o600)
        func(target)

    shutil.rmtree(path, onexc=clear_readonly)


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if sys.platform == "win32":
        # tasklist 在受限桌面会返回 Access denied，即使 worker 仍活着；
        # 交互回复和停止不能把这种诊断失败误判成 worker 已退出。
        access = 0x1000 | 0x0400  # QUERY_LIMITED_INFORMATION | QUERY_INFORMATION
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(access, False, int(pid))
        if handle:
            exit_code = ctypes.c_ulong()
            try:
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        try:
            os.kill(int(pid), 0)
            return True
        except PermissionError:
            return True
        except (OSError, ProcessLookupError):
            return False
    try:
        os.kill(pid, 0)
    except (OSError, ProcessLookupError):
        return False
    return True


def _terminate_process_tree(pid: int | None, *, force: bool) -> str:
    """向 worker 的整个进程组发终止信号，返回可审计的动作说明。"""
    if not pid or not _pid_alive(pid):
        return "already_exited"
    if sys.platform == "win32":
        command = ["taskkill", "/PID", str(pid), "/T"]
        if force:
            command.append("/F")
        completed = subprocess.run(command, capture_output=True, text=True, errors="replace")
        if completed.returncode != 0 and _pid_alive(pid):
            raise RuntimeError((completed.stderr or completed.stdout or "taskkill 失败").strip())
        return "force_killed" if force else "terminated"
    process_group = os.getpgid(int(pid))
    os.killpg(process_group, signal.SIGKILL if force else signal.SIGTERM)
    return "force_killed" if force else "terminated"


def _atomic_write(path: Path, text: str) -> None:
    """原子发布：绝不原地覆盖；Windows 共享冲突做有限次短重试。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.tmp"
    for attempt in range(5):
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.2)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


def write_state(out_dir: Path, state: dict) -> None:
    state = dict(state)
    state["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _atomic_write(out_dir / "state.json", json.dumps(state, ensure_ascii=False, indent=2))


def read_state(out_dir: Path) -> dict:
    path = out_dir / "state.json"
    for attempt in range(4):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, json.JSONDecodeError):
            if attempt == 3:
                return {}
            time.sleep(0.15)
    return {}


def _clock_text(epoch: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch))


def refresh_worker_lease(out_dir: Path, state: dict, *, force: bool = False,
                         event: str | None = None, phase: str | None = None,
                         now: float | None = None) -> bool:
    """由 worker 续租；控制端只读租约，不替 worker 制造“仍活着”的假象。"""
    current = time.time() if now is None else float(now)
    if event:
        state["last_event"] = {"name": event, "at": _clock_text(current)}
    if phase:
        # `phase` 是**驱动器要去哪**，不是**模型到了哪**：只作意图留痕。阶段状态一律由
        # derive_phase_state 从流程契约与原生终点观测推出——目标、runner 提示、准备执行 gate、
        # 模型口头宣告都不算数（它们曾让没有任何 plan 产物的 Case 被报成到达 plan）。
        state["phase_intent"] = {"phase": phase, "event": event, "at": _clock_text(current)}
    state.update(derive_phase_state(REPO_ROOT, str(state.get("feature") or ""), state,
                                    observed_at=_clock_text(current)))
    previous = float(state.get("heartbeat_epoch") or 0)
    due = force or current - previous >= HEARTBEAT_INTERVAL_SEC
    if due:
        state.update(
            heartbeat_at=_clock_text(current),
            heartbeat_epoch=current,
            lease_expires_at=_clock_text(current + WORKER_LEASE_SEC),
            lease_expires_epoch=current + WORKER_LEASE_SEC,
        )
    if due or event or phase:
        write_state(out_dir, state)
        return True
    return False


def reconcile_worker_state(out_dir: Path, state: dict | None = None, *,
                           now: float | None = None, reap_cli: bool = True) -> dict:
    """把“死 worker + 过期租约”收敛成明确终态，并尽力回收残留 CLI run。"""
    current = time.time() if now is None else float(now)
    state = dict(state or read_state(out_dir))
    status = state.get("status")
    if not state or status in TERMINAL_STATUS or status not in ACTIVE_STATUS:
        return state
    # stopping 是控制端正在收敛的短暂状态；由 cmd_stop 发布 stopped/stop_failed，
    # 不能被并发 status/poll 抢先改写为 worker_lost。
    if status == "stopping" or _pid_alive(state.get("pid")):
        return state
    lease_expires = float(state.get("lease_expires_epoch") or 0)
    if current < lease_expires:
        return state

    state.update(
        status="worker_lost",
        execution_status="worker_lost",
        worker_lost_at=_clock_text(current),
        finished_at=_clock_text(current),
        previous_status=status,
        recovery_advice=(
            "worker 已退出且租约过期；先检查 worker.log/last_event。重新执行 start 会先回收"
            "残留 CLI run，再从用例声明的 start_phase 起跑。"
        ),
    )
    write_state(out_dir, state)

    run_id = state.get("cli_run_id")
    if reap_cli and run_id:
        try:
            CliClient(runtime_root=out_dir / "cli-runtime").stop(str(run_id), force=True)
            state["orphan_cleanup"] = "cli_run_stopped"
        except Exception as exc:  # noqa: BLE001 - 丢失 worker 后必须留下残留事实
            state["orphan_cleanup"] = "failed"
            state["orphan_cleanup_error"] = str(exc)
            state["residual_cli_run_id"] = run_id
        write_state(out_dir, state)
    state = settle_terminal_source(out_dir, state)
    if state.get("case") and state.get("run_id"):
        run_layout.publish_latest(
            OUT_ROOT, str(state["case"]), str(state["run_id"]), str(state["status"]))
    return state


def _load_case_definition(case_id: str) -> tuple[dict, Path, str]:
    case = yaml.safe_load(
        (HERE.parent / "cases" / case_id / "case.yaml").read_text(encoding="utf-8"))
    expected = Path(CFG["output"]["dir"])
    if not expected.is_absolute():
        expected = HOST_ROOT / expected
    expected = expected.resolve()
    if OUT_ROOT.resolve() != expected:
        raise SystemExit(f"[runner] 拒绝使用非标准输出目录: {OUT_ROOT.resolve()}")
    try:
        control = run_layout.control_dir(expected, case_id)
    except ValueError as exc:
        raise SystemExit(f"[runner] {exc}") from exc
    return case, control, str(case["ar"])


def _load_case(case_id: str, run_id: str | None = None) -> tuple[dict, Path, str]:
    """Load the case and resolve its explicit/active/latest immutable run."""
    case, _, feature = _load_case_definition(case_id)
    try:
        out_dir, _ = run_layout.resolve_run(OUT_ROOT, case_id, run_id)
    except (ValueError, FileNotFoundError) as exc:
        raise SystemExit(f"[runner] {exc}") from exc
    return case, out_dir, feature


def tool_output_root(workspace: Path | None = None) -> Path:
    """模型子进程的临时目录 / 工具输出溢出根：**当次 Case 工作区内**的独立目录。

    不放在宿主 `output/story/<suite>/.../cli-tmp`：那是 Case 边界之外，被测模型读自己的
    溢出输出就会越出 Case（TV02）。也不放在工作区顶层的 `output/`（工作区边界把它当维护
    目录拒绝），用点目录 `.tool-output/`，随工作区一起创建、随工作区丢弃，不新增通用日志仓。
    `workspace` 缺省是被测工程根（多 Case 编排传进来的隔离工作区）。
    """
    root = Path(workspace or REPO_ROOT).resolve()
    target = (root / TOOL_OUTPUT_DIR).resolve()
    if target.parent != root:
        raise SystemExit(f"[runner] 工具输出目录越出 Case 工作区: {target}（工作区 {root}）")
    return target


PRIVATE_TMP_DIR = ".tmp"
RUNTIME_CACHE_DIR = "runtime-cache"


def case_tmp_root(workspace: Path | None = None) -> Path:
    """模型子进程的独立临时目录：`<workspace>/.tmp`（与 `.tool-output` 分离，防逃往系统 Temp）。"""
    root = Path(workspace or REPO_ROOT).resolve()
    target = (root / PRIVATE_TMP_DIR).resolve()
    if target.parent != root:
        raise SystemExit(f"[runner] 私有临时目录越出 Case 工作区: {target}（工作区 {root}）")
    return target


def case_runtime_cache_root(out_dir: Path, workspace: Path | None = None) -> Path:
    """单 Case 独占、位于工作区外的易变编译/运行缓存目录（与业务稿写域快照隔离）。

    - 隔离中性工作区（`<temp>/<8hex>/wallet`）落在同一 Case 独占父目录 `<temp>/<8hex>/runtime-cache`，
      不进工作区（不触发 Maison wholeProject 写域比较），不与兄弟 Case 共享，也不回落到共享系统 TEMP，
      随该 Case 中性父目录一同回收。
    - 非隔离或自定义临时父目录退到 `<out_dir>/runtime-cache`，仍为本轮独占且在工作区外。
    """
    if workspace is not None:
        ws = Path(workspace).resolve()
        temp_root = Path(tempfile.gettempdir()).resolve()
        if ws.parent != temp_root and ws.parent.is_relative_to(temp_root):
            candidate = (ws.parent / RUNTIME_CACHE_DIR).resolve()
            if not candidate.is_relative_to(ws):
                return candidate
        fallback = (Path(out_dir).resolve() / RUNTIME_CACHE_DIR).resolve()
        if fallback.is_relative_to(ws):
            raise SystemExit(f"[runner] 编译运行缓存落在工作区内，无法隔离写域: {fallback}（工作区 {ws}）")
        return fallback
    return (Path(out_dir).resolve() / RUNTIME_CACHE_DIR).resolve()


def _merge_java_tool_options(existing: str, java_tmp: Path) -> str:
    """沿已有 JAVA_TOOL_OPTIONS 附加 JVM 易变缓存隔离项：禁用工作区 TMP 内 hsperfdata，并将 java.io.tmpdir 指向工作区外。"""
    parts = [tok for tok in existing.split() if tok]
    if not any(tok.startswith("-XX:-UsePerfData") or tok.startswith("-XX:+UsePerfData") for tok in parts):
        parts.append("-XX:-UsePerfData")
    if not any(tok.startswith("-Djava.io.tmpdir=") for tok in parts):
        tmp_text = str(java_tmp)
        parts.append(f'-Djava.io.tmpdir="{tmp_text}"' if " " in tmp_text else f"-Djava.io.tmpdir={tmp_text}")
    return " ".join(parts)


def _exclude_tool_output_from_case_git(workspace: Path) -> None:
    """把工具输出与私有临时目录写进 Case 自己的 `.git/info/exclude`，模型的 `git status` 不被污染。

    只动本次 Case 隔离仓库的本地排除文件，不碰消费工程的 `.gitignore`；没有 `.git`（单测/
    非 Git 工作区）时跳过。重复调用幂等。
    """
    exclude = workspace / ".git" / "info" / "exclude"
    if not exclude.parent.is_dir():
        return
    entries = (f"{TOOL_OUTPUT_DIR}/", f"{PRIVATE_TMP_DIR}/")
    try:
        text = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
        lines = text.splitlines()
        missing = [e for e in entries if e not in lines]
        if not missing:
            return
        exclude.write_text("\n".join([*lines, *missing]) + "\n", encoding="utf-8")
    except OSError:
        # 排除项写不进只影响模型看到的未跟踪文件，不影响运输边界；照常起跑。
        return


def _grant_private_tmp_ownership_rights(private_tmp: Path) -> None:
    """给私有 tmp 加当前用户可继承的完全控制项，让沙箱能为其中的临时目录改属主。

    DSH 的 windows-acl 沙箱在 TMP 下 mkdtemp 后要把新目录的属主改为随机 SID，这需要目录
    ACL 带 WRITE_OWNER。只授 Modify 的目录链上继承进来的 ACL 会使每次 temp grant 都失败、
    失败后的清理也失败（2026-10-27 首个 dsh suite 实测）；对只授 Modify 的链，逐目录补对象级
    ACE 也救不了动态 mkdtemp 子目录。这里只新增当前用户的一条可继承 Allow 项，不改其它项、
    不改属主；icacls 失败仅告警，沙箱仍按 fail-closed 在 CLI 层报错，不静默降级。
    """
    if sys.platform != "win32":
        return
    proc = subprocess.run(
        ["icacls", str(private_tmp), "/grant", f"{getpass.getuser()}:(OI)(CI)F"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        print(f"[runner] 警告：私有 tmp 的可继承权限授予失败（{private_tmp}）：{detail}")


INHERITED_GIT_ENV_VARS = frozenset({
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
})


def _clean_git_env() -> dict[str, str]:
    """在项目 harness 入口剥离外层继承的 Git 环境变量，避免 Case CLI 或内部子进程误落到外层仓库。"""
    return {k: v for k, v in os.environ.items() if k.upper() not in INHERITED_GIT_ENV_VARS}


def strip_inherited_git_env() -> None:
    """清理当前 Case 进程继承的外层 Git 环境变量（不修改中央 tools/cli/runner.py）。"""
    for key in list(os.environ):
        if key.upper() in INHERITED_GIT_ENV_VARS:
            os.environ.pop(key, None)


def build_cli_env(out_dir: Path, cli_name: str | None = None, model: str | None = None,
                  limit: dict | None = None, *, workspace: Path | None = None) -> dict[str, str]:
    """为被测 CLI 建立每轮独立的可写运行目录。

    OpenCode 1.18 在 Windows 会把已存在的 XDG 子目录当作 mkdir 失败；将 config/data
    放入本轮刚创建的审计目录，可避免触碰用户目录并保留其只读 provider 配置作为 custom config。
    配置组给了 `limit` 时，经 OPENCODE_CONFIG_CONTENT 把这个模型的上限交给 OpenCode，按层合并后压过用户配置里的同一项。
    其他 CLI 不受影响。

    **模型子进程的 TMP/TEMP 是 Case 工作区内的 `.tool-output/`（`tool_output_root`）**：
    历史数据物理隔离，且模型读自己被打断/溢出的工具输出仍在自己的 Case 边界内（TV02）。
    宿主侧结果、答案卷与跨 Case 原件仍在本轮 `out_dir` 与各 Case 的系统快照里，不跟着进来。
    """
    env = {str(k): str(v) for k, v in (CFG.get("cli", {}).get("env", {}) or {}).items()}
    # Explicit in production; the fallback keeps this small helper directly
    # testable without constructing a full request.
    cli_name = cli_name or str(CFG.get("cli", {}).get("name")
                               or CLI_CONFIGURATIONS[0]["name"])
    # 模型自己的临时目录按 Case 隔离：实测被测模型在共享的 %TEMP%/opencode 里翻到了
    # 历史轮次的会话数据（story-ar90006-docx、handoff-story），还据此推断流程走法；
    # 指向工作区外时，它读自己的溢出输出也会越出 Case。这里落在当次工作区内。
    if workspace is not None:
        private_tmp = case_tmp_root(workspace)
        tool_output_root(workspace).mkdir(parents=True, exist_ok=True)
        _exclude_tool_output_from_case_git(Path(workspace).resolve())
    else:
        # 直接跑 run_case（调试用）没有隔离工作区：退到本轮结果目录，不写 demo 发布基线。
        private_tmp = (out_dir / "tool-output").resolve()
    private_tmp.mkdir(parents=True, exist_ok=True)
    _grant_private_tmp_ownership_rights(private_tmp)
    env["TMP"] = env["TEMP"] = str(private_tmp)
    runtime_cache = case_runtime_cache_root(out_dir, workspace=workspace)
    java_tmp = runtime_cache / "java-tmp"
    node_cache = runtime_cache / "node-compile-cache"
    v8_cache = runtime_cache / "v8-compile-cache"
    ts_node_cache = runtime_cache / "ts-node-cache"
    for d in (runtime_cache, java_tmp, node_cache, v8_cache, ts_node_cache):
        d.mkdir(parents=True, exist_ok=True)
    _grant_private_tmp_ownership_rights(runtime_cache)
    existing_java_opts = env.get("JAVA_TOOL_OPTIONS") or os.environ.get("JAVA_TOOL_OPTIONS") or ""
    env["JAVA_TOOL_OPTIONS"] = _merge_java_tool_options(existing_java_opts, java_tmp)
    env["NODE_COMPILE_CACHE"] = str(node_cache)
    env["V8_COMPILE_CACHE_CACHE_DIR"] = str(v8_cache)
    env["TS_NODE_CACHE_DIRECTORY"] = str(ts_node_cache)
    if cli_name != "opencode":
        return env
    env["XDG_CONFIG_HOME"] = str(out_dir / "opencode-xdg-config")
    env["XDG_DATA_HOME"] = str(out_dir / "opencode-xdg-data")
    env["XDG_CACHE_HOME"] = str(out_dir / "opencode-xdg-cache")
    env["XDG_STATE_HOME"] = str(out_dir / "opencode-xdg-state")
    configured = os.environ.get("OPENCODE_CONFIG")
    provider_config = Path(configured) if configured else Path.home() / ".config" / "opencode" / "opencode.jsonc"
    # 不在 harness 进程预读用户配置（既会越权也会暴露内容）；仅把路径交给 OpenCode 子进程。
    env["OPENCODE_CONFIG"] = str(provider_config)
    if limit and model and "/" in model:
        provider, model_id = model.split("/", 1)
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps({"provider": {provider: {"models": {model_id: {"limit": limit}}}}})
    return env


PHASE_SLOT = Path("framework") / "harness" / "state" / ".current-phase.json"


def snapshot_phase_slot() -> str | None:
    """快照 framework 的全局阶段槽（运行前）。

    那是 framework 的**全局单槽**，观测者会话与被测模型共用：被测模型跑 /spec 会写它，
    观测者会话的 Stop hook 会读它、盖上观测者自己的 session_id，于是把被测模型的阶段
    误判成观测者的未闭环阶段并反复拦截。framework 是只读 vendored 目录，改不了那个 hook，
    只能由 harness 善后——运行前快照、终态还原。

    TEST.md 承诺了这个机制，但驱动器里一直没有实现；实测被拦过一次才发现。
    """
    slot = REPO_ROOT / PHASE_SLOT
    return slot.read_text(encoding="utf-8") if slot.is_file() else None


def restore_phase_slot(snapshot: str | None) -> str:
    """终态还原阶段槽。**只在终态做**——运行中删掉会破坏被测模型自己的流程。"""
    slot = REPO_ROOT / PHASE_SLOT
    if snapshot is None:
        if slot.is_file():
            slot.unlink()
            return "removed"
        return "absent"
    if slot.is_file() and slot.read_text(encoding="utf-8") == snapshot:
        return "unchanged"
    slot.parent.mkdir(parents=True, exist_ok=True)
    slot.write_text(snapshot, encoding="utf-8")
    return "restored"


def migrate_feature_history(feature: str, start_phase: str, out_dir: Path,
                            run_id: str | None = None) -> dict[str, Any]:
    """新链起跑前把同一 feature 的旧产物移到本次运行的 `<out_dir>/feature-history/`，并返回可审计记录。"""
    if not should_migrate_feature_history(start_phase):
        return {"status": "not_new_chain", "action": "none", "feature": feature}
    root = (REPO_ROOT / FEATURES_DIR).resolve()
    if root == REPO_ROOT or not root.is_relative_to(REPO_ROOT):
        raise SystemExit(f"[runner] 非法产物根，拒绝迁移: {root}")
    if root.name in {"", "doc", "src", "framework"}:
        raise SystemExit(f"[runner] 产物根指向了非产物目录，拒绝迁移: {root}")
    source = root / feature
    if source.resolve().parent != root:
        raise SystemExit(f"[runner] feature 越出产物根，拒绝迁移: {feature}")

    backup_root = (Path(out_dir) / FEATURE_HISTORY_DIR).resolve()
    if backup_root.is_relative_to(root):
        raise SystemExit(f"[runner] 历史备份落进了产物根，拒绝迁移: {backup_root}")
    if not source.exists():
        return {
            "status": "no_existing_feature", "action": "none", "feature": feature,
            "source": str(source), "backup_root": str(backup_root),
        }
    if not source.is_dir() or source.is_symlink():
        raise SystemExit(f"[runner] feature 历史不是普通目录，拒绝迁移: {source}")

    backup_root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime(FEATURE_HISTORY_TIMESTAMP_FORMAT)
    target = backup_root / f"{feature}-{stamp}"
    if target.exists():
        suffix = ''.join(ch for ch in str(run_id or '') if ch.isalnum() or ch in {'-', '_'})
        target = backup_root / f"{feature}-{stamp}-{suffix or '2'}"
        counter = 2
        while target.exists():
            counter += 1
            target = backup_root / f"{feature}-{stamp}-{suffix or 'run'}-{counter}"
    if target.resolve().parent != backup_root:
        raise SystemExit(f"[runner] 历史目标越出备份根，拒绝迁移: {target}")
    shutil.move(str(source), str(target))
    return {
        "status": "moved", "action": "move", "feature": feature,
        "source": str(source), "target": str(target), "moved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


SOURCE_TRANSACTION_DIR = "source-transaction"


def source_transaction_root(out_dir: Path) -> Path:
    configured = os.environ.get("STORY_SOURCE_TRANSACTION_ROOT", "").strip()
    if configured:
        return Path(configured).resolve()
    return out_dir / SOURCE_TRANSACTION_DIR


def interval_contains_coding(start_phase: str, end_at: dict) -> bool:
    return "coding" in end_target.responsible_phases(end_at, start_phase)


def _git_bytes(args: list[str], *, input_bytes: bytes | None = None,
               check: bool = True) -> subprocess.CompletedProcess:
    completed = subprocess.run(
        ["git", "-c", "safe.directory=*", *args], cwd=str(REPO_ROOT), input=input_bytes,
        capture_output=True, text=False)
    if check and completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or b"").decode("utf-8", "replace").strip()
        raise RuntimeError(f"git {' '.join(args)} 失败: {detail}")
    return completed


def _nul_paths(payload: bytes) -> list[str]:
    return [part.decode("utf-8", "surrogateescape")
            for part in payload.split(b"\0") if part]


def _source_roots() -> list[str]:
    roots = [name for name in SOURCE_DIRS if (REPO_ROOT / name).is_dir()]
    if not roots:
        raise RuntimeError("SOURCE_DIRS 中没有存在的源码目录")
    return roots


def _source_target(rel: str, roots: list[str]) -> Path:
    candidate = (REPO_ROOT / rel).resolve()
    allowed = [(REPO_ROOT / root).resolve() for root in roots]
    if not any(candidate == root or candidate.is_relative_to(root) for root in allowed):
        raise RuntimeError(f"源码事务路径越界: {rel}")
    return candidate


def _tracked_source_paths(roots: list[str]) -> list[str]:
    index_paths = _nul_paths(_git_bytes(["ls-files", "-z", "--", *roots]).stdout)
    head = _git_bytes(["ls-tree", "-r", "--name-only", "-z", "HEAD", "--", *roots]).stdout
    return sorted(set(index_paths) | set(_nul_paths(head)))


def _untracked_source_paths(roots: list[str]) -> list[str]:
    payload = _git_bytes(
        ["ls-files", "-z", "--others", "--exclude-standard", "--", *roots]).stdout
    return sorted(set(_nul_paths(payload)))


def _remove_source_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)


def _snapshot_file(path: Path, destination: Path) -> dict[str, Any]:
    if path.is_symlink():
        return {"kind": "symlink", "target": os.readlink(path)}
    if path.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        return {"kind": "file", "size": path.stat().st_size}
    return {"kind": "absent"}


def _restore_snapshot_item(record: dict[str, Any], snapshot_root: Path,
                           roots: list[str]) -> None:
    rel = str(record["path"])
    target = _source_target(rel, roots)
    kind = record["kind"]
    if kind == "absent":
        _remove_source_path(target)
        return
    _remove_source_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if kind == "symlink":
        os.symlink(str(record["target"]), target)
    elif kind == "file":
        shutil.copy2(snapshot_root / rel, target)
    else:
        raise RuntimeError(f"未知快照类型: {kind}")


def source_state_fingerprint(roots: list[str] | None = None) -> dict[str, Any]:
    """Fingerprint Git-visible source state, including index and exact file bytes."""
    roots = roots or _source_roots()
    tracked = _tracked_source_paths(roots)
    untracked = _untracked_source_paths(roots)
    status = _git_bytes(
        ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--", *roots]).stdout
    cached = _git_bytes(["diff", "--binary", "--cached", "HEAD", "--", *roots]).stdout
    digest = hashlib.sha256()
    digest.update(status)
    digest.update(b"\0INDEX\0")
    digest.update(cached)
    file_count = 0
    for rel in sorted(set(tracked) | set(untracked)):
        target = _source_target(rel, roots)
        digest.update(b"\0PATH\0" + rel.encode("utf-8", "surrogateescape"))
        if target.is_symlink():
            digest.update(b"\0LINK\0" + os.readlink(target).encode("utf-8", "surrogateescape"))
        elif target.is_file():
            digest.update(b"\0FILE\0" + hashlib.sha256(target.read_bytes()).digest())
        else:
            digest.update(b"\0ABSENT\0")
        file_count += 1
    return {
        "algo": "sha256",
        "digest": digest.hexdigest(),
        "file_count": file_count,
        "tracked_count": len(tracked),
        "untracked_count": len(untracked),
        "status_sha256": hashlib.sha256(status).hexdigest(),
        "index_sha256": hashlib.sha256(cached).hexdigest(),
    }


def _write_source_manifest(tx_root: Path, payload: dict[str, Any]) -> None:
    _atomic_write(tx_root / "manifest.json", json.dumps(payload, ensure_ascii=False, indent=2))


def begin_source_transaction(out_dir: Path) -> dict[str, Any]:
    """Snapshot the user's source state, then expose a clean HEAD baseline to Coding."""
    roots = _source_roots()
    tx_root = source_transaction_root(out_dir)
    if tx_root.exists():
        raise RuntimeError(f"源码事务目录已存在，拒绝覆盖: {tx_root}")
    tracked = _tracked_source_paths(roots)
    untracked = _untracked_source_paths(roots)
    tracked_records = []
    untracked_records = []
    for rel in tracked:
        record = {"path": rel, **_snapshot_file(
            _source_target(rel, roots), tx_root / "pre-run" / "tracked" / rel)}
        tracked_records.append(record)
    for rel in untracked:
        record = {"path": rel, **_snapshot_file(
            _source_target(rel, roots), tx_root / "pre-run" / "untracked" / rel)}
        untracked_records.append(record)
    index_patch = _git_bytes(["diff", "--binary", "--cached", "HEAD", "--", *roots]).stdout
    (tx_root / "pre-run").mkdir(parents=True, exist_ok=True)
    (tx_root / "pre-run" / "index.patch").write_bytes(index_patch)
    manifest = {
        "schema_version": 1,
        "status": "snapshotted",
        "source_dirs": roots,
        "pre_fingerprint": source_state_fingerprint(roots),
        "tracked": tracked_records,
        "untracked": untracked_records,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    _write_source_manifest(tx_root, manifest)
    try:
        _git_bytes(["restore", "--source=HEAD", "--staged", "--worktree", "--", *roots])
        for rel in _untracked_source_paths(roots):
            _remove_source_path(_source_target(rel, roots))
        baseline_status = _git_bytes(
            ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--", *roots]).stdout
        if baseline_status:
            raise RuntimeError("建立清洁源码基线后 Git 状态仍非空")
        manifest["status"] = "baseline_ready"
        manifest["baseline_fingerprint"] = source_state_fingerprint(roots)
        _write_source_manifest(tx_root, manifest)
        return manifest
    except Exception:
        # 基线创建也是事务的一部分；中途失败不能把用户改动留在半恢复态。
        restore_source_transaction(out_dir, archive=False)
        raise


def archive_source_evidence(out_dir: Path) -> dict[str, Any]:
    """Freeze Coding/Review's real diff before the source transaction is restored."""
    tx_root = source_transaction_root(out_dir)
    evidence_root = tx_root / "evidence"
    evidence_file = evidence_root / "evidence.json"
    if evidence_file.is_file():
        return json.loads(evidence_file.read_text(encoding="utf-8"))
    manifest = json.loads((tx_root / "manifest.json").read_text(encoding="utf-8"))
    roots = list(manifest["source_dirs"])
    evidence_root.mkdir(parents=True, exist_ok=True)
    status = _git_bytes(
        ["status", "--short", "--untracked-files=all", "--", *roots]).stdout
    patch = _git_bytes(["diff", "--binary", "HEAD", "--", *roots]).stdout
    name_status = _git_bytes(["diff", "--name-status", "HEAD", "--", *roots]).stdout
    (evidence_root / "source-status.txt").write_bytes(status)
    (evidence_root / "source-change.patch").write_bytes(patch)
    (evidence_root / "source-name-status.txt").write_bytes(name_status)
    changed = _nul_paths(_git_bytes(["diff", "--name-only", "-z", "HEAD", "--", *roots]).stdout)
    untracked = _untracked_source_paths(roots)
    copied = []
    for rel in sorted(set(changed) | set(untracked)):
        source = _source_target(rel, roots)
        if not source.is_file():
            continue
        destination = evidence_root / "files" / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        copied.append(rel)
    evidence = {
        "schema_version": 1,
        "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "baseline_fingerprint": manifest.get("baseline_fingerprint"),
        "changed_fingerprint": source_state_fingerprint(roots),
        "changed_paths": sorted(set(changed) | set(untracked)),
        "copied_paths": copied,
        "patch": "evidence/source-change.patch",
        "status": "evidence/source-status.txt",
        "name_status": "evidence/source-name-status.txt",
        "phase_artifacts": ["artifact/coding", "artifact/review"],
    }
    _atomic_write(evidence_file, json.dumps(evidence, ensure_ascii=False, indent=2))
    return evidence


def restore_source_transaction(out_dir: Path, *, archive: bool = True) -> dict[str, Any]:
    """Restore the exact pre-run index/worktree state; safe to call more than once."""
    tx_root = source_transaction_root(out_dir)
    manifest_path = tx_root / "manifest.json"
    if not manifest_path.is_file():
        return {"status": "not_applicable"}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    roots = list(manifest["source_dirs"])
    restore_path = tx_root / "restore.json"
    if restore_path.is_file():
        previous = json.loads(restore_path.read_text(encoding="utf-8"))
        if previous.get("status") == "restored":
            current = source_state_fingerprint(roots)
            if current.get("digest") == manifest["pre_fingerprint"]["digest"]:
                return previous
    evidence = None
    errors: list[str] = []
    try:
        if archive:
            evidence = archive_source_evidence(out_dir)
        for rel in _untracked_source_paths(roots):
            _remove_source_path(_source_target(rel, roots))
        _git_bytes(["restore", "--source=HEAD", "--staged", "--worktree", "--", *roots])
        index_patch = (tx_root / "pre-run" / "index.patch").read_bytes()
        if index_patch:
            _git_bytes(["apply", "--cached", "--whitespace=nowarn", "-"],
                       input_bytes=index_patch)
        for record in manifest["tracked"]:
            _restore_snapshot_item(record, tx_root / "pre-run" / "tracked", roots)
        for record in manifest["untracked"]:
            _restore_snapshot_item(record, tx_root / "pre-run" / "untracked", roots)
        restored = source_state_fingerprint(roots)
        if restored["digest"] != manifest["pre_fingerprint"]["digest"]:
            raise RuntimeError(
                f"恢复指纹不一致: {restored['digest'][:16]} != "
                f"{manifest['pre_fingerprint']['digest'][:16]}")
        result = {
            "status": "restored",
            "restored_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "pre_fingerprint": manifest["pre_fingerprint"],
            "restored_fingerprint": restored,
            "evidence": evidence,
        }
    except Exception as exc:  # noqa: BLE001 - 恢复失败必须变成可审计终态
        errors.append(f"{type(exc).__name__}: {exc}")
        result = {
            "status": "source_restore_failed",
            "failed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "errors": errors,
            "snapshot": "pre-run/",
            "recovery": (
                f"保留 {tx_root} 的 manifest/index.patch/文件快照；"
                "停止后续测试，核对快照后人工恢复 SOURCE_DIRS。"
            ),
        }
    _atomic_write(restore_path, json.dumps(result, ensure_ascii=False, indent=2))
    return result


def finalize_source_transaction(out_dir: Path, *, archive: bool = True,
                                max_attempts: int = 2) -> dict[str, Any]:
    """单一终态收口：完成证据归档与恢复，瞬时失败在发布终态前重试。"""
    if max_attempts < 1:
        raise ValueError("max_attempts 必须大于 0")
    attempts = []
    final: dict[str, Any] = {"status": "not_applicable"}
    for number in range(1, max_attempts + 1):
        final = restore_source_transaction(out_dir, archive=archive)
        attempts.append({
            "attempt": number,
            "status": final.get("status"),
            "errors": final.get("errors", []),
        })
        if final.get("status") in {"restored", "not_applicable"}:
            break
    return {**final, "attempts": attempts}


def settle_terminal_source(out_dir: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Restore a persisted source transaction after worker loss or an external stop."""
    if not (source_transaction_root(out_dir) / "manifest.json").is_file():
        return state
    restored = finalize_source_transaction(out_dir)
    state["source_transaction"] = {"required": True, "restore": restored}
    if restored.get("status") != "restored":
        state.update(status="source_restore_failed",
                     execution_status="source_restore_failed",
                     exit_code=2)
    write_state(out_dir, state)
    return state


def seed_case_workspace(case_id: str, feature: str) -> list[str]:
    """把用例自带的工作区材料铺进 feature 目录（历史迁移之后、被测 CLI 起跑之前）。

    有些输入不来自需求系统，而是人手工放进工作区的——PRD 未归档时人工补录的文档就是。
    这类材料必须由 harness 在**每次新链迁移之后**重新铺一次：历史产物先整体移出代码仓，
    本轮夹具再按原字节进入新的 feature 目录，起点清晰且可跨轮比较。

    不变量：`cases/<case-id>/workspace/` 子树 = 被测 CLI 起跑时 feature 目录的全部内容。
    没有这个目录的用例即从空目录起跑（既有用例的行为不变）。
    """
    src = HERE.parent / "cases" / case_id / "workspace"
    dest_root = (REPO_ROOT / FEATURES_DIR / feature).resolve()
    seeded = []
    if src.is_dir():
        for path in sorted(src.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(src)
            dest = (dest_root / rel).resolve()
            if not dest.is_relative_to(dest_root):      # 用例目录里的越界软链
                raise SystemExit(f"[runner] 用例材料越界，拒绝铺设: {rel}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
            seeded.append(rel.as_posix())
    # 声明为 `deliver: start` 的补料属于「人手上本来就有、起跑前已经放好」那一类，
    # 与 workspace 材料同时到位；其余的等模型开口要（`reply --deliver`）。
    for name in start_delivered_supplements(case_id):
        seeded.extend(f"inbox/{n}" for n in
                      deliver_supplements(case_id, feature, [name]))
    return seeded


def start_delivered_supplements(case_id: str) -> list[str]:
    """case.yaml 里声明为起跑时就投放的补料。"""
    path = HERE.parent / "cases" / case_id / "case.yaml"
    if not path.is_file():
        return []
    case = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [str(item["file"]).strip()
            for item in (case.get("supplements") or [])
            if isinstance(item, dict) and str(item.get("file") or "").strip()
            and str(item.get("deliver") or "on_request").strip() == "start"]


def _run_logged_gate(command: list[str], *, cwd: Path, log_path: Path,
                     shell: bool = False) -> tuple[subprocess.CompletedProcess | None, dict[str, Any]]:
    """统一记录 gate 的命令、输出、耗时和启动异常；不重试，不抹掉偶发。"""
    started = time.time()
    try:
        completed = subprocess.run(
            command, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
            errors="replace", shell=shell)
    except Exception as exc:  # noqa: BLE001 - 异常本身就是本轮门禁证据
        elapsed = time.time() - started
        log_path.write_text(f"gate launch exception: {type(exc).__name__}: {exc}\n", encoding="utf-8")
        return None, {
            "command": command,
            "cwd": str(cwd),
            "returncode": None,
            "elapsed_sec": round(elapsed, 3),
            "log": str(log_path),
            "exception": {"type": type(exc).__name__, "message": str(exc)},
        }
    log_path.write_text((completed.stdout or "") + (completed.stderr or ""), encoding="utf-8")
    return completed, _gate_diagnosis(
        completed, command=command, cwd=cwd, elapsed_sec=time.time() - started,
        log_path=log_path)


def _gate_diagnosis(cp: subprocess.CompletedProcess, *, command: list[str] | None = None,
                    cwd: Path | None = None, elapsed_sec: float = 0,
                    log_path: Path | None = None) -> dict:
    """门禁的执行事实：判定之外，还要留下「它是怎么退出的」。

    实测遇到过一次 fail 而日志 0 字节：产物没变、手工复跑稳定通过，
    但当时的退出码与 stderr 都没记，无从判断是产物问题还是执行本身出了岔。
    这里只记录不重试——重试会把偶发抹掉，下次照样无据可查。
    """
    return {
        "command": command or cp.args,
        "cwd": str(cwd or REPO_ROOT),
        "returncode": cp.returncode,
        "elapsed_sec": round(elapsed_sec, 3),
        "log": str(log_path) if log_path else None,
        "stdout_len": len(cp.stdout or ""),
        "stderr_len": len(cp.stderr or ""),
        "stdout_tail": (cp.stdout or "")[-2000:],
        "stderr_tail": (cp.stderr or "")[-2000:],
    }


def _story_build_verdict(r: subprocess.CompletedProcess | None) -> str | None:
    """只认本版结构检查结果，命令失败或回件矛盾不计成内容结论。"""
    if r is None:
        return None
    try:
        data = json.loads(r.stdout)
    except (ValueError, TypeError):
        return None
    if isinstance(data,dict) and isinstance(data.get("structure_ok"),bool) and data["structure_ok"] is data.get("ok"):
        if r.returncode == 0 and data["structure_ok"] and not data.get("problems"):
            return "pass"
        if r.returncode == 1 and not data["structure_ok"] and data.get("problems"):
            return "fail"
    return None


def _story_gate_inputs(feature: str) -> str | None:
    """story 门禁读到的全部输入的摘要——**任何一样变了，旧结论就不能再用**。

    检查器按 `framework.config.json` 的 `paths` 找扩展与需求目录，所以配置本身、门禁配置、入口文件、
    配置解析出的扩展目录、需求目录与它关联的蓝图工作区都在内。只哈希 story.md 不够：交付门还读侧车、
    蓝图与审查结论；少算一样，旧 PASS 就会被当成新的。
    """
    config_path = REPO_ROOT / "framework.config.json"
    try:
        config_bytes = config_path.read_bytes() if config_path.is_file() else b""
        paths = (json.loads(config_bytes or b"{}").get("paths") or {})
    except (OSError, ValueError):
        return None
    ext_rel = str(paths.get("extension_dir") or "doc/extensions").strip() or "doc/extensions"
    parts = [hashlib.sha256(config_bytes).hexdigest()[:16],
             hashlib.sha256(json.dumps(CFG["gates"], sort_keys=True).encode("utf-8")).hexdigest()[:16]]
    try:
        rel = CFG["gates"].get("story_build")
        entry = REPO_ROOT / rel if rel else None
        parts.append(hashlib.sha256(entry.read_bytes()).hexdigest()[:16]
                     if entry and entry.is_file() else "absent")
        ext = REPO_ROOT / ext_rel
        parts.append(_tree_digest(ext) if ext.is_dir() else "absent")
        parts.append(_tree_digest(REPO_ROOT / FEATURES_DIR / feature))
    except OSError:
        return None
    return ":".join(parts)


def _run_story_gates(feature: str, out_dir: Path, feed=None) -> dict[str, str]:
    """需求交付门（`story-cli check`，只读）。绿 ≠ 语义达标。

    阶段续跑不调用本函数，因而不会重复解释既有 Story。

    **没跑成的门禁不写进结果**：它只在诊断里记原因与原始输出，终态由缺席门禁的现有语义
    （`harness_incomplete`，装置这边的账）表达——不把机器问题记成被测产物的内容失败。

    **同一份输入只跑一次**：第二检查点等待之前已经跑过、之后输入一字未变，收工时直接用那次的结果，
    不再起进程（收工时机器状态常常已经变了）。输入有任何变化就重跑，旧结论不沿用。
    """
    diagnostics_path = out_dir / "gate_diagnostics.json"
    inputs = _story_gate_inputs(feature)
    try:
        cached = json.loads(diagnostics_path.read_text(encoding="utf-8")).get("story_gates_cache")
    except (OSError, ValueError):
        cached = None
    if inputs and isinstance(cached, dict) and cached.get("inputs") == inputs:
        gates = dict(cached.get("gates") or {})
        diagnostics = dict(cached.get("diagnostics") or {})
        diagnostics["story_gates_cache"] = {**cached, "reused_at": now_iso()}
        _write_gate_diagnostics(diagnostics_path, diagnostics, feed)
        return gates

    gates: dict[str, str] = {}
    diagnostics: dict[str, Any] = {}
    story_build = CFG["gates"].get("story_build")
    if story_build:
        build_command = ["node", str(REPO_ROOT / story_build), "check", "--json", "--feature", feature,
                         "--project-root", str(REPO_ROOT)]
        build_log = out_dir / "gate_story_build.log"
        r3, build_diagnosis = _run_logged_gate(
            build_command, cwd=REPO_ROOT, log_path=build_log)
        diagnostics["story_build_check"] = build_diagnosis
        verdict = _story_build_verdict(r3)
        if verdict:
            gates["story_build_check"] = verdict
        else:
            build_diagnosis["status"] = "not_run"
            build_diagnosis["reason"] = ("既不是「通过」也不是它自己的诊断（退出码不是 0/1、没有输出或启动异常）："
                                         "检查没跑成，不是内容不通过")
    # 拿到结论才缓存：没跑成的那次不是业务结论，下一次调用要重查——
    # 缓存了它，环境恢复之后也永远是「没跑成」。
    wanted = {"story_build_check"} if story_build else set()
    if inputs and wanted <= set(gates):
        diagnostics["story_gates_cache"] = {
            "inputs": inputs, "run": out_dir.name, "at": now_iso(),
            "gates": gates, "diagnostics": {k: v for k, v in diagnostics.items()
                                            if k != "story_gates_cache"}}
    _write_gate_diagnostics(diagnostics_path, diagnostics, feed)
    return gates


def _write_gate_diagnostics(path: Path, diagnostics: dict[str, Any], feed=None) -> None:
    """写不进去要让宿主看得见：打到 worker 的 stderr（进 worker.log），有事件流就再发一条。

    缓存因此没落盘，下次照常重查，不伪造「已检查」。
    """
    try:
        path.write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"[runner] {path.name} 写不进去（{exc}）：门禁诊断与缓存没落盘，下次重查",
              file=sys.stderr, flush=True)
        if feed is not None:
            feed.emit("gate_diagnostics_write_failed", error=str(exc))


def run_gates(feature: str, out_dir: Path, facts: dict, *,
              start_phase: str = "intake",
              upstream_fingerprint: dict[str, Any] | None = None, feed=None) -> dict[str, str]:
    """只运行本轮适用的 gate（需求交付门 + 每个施工单位的每个负责阶段），并统一发布可追溯诊断。"""
    gates: dict[str, str] = {}
    diagnostics: dict[str, Any] = {}
    diagnostics_path = out_dir / "gate_diagnostics.json"

    # 观察采用该次结构检查和受管工作单元结果，不重复签发或为纯取件另跑成文检查。
    if "story_build_check" in expected_gate_names(start_phase, facts):
        delivery = facts.get("delivery") or {}
        if "ok" in delivery:
            gates["story_build_check"] = "pass" if delivery["ok"] else "fail"
        diagnostics["story_build_check"] = delivery
    for unit in facts.get("units") or []:
        for method in facts.get("responsible_phases") or []:
            name = f"harness_{method}@{unit['change_unit_id']}"
            row = (unit.get("phases") or {}).get(method) or {}
            observed = (row.get("native") or {}).get("kind") in ("author", "tool")
            gates[name] = ("pass" if row.get("state") == "closed" else "fail") if observed else "skipped"
            diagnostics[name] = row or {"status": "未观察到该方法的签发或执行"}

    if start_phase not in ("intake", "story"):
        current = compute_upstream_fingerprint(feature, start_phase, facts.get("units") or [])
        unchanged = bool(upstream_fingerprint and current
                         and upstream_fingerprint.get("digest") == current.get("digest"))
        gates["upstream_fingerprint"] = "pass" if unchanged else "fail"
        diagnostics["upstream_fingerprint"] = {
            "before": upstream_fingerprint,
            "after": current,
            "reason": "上游产物未漂移" if unchanged else "续跑期间上游产物发生变化",
        }

    diagnostics_path.write_text(
        json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding="utf-8")
    return gates


# ---------------------------------------------------------------------------


def foreground(case_id: str, *, prepared: bool, run_id: str | None = None,
               cli_config_id: str | None = None,
               start_phase_override: str | None = None,
               end_at_override: str | None = None,
               resume_update_from_initial: bool = False,
               authorize_update: bool = False) -> int:
    if run_id:
        case, out_dir, feature = _load_case(case_id, run_id)
        resolved_run_id = run_id
    elif prepared:
        case, out_dir, feature = _load_case(case_id)
        pointer = run_layout.read_pointer(OUT_ROOT, case_id, "active")
        resolved_run_id = str(pointer["run_id"]) if pointer else out_dir.name
    else:
        case, _, feature = _load_case_definition(case_id)
        active = run_layout.read_pointer(OUT_ROOT, case_id, "active")
        if active:
            raise SystemExit(
                f"[runner] 用例 {case_id} 已有活动运行 {active['run_id']}，先 stop 再启动")
        out_dir, resolved_run_id = run_layout.create_run(OUT_ROOT, case_id)
        prepared = True
    # 终点只认 end_at（命令行 --end-at 覆盖）；start_phase 缺省 intake。
    end_at = resolve_end_at(case, end_at_override)
    # **不配就是普通单终点**。配了 `after_initial: update` 才走双检查点——到目标不终止，等宿主评完第一段再续第二段。
    after_initial = str(case.get("after_initial") or "").strip()
    start_phase = resolve_start_phase(case, start_phase_override)
    if start_phase not in ("intake", "story"):
        if end_at["kind"] != "delivery":
            raise SystemExit(f"[runner] 从阶段 {start_phase} 续跑只配 delivery 终点，本轮终点是 {end_target.label(end_at)}")
        try:
            end_target.responsible_phases(end_at, start_phase)
        except end_target.EndAtError as exc:
            raise SystemExit(f"[runner] {exc}") from None
    # 阶段之间还有 phase.next_step / plan.ok_to_code 这类编号确认；自动模式沿用同一条
    # 回话即可（它说的是「按你推荐的选项继续」，对关卡与阶段推进同样成立），
    # 但要在报告里显式记下这轮有多少次是驱动器替人应答的。
    gate_reply = GATE_REPLY
    interactive = is_interactive(case)
    # 单次 run 的硬上限按目标阶段放宽：coding 要写码 + 逐文件 lint，90 分钟不够。
    out_dir.mkdir(parents=True, exist_ok=True)

    cli_config = select_cli(CLI_CONFIGURATIONS, cli_config_id)
    # 上一轮没被取走的回话属于上一轮：留着会在本轮第一个关卡被当成人的回答用掉。
    (out_dir / REPLY_FILE).unlink(missing_ok=True)
    feed = observe.LiveFeed(out_dir / "live.jsonl")
    runlog = observe.RunLog(out_dir / "runlog.md")
    req_sys_dir = os.environ.get("STORY_REQUIREMENT_SYSTEM_DIR", "").strip() or None
    state = {"case": case_id, "run_id": resolved_run_id,
             "feature": feature, "pid": os.getpid(), "status": "running",
             "workspace": str(REPO_ROOT),
             "requirement_system_dir": req_sys_dir,
             "started_at": now_iso(), "cli_run_id": None,
             "interactive": interactive, "requested_start_phase": start_phase,
             "requested_end_at": end_target.label(end_at),
             "after_initial": after_initial or None,
             "authorize_update": bool(authorize_update or resume_update_from_initial),
             "checkpoint_stage": "initial" if after_initial else None,
             "cli_config_id": cli_config["id"]}
    refresh_worker_lease(out_dir, state, force=True, event="run_start",
                         phase=start_phase)
    feed.emit("run_start", case=case_id, feature=feature, interactive=interactive)

    result: dict[str, Any] = {"case": case_id, "run_id": resolved_run_id, "feature": feature,
                              "start": state["started_at"], "status": "running",
                              "execution_status": "running",
                              "cli_config": cli_config}
    # 正式多 Case 的模型临时目录在本 Case 工作区内；直接跑 run_case（调试用，不用于正式测试）
    # 没有隔离工作区，退到本轮结果目录，避免往 demo（发布基线）里写运行态。
    isolated_workspace = os.environ.get("STORY_ISOLATED_WORKSPACE", "").strip() == "1"
    model_tool_output = (tool_output_root(REPO_ROOT) if isolated_workspace
                         else (out_dir / "tool-output").resolve())
    result["tool_output"] = {"root": str(model_tool_output),
                             "workspace_relative": TOOL_OUTPUT_DIR if isolated_workspace else None,
                             "scope": "case_workspace" if isolated_workspace else "host_run_dir_debug"}
    state["tool_output"] = result["tool_output"]
    feed.emit("tool_output_dir", **result["tool_output"])
    # 全局阶段槽是观测者与被测模型共用的单槽：运行前快照，终态还原。
    # 不还原的话，被测模型（或本驱动器的门禁调用）留下的阶段会拦住观测者会话的 Stop hook。
    phase_slot_snapshot = snapshot_phase_slot()
    phase_slot_restored = False
    result["end_at"] = end_target.label(end_at)
    result["start_phase"] = start_phase
    resume_initial_doc: dict[str, Any] | None = None
    resume_session_id = ""
    if resume_update_from_initial:
        if not authorize_update:
            raise SystemExit("[runner] --resume-update-from-initial 缺少 --authorize-update 授权")
        rp = out_dir / RESUME_FILE
        if not rp.is_file():
            raise SystemExit(f"[runner] --resume-update-from-initial 缺少 {RESUME_FILE}: {rp}")
        try:
            resume_initial_doc = json.loads(rp.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SystemExit(f"[runner] 读取 {RESUME_FILE} 失败: {exc}") from None
        resume_session_id = str(resume_initial_doc.get("session_id") or "").strip()
        expected_ws = str(resume_initial_doc.get("workspace") or "").strip()
        if resume_initial_doc.get("mode") != "session_resume" or not resume_session_id:
            raise SystemExit("[runner] 续更要求有效的 session_resume 标识与原 session_id，禁止退回新建独立会话")
        if expected_ws and Path(expected_ws).resolve() != REPO_ROOT.resolve():
            raise SystemExit(f"[runner] 续更工作区身份不匹配：期望 {expected_ws}，当前 {REPO_ROOT}")
        if not (REPO_ROOT / FEATURES_DIR / feature).is_dir():
            raise SystemExit(f"[runner] 续更工作区缺少原需求现场目录：{REPO_ROOT / FEATURES_DIR / feature}")
        rp.unlink(missing_ok=True)
        entry = update_round(feature)
        state.update(
            checkpoint_stage="update",
            authorize_update=True,
            cli_session_id=resume_session_id,
            update_entry_rounds=entry.get("closed"),
            resumed_from_initial_run_id=resume_initial_doc.get("source_run_id"),
            resumed_at=now_iso(),
        )
        refresh_worker_lease(out_dir, state, force=True, event="resume_update_session", phase=start_phase)
        feed.emit("resume_update_session",
                  source_run_id=resume_initial_doc.get("source_run_id"),
                  session_id=resume_session_id,
                  initial_digest=resume_initial_doc.get("initial_digest"),
                  text=observe.shorten(str(resume_initial_doc.get("text") or ""), 300))
        runlog.event("会话续更", f"复用原 session {resume_session_id} 与原工作区从初段进入 update 段")
    elif end_at["kind"] == "source_only":
        # 取件可以在已有单上执行，历史稿和用户输入必须留在原位。
        if not (REPO_ROOT / FEATURES_DIR / feature).exists():
            result["workspace_seeded"] = seed_case_workspace(case_id, feature)
    elif should_migrate_feature_history(start_phase):
        result["feature_history"] = migrate_feature_history(feature, start_phase, out_dir, resolved_run_id)
        feed.emit("feature_history_migrated", **result["feature_history"])
        result["workspace_seeded"] = seed_case_workspace(case_id, feature)
        if result["workspace_seeded"]:
            feed.emit("workspace_seeded", files=result["workspace_seeded"])
    else:
        # 续跑：上一轮的产物正是本轮的输入，迁移当前 feature 就等于白续。
        # 但要先确认每个施工单位的前序阶段真的闭环——在半成品上跑下游，失败了也无法归因。
        prev = phase_before(start_phase)
        if prev and prev not in ("intake", "story"):
            # 起跑前只核前序既有原生闭环物证，不向尚未启动的新 run 目录取抉择证据
            before = observe_target(feature, {"kind": "delivery"}, case, "intake",
                                    user_choice_evidence=None)
            prev_missing = [
                f"{u.get('change_unit_id')}: {prev}({(u.get('phases') or {}).get(prev, {}).get('state')})"
                for u in (before.get("units") or [])
                if (u.get("phases") or {}).get(prev, {}).get("state")
                not in ("closed", "reused", "not_applicable", "not_in_scope")
            ]
            if not before.get("units") or prev_missing:
                raise SystemExit(
                    f"[runner] 拒绝从 {start_phase} 续跑：施工单位的前序阶段 {prev} 没有全部闭环"
                    f"（{'；'.join((prev_missing or before.get('missing') or [])[:5])}）。先让它闭环，或改回 start_phase: intake 从头跑")
        feed.emit("resume_from", start_phase=start_phase, previous_closed=prev or "-")
        runlog.event("续跑", f"从 {start_phase} 阶段起跑，沿用既有产物（前序 {prev} 凭证齐备）")

    upstream_fingerprint = compute_upstream_fingerprint(
        feature, start_phase,
        observe_target(feature, end_at, case, start_phase, user_choice_evidence=None)["units"]
        if start_phase not in ("intake", "story") else [])
    if upstream_fingerprint:
        result["upstream_fingerprint"] = upstream_fingerprint
        feed.emit("upstream_fingerprint", digest=upstream_fingerprint["digest"][:16],
                  file_count=upstream_fingerprint["file_count"])

    # 起跑准备记下这次用的 CLI 二进制版本（它自己的 --version），取不到写明原因
    result["cli_version"] = cli_version(cli_config["name"])
    runlog.header({"case": case_id, "feature": feature, "cli": cli_config["name"],
                   "cli_version": result["cli_version"]["value"] or f"未取得：{result['cli_version']['why']}",
                   "model": cli_config["model"], "target": TARGET,
                   "start": result["start"]})
    registry = registry_for(cli_config["name"])
    client = (CliClient(runtime_root=out_dir / "cli-runtime", registry_path=registry) if registry
              else CliClient(runtime_root=out_dir / "cli-runtime"))
    t0 = time.time()
    # 正式多 Case 使用隔离 workspace（根下的 .git 只是本 Case 的起跑基线）；其源码基线与差异由宿主
    # run_multi_case.py 的白名单快照负责，不能再调用 demo 的 Git 源码事务。
    source_transaction_required = (
        interval_contains_coding(start_phase, end_at) and not isolated_workspace
    )
    source_transaction_restored = False
    source_transaction_finalized = False
    result["source_transaction"] = {"required": source_transaction_required}

    try:
        if source_transaction_required:
            source_manifest = begin_source_transaction(out_dir)
            result["source_transaction"].update({
                "status": "baseline_ready",
                "source_dirs": source_manifest["source_dirs"],
                "pre_fingerprint": source_manifest["pre_fingerprint"],
                "baseline_fingerprint": source_manifest["baseline_fingerprint"],
            })
            state["source_transaction"] = "baseline_ready"
            refresh_worker_lease(
                out_dir, state, force=True, event="source_baseline_ready", phase=start_phase)
            feed.emit(
                "source_baseline_ready",
                digest=source_manifest["pre_fingerprint"]["digest"][:16],
                source_dirs=source_manifest["source_dirs"])
        if end_at["kind"] == "source_only":
            state["acquisition_before"] = end_target.acquisition_snapshot(
                REPO_ROOT, FEATURES_DIR, Path(req_sys_dir) if req_sys_dir else None)
        with (out_dir / "events.jsonl").open("w", encoding="utf-8", buffering=1) as fh:
            initial_prompt = (
                str(resume_initial_doc["text"]).strip()
                if resume_initial_doc is not None
                else (case["prompt"].strip() if start_phase in ("intake", "story")
                      else resume_prompt(feature, start_phase, end_at,
                                         [u["change_unit_id"] for u in observe_target(
                                             feature, end_at, case, start_phase,
                                             user_choice_evidence=None)["units"]]))
            )
            request = CliRunRequest(
                cli=cli_config["name"], model=cli_config["model"],
                profile=cli_config["profile"],
                # 续跑不能复用用例的起手 prompt——那句「执行 /story init …」会让模型
                # 重跑一遍已完成并闭环的上游阶段。
                prompt=driver_prompt(initial_prompt, interactive),
                cwd=TARGET, soft_timeout_sec=NO_TIME_LIMIT, hard_timeout_sec=NO_TIME_LIMIT,
                stop_grace_sec=STOP_GRACE, env=build_cli_env(
                    out_dir, cli_config["name"], cli_config["model"], cli_config.get("limit"),
                    workspace=REPO_ROOT if isolated_workspace else None),
                metadata={"tool": "story-skill-test",
                          "cli_config_id": cli_config["id"]})
            run: dict = {}
            turns = 0
            # 同一阶段连续续话了几次——只用于报告里的可读性，不作上限
            stuck_phase, stuck_turns = None, 0
            # 业务收口时转交过的阅读待办：再收口时与它比，看得出有没有进展
            reading_seen: dict = {}

            def live_closure() -> dict:
                return publish_closure(out_dir, state, feature, start_phase, end_at, case)

            def reading_reply(why: str, recheck=None) -> object:
                """阅读交宿主：带着模型本轮原话与单独列出的技术待办停等，不把技术待办混成业务原问。"""
                def probe() -> dict:
                    facts = recheck()
                    if facts.get("state") == "unknown":
                        return facts
                    publish_closure(out_dir, state, feature, start_phase, end_at, case)
                    if facts.get("state") == "pending":
                        said = f"本地阅读读得出了，还没完成：{facts.get('next') or '；'.join(map(str, facts.get('problems') or []))}"
                        state["awaiting_synthetic_notice"] = said
                    refresh_worker_lease(out_dir, state, force=True, event="reading_recheck_published")
                    return facts
                return wait_for_human_reply(out_dir, feed, runlog, state, turn=turns, kind="local_reading",
                                            prompt=last_text, prompt_meta=turn_prompt_meta,
                                            synthetic_notice=why, recheck=probe if recheck else None,
                                            closure_fn=live_closure)

            while True:
                turns += 1
                turn_events: list[dict] = []

                def _consume_event(event) -> None:
                    ev_dict = event.to_dict()
                    fh.write(json.dumps(ev_dict, ensure_ascii=False) + "\n")
                    if event.type == "text":
                        turn_events.append(ev_dict)
                    described = observe.describe(event)
                    if described:
                        runlog.event(*described)
                    if event.type in {"lifecycle", "error"}:
                        feed.emit("cli_" + event.type,
                                  content=observe.shorten(event.content, 300))
                    state["last_event"] = {
                        "name": f"cli_{event.type}",
                        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    }

                if turns == 1 and resume_session_id:
                    resume_req = replace(request, session_id=resume_session_id)
                    state.update(cli_run_id=None, current_turn=turns, turns=turns)
                    refresh_worker_lease(out_dir, state, force=True, event="cli_run_started",
                                         phase=str(state.get("current_phase") or start_phase))
                    run_res = client.resume(resume_req, on_event=_consume_event)
                    fh.flush()
                    active_cli_run_id = run_res.run_id
                    state.update(cli_run_id=active_cli_run_id)
                    feed.emit("cli_run_started", cli_run_id=active_cli_run_id, turn=turns,
                              session_id=resume_session_id, resumed=True)
                    print(f"[live] resume run={active_cli_run_id} turn={turns} session={resume_session_id}",
                          file=sys.stderr, flush=True)
                    run = {
                        "run_id": run_res.run_id,
                        "status": run_res.status,
                        "exit_code": run_res.exit_code,
                        "failure_kind": run_res.failure_kind,
                        "session_id": run_res.session_id or resume_session_id,
                        "timed_out": run_res.timed_out,
                    }
                else:
                    handle = client.start(request)
                    active_cli_run_id = handle.run_id
                    state.update(cli_run_id=active_cli_run_id, current_turn=turns, turns=turns)
                    refresh_worker_lease(out_dir, state, force=True, event="cli_run_started",
                                         phase=str(state.get("current_phase") or start_phase))
                    feed.emit("cli_run_started", cli_run_id=active_cli_run_id, turn=turns)
                    print(f"[live] run={active_cli_run_id} turn={turns} started",
                          file=sys.stderr, flush=True)

                    cursor = 0
                    try:
                        while True:
                            page = client.poll(active_cli_run_id, cursor=cursor, wait_sec=1,
                                               max_events=500, max_chars=200000)
                            cursor = page.next_cursor
                            for event in page.events:
                                _consume_event(event)
                            fh.flush()
                            refresh_worker_lease(out_dir, state)
                            run = page.run
                            if run.get("status") in TERMINAL_CLI_STATUS and not page.has_more:
                                break
                    except BaseException:
                        try:
                            client.stop(active_cli_run_id, force=True)
                        except Exception:
                            pass
                        raise

                session_id = str(run.get("session_id") or "")
                turn_prompt_meta = collect_turn_prompt(
                    turn_events, cli_run_id=active_cli_run_id, session_id=session_id or None,
                    out_dir=out_dir, turn=turns)
                last_text = str(turn_prompt_meta.get("text") or "")
                state["cli_session_id"] = session_id or None
                refresh_worker_lease(out_dir, state, force=True, event="cli_run_finished")
                facts = publish_closure(out_dir, state, feature, start_phase, end_at, case)
                concluded = pop_conclude_request(
                    out_dir, state=state, facts=facts,
                    current_segment=str(state.get("checkpoint_stage") or "initial"),
                    current_turn=turns,
                )
                if concluded is not None:
                    result["stop_reason"] = "host_concluded"
                    _apply_concluded(result, state, concluded)
                    runlog.event("宿主收工", result["conclude_reason"] or "（未写理由）")
                    feed.emit("host_concluded", turn=turns, reason=result["conclude_reason"])
                    break
                if facts["target_closed"] and state.get("checkpoint_stage") != "update":
                    follow = None
                    if end_at["kind"] != "source_only":
                        follow = reading_turn(feature, end_at["kind"] == "story", reading_seen, result,
                                              interactive=interactive, ask=reading_reply,
                                              can_continue=run.get("status") == "succeeded" and bool(session_id))
                    if follow:
                        if interactive:
                            feed.emit("reply_consumed", turn=turns,
                                      segment=str(state.get("checkpoint_stage") or "initial"), source="human")
                        feed.emit("reading_pending", turn=turns, todo=observe.shorten(follow, 300))
                        runlog.event("阅读待办", follow[:200])
                        request = replace(request, prompt=driver_prompt(follow, interactive), session_id=session_id)
                        continue
                    if result.get("stop_reason") == "host_concluded":
                        _apply_concluded(result, state, default_reason=str(result.get("conclude_reason") or ""))
                        runlog.event("宿主收工", result["conclude_reason"])
                        feed.emit("host_concluded", turn=turns, reason=result["conclude_reason"])
                        break
                    if not after_initial and not interactive:
                        result["stop_reason"] = "target_reached"
                        break
                    if not session_id:
                        result["stop_reason"] = "cli_session_lost"
                        runlog.event("续跑不了", "到目标，但 CLI 没给回 session id")
                        break
                    resumed = wait_for_resume(out_dir, feed, runlog, state, turn=turns,
                                              pending=last_text, next_segment=bool(after_initial),
                                              prompt_meta=turn_prompt_meta, closure_fn=live_closure)
                    if resumed is None:
                        result["stop_reason"] = "host_concluded"
                        _apply_concluded(result, state, default_reason="第一检查点等待期间收到收工判定")
                        feed.emit("host_concluded", turn=turns, reason=result["conclude_reason"])
                        break
                    if "reply" in resumed:
                        # 答检查点上那一问：仍是第一段，模型做完被授权的动作（如归档）后再停在第一检查点
                        state.update(status="running", awaiting_kind=None, awaiting_prompt=None, pending_question=None)
                        refresh_worker_lease(out_dir, state, force=True, event="initial_checkpoint_reply")
                        request = replace(request, prompt=driver_prompt(resumed["reply"], interactive),
                                          session_id=session_id)
                        continue
                    # 进第二段：记下此刻的更新操作，第二段的终点靠它与之后的比。
                    entry = update_round(feature)
                    state.update(status="running", checkpoint_stage="update",
                                 update_entry_rounds=entry.get("closed"),
                                 resumed_at=now_iso(),
                                 awaiting_kind=None, awaiting_prompt=None, pending_question=None)
                    refresh_worker_lease(out_dir, state, force=True, event="resume_update")
                    result["resumed_at_turn"] = turns
                    request = replace(request, prompt=driver_prompt(resumed["text"], interactive),
                                      session_id=session_id)
                    continue
                if state.get("checkpoint_stage") == "update":
                    # 第二段的终点**看契约不看说辞**：这一轮 update 关掉了，才算写完。
                    now_round = update_round(feature)
                    prior = state.get("update_entry_rounds")
                    new = set(now_round.get("closed", [])) - set(prior or [])
                    why = None
                    if prior is not None and now_round["readable"] and not now_round["open"] and len(new) == 1:
                        closed = new.pop()
                        state["update_closed_round"] = closed
                        result["update_round"] = closed
                        why = f"更新 {closed} 已收口"
                    follow = reading_turn(feature, start_phase in ("intake", "story"), reading_seen, result, interactive=interactive,
                                          can_continue=run.get("status") == "succeeded" and bool(session_id),
                                          ask=reading_reply) if why else None
                    if follow:
                        if interactive:
                            feed.emit("reply_consumed", turn=turns,
                                      segment=str(state.get("checkpoint_stage") or "initial"), source="human")
                        feed.emit("reading_pending", turn=turns, todo=observe.shorten(follow, 300))
                        runlog.event("阅读待办", follow[:200])
                        request = replace(request, prompt=driver_prompt(follow, interactive), session_id=session_id)
                        continue
                    if result.get("stop_reason") == "host_concluded":
                        _apply_concluded(result, state, default_reason=str(result.get("conclude_reason") or ""))
                        runlog.event("宿主收工", result["conclude_reason"])
                        feed.emit("host_concluded", turn=turns, reason=result["conclude_reason"])
                        break
                    if why:
                        result["stop_reason"] = "update_checkpoint"
                        if start_phase in ("intake", "story"):
                            # 产物此刻稳定：先把 story 门禁跑掉。等宿主评完再跑，机器状态往往已经变了
                            #（T2 两个 Case 都是收工后 node 起不来）；输入不变时收工直接用这次的结果。
                            feed.emit("story_gates_prerun", **_run_story_gates(feature, out_dir, feed))
                        feed.emit("update_checkpoint", turn=turns,
                                  round=result.get("update_round"),
                                  closure=units_review_closure(facts))
                        upd_concluded = wait_at_update_checkpoint(out_dir, feed, runlog, state,
                                                                  turn=turns, why=why, closure_fn=live_closure)
                        _apply_concluded(result, state, upd_concluded, default_reason="第二检查点评测完成")
                        break
                if run.get("status") != "succeeded":
                    result["stop_reason"] = "cli_cannot_continue"
                    break
                if not session_id:
                    result["stop_reason"] = "no_session_id"
                    break
                # 人先说话：交互用例等真人回话；自动用例里也允许中途插一句
                # （观察者发现模型走偏时可以当场纠正，不必重跑）。
                reply_seg = str(state.get("checkpoint_stage") or "initial")
                reply_source = "human"
                gate_reply = pop_pending_reply(out_dir)
                if gate_reply:
                    feed.emit("human_reply", turn=turns, segment=reply_seg, text=observe.shorten(gate_reply, 300))
                    runlog.event("人回话", gate_reply[:200])
                elif interactive:
                    gate_reply = wait_for_human_reply(
                        out_dir, feed, runlog, state, turn=turns, prompt=last_text,
                        prompt_meta=turn_prompt_meta, closure_fn=live_closure)
                    if gate_reply is None:
                        # 等待期间宿主判了收工
                        result["stop_reason"] = "host_concluded"
                        _apply_concluded(result, state, default_reason="等待回话期间收到收工判定")
                        runlog.event("宿主收工", result["conclude_reason"])
                        feed.emit("host_concluded", turn=turns, reason=result["conclude_reason"])
                        break
                else:
                    # 卡在哪一层，就说哪一层的话：需求没交付是材料与成文关卡（按推荐走即可），
                    # 交付之后还要施工设计时必须指名下一步（交付门的推荐链路是「评审→归档」，
                    # 笼统说「按推荐走」会让模型去归档然后宣布全链交付）。
                    reply_source = "auto_continue"
                    done = (facts.get("delivery") or {}).get("ok") is True
                    nxt = end_target.first_open(facts) if done else None
                    stuck_turns = stuck_turns + 1 if nxt == stuck_phase else 1
                    stuck_phase = nxt
                    gate_reply = continuation_reply(feature, story_done=done, facts=facts)
                    feed.emit("gate_reply", turn=turns,
                              reason=(f"阶段边界：推进施工单位 {nxt[0]} 的 {nxt[1]}（同一处第 {stuck_turns} 次）" if nxt
                                      else f"未达 {end_target.label(end_at)}，按推荐继续"))
                    runlog.event("续话", f"第 {turns + 1} 轮：{gate_reply[:80]}")
                request = replace(
                    request, prompt=driver_prompt(gate_reply, interactive),
                    session_id=session_id)
                state.update(status="running", awaiting_consumed_at=time.strftime("%Y-%m-%d %H:%M:%S"))
                refresh_worker_lease(out_dir, state, force=True, event="reply_consumed")
                feed.emit("reply_consumed", turn=turns, segment=reply_seg, source=reply_source)

            result["turns"] = turns

            cli_status = str(run.get("status", "failed"))
            result["session_id"] = run.get("session_id") or ""
            result["cli_status"] = cli_status
            # `timed_out` 本域已不可达（两个时限都传 0）。真出现说明**有人把时限
            # 重新引进来了**——那正是最该看见的时刻，所以出声而不是静默归类。
            if cli_status == "timed_out":
                feed.emit("unexpected_timeout",
                          note="本域不设运行时限，出现超时说明时限被重新引入")
                runlog.event("异常超时", "本域不设运行时限，请查 clis.json 与 run_case 的传参")
                run["failure_kind"] = run.get("failure_kind") or "unexpected_timeout"
            result["status"] = {"succeeded": "finished",
                                "stopped": "stopped"}.get(cli_status, "cli_failed")
            result["execution_status"] = result["status"]
            if result["status"] == "cli_failed":
                result["failure_kind"] = run.get("failure_kind")
                result["exit_code"] = run.get("exit_code")
        result["elapsed_sec"] = round(time.time() - t0, 1)
        facts = closure_facts(feature, start_phase, end_at, case,
                              out_dir=out_dir, state=state, case_id=case_id)
        result["closure"] = facts
        result["target_reached"] = facts["target_closed"]
        result["target_complete"] = facts["target_complete"]
        result["pipeline"] = {
            "requested_start_phase": start_phase,
            "requested_end_at": end_target.label(end_at),
            "status": ("completed_at_requested_end" if result["target_complete"]
                       else "business_closed_reading_incomplete" if result["target_reached"]
                       else "requested_end_not_reached"),
        }
        result["phase_scope"] = {
            "phases": facts["responsible_phases"],
            "units": [u["change_unit_id"] for u in facts["units"]],
            "expected_gates": list(expected_gate_names(start_phase, facts)),
        }

        retryable_provider_failure = result.get("failure_kind") in {
            "auth_required", "content_policy_rejected",
        }
        refresh_worker_lease(out_dir, state, force=True, event="gates_started", phase=end_target.label(end_at))
        if retryable_provider_failure:
            # The coordinator will recreate this Case from its immutable baseline.
            # Running business gates over a known partial product wastes time and
            # can obscure the provider failure that caused the retry.
            result["gates"] = {}
            result["gates_skipped_reason"] = "retryable_provider_failure"
            feed.emit("gates_skipped", reason=result["gates_skipped_reason"])
        else:
            result["gates"] = run_gates(
                feature, out_dir, facts, start_phase=start_phase,
                upstream_fingerprint=upstream_fingerprint, feed=feed)
        feed.emit("gates_done", **result["gates"])

        missing_gates = sorted(set(expected_gate_names(start_phase, facts))
                               - set(result["gates"]))
        result["gate_scope_complete"] = not missing_gates
        if missing_gates:
            result["missing_gates"] = missing_gates
        # `warn` 也算过：非凭证文件的合法漂移要出声，但不该判整轮失败。
        gates_pass = all(v in ("pass", "skipped", "warn") for v in result["gates"].values())
        result["phase_results"] = build_phase_results(
            feature, start_phase, result["gates"], facts)
        result["phase_result_files"] = publish_phase_results(out_dir, result["phase_results"])
        if result["execution_status"] == "finished":
            status, code = terminal_status_for(
                result["execution_status"], result.get("stop_reason"),
                result["target_reached"])
            result["status"] = result["execution_status"] = status
            result["exit_code"] = code
            # gate 判红是被测对象的账；gate **没跑**是装置自己漏了，两件事分开记。
            if missing_gates:
                result["status"] = result["execution_status"] = "harness_incomplete"
                result["exit_code"] = 2
            elif not gates_pass:
                result["status"] = result["execution_status"] = "gate_failed"
                result["exit_code"] = 1
        else:
            result["exit_code"] = result.get("exit_code") or 1
        feed.emit("execution_checks_done", status=result["execution_status"],
                  target_reached=result["target_reached"], gates=result["gates"])

        # 第二段投放的「收到」此刻按两种现有来源核一次：本地件看 importer 导入记录、
        # 系统件看本次取材回执；投放记录只证明写入，不冒充收到。核不到记 unknown，不阻断终态。
        try:
            result["update_receipts"] = reconcile_update_receipts(out_dir, REPO_ROOT / FEATURES_DIR / feature)
        except Exception as exc:  # noqa: BLE001  取证失败不改变本轮结论，但要在结果里看得见
            result["update_receipts"] = {"status": "error", "error": f"{exc.__class__.__name__}: {exc}"}
        if result["update_receipts"]:
            feed.emit("update_receipts_checked", **result["update_receipts"])
        # 归档产物副本：下一条新链会把当前 feature 移到仓外；run 目录仍保留本轮不可变审计副本（蓝图与需求同根，一起带上）。
        copies = [(REPO_ROOT / FEATURES_DIR / feature, out_dir / "artifact")]
        for src, artifact in copies:
            if not src.is_dir():
                continue
            # 长路径前缀：更新轮次的 before/ 镜像里套着带 64 位哈希的阶段报告，
            # 放进 run 目录就过了 260 字符。上一版在这里崩掉，worker 连终态都没写成，
            # 被判 worker_lost，门禁结果与 phase-results 一并没了。
            if artifact.exists():
                shutil.rmtree(_long(artifact))
            shutil.copytree(_long(src), _long(artifact))
            # 同一窗口固定终态的根外依赖：artifact 每次重写，它的依赖配套跟着换成这一份
            paired = artifact.with_name("artifact.dependencies")
            if paired.exists():
                shutil.rmtree(_long(paired))
            result["artifact_dependencies"] = _freeze_dependencies(case_id, feature, _tree_digest(artifact), paired, "terminal")

        # Review 与所有 gate 都已读完同一份成型 diff，现在恢复
        # 用户跑前的索引/工作树字节状态。
        if source_transaction_required:
            source_restore = finalize_source_transaction(out_dir)
            source_transaction_finalized = True
            result["source_transaction"]["restore"] = source_restore
            source_transaction_restored = source_restore.get("status") == "restored"
            feed.emit("source_transaction_finished", status=source_restore.get("status"))
            if not source_transaction_restored:
                result.update(
                    status="source_restore_failed",
                    execution_status="source_restore_failed",
                    exit_code=2,
                )
                result["pipeline"]["status"] = "invalid_source_restore"

        # 先还原 framework 全局阶段槽，再发布终态。
        try:
            result["phase_state"] = restore_phase_slot(phase_slot_snapshot)
            phase_slot_restored = True
            feed.emit("phase_state_restored", action=result["phase_state"])
        except OSError as exc:
            result["phase_state"] = f"restore_failed: {exc}"

        result["end"] = time.strftime("%Y-%m-%d %H:%M:%S")
        # 终态发布顺序：确定性产物全部就绪后，才把 state 置为终态
        print(json.dumps(result, ensure_ascii=False, indent=2))
        state.update(status=result["execution_status"], finished_at=result["end"],
                     gates=result.get("gates"),
                     gates_skipped_reason=result.get("gates_skipped_reason"),
                     exit_code=result.get("exit_code"),
                     failure_kind=result.get("failure_kind"),
                     target_reached=result.get("target_reached"),
                     pipeline=result.get("pipeline"),
                     source_transaction=result.get("source_transaction"),
                     update_receipts=result.get("update_receipts"),
                     phase_results=result.get("phase_results"),
                     phase_result_files=result.get("phase_result_files"),
                     last_event={"name": "run_end", "at": result["end"]})
        state.update(derive_phase_state(REPO_ROOT, feature, state,
                                        observed_at=result["end"]))
        write_state(out_dir, state)
        feed.emit("run_end", status=result["execution_status"],
                  exit_code=result.get("exit_code"))
        run_layout.publish_latest(
            OUT_ROOT, case_id, resolved_run_id, str(result["execution_status"]))
    finally:
        if source_transaction_required and not source_transaction_finalized:
            source_restore = finalize_source_transaction(out_dir)
            source_transaction_finalized = True
            result.setdefault("source_transaction", {"required": True})["restore"] = source_restore
            source_transaction_restored = source_restore.get("status") == "restored"
            if not source_transaction_restored:
                result.update(status="source_restore_failed",
                              execution_status="source_restore_failed",
                              exit_code=2)
                state.update(status="source_restore_failed",
                             execution_status="source_restore_failed",
                             source_transaction=result["source_transaction"],
                             finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
                write_state(out_dir, state)
                run_layout.publish_latest(
                    OUT_ROOT, case_id, resolved_run_id, "source_restore_failed")
        # 全局阶段槽还原——放 finally 是因为 stop/timeout/异常同样会留下脏槽，
        # 而那个槽会拦住观测者会话的 Stop hook。只在终态做：运行中删掉会破坏
        # 被测模型自己的流程。
        if not phase_slot_restored:
            try:
                action = restore_phase_slot(phase_slot_snapshot)
                result["phase_state"] = action
                feed.emit("phase_state_restored", action=action)
            except OSError as exc:  # 还原失败不该掩盖测试结论，但要留痕
                result["phase_state"] = f"restore_failed: {exc}"
        runlog.footer({"status": result.get("status"), "elapsed_sec": result.get("elapsed_sec", ""),
                       "gates": result.get("gates", "")})
        runlog.close()

    return int(result.get("exit_code", 2))


# ---------------------------------------------------------------------------


def cmd_start(case_id: str, start_phase_override: str | None = None,
              end_at_override: str | None = None,
              cli_config_id: str | None = None,
              authorize_update: bool = False) -> int:
    """后台跑：为每次执行创建不可变 run-id 目录，然后立即返回。"""
    case, _, feature = _load_case_definition(case_id)
    cli_config = select_cli(CLI_CONFIGURATIONS, cli_config_id)
    if start_phase_override and start_phase_override not in {"intake", "story", *PHASE_ORDER}:
        raise SystemExit(f"[runner] 未知 start_phase「{start_phase_override}」")
    end_at = resolve_end_at(case, end_at_override)
    if start_phase_override and start_phase_override not in ("intake", "story"):
        try:
            end_target.responsible_phases(end_at, start_phase_override)
        except end_target.EndAtError as exc:
            raise SystemExit(f"[runner] {exc}") from None
    active = run_layout.read_pointer(OUT_ROOT, case_id, "active")
    if active:
        active_dir, _ = run_layout.resolve_run(OUT_ROOT, case_id, str(active["run_id"]))
        previous = reconcile_worker_state(active_dir, read_state(active_dir))
        if previous.get("status") in TERMINAL_STATUS:
            run_layout.publish_latest(
                OUT_ROOT, case_id, str(active["run_id"]), str(previous["status"]))
        else:
            raise SystemExit(
                f"[runner] 拒绝并发启动：运行 {active['run_id']} "
                f"(pid={previous.get('pid')}, status={previous.get('status') or '<未知>'}) "
                "仍是活动指针。先 stop 或排查该 run。")
    out_dir, run_id = run_layout.create_run(OUT_ROOT, case_id)
    state = {"case": case_id, "run_id": run_id, "feature": feature, "pid": None,
             "status": "starting", "started_at": now_iso(),
             "requested_start_phase": start_phase_override,
             "requested_end_at": end_at_override,
             "authorize_update": bool(authorize_update),
             "cli_config_id": cli_config["id"]}
    refresh_worker_lease(out_dir, state, force=True, event="worker_starting")

    argv = [sys.executable, str(HERE / "run_case.py"), case_id, "run", "--prepared",
            "--run-id", run_id, "--cli-config", cli_config["id"]]
    if start_phase_override:
        argv.extend(("--start-phase", start_phase_override))
    if end_at_override:
        argv.extend(("--end-at", end_at_override))
    if authorize_update:
        argv.append("--authorize-update")
    kwargs: dict[str, Any] = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP
                               | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW}
                              if sys.platform == "win32" else {"start_new_session": True})
    try:
        with (out_dir / "worker.log").open("w", encoding="utf-8") as log:
            proc = subprocess.Popen(argv, cwd=str(REPO_ROOT), stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, env=_clean_git_env(), **kwargs)
    except OSError as exc:
        write_state(out_dir, {"case": case_id, "run_id": run_id,
                              "status": "worker_start_failed", "error": str(exc)})
        run_layout.publish_latest(OUT_ROOT, case_id, run_id, "worker_start_failed")
        print(json.dumps({"ok": False, "status": "worker_start_failed", "error": str(exc)},
                         ensure_ascii=False))
        return 1

    state = read_state(out_dir) or state
    if state.get("status") == "starting" and not state.get("pid"):
        state["pid"] = proc.pid
        refresh_worker_lease(out_dir, state, force=True, event="worker_spawned")

    deadline = time.time() + 30
    while time.time() < deadline:
        state = read_state(out_dir)
        if state.get("pid") or state.get("status") in TERMINAL_STATUS:
            break
        if proc.poll() is not None:
            state.update(status="worker_start_failed", finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                         error=f"worker 启动后立即退出，exit={proc.returncode}")
            write_state(out_dir, state)
            break
        time.sleep(0.4)
    if state.get("status") in TERMINAL_STATUS:
        run_layout.publish_latest(OUT_ROOT, case_id, run_id, str(state["status"]))
    run_dir_text = (str(out_dir.relative_to(REPO_ROOT))
                    if out_dir.is_relative_to(REPO_ROOT) else str(out_dir))
    print(json.dumps({
        "ok": True, "case": case_id, "run_id": run_id,
        "run_dir": run_dir_text,
        "feature": feature, "worker_pid": proc.pid,
        "status": state.get("status", "starting"), "cli_config_id": cli_config["id"],
        "requested_start_phase": start_phase_override,
        "requested_end_at": end_at_override,
        "observation_interval_sec": OBSERVATION_INTERVAL_SEC,
        "poll": f"python test/scripts/run_case.py {case_id} poll "
                f"--cursor 0 --model-cursor 0 --wait-sec {OBSERVATION_INTERVAL_SEC}",
    }, ensure_ascii=False, indent=2))
    return 0


def next_poll_after_sec(status: str | None, has_more: bool,
                        changed: bool, deadline_reached: bool) -> int:
    """给观测者返回下一次拉取节奏；紧急状态和积压流不做节流。"""
    if has_more or status in TERMINAL_STATUS or status == "awaiting_reply":
        return 0
    # 静默长轮询已经完整等待了一个周期，可以立即续上下一次长轮询；
    # 若本次因事件/产物变化提前返回，则至少等满正式观测间隔再拉。
    if deadline_reached and not changed:
        return 0
    return OBSERVATION_INTERVAL_SEC


def cmd_poll(case_id: str, cursor: int, model_cursor: int, wait_sec: int, max_chars: int) -> int:
    """新事件 / 新推理 / 观察信号变化 / 终态 / 超时，任一即返回。

    `model` 流是**评价者读模型行为的通道**，占响应预算的大头。
    """
    _, out_dir, feature = _load_case(case_id)
    feature_root = REPO_ROOT / FEATURES_DIR / feature
    baseline = observe.snapshot(out_dir, feature_root)["revision"]
    deadline = time.time() + max(0, wait_sec)
    model_budget, feed_budget = int(max_chars * 0.8), max(2000, int(max_chars * 0.2))
    while True:
        events, next_cursor, feed_more = observe.read_feed(
            out_dir / "live.jsonl", cursor, feed_budget)
        model, next_model, model_more = observe.read_model(
            out_dir / "events.jsonl", model_cursor, model_budget)
        state = reconcile_worker_state(out_dir, read_state(out_dir))
        obs = observe.snapshot(out_dir, feature_root)
        awaiting = state.get("status") == "awaiting_reply"
        status = state.get("status")
        changed = bool(events or model or obs["revision"] != baseline)
        deadline_reached = time.time() >= deadline
        if (changed or status in TERMINAL_STATUS or awaiting or deadline_reached):
            has_more = feed_more or model_more
            payload = {
                "ok": True,
                "run": {
                    "run_id": state.get("run_id"),
                    "status": status,
                    "cli_run_id": state.get("cli_run_id"),
                    "cli_session_id": state.get("cli_session_id"),
                    "checkpoint_stage": state.get("checkpoint_stage"),
                    "last_phase": state.get("last_phase"),
                    "current_phase": state.get("current_phase"),
                    "highest_phase_reached": state.get("highest_phase_reached"),
                    "phase_source": state.get("phase_source"),
                    "phase_observed_at": state.get("phase_observed_at"),
                    "story_draft_seen_at": state.get("story_draft_seen_at"),
                    "story_done_at": state.get("story_done_at"),
                    "closure": state.get("closure"),
                    "last_event": state.get("last_event"),
                    "heartbeat_at": state.get("heartbeat_at"),
                    "lease_expires_at": state.get("lease_expires_at"),
                    "pipeline": state.get("pipeline"),
                },
                "cursor": cursor, "next_cursor": next_cursor,
                "model_cursor": model_cursor, "next_model_cursor": next_model,
                "has_more": has_more,
                "observation_interval_sec": OBSERVATION_INTERVAL_SEC,
                "next_poll_after_sec": next_poll_after_sec(
                    status, has_more, changed, deadline_reached),
                "events": events, "model": model, "observation": obs,
            }
            if awaiting:
                payload["awaiting_reply"] = {
                    "since": state.get("awaiting_since"),
                    "turn": state.get("awaiting_turn"),
                    "kind": state.get("awaiting_kind"),
                    "next_segment": state.get("awaiting_next_segment"),
                    "prompt": state.get("awaiting_prompt") or None,
                    "prompt_complete": state.get("awaiting_prompt_complete"),
                    "prompt_source": state.get("awaiting_prompt_source") or "unavailable",
                    "prompt_ref": state.get("awaiting_prompt_ref"),
                    "prompt_segments": state.get("awaiting_prompt_segments") or [],
                    "synthetic_notice": state.get("awaiting_synthetic_notice"),
                    "waited_sec": state.get("awaiting_stale_sec"),
                    "how": f"python test/scripts/run_case.py {case_id} reply --run-id {state.get('run_id')} "
                           f"--turn {state.get('awaiting_turn')} --text \"<以用户身份说的话>\"",
                }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        time.sleep(1.0)


def cmd_status(case_id: str) -> int:
    _, out_dir, feature = _load_case(case_id)
    state = reconcile_worker_state(out_dir, read_state(out_dir))
    print(json.dumps({
        "ok": True, "run": state, "worker_alive": _pid_alive(state.get("pid")),
        "observation": observe.snapshot(out_dir, REPO_ROOT / FEATURES_DIR / feature),
    }, ensure_ascii=False, indent=2))
    return 0


def deliver_supplements(case_id: str, feature: str, names: list[str]) -> list[str]:
    """把人手上的补料放进收件箱——**这才是「我把文档发你了」的物理动作**。

    起跑时收件箱里只有说明书。补料等模型自己发现缺料、开口要，才随那句回话一起到达；
    提前铺好，「它会不会发现材料不够」就永远测不到——材料一直都够。

    投放是幂等的：同一份重复投只是覆盖同样的字节。文件名原样保留，
    因为「文件名看不出是哪类材料」本身就是要被测的那个现实。
    """
    if not names:
        return []
    sources = supplement_sources(case_id, names)
    inbox = (REPO_ROOT / FEATURES_DIR / feature / "inbox").resolve()
    delivered: list[str] = []
    for source in sources:
        inbox.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, inbox / source.name)
        delivered.append(source.name)
    return delivered


def supplement_sources(case_id: str, names: list[str]) -> list[Path]:
    """补料的源文件：只读核在本 Case 的 supplements/ 里、读得到、不越界。"""
    source_root = (HERE.parent / "cases" / case_id / "supplements").resolve()
    out = []
    for name in names:
        source = (source_root / name).resolve()
        if not source.is_file() or source.parent != source_root:
            raise SystemExit(f"[runner] 找不到补料或路径越界: {case_id}: {name}")
        out.append(source)
    return out


def cmd_reply(case_id: str, text: str, deliver: list[str] | None = None,
              run_id: str | None = None, turn: str | None = None) -> int:
    """以用户身份回一句话给停等中的被测会话。

    交互用例（`interactive: true`）靠它推进；自动用例也能用它中途插话纠偏。
    **说人话**——照抄选项 key 或编号测不出「模型能不能听懂人话」，
    而那正是关卡最该被测的地方。

    `--deliver` 让这句话带上附件：先把文件放进收件箱，再把话排进队列。
    顺序不能反——话先到、文件后到，模型会照着那句话去看一个还不存在的目录。

    `--run-id` 与 `--turn` 是宿主看到的那一问：写入前与当前状态再核一次，已换问题就不收，回复不落到下一问上。
    """
    _, out_dir, feature = _load_case(case_id)
    text = (text or "").strip()
    if not text:
        print(json.dumps({"ok": False, "error": "--text 不能为空"}, ensure_ascii=False))
        return 1
    # 没人在跑就别说 queued：那句话不会有人读，而回执写着「已入队」，
    # 人会以为说过了，然后一直等一个不会到来的下一轮。
    state = reconcile_worker_state(out_dir, read_state(out_dir))
    status = state.get("status")
    if not status:
        print(json.dumps({"ok": False, "error": "该用例没有在跑的运行，先 start"},
                         ensure_ascii=False))
        return 1
    if status in TERMINAL_STATUS:
        print(json.dumps({"ok": False, "error": f"运行已终止（{status}），无人接收"},
                         ensure_ascii=False))
        return 1
    # 第二检查点只等宿主收工；第一检查点上模型留的那一问可以答，答完仍在第一段（如归档送审）。
    if state.get("awaiting_kind") == "update_checkpoint":
        print(json.dumps({"ok": False, "error": "正停在第二检查点上，不收回话：评完用 conclude"}, ensure_ascii=False))
        return 1
    # 先做完所有校验与投放，再在一处替换检查点并入队：中途失败时原快照仍在、回话没入队，状态一致
    lease_expires = float(state.get("lease_expires_epoch") or 0)
    if lease_expires and lease_expires < time.time() and not _pid_alive(state.get("pid")):
        print(json.dumps({"ok": False,
                          "error": "worker lease 已过期且进程不可确认，拒绝入队"},
                         ensure_ascii=False))
        return 1
    if not run_id or not turn or status != "awaiting_reply" or str(state.get("run_id")) != str(run_id) \
            or str(state.get("awaiting_turn")) != str(turn):
        print(json.dumps({"ok": False, "error": "回复目标不是当前在等的那一问，不收",
                          "target": {"run_id": run_id, "turn": turn},
                          "current": {"status": status, "run_id": state.get("run_id"),
                                      "turn": state.get("awaiting_turn")}}, ensure_ascii=False))
        return 1
    if state.get("awaiting_prompt_complete") is False:
        print(json.dumps({"ok": False, "error": "当前实问原文截断或不完整，无法可靠作答，请先核实或恢复本轮全文",
                          "prompt_source": state.get("awaiting_prompt_source"),
                          "prompt_ref": state.get("awaiting_prompt_ref")}, ensure_ascii=False))
        return 1
    delivered = deliver_supplements(case_id, feature, list(deliver or []))
    out_dir.mkdir(parents=True, exist_ok=True)
    initial = out_dir / "checkpoints" / "initial"
    superseded = None
    moved: list[tuple[Path, Path]] = []
    parts: dict[str, str] = {}
    if state.get("awaiting_kind") == "initial_checkpoint" and initial.is_dir():
        # 已固定的第一段快照不再是第一段的终稿：留着作证据，答完之后重新固定。
        # 快照、同一时刻的审查报告、依赖与同窗评审包是一组，一起换成同一个 superseded 名
        stamp = time.strftime("%Y%m%d-%H%M%S")
        superseded = out_dir / "checkpoints" / f"initial.superseded-{stamp}"
        n = 1
        while any(superseded.with_name(superseded.name + s).exists() for s in ("", ".reports", ".dependencies", ".review")):
            n += 1
            superseded = out_dir / "checkpoints" / f"initial.superseded-{stamp}-{n}"
        for suffix, part in (("", "tree"), (".reports", "reports"), (".dependencies", "dependencies"), (".review", "review")):
            src = initial.with_name("initial" + suffix)
            if src.exists():
                dst = superseded.with_name(superseded.name + suffix)
                src.rename(dst)
                moved.append((dst, src))
                parts[part] = str(dst)
    try:
        (out_dir / REPLY_FILE).write_text(
            json.dumps({"text": text, "at": time.strftime("%Y-%m-%d %H:%M:%S")},
                       ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        for dst, src in reversed(moved):
            dst.rename(src)
        print(json.dumps({"ok": False, "error": f"回话没能入队（{exc}），第一段快照原样保留", "delivered": delivered},
                         ensure_ascii=False))
        return 1
    print(json.dumps({
        "ok": True, "queued": text, "delivered": delivered,
        # 实际挪走的每一样与它现在的位置：记录按它改指，旧记录读到的仍是自己那一版
        **({"superseded_checkpoint": str(superseded), "superseded_parts": parts} if superseded else {}),
        "reply_status": "accepted",
        "note": "被测会话本轮结束时取用；它仍在说话时不会被打断",
    }, ensure_ascii=False, indent=2))
    return 0


def _collect_dir_bytes(root: Path, prefix: str, *,
                       missing_items: list[dict[str, str]] | None = None,
                       kind: str = "bundle") -> dict[str, bytes]:
    """收集目录下全部普通文件的相对路径与原字节（Windows 自动经 `_long` 越过 260 字符上限，读失败记入 missing_items）。"""
    out: dict[str, bytes] = {}
    long_root = _long(root)
    try:
        is_dir = long_root.is_dir()
    except OSError as exc:
        if missing_items is not None:
            missing_items.append({"kind": kind, "path": prefix, "reason": f"dir_probe_failed: {exc}"})
        return out
    if not is_dir:
        return out

    def on_walk_err(exc: OSError) -> None:
        if missing_items is None:
            return
        bad = str(exc.filename or "").strip()
        rel = prefix
        if bad:
            try:
                rel = f"{prefix}/{Path(bad).relative_to(long_root).as_posix()}".rstrip("/")
            except ValueError:
                rel = f"{prefix}/{bad.replace(os.sep, '/')}".rstrip("/")
        missing_items.append({"kind": kind, "path": rel, "reason": f"walk_failed: {exc}"})

    for dirpath, dirnames, filenames in os.walk(str(long_root), followlinks=False, onerror=on_walk_err):
        dirnames.sort()
        filenames.sort()
        dp = Path(dirpath)
        for fn in filenames:
            fp = dp / fn
            try:
                rel = f"{prefix}/{fp.relative_to(long_root).as_posix()}"
            except ValueError:
                rel = f"{prefix}/{fn}"
            long_fp = _long(fp)
            try:
                if _is_reparse_link(long_fp) or not long_fp.is_file():
                    continue
                out[rel] = long_fp.read_bytes()
            except OSError as exc:
                if missing_items is not None:
                    missing_items.append({"kind": kind, "path": rel, "reason": f"read_failed: {exc}"})
    return out


def _verify_signed_review_dir(dest: Path) -> tuple[bool, dict | None, str]:
    """校验已存在的检查点评审包：manifest 存在、files 清单中每份文件字节与摘要完全一致，且无未登记额外文件。"""
    mpath = _long(dest / "manifest.json")
    if not mpath.is_file():
        return False, None, "缺少 manifest.json"
    try:
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, None, f"manifest.json 不可读（{exc}）"
    files = manifest.get("files")
    if not isinstance(files, dict):
        return False, None, "manifest.json 缺少 files 摘要表"
    expected_rels: set[str] = set()
    for rel, want in files.items():
        norm_rel = str(rel).replace("\\", "/").strip("/")
        expected_rels.add(norm_rel)
        fp = _long(dest / Path(*norm_rel.split("/")))
        try:
            exists = fp.is_file()
            raw = fp.read_bytes() if exists else b""
        except OSError as exc:
            return False, None, f"已签评审包文件不可读：{norm_rel}（{exc}）"
        if not exists:
            return False, None, f"已签评审包缺失文件：{norm_rel}"
        got = hashlib.sha256(raw).hexdigest()
        if got != str(want):
            return False, None, f"已签评审包文件摘要漂移：{norm_rel}"
    base = _long(dest)
    for fp in sorted(base.rglob("*")):
        if not fp.is_file() or fp.is_symlink():
            continue
        rel = fp.relative_to(base).as_posix()
        if rel == "manifest.json":
            continue
        if rel not in expected_rels:
            return False, None, f"已签评审包存在未登记额外文件：{rel}"
    return True, manifest, ""


def _discover_suite_record_for_checkpoints(checkpoints_dir: Path) -> tuple[dict | None, str | None, bool]:
    """当检查点位于 `<suite>/cases/<case>/<run>/checkpoints` 时自动发现同 suite 的 Case 登记记录并标记 suite 布局。"""
    try:
        # checkpoints -> <run> -> <case> -> cases -> <suite_dir>
        run_dir = checkpoints_dir.parent
        case_dir = run_dir.parent
        cases_dir = case_dir.parent
        suite_dir = cases_dir.parent
        if cases_dir.name != "cases":
            return None, None, False
        suite_path = suite_dir / "suite.json"
        if _is_reparse_link(suite_path):
            return None, f"suite.json 为符号链接或重定向，物理归属不可信：{suite_path}", True
        if not suite_path.is_file():
            return None, f"suite 布局下的检查点缺少 suite.json 登记：{suite_path}", True
        suite = json.loads(suite_path.read_text(encoding="utf-8"))
        case_states = suite.get("case_states") if isinstance(suite, dict) else None
        if not isinstance(case_states, dict):
            return None, f"suite.json 缺少 case_states：{suite_path}", True
        rec = case_states.get(case_dir.name)
        if not isinstance(rec, dict):
            return None, f"suite.json 缺少 Case 登记：{case_dir.name}", True
        return rec, None, True
    except (OSError, ValueError) as exc:
        return None, f"suite.json 读取或解析失败：{exc}", True


def _is_reparse_link(p: Path) -> bool:
    """判定路径本身是否为符号链接或 Windows 目录联接（junction/reparse point）。"""
    try:
        if p.is_symlink():
            return True
        is_junc = getattr(os.path, "isjunction", None)
        if callable(is_junc) and is_junc(str(p)):
            return True
    except OSError:
        return True
    return False


def _verify_chain_no_reparse(anchor: Path, leaf: Path, label: str) -> str | None:
    """从可信锚点逐级核到目标路径：禁止任意一级为符号链接或 Windows 目录联接，且物理真路径须落在锚点内。"""
    try:
        anchor_abs = Path(os.path.abspath(str(anchor)))
        leaf_abs = Path(os.path.abspath(str(leaf)))
        rel = leaf_abs.relative_to(anchor_abs)
    except ValueError:
        return f"{label}（{leaf}）不在可信运行锚点（{anchor}）内"
    if _is_reparse_link(anchor_abs):
        return f"{label}的可信锚点本身为目录联接或符号链接（{anchor_abs}），物理归属不可信"
    cur = anchor_abs
    for part in rel.parts:
        cur = cur / part
        if _is_reparse_link(cur):
            return f"{label}存在目录联接或符号链接重定向（{cur}），物理归属不可信"
    try:
        if not leaf_abs.resolve().is_relative_to(anchor_abs.resolve()):
            return f"{label}物理真路径（{leaf_abs.resolve()}）越出可信锚点（{anchor_abs.resolve()}）"
    except OSError as exc:
        return f"{label}物理路径不可解析：{exc}"
    return None


def _verify_dir_physical_ownership(target_dir: Path, anchor_dir: Path, label: str) -> list[str]:
    """校验检查点子目录及其全部内部目录/文件均物理归属在 anchor_dir 内，拒绝任何目录联接或符号链接重定向。"""
    chain_err = _verify_chain_no_reparse(anchor_dir, target_dir, label)
    if chain_err:
        return [chain_err]
    if not target_dir.is_dir():
        return []
    errs: list[str] = []
    try:
        real_target = Path(str(target_dir.resolve()).removeprefix("\\\\?\\"))
    except OSError as exc:
        return [f"{label}物理路径不可解析：{exc}"]
    for dirpath, dirnames, filenames in os.walk(str(_long(target_dir)), followlinks=False):
        dp = Path(dirpath)
        keep_dirs: list[str] = []
        for dn in dirnames:
            sub = dp / dn
            if _is_reparse_link(sub):
                errs.append(f"{label}内部存在目录联接或符号链接：{sub.relative_to(_long(target_dir)).as_posix()}")
            else:
                keep_dirs.append(dn)
        dirnames[:] = keep_dirs
        for fn in filenames:
            fp = dp / fn
            if _is_reparse_link(fp):
                errs.append(f"{label}内部文件为符号链接或重定向：{fp.relative_to(_long(target_dir)).as_posix()}")
                continue
            try:
                fp_real = Path(str(fp.resolve()).removeprefix("\\\\?\\"))
                if not fp_real.is_relative_to(real_target):
                    errs.append(f"{label}内部文件物理真路径越出目录：{fp.relative_to(_long(target_dir)).as_posix()}")
            except OSError as exc:
                errs.append(f"{label}内部文件不可解析（{fn}）：{exc}")
    return errs


def verify_checkpoint_bundle(checkpoints_dir: Path, point: str, *,
                             suite_record: dict | None = None,
                             require_suite_registration: bool = False,
                             check_promoted_match: bool = False,
                             check_review_events_isolation: bool = True) -> dict:
    """测量、回流与续跑共用的检查点整组原件校验器：
    同时核对正文树、suite 登记（含 run/case/point/path 归属）、`dependencies/manifest.json` 及其全部依赖副本、
    `review/manifest.json` 及其全部已签原件与无未登记子文件，任何缺失或损坏绝不按空对象放行。
    """
    errors: list[str] = []
    pending_items: list[dict[str, str]] = []
    run_dir = checkpoints_dir.parent
    case_dir = run_dir.parent
    cases_dir = case_dir.parent
    in_suite_layout = cases_dir.name == "cases"

    # 0) 首读前根链物理归属校验：禁止 suite→cases→case→run→checkpoints 任意一级通过 Windows 目录联接或符号链接重定向；
    #    根链无法确认时当场终止，绝不继续读取 suite.json、正文树、依赖包或评审包！
    run_anchor = cases_dir.parent if in_suite_layout else run_dir
    cp_chain_err = _verify_chain_no_reparse(run_anchor, checkpoints_dir, "检查点根目录")
    if cp_chain_err:
        return {
            "ok": False,
            "physical_ownership_ok": False,
            "formal_scoring_allowed": False,
            "point": point,
            "checkpoints_dir": str(checkpoints_dir),
            "suite_registered": isinstance(suite_record, dict),
            "tree_digest": None,
            "dependencies_manifest_sha256": None,
            "review_manifest_sha256": None,
            "errors": [cp_chain_err],
            "pending_items": [],
        }

    discovered_record = suite_record
    if discovered_record is None:
        auto_rec, auto_err, in_suite_layout = _discover_suite_record_for_checkpoints(checkpoints_dir)
        if auto_err:
            errors.append(auto_err)
        discovered_record = auto_rec

    fixed = ((discovered_record or {}).get("checkpoints") or {}).get(point) if isinstance(discovered_record, dict) else None
    if isinstance(discovered_record, dict) and (in_suite_layout or require_suite_registration):
        reg_case = str(discovered_record.get("case") or discovered_record.get("case_id") or "").strip()
        if not reg_case:
            errors.append("suite 登记缺少必需字段 case")
        elif in_suite_layout and reg_case != case_dir.name:
            errors.append(f"suite 登记的 Case（{reg_case}）与检查点目录 Case（{case_dir.name}）不一致")
        current_run_id = str(discovered_record.get("run_id") or "").strip()
        fixed_run_id = str(fixed.get("run_id") or "").strip() if isinstance(fixed, dict) else ""
        init_run_id = str(discovered_record.get("initial_run_id") or "").strip() if point == "initial" else ""
        expected_run_id = fixed_run_id or init_run_id or current_run_id
        if not expected_run_id:
            errors.append("suite 登记缺少必需字段 run_id")
        elif run_dir.name != expected_run_id:
            errors.append(f"suite 登记的 {point} run_id（{expected_run_id}）与当前检查点所属运行（{run_dir.name}）不一致")
        # 仅当该检查点归属当前 run 时按 out_dir 核对；独立续更切换 run 后，initial 由自身登记 run_id 与三组绝对路径严格锚定
        if not current_run_id or expected_run_id == current_run_id:
            reg_out_present = "out_dir" in discovered_record
            reg_out = str(discovered_record.get("out_dir") or "").strip()
            if reg_out_present and not reg_out:
                errors.append("suite 登记的 out_dir 为空")
            elif reg_out:
                try:
                    if Path(reg_out).resolve() != run_dir.resolve():
                        errors.append(f"suite 登记的运行目录（{reg_out}）与当前检查点所属运行目录（{run_dir}）不一致")
                except OSError:
                    errors.append(f"suite 登记的运行目录不可解析：{reg_out}")

    if (require_suite_registration or in_suite_layout) and not isinstance(fixed, dict):
        errors.append(f"suite 登记中缺少 {point} 检查点记录")

    def _same_anchored_path(reg_p: str, expected_p: Path) -> bool:
        try:
            a_norm = os.path.normcase(os.path.abspath(reg_p))
            e_norm = os.path.normcase(os.path.abspath(str(expected_p)))
            return a_norm == e_norm and Path(reg_p).resolve() == expected_p.resolve()
        except OSError:
            return False

    expected_tree = checkpoints_dir / point
    expected_dep = checkpoints_dir / f"{point}.dependencies"
    expected_rev = checkpoints_dir / f"{point}.review"
    if isinstance(fixed, dict):
        if in_suite_layout or require_suite_registration:
            if not fixed.get("path"):
                errors.append(f"suite 登记的 {point} 快照缺少必需字段 path")
            elif not _same_anchored_path(str(fixed["path"]), expected_tree):
                errors.append(f"suite 登记的 {point} 快照路径（{fixed['path']}）与当前检查点路径（{expected_tree}）不一致")
        dep_reg_path = str((fixed.get("dependencies") or {}).get("path") or "").strip()
        if dep_reg_path:
            if not _same_anchored_path(dep_reg_path, expected_dep):
                errors.append(f"suite 登记的 {point} 依赖包路径（{dep_reg_path}）与当前检查点依赖路径（{expected_dep}）不一致")
        elif (in_suite_layout or require_suite_registration) and isinstance(fixed.get("dependencies"), dict):
            errors.append(f"suite 登记的 {point} 依赖包缺少必需字段 path")
        rev_reg_path = str((fixed.get("review") or {}).get("path") or "").strip()
        if rev_reg_path:
            if not _same_anchored_path(rev_reg_path, expected_rev):
                errors.append(f"suite 登记的 {point} 评审包路径（{rev_reg_path}）与当前检查点评审路径（{expected_rev}）不一致")
        elif (in_suite_layout or require_suite_registration) and isinstance(fixed.get("review"), dict):
            errors.append(f"suite 登记的 {point} 评审包缺少必需字段 path")
    # 0b) suite 登记物理归属或必需运行身份（case/run_id/out_dir/checkpoint/path）任一未确认时，
    #     当场在首读前终止，绝不继续打开正文树、依赖包、评审包或事件流/原生会话！
    if errors:
        return {
            "ok": False,
            "physical_ownership_ok": False,
            "formal_scoring_allowed": False,
            "point": point,
            "checkpoints_dir": str(checkpoints_dir),
            "suite_registered": isinstance(fixed, dict),
            "tree_digest": None,
            "dependencies_manifest_sha256": None,
            "review_manifest_sha256": None,
            "errors": errors,
            "pending_items": [],
        }
    # 始终从已锚定的检查点目录读取三组原件，先逐组校验物理归属（拒绝目录联接/符号链接），不通过绝不读取
    tree_dir = expected_tree
    dep_dir = expected_dep
    rev_dir = expected_rev

    tree_phys_errs = _verify_dir_physical_ownership(tree_dir, checkpoints_dir, f"检查点 {point} 固定正文快照目录")
    dep_phys_errs = _verify_dir_physical_ownership(dep_dir, checkpoints_dir, f"检查点 {point} 依赖包目录")
    rev_phys_errs = _verify_dir_physical_ownership(rev_dir, checkpoints_dir, f"检查点 {point} 评审包目录")
    errors.extend(tree_phys_errs)
    errors.extend(dep_phys_errs)
    errors.extend(rev_phys_errs)

    actual_tree_digest = ""
    if tree_phys_errs:
        pass
    elif not tree_dir.is_dir():
        errors.append(f"缺少固定正文快照目录：{tree_dir}")
    else:
        actual_tree_digest = _tree_digest(tree_dir)

    # 1) 核对 suite 登记中的正文树摘要（以及已回流记录）
    if isinstance(fixed, dict):
        reg_digest = str(fixed.get("digest") or "").strip()
        if not reg_digest:
            errors.append(f"suite 检查点登记缺少正文树 digest（{point}）")
        elif actual_tree_digest and actual_tree_digest != reg_digest:
            errors.append(f"固定正文树摘要已漂移，与 suite 登记不一致（登记 {reg_digest[:12]}，当前 {actual_tree_digest[:12]}）")
        if check_promoted_match:
            promo = ((discovered_record or {}).get("promotions") or {}).get(point)
            if isinstance(promo, dict):
                promo_sha = str(promo.get("sha256") or "").strip()
                if promo_sha and not tree_phys_errs and tree_dir.is_dir():
                    files_map = {
                        f.relative_to(_long(tree_dir)).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
                        for f in sorted(_long(tree_dir).rglob("*"))
                        if f.is_file() and not f.is_symlink()
                    }
                    actual_promo_sha = hashlib.sha256(json.dumps(files_map, sort_keys=True).encode("utf-8")).hexdigest()
                    want_match = actual_promo_sha if len(promo_sha) == 64 else actual_tree_digest
                    if want_match and promo_sha != want_match:
                        errors.append(f"固定正文树摘要与已回流记录不一致（回流 {promo_sha[:12]}，当前 {want_match[:12]}）")

    # 2) 核对 dependencies/manifest.json 与清单内每一份依赖副本（缺失或损坏绝不按空对象跳过；物理归属不通过绝不读取）
    dep_manifest_path = dep_dir / "manifest.json"
    dep_manifest_sha = ""
    dep_manifest: dict | None = None
    if dep_phys_errs:
        pass
    elif not dep_manifest_path.is_file():
        errors.append(f"缺少依赖清单：{dep_manifest_path}")
    else:
        try:
            dep_raw = dep_manifest_path.read_bytes()
            dep_manifest_sha = hashlib.sha256(dep_raw).hexdigest()
            dep_manifest = json.loads(dep_raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            errors.append(f"依赖清单不可读或 JSON 损坏：{exc}")
    if isinstance(dep_manifest, dict):
        dep_tree = str(dep_manifest.get("tree_digest") or "").strip()
        if not dep_tree:
            errors.append("依赖清单缺少 tree_digest")
        elif actual_tree_digest and dep_tree != actual_tree_digest:
            errors.append(f"依赖清单 tree_digest（{dep_tree[:12]}）与固定正文树（{actual_tree_digest[:12]}）不一致")
        if str(dep_manifest.get("status") or "") != "complete":
            pending_items.append({"kind": "dependencies", "path": str(dep_manifest_path),
                                  "reason": f"status={dep_manifest.get('status') or 'unknown'}"})
        deps_list = dep_manifest.get("dependencies")
        if not isinstance(deps_list, list):
            errors.append("依赖清单缺少 dependencies 数组")
        else:
            expected_dep_copies: set[str] = set()
            for row in deps_list:
                if not isinstance(row, dict):
                    errors.append("依赖清单包含非法条目")
                    continue
                copy_rel = str(row.get("copy") or "").replace("\\", "/").strip("/")
                row_status = str(row.get("status") or "")
                if row_status != "ok":
                    pending_items.append({"kind": "dependency_entry", "path": str(row.get("path") or copy_rel),
                                          "reason": f"status={row_status or 'unknown'}"})
                if copy_rel:
                    expected_dep_copies.add(copy_rel)
                    copy_file = dep_dir / Path(*copy_rel.split("/"))
                    if not copy_file.is_file():
                        errors.append(f"依赖清单登记的副本缺失：{copy_rel}")
                    else:
                        got_sha = hashlib.sha256(copy_file.read_bytes()).hexdigest()
                        want_sha = str(row.get("actual_sha256") or "").strip()
                        if not want_sha or got_sha != want_sha:
                            errors.append(f"依赖副本摘要漂移：{copy_rel}")
                        exp_sha = str(row.get("expected_sha256") or "").strip()
                        if exp_sha and got_sha != exp_sha:
                            errors.append(f"依赖副本与来源索引期望摘要不符：{copy_rel}")
            proj_dir = dep_dir / "project"
            if proj_dir.is_dir():
                for fp in sorted(_long(proj_dir).rglob("*")):
                    if not fp.is_file() or fp.is_symlink():
                        continue
                    rel = "project/" + fp.relative_to(_long(proj_dir)).as_posix()
                    if rel not in expected_dep_copies:
                        errors.append(f"依赖目录存在未登记额外文件：{rel}")
    if isinstance(fixed, dict):
        reg_deps = fixed.get("dependencies") or {}
        reg_dep_sha = str(reg_deps.get("manifest_sha256") or "").strip()
        if not reg_dep_sha:
            errors.append("suite 登记缺少 dependencies.manifest_sha256")
        elif dep_manifest_sha and dep_manifest_sha != reg_dep_sha:
            errors.append(f"依赖清单摘要与 suite 登记不一致（登记 {reg_dep_sha[:12]}，当前 {dep_manifest_sha[:12]}）")

    # 3) 核对 review/manifest.json、全部已签文件、无未登记文件及与正文/依赖摘要的绑定（物理归属不通过绝不读取）
    rev_manifest_sha = ""
    rev_manifest: dict | None = None
    if rev_phys_errs:
        pass
    elif not _long(rev_dir).is_dir():
        errors.append(f"缺少检查点评审包目录：{rev_dir}")
    else:
        ok_rev, rev_manifest, rev_why = _verify_signed_review_dir(rev_dir)
        rev_mpath = _long(rev_dir / "manifest.json")
        if rev_mpath.is_file():
            try:
                rev_manifest_sha = hashlib.sha256(rev_mpath.read_bytes()).hexdigest()
            except OSError:
                rev_manifest_sha = ""
        if not ok_rev or rev_manifest is None:
            errors.append(f"检查点评审包校验失败：{rev_why}")
        else:
            rev_tree = str(rev_manifest.get("tree_digest") or "").strip()
            if not rev_tree:
                errors.append("评审包 manifest 缺少 tree_digest")
            elif actual_tree_digest and rev_tree != actual_tree_digest:
                errors.append(f"评审包 tree_digest（{rev_tree[:12]}）与固定正文树（{actual_tree_digest[:12]}）不一致")
            rev_dep_sha = str(rev_manifest.get("dependencies_manifest_sha256") or "").strip()
            if not rev_dep_sha:
                errors.append("评审包 manifest 缺少 dependencies_manifest_sha256")
            elif dep_manifest_sha and rev_dep_sha != dep_manifest_sha:
                errors.append(f"评审包绑定的依赖清单摘要（{rev_dep_sha[:12]}）与当前依赖清单（{dep_manifest_sha[:12]}）不一致")
            has_win_id = "window_identity" in rev_manifest
            if ("point" in rev_manifest or has_win_id) and str(rev_manifest.get("point") or "").strip() != point:
                errors.append(f"评审包 manifest point（{rev_manifest.get('point')!r}）与检查点 {point} 不一致")
            if ("segment" in rev_manifest or has_win_id) and str(rev_manifest.get("segment") or "").strip() != point:
                errors.append(f"评审包 manifest segment（{rev_manifest.get('segment')!r}）与检查点 {point} 不一致")
            rev_files = rev_manifest.get("files") if isinstance(rev_manifest.get("files"), dict) else {}
            uce_path = _long(rev_dir / "user-choice-evidence.json")
            if has_win_id or "user-choice-evidence.json" in rev_files or uce_path.is_file():
                if "user-choice-evidence.json" not in rev_files or not uce_path.is_file():
                    errors.append("评审包缺少冻结的 user-choice-evidence.json 或未纳入 manifest 签名")
                else:
                    try:
                        uce_doc = json.loads(uce_path.read_text(encoding="utf-8"))
                    except (OSError, UnicodeDecodeError, ValueError) as exc:
                        errors.append(f"user-choice-evidence.json 不可读或损坏：{exc}")
                    else:
                        if not isinstance(uce_doc, dict):
                            errors.append("user-choice-evidence.json 顶层不是 JSON 对象")
                        else:
                            man_rid = str(rev_manifest.get("run_id") or "").strip()
                            uce_rid = str(uce_doc.get("run_id") or "").strip()
                            if man_rid and uce_rid != man_rid:
                                errors.append(f"user-choice-evidence.json run_id（{uce_rid}）与 manifest（{man_rid}）不一致")
                            man_seg = str(rev_manifest.get("segment") or point).strip()
                            uce_seg = str(uce_doc.get("segment") or "").strip()
                            if uce_seg != man_seg:
                                errors.append(f"user-choice-evidence.json segment（{uce_seg}）与 manifest（{man_seg}）不一致")
                            man_case = str(rev_manifest.get("case") or "").strip()
                            uce_case = str(uce_doc.get("case") or "").strip()
                            if man_case and uce_case and uce_case != man_case:
                                errors.append(f"user-choice-evidence.json case（{uce_case}）与 manifest（{man_case}）不一致")
            for mi in rev_manifest.get("missing_items") or []:
                if isinstance(mi, dict):
                    pending_items.append({
                        "kind": str(mi.get("kind") or "review_missing_item"),
                        "path": str(mi.get("path") or ""),
                        "reason": str(mi.get("reason") or "missing_at_checkpoint"),
                    })
    if isinstance(fixed, dict):
        reg_rev = fixed.get("review") or {}
        reg_rev_path = str(reg_rev.get("path") or "").strip()
        reg_rev_sha = str(reg_rev.get("manifest_sha256") or "").strip()
        if not reg_rev_path or not reg_rev_sha:
            errors.append("suite 登记缺少 review.path 或 review.manifest_sha256")
        elif rev_manifest_sha and rev_manifest_sha != reg_rev_sha:
            errors.append(f"评审包 manifest 摘要与 suite 登记不一致（登记 {reg_rev_sha[:12]}，当前 {rev_manifest_sha[:12]}）")

    if isinstance(discovered_record, dict):
        res = discovered_record.get("host_isolation_resolution")
        if _resolution_applies_to_segment(res, run_id=run_dir.name, segment=point):
            errors.append(f"该 run（{run_dir.name}）已被宿主确认隔离污染，禁止进入正式评分或续更")

    rev_ev_path = checkpoints_dir / f"{point}.review" / "events.jsonl"
    if (
        check_review_events_isolation
        and not errors
        and not (tree_phys_errs or dep_phys_errs or rev_phys_errs)
        and rev_ev_path.is_file()
    ):
        try:
            import measure_run  # noqa: PLC0415
            rev_iso = measure_run.scan_events_isolation(rev_ev_path, checkpoints_dir / f"{point}.review")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"检查点评审包隔离扫描失败：{exc}")
        else:
            if isolation_applies_to_segment(rev_iso, segment=point):
                segs = "、".join(rev_iso.get("contaminated_segments") or ["whole"])
                errors.append(f"检查点评审包存在已确认隔离污染（段：{segs}），禁止进入正式评分或回流")
            else:
                rev_pending = list(rev_iso.get("pending_host_check") or [])
                if rev_pending:
                    res = discovered_record.get("host_isolation_resolution") if isinstance(discovered_record, dict) else None
                    sig = _pending_isolation_signature(run_dir.name, len(rev_pending), rev_pending)
                    cleared = (
                        isinstance(res, dict)
                        and res.get("disposition") == "cleared"
                        and str(res.get("run_id") or "") == run_dir.name
                        and str(res.get("pending_signature") or "") == sig
                    )
                    if not cleared:
                        errors.append(
                            f"检查点评审包存在 {len(rev_pending)} 项未核实隔离访问（pending_host_check），"
                            "须先经宿主核实处置后再进入正式评分或回流"
                        )

    return {
        "ok": not errors,
        "physical_ownership_ok": not (tree_phys_errs or dep_phys_errs or rev_phys_errs),
        "formal_scoring_allowed": (not errors) and (not pending_items),
        "point": point,
        "checkpoints_dir": str(checkpoints_dir),
        "suite_registered": isinstance(fixed, dict),
        "tree_digest": actual_tree_digest or None,
        "dependencies_manifest_sha256": dep_manifest_sha or None,
        "review_manifest_sha256": rev_manifest_sha or None,
        "errors": errors,
        "pending_items": pending_items,
    }


def isolation_applies_to_segment(iso: dict | None, *, segment: str = "initial",
                                 run_id: str | None = None) -> bool:
    """判断隔离扫描结果或宿主裁定是否影响指定段（`initial`/`update`）。

    若 `contaminated_segments` 为空或含 `whole` 或含目标段，则影响；若仅含其它段（如仅 `update` 污染），不连坐干净 `initial`。"""
    if not isinstance(iso, dict):
        return False
    if run_id is not None and str(iso.get("run_id") or "") != str(run_id):
        return False
    contaminated = bool(iso.get("contaminated")) or (
        iso.get("disposition") in ("confirmed_contaminated", "preserved_contaminated")
        or iso.get("formal_scoring_allowed") is False
    )
    if not contaminated:
        return False
    segs = [str(s).strip() for s in (iso.get("contaminated_segments") or []) if str(s).strip()]
    return not segs or "whole" in segs or segment in segs


def _resolution_applies_to_segment(res: dict | None, *, run_id: str, segment: str) -> bool:
    """宿主确认/保全污染裁定是否影响指定 run 与检查点段（`initial`/`update`）。"""
    if not isinstance(res, dict) or not run_id:
        return False
    return isolation_applies_to_segment(res, segment=segment, run_id=str(run_id))


def _check_checkpoint_window(out_dir: Path, *, expected_run_id: str | None = None,
                             expected_turn: int | str | None = None,
                             expected_awaiting_kind: str | None = None,
                             expected_segment: str | None = None) -> tuple[dict, str | None]:
    """复核磁盘 `state.json` 与待取用回复/续跑槽仍处同一静止等待窗口，换窗即拒签。"""
    state = reconcile_worker_state(out_dir, read_state(out_dir))
    status = state.get("status")
    if status != "awaiting_reply":
        return state, f"worker 不在等待态（{status or '没在跑'}），这时复制会混进模型正在写的东西"
    if _long(out_dir / REPLY_FILE).exists() or _long(out_dir / RESUME_FILE).exists():
        return state, "已有待取用的回话或续跑请求，窗口不稳定，暂不固定快照"
    if expected_run_id is not None and str(state.get("run_id") or "") != str(expected_run_id):
        return state, f"检查点窗口 run_id 已变更（期望 {expected_run_id}，当前 {state.get('run_id')}），拒绝签发"
    if expected_turn is not None:
        cur_turn = state.get("awaiting_turn")
        if cur_turn is None or str(cur_turn) != str(expected_turn):
            return state, f"检查点等待回合已变更（期望 turn={expected_turn}，当前 turn={cur_turn}），拒绝签发"
    if expected_awaiting_kind and str(state.get("awaiting_kind") or "") != str(expected_awaiting_kind):
        return state, (f"检查点等待类型已变更（期望 {expected_awaiting_kind}，"
                       f"当前 {state.get('awaiting_kind')}），拒绝签发")
    if expected_segment:
        stage = str(state.get("checkpoint_stage") or "").strip()
        kind = str(state.get("awaiting_kind") or "").strip()
        if stage and stage != expected_segment:
            return state, f"检查点段与期望不符（期望 {expected_segment}，当前 checkpoint_stage={stage}），拒绝签发"
        if kind in ("initial_checkpoint", "update_checkpoint") and kind != f"{expected_segment}_checkpoint":
            return state, f"检查点等待类型与段不符（期望 {expected_segment}，当前 awaiting_kind={kind}），拒绝签发"
        if expected_segment == "update" and stage != "update" and kind != "update_checkpoint":
            return state, (f"当前不在 update 段（checkpoint_stage={stage or '未设'}，"
                           f"awaiting_kind={kind or '未设'}），拒绝签发 update 检查点")
    return state, None


def _freeze_review_bundle(out_dir: Path, state: dict, case_id: str, point: str, *,
                          feature: str = "", tree_digest: str = "",
                          dependencies_manifest_sha256: str = "",
                          native_sessions_dir: Path | None = None,
                          expected_window: tuple[Any, ...] | None = None) -> dict:
    """在检查点同窗固定可供只读初评的完整证据包（`checkpoints/<point>.review/`），
    在签发 manifest 之前将正文树摘要、依赖清单摘要、事件流、runtime 原始事件、提示/投料回执、
    根外活动 CU 原件、独立系统读回与原生会话一并绑定；重复固化在心跳继续且同窗未变时复用不覆盖，漂移则拒绝。"""
    dest = out_dir / "checkpoints" / f"{point}.review"
    long_dest = _long(dest)
    if expected_window is not None:
        _, win_err = _check_checkpoint_window(
            out_dir,
            expected_run_id=expected_window[0],
            expected_turn=expected_window[1],
            expected_awaiting_kind=expected_window[2],
            expected_segment=(expected_window[3] if len(expected_window) > 3 else None),
        )
        if win_err:
            return {"ok": False, "error": win_err}
    files_to_copy = ("events.jsonl", "live.jsonl", "runlog.md", "state.json")
    snapshots: dict[str, bytes] = {}
    missing_items: list[dict[str, str]] = []
    for name in files_to_copy:
        src = _long(out_dir / name)
        if src.is_file():
            try:
                snapshots[name] = src.read_bytes()
            except OSError as exc:
                missing_items.append({"kind": "core", "path": name, "reason": f"read_failed: {exc}"})
        else:
            missing_items.append({"kind": "core", "path": name, "reason": "not_present_at_checkpoint"})
    usage_src = _long(REPO_ROOT / "doc" / "usage.json")
    if usage_src.is_file():
        try:
            snapshots["usage.json"] = usage_src.read_bytes()
        except OSError as exc:
            missing_items.append({"kind": "usage", "path": "usage.json", "reason": f"read_failed: {exc}"})
    # 1) runtime 原始事件与运行身份记录（cli-runtime/*/run.json 与 run.json 一并固化进 .review）
    cli_run_id = str(state.get("cli_run_id") or "").strip()
    if cli_run_id:
        rt_ev = _long(out_dir / "cli-runtime" / cli_run_id / "events.jsonl")
        if rt_ev.is_file():
            try:
                snapshots[f"cli-runtime/{cli_run_id}/events.jsonl"] = rt_ev.read_bytes()
            except OSError as exc:
                missing_items.append({"kind": "runtime_events", "path": f"cli-runtime/{cli_run_id}/events.jsonl",
                                      "reason": f"read_failed: {exc}"})
        else:
            missing_items.append({"kind": "runtime_events", "path": f"cli-runtime/{cli_run_id}/events.jsonl", "reason": "not_present"})
    has_dsh_runtime = False
    long_out = _long(out_dir)
    for rj_path in sorted(long_out.glob("cli-runtime/*/run.json")):
        rel_rj = rj_path.relative_to(long_out).as_posix()
        try:
            raw_rj = _long(rj_path).read_bytes()
        except OSError as exc:
            missing_items.append({"kind": "runtime_run_json", "path": rel_rj, "reason": f"read_failed: {exc}"})
            continue
        snapshots[rel_rj] = raw_rj
        try:
            rj_doc = json.loads(raw_rj.decode("utf-8"))
            if not isinstance(rj_doc, dict):
                missing_items.append({"kind": "runtime_run_json", "path": rel_rj, "reason": "json_not_object"})
            elif str(rj_doc.get("cli") or rj_doc.get("adapter") or rj_doc.get("provider") or "").strip().lower() == "dsh" and str(rj_doc.get("session_id") or "").strip():
                has_dsh_runtime = True
        except (UnicodeDecodeError, ValueError) as exc:
            missing_items.append({"kind": "runtime_run_json", "path": rel_rj, "reason": f"invalid_json: {exc}"})
    for req_path in sorted(long_out.glob("cli-runtime/*/request.json")):
        rel_req = req_path.relative_to(long_out).as_posix()
        try:
            raw_req = _long(req_path).read_bytes()
        except OSError as exc:
            missing_items.append({"kind": "runtime_request_json", "path": rel_req, "reason": f"read_failed: {exc}"})
            continue
        snapshots[rel_req] = raw_req
        try:
            req_doc = json.loads(raw_req.decode("utf-8"))
            if not isinstance(req_doc, dict):
                missing_items.append({"kind": "runtime_request_json", "path": rel_req, "reason": "json_not_object"})
        except (UnicodeDecodeError, ValueError) as exc:
            missing_items.append({"kind": "runtime_request_json", "path": rel_req, "reason": f"invalid_json: {exc}"})
    root_run_json = _long(out_dir / "run.json")
    if root_run_json.is_file():
        try:
            snapshots["run.json"] = root_run_json.read_bytes()
        except OSError as exc:
            missing_items.append({"kind": "runtime_run_json", "path": "run.json", "reason": f"read_failed: {exc}"})
    # 2) 本轮实问与投料回执 + 当段 accepted 问答及初始请求冻结原件
    snapshots.update(_collect_dir_bytes(out_dir / "prompts", "prompts", missing_items=missing_items, kind="prompts"))
    upd_rec = _long(out_dir / UPDATE_DELIVERY_RECORD)
    if upd_rec.is_file():
        try:
            snapshots[UPDATE_DELIVERY_RECORD] = upd_rec.read_bytes()
        except OSError as exc:
            missing_items.append({"kind": "update_delivery", "path": UPDATE_DELIVERY_RECORD, "reason": f"read_failed: {exc}"})
    seg = str(state.get("checkpoint_stage") or point).strip() or point
    rid = str(state.get("run_id") or out_dir.name or "").strip()
    choice_ev = collect_segment_user_choice_evidence(
        case_id, run_id=rid, segment=seg,
        case_dir=out_dir.parent, run_dir=out_dir,
    )
    snapshots["user-choice-evidence.json"] = (json.dumps(choice_ev, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    # 3) 根外活动 CU 的原生证据（request/report/receipt/summary/scope/change-unit）
    root_prefix = f"{FEATURES_DIR}/{feature}/" if feature else ""
    for unit in (state.get("closure") or {}).get("units") or []:
        fpath = str(unit.get("feature_path") or "").replace("\\", "/").strip("/")
        cid = str(unit.get("change_unit_id") or unit.get("feature_id") or "").strip()
        if not fpath or not cid or (root_prefix and fpath.startswith(root_prefix)):
            continue
        cu_dir = REPO_ROOT / Path(*fpath.split("/"))
        if _long(cu_dir).is_dir():
            snapshots.update(_collect_dir_bytes(cu_dir, f"cu-evidence/{cid}", missing_items=missing_items, kind="cu_evidence"))
        else:
            missing_items.append({"kind": "cu_evidence", "path": fpath, "reason": "cu_dir_missing"})
    # 4) 独立需求系统读回
    req_sys = str(state.get("requirement_system_dir") or os.environ.get("STORY_REQUIREMENT_SYSTEM_DIR") or "").strip()
    if req_sys and _long(Path(req_sys)).is_dir():
        snapshots.update(_collect_dir_bytes(Path(req_sys), "system-snapshot", missing_items=missing_items, kind="requirement_system"))
    elif req_sys:
        missing_items.append({"kind": "requirement_system", "path": req_sys, "reason": "system_dir_missing"})
    else:
        missing_items.append({"kind": "requirement_system", "path": "", "reason": "not_configured"})
    # 5) 原生会话与采集错误标记：显式传入本次暂存目录时绝不回退 live 目录；逐件按 manifest 核取入字节、摘要与子件
    staged_mode = native_sessions_dir is not None
    ns_root = native_sessions_dir if staged_mode else (out_dir / "native-sessions")
    err_candidates = (
        (ns_root / "native-capture-error.json", ns_root.parent / "native-capture-error.json")
        if staged_mode else
        (out_dir / "native-capture-error.json", ns_root / "native-capture-error.json")
    )
    capture_err_seen = False
    for err_src in err_candidates:
        long_err = _long(err_src)
        if not long_err.is_file():
            continue
        try:
            raw_err = long_err.read_bytes()
        except OSError as exc:
            capture_err_seen = True
            missing_items.append({"kind": "native_capture_manifest_error", "path": "native-capture-error.json", "reason": f"read_failed: {exc}"})
            break
        snapshots["native-capture-error.json"] = raw_err
        capture_err_seen = True
        err_reason = "manifest_write_failed"
        try:
            edoc = json.loads(raw_err.decode("utf-8"))
            if isinstance(edoc, dict) and edoc.get("manifest_error"):
                err_reason = str(edoc["manifest_error"])
            elif not isinstance(edoc, dict):
                err_reason = "error_marker_not_object"
        except (UnicodeDecodeError, ValueError) as exc:
            err_reason = f"error_marker_invalid_json: {exc}"
        missing_items.append({"kind": "native_capture_manifest_error", "path": "native-sessions/manifest.json", "reason": err_reason})
        break
    if _long(ns_root).is_dir():
        ns_snaps = _collect_dir_bytes(ns_root, "native-sessions", missing_items=missing_items, kind="native_sessions")
        ns_snaps.pop("native-sessions/native-capture-error.json", None)
        ns_mkey = "native-sessions/manifest.json"
        if ns_mkey in ns_snaps:
            try:
                ns_doc = json.loads(ns_snaps[ns_mkey].decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                missing_items.append({"kind": "native_capture_manifest_invalid", "path": ns_mkey, "reason": f"invalid_json: {exc}"})
            else:
                if not isinstance(ns_doc, dict):
                    missing_items.append({"kind": "native_capture_manifest_invalid", "path": ns_mkey, "reason": "manifest_not_object"})
                else:
                    m_status = str(ns_doc.get("status") or "").strip().lower()
                    if m_status in ("incomplete", "capture_failed"):
                        missing_items.append({"kind": "native_capture_incomplete", "path": ns_mkey, "reason": f"status={m_status}"})
                    for nc in ns_doc.get("not_captured") or []:
                        if isinstance(nc, dict):
                            missing_items.append({
                                "kind": "native_capture_not_captured",
                                "path": f"native-sessions/{nc.get('session_id') or ''}".rstrip("/"),
                                "reason": str(nc.get("reason") or "not_captured"),
                            })
                    for s_ent in ns_doc.get("sessions") or []:
                        if not isinstance(s_ent, dict):
                            continue
                        sid = str(s_ent.get("session_id") or "").strip()
                        raw_crel = str(s_ent.get("copy_rel") or "").replace("\\", "/").strip("/")
                        if not raw_crel:
                            raw_copy = str(s_ent.get("copy") or "").replace("\\", "/").strip()
                            if raw_copy and not re.match(r"^(?:[A-Za-z]:[/\\]|/)", raw_copy) and not raw_copy.startswith("../"):
                                raw_crel = raw_copy.strip("/")
                            elif sid:
                                raw_crel = f"{sid}/session.v4.jsonl.zstd"
                        if s_ent.get("copy_rel"):
                            s_ent["copy"] = s_ent["copy_rel"]
                        for prob in s_ent.get("problems") or []:
                            missing_items.append({"kind": "native_capture_entry_problem", "path": f"native-sessions/{raw_crel or sid}", "reason": str(prob)})
                        if s_ent.get("header_matches") is False:
                            missing_items.append({"kind": "native_parent_header_mismatch", "path": f"native-sessions/{raw_crel or sid}", "reason": "header_mismatch"})
                        if raw_crel:
                            s_key = f"native-sessions/{raw_crel}"
                            if s_key not in ns_snaps:
                                missing_items.append({"kind": "manifest_claimed_parent_missing", "path": s_key, "reason": "missing_in_bundle"})
                            elif s_ent.get("sha256"):
                                got_sha = hashlib.sha256(ns_snaps[s_key]).hexdigest()
                                if got_sha != str(s_ent["sha256"]).strip():
                                    missing_items.append({"kind": "native_session_sha_mismatch", "path": s_key, "reason": "sha256_mismatch"})
                        for c_ent in s_ent.get("children") or []:
                            if not isinstance(c_ent, dict):
                                continue
                            cid = str(c_ent.get("child_id") or "").strip()
                            ch_rel = str(c_ent.get("copy_rel") or "").replace("\\", "/").strip("/")
                            if not ch_rel:
                                raw_c_copy = str(c_ent.get("copy") or "").replace("\\", "/").strip()
                                if raw_c_copy and not re.match(r"^(?:[A-Za-z]:[/\\]|/)", raw_c_copy) and not raw_c_copy.startswith("../"):
                                    ch_rel = raw_c_copy.strip("/")
                                elif sid and cid:
                                    ch_rel = f"{sid}/children/{cid}/session.v4.jsonl.zstd"
                            if c_ent.get("copy_rel"):
                                c_ent["copy"] = c_ent["copy_rel"]
                            for prob in c_ent.get("problems") or []:
                                missing_items.append({"kind": "native_capture_entry_problem", "path": f"native-sessions/{ch_rel or cid}", "reason": str(prob)})
                            if c_ent.get("parent_matches") is False:
                                missing_items.append({"kind": "native_child_parent_mismatch", "path": f"native-sessions/{ch_rel or cid}", "reason": "parentSession_mismatch"})
                            if not ch_rel:
                                missing_items.append({"kind": "native_child_missing_path", "path": f"native-sessions/{sid}/children/{cid}", "reason": "copy_rel_missing"})
                            elif f"native-sessions/{ch_rel}" not in ns_snaps:
                                missing_items.append({"kind": "manifest_claimed_child_missing", "path": f"native-sessions/{ch_rel}", "reason": "missing_in_bundle"})
                            elif c_ent.get("sha256"):
                                ch_key = f"native-sessions/{ch_rel}"
                                got_csha = hashlib.sha256(ns_snaps[ch_key]).hexdigest()
                                if got_csha != str(c_ent["sha256"]).strip():
                                    missing_items.append({"kind": "native_child_sha_mismatch", "path": ch_key, "reason": "sha256_mismatch"})
                    ns_snaps[ns_mkey] = (json.dumps(ns_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        elif not capture_err_seen:
            cli_tag = str(state.get("cli") or state.get("adapter") or state.get("provider") or "").strip().lower()
            is_non_dsh = cli_tag in {"opencode", "claude", "codex", "cursor"}
            has_parent_copies = any(k.endswith("/session.v4.jsonl.zstd") for k in ns_snaps)
            if not is_non_dsh and (has_dsh_runtime or has_parent_copies or str(state.get("cli_session_id") or "").strip()):
                missing_items.append({"kind": "native_capture_manifest_missing", "path": "native-sessions/manifest.json",
                                      "reason": "manifest_missing_at_checkpoint"})
        snapshots.update(ns_snaps)
    elif not capture_err_seen:
        cli_tag = str(state.get("cli") or state.get("adapter") or state.get("provider") or "").strip().lower()
        is_non_dsh = cli_tag in {"opencode", "claude", "codex", "cursor"}
        if staged_mode or not is_non_dsh and (has_dsh_runtime or str(state.get("cli_session_id") or "").strip()):
            missing_items.append({"kind": "native_sessions", "path": "native-sessions", "reason": "not_captured_at_window"})
        elif not is_non_dsh:
            missing_items.append({"kind": "native_sessions", "path": "native-sessions", "reason": "not_captured_at_window"})

    event_bytes = snapshots.get("events.jsonl") or b""
    event_lines = len(event_bytes.splitlines())
    file_hashes = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(snapshots.items())}
    # 忽略仅因 worker 心跳刷新的易变租约字段，保证同一静止窗口重复 checkpoint 可复用且不覆盖
    non_volatile_files = {k: v for k, v in file_hashes.items() if k != "state.json"}
    window_identity = {
        "case": case_id,
        "point": point,
        "run_id": state.get("run_id"),
        "cli_run_id": state.get("cli_run_id"),
        "session_id": state.get("cli_session_id"),
        "turn": state.get("awaiting_turn"),
        "segment": state.get("checkpoint_stage") or point,
        "tree_digest": tree_digest,
        "dependencies_manifest_sha256": dependencies_manifest_sha256,
        "requirement_system_dir": req_sys or None,
        "event_line_count": event_lines,
        "files": non_volatile_files,
    }
    manifest = {
        "schema_version": 2,
        "case": case_id,
        "point": point,
        "run_id": state.get("run_id"),
        "cli_run_id": state.get("cli_run_id"),
        "session_id": state.get("cli_session_id"),
        "turn": state.get("awaiting_turn"),
        "segment": state.get("checkpoint_stage") or point,
        "tree_digest": tree_digest,
        "dependencies_manifest_sha256": dependencies_manifest_sha256,
        "requirement_system_dir": req_sys or None,
        "event_line_count": event_lines,
        "missing_items": missing_items,
        "files": file_hashes,
        "window_identity": window_identity,
        "workspace_root": str(REPO_ROOT),
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    manifest_sha = hashlib.sha256(manifest_text.encode("utf-8")).hexdigest()
    if long_dest.exists():
        ok_signed, prev_manifest, why = _verify_signed_review_dir(dest)
        if not ok_signed or prev_manifest is None:
            return {"ok": False, "path": str(dest), "error": f"已签检查点评审包校验失败（{why}），拒绝复用或覆盖"}
        same_window = prev_manifest.get("window_identity") == window_identity
        prev_sha = hashlib.sha256(_long(dest / "manifest.json").read_bytes()).hexdigest()
        return {"ok": same_window, "path": str(dest), "manifest_sha256": prev_sha if same_window else manifest_sha,
                "event_line_count": int(prev_manifest.get("event_line_count") or event_lines),
                "missing_items": prev_manifest.get("missing_items") or [],
                **({"reused": True} if same_window else {"error": "检查点评审副本已存在且同窗内容已变化，未覆盖"})}
    if expected_window is not None:
        _, win_err = _check_checkpoint_window(
            out_dir,
            expected_run_id=expected_window[0],
            expected_turn=expected_window[1],
            expected_awaiting_kind=expected_window[2],
            expected_segment=(expected_window[3] if len(expected_window) > 3 else None),
        )
        if win_err:
            return {"ok": False, "error": win_err}
    building = dest.with_name(dest.name + ".building")
    long_building = _long(building)
    shutil.rmtree(long_building, ignore_errors=True)
    try:
        long_building.mkdir(parents=True, exist_ok=True)
        for name, data in snapshots.items():
            target = _long(building / Path(*name.split("/")))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        _long(building / "manifest.json").write_bytes(manifest_text.encode("utf-8"))
        # 复核窗口期间原件未漂移（除 state.json 可能的租约心跳外，事件流与 runlog 必须静止）
        for name in ("events.jsonl", "runlog.md"):
            src = _long(out_dir / name)
            if name in snapshots and (not src.is_file() or src.read_bytes() != snapshots[name]):
                shutil.rmtree(long_building, ignore_errors=True)
                return {"ok": False, "error": f"固定评审包期间 {name} 发生变化，请确认 worker 已静止后重试"}
        if expected_window is not None:
            _, win_err = _check_checkpoint_window(
                out_dir,
                expected_run_id=expected_window[0],
                expected_turn=expected_window[1],
                expected_awaiting_kind=expected_window[2],
                expected_segment=(expected_window[3] if len(expected_window) > 3 else None),
            )
            if win_err:
                shutil.rmtree(long_building, ignore_errors=True)
                return {"ok": False, "error": win_err}
        os.replace(str(long_building), str(long_dest))
    except OSError as exc:
        shutil.rmtree(long_building, ignore_errors=True)
        return {"ok": False, "error": f"固定检查点评审包失败：{exc}"}
    return {"ok": True, "path": str(dest), "manifest_sha256": manifest_sha,
            "event_line_count": event_lines, "missing_items": missing_items}


def cmd_checkpoint(case_id: str, point: str, *, native_sessions_dir: str | None = None,
                   expected_run_id: str | None = None,
                   expected_turn: int | str | None = None,
                   expected_awaiting_kind: str | None = None,
                   expected_segment: str | None = None) -> int:
    """把这一刻的产物与同窗只读评审证据固定成一份不可变快照 —— **评测看的是它，不是还在动的工作区**。"""
    if expected_segment is not None and str(expected_segment).strip() != point:
        print(json.dumps({"ok": False, "error": f"检查点 point（{point}）与 --expected-segment（{expected_segment}）不一致，拒绝签发"},
                         ensure_ascii=False))
        return 1
    _, out_dir, feature = _load_case(case_id)
    state, win_err = _check_checkpoint_window(
        out_dir,
        expected_run_id=expected_run_id,
        expected_turn=expected_turn,
        expected_awaiting_kind=expected_awaiting_kind,
        expected_segment=point,
    )
    if win_err:
        print(json.dumps({"ok": False, "error": win_err}, ensure_ascii=False))
        return 1
    anchor_window = (
        expected_run_id if expected_run_id is not None else state.get("run_id"),
        expected_turn if expected_turn is not None else state.get("awaiting_turn"),
        expected_awaiting_kind if expected_awaiting_kind else state.get("awaiting_kind"),
        point,
    )
    source = REPO_ROOT / FEATURES_DIR / feature
    if not source.is_dir():
        print(json.dumps({"ok": False, "error": f"需求目录不在：{source}"}, ensure_ascii=False))
        return 1
    frozen = _freeze_tree(source, out_dir / "checkpoints" / point)
    if not frozen["ok"]:
        print(json.dumps({"case": case_id, "point": point, **frozen}, ensure_ascii=False))
        return 1
    created_paths: list[Path] = []
    if not frozen.get("reused"):
        created_paths.append(Path(frozen["path"]))
    extra: dict = {}
    reports = REPO_ROOT / "doc" / "reports" / "story" / feature
    if reports.is_dir():
        kept = _freeze_tree(reports, out_dir / "checkpoints" / f"{point}.reports")
        if not kept["ok"]:
            for cp_p in reversed(created_paths):
                shutil.rmtree(_long(cp_p), ignore_errors=True)
            print(json.dumps({"case": case_id, "point": point, "reports": str(reports), **kept}, ensure_ascii=False))
            return 1
        if not kept.get("reused"):
            created_paths.append(Path(kept["path"]))
        extra.update(reports_path=kept["path"], reports_digest=kept["digest"])
    deps = _freeze_dependencies(case_id, feature, frozen["digest"], out_dir / "checkpoints" / f"{point}.dependencies", point)
    if not deps["ok"]:
        for cp_p in reversed(created_paths):
            shutil.rmtree(_long(cp_p), ignore_errors=True)
        print(json.dumps({"ok": False, "case": case_id, "point": point, "path": frozen["path"], "dependencies": deps},
                         ensure_ascii=False))
        return 1
    if not deps.get("reused"):
        created_paths.append(Path(deps["path"]))
    extra.update(dependencies_path=deps["path"], dependencies_manifest_sha256=deps["manifest_sha256"],
                 dependencies_status=deps["status"])
    ns_dir = Path(native_sessions_dir) if native_sessions_dir else None
    rev = _freeze_review_bundle(
        out_dir, state, case_id, point,
        feature=feature, tree_digest=frozen["digest"],
        dependencies_manifest_sha256=deps["manifest_sha256"],
        native_sessions_dir=ns_dir,
        expected_window=anchor_window,
    )
    if not rev["ok"]:
        for cp_p in reversed(created_paths):
            shutil.rmtree(_long(cp_p), ignore_errors=True)
        print(json.dumps({"ok": False, "case": case_id, "point": point, "path": frozen["path"], "review": rev},
                         ensure_ascii=False))
        return 1
    extra.update(review_path=rev["path"], review_manifest_sha256=rev["manifest_sha256"],
                 event_line_count=rev["event_line_count"], review_missing_items=rev.get("missing_items") or [])
    print(json.dumps({"ok": True, "case": case_id, "point": point, "path": frozen["path"],
                      "digest": frozen["digest"], **({"reused": True} if frozen.get("reused") else {}), **extra,
                      "session": state.get("cli_session_id"), "stage": state.get("checkpoint_stage"),
                      "run_id": state.get("run_id"), "turn": state.get("awaiting_turn")},
                     ensure_ascii=False))
    return 0


#: 工作区里装好的读取入口：依赖从它给出的来源索引取，测试域不另解释 source_ref
ACCESS_REL = ("doc", "extensions", "devops", "base", "hooks", "shared", "framework-access.mjs")


def _source_index(feature: str, project_root: Path | None = None) -> tuple[dict | None, dict | None, str | None]:
    """同根原生读取当前蓝图来源索引与正式请求来源（经 ES 模块导入 framework-access.mjs，不再调用已失效的 --action blueprint CLI）。"""
    root = (project_root or REPO_ROOT).resolve()
    access = root.joinpath(*ACCESS_REL)
    if not access.is_file():
        return None, None, f"工作区没有 {'/'.join(ACCESS_REL)}"
    probe = (
        "import { pathToFileURL } from 'node:url';\n"
        "import * as fs from 'node:fs';\n"
        "import * as path from 'node:path';\n"
        "const [accessFile, projRoot, feat] = process.argv.slice(1);\n"
        "const mod = await import(pathToFileURL(accessFile).href);\n"
        "const read = mod.readBlueprint(projRoot, feat, 'draft', feat);\n"
        "const reqs = typeof mod.findManagedDesignRequests === 'function' ? mod.findManagedDesignRequests(projRoot, { feature: feat }) : [];\n"
        "const extraFiles = [];\n"
        "for (const row of reqs) {\n"
        "  if (row.request_file) extraFiles.push({ path: row.request_file, role: 'managed_request', use: 'request' });\n"
        "  const pubFile = path.posix.join(path.posix.dirname(row.request_file || ''), 'publication.json');\n"
        "  if (row.request_file && fs.existsSync(path.join(projRoot, ...pubFile.split('/')))) {\n"
        "    extraFiles.push({ path: pubFile, role: 'managed_publication', use: 'publication' });\n"
        "  }\n"
        "}\n"
        "console.log(JSON.stringify({ status: read.status, source_index: read.source_index ?? null, blueprint_ref: read.blueprint_ref ?? null, extra_files: extraFiles }));\n"
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", probe, str(access), str(root), feature],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    try:
        read = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None, None, f"读来源索引失败：{(proc.stderr or proc.stdout).strip()[:400]}"
    extra = [f for f in (read.get("extra_files") or []) if isinstance(f, dict) and f.get("path")]
    if read.get("status") != "ok":
        if extra:
            return {"status": "ok", "authorityFiles": [], "projectFiles": extra}, None, f"同根蓝图原生读取 {read.get('status')}"
        return None, None, f"同根蓝图原生读取 {read.get('status')}"
    idx = read.get("source_index")
    if isinstance(idx, dict) and extra:
        proj_files = list(idx.get("projectFiles") or [])
        seen = {str(x.get("path") or "") for x in proj_files if isinstance(x, dict)}
        for ef in extra:
            if ef["path"] not in seen:
                proj_files.append(ef)
                seen.add(ef["path"])
        idx = {**idx, "projectFiles": proj_files}
    return idx, read.get("blueprint_ref"), None


def _freeze_dependencies(case_id: str, feature: str, tree_digest: str, dest: Path, kind: str) -> dict:
    """需求目录以外、这一刻设计实际依赖的工程文件，和需求树同一时刻固定：`<dest>/manifest.json` 与 `<dest>/project/<工程相对路径>`。

    依赖只取来源索引里的契约权威文件与设计依据引用的工程文件（同一份 `source_index`），需求目录里的已随需求树保全。
    逐份记原路径、用途、期望摘要、实际摘要与副本位置；读不到、摘要对不上、越出工程根的记进 problems，清单标 incomplete。
    复制前后核一次原件字节，期间变了这次不成立。同一位置已有内容相同的清单复用，内容不同不覆盖。
    """
    index, ref, why = _source_index(feature)
    root_prefix = f"{FEATURES_DIR}/{feature}/"
    rows, problems = [], ([] if why is None or why.startswith("同根蓝图原生读取 missing") else [why])
    wanted = {}
    if index:
        if index.get("status") != "ok":
            problems.append(f"来源索引 {index.get('status')}：{'；'.join(index.get('problems') or [])[:600]}")
        for f in [*(index.get("authorityFiles") or []), *(index.get("projectFiles") or [])]:
            rel = str(f.get("path") or "")
            if rel and not rel.startswith(root_prefix):
                wanted.setdefault(rel, {"path": rel, "role": f.get("role"), "use": f.get("use"),
                                        "expected_sha256": str(f.get("sha256") or "").removeprefix("sha256:") or None})
    before = {}
    for rel, row in wanted.items():
        abs_path = (REPO_ROOT / rel).resolve()
        try:
            abs_path.relative_to(REPO_ROOT)
        except ValueError:
            rows.append({**row, "status": "outside_project"})
            problems.append(f"{rel} 解析到工程根以外")
            continue
        try:
            data = abs_path.read_bytes()
        except OSError as exc:
            rows.append({**row, "status": "missing"})
            problems.append(f"{rel} 读不到（{exc}）")
            continue
        actual = hashlib.sha256(data).hexdigest()
        before[rel] = (abs_path, actual)
        status = "ok" if row["expected_sha256"] in (None, actual) else "sha_mismatch"
        if status != "ok":
            problems.append(f"{rel} 的字节与来源索引记的不同")
        rows.append({**row, "actual_sha256": actual, "copy": f"project/{rel}", "status": status})
    manifest = {"case": case_id, "feature": feature, "capture_kind": kind, "tree_digest": tree_digest,
                "blueprint_ref": ref, "blueprint_note": why, "source_index": index,
                "dependencies": sorted(rows, key=lambda r: r["path"]),
                "status": "incomplete" if problems else "complete", "problems": problems}
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    out = {"path": str(dest), "manifest_sha256": sha, "status": manifest["status"], "problems": problems}
    if dest.exists():
        same = (dest / "manifest.json").is_file() and (dest / "manifest.json").read_text(encoding="utf-8") == text
        return {**out, "ok": same, **({"reused": True} if same else
                                      {"error": "这一处已有一份内容不同的依赖清单，没有覆盖——先看清楚它是哪一次的"})}
    building = dest.with_name(dest.name + ".building")
    shutil.rmtree(_long(building), ignore_errors=True)
    try:
        for rel, (abs_path, _) in before.items():
            target = building / "project" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(abs_path, target)
        building.mkdir(parents=True, exist_ok=True)
        (building / "manifest.json").write_bytes(text.encode("utf-8"))
        changed = [rel for rel, (abs_path, digest) in before.items()
                   if hashlib.sha256(abs_path.read_bytes()).hexdigest() != digest]
        if changed:
            shutil.rmtree(_long(building), ignore_errors=True)
            return {**out, "ok": False, "error": f"复制期间依赖变了：{'、'.join(changed)}——这次依赖快照作废"}
        building.rename(dest)
    except OSError as exc:
        shutil.rmtree(_long(building), ignore_errors=True)
        return {**out, "ok": False, "error": f"复制依赖失败，已清掉半成品：{str(exc)[:600]}"}
    return {**out, "ok": True}


def _freeze_tree(source: Path, dest: Path) -> dict:
    """把一个目录固定成不可变快照：复制前后各取一次摘要，不一样判失败；同内容重入幂等，内容不同的不覆盖。"""
    before = _tree_digest(source)
    if dest.exists():
        same = _tree_digest(dest) == before
        return {"ok": same, "path": str(dest), "digest": before, "reused": same,
                **({} if same else {"error": "已有一份内容不同的快照，没有覆盖——先看清楚它是哪一次的"})}
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copytree(_long(source), _long(dest))
    except (OSError, shutil.Error) as exc:
        # 复制一半的快照比没有更糟：下一次重试会撞上「已有一份内容不同的快照」而拒绝，
        # 人只能手动去删一个他不知道为什么在那里的目录。
        shutil.rmtree(_long(dest), ignore_errors=True)
        return {"ok": False, "error": f"复制快照失败，已清掉半成品：{str(exc)[:600]}"}
    if _tree_digest(source) != before:
        shutil.rmtree(_long(dest), ignore_errors=True)
        return {"ok": False, "error": "复制期间目录变了，这次快照作废——worker 应当停着，先查是谁在写"}
    return {"ok": True, "path": str(dest), "digest": before}


def _long(path: Path) -> Path:
    """Windows 上给绝对路径加 `\\\\?\\` 前缀，越过 260 字符的老上限。

    检查点复制的是整个需求目录，而第二段的 `updates/<id>/before/` 里原样套着一份
    阶段报告（文件名带 64 位审查对象哈希），再放进 output 下好几层深的检查点目录，
    路径轻松过 300。不加前缀的话 copytree 报「系统找不到指定的路径」——
    **文件明明在，是路径太长**，报错却说成找不到，排查的人会先去怀疑文件丢了。
    """
    if os.name != "nt":
        return path
    if str(path).startswith("\\\\?\\"):
        return path
    text = str(path.resolve())
    return path if text.startswith("\\\\?\\") else Path("\\\\?\\" + text)


def _tree_digest(root: Path) -> str:
    """一棵目录的内容摘要：逐文件相对路径 + 内容哈希，排序后再哈希。

    只认内容与位置，不认时间戳——同一份东西复制一遍摘要不变，才判得出「复制期间变没变」。
    """
    parts = []
    base = _long(root)
    for f in sorted(base.rglob("*")):
        if not f.is_file() or f.is_symlink():
            continue
        parts.append(f"{f.relative_to(base).as_posix()}:{hashlib.sha256(f.read_bytes()).hexdigest()}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


#: 评审记录里每条议题的人工区：「评审结论：」三态勾选加「修改意见：」一行，到议题锚为止。
#: 真源在 `core/story/review.mjs`，这里是测试域的只读引用：它变了这里要跟着变（离线用例会红）。
HUMAN_ZONE_HEAD = "评审结论："
OPINION_HEAD = "修改意见："
VERDICTS = ("同意", "需修改", "暂缓")


def check_update_preconditions(
    case_id: str, feature: str, workspace: Path | None = None, *,
    system_dir: Path | None = None, story_build: str | None = None,
    case: dict | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    """更新投料前置守卫：若 case.yaml 的 `update_inputs` 含 `kind: system`，须产品 `publish_state` 与远端读回确证已送审/归档；
    纯 `local_material` / `review_human_zone` 无需远端归档即可进入 update。"""
    if case is None:
        case, _, _ = _load_case_definition(case_id)
    entries = (case or {}).get("update_inputs") or []
    sys_entries = [item for item in entries if isinstance(item, dict) and str(item.get("kind") or "local_material").strip() == "system"]
    if not sys_entries:
        return True, [], {"requires_submitted": False, "missing": [], "system_entries": []}
    ws = workspace or REPO_ROOT
    sys_raw = str(system_dir if system_dir is not None else os.environ.get("STORY_REQUIREMENT_SYSTEM_DIR") or "").strip()
    sys_path = Path(sys_raw) if sys_raw else None
    sb = story_build or str((CFG.get("gates") or {}).get("story_build") or "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs")
    missing = end_target.story_submitted(ws, FEATURES_DIR, feature, sys_path, story_build=sb)
    names = [str(item.get("file") or item.get("destination") or "system") for item in sys_entries]
    return not missing, missing, {"requires_submitted": True, "missing": missing, "system_entries": names}


def deliver_update_inputs(case_id: str, feature: str, out_dir: Path, review_feedback: Path | None = None,
                          supplements: list[str] | None = None) -> list[dict]:
    """第二段起跑前把变更材料投到位 —— **按它该去的地方投，不是一律丢进收件箱**。

    三种落点各有各的物理动作，混成一种就测不出真实形态：

    - `local_material`：人手上的新版文档 → 收件箱，与正常补料同一条路；
    - `review_human_zone`：评审人对各议题的表态。静态意见只写结论与意见；落到哪一条议题由宿主读过初段
      Review 后在 `review_feedback` 里按真实 D 身份指定，这里只核它与静态意见、初段 Review 对得上再写；
    - `system`：需求系统上的正文被改了 → 写进系统目录那一份（前置要求产品 `publish_state` 已确认送审/归档回执）。

    **写之前把前置条件与全部输入（含额外补料）核完**，有一项不成立就一项都不写：先解析出每一份的实际目标，
    不同内容写同一目标整批拒绝，同字节同目标合并成一次写并留来源明细。执行中途 IO 失败时分三类报：
    已投、失败（可能写了一部分，报目标现状）、未执行；已写的不回滚。投放幂等：同一份重复投只是同样的字节、同样的意见。
    **初始那一轮绝不投**。
    """
    case, _, _ = _load_case_definition(case_id)
    st_out = read_state(out_dir) if out_dir else {}
    sys_raw = str((st_out or {}).get("requirement_system_dir") or os.environ.get("STORY_REQUIREMENT_SYSTEM_DIR") or "").strip()
    sys_dir = Path(sys_raw) if sys_raw else None
    ok_pre, missing_pre, _pre_info = check_update_preconditions(case_id, feature, REPO_ROOT, system_dir=sys_dir, case=case)
    entries = case.get("update_inputs") or []
    if not ok_pre:
        planned = [{"file": str(item.get("file") or ""), "kind": str(item.get("kind") or "local_material")}
                   for item in entries if isinstance(item, dict)]
        raise UpdateDeliveryError(
            [], None, planned,
            f"不满足系统类 update_inputs 前置条件（须先存在已送审/归档回执，不得仅凭 story:local 投递）：{'；'.join(missing_pre)}",
        )
    source_root = (HERE.parent / "cases" / case_id / "update-inputs").resolve()
    feature_root = REPO_ROOT / FEATURES_DIR / feature
    inbox = (feature_root / "inbox").resolve()
    copies: list[tuple[dict, Path, Path]] = []
    zones: list[Path] = []
    for item in entries:
        name = str(item.get("file") or "").strip()
        kind = str(item.get("kind") or "local_material").strip()
        source = (source_root / name).resolve()
        if not name or not source.is_file() or source.parent != source_root:
            raise SystemExit(f"[runner] 找不到更新输入或路径越界: {case_id}: {name}")
        if kind == "review_human_zone":
            zones.append(source)
        elif kind == "system":
            target, rel = _system_target(feature, item)
            copies.append(({"file": source.name, "kind": "system", "destination": f"{feature}/{rel}"}, source, target))
        else:
            copies.append(({"file": source.name, "kind": "local_material", "destination": f"inbox/{source.name}"},
                           source, inbox / source.name))
    for source in supplement_sources(case_id, list(supplements or [])):
        copies.append(({"file": source.name, "kind": "supplement", "destination": f"inbox/{source.name}"},
                       source, inbox / source.name))
    actions: list[tuple[dict, Path, Any]] = []
    by_target: dict[Path, tuple[dict, bytes]] = {}
    for record, source, target in copies:
        data = source.read_bytes()
        # 投放记录要能回答「什么时候真的投了、投的是哪一版」：逐件留原件摘要与字节数。
        record.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        if target in by_target:
            first, same = by_target[target]
            if same != data:
                raise SystemExit(f"[runner] {first['kind']} {first['file']} 与 {record['kind']} {record['file']} "
                                 f"内容不同却都要写 {record['destination']}：一项都没写")
            first.setdefault("merged", []).append({"file": record["file"], "kind": record["kind"]})
            continue
        by_target[target] = (record, data)
        actions.append((record, target, lambda d=target, b=data: (d.parent.mkdir(parents=True, exist_ok=True), d.write_bytes(b))))
    if zones and review_feedback is None:
        raise SystemExit("[runner] 这个 Case 有评审人工区意见：读过初段 Review 后用 --review-feedback-file 指定每条意见对应的 D 议题")
    if review_feedback is not None and not zones:
        raise SystemExit("[runner] 这个 Case 没有评审人工区意见，--review-feedback-file 无处可投")
    if zones:
        record, write = _review_zone_plan(feature_root, out_dir, zones, review_feedback)
        actions.append((record, feature_root / "AR" / "review.md", write))
    done: list[dict] = []
    for index, (record, target, write) in enumerate(actions):
        try:
            write()
        except OSError as exc:
            failed = {**record, "error": str(exc), "target_now": _target_now(target)}
            _write_update_delivery(out_dir, feature, done, failed, [r for r, *_ in actions[index + 1:]])
            raise UpdateDeliveryError(done, failed, [r for r, *_ in actions[index + 1:]], f"{record['file']}：{exc}") from exc
        record["delivered_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        # 收到不是投放能证明的：逐件写明这一件的收到该去哪一类现有记录里核（见 reconcile_update_receipts）。
        record["receipt"] = _receipt_plan(record)
        if record.get("kind") == "review_human_zone":
            # 人工区意见写进的是评审记录本体：摘要取写完之后的那份，记录的是实际投出的内容。
            try:
                data = target.read_bytes()
            except OSError:
                data = b""
            record.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        done.append(record)
    _write_update_delivery(out_dir, feature, done, None, [])
    return done


#: 更新投放记录：每件投了什么、什么时候、原件摘要；收到另按各自的导入/取材记录核。
UPDATE_DELIVERY_RECORD = "update-delivery.json"
#: 投放记录格式：2 起逐件带 `receipt` 来源；1 是整个文件共用一个 `received_at_source`，
#: 它不能证明本地件已由 importer 接收，也不能证明系统件取回的是本次投放的字节。
UPDATE_DELIVERY_SCHEMA = 2


def _write_update_delivery(out_dir: Path, feature: str, done: list[dict], failed: dict | None,
                           pending: list[dict]) -> None:
    """把本次第二段投放写成 `out_dir/update-delivery.json`（原样记录，不改写工作区）。

    `delivered_at` 是装置实际写入的时刻，**不是收到的时刻**；逐件 `receipt` 写的是这一件的收到去哪一类
    现有记录里核：本地件看 importer 导入记录，系统件看本次取材回执。投放本身不被写作实际收到。
    写不进只影响证据，不影响投放结果；记录本身已经在返回值里。
    """
    payload = {
        "schema_version": UPDATE_DELIVERY_SCHEMA,
        "feature": feature,
        "recorded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "delivered": done,
        "failed": failed,
        "not_delivered": pending,
        "receipt_check": {
            "status": "not_checked",
            "sources": {
                "local_material/supplement": "importer 导入记录 AR/story-src/materials.json"
                                            "（会议材料：AR/story-src/meetings/<键>/source.json）",
                "system": "本次取材回执 AR/story-src/fetched.json 与它的批次 .receipt.json",
            },
            "note": "delivered_at 是装置写入的时刻，不是收到的时刻。投放本身不被写作实际收到；"
                    "逐件收到按各自来源的导入/取材记录核，核不到记 unknown，只有先后关系时注明粒度。",
        },
    }
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(out_dir / UPDATE_DELIVERY_RECORD, json.dumps(payload, ensure_ascii=False, indent=2))
    except OSError:
        return


def _receipt_plan(record: dict) -> dict:
    """这一件的「收到」该去哪一类现有记录里核：投放时还没有接收事件，这里只写明来源与查法。"""
    kind = record.get("kind")
    if kind in ("local_material", "supplement"):
        return {"status": "unknown", "source": "importer 导入记录",
                "look": "AR/story-src/materials.json 里 inbox_path 与原件 sha256 都对得上的版本；"
                        "会议材料看 AR/story-src/meetings/<键>/source.json 的原文件名与 sha256",
                "why": "投放本身不是收到：本次投放时还没有导入事件，收到另按导入记录核"}
    if kind == "system":
        return {"status": "unknown", "source": "本次取材回执",
                "look": "AR/story-src/fetched.json 里同名条目的 status/sha256/bytes 与它的批次 .receipt.json",
                "why": "投放本身不是收到：本次投放时还没有取材回执，收到另按本次取材记录核"}
    return {"status": "unknown", "source": None,
            "why": "这类投放没有可核的接收事件（评审记录写进产品目录，由读者直接读）"}


def _read_json_doc(path: Path) -> tuple[dict | None, str | None]:
    """读一份 JSON 记录：读不到或不是合法对象时给原因，不当成空记录。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        return None, f"读不到 {path.name}（{exc.__class__.__name__}）"
    except ValueError as exc:
        return None, f"{path.name} 不是合法 JSON（{exc}）"
    if not isinstance(data, dict):
        return None, f"{path.name} 不是 JSON 对象"
    return data, None


def _local_time(value: object) -> datetime | None:
    """记录里的时刻：投放记的是本地无时区文本，导入/取材记的是带时区 ISO；都还原成本地 naive 比较。"""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed


def _order_against(receipt_at: object, record: dict) -> str:
    """接收事件相对本次投放的先后：``after`` / ``before`` / ``unknown``。

    缺时刻或读不出时不当作「不更早」：无法比较就给 unknown，既不据此证明收到，也不据此证明没收到。
    """
    received, delivered = _local_time(receipt_at), _local_time(record.get("delivered_at"))
    if received is None or delivered is None:
        return "unknown"
    return "before" if received < delivered else "after"


def _attributable(rows: list[dict], at_key: str, record: dict) -> tuple[str, dict]:
    """同字节的多条接收记录里挑能说明本次收到的那一条，并给出它相对投放的先后。

    投放之后的接收记录才可归入本次；都更早时只能定先后；都没有时刻时不可比。
    不能把「没有时刻」当成「不更早」——那会把一次旧导入说成本次投放被接收。
    """
    orders = [(row, _order_against(row.get(at_key), record)) for row in rows]
    for order in ("after", "before", "unknown"):
        hit = [row for row, one in orders if one == order]
        if hit:
            return order, hit[-1]
    return "unknown", rows[-1]


def _local_receipt(record: dict, feature_root: Path) -> dict:
    """本地件的收到：importer 导入记录（时间与原件字节），会议材料另看会议版本登记。"""
    inbox_key = str(record.get("destination") or "")
    inbox_key = inbox_key[len("inbox/"):] if inbox_key.startswith("inbox/") else inbox_key
    sha = str(record.get("sha256") or "")
    index_path = feature_root / "AR" / "story-src" / "materials.json"
    index, error = _read_json_doc(index_path)
    rows = []
    for source in (index or {}).get("sources") or []:
        for version in source.get("versions") or []:
            if not isinstance(version, dict) or version.get("inbox_path") != inbox_key:
                continue
            original = version.get("original") or {}
            rows.append({"source_id": source.get("source_id"), "version": version.get("version"),
                         "dir": version.get("dir"), "sha256": original.get("sha256"),
                         "path": original.get("path"), "at": version.get("acquired_at")})
    same = [row for row in rows if sha and row.get("sha256") == sha]
    if same:
        order, row = _attributable(same, "at", record)
        receipt = {"source": "importer 导入记录 AR/story-src/materials.json", "at": row["at"],
                   "sha256": row["sha256"], "path": row["path"], "version": row["dir"],
                   "source_id": row["source_id"]}
        if order == "after":
            return {**receipt, "status": "received", "granularity": "exact"}
        if order == "before":
            return {**receipt, "status": "ordered_only", "granularity": "sequence_only",
                    "why": "同字节的导入记录早于本次投放：只能说明先后与字节相同，"
                           "不能证明这次投放被 importer 接收"}
        return {**receipt, "status": "unknown",
                "why": "同字节的导入记录没有可比的导入时刻，无法判断它是不是本次投放被 importer 接收"}
    if rows:
        row = rows[-1]
        return {"status": "unknown", "source": "importer 导入记录 AR/story-src/materials.json",
                "at": row.get("at"), "sha256": row.get("sha256"), "version": row.get("dir"),
                "why": f"该收件箱位置导入的是别的字节（{row.get('dir')}），"
                       "本次投放的 sha256 没有出现在导入记录里"}
    meeting = _meeting_receipt(record, feature_root, inbox_key, sha)
    if meeting:
        return meeting
    why = f"没有导入记录：AR/story-src/materials.json 里没有 inbox/{inbox_key}"
    return {"status": "unknown", "source": "importer 导入记录 AR/story-src/materials.json",
            "at": None, "why": why + (f"（{error}）" if error else "")}


def _meeting_receipt(record: dict, feature_root: Path, inbox_key: str, sha: str) -> dict | None:
    """会议材料的导入记录：`AR/story-src/meetings/<键>/source.json` 的原文件名、原件摘要与导入时刻。"""
    if not sha:
        return None
    meta_paths = sorted((feature_root / "AR" / "story-src" / "meetings").glob("*/*/source.json"))
    rows = []
    for meta_path in meta_paths:
        meta, _error = _read_json_doc(meta_path)
        if not meta or str(meta.get("sha256") or "") != sha:
            continue
        if Path(str(meta.get("file") or "")).name != Path(inbox_key).name:
            continue
        rows.append({"meta_path": meta_path, "sha256": meta.get("sha256"), "at": meta.get("acquired_at")})
    if not rows:
        return None
    order, row = _attributable(rows, "at", record)
    source = f"importer 会议版本登记 {row['meta_path'].parent.relative_to(feature_root).as_posix()}/source.json"
    receipt = {"source": source, "at": row["at"], "sha256": row["sha256"]}
    if order == "after":
        return {**receipt, "status": "received", "granularity": "exact"}
    if order == "before":
        return {**receipt, "status": "ordered_only", "granularity": "sequence_only",
                "why": "同字节的会议版本早于本次投放：只能说明先后与字节相同，不能证明这次投放被导入"}
    return {**receipt, "status": "unknown",
            "why": "同字节的会议版本没有可比的导入时刻，无法判断它是不是本次投放被导入"}


def _item_facts(item: dict) -> dict:
    """取材回执/批次明细里一件的原生身份、条目、摘要与已有字节数（原值保留，用于解释冲突）。"""
    return {key: item.get(key) for key in ("name", "ticket", "role", "status", "saved", "sha256", "bytes")}


def _under_feature(feature_root: Path, rel: object) -> Path | None:
    """记录里写的落点必须在本需求目录内；指向别处的同名文件不是这一次的批次。"""
    text = str(rel or "")
    if not text:
        return None
    path = (feature_root / text).resolve()
    try:
        path.relative_to(feature_root.resolve())
    except ValueError:
        return None
    return path


def _review_batch_of(feature_root: Path, path: Path) -> tuple[Path, str] | None:
    """一个落点的评审批次：原生评审件在 `inbox/review/<批次>/` 下，普通上游材料不在这个子树里。

    位置归一只对系统评审件做：上游正文与材料批次的 `saved` 照原合同核，不因同一次取材的
    `review_out` 指评审子树而改判。
    """
    root = feature_root.resolve()
    try:
        rel = path.relative_to(root).as_posix()
    except ValueError:
        return None
    parts = rel.split("/")
    if len(parts) < 4 or parts[:2] != ["inbox", "review"]:
        return None
    batch = (root / Path(*parts[:3])).resolve()
    return batch, batch.relative_to(root).as_posix()


def _review_location_conflicts(feature_root: Path, saved_rel: str, batch_path: Path, batch_rel: str,
                               doc: dict, items: list[dict], review_out: object,
                               conflicts: list[dict], *, role: object = None) -> None:
    """原生身份与落点/评审批次归一：先核双边 saved 与原生 role，再判是否适用评审批次。

    1. 总/批两边都给出 saved 时先归一并比较（相对/绝对等价写法视为同一原件；逃出需求根不认）；
       不管总回执 saved 指向普通目录还是评审子树，与批次条目 saved 对不上都留两边原值记冲突。
    2. 先比较总/批原生 role：仅在两边给出一致的非空 role，且当前 fetched 总条目与匹配批条目各自
       给出可归一的同一合法普通落点（不在 `inbox/review/<批次>/`）时，才证明普通上游身份并豁免
       评审批次核对；单边声称普通 role、两边 role 相异、普通 role 落在评审子树，或带 role 的当前
       普通件在匹配批条目缺少/置空 saved，均留字段、两边原值与来源记冲突且不豁免评审批次。
    3. 评审件（未证明普通身份且任一边落 `inbox/review/<批次>/` 或存在 review_out）的批次条目缺 saved
       同样记冲突；存在 review_out 时须归一等于该原件所属评审批次。旧格式双方缺可选字段（无 role、
       不在评审子树且无 review_out）不凭空增加义务。
    """
    total_source = "AR/story-src/fetched.json 的条目 saved"
    total_review = _review_batch_of(feature_root, batch_path)
    total_out = str(review_out or "").strip()
    batch_out = str(doc.get("review_out") or "").strip()

    saved_mismatch = False
    missing_saved_raws: list[object] = []
    nonempty_saved_values: list[str] = []
    for item in items:
        raw_val = item.get("saved")
        norm = str(raw_val or "").strip()
        if not norm:
            if raw_val not in missing_saved_raws:
                missing_saved_raws.append(raw_val)
        elif norm not in nonempty_saved_values:
            nonempty_saved_values.append(norm)

    batch_reviews: list[tuple[Path, str]] = []
    for raw in nonempty_saved_values:
        got_path = _under_feature(feature_root, raw)
        if got_path is not None:
            got_review = _review_batch_of(feature_root, got_path)
            if got_review is not None:
                batch_reviews.append(got_review)
        if got_path is None or got_path != batch_path:
            saved_mismatch = True
            conflicts.append({
                "field": "saved", "want": saved_rel, "got": raw,
                "total": {"source": total_source, "value": saved_rel},
                "batch": {"source": f"{batch_rel} 的条目 saved", "value": raw},
            })

    # 总条目 saved 经 _batch_receipt 已归一到 batch_path；再确认所有匹配批条目均有可归一的同一落点
    bilateral_saved_proven = bool(items) and not missing_saved_raws and not saved_mismatch

    total_role = str(role or "").strip() or None
    batch_roles = list(dict.fromkeys((str(item.get("role") or "").strip() or None) for item in items))
    has_any_role = (total_role is not None) or any(r is not None for r in batch_roles)
    role_conflict = False
    for b_role in batch_roles:
        if b_role != total_role:
            role_conflict = True
            conflicts.append({
                "field": "role", "want": total_role, "got": b_role,
                "total": {"source": "AR/story-src/fetched.json 的条目 role", "value": total_role},
                "batch": {"source": f"{batch_rel} 的条目 role", "value": b_role},
            })
    in_review_tree = (total_review is not None) or bool(batch_reviews)
    if has_any_role and in_review_tree:
        role_conflict = True
        conflicts.append({
            "field": "role", "want": None, "got": total_role or next(r for r in batch_roles if r is not None),
            "total": {"source": "AR/story-src/fetched.json 的条目 role", "value": total_role},
            "batch": {"source": f"{batch_rel} 的条目 role",
                      "value": batch_roles[0] if len(batch_roles) == 1 else batch_roles},
        })

    ordinary_proven = (not role_conflict and bilateral_saved_proven and not in_review_tree
                       and total_role is not None and batch_roles == [total_role])
    is_review = in_review_tree or (not ordinary_proven and bool(total_out or batch_out))

    if missing_saved_raws and (is_review or has_any_role):
        for raw_missing in missing_saved_raws:
            conflicts.append({
                "field": "saved", "want": saved_rel, "got": raw_missing,
                "total": {"source": total_source, "value": saved_rel},
                "batch": {"source": f"{batch_rel} 的条目 saved", "value": raw_missing},
            })

    if not is_review:
        return

    expected_dir = total_review[0] if total_review is not None else batch_path.parent
    expected_rel = (total_review[1] if total_review is not None
                    else batch_path.parent.relative_to(feature_root.resolve()).as_posix())
    got = _under_feature(feature_root, total_out) if total_out else None
    if total_out and (total_review is None or got is None or got != expected_dir):
        conflicts.append({
            "field": "review_out", "want": expected_rel, "got": total_out,
            "total": {"source": "AR/story-src/fetched.json 的 review_out", "value": total_out},
            "batch": {"source": f"{batch_rel} 的 review_out", "value": doc.get("review_out")},
        })
    got = _under_feature(feature_root, batch_out) if batch_out else None
    if batch_out and batch_out != total_out and (total_review is None or got is None or got != expected_dir):
        conflicts.append({
            "field": "review_out", "want": expected_rel, "got": batch_out,
            "total": {"source": "AR/story-src/fetched.json 的 review_out", "value": total_out or None},
            "batch": {"source": f"{batch_rel} 的 review_out", "value": batch_out},
        })


def _conflict_text(conflict: dict) -> str:
    """冲突的两边原值：位置冲突写明两份记录各写了什么，身份冲突照旧写本次与批次。"""
    if "total" in conflict and "batch" in conflict:
        return (f"{conflict['field']} 总回执 {conflict['total']['value']!r}"
                f"（{conflict['total']['source']}）、批次 {conflict['batch']['value']!r}"
                f"（{conflict['batch']['source']}）")
    return f"{conflict['field']} 本次 {conflict['want']!r}、批次 {conflict['got']!r}"


def _batch_receipt(feature_root: Path, saved: object, fetched_at: object, name: str, sha: str, *,
                   bytes_: object = None, ticket: object = None, req_no: str,
                   review_out: object = None, role: object = None) -> dict:
    """系统件的本次取材批次回执：核批次时刻、批次与条目的原生身份、状态、摘要与已有字节数。

    返回 `{status: verified/missing/mismatch, path, why, conflicts}`。批次回执读不出、落点不在本需求目录、
    同次的时间/需求单号/条目主人/状态/摘要/字节数任一对不上都记不闭合，`conflicts` 留两边的原值；
    不在本次需求目录、或读不到对应批次，都只说明这一份证据不闭合，不据此否定收件本身。
    系统评审件另归一三处落点（总回执 saved、批次条目 saved、存在的 review_out）：前两者要指同一原件，
    review_out 要是原件所属的评审批次；对不上时两边原值与来源一并留在 `conflicts`。
    """
    saved_rel = str(saved or "")
    if not saved_rel:
        return {"status": "missing", "path": None, "why": "回执没写这一件落盘位置", "conflicts": None}
    batch_path = _under_feature(feature_root, saved_rel)
    if batch_path is None:
        return {"status": "mismatch", "path": saved_rel,
                "why": "回执写的落盘位置不在本次需求目录下，不能证明是这一次的批次",
                "conflicts": [{"field": "saved", "want": saved_rel, "got": str(feature_root)}]}
    batch_receipt = batch_path.parent / ".receipt.json"
    batch_rel = batch_receipt.relative_to(feature_root.resolve()).as_posix()
    doc, error = _read_json_doc(batch_receipt)
    if doc is None:
        return {"status": "missing", "path": batch_rel, "why": error or "批次回执不存在", "conflicts": None}
    conflicts: list[dict] = []

    def conflict(field: str, want: object, got: object) -> None:
        conflicts.append({"field": field, "want": want, "got": got})

    if doc.get("fetchedAt") != fetched_at:
        conflict("fetchedAt", fetched_at, doc.get("fetchedAt"))
    if doc.get("reqNo") not in (None, "") and str(doc["reqNo"]) != req_no:
        conflict("reqNo", req_no, doc.get("reqNo"))
    items = [i for i in doc.get("items") or [] if isinstance(i, dict) and i.get("name") == name]
    want = _item_facts({"name": name, "ticket": ticket, "status": "fetched", "sha256": sha, "bytes": bytes_})
    if not items:
        conflict("item", want, None)
    else:
        if len({json.dumps(_item_facts(i), ensure_ascii=False, sort_keys=True) for i in items}) > 1:
            conflict("item", want, [_item_facts(i) for i in items])
        item = items[0]
        if item.get("status") != "fetched":
            conflict("status", "fetched", item.get("status"))
        if item.get("sha256") != sha:
            conflict("sha256", sha, item.get("sha256"))
        if bytes_ is not None and item.get("bytes") is not None and item["bytes"] != bytes_:
            conflict("bytes", bytes_, item.get("bytes"))
        expected_ticket = ticket if ticket not in (None, "") else req_no
        if item.get("ticket") not in (None, "") and item["ticket"] != expected_ticket:
            conflict("ticket", expected_ticket, item.get("ticket"))
    _review_location_conflicts(feature_root, saved_rel, batch_path, batch_rel, doc, items, review_out, conflicts, role=role)
    if conflicts:
        return {"status": "mismatch", "path": batch_rel, "conflicts": conflicts,
                "why": "同次记录对不上：" + "；".join(_conflict_text(c) for c in conflicts)}
    return {"status": "verified", "path": batch_rel, "why": None, "conflicts": None}


def _negative_batch_conflict(feature_root: Path, receipt: dict, expected_req: str, name: str,
                             fetched_at: object) -> dict | None:
    """否定回执（absent/failed）的关联批次是否说同一件被取回。

    只认同一次（批次时刻相同）、同一需求单、同一件的批次明细；批次不存在或说的不是这一件时返回 None，
    不为本来没有落盘文件的合法否定回执虚设文件义务。
    """
    review_out = str(receipt.get("review_out") or "")
    if not review_out:
        return None
    batch_dir = _under_feature(feature_root, review_out)
    if batch_dir is None:
        return None
    doc, _error = _read_json_doc(batch_dir / ".receipt.json")
    if doc is None or doc.get("fetchedAt") != fetched_at:
        return None
    if doc.get("reqNo") not in (None, "") and str(doc["reqNo"]) != expected_req:
        return None
    item = next((i for i in doc.get("items") or []
                 if isinstance(i, dict) and i.get("name") == name
                 and i.get("status") == "fetched" and i.get("sha256")), None)
    if item is None:
        return None
    return {"path": f"{review_out.rstrip('/')}/.receipt.json", "status": item.get("status"),
            "sha256": item.get("sha256"), "bytes": item.get("bytes")}


def _system_receipt(record: dict, feature_root: Path) -> dict:
    """系统件的收到：本次取材回执的状态、时间、原件字节，外加该件的批次回执。

    先核三份记录的原生身份与已有字节数：投放目标在哪个需求单下、总回执的 reqNo、同名条目的 ticket 与
    字节数。同一件有多条互相矛盾的条目、或条目归属别的需求时，保留两边的原值记 unknown——不优先 fetched，
    也不取第一个同名条目。身份与摘要不矛盾时再看批次回执（时刻/单号/条目/状态/摘要/字节数）和事件相对
    投放的时间：批次回执缺失或对不上时证据不闭合，记 unknown；系统评审件另归一三处落点（总回执 saved、
    批次条目 saved、存在的 review_out），对不上同样记 unknown 并留两边原值；回执早于投放只有先后，记
    `ordered_only`；回执没有可比时刻不可判，记 unknown。只有可归入本次投放（回执时刻不早于投放）且没有被
    同次关联批次推翻的 `absent` / `failed` 才记本次 `not_received`——更早的否定回执不是这一次的证据。
    """
    dest = str(record.get("destination") or "").replace("\\", "/")
    name = Path(dest).name
    expected_req = feature_root.name
    sha = str(record.get("sha256") or "")
    receipt_path = feature_root / "AR" / "story-src" / "fetched.json"
    receipt, error = _read_json_doc(receipt_path)
    source = "本次取材回执 AR/story-src/fetched.json"
    if receipt is None:
        return {"status": "unknown", "source": source, "at": None,
                "why": f"读不到本次取材回执（{error}）" if error else "没有本次取材回执"}
    fetched_at = receipt.get("fetchedAt")
    identity: list[dict] = []
    if dest and dest.split("/")[0] != expected_req:
        identity.append({"field": "destination", "want": expected_req, "got": dest})
    total_req = receipt.get("reqNo")
    if total_req not in (None, "") and str(total_req) != expected_req:
        identity.append({"field": "reqNo", "want": expected_req, "got": total_req})
    candidates = [i for i in receipt.get("items") or [] if isinstance(i, dict) and i.get("name") == name]
    if identity and not candidates:
        return {"status": "unknown", "source": source, "at": fetched_at, "identity": identity,
                "why": "本次取材回执与投放目标不是同一个需求：" + "；".join(
                    f"{c['field']} 本次 {c['want']!r}、回执 {c['got']!r}" for c in identity)}
    if not candidates:
        return {"status": "unknown", "source": source, "at": fetched_at,
                "why": f"没有本次取材回执里 {name} 这一件"}
    unique: list[dict] = []
    for item in candidates:
        if item not in unique:
            unique.append(item)
    if len({json.dumps(_item_facts(i), ensure_ascii=False, sort_keys=True) for i in unique}) > 1:
        return {"status": "unknown", "source": source, "at": fetched_at,
                "items": [_item_facts(i) for i in unique],
                "why": f"本次取材回执里 {name} 有多条互相矛盾的条目（"
                       + "、".join(f"{i.get('status') or '缺失'}" for i in unique)
                       + "），无法确定哪一条是这一次的收件"}
    item = unique[0]
    ticket = item.get("ticket")
    if ticket not in (None, "") and str(ticket) != expected_req:
        identity.append({"field": "ticket", "want": expected_req, "got": ticket})
    if record.get("bytes") is not None and item.get("bytes") is not None and item["bytes"] != record["bytes"]:
        identity.append({"field": "bytes", "want": record["bytes"], "got": item["bytes"]})
    if identity:
        return {"status": "unknown", "source": source, "at": fetched_at,
                "identity": identity, "item": _item_facts(item),
                "why": "本次取材回执与投放目标对不上：" + "；".join(
                    f"{c['field']} 本次 {c['want']!r}、回执 {c['got']!r}" for c in identity)}
    status = item.get("status")
    base = {"source": source, "at": fetched_at, "sha256": item.get("sha256"),
            "bytes": item.get("bytes"), "saved": item.get("saved"), "ticket": ticket,
            **({"review_out": receipt.get("review_out")} if receipt.get("review_out") else {})}
    if status == "fetched":
        if not item.get("sha256"):
            return {**base, "status": "unknown",
                    "why": f"本次取材回执记 {name} 已取回，但没有摘要，核不了是不是投放的字节"}
        if item["sha256"] != sha:
            return {**base, "status": "unknown",
                    "why": "本次取回的字节与投放的不是同一版（回执 sha256 不同）"}
        batch = _batch_receipt(feature_root, item.get("saved"), fetched_at, name, sha,
                               bytes_=item.get("bytes"), ticket=ticket, req_no=expected_req,
                               review_out=receipt.get("review_out"), role=item.get("role"))
        facts = {**base, "batch_receipt": batch["path"], "batch": batch["status"]}
        if batch["status"] != "verified":
            return {**facts, "status": "unknown", "batch_why": batch["why"],
                    **({"conflicts": batch["conflicts"]} if batch.get("conflicts") else {}),
                    "why": f"本次取材的批次回执核不了（{batch['status']}）：{batch['why']}；"
                           "没有它不能确证取回的是本次投放的字节"}
        order = _order_against(fetched_at, record)
        if order == "after":
            return {**facts, "status": "received", "granularity": "exact"}
        if order == "before":
            return {**facts, "status": "ordered_only", "granularity": "sequence_only",
                    "why": "本次取材回执的时刻早于本次投放：只能说明先后与字节相同，"
                           "不能证明取回的就是这次投放的字节"}
        return {**facts, "status": "unknown",
                "why": "本次取材回执没有可比的时刻，无法判断取回是否在本次投放之后"}
    if status in ("absent", "failed"):
        conflict = _negative_batch_conflict(feature_root, receipt, expected_req, name, fetched_at)
        if conflict:
            return {**base, "status": "unknown", "total_status": status,
                    **({"note": item.get("note")} if item.get("note") else {}),
                    "conflict_batch": conflict,
                    "why": f"本次取材回执记 {name} 为 {status}，但同次关联批次明细记它已取回"
                           f"（sha256 {conflict['sha256']}）：同次同件相互矛盾，不能确定这一次的收件"}
        note = f"本次取材回执记 {name} 为 {status}" + (f"：{item.get('note')}" if item.get("note") else "")
        order = _order_against(fetched_at, record)
        if order == "after":
            return {"status": "not_received", "source": source, "at": fetched_at, "why": note}
        if order == "before":
            return {"status": "unknown", "source": source, "at": fetched_at,
                    "why": f"本次取材回执早于本次投放：它记的 {status} 不能归入本次投放，不记本次没收到"}
        return {"status": "unknown", "source": source, "at": fetched_at,
                "why": f"本次取材回执没有可比的时刻，不能确认它记的 {status} 是不是本次投放的收件"}
    if status == "same":
        return {"status": "ordered_only", "source": source, "at": fetched_at, "sha256": item.get("sha256"),
                "granularity": "sequence_only",
                "why": "本次取材判为 same、没有落盘：只能说明字节与本地已有件相同，不能证明取回的是本次投放"}
    return {"status": "unknown", "source": source, "at": fetched_at,
            "why": f"本次取材回执里 {name} 的状态是 {status or '缺失'}，核不了收到"}


def _resolve_receipt(record: dict, feature_root: Path) -> dict:
    """一件投放的收到：按它的来源（本地导入 / 系统取材）核，投放时刻不参与证明收到。"""
    if not record.get("sha256"):
        return {"status": "unknown", "source": None,
                "why": "旧格式投放记录没有逐件原件摘要，无法与导入/取材记录对上"}
    kind = record.get("kind")
    if kind in ("local_material", "supplement"):
        return _local_receipt(record, feature_root)
    if kind == "system":
        return _system_receipt(record, feature_root)
    return {"status": "unknown", "source": None,
            "why": "这类投放没有可核的接收事件（投放记录只证明写入）"}


def reconcile_update_receipts(out_dir: Path, feature_root: Path) -> dict | None:
    """把 `update-delivery.json` 的逐件「收到」按两种现有来源核对后写回，返回核对摘要。

    **投放 ≠ 收到**：`delivered_at` 只证明装置写了哪一份字节。本地件（`local_material`/`supplement`，
    投进收件箱）按 importer 的导入记录核时间与原件字节；系统件（投进需求系统、由模型 fetch 取回）按本次
    取材回执的状态、时间、原件字节与批次回执核，并复用三份记录的原生身份：投放目标在哪个需求单下、总回执
    的 `reqNo`、同名条目的 `ticket` 与已有字节数。逐件先核身份、条目、摘要、证据一致性和事件相对投放的
    时间，再给精度与结论：**同次同件相互矛盾时保留两边的原值并记 `unknown`**（不优先 fetched、也不取第一个
    同名条目）；系统评审件的三处落点（总回执 `saved`、批次条目 `saved`、存在的 `review_out`）归一后对不上
    同样记 `unknown`；批次回执缺失或对不上、或没有可靠时序都记 `unknown`；同字节的接收记录早于本次投放只有
    先后关系，记 `ordered_only` 并注明粒度。只有**可归入本次投放**（回执不早于投放）且没有被同次关联批次
    推翻的否定回执才记 `not_received`；查过但没有对应事件记 `unknown`，不说成没收到。旧格式（schema 1）的统一
    `received_at_source` 不作为逐件依据，原值另存 `legacy_received_at_source`。没有投放记录时返回 None。
    """
    path = out_dir / UPDATE_DELIVERY_RECORD
    if not path.is_file():
        return None
    payload, error = _read_json_doc(path)
    if payload is None:
        return {"status": "unreadable", "path": str(path), "error": error}
    legacy_from = payload.get("schema_version")
    legacy = legacy_from != UPDATE_DELIVERY_SCHEMA or "received_at_source" in payload
    if payload.get("received_at_source"):
        payload["legacy_received_at_source"] = payload.pop("received_at_source")
    items = payload.get("delivered") or []
    counts = {"received": 0, "unknown": 0, "not_received": 0, "ordered_only": 0}
    for record in items:
        if not isinstance(record, dict):
            continue
        record["receipt"] = _resolve_receipt(record, feature_root)
        counts[record["receipt"]["status"]] = counts.get(record["receipt"]["status"], 0) + 1
    payload["schema_version"] = UPDATE_DELIVERY_SCHEMA
    if legacy:
        payload.setdefault("legacy", {}).update({
            "schema_version": legacy_from,
            "note": "旧格式的统一 received_at_source 不能证明本地件被导入、也不能证明系统件取回的是本次字节，"
                    "不作为逐件收到依据；原值另存 legacy_received_at_source",
        })
    payload["receipt_check"] = {
        **(payload.get("receipt_check") or {}),
        "status": "checked",
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "counts": counts,
        "note": "delivered_at 是装置写入的时刻，不是收到的时刻。received 逐件按导入/取材记录核；"
                "unknown 是查过但没有对应事件或证据不闭合（批次回执缺失/对不上、时刻不可比），不是没收到；"
                "ordered_only 只有先后关系可用；not_received 只取可归入本次投放的否定回执。",
    }
    summary = {"status": "checked", "feature": payload.get("feature"), "items": len(items), **counts,
               **({"legacy": True} if legacy else {})}
    try:
        _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2))
    except OSError as exc:
        summary["write_error"] = f"{exc.__class__.__name__}: {exc}"
    return summary


def _target_now(target: Path) -> dict | str:
    """失败那一项的目标现在的样子：在不在、大小、摘要；读不到就是 unknown，不说成没写。"""
    try:
        if not target.exists():
            return {"exists": False}
        data = target.read_bytes()
        return {"exists": True, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    except OSError:
        return "unknown"


class UpdateDeliveryError(Exception):
    """执行期 IO 失败：已投（done）、失败且可能写了一部分（failed，带目标现状）、未执行（pending），不伪称零写入。"""

    def __init__(self, done: list[dict], failed: dict, pending: list[dict], error: str) -> None:
        super().__init__(error)
        self.done, self.failed, self.pending, self.error = done, failed, pending, error


def _static_opinions(zones: list[Path]) -> list[dict]:
    """全部人工区意见源按声明顺序、条目顺序连续编号（source_item 从 1 起）：只是已有输入的位置，不是业务 ID。"""
    out = []
    for source in zones:
        items = yaml.safe_load(source.read_text(encoding="utf-8")) or []
        if not isinstance(items, list):
            raise SystemExit(f"[runner] {source.name} 要是意见列表")
        for item in items:
            verdict, opinion = str(item.get("verdict") or "").strip(), str(item.get("opinion") or "").strip()
            if verdict not in VERDICTS or not opinion:
                raise SystemExit(f"[runner] {source.name} 第 {len(out) + 1} 条：结论要是 {' / '.join(VERDICTS)}，意见不能空")
            out.append({"source_item": len(out) + 1, "file": source.name, "verdict": verdict, "opinion": opinion})
    return out


def _human_zones(lines: list[str]) -> dict[str, tuple[int, int]]:
    """评审记录里每个 D 议题的人工区：从「评审结论：」到这一条的 decision 标记之前。D 标记重复的记成 None。"""
    out: dict[str, tuple[int, int] | None] = {}
    start = 0
    for k, line in enumerate(lines):
        if line.startswith("#### "):
            start = k
        m = re.match(r"^<!-- decision: (\S+) -->$", line.strip())
        if m:
            head = next((i for i in range(start, k) if lines[i].strip() == HUMAN_ZONE_HEAD), None)
            out[m.group(1)] = None if m.group(1) in out else ((head, k) if head is not None else (-1, k))
    return out


def _machine_view(lines: list[str]) -> list[str]:
    """人工区抹去之后的评审记录：初段与工作区的机器区按它逐字比。"""
    masked = list(lines)
    for span in _human_zones(lines).values():
        if span and span[0] >= 0:
            masked[span[0]:span[1]] = ["<人工区>"] * (span[1] - span[0])
    return masked


def _review_zone_plan(feature_root: Path, out_dir: Path, zones: list[Path], feedback_file: Path) -> tuple[dict, Any]:
    """只读核完人工区意见再给出一次写入：source_item 恰好覆盖、结论与意见等于静态意见、D 身份唯一且属于初段那份 Review。"""
    static = _static_opinions(zones)
    try:
        given = yaml.safe_load(Path(feedback_file).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise SystemExit(f"[runner] 人工区意见文件读不出：{exc}") from exc
    if not isinstance(given, list) or not given:
        raise SystemExit("[runner] 人工区意见文件要是非空列表，每条 {source_item, decision_id, verdict, opinion}")
    problems: list[str] = []
    by_item: dict[int, dict] = {}
    for item in given:
        n = item.get("source_item") if isinstance(item, dict) else None
        if not isinstance(n, int) or n in by_item:
            problems.append(f"source_item {n!r} 不是整数或重复")
        else:
            by_item[n] = item
    want = {s["source_item"] for s in static}
    if set(by_item) != want:
        problems.append(f"source_item 要恰好覆盖 {sorted(want)}，给的是 {sorted(by_item)}")
    for s in static:
        item = by_item.get(s["source_item"]) or {}
        if item and (str(item.get("verdict") or "").strip(), str(item.get("opinion") or "").strip()) != (s["verdict"], s["opinion"]):
            problems.append(f"source_item {s['source_item']} 的结论或意见与 {s['file']} 里的原意见不同")
        if item and not str(item.get("decision_id") or "").strip():
            problems.append(f"source_item {s['source_item']}（{s['opinion']}）没有对应的 D 议题：没投，"
                            "这条意见的正常承接路径交维护设计者裁定")
    ids = [str((by_item.get(n) or {}).get("decision_id") or "").strip() for n in sorted(by_item)]
    if len([i for i in ids if i]) != len({i for i in ids if i}):
        problems.append(f"decision_id 有重复：{'、'.join(ids)}")
    review = feature_root / "AR" / "review.md"
    initial = out_dir / "checkpoints" / "initial" / "AR" / "review.md"
    if not review.is_file() or not initial.is_file():
        raise SystemExit(f"[runner] 投人工区要工作区的 AR/review.md 与初段快照里的那份都在（{review}；{initial}）")
    raw = review.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.replace("\r\n", "\n").split("\n")
    if _machine_view(lines) != _machine_view(initial.read_bytes().decode("utf-8").replace("\r\n", "\n").split("\n")):
        problems.append("工作区 AR/review.md 的机器区与初段快照不一致：要投的是待 update 的那一份初段稿")
    zones_at = _human_zones(lines)
    edits: list[tuple[int, int, str, str]] = []
    for s in static:
        item = by_item.get(s["source_item"]) or {}
        d = str(item.get("decision_id") or "").strip()
        if not d:
            continue
        span = zones_at.get(d, "missing")
        if span == "missing" or span is None:
            problems.append(f"{d} 在初段 Review 里{'没有' if span == 'missing' else '不止一个'}议题标记")
            continue
        head, end = span
        found = {v: [k for k in range(head + 1, end) if lines[k].strip() in (f"- [ ] {v}", f"- [x] {v}")]
                 for v in VERDICTS} if head >= 0 else {}
        notes = [k for k in range(head + 1, end) if lines[k].startswith(OPINION_HEAD)] if head >= 0 else []
        if head < 0 or any(len(rows) != 1 for rows in found.values()) or len(notes) != 1:
            problems.append(f"{d} 的人工区三态与修改意见行要各恰好一行（缺了或重复了）")
            continue
        boxes, note = {v: rows[0] for v, rows in found.items()}, notes[0]
        ticked = [v for v, k in boxes.items() if lines[k].strip().startswith("- [x]")]
        written = lines[note][len(OPINION_HEAD):].strip()
        extra = [lines[k] for k in range(note + 1, end) if lines[k].strip()]
        if (ticked or written or extra) and (ticked, written, extra) != ([s["verdict"]], s["opinion"], []):
            problems.append(f"{d} 的人工区已有不同的人工意见，保留不覆盖（投递冲突）")
            continue
        edits.append((d, note, "opinion", s["opinion"]))
        for v, k in boxes.items():
            edits.append((d, k, v, s["verdict"]))
    if problems:
        raise SystemExit("[runner] 人工区意见没投（一项都没写）：" + "；".join(problems))

    def write() -> None:
        out = list(lines)
        for _, k, a, b in edits:
            if a == "opinion":
                out[k] = OPINION_HEAD + b
            else:
                out[k] = out[k].replace("- [x]", "- [ ]", 1) if a != b else out[k].replace("- [ ]", "- [x]", 1)
        review.write_bytes(newline.join(out).encode("utf-8"))

    targets = sorted({d for d, *_ in edits})
    return {"file": Path(feedback_file).name, "kind": "review_human_zone", "destination": f"AR/review.md {'、'.join(targets)} 人工区"}, write


def _system_target(feature: str, item: dict) -> tuple[Path, str]:
    """需求系统里那张单的落点：只读核环境与越界。"""
    system = os.environ.get("STORY_REQUIREMENT_SYSTEM_DIR", "").strip()
    if not system:
        raise SystemExit("[runner] 这条更新输入要写需求系统，但没有 STORY_REQUIREMENT_SYSTEM_DIR")
    rel = str(item.get("destination") or "design.md").strip()
    target = (Path(system) / feature / rel).resolve()
    if Path(system).resolve() not in target.parents:
        raise SystemExit(f"[runner] 更新输入的系统落点越界: {rel}")
    return target, rel


def _pending_isolation_signature(run_id: str, pending_count: int, pending_items: list[dict[str, Any]]) -> str:
    """与 run_multi_case 同口径的完整待核隔离事件摘要（不截断前 5 项且绑定 role/session/call/segment），
    确保父会话 `clear_pending` 绝不误清后续子会话或新增待核项。"""
    normalized = sorted(
        [
            [
                str(item.get("role") or ""),
                str(item.get("session_id") or ""),
                str(item.get("segment") or ""),
                str(item.get("kind") or ""),
                item.get("line"),
                str(item.get("call_id") or ""),
                str(item.get("resolved_path") or ""),
                str(item.get("access") or ""),
                str(item.get("tool") or ""),
            ]
            for item in (pending_items or [])
        ],
        key=lambda row: json.dumps(row, ensure_ascii=False),
    )
    raw = json.dumps({"run_id": str(run_id or ""), "count": max(int(pending_count or 0), len(normalized)),
                      "items": normalized}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _initial_checkpoint_isolation_error(initial_checkpoints_dir: Path, *,
                                        source_run_id: str = "",
                                        suite_record: dict[str, Any] | None = None) -> str | None:
    """独立续更前核查已绑定真实评审包（`initial.review/events.jsonl`）：缺件拒放行、污染拒放行、
    未获宿主对当前事件集核实放行的 pending_host_check 拒放行。"""
    rev_dir = initial_checkpoints_dir / "initial.review"
    ev_path = rev_dir / "events.jsonl"
    if not rev_dir.is_dir() or not ev_path.is_file():
        return f"initial 真实评审包缺少 events.jsonl（{ev_path}），无法确认隔离干净，拒绝独立续更"
    try:
        import measure_run  # noqa: PLC0415
        iso = measure_run.scan_events_isolation(ev_path, rev_dir)
    except Exception as exc:  # noqa: BLE001
        return f"读取 initial 评审包隔离记录失败: {exc}"
    rec = suite_record
    if rec is None:
        auto_rec, _, _ = _discover_suite_record_for_checkpoints(initial_checkpoints_dir)
        rec = auto_rec
    res = (rec or {}).get("host_isolation_resolution") if isinstance(rec, dict) else None
    if _resolution_applies_to_segment(res, run_id=str(source_run_id or ""), segment="initial"):
        return f"initial 检查点所属 run（{source_run_id}）已被宿主确认隔离污染，拒绝独立续更"
    if isolation_applies_to_segment(iso, segment="initial"):
        segs = "、".join(iso.get("contaminated_segments") or ["whole"])
        return f"initial 检查点存在已确认隔离污染（段：{segs}），拒绝独立续更"
    pending = list(iso.get("pending_host_check") or [])
    if pending:
        sig = _pending_isolation_signature(source_run_id, len(pending), pending)
        resolved = (
            isinstance(res, dict)
            and res.get("disposition") == "cleared"
            and str(res.get("run_id") or "") == str(source_run_id or "")
            and str(res.get("pending_signature") or "") == sig
        )
        if not resolved:
            return f"initial 检查点存在 {len(pending)} 项未核实隔离访问（pending_host_check），须先经宿主核实处置后再独立续更"
    return None


def _clear_active_pointer_if_matches(case_id: str, expected_run_id: str) -> None:
    """独立续更投料/拉起失败时只清掉失败新 run 的 active 指针，绝不覆写 latest 指向的原有效 initial 源 run。"""
    try:
        active_path = run_layout.control_dir(OUT_ROOT, case_id) / "active.json"
        if not active_path.is_file():
            return
        doc = json.loads(active_path.read_text(encoding="utf-8"))
        if str(doc.get("run_id") or "") == str(expected_run_id):
            active_path.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def cmd_resume_update(case_id: str, text: str, deliver: list[str] | None = None,
                      review_feedback: str | None = None,
                      source_run_id: str | None = None,
                      *,
                      authorize_update: bool = False) -> int:
    """评完第一段并获显式授权后，把第二段的业务请求投进 update 段。

    支持两条正式接续路径：
    1. 同会话等待中：原 worker 仍停在 `awaiting_kind == initial_checkpoint`，写 `resume.json` 唤醒原会话；
    2. 已收工会话续更：原 run 已终态结束（如无授权正常收工），核验显式 `--authorize-update`、
       `initial` 检查点与同身份工作区，以及非空原 `session_id` 后，以 `CliClient.resume` 接续同一会话；
       原会话或同身份工作区不可恢复即报告阻断，禁止退回 `independent_from_initial`。
    """
    if not authorize_update:
        print(json.dumps({
            "ok": False,
            "error": "未提供显式 --authorize-update 授权，拒绝执行 resume-update 且零写入 update 输入",
        }, ensure_ascii=False))
        return 1
    case, out_dir, feature = _load_case(case_id, source_run_id or None)
    text = (text or "").strip() or str((case or {}).get("update_request") or "").strip()
    if not text:
        print(json.dumps({"ok": False, "error": "case.yaml 没有 update_request，也没给 --text"}, ensure_ascii=False))
        return 1
    state = reconcile_worker_state(out_dir, read_state(out_dir))
    same_session = True
    if state.get("awaiting_kind") != "initial_checkpoint":
        same_session = False
        if state.get("status") not in TERMINAL_STATUS:
            print(json.dumps({"ok": False, "error": "worker 没有停在第一检查点上，也未进入可会话续更的终态"
                                                    f"（现在 {state.get('awaiting_kind') or state.get('status') or '没在跑'}）"},
                             ensure_ascii=False))
            return 1
    after_initial = str(state.get("after_initial") or (case or {}).get("after_initial") or "").strip()
    if after_initial != "update":
        print(json.dumps({"ok": False, "error": "这个 Case 没配 after_initial: update，没有第二段："
                                                "检查点上只能按真实问题继续推进或由宿主按窗口 conclude"}, ensure_ascii=False))
        return 1
    initial_tree = out_dir / "checkpoints" / "initial"
    if not initial_tree.is_dir():
        print(json.dumps({"ok": False, "error": "第一段的快照还没固定：先 checkpoint --point initial。"
                                                "没有它，第二段跑完就再也拿不到第一段的样子"},
                         ensure_ascii=False))
        return 1
    cp_check = verify_checkpoint_bundle(out_dir / "checkpoints", "initial", check_promoted_match=True)
    if not cp_check["ok"] or not cp_check.get("formal_scoring_allowed"):
        reasons = list(cp_check.get("errors") or []) + [
            f"{p.get('kind')}:{p.get('path')}({p.get('reason')})" for p in cp_check.get("pending_items") or []
        ]
        print(json.dumps({"ok": False, "error": "第一段检查点原件校验失败或存在待核缺项，拒绝续跑：" + "；".join(reasons),
                          "checkpoint_integrity": cp_check}, ensure_ascii=False))
        return 1
    resolved_source_run_id = str(source_run_id or state.get("run_id") or out_dir.name)
    if not same_session:
        iso_err = _initial_checkpoint_isolation_error(out_dir / "checkpoints", source_run_id=resolved_source_run_id)
        if iso_err:
            print(json.dumps({"ok": False, "error": iso_err}, ensure_ascii=False))
            return 1
    sys_raw = str(state.get("requirement_system_dir") or os.environ.get("STORY_REQUIREMENT_SYSTEM_DIR") or "").strip()
    sys_dir = Path(sys_raw) if sys_raw else None
    ok_pre, missing_pre, pre_info = check_update_preconditions(case_id, feature, REPO_ROOT, system_dir=sys_dir, case=case)
    if not ok_pre:
        print(json.dumps({
            "ok": False, "case": case_id, "source_run_id": resolved_source_run_id,
            "error": f"不满足系统类 update_inputs 前置条件（须先存在已送审/归档回执，不得仅凭 story:local 投递）：{'；'.join(missing_pre)}",
            "missing_submitted": missing_pre,
            "update_precondition": pre_info,
        }, ensure_ascii=False))
        return 1

    if same_session:
        try:
            delivered = deliver_update_inputs(case_id, feature, out_dir,
                                              Path(review_feedback) if review_feedback else None, list(deliver or []))
        except UpdateDeliveryError as exc:
            print(json.dumps({"ok": False, "error": exc.error, "delivered": exc.done, "failed": exc.failed,
                              "not_delivered": exc.pending}, ensure_ascii=False))
            return 1
        out_dir.mkdir(parents=True, exist_ok=True)
        queued_at = now_iso()
        (out_dir / RESUME_FILE).write_text(
            json.dumps({"text": text, "at": queued_at, "mode": "same_session"}, ensure_ascii=False),
            encoding="utf-8")
        record_path = out_dir / UPDATE_DELIVERY_RECORD
        try:
            payload = json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file() else {}
            payload.update(request=text, queued_at=queued_at)
            _atomic_write(record_path, json.dumps(payload, ensure_ascii=False, indent=2))
        except (OSError, ValueError):
            pass
        print(json.dumps({"ok": True, "mode": "same_session", "case": case_id, "run_id": state.get("run_id"),
                          "queued": text[:200], "delivered": delivered,
                          "delivery_record": str(record_path)}, ensure_ascii=False))
        return 0

    # 已收工初段后的同会话接续：必须绑定原非空 session_id 与同身份工作区，严禁新建替代会话或覆盖现场
    session_id = str(state.get("cli_session_id") or state.get("session_id") or "").strip()
    if not session_id:
        print(json.dumps({
            "ok": False,
            "error": "原初段缺少有效 cli_session_id，不可恢复原会话（禁止退回新建独立会话）",
            "source_run_id": resolved_source_run_id,
        }, ensure_ascii=False))
        return 1
    saved_ws = str(state.get("workspace") or "").strip()
    if not saved_ws or Path(saved_ws).resolve() != REPO_ROOT.resolve():
        print(json.dumps({
            "ok": False,
            "error": f"原工作区身份不匹配或缺失（recorded={saved_ws!r} vs current={str(REPO_ROOT)!r}），拒绝续更",
            "source_run_id": resolved_source_run_id,
        }, ensure_ascii=False))
        return 1
    feature_dst = REPO_ROOT / FEATURES_DIR / feature
    if not feature_dst.is_dir():
        print(json.dumps({
            "ok": False,
            "error": f"同身份工作区缺少原需求现场目录 {feature_dst}，不可恢复，拒绝退回 independent_from_initial",
            "source_run_id": resolved_source_run_id,
        }, ensure_ascii=False))
        return 1

    active = run_layout.read_pointer(OUT_ROOT, case_id, "active")
    if active:
        active_dir, _ = run_layout.resolve_run(OUT_ROOT, case_id, str(active["run_id"]))
        prev = reconcile_worker_state(active_dir, read_state(active_dir))
        if prev.get("status") in TERMINAL_STATUS:
            _clear_active_pointer_if_matches(case_id, str(active["run_id"]))
        else:
            print(json.dumps({"ok": False, "error": f"存在未结束的活动 run {active['run_id']}（status={prev.get('status')}），拒绝并发续更"},
                             ensure_ascii=False))
            return 1

    cli_config = select_cli(CLI_CONFIGURATIONS, state.get("cli_config_id"))
    new_out_dir, new_run_id = run_layout.create_run(OUT_ROOT, case_id)
    try:
        delivered = deliver_update_inputs(case_id, feature, new_out_dir,
                                          Path(review_feedback) if review_feedback else None, list(deliver or []))
    except UpdateDeliveryError as exc:
        write_state(new_out_dir, {
            "case": case_id, "run_id": new_run_id, "feature": feature,
            "status": "update_delivery_failed", "error": exc.error,
            "resumed_from_initial_run_id": resolved_source_run_id,
        })
        _clear_active_pointer_if_matches(case_id, new_run_id)
        print(json.dumps({"ok": False, "error": exc.error, "delivered": exc.done, "failed": exc.failed,
                          "not_delivered": exc.pending, "source_run_id": resolved_source_run_id}, ensure_ascii=False))
        return 1
    queued_at = now_iso()
    (new_out_dir / RESUME_FILE).write_text(
        json.dumps({
            "text": text, "at": queued_at, "mode": "session_resume",
            "session_id": session_id, "workspace": str(REPO_ROOT),
            "source_run_id": resolved_source_run_id, "initial_checkpoint": str(initial_tree),
            "initial_digest": cp_check.get("tree_digest"),
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    record_path = new_out_dir / UPDATE_DELIVERY_RECORD
    try:
        payload = json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file() else {}
        payload.update(request=text, queued_at=queued_at, mode="session_resume",
                       session_id=session_id, workspace=str(REPO_ROOT),
                       source_run_id=resolved_source_run_id)
        _atomic_write(record_path, json.dumps(payload, ensure_ascii=False, indent=2))
    except (OSError, ValueError):
        pass
    new_state = {
        "case": case_id, "run_id": new_run_id, "feature": feature, "pid": None,
        "status": "starting", "started_at": queued_at,
        "workspace": str(REPO_ROOT),
        "cli_session_id": session_id,
        "authorize_update": True,
        "requested_start_phase": "story", "requested_end_at": state.get("requested_end_at"),
        "after_initial": "update", "checkpoint_stage": "update",
        "resumed_from_initial_run_id": resolved_source_run_id, "cli_config_id": cli_config["id"],
    }
    refresh_worker_lease(new_out_dir, new_state, force=True, event="worker_starting_session_resume")
    argv = [sys.executable, str(HERE / "run_case.py"), case_id, "run", "--prepared",
            "--run-id", new_run_id, "--cli-config", cli_config["id"],
            "--resume-update-from-initial", "--authorize-update"]
    if state.get("requested_end_at"):
        argv.extend(("--end-at", str(state["requested_end_at"])))
    kwargs: dict[str, Any] = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP
                               | subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW}
                              if sys.platform == "win32" else {"start_new_session": True})
    try:
        with (new_out_dir / "worker.log").open("w", encoding="utf-8") as log:
            proc = subprocess.Popen(argv, cwd=str(REPO_ROOT), stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, env=_clean_git_env(), **kwargs)
    except OSError as exc:
        write_state(new_out_dir, {**new_state, "status": "worker_start_failed", "error": str(exc)})
        _clear_active_pointer_if_matches(case_id, new_run_id)
        print(json.dumps({"ok": False, "status": "worker_start_failed", "error": str(exc),
                          "source_run_id": resolved_source_run_id}, ensure_ascii=False))
        return 1
    new_state = read_state(new_out_dir) or new_state
    if new_state.get("status") == "starting" and not new_state.get("pid"):
        new_state["pid"] = proc.pid
        refresh_worker_lease(new_out_dir, new_state, force=True, event="worker_spawned_session_resume")
    print(json.dumps({
        "ok": True, "mode": "session_resume", "case": case_id,
        "run_id": new_run_id, "run_dir": str(new_out_dir), "source_run_id": resolved_source_run_id,
        "session_id": session_id, "workspace": str(REPO_ROOT),
        "worker_pid": proc.pid, "status": new_state.get("status", "starting"),
        "initial_digest": cp_check.get("tree_digest"),
        "queued": text[:200], "delivered": delivered,
        "delivery_record": str(record_path),
    }, ensure_ascii=False))
    return 0


def cmd_conclude(case_id: str, reason: str, *, run_id: str | None = None,
                 early_end_ref: str = "", stop_kind: str = "") -> int:
    """宿主判定「本轮到此为止」——**优雅收工，不杀任何进程**。

    - 正常收工（不带 `--early-end-ref`，`reason != 'observation_stop'`）：要求产品无剩余待办、状态可知且阅读完整，
      且不处于已授权续更（`authorize_update`）的初段检查点保活等待中；
    - 观察停测（`--reason observation_stop --early-end-ref <原件>`）：要求非待续保活等待、自然静止等待、无排队回话/续跑、终点已到达、
      同窗固定检查点核验通过且 `--early-end-ref` 作用域原件核验通过；收工后保留产品剩余待办与缺项；
    - 有据提前结束 / 外部阻断 / 放弃续更（`user_early_stop` / `external_blocker` / `abort_update`）：
      必须显式带 `--early-end-ref` 作用域原件与具体原因；仅显式 `abort_update` 可解除待续更新保活。
    """
    case, out_dir, feature = _load_case(case_id)
    state = reconcile_worker_state(out_dir, read_state(out_dir))
    status = state.get("status")
    if not status:
        print(json.dumps({"ok": False, "error": "该用例没有在跑的运行"}, ensure_ascii=False))
        return 1
    if status in TERMINAL_STATUS:
        print(json.dumps({"ok": False, "error": f"运行已终止（{status}），无需收工"},
                         ensure_ascii=False))
        return 1
    if run_id and str(state.get("run_id") or "") != str(run_id):
        print(json.dumps({"ok": False, "error": "conclude 的 --run-id 与当前运行不匹配",
                          "expected_run_id": run_id, "current_run_id": state.get("run_id")},
                         ensure_ascii=False))
        return 1
    live_turn = state.get("awaiting_turn") if status == "awaiting_reply" else (
        state.get("current_turn") if state.get("current_turn") is not None else state.get("turns")
    )
    try:
        resolved_turn = int(live_turn) if live_turn is not None else None
    except (TypeError, ValueError):
        resolved_turn = None
    if resolved_turn is None or resolved_turn < 1:
        print(json.dumps({"ok": False, "error": "当前运行缺少有效回合身份（current_turn/awaiting_turn），拒绝无回合收工",
                          "run_id": state.get("run_id"), "status": status}, ensure_ascii=False))
        return 1
    clean_reason = (reason or "").strip()
    clean_stop_kind = (stop_kind or "").strip()
    if clean_stop_kind and clean_stop_kind not in VALID_STOP_KINDS:
        print(json.dumps({"ok": False, "error": f"无效的 --stop-kind={clean_stop_kind!r}（须为 {' / '.join(VALID_STOP_KINDS)}）"},
                         ensure_ascii=False))
        return 1
    if clean_reason == "observation_stop" and clean_stop_kind and clean_stop_kind != "observation_stop":
        print(json.dumps({"ok": False, "error": f"conclude 原因 observation_stop 与 --stop-kind={clean_stop_kind} 冲突"},
                         ensure_ascii=False))
        return 1
    req_stop_kind = clean_stop_kind or ("observation_stop" if clean_reason == "observation_stop" else "")
    current_seg = str(state.get("checkpoint_stage") or "initial").strip()
    suite_id = _discover_suite_id_from_out_dir(out_dir, state)
    early_meta: dict | None = None
    if early_end_ref:
        early_meta, err = _validate_early_end_ref(
            early_end_ref,
            expected_stop_kind=req_stop_kind or None,
            expected_case=case_id,
            expected_segment=current_seg,
            expected_suite=suite_id or "",
            expected_run_id=str(state.get("run_id") or "") or None,
            expected_turn=resolved_turn,
            workspace=state.get("workspace"),
        )
        if err:
            print(json.dumps({"ok": False, "error": err}, ensure_ascii=False))
            return 1
    resolved_stop_kind = req_stop_kind or str((early_meta or {}).get("stop_kind") or "")
    closure: dict = {}
    reprobe_error: str | None = None
    feature_dir = REPO_ROOT / FEATURES_DIR / feature
    if not feature_dir.is_dir():
        reprobe_error = f"需求现场目录不存在或已移除：{feature_dir}"
    elif not state.get("requested_start_phase") or not state.get("requested_end_at"):
        missing_fields = [k for k in ("requested_start_phase", "requested_end_at") if not state.get(k)]
        reprobe_error = f"运行状态缺少实时重探所需的请求终点字段：{', '.join(missing_fields)}"
    else:
        try:
            closure = closure_facts(
                feature,
                str(state["requested_start_phase"]),
                end_target.parse_end_at(state["requested_end_at"], where="conclude"),
                case,
                out_dir=out_dir,
                state=state,
                case_id=case_id,
            )
        except Exception as exc:  # noqa: BLE001
            reprobe_error = str(exc)
            closure = {}
    if reprobe_error is not None and (not early_meta or resolved_stop_kind == "observation_stop"):
        print(json.dumps({
            "ok": False,
            "error": f"终点状态实时重探失败，拒绝凭旧缓存 closure 收工并保活当前会话：{reprobe_error}",
            "reprobe_error": reprobe_error,
            "run_id": state.get("run_id"),
            "turn": resolved_turn,
        }, ensure_ascii=False))
        return 1
    record = {
        "reason": clean_reason,
        **({"stop_kind": resolved_stop_kind} if resolved_stop_kind else {}),
        "run_id": state.get("run_id"),
        "turn": resolved_turn,
        "segment": current_seg,
        "observation_stop": resolved_stop_kind == "observation_stop",
        "target_closed_at_request": bool(closure.get("target_closed")),
        "product_status": closure.get("product_status"),
        "product_work_remaining": closure.get("product_work_remaining"),
        "target_missing_at_request": list(closure.get("target_missing") or []) + (
            [f"reprobe_unavailable:{reprobe_error}"] if reprobe_error else []
        ),
        **({"reprobe_error_at_request": reprobe_error, "pending_host_check": True} if reprobe_error else {}),
        **({"early_end_ref": early_meta} if early_meta else {}),
        "at": now_iso(),
    }
    obs_meta: dict[str, Any] = {}
    ok_conclude, conclude_err, conclude_missing = _conclude_allowed(
        state, closure, payload=record, early_end_ref=early_meta,
        current_segment=current_seg, current_turn=resolved_turn,
        out_dir=out_dir, reason_text=clean_reason, stop_kind=resolved_stop_kind,
        obs_meta_out=obs_meta,
    )
    if not ok_conclude:
        out_err = {
            "ok": False,
            "error": conclude_err,
            "target_missing": conclude_missing,
            "run_id": state.get("run_id"),
            "turn": resolved_turn,
        }
        if state.get("awaiting_kind") == "initial_checkpoint" and bool(state.get("awaiting_next_segment")):
            out_err["suggested_action"] = "checkpoint_and_review"
        print(json.dumps(out_err, ensure_ascii=False))
        return 1
    if obs_meta:
        record.update(
            checkpoint_point=obs_meta["point"],
            checkpoint_digest=obs_meta["checkpoint_digest"],
            review_manifest_sha256=obs_meta["review_manifest_sha256"],
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / CONCLUDE_FILE).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "ok": True, "case": case_id, "run_id": state.get("run_id"),
        "turn": resolved_turn,
        "segment": record["segment"],
        "reason": clean_reason,
        **({"stop_kind": resolved_stop_kind} if resolved_stop_kind else {}),
        "observation_stop": record["observation_stop"],
        "early_end": bool(early_meta),
        **({"early_end_ref": early_meta} if early_meta else {}),
        **({"checkpoint_point": obs_meta["point"],
            "checkpoint_digest": obs_meta["checkpoint_digest"],
            "review_manifest_sha256": obs_meta["review_manifest_sha256"]} if obs_meta else {}),
        "product_work_remaining": record.get("product_work_remaining"),
        "note": "被测会话本轮结束时收工；门禁与阶段结果照常产出，不杀进程",
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_stop(case_id: str, force: bool, *, run_id: str | None = None,
             early_end_ref: str = "", stop_kind: str = "") -> int:
    """停止后**必须验证进程树死亡**；无法确认时发布 stop_failed，不伪装成 stopped。
    给定 `--run-id` 时必须匹配当前运行，不匹配则拒绝、不杀进程。"""
    _, out_dir, feature = _load_case(case_id)
    state = reconcile_worker_state(out_dir, read_state(out_dir))
    if not state:
        print(json.dumps({"ok": False, "error": "没有可停止的运行"}, ensure_ascii=False))
        return 1
    if run_id and str(state.get("run_id") or "") != str(run_id):
        print(json.dumps({"ok": False, "error": "stop 的 --run-id 与当前运行不匹配，不杀进程",
                          "expected_run_id": run_id, "current_run_id": state.get("run_id")},
                         ensure_ascii=False))
        return 1
    if early_end_ref:
        current_seg = str(state.get("checkpoint_stage") or "initial").strip()
        suite_id = _discover_suite_id_from_out_dir(out_dir, state)
        early_meta, err = _validate_early_end_ref(
            early_end_ref,
            expected_stop_kind=(stop_kind or None),
            expected_case=case_id,
            expected_segment=current_seg,
            expected_suite=suite_id or "",
            expected_run_id=str(state.get("run_id") or "") or None,
            workspace=state.get("workspace"),
        )
        if err:
            print(json.dumps({"ok": False, "error": err}, ensure_ascii=False))
            return 1
        state["stop_early_end_ref"] = early_meta

    def settle_receipts(state_: dict) -> None:
        """停止也是终态：投放记录此刻能按导入/取材记录核到多少就核多少；核不到记 unknown。"""
        if not (out_dir / UPDATE_DELIVERY_RECORD).is_file():
            return
        try:
            state_["update_receipts"] = reconcile_update_receipts(out_dir, REPO_ROOT / FEATURES_DIR / feature)
        except Exception as exc:  # noqa: BLE001  取证失败不改变停止结论，但要在状态里看得见
            state_["update_receipts"] = {"status": "error", "error": f"{exc.__class__.__name__}: {exc}"}

    if state.get("status") in TERMINAL_STATUS:
        state = settle_terminal_source(out_dir, state)
        settle_receipts(state)
        write_state(out_dir, state)
        if state.get("case") and state.get("run_id"):
            run_layout.publish_latest(
                OUT_ROOT, str(state["case"]), str(state["run_id"]), str(state["status"]))
        print(json.dumps({
            "ok": True,
            "status": state.get("status"),
            "already_terminal": True,
            "note": "运行已有终态；未改写阶段结果或质量结论",
        }, ensure_ascii=False, indent=2))
        return 0
    state.update(status="stopping", stop_requested_at=time.strftime("%Y-%m-%d %H:%M:%S"))
    write_state(out_dir, state)

    errors: list[str] = []
    if state.get("cli_run_id"):
        try:
            CliClient(runtime_root=out_dir / "cli-runtime").stop(state["cli_run_id"], force=force)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"stop cli run 失败: {exc}")

    pid = state.get("pid")
    tree_actions: list[str] = []
    if not force:
        deadline = time.time() + STOP_GRACE
        while time.time() < deadline and _pid_alive(pid):
            time.sleep(1.0)
    if _pid_alive(pid):
        try:
            tree_actions.append(_terminate_process_tree(pid, force=force))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"终止 worker 进程树失败: {exc}")
        if not force:
            gentle_deadline = time.time() + 5
            while time.time() < gentle_deadline and _pid_alive(pid):
                time.sleep(0.5)
            if _pid_alive(pid):
                try:
                    tree_actions.append(_terminate_process_tree(pid, force=True))
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"强制终止 worker 进程树失败: {exc}")
        time.sleep(1.0)
    if _pid_alive(pid):
        errors.append(f"worker 仍存活: pid={pid}")

    latest = read_state(out_dir)
    if latest.get("status") in TERMINAL_STATUS:
        latest = settle_terminal_source(out_dir, latest)
        if latest.get("case") and latest.get("run_id"):
            run_layout.publish_latest(
                OUT_ROOT, str(latest["case"]), str(latest["run_id"]), str(latest["status"]))
        print(json.dumps({
            "ok": True,
            "status": latest.get("status"),
            "already_terminal": True,
            "tree_actions": tree_actions,
            "note": "worker 在停止期间自行发布终态；保留其阶段结果，不以 stopped 覆盖",
        }, ensure_ascii=False, indent=2))
        return 0

    final = "stop_failed" if errors else "stopped"
    state = latest or state
    state.update(status=final, execution_status=final,
                 finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                 stop_errors=errors or None,
                  tree_actions=tree_actions,
                  residual_pid=pid if _pid_alive(pid) else None)
    write_state(out_dir, state)
    state = settle_terminal_source(out_dir, state)
    settle_receipts(state)
    write_state(out_dir, state)
    final = str(state.get("status") or final)
    if final == "source_restore_failed":
        errors.append("源码事务恢复失败，详见 source-transaction/restore.json")
    if state.get("case") and state.get("run_id"):
        run_layout.publish_latest(
            OUT_ROOT, str(state["case"]), str(state["run_id"]), final)
    print(json.dumps({"ok": not errors, "status": final, "errors": errors,
                      "tree_actions": tree_actions,
                      "phase_results_preserved": bool(state.get("phase_results"))},
                     ensure_ascii=False, indent=2))
    return 0 if not errors else 3


def main() -> int:
    strip_inherited_git_env()
    ap = argparse.ArgumentParser()
    ap.add_argument("case_id")
    ap.add_argument("command", nargs="?", default="start",
                    choices=("run", "start", "poll", "status", "stop", "reply",
                             "conclude", "checkpoint", "resume-update"))
    ap.add_argument("--prepared", action="store_true", help="内部：审计目录已由 start 清理")
    ap.add_argument("--run-id", default=None, help="内部：绑定 start 创建的不可变运行")
    ap.add_argument("--cli-config", default=None,
                    help="内部：本 attempt 使用的 cli.configurations id")
    ap.add_argument("--start-phase", default=None,
                    help="内部：协调器覆盖本轮起始阶段；不改变 case.yaml")
    ap.add_argument("--end-at", default=None,
                    help="内部：协调器覆盖本轮终点（story / blueprint / design_handoff / phase:<阶段>）；不改变 case.yaml")
    ap.add_argument("--cursor", type=int, default=0)
    ap.add_argument("--model-cursor", type=int, default=0,
                    help="被测模型推理流的游标，与 --cursor 相互独立")
    ap.add_argument("--wait-sec", type=int, default=OBSERVATION_INTERVAL_SEC)
    ap.add_argument("--max-chars", type=int, default=200000)
    ap.add_argument("--force", action="store_true", help="stop：跳过宽限期直接强杀")
    ap.add_argument("--reason", default="",
                    help="conclude：本轮为什么停在这里（进终态回执）")
    ap.add_argument("--early-end-ref", default="",
                    help="conclude / stop：提前结束或逐案强停的授权或外部阻断原件路径")
    ap.add_argument("--stop-kind", default="",
                    choices=("", *VALID_STOP_KINDS),
                    help="conclude / stop：显式停止类别（不从 --reason 关键词猜测）")
    ap.add_argument("--text", default="", help="reply：以用户身份回的那句话（说人话，别抄选项 key）")
    ap.add_argument("--point", default="initial", choices=("initial", "update"),
                    help="checkpoint：固定哪一段的快照")
    ap.add_argument("--native-sessions-dir", default=None,
                    help="内部：checkpoint 签发前已抓取的原生会话目录，一并纳入签名 manifest")
    ap.add_argument("--expected-run-id", default=None,
                    help="内部：checkpoint 期望锚定的 run_id，用于同窗采集/签发校验")
    ap.add_argument("--expected-turn", default=None,
                    help="内部：checkpoint 期望锚定的 awaiting_turn，用于同窗采集/签发校验")
    ap.add_argument("--expected-awaiting-kind", default=None,
                    help="内部：checkpoint 期望锚定的 awaiting_kind，用于同窗采集/签发校验")
    ap.add_argument("--expected-segment", default=None,
                    help="内部：checkpoint 期望锚定的段（initial/update），用于同窗采集/签发校验")
    ap.add_argument("--deliver", action="append", default=[],
                    help="reply：随这句话把 cases/<id>/supplements/ 下的补料放进收件箱，可多次")
    ap.add_argument("--turn", default=None, help="reply：要回的那一问的 turn，与 --run-id 一起核当前等待对象")
    ap.add_argument("--review-feedback-file", default=None,
                    help="resume-update：人工区意见（每条 source_item / decision_id / verdict / opinion）")
    ap.add_argument("--source-run-id", default=None,
                    help="resume-update：独立续更时显式锚定已登记 initial 检查点所属源 run_id")
    ap.add_argument("--resume-update-from-initial", action="store_true",
                    help="内部：经 --authorize-update 与原 session_id / 工作区续跑 update 段")
    ap.add_argument("--authorize-update", action="store_true",
                    help="显式授权进入或接续 update 段（未传时可续更新案初段快照后直接正常收工）")
    args = ap.parse_args()

    if args.command == "run":
        return foreground(args.case_id, prepared=args.prepared, run_id=args.run_id,
                          cli_config_id=args.cli_config,
                          start_phase_override=args.start_phase,
                          end_at_override=args.end_at,
                          resume_update_from_initial=args.resume_update_from_initial,
                          authorize_update=args.authorize_update)
    if args.command == "start":
        return cmd_start(args.case_id, args.start_phase, args.end_at,
                         args.cli_config, authorize_update=args.authorize_update)
    if args.command == "poll":
        return cmd_poll(args.case_id, args.cursor, args.model_cursor,
                        args.wait_sec, args.max_chars)
    if args.command == "status":
        return cmd_status(args.case_id)
    if args.command == "reply":
        return cmd_reply(args.case_id, args.text, args.deliver, args.run_id, args.turn)
    if args.command == "conclude":
        return cmd_conclude(args.case_id, args.reason, run_id=args.run_id,
                            early_end_ref=args.early_end_ref, stop_kind=args.stop_kind)
    if args.command == "checkpoint":
        return cmd_checkpoint(
            args.case_id, args.point,
            native_sessions_dir=args.native_sessions_dir,
            expected_run_id=args.expected_run_id,
            expected_turn=args.expected_turn,
            expected_awaiting_kind=args.expected_awaiting_kind,
            expected_segment=args.expected_segment,
        )
    if args.command == "resume-update":
        return cmd_resume_update(args.case_id, args.text, args.deliver, args.review_feedback_file,
                                 source_run_id=args.source_run_id,
                                 authorize_update=args.authorize_update)
    return cmd_stop(args.case_id, args.force, run_id=args.run_id,
                    early_end_ref=args.early_end_ref, stop_kind=args.stop_kind)


if __name__ == "__main__":
    sys.exit(main())
