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

                ref = root / "early-auth.md"
                ref.write_text("用户明确授权本案提前收尾\n", encoding="utf-8")
                self.assertEqual(0, rc.cmd_conclude("auto-topup", "用户授权提前结束",
                                                    run_id="run-1", early_end_ref=str(ref)))
                self.assertTrue((out_dir / rc.CONCLUDE_FILE).exists())
                saved = json.loads((out_dir / rc.CONCLUDE_FILE).read_text(encoding="utf-8"))
                self.assertEqual(str(ref.resolve()), saved["early_end_ref"]["path"])

            # 2) 初段待续（awaiting_next_segment=True）即使 target_closed=True，正常 conclude 仍拒绝
            (out_dir / rc.CONCLUDE_FILE).unlink()
            state_closed_init = {**state, "closure": {"target_closed": True, "target_missing": []}}
            (out_dir / "state.json").write_text(json.dumps(state_closed_init, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(rc, "_load_case", return_value=(case_cfg, out_dir, "AR90006")), \
                    mock.patch("builtins.print"):
                self.assertEqual(1, rc.cmd_conclude("auto-topup", "想直接结束"))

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
            stop_ref = root / "stop-car.md"
            stop_ref.write_text("用户授权仅强停 car-key-sharing\n", encoding="utf-8")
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

    def test_s36_suite_registration_ownership_and_identity_failures_abort_before_first_read(self) -> None:
        """S36 第八次评审 R1 余项：suite 登记缺失/链接重定向/运行身份错配在首读前即终止，同时保持合法独立 run 可读。"""
        import contextlib
        import io
        import measure_run
        import run_case as rc
        import run_multi_case as rmc

        # 1) 合法独立运行（非 cases/ suite 布局、无 suite.json）→ 允许正常进入事件读取（不误杀独立 run）
        with tempfile.TemporaryDirectory(prefix="s36-standalone-") as td:
            root = Path(td)
            run_dir = root / "standalone-run"
            cp_dir = run_dir / "checkpoints"
            tree_d, dep_d, rev_d = cp_dir / "initial", cp_dir / "initial.dependencies", cp_dir / "initial.review"
            (tree_d / "AR").mkdir(parents=True)
            (tree_d / "AR" / "story.md").write_text("# Standalone Story\n", encoding="utf-8")
            tdig = rc._tree_digest(tree_d)
            dep_d.mkdir(parents=True)
            dep_mb = (json.dumps({"status": "complete", "tree_digest": tdig, "dependencies": []}, sort_keys=True) + "\n").encode("utf-8")
            (dep_d / "manifest.json").write_bytes(dep_mb)
            dep_sha = hashlib.sha256(dep_mb).hexdigest()
            rev_d.mkdir(parents=True)
            (rev_d / "events.jsonl").write_text('{"seq":1,"type":"text","timestamp":"2026-11-30T01:00:00Z","content":"ok"}\n', encoding="utf-8")
            (rev_d / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
            (rev_d / "runlog.md").write_text("# log\n", encoding="utf-8")
            (rev_d / "state.json").write_text(json.dumps({"case": "standalone", "run_id": "standalone-run"}), encoding="utf-8")
            rfiles = {fn: hashlib.sha256((rev_d / fn).read_bytes()).hexdigest() for fn in ("events.jsonl", "live.jsonl", "runlog.md", "state.json")}
            (rev_d / "manifest.json").write_bytes((json.dumps({
                "schema_version": 1, "case": "standalone", "point": "initial", "feature": "ISSUE-1",
                "tree_digest": tdig, "dependencies_manifest_sha256": dep_sha, "files": rfiles, "missing_items": [],
            }, sort_keys=True) + "\n").encode("utf-8"))
            m_indep = measure_run.measure(rev_d / "events.jsonl", run_dir=rev_d)
            self.assertTrue(m_indep["checkpoint_integrity"]["ok"], m_indep["checkpoint_integrity"])
            self.assertTrue(m_indep["formal_scoring_allowed"], m_indep)
            self.assertEqual(1, m_indep["events"])

        # 2) 同一 suite 布局下的单点登记归属/身份失败 → verify_checkpoint_bundle 零读组件、measure 零读事件/会话、promote 零复制、resume 零投料
        fault_cases = [
            ("suite_json_missing", lambda c, r: (c["suite_dir"] / "suite.json").unlink()),
            ("suite_json_corrupt", lambda c, r: (c["suite_dir"] / "suite.json").write_text("{broken-json", encoding="utf-8")),
            ("reg_case_mismatch", lambda c, r: _mutate_suite(c["suite_dir"] / "suite.json", lambda d: d["case_states"][c["case_id"]].__setitem__("case", "wrong-case"))),
            ("reg_run_id_mismatch", lambda c, r: _mutate_suite(c["suite_dir"] / "suite.json", lambda d: d["case_states"][c["case_id"]].__setitem__("run_id", "wrong-run"))),
            ("reg_out_dir_mismatch", lambda c, r: _mutate_suite(c["suite_dir"] / "suite.json", lambda d: d["case_states"][c["case_id"]].__setitem__("out_dir", str(r / "other-run")))),
            ("missing_checkpoint_record", lambda c, r: _mutate_suite(c["suite_dir"] / "suite.json", lambda d: d["case_states"][c["case_id"]]["checkpoints"].pop("initial"))),
            ("checkpoint_path_mismatch", lambda c, r: _mutate_suite(c["suite_dir"] / "suite.json", lambda d: d["case_states"][c["case_id"]]["checkpoints"]["initial"].__setitem__("path", str(r / "other-tree")))),
        ]

        def _mutate_suite(path: Path, fn) -> None:
            doc = json.loads(path.read_text(encoding="utf-8"))
            fn(doc)
            path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

        for label, inject_fault in fault_cases:
            with self.subTest(fault=label), tempfile.TemporaryDirectory(prefix=f"s36-id-{label}-") as td:
                root = Path(td)
                ctx = S33ReworkFullChainTests._build_complete_suite_checkpoint(root, with_dsh_missing=False)
                promo_root = root / "promoted"
                promo_root.mkdir()
                inject_fault(ctx, root)

                # (a) verify_checkpoint_bundle 零读正文/依赖/评审组件
                with mock.patch.object(rc, "_tree_digest", side_effect=AssertionError(f"{label}: 登记身份失败绝不得读正文树")) as m_tree, \
                        mock.patch.object(rc, "_verify_signed_review_dir", side_effect=AssertionError(f"{label}: 登记身份失败绝不得读评审包")) as m_rev:
                    chk = rc.verify_checkpoint_bundle(ctx["cp_dir"], "initial")
                self.assertFalse(chk["ok"], (label, chk))
                self.assertFalse(chk["physical_ownership_ok"], (label, chk))
                self.assertFalse(chk["formal_scoring_allowed"], (label, chk))
                self.assertTrue(chk["errors"], (label, chk))
                self.assertEqual(0, m_tree.call_count)
                self.assertEqual(0, m_rev.call_count)

                # (b) measure_run.measure 零读 events.jsonl 与 _native_sessions
                with mock.patch.object(measure_run, "_iter_events", side_effect=AssertionError(f"{label}: 绝不得首读 events.jsonl")) as m_ev, \
                        mock.patch.object(measure_run, "_native_sessions", side_effect=AssertionError(f"{label}: 绝不得首读原生会话")) as m_ses:
                    m_res = measure_run.measure(ctx["rev_d"] / "events.jsonl", run_dir=ctx["rev_d"])
                self.assertFalse(m_res["checkpoint_integrity"]["ok"])
                self.assertFalse(m_res["formal_scoring_allowed"])
                self.assertTrue(m_res.get("aborted_before_first_read"))
                self.assertEqual(0, m_ev.call_count)
                self.assertEqual(0, m_ses.call_count)

                # (c) command_promote_checkpoint 零调用 _promote_tree（适用于仍可加载 suite.json 的分支）
                if label not in ("suite_json_missing", "suite_json_corrupt"):
                    with mock.patch.object(rmc, "OUT_ROOT", root / "suites"), \
                            mock.patch.object(rmc, "SUITES_ROOT", root / "suites"), \
                            mock.patch.object(rmc, "FEATURES_ROOT", promo_root), \
                            mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                            mock.patch.object(rmc, "_promote_tree", side_effect=AssertionError(f"{label}: 绝不得回流")) as m_pt:
                        with self.assertRaises(SystemExit):
                            rmc.command_promote_checkpoint(ctx["suite_id"], ctx["case_id"], "initial")
                    self.assertEqual(0, m_pt.call_count)

                # (d) cmd_resume_update 零调用 deliver_update_inputs、零写 RESUME_FILE
                buf = io.StringIO()
                with mock.patch.object(rc, "_load_case", return_value=({"feature": ctx["feature"], "update_request": "/story update"}, ctx["run_dir"], ctx["feature"])), \
                        mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _o, s: s), \
                        mock.patch.object(rc, "deliver_update_inputs", side_effect=AssertionError(f"{label}: 绝不得投料")) as m_del, \
                        contextlib.redirect_stdout(buf):
                    res_rc = rc.cmd_resume_update(ctx["case_id"], "/story update ISSUE-206", authorize_update=True)
                self.assertEqual(1, res_rc, buf.getvalue())
                self.assertEqual(0, m_del.call_count)
                self.assertFalse((ctx["run_dir"] / rc.RESUME_FILE).exists())

        # 3) suite.json 本身被替换为外部联接/符号链接（或 _is_reparse_link 命中）→ 同走首读前零读取拦截
        with tempfile.TemporaryDirectory(prefix="s36-suite-reparse-") as td:
            root = Path(td)
            ctx = S33ReworkFullChainTests._build_complete_suite_checkpoint(root, with_dsh_missing=False)
            suite_p = ctx["suite_dir"] / "suite.json"
            orig_reparse = rc._is_reparse_link
            with mock.patch.object(rc, "_is_reparse_link", side_effect=lambda p: True if Path(p).resolve() == suite_p.resolve() else orig_reparse(p)), \
                    mock.patch.object(measure_run, "_iter_events", side_effect=AssertionError("suite.json 重定向绝不得首读 events")) as m_ev, \
                    mock.patch.object(measure_run, "_native_sessions", side_effect=AssertionError("suite.json 重定向绝不得首读会话")) as m_ses:
                m_rep = measure_run.measure(ctx["rev_d"] / "events.jsonl", run_dir=ctx["rev_d"])
            self.assertFalse(m_rep["checkpoint_integrity"]["ok"])
            self.assertTrue(m_rep.get("aborted_before_first_read"))
            self.assertFalse(m_rep["formal_scoring_allowed"])
            self.assertEqual(0, m_ev.call_count)
            self.assertEqual(0, m_ses.call_count)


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
        """S22：真实 host reply CLI → 真实 case runner 子进程——授权只落到宿主指明的那一问，重入不重发、不覆盖；
        单稿、双稿、typed-only、授权未定与后续提问各按本身合同工作；真实观察者读回授权范围，不拿模拟 PASS 当当前签名。"""
        import io  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import subprocess  # noqa: PLC0415
        import time  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415

        gate_prompt = "交付门通过，请选择后续目标：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进"
        contract = run_multi_case.DEMO_ROOT / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json"
        self.assertTrue(contract.is_file(), "仓内 demo 没有已安装的交付选项合同")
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
                contract_dir = ws / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "contracts"
                contract_dir.mkdir(parents=True)
                shutil.copy2(contract, contract_dir / "story-chapters.json")
                (ws / "doc" / "features" / feature).mkdir(parents=True)
                run_dir = bundle / "cases" / case_id / info["run_id"]
                with mock.patch.dict(os.environ, {
                        rc.run_layout.RUN_BUNDLE_ENV: str(bundle),
                        rc.run_layout.BUNDLE_ALLOWED_ROOT_ENV: str(out_root),
                        rc.run_layout.RUN_CONTROL_ENV: str(controls)}):
                    # 真实子进程按 active/latest 指针解析 run（不是按 --run-id），指针由正式布局入口写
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
                (run_dir / "live.jsonl").write_text("", encoding="utf-8")
                (run_dir / "runlog.md").write_text("# log\n", encoding="utf-8")
                (run_dir / "state.json").write_text(json.dumps({
                    "case": case_id, "run_id": info["run_id"], "status": run_multi_case.WAITING_STATUS,
                    "awaiting_turn": info["turn"], "awaiting_kind": "story_gate", "checkpoint_stage": "initial",
                    "awaiting_prompt": gate_prompt, "awaiting_prompt_complete": True,
                    "workspace": str(ws), "lease_expires_epoch": time.time() + 3600,
                }, ensure_ascii=False), encoding="utf-8")
                suite["case_states"][case_id] = {
                    "case": case_id, "feature": feature, "run_id": info["run_id"],
                    "status": run_multi_case.WAITING_STATUS, "workspace": str(ws), "out_dir": str(run_dir),
                    "after_initial": "update" if case_id == auto else None,
                    "end_at": "phase:plan", "effective_end_at": "phase:plan",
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

            def _cli(*args: str) -> tuple[int, str]:
                with mock.patch.object(sys, "argv", ["run_multi_case.py", "reply", *args]), \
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

            def _auto(*extra: str, turn: str = "3", text: str = "我只要 Spec 正文") -> tuple[int, str]:
                return _cli("--suite-id", suite_id, "--case", auto, "--run-id", cases[auto]["run_id"],
                            "--turn", turn, "--text", text, *extra)

            with mock.patch.dict(os.environ, {
                    rc.run_layout.RUN_BUNDLE_ENV: str(bundle),
                    rc.run_layout.BUNDLE_ALLOWED_ROOT_ENV: str(out_root),
                    rc.run_layout.RUN_CONTROL_ENV: str(controls)}), \
                    mock.patch.object(run_multi_case, "OUT_ROOT", out_root), \
                    mock.patch.object(run_multi_case, "SUITES_ROOT", out_root), \
                    mock.patch.object(run_multi_case.subprocess, "run", side_effect=_spy):
                # 1) 非法裁定参数：主持侧校验即拒，不启动子进程、不写回话（02 双稿反事实里那句自然语言结果项同样被拒）
                before = len(child_calls)
                for extra in (
                    ("--delivery-status", "undetermined"),
                    ("--delivery-status", "determined", "--delivery-option", "not_in_contract"),
                    ("--delivery-status", "determined", "--delivery-option", "spec_plan",
                     "--delivery-phases", "spec", "--delivery-results", "plan.md"),
                    ("--delivery-status", "determined", "--delivery-option", "spec_plan", "--delivery-phases", "coding"),
                    ("--delivery-status", "determined", "--delivery-option", "spec_plan",
                     "--delivery-phases", "spec,plan", "--delivery-results", "完成 Spec 与 Plan，止于 Plan"),
                ):
                    code, out = _auto(*extra)
                    self.assertEqual(1, code, out)
                    self.assertFalse(json.loads(out)["ok"])
                self.assertEqual(before, len(child_calls), "参数不合法时不得启动子进程")
                self.assertFalse(reply_auto.exists())

                # 2) 单稿：真实 CLI 下发 → 真实子进程核过「正是当前在等的那一问」并把这句话排进本案 run
                code, out = _auto("--delivery-status", "determined", "--delivery-option", "spec_plan",
                                  "--delivery-phases", "spec", "--delivery-results", "spec.md")
                self.assertEqual(0, code, out)
                self.assertEqual(before + 1, len(child_calls))
                self.assertIn("reply", child_calls[-1]["cmd"])
                self.assertEqual(str(ws_auto.resolve()), child_calls[-1]["cwd"])
                self.assertEqual("我只要 Spec 正文",
                                 json.loads(reply_auto.read_text(encoding="utf-8"))["text"])

                # 3) 重入：同内容同裁定只读返回旧结果、不重发；不同裁定或去掉裁定都拒绝，不覆盖
                reply_bytes = reply_auto.read_bytes()
                before = len(child_calls)
                code, out = _auto("--delivery-status", "determined", "--delivery-option", "spec_plan",
                                  "--delivery-phases", "spec", "--delivery-results", "spec.md")
                self.assertEqual(0, code, out)
                self.assertTrue(json.loads(out)["already_sent"])
                for extra in (("--delivery-status", "determined", "--delivery-option", "spec_plan",
                               "--delivery-phases", "spec,plan", "--delivery-results", "spec.md,plan.md"), ()):
                    code, out = _auto(*extra)
                    self.assertEqual(1, code, out)
                    self.assertIn("不覆盖", out)
                self.assertEqual(before, len(child_calls), "重入与改判都不得重发")
                self.assertEqual(reply_bytes, reply_auto.read_bytes())

                # 4) 后续提问：第二个 gate 照常可答，普通回复不覆盖此前已确立的裁定
                _set_state(run_auto, awaiting_turn=4, awaiting_kind="question",
                           awaiting_prompt="是否直接修改共享组件代码？")
                code, out = _auto(turn="4", text="需要改共享代码时只写方案")
                self.assertEqual(0, code, out)
                suite_now = run_multi_case.load_suite(suite_id)[1]
                ev = run_multi_case.segment_user_choice_evidence(suite_now, auto, run_id=cases[auto]["run_id"], segment="initial")
                hdd = ev["host_delivery_decision"]
                self.assertEqual(("determined", "spec_plan", ["spec"], ["spec.md"], "3", "我只要 Spec 正文", gate_prompt),
                                 (hdd["status"], hdd["option_id"], hdd["phases"], hdd["expected_results"],
                                  str(hdd["turn"]), hdd["text"], hdd["prompt"]))
                self.assertEqual([3, 4], [int(row["turn"]) for row in ev["replies"]])
                self.assertEqual([f"/story init {cases[auto]['feature']}"],
                                 [row["text"] for row in ev["initial_requests"]])
                self.assertEqual("ok", ev["evidence_status"])

                # 5) 真实观察者读回单稿授权：范围原样到达消费者；没有模拟 PASS，未到终点就是未到
                closure_single = _closure(auto, ws_auto, run_auto)
                self.assertFalse(closure_single["target_closed"])
                self.assertEqual("pending", closure_single["authorized_outcome"]["status"])
                self.assertEqual(("spec_plan", ["spec"], ["spec.md"]),
                                 (closure_single["authorized_outcome"]["option_id"],
                                  closure_single["authorized_outcome"]["phases"],
                                  closure_single["authorized_outcome"]["expected_results"]))
                self.assertEqual("host_delivery_decision", closure_single["delivery_selection"]["source"])
                self.assertTrue(closure_single["authorized_outcome"]["missing"])
                self.assertTrue(closure_single["available_next"])
                self.assertFalse(closure_single["delivery"]["ok"])

                # 6) 双稿：在新的交付门上显式改判两份正文，观察者读到的就是两份
                _set_state(run_auto, awaiting_turn=5, awaiting_kind="story_gate", awaiting_prompt=gate_prompt)
                code, out = _auto("--delivery-status", "determined", "--delivery-option", "spec_plan",
                                  "--delivery-phases", "spec,plan", "--delivery-results", "spec.md,plan.md",
                                  turn="5", text="Spec 与 Plan 两份正文都要，止于 Plan")
                self.assertEqual(0, code, out)
                closure_double = _closure(auto, ws_auto, run_auto)
                self.assertEqual("pending", closure_double["authorized_outcome"]["status"])
                self.assertEqual((["spec", "plan"], ["spec.md", "plan.md"], "实现方案"),
                                 (closure_double["authorized_outcome"]["phases"],
                                  closure_double["authorized_outcome"]["expected_results"],
                                  closure_double["authorized_outcome"]["label"]))

                # 7) 非目标分段隔离：update 段的答复不进 initial 段，initial 段也不借 update 段的请求
                _set_state(run_auto, awaiting_turn=6, awaiting_kind="question", checkpoint_stage="update",
                           awaiting_prompt="更新段要不要改双正文？")
                code, out = _auto(turn="6", text="更新段保持双正文")
                self.assertEqual(0, code, out)
                suite_now = run_multi_case.load_suite(suite_id)[1]
                init_ev = run_multi_case.segment_user_choice_evidence(suite_now, auto, run_id=cases[auto]["run_id"], segment="initial")
                upd_ev = run_multi_case.segment_user_choice_evidence(suite_now, auto, run_id=cases[auto]["run_id"], segment="update")
                self.assertEqual([3, 4, 5], [int(row["turn"]) for row in init_ev["replies"]])
                self.assertEqual(["spec", "plan"], init_ev["host_delivery_decision"]["phases"])
                self.assertEqual([6], [int(row["turn"]) for row in upd_ev["replies"]])
                self.assertEqual([], upd_ev["initial_requests"])
                self.assertEqual("source_unavailable", upd_ev["initial_request_status"])
                self.assertNotIn("host_delivery_decision", upd_ev)

                # 8) 本地需求：typed-only 合法；remote_only 的送审对本地单不可选；授权未定如实标未定
                code, out = _cli("--suite-id", suite_id, "--case", car, "--run-id", cases[car]["run_id"],
                                 "--turn", "2", "--text", "只要 Spec 机器范围不写正文",
                                 "--delivery-status", "determined", "--delivery-option", "spec_plan",
                                 "--delivery-phases", "spec", "--delivery-results", "")
                self.assertEqual(0, code, out)
                suite_now = run_multi_case.load_suite(suite_id)[1]
                ev_typed = run_multi_case.segment_user_choice_evidence(suite_now, car, run_id=cases[car]["run_id"], segment="initial")
                self.assertEqual((["spec"], []), (ev_typed["host_delivery_decision"]["phases"],
                                                  ev_typed["host_delivery_decision"]["expected_results"]))
                before = len(child_calls)
                code, out = _cli("--suite-id", suite_id, "--case", car, "--run-id", cases[car]["run_id"],
                                 "--turn", "2", "--text", "送审",
                                 "--delivery-status", "determined", "--delivery-option", "submit")
                self.assertEqual(1, code, out)
                self.assertIn("仅适用于系统需求", out)
                self.assertEqual(before, len(child_calls))
                _set_state(run_car, awaiting_turn=3, awaiting_kind="story_gate", awaiting_prompt=gate_prompt)
                code, out = _cli("--suite-id", suite_id, "--case", car, "--run-id", cases[car]["run_id"],
                                 "--turn", "3", "--text", "还没决定",
                                 "--delivery-status", "undetermined", "--delivery-reason", "需求方尚未拍板是否要 Plan")
                self.assertEqual(0, code, out)
                closure_car = _closure(car, ws_car, run_car)
                self.assertTrue(closure_car["scope_undetermined"])
                self.assertEqual("undetermined", closure_car["authorized_outcome"]["status"])
                self.assertEqual("需求方尚未拍板是否要 Plan", closure_car["authorized_outcome"]["reason"])
                self.assertEqual(["clarify_delivery_decision"],
                                 [item["action"] for item in closure_car["available_next"]])

                # 9) 真实子进程拒收（第二检查点不收回话）：refused 行不得写入交付裁定
                _set_state(run_car, awaiting_turn=9, awaiting_kind="update_checkpoint",
                           awaiting_prompt="第二检查点：评完用 conclude")
                code, out = _cli("--suite-id", suite_id, "--case", car, "--run-id", cases[car]["run_id"],
                                 "--turn", "9", "--text", "暂不推进",
                                 "--delivery-status", "determined", "--delivery-option", "pause")
                self.assertEqual(1, code, out)
                self.assertIn("第二检查点", out)
                rows = [json.loads(line) for line in
                        (bundle / "cases" / car / "observations.jsonl").read_text(encoding="utf-8").splitlines()]
                refused_rows = [row for row in rows if str(row.get("turn")) == "9"]
                self.assertEqual(1, len(refused_rows))
                self.assertEqual("refused", refused_rows[0]["result"])
                self.assertNotIn("delivery_decision", refused_rows[0])

                # 10) closure_facts / control_payload (poll) / summary 三视图按真实事实分开报告；只在真实 stage cap 才算终态
                suite_now = run_multi_case.load_suite(suite_id)[1]
                suite_now["case_states"][auto]["closure"] = closure_double
                suite_now["case_states"][car]["closure"] = closure_car
                ctrl = run_multi_case.control_payload(suite_now, read_only=True)
                auto_ctrl = next(view for view in ctrl["cases"] if view["case"] == auto)
                self.assertEqual("phase:plan", auto_ctrl["observation_end_at"])
                self.assertNotIn("authorized_end_at", auto_ctrl)
                self.assertFalse(auto_ctrl["closure"]["target_closed"])
                self.assertEqual("pending", auto_ctrl["closure"]["authorized_outcome"]["status"])
                self.assertTrue(auto_ctrl["closure"]["available_next"])
                self.assertEqual(["spec", "plan"],
                                 auto_ctrl["closure"]["user_choice_evidence"]["host_delivery_decision"]["phases"])
                car_ctrl = next(view for view in ctrl["cases"] if view["case"] == car)
                self.assertEqual("undetermined", car_ctrl["closure"]["authorized_outcome"]["status"])
                sum_view = run_multi_case.summary(suite_now)
                auto_sum = next(view for view in sum_view["cases"] if view["case"] == auto)
                self.assertFalse(auto_sum["target_closed"])
                self.assertEqual("pending", auto_sum["authorized_outcome"]["status"])
                self.assertTrue(auto_sum["available_next"])
                ok_cap, why_cap = run_multi_case._end_at_allows_source_promotion(suite_now["case_states"][auto])
                self.assertFalse(ok_cap)
                self.assertIn("phase:plan", why_cap)







