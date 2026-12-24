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
                    mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r, **_kw: r), \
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
                            mock.patch.object(rmc, "refresh_record", side_effect=lambda r, **_kw: r):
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
                        mock.patch.object(rmc, "refresh_record", side_effect=lambda r, **_kw: r):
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
                            mock.patch.object(rmc, "refresh_record", side_effect=lambda r, **_kw: r), \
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
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r, **_kw: r), \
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
                    "end_at": "story:local" if case_id == auto else "design_handoff",
                    "effective_end_at": "story:local" if case_id == auto else "design_handoff",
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
                end_cfg = {"kind": "design_handoff"} if case_id == car else run_multi_case.load_case_plan(case_id).end_at
                with mock.patch.object(rc, "REPO_ROOT", workspace):
                    return rc.closure_facts(
                        cases[case_id]["feature"], "intake",
                        end_cfg, None,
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

                # 5) 真实中性观察：缺原生投影/work_remaining 时 unknown=True -> 即使 target_closed=True 也不算 product_all_work_finished
                fake_native_unk = {
                    "framework_verified": True,
                    "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                    "units": [{
                        "change_unit_id": "cu-car",
                        "feature_id": cases[car]["feature"],
                        "design": {"verdict": "constructable", "issues": []},
                        "scope": {"status": "frozen"},
                        "phases": {},
                    }],
                    "work_remaining": None,
                    "work_remaining_reasons": ["native_status_unavailable"],
                }
                fake_native_rem = {
                    **fake_native_unk,
                    "work_remaining": True,
                    "work_remaining_reasons": ["construction_open"],
                }
                sb_rel = "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
                with mock.patch.object(end_target, "story_delivery", return_value={"ok":True,"problems":[],"review_status":"unverified_local_draft","review_verified":False,"story_sha256":None}), \
                        mock.patch.object(end_target, "blueprint_of", return_value="bp-car"):
                    with mock.patch.object(end_target, "observe_native", return_value=fake_native_unk):
                        obs_unk = end_target.observe(ws_car, "doc/features", cases[car]["feature"],
                                                     {"kind": "design_handoff"}, case=None, story_build=sb_rel)
                        self.assertTrue(obs_unk["reached"])
                        self.assertTrue(obs_unk["unknown"])
                        self.assertTrue(obs_unk["product_work_remaining"]["unknown"])
                    with mock.patch.object(rc, "observe_target", return_value=obs_unk):
                        closure_unk = _closure(car, ws_car, run_car)
                        self.assertTrue(closure_unk["target_closed"])
                        self.assertTrue(closure_unk["unknown"])
                        ok_u, _, _ = rc._conclude_allowed(rc.read_state(run_car), closure_unk, out_dir=run_car, reason_text="normal")
                        self.assertFalse(ok_u)

                    # 原生投影报告仍有待办（work_remaining=True）-> product_work_remaining.has_remaining=True，普通 conclude 拒收
                    with mock.patch.object(end_target, "observe_native", return_value=fake_native_rem):
                        obs_rem = end_target.observe(ws_car, "doc/features", cases[car]["feature"],
                                                     {"kind": "design_handoff"}, case=None, story_build=sb_rel)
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
                           requested_start_phase="intake", requested_end_at={"kind": "design_handoff"},
                           closure=closure_rem)
                (run_car / "reply.json").unlink(missing_ok=True)
                (run_car / "resume.json").unlink(missing_ok=True)
                (run_car / "live.jsonl").write_text(
                    json.dumps({"type": "cli_run_started", "cli_run_id": "cr-car-2", "turn": 2}) + "\n",
                    encoding="utf-8",
                )
                (run_car / "events.jsonl").write_text(
                    json.dumps({"type": "phase_verdict", "run_id": "cr-car-2", "phase": "blueprint", "verdict": "PASS"}) + "\n"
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
                    "end_at": {"kind": "design_handoff"},
                    "allow_beyond": False,
                }, ensure_ascii=False), encoding="utf-8")
                auth_sha = hashlib.sha256(auth_ref.read_bytes()).hexdigest()

                def fake_cp_and_conclude_invoke(cid, subcmd, *sub_args, suite=None):
                    buf = io.StringIO()
                    with mock.patch.object(rc, "_load_case", return_value=(
                        {"id": cid, "feature": cases[cid]["feature"],
                         "end_at": {"kind": "design_handoff"} if cid == car else {"kind": "story", "delivery": "local"}},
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
                        mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r, **_kw: r), \
                        mock.patch.object(run_multi_case, "invoke_case", side_effect=fake_cp_and_conclude_invoke), \
                        mock.patch.object(rc, "_load_case", return_value=(
                            {"id": car, "feature": cases[car]["feature"], "end_at": {"kind": "design_handoff"}},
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
                        mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r, **_kw: r), \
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
                            {"id": car, "feature": cases[car]["feature"], "end_at": {"kind": "design_handoff"}},
                            run_car, cases[car]["feature"])), \
                        mock.patch("builtins.print"):
                    with mock.patch.object(rc, "reading_facts", return_value={"state": "pending", "why": "draft figure unreviewed"}):
                        self.assertEqual(1, rc.cmd_conclude(car, "阅读未完尝试收工", run_id=cases[car]["run_id"]))
                    with mock.patch.object(rc, "reading_facts", return_value={"state": "complete", "items": []}):
                        self.assertEqual(0, rc.cmd_conclude(car, "全部核验通过", run_id=cases[car]["run_id"]))
                (run_car / rc.CONCLUDE_FILE).unlink(missing_ok=True)

                # 7) 系统类 update_inputs 前置条件 & gate_phase_ready('archived') 与远端冲突检测
                from ext_workspace import installed_package
                shutil.copytree(installed_package()/"doc/extensions", ws_auto/"doc/extensions",dirs_exist_ok=True)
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
                self.assertIn("design_handoff", why_cap)
                ok_deliv, _ = run_multi_case._end_at_allows_source_promotion({"effective_end_at": "delivery"})
                self.assertTrue(ok_deliv)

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

            # 1) R1: 原生 delivery_projection 返回 COMPLETED + complete=True + next_action=delivery_completed -> has_remaining=False；
            #    且即便 story_delivery 未关（target_closed=False），只要 reading=complete 且 product_status=known，正常收工允许
            with mock.patch.object(end_target, "story_delivery", return_value={"ok": False, "review_status": "missing", "review_verified": False, "story_sha256":None, "problems": ["缺失观察项"]}), \
                    mock.patch.object(end_target, "blueprint_of", return_value=None), \
                    mock.patch.object(end_target, "observe_native", return_value={
                        "framework_verified": True, "blueprint": None, "units": [],
                        "delivery_projection": {
                            "kind": "initial_design_delivery", "feature": "AR90006", "run_id": "run-1",
                            "status": "COMPLETED", "stage": "construction", "complete": True,
                            "next_action": "delivery_completed", "issues": [],
                            "current_disposition": {"completionEligible": True, "reasons": [], "workUnitResults": [{"status": "satisfied"}]},
                        },
                    }):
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

            # 2) 只换外层 end_at（blueprint vs design_handoff vs story:local）时，同一原生业务事实与 available_next 不变
            with mock.patch.object(end_target, "story_delivery", return_value={"ok": True, "review_status": "unverified_local_draft", "review_verified": False, "story_sha256":None, "problems": []}), \
                    mock.patch.object(end_target, "blueprint_of", return_value="bp-1"), \
                    mock.patch.object(end_target, "observe_native", return_value={
                        "framework_verified": True,
                        "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                        "work_remaining": True,
                        "work_remaining_reasons": ["construction_pending"],
                        "units": [{
                            "change_unit_id": "cu-1", "feature_id": "AR90006",
                            "design": {"verdict": "constructable", "issues": []},
                            "scope": {"status": "not_frozen"}, "phases": {},
                        }],
                    }):
                obs_bp = end_target.observe(
                    ws, "doc/features", "AR90006", {"kind": "blueprint"}, case=None, start_phase="intake",
                    story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
                obs_handoff = end_target.observe(
                    ws, "doc/features", "AR90006", {"kind": "design_handoff"}, case=None, start_phase="intake",
                    story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
                obs_story = end_target.observe(
                    ws, "doc/features", "AR90006", {"kind": "story", "delivery": "local"}, case=None, start_phase="intake",
                    story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
            self.assertTrue(obs_bp["reached"])
            self.assertTrue(obs_handoff["reached"])
            self.assertTrue(obs_story["reached"])
            self.assertFalse(obs_story["delivery"]["review_verified"])
            self.assertEqual(obs_bp["product_work_remaining"], obs_handoff["product_work_remaining"])
            self.assertEqual(obs_bp["available_next"], obs_story["available_next"])
            ok_unauth, _ = rc.product_all_work_finished({
                "target_closed": obs_story["reached"], "unknown": obs_story["unknown"],
                "product_status": obs_story["product_status"],
                "product_work_remaining": obs_story["product_work_remaining"],
                "reading": {"state": "complete", "items": []},
            })
            self.assertFalse(ok_unauth, "共同前缀工作仍未完结时不得凭到达 story 停点正常收工")

            # 0 CU 且无原生投影 -> unknown=True，即使 blueprint 覆盖已到达也不能伪造 work_remaining=False
            with mock.patch.object(end_target, "blueprint_of", return_value="bp-empty"), \
                    mock.patch.object(end_target, "observe_native", return_value={
                        "framework_verified": True,
                        "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                        "work_remaining": None,
                        "work_remaining_reasons": ["no_native_delivery_record"],
                        "units": [],
                    }):
                obs_zero_cu = end_target.observe(
                    ws, "doc/features", "AR90006", {"kind": "blueprint"}, case=None, start_phase="intake",
                    story_build="doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                )
            self.assertTrue(obs_zero_cu["reached"])
            self.assertTrue(obs_zero_cu["unknown"])
            self.assertIsNone(obs_zero_cu["product_work_remaining"]["has_remaining"])

            # 已有读回仍缺 completed_at 时不能算整次归档。
            from ext_workspace import installed_package
            shutil.copytree(installed_package()/"doc/extensions",ws/"doc/extensions",dirs_exist_ok=True)
            story_sha_r1 = hashlib.sha256((ws / "doc/features/AR90006/AR/story.md").read_bytes()).hexdigest()
            (ws / "doc/features/AR90006/AR/story-src/publish.json").write_text(json.dumps({
                "schema": 1,"feature":"AR90006","archive":{"id":"a1",
                "items":{"AR-design.md":{"local_sha256":story_sha_r1,"readback":{"sha256":story_sha_r1}}}},
            }), encoding="utf-8")
            sub_errs = end_target.story_submitted(ws, "doc/features", "AR90006", None)
            self.assertTrue(any("completed_at" in e for e in sub_errs), sub_errs)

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
                ("obs-bad-ea.json", json.dumps({**base_ref, "stop_kind": "observation_stop", "end_at": {"kind": "phase", "phase": "plan"}, "allow_beyond": False}), {}),
                ("obs-bad-ab.json", json.dumps({**base_ref, "stop_kind": "observation_stop", "end_at": {"kind": "design_handoff"}, "allow_beyond": "false"}), {}),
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
                "end_at": "design_handoff", "target_closed": True, "target_missing": [],
                "blueprint_id": "bp-1",
                "units": [{
                    "change_unit_id": "cu-1", "run_id": "gr-1",
                    "scope": {"status": "frozen", "run_id": "gr-1"},
                    "design": "constructable", "phases": {},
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
                "source": "user_chat_export", "end_at": {"kind": "design_handoff"}, "allow_beyond": False,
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

                # 6b) 配置 end_at 早于授权 auth_end_at（如配置 story:local、授权 design_handoff）即使 allow_beyond=True 也拒绝
                early_closure = {**closure, "end_at": {"kind": "story", "delivery": "local"}}
                early_rev_state = {**state, "closure": early_closure}
                (rev_dir / "state.json").write_text(json.dumps(early_rev_state), encoding="utf-8")
                auth_beyond = root / "auth-beyond.json"
                auth_beyond.write_text(json.dumps({
                    "stop_kind": "observation_stop", "suite_id": "s-wp", "case_id": "car-key-sharing",
                    "segment": "initial", "message": "至少到设计交接再停", "timestamp": "2026-12-15T10:30:00Z",
                    "source": "user_chat_export", "end_at": {"kind": "design_handoff"}, "allow_beyond": True,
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



    def test_s01_four_class_delivery_and_source_only_endpoints_and_legacy_phase_rejection(self) -> None:
        """S01 §5 完成条件 1：4 类离线工作区夹具对 delivery 仅在第 ④ 类返回 True，①②③ 均返回 False 并指出准确缺口；旧 phase:plan 清晰报错。"""
        with self.assertRaises(end_target.EndAtError) as err_phase:
            end_target.parse_end_at({"kind": "phase", "phase": "plan"}, where="test")
        self.assertIn("已退场", str(err_phase.exception))
        with self.assertRaises(end_target.EndAtError):
            end_target.parse_end_at("phase:spec", where="test")
        self.assertEqual({"kind": "delivery"}, end_target.parse_end_at("delivery", where="test"))
        self.assertEqual({"kind": "source_only"}, end_target.parse_end_at("source_only", where="test"))

        with tempfile.TemporaryDirectory(prefix="s01-4class-") as td:
            root = Path(td)
            fdir = root / "doc" / "features" / "ISSUE-206"
            (fdir / "inbox").mkdir(parents=True)
            (fdir / "inbox" / "数字车钥匙分享.docx").write_bytes(b"mock-docx")

            from ext_workspace import link_framework, installed_package
            import run_case as rc
            link_framework(root)
            shutil.copytree(installed_package() / "doc/extensions", root / "doc/extensions")
            cli = "doc/extensions/devops/base/skills/story/scripts/core/story-cli.mjs"
            old = fdir / "goal-runs/old/manifest.json"
            old.parent.mkdir(parents=True)
            old.write_text("{}", encoding="utf8")
            out_dir = root / "trace"
            out_dir.mkdir()
            event = out_dir / "events.jsonl"

            import phase_state
            feature = fdir.name
            src = root / "inputs with spaces" / feature
            src.mkdir(parents=True)
            (src / "spec.md").write_text("本次业务原件", encoding="utf8")
            relative = src.relative_to(root).as_posix()
            story = fdir / "AR/story.md"
            story.parent.mkdir()
            story.write_text("旧单保留稿", encoding="utf8")

            def invoke(*args):
                cmd = ["node", cli, "init", *args]
                result = subprocess.run(cmd, cwd=root, text=True, encoding="utf8", capture_output=True)
                return {"type": "tool", "tool_name": "pwsh", "tool_input": {"command": subprocess.list2cmdline(cmd)},
                        "tool_output": result.stdout, "tool_status": "completed" if not result.returncode else "error"}

            def observe(*calls, reached, status, request=""):
                event.write_text("".join(json.dumps(dict(call, tool_call_id=str(i))) + "\n"
                                         for i, call in enumerate(calls)), encoding="utf8")
                with mock.patch.object(rc, "REPO_ROOT", root):
                    result = rc.observe_target(feature, {"kind":"source_only"}, None, out_dir=out_dir, before=before,
                                               user_choice_evidence={"initial_requests":[{"text":request}]})
                self.assertEqual(reached, result["reached"], result["missing"])
                self.assertEqual(status, result["materials"]["status"])
                self.assertEqual(reached, result["materials"]["has_batch"])
                self.assertEqual(not reached, bool(result["missing"]))
                self.assertEqual("complete" if reached else "blocked", result["product_status"]["outcome"])
                progress = phase_state.derive_phase_state(root, feature, {"closure":result})
                self.assertEqual("source_acquired" if reached else "intake", progress["current_phase"])
                return result

            before = end_target.acquisition_snapshot(root, "doc/features")
            observe(reached=False, status="unavailable")
            bad = invoke(feature, "--source-dir", "missing", "--json")
            self.assertEqual("unavailable", json.loads(bad["tool_output"])["status"])
            observe(bad, reached=False, status="unavailable")
            bare_dir = invoke(relative + "/", "--json")
            self.assertFalse(json.loads(bare_dir["tool_output"])["ok"])
            self.assertIn("不能以目录名推断单号", bare_dir["tool_output"])
            observe(bare_dir, reached=False, status="unavailable")
            dir_out = f"doc/features/{feature}/materials/batch-dir"
            directory = invoke(relative + "/", "--out", dir_out, "--json")
            dir_payload = json.loads(directory["tool_output"])
            self.assertTrue(dir_payload["ok"], dir_payload)
            self.assertIsNone(dir_payload["feature"])
            observe(directory, reached=True, status="complete")
            before = end_target.acquisition_snapshot(root, "doc/features")
            named = invoke(feature, "--source-dir", relative, "--json")
            observe(named, reached=True, status="complete")
            wanted = f'/story init "{relative}"'
            observe(bad, named, reached=True, status="complete", request=wanted)
            both = f"/story init {feature} --source-dir missing\n" + wanted
            self.assertFalse(observe(bad, named, reached=False, status="unavailable", request=both)["unknown"])
            self.assertTrue(observe(bad, named, reached=False, status="unavailable")["unknown"])
            observe(named, reached=False, status="unavailable", request=both)
            new_missing = invoke(feature, "--source-dir", "missing", "--json")
            observe(named, new_missing, reached=False, status="unavailable")
            replay = invoke(feature, "--source-dir", relative)
            observe(named, new_missing, replay, reached=False, status="unavailable")
            before = end_target.acquisition_snapshot(root, "doc/features")
            separate = invoke(feature, "--source-dir", "absent", "--out", "separate", "--json")
            observe(separate, named, reached=False, status="unavailable")
            empty = root / "unfilled"
            empty.mkdir()
            observe(invoke(feature, "--source-dir", "unfilled"), named, reached=False, status="unavailable")
            wrong = invoke("OTHER", "--source-dir", relative, "--out", "outside", "--json")
            observe(wrong, named, reached=False, status="unavailable")
            bad_identity = dict(named, tool_input={"command": "node " + cli + " init inputs/OTHER --json"})
            observe(bad_identity, reached=False, status="unavailable")
            (empty / "spec.md").write_text("另一份材料", encoding="utf8")
            mismatched = dict(named, tool_input={"command": "node " + cli + " init ISSUE-206 --source-dir unfilled --json"})
            observe(mismatched, reached=False, status="unavailable")
            prior = old.read_bytes()
            old.write_text('{"edited":true}', encoding="utf8")
            blocked = observe(bad, named, reached=False, status="unavailable")
            self.assertIn(old.relative_to(root).as_posix(), blocked["materials"]["unexpected_changes"])
            old.write_bytes(prior)
            history = fdir / "blueprint/component-blueprint.yaml"
            history.parent.mkdir()
            history.write_text("旧稿", encoding="utf8")
            before = end_target.acquisition_snapshot(root, "doc/features")
            observe(directory, reached=True, status="complete")
            history.unlink()

            # 同一单分批交接：第三份成功不能代替缺失的第二份，原目录补齐后可以接续。
            before = end_target.acquisition_snapshot(root, "doc/features")
            first = invoke(feature, "--source-dir", relative, "--json")
            second = invoke(feature, "--source-dir", "additional", "--json")
            third = invoke(feature, "--source-dir", "unfilled", "--json")
            blocked = observe(first, second, third, reached=False, status="unavailable")
            self.assertIn("additional", str(blocked["missing"]))
            (root / "additional").mkdir()
            (root / "additional/note.md").write_text("补充要求", encoding="utf8")
            supplement = invoke(feature, "--source-dir", "additional", "--json")
            finished = observe(first, second, third, supplement, reached=True, status="complete")
            self.assertEqual(3, len(finished["materials"]["batches"]))

            before = end_target.acquisition_snapshot(root, "doc/features")
            out = "doc/features/ISSUE-206/materials/batch-known"
            fail = invoke(feature, "--out", out, "--json")
            observe(fail, reached=False, status="unavailable")
            (fdir / "inbox/story.md").write_text("本次业务原件", encoding="utf8")
            (fdir / "inbox/empty.txt").write_bytes(b"")
            before = end_target.acquisition_snapshot(root, "doc/features")
            partial = invoke(feature, "--out", out, "--json")
            obs = observe(partial, reached=True, status="partial")
            self.assertFalse(obs["materials"]["batches"][0]["reused"])
            self.assertFalse(obs["unknown"])
            before = end_target.acquisition_snapshot(root, "doc/features")
            plain = invoke(feature, "--out", out)
            obs = observe(plain, reached=True, status="partial")
            self.assertTrue(obs["materials"]["batches"][0]["reused"])
            with mock.patch.object(rc, "REPO_ROOT", root):
                retained = rc.closure_facts(feature, "intake", {"kind":"source_only"}, None,
                                            out_dir=out_dir, state={"acquisition_before":before}, user_choice_evidence={})
                self.assertTrue(retained["target_complete"], retained)
                self.assertEqual({}, rc.run_gates(feature, out_dir, retained))
                self.assertEqual({}, rc.build_phase_results(feature, "intake", {}, retained))
            self.assertFalse(end_target.observe(root, "doc/features", feature, {"kind":"delivery"},
                                                case=None, story_build="")["reached"])

            # ② 蓝图准入但工作单元未跑 work-unit-verifier（RUNNING / completionEligible=False / missing_evidence）
            native_2 = {
                "framework_verified": True, "blueprint_id": "ISSUE-206",
                "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                "delivery_projection": {
                    "kind": "initial_design_delivery", "feature": "ISSUE-206", "run_id": "r-2",
                    "status": "RUNNING", "stage": "construction", "complete": False,
                    "next_action": "construction", "issues": ["缺当前候选的独立验收原件"],
                    "current_disposition": {
                        "completionEligible": False, "reasons": ["缺当前候选的独立验收原件"],
                        "workUnitResults": [{"expectation_number": 1, "status": "missing_evidence", "actual": "未运行 work-unit-verifier"}],
                    },
                },
                "units": [{"change_unit_id": "cu-1", "feature_id": "ISSUE-206--cu-1", "design": {"verdict": "constructable", "issues": []}, "scope": {"status": "frozen"}, "phases": {}}],
                "work_remaining": True, "work_remaining_reasons": ["缺当前候选的独立验收原件"], "problems": [],
            }
            with mock.patch.object(end_target, "blueprint_of", return_value="ISSUE-206"), \
                    mock.patch.object(end_target, "observe_native", return_value=native_2):
                obs_2 = end_target.observe(root, "doc/features", "ISSUE-206", {"kind": "delivery"}, case=None, story_build="")
            self.assertFalse(obs_2["reached"])
            self.assertTrue(any("missing_evidence" in m or "RUNNING" in m for m in obs_2["missing"]), obs_2["missing"])

            # ③ work-unit-verifier 留有 counterexample（即使退出码 0 也不得放行）
            native_3 = {
                "framework_verified": True, "blueprint_id": "ISSUE-206",
                "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                "delivery_projection": {
                    "kind": "initial_design_delivery", "feature": "ISSUE-206", "run_id": "r-3",
                    "status": "HALTED", "stage": "construction", "complete": False,
                    "next_action": "construction", "issues": ["存在未关闭反例"],
                    "current_disposition": {
                        "completionEligible": False, "reasons": ["存在未关闭反例"],
                        "workUnitResults": [{"expectation_number": 2, "status": "counterexample", "actual": "日志打印了明文手机号"}],
                    },
                },
                "units": [{"change_unit_id": "cu-1", "feature_id": "ISSUE-206--cu-1", "design": {"verdict": "constructable", "issues": []}, "scope": {"status": "frozen"}, "phases": {}}],
                "work_remaining": True, "work_remaining_reasons": ["存在未关闭反例"], "problems": [],
            }
            with mock.patch.object(end_target, "blueprint_of", return_value="ISSUE-206"), \
                    mock.patch.object(end_target, "observe_native", return_value=native_3):
                obs_3 = end_target.observe(root, "doc/features", "ISSUE-206", {"kind": "delivery"}, case=None, story_build="")
            self.assertFalse(obs_3["reached"])
            self.assertTrue(any("counterexample" in m for m in obs_3["missing"]), obs_3["missing"])

            # 排除只验证（completion_target=verification）与只设计（completion_target=design）
            native_ver_only = {
                "framework_verified": True, "blueprint_id": "ISSUE-206",
                "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                "delivery_projection": {
                    "kind": "initial_design_delivery", "feature": "ISSUE-206", "run_id": "r-v",
                    "status": "COMPLETED", "stage": "construction", "complete": False,
                    "completion_target": "verification", "next_action": "verification_completed", "issues": [],
                    "current_disposition": {"completionEligible": True, "reasons": [], "workUnitResults": [{"status": "satisfied"}]},
                },
                "units": [], "work_remaining": True, "work_remaining_reasons": [], "problems": [],
            }
            with mock.patch.object(end_target, "blueprint_of", return_value="ISSUE-206"), \
                    mock.patch.object(end_target, "observe_native", return_value=native_ver_only):
                obs_v = end_target.observe(root, "doc/features", "ISSUE-206", {"kind": "delivery"}, case=None, story_build="")
            self.assertFalse(obs_v["reached"])
            self.assertTrue(any("仅验证" in m for m in obs_v["missing"]), obs_v["missing"])

            # ④ 3.1 delivery 完整闭环：仅此处返回 True，且显式标注不签 B7/B8/受管 I8
            native_4 = {
                "framework_verified": True, "blueprint_id": "ISSUE-206",
                "blueprint": {"status": "ok", "admitted": True, "projection": "valid"},
                "delivery_projection": {
                    "kind": "initial_design_delivery", "feature": "ISSUE-206", "run_id": "r-4",
                    "status": "COMPLETED", "stage": "construction", "complete": True,
                    "next_action": "delivery_completed", "issues": [],
                    "current_disposition": {
                        "completionEligible": True, "reasons": [],
                        "verificationComplete": True,
                        "workUnitResults": [
                            {"expectation_number": 1, "status": "satisfied", "actual": "车钥匙卡片展示与分享入口闭环"},
                            {"expectation_number": 2, "status": "satisfied", "actual": "日志脱敏与短值原样返回单测通过"},
                        ],
                    },
                },
                "units": [{
                    "change_unit_id": "cu-1", "feature_id": "ISSUE-206--cu-1",
                    "design": {"verdict": "constructable", "issues": []},
                    "scope": {"status": "frozen", "run_id": "r-cu-1"},
                    "work_unit_evidence": {"completionEligible": True, "reasons": [], "workUnitResults": [{"status": "satisfied"}]},
                    "phases": {},
                }],
                "work_remaining": False, "work_remaining_reasons": [], "problems": [],
            }
            native_4["run_id"] = "r-4"
            dp = native_4["delivery_projection"]
            dp.update(request_run_id="r-4", owned_runs={"ISSUE-206--cu-1": "r-cu-1"},
                      run_end={"run_id":"r-4", "status":"COMPLETED"})
            dp["current_disposition"]["run_id"] = "r-4"
            for row in dp["current_disposition"]["workUnitResults"]:
                row["evidence"] = ["result.md"]
            cu = native_4["units"][0]
            cu["work_unit_evidence"].update(run_id="r-cu-1", candidateSha256="a"*64, verificationComplete=True,
                                             workUnitResults=[dp["current_disposition"]["workUnitResults"][0]])
            with mock.patch.object(end_target, "blueprint_of", return_value="ISSUE-206"), \
                    mock.patch.object(end_target, "observe_native", return_value=native_4):
                obs_4 = end_target.observe(root, "doc/features", "ISSUE-206", {"kind": "delivery"}, case=None, story_build="", run_id="r-4")
            self.assertTrue(obs_4["reached"], obs_4["missing"])
            self.assertEqual([], obs_4["missing"])
            self.assertIn("B8_same_version_review", obs_4["unverified_upstream_boundaries"])
            def reached():
                return end_target._evaluate_delivery(native_4, "ISSUE-206", "r-4")[0]
            for patch in ({"run_end": {"status":"COMPLETED","completion_target":"design","run_id":"r-4"}},
                          {"kind":"goal_run", "status":"CHAIN_SLICE_COMPLETED"}, {"run_id":"old"},
                          {"current_disposition":{"completionEligible":True}}, {"owned_runs": {}}):
                with mock.patch.dict(dp, patch):
                    self.assertFalse(reached(), patch)
            with mock.patch.dict(cu, work_unit_evidence=None):
                self.assertFalse(reached())
            with mock.patch.dict(native_4, units=[]), mock.patch.dict(dp, owned_runs={}):
                self.assertFalse(reached())
                with mock.patch.dict(dp["current_disposition"], candidateSha256="b"*64):
                    self.assertTrue(reached(), "合法未拆分工程")


    def test_s01_observe_target_is_strictly_read_only_and_checks_isolated_framework(self) -> None:
        """S01 §5 完成条件 2：observe_target.mjs 运行前后被测目录无任何文件、时间戳或字节变化，缺隔离 framework 时明确报不可核。"""
        if not shutil.which("node"):
            self.skipTest("需要 node")
        from ext_workspace import link_framework  # noqa: PLC0415

        obs_script = Path(__file__).resolve().parents[2] / "test" / "scripts" / "observe_target.mjs"
        with tempfile.TemporaryDirectory(prefix="s01-ro-") as td:
            root = Path(td)
            # 1) 缺隔离 framework -> framework_verified=False，不得回落维护仓
            empty_ws = root / "no-fw"
            empty_ws.mkdir()
            p_no_fw = subprocess.run(
                ["node", str(obs_script), str(empty_ws), "", "", "--feature", "ISSUE-206"],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(0, p_no_fw.returncode, p_no_fw.stderr)
            d_no_fw = json.loads(p_no_fw.stdout)
            self.assertFalse(d_no_fw["framework_verified"])
            self.assertTrue(d_no_fw["problems"])

            # 2) 接入固定包 framework 的干净工作区（无 goal-runs 初态）-> 不抛异常、前后零写盘
            ws = root / "linked-ws"
            link_framework(ws)
            (ws / "doc" / "features" / "ISSUE-206" / "inbox").mkdir(parents=True)
            (ws / "doc" / "features" / "ISSUE-206" / "inbox" / "notes.md").write_text("# req\n", encoding="utf-8")

            def _snapshot(base: Path) -> list[tuple[str, int, int, str]]:
                items = []
                for p in sorted(base.rglob("*")):
                    if "framework" in p.relative_to(base).parts[:1]:
                        continue
                    if p.is_file():
                        st = p.stat()
                        items.append((p.relative_to(base).as_posix(), st.st_size, st.st_mtime_ns,
                                      hashlib.sha256(p.read_bytes()).hexdigest()))
                return items

            before = _snapshot(ws)
            p_ok = subprocess.run(
                ["node", str(obs_script), str(ws), "", "", "--feature", "ISSUE-206"],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            after = _snapshot(ws)
            self.assertEqual(0, p_ok.returncode, p_ok.stderr)
            self.assertEqual(before, after, "observe_target.mjs 运行后改变了被测目录文件或时间戳")
            doc = json.loads(p_ok.stdout)
            self.assertTrue(doc["framework_verified"])
            self.assertIsNone(doc["delivery_projection"])
            self.assertIsNone(doc["materials"])

            # 真受理、真实当前候选与原生投影。工具边界仅用本地 JS 语法检查，未执行应用编译。
            import run_case as rc
            from ext_workspace import git_init_excluding_framework
            git_init_excluding_framework(ws)
            harness = ws / "framework/harness"
            source = "01-Product/app/src/main/ets/simple.js"
            file = ws / source
            file.parent.mkdir(parents=True)
            file.write_text("module.exports = 42;\n", encoding="utf8")
            (ws / "build-profile.json5").write_text(json.dumps({
                "app": {"products": [{"name": "default"}]},
                "modules": [{"name":"app", "srcPath":"./01-Product/app"}]}), encoding="utf8")
            subprocess.run(["git", "add", "framework.config.json", source, "build-profile.json5"], cwd=ws, check=True)
            subprocess.run(["git", "-c", "user.name=Offline", "-c", "user.email=offline@example.org",
                            "commit", "-qm", "base"], cwd=ws, check=True)
            cmd = ["node", "-r", "ts-node/register/transpile-only", "scripts/goal-mode-entry.ts",
                   "--prepare-run", "--run-mode", "attended", "--project-root", str(ws),
                   "--feature", "ISSUE-206", "--requirement", "开发本地功能", "--adapter", "claude"]
            result = subprocess.run(cmd, cwd=harness, capture_output=True, text=True, encoding="utf8")
            self.assertEqual(0, result.returncode, result.stderr)
            received = json.loads(result.stdout)
            self.assertEqual("goal_run_prepared", received["type"])
            out = root / "run"
            out.mkdir()
            evt = {"run_id": "outer", "type": "tool", "tool_call_id": "p", "tool_name": "pwsh",
                   "tool_status": "completed", "tool_input": {"command": subprocess.list2cmdline(cmd)},
                   "tool_output": result.stdout}
            stream = out / "events.jsonl"
            stream.write_text(json.dumps(evt), encoding="utf8")

            def inspect():
                snap = _snapshot(ws)
                with mock.patch.object(rc, "REPO_ROOT", ws):
                    facts = rc.closure_facts("ISSUE-206", "intake", {"kind":"delivery"}, None, out_dir=out,
                                             state={"run_id":"outer"}, user_choice_evidence={})
                self.assertEqual(snap, _snapshot(ws))
                return facts

            waiting = inspect()
            self.assertEqual(received["run_id"], waiting["maison_run_id"], waiting)
            self.assertFalse(waiting["target_closed"])
            run_dir = Path(received["run_dir"])
            check = subprocess.run(["node", "--check", source], cwd=ws, capture_output=True)
            (run_dir / "compile.txt").write_bytes(check.stderr + f"exit={check.returncode}".encode())
            # 给出工具事件原件。当前候选、直接检查的适用性、证据有效期和整体结论全部由 Maison 计算。
            tool = r"""
            const fs = require('node:fs'), path=require('node:path'), crypto=require('node:crypto');
            const [root, run, source] = process.argv.slice(1);
            const dir = path.dirname(run);
            const manifest = JSON.parse(fs.readFileSync(run));
            const id = manifest.run_id;
            const util = name=>require('./scripts/utils/'+name+'.ts');
            const candidate = util('work-unit-completion').captureWorkUnitCandidate(root, manifest.feature, id);
            const targets=[source];
            const inputs=util('request-execution-inputs').readRequestExecutionInputs(root, path.join(root,'framework'), 'compile', targets);
            if (!inputs) throw Error('cannot observe inputs');
            const log=path.join(dir,'events.jsonl');
            const emit = event => fs.appendFileSync(log,JSON.stringify({ ...event,ts:new Date().toISOString(), run_id:id })+'\n');
            emit({type:'run_start',phase_chain:[]});
            emit({type:'work_unit_start',completion_target:'direct',required_operations:['compile']});
            const tool = {invoke_id:'compile-1',phase:'compile',work_unit_evidence_tool:'compile',candidate_sha256:candidate};
            const ref=path.relative(root,path.join(dir,'compile.txt')).replaceAll('\\','/');
            const sha256=crypto.createHash('sha256').update(fs.readFileSync(path.join(root,ref))).digest('hex');
            emit({...tool,type:'harness_start'});
            emit({...tool,type:'harness_end',work_unit_tool_result:{operation:'compile',invoke_id:tool.invoke_id,executed:true,successful:process.argv[4] === "0",
             evidence:[{path:ref,sha256}],binding:{targets,execution_sha256:inputs.sha256}}});
            emit({type:'run_end',status:'COMPLETED',completion_target:'request'});
            """
            built = subprocess.run(cmd[:3] + ["-e", tool, str(ws), received["manifest"], source, str(check.returncode)],
                                   cwd=harness, capture_output=True, text=True, encoding="utf8")
            self.assertEqual(0, built.returncode, built.stderr)
            closed = inspect()
            self.assertTrue(closed["target_closed"], closed)
            self.assertTrue(closed["engineering_completed"])
            self.assertEqual({}, rc.run_gates("ISSUE-206", out, closed))
            self.assertNotIn("story", rc.build_phase_results("ISSUE-206", "intake", {}, closed))
            # 仅查询旧单不签本轮完成。
            stream.write_text(json.dumps({**evt, "tool_input":{"command": "node scripts/goal-status.ts --json"}}),
                              encoding="utf8")
            self.assertFalse(inspect()["target_closed"])
            stream.write_text(json.dumps(evt), encoding="utf8")
            log = run_dir / "events.jsonl"
            raw = log.read_text(encoding="utf8")
            for target in ("design", "verification"):
                log.write_text(raw.replace('"completion_target":"request"', '"completion_target":"' + target + '"'),
                               encoding="utf8")
                observed = inspect()
                self.assertFalse(observed["target_closed"])
                self.assertIn(target, str(observed["target_missing"]))
            log.write_text(raw, encoding="utf8")
            file.write_text("module.exports = 17;\n", encoding="utf8")
            self.assertFalse(inspect()["target_closed"], "候选改变后不能借用旧验收")


    def test_s01_cases_zero_leak_and_phase_state_and_measure_run_31_events(self) -> None:
        """S01 §5 完成条件 3：两套 case.yaml 通过加载与零泄题扫描；phase_state 与 measure_run 识别 3.1 进度与事件。"""
        import yaml  # noqa: PLC0415
        import measure_run  # noqa: PLC0415
        import phase_state  # noqa: PLC0415

        forbidden_tokens = (
            "/story init", "spec.md", "plan.md", "phase:", "WalletMain", "AccountManager",
            "CommFunc", "SEC-01", "OBS-02", "security-privacy.md", "observability.md", "work-unit-verifier",
        )
        for case_id, exp_end in (("car-key-sharing", {"kind": "delivery"}), ("auto-topup", {"kind": "story", "delivery": "local"})):
            plan = run_multi_case.load_case_plan(case_id)
            self.assertEqual("intake", plan.start_phase, case_id)
            self.assertEqual(exp_end, plan.end_at, case_id)
            raw_yaml = yaml.safe_load((Path(__file__).resolve().parents[1] / "cases" / case_id / "case.yaml").read_text(encoding="utf-8"))
            prompt = str(raw_yaml.get("prompt") or "")
            self.assertTrue(prompt.strip(), case_id)
            for tok in forbidden_tokens:
                self.assertNotIn(tok, prompt, f"{case_id} 起手 prompt 泄露了「{tok}」")
            # interaction-script 保留业务原话且不强绑旧 story_gate / 固定 expected_turn
            self.assertTrue(plan.interaction_script, case_id)
            for item in plan.interaction_script:
                self.assertIsNone(item["expected_kind"], f"{case_id}/{item['id']} 不应由旧 story_gate 指挥")
                self.assertIsNone(item["expected_turn"], f"{case_id}/{item['id']} 不应由固定回合次序指挥")

        # phase_state 脱离 state.json，按 3.1 观测递进
        with tempfile.TemporaryDirectory(prefix="s01-ps-") as td:
            ws = Path(td)
            self.assertEqual("intake", phase_state.derive_phase_state(ws, "ISSUE-206", {})["current_phase"])
            self.assertEqual("source_acquired", phase_state.derive_phase_state(
                ws, "ISSUE-206", {"closure": {"materials": {"has_batch": True}}}
            )["current_phase"])
            self.assertEqual("blueprint", phase_state.derive_phase_state(
                ws, "ISSUE-206", {"closure": {"blueprint": {"status": "ok", "admitted": False}}}
            )["current_phase"])
            self.assertEqual("construction", phase_state.derive_phase_state(
                ws, "ISSUE-206", {"closure": {"delivery_projection": {"kind": "initial_design_delivery", "stage": "construction", "status": "RUNNING", "complete": False}}}
            )["current_phase"])
            self.assertEqual("construction", phase_state.derive_phase_state(
                ws, "ISSUE-206", {"closure": {"delivery_projection": {"kind": "initial_design_delivery", "stage": "construction", "status": "COMPLETED", "complete": True, "next_action": "delivery_completed"}}}
            )["current_phase"])

            self.assertEqual("completed", phase_state.derive_phase_state(
                ws, "ISSUE-206", {"closure": {"engineering_completed": True}})["current_phase"])

            events = [
                {"type": "usage", "usage": {"input": 0, "cache_read": 33, "context_total": 512}},
                {"type": "usage", "context_tokens": 1024},
                {"type": "usage", "input_tokens": 22, "new_input_tokens": 5},
            ]
            def command(key, cmd, result=None, **kw):
                events.append({"type": "tool", "tool_call_id": key, "tool_name": "pwsh",
                               "tool_input": {"command": cmd}, "tool_status": "started"})
                if result is not None:
                    events.append({"type": "tool", "tool_call_id": key, "tool_status": "completed",
                                   "tool_output": result, **kw})
            for i, text in enumerate(("Write-Output 'fetch-source.mjs'", "Write-Output 'archive-story.mjs'",
                                      "Write-Output work-unit-verifier", "cat fetch-source.mjs", "node --check archive-story.mjs")):
                command(str(i), text, "text")
            command("f", "node hook-runner.mjs fetch-source.mjs", {"status":"success", "materialization":"file"})
            events.append(events[-1])
            command("a", "node archive-story.mjs", {"status":"success", "receipt":"file"}, source_truncated=True)
            command("prepared", "npm --prefix framework/harness run check:component-blueprint -- --prepare-source",
                    {"status":"PREPARED","external_source":{"materialization":"file","materialization_sha256":"f"*64}})
            command("v", "npx ts-node scripts/goal-mode-entry.ts --next",
                    {"type":"phase_execute_request","run_id":"r","phase":"work-unit-verifier","attempt_id":"a"})
            got = {"type":"goal_session_report_received","run_id":"r","observation":{"invoke_id":"v","settled":True,
                   "invocation":{"phase":"work-unit-verifier","invoke_id":"v","type":"agent_invoke_end","status":"passed"}}}
            wire = ("& 'C:/Program Files/node.exe' 'framework/harness/node_modules/ts-node/dist/bin.js' "
                    "'--transpile-only' '--project' 'framework/harness/tsconfig.json' "
                    "'framework/harness/scripts/goal-mode-entry.ts' '--feature' 'ISSUE-206' '--run-id' 'r' ")
            command("v2", wire + "'--execute-request'", got)
            command("v3", "npx ts-node scripts/goal-mode-entry.ts --report-result file", {**got, "duplicate":True})
            archive = {"status":"archived", "receipt":"reports/receipt.json", "document":"AR/story.md"}
            for i in range(2):
                command("pub"+str(i), "npm run check:component-blueprint -- --deliver-publication", archive)
            command("open", "node archive-story.mjs")
            path = ws / "events.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in events), encoding="utf8")
            m = measure_run.measure(path)
            actions = m["native_3_1_actions"]
            self.assertEqual((1, 1, 1, 1), tuple(actions["fetch_source"][k] for k in ("started","ended","valid","accepted")))
            self.assertEqual((2, 1, 0, 1), tuple(actions["archive_story"][k] for k in ("started","ended","valid","accepted")))
            self.assertEqual((1, 1, 1), tuple(actions["work_unit_verifier"][k] for k in ("issued","started","accepted")))
            self.assertIsNone(m["first_effective_decision_input"]["decision_event_index"])
            self.assertIsNone(m["first_effective_decision_input"]["cumulative_input_tokens_before"])
            self.assertEqual([512, 1024], m["parent_input"]["context_snapshots"])
            self.assertEqual(1, m["parent_input"]["unknown_input_events"])
            self.assertEqual({"input_tokens":22, "cache_read_tokens":33, "new_input_tokens":5}, m["parent_input"]["observed_tokens"])
            self.assertIsNone(m["parent_input"]["input_tokens"])

            events.clear()
            events.append({"type": "usage", "usage": {"input": 0, "cache_read": 75, "context_total": 108}})
            for i in range(2):
                events.append({"type": "tool", "tool_call_id": "rd" + str(i), "tool_name": "read",
                               "tool_input": {"file_path": "doc/a.md"}, "tool_status": "completed",
                               "tool_output": "说明"})
            command("choose", "node story-cli.mjs decide --feature SAMPLE",
                    {"ok":True, "idempotent":False, "answer":{"basis":"facts","choice":"accept"},
                     "gate":{"decision":"accept"}})
            events.append({"type":"usage", "input_tokens":50})
            path.write_text("".join(json.dumps(r) + "\n" for r in events), encoding="utf8")
            selection = measure_run.measure(path)["first_effective_decision_input"]
            self.assertEqual(1, selection["first_tool_event_index"])
            self.assertEqual(3, selection["decision_event_index"])
            self.assertEqual(0, selection["cumulative_input_tokens_before"])
            self.assertEqual(75, selection["cache_read_tokens_before"])
            self.assertIsNone(selection["new_input_tokens_before"])
            self.assertEqual(1, selection["repeated_reads"])


class Batch2ObservationClockAndWaitingTests(unittest.TestCase):
    """7.4：时钟分离、渠道应传集诚实核对、直接请求出版态不误标 not_applicable 与无问缺原生投影诊断。"""

    def test_phase_state_separates_draft_seen_from_official_story_done_at(self) -> None:
        import phase_state  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="ps-74-") as td:
            ws = Path(td)
            custom_story = ws / "doc/reports/request/r1/story/AR/story.md"
            custom_story.parent.mkdir(parents=True)
            custom_story.write_text("# 实际输出根草稿\n", encoding="utf-8")

            # 1) 仅有非空本地草稿（实际输出根优先）、无原生接收：只记 story_draft_seen_at，绝不写 story_done_at
            st1 = phase_state.derive_phase_state(
                ws, "AR90001",
                {"closure": {"publish_state": {"state": "known", "required": True, "complete": False,
                                               "review_required": True, "review_verified": False,
                                               "output_root": "doc/reports/request/r1/story"}}},
                observed_at="2026-12-20 09:04:37",
            )
            self.assertEqual("2026-12-20 09:04:37", st1.get("story_draft_seen_at"))
            self.assertIsNone(st1.get("story_done_at"))

            # 2) 同一请求获原生正式接收且独立审读已证：才记 story_done_at
            st2 = phase_state.derive_phase_state(
                ws, "AR90001",
                {
                    "story_draft_seen_at": st1["story_draft_seen_at"],
                    "closure": {"publish_state": {"state": "known", "required": True, "complete": True,
                                                   "review_required": True, "review_verified": True,
                                                   "output_root": "doc/reports/request/r1/story"}},
                },
                observed_at="2026-12-20 09:12:00",
            )
            self.assertEqual("2026-12-20 09:04:37", st2.get("story_draft_seen_at"))
            self.assertEqual("2026-12-20 09:12:00", st2.get("story_done_at"))

            # 3) 旧记录已有 story_done_at：原样保留当时含义
            st_legacy = phase_state.derive_phase_state(
                ws, "AR90001",
                {"story_done_at": "2026-12-13 23:52:31", "closure": {}},
                observed_at="2026-12-20 10:00:00",
            )
            self.assertEqual("2026-12-13 23:52:31", st_legacy.get("story_done_at"))

    def test_story_submitted_rejects_channel_extra_and_missing_local_original(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sub-74-") as td:
            root = Path(td)
            story_path = root / "doc/features/AR90001/AR/story.md"
            story_path.parent.mkdir(parents=True)
            story_bytes = b"# AR90001 Story\n"
            story_path.write_bytes(story_bytes)
            story_sha = hashlib.sha256(story_bytes).hexdigest()

            sys_dir = root / "req-sys"
            (sys_dir / "AR90001" / "attachments").mkdir(parents=True)
            (sys_dir / "AR90001" / "design.md").write_bytes(story_bytes)
            fake_att_sha = hashlib.sha256(b"fake").hexdigest()
            (sys_dir / "AR90001" / "attachments" / "extra.png").write_bytes(b"fake")
            (sys_dir / "AR90001" / "attachments" / "missing-local.svg").write_bytes(b"fake")

            fake_cli = root / "fake-cli.mjs"
            fake_cli.write_text(
                "console.log(JSON.stringify({"
                "pending: null,"
                "last_confirmed: {"
                "  kind: 'archive', completed_at: '2026-12-20T09:00:00Z',"
                "  items: {"
                f"    'AR-design.md': {{ local_sha256: '{story_sha}', readback: {{ sha256: '{story_sha}' }} }},"
                f"    'extra.png': {{ local_path: 'AR/attachments/extra.png', local_sha256: '{fake_att_sha}', readback: {{ sha256: '{fake_att_sha}' }} }},"
                f"    'missing-local.svg': {{ local_path: 'AR/figures/publish/missing-local.svg', local_sha256: '{fake_att_sha}', readback: {{ sha256: '{fake_att_sha}' }} }}"
                "  }"
                "}"
                "}));\n",
                encoding="utf-8",
            )
            errs = end_target.story_submitted(
                root, "doc/features", "AR90001", sys_dir,
                story_build="fake-cli.mjs",
                native_publication={
                    "attachments": [
                        {"remote_name": "missing-local.svg", "path": "doc/features/AR90001/AR/figures/publish/missing-local.svg", "sha256": fake_att_sha},
                    ],
                },
            )
            joined = "\n".join(errs)
            self.assertIn("渠道多报附件", joined, errs)
            self.assertIn("extra.png", joined, errs)
            self.assertIn("缺少可读本地原件", joined, errs)
            self.assertIn("missing-local.svg", joined, errs)

    def test_delivery_observe_preserves_direct_request_pub_state_and_host_wait_diagnosis(self) -> None:
        with tempfile.TemporaryDirectory(prefix="obs-74-") as td:
            root = Path(td)
            # 1) 完整开发缺原生 run，但有真实 direct request 出版态（required=true, complete=false）-> 不误报 not_applicable
            fake_native_direct = {
                "framework_verified": True,
                "delivery_projection": None,
                "story_publication": {
                    "request_file": "doc/reports/request/r1/component-design/request.json",
                    "source": "direct_request",
                    "state": "pending",
                    "required": True,
                    "complete": False,
                    "review_required": True,
                    "review_verified": False,
                    "archive_pending": False,
                    "output_root": "doc/features/ISSUE-206",
                    "document": "doc/features/ISSUE-206/AR/story.md",
                    "result_status": None,
                    "attachments": [],
                },
                "blueprint": {"status": "ok", "admitted": True},
                "units": [],
                "problems": [],
            }
            with mock.patch.object(end_target, "observe_native", return_value=fake_native_direct):
                obs = end_target.observe(root, "doc/features", "ISSUE-206", {"kind": "delivery"},
                                         case=None, story_build="story-cli.mjs")
            self.assertEqual("known", obs["publish_state"]["state"], obs["publish_state"])
            self.assertTrue(obs["publish_state"]["required"])
            self.assertFalse(obs["publish_state"]["complete"])

            # 2) 完整开发既无原生 run 也无请求 -> publish_state 明示 unknown，不是 not_applicable
            fake_native_missing = {
                "framework_verified": True, "delivery_projection": None,
                "story_publication": {"state": "unknown", "error": "missing_native_request"},
                "blueprint": {"status": "missing", "admitted": False}, "units": [], "problems": [],
            }
            with mock.patch.object(end_target, "observe_native", return_value=fake_native_missing):
                obs_unk = end_target.observe(root, "doc/features", "ISSUE-206", {"kind": "delivery"},
                                             case=None, story_build="story-cli.mjs")
            self.assertEqual("unknown", obs_unk["publish_state"]["state"], obs_unk["publish_state"])

            # 3) control_payload：无业务提问 + 缺原生运行投影 + 剩余工作未知 -> 明示缺失项与现有未审稿，隔离与交付资格分列
            suite = {
                "suite_id": "s-74", "status": "awaiting_reply",
                "case_states": {
                    "car-key-sharing": {
                        "case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "r1",
                        "status": run_multi_case.WAITING_STATUS,
                        "story_draft_seen_at": "2026-12-20 09:04:37",
                        "story_done_at": None,
                        "last_awaiting": {"kind": "story_gate", "turn": 1, "no_question": True, "prompt_complete": True},
                        "closure": {
                            "end_at": {"kind": "delivery"}, "target_closed": False, "unknown": True,
                            "delivery_projection": None,
                            "product_work_remaining": {"known": False, "unknown": True, "has_remaining": None, "reasons": ["native_work_remaining_unknown"]},
                            "publish_state": obs["publish_state"],
                            "target_missing": ["需求 ISSUE-206 尚未产生可核的本次原生运行投影"],
                        },
                        "isolation": {"contaminated": False, "pending_host_check": []},
                    },
                },
            }
            payload = run_multi_case.control_payload(suite, read_only=True)
            case_view = payload["cases"][0]
            self.assertEqual("clean", case_view["isolation_qualification"])
            self.assertEqual("unknown", case_view["delivery_qualification"])
            diag = case_view.get("host_wait_diagnosis")
            self.assertIsNotNone(diag)
            self.assertEqual("missing_native_projection", diag["category"])
            self.assertIn("native_delivery_projection", diag["missing_items"])
            self.assertIn("story_publication_incomplete", diag["missing_items"])
            self.assertEqual("2026-12-20 09:04:37", diag["existing_draft"]["draft_seen_at"])
            self.assertIsNone(diag["existing_draft"]["official_accepted_at"])
            self.assertEqual("host_action_required", payload["next_action"])
