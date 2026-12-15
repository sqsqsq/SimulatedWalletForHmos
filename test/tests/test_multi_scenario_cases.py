"""当前组合 Story Case 的静态覆盖与抗过拟合检查。

本文件不启动 Story CLI，只核正式 Case 的结构与输入边界；标题与组织方式的变化由正式稿与独立审查判断。
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import end_target  # noqa: E402


ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "test/cases"
VALID_START = {"story", "spec", "plan", "coding", "review", "ut", "testing"}


class S10NeutralWorkspaceAndHostRoutingTest(unittest.TestCase):
    """S10/S20/S38：同一装配下真实中性工作区的所有权隔离、独立复跑与初段续更闭环；宿主确认污染贯穿刷新、量测、检查点、回流、重试与 finalize。"""

    def test_s20_ownership_isolation_resolution_and_independent_resume_closure(self) -> None:
        """S20：同一装配下的真实中性工作区——有效同案路径由真实子进程执行并读到本案自己的 run 与工作区、独立复跑只动本案；
        父子越界与越出受控根的路径不删除任何真实文件；宿主隔离处置/历史答复幂等；真实 initial 评审包独立续更到下次 poll 闭环。"""
        import copy  # noqa: PLC0415
        import io  # noqa: PLC0415
        import os  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import subprocess  # noqa: PLC0415
        import sys  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        import time  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415

        sys.path.insert(0, str(ROOT / "test" / "scripts"))
        import run_case as rc  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        def _tree_state(root: Path) -> list[tuple[str, int, int]]:
            return sorted((path.relative_to(root).as_posix(), path.stat().st_size, path.stat().st_mtime_ns)
                          for path in root.rglob("*") if path.is_file())

        # 1) R3/R5：同一装配——两案各建真实中性工作区，有效同案路径由真实子进程执行，读到的是本案自己的 run 与工作区
        temp_root = Path(tempfile.gettempdir()).resolve() / f"s20-{os.getpid()}"
        shutil.rmtree(temp_root, ignore_errors=True)  # 同 PID 的上一次中断残留
        temp_root.mkdir()
        self.addCleanup(shutil.rmtree, temp_root, True)
        out_root = temp_root / "out"
        suite_id = "story-suite-s20"
        bundle = out_root / suite_id
        controls = bundle / "controls"
        with mock.patch.object(rmc.tempfile, "gettempdir", return_value=str(temp_root)), \
                mock.patch.object(rmc, "OUT_ROOT", out_root), \
                mock.patch.dict(os.environ, {
                    rc.run_layout.RUN_BUNDLE_ENV: str(bundle),
                    rc.run_layout.BUNDLE_ALLOWED_ROOT_ENV: str(out_root),
                    rc.run_layout.RUN_CONTROL_ENV: str(controls)}):
            tpl, tpl_root = rmc._allocate_neutral_workspace()
            self.addCleanup(shutil.rmtree, tpl_root, True)
            (tpl / "framework" / "harness").mkdir(parents=True)
            (tpl / "doc" / "extensions" / "devops").mkdir(parents=True)
            (tpl / "doc" / "features").mkdir(parents=True)
            (tpl / "02-Feature" / "WalletMain").mkdir(parents=True)
            (tpl / "02-Feature" / "WalletMain" / "Page.ets").write_text("page\n", encoding="utf-8")
            (tpl / "framework.config.json").write_text("{}\n", encoding="utf-8")
            suite = {
                "suite_id": suite_id, "status": "running", "bundle_root": str(bundle),
                "control_root": str(controls), "workspace_template": str(tpl),
                "workspace_root": str(tpl_root), "jobs": 2, "events": [],
                "case_states": {
                    "auto-topup": {"case": "auto-topup", "feature": "AR90006", "status": "pending", "supplements": []},
                    "car-key-sharing": {"case": "car-key-sharing", "feature": "ISSUE-206", "status": "pending", "supplements": []},
                },
            }
            ws1 = rmc.create_case_workspace(suite, suite["case_states"]["auto-topup"])
            ws2 = rmc.create_case_workspace(suite, suite["case_states"]["car-key-sharing"])
            self.addCleanup(shutil.rmtree, ws1.parent, True)
            self.addCleanup(shutil.rmtree, ws2.parent, True)
            sys_root = rmc.requirement_system_root(tpl_root)
            self.addCleanup(shutil.rmtree, sys_root, True)
            self.assertEqual(3, len({tpl.parent.resolve(), ws1.parent.resolve(), ws2.parent.resolve()}))
            for ws in (ws1, ws2):
                self.assertTrue((ws / ".tmp").is_dir(), f"缺少预建 <ws>/.tmp：{ws}")
                self.assertNotIn("GIT_DIR", rc.build_cli_env(bundle / "out", cli_name="codex", workspace=ws))

            markers = {"auto-topup": ("AR90006", 3, "auto"), "car-key-sharing": ("ISSUE-206", 5, "car")}
            for case_id, (feature, turn, tag) in markers.items():
                ws = Path(suite["case_states"][case_id]["workspace"])
                story = ws / "doc" / "features" / feature / "AR" / "story.md"
                story.parent.mkdir(parents=True, exist_ok=True)
                story.write_text(f"# {feature} {tag}\n", encoding="utf-8")
                run_id = f"run-{tag}-01"
                run_dir = bundle / "cases" / case_id / run_id
                run_dir.mkdir(parents=True)
                (run_dir / "events.jsonl").write_text(
                    json.dumps({"seq": 1, "type": "text", "timestamp": "2026-12-11T00:00:00Z", "content": tag}) + "\n",
                    encoding="utf-8")
                (run_dir / "live.jsonl").write_text("", encoding="utf-8")
                (run_dir / "runlog.md").write_text("# log\n", encoding="utf-8")
                (run_dir / "state.json").write_text(json.dumps({
                    "case": case_id, "run_id": run_id, "status": rmc.WAITING_STATUS,
                    "awaiting_turn": turn, "awaiting_kind": "story_gate", "checkpoint_stage": "initial",
                    "workspace": str(ws), "lease_expires_epoch": time.time() + 3600,
                }, ensure_ascii=False), encoding="utf-8")
                rc.run_layout.publish_latest(rc.OUT_ROOT, case_id, run_id, rmc.WAITING_STATUS)
                suite["case_states"][case_id].update(run_id=run_id, status=rmc.WAITING_STATUS)

            real_run = subprocess.run
            child_calls: list[dict] = []

            def _spy(cmd, *args, **kwargs):
                child_calls.append({"cmd": [str(part) for part in cmd],
                                    "cwd": kwargs.get("cwd"), "env": kwargs.get("env")})
                return real_run(cmd, *args, **kwargs)

            def _poll(case_id: str) -> dict:
                before = len(child_calls)
                with mock.patch.object(rmc.subprocess, "run", side_effect=_spy):
                    code, payload, stdout, stderr = rmc.invoke_case(
                        case_id, "poll", "--cursor", "0", "--model-cursor", "0", "--wait-sec", "0",
                        "--max-chars", "20000", suite=suite)
                self.assertEqual(0, code, stderr or stdout)
                self.assertEqual(before + 1, len(child_calls), "有效目标应实际到达子进程")
                return payload or {}

            for case_id, (feature, turn, tag) in markers.items():
                payload = _poll(case_id)
                self.assertEqual(rmc.WAITING_STATUS, payload["run"]["status"])
                self.assertEqual(turn, payload["awaiting_reply"]["turn"], "子进程读到的不是本案自己的 run")
                marker = (Path(suite["case_states"][case_id]["workspace"])
                          / "doc" / "features" / feature / "AR" / "story.md")
                self.assertEqual({"exists": True, "size": marker.stat().st_size},
                                 {key: payload["observation"]["story"][key] for key in ("exists", "size")},
                                 "子进程读到的工作区不是本案工作区")
                ws_text = str(Path(suite["case_states"][case_id]["workspace"]).resolve())
                self.assertEqual(ws_text, child_calls[-1]["cwd"])
                self.assertEqual(ws_text, child_calls[-1]["env"]["STORY_WORKSPACE_ROOT"])
                self.assertNotIn("GIT_DIR", child_calls[-1]["env"])
                self.assertNotIn("GIT_WORK_TREE", child_calls[-1]["env"])

            # 独立复跑：只动本案——旧中性父目录清掉、新工作区是干净基线；兄弟案与模板一字不动
            sibling_before = _tree_state(ws2)
            template_before = _tree_state(tpl)
            system_before = _tree_state(sys_root / "auto-topup")
            old_parent = ws1.parent
            rmc.prepare_case_retry(suite, suite["case_states"]["auto-topup"])
            ws1_new = Path(suite["case_states"]["auto-topup"]["workspace"])
            self.addCleanup(shutil.rmtree, ws1_new.parent, True)
            self.assertFalse(old_parent.exists(), "重跑应清掉旧中性父目录")
            self.assertNotEqual(old_parent, ws1_new.parent)
            self.assertEqual(sibling_before, _tree_state(ws2), "独立复跑动了兄弟案工作区")
            self.assertEqual(template_before, _tree_state(tpl), "独立复跑动了模板")
            self.assertEqual(system_before, _tree_state(sys_root / "auto-topup"), "重跑没有恢复本案的需求系统副本")
            self.assertFalse((ws1_new / "doc" / "features" / "AR90006" / "AR" / "story.md").exists(),
                             "新工作区带回了旧 run 的产物")
            self.assertFalse(_poll("auto-topup")["observation"]["story"]["exists"],
                             "真实子进程读到的不是重跑后的新工作区")

            # 父子越界与越出受控根：保留现场，不删除任何真实文件（被误指的兄弟案父目录也不动）
            precious = temp_root / "nested" / "unrelated-precious"
            (precious / "ws").mkdir(parents=True)
            (precious / "keep.txt").write_text("precious\n", encoding="utf-8")
            precious_before = _tree_state(precious)
            for parent, why in ((ws2.parent, "无父子归属关系"), (precious, "越出受控临时根")):
                bad = {"case": "auto-topup", "workspace_parent": str(parent), "workspace": str(precious / "ws")}
                with self.assertRaises(RuntimeError) as retry_err:
                    rmc.prepare_case_retry({**suite, "case_states": {"auto-topup": bad}}, bad)
                self.assertIn(why, str(retry_err.exception))
                self.assertEqual(precious_before, _tree_state(precious), "越界路径删除了真实文件")
                self.assertEqual(sibling_before, _tree_state(ws2), "越界路径删除了兄弟案工作区")

            # 上轮预检：活动套件与越界登记都在删除前阻断；合法终态只清已登记受控目录，无关目录与 output 证据保留
            new_bundle = out_root / "story-suite-s20-next"
            new_bundle.mkdir(parents=True)
            rmc.write_json(out_root / "story-suite-s20-bad" / "suite.json", {
                **suite, "suite_id": "story-suite-s20-bad", "status": "finished",
                "case_states": {"auto-topup": {"case": "auto-topup", "workspace_parent": str(precious),
                                               "workspace": str(precious / "ws")}}})
            rmc.write_json(bundle / "suite.json", {**suite, "status": "running"})
            with mock.patch.object(rmc, "_process_inventory", return_value=(True, [], None)):
                with self.assertRaises(SystemExit):
                    rmc.cleanup_previous_test_runs(new_bundle, "story-suite-s20-next")
                self.assertTrue(tpl_root.is_dir() and ws1_new.parent.is_dir() and ws2.parent.is_dir())
                self.assertEqual(precious_before, _tree_state(precious))
                (out_root / "story-suite-s20-bad" / "suite.json").unlink()  # 宿主撤掉越界登记后，下一轮预检才放行
                for case_id, (_feature, _turn, tag) in markers.items():
                    state_path = bundle / "cases" / case_id / f"run-{tag}-01" / "state.json"
                    state = json.loads(state_path.read_text(encoding="utf-8"))
                    state["status"] = "finished"
                    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
                rmc.write_json(bundle / "suite.json", {**suite, "status": "finished"})
                report = rmc.cleanup_previous_test_runs(new_bundle, "story-suite-s20-next")
            self.assertEqual("completed", report["status"])
            self.assertFalse(tpl_root.exists(), "已登记模板父目录未清理")
            self.assertFalse(ws1_new.parent.exists(), "已登记 auto-topup 中性父目录未清理")
            self.assertFalse(ws2.parent.exists(), "已登记 car-key-sharing 中性父目录未清理")
            self.assertFalse(sys_root.exists(), "已登记需求系统副本未清理")
            self.assertEqual(precious_before, _tree_state(precious), "合法清理误删了无关目录")
            self.assertTrue((bundle / "suite.json").is_file(), "误删了 output 永久证据")

        # 过长 temp_root 必须在分配时直接拒绝，而非返回 >= 65 字符路径
        with tempfile.TemporaryDirectory() as td:
            long_root = Path(td).resolve() / ("a" * 58)
            long_root.mkdir()
            with mock.patch.object(rmc.tempfile, "gettempdir", return_value=str(long_root)):
                with self.assertRaises(SystemExit) as len_err:
                    rmc._allocate_neutral_workspace()
                self.assertIn("65", str(len_err.exception))

        # 2) R4：在真实 233800 suite.json 副本上验证 clear_pending / 新事件再触发 / acknowledge_contaminated / reply 历史幂等
        snap = ROOT / "output" / "story" / "story-suite-20261201-233800" / "suite.json"
        if snap.is_file():
            orig_bytes = snap.read_bytes()
            suite_copy = copy.deepcopy(json.loads(orig_bytes.decode("utf-8")))
            with tempfile.TemporaryDirectory() as td:
                s_dir = Path(td) / "story-suite-20261201-233800"
                s_dir.mkdir(parents=True)
                s_json = s_dir / "suite.json"
                s_json.write_text(json.dumps(suite_copy, ensure_ascii=False, indent=2), encoding="utf-8")

                def _load_copy(_sid: str):
                    return s_dir, json.loads(s_json.read_text(encoding="utf-8"))

                with mock.patch.object(rmc, "load_suite", side_effect=_load_copy), \
                        mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r):
                    # 2a) auto-topup 登记 clear_pending 后解除待核阻塞
                    with mock.patch("sys.stdout", new_callable=io.StringIO) as out_clear:
                        ret_c = rmc.command_resolve_isolation(
                            "story-suite-20261201-233800", "auto-topup", "clear_pending",
                            "核实为工具读系统临时目录且无外部仓访问")
                    self.assertEqual(0, ret_c, out_clear.getvalue())
                    res_c = json.loads(out_clear.getvalue())
                    self.assertEqual("terminal", res_c["action_after"])

                    # 2b) 同一案一旦出现新的 pending_host_check 事件，必须重新触发 review_pending_host_check
                    st_after = json.loads(s_json.read_text(encoding="utf-8"))
                    auto_iso = st_after["case_states"]["auto-topup"]["isolation"]
                    auto_iso["pending_host_check_count"] = int(auto_iso.get("pending_host_check_count") or 0) + 1
                    auto_iso["pending_host_check"] = list(auto_iso.get("pending_host_check") or []) + [
                        {"line": 9999, "tool": "read", "access": "needs_review", "resolved_path": "c:/new-suspect"}
                    ]
                    self.assertEqual("review_pending_host_check",
                                     rmc.derive_case_action(st_after["case_states"]["auto-topup"]))

                    # 2c) car-key-sharing 已确认污染：禁止 clear_pending；acknowledge_contaminated 保留污染且禁止正式评分
                    with mock.patch("sys.stdout", new_callable=io.StringIO) as out_bad_c:
                        ret_bad_c = rmc.command_resolve_isolation(
                            "story-suite-20261201-233800", "car-key-sharing", "clear_pending", "尝试误清除")
                    self.assertEqual(1, ret_bad_c)
                    self.assertIn("禁止", out_bad_c.getvalue())

                    with mock.patch("sys.stdout", new_callable=io.StringIO) as out_ack:
                        ret_ack = rmc.command_resolve_isolation(
                            "story-suite-20261201-233800", "car-key-sharing", "acknowledge_contaminated",
                            "已保全受污染现场，不进入正式评分")
                    self.assertEqual(0, ret_ack, out_ack.getvalue())
                    res_ack = json.loads(out_ack.getvalue())
                    self.assertTrue(res_ack["contaminated"])
                    self.assertFalse(res_ack["resolution"]["formal_scoring_allowed"])
                    self.assertEqual("terminal", res_ack["action_after"])

                    # 2d) 历史已发相同 reply 幂等只读返回 already_sent=True（exit 0），新发送仍被阻断（exit 1）
                    hist_suite = json.loads(s_json.read_text(encoding="utf-8"))
                    hist_suite["bundle_root"] = str(s_dir)
                    auto_rec = hist_suite["case_states"]["auto-topup"]
                    auto_rec["host_isolation_resolution"] = None
                    auto_rec["status"] = rmc.WAITING_STATUS
                    auto_rec["run_id"] = "r-hist-01"
                    auto_rec["last_awaiting"] = {"kind": "story_gate", "turn": 3, "prompt_complete": True}
                    auto_rec["interaction_state"] = "adaptive_reply_required"
                    auto_rec["last_adaptive_request"] = {"turn": 3, "kind": "story_gate", "prompt": "请确认"}
                    obs_file = s_dir / "cases" / "auto-topup" / "observations.jsonl"
                    obs_file.parent.mkdir(parents=True, exist_ok=True)
                    obs_file.write_text(json.dumps({
                        "kind": "interaction_reply", "result": "accepted",
                        "run_id": "r-hist-01", "turn": "3", "text": "同意该术语定义",
                        "deliver": [], "covered_steps": [], "at": "2026-12-03T00:00:00",
                    }, ensure_ascii=False) + "\n", encoding="utf-8")
                    s_json.write_text(json.dumps(hist_suite, ensure_ascii=False, indent=2), encoding="utf-8")
                    with mock.patch.object(rmc, "invoke_case") as inv_mock:
                        with mock.patch("sys.stdout", new_callable=io.StringIO) as out_dup:
                            ret_dup = rmc.command_reply(
                                "story-suite-20261201-233800", "auto-topup", "同意该术语定义",
                                reply_kind="answered", run_id="r-hist-01", turn="3")
                        self.assertEqual(0, ret_dup, out_dup.getvalue())
                        self.assertTrue(json.loads(out_dup.getvalue()).get("already_sent"))

                        with mock.patch("sys.stdout", new_callable=io.StringIO) as out_new:
                            ret_new = rmc.command_reply(
                                "story-suite-20261201-233800", "auto-topup", "新的待发回复",
                                reply_kind="answered", run_id="r-hist-01", turn="4")
                        self.assertEqual(1, ret_new, out_new.getvalue())
                        self.assertIn("review_pending_host_check", out_new.getvalue())
                        inv_mock.assert_not_called()

                self.assertEqual(orig_bytes, snap.read_bytes(), "原始 233800 suite.json 必须一字不动")

        # 3) R5：从真实签名 initial 检查点（含 initial.review/events.jsonl）经 checkpoint → promote-checkpoint → resume-update → 下一次 poll 闭环
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            ws = base / "ws_auto"
            suite_id = "20261203-010500"
            s_dir = base / "suites" / suite_id
            s_dir.mkdir(parents=True)
            req_sys = base / "req_sys"
            req_sys.mkdir()
            (req_sys / "AR90006.json").write_text(json.dumps({"id": "AR90006"}), encoding="utf-8")
            old_run_id = "run-init-clean-01"
            old_run = s_dir / "cases" / "auto-topup" / old_run_id
            (ws / "doc" / "features" / "AR90006" / "AR").mkdir(parents=True)
            (ws / "doc" / "features" / "AR90006" / "AR" / "story.md").write_text("# AR90006 干净初段\n", encoding="utf-8")
            (ws / "doc" / "features" / "AR90006" / ".story-runtime").mkdir(parents=True)
            (ws / "doc" / "features" / "AR90006" / ".story-runtime" / "state.json").write_text("{}", encoding="utf-8")
            old_run.mkdir(parents=True)
            (old_run / "events.jsonl").write_text(
                json.dumps({"type": "text", "text": "clean initial run"}) + "\n", encoding="utf-8")
            (old_run / "live.jsonl").write_text("", encoding="utf-8")
            (old_run / "runlog.md").write_text("# runlog\n", encoding="utf-8")
            (old_run / "native-sessions").mkdir()
            (old_run / "native-sessions" / "manifest.json").write_text(
                json.dumps({"sessions": []}, ensure_ascii=False), encoding="utf-8")
            state_doc = {
                "case": "auto-topup", "run_id": old_run_id, "feature": "AR90006",
                "status": "awaiting_reply", "after_initial": "update", "cli_config_id": "codex-default",
                "requested_end_at": "story", "awaiting_turn": 3, "checkpoint_stage": "initial",
                "requirement_system_dir": str(req_sys),
            }
            (old_run / "state.json").write_text(json.dumps(state_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            (old_run / "run.json").write_text(json.dumps(state_doc, ensure_ascii=False, indent=2), encoding="utf-8")

            sibling_init = {
                "case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "run-car-01",
                "status": "finished", "after_initial": None,
                "isolation": {"contaminated": False, "contaminated_segments": [], "pending_host_check": []},
            }
            suite_obj = {
                "suite_id": suite_id,
                "bundle_root": str(s_dir),
                "jobs": 2,
                "status": "running",
                "case_states": {
                    "auto-topup": {
                        "case": "auto-topup", "feature": "AR90006", "run_id": old_run_id,
                        "out_dir": str(old_run), "workspace": str(ws),
                        "status": rmc.WAITING_STATUS, "after_initial": "update", "resumed_update": None,
                        "checkpoints": {},
                        "promotions": {},
                        "isolation": {"contaminated": False, "contaminated_segments": [], "pending_host_check": []},
                    },
                    "car-key-sharing": copy.deepcopy(sibling_init),
                },
                "events": [],
            }
            s_json = s_dir / "suite.json"
            s_json.write_text(json.dumps(suite_obj, ensure_ascii=False, indent=2), encoding="utf-8")
            bundle_env = {rc.run_layout.RUN_BUNDLE_ENV: str(s_dir)}
            with mock.patch.dict(rmc.os.environ, bundle_env):
                rc.run_layout.publish_latest(s_dir, "auto-topup", old_run_id, "awaiting_reply")

            def _load_s(_sid: str):
                return s_dir, json.loads(s_json.read_text(encoding="utf-8"))

            case_def = {"case": "auto-topup", "feature": "AR90006", "after_initial": "update",
                        "update_request": "/story update AR90006"}
            spawned_cmds: list[list[str]] = []
            polled_runs: list[str] = []
            fail_once = {"flag": True}

            def fake_popen(argv, **kwargs):
                if fail_once["flag"]:
                    fail_once["flag"] = False
                    raise OSError("simulated spawn failure")
                spawned_cmds.append(list(argv))
                return mock.Mock(pid=51515)

            cases_root = s_dir

            def fake_invoke(cid: str, subcmd: str, *sub_args: str, suite=None):
                if subcmd == "checkpoint":
                    buf = io.StringIO()
                    with mock.patch.object(rc, "REPO_ROOT", ws), \
                            mock.patch.object(rc, "OUT_ROOT", cases_root), \
                            mock.patch.dict(rc.CFG["output"], {"dir": str(cases_root)}), \
                            mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _d, st: st), \
                            mock.patch.object(rc, "_source_index", return_value=(None, None, "同根蓝图原生读取 missing")), \
                            mock.patch("sys.stdout", buf):
                        code = rc.cmd_checkpoint(cid, "initial")
                    out_s = buf.getvalue()
                    return code, (json.loads(out_s) if out_s.strip() else None), out_s, ""
                if subcmd == "resume-update":
                    src_id = ""
                    if "--source-run-id" in sub_args:
                        src_id = sub_args[sub_args.index("--source-run-id") + 1]
                    buf = io.StringIO()
                    with mock.patch.object(rc, "REPO_ROOT", ws), \
                            mock.patch.object(rc, "OUT_ROOT", cases_root), \
                            mock.patch.dict(rc.CFG["output"], {"dir": str(cases_root)}), \
                            mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _d, st: st), \
                            mock.patch.object(rc, "select_cli", return_value={"id": "codex-default", "name": "codex"}), \
                            mock.patch.object(rc, "deliver_update_inputs", return_value=[{"file": "update.docx"}]), \
                            mock.patch.object(rc.subprocess, "Popen", side_effect=fake_popen), \
                            mock.patch("sys.stdout", buf):
                        code = rc.cmd_resume_update(
                            cid, "/story update AR90006",
                            source_run_id=src_id or None,
                            authorize_update=("--authorize-update" in sub_args),
                        )
                    out_s = buf.getvalue()
                    return code, (json.loads(out_s) if out_s.strip() else None), out_s, ""
                if subcmd == "poll":
                    cur_suite = json.loads(s_json.read_text(encoding="utf-8"))
                    cur_run_id = cur_suite["case_states"][cid]["run_id"]
                    polled_runs.append(f"{cid}:{cur_run_id}")
                    return 0, {
                        "run": {"status": "running", "current_phase": "story", "last_phase": "story"},
                        "next_cursor": 1, "next_model_cursor": 0, "events": [], "model": [],
                        "awaiting_reply": None, "has_more": False,
                    }, "", ""
                raise AssertionError(f"unexpected invoke_case: {cid} {subcmd}")

            promoted_dir = base / "promoted_features"
            promoted_dir.mkdir()
            with mock.patch.dict(rmc.os.environ, bundle_env), \
                    mock.patch.object(rmc, "OUT_ROOT", s_dir), \
                    mock.patch.object(rmc, "load_suite", side_effect=_load_s), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "FEATURES_ROOT", promoted_dir), \
                    mock.patch.object(rmc, "invoke_case", side_effect=fake_invoke):
                # 3a) 真实 checkpoint 生成带签名 initial + initial.dependencies + initial.review/events.jsonl
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_cp:
                    self.assertEqual(0, rmc.command_checkpoint(suite_id, "auto-topup", "initial"), out_cp.getvalue())
                self.assertTrue((old_run / "checkpoints" / "initial.review" / "events.jsonl").is_file())

                # 缺 initial.review/events.jsonl 必须 fail-closed 拒收
                review_ev = old_run / "checkpoints" / "initial.review" / "events.jsonl"
                ev_backup = review_ev.read_text(encoding="utf-8")
                review_ev.unlink()
                self.assertIsNotNone(rc._initial_checkpoint_isolation_error(old_run, suite_record={}))
                review_ev.write_text(ev_backup, encoding="utf-8")

                # 3b) 真实 promote-checkpoint 回流并核对签名
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_pr:
                    self.assertEqual(0, rmc.command_promote_checkpoint(suite_id, "auto-topup", "initial"), out_pr.getvalue())

                # 模拟初段 worker 退出且整个 suite 进入终态 finished（保留原 cli_session_id 与 workspace）
                state_doc["status"] = "finished"
                state_doc["cli_session_id"] = "ses-auto-01"
                state_doc["workspace"] = str(ws)
                (old_run / "state.json").write_text(json.dumps(state_doc, ensure_ascii=False, indent=2), encoding="utf-8")
                st_fin = json.loads(s_json.read_text(encoding="utf-8"))
                st_fin["status"] = "finished"
                st_fin["case_states"]["auto-topup"]["status"] = "finished"
                s_json.write_text(json.dumps(st_fin, ensure_ascii=False, indent=2), encoding="utf-8")

                # 3c-pre) 系统类 update_inputs（auto-topup 含 review-feedback.md）在未完成远端送审前必须拒绝投递，零 Popen/deliver 调用
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_pre_block:
                    ret_pre_block = rmc.command_resume_update(suite_id, "auto-topup", "/story update AR90006", authorize_update=True)
                self.assertEqual(1, ret_pre_block, out_pre_block.getvalue())
                self.assertIn("前置条件", out_pre_block.getvalue())
                self.assertEqual([], spawned_cmds)

                # 补齐真实已送审回执与远端一致读回后，才允许进入 resume-update；若安装有 story-cli，未知 CLI 状态亦不得静默回退 state.json
                import hashlib  # noqa: PLC0415
                shutil.copytree(ROOT / "extensions" / "devops", ws / "doc" / "extensions" / "devops")
                ar_dir = ws / "doc" / "features" / "AR90006" / "AR"
                story_bytes = (ar_dir / "story.md").read_bytes()
                story_sha = hashlib.sha256(story_bytes).hexdigest()
                (ar_dir / "story-src").mkdir(parents=True, exist_ok=True)
                (ar_dir / "story-src" / "state.json").write_text(json.dumps({
                    "schema": 1,
                    "story": {"registered_at": "2026-12-14T10:00:00Z", "story_sha256": story_sha},
                    "publish_state": {"status": "submitted", "archive_id": "arch-r5-1", "registered_story_sha256": story_sha},
                }, ensure_ascii=False), encoding="utf-8")
                (ar_dir / "story-src" / "publish.json").write_text(json.dumps({
                    "schema": 1,
                    "archive": {
                        "id": "arch-r5-1",
                        "completed_at": "2026-12-14T10:01:00Z",
                        "registered_story_sha256": story_sha,
                        "items": {"AR-design.md": {"local_sha256": story_sha, "readback": {"sha256": story_sha}}},
                    },
                }, ensure_ascii=False), encoding="utf-8")
                (ar_dir / "story-src" / "fetched.json").write_text(json.dumps({
                    "delivery_requirements": {"design_reference": False},
                }, ensure_ascii=False), encoding="utf-8")
                pub_bak = ws / "doc" / "features" / "AR90006" / ".backups" / "published"
                pub_bak.mkdir(parents=True, exist_ok=True)
                (pub_bak / "story.md").write_bytes(story_bytes)
                (req_sys / "AR90006").mkdir(parents=True, exist_ok=True)
                (req_sys / "AR90006" / "design.md").write_bytes(story_bytes)

                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_cli_unk:
                    ret_cli_unk = rmc.command_resume_update(suite_id, "auto-topup", "/story update AR90006", authorize_update=True)
                self.assertEqual(1, ret_cli_unk, out_cli_unk.getvalue())
                self.assertIn("前置条件", out_cli_unk.getvalue())

                (ar_dir / "story-src" / "state.json").write_text(json.dumps({
                    "schema": 1,
                    "feature": "AR90006",
                    "story": {"registered_at": "2026-12-14T10:00:00Z", "story_sha256": story_sha},
                    "publish_state": {"status": "submitted", "archive_id": "arch-r5-1", "registered_story_sha256": story_sha},
                }, ensure_ascii=False), encoding="utf-8")

                # 3c) 首次 Popen 失败不得覆盖 latest.json 或 suite record.run_id；随后重试沿同一 initial 成功
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_fail:
                    ret_fail = rmc.command_resume_update(suite_id, "auto-topup", "/story update AR90006", authorize_update=True)
                self.assertEqual(1, ret_fail, out_fail.getvalue())
                latest_after_fail = rc.run_layout.read_pointer(s_dir, "auto-topup", "latest") or {}
                self.assertEqual(old_run_id, latest_after_fail.get("run_id"), "失败不得覆盖 latest.json")
                st_fail = json.loads(s_json.read_text(encoding="utf-8"))
                self.assertEqual(old_run_id, st_fail["case_states"]["auto-topup"]["run_id"])

                # 立即重试成功，且终态 suite 恢复为 running
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_ok:
                    ret_ok = rmc.command_resume_update(suite_id, "auto-topup", "/story update AR90006", authorize_update=True)
                self.assertEqual(0, ret_ok, out_ok.getvalue())
                res_ok = json.loads(out_ok.getvalue())
                new_run_id = res_ok["run_id"]
                self.assertEqual("session_resume", res_ok["mode"])
                self.assertEqual(old_run_id, res_ok["source_run_id"])
                self.assertEqual("ses-auto-01", res_ok["session_id"])
                self.assertNotEqual(old_run_id, new_run_id)
                self.assertEqual(1, len(spawned_cmds))

                st_resumed = json.loads(s_json.read_text(encoding="utf-8"))
                self.assertEqual("running", st_resumed["status"], "终态 suite 续更后必须恢复为 running")
                self.assertEqual(new_run_id, st_resumed["case_states"]["auto-topup"]["run_id"])
                self.assertEqual(old_run_id, st_resumed["case_states"]["auto-topup"]["initial_run_id"])
                self.assertEqual(sibling_init, st_resumed["case_states"]["car-key-sharing"], "兄弟案状态不得被篡改")

                # 3d) 衔接下一次正式 command_poll：真实拉起新 run 的子案 poll，且 watch_exit_reason 不误报 finalize
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_poll:
                    ret_poll = rmc.command_poll(suite_id, 0, 20000)
                self.assertEqual(0, ret_poll, out_poll.getvalue())
                self.assertEqual([f"auto-topup:{new_run_id}"], polled_runs)
                poll_payload = json.loads(out_poll.getvalue())
                self.assertEqual("running", poll_payload["suite_status"])
                self.assertFalse(poll_payload["suite_terminal"])
                w_reason = rmc.watch_exit_reason(poll_payload) or ""
                self.assertNotIn("finalize", w_reason)

                # 3e) 切换新 run 后，再次 verify_checkpoint_bundle 核验原 initial 检查点仍须通过
                st_final = json.loads(s_json.read_text(encoding="utf-8"))
                v_res = rc.verify_checkpoint_bundle(
                    old_run / "checkpoints", "initial",
                    suite_record=st_final["case_states"]["auto-topup"],
                    require_suite_registration=True,
                )
                self.assertTrue(v_res["ok"], v_res)
                self.assertTrue(v_res["formal_scoring_allowed"], v_res)

    def test_s38_host_isolation_flows_through_measure_checkpoint_promote_and_retry(self) -> None:
        """S38：同一宿主确认污染贯穿实际 suite 的刷新、量测、签名检查点、回流、重试与 finalize 再读取；
        污染案不给正式评分、不得回流，独立案照常；污染标记经真实刷新后不丢。"""
        import io  # noqa: PLC0415
        import os  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import sys  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        import time  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        import measure_run  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        a, b = "car-key-sharing", "auto-topup"
        with tempfile.TemporaryDirectory(prefix="s38-iso-") as td:
            root = Path(td)
            out_root = root / "out"
            suite_id = "story-suite-s38"
            suite_dir = out_root / suite_id
            controls = suite_dir / "controls"
            features_root = root / "features"
            features_root.mkdir()
            demo = root / "demo"
            (demo / "02-Feature" / "WalletMain").mkdir(parents=True)
            (demo / "02-Feature" / "WalletMain" / "Demo.ets").write_text("export const v = 1;\n", encoding="utf-8")
            ws_root = root / "wsroot"
            tpl = root / "tpl"
            (tpl / "framework" / "harness").mkdir(parents=True)
            (tpl / "doc" / "extensions" / "devops").mkdir(parents=True)
            (tpl / "doc" / "features").mkdir(parents=True)
            (tpl / "framework.config.json").write_text("{}\n", encoding="utf-8")
            outside = root / "outside"
            outside.mkdir()
            (outside / "secret.txt").write_text("仓外原件\n", encoding="utf-8")
            (outside / "other.txt").write_text("另一份仓外原件\n", encoding="utf-8")
            # 独立案是系统需求：它的需求系统副本按正式播种入口落位
            self.addCleanup(shutil.rmtree, rmc.requirement_system_root(ws_root), True)
            self.assertTrue(rmc.seed_requirement_system(b, ws_root))

            cases = {a: {"feature": "ISSUE-206", "run_id": "run-s38-car-01", "turn": 5},
                     b: {"feature": "AR90006", "run_id": "run-s38-auto-01", "turn": 3}}
            suite = {
                "suite_id": suite_id, "status": "running", "bundle_root": str(suite_dir),
                "control_root": str(controls), "workspace_root": str(ws_root), "workspace_template": str(tpl),
                "jobs": 2, "events": [],
                "cli_configuration_group": {"configurations": [{"id": "cfg-s38", "name": "dsh"}], "health": {}},
                "main_source_baseline": rmc.snapshot_workspace_sources(demo),
                "case_states": {},
            }
            ws_by_case: dict[str, Path] = {}
            for case_id, info in cases.items():
                feature = info["feature"]
                ws = ws_root / case_id
                ws_by_case[case_id] = ws
                (ws / "doc" / "features" / feature / "AR" / "story-src").mkdir(parents=True)
                (ws / "doc" / "features" / feature / "AR" / "story.md").write_text(f"# {feature}\n", encoding="utf-8")
                (ws / "doc" / "features" / feature / "AR" / "story-src" / "source-index.json").write_text(
                    json.dumps({"schema_version": "1.0", "sources": []}), encoding="utf-8")
                (ws / "02-Feature" / "WalletMain").mkdir(parents=True)
                (ws / "02-Feature" / "WalletMain" / "Demo.ets").write_text("export const v = 1;\n", encoding="utf-8")
                baseline_path = suite_dir / "cases" / case_id / "workspace-baseline.json"
                baseline_path.parent.mkdir(parents=True, exist_ok=True)
                rmc.write_json(baseline_path, rmc.snapshot_workspace_sources(ws))
                run_dir = suite_dir / "cases" / case_id / info["run_id"]
                run_dir.mkdir(parents=True)
                events = [
                    {"seq": 1, "type": "text", "timestamp": "2026-12-11T00:00:00Z", "content": "clean"},
                    # 真实越界读取：读工作区外的绝对路径，宿主输出已截断（待宿主核实）
                    {"seq": 2, "type": "tool", "tool_name": "read", "tool_call_id": "call-out-1",
                     "tool_input": {"filePath": str(outside / "secret.txt")},
                     "tool_status": "completed", "source_truncated": True,
                     "tool_output": "仓外原件（宿主输出已截断）", "timestamp": "2026-12-11T00:01:00Z"},
                ]
                (run_dir / "events.jsonl").write_text(
                    "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events), encoding="utf-8")
                (run_dir / "live.jsonl").write_text("", encoding="utf-8")
                (run_dir / "runlog.md").write_text("# runlog\n", encoding="utf-8")
                (run_dir / "native-sessions").mkdir()
                (run_dir / "native-sessions" / "manifest.json").write_text(
                    json.dumps({"sessions": []}, ensure_ascii=False), encoding="utf-8")
                (run_dir / "state.json").write_text(json.dumps({
                    "case": case_id, "run_id": info["run_id"], "status": rmc.WAITING_STATUS,
                    "awaiting_turn": info["turn"], "awaiting_kind": "initial_checkpoint",
                    "checkpoint_stage": "initial", "workspace": str(ws),
                    "requirement_system_dir": (str(rmc.requirement_system_path(ws_root, case_id))
                                               if case_id == b else rmc.NO_REQUIREMENT_SYSTEM),
                    "lease_expires_epoch": time.time() + 3600,
                }, ensure_ascii=False), encoding="utf-8")
                suite["case_states"][case_id] = {
                    "case": case_id, "feature": feature, "run_id": info["run_id"], "status": rmc.WAITING_STATUS,
                    "out_dir": str(run_dir), "workspace": str(ws),
                    "workspace_baseline": str(baseline_path), "supplements": [],
                    "current_attempt": 1,
                    "attempts": [{"attempt": 1, "run_id": info["run_id"], "status": "running"}],
                    "isolation": {"contaminated": False, "contaminated_segments": [], "pending_host_check": []},
                }
            rmc.save_suite(suite_dir / "suite.json", suite)
            cp = {case_id: suite_dir / "cases" / case_id / info["run_id"] / "checkpoints"
                  for case_id, info in cases.items()}
            run_a = suite_dir / "cases" / a / cases[a]["run_id"]
            invoked: list[tuple[str, str]] = []

            def fake_invoke(cid: str, subcmd: str, *sub_args: str, suite=None):
                invoked.append((cid, subcmd))
                if subcmd == "checkpoint":
                    def _opt(name: str) -> str | None:
                        return sub_args[sub_args.index(name) + 1] if name in sub_args else None
                    buf = io.StringIO()
                    with mock.patch.object(rc, "REPO_ROOT", ws_by_case[cid]), \
                            mock.patch.object(rc, "OUT_ROOT", suite_dir), \
                            mock.patch.dict(rc.CFG["output"], {"dir": str(suite_dir)}), \
                            mock.patch.object(rc, "_source_index",
                                              return_value=(None, None, "同根蓝图原生读取 missing")), \
                            mock.patch("sys.stdout", buf):
                        code = rc.cmd_checkpoint(
                            cid, "initial", native_sessions_dir=_opt("--native-sessions-dir"),
                            expected_run_id=_opt("--expected-run-id"), expected_turn=_opt("--expected-turn"),
                            expected_awaiting_kind=_opt("--expected-awaiting-kind"),
                            expected_segment=_opt("--expected-segment"))
                    out = buf.getvalue()
                    return code, (json.loads(out) if out.strip() else None), out, ""
                if subcmd == "reply":
                    return 0, {"ok": True, "delivered": []}, "", ""
                raise AssertionError(f"unexpected invoke_case: {cid} {subcmd}")

            def _verify(case_id: str) -> dict:
                _path, suite_now = rmc.load_suite(suite_id)
                return rc.verify_checkpoint_bundle(
                    cp[case_id], "initial", suite_record=suite_now["case_states"][case_id],
                    require_suite_registration=True)

            def _measure(case_id: str) -> dict:
                review = cp[case_id] / "initial.review"
                return measure_run.measure(review / "events.jsonl", run_dir=review)

            with mock.patch.dict(os.environ, {
                    rc.run_layout.RUN_BUNDLE_ENV: str(suite_dir),
                    rc.run_layout.BUNDLE_ALLOWED_ROOT_ENV: str(out_root),
                    rc.run_layout.RUN_CONTROL_ENV: str(controls)}), \
                    mock.patch.object(rmc, "OUT_ROOT", out_root), \
                    mock.patch.object(rmc, "SUITES_ROOT", out_root), \
                    mock.patch.object(rmc, "FEATURES_ROOT", features_root), \
                    mock.patch.object(rmc, "DEMO_ROOT", demo), \
                    mock.patch.object(rmc, "invoke_case", side_effect=fake_invoke):
                for case_id, info in cases.items():
                    rc.run_layout.publish_latest(rc.OUT_ROOT, case_id, info["run_id"], rmc.WAITING_STATUS)

                # 1) 真实签名检查点：两案各固定一份带评审包的 initial 快照
                for case_id in cases:
                    with mock.patch("sys.stdout", new_callable=io.StringIO) as out_cp:
                        self.assertEqual(0, rmc.command_checkpoint(suite_id, case_id, "initial"), out_cp.getvalue())
                    self.assertTrue((cp[case_id] / "initial.review" / "events.jsonl").is_file())
                    self.assertTrue((cp[case_id] / "initial.review" / "manifest.json").is_file())

                # 2) 待核：两案未清核前都不给正式评分
                for case_id in cases:
                    pending = _verify(case_id)
                    self.assertFalse(pending["formal_scoring_allowed"], pending)
                    self.assertTrue(any("pending_host_check" in err for err in pending["errors"]), pending["errors"])
                    self.assertFalse(_measure(case_id)["formal_scoring_allowed"])

                # 3) 合法变体：宿主对同一待核集精确 clear_pending 后，独立案恢复可评
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_clear:
                    self.assertEqual(0, rmc.command_resolve_isolation(
                        suite_id, b, "clear_pending", "核实该截断读取只触及临时目录"), out_clear.getvalue())
                self.assertFalse(json.loads(out_clear.getvalue())["contaminated"])
                ok_b = _verify(b)
                self.assertTrue(ok_b["ok"] and ok_b["formal_scoring_allowed"], ok_b)
                m_ok = _measure(b)
                self.assertTrue(m_ok["formal_scoring_allowed"], m_ok["isolation_boundary"])
                self.assertTrue(m_ok["isolation_boundary"].get("pending_host_check_cleared"))
                self.assertIn("宿主已精确清核 1 处", measure_run.render(m_ok))

                # ③a) 只留副本、缺有效 manifest：正式评分禁止、回流拒绝、目标无写，live 不动；补回有效 manifest 后按原正常流程恢复
                manifest_b = cp[b] / "initial.review" / "manifest.json"
                manifest_bytes = manifest_b.read_bytes()
                run_b = suite_dir / "cases" / b / cases[b]["run_id"]
                live_b = (run_b / "live.jsonl").read_bytes()
                manifest_b.unlink()
                try:
                    bad_manifest = _verify(b)
                    self.assertFalse(bad_manifest["ok"], bad_manifest)
                    self.assertFalse(bad_manifest["formal_scoring_allowed"], bad_manifest)
                    self.assertTrue(any("manifest" in err for err in bad_manifest["errors"]), bad_manifest["errors"])
                    # 量测读的是同一份检查点校验（measure_run.py:993、1259），不另设第二道门
                    self.assertFalse(_measure(b)["formal_scoring_allowed"])
                    with self.assertRaises(SystemExit) as promote_err:
                        rmc.command_promote_checkpoint(suite_id, b, "initial")
                    self.assertIn("拒绝回流", str(promote_err.exception))
                    self.assertFalse((features_root / cases[b]["feature"]).exists(), "缺 manifest 的检查点被回流")
                    self.assertEqual(live_b, (run_b / "live.jsonl").read_bytes(), "缺件期间不得改 live")
                finally:
                    manifest_b.write_bytes(manifest_bytes)
                back_b = _verify(b)
                self.assertTrue(back_b["ok"] and back_b["formal_scoring_allowed"], back_b)
                self.assertTrue(_measure(b)["formal_scoring_allowed"])

                # 4) 待核集变化：清核后新增一次越界读取，真实刷新重新触发待核
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_clear_a:
                    self.assertEqual(0, rmc.command_resolve_isolation(
                        suite_id, a, "clear_pending", "核实第一次截断读取只触及临时目录"), out_clear_a.getvalue())
                with (run_a / "events.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({
                        "seq": 3, "type": "tool", "tool_name": "read", "tool_call_id": "call-out-2",
                        "tool_input": {"filePath": str(outside / "other.txt")},
                        "tool_status": "started", "timestamp": "2026-12-11T00:02:00Z"}, ensure_ascii=False) + "\n")
                _path, suite_now = rmc.load_suite(suite_id)
                self.assertEqual("review_pending_host_check",
                                 rmc.derive_case_action(rmc.refresh_record(suite_now["case_states"][a])))

                # 5) 宿主确认污染
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_confirm:
                    self.assertEqual(0, rmc.command_resolve_isolation(
                        suite_id, a, "confirm_contaminated", "宿主核实两次越界读取确实读到了工作区外的原件"),
                        out_confirm.getvalue())
                confirmed = json.loads(out_confirm.getvalue())
                self.assertTrue(confirmed["contaminated"])
                self.assertFalse(confirmed["resolution"]["formal_scoring_allowed"])
                self.assertEqual("preserve_contaminated", confirmed["action_after"])

                # 6a) 真实刷新后污染标记不丢；独立案仍合格；宿主可见动作分开报告
                _path, suite_now = rmc.load_suite(suite_id)
                rec_a = rmc.refresh_record(suite_now["case_states"][a])
                rec_b = rmc.refresh_record(suite_now["case_states"][b])
                self.assertTrue(rec_a["isolation"]["contaminated"])
                self.assertTrue(rec_a["isolation"].get("host_confirmed_contaminated"))
                self.assertFalse(rec_a["isolation"].get("formal_scoring_allowed", True))
                self.assertEqual("preserve_contaminated", rmc.derive_case_action(rec_a))
                self.assertFalse(rec_b["isolation"]["contaminated"])
                self.assertNotIn(rmc.derive_case_action(rec_b), {"preserve_contaminated", "review_pending_host_check"})
                by_case = {view["case"]: view for view in rmc.control_payload(suite_now, read_only=True)["cases"]}
                self.assertEqual("preserve_contaminated", by_case[a]["action"])
                self.assertNotIn(by_case[b]["action"], {"preserve_contaminated", "review_pending_host_check"})

                # 6b) 量测：污染案禁评并标受污染；独立案允许
                m_a = _measure(a)
                self.assertFalse(m_a["formal_scoring_allowed"], m_a["isolation_boundary"])
                self.assertTrue(m_a["isolation_boundary"]["contaminated"])
                self.assertTrue(m_a["isolation_boundary"].get("host_confirmed_contaminated"))
                human_a = measure_run.render(m_a)
                self.assertIn("已受污染", human_a)
                self.assertIn("正式评分资格：禁止", human_a)
                self.assertTrue(_measure(b)["formal_scoring_allowed"])

                # 6c) 同一证据跨 CLI 操作：污染案答复与续更都拒收且不启动子进程；独立案照常答复
                invoked.clear()
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_reply:
                    self.assertEqual(1, rmc.command_reply(
                        suite_id, a, "继续推进", run_id=cases[a]["run_id"], turn=str(cases[a]["turn"])))
                self.assertIn("污染", out_reply.getvalue())
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_resume:
                    self.assertEqual(1, rmc.command_resume_update(
                        suite_id, a, f"/story update {cases[a]['feature']}", authorize_update=True))
                self.assertIn("污染", out_resume.getvalue())
                self.assertEqual([], invoked, "污染案不得启动子进程")
                self.assertIsNone(rmc._isolation_action_block(rec_b))
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_reply_b:
                    self.assertEqual(0, rmc.command_reply(
                        suite_id, b, "同意按当前范围推进", run_id=cases[b]["run_id"], turn=str(cases[b]["turn"])),
                        out_reply_b.getvalue())
                self.assertEqual([(b, "reply")], invoked)

                # 6d) 检查点与回流：污染案拒收且不回流；独立案照常回流
                bad_a = _verify(a)
                self.assertFalse(bad_a["ok"], bad_a)
                self.assertFalse(bad_a["formal_scoring_allowed"])
                good_b = _verify(b)
                self.assertTrue(good_b["ok"] and good_b["formal_scoring_allowed"], good_b)
                with self.assertRaises(SystemExit) as promote_err:
                    rmc.command_promote_checkpoint(suite_id, a, "initial")
                self.assertIn("拒绝回流", str(promote_err.exception))
                self.assertFalse((features_root / cases[a]["feature"]).exists(), "污染案的检查点被回流")
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_promote:
                    self.assertEqual(0, rmc.command_promote_checkpoint(suite_id, b, "initial"), out_promote.getvalue())
                self.assertEqual("promoted", json.loads(out_promote.getvalue())["status"])
                self.assertEqual(
                    (ws_by_case[b] / "doc" / "features" / cases[b]["feature"] / "AR" / "story.md").read_bytes(),
                    (features_root / cases[b]["feature"] / "AR" / "story.md").read_bytes())

                # 7) 两案收口后 finalize：污染案源码不回灌 demo、只留差异快照；独立案照常回灌
                for case_id, info in cases.items():
                    state_path = suite_dir / "cases" / case_id / info["run_id"] / "state.json"
                    state = json.loads(state_path.read_text(encoding="utf-8"))
                    state.update(status="finished", closure={"target_closed": True, "target_missing": []})
                    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
                _path, suite_now = rmc.load_suite(suite_id)
                for case_id, info in cases.items():
                    record = rmc.refresh_record(suite_now["case_states"][case_id])
                    record.update(end_at="phase:coding", effective_end_at="phase:coding")
                    (ws_by_case[case_id] / "02-Feature" / "WalletMain" / "Demo.ets").write_text(
                        "export const v = 2;\n", encoding="utf-8")
                    (root / f"source-auth-{case_id}.yaml").write_text(yaml.safe_dump({
                        "suite_id": suite_id, "case": case_id, "run_id": info["run_id"],
                        "allowed_paths": ["02-Feature/WalletMain/Demo.ets"]}, allow_unicode=True), encoding="utf-8")
                with mock.patch.object(rmc, "run_pointer_state", side_effect=lambda cid, rid=None: {
                        "run_dir": str(suite_dir / "cases" / cid / cases[cid]["run_id"])}):
                    res_a = rmc.promote_case_workspace(
                        suite_now, suite_now["case_states"][a], source_promotion_refs=[str(root / f"source-auth-{a}.yaml")])
                    self.assertEqual("blocked_contaminated", res_a["source_promotion"]["status"], res_a)
                    self.assertEqual(["02-Feature/WalletMain/Demo.ets"], res_a["changed_paths"])
                    self.assertEqual("export const v = 1;\n",
                                     (demo / "02-Feature" / "WalletMain" / "Demo.ets").read_text(encoding="utf-8"),
                                     "宿主已确污时绝不能向 demo 回灌源码")
                    self.assertEqual("export const v = 2;\n", (
                        suite_dir / "cases" / a / "source-diff" / "files" / "02-Feature" / "WalletMain" / "Demo.ets"
                    ).read_text(encoding="utf-8"), "污染案的源码差异快照要留证")
                    res_b = rmc.promote_case_workspace(
                        suite_now, suite_now["case_states"][b], source_promotion_refs=[str(root / f"source-auth-{b}.yaml")])
                self.assertEqual("authorized", res_b["source_promotion"]["status"], res_b)
                self.assertEqual("export const v = 2;\n",
                                 (demo / "02-Feature" / "WalletMain" / "Demo.ets").read_text(encoding="utf-8"))

                # ③b) 实际改受测副本的机制文件：按当轮原件核出受污染段，清洁初段不受牵连；只读诊断在无基线时报证据不足。
                # 套件聚合 helper 的结论不冒签正式回流；command_finalize 不重算它，这里不声称它自动拦截。
                for cid in cases:
                    mech = ws_by_case[cid] / "doc" / "extensions" / "devops" / "base" / "hooks"
                    mech.mkdir(parents=True, exist_ok=True)
                    (mech / "probe.mjs").write_text("export const probe = 1;\n", encoding="utf-8")
                _path, suite_fin = rmc.load_suite(suite_id)
                self.assertFalse(rmc.mechanism_contamination(suite_fin)["case_mechanism"][b]["verified"],
                                 "没有起跑基线时只读诊断报证据不足，不当干净")
                for cid in cases:
                    rmc.write_json(suite_dir / "cases" / cid / "mechanism-baseline.json",
                                   rmc.tree_identity(ws_by_case[cid] / "doc" / "extensions"))
                rmc.write_json(suite_dir / "workspace-boundary.json",
                               {"identity": {"dev_source": rmc.tree_identity(rmc.DEV_SOURCE)}})
                _path, suite_fin = rmc.load_suite(suite_id)
                self.assertEqual("finished", rmc.finalize_suite_status(suite_fin))
                mech_b = ws_by_case[b] / "doc" / "extensions" / "devops" / "base" / "hooks"
                (mech_b / "probe.mjs").write_text("export const probe = 2;\n", encoding="utf-8")
                (mech_b / "added.mjs").write_text("export const added = 1;\n", encoding="utf-8")
                _path, suite_fin = rmc.load_suite(suite_id)
                drift = rmc.mechanism_contamination(suite_fin)["case_mechanism"][b]
                self.assertTrue(drift["verified"] and not drift["clean"], drift)
                self.assertEqual(["devops/base/hooks/probe.mjs"], [c["path"] for c in drift["changed"]], drift)
                self.assertEqual(["devops/base/hooks/added.mjs"], drift["added"], drift)
                self.assertEqual("harness_contaminated", rmc.finalize_suite_status(suite_fin))
                kept_b = _verify(b)
                self.assertTrue(kept_b["ok"] and kept_b["formal_scoring_allowed"], kept_b)

                # 8) 合法重试：新 run 不误派保全，旧 run 的宿主确污仍可追溯
                with mock.patch("sys.stdout", new_callable=io.StringIO) as out_retry:
                    self.assertEqual(0, rmc.command_retry(suite_id, a, "宿主授权重跑"), out_retry.getvalue())
                self.assertTrue(json.loads(out_retry.getvalue())["ok"])
                _path, suite_after = rmc.load_suite(suite_id)
                rec_after = suite_after["case_states"][a]
                self.addCleanup(shutil.rmtree, Path(str(rec_after["workspace"])).parent, True)
                self.assertFalse(ws_by_case[a].exists(), "重跑没有清掉旧工作区")
                self.assertNotIn("preserve_contaminated", rmc.derive_case_action(rec_after))
                self.assertEqual(cases[a]["run_id"], rec_after["host_isolation_resolution"]["run_id"])
                self.assertEqual(cases[a]["run_id"], rec_after["attempts"][-1]["host_isolation_resolution"]["run_id"])
                old = measure_run.measure(run_a / "events.jsonl", run_dir=run_a)
                self.assertFalse(old["formal_scoring_allowed"])
                self.assertTrue(old["isolation_boundary"]["contaminated"])
                self.assertTrue(old["isolation_boundary"].get("host_confirmed_contaminated"))

    def test_s01_parent_clear_pending_does_not_mask_child_contamination_through_measure_poll_cp_finalize(self) -> None:
        """S01 §2.3/§3：父会话一条 resolve-isolation clear_pending 绝不掩盖之后或并存的子会话隔离污染，
        串联 measure_run -> poll -> checkpoint -> finalize 完整一致。"""
        import io  # noqa: PLC0415
        import os  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        import measure_run  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415
        from test_run_measurement import _dsh_call, _dsh_result, _public_events, _session  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s01-pchild-") as td:
            root = Path(td)
            out_root = root / "suites"
            sdir = out_root / "s-pchild"
            ws = root / "ws" / "auto-topup"
            outside_file = root / "external-secret.md"
            outside_file.write_text("SECRET", encoding="utf-8")
            ws.mkdir(parents=True)
            (ws / "doc/features/AR90006/AR").mkdir(parents=True)
            rdir = sdir / "cases" / "auto-topup" / "run-1"
            rdir.mkdir(parents=True)

            parent_sid = "parent-sess-01"
            child_sid = "child-sess-02"
            # 父会话先有 1 条截断外部读取 (pending_host_check)
            parent_events = _public_events("dsh", [("run-1", [
                _dsh_call("pc-1", "read", file_path=str(root / "tmp-parent.txt")),
                {**_dsh_result("pc-1", "truncated"), "truncated": True},
            ])])
            for e in parent_events:
                e["session_id"] = parent_sid
            events_path = rdir / "events.jsonl"
            events_path.write_text("\n".join(json.dumps(e) for e in parent_events) + "\n", encoding="utf-8")
            _session(rdir / "native-sessions" / parent_sid / "session.v4.jsonl.zstd", parent_sid, [], cwd=str(ws))
            # 先写只含父会话的测量事实并登记 clear_pending
            initial_iso = measure_run.measure(events_path, run_dir=rdir)["isolation_boundary"]
            self.assertEqual(1, len(initial_iso["pending_host_check"]), initial_iso)

            rec_state = {
                "case": "auto-topup", "feature": "AR90006", "run_id": "run-1",
                "workspace": str(ws), "target": str(ws), "out_dir": str(rdir),
                "status": rmc.WAITING_STATUS, "awaiting_turn": 2, "awaiting_kind": "initial_checkpoint",
                "checkpoint_stage": "initial", "cli_session_id": parent_sid,
                "closure": {
                    "target_closed": True, "target_missing": [],
                    "product_status": {"state": "known", "unknown": False},
                    "product_work_remaining": {"has_remaining": False, "reasons": []},
                    "reading": {"state": "complete", "items": []},
                },
            }
            (rdir / "state.json").write_text(json.dumps(rec_state), encoding="utf-8")
            (sdir / "suite.json").write_text(json.dumps({
                "suite_id": "s-pchild", "bundle_root": str(sdir), "jobs": 1, "scheduler": {},
                "case_states": {
                    "auto-topup": {
                        **rec_state,
                        "isolation": initial_iso,
                    }
                },
                "events": [],
            }), encoding="utf-8")

            with mock.patch.dict(os.environ, {
                    rc.run_layout.RUN_BUNDLE_ENV: str(sdir),
                    rc.run_layout.BUNDLE_ALLOWED_ROOT_ENV: str(out_root)}), \
                    mock.patch.object(rmc, "OUT_ROOT", out_root), \
                    mock.patch.object(rmc, "SUITES_ROOT", out_root), \
                    mock.patch.object(rc, "OUT_ROOT", sdir), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                rc.run_layout.publish_latest(rmc.OUT_ROOT, "auto-topup", "run-1", rmc.WAITING_STATUS)
                # 1) 宿主对父会话 pc-1 登记 clear_pending
                self.assertEqual(0, rmc.command_resolve_isolation(
                    "s-pchild", "auto-topup", "clear_pending", "父会话临时路径已核清",
                ))
                # 2) 之后子会话发生 confirmed_access (pwsh Get-Content 读取仓外文件) ->
                #    parent clear_pending 绝不掩盖子会话隔离污染！
                _session(
                    rdir / "native-sessions" / parent_sid / "session.v4.jsonl.zstd",
                    parent_sid,
                    [
                        {"type": "subagent/catalog", "time": 50, "data": {"childId": child_sid, "label": "helper"}},
                        {"type": "tool/call", "time": 100, "data": {
                            "callId": "d-child", "name": "subagent",
                            "arguments": json.dumps({"name": "helper", "description": "child", "prompt": "check"})}},
                        {"type": "tool/result", "time": 110, "data": {
                            "message": {"toolCallId": "d-child", "content": [{"type": "text", "text": "started helper"}]}}},
                    ],
                    cwd=str(ws),
                )
                _session(
                    rdir / "native-sessions" / parent_sid / "children" / child_sid / "session.v4.jsonl.zstd",
                    child_sid,
                    [
                        {"type": "tool/call", "time": 200, "data": {
                            "callId": "cc-1", "name": "pwsh",
                            "arguments": json.dumps({"command": f"Get-Content '{outside_file}'"})}},
                        {"type": "tool/result", "time": 210, "data": {
                            "message": {"toolCallId": "cc-1", "isError": False, "content": [{"type": "text", "text": "SECRET"}]}}},
                    ],
                    cwd=str(ws),
                    parent_session=parent_sid,
                )
                measured = measure_run.measure(events_path, run_dir=rdir)
                iso = measured["isolation_boundary"]
                self.assertTrue(iso["contaminated"], iso)
                self.assertFalse(measured["formal_scoring_allowed"])
                self.assertTrue(any(f.get("role") in ("child", "subagent") and f.get("access") == "confirmed_access"
                                    for f in iso["confirmed_findings"]), iso)
                # 3) poll 读取并派生 preserve_contaminated；checkpoint 阻塞（不洁不可入参）
                def _with_iso(rec):
                    rec["isolation"] = iso
                    return rec

                with mock.patch.object(rmc, "refresh_record", side_effect=_with_iso):
                    self.assertEqual(0, rmc.command_poll("s-pchild", 0, 4000))
                    suite_after_poll = rmc.load_suite("s-pchild")[1]
                    self.assertIn("preserve_contaminated", rmc.derive_case_action(suite_after_poll["case_states"]["auto-topup"]))
                    self.assertEqual(1, rmc.command_checkpoint("s-pchild", "auto-topup", "initial"))
                # 4) 终态后经 command_finalize 核对：子会话隔离污染阻断源码回流且保留 contaminated 证据
                demo_dir = root / "demo"
                (demo_dir / "02-Feature").mkdir(parents=True)
                (demo_dir / "02-Feature" / "App.ets").write_text("export const a = 1;\n", encoding="utf-8")
                (ws / "02-Feature").mkdir(parents=True)
                (ws / "02-Feature" / "App.ets").write_text("export const a = 2;\n", encoding="utf-8")
                baseline_p = sdir / "cases" / "auto-topup" / "workspace-baseline.json"
                rmc.write_json(baseline_p, rmc.snapshot_workspace_sources(demo_dir))
                auth_src = root / "src-auth.yaml"
                auth_src.write_text(yaml.safe_dump({
                    "suite_id": "s-pchild", "case": "auto-topup", "run_id": "run-1",
                    "allowed_paths": ["02-Feature/App.ets"],
                }, allow_unicode=True), encoding="utf-8")

                feat_dest = root / "features"
                feat_dest.mkdir(parents=True)
                rec_fin = {**rec_state, "status": "finished"}
                (rdir / "state.json").write_text(json.dumps(rec_fin), encoding="utf-8")
                _p, suite_fin = rmc.load_suite("s-pchild")
                suite_fin["workspace_retention"] = {"status": "retained"}
                suite_fin["output_retention"] = {"status": "retained"}
                suite_fin["case_states"]["auto-topup"].update(
                    status="finished", end_at="phase:coding", effective_end_at="phase:coding",
                    workspace_baseline=str(baseline_p), isolation=iso,
                )
                rmc.save_suite(sdir / "suite.json", suite_fin)

                def _refresh_fin(r):
                    r["status"] = "finished"
                    r["isolation"] = iso
                    return r

                with mock.patch.object(rmc, "DEMO_ROOT", demo_dir), \
                        mock.patch.object(rmc, "FEATURES_ROOT", feat_dest), \
                        mock.patch.object(rmc, "refresh_record", side_effect=_refresh_fin):
                    self.assertEqual(0, rmc.command_finalize(
                        "s-pchild", True, False, source_promotion_refs=[str(auth_src)],
                    ))
                suite_after_fin = rmc.load_suite("s-pchild")[1]
                fin_res = suite_after_fin["finalization"]["results"][0]
                self.assertEqual("blocked_contaminated", fin_res["source_promotion"]["status"], fin_res)
                self.assertTrue(suite_after_fin["case_states"]["auto-topup"]["isolation"]["contaminated"])
                self.assertEqual("export const a = 1;\n", (demo_dir / "02-Feature" / "App.ets").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
