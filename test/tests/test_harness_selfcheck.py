"""测试装置自己的回归：调用点与定义对不对得上、时限有没有被偷偷放回来。

这一份的由来是一个真实的漏网：`send_scripted_reply` 改名成 `request_host_reply` 时
**调用点漏改**，任何带规划的 Case 进入 `awaiting_reply` 都会 NameError。全部既有单测
都直接调新名字，绕过了 `poll_suite` 那个唯一的生产调用点，于是一条都没响。

装置自己的代码没有编译器守着——Python 要到那一行真的执行才报 NameError，而那一行
只在实跑的某个分支上。所以这里用 AST 静态扫一遍：**每个被调用的裸名都得有出处**。
"""
from __future__ import annotations

import ast
import builtins
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test" / "scripts"
RUN_CASE = SCRIPTS / "run_case.py"
CLIS_JSON = REPO_ROOT / "tools" / "cli" / "config" / "clis.json"


def _load_script(name: str, path: Path):
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _module_names(tree: ast.Module) -> set[str]:
    """模块级能解析到的名字：import、赋值、函数、类。"""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            names.update(node.names)
    return names


class CallSitesResolve(unittest.TestCase):
    """每个被调用的裸名都得有定义，且真实驱动无时限构造与 suite 停滞读数投影链路成立。"""

    def _assert_zero_timeouts_through_foreground_and_registry(self) -> None:
        defaults = json.loads(CLIS_JSON.read_text(encoding="utf-8"))["defaults"]["timeout"]
        if defaults.get("soft_sec", 0) <= 0 and defaults.get("hard_sec", 0) <= 0:
            return
        rc = _load_script("selfcheck_run_case", RUN_CASE)
        from tools.cli.models import EventPage, RunHandle  # noqa: PLC0415
        from tools.cli.registry import CliRegistry  # noqa: PLC0415

        captured: list = []

        class FakeClient:
            def __init__(self, *a, **k) -> None:
                pass

            def start(self, request):
                captured.append(request)
                return RunHandle(run_id="r-zero", status="running")

            def poll(self, run_id, **k):
                return EventPage(run_id=run_id, cursor=0, next_cursor=0, has_more=False, events=[],
                                 run={"status": "succeeded", "session_id": "s-zero"})

            def stop(self, *a, **k) -> None:
                pass

        import io  # noqa: PLC0415
        from contextlib import redirect_stdout  # noqa: PLC0415
        with tempfile.TemporaryDirectory(prefix="selfcheck-zero-") as td:
            root = Path(td)
            target = root / "target"
            out_root = root / "out"
            target.mkdir(parents=True)
            out_root.mkdir(parents=True)
            closure = {"end_at": "story:local", "target_closed": True, "target_complete": True,
                       "target_missing": [], "responsible_phases": [], "units": []}
            with mock.patch.object(rc, "OUT_ROOT", out_root), \
                    mock.patch.object(rc, "TARGET", target), \
                    mock.patch.object(rc, "REPO_ROOT", target), \
                    mock.patch.object(rc, "CliClient", FakeClient), \
                    mock.patch.object(rc, "_load_case_definition", return_value=(
                        {"id": "c-zero", "ar": "AR-ZERO", "prompt": "测试无时限",
                         "start_phase": "story", "end_at": "story"},
                        root / "case.yaml", "AR-ZERO")), \
                    mock.patch.object(rc, "select_cli", return_value={
                        "id": "opencode-test", "name": "opencode", "model": "test-model", "profile": "build"}), \
                    mock.patch.object(rc, "migrate_feature_history", return_value={"status": "none"}), \
                    mock.patch.object(rc, "seed_case_workspace", return_value=[]), \
                    mock.patch.object(rc, "cli_version", return_value={"value": "test", "why": None}), \
                    mock.patch.object(rc, "snapshot_phase_slot", return_value=None), \
                    mock.patch.object(rc, "restore_phase_slot", return_value="absent"), \
                    mock.patch.object(rc, "publish_closure", return_value=closure), \
                    mock.patch.object(rc, "closure_facts", return_value=closure), \
                    mock.patch.object(rc, "pop_conclude_request", return_value={"reason": "done", "segment": "initial", "turn": 1}), \
                    mock.patch.object(rc, "run_gates", return_value={"story_build_check": "pass"}), \
                    redirect_stdout(io.StringIO()), \
                    mock.patch("sys.stderr"):
                code = rc.foreground("c-zero", prepared=False)
            self.assertEqual(0, code)
            self.assertEqual(1, len(captured))
            req = captured[0]
            self.assertEqual((0, 0), (req.soft_timeout_sec, req.hard_timeout_sec))
            resolved = CliRegistry(CLIS_JSON).build(req, check_executable=False)
            self.assertEqual((0.0, 0.0), (resolved.soft_timeout_sec, resolved.hard_timeout_sec))
            self.assertTrue(resolved.argv)
            self.assertIn("test-model", resolved.argv)

    def _assert_stall_reading_across_suite_projections(self) -> None:
        rmc = _load_script("selfcheck_run_multi_case", SCRIPTS / "run_multi_case.py")
        with tempfile.TemporaryDirectory(prefix="selfcheck-stall-") as td:
            root = Path(td)
            stale_dir = root / "run_stale"
            missing_dir = root / "run_missing"
            stale_dir.mkdir()
            missing_dir.mkdir()
            events_file = stale_dir / "events.jsonl"
            events_file.write_text('{"type": "text"}\n', encoding="utf-8")
            old_ts = time.time() - (rmc.STALL_ALERT_SEC + 15)
            os.utime(events_file, (old_ts, old_ts))

            rec_stale = {"case": "c-stale", "feature": "AR-1", "status": "running", "run_id": "r1",
                         "current_phase": "story", "last_phase": "story"}
            rec_missing = {"case": "c-missing", "feature": "AR-2", "status": "running", "run_id": "r2",
                           "current_phase": "story", "last_phase": "story"}
            suite = {"suite_id": "s-stall", "status": "running", "jobs": 2,
                     "bundle_root": str(root / "bundle"), "scheduler": {}, "events": [],
                     "case_states": {"c-stale": rec_stale, "c-missing": rec_missing}}
            pointers = {
                "c-stale": {"status": "running", "run_id": "r1", "run_dir": str(stale_dir)},
                "c-missing": {"status": "running", "run_id": "r2", "run_dir": str(missing_dir)},
            }

            with mock.patch.object(rmc, "run_pointer_state", side_effect=lambda cid, _rid: pointers[cid]), \
                    mock.patch.object(rmc, "poll_one", side_effect=lambda rec, *_a, **_k: {
                        "case": rec["case"], "status": "running", "returncode": 0}), \
                    mock.patch.object(rmc, "reconcile_record_phase", return_value=[]), \
                    mock.patch.object(rmc, "append_event"), \
                    mock.patch.object(rmc, "update_automation_stability"), \
                    mock.patch.object(rmc, "process_retryable_failures"), \
                    mock.patch.object(rmc, "schedule_pending"):
                poll_rows = rmc.poll_suite(suite, wait_sec=0, max_chars=1000)
                sum_rows = rmc.summary(suite)["cases"]
                ctrl_rows = rmc.control_payload(suite)["cases"]

                for rows in (poll_rows, sum_rows, ctrl_rows):
                    by_case = {r["case"]: r for r in rows}
                    self.assertGreaterEqual(by_case["c-stale"]["events_idle_sec"], rmc.STALL_ALERT_SEC)
                    self.assertTrue(by_case["c-stale"]["stalled"])
                    self.assertIsNone(by_case["c-missing"]["events_idle_sec"])
                    self.assertFalse(by_case["c-missing"]["stalled"])

                os.utime(events_file, None)
                rmc.refresh_record(rec_stale)
                for rows in (rmc.summary(suite)["cases"], rmc.control_payload(suite)["cases"]):
                    by_case = {r["case"]: r for r in rows}
                    self.assertLess(by_case["c-stale"]["events_idle_sec"], rmc.STALL_ALERT_SEC)
                    self.assertFalse(by_case["c-stale"]["stalled"])

    def test_every_called_name_has_a_definition(self) -> None:
        known_builtins = set(dir(builtins))
        for path in sorted(SCRIPTS.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            defined = _module_names(tree) | known_builtins
            unresolved = sorted({
                node.func.id
                for node in ast.walk(tree)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id not in defined
            })
            self.assertEqual([], unresolved,
                             f"{path.name} 调用了没有定义的名字：{unresolved}"
                             "——多半是改名时漏了调用点")
        self._assert_zero_timeouts_through_foreground_and_registry()
        self._assert_stall_reading_across_suite_projections()


if __name__ == "__main__":
    unittest.main()
