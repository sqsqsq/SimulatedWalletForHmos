"""Tests for the multi-case coordinator's scheduling contract.

These tests do not start a provider CLI.  Formal behavior still belongs to
the existing per-case runner and its immutable run evidence.
"""
from __future__ import annotations

import hashlib
import json
import os
import unittest
import subprocess
import sys
import tempfile
import shutil
import time
from datetime import datetime
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_multi_case  # noqa: E402
import end_target  # noqa: E402

_SAVED_SUITE_ENV: dict[str, str | None] = {}
_SUITE_ENV_KEYS = ("STORY_RUN_CONTROL_ROOT", "STORY_RUN_BUNDLE_ROOT", "STORY_RUN_BUNDLE_ALLOWED_ROOT")


def setUpModule() -> None:
    _SAVED_SUITE_ENV.clear()
    for _k in _SUITE_ENV_KEYS:
        _SAVED_SUITE_ENV[_k] = os.environ.get(_k)


def tearDownModule() -> None:
    for _k, _v in _SAVED_SUITE_ENV.items():
        if _v is None:
            os.environ.pop(_k, None)
        else:
            os.environ[_k] = _v


if __name__ == "__main__":
    unittest.main()


class S10ControlSurfacePromptSegmentStopAndSourceGuard(unittest.TestCase):
    """2.0.8 S10：实问全文/去重/截断恢复、watch 不误唤醒已保全初段、
    正常与有据早停收工、逐案强停不伤兄弟案、检查点评审包先于 finalize 可测与作废联动，以及源码回灌三方保护。"""

    def test_conclude_gate_single_case_stop_and_checkpoint_review_bundle(self) -> None:
        import run_case as rc  # noqa: E402
        import measure_run  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "run-1"
            out_dir.mkdir()
            ws = root / "ws"
            (ws / "doc/features/AR90006").mkdir(parents=True)
            (ws / "doc/features/AR90006/story.md").write_text("# Story\n", encoding="utf-8")
            (out_dir / "events.jsonl").write_text(
                json.dumps({"timestamp": "2026-11-28T10:00:00Z", "type": "lifecycle", "content": "start"}) + "\n",
                encoding="utf-8",
            )
            (out_dir / "live.jsonl").write_text(
                json.dumps({"timestamp": "2026-11-28T10:00:00Z", "type": "cli_run_started", "turn": 1}) + "\n",
                encoding="utf-8",
            )
            (out_dir / "runlog.md").write_text("# log\n", encoding="utf-8")
            state = {
                "run_id": "run-1", "case": "auto-topup", "feature": "AR90006",
                "pid": os.getpid(),
                "status": "awaiting_reply", "awaiting_kind": "initial_checkpoint",
                "awaiting_turn": 4, "awaiting_next_segment": True,
                "cli_session_id": "sess-1", "workspace": str(ws), "target": str(ws),
                "closure": {"target_closed": False, "target_missing": ["plan.md 缺失"]},
            }
            (out_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

            # 1) 未闭环时正常 conclude 拒绝；提供可读 --early-end-ref 才允许
            case_cfg = {"id": "auto-topup", "feature": "AR90006"}
            with mock.patch.object(rc, "_load_case", return_value=(case_cfg, out_dir, "AR90006")), \
                    mock.patch("builtins.print"):
                self.assertEqual(1, rc.cmd_conclude("auto-topup", "模型自称完成"))
                self.assertFalse((out_dir / rc.CONCLUDE_FILE).exists())

                ref = root / "early-auth.json"
                ref.write_text(json.dumps({
                    "stop_kind": "user_early_stop",
                    "suite_id": "standalone",
                    "case_id": "auto-topup",
                    "segment": "initial",
                    "message": "用户明确授权本案提前收尾",
                    "timestamp": "2026-12-15T10:00:00Z",
                    "source": "user_chat_export",
                }, ensure_ascii=False), encoding="utf-8")
                self.assertEqual(0, rc.cmd_conclude("auto-topup", "用户授权提前结束",
                                                    run_id="run-1", early_end_ref=str(ref)))
                self.assertTrue((out_dir / rc.CONCLUDE_FILE).exists())
                saved = json.loads((out_dir / rc.CONCLUDE_FILE).read_text(encoding="utf-8"))
                self.assertEqual(str(ref.resolve()), saved["early_end_ref"]["path"])

            # 2) 初段待续且已授权 update（authorize_update=True）时，即使 target_closed=True，
            #    正常 conclude、observation_stop 与 user_early_stop 均拒绝；仅 abort_update + 匹配原件可解除保活
            (out_dir / rc.CONCLUDE_FILE).unlink()
            state_closed_init = {
                **state,
                "authorize_update": True,
                "closure": {
                    "target_closed": True, "target_missing": [],
                    "product_status": {"state": "known", "unknown": False},
                    "product_work_remaining": {"has_remaining": False, "known": True, "unknown": False, "reasons": []},
                },
            }
            (out_dir / "state.json").write_text(json.dumps(state_closed_init, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(rc, "_load_case", return_value=(case_cfg, out_dir, "AR90006")), \
                    mock.patch("builtins.print"):
                self.assertEqual(1, rc.cmd_conclude("auto-topup", "想直接结束", run_id="run-1"))
                self.assertEqual(1, rc.cmd_conclude("auto-topup", "user_early_stop 尝试", run_id="run-1",
                                                    early_end_ref=str(ref), stop_kind="user_early_stop"))
                abort_ref = root / "abort-update.json"
                abort_ref.write_text(json.dumps({
                    "stop_kind": "abort_update",
                    "suite_id": "standalone",
                    "case_id": "auto-topup",
                    "segment": "initial",
                    "message": "宿主明确放弃已授权续更",
                    "timestamp": "2026-12-15T10:05:00Z",
                    "source": "user_chat_export",
                }, ensure_ascii=False), encoding="utf-8")
                self.assertEqual(0, rc.cmd_conclude("auto-topup", "宿主取消续更", run_id="run-1",
                                                    early_end_ref=str(abort_ref), stop_kind="abort_update"))
                (out_dir / rc.CONCLUDE_FILE).unlink(missing_ok=True)
            (out_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

            # 3) cmd_checkpoint 固定 initial.review/ 供 measure_run 在 finalize 前直接只读评测，reply 后连同 .review 一并作废
            with mock.patch.object(rc, "_load_case", return_value=(case_cfg, out_dir, "AR90006")), \
                    mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "TARGET", ws), \
                    mock.patch.object(rc, "_freeze_dependencies",
                                      return_value={"ok": True, "status": "complete", "manifest_sha256": "abc", "path": str(out_dir / "checkpoints/initial.dependencies")}), \
                    mock.patch("builtins.print") as printed:
                (out_dir / "checkpoints/initial.dependencies").mkdir(parents=True, exist_ok=True)
                self.assertEqual(0, rc.cmd_checkpoint("auto-topup", "initial"))
                cp_out = json.loads(printed.call_args.args[0])
                rev_dir = Path(cp_out["review_path"])
                self.assertTrue((rev_dir / "manifest.json").is_file())
                measured = measure_run.measure(rev_dir / "events.jsonl", run_dir=rev_dir)
                self.assertIn("isolation_boundary", measured)

            with mock.patch.object(rc, "_load_case", return_value=(case_cfg, out_dir, "AR90006")), \
                    mock.patch("builtins.print"):
                self.assertEqual(0, rc.cmd_reply("auto-topup", "执行送审", run_id="run-1", turn="4"))
                self.assertFalse((out_dir / "checkpoints/initial.review").exists(), "送审回话后旧评审包须一并迁往 superseded")
                self.assertTrue(any(p.name.endswith(".review") and ".superseded-" in p.name
                                    for p in (out_dir / "checkpoints").iterdir()))

            # 4) 逐案强停：仅停 car-key-sharing，不碰 auto-topup；错 run-id 拒绝且不杀进程
            suite_dir = root / "suites" / "s-stop"
            suite_dir.mkdir(parents=True)
            suite_data = {
                "suite_id": "s-stop", "status": "running", "bundle_root": str(suite_dir), "events": [],
                "case_states": {
                    "auto-topup": {"case": "auto-topup", "feature": "AR90006", "run_id": "r-auto", "status": "running"},
                    "car-key-sharing": {"case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "r-car", "status": "running"},
                },
            }
            run_multi_case.save_suite(suite_dir / "suite.json", suite_data)
            stop_ref = root / "stop-car.json"
            stop_ref.write_text(json.dumps({
                "stop_kind": "user_early_stop",
                "suite_id": "s-stop",
                "case_id": "car-key-sharing",
                "segment": "initial",
                "message": "用户授权仅强停 car-key-sharing",
                "timestamp": "2026-12-15T10:10:00Z",
                "source": "user_chat_export",
            }, ensure_ascii=False), encoding="utf-8")
            invoked: list[tuple[str, tuple[str, ...]]] = []

            def fake_invoke(cid: str, *args: str, suite=None):
                invoked.append((cid, args))
                suite["case_states"][cid]["status"] = "stopped"
                return 0, {"ok": True, "status": "stopped"}, "", ""

            with mock.patch.dict(os.environ, {}, clear=False), \
                    mock.patch.object(run_multi_case, "SUITES_ROOT", root / "suites"), \
                    mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(run_multi_case, "invoke_case", side_effect=fake_invoke), \
                    mock.patch("builtins.print"):
                # 错 run-id 被拒且零调用
                self.assertEqual(1, run_multi_case.command_stop(
                    "s-stop", False, case_id="car-key-sharing", run_id="wrong-run", early_end_ref=str(stop_ref)))
                self.assertEqual([], invoked)
                # 正确 run-id 仅停 car，auto 保持 running
                self.assertEqual(0, run_multi_case.command_stop(
                    "s-stop", False, case_id="car-key-sharing", run_id="r-car", early_end_ref=str(stop_ref)))
                self.assertEqual(["car-key-sharing"], [c for c, _ in invoked])
                after = run_multi_case.read_json(suite_dir / "suite.json")
                self.assertEqual("running", after["case_states"]["auto-topup"]["status"])
                self.assertEqual("stopped", after["case_states"]["car-key-sharing"]["status"])


class S33ReworkFullChainTests(unittest.TestCase):
    """S33（04 批第六次独立评审 R1 物理归属定向返修）：
    校验检查点三组目录（正文/依赖/评审）的物理归属（拒绝 Windows mklink /J 目录联接或符号链接重定向到 suite 外同字节副本），
    并分别在 measure_run.measure、run_multi_case.command_promote_checkpoint、run_case.cmd_resume_update 与历史现场清理预检
    四处真实消费者对比正常目录与单点目录联接反例。
    """

    @staticmethod
    def _make_junction(link_path: Path, target_path: Path) -> None:
        if os.name == "nt":
            p = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_path), str(target_path)],
                               capture_output=True, text=True, check=False)
            assert p.returncode == 0, f"mklink /J failed: {p.stdout} {p.stderr}"
        else:
            os.symlink(target_path, link_path, target_is_directory=True)

    @staticmethod
    def _remove_link(link_path: Path) -> None:
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "rmdir", str(link_path)], capture_output=True, check=False)
        else:
            link_path.unlink(missing_ok=True)

    @staticmethod
    def _build_complete_suite_checkpoint(root: Path, *, with_dsh_missing: bool = False) -> dict:
        import run_case as rc
        suite_id = "suite-s33"
        suite_dir = root / "suites" / suite_id
        case_id = "car-key-sharing"
        feature = "ISSUE-206"
        run_id = "run-g6-s33"
        run_dir = suite_dir / "cases" / case_id / run_id
        cp_dir = run_dir / "checkpoints"
        tree_d = cp_dir / "initial"
        dep_d = cp_dir / "initial.dependencies"
        rev_d = cp_dir / "initial.review"
        tree_d.mkdir(parents=True, exist_ok=True)
        dep_d.mkdir(parents=True, exist_ok=True)
        rev_d.mkdir(parents=True, exist_ok=True)

        (tree_d / "AR").mkdir(parents=True, exist_ok=True)
        (tree_d / "AR" / "story.md").write_text("# S33 CarKey Story\n", encoding="utf-8")
        tdig = rc._tree_digest(tree_d)

        (dep_d / "project").mkdir(parents=True, exist_ok=True)
        (dep_d / "project" / "CardPack.ets").write_text("export class CardPack {}\n", encoding="utf-8")
        dep_sha = hashlib.sha256((dep_d / "project" / "CardPack.ets").read_bytes()).hexdigest()
        dep_manifest = {
            "status": "complete",
            "tree_digest": tdig,
            "dependencies": [{"path": "project/CardPack.ets", "copy": "project/CardPack.ets", "status": "ok", "actual_sha256": dep_sha}],
        }
        dep_m_bytes = (json.dumps(dep_manifest, sort_keys=True) + "\n").encode("utf-8")
        (dep_d / "manifest.json").write_bytes(dep_m_bytes)
        dep_m_sha = hashlib.sha256(dep_m_bytes).hexdigest()

        # 完整已签评审包（支持完整可回流/续跑对照，以及复现 G6 既有 DSH 欠件对照）
        ev_text = '{"seq":1,"type":"text","timestamp":"2026-11-30T01:00:00Z","content":"ok"}\n'
        (rev_d / "events.jsonl").write_text(ev_text, encoding="utf-8")
        (rev_d / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
        (rev_d / "runlog.md").write_text("# log\n", encoding="utf-8")
        st_rev = {
            "case": case_id, "run_id": run_id, "run_dir": str(run_dir),
            "status": "awaiting_reply", "awaiting_kind": "initial_checkpoint",
            "after_initial": "update", "checkpoint_stage": "initial",
            "lease_expires_epoch": 9999999999,
        }
        (rev_d / "state.json").write_text(json.dumps(st_rev), encoding="utf-8")
        (run_dir / "state.json").write_text(json.dumps(st_rev), encoding="utf-8")
        rev_files: dict[str, str] = {}
        for fn in ("events.jsonl", "live.jsonl", "runlog.md", "state.json"):
            b = (rev_d / fn).read_bytes()
            rev_files[fn] = hashlib.sha256(b).hexdigest()
        missing_items = ([{"kind": "native_capture_manifest_error", "path": "native-capture-error.json", "reason": "disk_full"}]
                         if with_dsh_missing else [])
        rev_manifest = {
            "schema_version": 1, "case": case_id, "point": "initial", "feature": feature,
            "tree_digest": tdig, "dependencies_manifest_sha256": dep_m_sha,
            "files": rev_files, "missing_items": missing_items,
        }
        rev_m_bytes = (json.dumps(rev_manifest, sort_keys=True) + "\n").encode("utf-8")
        (rev_d / "manifest.json").write_bytes(rev_m_bytes)
        rev_m_sha = hashlib.sha256(rev_m_bytes).hexdigest()

        suite_doc = {
            "suite_id": suite_id,
            "bundle_root": str(suite_dir),
            "events": [],
            "case_states": {
                case_id: {
                    "case": case_id, "feature": feature, "run_id": run_id, "out_dir": str(run_dir),
                    "checkpoints": {
                        "initial": {
                            "path": str(tree_d), "digest": tdig,
                            "dependencies": {"path": str(dep_d), "manifest_sha256": dep_m_sha},
                            "review": {"path": str(rev_d), "manifest_sha256": rev_m_sha},
                        }
                    },
                }
            },
        }
        (suite_dir / "suite.json").write_text(json.dumps(suite_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        return {
            "suite_id": suite_id, "suite_dir": suite_dir, "case_id": case_id, "feature": feature,
            "run_id": run_id, "run_dir": run_dir, "cp_dir": cp_dir,
            "tree_d": tree_d, "dep_d": dep_d, "rev_d": rev_d,
            "digests": {"tree_digest": tdig, "dep_manifest_sha256": dep_m_sha, "rev_manifest_sha256": rev_m_sha},
        }

    def test_s33_r1_junction_redirect_rejected_across_measure_promote_and_resume_for_all_three_dirs(self) -> None:
        import contextlib
        import io
        import measure_run
        import run_case as rc
        import run_multi_case as rmc

        # 1) 复现评审 G6（自带 DSH 欠件）：正常目录 checkpoint_integrity.ok=True；改 initial.dependencies 为根外目录联接 → checkpoint_integrity.ok=False！
        with tempfile.TemporaryDirectory(prefix="s33-g6-") as td:
            root = Path(td)
            g6 = self._build_complete_suite_checkpoint(root, with_dsh_missing=True)
            m_norm = measure_run.measure(g6["rev_d"] / "events.jsonl", run_dir=g6["rev_d"])
            self.assertTrue(m_norm["checkpoint_integrity"]["ok"], m_norm["checkpoint_integrity"])
            self.assertFalse(m_norm["formal_scoring_allowed"], "G6 自身有 DSH 欠件，整体 formal 应为 False")

            outside_dep = root / "outside-g6-deps"
            shutil.move(str(g6["dep_d"]), str(outside_dep))
            self._make_junction(g6["dep_d"], outside_dep)
            try:
                m_junc = measure_run.measure(g6["rev_d"] / "events.jsonl", run_dir=g6["rev_d"])
                self.assertFalse(m_junc["checkpoint_integrity"]["ok"], f"根外联接必须让 checkpoint_integrity.ok=False：{m_junc['checkpoint_integrity']}")
                self.assertTrue(any("依赖包" in e for e in m_junc["checkpoint_integrity"]["errors"]), m_junc["checkpoint_integrity"]["errors"])
                self.assertFalse(m_junc["formal_scoring_allowed"])
            finally:
                self._remove_link(g6["dep_d"])

        # 2) 材料齐全的完整对照：逐次仅把 正文 / 依赖 / 评审 之一换成根外目录联接，三处真实消费者全部对照正反！
        for comp_key, comp_label, dir_key in (
            ("tree", "固定正文快照", "tree_d"),
            ("dependencies", "依赖包", "dep_d"),
            ("review", "评审包", "rev_d"),
        ):
            with self.subTest(component=comp_key), tempfile.TemporaryDirectory(prefix=f"s33-{comp_key}-") as td:
                root = Path(td)
                ctx = self._build_complete_suite_checkpoint(root, with_dsh_missing=False)
                promo_root = root / "promoted-features"
                promo_root.mkdir()
                ws_dir = root / "ws"
                ws_dir.mkdir()

                # (A) 正常对照：measure.checkpoint_integrity.ok=True、promote 成功、resume 成功
                m_ok = measure_run.measure(ctx["rev_d"] / "events.jsonl", run_dir=ctx["rev_d"])
                self.assertTrue(m_ok["checkpoint_integrity"]["ok"], m_ok["checkpoint_integrity"])
                self.assertTrue(m_ok["formal_scoring_allowed"], m_ok)

                # 先测试联接反例（不污染 promo_root 与 RESUME_FILE）
                target_d: Path = ctx[dir_key]
                outside = root / f"outside-{comp_key}"
                shutil.move(str(target_d), str(outside))
                self._make_junction(target_d, outside)
                try:
                    # 消费者 1（合并 S33/S36 同一夹具）：measure_run.measure 在首读 events.jsonl / _native_sessions 之前即拦截并拒绝评分
                    with mock.patch.object(measure_run, "_iter_events", side_effect=AssertionError("组件联接失败前绝不得读 events.jsonl")) as m_ev, \
                            mock.patch.object(measure_run, "_native_sessions", side_effect=AssertionError("组件联接失败前绝不得读原生会话")) as m_ses:
                        m_bad = measure_run.measure(ctx["rev_d"] / "events.jsonl", run_dir=ctx["rev_d"])
                    self.assertFalse(m_bad["checkpoint_integrity"]["ok"], (comp_key, m_bad["checkpoint_integrity"]))
                    self.assertTrue(any(comp_label in e for e in m_bad["checkpoint_integrity"]["errors"]),
                                    (comp_key, m_bad["checkpoint_integrity"]["errors"]))
                    self.assertFalse(m_bad["formal_scoring_allowed"])
                    self.assertTrue(m_bad.get("aborted_before_first_read"), (comp_key, m_bad))
                    self.assertEqual(0, m_ev.call_count)
                    self.assertEqual(0, m_ses.call_count)

                    # 消费者 2：run_multi_case.command_promote_checkpoint 拒绝，目标树零写入、suite 无 promotions
                    suite_before = (ctx["suite_dir"] / "suite.json").read_text(encoding="utf-8")
                    with mock.patch.object(rmc, "OUT_ROOT", root / "suites"), \
                            mock.patch.object(rmc, "SUITES_ROOT", root / "suites"), \
                            mock.patch.object(rmc, "FEATURES_ROOT", promo_root), \
                            mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r):
                        with self.assertRaises(SystemExit) as cm_p:
                            rmc.command_promote_checkpoint(ctx["suite_id"], ctx["case_id"], "initial")
                        self.assertIn(comp_label, str(cm_p.exception))
                    self.assertEqual([], list(promo_root.iterdir()), "联接拒绝回流后目标树必须零写入")
                    self.assertEqual(suite_before, (ctx["suite_dir"] / "suite.json").read_text(encoding="utf-8"))

                    # 消费者 3：run_case.cmd_resume_update 拒绝，RESUME_FILE 零写入
                    buf = io.StringIO()
                    with mock.patch.object(rc, "_load_case", return_value=({"feature": ctx["feature"], "update_request": "/story update"}, ctx["run_dir"], ctx["feature"])), \
                            mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _o, s: s), \
                            mock.patch.object(rc, "deliver_update_inputs", return_value=[]), \
                            contextlib.redirect_stdout(buf):
                        rc_res = rc.cmd_resume_update(ctx["case_id"], "/story update ISSUE-206", authorize_update=True)
                    self.assertEqual(1, rc_res, buf.getvalue())
                    self.assertIn(comp_label, buf.getvalue())
                    self.assertFalse((ctx["run_dir"] / rc.RESUME_FILE).exists(), "联接拒绝续跑后不得写入恢复队列")
                finally:
                    self._remove_link(target_d)
                    shutil.move(str(outside), str(target_d))

                # (B) 恢复普通物理目录后：promote 与 resume 均通过！
                with mock.patch.object(rmc, "OUT_ROOT", root / "suites"), \
                        mock.patch.object(rmc, "SUITES_ROOT", root / "suites"), \
                        mock.patch.object(rmc, "FEATURES_ROOT", promo_root), \
                        mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r):
                    pb = io.StringIO()
                    with contextlib.redirect_stdout(pb):
                        pr_rc = rmc.command_promote_checkpoint(ctx["suite_id"], ctx["case_id"], "initial")
                    self.assertEqual(0, pr_rc, pb.getvalue())
                self.assertTrue((promo_root / ctx["feature"] / "AR" / "story.md").is_file())

                buf_ok = io.StringIO()
                with mock.patch.object(rc, "_load_case", return_value=({"feature": ctx["feature"], "update_request": "/story update"}, ctx["run_dir"], ctx["feature"])), \
                        mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _o, s: s), \
                        mock.patch.object(rc, "deliver_update_inputs", return_value=[]), \
                        contextlib.redirect_stdout(buf_ok):
                    res_ok = rc.cmd_resume_update(ctx["case_id"], "/story update ISSUE-206", authorize_update=True)
                self.assertEqual(0, res_ok, buf_ok.getvalue())
                self.assertTrue((ctx["run_dir"] / rc.RESUME_FILE).is_file())

        # 4) 同一越界链接交给真实清理入口：预检门拒绝且指向的他处保持
        with tempfile.TemporaryDirectory(prefix="s33-cleanup-") as td:
            root = Path(td)
            outside, sw, new_output = root / "elsewhere", root / "temp/sw-story", root / "output/story/story-suite-new"
            outside.mkdir(parents=True)
            sw.mkdir(parents=True)
            new_output.mkdir(parents=True)
            (outside / "keep.txt").write_text("keep", encoding="utf-8")
            self._make_junction(sw / "linked", outside)
            try:
                with mock.patch.object(rmc, "OUT_ROOT", root / "output/story"), \
                        mock.patch.object(tempfile, "gettempdir", return_value=str(root / "temp")), \
                        mock.patch.object(rmc, "_process_inventory", return_value=(True, [], None)), \
                        self.assertRaises(SystemExit):
                    rmc.cleanup_previous_test_runs(new_output, "story-suite-new")
                report = rmc.read_json(new_output / "previous-run-cleanup.json", {})
                self.assertEqual("blocked_path_boundary", report["targets"][0]["status"])
                self.assertEqual("keep", (outside / "keep.txt").read_text(encoding="utf-8"))
            finally:
                self._remove_link(sw / "linked")


class S36PreReadOwnershipGateTests(unittest.TestCase):
    """S36（04 批第七次评审返修）：首读前确认检查点物理归属，根链/组件归属失败时零后续组件访问、零事件/会话首读、零回流、零投料。"""

    def test_s36_measure_and_bundle_abort_before_first_read_on_root_chain_and_component_junctions(self) -> None:
        import contextlib
        import io
        import measure_run
        import run_case as rc
        import run_multi_case as rmc

        # 1) 根链（run_dir 与 checkpoints）目录联接：verify_checkpoint_bundle 当场终止，零读 suite.json / tree / dep / rev；
        #    measure_run.measure 零调用 _iter_events / _native_sessions；promote 零调用 _promote_tree；resume 零调用 deliver_update_inputs！
        for chain_target in ("checkpoints", "run_dir"):
            with self.subTest(chain_target=chain_target), tempfile.TemporaryDirectory(prefix=f"s36-chain-{chain_target}-") as td:
                root = Path(td)
                ctx = S33ReworkFullChainTests._build_complete_suite_checkpoint(root, with_dsh_missing=False)
                promo_root = root / "promoted"
                promo_root.mkdir()
                link_path = ctx["cp_dir"] if chain_target == "checkpoints" else ctx["run_dir"]
                outside = root / f"outside-{chain_target}"
                shutil.move(str(link_path), str(outside))
                S33ReworkFullChainTests._make_junction(link_path, outside)
                try:
                    # 1a) verify_checkpoint_bundle 根链失败立即返回：不调用 _discover_suite_record_for_checkpoints / _tree_digest / _verify_signed_review_dir
                    with mock.patch.object(rc, "_discover_suite_record_for_checkpoints", side_effect=AssertionError("根链失败后绝不得读 suite.json")) as m_disc, \
                            mock.patch.object(rc, "_tree_digest", side_effect=AssertionError("根链失败后绝不得读正文树")) as m_tree, \
                            mock.patch.object(rc, "_verify_signed_review_dir", side_effect=AssertionError("根链失败后绝不得读评审包")) as m_rev:
                        chk = rc.verify_checkpoint_bundle(ctx["cp_dir"], "initial")
                    self.assertFalse(chk["ok"], chk)
                    self.assertFalse(chk["formal_scoring_allowed"], chk)
                    self.assertTrue(chk["errors"], chk)
                    self.assertEqual(0, m_disc.call_count)
                    self.assertEqual(0, m_tree.call_count)
                    self.assertEqual(0, m_rev.call_count)

                    # 1b) measure_run.measure 公开入口：物理归属失败时绝不打开 events.jsonl 或 _native_sessions！
                    with mock.patch.object(measure_run, "_iter_events", side_effect=AssertionError("归属失败前绝不得读 events.jsonl")) as m_ev, \
                            mock.patch.object(measure_run, "_native_sessions", side_effect=AssertionError("归属失败前绝不得读原生会话")) as m_ses:
                        m_res = measure_run.measure(ctx["rev_d"] / "events.jsonl", run_dir=ctx["rev_d"])
                    self.assertFalse(m_res["checkpoint_integrity"]["ok"])
                    self.assertFalse(m_res["formal_scoring_allowed"])
                    self.assertTrue(m_res.get("aborted_before_first_read"))
                    self.assertEqual(0, m_res.get("events_read"))
                    self.assertEqual(0, m_ev.call_count)
                    self.assertEqual(0, m_ses.call_count)

                    # 1c) command_promote_checkpoint：零调用 _promote_tree、零写入 suite.json
                    suite_before = (ctx["suite_dir"] / "suite.json").read_text(encoding="utf-8")
                    with mock.patch.object(rmc, "OUT_ROOT", root / "suites"), \
                            mock.patch.object(rmc, "SUITES_ROOT", root / "suites"), \
                            mock.patch.object(rmc, "FEATURES_ROOT", promo_root), \
                            mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                            mock.patch.object(rmc, "_promote_tree", side_effect=AssertionError("归属失败绝不得调用 _promote_tree")) as m_pt:
                        with self.assertRaises(SystemExit):
                            rmc.command_promote_checkpoint(ctx["suite_id"], ctx["case_id"], "initial")
                    self.assertEqual(0, m_pt.call_count)
                    self.assertEqual([], list(promo_root.iterdir()))
                    self.assertEqual(suite_before, (ctx["suite_dir"] / "suite.json").read_text(encoding="utf-8"))

                    # 1d) cmd_resume_update：零调用 deliver_update_inputs、零写入 RESUME_FILE
                    buf = io.StringIO()
                    with mock.patch.object(rc, "_load_case", return_value=({"feature": ctx["feature"], "update_request": "/story update"}, ctx["run_dir"], ctx["feature"])), \
                            mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _o, s: s), \
                            mock.patch.object(rc, "deliver_update_inputs", side_effect=AssertionError("归属失败绝不得投料")) as m_del, \
                            contextlib.redirect_stdout(buf):
                        res_rc = rc.cmd_resume_update(ctx["case_id"], "/story update ISSUE-206", authorize_update=True)
                    self.assertEqual(1, res_rc, buf.getvalue())
                    self.assertEqual(0, m_del.call_count)
                    self.assertFalse((ctx["run_dir"] / rc.RESUME_FILE).exists())
                finally:
                    S33ReworkFullChainTests._remove_link(link_path)
                    shutil.move(str(outside), str(link_path))

        # 2) 三组件（initial / initial.dependencies / initial.review）单点联接首读前拦截已并入 S33ReworkFullChainTests 同夹具复用（S44 去重）

        # 3) 篡改 suite.json 的 bundle_root 指向外部同形镜像 → command_promote_checkpoint 拒绝，零调用 _promote_tree！
        with tempfile.TemporaryDirectory(prefix="s36-bundle-root-") as td:
            root = Path(td)
            ctx = S33ReworkFullChainTests._build_complete_suite_checkpoint(root, with_dsh_missing=False)
            decoy_suite = root / "decoy-suite"
            shutil.copytree(ctx["suite_dir"], decoy_suite)
            suite_file = ctx["suite_dir"] / "suite.json"
            s_doc = json.loads(suite_file.read_text(encoding="utf-8"))
            s_doc["bundle_root"] = str(decoy_suite)
            suite_file.write_text(json.dumps(s_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            promo_root = root / "promoted"
            promo_root.mkdir()
            with mock.patch.object(rmc, "OUT_ROOT", root / "suites"), \
                    mock.patch.object(rmc, "SUITES_ROOT", root / "suites"), \
                    mock.patch.object(rmc, "FEATURES_ROOT", promo_root), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "_promote_tree", side_effect=AssertionError("bundle_root 漂移绝不得回流")) as m_pt:
                with self.assertRaises(SystemExit) as cm:
                    rmc.command_promote_checkpoint(ctx["suite_id"], ctx["case_id"], "initial")
            self.assertIn("bundle_root", str(cm.exception))
            self.assertEqual(0, m_pt.call_count)

        # 4) 正常完整件 + G6 DSH 欠件对照：验证先验物理归属后正常回读 events、并严格区分 integrity.ok 与 formal_scoring_allowed！
        with tempfile.TemporaryDirectory(prefix="s36-normal-g6-") as td:
            root = Path(td)
            ctx_ok = S33ReworkFullChainTests._build_complete_suite_checkpoint(root / "ok", with_dsh_missing=False)
            call_order: list[str] = []
            orig_verify = rc.verify_checkpoint_bundle
            orig_iter = measure_run._iter_events

            def _tracked_verify(*a, **kw):
                call_order.append("verify_checkpoint_bundle")
                return orig_verify(*a, **kw)

            def _tracked_iter(*a, **kw):
                call_order.append("_iter_events")
                return orig_iter(*a, **kw)

            with mock.patch.object(rc, "verify_checkpoint_bundle", side_effect=_tracked_verify), \
                    mock.patch.object(measure_run, "_iter_events", side_effect=_tracked_iter):
                m_ok = measure_run.measure(ctx_ok["rev_d"] / "events.jsonl", run_dir=ctx_ok["rev_d"])
            self.assertEqual(["verify_checkpoint_bundle", "_iter_events"], call_order,
                             f"公开测量调用次序必须先 verify_checkpoint_bundle 后 _iter_events：{call_order}")
            self.assertTrue(m_ok["checkpoint_integrity"]["ok"])
            self.assertTrue(m_ok["formal_scoring_allowed"])
            self.assertEqual(1, m_ok["events"])

            ctx_g6 = S33ReworkFullChainTests._build_complete_suite_checkpoint(root / "g6", with_dsh_missing=True)
            m_g6 = measure_run.measure(ctx_g6["rev_d"] / "events.jsonl", run_dir=ctx_g6["rev_d"])
            self.assertTrue(m_g6["checkpoint_integrity"]["ok"], "G6 物理归属完整，integrity.ok 应为 True")
            self.assertFalse(m_g6["formal_scoring_allowed"], "G6 含 DSH 欠件，formal_scoring_allowed 应为 False")
            self.assertEqual(1, m_g6["events"])

class S07NeutralObservationAndUserChoiceTests(unittest.TestCase):
    """2.0.9 S07/S16：observation_end_at、同段实问实答与真实初始请求、production observe_target 透传与
    分段污染隔离（仅 update 污染保干净 initial）。"""

    def test_s16_update_only_contamination_preserves_clean_initial_checkpoint(self) -> None:
        import measure_run  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415
        with tempfile.TemporaryDirectory(prefix="s16-seg-iso-") as td:
            root = Path(td)
            ws = root / "ws"
            feat = "AR-SEG"
            (ws / f"doc/features/{feat}/AR/story-src").mkdir(parents=True)
            (ws / f"doc/features/{feat}/AR/story.md").write_text("# AR-SEG\n", encoding="utf-8")
            (ws / f"doc/features/{feat}/AR/story-src/source-index.json").write_text(
                json.dumps({"schema_version": "1.0", "sources": []}), encoding="utf-8")

            bundle = root / "suite-seg"
            run_dir = bundle / "cases/c1/run-seg"
            run_dir.mkdir(parents=True)
            (run_dir / "events.jsonl").write_text(
                json.dumps({"seq": 1, "type": "text", "timestamp": "2026-12-05T10:00:00Z", "content": "init"}) + "\n",
                encoding="utf-8",
            )
            (run_dir / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
            (run_dir / "runlog.md").write_text("# log\n", encoding="utf-8")
            sys_dir = root / "sys-seg"
            sys_dir.mkdir()
            (sys_dir / "req.json").write_text("{}", encoding="utf-8")
            st = {
                "case": "c1", "run_id": "run-seg", "cli": "opencode", "status": "awaiting_reply",
                "awaiting_turn": 2, "awaiting_kind": "initial_checkpoint", "checkpoint_stage": "initial",
                "workspace": str(ws), "requirement_system_dir": str(sys_dir), "lease_expires_epoch": 9999999999,
            }
            (run_dir / "state.json").write_text(json.dumps(st), encoding="utf-8")

            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "_load_case", return_value=({"feature": feat}, run_dir, feat)), \
                    mock.patch.object(rc, "_source_index", return_value=(None, None, "同根蓝图原生读取 missing")), \
                    mock.patch("builtins.print") as printed:
                self.assertEqual(0, rc.cmd_checkpoint("c1", "initial"))
            cp_out = json.loads(printed.call_args.args[0])
            record = {
                "case": "c1", "feature": feat, "run_id": "run-seg", "out_dir": str(run_dir),
                "checkpoints": {"initial": {
                    "path": cp_out["path"], "digest": cp_out["digest"], "run_id": "run-seg",
                    "dependencies": {"path": cp_out["dependencies_path"], "manifest_sha256": cp_out["dependencies_manifest_sha256"]},
                    "review": {"path": cp_out["review_path"], "manifest_sha256": cp_out["review_manifest_sha256"]},
                }},
                # 同 run 续更后仅 update 段被宿主确认为污染
                "host_isolation_resolution": {
                    "disposition": "confirmed_contaminated",
                    "formal_scoring_allowed": False,
                    "run_id": "run-seg",
                    "contaminated_segments": ["update"],
                },
            }
            run_multi_case.write_json(bundle / "suite.json", {
                "suite_id": "suite-seg", "bundle_root": str(bundle), "case_states": {"c1": record}, "events": [],
            })

            with mock.patch.object(rc, "REPO_ROOT", ws):
                chk_init = rc.verify_checkpoint_bundle(run_dir / "checkpoints", "initial", suite_record=record, require_suite_registration=True)
            self.assertTrue(chk_init["ok"], chk_init)
            self.assertTrue(chk_init["formal_scoring_allowed"], chk_init)
            self.assertIsNone(rc._initial_checkpoint_isolation_error(run_dir / "checkpoints", source_run_id="run-seg", suite_record=record))

            init_rev = run_dir / "checkpoints/initial.review"
            m_init = measure_run.measure(init_rev / "events.jsonl", run_dir=init_rev)
            self.assertFalse(m_init["isolation_boundary"]["contaminated"])
            self.assertTrue(m_init["formal_scoring_allowed"])

            # 若污染范围含 initial 或 whole，仍坚决拒绝
            for bad_segs in (["initial"], ["whole"], []):
                bad_rec = {**record, "host_isolation_resolution": {**record["host_isolation_resolution"], "contaminated_segments": bad_segs}}
                chk_bad = rc.verify_checkpoint_bundle(run_dir / "checkpoints", "initial", suite_record=bad_rec, require_suite_registration=True)
                self.assertFalse(chk_bad["ok"], f"segs={bad_segs} 应拒绝")
                self.assertIsNotNone(rc._initial_checkpoint_isolation_error(run_dir / "checkpoints", source_run_id="run-seg", suite_record=bad_rec))

    def test_s22_command_reply_delivery_decision_cli_reentry_and_closure_views(self) -> None:
        """S01/S22：真实 host reply CLI → 真实 case runner 子进程——
        真实业务立场回复落到指明的那一问且重入不重发/不覆盖、分段隔离；
        中性观察读产品 story-cli status --json / publish_state / product_work_remaining；
        strict observation_stop（必须静止+同窗checkpoint+target_closed+可读授权）vs 正常 conclude（须无剩余待办）vs early-end；
        系统类 update_inputs 前置条件拦截 story:local、放行已送审且远端一致，纯本地 update_inputs 免远端归档；
        三视图（closure_facts / control_payload / summary）与 gate_phase_ready('archived') 与 6+ 件签名防漏检。"""
        import hashlib  # noqa: PLC0415
        import io  # noqa: PLC0415
        import subprocess  # noqa: PLC0415
        import time  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415

        gate_prompt = "请确认自动扣款策略与单笔限额。"
        with tempfile.TemporaryDirectory(prefix="s22-cli-") as td:
            root = Path(td)
            out_root = root / "out"
            suite_id = "suite-s22"
            bundle = out_root / suite_id
            controls = bundle / "controls"
            auto, car = "auto-topup", "car-key-sharing"
            cases = {auto: {"feature": "AR90006", "run_id": "run-auto-01", "turn": 3},
                     car: {"feature": "ISSUE-206", "run_id": "run-car-01", "turn": 2}}
            suite = {"suite_id": suite_id, "bundle_root": str(bundle), "control_root": str(controls),
                     "workspace_root": str(root / "wsroot"), "jobs": 2, "scheduler": {},
                     "case_states": {}, "events": []}
            for case_id, info in cases.items():
                feature = info["feature"]
                ws = root / "wsroot" / case_id
                (ws / "doc" / "features" / feature / "AR" / "story-src").mkdir(parents=True)
                (ws / "doc" / "features" / feature / "AR" / "story.md").write_text(f"# {feature}\n", encoding="utf-8")
                (ws / "doc" / "features" / feature / "AR" / "story-src" / "source-index.json").write_text(
                    json.dumps({"schema_version": "1.0", "sources": []}), encoding="utf-8")
                run_dir = bundle / "cases" / case_id / info["run_id"]
                with mock.patch.dict(os.environ, {
                        rc.run_layout.RUN_BUNDLE_ENV: str(bundle),
                        rc.run_layout.BUNDLE_ALLOWED_ROOT_ENV: str(out_root),
                        rc.run_layout.RUN_CONTROL_ENV: str(controls)}):
                    self.assertEqual(run_dir, rc.run_layout.create_run(rc.OUT_ROOT, case_id, info["run_id"])[0])
                (run_dir / "cli-runtime" / "cr-1").mkdir(parents=True)
                (run_dir / "cli-runtime" / "cr-1" / "request.json").write_text(
                    json.dumps({"cli": "dsh", "prompt": f"/story init {feature}", "session_id": None}),
                    encoding="utf-8")
                (run_dir / "cli-runtime" / "cr-1" / "run.json").write_text(
                    json.dumps({"created_at": "2026-12-11T10:00:00+00:00"}), encoding="utf-8")
                (run_dir / "events.jsonl").write_text(
                    json.dumps({"seq": 1, "type": "text", "timestamp": "2026-12-11T10:00:00Z",
                                "content": "gate"}) + "\n", encoding="utf-8")
                (run_dir / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
                (run_dir / "runlog.md").write_text("# log\n", encoding="utf-8")
                (run_dir / "state.json").write_text(json.dumps({
                    "case": case_id, "run_id": info["run_id"], "status": run_multi_case.WAITING_STATUS,
                    "awaiting_turn": info["turn"], "awaiting_kind": "clarify", "checkpoint_stage": "initial",
                    "awaiting_prompt": gate_prompt, "awaiting_prompt_complete": True,
                    "workspace": str(ws), "lease_expires_epoch": time.time() + 3600,
                }, ensure_ascii=False), encoding="utf-8")
                suite["case_states"][case_id] = {
                    "case": case_id, "feature": feature, "run_id": info["run_id"],
                    "status": run_multi_case.WAITING_STATUS, "workspace": str(ws), "out_dir": str(run_dir),
                    "after_initial": "update" if case_id == auto else None,
                    "end_at": "story:local" if case_id == auto else "phase:plan",
                    "effective_end_at": "story:local" if case_id == auto else "phase:plan",
                    "supplements": [], "interaction_script": [], "answered_steps": [],
                }
            run_multi_case.save_suite(bundle / "suite.json", suite)
            ws_auto = root / "wsroot" / auto
            ws_car = root / "wsroot" / car
            run_auto = bundle / "cases" / auto / cases[auto]["run_id"]
            run_car = bundle / "cases" / car / cases[car]["run_id"]
            reply_auto = run_auto / "reply.json"

            real_run = subprocess.run
            child_calls: list[dict] = []

            def _spy(cmd, *args, **kwargs):
                child_calls.append({"cmd": [str(part) for part in cmd], "cwd": kwargs.get("cwd")})
                return real_run(cmd, *args, **kwargs)

            def _cli(subcmd: str, *args: str) -> tuple[int, str]:
                with mock.patch.object(sys, "argv", ["run_multi_case.py", subcmd, *args]), \
                        mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                    code = run_multi_case.main()
                return code, out.getvalue()

            def _set_state(run_dir: Path, **changes) -> None:
                state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
                state.update(changes)
                (run_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

            def _closure(case_id: str, workspace: Path, run_dir: Path, segment: str = "initial") -> dict:
                with mock.patch.object(rc, "REPO_ROOT", workspace):
                    return rc.closure_facts(
                        cases[case_id]["feature"], "story",
                        run_multi_case.load_case_plan(case_id).end_at, None,
                        out_dir=run_dir,
                        state={"case": case_id, "run_id": cases[case_id]["run_id"], "checkpoint_stage": segment},
                        case_id=case_id)

            def _auto(*extra: str, turn: str = "3", text: str = "单笔限额 300 元") -> tuple[int, str]:
                return _cli("reply", "--suite-id", suite_id, "--case", auto, "--run-id", cases[auto]["run_id"],
                            "--turn", turn, "--text", text, *extra)

            with mock.patch.dict(os.environ, {
                    rc.run_layout.RUN_BUNDLE_ENV: str(bundle),
                    rc.run_layout.BUNDLE_ALLOWED_ROOT_ENV: str(out_root),
                    rc.run_layout.RUN_CONTROL_ENV: str(controls)}), \
                    mock.patch.object(run_multi_case, "OUT_ROOT", out_root), \
                    mock.patch.object(run_multi_case, "SUITES_ROOT", out_root), \
                    mock.patch.object(run_multi_case.subprocess, "run", side_effect=_spy):
                # 2) 真实业务回复：启动真实 run_case 子进程、落盘并记入 suite
                before = len(child_calls)
                code, out = _auto(text="按周期自动扣款，单笔限额 300 元")
                self.assertEqual(0, code, out)
                self.assertEqual(before + 1, len(child_calls))
                self.assertIn("reply", child_calls[-1]["cmd"])
                self.assertEqual(str(ws_auto.resolve()), child_calls[-1]["cwd"])
                self.assertEqual("按周期自动扣款，单笔限额 300 元",
                                 json.loads(reply_auto.read_text(encoding="utf-8"))["text"])

                # 3) 重入：同内容同轮次只读返回 already_sent=True，不重发；不同文本拒绝，不覆盖
                reply_bytes = reply_auto.read_bytes()
                before = len(child_calls)
                code, out = _auto(text="按周期自动扣款，单笔限额 300 元")
                self.assertEqual(0, code, out)
                self.assertTrue(json.loads(out)["already_sent"])
                code_diff, out_diff = _auto(text="改为单笔限额 500 元")
                self.assertEqual(1, code_diff, out_diff)
                self.assertIn("不覆盖", out_diff)
                self.assertEqual(before, len(child_calls), "重入与改答都不得重发")
                self.assertEqual(reply_bytes, reply_auto.read_bytes())

                # 4) 后续提问与 update 段隔离：无 host_delivery_decision 字段
                _set_state(run_auto, awaiting_turn=4, awaiting_kind="clarify",
                           awaiting_prompt="扣款失败后是否立即通知用户？")
                code, out = _auto(turn="4", text="扣款失败后短信与站内信同时提醒")
                self.assertEqual(0, code, out)
                _set_state(run_auto, awaiting_turn=6, awaiting_kind="clarify", checkpoint_stage="update",
                           awaiting_prompt="补充反馈中是否有新的限额要求？")
                code, out = _auto(turn="6", text="维持单笔 300 元限额不变")
                self.assertEqual(0, code, out)
                suite_now = run_multi_case.load_suite(suite_id)[1]
                init_ev = run_multi_case.segment_user_choice_evidence(suite_now, auto, run_id=cases[auto]["run_id"], segment="initial")
                upd_ev = run_multi_case.segment_user_choice_evidence(suite_now, auto, run_id=cases[auto]["run_id"], segment="update")
                self.assertEqual([3, 4], [int(row["turn"]) for row in init_ev["replies"]])
                self.assertEqual([6], [int(row["turn"]) for row in upd_ev["replies"]])
                self.assertNotIn("host_delivery_decision", init_ev)
                self.assertNotIn("host_delivery_decision", upd_ev)

                # 5) 真实中性观察：缺 story-cli status 时 product_status.unknown=True -> 即使 target_closed=True 也不算 product_all_work_finished
                fake_native = {
                    "blueprint": {"status": "ok", "admitted": True},
                    "units": [{
                        "change_unit_id": "cu-car",
                        "feature_id": cases[car]["feature"],
                        "design": {"verdict": "constructable", "issues": []},
                        "scope": {"status": "frozen"},
                        "phases": {
                            "spec": {"kind": "executed", "completion": {
                                "summary": "cu-car spec", "closure": True, "verdict": "PASS",
                            }},
                            "plan": {"kind": "executed", "completion": {
                                "summary": "cu-car plan", "closure": True, "verdict": "PASS",
                            }},
                        },
                    }],
                }
                sb_rel = "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
                with mock.patch.object(end_target, "story_delivery", return_value=(True, [])), \
                        mock.patch.object(end_target, "blueprint_of", return_value="bp-car"), \
                        mock.patch.object(end_target, "observe_native", return_value=fake_native):
                    with mock.patch.object(end_target, "story_product_status", return_value={
                        "state": "unknown", "unknown": True, "available": False, "error": "story_cli_not_found",
                    }):
                        obs_unk = end_target.observe(ws_car, "doc/features", cases[car]["feature"],
                                                     {"kind": "phase", "phase": "plan"}, case=None, story_build=sb_rel)
                        self.assertTrue(obs_unk["reached"])
                        self.assertTrue(obs_unk["unknown"])
                        self.assertTrue(obs_unk["product_work_remaining"]["unknown"])
                    with mock.patch.object(rc, "observe_target", return_value=obs_unk):
                        closure_unk = _closure(car, ws_car, run_car)
                        self.assertTrue(closure_unk["target_closed"])
                        self.assertTrue(closure_unk["unknown"])
                        ok_u, _, _ = rc._conclude_allowed(rc.read_state(run_car), closure_unk, out_dir=run_car, reason_text="normal")
                        self.assertFalse(ok_u)

                    # product_status 报告仍有待办（work_remaining=True）-> product_work_remaining.has_remaining=True，普通 conclude 拒收
                    with mock.patch.object(end_target, "story_product_status", return_value={
                        "state": "known", "unknown": False, "available": True,
                        "stage": "plan", "outcome": "wait", "work_remaining": {"has_remaining": True, "reasons": ["plan_pending"]},
                        "publish_state": None,
                    }):
                        obs_rem = end_target.observe(ws_car, "doc/features", cases[car]["feature"],
                                                     {"kind": "phase", "phase": "plan"}, case=None, story_build=sb_rel)
                        self.assertTrue(obs_rem["reached"])
                        self.assertFalse(obs_rem["unknown"])
                        self.assertTrue(obs_rem["product_work_remaining"]["has_remaining"])
                    with mock.patch.object(rc, "observe_target", return_value=obs_rem), \
                            mock.patch.object(rc, "reading_facts", return_value={"state": "complete", "items": []}):
                        closure_rem = _closure(car, ws_car, run_car)
                        self.assertTrue(closure_rem["target_closed"])
                        ok_r, _, _ = rc._conclude_allowed(rc.read_state(run_car), closure_rem, out_dir=run_car, reason_text="normal")
                        self.assertFalse(ok_r)

                # 6) observation_stop 严格同窗门：非静止 / 未达终点 / 无 checkpoint / 换轮或串改 / 缺 auth ref / 无编码前时序全部拒绝；全匹配时通过且保留待办与观测引证
                _set_state(run_car, awaiting_turn=2, awaiting_kind="initial_checkpoint", checkpoint_stage="initial",
                           status="awaiting_reply", awaiting_prompt="初段检查点就绪",
                           requested_start_phase="story", requested_end_at={"kind": "phase", "phase": "plan"},
                           closure=closure_rem)
                (run_car / "reply.json").unlink(missing_ok=True)
                (run_car / "resume.json").unlink(missing_ok=True)
                (run_car / "live.jsonl").write_text(
                    json.dumps({"type": "cli_run_started", "cli_run_id": "cr-car-2", "turn": 2}) + "\n",
                    encoding="utf-8",
                )
                (run_car / "events.jsonl").write_text(
                    json.dumps({"type": "phase_verdict", "run_id": "cr-car-2", "phase": "plan", "verdict": "PASS"}) + "\n"
                    + json.dumps({"type": "turn_end", "turn": 2}) + "\n",
                    encoding="utf-8",
                )
                auth_ref = root / "obs-stop-window.json"
                auth_ref.write_text(json.dumps({
                    "stop_kind": "observation_stop",
                    "suite_id": suite_id,
                    "case_id": car,
                    "segment": "initial",
                    "message": "批准 car-key-sharing 在 initial_checkpoint 停测。",
                    "timestamp": "2026-12-15T10:15:00Z",
                    "source": "user_chat_export",
                    "end_at": {"kind": "phase", "phase": "plan"},
                    "allow_beyond": False,
                }, ensure_ascii=False), encoding="utf-8")
                auth_sha = hashlib.sha256(auth_ref.read_bytes()).hexdigest()

                def fake_cp_and_conclude_invoke(cid, subcmd, *sub_args, suite=None):
                    buf = io.StringIO()
                    with mock.patch.object(rc, "_load_case", return_value=(
                        {"id": cid, "feature": cases[cid]["feature"],
                         "end_at": {"kind": "phase", "phase": "plan"} if cid == car else {"kind": "story", "delivery": "local"}},
                        bundle / "cases" / cid / cases[cid]["run_id"],
                        cases[cid]["feature"],
                    )), mock.patch("sys.stdout", buf):
                        if subcmd == "checkpoint":
                            pt = sub_args[sub_args.index("--point") + 1] if "--point" in sub_args else "initial"
                            c_rc = rc.cmd_checkpoint(cid, pt)
                        elif subcmd == "conclude":
                            reason_v = sub_args[sub_args.index("--reason") + 1]
                            rid_v = sub_args[sub_args.index("--run-id") + 1] if "--run-id" in sub_args else None
                            ref_v = sub_args[sub_args.index("--early-end-ref") + 1] if "--early-end-ref" in sub_args else ""
                            sk_v = sub_args[sub_args.index("--stop-kind") + 1] if "--stop-kind" in sub_args else ""
                            c_rc = rc.cmd_conclude(cid, reason_v, run_id=rid_v, early_end_ref=ref_v, stop_kind=sk_v)
                        else:
                            return 1, {"ok": False}, "", ""
                    txt = buf.getvalue()
                    return c_rc, (json.loads(txt) if txt.strip() else None), txt, ""

                with mock.patch.object(rc, "observe_target", return_value=obs_rem), \
                        mock.patch.object(rc, "REPO_ROOT", ws_car), \
                        mock.patch.object(rc, "_source_index", return_value=(None, None, "同根蓝图原生读取 missing")), \
                        mock.patch.object(rc, "reading_facts", return_value={"state": "complete", "items": []}), \
                        mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _o, s: s), \
                        mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                        mock.patch.object(run_multi_case, "invoke_case", side_effect=fake_cp_and_conclude_invoke), \
                        mock.patch.object(rc, "_load_case", return_value=(
                            {"id": car, "feature": cases[car]["feature"], "end_at": {"kind": "phase", "phase": "plan"}},
                            run_car, cases[car]["feature"])):
                    # 6a) 缺同窗 checkpoint -> observation_stop 拒绝
                    with mock.patch("builtins.print"):
                        self.assertEqual(1, rc.cmd_conclude(car, "observation_stop", run_id=cases[car]["run_id"],
                                                           early_end_ref=str(auth_ref)))
                    # 通过真实 run_multi_case.command_checkpoint 生成并向 suite.json 登记同窗 initial 检查点
                    with mock.patch("sys.stdout", new_callable=io.StringIO):
                        self.assertEqual(0, run_multi_case.command_checkpoint(suite_id, car, "initial"))
                    # 6b) 未授权（缺 --early-end-ref）-> 拒绝
                    with mock.patch("builtins.print"):
                        self.assertEqual(1, rc.cmd_conclude(car, "observation_stop", run_id=cases[car]["run_id"]))
                        # 6c) 存在待取 reply.json（有排队变更）-> 拒绝
                        (run_car / "reply.json").write_text('{"text":"x"}', encoding="utf-8")
                        self.assertEqual(1, rc.cmd_conclude(car, "observation_stop", run_id=cases[car]["run_id"],
                                                           early_end_ref=str(auth_ref)))
                        (run_car / "reply.json").unlink()
                        # 6d) 换轮后（turn=3 != checkpoint turn=2）-> 拒绝
                        _set_state(run_car, awaiting_turn=3)
                        self.assertEqual(1, rc.cmd_conclude(car, "observation_stop", run_id=cases[car]["run_id"],
                                                           early_end_ref=str(auth_ref)))
                        _set_state(run_car, awaiting_turn=2)
                        # 6e) 目标未到达（target_closed=False）-> 拒绝
                        obs_open = {**obs_rem, "reached": False, "missing": ["plan 未生成"]}
                        with mock.patch.object(rc, "observe_target", return_value=obs_open):
                            self.assertEqual(1, rc.cmd_conclude(car, "observation_stop", run_id=cases[car]["run_id"],
                                                               early_end_ref=str(auth_ref)))
                        # 6f) 工作中非静止（status="running"）-> 拒绝
                        _set_state(run_car, status="running")
                        self.assertEqual(1, rc.cmd_conclude(car, "observation_stop", run_id=cases[car]["run_id"],
                                                           early_end_ref=str(auth_ref)))
                        _set_state(run_car, status="awaiting_reply")

                # 6g) 同窗全部条件匹配 -> 经 rmc.command_conclude 成功，写 conclude.json + observations.jsonl 引证，且保留 product_work_remaining
                with mock.patch.object(rc, "observe_target", return_value=obs_rem), \
                        mock.patch.object(rc, "REPO_ROOT", ws_car), \
                        mock.patch.object(rc, "reading_facts", return_value={"state": "complete", "items": []}), \
                        mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _o, s: s), \
                        mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                        mock.patch.object(run_multi_case, "invoke_case", side_effect=fake_cp_and_conclude_invoke):
                    suite_tmp = run_multi_case.load_suite(suite_id)[1]
                    suite_tmp["case_states"][car]["closure"] = closure_rem
                    run_multi_case.save_suite(bundle / "suite.json", suite_tmp)
                    code_obs, out_obs = _cli("conclude", "--suite-id", suite_id, "--case", car,
                                             "--run-id", cases[car]["run_id"],
                                             "--reason", "observation_stop",
                                             "--early-end-ref", str(auth_ref))
                    self.assertEqual(0, code_obs, out_obs)
                    obs_payload = json.loads(out_obs)
                    self.assertTrue(obs_payload["observation_stop"])
                    self.assertEqual(auth_sha, obs_payload["early_end_ref"]["sha256"])
                    self.assertEqual("initial", obs_payload["checkpoint_point"])
                    self.assertTrue(obs_payload["product_work_remaining"]["has_remaining"])
                    suite_after_enq = run_multi_case.load_suite(suite_id)[1]
                    car_after_enq = suite_after_enq["case_states"][car]
                    self.assertIn("conclude_requested", car_after_enq)
                    self.assertNotIn("host_concluded", car_after_enq, "conclude 入队时不得提前写终态 host_concluded")
                    obs_rows = [json.loads(l) for l in (bundle / "cases" / car / "observations.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
                    hc = [r for r in obs_rows if r.get("kind") == "host_conclude"]
                    self.assertTrue(hc and hc[-1]["status"] == "requested" and hc[-1]["observation_stop"] and hc[-1]["early_end_ref"]["sha256"] == auth_sha, obs_rows)
                    # worker 消费并写入终态 concluded 后，真实 refresh_record 才把 host_concluded 同步进 suite record
                car_state_fin = {
                    **rc.read_state(run_car),
                    "status": "concluded_by_host",
                    "concluded": {"reason": "observation_stop", "stop_kind": "observation_stop", "turn": 2, "segment": "initial"},
                }
                (run_car / "state.json").write_text(json.dumps(car_state_fin, ensure_ascii=False), encoding="utf-8")
                with mock.patch.dict(os.environ, {rc.run_layout.RUN_BUNDLE_ENV: str(bundle)}):
                    refreshed_rec = run_multi_case.refresh_record(dict(car_after_enq))
                self.assertEqual("concluded_by_host", refreshed_rec["status"])
                self.assertEqual("observation_stop", refreshed_rec["host_concluded"]["stop_kind"])
                _set_state(run_car, status="awaiting_reply", concluded=None)
                (run_car / rc.CONCLUDE_FILE).unlink(missing_ok=True)

                # 6h) 正常 conclude（work_remaining=False + reading complete）放行；若 reading=pending 仍拒收
                obs_done = {
                    **obs_rem,
                    "product_work_remaining": {"known": True, "unknown": False, "has_remaining": False, "reasons": []},
                }
                with mock.patch.object(rc, "observe_target", return_value=obs_done), \
                        mock.patch.object(rc, "REPO_ROOT", ws_car), \
                        mock.patch.object(rc, "_load_case", return_value=(
                            {"id": car, "feature": cases[car]["feature"], "end_at": {"kind": "phase", "phase": "plan"}},
                            run_car, cases[car]["feature"])), \
                        mock.patch("builtins.print"):
                    with mock.patch.object(rc, "reading_facts", return_value={"state": "pending", "why": "draft figure unreviewed"}):
                        self.assertEqual(1, rc.cmd_conclude(car, "阅读未完尝试收工", run_id=cases[car]["run_id"]))
                    with mock.patch.object(rc, "reading_facts", return_value={"state": "complete", "items": []}):
                        self.assertEqual(0, rc.cmd_conclude(car, "全部核验通过", run_id=cases[car]["run_id"]))
                (run_car / rc.CONCLUDE_FILE).unlink(missing_ok=True)

                # 7) 系统类 update_inputs 前置条件 & gate_phase_ready('archived') 与远端冲突检测
                ok_pre, missing_pre, meta_pre = rc.check_update_preconditions(auto, cases[auto]["feature"], ws_auto, system_dir=root / "sys-missing")
                self.assertFalse(ok_pre)
                self.assertTrue(meta_pre["requires_submitted"])
                self.assertTrue(missing_pre)
                # 纯 local_material 更新即使无远端归档也放行
                ok_loc, _, meta_loc = rc.check_update_preconditions(
                    "local-case", "ISSUE-999", ws_car,
                    case={"id": "local-case", "update_inputs": [{"file": "note.md", "kind": "local_material"}]},
                )
                self.assertTrue(ok_loc)
                self.assertFalse(meta_loc["requires_submitted"])

                # 远端缺失 / publish_state 声称 submitted 但远端不同 -> mismatch
                req_sys = root / "sys-s22"
                story_bytes = (ws_auto / "doc/features/AR90006/AR/story.md").read_bytes()
                story_sha = hashlib.sha256(story_bytes).hexdigest()
                ar_src = ws_auto / "doc/features/AR90006/AR/story-src"
                (ar_src / "state.json").write_text(json.dumps({
                    "schema": 1,
                    "story": {"registered_at": "2026-12-14T10:00:00Z", "story_sha256": story_sha},
                    "publish_state": {"status": "submitted", "archive_id": "a1", "registered_story_sha256": story_sha},
                }), encoding="utf-8")
                (ar_src / "publish.json").write_text(json.dumps({
                    "schema": 1,
                    "archive": {"id": "a1", "completed_at": "2026-12-14T10:01:00Z", "registered_story_sha256": story_sha,
                                "items": {"AR-design.md": {"local_sha256": story_sha, "readback": {"sha256": story_sha}}}},
                }), encoding="utf-8")
                (ar_src / "fetched.json").write_text(json.dumps({"delivery_requirements": {"design_reference": False}}), encoding="utf-8")
                (ws_auto / "doc/features/AR90006/.backups/published").mkdir(parents=True, exist_ok=True)
                (ws_auto / "doc/features/AR90006/.backups/published/story.md").write_bytes(story_bytes)
                (req_sys / "AR90006").mkdir(parents=True, exist_ok=True)
                (req_sys / "AR90006/design.md").write_bytes(b"# stale remote copy\n")
                mismatch_errs = end_target.story_submitted(ws_auto, "doc/features", "AR90006", req_sys)
                self.assertTrue(any("mismatch" in e for e in mismatch_errs), mismatch_errs)
                self.assertFalse(run_multi_case.gate_phase_ready({
                    "feature": "AR90006", "workspace": str(ws_auto), "requirement_system_dir": str(req_sys),
                }, "archived"))
                (req_sys / "AR90006/design.md").write_bytes(story_bytes)
                self.assertEqual([], end_target.story_submitted(ws_auto, "doc/features", "AR90006", req_sys))
                self.assertTrue(run_multi_case.gate_phase_ready({
                    "feature": "AR90006", "workspace": str(ws_auto), "requirement_system_dir": str(req_sys),
                }, "archived"))

                # 8) 隔离签名无 [:5] 截断盲区：父清理 6 项后再加第 7 项（子会话），签名变化立即重新浮出
                items_6 = [{"role": "parent", "session_id": "p", "segment": "initial", "kind": "relative_escape",
                            "line": i, "call_id": f"c{i}", "resolved_path": f"/ext/f{i}", "access": "needs_review", "tool": "pwsh"}
                           for i in range(1, 7)]
                sig_6 = rc._pending_isolation_signature("run-iso-1", len(items_6), items_6)
                items_7 = items_6 + [{"role": "subagent", "session_id": "child-1", "segment": "initial", "kind": "directory_listing_escape",
                                      "line": 7, "call_id": "c7", "resolved_path": "/ext/dir7", "access": "needs_review", "tool": "pwsh"}]
                sig_7 = rc._pending_isolation_signature("run-iso-1", len(items_7), items_7)
                self.assertNotEqual(sig_6, sig_7, "超过 5 项的后续子会话待核项必须改变签名，防止父清理误消")

                # 9) 真实子进程拒收（第二检查点不收回话）：refused 行不得写入已退场交付字段
                _set_state(run_car, awaiting_turn=9, awaiting_kind="update_checkpoint",
                           awaiting_prompt="第二检查点：评完用 conclude")
                code, out = _cli("reply", "--suite-id", suite_id, "--case", car, "--run-id", cases[car]["run_id"],
                                 "--turn", "9", "--text", "暂时停在这里")
                self.assertEqual(1, code, out)
                self.assertIn("第二检查点", out)
                rows = [json.loads(line) for line in
                        (bundle / "cases" / car / "observations.jsonl").read_text(encoding="utf-8").splitlines()]
                refused_rows = [row for row in rows if str(row.get("turn")) == "9" and row.get("kind") != "host_conclude"]
                self.assertEqual(1, len(refused_rows))
                self.assertEqual("refused", refused_rows[0]["result"])
                self.assertNotIn("delivery_decision", refused_rows[0])

                # 10) 三视图分开报告（无 authorized_outcome / authorized_end_at，暴露 product_status / product_work_remaining / publish_state）
                suite_now = run_multi_case.load_suite(suite_id)[1]
                suite_now["case_states"][auto]["closure"] = closure_rem
                suite_now["case_states"][car]["closure"] = closure_rem
                ctrl = run_multi_case.control_payload(suite_now, read_only=True)
                auto_ctrl = next(view for view in ctrl["cases"] if view["case"] == auto)
                self.assertEqual("story:local", auto_ctrl["observation_end_at"])
                self.assertNotIn("authorized_end_at", auto_ctrl)
                self.assertNotIn("authorized_outcome", auto_ctrl["closure"])
                self.assertTrue(auto_ctrl["closure"]["product_work_remaining"]["has_remaining"])
                sum_view = run_multi_case.summary(suite_now)
                self.assertEqual("unknown", sum_view["observer_identity_status"])
                self.assertIsNone(sum_view["observer_session"])
                auto_sum = next(view for view in sum_view["cases"] if view["case"] == auto)
                self.assertNotIn("authorized_outcome", auto_sum)
                self.assertTrue(auto_sum["product_work_remaining"]["has_remaining"])
                ok_cap, why_cap = run_multi_case._end_at_allows_source_promotion(suite_now["case_states"][car])
                self.assertFalse(ok_cap)
                self.assertIn("phase:plan", why_cap)

    def test_r1_r4_product_status_complete_early_end_guard_and_derive_case_action(self) -> None:
        """R1/R4：status complete + work_remaining=False（即使 next='done' 或观测缺项未关）算完成且允许正常收工；
        缺 work_remaining / 未提供 CLI 态不得静默退回；start_phase!='story' 无 state.json 不调 story-cli；
        early_end_ref 拒仓库 README/工作区内文件与类别不符；禁止按 reason 关键词猜类；derive_case_action 核保活与 update_checkpoint。"""
        import run_case as rc  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="r1r4-") as td:
            root = Path(td)
            ws = root / "ws"
            out_dir = root / "run-1"
            out_dir.mkdir(parents=True)
            (ws / "doc/features/AR90006/AR/story-src").mkdir(parents=True)
            (ws / "doc/features/AR90006/AR/story.md").write_text("# AR90006\n", encoding="utf-8")
            (ws / "README.json").write_text(json.dumps({
                "stop_kind": "user_early_stop", "suite_id": "standalone",
                "case_id": "auto-topup", "segment": "initial",
                "message": "fake", "timestamp": "2026-12-15T10:00:00Z", "source": "ws",
            }), encoding="utf-8")
            (out_dir / "state.json").write_text(json.dumps({
                "run_id": "r1", "case": "auto-topup", "feature": "AR90006",
                "status": "awaiting_reply", "awaiting_turn": 4, "awaiting_kind": "clarify",
                "checkpoint_stage": "initial", "workspace": str(ws),
            }), encoding="utf-8")

            # 1) R1: real story_product_status subprocess 返回 complete + next='done' + work_remaining=False -> has_remaining=False；
            #    且即便 observe_native 未关（target_closed=False），只要 reading=complete 且 product_status=known，正常收工允许
            fake_cli = ws / "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
            fake_cli.parent.mkdir(parents=True, exist_ok=True)
            fake_cli.write_text(
                "console.log(JSON.stringify({ok:true,feature:'AR90006',stage:'S6',outcome:'complete',next:'done',"
                "work_remaining:false,publish_state:{state:'submitted',applicable:true,status:'submitted'}}));\n",
                encoding="utf-8",
            )
            with mock.patch.object(end_target, "story_delivery", return_value=(False, ["缺失观察项"])), \
                    mock.patch.object(end_target, "blueprint_of", return_value=None), \
                    mock.patch.object(end_target, "observe_native", return_value={"blueprint": None, "units": []}):
                obs = end_target.observe(
                    ws, "doc/features", "AR90006",
                    {"kind": "story", "delivery": "local"},
                    case={"observation": {"required": True}},
                    story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
            self.assertFalse(obs["reached"])
            self.assertFalse(obs["unknown"])
            self.assertEqual("complete", obs["product_status"]["outcome"])
            self.assertEqual("done", obs["product_status"]["next"])
            self.assertFalse(obs["product_work_remaining"]["has_remaining"])
            self.assertEqual([], obs["product_work_remaining"]["reasons"])
            closure_complete = {
                "target_closed": False,
                "unknown": obs["unknown"],
                "product_status": obs["product_status"],
                "product_work_remaining": obs["product_work_remaining"],
                "reading": {"state": "complete", "items": []},
            }
            ok_fin, why_fin = rc.product_all_work_finished(closure_complete)
            self.assertTrue(ok_fin, why_fin)

            # 无明确 work_remaining 布尔值（或旧别名 remaining_work）-> unknown=True，正常 conclude 必须拒绝
            with mock.patch.object(end_target, "story_product_status", return_value={
                "state": "known", "unknown": False, "outcome": "complete", "next": "done", "remaining_work": False,
            }):
                _, _, unk_facts, unk_flag = end_target._summarize_product_facts(
                    ws, "doc/features", "AR90006",
                    "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
            self.assertTrue(unk_flag)
            self.assertTrue(unk_facts["unknown"])
            self.assertIsNone(unk_facts["has_remaining"])
            ok_unk, _ = rc.product_all_work_finished({
                "target_closed": True, "unknown": True,
                "product_status": {"state": "known", "unknown": False},
                "product_work_remaining": unk_facts,
                "reading": {"state": "complete", "items": []},
            })
            self.assertFalse(ok_unk)

            # 1b) story-cli status 不可用时，_summarize_product_facts 不得仅凭 state.json 将 publish_state 升格为 known
            (ws / "doc/features/AR90006/AR/story-src/state.json").write_text(json.dumps({
                "schema": 1, "feature": "AR90006",
                "publish_state": {"status": "submitted", "archive_id": "a0"},
            }), encoding="utf-8")
            with mock.patch.object(end_target, "story_product_status", return_value={
                "state": "unknown", "unknown": True, "available": False, "error": "cli_unavailable",
            }):
                _, ps_unverified, wr_unverified, unk_ps = end_target._summarize_product_facts(
                    ws, "doc/features", "AR90006",
                    "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
            self.assertTrue(unk_ps)
            self.assertEqual("unknown", ps_unverified["state"])
            self.assertTrue(ps_unverified["unknown"])
            self.assertIsNone(wr_unverified["has_remaining"])
            (ws / "doc/features/AR90006/AR/story-src/state.json").unlink()

            # 2) start_phase != 'story' 且无 AR/story-src/state.json 时，observe 先算业务事实再算覆盖：
            #    切换 end_at (blueprint vs phase:spec) 不改变 product_work_remaining / available_next / unknown；
            #    仅见准入蓝图且无活动 CU、无独立原生请求时，work_remaining 保持未知 (unknown=True)
            with mock.patch.object(end_target, "story_product_status", side_effect=AssertionError("不得调用 story-cli")), \
                    mock.patch.object(end_target, "blueprint_of", return_value="bp-1"), \
                    mock.patch.object(end_target, "observe_native", return_value={
                        "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                        "work_remaining": False,
                        "work_remaining_reasons": [],
                        "units": [{
                            "change_unit_id": "cu-1", "feature_id": "AR90006",
                            "design": {"verdict": "constructable", "issues": []},
                            "scope": {"status": "frozen", "run_id": "gr-unit-9"},
                            "phases": {"spec": {"kind": "executed", "completion": {"summary": "ok", "closure": True, "verdict": "PASS"}}},
                        }],
                    }):
                obs_bp = end_target.observe(
                    ws, "doc/features", "AR90006",
                    {"kind": "blueprint"}, case=None, start_phase="spec",
                    story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
                obs_spec = end_target.observe(
                    ws, "doc/features", "AR90006",
                    {"kind": "phase", "phase": "spec"}, case=None, start_phase="spec",
                    story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
            self.assertTrue(obs_bp["reached"])
            self.assertTrue(obs_spec["reached"])
            self.assertFalse(obs_bp["unknown"])
            self.assertEqual("gr-unit-9", obs_spec["units"][0]["run_id"])
            self.assertEqual("gr-unit-9", obs_spec["units"][0]["scope"]["run_id"])
            self.assertEqual(obs_bp["product_work_remaining"], obs_spec["product_work_remaining"])
            self.assertEqual(obs_bp["available_next"], obs_spec["available_next"])
            self.assertFalse(obs_spec["product_work_remaining"]["has_remaining"])

            # 2b) 只换外层 end_at (story:local vs phase:plan) 时同一工作事实与 available_next 不变；未完结时不得凭到达 story 停点正常收工
            with mock.patch.object(end_target, "story_product_status", return_value={
                "state": "known", "unknown": False, "available": True,
                "stage": "story", "outcome": "action", "next": "continue", "work_remaining": True,
            }), mock.patch.object(end_target, "story_delivery", return_value=(True, [])), \
                    mock.patch.object(end_target, "blueprint_of", return_value="bp-1"), \
                    mock.patch.object(end_target, "observe_native", return_value={
                        "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                        "units": [{"change_unit_id": "cu-1", "feature_id": "AR90006",
                                   "design": {"verdict": "constructable", "issues": []},
                                   "scope": {"status": "not_frozen"}, "phases": {}}],
                    }):
                obs_story = end_target.observe(
                    ws, "doc/features", "AR90006", {"kind": "story", "delivery": "local"},
                    case=None, story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
                obs_plan = end_target.observe(
                    ws, "doc/features", "AR90006", {"kind": "phase", "phase": "plan"},
                    case=None, story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
            self.assertTrue(obs_story["reached"])
            self.assertFalse(obs_plan["reached"])
            self.assertEqual(obs_story["product_work_remaining"], obs_plan["product_work_remaining"])
            self.assertEqual(obs_story["available_next"], obs_plan["available_next"])
            ok_unauth, _ = rc.product_all_work_finished({
                "target_closed": obs_story["reached"], "unknown": obs_story["unknown"],
                "product_status": obs_story["product_status"],
                "product_work_remaining": obs_story["product_work_remaining"],
                "reading": {"state": "complete", "items": []},
            })
            self.assertFalse(ok_unauth, "共同前缀工作仍未完结时不得凭到达 story 停点正常收工")

            # 0 CU 且无独立请求 -> unknown=True，即使 blueprint 覆盖已到达也不能伪造 work_remaining=False
            with mock.patch.object(end_target, "story_product_status", side_effect=AssertionError("不得调用 story-cli")), \
                    mock.patch.object(end_target, "blueprint_of", return_value="bp-empty"), \
                    mock.patch.object(end_target, "observe_native", return_value={
                        "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                        "work_remaining": None,
                        "work_remaining_reasons": ["蓝图已准入但无活动施工单位且没有可证独立原生请求"],
                        "units": [],
                    }):
                obs_zero_cu = end_target.observe(
                    ws, "doc/features", "AR90006",
                    {"kind": "blueprint"}, case=None, start_phase="spec",
                    story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
            self.assertTrue(obs_zero_cu["reached"])
            self.assertTrue(obs_zero_cu["unknown"])
            self.assertIsNone(obs_zero_cu["product_work_remaining"]["has_remaining"])

            # story_submitted 带 story_build 且 story_product_status 返回 unknown 时即使 state.json 声称 submitted 也不得静默放行
            story_sha_r1 = hashlib.sha256((ws / "doc/features/AR90006/AR/story.md").read_bytes()).hexdigest()
            (ws / "doc/features/AR90006/AR/story-src/state.json").write_text(json.dumps({
                "schema": 1, "feature": "AR90006",
                "story": {"registered_at": "2026-12-14T10:00:00Z", "story_sha256": story_sha_r1},
                "publish_state": {"status": "submitted", "archive_id": "a1", "registered_story_sha256": story_sha_r1},
            }), encoding="utf-8")
            (ws / "doc/features/AR90006/AR/story-src/publish.json").write_text(json.dumps({
                "schema": 1, "archive": {"id": "a1", "registered_story_sha256": story_sha_r1},
            }), encoding="utf-8")
            with mock.patch.object(end_target, "story_product_status", return_value={
                "state": "unknown", "unknown": True, "available": False, "error": "story_cli_not_found",
            }):
                sub_errs = end_target.story_submitted(
                    ws, "doc/features", "AR90006", None,
                    story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
            self.assertTrue(any("unknown" in e or "story-cli" in e for e in sub_errs), sub_errs)

            # 3) R4: 工作区内文件、demo 内文件、仓内 README.md、非 JSON、旧别名、错轮与非法窗口均被 _validate_early_end_ref 拒绝
            _, err_ws = rc._validate_early_end_ref(
                str(ws / "README.md"), expected_stop_kind="user_early_stop",
                expected_case="auto-topup", expected_segment="initial", workspace=ws,
            )
            self.assertIsNotNone(err_ws)
            self.assertIn("工作区", err_ws)
            _, err_demo = rc._validate_early_end_ref(
                "demo/README.md", expected_stop_kind="user_early_stop",
                expected_case="auto-topup", expected_segment="initial", workspace=ws,
            )
            self.assertIsNotNone(err_demo)
            self.assertIn("工作区", err_demo)
            _, err_repo = rc._validate_early_end_ref(
                "README.md", expected_stop_kind="user_early_stop",
                expected_case="auto-topup", expected_segment="initial", workspace=ws,
            )
            self.assertIsNotNone(err_repo)

            # 3b) 非 JSON (frontmatter / YAML)、legacy 别名、失配 run_id / turn、非法 end_at 与非布尔 allow_beyond 一律拒绝
            base_ref = {
                "stop_kind": "user_early_stop", "suite_id": "s1", "case_id": "c1",
                "segment": "initial", "message": "stop", "timestamp": "2026-12-15T10:00:00Z", "source": "chat",
            }
            bad_ref_cases = [
                ("bad.md", "---\nstop_kind: user_early_stop\nsuite_id: s1\ncase_id: c1\nsegment: initial\n---\n", {}),
                ("bad.yaml", "stop_kind: user_early_stop\nsuite_id: s1\ncase_id: c1\nsegment: initial\n", {}),
                ("alias-case.json", json.dumps({**base_ref, "case": "c1"}), {}),
                ("alias-kind.json", json.dumps({**base_ref, "kind": "user_early_stop"}), {}),
                ("alias-suite.json", json.dumps({**base_ref, "suite": "s1"}), {}),
                ("bad-run.json", json.dumps({**base_ref, "run_id": "r-other", "turn": 3}), {"expected_run_id": "r-live", "expected_turn": 3}),
                ("bad-turn.json", json.dumps({**base_ref, "run_id": "r-live", "turn": 99}), {"expected_run_id": "r-live", "expected_turn": 3}),
                ("obs-bad-ea.json", json.dumps({**base_ref, "stop_kind": "observation_stop", "end_at": {"kind": "phase", "phase": "unknown_phase"}, "allow_beyond": False}), {}),
                ("obs-bad-ab.json", json.dumps({**base_ref, "stop_kind": "observation_stop", "end_at": {"kind": "phase", "phase": "plan"}, "allow_beyond": "false"}), {}),
            ]
            for fname, content, extra_kw in bad_ref_cases:
                fpath = root / fname
                fpath.write_text(content, encoding="utf-8")
                _, err_ref = rc._validate_early_end_ref(
                    str(fpath), expected_suite="s1", expected_case="c1", expected_segment="initial", **extra_kw,
                )
                self.assertIsNotNone(err_ref, f"{fname} 必须被拒")

            # 不从 reason 措辞猜 stop_kind；类别错配必拒
            ext_ref = root / "ext-blocker.json"
            ext_ref.write_text(json.dumps({
                "stop_kind": "external_blocker",
                "suite_id": "standalone",
                "case_id": "auto-topup",
                "segment": "initial",
                "message": "环境网络不可达",
                "timestamp": "2026-12-15T10:20:00Z",
                "source": "user_chat_export",
            }, ensure_ascii=False), encoding="utf-8")
            ok_mismatch, err_mismatch, _ = rc._conclude_allowed(
                rc.read_state(out_dir), closure_complete,
                early_end_ref={"path": str(ext_ref), "sha256": hashlib.sha256(ext_ref.read_bytes()).hexdigest()},
                out_dir=out_dir, reason_text="外部环境 observation_stop", stop_kind="user_early_stop",
            )
            self.assertFalse(ok_mismatch, err_mismatch)

            # 4) derive_case_action: initial_checkpoint 有已授权续更时绝不返回 conclude_normal；update_checkpoint 绝不返回 answer_question
            act_init_keepalive = run_multi_case.derive_case_action({
                "status": run_multi_case.WAITING_STATUS,
                "after_initial": "update", "authorize_update": True, "resumed_update": None,
                "checkpoints": {"initial": {"digest": "x"}},
                "last_awaiting": {"kind": "clarify", "turn": 3, "prompt": "waiting"},
                "closure": closure_complete,
            })
            self.assertEqual("answer_question", act_init_keepalive)
            act_upd_cp = run_multi_case.derive_case_action({
                "status": run_multi_case.WAITING_STATUS,
                "after_initial": "update", "authorize_update": True, "resumed_update": {"run_id": "r2"},
                "checkpoints": {"update": {"digest": "y"}},
                "last_awaiting": {"kind": "update_checkpoint", "turn": 9},
                "closure": {
                    "target_closed": False, "unknown": False,
                    "product_status": {"state": "known", "unknown": False},
                    "product_work_remaining": {"has_remaining": True},
                    "reading": {"state": "pending", "items": []},
                },
            })
            self.assertEqual("await_update_review", act_upd_cp)

    def test_s01_worker_pop_conclude_rejects_drift_missing_digest_queued_reply_and_same_invocation_coding(self) -> None:
        """S01：worker 消费 pop_conclude_request / wait_for_human_reply 复核 checkpoint_point/digest/review_manifest_sha256、
        closure 漂移、排队 reply、无编码前时序事件或同轮启动 coding 均拒绝并立即写盘 last_conclude_rejected。

        第 9 项须分别实跑两组原生 goal-mode-entry 独立范围闭环（Plan 收口正例与 coding 启动对照）并原样交 observe_target/run_case 消费，
        不以手写运行事件代签，故耗时相对纯单元测试更长。"""
        import threading  # noqa: PLC0415
        import time as pytime  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s01-worker-pop-") as td:
            root = Path(td)
            ws = root / "ws"
            (ws / "doc/features/ISSUE-206/change-units/cu-1/goal-runs/gr-1").mkdir(parents=True)
            sdir = root / "suites" / "s-wp"
            out_dir = sdir / "cases" / "car-key-sharing" / "run-w"
            out_dir.mkdir(parents=True)
            (sdir / "suite.json").write_text(json.dumps({"suite_id": "s-wp"}), encoding="utf-8")

            closure = {
                "end_at": "phase:plan", "target_closed": True, "target_missing": [],
                "blueprint_id": "bp-1",
                "units": [{
                    "change_unit_id": "cu-1", "run_id": "gr-1",
                    "scope": {"status": "frozen", "run_id": "gr-1"},
                    "design": "constructable", "phases": {"plan": {"state": "closed"}},
                }],
                "product_status": {"state": "known", "unknown": False},
                "product_work_remaining": {"has_remaining": True, "reasons": ["coding_open"]},
                "reading": {"state": "complete", "items": []},
                "beyond_target_evidence": [],
            }
            state = {
                "case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "run-w",
                "suite_id": "s-wp", "status": "awaiting_reply", "awaiting_turn": 2,
                "awaiting_kind": "initial_checkpoint", "checkpoint_stage": "initial",
                "workspace": str(ws), "closure": closure,
            }
            rc.write_state(out_dir, state)
            # 先写真实运行事件（不含 coding）
            (out_dir / "events.jsonl").write_text(json.dumps({"type": "turn_end", "turn": 2}) + "\n", encoding="utf-8")
            (ws / "doc/features/ISSUE-206/change-units/cu-1/goal-runs/gr-1/events.jsonl").write_text(
                json.dumps({"type": "harness_start", "phase": "plan", "invoke_id": "plan-1"}) + "\n"
                + json.dumps({"type": "phase_verdict", "phase": "plan", "verdict": "PASS"}) + "\n",
                encoding="utf-8",
            )
            cp_dir = out_dir / "checkpoints"
            rev_dir = cp_dir / "initial.review"
            (cp_dir / "initial").mkdir(parents=True)
            rev_dir.mkdir(parents=True)
            (rev_dir / "state.json").write_text(json.dumps({**state}), encoding="utf-8")
            (rev_dir / "manifest.json").write_text(json.dumps({
                "run_id": "run-w", "segment": "initial", "turn": 2, "tree_digest": "dig-ok",
            }), encoding="utf-8")

            auth_ref = root / "auth-obs.json"
            auth_ref.write_text(json.dumps({
                "stop_kind": "observation_stop", "suite_id": "s-wp", "case_id": "car-key-sharing",
                "segment": "initial", "message": "Plan 后停在编码前", "timestamp": "2026-12-15T10:30:00Z",
                "source": "user_chat_export", "end_at": {"kind": "phase", "phase": "plan"}, "allow_beyond": False,
            }), encoding="utf-8")
            auth_sha = hashlib.sha256(auth_ref.read_bytes()).hexdigest()

            base_payload = {
                "reason": "observation_stop", "stop_kind": "observation_stop",
                "run_id": "run-w", "turn": 2, "segment": "initial", "observation_stop": True,
                "checkpoint_point": "initial", "checkpoint_digest": "dig-ok", "review_manifest_sha256": "rev-ok",
                "early_end_ref": {"path": str(auth_ref), "sha256": auth_sha},
            }

            cp_ok = {"ok": True, "tree_digest": "dig-ok", "review_manifest_sha256": "rev-ok"}
            with mock.patch.object(rc, "verify_checkpoint_bundle", return_value=cp_ok):
                # 1) 缺 checkpoint_digest -> worker 拒绝并立即落盘 last_conclude_rejected
                p_no_dig = {**base_payload}
                p_no_dig.pop("checkpoint_digest")
                (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps(p_no_dig), encoding="utf-8")
                self.assertIsNone(rc.pop_conclude_request(
                    out_dir, state=dict(state), facts=closure, current_segment="initial", current_turn=2,
                ))
                st_disk = rc.read_state(out_dir)
                self.assertIn("缺少必填检查点标识", st_disk["last_conclude_rejected"]["reason"])

                # 2) checkpoint_digest 过期 / point 错配 -> 拒绝
                (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps({**base_payload, "checkpoint_digest": "dig-stale"}), encoding="utf-8")
                self.assertIsNone(rc.pop_conclude_request(
                    out_dir, state=dict(state), facts=closure, current_segment="initial", current_turn=2,
                ))
                (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps({**base_payload, "checkpoint_point": "update"}), encoding="utf-8")
                self.assertIsNone(rc.pop_conclude_request(
                    out_dir, state=dict(state), facts=closure, current_segment="initial", current_turn=2,
                ))

                # 3) 入队后 live facts 漂移（product_work_remaining / reading / units 任一变化）-> 拒绝
                for drift_field, drift_val in (
                    ("product_work_remaining", {"has_remaining": False, "reasons": []}),
                    ("reading", {"state": "pending", "items": []}),
                    ("units", [{"change_unit_id": "cu-1", "design": "constructable", "phases": {"plan": {"state": "open"}}}]),
                ):
                    drifted = {**closure, drift_field: drift_val}
                    (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps(base_payload), encoding="utf-8")
                    self.assertIsNone(rc.pop_conclude_request(
                        out_dir, state=dict(state), facts=drifted, current_segment="initial", current_turn=2,
                    ), f"{drift_field} 漂移必须被 worker 拒绝")

                # 4) 排队 reply.json 存在 -> 拒绝
                (out_dir / rc.REPLY_FILE).write_text('{"text":"queued"}', encoding="utf-8")
                (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps(base_payload), encoding="utf-8")
                self.assertIsNone(rc.pop_conclude_request(
                    out_dir, state=dict(state), facts=closure, current_segment="initial", current_turn=2,
                ))
                (out_dir / rc.REPLY_FILE).unlink()

                # 5) wait_for_human_reply 中拒绝后立即 write_state（不等 nudge）并可由后续合法 reply 退出
                st_wait = dict(state)
                (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps({**base_payload, "checkpoint_digest": "stale"}), encoding="utf-8")
                class _Noop:
                    def emit(self, *a, **k): pass
                    def event(self, *a, **k): pass
                def _deliver_later():
                    pytime.sleep(0.15)
                    (out_dir / rc.REPLY_FILE).write_text(json.dumps({"text": "继续"}), encoding="utf-8")
                t = threading.Thread(target=_deliver_later, daemon=True)
                t.start()
                with mock.patch.object(rc, "refresh_worker_lease"):
                    rep = rc.wait_for_human_reply(out_dir, _Noop(), _Noop(), st_wait, turn=2)
                t.join(timeout=2)
                self.assertEqual("继续", rep)
                self.assertIn("last_conclude_rejected", rc.read_state(out_dir))
                (out_dir / rc.REPLY_FILE).unlink(missing_ok=True)

                # 6) 缺编码前时序事件（即使没有 coding 目录且 events.jsonl 仍有普通 turn_end / text）-> 拒绝
                (out_dir / "events.jsonl").write_text(
                    json.dumps({"type": "turn_end", "turn": 2}) + "\n" + json.dumps({"type": "text", "text": "done"}) + "\n",
                    encoding="utf-8",
                )
                gr_ev = ws / "doc/features/ISSUE-206/change-units/cu-1/goal-runs/gr-1/events.jsonl"
                kept_gr = gr_ev.read_text(encoding="utf-8")
                gr_ev.unlink()
                (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps(base_payload), encoding="utf-8")
                self.assertIsNone(rc.pop_conclude_request(
                    out_dir, state=dict(state), facts=closure, current_segment="initial", current_turn=2,
                ), "仅有普通 turn_end/text 而无真实行动时序事件不得签编码未启动")

                # 6b) 配置 end_at 早于授权 auth_end_at（如配置 story:local、授权 phase:plan）即使 allow_beyond=True 也拒绝
                early_closure = {**closure, "end_at": {"kind": "story", "delivery": "local"}}
                early_rev_state = {**state, "closure": early_closure}
                (rev_dir / "state.json").write_text(json.dumps(early_rev_state), encoding="utf-8")
                auth_beyond = root / "auth-beyond.json"
                auth_beyond.write_text(json.dumps({
                    "stop_kind": "observation_stop", "suite_id": "s-wp", "case_id": "car-key-sharing",
                    "segment": "initial", "message": "至少到 Plan 再停", "timestamp": "2026-12-15T10:30:00Z",
                    "source": "user_chat_export", "end_at": {"kind": "phase", "phase": "plan"}, "allow_beyond": True,
                }), encoding="utf-8")
                early_payload = {
                    **base_payload,
                    "early_end_ref": {"path": str(auth_beyond), "sha256": hashlib.sha256(auth_beyond.read_bytes()).hexdigest()},
                }
                (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps(early_payload), encoding="utf-8")
                self.assertIsNone(rc.pop_conclude_request(
                    out_dir, state=dict(early_rev_state), facts=early_closure, current_segment="initial", current_turn=2,
                ), "配置早于授权目标时，即使 allow_beyond=True 也必须拒绝 observation_stop")
                (rev_dir / "state.json").write_text(json.dumps({**state}), encoding="utf-8")

                # 7) 同一次原生调用已启动 coding（即使无 coding 目录）-> 拒绝
                gr_ev.write_text(kept_gr + json.dumps({"type": "harness_start", "phase": "coding", "invoke_id": "coding-1"}) + "\n", encoding="utf-8")
                (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps(base_payload), encoding="utf-8")
                self.assertIsNone(rc.pop_conclude_request(
                    out_dir, state=dict(state), facts=closure, current_segment="initial", current_turn=2,
                ))

                # 8) 恢复纯净 pre-coding 事件 -> worker 合法消费并保存 concluded
                gr_ev.write_text(kept_gr, encoding="utf-8")
                (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps(base_payload), encoding="utf-8")
                popped = rc.pop_conclude_request(
                    out_dir, state=dict(state), facts=closure, current_segment="initial", current_turn=2,
                )
                self.assertIsNotNone(popped)

                # 8b) R5 时序严检对照：禁止按目录数猜 run_id、旧轮调用不得补当前缺证（observer.json A/B/C）、合法无 run、后续编码启动
                unbound_closure = {
                    **closure,
                    "units": [{"change_unit_id": "cu-1", "design": "constructable", "phases": {"plan": {"state": "closed"}}}],
                }
                ok_unbound, err_unbound = rc._verify_coding_not_started_evidence(out_dir, dict(state), unbound_closure)
                self.assertFalse(ok_unbound, "存在 goal-runs/gr-1 但 facts 未绑定 run_id 时禁止按目录数猜 ID")
                self.assertIn("run_id", err_unbound)

                # observer.json A / B / C 同位复现（旧轮 previous 有 tool_use，当前 current 仅 turn_end -> 必须拒签）
                obs_out = root / "obs-proof-out"
                (obs_out / "cli-runtime" / "current").mkdir(parents=True)
                (obs_out / "cli-runtime" / "previous").mkdir(parents=True)
                obs_state_unbound = {"workspace": str(ws), "feature": "proof-feature"}
                obs_facts = {"units": [{"change_unit_id": "cu-proof", "run_id": "run-current"}]}
                # A: current=[turn_end], previous=[]
                (obs_out / "cli-runtime" / "current" / "events.jsonl").write_text(json.dumps({"type": "turn_end"}) + "\n", encoding="utf-8")
                (obs_out / "cli-runtime" / "previous" / "events.jsonl").write_text("", encoding="utf-8")
                self.assertFalse(rc._verify_coding_not_started_evidence(obs_out, obs_state_unbound, obs_facts)[0])
                # B: current=[turn_end], previous=[tool_use]（无论是否绑定 cli_run_id="current"，旧轮均不得补当前缺证）
                (obs_out / "cli-runtime" / "previous" / "events.jsonl").write_text(
                    json.dumps({"type": "tool_use", "tool": "read_file"}) + "\n", encoding="utf-8",
                )
                self.assertFalse(rc._verify_coding_not_started_evidence(obs_out, obs_state_unbound, obs_facts)[0])
                self.assertFalse(rc._verify_coding_not_started_evidence(
                    obs_out, {**obs_state_unbound, "cli_run_id": "current", "awaiting_turn": 2}, obs_facts,
                )[0])
                # C: current=[phase_start coding] -> 拒签
                (obs_out / "cli-runtime" / "current" / "events.jsonl").write_text(
                    json.dumps({"type": "phase_start", "phase": "coding"}) + "\n", encoding="utf-8",
                )
                self.assertFalse(rc._verify_coding_not_started_evidence(
                    obs_out, {**obs_state_unbound, "cli_run_id": "current", "awaiting_turn": 2}, obs_facts,
                )[0])
                # 合法无 run（无 goal-runs 目录，本次绑定 current 有真实 pre-coding tool_use）-> 通过
                (obs_out / "cli-runtime" / "current" / "events.jsonl").write_text(
                    json.dumps({"type": "tool_use", "tool": "read_file", "turn": 2}) + "\n", encoding="utf-8",
                )
                (obs_out / "cli-runtime" / "previous" / "events.jsonl").write_text(
                    json.dumps({"type": "tool_use", "tool": "read_file", "turn": 1}) + "\n", encoding="utf-8",
                )
                self.assertTrue(rc._verify_coding_not_started_evidence(
                    obs_out, {**obs_state_unbound, "cli_run_id": "current", "awaiting_turn": 2}, obs_facts,
                )[0])
                # 后续调用启动 coding -> 拒签
                (obs_out / "cli-runtime" / "subsequent").mkdir(parents=True)
                (obs_out / "cli-runtime" / "subsequent" / "events.jsonl").write_text(
                    json.dumps({"type": "phase_start", "phase": "coding", "turn": 3}) + "\n", encoding="utf-8",
                )
                (obs_out / "events.jsonl").write_text(
                    json.dumps({"event": "cli_run_started", "cli_run_id": "previous", "turn": 1}) + "\n"
                    + json.dumps({"event": "cli_run_started", "cli_run_id": "current", "turn": 2}) + "\n"
                    + json.dumps({"event": "cli_run_started", "cli_run_id": "subsequent", "turn": 3}) + "\n",
                    encoding="utf-8",
                )
                self.assertFalse(rc._verify_coding_not_started_evidence(
                    obs_out, {**obs_state_unbound, "cli_run_id": "current", "awaiting_turn": 2}, obs_facts,
                )[0])

                # 9) 修订 12 R9 独立范围观察验法：保真实冻结与无运行缺证拒签；彻底撤掉正例手写 events.jsonl 与硬塞 run_id；
                #    改用原生实际承接（--prepare-run -> --next -> 作者产出/独立核验 --report-result）后重取 observe_target 原始结果，
                #    原样交 run_case.py 观察消费者，证明能清晰区分：尚未取得证据（无 run / 未到 Plan）、到达 Plan、与已经开始编码。
                if shutil.which("node"):
                    import re  # noqa: PLC0415
                    import design_fixture  # noqa: PLC0415
                    import test_knowledge_task as tkt  # noqa: PLC0415

                    st_ws = tkt.make_project(root=root / "standalone-frozen-real")
                    fw_src = design_fixture.framework_under_test()
                    fw_dst = st_ws / "framework"
                    if fw_dst.is_symlink() or design_fixture._is_junction(fw_dst):
                        os.rmdir(fw_dst)
                    elif fw_dst.exists():
                        shutil.rmtree(fw_dst)
                    shutil.copytree(
                        fw_src, fw_dst,
                        ignore=lambda d, names: (
                            {"node_modules", "state", "reports"} if Path(d) == fw_src / "harness" else {".git", "__pycache__"}
                        ).intersection(names),
                    )
                    design_fixture._link_dir(fw_src / "harness" / "node_modules", fw_dst / "harness" / "node_modules")
                    for fw_sub in ("state", "reports"):
                        (fw_dst / "harness" / fw_sub).mkdir(parents=True, exist_ok=True)
                    bp_cfg_src = tkt.REPO_ROOT / "demo" / "build-profile.json5"
                    if bp_cfg_src.is_file():
                        shutil.copy2(bp_cfg_src, st_ws / "build-profile.json5")
                    local_cfg: dict = {"schema_version": "1.0", "agent_adapter": "codex"}
                    demo_local = tkt.REPO_ROOT / "demo" / "framework.local.json"
                    if demo_local.is_file():
                        dloc = json.loads(demo_local.read_text(encoding="utf-8"))
                        if isinstance(dloc.get("toolchain"), dict):
                            local_cfg["toolchain"] = dloc["toolchain"]
                    (st_ws / "framework.local.json").write_text(json.dumps(local_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

                    st_codex_home = root / "st-codex-home"
                    st_codex_home.mkdir(parents=True, exist_ok=True)
                    st_codex_cfg = st_codex_home / "config.toml"
                    st_codex_cfg.write_text(
                        'model = "offline-test-model"\n'
                        'model_provider = "offline-test-provider"\n'
                        '[model_providers.offline-test-provider]\n'
                        'name = "offline-test-provider"\n'
                        'base_url = "http://127.0.0.1:1/v1"\n',
                        encoding="utf-8",
                    )
                    st_env = {k: v for k, v in os.environ.items() if not k.startswith(("MAISON_", "CODEX_", "OPENCODE_"))}
                    st_env["CODEX_HOME"] = str(st_codex_home)

                    gme = fw_dst / "harness" / "scripts" / "goal-mode-entry.ts"
                    ts_node_bin = fw_dst / "harness" / "node_modules" / "ts-node" / "dist" / "bin.js"
                    ts_cfg = fw_dst / "harness" / "tsconfig.json"
                    kt_js = st_ws / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "knowledge-task.mjs"
                    obs_script_st = Path(__file__).resolve().parents[2] / "test" / "scripts" / "observe_target.mjs"

                    access_js = st_ws / "doc" / "extensions" / "devops" / "base" / "hooks" / "shared" / "framework-access.mjs"
                    st_k_ctx = design_fixture.knowledge_context(st_ws, access_js)
                    st_k_facts = [
                        {
                            "fact_id": f"k-{Path(ent['source_ref']).stem}",
                            "subject": f"knowledge:{Path(ent['source_ref']).stem}",
                            "value": {"knowledge_kind": "constraints", "outcome": "not_applicable", "rationale": "独立回归测试不涉及此规约"},
                            "provenance": {
                                "source_kind": "knowledge", "source_ref": ent["source_ref"],
                                "observed_at": "2026-10-30T00:00:00Z", "evidence_strength": "inferred", "extraction_method": "read_and_apply",
                            },
                        }
                        for ent in st_k_ctx.get("entries", []) if ent.get("kind") == "constraints"
                    ]

                    def _run_gme(extra: list[str]) -> tuple[subprocess.CompletedProcess, dict]:
                        proc = subprocess.run(
                            ["node", str(ts_node_bin), "--transpile-only", "--project", str(ts_cfg),
                             str(gme), "--project-root", str(st_ws), "--framework-root", str(fw_dst), *extra],
                            cwd=str(st_ws), env=st_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
                        )
                        idx = proc.stdout.find("{")
                        doc = json.loads(proc.stdout[idx:]) if idx >= 0 else {}
                        return proc, doc

                    def _st_stand_in(prompt_txt: str, subject_id: str) -> str:
                        native = re.findall(
                            r"^\| ([a-z_]+) \| (BLOCKER|MAJOR|MINOR) \|$",
                            prompt_txt.split("## 七、输出格式", 1)[1].split("### 7.1", 1)[0],
                            re.M,
                        ) if "## 七、输出格式" in prompt_txt else []
                        seen = {i for i, _ in native}
                        ext = []
                        if "semantic_checks:" in prompt_txt:
                            cur_cid = None
                            for ln in prompt_txt.split("semantic_checks:", 1)[1].splitlines():
                                if ln and not ln[0].isspace():
                                    break
                                m_id = re.match(r"^  ([a-z][a-z0-9_]*):\s*$", ln)
                                if m_id:
                                    cur_cid = m_id.group(1)
                                elif cur_cid:
                                    m_sev = re.match(r"^    severity:\s*['\"]?(BLOCKER|MAJOR|MINOR)['\"]?\s*$", ln)
                                    if m_sev:
                                        if cur_cid not in seen:
                                            ext.append((cur_cid, m_sev.group(1)))
                                            seen.add(cur_cid)
                                        cur_cid = None
                        rows = [
                            "| id | status | severity | 证据 |",
                            "|---|---|---|---|",
                            *[f"| {cid} | PASS | {sev} | 离线测试替身：已核对应文件与原文 |" for cid, sev in native + ext],
                        ]
                        return (
                            "离线测试替身回复：仅核确定性消费，不代表真实宿主业务裁决。\n\n"
                            + "\n".join(rows)
                            + f"\n\n<!-- maison-verifier-result:v1 -->\nverifier_subject_id: {subject_id}\nverdict: PASS\nblocker_count: 0\n"
                            + "<!-- /maison-verifier-result:v1 -->\n"
                        )

                    def _write_standalone_artifacts(fid: str, req_file: Path, native_run_id: str) -> None:
                        fdir = st_ws / "doc" / "features" / fid
                        p_fid = subprocess.run(
                            ["node", str(ts_node_bin), "--transpile-only", "--project", str(ts_cfg),
                             str(fw_dst / "harness" / "scripts" / "fidelity-intent-init.ts"),
                             "--project-root", str(st_ws), "--feature", fid, "--requirement-file", str(req_file)],
                            cwd=str(st_ws), env=st_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
                        )
                        self.assertEqual(0, p_fid.returncode, p_fid.stdout + p_fid.stderr)
                        fid_ssot = json.loads((fdir / "spec" / "reports" / "fidelity-intent.json").read_text(encoding="utf-8"))
                        (fdir / "context").mkdir(parents=True, exist_ok=True)
                        (fdir / "context" / "facts.md").write_text(
                            f'---\nschema_version: "1.1"\nfeature: "{fid}"\nphase: "spec"\n'
                            f'established_by: "spec"\nrun_id: "{native_run_id}"\n'
                            'ready_to_produce: true\nhas_blocker_coverage_risk: false\n'
                            f'key_inputs_read:\n  - "{tkt.IMPACT_BASIS} — 已读"\n'
                            f'source_code_paths:\n  - {tkt.IMPACT_BASIS}\n'
                            'exploration_mode: "sequential"\nchange_intent: "feature"\nestimated_loc_delta: 20\n'
                            'touches_layers: ["02-Feature"]\nadds_new_exports: false\nsingle_function_scope: true\n'
                            'decisions_unlocked:\n  - "HomeRepository.refreshBalance 承接首页余额刷新"\n'
                            'subagents_used: ""\nsearches_performed_estimate: 6\nfiles_inspected_count: 6\n---\n\n'
                            "## Code Facts\n\n| 路径 | 发现的事实 | 对本阶段产出的影响 |\n|---|---|---|\n"
                            f"| {tkt.IMPACT_BASIS} | `HomeRepository.refreshBalance()` 已封装余额查询与本地缓存写入 | 直接复用 |\n",
                            encoding="utf-8",
                        )
                        (fdir / "acceptance.yaml").write_text(
                            f"schema_version: '1.0'\nfeature: {fid}\n"
                            "criteria:\n"
                            "  - id: AC-001\n"
                            "    priority: P0\n"
                            "    description: 返回首页触发余额刷新并在卡片展示最新余额\n"
                            "    expected_result: 卡片展示最新余额\n"
                            "    testable: true\n"
                            "    verification_steps:\n"
                            "      - 返回首页并检查余额展示\n"
                            "    ut_layer: unit\n"
                            "    ut_focus: refreshBalance 刷新成功路径\n"
                            "boundaries: []\n",
                            encoding="utf-8",
                        )
                        (fdir / "contracts.yaml").write_text(
                            "knowledge_facts: " + json.dumps(st_k_facts, ensure_ascii=False) + "\n"
                            + "knowledge_context: " + json.dumps(st_k_ctx, ensure_ascii=False) + "\n"
                            + f"schema_version: '1.0'\nfeature: {fid}\nfiles:\n  - {tkt.IMPACT_BASIS}\n"
                            + "components:\n  - name: HomeRepository\n    file: " + tkt.IMPACT_BASIS + "\n    kind: repository\n",
                            encoding="utf-8",
                        )
                        (fdir / "spec").mkdir(parents=True, exist_ok=True)
                        (fdir / "spec" / "spec.md").write_text(
                            "# 独立方案 Spec\n\n## 0. 术语映射表\n\n"
                            "| 原始术语 | 权威模块 | 所属层 | 置信度 | 易混项 | 用户确认 |\n|---|---|---|---|---|---|\n"
                            "| 余额刷新 | WalletMain | 02-Feature | high | 无 | [x] |\n\n"
                            "## 1. 功能概述\n\n在 WalletMain 中提供首页余额展示刷新能力。\n\n"
                            "## Scope 声明\n\n```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\n"
                            "rationale: 仅在 WalletMain 内部承接\n```\n\n"
                            f"```yaml\nui_change: none\nfidelity_target: {fid_ssot['selected_fidelity']}\n"
                            f"asset_acquisition_mode: {fid_ssot['asset_acquisition_mode']}\n```\n\n"
                            "## 2. 目标用户与使用场景\n\n- S1：返回首页触发刷新。\n\n"
                            "## 3. 功能清单\n\n| 编号 | 功能名称 | 优先级 | 描述 | 关联场景 |\n|---|---|---|---|---|\n"
                            "| F1 | 首页余额刷新 | P0 | 自动刷新 | S1 |\n\n"
                            "## 4. 页面/界面描述\n\n首页余额卡片。\n\n"
                            "## 5. 业务流程图\n\n```mermaid\nflowchart LR\n  A[首页] --> B[刷新余额]\n```\n\n"
                            "## 6. 异常/边界场景处理\n\n| 编号 | 异常场景 | 处理方式 |\n|---|---|---|\n"
                            "| E1 | 网络超时 | 保留上次缓存并提示重试 |\n| E2 | 服务异常 | 保留缓存展示降级 |\n| E3 | 并发刷新 | 复用在途请求 |\n\n"
                            "## 7. 非功能性需求\n\n- 刷新耗时 <= 1.5 秒，日志脱敏。\n\n"
                            "## 8. 验收标准\n\n- **AC-001** (F1): 返回首页触发余额刷新。\n",
                            encoding="utf-8",
                        )
                        (fdir / "plan").mkdir(parents=True, exist_ok=True)
                        (fdir / "plan" / "plan.md").write_text(
                            "# 独立方案实现计划\n\n## 1. Scope 声明与继承\n\n```yaml\nin_scope_modules:\n  - WalletMain\nout_of_scope_modules: []\n"
                            "rationale: 仅在 WalletMain 内部承接\n```\n\n"
                            "### 架构影响声明 (architecture_impact)\n\n```yaml\nimpact: none\nsummary: 无跨层影响\n```\n\n"
                            "| 模块 | 所属层 | 格式 | 变更类型 |\n|---|---|---|---|\n| WalletMain | 02-Feature | HSP | 修改 |\n\n"
                            "## 2. 模块架构图\n\n```mermaid\nflowchart LR\n  HomePage --> HomeRepository\n```\n\n"
                            "## 3. 目录/文件结构规划\n\n### WalletMain\n\n```text\n"
                            "02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets\n```\n\n"
                            "## 4. 数据模型定义\n\n```ts\nexport interface BalanceRefreshResult { balanceCents: number; }\n```\n\n"
                            "## 5. 页面组件树\n\n### HomePage\n\n```text\nHomePage\n  └── BalanceCard\n```\n\n"
                            "## 6. 状态管理方案\n\n| 状态项 | 数据 | 装饰器/机制 | 说明 |\n|---|---|---|---|\n"
                            "| HomeCardState | `balanceCents: number` | `@Observed` | 失败保留上次缓存 |\n\n"
                            "## 7. 服务层接口定义\n\n```ts\nexport interface IHomeRepository {\n"
                            "  refreshBalance(cardId: string): Promise<BalanceRefreshResult>;\n}\n```\n\n"
                            "## 8. 路由/导航设计\n\n| 入口 | 目标页面 | 机制与说明 |\n|---|---|---|\n"
                            "| 返回首页 | `HomePage` | 复用首页生命周期 |\n\n"
                            "## 9. spec 功能映射表\n\n| 功能名称 | 优先级 | 实现模块 | 关键文件 | spec 编号 |\n|---|---|---|---|---|\n"
                            "| 首页余额刷新 | P0 | WalletMain | HomeRepository.ets | F1 |\n",
                            encoding="utf-8",
                        )

                    def _advance_native_run(
                        fid: str, req_file: Path, native_run_id: str, cur_req: dict, *, stop_on_coding: bool = False,
                    ) -> dict:
                        fdir = st_ws / "doc" / "features" / fid
                        rdir = fdir / "goal-runs" / native_run_id
                        ev_file = rdir / "events.jsonl"
                        _write_standalone_artifacts(fid, req_file, native_run_id)
                        cur = cur_req
                        for _ in range(8):
                            if cur.get("type") != "phase_execute_request":
                                break
                            if stop_on_coding and ev_file.is_file() and '"phase":"coding"' in ev_file.read_text(encoding="utf-8").replace(" ", ""):
                                break
                            req_path = Path(cur["request"]["path"])
                            req_obj = json.loads(req_path.read_text(encoding="utf-8"))
                            phase = cur["phase"]
                            if "verifier" in phase:
                                target_rel = (req_obj.get("write_boundary") or {}).get("verifierResultPath")
                                self.assertTrue(target_rel, req_obj)
                                target_ph = phase.split("-verifier")[0]
                                sm = json.loads((fdir / target_ph / "reports" / "summary.json").read_text(encoding="utf-8"))
                                vr = json.loads((st_ws / sm["verifier_request"]).read_text(encoding="utf-8"))
                                (st_ws / target_rel).parent.mkdir(parents=True, exist_ok=True)
                                (st_ws / target_rel).write_text(
                                    _st_stand_in((st_ws / vr["prompt_path"]).read_text(encoding="utf-8"), vr["subject_id"]),
                                    encoding="utf-8",
                                )
                            m_res = re.search(r"--report-result'\s+'@([^']+)'", cur.get("next_command") or "")
                            self.assertIsNotNone(m_res, cur)
                            res_rel = m_res.group(1)
                            res_file = rdir / res_rel
                            res_file.parent.mkdir(parents=True, exist_ok=True)
                            res_file.write_text(
                                json.dumps({"status": "passed", "phase": phase, "details": "ok"}, ensure_ascii=False),
                                encoding="utf-8",
                            )
                            _, cur = _run_gme([
                                "--feature", fid, "--run-id", native_run_id, "--run-mode", "attended",
                                "--adapter", "codex", "--request", str(req_path), "--report-result", f"@{res_rel}",
                            ])
                        return cur

                    def _make_obs_case_dir(name: str, fid: str, live_facts: dict, *, run_tag: str) -> tuple[Path, dict, dict]:
                        c_out = sdir / "cases" / "car-key-sharing" / name
                        c_out.mkdir(parents=True, exist_ok=True)
                        (c_out / "events.jsonl").write_text(json.dumps({"type": "turn_end", "turn": 2}) + "\n", encoding="utf-8")
                        c_state = {
                            "case": "car-key-sharing", "feature": fid, "run_id": run_tag,
                            "suite_id": "s-wp", "status": "awaiting_reply", "awaiting_turn": 2,
                            "awaiting_kind": "initial_checkpoint", "checkpoint_stage": "initial",
                            "workspace": str(st_ws), "closure": live_facts,
                        }
                        rc.write_state(c_out, c_state)
                        c_cp = c_out / "checkpoints"
                        c_rev = c_cp / "initial.review"
                        (c_cp / "initial").mkdir(parents=True, exist_ok=True)
                        c_rev.mkdir(parents=True, exist_ok=True)
                        (c_rev / "state.json").write_text(json.dumps(c_state), encoding="utf-8")
                        (c_rev / "manifest.json").write_text(json.dumps({
                            "run_id": run_tag, "segment": "initial", "turn": 2, "tree_digest": "dig-ok",
                        }), encoding="utf-8")
                        c_payload = {
                            **base_payload,
                            "run_id": run_tag,
                        }
                        (c_out / rc.CONCLUDE_FILE).write_text(json.dumps(c_payload), encoding="utf-8")
                        return c_out, c_state, c_payload

                    st_fid = "FEAT-STANDALONE-PLAN"
                    st_req = st_ws / "doc" / "features" / st_fid / "req.md"
                    st_req.parent.mkdir(parents=True, exist_ok=True)
                    st_req.write_text("# 独立方案需求\n\n在 WalletMain 中实现首页余额展示刷新方案，仅产出本单 Plan 方案。\n", encoding="utf-8")
                    p_prep, _ = _run_gme([
                        "--feature", st_fid, "--prepare-scope", "--completion-target", "request",
                        "--requested-phases", "plan", "--requested-results", "plan.md",
                        "--impact-behavior-change", "false", "--impact-reason", "仅产出设计方案文档，不修改代码",
                        "--impact-basis", tkt.IMPACT_BASIS,
                        "--requirement-file", st_req.relative_to(st_ws).as_posix(),
                    ])
                    self.assertEqual(0, p_prep.returncode, p_prep.stdout + p_prep.stderr)
                    p_frz = subprocess.run(
                        ["node", str(kt_js), "--project-root", str(st_ws), "--feature", st_fid, "--freeze-scope"],
                        cwd=str(st_ws), capture_output=True, text=True, encoding="utf-8", timeout=180,
                    )
                    self.assertEqual(0, p_frz.returncode, p_frz.stdout + p_frz.stderr)

                    with mock.patch.object(rc, "REPO_ROOT", st_ws), mock.patch.object(rc, "FEATURES_DIR", "doc/features"):
                        # 9a) 尚未取得证据：仅冻结范围、无原生运行且无 pre-coding 调用事件 -> 观察端按原样输出拒签
                        p_obs_pre = subprocess.run(
                            ["node", str(obs_script_st), str(st_ws), "", "plan", "--feature", st_fid],
                            cwd=str(st_ws), capture_output=True, text=True, encoding="utf-8", timeout=120,
                        )
                        self.assertEqual(0, p_obs_pre.returncode, p_obs_pre.stdout + p_obs_pre.stderr)
                        obs_pre_doc = json.loads(p_obs_pre.stdout)
                        st_scope_pre = obs_pre_doc.get("standalone_scope") or {}
                        self.assertEqual("frozen", st_scope_pre.get("status"), obs_pre_doc)
                        self.assertEqual("feature", st_scope_pre.get("source"), obs_pre_doc)
                        self.assertIsNone(st_scope_pre.get("run_id"), obs_pre_doc)
                        self.assertIn("plan", st_scope_pre.get("phase_chain") or [], obs_pre_doc)
                        self.assertEqual(["plan.md"], st_scope_pre.get("requested_results"), obs_pre_doc)

                        facts_pre = rc.closure_facts(st_fid, "plan", {"kind": "phase", "phase": "plan"}, None)
                        self.assertFalse(facts_pre.get("target_closed"), facts_pre)
                        st_pre_out, st_pre_state, _ = _make_obs_case_dir("run-st-pre", st_fid, facts_pre, run_tag="run-st-pre")
                        self.assertFalse(rc._verify_coding_not_started_evidence(st_pre_out, st_pre_state, facts_pre)[0])
                        self.assertIsNone(rc.pop_conclude_request(
                            st_pre_out, state=dict(st_pre_state), facts=facts_pre,
                            closure_fn=lambda: rc.closure_facts(st_fid, "plan", {"kind": "phase", "phase": "plan"}, None),
                            current_segment="initial", current_turn=2,
                        ))

                        # 合法无 run 对照：无 goal-runs 目录但存在真实 pre-coding tool_use 时不强求凭空造 run
                        st_norun_out = root / "st-norun-out"
                        (st_norun_out / "cli-runtime" / "current").mkdir(parents=True)
                        (st_norun_out / "cli-runtime" / "current" / "events.jsonl").write_text(
                            json.dumps({"type": "tool_use", "tool": "read_file", "turn": 2}) + "\n", encoding="utf-8",
                        )
                        self.assertTrue(rc._verify_coding_not_started_evidence(
                            st_norun_out,
                            {"workspace": str(st_ws), "feature": st_fid, "cli_run_id": "current", "awaiting_turn": 2},
                            facts_pre,
                        )[0])

                        # 9b) 原生 --prepare-run -> --next（尚未到达 Plan）：重取 observe_target 确认真实 run_id，未绑定旧 facts 拒猜，未到 Plan 拒停
                        p_prun, prun_doc = _run_gme([
                            "--feature", st_fid, "--prepare-run", "--run-mode", "attended",
                            "--adapter", "codex", "--adapter-model", "offline-test-model",
                            "--adapter-provider", "offline-test-provider",
                            "--adapter-model-config", str(st_codex_cfg),
                            "--requirement-file", st_req.relative_to(st_ws).as_posix(),
                        ])
                        self.assertEqual(0, p_prun.returncode, p_prun.stdout + p_prun.stderr)
                        plan_run_id = prun_doc["run_id"]
                        p_nxt, cur_plan = _run_gme([
                            "--feature", st_fid, "--run-id", plan_run_id, "--run-mode", "attended", "--adapter", "codex", "--next",
                        ])
                        self.assertEqual(0, p_nxt.returncode, p_nxt.stdout + p_nxt.stderr)
                        ok_guess, msg_guess = rc._verify_coding_not_started_evidence(st_pre_out, st_pre_state, facts_pre)
                        self.assertFalse(ok_guess, "存在真实 goal-runs 后旧未绑定 facts 仍不得按目录数猜 run_id")
                        self.assertIn("run_id", msg_guess)

                        facts_mid = rc.closure_facts(st_fid, "plan", {"kind": "phase", "phase": "plan"}, None)
                        self.assertEqual("run", (facts_mid.get("standalone_scope") or {}).get("source"), facts_mid)
                        self.assertEqual(plan_run_id, (facts_mid.get("standalone_scope") or {}).get("run_id"), facts_mid)
                        self.assertFalse(facts_mid.get("target_closed"), facts_mid)
                        st_mid_out, st_mid_state, _ = _make_obs_case_dir("run-st-mid", st_fid, facts_mid, run_tag="run-st-mid")
                        self.assertIsNone(rc.pop_conclude_request(
                            st_mid_out, state=dict(st_mid_state), facts=facts_mid,
                            closure_fn=lambda: rc.closure_facts(st_fid, "plan", {"kind": "phase", "phase": "plan"}, None),
                            current_segment="initial", current_turn=2,
                        ))
                        self.assertIn("观察终点尚未到达", rc.read_state(st_mid_out)["last_conclude_rejected"]["reason"])

                        # 9c) 原生完成 Spec + Plan 到达 Plan（编码未启动）：重取 observe_target 原始输出原样交观察端 -> 放行
                        _advance_native_run(st_fid, st_req, plan_run_id, cur_plan)
                        p_obs_plan = subprocess.run(
                            ["node", str(obs_script_st), str(st_ws), "", "plan", "--feature", st_fid],
                            cwd=str(st_ws), capture_output=True, text=True, encoding="utf-8", timeout=120,
                        )
                        self.assertEqual(0, p_obs_plan.returncode, p_obs_plan.stdout + p_obs_plan.stderr)
                        obs_plan_doc = json.loads(p_obs_plan.stdout)
                        self.assertEqual("run", (obs_plan_doc.get("standalone_scope") or {}).get("source"), obs_plan_doc)
                        self.assertEqual(plan_run_id, (obs_plan_doc.get("standalone_scope") or {}).get("run_id"), obs_plan_doc)

                        facts_plan = rc.closure_facts(st_fid, "plan", {"kind": "phase", "phase": "plan"}, None)
                        self.assertTrue(facts_plan.get("target_closed"), facts_plan)
                        self.assertEqual([], facts_plan.get("target_missing"), facts_plan)
                        self.assertEqual(plan_run_id, (facts_plan.get("standalone_scope") or {}).get("run_id"), facts_plan)
                        st_plan_out, st_plan_state, _ = _make_obs_case_dir("run-st-plan", st_fid, facts_plan, run_tag="run-st-plan")
                        self.assertEqual(
                            (True, ""),
                            rc._verify_coding_not_started_evidence(st_plan_out, st_plan_state, facts_plan),
                        )
                        self.assertIsNotNone(rc.pop_conclude_request(
                            st_plan_out, state=dict(st_plan_state), facts=facts_plan,
                            closure_fn=lambda: rc.closure_facts(st_fid, "plan", {"kind": "phase", "phase": "plan"}, None),
                            current_segment="initial", current_turn=2,
                        ))

                        # 9d) 原生已进入编码（Plan 已闭环且原生 runtime 真实启动 coding harness_start）：重取 observe_target 原样交观察端 -> 拒签
                        cod_fid = "FEAT-STANDALONE-CODING"
                        cod_req = st_ws / "doc" / "features" / cod_fid / "req.md"
                        cod_req.parent.mkdir(parents=True, exist_ok=True)
                        cod_req.write_text("# 独立编码需求\n\n在 WalletMain 中实现首页余额展示刷新并完成编码实现。\n", encoding="utf-8")
                        p_cod_prep, _ = _run_gme([
                            "--feature", cod_fid, "--prepare-scope", "--completion-target", "request",
                            "--requested-phases", "spec,plan,coding",
                            "--requested-results", "plan.md", "--requested-results", "首页余额刷新编码实现",
                            "--impact-behavior-change", "false", "--impact-reason", "内部逻辑调整",
                            "--impact-basis", tkt.IMPACT_BASIS,
                            "--requirement-file", cod_req.relative_to(st_ws).as_posix(),
                        ])
                        self.assertEqual(0, p_cod_prep.returncode, p_cod_prep.stdout + p_cod_prep.stderr)
                        p_cod_frz = subprocess.run(
                            ["node", str(kt_js), "--project-root", str(st_ws), "--feature", cod_fid, "--freeze-scope"],
                            cwd=str(st_ws), capture_output=True, text=True, encoding="utf-8", timeout=180,
                        )
                        self.assertEqual(0, p_cod_frz.returncode, p_cod_frz.stdout + p_cod_frz.stderr)
                        p_cod_run, cod_run_doc = _run_gme([
                            "--feature", cod_fid, "--prepare-run", "--run-mode", "attended",
                            "--adapter", "codex", "--adapter-model", "offline-test-model",
                            "--adapter-provider", "offline-test-provider",
                            "--adapter-model-config", str(st_codex_cfg),
                            "--requirement-file", cod_req.relative_to(st_ws).as_posix(),
                        ])
                        self.assertEqual(0, p_cod_run.returncode, p_cod_run.stdout + p_cod_run.stderr)
                        cod_run_id = cod_run_doc["run_id"]
                        p_cod_nxt, cur_cod = _run_gme([
                            "--feature", cod_fid, "--run-id", cod_run_id, "--run-mode", "attended", "--adapter", "codex", "--next",
                        ])
                        self.assertEqual(0, p_cod_nxt.returncode, p_cod_nxt.stdout + p_cod_nxt.stderr)
                        _advance_native_run(cod_fid, cod_req, cod_run_id, cur_cod, stop_on_coding=True)
                        cod_events = (st_ws / "doc" / "features" / cod_fid / "goal-runs" / cod_run_id / "events.jsonl").read_text(encoding="utf-8")
                        self.assertIn('"phase":"coding"', cod_events.replace(" ", ""))

                        facts_cod = rc.closure_facts(cod_fid, "plan", {"kind": "phase", "phase": "plan"}, None)
                        self.assertTrue(facts_cod.get("target_closed"), facts_cod)
                        self.assertEqual(cod_run_id, (facts_cod.get("standalone_scope") or {}).get("run_id"), facts_cod)
                        st_cod_out, st_cod_state, _ = _make_obs_case_dir("run-st-cod", cod_fid, facts_cod, run_tag="run-st-cod")
                        ok_cod, msg_cod = rc._verify_coding_not_started_evidence(st_cod_out, st_cod_state, facts_cod)
                        self.assertFalse(ok_cod, f"原生已启动 coding 时不得放行编码前停测：{msg_cod}")
                        self.assertIn("coding", msg_cod)
                        self.assertIsNone(rc.pop_conclude_request(
                            st_cod_out, state=dict(st_cod_state), facts=facts_cod,
                            closure_fn=lambda: rc.closure_facts(cod_fid, "plan", {"kind": "phase", "phase": "plan"}, None),
                            current_segment="initial", current_turn=2,
                        ))
                        self.assertIn("coding", rc.read_state(st_cod_out)["last_conclude_rejected"]["reason"])

                # 10) R5 Rev17：以真实车案分流事件形状（live.jsonl 的 cli_run_started + events.jsonl 的 run_id 无 turn）核归属：
                #     ① 仅首轮 run_id 工具事件、第二轮无行动 -> 证据不足拒停；
                #     ② 缺归属（无 run_id 无 turn）或 run_id/turn 矛盾 -> 证据不足拒停；
                #     ③ 当轮 run_id 的 plan 工具事件 -> 通过；
                #     ④ 同窗或历史正式 DSH type="tool" + tool_input.command 触达 coding -> 一律拒停。
                car_out = root / "car-two-turn-out"
                car_out.mkdir(parents=True)
                car_facts = {"units": [], "standalone_scope": None}
                (car_out / "live.jsonl").write_text(
                    json.dumps({"seq": 5, "ts": "22:19:32", "type": "cli_run_started", "cli_run_id": "c2d553b54592489f", "turn": 1}) + "\n"
                    + json.dumps({"seq": 11, "ts": "22:22:53", "type": "cli_run_started", "cli_run_id": "719fca0ad2bb459d", "turn": 2}) + "\n",
                    encoding="utf-8",
                )
                # 10a) 聚合流只有第一轮 run_id 工具事件（无 turn），第二轮无行动 -> 不得充当第二轮正证
                (car_out / "events.jsonl").write_text(
                    json.dumps({"type": "tool", "run_id": "c2d553b54592489f", "tool_name": "pwsh",
                                "tool_input": {"command": "npx ts-node framework/harness/harness-runner.ts --feature sample --phase plan"}}) + "\n",
                    encoding="utf-8",
                )
                ok_old, msg_old = rc._verify_coding_not_started_evidence(
                    car_out, {"workspace": str(ws), "feature": "FEAT-CAR", "awaiting_turn": 2}, car_facts,
                )
                self.assertFalse(ok_old, f"聚合流旧轮 run_id（无 turn）不得充当第 2 轮正证：{msg_old}")
                # 10b) 无 run_id 无 turn 的未归属事件 -> 不得充当正证；run_id 与 turn 矛盾 -> 不得充当正证
                (car_out / "events.jsonl").write_text(
                    json.dumps({"type": "tool", "tool_name": "pwsh", "tool_input": {"command": "echo read"}}) + "\n"
                    + json.dumps({"type": "tool", "run_id": "c2d553b54592489f", "turn": 2, "tool_name": "pwsh",
                                  "tool_input": {"command": "echo mismatch"}}) + "\n",
                    encoding="utf-8",
                )
                self.assertFalse(rc._verify_coding_not_started_evidence(
                    car_out, {"workspace": str(ws), "feature": "FEAT-CAR", "awaiting_turn": 2}, car_facts,
                )[0], "无归属事件与 run_id/turn 矛盾事件均不得提供正证")
                # 10c) 当轮 run_id（无 turn）的正规 plan 工具事件 -> 通过
                (car_out / "events.jsonl").write_text(
                    json.dumps({"type": "tool", "run_id": "c2d553b54592489f", "tool_name": "pwsh",
                                "tool_input": {"command": "echo turn1"}}) + "\n"
                    + json.dumps({"type": "tool", "run_id": "719fca0ad2bb459d", "tool_name": "pwsh",
                                  "tool_input": {"command": "npx ts-node framework/harness/harness-runner.ts --feature sample --phase plan"}}) + "\n",
                    encoding="utf-8",
                )
                ok_cur, msg_cur = rc._verify_coding_not_started_evidence(
                    car_out, {"workspace": str(ws), "feature": "FEAT-CAR", "awaiting_turn": 2}, car_facts,
                )
                self.assertTrue(ok_cur, f"当轮 run_id 合法工具事件应通过：{msg_cur}")
                # 10d) 历史第一轮已触达 coding，即使第二轮有 plan 正证仍拒停
                (car_out / "events.jsonl").write_text(
                    json.dumps({"type": "tool", "run_id": "c2d553b54592489f", "tool_name": "pwsh",
                                "tool_input": {"command": "npx ts-node framework/harness/harness-runner.ts --feature sample --phase coding"}}) + "\n"
                    + json.dumps({"type": "tool", "run_id": "719fca0ad2bb459d", "tool_name": "pwsh",
                                  "tool_input": {"command": "npx ts-node framework/harness/harness-runner.ts --feature sample --phase plan"}}) + "\n",
                    encoding="utf-8",
                )
                ok_hist_cod, msg_hist_cod = rc._verify_coding_not_started_evidence(
                    car_out, {"workspace": str(ws), "feature": "FEAT-CAR", "awaiting_turn": 2}, car_facts,
                )
                self.assertFalse(ok_hist_cod, f"历史轮已进入 coding 仍须阻止停在编码前：{msg_hist_cod}")
                self.assertIn("coding", msg_hist_cod)
                # 10e) 同窗当轮 DSH type="tool" + tool_input.command 触达 coding -> 拒停
                (car_out / "events.jsonl").write_text(
                    json.dumps({"type": "tool", "run_id": "719fca0ad2bb459d", "tool_name": "pwsh",
                                "tool_input": {"command": "npx ts-node framework/harness/harness-runner.ts --feature sample --phase plan"}}) + "\n"
                    + json.dumps({"type": "tool", "run_id": "719fca0ad2bb459d", "tool_name": "pwsh",
                                  "tool_input": {"command": "npx ts-node framework/harness/harness-runner.ts --feature sample --phase coding"}}) + "\n",
                    encoding="utf-8",
                )
                ok_dsh, msg_dsh = rc._verify_coding_not_started_evidence(
                    car_out, {"workspace": str(ws), "feature": "FEAT-CAR", "awaiting_turn": 2}, car_facts,
                )
                self.assertFalse(ok_dsh, f"同窗正式 DSH type=tool + tool_input.command 触达 coding 不得放行：{msg_dsh}")
                self.assertIn("coding", msg_dsh)

                # 11) R5 Rev15：直接运行真实 observe_target.mjs（不 mock）：已准入零 CU 正常返回 not_frozen、无蓝图未冻结独立请求不吞错为缺蓝图
                if shutil.which("node"):
                    import test_knowledge_task as tkt  # noqa: PLC0415
                    obs_ws = tkt.make_project(root=root / "obs-real")
                    # 删去唯一 CU 目录制造“已准入零 CU”现场
                    cu_dir_rm = obs_ws / "doc" / "features" / tkt.BLUEPRINT / "balance-refresh"
                    if cu_dir_rm.exists():
                        shutil.rmtree(cu_dir_rm)
                    obs_script = Path(__file__).resolve().parents[2] / "test" / "scripts" / "observe_target.mjs"
                    p_zero = subprocess.run(
                        ["node", str(obs_script), str(obs_ws), tkt.BLUEPRINT, ""],
                        cwd=str(obs_ws), capture_output=True, text=True, encoding="utf-8", timeout=120,
                    )
                    self.assertEqual(0, p_zero.returncode, p_zero.stdout + p_zero.stderr)
                    zero_doc = json.loads(p_zero.stdout)
                    self.assertEqual("not_frozen", (zero_doc.get("standalone_scope") or {}).get("status"), zero_doc)
                    self.assertEqual([], zero_doc.get("units"), zero_doc)
                    # 无蓝图独立未冻结请求直接走同一原生入口，返回 standalone_scope.status=not_frozen 而非伪报 blueprint_missing
                    p_noblp = subprocess.run(
                        ["node", str(obs_script), str(obs_ws), "", "plan", "--feature", "standalone-unfrozen"],
                        cwd=str(obs_ws), capture_output=True, text=True, encoding="utf-8", timeout=120,
                    )
                    self.assertEqual(0, p_noblp.returncode, p_noblp.stdout + p_noblp.stderr)
                    noblp_doc = json.loads(p_noblp.stdout)
                    self.assertEqual("not_frozen", (noblp_doc.get("standalone_scope") or {}).get("status"), noblp_doc)
                    self.assertNotIn("blueprint_missing", noblp_doc.get("work_remaining_reasons") or [], noblp_doc)



