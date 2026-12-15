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

import design_fixture  # noqa: E402
import end_target  # noqa: E402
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
    """真实消费工程：装开发源扩展，真实 story-cli 登记正式图；作者草稿 SVG 已放上但还没派独立复核，
    产品自判本地阅读未完成。返回（工程根, 正式图 ID）。"""
    root = td / "proj"
    link_framework(root)
    shutil.copytree(DEV_EXT_ROOT, root / "doc" / "extensions")
    feat = root / "doc" / "features" / fid
    (feat / "AR" / "story-src").mkdir(parents=True)
    (feat / "AR" / "story.md").write_text(_STORY_TEXT, encoding="utf-8")
    _register_figures(root, fid)
    marks = re.findall(r"<!-- story-figure:([A-Za-z0-9][\w-]*):begin -->",
                       (feat / "AR" / "story.md").read_text(encoding="utf-8"))
    if len(marks) != 1:
        raise AssertionError(f"正式图登记结果异常：{marks}")
    (feat / "AR" / "figures").mkdir(parents=True, exist_ok=True)
    (feat / "AR" / "figures" / f"{marks[0]}.svg").write_text(_SVG_DRAFT, encoding="utf-8")
    return root, marks[0]


def _add_second_figure(root: Path, fid: str = "AR90006") -> None:
    """模型这一轮补了一张正式图：真实 `story-cli view --mode prepare` 登记它，产品现场出现新事实。"""
    story_p = root / "doc" / "features" / fid / "AR" / "story.md"
    story_p.write_text(story_p.read_text(encoding="utf-8") + _SECOND_FIGURE, encoding="utf-8")
    _register_figures(root, fid)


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
        observed = ({"reached": True, "missing": [], "units": []} if reached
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
            for idx, said in enumerate((
                "请确认本单使用哪个限额？",
                "本单的单笔限额取哪个值，烦请明确。",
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
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        entry["conclude_refused"] = rc.cmd_conclude("auto-topup", "本轮到此为止", run_id=run_ids[-1])
                    self.assertEqual(1, entry["conclude_refused"], "产品未闭环且无可读停测依据时，普通 conclude 必须拒绝")
                    auth_ref = Path(td) / "f5-conclude-auth.md"
                    auth_ref.write_text(
                        "---\n"
                        "stop_kind: user_early_stop\n"
                        f"suite_id: {suite_id}\n"
                        "case: auto-topup\n"
                        "segment: initial\n"
                        "---\n"
                        "S07 F5 演练停测授权凭证\n",
                        encoding="utf-8",
                    )
                    buf2 = io.StringIO()
                    with contextlib.redirect_stdout(buf2):
                        entry["conclude"] = rc.cmd_conclude(
                            "auto-topup", "本轮到此为止", run_id=run_ids[-1], early_end_ref=str(auth_ref),
                        )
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
                return False

            result, client, dispatched, _suite_dir = _real_worker_chain(
                Path(td) / "chain", root, suite_id=suite_id, said=said, on_wait=on_wait, reached=True,
                on_turn=lambda n: _add_second_figure(root) if n == 3 else None)
            self.assertIsNotNone(result, "宿主收工后 worker 没有正常收场")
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
                self.assertIn(fig_id, notice)
                self.assertIn("尚未派单独立复核", notice)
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
            # 恢复：宿主真实答复被受理，停轮态清零，同一次对话继续
            self.assertEqual(0, by_turn[5]["answered"][0])
            recovered = by_turn[5]["record"]
            self.assertEqual((False, [], "host_reply"),
                             (recovered["stalled_no_question"], recovered["stall_state"]["stalled_windows"],
                              recovered["stall_state"]["reset_by"]))
            self.assertEqual("answered", recovered["host_reply_kinds"][-1])
            self.assertEqual("限额取 300", client.prompts[5], "宿主真实答复没有作为下一轮原话交给同一次对话")
            # 收工：宿主的 conclude 经真实入口消费，worker 正常收场
            self.assertEqual(0, by_turn[6]["conclude"])
            self.assertEqual(("host_concluded", "host_concluded", "本轮到此为止"),
                             (result["stop_reason"], result["reading_handoff"], result["conclude_reason"]))
            self.assertEqual(("business_closed_reading_incomplete", "pending", False),
                             (result["pipeline"]["status"], result["closure"]["reading"]["state"], result["target_complete"]))


class S01ObserverBriefAndAttributionTests(unittest.TestCase):
    """2.0.9 S01 观察者简报固定句、首屏 <=150 行、去技术菜单预期与 observer_neutral 显式归因边界。"""

    FIXED_OBSERVER_SENTENCE = (
        "先核当前回合完整原话。只答本案原件授权你决定的业务事项，依据同一项真实立场答复。"
        "技术取舍交研发执行者。当前没有需业务方决定的问题且仍有获准待办时，经外层入口续行。"
        "停测由外层按已获准窗口办理。原件不全时先取原件，将未核实事项保留为未知。"
    )
    HOST_DUTY_SENTENCE = (
        "按本案已经给出的事实与权限回答当前问题。技术安排由研发依实际工作决定。"
        "需要新增业务决定时说明缺少哪一项依据。"
    )

    def test_observer_brief_contains_s01_fixed_sentences_and_strips_menu_preanswers(self) -> None:
        import contextlib  # noqa: PLC0415
        import io  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s01-brief-") as td:
            root = Path(td)
            suites_dir = root / "suites"
            suite_id = "suite-s01-brief"
            sdir = suites_dir / suite_id
            sdir.mkdir(parents=True)
            for cid, feat in (("auto-topup", "AR90006"), ("car-key-sharing", "ISSUE-206")):
                rdir = sdir / "cases" / cid / "run-1"
                rdir.mkdir(parents=True)
                (rdir / "state.json").write_text(json.dumps({
                    "case": cid, "feature": feat, "run_id": "run-1", "status": "running",
                }), encoding="utf-8")
            (sdir / "suite.json").write_text(json.dumps({
                "suite_id": suite_id,
                "bundle_root": str(sdir),
                "jobs": 1,
                "scheduler": {},
                "case_states": {
                    "auto-topup": {"case": "auto-topup", "feature": "AR90006", "run_id": "run-1", "status": "running"},
                    "car-key-sharing": {"case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "run-1", "status": "running"},
                },
                "events": [],
            }), encoding="utf-8")

            buf = io.StringIO()
            with mock.patch.object(rmc, "SUITES_ROOT", suites_dir), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    contextlib.redirect_stdout(buf):
                rc_code = rmc.command_observer_brief(suite_id)
            self.assertEqual(0, rc_code)
            out = buf.getvalue()
            lines = out.splitlines()
            self.assertLessEqual(len(lines), 150, f"observer-brief 首屏超 150 行：{len(lines)}")
            self.assertIn(self.FIXED_OBSERVER_SENTENCE, out)
            self.assertIn(self.HOST_DUTY_SENTENCE, out)
            for forbidden in ("送审。", "实现方案。", "交付门选", "完成本段交付动作", "--delivery-option"):
                self.assertNotIn(forbidden, out)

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
                            "run_id": "run-1",
                            "turn": 1,
                            "kind": "clarify",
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

            with mock.patch.object(rmc, "SUITES_ROOT", suites_dir), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")):
                # 1) 无首屏交接凭证（包括 bare --observer-session 与 brief_context=True 旁路）-> 一律归因 host，observer_identity_status=unknown
                buf1 = io.StringIO()
                with contextlib.redirect_stdout(buf1):
                    c1 = rmc.command_reply(suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT, reply_mode="adaptive",
                                           reply_kind="neutral", run_id="run-1", turn="1", brief_context=True)
                self.assertEqual(0, c1, buf1.getvalue())
                self.assertTrue(json.loads(buf1.getvalue()).get("ok"))
                s1 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))["case_states"]["auto-topup"]
                w1 = s1["stall_state"]["stalled_windows"][-1]
                self.assertEqual("host", w1.get("source"), w1)
                self.assertIsNone(w1.get("observer_session"), w1)
                self.assertEqual("unknown", w1.get("observer_identity_status"), w1)
                sum_unverified = rmc.summary(json.loads((sdir / "suite.json").read_text(encoding="utf-8")))
                self.assertEqual((None, "unknown"),
                                 (sum_unverified["observer_session"], sum_unverified["observer_identity_status"]))

                # turn=2 仅传裸 --observer-session（无交接凭证）仍然必须归因 host
                (rdir / "reply.json").unlink(missing_ok=True)
                st = json.loads((rdir / "state.json").read_text(encoding="utf-8"))
                st["awaiting_turn"] = 2
                (rdir / "state.json").write_text(json.dumps(st), encoding="utf-8")
                sdoc = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                sdoc["case_states"]["auto-topup"]["awaiting_turn"] = 2
                sdoc["case_states"]["auto-topup"]["last_awaiting"]["turn"] = 2
                (sdir / "suite.json").write_text(json.dumps(sdoc), encoding="utf-8")

                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    c2 = rmc.command_reply(suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT, reply_mode="adaptive",
                                           reply_kind="neutral", run_id="run-1", turn="2",
                                           observer_session="obs-session-42")
                self.assertEqual(0, c2, buf2.getvalue())
                s2 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))["case_states"]["auto-topup"]
                w2 = s2["stall_state"]["stalled_windows"][-1]
                self.assertEqual(("host", None, "unknown"),
                                 (w2.get("source"), w2.get("observer_session"), w2.get("observer_identity_status")), w2)

                # 2) 通过真实 command_observer_brief --observer-session 签发可核验交接凭证（含 brief SHA-256 + suite/case/segment + 独立会话）
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, rmc.command_observer_brief(suite_id, observer_session="obs-session-42"))
                sum_verified = rmc.summary(json.loads((sdir / "suite.json").read_text(encoding="utf-8")))
                self.assertEqual(("obs-session-42", "known"),
                                 (sum_verified["observer_session"], sum_verified["observer_identity_status"]))

                # 同窗重置停轮后再测 turn=3：携带匹配交接凭证 -> observer_neutral；且非 neutral（answered）同样记真实归因
                sdoc3 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                sdoc3["case_states"]["auto-topup"]["stall_state"] = {"segment": "initial", "stalled_windows": [], "status": "active"}
                sdoc3["case_states"]["auto-topup"]["awaiting_turn"] = 3
                sdoc3["case_states"]["auto-topup"]["last_awaiting"]["turn"] = 3
                (sdir / "suite.json").write_text(json.dumps(sdoc3), encoding="utf-8")
                buf3 = io.StringIO()
                with contextlib.redirect_stdout(buf3):
                    c3 = rmc.command_reply(suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT, reply_mode="adaptive",
                                           reply_kind="neutral", run_id="run-1", turn="3",
                                           observer_session="obs-session-42")
                self.assertEqual(0, c3, buf3.getvalue())
                s3 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))["case_states"]["auto-topup"]
                w3 = s3["stall_state"]["stalled_windows"][-1]
                self.assertEqual(("observer_neutral", "obs-session-42", "known"),
                                 (w3.get("source"), w3.get("observer_session"), w3.get("observer_identity_status")), w3)

                # 会话碰撞（与 worker-cli-99 同名）或伪造 SHA-256 -> 拒绝并回退 host / unknown
                handoff_p = sdir / "observer-handoff.json"
                bad_handoff = json.loads(handoff_p.read_text(encoding="utf-8"))
                bad_handoff["observer_session"] = "worker-cli-99"
                handoff_p.write_text(json.dumps(bad_handoff), encoding="utf-8")
                self.assertEqual(("host", None, "unknown"),
                                 rmc._neutral_actor_attribution(json.loads((sdir / "suite.json").read_text(encoding="utf-8")),
                                                                "worker-cli-99", case_id="auto-topup", record=s3))
                bad_handoff["observer_session"] = "obs-session-42"
                bad_handoff["brief_sha256"] = "0" * 64
                handoff_p.write_text(json.dumps(bad_handoff), encoding="utf-8")
                self.assertEqual((None, "unknown"),
                                 (rmc.summary(json.loads((sdir / "suite.json").read_text(encoding="utf-8")))["observer_session"],
                                  rmc.summary(json.loads((sdir / "suite.json").read_text(encoding="utf-8")))["observer_identity_status"]))

                # 3) answered 回话同样忠实记录实际归因（无证明记 host + unknown）
                sdoc4 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                sdoc4["case_states"]["auto-topup"]["awaiting_turn"] = 4
                sdoc4["case_states"]["auto-topup"]["last_awaiting"]["turn"] = 4
                (sdir / "suite.json").write_text(json.dumps(sdoc4), encoding="utf-8")
                buf4 = io.StringIO()
                with contextlib.redirect_stdout(buf4):
                    c4 = rmc.command_reply(suite_id, "auto-topup", "限额 500 元", reply_mode="adaptive",
                                           reply_kind="answered", run_id="run-1", turn="4")
                self.assertEqual(0, c4, buf4.getvalue())
                obs_rows = [json.loads(ln) for ln in (sdir / "cases" / "auto-topup" / "observations.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
                last_ans = [r for r in obs_rows if r.get("turn") == "4"][-1]
                self.assertEqual(("answered", "host", "unknown"),
                                 (last_ans.get("reply_kind"), last_ans.get("source"), last_ans.get("observer_identity_status")))

    def test_r2_r3_neutral_stall_wording_vs_progress_nl_classification_and_isolation(self) -> None:
        """R2/R3：删除正则猜词后非空提示统一标为 nl/待判断公开提示；探针不可用或未证无问退回 unknown；
        仅措辞变化与 unknown 不重置停轮计数；仅可核验实质进展或新结构化问题才重置；有界停轮受隔离阻断且统一观测格式；
        manual neutral 拒自由文本/补料/structured/unknown/不可执行态，允许 nl+has_remaining=True+action。"""
        import contextlib  # noqa: PLC0415
        import io  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        self.assertFalse(hasattr(rmc, "_NON_NEUTRAL_PROMPT_RE"), "R2 禁止保留关键词正则猜问")

        with tempfile.TemporaryDirectory(prefix="s07-r2r3-") as td:
            root = Path(td)
            ws = root / "ws"
            feat_dir = ws / "doc" / "features" / "AR90006"
            (feat_dir / "AR" / "figures").mkdir(parents=True)
            (feat_dir / "AR" / "review").mkdir(parents=True)
            (feat_dir / "AR" / "story.md").write_text("# AR90006\n", encoding="utf-8")
            suite_id = "s-r2r3"
            sdir = root / "suites" / suite_id
            sdir.mkdir(parents=True)

            # 1) _question_classification 各分支核验（含原死分支修复）
            probe_ok = {"ok": True, "available": True, "outcome": "action", "work_remaining": True}
            probe_wait_q = {"ok": True, "available": True, "outcome": "wait", "kind": "human_question",
                            "question": "q1", "basis": "missing_rule", "work_remaining": True}
            probe_fail = {"ok": False, "available": True, "error": "timeout"}

            base_rec = {
                "case": "auto-topup", "feature": "AR90006", "run_id": "r1",
                "workspace": str(ws), "status": rmc.WAITING_STATUS,
                "current_phase": "story", "highest_phase_reached": "story",
                "closure": {
                    "target_closed": False, "target_missing": ["初版缺图"],
                    "reading": {"state": "pending", "items": [{"id": "fig1", "state": "pending"}], "problems": ["图未审"]},
                    "product_work_remaining": {"has_remaining": True, "reasons": ["待审"]},
                    "publish_state": {"state": "not_ready", "reason": "draft"},
                },
                "last_awaiting": {"run_id": "r1", "turn": 1, "kind": "story_gate", "prompt": "补充说明一下即可，不含问号", "prompt_complete": True},
                "story_cli_status": probe_ok,
            }
            self.assertEqual("nl", rmc._question_classification(base_rec, probe_ok))
            self.assertEqual("structured", rmc._question_classification(base_rec, probe_wait_q))
            self.assertEqual("unknown", rmc._question_classification({
                **base_rec, "last_awaiting": {"run_id": "r1", "turn": 1, "kind": "story_gate", "prompt": "", "prompt_complete": False},
            }, probe_ok))
            # 空提示但探针不可用/未证 no_question -> 必须返回 unknown（修复原死分支）
            self.assertEqual("unknown", rmc._question_classification({
                **base_rec, "last_awaiting": {"run_id": "r1", "turn": 1, "kind": "story_gate", "prompt": "", "no_question": True},
            }, probe_fail))
            self.assertEqual("unknown", rmc._question_classification({
                **base_rec, "last_awaiting": {"run_id": "r1", "turn": 1, "kind": "story_gate", "prompt": ""},
            }, probe_ok))
            self.assertEqual("no_question", rmc._question_classification({
                **base_rec, "last_awaiting": {"run_id": "r1", "turn": 1, "kind": "story_gate", "prompt": "", "no_question": True},
            }, probe_ok))

            # 2) request_host_reply / adaptive_requests 投影 "待判断公开提示"
            suite = {
                "suite_id": suite_id, "bundle_root": str(sdir),
                "case_states": {"auto-topup": dict(base_rec)}, "events": [],
            }
            rmc.request_host_reply(suite["case_states"]["auto-topup"], suite)
            reqs = rmc.adaptive_requests(suite)
            self.assertEqual(1, len(reqs))
            self.assertEqual(("nl", "待判断公开提示"), (reqs[0]["question_classification"], reqs[0].get("prompt_category")))

            # 3) _authorized_work_remains 禁止使用 target_closed / bool(next) 臆断
            self.assertIsNone(rmc._authorized_work_remains(
                {"closure": {"target_closed": False}}, {"ok": True, "outcome": "wait", "next": "ask"},
            ))
            self.assertFalse(rmc._authorized_work_remains(
                {"closure": {"target_closed": False, "product_work_remaining": {"has_remaining": True}}},
                {"ok": True, "outcome": "complete", "work_remaining": False},
            ))

            # 4) 仅改措辞与退回 unknown 不重置停轮计数；实质产物（如新 svg / review）才重置
            rec_stall = {
                **base_rec,
                "last_awaiting": {"run_id": "r1", "turn": 1, "kind": "story_gate", "prompt": "", "no_question": True},
                "stall_state": {"segment": "initial", "stalled_windows": [], "status": "active"},
            }
            suite_stall = {"suite_id": suite_id, "bundle_root": str(sdir), "case_states": {"auto-topup": rec_stall}, "events": []}
            with mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")):
                self.assertTrue(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                self.assertEqual(1, len(rec_stall["stall_state"]["stalled_windows"]))
                # 仅修改 target_missing / reading.problems / pwr.reasons / publish_state.reason 措辞 -> 不清零！
                rec_stall["closure"]["target_missing"] = ["换成另一句缺项描述"]
                rec_stall["closure"]["reading"]["problems"] = ["另一种措辞的报错"]
                rec_stall["closure"]["product_work_remaining"]["reasons"] = ["换个说法"]
                rec_stall["closure"]["publish_state"]["reason"] = "换一句原因"
                rec_stall["last_awaiting"]["turn"] = 2
                self.assertTrue(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                self.assertEqual(2, len(rec_stall["stall_state"]["stalled_windows"]), "仅措辞变化不得重置停轮计数")
                # 观测记录包含统一字段
                obs = [json.loads(ln) for ln in (sdir / "cases" / "auto-topup" / "observations.jsonl").read_text(encoding="utf-8").splitlines()]
                self.assertEqual(("bounded_stall", [], []), (obs[-1]["source"], obs[-1]["deliver"], obs[-1]["covered_steps"]))
                # 切入 unknown 时不重置计数
                rec_stall["closure"]["unknown"] = True
                rec_stall["closure"]["product_work_remaining"]["has_remaining"] = None
                rec_stall["last_awaiting"]["turn"] = 3
                self.assertFalse(rmc._handle_bounded_stall(rec_stall, suite_stall, {"ok": False, "available": True, "error": "err"}))
                self.assertEqual(2, len(rec_stall["stall_state"]["stalled_windows"]), "进入 unknown 不得重置停轮计数")
                # 隔离待核/污染时阻断自动有界停轮
                rec_stall["closure"]["unknown"] = False
                rec_stall["closure"]["product_work_remaining"]["has_remaining"] = True
                rec_stall["isolation"] = {"pending_host_check": [{"call_id": "c1", "resolved_path": "/ext/a"}], "pending_host_check_count": 1}
                self.assertFalse(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                # 清理隔离并落盘实质新图 SVG 后，窗口清零并从第 1 窗重计
                rec_stall["isolation"] = {}
                (feat_dir / "AR" / "figures" / "flow.svg").write_text("<svg/>", encoding="utf-8")
                self.assertTrue(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                self.assertEqual(1, len(rec_stall["stall_state"]["stalled_windows"]), "真实新业务产物出现后才清零")

            # 5) manual neutral 守门：拒绝补料、structured、unknown、blocked/wait、has_remaining=False；放行 nl+action+True
            (sdir / "suite.json").write_text(json.dumps({
                "suite_id": suite_id, "bundle_root": str(sdir),
                "case_states": {
                    "auto-topup": {
                        **base_rec,
                        "supplements": [{"file": "note.md"}],
                        "last_awaiting": {"run_id": "r1", "turn": 5, "kind": "clarify", "prompt": "补充说明即可", "prompt_complete": True},
                    }
                },
                "events": [],
            }), encoding="utf-8")
            with mock.patch.object(rmc, "SUITES_ROOT", root / "suites"), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")), \
                    contextlib.redirect_stdout(io.StringIO()):
                # 拒绝带补料
                self.assertEqual(1, rmc.command_reply(suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT,
                                                     reply_kind="neutral", deliver=["note.md"], run_id="r1", turn="5"))
                # 拒绝 structured
                s_doc = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                s_doc["case_states"]["auto-topup"]["story_cli_status"] = probe_wait_q
                (sdir / "suite.json").write_text(json.dumps(s_doc), encoding="utf-8")
                self.assertEqual(1, rmc.command_reply(suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT,
                                                     reply_kind="neutral", run_id="r1", turn="5"))
                # 拒绝 outcome=wait（不可执行）
                s_doc["case_states"]["auto-topup"]["story_cli_status"] = {"ok": True, "outcome": "wait", "work_remaining": True}
                (sdir / "suite.json").write_text(json.dumps(s_doc), encoding="utf-8")
                self.assertEqual(1, rmc.command_reply(suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT,
                                                     reply_kind="neutral", run_id="r1", turn="5"))
                # 拒绝 has_remaining=False
                s_doc["case_states"]["auto-topup"]["story_cli_status"] = {"ok": True, "outcome": "complete", "work_remaining": False}
                (sdir / "suite.json").write_text(json.dumps(s_doc), encoding="utf-8")
                self.assertEqual(1, rmc.command_reply(suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT,
                                                     reply_kind="neutral", run_id="r1", turn="5"))
                # 宿主确认 nl + action + has_remaining=True -> 放行
                s_doc["case_states"]["auto-topup"]["story_cli_status"] = probe_ok
                (sdir / "suite.json").write_text(json.dumps(s_doc), encoding="utf-8")
                self.assertEqual(0, rmc.command_reply(suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT,
                                                     reply_kind="neutral", run_id="r1", turn="5"))


if __name__ == "__main__":
    unittest.main()
