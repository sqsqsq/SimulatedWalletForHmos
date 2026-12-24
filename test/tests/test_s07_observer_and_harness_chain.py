"""S07 观察者首屏、5s 纯 Node 状态探针、双重去重、有界中性续行、检查点授权续更及共享回执装置链测试。"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

#: worker 停等轮询之外的等待（子进程内部）照常真睡
_REAL_SLEEP = time.sleep

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import measure_run  # noqa: E402
import run_case as rc  # noqa: E402
import run_multi_case as rmc  # noqa: E402
from ext_workspace import DEV_EXT, DEV_EXT_ROOT, link_framework  # noqa: E402

ACCESS = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
CONTRACT = json.loads((DEV_EXT / "base" / "skills" / "story" / "contracts" / "story-chapters.json").read_text(encoding="utf-8"))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tree_snapshot(root: Path) -> dict[str, str]:
    """目录里每个文件的相对路径与内容摘要：只读断言用，多一个少一个字节都看得出来。"""
    return {str(path.relative_to(root)): _sha(path.read_bytes())
            for path in sorted(root.rglob("*")) if path.is_file()}


class _FakeCliClient:
    """CLI 替身：每次 start 记下 prompt；每个 run 一页事件就结束，带模型这一轮说的话与 session。"""

    def __init__(self, said: str = "这一轮做完了", status: str = "succeeded", session: str | None = "s1",
                 on_turn=None) -> None:
        self.prompts: list[str] = []
        self.said, self.status, self.session, self.on_turn = said, status, session, on_turn
        self.runtime_root: Path | None = None

    def start(self, request):
        self.prompts.append(request.prompt)
        run_id = f"r{len(self.prompts)}"
        if self.runtime_root is not None:
            # 与真实 CliClient 同一份落盘合同：cli-runtime/<run_id>/run.json 记 CLI 身份与 session
            run_dir = self.runtime_root / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "run.json").write_text(json.dumps({
                "schema_version": 1, "run_id": run_id, "status": self.status, "cli": request.cli,
                "profile": request.profile, "model": request.model, "session_id": self.session or "",
            }, ensure_ascii=False), encoding="utf-8")
        return SimpleNamespace(run_id=run_id)

    def poll(self, run_id, **_):
        if self.on_turn:
            self.on_turn(len(self.prompts))
        event = SimpleNamespace(type="text", content=self.said, session_id=None,
                                to_dict=lambda: {"type": "text", "content": self.said})
        return SimpleNamespace(events=[event], next_cursor=1, has_more=False,
                               run={"status": self.status, "session_id": self.session})

    def stop(self, *_, **__):
        return None


class _WorkerStopped(BaseException):
    """宿主在停等里已取到所需证据后让这次 worker 演练收场（测试控制，不是产品结论）。"""


_STORY_TEXT = """# AR90006 单日充值限额

## 业务流程

先检查日限额再发起扣款：

```mermaid
flowchart TD
  A[发起充值] --> B{未超日限额}
  B -->|是| C[扣款成功]
  B -->|否| D[提示超限]
```

超出即拦。
"""

_SECOND_FIGURE = """
## 异常与恢复

查询无回应时保留原请求号等待确认：

```mermaid
flowchart TD
  E[查询无回应] --> F[保留请求号]
```
"""

_SVG_DRAFT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 120">
  <rect x="10" y="45" width="70" height="30" fill="#eef" stroke="#446"/>
  <text x="16" y="64" font-size="10">发起充值</text>
  <rect x="95" y="45" width="70" height="30" fill="#eef" stroke="#446"/>
  <text x="100" y="64" font-size="10">未超日限额</text>
  <rect x="180" y="10" width="55" height="30" fill="#efe" stroke="#464"/>
  <text x="186" y="30" font-size="10">扣款成功</text>
  <rect x="180" y="80" width="55" height="30" fill="#fee" stroke="#644"/>
  <text x="186" y="100" font-size="10">提示超限</text>
</svg>
"""


def _story_cli(root: Path) -> Path:
    return root / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"


def _register_figures(root: Path, fid: str) -> None:
    """真实 `story-cli view --mode prepare`：把正文里的 Mermaid 围栏登记成正式图并同步图源。"""
    proc = subprocess.run(["node", str(_story_cli(root)), "view", "--mode", "prepare", "--feature", fid,
                           "--project-root", str(root), "--json"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if proc.returncode != 0:
        raise AssertionError(f"story-cli view --mode prepare 失败：{proc.stdout}{proc.stderr}")


def _reading_workspace(td: Path, fid: str = "AR90006") -> tuple[Path, str]:
    root = td / "proj"
    link_framework(root)
    shutil.copytree(DEV_EXT_ROOT, root / "doc" / "extensions", dirs_exist_ok=True)
    feat = root / "doc" / "features" / fid
    (feat / "AR").mkdir(parents=True)
    (feat / "AR" / "story.md").write_text(_STORY_TEXT, encoding="utf-8")
    _register_figures(root, fid)
    marks = re.findall(r"<!-- story-figure:([A-Za-z0-9][\w-]*):begin -->",
                       (feat / "AR" / "story.md").read_text(encoding="utf-8"))
    if len(marks) != 1:
        raise AssertionError(f"正式图登记结果异常：{marks}")
    (feat / "AR" / "figures").mkdir(parents=True, exist_ok=True)
    (feat / "AR" / "figures" / f"{marks[0]}.svg").write_text("<svg>", encoding="utf-8")
    return root, marks[0]


def _add_second_figure(root: Path, fid: str = "AR90006") -> None:
    """模型这一轮补了一张正式图：真实 `story-cli view --mode prepare` 登记它，产品现场出现新事实。"""
    story_p = root / "doc" / "features" / fid / "AR" / "story.md"
    story_p.write_text(story_p.read_text(encoding="utf-8") + _SECOND_FIGURE, encoding="utf-8")
    _register_figures(root, fid)


def _repair_first_figure_and_add_second(root: Path, first_fig: str, fid: str = "AR90006") -> str:
    feat = root / "doc" / "features" / fid
    before = set(re.findall(r"<!-- story-figure:([A-Za-z0-9][\w-]*):begin -->",
                            (feat / "AR" / "story.md").read_text(encoding="utf-8")))
    _add_second_figure(root, fid)
    after = set(re.findall(r"<!-- story-figure:([A-Za-z0-9][\w-]*):begin -->",
                           (feat / "AR" / "story.md").read_text(encoding="utf-8")))
    added = sorted(after - before)
    if len(added) != 1:
        raise AssertionError(f"新增第二张正式图异常：before={before}, after={after}")
    second_fig = added[0]
    (feat / "AR" / "figures" / f"{second_fig}.svg").write_text("<svg>", encoding="utf-8")
    first_mmd = (feat / "AR" / "story-src" / "figures" / f"{first_fig}.mmd").read_text(encoding="utf-8").replace("\r\n", "\n")
    first_sha = _sha(first_mmd.encode("utf-8"))
    (feat / "AR" / "figures" / f"{first_fig}.svg").write_text(
        f"<!-- story-figure-source-sha256:{first_sha} -->\n" + _SVG_DRAFT, encoding="utf-8"
    )
    return second_fig


def _real_worker_chain(td: Path, root: Path, *, suite_id: str, said: str, on_wait,
                       case_id: str = "auto-topup", reached: bool | None = None, on_turn=None):
    """真实 worker（`run_case.foreground`）跑到真实停等；停等里宿主走真实入口 `command_poll` / `command_reply` / `cmd_conclude`。

    `on_wait(turn, out_dir, state)` 在每个真实停等回合调用一次，返回 True 让演练收场；`reached=None` 时终点观测走真实
    `end_target.observe`，给 True/False 则用替身固定目标闭环与否。worker 的控制命令（poll / reply）按真实入口在本进程
    执行同一份 `run_case` 代码，不经子进程。返回（worker 终态结果或 None, CLI 替身, 实际派给 worker 的命令, suite 目录）。
    """
    out_root = td / "story-out"
    suite_dir = out_root / suite_id
    suite_dir.mkdir(parents=True)
    plan = rmc.load_case_plan(case_id)
    record = rmc.new_case_record(plan)
    record["workspace"] = str(root)
    suite = {
        "schema_version": 1, "suite_id": suite_id, "status": "running", "authorize_update": False,
        "jobs": 1, "bundle_root": str(suite_dir), "control_root": str(suite_dir / "controls"),
        "cases": [case_id], "case_states": {case_id: record}, "events": [],
    }
    rmc.save_suite(suite_dir / "suite.json", suite)
    client = _FakeCliClient(said=said, on_turn=on_turn)
    dispatched: list[tuple[str, tuple[str, ...]]] = []
    stop = {"now": False}
    seen_turns: set = set()
    spins = {"n": 0}

    def invoke_in_process(cid, command, *args, suite=None):
        dispatched.append((command, tuple(args)))
        opts: dict[str, list[str]] = {}
        it = iter(args)
        for flag in it:
            opts.setdefault(flag, []).append(next(it))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            if command == "poll":
                code = rc.cmd_poll(cid, int(opts["--cursor"][0]), int(opts["--model-cursor"][0]),
                                   int(opts["--wait-sec"][0]), int(opts["--max-chars"][0]))
            elif command == "reply":
                code = rc.cmd_reply(cid, opts["--text"][0], deliver=list(opts.get("--deliver") or []),
                                    run_id=opts["--run-id"][0], turn=opts["--turn"][0])
            else:
                raise AssertionError(f"演练里不该出现的 worker 命令：{command} {args}")
        stdout = buf.getvalue().strip()
        payload = None
        if stdout:
            try:
                value = json.loads(stdout)
            except json.JSONDecodeError:
                value = None
            payload = value if isinstance(value, dict) else None
        return code, payload, stdout, ""

    def sleep(seconds):
        if seconds < 1.0:
            return _REAL_SLEEP(seconds)  # 子进程内部的等待不是 worker 的停等轮询
        if stop["now"]:
            raise _WorkerStopped()
        spins["n"] += 1
        if spins["n"] > 4000:
            raise AssertionError("worker 停等没有收到宿主动作，演练不收敛")
        ptr = rc.run_layout.read_pointer(rc.OUT_ROOT, case_id, "active")
        if not ptr:
            return
        out_dir = Path(str(ptr["_resolved_path"]))
        state = json.loads((out_dir / "state.json").read_text(encoding="utf-8"))
        if state.get("status") not in ("running", "awaiting_reply"):
            return
        if record.get("run_id") != str(ptr["run_id"]):
            # 起跑确认：按 start_one 确认成功时登记的同一组字段，把真实 worker 的运行身份登记进 suite
            record["run_id"] = str(ptr["run_id"])
            record["status"] = str(state.get("status") or "starting")
            record["worker_pid"] = state.get("pid")
            record["last_error"] = None
            rmc.save_suite(suite_dir / "suite.json", suite)
        if state.get("status") != "awaiting_reply" or state.get("awaiting_turn") in seen_turns:
            return
        seen_turns.add(state.get("awaiting_turn"))
        if on_wait(state.get("awaiting_turn"), out_dir, state):
            stop["now"] = True

    def load_case_definition(cid):
        case = yaml.safe_load((rc.HERE.parent / "cases" / cid / "case.yaml").read_text(encoding="utf-8"))
        return case, rc.run_layout.control_dir(rc.OUT_ROOT, cid), str(case["ar"])

    def cli_client(**kw):
        client.runtime_root = Path(kw["runtime_root"])
        return client

    patches = [
        mock.patch.object(rmc, "SUITES_ROOT", out_root),
        mock.patch.object(rmc, "OUT_ROOT", out_root),
        mock.patch.object(rmc, "invoke_case", invoke_in_process),
        mock.patch.object(rc, "OUT_ROOT", out_root),
        mock.patch.object(rc, "REPO_ROOT", root),
        mock.patch.object(rc, "_load_case_definition", load_case_definition),
        # CLI 替身按非 DSH 宿主登记：DSH 原生会话采集是真实 adapter 的能力，替身没有原生会话可采
        mock.patch.object(rc, "select_cli", return_value={"id": "stand-in", "name": "opencode", "model": "m", "profile": None}),
        mock.patch.object(rc, "build_cli_env", return_value={}),
        mock.patch.object(rc, "CliClient", side_effect=cli_client),
        mock.patch.object(rc, "snapshot_phase_slot", return_value=None),
        mock.patch.object(rc, "restore_phase_slot", return_value="kept"),
        mock.patch.object(rc, "should_migrate_feature_history", return_value=False),
        mock.patch.object(rc, "phase_before", return_value=None),
        mock.patch.object(rc, "compute_upstream_fingerprint", return_value=None),
        mock.patch.object(rc, "interval_contains_coding", return_value=False),
        mock.patch.object(rc, "run_gates", return_value={}),
        mock.patch.object(rc, "expected_gate_names", return_value=()),
        mock.patch.object(rc, "build_phase_results", return_value={}),
        mock.patch.object(rc, "publish_phase_results", return_value=[]),
        mock.patch.object(rc.time, "sleep", side_effect=sleep),
        mock.patch("sys.stdout", new=io.StringIO()),
    ]
    if reached is not None:
        observed = ({"reached": True, "missing": [], "units": [],
                     # 只隔离上游授权输入。实际待修图、变化与重复窗口由当前工作区提供。
                     "product_work_remaining": {"has_remaining": True}} if reached
                    else {"reached": False, "missing": ["<替身：终点未闭环>"], "units": []})
        patches.append(mock.patch.object(rc, "observe_target", return_value=observed))
    result = None
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        stack.enter_context(mock.patch.dict(os.environ))
        rmc.set_suite_environment(suite)
        try:
            rc.foreground(case_id, prepared=False)
            result = json.loads(sys.stdout.getvalue())
        except _WorkerStopped:
            result = None
    return result, client, dispatched, suite_dir


class S07ObserverBriefTests(unittest.TestCase):
    """S07 表第 1 行：Brief 首屏与段落/授权边界。"""

    def _formal_suite(self, root: Path, suite_id: str, *, authorize_update: bool = False) -> Path:
        """正式 case loader 建的两案 suite：案记录由 `select_cases` / `new_case_record` 产出，不手写案态。"""
        suite_dir = root / suite_id
        suite_dir.mkdir(parents=True, exist_ok=True)
        plans = rmc.select_cases(["auto-topup", "car-key-sharing"], all_cases=False)
        suite = {
            "schema_version": 1, "suite_id": suite_id, "status": "running",
            "authorize_update": authorize_update,
            "cases": [plan.case_id for plan in plans],
            "case_plans": [plan.as_dict() for plan in plans],
            "case_states": {plan.case_id: rmc.new_case_record(plan, authorize_update=authorize_update) for plan in plans},
            "events": [],
        }
        rmc.save_suite(suite_dir / "suite.json", suite)
        return suite_dir

    def test_observer_brief_two_case_limit_readonly_and_initial_boundary(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s07-brief-") as td:
            root = Path(td)
            suite_dir = self._formal_suite(root, "s07-brief-suite")
            saved = json.loads((suite_dir / "suite.json").read_text(encoding="utf-8"))
            before = _tree_snapshot(suite_dir)
            buf = io.StringIO()
            with mock.patch.object(rmc, "SUITES_ROOT", root), contextlib.redirect_stdout(buf):
                code = rmc.command_observer_brief("s07-brief-suite")
            self.assertEqual(0, code)
            out = buf.getvalue()
            self.assertLessEqual(len(out.splitlines()), rmc.OBSERVER_BRIEF_MAX_LINES, "observer-brief 超限")
            self.assertIn(rmc.OBSERVER_BRIEF_FILE.read_text(encoding="utf-8").strip(), out, "通用职责页没有原样进入首屏")
            for case_id, record in saved["case_states"].items():
                self.assertEqual("initial", rmc.current_segment(record))
                self.assertIn(f"| {case_id} | {record['feature']} | initial | {record['status']} "
                              f"| {record['effective_end_at']} | {rmc.derive_case_action(record)} |", out,
                              f"{case_id} 的状态行不是从已登记案态派生的")
                raw = (rmc.CASES_ROOT / case_id / "OBSERVER-BRIEF.md").read_text(encoding="utf-8")
                self.assertIn(rmc._extract_brief_segment(raw, case_id, "initial"), out)
            self.assertEqual(2, out.count("### Case："), "首屏只收本 suite 的两案")
            auto_raw = (rmc.CASES_ROOT / "auto-topup" / "OBSERVER-BRIEF.md").read_text(encoding="utf-8")
            self.assertNotIn(rmc._extract_brief_segment(auto_raw, "auto-topup", "update"), out, "未授权的 update 段案页泄进首屏")
            self.assertNotIn("resume-update", out)
            self.assertNotIn("--authorize-update", out)
            for required_kw in ("observation_stop", "user_early_stop", "external_blocker", "abort_update", "--early-end-ref"):
                self.assertIn(required_kw, out, f"observer-brief 缺少 {required_kw}")
            for forbidden in ("送审。", "实现方案。", "交付门选", "完成本段交付动作", "--delivery-option", "正常收工要求终点闭环"):
                self.assertNotIn(forbidden, out)
            self.assertFalse((suite_dir / "observer-handoff.json").exists())
            self.assertEqual(before, _tree_snapshot(suite_dir), "observer-brief 必须严格只读")

            # 坏件走同一个公开入口：缺通用页、缺案页、案页缺当前段边界、越界——一律拒绝，不截断输出、不写任何文件
            cases_root = root / "bad-cases"
            for case_id in ("auto-topup", "car-key-sharing"):
                (cases_root / case_id).mkdir(parents=True)
                (cases_root / case_id / "OBSERVER-BRIEF.md").write_bytes(
                    (rmc.CASES_ROOT / case_id / "OBSERVER-BRIEF.md").read_bytes())
            good_auto = (cases_root / "auto-topup" / "OBSERVER-BRIEF.md").read_text(encoding="utf-8")

            def refuse(brief_file: Path, cases: Path) -> tuple[str, str]:
                buf_bad = io.StringIO()
                with mock.patch.object(rmc, "SUITES_ROOT", root), \
                        mock.patch.object(rmc, "OBSERVER_BRIEF_FILE", brief_file), \
                        mock.patch.object(rmc, "CASES_ROOT", cases), contextlib.redirect_stdout(buf_bad):
                    try:
                        rmc.command_observer_brief("s07-brief-suite")
                    except SystemExit as exc:
                        return str(exc), buf_bad.getvalue()
                return "", buf_bad.getvalue()

            reason, printed = refuse(root / "missing.md", cases_root)
            self.assertIn("缺少观察者通用职责页", reason)
            self.assertEqual("", printed)
            self.assertEqual(before, _tree_snapshot(suite_dir), "拒绝也不得写")

            (cases_root / "car-key-sharing" / "OBSERVER-BRIEF.md").unlink()
            reason, printed = refuse(rmc.OBSERVER_BRIEF_FILE, cases_root)
            self.assertIn("缺少案页 Brief", reason)
            self.assertEqual("", printed)
            self.assertEqual(before, _tree_snapshot(suite_dir), "拒绝也不得写")
            (cases_root / "car-key-sharing" / "OBSERVER-BRIEF.md").write_bytes(
                (rmc.CASES_ROOT / "car-key-sharing" / "OBSERVER-BRIEF.md").read_bytes())

            (cases_root / "auto-topup" / "OBSERVER-BRIEF.md").write_text(
                good_auto.replace("<!-- segment:initial -->\n", "").replace("<!-- /segment:initial -->\n", ""),
                encoding="utf-8")
            reason, printed = refuse(rmc.OBSERVER_BRIEF_FILE, cases_root)
            self.assertIn("缺少当前段边界标记", reason)
            self.assertEqual("", printed)
            self.assertEqual(before, _tree_snapshot(suite_dir), "拒绝也不得写")

            (cases_root / "auto-topup" / "OBSERVER-BRIEF.md").write_text(
                good_auto.replace("<!-- segment:initial -->\n",
                                  "<!-- segment:initial -->\n" + "".join(f"第 {i} 行\n" for i in range(160))),
                encoding="utf-8")
            reason, printed = refuse(rmc.OBSERVER_BRIEF_FILE, cases_root)
            self.assertIn("超出物理行上限", reason)
            self.assertEqual("", printed, "越界时不得截断输出")
            self.assertEqual(before, _tree_snapshot(suite_dir), "拒绝也不得写")

            # 合法例外：同一正式案已获授权进入 update 段时，update 段案页与授权续更命令才进首屏（初始边界不是写死的过滤）
            update_dir = self._formal_suite(root, "s07-brief-update", authorize_update=True)
            update_suite = json.loads((update_dir / "suite.json").read_text(encoding="utf-8"))
            update_suite["case_states"]["auto-topup"]["checkpoint_stage"] = "update"  # command_resume_update 成功后登记的段
            rmc.save_suite(update_dir / "suite.json", update_suite)
            update_before = _tree_snapshot(update_dir)
            buf_update = io.StringIO()
            with mock.patch.object(rmc, "SUITES_ROOT", root), contextlib.redirect_stdout(buf_update):
                self.assertEqual(0, rmc.command_observer_brief("s07-brief-update"))
            out_update = buf_update.getvalue()
            self.assertIn(rmc._extract_brief_segment(auto_raw, "auto-topup", "update"), out_update)
            self.assertIn("resume-update", out_update)
            self.assertIn("| car-key-sharing | ISSUE-206 | initial |", out_update, "没配第二段的案仍是初始段")
            self.assertEqual(update_before, _tree_snapshot(update_dir), "observer-brief 必须严格只读")


class S07ProbeDedupAndStallTests(unittest.TestCase):
    """S07 表第 2、3 行：5s 纯 Node 状态探针、结构化/NL 双重去重、清窗及有界中性续行。"""

    def test_r3_non_empty_stop_turn_prompts_reach_observer_without_keyword_filter(self) -> None:
        """S07 R3：真实 worker 的非空公开停轮话术一律原样送观察者（无关键词/标点滤除），授权与 fallback 来源可查；
        真实空话术不被截成中性催办，而是按「原话不完整」交宿主取全文。"""
        with tempfile.TemporaryDirectory(prefix="s07-r3-obs-") as td:
            root, _fig_id = _reading_workspace(Path(td))
            plan = rmc.load_case_plan("auto-topup")
            want_ids = [s["id"] for s in plan.interaction_script
                        if str(s.get("segment") or "initial") == "initial"
                        and s.get("expected_kind") in (None, "story_gate")]
            guarded = next(s for s in plan.interaction_script if s.get("exclude_when"))
            last_suite_dir: Path | None = None
            last_saved: dict | None = None
            for idx, said in enumerate((
                "请确认本单使用哪个限额？",
                "请确认重登次序在实现层先清缓存还是先刷新令牌？",
                "正文已写，继续整理。",
            ), start=1):
                suite_id = f"s-r3-{idx}"
                seen: dict = {}

                def on_wait(_turn, _out_dir, state, *, said=said, seen=seen, suite_id=suite_id):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        seen["code"] = rmc.command_poll(suite_id, 0, 4000)
                    seen["payload"] = json.loads(buf.getvalue())
                    seen["state"] = state
                    return True

                result, _client, dispatched, suite_dir = _real_worker_chain(
                    Path(td) / f"run-{idx}", root, suite_id=suite_id, said=said, on_wait=on_wait)
                self.assertIsNone(result, "演练在第一个真实停等后收场")
                self.assertEqual(0, seen["code"])
                state, payload = seen["state"], seen["payload"]
                self.assertEqual((1, "story_gate", said, True, "cli_text_events"),
                                 (state["awaiting_turn"], state["awaiting_kind"], state["awaiting_prompt"],
                                  state["awaiting_prompt_complete"], state["awaiting_prompt_source"]),
                                 "真实 worker 停轮原话与来源")
                requests = payload["adaptive_reply_requests"]
                self.assertEqual(1, len(requests), payload)
                req = requests[0]
                self.assertEqual(said, req["model_prompt"], "宿主读到的不是模型本轮原话")
                self.assertEqual(said, req["question"])
                self.assertEqual(("nl", "待判断公开提示"), (req["question_classification"], req.get("prompt_category")))
                self.assertEqual((True, "cli_text_events", "story_gate", "answer_question", "host_reply_required"),
                                 (req["prompt_complete"], req["prompt_source"], req["kind"], req["case_action"], req["reason"]))
                self.assertEqual(f"{req['run_id']}:initial:1", req["nl_dedup_key"])
                self.assertIsNone(req["structured_question_id"])
                self.assertEqual(rmc.HOST_POLICY_SENTENCE, req["host_policy"])
                self.assertEqual(want_ids, [s["id"] for s in req["candidate_steps"]], "正式 case loader 的规划条目没到宿主")
                self.assertEqual(want_ids[0], req["planned_step_id"])
                self.assertEqual(f"0/{len(plan.interaction_script)}", req["script_cursor"])
                got = next(s for s in req["candidate_steps"] if s["id"] == guarded["id"])
                self.assertEqual((guarded["applies_to"], guarded["exclude_when"], guarded["non_business_fallback"]),
                                 (got["applies_to"], got["exclude_when"], got["non_business_fallback"]), "越权边界没随候选条目送达")
                saved = json.loads((suite_dir / "suite.json").read_text(encoding="utf-8"))["case_states"]["auto-topup"]
                self.assertEqual(rmc.case_public_inputs(saved), req["case_inputs_hint"])
                self.assertEqual([], [d for d in dispatched if d[0] == "reply"], "非空停轮提示被截流成中性催办")
                view = payload["cases"][0]
                self.assertFalse(view["closure"]["target_closed"])
                self.assertTrue(view["closure"]["target_missing"], "终点缺项来自真实观测")
                last_suite_dir, last_saved = suite_dir, saved

            # 技术问（如实现次序）保留在 answer_question 并转回研发执行者，绝不被自动停轮截走或走 neutral 通道；
            # 同时核 _question_classification 各分支与 _authorized_work_remains 禁止臆断
            assert last_suite_dir is not None and last_saved is not None
            probe_ok = {"ok": True, "available": True, "outcome": "action", "work_remaining": True}
            probe_wait_q = {"ok": True, "available": True, "outcome": "wait", "kind": "human_question",
                            "question": "relogin_order", "basis": "relogin", "work_remaining": True}
            probe_fail = {"ok": False, "available": True, "error": "timeout"}
            tech_rec = dict(last_saved)
            self.assertEqual("answer_question", rmc.derive_case_action(tech_rec))
            self.assertFalse(rmc._handle_bounded_stall(
                tech_rec, {"suite_id": "s-r3-3", "bundle_root": str(last_suite_dir), "case_states": {"auto-topup": tech_rec}, "events": []},
                probe_ok,
            ))
            tech_suite = json.loads((last_suite_dir / "suite.json").read_text(encoding="utf-8"))
            tech_suite["case_states"]["auto-topup"]["story_cli_status"] = probe_wait_q
            (last_suite_dir / "suite.json").write_text(json.dumps(tech_suite), encoding="utf-8")
            with mock.patch.object(rmc, "SUITES_ROOT", last_suite_dir.parent), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(1, rmc.command_reply(
                    "s-r3-3", "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT,
                    reply_kind="neutral", run_id=str(tech_rec["run_id"]), turn="1",
                ))
                self.assertEqual(0, rmc.command_reply(
                    "s-r3-3", "auto-topup", "技术取舍交研发执行者按既有协议与实际代码决定。",
                    reply_mode="adaptive", reply_kind="answered", run_id=str(tech_rec["run_id"]), turn="1",
                ))
            self.assertEqual("structured", rmc._question_classification(tech_rec, probe_wait_q))
            self.assertEqual("unknown", rmc._question_classification({
                **tech_rec, "last_awaiting": {"run_id": tech_rec["run_id"], "turn": 1, "kind": "story_gate", "prompt": "", "no_question": True},
            }, probe_fail))
            self.assertEqual("unknown", rmc._question_classification({
                **tech_rec, "last_awaiting": {"run_id": tech_rec["run_id"], "turn": 1, "kind": "story_gate", "prompt": ""},
            }, probe_ok))
            self.assertEqual("no_question", rmc._question_classification({
                **tech_rec, "last_awaiting": {"run_id": tech_rec["run_id"], "turn": 1, "kind": "story_gate", "prompt": "", "no_question": True},
            }, probe_ok))
            self.assertIsNone(rmc._authorized_work_remains(
                {"closure": {"target_closed": False}}, {"ok": True, "outcome": "wait", "next": "ask"},
            ))
            self.assertFalse(rmc._authorized_work_remains(
                {"closure": {"target_closed": False, "product_work_remaining": {"has_remaining": True}}},
                {"ok": True, "outcome": "complete", "work_remaining": False},
            ))

            # 真实空话术：worker 记「原话不完整」，宿主被要求取全文，而不是被截成中性催办
            seen_empty: dict = {}

            def on_empty_wait(_turn, _out_dir, state):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    seen_empty["code"] = rmc.command_poll("s-r3-empty", 0, 4000)
                seen_empty["payload"] = json.loads(buf.getvalue())
                seen_empty["state"] = state
                return True

            result, _client, dispatched, _suite_dir = _real_worker_chain(
                Path(td) / "run-empty", root, suite_id="s-r3-empty", said="", on_wait=on_empty_wait)
            self.assertIsNone(result)
            state = seen_empty["state"]
            self.assertEqual((None, False, "unavailable"),
                             (state["awaiting_prompt"], state["awaiting_prompt_complete"], state["awaiting_prompt_source"]))
            requests = seen_empty["payload"]["adaptive_reply_requests"]
            self.assertEqual(1, len(requests), seen_empty["payload"])
            req = requests[0]
            self.assertEqual("unknown", req["question_classification"])
            self.assertEqual(("fetch_full_prompt", "full_prompt_missing", "", "unavailable"),
                             (req["case_action"], req["reason"], req["model_prompt"], req["prompt_source"]))
            self.assertEqual("unavailable", seen_empty["payload"]["cases"][0]["stall_unknown_reason"], "判不了的原因可查")
            self.assertEqual([], [d for d in dispatched if d[0] == "reply"], "空话术被截成中性催办")

    def test_f5_observer_neutral_shares_bounded_stall_limit_and_progress_reset(self) -> None:
        """F5：真实 worker 的阅读停等下，观察者 neutral 与有界停轮共用同一段窗口——同一前态连续三窗才交宿主；
        原生 prompt 原样送达、合成说明单列；产品现场出现新事实或宿主真实答复后清零并可继续。"""
        with tempfile.TemporaryDirectory(prefix="s07-f5-neutral-") as td:
            root, fig_id = _reading_workspace(Path(td))
            suite_id = "s-f5"
            suite_file = Path(td) / "chain" / "story-out" / suite_id / "suite.json"
            said = "还在梳理材料。"
            log: list[dict] = []
            run_ids: list[str] = []

            def record() -> dict:
                return json.loads(suite_file.read_text(encoding="utf-8"))["case_states"]["auto-topup"]

            def poll(turn: int) -> dict:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rmc.command_poll(suite_id, 0, 4000)
                payload = json.loads(buf.getvalue())
                run_ids.append(str(payload["cases"][0]["run_id"]))
                return payload

            def reply(turn: int, text: str, kind: str) -> tuple[int, dict]:
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = rmc.command_reply(suite_id, "auto-topup", text, reply_mode="adaptive",
                                             reply_kind=kind, run_id=run_ids[-1], turn=str(turn))
                return code, json.loads(buf.getvalue())

            def on_wait(turn, _out_dir, state):
                entry: dict = {"turn": turn, "state": state}
                log.append(entry)
                entry["poll"] = poll(turn)
                if turn == 6:
                    entry["record"] = record()
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        entry["conclude_refused"] = rc.cmd_conclude("auto-topup", "本轮到此为止", run_id=run_ids[-1])
                        entry["obs_conclude_refused"] = rc.cmd_conclude(
                            "auto-topup", "条件停缺原件", run_id=run_ids[-1], stop_kind="observation_stop",
                        )
                    self.assertEqual(1, entry["conclude_refused"], "产品未闭环且无可读停测依据时，普通 conclude 必须拒绝")
                    self.assertEqual(1, entry["obs_conclude_refused"], "observation_stop 缺严格 JSON 原件时必须拒绝")
                    auth_ref = Path(td) / "f5-conclude-auth.json"
                    auth_ref.write_text(json.dumps({
                        "stop_kind": "user_early_stop",
                        "suite_id": suite_id,
                        "case_id": "auto-topup",
                        "segment": "initial",
                        "message": "S07 F5 演练停测授权凭证",
                        "timestamp": "2026-12-15T10:00:00Z",
                        "source": "user_chat_export",
                    }, ensure_ascii=False), encoding="utf-8")
                    buf2 = io.StringIO()
                    with contextlib.redirect_stdout(buf2):
                        entry["conclude"] = rc.cmd_conclude(
                            "auto-topup", "本轮到此为止", run_id=run_ids[-1], early_end_ref=str(auth_ref),
                        )
                    self.assertEqual(0, entry["conclude"], buf2.getvalue())
                    return False
                if turn == 2:
                    entry["refused"] = reply(1, "请继续推进（自由文本）", "neutral")
                entry["neutral"] = reply(turn, rmc.NEUTRAL_CONTINUATION_TEXT, "neutral")
                if turn == 1:
                    entry["dup"] = reply(turn, rmc.NEUTRAL_CONTINUATION_TEXT, "neutral")
                if turn == 5:
                    entry["stalled_poll"] = poll(turn)
                    entry["stalled_record"] = record()
                    entry["answered"] = reply(turn, "限额取 300", "answered")
                entry["record"] = record()
                if turn < 5:
                    self.assertEqual(0, entry["neutral"][0], (turn,entry["neutral"]))
                else:
                    self.assertEqual(0, entry["answered"][0], (turn,entry["answered"]))
                return False

            second_fig_holder: list[str] = []

            def _on_f5_turn(n: int) -> None:
                if n == 3:
                    second_fig_holder.append(_repair_first_figure_and_add_second(root, fig_id))

            result, client, dispatched, _suite_dir = _real_worker_chain(
                Path(td) / "chain", root, suite_id=suite_id, said=said, on_wait=on_wait, reached=True,
                on_turn=_on_f5_turn)
            self.assertIsNotNone(result, "宿主收工后 worker 没有正常收场")
            self.assertEqual(1, len(second_fig_holder))
            second_fig_id = second_fig_holder[0]
            by_turn = {entry["turn"]: entry for entry in log}
            self.assertEqual([1, 2, 3, 4, 5, 6], sorted(by_turn), "真实停等回合")
            self.assertEqual(6, len(client.prompts))
            for turn in (1, 2, 3, 4, 5):
                requests = by_turn[turn]["poll"]["adaptive_reply_requests"]
                self.assertEqual(1, len(requests), by_turn[turn]["poll"])
                req = requests[0]
                self.assertEqual(said, req["model_prompt"], "宿主读到的不是模型本轮原话")
                self.assertEqual((True, "cli_text_events", "local_reading"),
                                 (req["prompt_complete"], req["prompt_source"], req["kind"]))
                notice = req["synthetic_notice"]
                self.assertIn("本地阅读还没完成", notice)
                self.assertIn(fig_id if turn <= 2 else second_fig_id, notice)
                self.assertIn("结构检查", notice)
                self.assertNotIn(notice, req["model_prompt"], "技术待办不得混进模型原话")
                self.assertNotIn(said, notice)
            # 同前态两窗受理，第三窗才停报；同窗重复 neutral 不重发
            self.assertEqual([1, 2], [len(by_turn[t]["record"]["stall_state"]["stalled_windows"]) for t in (1, 2)])
            self.assertEqual(0, by_turn[1]["neutral"][0])
            self.assertEqual((0, True), (by_turn[1]["dup"][0], by_turn[1]["dup"][1].get("already_sent")), "同窗重复 neutral 不得重发")
            self.assertEqual(1, by_turn[2]["refused"][0])
            self.assertIn("标准中性推进语", by_turn[2]["refused"][1]["error"], "被拒的发送不得计入窗口")
            # 新事实（模型补图并经真实 story-cli 登记）之后窗口清零，重新从第 1 窗计
            self.assertEqual(1, len(by_turn[3]["record"]["stall_state"]["stalled_windows"]), "新事实后应先清零再记第 1 轮")
            self.assertNotEqual(by_turn[2]["record"]["stall_state"]["stalled_windows"][-1]["digest"],
                                by_turn[3]["record"]["stall_state"]["stalled_windows"][0]["digest"])
            self.assertEqual(2, len(by_turn[4]["record"]["stall_state"]["stalled_windows"]))
            # 第 3 窗：停报 stalled_no_question、零发送，宿主看到的是「交宿主」而不是新问
            self.assertEqual((1, True, "stalled_no_question"),
                             (by_turn[5]["neutral"][0], by_turn[5]["neutral"][1]["stalled_no_question"],
                              by_turn[5]["neutral"][1]["action"]))
            stalled = by_turn[5]["stalled_record"]
            self.assertEqual((True, "stalled_no_question", 3),
                             (stalled["stalled_no_question"], stalled["stall_state"]["status"],
                              len(stalled["stall_state"]["stalled_windows"])))
            self.assertEqual("stalled_no_question", by_turn[5]["stalled_poll"]["cases"][0]["action"])
            self.assertEqual([], by_turn[5]["stalled_poll"]["adaptive_reply_requests"])
            replies_sent = []
            for command, args in dispatched:
                if command != "reply":
                    continue
                opts = dict(zip(args[::2], args[1::2]))
                replies_sent.append((int(opts["--turn"]), opts["--text"]))
            self.assertEqual([
                (1, rmc.NEUTRAL_CONTINUATION_TEXT),
                (2, rmc.NEUTRAL_CONTINUATION_TEXT),
                (3, rmc.NEUTRAL_CONTINUATION_TEXT),
                (4, rmc.NEUTRAL_CONTINUATION_TEXT),
                (5, "限额取 300"),
            ], replies_sent, "同窗只发一次；停报窗口不得再发 neutral")
            # 恢复：宿主真实答复入队时绝不提前清窗；待 worker 实收（human_reply + reply_consumed）后进入第 6 轮才清零停滞窗
            self.assertEqual(0, by_turn[5]["answered"][0])
            enqueued = by_turn[5]["record"]
            self.assertEqual(3, len(enqueued["stall_state"]["stalled_windows"]), "仅入队不得提前清空停滞窗")
            self.assertNotEqual("host_reply", enqueued["stall_state"].get("reset_by"))
            self.assertEqual("answered", enqueued["host_reply_kinds"][-1])
            self.assertEqual("限额取 300", client.prompts[5], "宿主真实答复没有作为下一轮原话交给同一次对话")
            recovered = by_turn[6]["record"]
            self.assertEqual((False, [], "verified_progress"),
                             (recovered["stalled_no_question"], recovered["stall_state"]["stalled_windows"],
                              recovered["stall_state"].get("reset_by")))
            # 收工：宿主的 conclude 经真实入口消费，worker 正常收场
            self.assertEqual(0, by_turn[6]["conclude"])
            self.assertEqual(("host_concluded", "host_concluded", "本轮到此为止"),
                             (result["stop_reason"], result["reading_handoff"], result["conclude_reason"]))
            self.assertEqual(("business_closed_reading_incomplete", "pending", False),
                             (result["pipeline"]["status"], result["closure"]["reading"]["state"], result["target_complete"]))

            # 对照（T8 真实外部阻断）：outcome=blocked 时零催办、不入停轮窗口（与上面的两催第三窗停报对照）
            blocked_rec = json.loads(suite_file.read_text(encoding="utf-8"))["case_states"]["auto-topup"]
            blocked_rec["stall_state"] = {"segment": "initial", "stalled_windows": [], "status": "active"}
            blocked_rec["last_awaiting"] = {"run_id": run_ids[-1], "turn": 8, "kind": "story_gate", "prompt": "", "no_question": True}
            blocked_rec["status"] = rmc.WAITING_STATUS
            probe_blocked = {"ok": True, "outcome": "blocked", "work_remaining": True, "reason": "8_open_decisions"}
            self.assertFalse(rmc._handle_bounded_stall(
                blocked_rec,
                {"suite_id": suite_id, "bundle_root": str(suite_file.parent), "case_states": {"auto-topup": blocked_rec}, "events": []},
                probe_blocked,
            ), "真实外部阻断时必须零催办")
            self.assertEqual([], blocked_rec["stall_state"]["stalled_windows"])


class S01ObserverBriefAndAttributionTests(unittest.TestCase):
    """2.0.9 S01 observer_neutral 显式归因边界、同窗去重、停轮不重置与并存阻断。"""

    def test_neutral_reply_requires_explicit_observer_session_or_brief_context(self) -> None:
        import contextlib  # noqa: PLC0415
        import io  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s01-attr-") as td:
            root = Path(td)
            suites_dir = root / "suites"
            suite_id = "suite-s01-attr"
            sdir = suites_dir / suite_id
            rdir = sdir / "cases" / "auto-topup" / "run-1"
            rdir.mkdir(parents=True)
            (rdir / "state.json").write_text(json.dumps({
                "case": "auto-topup", "feature": "AR90006", "run_id": "run-1",
                "status": "awaiting_reply", "awaiting_turn": 1, "awaiting_kind": "clarify",
                "awaiting_question": "当前阶段已就绪，请按既有决定继续推进下一步吗？",
                "lease_expires_epoch": 9999999999,
            }), encoding="utf-8")
            (sdir / "suite.json").write_text(json.dumps({
                "suite_id": suite_id,
                "bundle_root": str(sdir),
                "jobs": 1,
                "scheduler": {},
                "case_states": {
                    "auto-topup": {
                        "case": "auto-topup", "feature": "AR90006", "run_id": "run-1",
                        "out_dir": str(rdir), "status": "awaiting_reply",
                        "awaiting_turn": 1, "awaiting_kind": "clarify",
                        "last_awaiting": {
                            "run_id": "run-1", "turn": 1, "kind": "clarify",
                            "prompt": "当前阶段已就绪，请按既有决定继续推进下一步吗？",
                        },
                        "cli_session_id": "worker-cli-99",
                        "closure": {
                            "target_closed": False,
                            "product_work_remaining": {"has_remaining": True, "known": True, "unknown": False, "reasons": ["plan_pending"]},
                        },
                        "story_cli_status": {"ok": True, "outcome": "action", "work_remaining": True},
                    },
                },
                "events": [],
            }), encoding="utf-8")

            invoked: list[tuple[str, str]] = []

            def fake_invoke(cid: str, subcmd: str, *a, **kw):
                invoked.append((cid, subcmd))
                return 0, {"ok": True}, "", ""

            with mock.patch.object(rmc, "SUITES_ROOT", suites_dir), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "invoke_case", side_effect=fake_invoke):
                # 1) command_observer_brief 保持只读且不自签 observer-handoff.json；
                #    即使可编辑 JSON 填齐 host_dispatch + brief_receipt + turn_judgments，自动归因仍只给 host / unknown，
                #    仅保留 declared_observer_session / declared_observer_proof 供独立核对
                brief_buf = io.StringIO()
                with contextlib.redirect_stdout(brief_buf):
                    self.assertEqual(0, rmc.command_observer_brief(suite_id, observer_session="obs-session-42"))
                self.assertFalse((sdir / "observer-handoff.json").exists(), "command_observer_brief 不得写出自签交接文件")
                brief_sha = hashlib.sha256(brief_buf.getvalue().encode("utf-8")).hexdigest()
                full_proof = root / "verified-observer-proof.json"
                full_proof.write_text(json.dumps({
                    "schema_version": 1, "suite_id": suite_id,
                    "observer_session": "obs-session-42", "brief_sha256": brief_sha,
                    "cases": {"auto-topup": {"segment": "initial", "run_id": "run-1", "cli_session_id": "worker-cli-99"}},
                    "host_dispatch": {"dispatch_id": "disp-001", "dispatched_at": "2026-12-15T10:00:00Z",
                                      "host_session": "host-main-01", "observer_session": "obs-session-42", "brief_sha256": brief_sha},
                    "brief_receipt": {"dispatch_id": "disp-001", "received_at": "2026-12-15T10:00:02Z",
                                      "observer_session": "obs-session-42", "brief_sha256": brief_sha},
                    "turn_judgments": [{"dispatch_id": "disp-001", "case_id": "auto-topup", "segment": "initial",
                                        "run_id": "run-1", "turn": 1, "observer_session": "obs-session-42",
                                        "judgment": "no_question_continue", "returned_at": "2026-12-15T10:01:00Z"}],
                }), encoding="utf-8")

                buf1 = io.StringIO()
                with contextlib.redirect_stdout(buf1):
                    c1 = rmc.command_reply(
                        suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT, reply_mode="adaptive",
                        reply_kind="neutral", run_id="run-1", turn="1",
                        observer_session="obs-session-42", observer_proof=str(full_proof), brief_context=True,
                    )
                self.assertEqual(0, c1, buf1.getvalue())
                self.assertTrue(json.loads(buf1.getvalue()).get("ok"))
                self.assertEqual(1, len(invoked))
                s_doc = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                s1 = s_doc["case_states"]["auto-topup"]
                w1 = s1["stall_state"]["stalled_windows"][-1]
                self.assertEqual(("host", None, "unknown"),
                                 (w1.get("source"), w1.get("observer_session"), w1.get("observer_identity_status")), w1)
                self.assertEqual("obs-session-42", s1["last_reply_attribution"].get("declared_observer_session"))
                self.assertEqual(str(full_proof), s1["last_reply_attribution"].get("declared_observer_proof"))
                sum_view = rmc.summary(s_doc)
                self.assertEqual((None, "unknown"), (sum_view["observer_session"], sum_view["observer_identity_status"]))

                # 同窗重复发送不得重派（保同窗消费幂等）
                buf_dup = io.StringIO()
                with contextlib.redirect_stdout(buf_dup):
                    self.assertEqual(0, rmc.command_reply(
                        suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT, reply_mode="adaptive",
                        reply_kind="neutral", run_id="run-1", turn="1",
                    ))
                self.assertTrue(json.loads(buf_dup.getvalue()).get("already_sent"))
                self.assertEqual(1, len(invoked), "同窗重复 neutral 不得再调用 invoke_case")

                # 无证明 / 自报凭证 / 会话碰撞 (worker-cli-99) / 伪造 SHA-256 -> 均回退 host / unknown
                self_proof = root / "self-reported-proof.json"
                self_proof.write_text(json.dumps({
                    "schema_version": 1, "suite_id": suite_id,
                    "observer_session": "obs-session-42", "brief_sha256": brief_sha,
                    "cases": {"auto-topup": {"segment": "initial", "run_id": "run-1", "cli_session_id": "worker-cli-99"}},
                }), encoding="utf-8")
                self.assertEqual(("host", None, "unknown"),
                                 rmc._neutral_actor_attribution(s_doc, "obs-session-42", case_id="auto-topup", record=s1))
                self.assertEqual(("host", None, "unknown"),
                                 rmc._neutral_actor_attribution(s_doc, "obs-session-42", case_id="auto-topup", record=s1, observer_proof=str(self_proof)))
                bad_doc = json.loads(full_proof.read_text(encoding="utf-8"))
                bad_doc["observer_session"] = "worker-cli-99"
                full_proof.write_text(json.dumps(bad_doc), encoding="utf-8")
                self.assertEqual(("host", None, "unknown"),
                                 rmc._neutral_actor_attribution(s_doc, "worker-cli-99", case_id="auto-topup", record=s1, observer_proof=str(full_proof)))
                bad_doc["observer_session"] = "obs-session-42"
                bad_doc["brief_sha256"] = "0" * 64
                full_proof.write_text(json.dumps(bad_doc), encoding="utf-8")
                self.assertEqual(("host", None, "unknown"),
                                 rmc._neutral_actor_attribution(s_doc, "obs-session-42", case_id="auto-topup", record=s1, observer_proof=str(full_proof)))

                # 2) answered 真实首答忠实记录归因（无证明记 host + unknown）
                (rdir / "reply.json").unlink(missing_ok=True)
                st2 = json.loads((rdir / "state.json").read_text(encoding="utf-8"))
                st2["awaiting_turn"] = 2
                (rdir / "state.json").write_text(json.dumps(st2), encoding="utf-8")
                s_doc["case_states"]["auto-topup"]["awaiting_turn"] = 2
                s_doc["case_states"]["auto-topup"]["last_awaiting"]["turn"] = 2
                (sdir / "suite.json").write_text(json.dumps(s_doc), encoding="utf-8")
                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    c2 = rmc.command_reply(suite_id, "auto-topup", "限额 500 元", reply_mode="adaptive",
                                           reply_kind="answered", run_id="run-1", turn="2")
                self.assertEqual(0, c2, buf2.getvalue())
                obs_rows = [json.loads(ln) for ln in (sdir / "cases" / "auto-topup" / "observations.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
                last_ans = [r for r in obs_rows if r.get("turn") == "2"][-1]
                self.assertEqual(("answered", "host", "unknown"),
                                 (last_ans.get("reply_kind"), last_ans.get("source"), last_ans.get("observer_identity_status")))

    def test_s01_stall_dedup_first_non_reset_and_coexisting_blocker(self) -> None:
        """S01：同 (run_id, segment, turn) 先去重；改措辞/ready->blocked/新增阻断/未收首答/target_closed/阶段数均不重置；
        未知与隔离不促办且不清窗；两催后第 3 窗停报 stalled_no_question；同 CU 解阻才清零；manual neutral 守门；
        真实同窗消费与重复刷新保幂等；有向解阻与新阻断并存时指认推进对象且不掩盖新增阻断。"""
        import contextlib  # noqa: PLC0415
        import copy  # noqa: PLC0415
        import io  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        self.assertFalse(hasattr(rmc, "_collect_substantive_artifacts"), "不得保留目录 rglob 产物清零分支")
        with tempfile.TemporaryDirectory(prefix="s01-stall-") as td:
            root = Path(td)
            out_dir = root / "cases" / "auto-topup" / "r1"
            out_dir.mkdir(parents=True)
            probe_ok = {"ok": True, "available": True, "outcome": "action", "work_remaining": True}
            probe_wait_q = {"ok": True, "available": True, "outcome": "wait", "kind": "human_question",
                            "question": "q1", "basis": "missing_rule", "work_remaining": True}
            base_rec = {
                "case": "auto-topup", "feature": "AR90006", "run_id": "r1",
                "out_dir": str(out_dir), "status": rmc.WAITING_STATUS,
                "checkpoint_stage": "initial",
                "last_awaiting": {"run_id": "r1", "turn": 1, "kind": "story_gate", "prompt": "", "no_question": True},
                "story_cli_status": probe_ok,
                "closure": {
                    "target_closed": False, "target_missing": ["初版缺图"], "unknown": False,
                    "product_status": {"state": "known", "unknown": False},
                    "product_work_remaining": {"has_remaining": True, "reasons": ["plan_pending"]},
                    "publish_state": {"state": "unverified", "status": "failed", "reason": "network timeout"},
                    "reading": {"state": "pending", "items": [{"id": "f1", "state": "pending"}], "problems": ["图未审"]},
                    "units": [
                        {"change_unit_id": "cu-1", "design": "constructable",
                         "phases": {"spec": {"state": "open", "missing": ["spec"]}}},
                        {"change_unit_id": "cu-2", "design": "constructable",
                         "phases": {"spec": {"state": "closed", "missing": []}}},
                    ],
                },
                "answered_questions": [], "answered_steps": [],
            }
            snap0 = rmc._substantive_progress_snapshot(base_rec)
            # 1) 同 (run_id, segment, turn) 先去重，即使后续 cls='structured' 或 snapshot 有进展也不清零已记录窗口
            rec_dup = copy.deepcopy(base_rec)
            rec_dup["stall_state"] = {
                "segment": "initial",
                "stalled_windows": [{"run_id": "r1", "segment": "initial", "turn": "1", "snapshot": snap0}],
                "status": "active",
            }
            rec_dup["closure"]["units"][0]["phases"]["spec"]["state"] = "closed"
            prep_dup = rmc._prepare_neutral_stall_window(rec_dup, run_id="r1", seg="initial", turn="1", cls="structured")
            self.assertEqual("duplicate", prep_dup["action"])
            self.assertEqual(1, len(prep_dup["windows"]))
            # _handle_bounded_stall 对同窗口 structured 也先去重，不抹除已有窗口
            rec_dup["story_cli_status"] = {"ok": True, "outcome": "wait", "kind": "clarify", "question": "q1", "basis": "b1"}
            suite_dup = {"suite_id": "s-dup", "bundle_root": str(root), "case_states": {"auto-topup": rec_dup}, "events": []}
            self.assertFalse(rmc._handle_bounded_stall(rec_dup, suite_dup, rec_dup["story_cli_status"]))
            self.assertEqual(1, len(rec_dup["stall_state"]["stalled_windows"]))

            # 2) 非有向进展均不重置：仅改措辞、ready->blocked、constructable->unconstructable、新增阻断、
            #    未收首答、registered_sha 非读回、target_closed 翻真、错误同义改写、阶段序号变动
            def _variant(patch_fn):
                v = copy.deepcopy(base_rec)
                patch_fn(v)
                return v

            non_reset_cases = [
                ("wording_only", _variant(lambda v: (
                    v["closure"].__setitem__("target_missing", ["换成另一句缺项描述"]),
                    v["closure"]["reading"].__setitem__("problems", ["另一种措辞的报错"]),
                    v["closure"]["product_work_remaining"].__setitem__("reasons", ["换个说法"]),
                    v["closure"]["publish_state"].__setitem__("reason", "换一句原因"),
                ))),
                ("ready->blocked", _variant(lambda v: v["story_cli_status"].__setitem__("outcome", "blocked"))),
                ("constructable->unconstructable", _variant(lambda v: v["closure"]["units"][0].__setitem__("design", "unconstructable"))),
                ("added_blocker", _variant(lambda v: v.__setitem__("isolation", {"pending_host_check": [{"call_id": "x"}], "pending_host_check_count": 1}))),
                ("unreceived_first_reply", _variant(lambda v: v["answered_questions"].append({"id": "q1", "basis": "b1", "segment": "initial"}))),
                ("missing_worker_consume_event", _variant(lambda v: (v["answered_questions"].append({"id": "q2", "basis": "b2", "segment": "initial"}), v.__setitem__("human_wait_events", None)))),
                ("registered_sha_not_readback", _variant(lambda v: v["closure"].__setitem__("publish_state", {"state": "known", "status": "submitted", "archived": True, "registered_story_sha256": "abc123"}))),
                ("target_closed_flip", _variant(lambda v: v["closure"].__setitem__("target_closed", True))),
                ("error_synonym", _variant(lambda v: v["closure"].__setitem__("publish_state", {"state": "unverified", "status": "error", "reason": "remote down"}))),
                ("phase_count", _variant(lambda v: v.update(current_phase="plan", highest_phase_reached="coding"))),
            ]
            for tag, cand in non_reset_cases:
                reply_f = out_dir / "reply.json"
                if tag == "unreceived_first_reply":
                    reply_f.write_text('{"text":"a"}', encoding="utf-8")
                else:
                    reply_f.unlink(missing_ok=True)
                self.assertFalse(
                    rmc._analyze_directional_progress(snap0, rmc._substantive_progress_snapshot(cand))["progressed"],
                    f"{tag} 不得触发进展重置",
                )
            (out_dir / "reply.json").unlink(missing_ok=True)
            # 对照：真实远端 readback_sha256 才触发有向推进
            readback_ok = _variant(lambda v: v["closure"].__setitem__("publish_state", {"state": "known", "status": "submitted", "readback_sha256": "f" * 64}))
            self.assertIn("publish:readback_confirmed", rmc._analyze_directional_progress(snap0, rmc._substantive_progress_snapshot(readback_ok))["progressed_objects"])

            # 2b) 改措辞不清窗、未知与隔离不促办、两催后第 3 窗停报、同 CU 解阻才清零与观测统一字段
            rec_stall = copy.deepcopy(base_rec)
            rec_stall["stall_state"] = {"segment": "initial", "stalled_windows": [], "status": "active"}
            suite_stall = {"suite_id": "s-stall", "bundle_root": str(root), "case_states": {"auto-topup": rec_stall}, "events": []}
            with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")):
                self.assertTrue(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                self.assertEqual(1, len(rec_stall["stall_state"]["stalled_windows"]))
                rec_stall["closure"]["target_missing"] = ["换另一句缺项描述"]
                rec_stall["closure"]["reading"]["problems"] = ["另一种措辞报错"]
                rec_stall["last_awaiting"]["turn"] = 2
                self.assertTrue(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                self.assertEqual(2, len(rec_stall["stall_state"]["stalled_windows"]), "仅改措辞不得重置停轮计数")
                obs = [json.loads(ln) for ln in (root / "cases" / "auto-topup" / "observations.jsonl").read_text(encoding="utf-8").splitlines()]
                self.assertEqual(("bounded_stall", [], []), (obs[-1]["source"], obs[-1]["deliver"], obs[-1]["covered_steps"]))
                # 切入 unknown 与隔离待核均不得促办且不清窗
                rec_stall["closure"]["unknown"] = True
                rec_stall["closure"]["product_work_remaining"]["has_remaining"] = None
                rec_stall["last_awaiting"]["turn"] = 3
                self.assertFalse(rmc._handle_bounded_stall(rec_stall, suite_stall, {"ok": False, "available": True, "error": "err"}))
                self.assertEqual(2, len(rec_stall["stall_state"]["stalled_windows"]), "进入 unknown 不得重置停轮计数")
                rec_stall["closure"]["unknown"] = False
                rec_stall["closure"]["product_work_remaining"]["has_remaining"] = True
                rec_stall["isolation"] = {"pending_host_check": [{"call_id": "c1", "resolved_path": "/ext/a"}], "pending_host_check_count": 1}
                self.assertFalse(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                # 恢复无隔离、第 3 窗无有向推进 -> 停报 stalled_no_question
                rec_stall["isolation"] = {}
                rec_stall["closure"]["target_closed"] = True
                self.assertTrue(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                self.assertEqual(3, len(rec_stall["stall_state"]["stalled_windows"]))
                self.assertEqual("stalled_no_question", rec_stall["stall_state"]["status"])
                # 同一 CU cu-1 同一阶段 spec 从 open -> closed -> 清零并从第 1 窗重计
                rec_stall["closure"]["units"][0]["phases"]["spec"] = {
                    "state": "closed", "missing": [], "native": {"kind": "executed", "completion": {"summary": True, "closure": True, "verdict": "PASS"}},
                }
                rec_stall["last_awaiting"]["turn"] = 4
                self.assertTrue(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                self.assertEqual(1, len(rec_stall["stall_state"]["stalled_windows"]))
                self.assertEqual("active", rec_stall["stall_state"]["status"])

            # 2c) manual neutral 守门：拒补料/structured/wait/complete/隔离待核；放行 nl+action+has_remaining=True
            sdir_m = root / "suites" / "s-manual"
            sdir_m.mkdir(parents=True)
            rec_manual = {
                **base_rec,
                "supplements": [{"file": "note.md"}],
                "last_awaiting": {"run_id": "r1", "turn": 5, "kind": "clarify", "prompt": "补充说明即可", "prompt_complete": True},
            }
            (sdir_m / "suite.json").write_text(json.dumps({
                "suite_id": "s-manual", "bundle_root": str(sdir_m),
                "case_states": {"auto-topup": rec_manual}, "events": [],
            }), encoding="utf-8")
            with mock.patch.object(rmc, "SUITES_ROOT", root / "suites"), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(1, rmc.command_reply("s-manual", "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT,
                                                     reply_kind="neutral", deliver=["note.md"], run_id="r1", turn="5"))
                for bad_patch in (
                    {"story_cli_status": probe_wait_q},
                    {"story_cli_status": {"ok": True, "outcome": "wait", "work_remaining": True}},
                    {"story_cli_status": {"ok": True, "outcome": "complete", "work_remaining": False}},
                    {"story_cli_status": probe_ok, "isolation": {"pending_host_check": [{"call_id": "i1"}], "pending_host_check_count": 1}},
                ):
                    s_doc = json.loads((sdir_m / "suite.json").read_text(encoding="utf-8"))
                    s_doc["case_states"]["auto-topup"].update(bad_patch)
                    (sdir_m / "suite.json").write_text(json.dumps(s_doc), encoding="utf-8")
                    self.assertEqual(1, rmc.command_reply("s-manual", "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT,
                                                         reply_kind="neutral", run_id="r1", turn="5"), bad_patch)
                s_doc = json.loads((sdir_m / "suite.json").read_text(encoding="utf-8"))
                s_doc["case_states"]["auto-topup"].update(story_cli_status=probe_ok, isolation={})
                (sdir_m / "suite.json").write_text(json.dumps(s_doc), encoding="utf-8")
                self.assertEqual(0, rmc.command_reply("s-manual", "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT,
                                                     reply_kind="neutral", run_id="r1", turn="5"))

            # 3) R4 真实同窗消费与重复刷新保幂等（仅入队 / auto_continue / 旧轮 / 缺 reply_consumed 不重置；
            #    同 (r1, initial, 2) 首次实收推进一次，重复刷新不再次推进）
            ev_path = out_dir / "events.jsonl"
            rec_r4 = copy.deepcopy(base_rec)
            rec_r4["answered_questions"] = [
                {"id": "q1", "basis": "b1", "segment": "initial", "run_id": "r1", "turn": "2"},
            ]
            st_r4 = {"run_id": "r1", "status": rmc.WAITING_STATUS, "run_dir": str(out_dir), "checkpoint_stage": "initial"}
            with mock.patch.object(rmc, "run_pointer_state", return_value=st_r4):
                (out_dir / "reply.json").write_text('{"text":"答复1"}', encoding="utf-8")
                ev_path.write_text(json.dumps({"event": "turn_end", "turn": 2}) + "\n", encoding="utf-8")
                rec_r4["human_wait_events"] = 99
                rmc.refresh_record(rec_r4)
                snap_enqueued = rmc._substantive_progress_snapshot(rec_r4)
                self.assertFalse(rmc._analyze_directional_progress(snap0, snap_enqueued)["progressed"], "仅入队不得认作实收")

                (out_dir / "reply.json").unlink(missing_ok=True)
                ev_path.write_text(
                    json.dumps({"event": "reply_consumed", "turn": 2, "segment": "initial", "source": "auto_continue"}) + "\n",
                    encoding="utf-8",
                )
                rmc.refresh_record(rec_r4)
                snap_auto = rmc._substantive_progress_snapshot(rec_r4)
                self.assertEqual([], rec_r4["consumed_human_replies"])
                self.assertFalse(rmc._analyze_directional_progress(snap_enqueued, snap_auto)["progressed"])

                ev_path.write_text(
                    json.dumps({"event": "human_reply", "turn": 1, "segment": "initial", "text": "旧答"}) + "\n"
                    + json.dumps({"event": "reply_consumed", "turn": 1, "segment": "initial", "source": "human"}) + "\n",
                    encoding="utf-8",
                )
                rmc.refresh_record(rec_r4)
                snap_old = rmc._substantive_progress_snapshot(rec_r4)
                self.assertFalse(rmc._analyze_directional_progress(snap_auto, snap_old)["progressed"], "旧轮实收不得配对新轮问题")

                ev_path.write_text(
                    ev_path.read_text(encoding="utf-8")
                    + json.dumps({"event": "human_reply", "turn": 2, "segment": "initial", "text": "答复1"}) + "\n",
                    encoding="utf-8",
                )
                rmc.refresh_record(rec_r4)
                snap_half = rmc._substantive_progress_snapshot(rec_r4)
                self.assertFalse(rmc._analyze_directional_progress(snap_old, snap_half)["progressed"], "缺少 reply_consumed 不得认作实收")

                ev_path.write_text(
                    ev_path.read_text(encoding="utf-8")
                    + json.dumps({"event": "reply_consumed", "turn": 2, "segment": "initial", "source": "human"}) + "\n",
                    encoding="utf-8",
                )
                rmc.refresh_record(rec_r4)
                snap_first = rmc._substantive_progress_snapshot(rec_r4)
                first_res = rmc._analyze_directional_progress(snap_half, snap_first)
                self.assertIn("question:q1:answered_received", first_res["progressed_objects"])

                rmc.refresh_record(rec_r4)
                snap_repeat = rmc._substantive_progress_snapshot(rec_r4)
                self.assertFalse(rmc._analyze_directional_progress(snap_first, snap_repeat)["progressed"], "重复刷新不得再次重置停轮计数")

            # 4) 有向推进（cu-1 closed）与新增阻断（cu-2 unconstructable）并存 -> 归因推进对象且不掩盖阻断
            rec_co = copy.deepcopy(base_rec)
            rec_co["stall_state"] = {
                "segment": "initial",
                "stalled_windows": [{"run_id": "r1", "segment": "initial", "turn": "1", "snapshot": snap0}],
                "status": "active",
            }
            rec_co["closure"]["units"] = [
                {"change_unit_id": "cu-1", "design": "constructable", "phases": {"spec": {"state": "closed", "missing": []}}},
                {"change_unit_id": "cu-2", "design": "unconstructable", "phases": {"spec": {"state": "closed", "missing": []}}},
            ]
            prep_co = rmc._prepare_neutral_stall_window(rec_co, run_id="r1", seg="initial", turn="2", cls="no_question")
            self.assertIn("unit:cu-1:spec:closed", prep_co["progressed_objects"])
            self.assertIn("unit:cu-2:design:constructable_to_unconstructable", prep_co["coexisting_blockers"])
            self.assertEqual(prep_co["coexisting_blockers"], rec_co["stall_blockers"])
            self.assertEqual(prep_co["coexisting_blockers"], prep_co["stall"].get("coexisting_blockers"))

    def test_rework_r07_observer_direct_trivial_policy_required_and_review_verified_boundary(self):
        import end_target
        from test_knowledge_task import consumer
        from test_s03_story_and_svg import DRAFT
        from ext_workspace import git_init_excluding_framework

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            git_init_excluding_framework(root)
            harness = root / "framework" / "harness"
            ts_reg = str(harness / "node_modules" / "ts-node" / "register" / "transpile-only")
            en = subprocess.run(
                ["node", "-r", ts_reg, str(harness / "scripts" / "extension.ts"),
                 "enable", "--project-root", str(root), "--ability", "devops", "--binding", "story-policy"],
                cwd=str(harness), capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, en.returncode, en.stdout + en.stderr)
            home = Path(tmp) / "host"
            session = home / "projects" / "offline.jsonl"
            session.parent.mkdir(parents=True)
            session.write_text(
                json.dumps({
                    "type": "user", "uuid": "u_r07", "sessionId": "offline", "cwd": str(root),
                    "timestamp": "2026-12-01T12:00:00Z",
                    "message": {"role": "user", "content": "按特别简单流程处理 AR-R07-OBS，只需调整按钮文字"},
                }, ensure_ascii=False) + "\n",
                encoding="utf8",
            )
            env = {**os.environ, "CLAUDE_CONFIG_DIR": str(home)}
            # 原话未写 local/archive（publication=unspecified），但 story-policy 对 AR 前缀要求成文且无蓝图
            script = r"""
              const auto = utils('automatic-request');
              const pub = utils('design-publication');
              const wb = utils('phase-write-boundary');
              const cfg = JSON.parse(args[0]);
              (async () => {
                const prep = await auto.prepareDesignRequestWithSource({
                  projectRoot, frameworkRoot, blueprintId: 'AR-R07-OBS',
                  sessionRef: cfg.session + '#u_r07', fixedScale: 'trivial',
                  designIntent: { user_id: 'u_r07', publication: 'unspecified' },
                });
                const rf = path.relative(projectRoot, prep.requestFile).split(path.sep).join('/');
                const rt = path.join(projectRoot, 'doc', 'reports', 'rt-r07');
                const makeInv = (role, output, guard) => {
                  const id = `${role}-1`;
                  const rdir = path.join(rt, 'phases', role, id); fs.mkdirSync(rdir, { recursive: true });
                  const rep = path.join(rdir, 'report.md'); fs.writeFileSync(rep, output, 'utf8');
                  return {
                    ok: true, started: true, output, invokeId: id, providerSessionId: `sess-${role}`,
                    reportRef: path.relative(projectRoot, rep).split(path.sep).join('/'),
                    preSnapshot: guard.pre, postSnapshot: wb.capturePhaseInvocationSnapshot(guard.resolution, guard.options),
                  };
                };
                let docRelObs = null;
                const author = async (_i, guard) => {
                  docRelObs = guard.storyScope.document;
                  const storyFile = path.resolve(projectRoot, docRelObs);
                  fs.mkdirSync(path.dirname(storyFile), { recursive: true });
                  fs.writeFileSync(storyFile, cfg.draft, 'utf8');
                  return makeInv('design-publication-author', JSON.stringify({ status: 'ready', document: docRelObs, resources: [], editor_sources: [], view_paths: [] }), guard);
                };
                const verifier = async (_i, guard) => makeInv('design-publication-verifier', JSON.stringify({
                  status: 'ready', findings: [],
                  observations: [{ subject: docRelObs + '#mermaid-1', basis: 'source', evidence: [docRelObs + '#mermaid-1'], finding: '核对内联 Mermaid 流程源与正文一致；无显示要求，未实看渲染画面。' }],
                }), guard);
                const res = await pub.deliverDesignPublication({ projectRoot, frameworkRoot, blueprintId: 'AR-R07-OBS', requestFile: rf }, 'direct', author, rt, verifier);
                console.log(JSON.stringify({ res, rf }));
              })();
            """
            run_js = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e",
                 "const [projectRoot, ...args] = process.argv.slice(1);"
                 "const frameworkRoot = projectRoot + '/framework';"
                 "const fs = require('node:fs'), path = require('node:path');"
                 "const utils = name => require('./scripts/utils/' + name + '.ts');\n" + script,
                 str(root), json.dumps({"session": str(session), "draft": DRAFT})],
                cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, run_js.returncode, run_js.stdout + run_js.stderr)
            info = json.loads(run_js.stdout.strip().splitlines()[-1])
            self.assertEqual("local", info["res"]["status"], info)

            # 1) observe_target.mjs 在无蓝图且原话无 local/archive 字面时仍须解析直接请求与出版态（走独立 publication_requests 参数）
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                obs = end_target.observe_native(
                    root, "", (), feature="AR-R07-OBS", publication_requests=(info["rf"],), story_initiated=True,
                )
            self.assertTrue(obs["framework_verified"], obs)
            sp = obs.get("story_publication") or {}
            self.assertEqual("local_reviewed", sp.get("state"), sp)
            self.assertTrue(sp.get("complete") and sp.get("review_required") and sp.get("review_verified"), sp)
            self.assertTrue(sp.get("authoritative_completion"), sp)
            self.assertEqual(2, len(sp.get("accepted_invocations") or []), sp)
            self.assertEqual(info["rf"], sp.get("request_file"), sp)

            # 1b) S08 端到端闭环：真实 S05 受控交付的 observe_target 权威接收投影 -> measure_run 与最终报告一致；
            #     撤走权威接收投影后仅有 ready 不得判 known/2
            import measure_run
            real_run_dir = Path(tmp) / "real-s08-run"
            pres_dir = real_run_dir / "native-requests" / "r-obs"
            pres_dir.mkdir(parents=True)
            req_abs = root / info["rf"]
            req_copied = json.loads(req_abs.read_text(encoding="utf8"))
            req_copied["request_file"] = info["rf"]
            (pres_dir / "request.json").write_text(json.dumps(req_copied, ensure_ascii=False), encoding="utf8")
            shutil.copy2(req_abs.parent / "publication.json", pres_dir / "publication.json")
            # 无 state.json 权威接收投影：仅凭 publication.json 的 ready 不得判 known 或 accepted_final=2
            n_bare = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=real_run_dir)["delegations"]["native_invocations"]
            self.assertEqual("partial", n_bare["status"], n_bare)
            self.assertIsNone(n_bare["accepted_final"], n_bare)
            # 写入真实 observe_target 产出的 story_publication 权威接收投影 -> known 且 accepted_final=2
            (real_run_dir / "state.json").write_text(json.dumps({"closure": {"publish_state": sp}}, ensure_ascii=False), encoding="utf8")
            n_auth = measure_run.native_delegations({"present": False, "read": [], "problems": []}, run_dir=real_run_dir)["delegations"]["native_invocations"]
            self.assertEqual("known", n_auth["status"], n_auth)
            self.assertEqual(2, n_auth["accepted_final"], n_auth)
            self.assertEqual({x["invoke_id"] for x in sp["accepted_invocations"]},
                             {x["invoke_id"] for x in n_auth["items"] if x["accepted_final"] is True})

            # 2) story_delivery 用同一 --request-file 检查同一输出根下的正文，且不把缺失宿主原件当成已审
            cli_rel = "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                sd = end_target.story_delivery(root, "doc/features", "AR-R07-OBS", cli_rel, obs.get("story_acceptance"), native_publication=sp)
            self.assertTrue(sd["ok"] and sd["structure_ok"] and sd["native_accepted"] and sd["review_verified"], sd)
            self.assertEqual(info["rf"], sd["request_file"])

            # 2b) S20 跨步联验：只读 story-cli status --request-file 回传版本标识、三段式问答交接与受管完成态，零写盘
            before_ro = _tree_snapshot(root)
            st_cli = subprocess.run(
                ["node", str(root / cli_rel), "status", "--feature", "AR-R07-OBS", "--request-file", info["rf"], "--json"],
                cwd=str(root), env=env, capture_output=True, text=True, encoding="utf8", timeout=60,
            )
            self.assertEqual(0, st_cli.returncode, st_cli.stdout + st_cli.stderr)
            st_doc = json.loads(st_cli.stdout)
            self.assertTrue(st_doc.get("edition_id") and (st_doc.get("edition") or {}).get("edition_id") == st_doc.get("edition_id"), st_doc)
            req_rows = (st_doc.get("managed") or {}).get("requests") or []
            self.assertEqual(1, len(req_rows), st_doc)
            self.assertTrue((req_rows[0].get("completion") or {}).get("complete") is True, req_rows[0])
            self.assertEqual("local", ((req_rows[0].get("completion") or {}).get("result") or {}).get("status"), req_rows[0])
            self.assertIn("1. 材料已放进 ", (st_doc.get("confirmation_handoff") or {}).get("user_prompt", ""))
            self.assertEqual(before_ro, _tree_snapshot(root), "只读 story-cli status 不得写盘")

            # 3) 对照：无宿主 native_publication 时记 unobserved_native / review_verified=False（绝不拿插件自报替代）
            sd_unobs = end_target.story_delivery(root, "doc/features", "AR-R07-OBS", cli_rel, None, native_publication=None)
            self.assertEqual("missing", sd_unobs["review_status"])
            self.assertFalse(sd_unobs["review_verified"])

            # 4) 对照：把 publication.json 改为 archived 但缺有效独立审读判词时，archived 不得反推 review_verified=True
            pub_path = (root / info["rf"]).parent / "publication.json"
            orig_pub_bytes = pub_path.read_bytes()
            pub_doc = json.loads(orig_pub_bytes.decode("utf8"))
            pub_doc["review"] = {"verdict": {"status": "needs_revision", "findings": []}}
            pub_doc["delivery"] = {"status": "archived"}
            pub_path.write_text(json.dumps(pub_doc, ensure_ascii=False, indent=2), encoding="utf8")
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                obs_arch_unrev = end_target.observe_native(
                    root, "", (), feature="AR-R07-OBS", publication_requests=(info["rf"],), story_initiated=True,
                )
            self.assertFalse((obs_arch_unrev.get("story_publication") or {}).get("review_verified"), obs_arch_unrev)

            # 5) S08 观察分流：完整 delivery 误走 --deliver-publication（无 run_id）走 publication_requests，不误进 source_only 核验，
            #    同时展示 publish_state 稿件现状与工程未达（reached=False）；多出版候选不选最近一个
            pub_path.write_bytes(orig_pub_bytes)
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                deliv_obs = end_target.observe(
                    root, "doc/features", "AR-R07-OBS", {"kind": "delivery"},
                    case=None, story_build=cli_rel,
                    batches=[(["check-component-blueprint.ts", "--deliver-publication", "--request-file", info["rf"]],
                              {"request_file": info["rf"]})],
                )
            self.assertFalse(deliv_obs["reached"], "仅有直接出版回件无工程 run 时不得判 delivery 到达")
            self.assertFalse(any("仅取本单" in m for m in deliv_obs["missing"]), deliv_obs["missing"])
            self.assertEqual("known", deliv_obs["publish_state"]["state"], deliv_obs["publish_state"])
            self.assertEqual("local_reviewed", deliv_obs["publish_state"]["publication_state"])

            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                amb_obs = end_target.observe_native(
                    root, "", (), feature="AR-R07-OBS",
                    publication_requests=(info["rf"], "doc/reports/request/other/component-design/request.json"),
                    story_initiated=True,
                )
            self.assertEqual("unreadable", (amb_obs.get("story_publication") or {}).get("state"), amb_obs)
            self.assertIn("多份独立交稿请求", (amb_obs.get("story_publication") or {}).get("error", ""))

            # 6) S08 _source_index ES 模块直读（替代失效的 --action blueprint CLI）与编译缓存外置不遮蔽真实业务/受保护文件变化
            idx, bp_ref, why = rc._source_index("AR-R07-OBS", project_root=root)
            self.assertIsNotNone(idx, (bp_ref, why))
            self.assertTrue(any(f["path"] == info["rf"] for f in idx.get("projectFiles", [])), idx)

            out_dir = Path(tmp) / "case-out"
            out_dir.mkdir(parents=True, exist_ok=True)
            cli_env = rc.build_cli_env(out_dir, "claude", workspace=root)
            for k in ("NODE_COMPILE_CACHE", "V8_COMPILE_CACHE_CACHE_DIR", "TS_NODE_CACHE_DIRECTORY"):
                cache_p = Path(cli_env[k]).resolve()
                self.assertFalse(cache_p.is_relative_to(root.resolve()), f"{k} 必须位于工作区外：{cache_p}")
            before_ws = _tree_snapshot(root)
            # 无模型 Node 子进程写入编译缓存目录 -> 工作区零变化；修改 framework.local.json 或业务源码 -> 保持可见
            p_cache = subprocess.run(
                ["node", "-e", "const fs=require('fs'),p=require('path'); fs.writeFileSync(p.join(process.env.V8_COMPILE_CACHE_CACHE_DIR,'probe.bin'),'c');"],
                cwd=str(root), env={**os.environ, **cli_env}, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(0, p_cache.returncode, p_cache.stderr)
            self.assertEqual(before_ws, _tree_snapshot(root), "外置编译缓存写入不得改变工作区正式输入")
            (root / "framework.local.json").write_text('{"probe":true}\n', encoding="utf8")
            self.assertNotEqual(before_ws, _tree_snapshot(root), "受保护文件 framework.local.json 的变化必须保持可见")

    def test_s25_issue6_request_stability_issue7_readonly_and_status_readonly_cause_attribution(self) -> None:
        """S25：实行为验证 #6（待配对实时工具事件不刷改 request.json 摘要）、#7（公开 --readonly --json 检视零清理）、
        status 严格只读与 resolve-isolation 缺因留待核/归因继承。"""
        from test_knowledge_task import consumer
        from ext_workspace import git_init_excluding_framework

        with tempfile.TemporaryDirectory(prefix="s25-up67-") as tmp:
            root = Path(tmp) / "proj"
            consumer(root)
            git_init_excluding_framework(root)
            harness = root / "framework" / "harness"
            home = Path(tmp) / "host"
            session = home / "projects" / "offline-s25.jsonl"
            session.parent.mkdir(parents=True)
            session.write_text(
                json.dumps({
                    "type": "user", "uuid": "u_s25", "sessionId": "offline-s25", "cwd": str(root),
                    "timestamp": "2026-12-24T01:00:00Z",
                    "message": {"role": "user", "content": "开发 AR-S25-CHECK 测试单，只改一处说明"},
                }, ensure_ascii=False) + "\n",
                encoding="utf8",
            )
            env = {**os.environ, "CLAUDE_CONFIG_DIR": str(home)}
            prep_js = (
                "const [projectRoot, sessionRef] = process.argv.slice(1);"
                "const frameworkRoot = projectRoot + '/framework';"
                "const auto = require('./scripts/utils/automatic-request.ts');"
                "(async () => {"
                "  const p = await auto.prepareDesignRequestWithSource({ projectRoot, frameworkRoot, blueprintId: 'AR-S25-CHECK', sessionRef, fixedScale: 'trivial', designIntent: { user_id: 'u_s25', publication: 'none' } });"
                "  console.log(JSON.stringify({ requestFile: p.requestFile }));"
                "})();"
            )
            r1 = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e", prep_js, str(root), f"{session}#u_s25"],
                cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, r1.returncode, r1.stdout + r1.stderr)
            req_path = Path(json.loads(r1.stdout.strip().splitlines()[-1])["requestFile"])
            # 第二次稳态调用固定基线字节（首建后复调）
            r1b = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e", prep_js, str(root), f"{session}#u_s25"],
                cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, r1b.returncode, r1b.stdout + r1b.stderr)
            req_bytes_1 = req_path.read_bytes()
            req_json_1 = json.loads(req_bytes_1.decode("utf8"))
            self.assertNotIn("source_results", req_json_1.get("intake_context") or {}, "Issue #6：request.json 不得持久化易变 source_results")

            # 模拟 attended --next 期间原生会话新增待配对工具调用（未返回结果），重跑同请求不得刷改 request.json 字节
            with session.open("a", encoding="utf8") as fh:
                fh.write(json.dumps({
                    "type": "assistant", "uuid": "a_pending_next", "sessionId": "offline-s25", "cwd": str(root),
                    "timestamp": "2026-12-24T01:00:05Z",
                    "message": {"role": "assistant", "content": [
                        {"type": "tool_use", "id": "tu_next_1", "name": "pwsh", "input": {"command": "npm run goal -- --next"}}
                    ]},
                }, ensure_ascii=False) + "\n")
            r2 = subprocess.run(
                ["node", "-r", "ts-node/register/transpile-only", "-e", prep_js, str(root), f"{session}#u_s25"],
                cwd=str(harness), env=env, capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, r2.returncode, r2.stdout + r2.stderr)
            self.assertEqual(req_bytes_1, req_path.read_bytes(), "Issue #6：待配对实时工具事件不得改变已签 request.json 字节")
            self.assertNotIn("source_results", json.loads(req_path.read_text(encoding="utf8")).get("intake_context") or {})

            # Issue #7：公开 --readonly --json 检视对残留目录零清理，且与安装声明一致
            leftover = root / "doc" / "extensions" / ".extension-install" / "leftover-s25" / "keep.txt"
            leftover.parent.mkdir(parents=True, exist_ok=True)
            leftover.write_text("keep-s25", encoding="utf8")
            npm_bin = "npm.cmd" if sys.platform == "win32" else "npm"
            insp = subprocess.run(
                [npm_bin, "--prefix", str(harness), "run", "--silent", "extension", "--",
                 "inspect", "devops", "--project-root", str(root), "--readonly", "--json"],
                cwd=str(root), capture_output=True, text=True, encoding="utf8", timeout=80,
            )
            self.assertEqual(0, insp.returncode, insp.stdout + insp.stderr)
            insp_doc = json.loads(insp.stdout)
            self.assertEqual("inspect", insp_doc.get("action"))
            self.assertEqual([], insp_doc.get("cleaned"))
            self.assertEqual("keep-s25", leftover.read_text(encoding="utf8"), "Issue #7：--readonly 检视必须零清理残留文件")

            # status 严格只读（对 suite.json 与 <run_dir>/native-sessions/ 均零写入）+ resolve-isolation 缺因留待核（unknown）且确认收到不清除污染
            suites_dir = Path(tmp) / "suites"
            sid = "suite-s25-ro"
            sdir = suites_dir / sid
            sdir.mkdir(parents=True)
            ro_run_dir = sdir / "cases" / "car-key-sharing" / "r-s25"
            ro_run_dir.mkdir(parents=True, exist_ok=True)
            (ro_run_dir / "events.jsonl").write_text("", encoding="utf8")
            (ro_run_dir / "state.json").write_text(json.dumps({
                "run_id": "r-s25", "status": rmc.WAITING_STATUS, "run_dir": str(ro_run_dir),
            }, ensure_ascii=False), encoding="utf8")
            suite_file = sdir / "suite.json"
            suite_file.write_text(json.dumps({
                "suite_id": sid, "status": "running", "bundle_root": str(sdir), "jobs": 1, "scheduler": {},
                "case_states": {
                    "car-key-sharing": {
                        "case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "r-s25",
                        "workspace": str(root),
                        "status": rmc.WAITING_STATUS, "end_at": "delivery", "effective_end_at": "delivery",
                        "isolation": {"run_id": "r-s25", "contaminated": True, "contaminated_segments": ["whole"],
                                      "confirmed_count": 1, "pending_host_check": [], "pending_host_check_count": 0},
                    },
                },
                "events": [],
            }, ensure_ascii=False, indent=2), encoding="utf8")
            before_suite = suite_file.read_bytes()
            live_capture_calls: list[Path] = []
            buf_st = io.StringIO()
            with mock.patch.dict(os.environ, {
                    rc.run_layout.RUN_BUNDLE_ENV: str(sdir),
                    rc.run_layout.BUNDLE_ALLOWED_ROOT_ENV: str(suites_dir),
                }), \
                    mock.patch.object(rmc, "SUITES_ROOT", suites_dir), \
                    mock.patch.object(rmc, "OUT_ROOT", suites_dir), \
                    mock.patch.object(rmc, "run_pointer_state", return_value={
                        "run_id": "r-s25", "status": rmc.WAITING_STATUS, "run_dir": str(ro_run_dir),
                    }), \
                    mock.patch.object(rmc, "_refresh_live_native_sessions",
                                      side_effect=lambda rd, rec: live_capture_calls.append(rd) or {"status": "captured"}), \
                    contextlib.redirect_stdout(buf_st):
                self.assertEqual(0, rmc.command_status(sid))
                self.assertEqual([], live_capture_calls, "command_status 只读模式严禁触发 _refresh_live_native_sessions 写盘")
                self.assertFalse((ro_run_dir / "native-sessions").exists())
                # 对照：poll/默认非只读 refresh_record 仍正常捕获实时原生会话
                rmc.refresh_record(json.loads(suite_file.read_text(encoding="utf8"))["case_states"]["car-key-sharing"])
                self.assertEqual([ro_run_dir], live_capture_calls, "默认 refresh_record 必须保留原生会话捕获能力")
            self.assertEqual(before_suite, suite_file.read_bytes(), "status 必须严格只读不改写 suite.json")
            self.assertTrue(json.loads(buf_st.getvalue()).get("read_only"))

            buf_ack = io.StringIO()
            with mock.patch.dict(os.environ, {
                    rc.run_layout.RUN_BUNDLE_ENV: str(sdir),
                    rc.run_layout.BUNDLE_ALLOWED_ROOT_ENV: str(suites_dir),
                }), \
                    mock.patch.object(rmc, "SUITES_ROOT", suites_dir), \
                    mock.patch.object(rmc, "OUT_ROOT", suites_dir), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    contextlib.redirect_stdout(buf_ack):
                self.assertEqual(0, rmc.command_resolve_isolation(
                    sid, "car-key-sharing", "acknowledge_contaminated", "保全现场待后续核查泄露通道"))
            ack_doc = json.loads(buf_ack.getvalue())
            self.assertTrue(ack_doc["contaminated"], "acknowledge_contaminated 不得清除污染")
            self.assertEqual("unknown", ack_doc["resolution"]["cause"])
            self.assertEqual("pending_attribution", ack_doc["resolution"]["cause_status"])


if __name__ == "__main__":
    unittest.main()
