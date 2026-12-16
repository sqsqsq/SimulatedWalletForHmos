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


def _complete_first_figure_review_and_add_second(root: Path, first_fig: str, fid: str = "AR90006") -> str:
    """F5 专用：完成第一张正式图的独立复核（no-request -> ready）并新增第二张带草稿 SVG 的图（no-request），
    使产品保持本地阅读未完成同时在第一张责任图上产生可核验有向进展。"""
    feat = root / "doc" / "features" / fid
    figures_js = root / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "figures.mjs"
    info_proc = subprocess.run(
        ["node", "-e",
         "import { pathToFileURL } from 'node:url'; "
         "const m = await import(pathToFileURL(process.argv[1]).href); "
         "console.log(JSON.stringify(m.figureAssetInfo(process.argv[2], process.argv[3])));",
         str(figures_js), str(feat), first_fig],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    if info_proc.returncode != 0:
        raise AssertionError(f"读取图资产摘要失败：{info_proc.stderr}")
    asset = json.loads(info_proc.stdout)
    rep_rel = f"doc/features/{fid}/AR/review/fig-{first_fig}.md"
    rep_path = root / rep_rel
    rep_path.parent.mkdir(parents=True, exist_ok=True)
    rep_bytes = b"# Figure Review PASS\n\nconclusion: pass\nvisual_verification: rendered_view\n"
    rep_path.write_bytes(rep_bytes)
    rep_sha = hashlib.sha256(rep_bytes).hexdigest()
    st_path = feat / "AR" / "story-src" / "state.json"
    st = json.loads(st_path.read_text(encoding="utf-8")) if st_path.is_file() else {"schema": 1, "feature": fid}
    st.setdefault("reviews", []).append({
        "kind": "figure_review",
        "figure_id": first_fig,
        "asset_sha256": asset["tree_sha256"],
        "source_sha256": asset["inputs"]["source"]["sha256"],
        "task": f"doc/features/{fid}/AR/review/fig-{first_fig}-task.md",
        "report": rep_rel,
        "received": {
            "report_sha256": rep_sha,
            "conclusion": "pass",
            "visual_verification": "rendered_view",
        },
    })
    st_path.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    before = set(re.findall(r"<!-- story-figure:([A-Za-z0-9][\w-]*):begin -->",
                            (feat / "AR" / "story.md").read_text(encoding="utf-8")))
    _add_second_figure(root, fid)
    after = set(re.findall(r"<!-- story-figure:([A-Za-z0-9][\w-]*):begin -->",
                           (feat / "AR" / "story.md").read_text(encoding="utf-8")))
    added = sorted(after - before)
    if len(added) != 1:
        raise AssertionError(f"新增第二张正式图异常：before={before}, after={after}")
    second_fig = added[0]
    (feat / "AR" / "figures" / f"{second_fig}.svg").write_text(_SVG_DRAFT, encoding="utf-8")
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
                    entry["record"] = record()
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        entry["conclude_refused"] = rc.cmd_conclude("auto-topup", "本轮到此为止", run_id=run_ids[-1])
                    self.assertEqual(1, entry["conclude_refused"], "产品未闭环且无可读停测依据时，普通 conclude 必须拒绝")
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

            second_fig_holder: list[str] = []

            def _on_f5_turn(n: int) -> None:
                if n == 3:
                    second_fig_holder.append(_complete_first_figure_review_and_add_second(root, fig_id))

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
            for required_kw in ("observation_stop", "user_early_stop", "external_blocker", "abort_update", "--early-end-ref"):
                self.assertIn(required_kw, out, f"observer-brief 缺少 {required_kw}")
            for forbidden in ("送审。", "实现方案。", "交付门选", "完成本段交付动作", "--delivery-option", "正常收工要求终点闭环"):
                self.assertNotIn(forbidden, out)
            self.assertFalse((sdir / "observer-handoff.json").exists())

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

                # 2) command_observer_brief 保持只读、不自签 observer-handoff.json 或提升 known；
                #    仅凭 (observer_session, brief_sha256) 自报凭证仍必须保持 host / unknown；
                #    仅当完整独立证据（host_dispatch + brief_receipt + 匹配 turn_judgments）核通后才归因 observer_neutral / known。
                brief_buf = io.StringIO()
                with contextlib.redirect_stdout(brief_buf):
                    self.assertEqual(0, rmc.command_observer_brief(suite_id, observer_session="obs-session-42"))
                self.assertFalse((sdir / "observer-handoff.json").exists(), "command_observer_brief 不得写出自签交接文件")
                sum_after_brief = rmc.summary(json.loads((sdir / "suite.json").read_text(encoding="utf-8")))
                self.assertEqual((None, "unknown"),
                                 (sum_after_brief["observer_session"], sum_after_brief["observer_identity_status"]))

                brief_sha = hashlib.sha256(brief_buf.getvalue().encode("utf-8")).hexdigest()
                self_proof = root / "self-reported-proof.json"
                self_proof.write_text(json.dumps({
                    "schema_version": 1,
                    "suite_id": suite_id,
                    "observer_session": "obs-session-42",
                    "brief_sha256": brief_sha,
                    "cases": {
                        "auto-topup": {"segment": "initial", "run_id": "run-1", "cli_session_id": "worker-cli-99"},
                    },
                }), encoding="utf-8")

                # turn=3 先试自报凭证（仅 session + brief_sha256，无独立派发/实收/逐轮返回）-> 仍归因 host + unknown，保留声明线索
                sdoc3 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                sdoc3["case_states"]["auto-topup"]["stall_state"] = {"segment": "initial", "stalled_windows": [], "status": "active"}
                sdoc3["case_states"]["auto-topup"]["awaiting_turn"] = 3
                sdoc3["case_states"]["auto-topup"]["last_awaiting"]["turn"] = 3
                (sdir / "suite.json").write_text(json.dumps(sdoc3), encoding="utf-8")
                buf3_self = io.StringIO()
                with contextlib.redirect_stdout(buf3_self):
                    c3_self = rmc.command_reply(
                        suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT, reply_mode="adaptive",
                        reply_kind="neutral", run_id="run-1", turn="3",
                        observer_session="obs-session-42", observer_proof=str(self_proof),
                    )
                self.assertEqual(0, c3_self, buf3_self.getvalue())
                s3_self = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))["case_states"]["auto-topup"]
                w3_self = s3_self["stall_state"]["stalled_windows"][-1]
                self.assertEqual(("host", None, "unknown"),
                                 (w3_self.get("source"), w3_self.get("observer_session"), w3_self.get("observer_identity_status")), w3_self)
                self.assertEqual("obs-session-42", s3_self["last_reply_attribution"].get("declared_observer_session"))

                # 即使同一可编辑 JSON 填齐 host_dispatch + brief_receipt + turn_judgments，自动归因仍只给 host / unknown，
                # 仅留 declared_observer_session / declared_observer_proof 供维护评审独立核对宿主派发与对方会话实收
                full_proof = root / "verified-observer-proof.json"
                full_proof.write_text(json.dumps({
                    "schema_version": 1,
                    "suite_id": suite_id,
                    "observer_session": "obs-session-42",
                    "brief_sha256": brief_sha,
                    "cases": {
                        "auto-topup": {"segment": "initial", "run_id": "run-1", "cli_session_id": "worker-cli-99"},
                    },
                    "host_dispatch": {
                        "dispatch_id": "disp-001",
                        "dispatched_at": "2026-12-15T10:00:00Z",
                        "host_session": "host-main-01",
                        "observer_session": "obs-session-42",
                        "brief_sha256": brief_sha,
                    },
                    "brief_receipt": {
                        "dispatch_id": "disp-001",
                        "received_at": "2026-12-15T10:00:02Z",
                        "observer_session": "obs-session-42",
                        "brief_sha256": brief_sha,
                    },
                    "turn_judgments": [{
                        "dispatch_id": "disp-001",
                        "case_id": "auto-topup",
                        "segment": "initial",
                        "run_id": "run-1",
                        "turn": 4,
                        "observer_session": "obs-session-42",
                        "judgment": "no_question_continue",
                        "returned_at": "2026-12-15T10:01:00Z",
                    }],
                }), encoding="utf-8")
                (rdir / "reply.json").unlink(missing_ok=True)
                st4 = json.loads((rdir / "state.json").read_text(encoding="utf-8"))
                st4["awaiting_turn"] = 4
                (rdir / "state.json").write_text(json.dumps(st4), encoding="utf-8")
                sdoc3b = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                sdoc3b["case_states"]["auto-topup"]["stall_state"] = {"segment": "initial", "stalled_windows": [], "status": "active"}
                sdoc3b["case_states"]["auto-topup"]["awaiting_turn"] = 4
                sdoc3b["case_states"]["auto-topup"]["last_awaiting"]["turn"] = 4
                (sdir / "suite.json").write_text(json.dumps(sdoc3b), encoding="utf-8")
                buf3 = io.StringIO()
                with contextlib.redirect_stdout(buf3):
                    c3 = rmc.command_reply(
                        suite_id, "auto-topup", rmc.NEUTRAL_CONTINUATION_TEXT, reply_mode="adaptive",
                        reply_kind="neutral", run_id="run-1", turn="4",
                        observer_session="obs-session-42", observer_proof=str(full_proof),
                    )
                self.assertEqual(0, c3, buf3.getvalue())
                s3 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))["case_states"]["auto-topup"]
                w3 = s3["stall_state"]["stalled_windows"][-1]
                self.assertEqual(("host", None, "unknown"),
                                 (w3.get("source"), w3.get("observer_session"), w3.get("observer_identity_status")), w3)
                self.assertEqual("obs-session-42", s3["last_reply_attribution"].get("declared_observer_session"))
                self.assertEqual(str(full_proof), s3["last_reply_attribution"].get("declared_observer_proof"))

                # 会话碰撞（与 worker-cli-99 同名）或伪造 SHA-256 -> 拒绝并回退 host / unknown
                bad_doc = json.loads(full_proof.read_text(encoding="utf-8"))
                bad_doc["observer_session"] = "worker-cli-99"
                full_proof.write_text(json.dumps(bad_doc), encoding="utf-8")
                self.assertEqual(("host", None, "unknown"),
                                 rmc._neutral_actor_attribution(
                                     json.loads((sdir / "suite.json").read_text(encoding="utf-8")),
                                     "worker-cli-99", case_id="auto-topup", record=s3, observer_proof=str(full_proof)))
                bad_doc["observer_session"] = "obs-session-42"
                bad_doc["brief_sha256"] = "0" * 64
                full_proof.write_text(json.dumps(bad_doc), encoding="utf-8")
                self.assertEqual(("host", None, "unknown"),
                                 rmc._neutral_actor_attribution(
                                     json.loads((sdir / "suite.json").read_text(encoding="utf-8")),
                                     "obs-session-42", case_id="auto-topup", record=s3, observer_proof=str(full_proof)))

                # 3) answered 回话同样忠实记录实际归因（无证明记 host + unknown）
                (rdir / "reply.json").unlink(missing_ok=True)
                st5 = json.loads((rdir / "state.json").read_text(encoding="utf-8"))
                st5["awaiting_turn"] = 5
                (rdir / "state.json").write_text(json.dumps(st5), encoding="utf-8")
                sdoc4 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                sdoc4["case_states"]["auto-topup"]["awaiting_turn"] = 5
                sdoc4["case_states"]["auto-topup"]["last_awaiting"]["turn"] = 5
                (sdir / "suite.json").write_text(json.dumps(sdoc4), encoding="utf-8")
                buf4 = io.StringIO()
                with contextlib.redirect_stdout(buf4):
                    c4 = rmc.command_reply(suite_id, "auto-topup", "限额 500 元", reply_mode="adaptive",
                                           reply_kind="answered", run_id="run-1", turn="5")
                self.assertEqual(0, c4, buf4.getvalue())
                obs_rows = [json.loads(ln) for ln in (sdir / "cases" / "auto-topup" / "observations.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
                last_ans = [r for r in obs_rows if r.get("turn") == "5"][-1]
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
                # 任意工作区落盘（如孤立 <svg/>）、阶段计数器、target_closed 翻真均不得清零停轮计数；
                # 仅同一责任对象的有向解阻/闭合（如同一 CU phase 从 open -> closed）才清零并从第 1 窗重计
                rec_stall["isolation"] = {}
                (feat_dir / "AR" / "figures" / "flow.svg").write_text("<svg/>", encoding="utf-8")
                rec_stall["current_phase"] = "plan"
                rec_stall["highest_phase_reached"] = "plan"
                rec_stall["closure"]["target_closed"] = True
                rec_stall["closure"]["units"] = [{
                    "change_unit_id": "cu-1", "design": "constructable",
                    "phases": {"spec": {"state": "open", "missing": ["plan"], "native": {"kind": "executed"}}},
                }]
                rec_stall["last_awaiting"]["turn"] = 3
                self.assertTrue(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                self.assertEqual(3, len(rec_stall["stall_state"]["stalled_windows"]),
                                 "任意文件、阶段号或 target_closed 翻真不得触发清零，第 3 窗应停在 stalled_no_question")
                self.assertEqual("stalled_no_question", rec_stall["stall_state"]["status"])

                # 同一 CU cu-1 的同一阶段 spec 从 open -> closed -> 有向推进触发清零并从第 1 窗重计
                rec_stall["closure"]["units"][0]["phases"]["spec"] = {
                    "state": "closed", "missing": [], "native": {"kind": "executed", "completion": {"summary": True, "closure": True, "verdict": "PASS"}},
                }
                rec_stall["last_awaiting"]["turn"] = 4
                self.assertTrue(rmc._handle_bounded_stall(rec_stall, suite_stall, probe_ok))
                self.assertEqual(1, len(rec_stall["stall_state"]["stalled_windows"]), "同一 CU 责任阶段实质闭环后才清零")
                self.assertEqual("active", rec_stall["stall_state"]["status"])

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

    def test_s01_stall_dedup_first_non_reset_and_coexisting_blocker(self) -> None:
        """S01：同 (run_id, segment, turn) 先去重；ready->blocked / 新增阻断 / 未收首答 / target_closed /
        同义改写 / 阶段数不重置；有向解阻与新阻断并存时指认推进对象且不掩盖新增阻断。"""
        import copy  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        self.assertFalse(hasattr(rmc, "_collect_substantive_artifacts"), "不得保留目录 rglob 产物清零分支")
        with tempfile.TemporaryDirectory(prefix="s01-stall-") as td:
            root = Path(td)
            out_dir = root / "cases" / "auto-topup" / "r1"
            out_dir.mkdir(parents=True)
            base_rec = {
                "case": "auto-topup", "feature": "AR90006", "run_id": "r1",
                "out_dir": str(out_dir), "status": rmc.WAITING_STATUS,
                "checkpoint_stage": "initial",
                "last_awaiting": {"run_id": "r1", "turn": 1, "kind": "story_gate", "prompt": "", "no_question": True},
                "story_cli_status": {"ok": True, "outcome": "action", "work_remaining": True},
                "closure": {
                    "target_closed": False, "unknown": False,
                    "product_status": {"state": "known", "unknown": False},
                    "product_work_remaining": {"has_remaining": True, "reasons": ["plan_pending"]},
                    "publish_state": {"state": "unverified", "status": "failed", "reason": "network timeout"},
                    "reading": {"state": "pending", "items": [{"id": "f1", "state": "pending"}]},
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

            # 2) 非有向进展均不重置：ready->blocked、constructable->unconstructable、新增阻断、未收首答、
            #    target_closed 翻真、错误同义改写、阶段序号变动
            def _variant(patch_fn):
                v = copy.deepcopy(base_rec)
                patch_fn(v)
                return v

            non_reset_cases = [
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
            # 对 unreceived_first_reply 放入未消费 reply.json；missing_worker_consume_event 缺 worker 消费事件同样不得重置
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

            # R4 真实 reply -> refresh_record -> 下一窗链路对照：
            # 仅入队 / auto_continue reply_consumed / 裸 human_reply / 旧轮消费 / 仅 human_wait_events 递增均不重置；
            # 仅同 (run_id, segment, turn) 的 human_reply + 非 auto_continue reply_consumed 首次实收才重置，重复刷新不重置。
            from unittest import mock  # noqa: PLC0415
            ev_path = out_dir / "events.jsonl"
            rec_r4 = copy.deepcopy(base_rec)
            rec_r4["answered_questions"] = [
                {"id": "q1", "basis": "b1", "segment": "initial", "run_id": "r1", "turn": "2"},
            ]
            st_r4 = {"run_id": "r1", "status": rmc.WAITING_STATUS, "run_dir": str(out_dir), "checkpoint_stage": "initial"}
            with mock.patch.object(rmc, "run_pointer_state", return_value=st_r4):
                # 1) 仅入队（reply.json 存在，events.jsonl 无消费）+ human_wait_events 递增 -> 不重置
                (out_dir / "reply.json").write_text('{"text":"答复1"}', encoding="utf-8")
                ev_path.write_text(json.dumps({"event": "turn_end", "turn": 2}) + "\n", encoding="utf-8")
                rec_r4["human_wait_events"] = 99
                rmc.refresh_record(rec_r4)
                snap_enqueued = rmc._substantive_progress_snapshot(rec_r4)
                self.assertFalse(rmc._analyze_directional_progress(snap0, snap_enqueued)["progressed"], "仅入队不得认作实收")

                # 2) auto_continue 产生的 reply_consumed（即使同轮）-> 不重置
                (out_dir / "reply.json").unlink(missing_ok=True)
                ev_path.write_text(
                    json.dumps({"event": "reply_consumed", "turn": 2, "segment": "initial", "source": "auto_continue"}) + "\n",
                    encoding="utf-8",
                )
                rmc.refresh_record(rec_r4)
                snap_auto = rmc._substantive_progress_snapshot(rec_r4)
                self.assertEqual([], rec_r4["consumed_human_replies"])
                self.assertFalse(rmc._analyze_directional_progress(snap_enqueued, snap_auto)["progressed"], "自动续话 reply_consumed 不得认作业务实收")

                # 3) 旧轮（turn=1）人类实收不能配对当前 turn=2 的业务问题 -> 不重置
                ev_path.write_text(
                    json.dumps({"event": "human_reply", "turn": 1, "segment": "initial", "text": "旧答"}) + "\n"
                    + json.dumps({"event": "reply_consumed", "turn": 1, "segment": "initial", "source": "human"}) + "\n",
                    encoding="utf-8",
                )
                rmc.refresh_record(rec_r4)
                snap_old = rmc._substantive_progress_snapshot(rec_r4)
                self.assertFalse(rmc._analyze_directional_progress(snap_auto, snap_old)["progressed"], "旧轮实收不得配对新轮问题")

                # 4) 仅 human_reply 无 reply_consumed -> 不重置
                ev_path.write_text(
                    ev_path.read_text(encoding="utf-8")
                    + json.dumps({"event": "human_reply", "turn": 2, "segment": "initial", "text": "答复1"}) + "\n",
                    encoding="utf-8",
                )
                rmc.refresh_record(rec_r4)
                snap_half = rmc._substantive_progress_snapshot(rec_r4)
                self.assertFalse(rmc._analyze_directional_progress(snap_old, snap_half)["progressed"], "缺少 reply_consumed 不得认作实收")

                # 5) 同 (r1, initial, 2) 补齐非 auto_continue reply_consumed -> 第一次实收触发推进
                ev_path.write_text(
                    ev_path.read_text(encoding="utf-8")
                    + json.dumps({"event": "reply_consumed", "turn": 2, "segment": "initial", "source": "human"}) + "\n",
                    encoding="utf-8",
                )
                rmc.refresh_record(rec_r4)
                snap_first = rmc._substantive_progress_snapshot(rec_r4)
                first_res = rmc._analyze_directional_progress(snap_half, snap_first)
                self.assertIn("question:q1:answered_received", first_res["progressed_objects"])

                # 6) 重复 refresh_record 进入下一窗（无新答复）-> 不再次触发推进
                rmc.refresh_record(rec_r4)
                snap_repeat = rmc._substantive_progress_snapshot(rec_r4)
                self.assertFalse(rmc._analyze_directional_progress(snap_first, snap_repeat)["progressed"], "重复刷新不得再次重置停轮计数")

            # R4 Rev15 对照：两窗停滞后，仅分类出 structured 问题或 command_reply 入队均不得提前清窗；
            # 仅在 worker 写出 human_reply + reply_consumed 并 refresh_record 后才清零一次。
            rec_r4_win = copy.deepcopy(base_rec)
            rec_r4_win["last_awaiting"] = {"turn": 3, "kind": "story_gate", "prompt_complete": True, "no_question": False}
            rec_r4_win["story_cli_status"] = {"ok": True, "outcome": "wait", "kind": "clarify", "question": "account-scope", "basis": "scope-object-r1"}
            rec_r4_win["stall_state"] = {
                "segment": "initial",
                "stalled_windows": [
                    {"run_id": "r1", "segment": "initial", "turn": "1", "action": "neutral_nudge", "snapshot": snap0},
                    {"run_id": "r1", "segment": "initial", "turn": "2", "action": "neutral_nudge", "snapshot": snap0},
                ],
                "status": "active",
            }
            suite_r4_win = {"suite_id": "s-r4-win", "bundle_root": str(root), "case_states": {"auto-topup": rec_r4_win}, "events": []}
            self.assertFalse(rmc._handle_bounded_stall(rec_r4_win, suite_r4_win, rec_r4_win["story_cli_status"]))
            self.assertEqual(2, len(rec_r4_win["stall_state"]["stalled_windows"]), "仅分类 structured 不得清零已有停滞窗")
            self.assertNotEqual("structured", rec_r4_win["stall_state"].get("reset_by"))
            rec_r4_win["answered_questions"] = [{"id": "account-scope", "basis": "scope-object-r1", "segment": "initial", "run_id": "r1", "turn": "3"}]
            rec_r4_win["answered_human_turns"] = [{"run_id": "r1", "segment": "initial", "turn": "3", "kind": "answered"}]
            with mock.patch.object(rmc, "run_pointer_state", return_value=st_r4):
                ev_path.write_text("", encoding="utf-8")
                rmc.refresh_record(rec_r4_win)
                self.assertEqual(2, len(rec_r4_win["stall_state"]["stalled_windows"]), "仅入队未消费时 refresh_record 不得清窗")
                ev_path.write_text(
                    json.dumps({"event": "human_reply", "turn": 3, "segment": "initial", "text": "仅限本账户。"}) + "\n"
                    + json.dumps({"event": "reply_consumed", "turn": 3, "segment": "initial", "source": "human"}) + "\n",
                    encoding="utf-8",
                )
                rmc.refresh_record(rec_r4_win)
                self.assertEqual(([], "verified_progress"),
                                 (rec_r4_win["stall_state"]["stalled_windows"], rec_r4_win["stall_state"].get("reset_by")),
                                 "worker 实收后首次 refresh 应清零停滞窗一次")

            # 3) 有向推进（cu-1 closed）与新增阻断（cu-2 unconstructable）并存 -> 归因推进对象且不掩盖阻断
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

    def test_s01_dual_end_at_invariant_prefix_and_car_t6_t7_t8(self) -> None:
        """S01：只换外层 end_at 时共同前缀业务答复与材料不变，越权同答坏件失败；
        车案 T6 技术问转回研发（不泄漏停点）、T7 条件停止保全、T8 无新实问至多两催第三停。"""
        import contextlib  # noqa: PLC0415
        import io  # noqa: PLC0415
        import end_target  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s01-prefix-") as td:
            root = Path(td)
            ws = root / "ws"
            (ws / "doc/features/ISSUE-206/AR/story-src").mkdir(parents=True)
            (ws / "doc/features/ISSUE-206/AR/story.md").write_text("# ISSUE-206\n", encoding="utf-8")

            # 1) 双观察停点共享同一业务工作事实与可行动作；越权提前放行坏件必须失败
            with mock.patch.object(end_target, "story_product_status", return_value={
                "state": "known", "unknown": False, "available": True,
                "stage": "story", "outcome": "action", "next": "continue", "work_remaining": True,
            }), mock.patch.object(end_target, "story_delivery", return_value=(True, [])), \
                    mock.patch.object(end_target, "blueprint_of", return_value="bp-car"), \
                    mock.patch.object(end_target, "observe_native", return_value={
                        "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                        "units": [{"change_unit_id": "cu-1", "feature_id": "ISSUE-206",
                                   "design": {"verdict": "constructable", "issues": []},
                                   "scope": {"status": "not_frozen"}, "phases": {}}],
                    }):
                obs_a = end_target.observe(ws, "doc/features", "ISSUE-206", {"kind": "story", "delivery": "local"}, case=None, story_build="cli.mjs")
                obs_b = end_target.observe(ws, "doc/features", "ISSUE-206", {"kind": "phase", "phase": "plan"}, case=None, story_build="cli.mjs")
            self.assertTrue(obs_a["reached"])
            self.assertFalse(obs_b["reached"])
            self.assertEqual(obs_a["product_work_remaining"], obs_b["product_work_remaining"])
            self.assertEqual(obs_a["available_next"], obs_b["available_next"])
            ok_unauth, _ = rc.product_all_work_finished({
                "target_closed": obs_a["reached"], "unknown": obs_a["unknown"],
                "product_status": obs_a["product_status"],
                "product_work_remaining": obs_a["product_work_remaining"],
                "reading": {"state": "complete", "items": []},
            })
            self.assertFalse(ok_unauth, "共同前缀工作仍未完结时不得凭到达 story 停点正常收工")

            # 2) Car T6（重登次序技术问转回研发）、T7（条件停止原件保全）、T8（无实问两催第三停报）
            sdir = root / "suites" / "s-car"
            rdir = sdir / "cases" / "car-key-sharing" / "run-c"
            rdir.mkdir(parents=True)
            (rdir / "events.jsonl").write_text(json.dumps({"type": "turn_end", "turn": 6}) + "\n", encoding="utf-8")
            (rdir / "state.json").write_text(json.dumps({
                "case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "run-c",
                "status": "awaiting_reply", "awaiting_turn": 6, "awaiting_kind": "story_gate",
                "checkpoint_stage": "initial", "workspace": str(ws), "lease_expires_epoch": 9999999999,
            }), encoding="utf-8")
            (sdir / "suite.json").write_text(json.dumps({
                "suite_id": "s-car", "bundle_root": str(sdir), "jobs": 1, "scheduler": {},
                "case_states": {
                    "car-key-sharing": {
                        "case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "run-c",
                        "out_dir": str(rdir), "workspace": str(ws), "status": "awaiting_reply",
                        "awaiting_turn": 6, "awaiting_kind": "story_gate", "checkpoint_stage": "initial",
                        "last_awaiting": {
                            "run_id": "run-c", "turn": 6, "kind": "clarify",
                            "prompt": "请确认重登次序在实现层先清缓存还是先刷新令牌？", "prompt_complete": True,
                        },
                        "closure": {
                            "target_closed": False, "unknown": False,
                            "product_status": {"state": "known", "unknown": False},
                            "product_work_remaining": {"has_remaining": True, "reasons": ["plan_pending"]},
                            "reading": {"state": "complete", "items": []},
                        },
                        "story_cli_status": {"ok": True, "outcome": "action", "work_remaining": True},
                    }
                },
                "events": [],
            }), encoding="utf-8")
            with mock.patch.object(rmc, "SUITES_ROOT", root / "suites"), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "invoke_case", return_value=(0, {"ok": True}, "", "")), \
                    contextlib.redirect_stdout(io.StringIO()):
                # T6 技术问转回研发，绝不被自动停轮截走；明确待问时禁止走 neutral 通道
                sdoc6 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                rec6 = sdoc6["case_states"]["car-key-sharing"]
                self.assertEqual("answer_question", rmc.derive_case_action(rec6))
                self.assertFalse(rmc._handle_bounded_stall(rec6, sdoc6, rec6["story_cli_status"]))
                sdoc6["case_states"]["car-key-sharing"]["story_cli_status"] = {
                    "ok": True, "outcome": "wait", "kind": "clarify",
                    "question": "relogin_order", "basis": "relogin", "work_remaining": True,
                }
                (sdir / "suite.json").write_text(json.dumps(sdoc6), encoding="utf-8")
                self.assertEqual(1, rmc.command_reply(
                    "s-car", "car-key-sharing", rmc.NEUTRAL_CONTINUATION_TEXT,
                    reply_kind="neutral", run_id="run-c", turn="6",
                ))
                self.assertEqual(0, rmc.command_reply(
                    "s-car", "car-key-sharing", "技术取舍交研发执行者按既有协议与实际代码决定。",
                    reply_mode="adaptive", reply_kind="answered", run_id="run-c", turn="6",
                ))
                # T7 含条件停止（先试缺原件被拒 -> 再给严格 JSON 条件停止原件才核过或留证）
                sdoc7 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))
                sdoc7["case_states"]["car-key-sharing"]["last_awaiting"] = {
                    "run_id": "run-c", "turn": 7, "kind": "story_gate",
                    "prompt": "已完成 Plan，如条件满足请按外层窗口停测。", "prompt_complete": True, "no_question": True,
                }
                sdoc7["case_states"]["car-key-sharing"]["awaiting_turn"] = 7
                (sdir / "suite.json").write_text(json.dumps(sdoc7), encoding="utf-8")
                t7_no_ref = rc._validate_early_end_ref("", expected_stop_kind="observation_stop")
                self.assertIsNotNone(t7_no_ref[1])

                # T8 真实外部阻断（outcome=blocked）：零催办，绝不进入中性续行；
                rec8_blocked = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))["case_states"]["car-key-sharing"]
                rec8_blocked["stall_state"] = {"segment": "initial", "stalled_windows": [], "status": "active"}
                rec8_blocked["last_awaiting"] = {"run_id": "run-c", "turn": 8, "kind": "story_gate", "prompt": "", "no_question": True}
                sdoc8_blk = {"suite_id": "s-car", "bundle_root": str(sdir), "case_states": {"car-key-sharing": rec8_blocked}, "events": []}
                probe_blocked = {"ok": True, "outcome": "blocked", "work_remaining": True, "reason": "8_open_decisions"}
                self.assertFalse(rmc._handle_bounded_stall(rec8_blocked, sdoc8_blk, probe_blocked), "T8 真实外部阻断时必须零催办")
                self.assertEqual([], rec8_blocked["stall_state"]["stalled_windows"])

                # 另给真实有权可做的无问场景（outcome=action, work_remaining=True）：连续两轮中性催办后第 3 窗停止为 stalled_no_question
                rec8 = json.loads((sdir / "suite.json").read_text(encoding="utf-8"))["case_states"]["car-key-sharing"]
                rec8["stall_state"] = {"segment": "initial", "stalled_windows": [], "status": "active"}
                rec8["last_awaiting"] = {"run_id": "run-c", "turn": 8, "kind": "story_gate", "prompt": "", "no_question": True}
                sdoc8 = {"suite_id": "s-car", "bundle_root": str(sdir), "case_states": {"car-key-sharing": rec8}, "events": []}
                probe_ok = {"ok": True, "outcome": "action", "work_remaining": True}
                self.assertTrue(rmc._handle_bounded_stall(rec8, sdoc8, probe_ok))
                rec8["last_awaiting"]["turn"] = 9
                self.assertTrue(rmc._handle_bounded_stall(rec8, sdoc8, probe_ok))
                rec8["last_awaiting"]["turn"] = 10
                self.assertTrue(rmc._handle_bounded_stall(rec8, sdoc8, probe_ok))
                self.assertTrue(rec8.get("stalled_no_question"))
                self.assertEqual("stalled_no_question", rec8["stall_state"]["status"])


if __name__ == "__main__":
    unittest.main()
