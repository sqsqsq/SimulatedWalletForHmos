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





#: 终点观测：一个可施工的施工单位，spec 已闭环、plan 还没闭环
AT_PLAN = {"end_at": "phase:plan", "units": [{"change_unit_id": "cu1", "design": "constructable", "phases": {
    "spec": {"state": "closed", "missing": []}, "plan": {"state": "open", "missing": ["完成回执"]}}}]}


class StructuredPhaseStateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.feature = "AR-PHASE"

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def record(self) -> dict[str, object]:
        return {
            "case": "phase-case", "feature": self.feature,
            "workspace": str(self.root), "requested_start_phase": "story",
            "last_phase": "story", "current_phase": "story",
        }

    def write_current_phase(self, phase: str, feature: str | None = None) -> None:
        path = self.root / "framework/harness/state/.current-phase.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "phase": phase, "feature": feature or self.feature,
            "updated_at": "2026-08-22T03:43:28Z",
        }), encoding="utf-8")

    def register(self) -> None:
        import hashlib  # noqa: PLC0415
        ar_dir = self.root / f"doc/features/{self.feature}/AR"
        src = ar_dir / "story-src"
        src.mkdir(parents=True, exist_ok=True)
        story_p = ar_dir / "story.md"
        if not story_p.exists():
            story_p.write_text(f"# {self.feature} 已登记故事\n\n正文。\n", encoding="utf-8")
        sha = hashlib.sha256(story_p.read_bytes()).hexdigest()
        (src / "state.json").write_text(json.dumps({
            "schema": 1, "feature": self.feature,
            "story": {"registered_at": "2026-08-22T03:00:00Z", "story_sha256": sha},
        }), encoding="utf-8")

    def test_native_observation_moves_the_phase(self) -> None:
        """需求登记与终点观测推进阶段、无单位时按目标落位，且 highest_phase_reached 只升不降。"""
        with self.subTest(case="moves_on_units"):
            self.register()
            record = {**self.record(), "closure": AT_PLAN}
            changes = run_multi_case.reconcile_record_phase(record)
            self.assertEqual("plan", record["current_phase"])
            self.assertEqual("plan", record["highest_phase_reached"])
            self.assertEqual("flow_and_native_observation", record["phase_source"])
            self.assertIn("current_phase", changes)
            self.assertTrue(record["story_done_at"])

        with self.subTest(case="waiting_for_units"):
            record = {**self.record(), "closure": {"end_at": "phase:plan", "units": []}}
            run_multi_case.reconcile_record_phase(record)
            self.assertEqual("design_handoff", record["current_phase"])
            record["closure"] = {"end_at": "story", "units": []}
            run_multi_case.reconcile_record_phase(record)
            self.assertEqual("story", record["current_phase"], "终点是 story 时不往施工推")

        with self.subTest(case="highest_never_regresses"):
            record = self.record()
            record.update({"current_phase": "plan", "last_phase": "plan",
                           "highest_phase_reached": "plan",
                           "story_done_at": "2026-08-22T03:00:00Z",
                           "closure": {"end_at": "phase:plan", "units": [
                               {"design": "constructable", "phases": {"spec": {"state": "open"}}}]}})
            run_multi_case.reconcile_record_phase(record)
            self.assertEqual("spec", record["current_phase"])
            self.assertEqual("plan", record["highest_phase_reached"])
            self.assertEqual("2026-08-22T03:00:00Z", record["story_done_at"])

    def test_non_native_signals_and_foreign_state_do_not_advance_phase(self) -> None:
        """spec 目录、全局槽、模型口头宣称与异需求状态均不得推进阶段。"""
        artifact = self.root / f"doc/features/{self.feature}/spec/spec.md"
        artifact.parent.mkdir(parents=True)
        artifact.write_text("# spec", encoding="utf-8")
        self.write_current_phase("spec")
        self.write_current_phase("spec", feature="OTHER")
        record = self.record()
        record["last_model_text"] = "已经进入 /spec 并读取 Spec Skill"
        run_multi_case.reconcile_record_phase(record)
        self.assertEqual("story", record["current_phase"])
        self.assertFalse(record.get("story_done_at"))
        self.assertFalse(record.get("spec_entered_at"))


class SuiteFeatureArchiveTest(unittest.TestCase):
    """起跑前把回流根下的需求目录归档进 doc/features/archive/<批次>/；archive 自身、spec/plan/release 不动。"""

    def maintenance_doc(self) -> Path:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        doc = root / "repo" / "doc"
        (doc / "spec/1.9.8").mkdir(parents=True)
        (doc / "spec/1.9.8/00.md").write_text("需求", encoding="utf-8")
        for name, value in (("DOC_ROOT", doc), ("FEATURES_ROOT", doc / "features")):
            self.addCleanup(setattr, run_multi_case, name, getattr(run_multi_case, name))
            setattr(run_multi_case, name, value)
        return doc

    def test_current_features_move_into_a_new_batch_and_history_stays(self) -> None:
        doc = self.maintenance_doc()
        features = doc / "features"
        (features / "AR1").mkdir(parents=True)
        (features / "AR2").mkdir()
        (features / "AR1/story.md").write_text("one", encoding="utf-8")
        history = features / "archive/Story-Features-20260101-000000/AR0"
        history.mkdir(parents=True)
        (history / "keep.txt").write_bytes(b"keep-history")

        class _FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 1, 2, 3, 4, 5, tzinfo=tz)

        existing = features / "archive/Story-Features-20260102-030405/AR0"
        existing.mkdir(parents=True)
        (existing / "keep.txt").write_bytes(b"keep-bytes")

        with mock.patch.object(run_multi_case, "datetime", _FixedDateTime):
            result = run_multi_case.migrate_existing_features(doc.parent / "suite-1")

        destination = Path(result["destination_root"])
        self.assertEqual("completed", result["status"])
        self.assertEqual("Story-Features-20260102-030405-suite-1", destination.name)
        self.assertRegex(destination.name, r"^Story-Features-\d{8}-\d{6}-suite-1$")
        self.assertEqual((features / "archive").resolve(), destination.parent)
        self.assertEqual("one", (destination / "AR1/story.md").read_text(encoding="utf-8"))
        self.assertTrue((destination / "AR2").is_dir())
        self.assertEqual(["archive"], [p.name for p in features.iterdir()])
        self.assertEqual(b"keep-history", (history / "keep.txt").read_bytes(), "上一批历史被动了")
        self.assertEqual(b"keep-bytes", (existing / "keep.txt").read_bytes(), "同名批次被覆盖")
        self.assertEqual("需求", (doc / "spec/1.9.8/00.md").read_text(encoding="utf-8"))




    def test_wrong_features_root_and_reserved_feature_name_are_refused(self) -> None:
        """回流根指错到 doc 或 Case feature 占用保留名 archive/Archive 时，启动前即拒绝且不动文件。"""
        doc = self.maintenance_doc()
        run_multi_case.FEATURES_ROOT = doc
        with self.assertRaises(SystemExit) as caught_root:
            run_multi_case.migrate_existing_features(doc.parent / "suite-1")
        self.assertIn("spec、plan、release", str(caught_root.exception))
        self.assertTrue((doc / "spec/1.9.8/00.md").is_file())
        self.assertFalse((doc / "archive").exists())

        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "c1").mkdir()
        (root / "c1/case.yaml").write_text("id: c1\nar: Archive\n", encoding="utf-8")
        self.addCleanup(setattr, run_multi_case, "CASES_ROOT", run_multi_case.CASES_ROOT)
        run_multi_case.CASES_ROOT = root
        with self.assertRaises(SystemExit) as caught_case:
            run_multi_case.load_case_plan("c1")
        self.assertIn("doc/features/archive", str(caught_case.exception))


class MultiCasePlanContinuationTest(unittest.TestCase):

    PLAN = run_multi_case.CasePlan("c1", "AR-1", "story", {"kind": "story", "delivery": "local"}, False, ())

    def test_override_scope_and_continued_case_end_are_preserved(self) -> None:
        """命令行覆盖记在 requested_end_at，实际终点记 effective_end_at，end_at 仍回显原值；续跑按指定 Case 覆盖终点；非法覆盖启动前拒掉。"""
        plain = run_multi_case.new_case_record(self.PLAN)
        self.assertEqual((None, "story:local", "story:local", []),
                         (plain["requested_end_at"], plain["effective_end_at"], plain["end_at"], plain["effective_phase_scope"]))
        moved = run_multi_case.new_case_record(self.PLAN, "phase:plan")
        self.assertEqual(("phase:plan", "phase:plan", "story:local", ["spec", "plan"]),
                         (moved["requested_end_at"], moved["effective_end_at"], moved["end_at"], moved["effective_phase_scope"]))
        other = run_multi_case.CasePlan("c2", "AR-2", "story", {"kind": "story", "delivery": "local"}, False, ())
        self.assertEqual("phase:plan", run_multi_case.requested_end_at(self.PLAN, "blueprint", "c1", "phase:plan"))
        self.assertEqual("blueprint", run_multi_case.requested_end_at(other, "blueprint", "c1", "phase:plan"))
        self.assertIsNone(run_multi_case.requested_end_at(other, None, "c1", "phase:plan"))

        plans = [self.PLAN]
        for args in (("phase", None, None), ("spec", None, None), (None, "c1", None),
                     (None, "c1", "phase:codeing"), (None, "nobody", "story")):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                run_multi_case.validate_phase_overrides(*args, plans)
        run_multi_case.validate_phase_overrides("design_handoff", "c1", "phase:plan", plans)

    def test_all_case_definitions_are_loaded_without_new_schema(self) -> None:
        case_ids = sorted(path.name for path in run_multi_case.CASES_ROOT.iterdir()
                          if path.is_dir() and (path / "case.yaml").is_file())
        plans = [run_multi_case.load_case_plan(case_id) for case_id in case_ids]
        selected = run_multi_case.select_cases([], all_cases=True)
        self.assertEqual([plan.case_id for plan in plans], [plan.case_id for plan in selected])
        self.assertEqual(len(case_ids), len(plans))
        self.assertEqual(len(plans), len({plan.feature for plan in plans}))
        for plan in plans:
            self.assertIn(plan.start_phase, run_multi_case.VALID_START)
            self.assertIn(plan.end_at["kind"], ("story", "blueprint", "design_handoff", "phase"))
            self.assertEqual(plan.contains_coding, "coding" in plan.phases)



class MultiCaseSchedulingTest(unittest.TestCase):
    """调度判据只看 case 与 feature 是否相同，与它们叫什么无关。

    所以这里一律用**构造出来的夹具名**：写真实 Case 名的话，换一批用例就会亮起
    一片红灯，而调度逻辑一个字都没改。
    """

    @staticmethod
    def record(case_id: str, feature: str, status: str) -> dict[str, object]:
        return {
            "case": case_id,
            "feature": feature,
            "status": status,
            "run_id": None,
            "source_restore_status": "not_started",
        }

    def suite(self, *records: dict[str, object]) -> dict[str, object]:
        return {"jobs": 3, "case_states": {str(r["case"]): r for r in records}}

    def test_start_block_reason_blocks_same_feature_and_allows_overlap(self) -> None:
        """同需求等待中阻塞启动，不同需求可并跑，各 Case 独立临时仓互不抢占 phase slot。"""
        pending = self.record("case-alpha-fixture", "AR-ALPHA", "pending")
        waiting = self.record("same-feature-fixture", "AR-ALPHA", "awaiting_reply")
        self.assertEqual(
            "same_feature:same-feature-fixture",
            run_multi_case.start_block_reason(pending, self.suite(pending, waiting)),
        )
        pending_b = self.record("case-beta-fixture", "ISSUE-BETA", "pending")
        self.assertIsNone(
            run_multi_case.start_block_reason(pending_b, self.suite(pending_b, waiting))
        )
        pending_d = self.record("case-delta-fixture", "AR-DELTA", "pending")
        running_b = self.record("case-beta-fixture", "ISSUE-BETA", "running")
        suite_d = self.suite(pending_d, running_b)
        suite_d["jobs"] = 4
        self.assertIsNone(run_multi_case.start_block_reason(pending_d, suite_d))




    def test_poll_calls_the_host_even_without_a_plan(self) -> None:
        """经**真实调用点** `poll_suite` 驱动一次，且这个 Case 没有规划文件。

        两件事一起验：① 调用点与函数定义对得上（上一版改名漏了调用点，
        任何带规划的 Case 进 awaiting_reply 都 NameError，而五条单测全都直调
        新名字、一条没响）；② 没写规划的 Case 也要被叫人——上一版的
        `and record.get("interaction_script")` 前置会让它静默挂着，谁也不知道它在等谁。
        """
        record = self.record("case-alpha-fixture", "AR-ALPHA", "awaiting_reply")
        record.update({"interaction_script": [], "interaction_index": 0,
                       "next_observation_at": None})
        suite = self.suite(record)
        suite["bundle_root"] = tempfile.mkdtemp()
        suite["events"] = []
        try:
            polled = {
                "case": "case-alpha-fixture", "status": "awaiting_reply",
                "returncode": 0,
                "awaiting_reply": {"turn": 3, "kind": "story_gate",
                                   "prompt": "范围怎么定？"},
            }
            with mock.patch.object(run_multi_case, "poll_one", return_value=polled), \
                    mock.patch.object(run_multi_case, "append_case_observation",
                                      lambda *a, **k: None), \
                    mock.patch.object(run_multi_case, "update_automation_stability",
                                      lambda *a, **k: None):
                run_multi_case.poll_suite(suite, wait_sec=0, max_chars=1000)
            self.assertEqual("adaptive_reply_required", record["interaction_state"])
            request = record["last_adaptive_request"]
            self.assertEqual("no_plan_for_this_case", request["reason"],
                             "没写规划与规划走完了是两回事，要分开报")
            self.assertEqual("范围怎么定？", request["question"])
        finally:
            shutil.rmtree(suite["bundle_root"], ignore_errors=True)



    def test_next_gate_is_replied_even_when_previous_reply_was_accepted(self) -> None:
        """新关卡按编号识别：不依赖协调器观测到 WAITING→ACTIVE 的跳变。

        被测模型常在一个轮询周期内消费回复并抛出下一关，两次 poll 看到的都是 awaiting；
        按「上一次回复被消费了没有」判，第二关永远等不到回复（实测两次都卡在这里）。
        """
        record = self.record("case-alpha-fixture", "AR-ALPHA", "awaiting_reply")
        record.update({
            "interaction_script": [
                {"id": "s1", "text": "第一关回复", "expected_turn": 1},
                {"id": "s2", "text": "第二关回复", "expected_turn": 2},
            ],
            "interaction_index": 0,
            "last_awaiting": {"turn": 1, "kind": "story_gate"},
        })
        suite = self.suite(record)
        suite["bundle_root"] = tempfile.mkdtemp()
        try:
            with mock.patch.object(run_multi_case, "invoke_case") as invoke:
                self.assertTrue(run_multi_case.is_new_gate(record))
                run_multi_case.request_host_reply(record, suite)
                # 宿主回话之后这一关才算回过（`command_reply` 里记）
                record["last_replied_turn"] = 1
                record["last_reply_status"] = "accepted"

                # 同一关卡再来一次 poll：不重复叫宿主
                self.assertFalse(run_multi_case.is_new_gate(record))

                # 新关卡出现（上一次回复仍标 accepted）：照样要叫
                record["last_awaiting"] = {"turn": 2, "kind": "story_gate"}
                self.assertTrue(run_multi_case.is_new_gate(record))
                run_multi_case.request_host_reply(record, suite)
            invoke.assert_not_called()
            self.assertEqual(2, record["adaptive_reply_count"])
        finally:
            shutil.rmtree(suite["bundle_root"], ignore_errors=True)



    def test_control_payload_actions_and_intervals(self) -> None:
        """动态 case 列表、自适应请求、稳态 120s 心跳与终态 finalize 控制面口径。"""
        records = [self.record(f"case-{index}", f"feature-{index}", "running") for index in range(1, 4)]
        suite = self.suite(*records)
        suite.update({"suite_id": "dynamic", "status": "running",
                      "automation_stability": {"required_confirmations": 2, "consecutive_confirmations": 0}})
        payload = run_multi_case.control_payload(suite)
        self.assertEqual(len(records), payload["selected_case_count"])
        self.assertEqual([r["case"] for r in records], [c["case"] for c in payload["cases"]])
        self.assertIn(payload["next_action"], {"poll_after_interval", "reply_then_poll", "finalize"})
        self.assertEqual(15, payload["next_interval_sec"])
        self.assertFalse(payload["progress_changed"])
        self.assertEqual([], payload["changes"])

        rec_wait = self.record("case-x", "feature-x", "awaiting_reply")
        rec_wait.update({"interaction_state": "adaptive_reply_required",
                         "last_adaptive_request": {"turn": 2, "kind": "question", "prompt": "choose scope"}})
        s_wait = self.suite(rec_wait)
        s_wait["suite_id"] = "adaptive"
        p_wait = run_multi_case.control_payload(s_wait)
        self.assertEqual(("reply_then_poll", "choose scope", 15),
                         (p_wait["next_action"], p_wait["adaptive_reply_requests"][0]["prompt"], p_wait["next_interval_sec"]))

        rec_ready = self.record("case-x", "feature-x", "running")
        rec_ready.update({"last_phase": "plan", "story_done_at": "entered"})
        s_ready = self.suite(rec_ready)
        s_ready.update({"suite_id": "ready", "status": "running",
                        "automation_stability": {"required_confirmations": 2, "consecutive_confirmations": 2, "ready_at": "ready"}})
        p_ready = run_multi_case.control_payload(s_ready)
        self.assertEqual(("poll_after_interval", 120), (p_ready["next_action"], p_ready["next_interval_sec"]))

        rec_done = self.record("case-x", "feature-x", "finished")
        s_done = self.suite(rec_done)
        s_done.update({"suite_id": "done", "status": "finished"})
        p_done = run_multi_case.control_payload(s_done)
        self.assertTrue(p_done["suite_terminal"])
        self.assertEqual("finalize", p_done["next_action"])
        self.assertIsNone(p_done["next_interval_sec"])


    def test_stall_reading_reaches_every_case_projection(self) -> None:
        """停滞读数（events_idle_sec / stalled）须覆盖 poll_suite、summary 与 control_payload 三类投影。"""
        with tempfile.TemporaryDirectory(prefix="multi-stall-") as td:
            root = Path(td)
            stale_dir = root / "run_stale"
            missing_dir = root / "run_missing"
            stale_dir.mkdir()
            missing_dir.mkdir()
            events_file = stale_dir / "events.jsonl"
            events_file.write_text('{"type": "text"}\n', encoding="utf-8")
            old_ts = time.time() - (run_multi_case.STALL_ALERT_SEC + 15)
            os.utime(events_file, (old_ts, old_ts))

            rec_stale = self.record("c-stale", "AR-1", "running")
            rec_stale.update({"run_id": "r1", "current_phase": "story", "last_phase": "story"})
            rec_missing = self.record("c-missing", "AR-2", "running")
            rec_missing.update({"run_id": "r2", "current_phase": "story", "last_phase": "story"})
            suite = self.suite(rec_stale, rec_missing)
            suite.update({
                "suite_id": "s-stall", "status": "running", "jobs": 2,
                "bundle_root": str(root / "bundle"), "scheduler": {}, "events": [],
            })
            pointers = {
                "c-stale": {"status": "running", "run_id": "r1", "run_dir": str(stale_dir)},
                "c-missing": {"status": "running", "run_id": "r2", "run_dir": str(missing_dir)},
            }

            with mock.patch.object(run_multi_case, "run_pointer_state", side_effect=lambda cid, _rid: pointers[cid]), \
                    mock.patch.object(run_multi_case, "poll_one", side_effect=lambda rec, *_a, **_k: {
                        "case": rec["case"], "status": "running", "returncode": 0}), \
                    mock.patch.object(run_multi_case, "reconcile_record_phase", return_value=[]), \
                    mock.patch.object(run_multi_case, "append_event"), \
                    mock.patch.object(run_multi_case, "update_automation_stability"), \
                    mock.patch.object(run_multi_case, "process_retryable_failures"), \
                    mock.patch.object(run_multi_case, "schedule_pending"):
                poll_rows = run_multi_case.poll_suite(suite, wait_sec=0, max_chars=1000)
                sum_rows = run_multi_case.summary(suite)["cases"]
                ctrl_rows = run_multi_case.control_payload(suite)["cases"]

                for rows in (poll_rows, sum_rows, ctrl_rows):
                    by_case = {r["case"]: r for r in rows}
                    self.assertGreaterEqual(by_case["c-stale"]["events_idle_sec"], run_multi_case.STALL_ALERT_SEC)
                    self.assertTrue(by_case["c-stale"]["stalled"])
                    self.assertIsNone(by_case["c-missing"]["events_idle_sec"])
                    self.assertFalse(by_case["c-missing"]["stalled"])

                os.utime(events_file, None)
                run_multi_case.refresh_record(rec_stale)
                for rows in (run_multi_case.summary(suite)["cases"], run_multi_case.control_payload(suite)["cases"]):
                    by_case = {r["case"]: r for r in rows}
                    self.assertLess(by_case["c-stale"]["events_idle_sec"], run_multi_case.STALL_ALERT_SEC)
                    self.assertFalse(by_case["c-stale"]["stalled"])


class TheReplyLandsOnTheQuestionTheHostSaw(unittest.TestCase):
    """回复由宿主指明目标（run、turn）：完整问题可得、候选只按阶段与类型列、一次回答可覆盖多条、
    重入幂等、换了问题不落、失败不消费。"""

    SCRIPT = [
        {"id": "scope", "text": "不拆单。", "expected_turn": 1, "expected_kind": "story_gate",
         "expected_phase": "story", "deliver": []},
        {"id": "priority", "text": "先做签约。", "expected_turn": 2, "expected_kind": "story_gate",
         "expected_phase": "story", "deliver": []},
        {"id": "later", "text": "进 plan。", "expected_turn": 3, "expected_kind": "story_gate",
         "expected_phase": "spec", "deliver": []},
    ]

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.record = {"case": "c", "feature": "AR-1", "status": run_multi_case.WAITING_STATUS, "run_id": "run-1",
                       "current_phase": "story", "interaction_script": [dict(s) for s in self.SCRIPT],
                       "answered_steps": [], "interaction_index": 0, "supplements": [],
                       "last_awaiting": {"turn": 4, "kind": "story_gate", "prompt": "范围怎么定？先做哪个？"}}
        self.suite = {"bundle_root": self._tmp.name, "case_states": {"c": self.record}, "events": []}
        self.sent: list[tuple] = []
        self.answer: tuple = (0, {"ok": True, "delivered": []}, "", "")

    def fake_invoke(self, case_id, command, *args, suite=None):
        self.sent.append(args)
        return self.answer

    def reply(self, text: str = "不拆单，先做签约。", steps: tuple = ("scope", "priority"),
              kind: str = "planned", run: str = "run-1", turn: str = "4") -> tuple[int, dict]:
        with mock.patch.object(run_multi_case, "load_suite", return_value=(Path(self._tmp.name), self.suite)), \
                mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                mock.patch.object(run_multi_case, "save_suite"), \
                mock.patch.object(run_multi_case, "invoke_case", self.fake_invoke), \
                mock.patch("builtins.print") as printed:
            code = run_multi_case.command_reply("s", "c", text, "adaptive", "", [], list(steps), kind, run, turn)
        return code, json.loads(printed.call_args.args[0])

    def request(self) -> dict:
        with mock.patch.object(run_multi_case, "append_event"), \
                mock.patch.object(run_multi_case, "append_case_observation"):
            run_multi_case.request_host_reply(self.record, self.suite)
        return self.record["last_adaptive_request"]

    def observations(self) -> list[dict]:
        path = Path(self._tmp.name) / "cases" / "c" / "observations.jsonl"
        return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []

    def test_same_phase_steps_are_only_candidates(self) -> None:
        saved_prompt = self.record["last_awaiting"]["prompt"]
        self.record["last_awaiting"]["prompt"] = "长" * 3000
        long_got = self.request()
        self.assertEqual(3000, len(long_got["model_prompt"]))
        self.assertEqual((1200, True), (len(long_got["question"]), long_got["question_truncated"]))
        self.assertEqual(("run-1", 4), (long_got["run_id"], long_got["turn"]))
        self.record["last_awaiting"]["prompt"] = saved_prompt

        src_dir = Path(self._tmp.name) / "doc" / "features" / "AR-1" / "AR" / "story-src"
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / "state.json").write_text(json.dumps({"schema": 1, "feature": "AR-1"}), encoding="utf-8")
        self.record["workspace"] = self._tmp.name
        self.record["interaction_script"].append(
            {"id": "review", "text": "评审意见", "expected_turn": 4, "expected_kind": "story_gate",
             "expected_phase": "archived", "deliver": []})
        got = self.request()
        self.assertEqual(
            [("scope", True), ("priority", True), ("later", False), ("review", False)],
            [(c["id"], c["phase_ready"]) for c in got["candidate_steps"]],
        )
        self.assertEqual(
            {"id", "text", "deliver", "expected_kind", "expected_phase", "expected_turn", "phase_ready", "segment"},
            set(got["candidate_steps"][0]),
        )
        self.assertIn("软提示", got["plan_note"])
        self.assertEqual("adaptive_reply_required", self.record["interaction_state"])
        self.assertEqual(0, self.record["interaction_index"])

        # 当前阶段未知且前提（已归档）不成立时：仍列全部同段未答候选（phase_ready=False 软提示）、不代发、指针不动
        self.record.update({"current_phase": None, "highest_phase_reached": "spec",
                            "interaction_script": [self.record["interaction_script"][-1]]})
        with mock.patch.object(run_multi_case, "invoke_case",
                               side_effect=AssertionError("装置替宿主发了回复")):
            unready = self.request()
        self.assertEqual([("review", False)], [(c["id"], c["phase_ready"]) for c in unready["candidate_steps"]])
        self.assertEqual(("review", "host_reply_required", None), (unready["planned_step_id"], unready["reason"], unready["reply"]))
        self.assertEqual(0, self.record["interaction_index"])

    def test_bad_input_and_stale_targets_fail_before_sending(self) -> None:
        cases = {"重复 step": dict(steps=("scope", "scope")), "未知 step": dict(steps=("nope",)),
                 "planned 不带 step": dict(steps=()), "answered 带 step": dict(kind="answered"),
                 "旧 turn": dict(turn="3"), "别的 run": dict(run="run-0")}
        for label, kw in cases.items():
            with self.subTest(case=label):
                code, out = self.reply(**kw)
                self.assertEqual((1, False), (code, out["ok"]))
        self.record["last_awaiting"] = {"turn": 5, "kind": "story_gate", "prompt": "下一问"}
        code_old, out_old = self.reply(turn="4")
        self.assertEqual(1, code_old)
        self.assertIn("不是当前在等的那一问", out_old["error"])
        self.assertEqual([], self.sent, "预检失败仍发了")
        self.assertEqual([], self.record["answered_steps"])
        # expected_phase / expected_turn 仅作软提示，在未答窗口 turn="5" 不硬拒同段 --step later
        ok_code, ok_out = self.reply(text="现在就定范围与进阶段。", steps=("later",), turn="5")
        self.assertEqual((0, True), (ok_code, ok_out.get("ok")), ok_out)

    def test_a_retry_of_an_answered_turn_returns_the_old_result(self) -> None:
        """已答重试在阶段与等待类型推进后仍返回原不可变结果，不按新阶段拒绝也不再发；形态校验与拒改仍生效。"""
        self.assertEqual(0, self.reply()[0])
        self.record.update(status="running", current_phase="spec",
                           last_awaiting={"turn": 6, "kind": "spec_gate", "prompt": "进下一阶段？"})
        code, out = self.reply()
        self.assertEqual((0, True), (code, out.get("already_sent")), out)
        self.assertEqual(1, len(self.sent), "同一问同样的话又发了一次")
        self.assertEqual((1, False), (self.reply(steps=("scope", "scope"))[0], False), "重入也要先过参数形态")
        code, out = self.reply("改主意了，拆单。")
        self.assertEqual((1, False), (code, out["ok"]))
        self.assertEqual(1, len(self.sent))




class WorkspaceBoundaryTest(unittest.TestCase):
    def test_next_suite_clears_every_old_scene_under_sw_story(self) -> None:
        """旧 suite 工作区、离线模板、别的名字的临时现场都删；suite 的需求系统副本按同一工作区根算出确切位置删，
        同前缀的别的副本不动；output 下的运行证据保留。"""
        root = Path(tempfile.mkdtemp(prefix="story-cleanup-"))
        original_out = run_multi_case.OUT_ROOT
        original_gettempdir = tempfile.gettempdir
        try:
            output_root = root / "output/story"
            temp_root = root / "temp"
            old_output = output_root / "story-suite-old"
            new_output = output_root / "story-suite-new"
            old_workspace = temp_root / "sw-story/story-suite-old"
            old_output.mkdir(parents=True)
            new_output.mkdir(parents=True)
            old_workspace.mkdir(parents=True)
            run_multi_case.write_json(old_output / "suite.json", {
                "suite_id": "story-suite-old", "status": "finished",
                "case_states": {},
            })
            others = [temp_root / "sw-story" / name for name in ("offline-20261021-100544", "s2-replay")]
            for other in others:
                (other / "workspace-template").mkdir(parents=True)
            run_multi_case.OUT_ROOT = output_root
            tempfile.gettempdir = lambda: str(temp_root)
            system = run_multi_case.requirement_system_root(old_workspace)
            (system / "case-a").mkdir(parents=True)
            stranger = system.with_name(system.name + "0")
            stranger.mkdir()
            with mock.patch.object(run_multi_case, "_process_inventory",
                                   return_value=(True, [], None)):
                report = run_multi_case.cleanup_previous_test_runs(
                    new_output, "story-suite-new")
            self.assertEqual("completed", report["status"])
            self.assertFalse(old_workspace.exists())
            self.assertFalse(any(other.exists() for other in others), "没登记、名字不像 suite 的临时现场没清")
            self.assertFalse(system.exists(), "suite 的需求系统副本没随工作区删")
            self.assertTrue(stranger.is_dir(), "按前缀带删了别的需求系统副本")
            self.assertTrue((old_output / "suite.json").is_file(), "删了 output 下的运行证据")
            self.assertTrue(new_output.exists())
        finally:
            run_multi_case.OUT_ROOT = original_out
            tempfile.gettempdir = original_gettempdir
            shutil.rmtree(root, ignore_errors=True)

    def test_a_link_out_of_sw_story_stops_the_cleanup_and_its_target_is_kept(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-cleanup-link-"))
        self.addCleanup(shutil.rmtree, root, True)
        outside, sw, new_output = root / "elsewhere", root / "temp/sw-story", root / "output/story/story-suite-new"
        for path in (outside, sw, new_output):
            path.mkdir(parents=True)
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        if os.name == "nt":
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(sw / "linked"), str(outside)],
                                  capture_output=True, text=True)
            if made.returncode:
                self.skipTest(f"建不了目录联接：{made.stderr}")
        else:
            (sw / "linked").symlink_to(outside, target_is_directory=True)
        with mock.patch.object(run_multi_case, "OUT_ROOT", root / "output/story"), \
                mock.patch.object(tempfile, "gettempdir", return_value=str(root / "temp")), \
                mock.patch.object(run_multi_case, "_process_inventory", return_value=(True, [], None)), \
                self.assertRaises(SystemExit):
            run_multi_case.cleanup_previous_test_runs(new_output, "story-suite-new")
        report = run_multi_case.read_json(new_output / "previous-run-cleanup.json", {})
        self.assertEqual("blocked_path_boundary", report["targets"][0]["status"])
        self.assertEqual("keep", (outside / "keep.txt").read_text(encoding="utf-8"))





    def test_a_failed_delete_returns_every_attempt_instead_of_raising(self) -> None:
        """进程表不可读先拦；删不掉时不抛异常带走记录：每次尝试与剩余路径都回给调用方，removed 以目录确实不在为准。"""
        root = Path(tempfile.mkdtemp(prefix="story-rm-"))
        self.addCleanup(shutil.rmtree, root, True)
        (root / "tree" / "sub").mkdir(parents=True)
        (root / "tree" / "sub" / "f.txt").write_text("x", encoding="utf-8")
        with mock.patch.object(run_multi_case, "_process_inventory", return_value=(False, [], "枚举失败")):
            blocked = run_multi_case._remove_tree_with_recovery(root / "tree")
        self.assertEqual((False, "blocked_process_recheck"), (blocked["removed"], blocked["attempts"][0]["status"]))
        self.assertTrue((root / "tree").exists())

        with mock.patch.object(run_multi_case, "_process_inventory", return_value=(True, [], None)), \
                mock.patch.object(run_multi_case.shutil, "rmtree", side_effect=OSError(145, "目录不是空的")), \
                mock.patch.object(run_multi_case.time, "sleep"):
            outcome = run_multi_case._remove_tree_with_recovery(root / "tree", attempts=3)
        self.assertFalse(outcome["removed"])
        self.assertEqual(["retry"] * 3, [a["status"] for a in outcome["attempts"]])
        self.assertIn("目录不是空的", outcome["error"])
        self.assertIn(str(Path("sub") / "f.txt"), outcome["remaining"])
        with mock.patch.object(run_multi_case, "_process_inventory", return_value=(True, [], None)):
            done = run_multi_case._remove_tree_with_recovery(root / "tree")
        self.assertEqual((True, [], None), (done["removed"], done["remaining"], done["error"]))

    def _deep_tree(self, root: Path) -> tuple[Path, Path]:
        """一棵叶子路径超过 300 字符的树（用长路径前缀建，普通路径够不着叶子）。"""
        tree = root / "tree"
        leaf = tree.joinpath(*[ch * 60 for ch in "abcde"])
        run_multi_case._long(leaf).mkdir(parents=True)
        (run_multi_case._long(leaf) / "f.txt").write_text("x", encoding="utf-8")
        self.assertGreater(len(str(leaf / "f.txt")), 300)
        return tree, leaf




    def _seed_workspace(self, materialized: list[str]) -> tuple[dict, dict, Path]:
        root = Path(tempfile.mkdtemp(prefix="story-seed-"))
        self.addCleanup(shutil.rmtree, root, True)
        ws = root / "ws"
        for name in materialized:
            (ws / "framework" / "agents" / name).mkdir(parents=True)
            (ws / "framework" / "agents" / name / "adapter.yaml").write_text(f"adapter_name: {name}\n", encoding="utf-8")
        (ws / "framework" / "harness").mkdir(parents=True, exist_ok=True)
        run_multi_case.write_json(ws / "framework.config.json", {"materialized_adapters": materialized})
        (root / "suite").mkdir()
        return {"bundle_root": str(root / "suite")}, {"case": "c1", "workspace": str(ws)}, root

    def test_seed_agent_adapter_mapped_unmapped_and_refused(self) -> None:
        """已选 CLI 映射走 --select-adapter；未映射不猜；被拒如实记 failed。"""
        suite, case, root = self._seed_workspace(["generic", "deepseek-harness", "opencode"])
        done = subprocess.CompletedProcess([], 0, stdout='{"ok": true, "code": "ok", "activeAdapter": "deepseek-harness"}', stderr="")
        with mock.patch.object(run_multi_case.subprocess, "run", return_value=done) as run:
            seed = run_multi_case.seed_agent_adapter(suite, case, "dsh")
        command = run.call_args.args[0]
        self.assertIn("--select-adapter deepseek-harness", command)
        self.assertIn(f'--project-root "{case["workspace"]}"', command)
        self.assertEqual(("seeded", "deepseek-harness"), (seed["status"], seed["adapter"]))
        boundary = run_multi_case.read_json(root / "suite" / "workspace-boundary.json", {})
        self.assertEqual("seeded", boundary["adapter_seed"]["c1"]["status"])

        suite2, case2, _ = self._seed_workspace(["generic", "cursor"])
        with mock.patch.object(run_multi_case.subprocess, "run") as run2:
            unmapped = run_multi_case.seed_agent_adapter(suite2, case2, "agent")
        run2.assert_not_called()
        self.assertEqual(("unmapped", None), (unmapped["status"], unmapped["adapter"]))

        suite3, case3, _ = self._seed_workspace(["deepseek-harness"])
        refused = subprocess.CompletedProcess([], 1, stdout='{"ok": false, "code": "needs_adapter_choice"}', stderr="坏了")
        with mock.patch.object(run_multi_case.subprocess, "run", return_value=refused):
            failed = run_multi_case.seed_agent_adapter(suite3, case3, "dsh")
        self.assertEqual(("failed", "needs_adapter_choice"), (failed["status"], failed["code"]))

    def _start_dsh(self, suite: dict, case: dict, seed_result: str) -> mock.MagicMock:
        """真实 start_one，Git 边界与 CLI 调用换替身；播种走真实 seed_agent_adapter，只把 Framework 的选择命令换成给定回答。"""
        answer = subprocess.CompletedProcess([], 0 if '"ok": true' in seed_result else 1, stdout=seed_result, stderr="")
        with mock.patch.object(run_multi_case, "select_healthy_cli", return_value=(0, "dsh-1")), \
                mock.patch.object(run_multi_case, "suite_cli_configurations", return_value=[{"name": "dsh"}]), \
                mock.patch.object(run_multi_case.subprocess, "run", return_value=answer), \
                mock.patch.object(run_multi_case, "append_event"), \
                mock.patch.object(run_multi_case, "ensure_case_git", return_value={"status": "ready"}), \
                mock.patch.object(run_multi_case, "invoke_case", side_effect=RuntimeError("到了启动 CLI 这一步")) as invoke:
            try:
                run_multi_case.start_one(case, suite)
            except RuntimeError:
                pass
        return invoke

    def test_a_dsh_case_starts_only_on_the_dsh_host(self) -> None:
        """R4：所选 dsh 而播种失败或实际 adapter 不是 deepseek-harness：停在 coordinator_start_failed，不启动工作进程；
        修好后重试重新播种（失败的播种不当缓存），身份一致时才走到启动 CLI。"""
        suite, case, root = self._seed_workspace(["deepseek-harness", "opencode"])
        (Path(case["workspace"]) / "framework/agents/deepseek-harness/adapter.yaml").write_text(
            "adapter_name: deepseek-harness\nimage_input: none\nvisual_provider:\n  readonly_invoke: profile_read_only_patch\n", encoding="utf-8")
        for label, answer in (("播种失败", '{"ok": false, "code": "needs_adapter_choice"}'),
                              ("实际是 opencode", '{"ok": true, "code": "ok", "activeAdapter": "opencode"}')):
            with self.subTest(label):
                case.pop("status", None)
                invoke = self._start_dsh(suite, case, answer)
                invoke.assert_not_called()
                self.assertEqual("coordinator_start_failed", case["status"])
                self.assertIn("adapter_seed", case["last_error"])
        invoke = self._start_dsh(suite, case, '{"ok": true, "code": "ok", "activeAdapter": "deepseek-harness"}')
        invoke.assert_called_once()
        self.assertEqual(("seeded", "deepseek-harness"), (case["adapter_seed"]["status"], case["adapter_seed"]["adapter"]))
        caps = case["host_capabilities"]
        self.assertEqual("deepseek-harness", caps["adapter"])
        self.assertEqual("none", caps["declared"]["image_input"])
        self.assertEqual({"readonly_invoke": "profile_read_only_patch"}, caps["declared"]["visual_provider"])
        self.assertNotIn("verifier_subagent", caps["declared"])
        self.assertIn("visual_provider_invocation", caps["verified"])
        self.assertTrue(caps["visual_review_possible"])

    def _session_file(self, path: Path, rows: list[dict]) -> None:
        """用 Node 内置 zstd 写一个两帧的会话文件（dsh 的 session.v4.jsonl.zstd 就是多帧首尾相接）。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(r, ensure_ascii=False) + "\n" for r in rows]
        script = ("const fs=require('fs'),z=require('zlib');const p=JSON.parse(process.argv[2]);"
                  "fs.writeFileSync(process.argv[1],Buffer.concat(p.map(s=>z.zstdCompressSync(Buffer.from(s)))));")
        halves = ["".join(lines[:1]), "".join(lines[1:])]
        subprocess.run(["node", "-e", script, str(path), json.dumps(halves)], check=True)

    def _native_fixture(self) -> tuple[dict, dict, Path, Path]:
        root = Path(tempfile.mkdtemp(prefix="story-native-"))
        self.addCleanup(shutil.rmtree, root, True)
        ws, run_dir, home = root / "ws", root / "run", root / "dsh"
        ws.mkdir()
        (run_dir / "cli-runtime" / "r1").mkdir(parents=True)
        run_multi_case.write_json(run_dir / "cli-runtime" / "r1" / "run.json", {"cli": "dsh", "session_id": "session-p1"})
        sessions = home / "sessions" / "--ws--"
        self._session_file(sessions / "session-p1" / "session.v4.jsonl.zstd", [
            {"type": "session", "version": 4, "id": "session-p1", "cwd": str(ws)},
            {"type": "subagent/catalog", "data": {"childId": "c1", "label": "审查"}}])
        self._session_file(sessions / "c1" / "session.v4.jsonl.zstd", [
            {"type": "session", "version": 4, "id": "c1", "parentSession": "session-p1", "cwd": str(ws)}])
        return {"bundle_root": str(root)}, {"case": "c", "run_id": "r", "workspace": str(ws)}, run_dir, home

    def _capture(self, suite: dict, record: dict, run_dir: Path, home: Path) -> dict:
        with mock.patch.object(run_multi_case, "run_pointer_state", return_value={"run_dir": str(run_dir)}), \
                mock.patch.dict(os.environ, {"DSH_HOME": str(home)}):
            return run_multi_case.capture_native_sessions(suite, record)


    def test_missing_ambiguous_or_foreign_sessions_and_failed_copy_are_reported_not_guessed(self) -> None:
        suite, record, run_dir, home = self._native_fixture()
        shutil.copytree(home / "sessions" / "--ws--" / "c1", home / "sessions" / "--other--" / "c1")
        out = self._capture(suite, record, run_dir, home)
        self.assertEqual("incomplete", out["status"])
        self.assertEqual([("c1", "候选 2 个")], [(x["session_id"], x["reason"]) for x in out["not_captured"]])

        out = self._capture(suite, dict(record, workspace=str(home)), run_dir, home)
        self.assertFalse(out["sessions"][0]["header_matches"], "别的工程的会话被当成本 run 的")
        self.assertEqual(("incomplete", []), (out["status"], out["sessions"][0]["children"]), "别的工程的 catalog 被当成本 run 的子级来源")
        self.assertTrue((run_dir / "native-sessions" / "session-p1" / "session.v4.jsonl.zstd").is_file())

        shutil.rmtree(home / "sessions" / "--ws--" / "session-p1")
        out = self._capture(suite, record, run_dir, home)
        self.assertEqual([("session-p1", "候选 0 个")], [(x["session_id"], x["reason"]) for x in out["not_captured"]])

        suite2, record2, run_dir2, home2 = self._native_fixture()
        real = run_multi_case._copy_session

        def copy(source: Path, destination: Path) -> dict:
            if source.parent.name == "c1":
                raise PermissionError("被占用（注入）")
            return real(source, destination)

        with mock.patch.object(run_multi_case, "_copy_session", copy):
            out2 = self._capture(suite2, record2, run_dir2, home2)
        self.assertEqual("incomplete", out2["status"])
        self.assertEqual(["c1"], [x["session_id"] for x in out2["not_captured"]])
        self.assertIn("复制失败", out2["not_captured"][0]["reason"])
        self.assertEqual(([], True), (out2["sessions"][0]["problems"], out2["sessions"][0]["header_matches"]),
                         "子会话复制失败连累了已取得的父会话")


    def test_a_child_that_cannot_be_trusted_makes_the_capture_incomplete(self) -> None:
        """子会话解不开、头部 id 不是 catalog 登记的、parentSession 指向别处：都拷了原字节，但整体不算取得。"""
        child = Path("sessions") / "--ws--" / "c1" / "session.v4.jsonl.zstd"
        cases = {
            "坏 zstd": lambda home: (home / child).write_bytes(b"not zstd"),
            "子头 id 不符": lambda home: self._session_file(home / child, [
                {"type": "session", "version": 4, "id": "c9", "parentSession": "session-p1"}]),
            "parentSession 不符": lambda home: self._session_file(home / child, [
                {"type": "session", "version": 4, "id": "c1", "parentSession": "session-x"}]),
        }
        for name, spoil in cases.items():
            with self.subTest(name):
                suite, record, run_dir, home = self._native_fixture()
                spoil(home)
                out = self._capture(suite, record, run_dir, home)
                self.assertEqual("incomplete", out["status"], out)
                copied = out["sessions"][0]["children"][0]
                self.assertTrue(copied["problems"], copied)
                self.assertEqual((home / child).read_bytes(), Path(copied["copy"]).read_bytes(), "取证失败的原件没留")
                manifest = run_multi_case.read_json(run_dir / "native-sessions" / "manifest.json", {})
                self.assertEqual("incomplete", manifest["status"])





    def fake_demo(self, root: Path) -> Path:
        """一个最小但完整的 2.0 消费工程：业务、framework、配置、入口文件、宿主目录、2.0 扩展与依赖。"""
        from ext_workspace import DEV_EXT_ROOT  # noqa: PLC0415
        demo = root / "demo"
        for relative in ("01-Product/src/main", "01-Product/src/test", "framework/harness/state",
                         ".opencode/plugin", "framework/harness/node_modules/pkg"):
            (demo / relative).mkdir(parents=True, exist_ok=True)
        shutil.copytree(DEV_EXT_ROOT, demo / "doc" / "extensions",
                        ignore=shutil.ignore_patterns("__pycache__", ".adapt"))
        (demo / "01-Product/src/main/main.ets").write_text("product", encoding="utf-8")
        (demo / "01-Product/src/test/Case.test.ets").write_text("业务单测", encoding="utf-8")
        (demo / "framework/harness/state/phase.json").write_text("state", encoding="utf-8")
        (demo / "framework/harness/state/.gitkeep").write_text("", encoding="utf-8")
        (demo / ".opencode/plugin/publish.js").write_text("x", encoding="utf-8")
        (demo / "framework/harness/node_modules/pkg/i.js").write_text("dep", encoding="utf-8")
        (demo / "framework.config.json").write_text("{}", encoding="utf-8")
        (demo / "framework.local.json").write_text(
            '{"schema_version": "1.0", "agent_adapter": "opencode",'
            ' "toolchain": {"devEcoStudio": {"installPath": "D:/DevEco"}}}', encoding="utf-8")
        for name in ("AGENTS.md", "CLAUDE.md"):
            (demo / name).write_text("# demo\n\n## 实例扩展\n\n", encoding="utf-8")
        (demo / ".gitignore").write_text("node_modules/\ndoc/features/\nframework/harness/state/*\n"
                                         "!framework/harness/state/.gitkeep\n", encoding="utf-8")
        # 与真实布局一致：demo 是外层仓里的子目录，自己不是仓
        for cmd in (["init", "-q"], ["add", "-A"],
                    ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "发布基线"]):
            subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
        return demo

    def setUp(self) -> None:
        super().setUp()
        # 换被测 Framework 与原生物化由 test_verifier_chain_in_workspace 从空目录建两次核过；
        # 这里的假 demo 没有真 Framework，替换 install_framework_under_test 测装配边界、2.0 同源核对与失败作废。
        self.framework_calls: list[str] = []

        def fake_framework(template):
            self.framework_calls.append(str(template))
            return {"release_commit": "fake"}

        framework_patcher = mock.patch.object(run_multi_case, "install_framework_under_test", fake_framework)
        framework_patcher.start()
        self.addCleanup(framework_patcher.stop)
        real_run = subprocess.run
        def fake_node_checks(cmd, *a, **k):
            if cmd and cmd[0] == "node":
                joined = " ".join(str(x) for x in cmd)
                if "adapt-scan.mjs" in joined and "--status" in joined:
                    return subprocess.CompletedProcess(cmd, 0, json.dumps({"adaptation_complete": True}), "")
                if "adapt-scan.mjs" in joined and "--check" in joined:
                    return subprocess.CompletedProcess(cmd, 0, "[adapt-scan] 核对通过\n", "")
                if "extension.ts" in joined and "prepare-skill" in joined:
                    return subprocess.CompletedProcess(cmd, 0, json.dumps({"ok": True}), "")
                if "entries.mjs" in joined and "--action check" in joined:
                    return subprocess.CompletedProcess(cmd, 0, "[entries] check ok\n", "")
            return real_run(cmd, *a, **k)
        node_patcher = mock.patch.object(run_multi_case.subprocess, "run", side_effect=fake_node_checks)
        node_patcher.start()
        self.addCleanup(node_patcher.stop)

    def build_template(self, demo: Path, suite_id: str) -> Path:
        root = demo.parent
        suite_root = root / "suite"
        suite_root.mkdir(parents=True, exist_ok=True)
        original = run_multi_case.DEMO_ROOT
        run_multi_case.DEMO_ROOT = demo
        self.addCleanup(setattr, run_multi_case, "DEMO_ROOT", original)
        template, ws_root = run_multi_case.create_workspace_template(suite_root, suite_id)
        self.addCleanup(shutil.rmtree, ws_root, True)
        return template

    def test_the_template_is_demo_plus_the_dev_source(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-multi-boundary-"))
        self.addCleanup(shutil.rmtree, root, True)
        demo = self.fake_demo(root)
        snapshot = {p.relative_to(demo).as_posix(): p.read_bytes() for p in demo.rglob("*") if p.is_file()}
        template = self.build_template(demo, f"boundary-test-{os.getpid()}")

        self.assertTrue((template / "01-Product/src/main/main.ets").is_file())
        self.assertTrue((template / "01-Product/src/test/Case.test.ets").is_file(), "业务模块自己的单测目录被当成维护目录丢了")
        self.assertTrue((template / ".opencode/plugin/publish.js").is_file())
        self.assertTrue((template / "framework/harness/node_modules/pkg/i.js").is_file())
        self.assertFalse((template / "framework/harness/state/phase.json").exists())
        self.assertTrue((template / "framework/harness/state/.gitkeep").is_file())
        self.assertEqual([], list((template / "doc/features").iterdir()), "template 的需求目录应是空的")
        ext = template / "doc/extensions"
        dev_base = run_multi_case.publish_to_demo.package_base_dir(run_multi_case.DEV_SOURCE)
        self.assertIsNotNone(dev_base)
        ext_base = ext / "devops" / "base" if (ext / "devops" / "base").is_dir() else ext / "base"
        for rel in run_multi_case.publish_to_demo.enumerate_source(dev_base):
            self.assertTrue(run_multi_case._files_equal_text_lf_or_binary(dev_base / rel, ext_base / rel), rel)
        self.assertFalse((ext / "base").exists(), "template 出现旧 1.x doc/extensions/base 混装")
        self.assertTrue((ext / "devops" / "knowledge" / "manifest.yaml").is_file(), "2.0 业务知识清单缺失")
        self.assertEqual([str(template)], self.framework_calls, "被测 Framework 没有装进 template")
        after = {p.relative_to(demo).as_posix(): p.read_bytes() for p in demo.rglob("*") if p.is_file()}
        self.assertEqual(snapshot, after, "装配写了 demo")
        boundary = run_multi_case.read_json(root / "suite" / "workspace-boundary.json")
        self.assertEqual("verified_demo_candidate", boundary["installed"]["status"])
        self.assertTrue(boundary["demo"]["head"], "没记下装配所用的 demo 提交")
        local_identity = run_multi_case.read_json(template / "framework.local.json")
        self.assertNotIn("agent_adapter", local_identity, "demo 的按工作区运行身份漏进了 template")
        self.assertEqual({"installPath": "D:/DevEco"}, local_identity["toolchain"]["devEcoStudio"],
                         "剥离运行身份时不能动其它本地配置")
        self.assertEqual(["framework.local.json:agent_adapter"], boundary["neutralized_runtime_identity"],
                         "剥过的键要记进 boundary，供身份核对")


    def test_an_unclean_demo_is_not_assembled(self) -> None:
        """demo 是发布基线：业务或宿主文件有没提交的改动、git 查询失败，都不复制、不建 template。"""
        cases = {
            "业务文件改了": lambda demo: (demo / "01-Product/src/main/main.ets").write_text("人改了", encoding="utf-8"),
            "宿主文件新增": lambda demo: (demo / ".opencode/plugin/extra.js").write_text("y", encoding="utf-8"),
        }
        for name, dirty in cases.items():
            with self.subTest(name):
                root = Path(tempfile.mkdtemp(prefix="story-multi-dirty-"))
                self.addCleanup(shutil.rmtree, root, True)
                demo = self.fake_demo(root)
                dirty(demo)
                suite_id = f"dirty-demo-{os.getpid()}-{len(name)}"
                with self.assertRaises(SystemExit) as caught:
                    self.build_template(demo, suite_id)
                self.assertIn("没提交的改动", str(caught.exception))
                self.assertFalse((Path(tempfile.gettempdir()) / "sw-story" / suite_id).exists())
        with self.subTest("git 查询失败"):
            root = Path(tempfile.mkdtemp(prefix="story-multi-gitfail-"))
            self.addCleanup(shutil.rmtree, root, True)
            demo = self.fake_demo(root)
            suite_id = f"git-fail-{os.getpid()}"
            failing = mock.patch.object(run_multi_case.publish_to_demo, "git_dirty",
                                        side_effect=run_multi_case.publish_to_demo.InputError(["模拟失败"]))
            with failing, self.assertRaises(SystemExit) as caught:
                self.build_template(demo, suite_id)
            self.assertIn("查不出", str(caught.exception))
            self.assertFalse((Path(tempfile.gettempdir()) / "sw-story" / suite_id).exists())
        with self.subTest("提交查询失败"):
            root = Path(tempfile.mkdtemp(prefix="story-multi-headfail-"))
            self.addCleanup(shutil.rmtree, root, True)
            demo = self.fake_demo(root)
            suite_id = f"head-fail-{os.getpid()}"
            real = subprocess.run

            def failing(cmd, *a, **k):
                if cmd[:1] == ["git"] and cmd[-2:] == ["rev-parse", "HEAD"]:
                    return subprocess.CompletedProcess(cmd, 128, "", "fatal: 模拟失败")
                return real(cmd, *a, **k)

            with mock.patch.object(run_multi_case.subprocess, "run", failing), \
                    self.assertRaises(SystemExit) as caught:
                self.build_template(demo, suite_id)
            self.assertIn("提交查不出", str(caught.exception))
            self.assertFalse((Path(tempfile.gettempdir()) / "sw-story" / suite_id).exists())

        with self.subTest("features_left_in_demo"):
            root = Path(tempfile.mkdtemp(prefix="story-multi-features-"))
            self.addCleanup(shutil.rmtree, root, True)
            demo = self.fake_demo(root)
            (demo / "doc/features/REAL01").mkdir(parents=True)
            (demo / "doc/features/REAL01/spec.md").write_text("真实需求", encoding="utf-8")
            suite_id = f"features-left-{os.getpid()}"
            with self.assertRaises(SystemExit) as caught:
                self.build_template(demo, suite_id)
            self.assertIn("demo/doc/features", str(caught.exception))
            self.assertTrue((demo / "doc/features/REAL01/spec.md").is_file(), "装配动了 demo 里的产物")
            self.assertFalse((Path(tempfile.gettempdir()) / "sw-story" / suite_id).exists(), "停下前已经建了 template")

        with self.subTest("install_fails"):
            root = Path(tempfile.mkdtemp(prefix="story-multi-install-"))
            self.addCleanup(shutil.rmtree, root, True)
            demo = self.fake_demo(root)
            (demo / "doc" / "extensions" / "base").mkdir(parents=True, exist_ok=True)
            (demo / "doc" / "extensions" / "base" / "legacy.txt").write_text("old", encoding="utf-8")
            for cmd in (["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "legacy drift"]):
                subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
            with self.assertRaises(SystemExit) as caught:
                self.build_template(demo, f"install-fail-{os.getpid()}")
            self.assertIn("拒绝旧布局", str(caught.exception))



    def test_batch_promotion_keeps_later_features_and_is_idempotent(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-promotion-batch-"))
        original_repo = run_multi_case.DEMO_ROOT
        original_features = run_multi_case.FEATURES_ROOT
        try:
            host = root / "host"
            bundle = root / "bundle"
            (host / "01-Product").mkdir(parents=True)
            (host / "01-Product/base.txt").write_text("base", encoding="utf-8")
            main_baseline = run_multi_case.snapshot_workspace_sources(host)
            suite = {"suite_id": "suite-batch", "bundle_root": str(bundle),
                     "main_source_baseline": main_baseline}
            auth_ref = root / "auth-case-1.json"
            auth_ref.write_text(json.dumps({
                "suite_id": "suite-batch", "case": "case-1", "run_id": "run-1",
                "allowed_paths": ["01-Product/base.txt"],
            }, ensure_ascii=False), encoding="utf-8")
            records = []
            for index in (1, 2):
                workspace = root / f"workspace-{index}"
                shutil.copytree(host, workspace)
                feature = f"AR-{index}"
                feature_root = workspace / "doc/features" / feature
                feature_root.mkdir(parents=True)
                (feature_root / "story.md").write_text(feature, encoding="utf-8")
                baseline = run_multi_case.snapshot_workspace_sources(workspace)
                if index == 1:
                    (workspace / "01-Product/base.txt").write_text(
                        "case-one", encoding="utf-8")
                baseline_path = bundle / f"cases/case-{index}/workspace-baseline.json"
                baseline_path.parent.mkdir(parents=True)
                run_multi_case.write_json(baseline_path, baseline)
                records.append({
                    "case": f"case-{index}", "feature": feature,
                    "run_id": f"run-{index}",
                    "workspace": str(workspace),
                    "workspace_baseline": str(baseline_path),
                    "status": "finished", "execution_status": "finished",
                    "effective_end_at": {"kind": "phase", "phase": "coding"},
                    "closure": {"target_closed": True},
                    "isolation": {"contaminated": False},
                })
            run_multi_case.DEMO_ROOT = host
            maintenance = root / "maintenance/doc/features"
            run_multi_case.FEATURES_ROOT = maintenance

            first = run_multi_case.promote_case_workspace(suite, records[0], source_promotion_refs=[str(auth_ref)])
            second = run_multi_case.promote_case_workspace(suite, records[1], source_promotion_refs=[str(auth_ref)])
            repeated = run_multi_case.promote_case_workspace(suite, records[0], source_promotion_refs=[str(auth_ref)])

            self.assertEqual("promoted", first["status"])
            self.assertEqual("promoted", second["status"])
            self.assertEqual("already_promoted", repeated["status"])
            self.assertTrue(repeated["accepted"])
            self.assertEqual("AR-1", (maintenance / "AR-1/story.md").read_text())
            self.assertEqual("AR-2", (maintenance / "AR-2/story.md").read_text())
            self.assertFalse((host / "doc/features").exists(), "需求产物回流进了 demo")
            self.assertEqual("case-one", (host / "01-Product/base.txt").read_text())
        finally:
            run_multi_case.DEMO_ROOT = original_repo
            run_multi_case.FEATURES_ROOT = original_features
            shutil.rmtree(root, ignore_errors=True)


class FeaturesFlowBackToTheMaintenanceDoc(unittest.TestCase):
    """检查点快照与 update 终态都回流到维护仓 doc/features；重复回流幂等，内容不同的目标两边都留。"""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="story-flow-back-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.demo = self.root / "demo"
        (self.demo / "01-Product").mkdir(parents=True)
        self.features = self.root / "maintenance/doc/features"
        for name, value in (("DEMO_ROOT", self.demo), ("FEATURES_ROOT", self.features),
                            ("SUITES_ROOT", self.root / "suites")):
            self.addCleanup(setattr, run_multi_case, name, getattr(run_multi_case, name))
            setattr(run_multi_case, name, value)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)

    def workspace_with(self, name: str, text: str, feature: str = "AR-9") -> Path:
        workspace = self.root / name
        (workspace / "doc/features" / feature).mkdir(parents=True)
        (workspace / "doc/features" / feature / "story.md").write_text(text, encoding="utf-8")
        return workspace

    def test_the_checkpoint_snapshot_lands_in_the_maintenance_doc(self) -> None:
        suite_id = "suite-flow"
        bundle = self.root / "suites" / suite_id
        cp_dir = bundle / "cases" / "case-9" / "run-9" / "checkpoints"
        snapshot = cp_dir / "after_initial"
        snapshot.mkdir(parents=True)
        (snapshot / "story.md").write_text("第一段", encoding="utf-8")
        digest = run_multi_case._checkpoint_tree_digest(snapshot)
        deps = cp_dir / "after_initial.dependencies"
        deps.mkdir(parents=True)
        (deps / "manifest.json").write_bytes(
            (json.dumps({"status": "complete", "tree_digest": digest, "dependencies": []}) + "\n").encode("utf-8"))
        dep_sha = hashlib.sha256((deps / "manifest.json").read_bytes()).hexdigest()
        rev = cp_dir / "after_initial.review"
        rev.mkdir(parents=True)
        ev_bytes = b'{"seq":1,"type":"text","content":"ok"}\n'
        (rev / "events.jsonl").write_bytes(ev_bytes)
        (rev / "manifest.json").write_bytes((json.dumps({
            "schema_version": 2, "tree_digest": digest, "dependencies_manifest_sha256": dep_sha,
            "files": {"events.jsonl": hashlib.sha256(ev_bytes).hexdigest()}, "missing_items": [],
        }) + "\n").encode("utf-8"))
        rev_sha = hashlib.sha256((rev / "manifest.json").read_bytes()).hexdigest()
        recorded = {"path": str(deps), "manifest_sha256": dep_sha}
        recorded_rev = {"path": str(rev), "manifest_sha256": rev_sha}
        record = {"case": "case-9", "run_id": "run-9", "feature": "AR-9", "status": "awaiting_reply",
                  "checkpoints": {"after_initial": {"path": str(snapshot), "digest": digest,
                                                    "dependencies": recorded, "review": recorded_rev}}}
        run_multi_case.write_json(bundle / "suite.json", {"bundle_root": str(bundle),
                                                          "case_states": {"case-9": record}, "events": []})
        with mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                mock.patch("sys.stdout"):
            first = run_multi_case.command_promote_checkpoint(suite_id, "case-9", "after_initial")
            again = run_multi_case.command_promote_checkpoint(suite_id, "case-9", "after_initial")
            # 目的地被改为不同内容时：报 destination_conflict (返回 1) 且保留目的地
            (self.features / "AR-9/story.md").write_text("目的地人工修改", encoding="utf-8")
            conflict = run_multi_case.command_promote_checkpoint(suite_id, "case-9", "after_initial")
            # 快照正文被篡改（与登记 digest 漂移）：直接拒绝回流
            (snapshot / "story.md").write_text("被改过的快照", encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                run_multi_case.command_promote_checkpoint(suite_id, "case-9", "after_initial")
            self.assertIn("漂移", str(cm.exception))
        self.assertEqual((0, 0, 1), (first, again, conflict))
        self.assertEqual("目的地人工修改", (self.features / "AR-9/story.md").read_text(encoding="utf-8"))
        self.assertFalse((self.demo / "doc/features").exists(), "检查点快照回流进了 demo")


    def test_the_update_terminal_lands_under_its_own_name_and_conflicts_keep_both(self) -> None:
        suite = {"bundle_root": str(self.root / "bundle"),
                 "main_source_baseline": run_multi_case.snapshot_workspace_sources(self.demo)}

        def record(workspace: Path, case: str, after_initial: str = "", feature: str = "AR-9", **extra) -> dict:
            baseline = self.root / "bundle/cases" / case / "workspace-baseline.json"
            run_multi_case.write_json(baseline, run_multi_case.snapshot_workspace_sources(workspace))
            return {"case": case, "feature": feature, "workspace": str(workspace),
                    "workspace_baseline": str(baseline), "status": "finished",
                    "execution_status": "finished", "after_initial": after_initial, **extra}

        plain_ws = self.workspace_with("ws-plain", "普通终态")
        report = plain_ws / "doc/reports/story/AR-9/k1/review-original.1.md"
        report.parent.mkdir(parents=True)
        report.write_text("审查原件", encoding="utf-8")
        plain = record(plain_ws, "case-plain")
        update = record(self.workspace_with("ws-update", "更新后的终态"), "case-update", "update",
                        resumed_update={"text": "按评审更新"},
                        checkpoints={"initial": {"path": "a"}, "update": {"path": "b"}})
        self.assertEqual("promoted", run_multi_case.promote_case_workspace(suite, plain)["status"])
        kept = self.root / "bundle/cases/case-plain/story-reports/k1/review-original.1.md"
        self.assertEqual("审查原件", kept.read_text(encoding="utf-8"), "需求目录外的 Story 审查报告没留进证据")
        landed = run_multi_case.promote_case_workspace(suite, update)
        self.assertEqual(("promoted", "update", False), (landed["status"], landed["segment"], landed["partial"]))
        self.assertEqual("普通终态", (self.features / "AR-9/story.md").read_text(encoding="utf-8"))
        self.assertEqual("更新后的终态", (self.features / "AR-9-update/story.md").read_text(encoding="utf-8"))

        # 计划了 update 但只跑了第一段就停：回流到原编号并标未走完，不冒称 update
        stopped = record(self.workspace_with("ws-stopped", "只有第一段", "AR-8"), "case-stopped", "update",
                         feature="AR-8", status="stop_failed")
        landed = run_multi_case.promote_case_workspace(suite, stopped)
        self.assertEqual(("promoted", "initial", True), (landed["status"], landed["segment"], landed["partial"]))
        self.assertEqual("只有第一段", (self.features / "AR-8/story.md").read_text(encoding="utf-8"))
        self.assertFalse((self.features / "AR-8-update").exists(), "只跑了第一段却按 update 命名")

        other = record(self.workspace_with("ws-other", "另一份普通终态"), "case-other")
        result = run_multi_case.promote_case_workspace(suite, other)
        self.assertIn("feature_destination_conflict", json.dumps(result, ensure_ascii=False))
        self.assertEqual("普通终态", (self.features / "AR-9/story.md").read_text(encoding="utf-8"), "冲突时覆盖了目标")
        self.assertTrue((self.root / "ws-other/doc/features/AR-9/story.md").is_file(), "冲突时动了来源")
        self.assertFalse((self.demo / "doc/features").exists(), "终态回流进了 demo")

    def test_the_blueprint_flows_back_inside_its_requirement(self) -> None:
        """蓝图与需求同根：终态回流带着需求目录就带回了蓝图，不另找一份工作区。"""
        suite = {"bundle_root": str(self.root / "bundle"),
                 "main_source_baseline": run_multi_case.snapshot_workspace_sources(self.demo)}
        workspace = self.workspace_with("ws-bp", "终态")
        features = workspace / "doc/features"
        self.assertIsNone(run_multi_case.run_layout.bound_blueprint(features, "AR-9"), "还没有蓝图却认出了一份")
        (features / "AR-9/blueprint").mkdir(parents=True)
        (features / "AR-9/blueprint/component-blueprint.yaml").write_text("设计", encoding="utf-8")
        self.assertEqual("AR-9", run_multi_case.run_layout.bound_blueprint(features, "AR-9"))
        baseline = self.root / "bundle/cases/case-bp/workspace-baseline.json"
        run_multi_case.write_json(baseline, run_multi_case.snapshot_workspace_sources(workspace))
        record = {"case": "case-bp", "feature": "AR-9", "workspace": str(workspace), "workspace_baseline": str(baseline),
                  "status": "finished", "execution_status": "finished"}
        self.assertEqual("promoted", run_multi_case.promote_case_workspace(suite, record)["status"])
        self.assertEqual("设计", (self.features / "AR-9/blueprint/component-blueprint.yaml").read_text(encoding="utf-8"))



class PidReuseDoesNotBlockCleanup(unittest.TestCase):
    """判进程存活要比身份——只比 pid 号会被系统的号码复用骗到。

    实测（首跑起跑前）：三个几天前的 worker 早已退出，pid 被发给了别的进程
    （37520→conhost、23876→cmd、10456→VSCode 安装程序），于是历史现场清理预检报
    「active state, pid or lease」，新 suite 起不来。那三份 state 的 status 都是终态、
    lease 过期二十万秒以上，只有 pid 那一项把它们判成活的。
    """


    def test_state_evidence_distinguishes_reused_pid_from_running_worker(self) -> None:
        """终态 + 过期 lease + 复用 pid 不判 active，同时真的在跑的现场仍受保护。"""
        with tempfile.TemporaryDirectory() as tmp:
            reused_dir = Path(tmp) / "cases" / "auto-topup" / "20260831-215912-21320-718c965a"
            reused_dir.mkdir(parents=True)
            (reused_dir / "state.json").write_text(json.dumps({
                "case": "auto-topup", "pid": os.getpid(), "status": "stopped",
                "started_at": datetime.fromtimestamp(time.time() - 3 * 86400).strftime("%Y-%m-%d %H:%M:%S"),
                "lease_expires_epoch": time.time() - 200000,
            }, ensure_ascii=False), encoding="utf-8")
            live_dir = Path(tmp) / "cases" / "auto-topup" / "run-live"
            live_dir.mkdir(parents=True)
            (live_dir / "state.json").write_text(json.dumps({
                "case": "auto-topup", "pid": os.getpid(), "status": "running",
                "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "lease_expires_epoch": time.time() + 600,
            }, ensure_ascii=False), encoding="utf-8")
            by_run = {Path(e["path"]).parent.name: e["active"] for e in run_multi_case._state_evidence(Path(tmp))}
            self.assertEqual({"20260831-215912-21320-718c965a": False, "run-live": True}, by_run)


if __name__ == "__main__":
    unittest.main()


class CaseWorkspaceOwnsItsGitRoot(unittest.TestCase):
    """Case 根是它自己的 Git 仓：外层目录本身在某个仓里时（实测落在用户配置仓下），被测工程不继承那个仓的 HEAD。

    用真实 git 与本地夹具父仓，不碰真实用户仓与 demo。
    """

    def git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@localhost", *args],
                              cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()

    def setUp(self) -> None:
        self.parent = Path(tempfile.mkdtemp(prefix="story-git-parent-")).resolve()
        self.addCleanup(shutil.rmtree, self.parent, onexc=run_multi_case._clear_readonly_and_retry)
        self.git(self.parent, "init", "-q")
        (self.parent / "user.txt").write_text("用户配置\n", encoding="utf-8")
        self.git(self.parent, "add", "-A")
        self.git(self.parent, "commit", "-q", "-m", "parent")
        ws = self.parent / "Temp" / "c1"
        files = {".gitignore": "doc/features/\nframework.local.json\n**/node_modules\n",
                 "framework.config.json": "{}", "framework.local.json": '{"agent_adapter": "dsh"}',
                 "framework/RELEASE-MANIFEST.json": "{}", "doc/extensions/story/AGENTS.section.md": "x",
                 "02-Feature/src/Page.ets": "page", "framework/harness/node_modules/dep/index.js": "dep",
                 "doc/features/AR1/inbox/需求.md": "需求"}
        for relative, text in files.items():
            (ws / relative).parent.mkdir(parents=True, exist_ok=True)
            (ws / relative).write_text(text, encoding="utf-8")
        self.ws = ws.resolve()
        bundle = Path(tempfile.mkdtemp(prefix="story-git-bundle-"))
        self.addCleanup(shutil.rmtree, bundle, True)
        self.suite = {"bundle_root": str(bundle)}
        self.case = {"case": "c1", "feature": "AR1", "workspace": str(self.ws),
                     "case_seeded": [{"target": "doc/features/AR1/inbox/需求.md"}]}

    def test_the_case_root_gets_its_own_baseline_and_the_parent_is_untouched(self) -> None:
        self.assertEqual(self.parent.as_posix(), self.git(self.ws, "rev-parse", "--show-toplevel"),
                         "夹具前提：装配前 Case 根继承外层仓")
        parent_before = (self.git(self.parent, "rev-parse", "HEAD"), self.git(self.parent, "status", "--porcelain"))
        result = run_multi_case.ensure_case_git(self.suite, self.case)
        self.assertEqual("ready", result["status"], result)
        self.assertEqual(self.ws.as_posix(), self.git(self.ws, "rev-parse", "--show-toplevel"))
        self.assertEqual((self.parent.as_posix(), self.git(self.ws, "rev-parse", "HEAD")),
                         (result["inherited_toplevel"], result["initial_head"]))
        tracked = self.git(self.ws, "ls-files").splitlines()
        for path in ("framework.config.json", "02-Feature/src/Page.ets", "doc/extensions/story/AGENTS.section.md"):
            self.assertIn(path, tracked)
        for path in ("framework.local.json", "framework/harness/node_modules/dep/index.js"):
            self.assertNotIn(path, tracked, "工程忽略的个人设置或依赖被强行提交")
        self.assertEqual(["doc/features/AR1/inbox/需求.md"], result["ignored_key_files"],
                         "被工程规则忽略的 Case 输入要如实列成缺口")
        self.assertEqual("story-suite", self.git(self.ws, "log", "-1", "--format=%an"))
        self.assertEqual(parent_before, (self.git(self.parent, "rev-parse", "HEAD"),
                                         self.git(self.parent, "status", "--porcelain")), "装配改了外层仓")
        boundary = run_multi_case.read_json(Path(self.suite["bundle_root"]) / "workspace-boundary.json", {})
        self.assertEqual(result["initial_head"], boundary["git_boundary"]["c1"]["initial_head"])
        (self.parent / "user.txt").write_text("用户又提交了\n", encoding="utf-8")
        self.git(self.parent, "commit", "-q", "-am", "parent moves")
        self.assertEqual(result["initial_head"], self.git(self.ws, "rev-parse", "HEAD"), "外层仓提交带动了 Case HEAD")

    def test_resuming_only_checks_identity_and_keeps_the_models_commits(self) -> None:
        first = run_multi_case.ensure_case_git(self.suite, self.case)
        (self.ws / "02-Feature/src/Page.ets").write_text("模型改过", encoding="utf-8")
        self.git(self.ws, "commit", "-q", "-am", "model work")
        model_head = self.git(self.ws, "rev-parse", "HEAD")
        again = run_multi_case.ensure_case_git(self.suite, self.case)
        self.assertEqual(("ready", first["initial_head"]), (again["status"], again["initial_head"]))
        self.assertEqual((model_head, "2"), (self.git(self.ws, "rev-parse", "HEAD"),
                                             self.git(self.ws, "rev-list", "--count", "HEAD")), "续跑重新提交了")
        self.git(self.ws, "config", "core.worktree", str(self.parent))
        redirected = run_multi_case.ensure_case_git(self.suite, dict(self.case))
        self.assertEqual("failed", redirected["status"], "仓根被 core.worktree 指到外层还当成立")
        self.git(self.ws, "config", "--unset", "core.worktree")
        shutil.rmtree(self.ws / ".git", onexc=run_multi_case._clear_readonly_and_retry)
        lost = run_multi_case.ensure_case_git(self.suite, self.case)
        self.assertEqual("failed", lost["status"], "仓没了还当续跑成立")

        with mock.patch.object(run_multi_case.subprocess, "run", side_effect=FileNotFoundError("git")):
            nogit = run_multi_case.ensure_case_git(self.suite, self.case)
        self.assertEqual("failed", nogit["status"])
        self.assertFalse((self.ws / ".git").exists())
        suite = {**self.suite, "case_states": {"c1": self.case}}
        with mock.patch.object(run_multi_case, "select_healthy_cli", return_value=(0, "dsh-1")), \
                mock.patch.object(run_multi_case, "suite_cli_configurations", return_value=[{"name": "dsh"}]), \
                mock.patch.object(run_multi_case, "seed_agent_adapter", return_value={"cli": "dsh"}), \
                mock.patch.object(run_multi_case, "ensure_case_git", return_value=nogit), \
                mock.patch.object(run_multi_case, "invoke_case") as invoke:
            run_multi_case.start_one(self.case, suite)
        invoke.assert_not_called()
        self.assertEqual("coordinator_start_failed", self.case["status"])
        self.assertIn("git_boundary", self.case["last_error"])

        self.assertEqual("ready", run_multi_case.ensure_case_git(self.suite, self.case)["status"])
        shutil.rmtree(self.ws, onexc=run_multi_case._clear_readonly_and_retry)
        self.assertFalse(self.ws.exists())

    def test_a_git_pointer_or_nested_repo_is_still_refused(self) -> None:
        (self.ws / ".git").write_text(f"gitdir: {self.parent / '.git'}\n", encoding="utf-8")
        result = run_multi_case.ensure_case_git(self.suite, self.case)
        self.assertEqual("failed", result["status"])
        self.assertIn("已有 .git", result["reason"])
        for own_git in (False, True):
            with self.assertRaises(RuntimeError, msg=f"own_git={own_git}"):
                run_multi_case._verify_workspace_boundary(self.ws, "AR1", own_git=own_git)
        # A/B 实测父仓 git init 后新建 .git 指针在删除瞬间偶发 ~10-70ms 共享冲突（WinError 32，不调边界函数亦可复现，
        # 持有者未在采样中捕获）；此处仅有限次重试清理假指针，超限仍抛出，全部拒绝与边界断言保持不变。
        dotgit = self.ws / ".git"
        for attempt in range(40):
            try:
                dotgit.unlink()
                break
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.025)
        self.assertEqual("ready", run_multi_case.ensure_case_git(self.suite, self.case)["status"])
        run_multi_case._verify_workspace_boundary(self.ws, "AR1", own_git=True)
        with self.assertRaises(RuntimeError):
            run_multi_case._verify_workspace_boundary(self.ws, "AR1")
        (self.ws / "02-Feature" / ".git").mkdir()
        with self.assertRaises(RuntimeError) as caught:
            run_multi_case._verify_workspace_boundary(self.ws, "AR1", own_git=True)
        self.assertIn("02-Feature/.git", str(caught.exception))





class MechanismContaminationIsAlwaysVisible(unittest.TestCase):
    """机制层被改过这件事，永远不会悄悄混进读数。

    哨兵**不拦**（改动可能来自维护者自己），它只保证这件事出现在 suite 终态里。
    """

    def suite_all_finished(self) -> dict:
        return {"case_states": {"c": {"case": "c", "status": "finished",
                                      "source_restore_status": "not_required"}}}

    def test_finalize_suite_status_handles_clean_dirty_and_unusable_git(self) -> None:
        """干净完成 finished，extensions 未提交改标 harness_contaminated 并写 diff，git 不可用不判脏。"""
        suite = self.suite_all_finished()
        with mock.patch.object(run_multi_case, "mechanism_contamination",
                               return_value={"checked": True, "clean": True}):
            self.assertEqual("finished", run_multi_case.finalize_suite_status(suite))
        dirty = {"checked": True, "clean": False,
                 "status": " M extensions/devops/base/skills/story/scripts/core/story-cli.mjs",
                 "diff": "@@ -1 +1 @@\n-a\n+b\n"}
        with mock.patch.object(run_multi_case, "mechanism_contamination", return_value=dirty):
            self.assertEqual("harness_contaminated", run_multi_case.finalize_suite_status(suite))
        self.assertEqual(dirty, suite["mechanism_contamination"])
        suite2 = self.suite_all_finished()
        with mock.patch.object(run_multi_case, "mechanism_contamination",
                               return_value={"checked": False, "reason": "git 不可用"}):
            self.assertEqual("finished", run_multi_case.finalize_suite_status(suite2))


class TheTestedObjectIsComparedWithItsOwnBaseline(unittest.TestCase):
    """污染按本轮前后身份比：开发源与每个 Case 的机制各自比起跑基线；基线缺失是「无法核实」，不是干净。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def tree(self, name: str, files: dict[str, str]) -> Path:
        base = self.root / name
        for rel, text in files.items():
            (base / rel).parent.mkdir(parents=True, exist_ok=True)
            (base / rel).write_text(text, encoding="utf-8")
        return base

    def test_drift_names_changed_added_and_removed_files(self) -> None:
        ext = self.tree("ext", {"manifest.yaml": "version: 1\n", "hooks/a.mjs": "a\n", "hooks/b.mjs": "b\n"})
        with mock.patch.object(run_multi_case.publish_to_demo, "enumerate_source",
                               side_effect=lambda r: sorted(p.relative_to(r).as_posix() for p in Path(r).rglob("*") if p.is_file())):
            before = run_multi_case.tree_identity(ext)
            (ext / "hooks/a.mjs").write_text("a2\n", encoding="utf-8")
            (ext / "hooks/b.mjs").unlink()
            (ext / "hooks/c.mjs").write_text("c\n", encoding="utf-8")
            after = run_multi_case.tree_identity(ext)
            drift = run_multi_case.identity_drift(before, after)
            unverified = run_multi_case.identity_drift(None, after)
        self.assertTrue(drift["verified"])
        self.assertFalse(drift["clean"])
        self.assertEqual(["hooks/a.mjs"], [c["path"] for c in drift["changed"]])
        self.assertEqual(["hooks/c.mjs"], drift["added"])
        self.assertEqual(["hooks/b.mjs"], drift["removed"])
        self.assertFalse(unverified["verified"])
        self.assertNotIn("clean", unverified)

    def test_a_case_that_changed_its_own_mechanism_contaminates_the_suite(self) -> None:
        bundle = self.root / "suite"
        workspace = self.tree("ws", {"doc/extensions/manifest.yaml": "version: 1\n"})
        listing = lambda r: sorted(p.relative_to(r).as_posix() for p in Path(r).rglob("*") if p.is_file())  # noqa: E731
        with mock.patch.object(run_multi_case.publish_to_demo, "enumerate_source", side_effect=listing), \
                mock.patch.object(run_multi_case, "DEV_SOURCE", workspace / "doc" / "extensions"):
            ident = run_multi_case.tree_identity(workspace / "doc" / "extensions")
            run_multi_case.write_json(bundle / "workspace-boundary.json", {"identity": {"dev_source": ident}})
            run_multi_case.write_json(bundle / "cases" / "c" / "mechanism-baseline.json", ident)
            suite = {"bundle_root": str(bundle), "case_states": {"c": {"workspace": str(workspace)}}}
            self.assertTrue(run_multi_case.mechanism_contamination(suite)["clean"])
            (workspace / "doc/extensions/manifest.yaml").write_text("version: 2\n", encoding="utf-8")
            got = run_multi_case.mechanism_contamination(suite)
        self.assertTrue(got["checked"])
        self.assertFalse(got["clean"])
        self.assertEqual(["manifest.yaml"], [c["path"] for c in got["case_mechanism"]["c"]["changed"]])


class S11CleanDemoCopyAndCaseIsolationTest(unittest.TestCase):
    """S11：模板复制过滤历史报告/锁/备份且不误伤业务同名 state 目录；剥离旧宿主 adapter 与视觉缓存；Case 自建无父起跑仓。"""

    def test_copy_excludes_reports_locks_backups_keeps_business_state_and_strips_vision_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "demo"
            dst = Path(tmp) / "tpl"
            files = {
                "framework/harness/reports/.gitkeep": "",
                "framework/harness/reports/_global/catalog/summary.json": "{\"old\":true}",
                "framework/harness/state/.gitkeep": "",
                "framework/harness/state/.current-phase.json": "{\"phase\":\"plan\"}",
                "framework/harness/trace/trace.schema.json": "{}",
                "framework/harness/trace/stale-trace.json": "{}",
                "doc/usage.json": "{\"entries\":[]}",
                "doc/usage.json.lock": "stale-lock",
                "doc/.usage.json.123.tmp": "tmp",
                ".framework-backup/old.md": "backup",
                "02-Feature/WalletMain/state/CardState.ets": "export class CardState {}",
                "framework.local.json": json.dumps({
                    "agent_adapter": "opencode",
                    "vision": {"canary": {"adapter": "opencode", "verdict": "tool_read"}},
                    "toolchain": {"devEcoStudio": {"installPath": "E:/Tools/DevEco Studio"}},
                }),
            }
            for rel, body in files.items():
                p = src / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
            copied = set(run_multi_case._copy_workspace_tree(src, dst))
            self.assertIn("framework/harness/reports/.gitkeep", copied)
            self.assertIn("framework/harness/state/.gitkeep", copied)
            self.assertIn("framework/harness/trace/trace.schema.json", copied)
            self.assertIn("02-Feature/WalletMain/state/CardState.ets", copied)
            self.assertIn("doc/usage.json", copied)
            for forbidden in (
                "framework/harness/reports/_global/catalog/summary.json",
                "framework/harness/state/.current-phase.json",
                "framework/harness/trace/stale-trace.json",
                "doc/usage.json.lock",
                "doc/.usage.json.123.tmp",
                ".framework-backup/old.md",
            ):
                self.assertNotIn(forbidden, copied)
                self.assertFalse((dst / forbidden).exists())
            stripped = run_multi_case.strip_local_runtime_identity(dst)
            self.assertEqual(["framework.local.json:agent_adapter", "framework.local.json:vision"], stripped)
            local = json.loads((dst / "framework.local.json").read_text(encoding="utf-8"))
            self.assertNotIn("agent_adapter", local)
            self.assertNotIn("vision", local)
            self.assertEqual("E:/Tools/DevEco Studio", local["toolchain"]["devEcoStudio"]["installPath"])

    def test_copy_rejects_gitfile_and_ensure_case_git_ignores_outer_git_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / ".git").write_text("gitdir: ../outer/.git\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                run_multi_case._copy_workspace_tree(src, Path(tmp) / "dst")
            ws = Path(tmp) / "case-ws"
            ws.mkdir()
            (ws / "framework.config.json").write_text("{}\n", encoding="utf-8")
            bundle = Path(tmp) / "bundle"
            bundle.mkdir()
            suite = {"bundle_root": str(bundle)}
            case = {"case": "c1", "feature": "AR1", "workspace": str(ws), "case_seeded": []}
            with mock.patch.dict(os.environ, {"GIT_DIR": str(Path(tmp) / "fake.git"), "GIT_WORK_TREE": str(tmp)}):
                res = run_multi_case.ensure_case_git(suite, case)
            self.assertEqual("ready", res["status"], res)
            cnt = subprocess.run(["git", "-C", str(ws), "rev-list", "--all", "--count"], capture_output=True, text=True)
            self.assertEqual("1", cnt.stdout.strip())
            parents = subprocess.run(["git", "-C", str(ws), "rev-list", "--parents", "-n", "1", "HEAD"], capture_output=True, text=True)
            self.assertEqual(1, len(parents.stdout.strip().split()), "起跑提交不应有父提交")
            remotes = subprocess.run(["git", "-C", str(ws), "remote"], capture_output=True, text=True)
            self.assertEqual("", remotes.stdout.strip())


class S30PinnedDemoIsolationTest(unittest.TestCase):
    def test_s30_pinned_demo_excludes_untracked_hidden_and_state_noise_and_cleans_child_env(self) -> None:
        """S30：从固定 demo 提交装配模板并仅补明示本机依赖；隔离未登记普通/隐藏宿主/业务state文件；清理外层 GIT 环境并核续跑基线。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            demo = root / "demo"
            for rel in (
                "02-Feature/WalletMain/state",
                "framework/harness/state",
                "framework/harness/node_modules/pkg",
                ".opencode/plugin",
                ".opencode/node_modules/dep",
                ".DSH",
                "doc/extensions",
            ):
                (demo / rel).mkdir(parents=True, exist_ok=True)
            (demo / ".gitignore").write_text(
                "node_modules/\nignored-private.txt\n.DSH/\n02-Feature/WalletMain/state/private.json\n"
                "framework.local.json\n.opencode/package.json\n",
                encoding="utf-8",
            )
            (demo / "02-Feature/WalletMain/state/CardState.ets").write_text("export class CardState {}\n", encoding="utf-8")
            (demo / "framework/harness/state/.gitkeep").write_text("", encoding="utf-8")
            (demo / "framework.config.json").write_text("{}\n", encoding="utf-8")
            (demo / ".opencode/plugin/p.js").write_text("export {};\n", encoding="utf-8")
            # 明示本机运行依赖（被 gitignore，但属于白名单，必须带入）
            (demo / "framework/harness/node_modules/pkg/i.js").write_text("dep", encoding="utf-8")
            (demo / ".opencode/node_modules/dep/x.js").write_text("op", encoding="utf-8")
            (demo / ".opencode/package.json").write_text('{"name":"op"}\n', encoding="utf-8")
            (demo / "framework.local.json").write_text(
                '{"agent_adapter":"dsh","vision":{"v":1},"toolchain":{"devEcoStudio":{"installPath":"E:/DevEco"}}}',
                encoding="utf-8",
            )
            for cmd in (["init", "-q"], ["add", "-A"],
                        ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "base"]):
                subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
            head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
            # 在 git 干净的前提下放入三类被忽略/未登记噪声：普通文件、隐藏宿主文件、业务 state 下的无关文件
            (demo / "ignored-private.txt").write_text("secret-plain\n", encoding="utf-8")
            (demo / ".DSH/ignored-private.json").write_text('{"secret":true}\n', encoding="utf-8")
            (demo / "02-Feature/WalletMain/state/private.json").write_text('{"noise":true}\n', encoding="utf-8")

            tpl = Path(tmp) / "template"
            copied = set(run_multi_case._copy_workspace_tree(demo, tpl, commit=head))
            # 三类噪声均不得进入模板
            for forbidden in (
                "ignored-private.txt",
                ".DSH/ignored-private.json",
                "02-Feature/WalletMain/state/private.json",
            ):
                self.assertNotIn(forbidden, copied)
                self.assertFalse((tpl / forbidden).exists(), forbidden)
            # 跟踪的合法业务文件与明示本机依赖均应在
            for required in (
                "02-Feature/WalletMain/state/CardState.ets",
                "framework/harness/state/.gitkeep",
                "framework/harness/node_modules/pkg/i.js",
                ".opencode/node_modules/dep/x.js",
                ".opencode/package.json",
                "framework.local.json",
            ):
                self.assertIn(required, copied)
                self.assertTrue((tpl / required).is_file(), required)

            # 模拟外层存在 GIT_DIR / GIT_WORK_TREE：两案独立单提交无父无 remote，续跑保持同一基线
            bundle = Path(tmp) / "bundle"
            bundle.mkdir()
            suite = {"bundle_root": str(bundle)}
            heads = {}
            with mock.patch.dict(os.environ, {"GIT_DIR": str(root / ".git"), "GIT_WORK_TREE": str(root)}):
                for cid, feat in (("auto-topup", "AR90006"), ("car-key-sharing", "ISSUE-206")):
                    ws = Path(tmp) / f"ws-{cid}"
                    shutil.copytree(tpl, ws)
                    (ws / f"doc/features/{feat}").mkdir(parents=True, exist_ok=True)
                    (ws / f"doc/features/{feat}/input.md").write_text(f"# {feat}\n", encoding="utf-8")
                    case = {"case": cid, "feature": feat, "workspace": str(ws), "case_seeded": []}
                    res1 = run_multi_case.ensure_case_git(suite, case)
                    self.assertEqual("ready", res1["status"], res1)
                    heads[cid] = res1["initial_head"]
                    # 续跑：工作区新增模型产物后再次 ensure_case_git，应保留同一基线提交而不重新 init/commit
                    (ws / "model-work.txt").write_text("in-progress\n", encoding="utf-8")
                    res2 = run_multi_case.ensure_case_git(suite, case)
                    self.assertEqual("ready", res2["status"], res2)
                    self.assertEqual(heads[cid], res2["initial_head"])
                    cnt = run_multi_case._git(ws, "rev-list", "--all", "--count").stdout.strip()
                    self.assertEqual("1", cnt)
                    parents = run_multi_case._git(ws, "rev-list", "--parents", "-n", "1", "HEAD").stdout.strip().split()
                    self.assertEqual(1, len(parents))
                    self.assertEqual("", run_multi_case._git(ws, "remote").stdout.strip())
                # S37：在项目 harness 边界（publish_to_demo.git_dirty、suite_environment、run_case._clean_git_env）
                # 剥离外层 GIT_DIR/GIT_WORK_TREE，不修改中央 tools/cli/runner.py
                self.assertEqual([], run_multi_case.publish_to_demo.git_dirty(demo))
                se = run_multi_case.suite_environment({"bundle_root": str(bundle), "case_states": {}}, None)
                self.assertNotIn("GIT_DIR", se)
                self.assertNotIn("GIT_WORK_TREE", se)
                import run_case as _run_case  # noqa: E402
                ce = _run_case._clean_git_env()
                self.assertNotIn("GIT_DIR", ce)
                self.assertNotIn("GIT_WORK_TREE", ce)
            self.assertNotEqual(heads["auto-topup"], heads["car-key-sharing"])

            # S37：同一路径两版提交（v1 -> v2）且工作树位于 v2 时，按 commit=v1 提取必须得到 v1 原件字节而非工作树 v2
            (demo / "02-Feature/WalletMain/state/CardState.ets").write_text("export class CardState { v = 2; }\n", encoding="utf-8")
            for cmd in (["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "v2"]):
                subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
            head_v2 = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
            tpl_v1 = Path(tmp) / "tpl-v1"
            tpl_v2 = Path(tmp) / "tpl-v2"
            with mock.patch.dict(os.environ, {"GIT_DIR": str(Path(tmp) / "foreign.git"), "GIT_WORK_TREE": str(tmp)}):
                run_multi_case._copy_workspace_tree(demo, tpl_v1, commit=head)
                run_multi_case._copy_workspace_tree(demo, tpl_v2, commit=head_v2)
            self.assertEqual("export class CardState {}\n", (tpl_v1 / "02-Feature/WalletMain/state/CardState.ets").read_text(encoding="utf-8"))
            self.assertEqual("export class CardState { v = 2; }\n", (tpl_v2 / "02-Feature/WalletMain/state/CardState.ets").read_text(encoding="utf-8"))

            # S37：外层注入 GIT_DIR/GIT_WORK_TREE 时，demo_check 与 _clean_git_env 均不受外层 Git 环境变量干扰
            foreign_git = Path(tmp) / "foreign-outer"
            foreign_git.mkdir()
            subprocess.run(["git", "-C", str(foreign_git), "init", "-q"], check=True, capture_output=True)
            with mock.patch.dict(os.environ, {"GIT_DIR": str(foreign_git / ".git"), "GIT_WORK_TREE": str(foreign_git)}):
                self.assertEqual([], run_multi_case.publish_to_demo.git_dirty(demo))
                import run_case as _rc  # noqa: E402
                self.assertNotIn("GIT_DIR", _rc._clean_git_env())
                self.assertNotIn("GIT_WORK_TREE", _rc._clean_git_env())


class S10ControlSurfacePromptSegmentStopAndSourceGuard(unittest.TestCase):
    """2.0.8 S10：实问全文/去重/截断恢复、初段/update 段隔离、watch 不误唤醒已保全初段、
    正常与有据早停收工、逐案强停不伤兄弟案、检查点评审包先于 finalize 可测与作废联动，以及源码回灌三方保护。"""

    def test_collect_turn_prompt_multi_segment_over_4000_dedup_and_truncated_recovery(self) -> None:
        import run_case as rc  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            part1 = "背景说明：" + ("甲" * 2600)
            part2 = "\n问题与选项：\n1. 方案A（止于方案）\n2. 方案B\n" + ("乙" * 1800)
            # 模拟分段长问 > 4000 字 + DSH 整段重放（连续两次完全相同文本不应被拼成双份）
            events = [
                {"seq": 1, "type": "text", "content": part1},
                {"seq": 2, "type": "text", "content": part2},
                {"seq": 3, "type": "text", "content": part1 + part2},
                {"seq": 4, "type": "text", "content": part1 + part2},
            ]
            meta = rc.collect_turn_prompt(events, cli_run_id="r1", session_id="s1", out_dir=out_dir, turn=3)
            self.assertTrue(meta["complete"])
            self.assertGreater(len(meta["text"]), 4200)
            self.assertEqual(1, meta["text"].count("方案A（止于方案）"), "DSH 整段重放不得误拼两份")
            self.assertTrue((out_dir / "prompts/turn-3.txt").is_file())

            # 源截断但 cli-runtime/<id>/events.jsonl 有完整原件：可恢复
            rt_dir = out_dir / "cli-runtime" / "r2"
            rt_dir.mkdir(parents=True)
            (rt_dir / "events.jsonl").write_text(
                json.dumps({"seq": 1, "type": "text", "content": "完整原问：请确认 48 小时回收时限与选项 1/2"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            rec = rc.collect_turn_prompt(
                [{"seq": 1, "type": "text", "content": "完整原问：请确认", "source_truncated": True}],
                cli_run_id="r2", session_id="s1", out_dir=out_dir, turn=4,
            )
            self.assertTrue(rec["complete"])
            self.assertIn("48 小时回收时限", rec["text"])

            # 源截断且无原生可恢复原件：标 complete=False，reply_state_problem 拒绝盲答
            broken = rc.collect_turn_prompt(
                [{"seq": 1, "type": "text", "content": "被截断...", "source_truncated": True}],
                cli_run_id="r3", session_id="s1", out_dir=out_dir, turn=5,
            )
            self.assertFalse(broken["complete"])
            err = run_multi_case.reply_state_problem(
                {"last_awaiting": {"kind": "question", "prompt_complete": False, "prompt_source": broken["source"]}},
                [], [],
            )
            self.assertIsNotNone(err)
            self.assertIn("截断", err)

    def test_segment_isolation_for_real_auto_and_car_scripts(self) -> None:
        auto_script = run_multi_case.load_interaction_script(run_multi_case.CASES_ROOT / "auto-topup")
        car_script = run_multi_case.load_interaction_script(run_multi_case.CASES_ROOT / "car-key-sharing")

        auto_init = {
            "case": "auto-topup", "after_initial": "update", "resumed_update": None,
            "current_phase": "story", "interaction_script": auto_script, "answered_steps": [],
            "last_awaiting": {"kind": "story_gate", "turn": 3},
        }
        init_ids = [c["id"] for c in run_multi_case.candidate_steps(auto_init)]
        self.assertNotIn("update-daily-limit-conflict", init_ids, "auto 初段不得暴露 update 的 300 元立场")
        self.assertNotIn("update-material", init_ids)

        auto_upd = {**auto_init, "resumed_update": {"at": "2026-11-28T10:00:00"}, "checkpoint_stage": "update"}
        upd_ids = [c["id"] for c in run_multi_case.candidate_steps(auto_upd)]
        self.assertIn("update-daily-limit-conflict", upd_ids)

        car_init = {
            "case": "car-key-sharing", "after_initial": None, "resumed_update": None,
            "current_phase": "story", "interaction_script": car_script, "answered_steps": [],
            "last_awaiting": {"kind": "story_gate", "turn": 2},
        }
        car_ids = [c["id"] for c in run_multi_case.candidate_steps(car_init)]
        self.assertNotIn("grace-window-conflict", car_ids, "car 不开 update，36 小时备料永不成为本轮候选")

    def test_watch_ignores_await_initial_review_and_wakes_on_sibling_question(self) -> None:
        auto_rec = {
            "case": "auto-topup", "feature": "AR90006", "run_id": "r-auto",
            "status": run_multi_case.WAITING_STATUS, "after_initial": "update",
            "authorize_update": True,
            "resumed_update": None, "checkpoints": {"initial": {"path": "/tmp/init"}},
            "last_awaiting": {"kind": "initial_checkpoint", "turn": 5, "prompt_complete": True},
            "closure": {"target_closed": False, "target_missing": ["待人工复核"]},
            "isolation": {"contaminated": False},
        }
        car_running = {
            "case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "r-car",
            "status": "running", "after_initial": None, "checkpoints": {},
            "closure": {"target_closed": False, "target_missing": ["plan.md 缺失"]},
            "isolation": {"contaminated": False},
        }
        suite = {"suite_id": "s-watch", "status": "running",
                 "case_states": {"auto-topup": auto_rec, "car-key-sharing": car_running}}
        payload = run_multi_case.control_payload(suite)
        self.assertIsNone(run_multi_case.watch_exit_reason(payload), "auto 获批等待 update 复核且未闭环时不得反复唤醒 watch")

        # auto 无 update 授权时，after_initial=update 仅描述能力：初段快照固定且闭环后直接派生 conclude_normal（不暴露 ready_for_update）
        auto_unauth_ready = {**auto_rec, "authorize_update": False, "closure": {"target_closed": True, "target_missing": []}}
        payload_unauth = run_multi_case.control_payload({
            "suite_id": "s-watch", "status": "running",
            "case_states": {"auto-topup": auto_unauth_ready, "car-key-sharing": car_running},
        })
        reason_unauth = run_multi_case.watch_exit_reason(payload_unauth)
        self.assertIsNotNone(reason_unauth)
        self.assertIn("auto-topup(conclude_normal)", reason_unauth)

        # auto 显式授权 --authorize-update 且初段干净 target_closed=True 时，才唤醒 ready_for_update
        auto_ready = {**auto_rec, "authorize_update": True, "closure": {"target_closed": True, "target_missing": []}}
        payload_ready = run_multi_case.control_payload({
            "suite_id": "s-watch", "status": "running",
            "case_states": {"auto-topup": auto_ready, "car-key-sharing": car_running},
        })
        reason_ready = run_multi_case.watch_exit_reason(payload_ready)
        self.assertIsNotNone(reason_ready)
        self.assertIn("auto-topup(ready_for_update)", reason_ready)

        # car 提出新问时，watch 仅因 car 唤醒
        car_running.update({
            "status": run_multi_case.WAITING_STATUS,
            "interaction_state": "adaptive_reply_required",
            "last_awaiting": {"kind": "question", "turn": 3, "prompt": "是否需要实现方案", "prompt_complete": True},
            "last_adaptive_request": {"turn": 3, "kind": "question", "prompt": "是否需要实现方案"},
        })
        payload2 = run_multi_case.control_payload(suite)
        reason = run_multi_case.watch_exit_reason(payload2)
        self.assertIsNotNone(reason)
        self.assertIn("car-key-sharing", reason)
        self.assertNotIn("auto-topup", reason)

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

    def test_source_promotion_blocks_plan_contaminated_and_handles_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            demo = root / "demo"
            bundle = root / "bundle"
            features = root / "features"
            (demo / "01-Product").mkdir(parents=True)
            (demo / "01-Product/app.ets").write_text("base\n", encoding="utf-8")
            base_snap = run_multi_case.snapshot_workspace_sources(demo)
            suite = {"suite_id": "s-promo", "bundle_root": str(bundle), "main_source_baseline": base_snap}

            def make_case(cid: str, feat: str, end_at: dict, *, contaminated: bool = False) -> dict:
                ws = root / f"ws-{cid}"
                shutil.copytree(demo, ws)
                (ws / f"doc/features/{feat}").mkdir(parents=True)
                (ws / f"doc/features/{feat}/story.md").write_text(f"# {feat}\n", encoding="utf-8")
                ws_base = run_multi_case.snapshot_workspace_sources(ws)
                (ws / "01-Product/app.ets").write_text(f"changed-by-{cid}\n", encoding="utf-8")
                bp = bundle / f"cases/{cid}/workspace-baseline.json"
                bp.parent.mkdir(parents=True, exist_ok=True)
                run_multi_case.write_json(bp, ws_base)
                return {
                    "case": cid, "feature": feat, "run_id": f"r-{cid}", "workspace": str(ws),
                    "workspace_baseline": str(bp), "status": "finished", "execution_status": "finished",
                    "effective_end_at": end_at, "closure": {"target_closed": True},
                    "isolation": {"contaminated": contaminated},
                }

            plan_rec = make_case("car", "ISSUE-206", {"kind": "phase", "phase": "plan"})
            contam_rec = make_case("bad-code", "AR-BAD", {"kind": "phase", "phase": "coding"}, contaminated=True)
            code_rec = make_case("good-code", "AR-OK", {"kind": "phase", "phase": "coding"})
            auth_ref = root / "auth-good-code.json"
            auth_ref.write_text(json.dumps({
                "suite_id": "s-promo", "case": "good-code", "run_id": "r-good-code",
                "allowed_paths": ["01-Product/app.ets"],
            }), encoding="utf-8")

            with mock.patch.object(run_multi_case, "DEMO_ROOT", demo), \
                    mock.patch.object(run_multi_case, "FEATURES_ROOT", features):
                r_plan = run_multi_case.promote_case_workspace(suite, plan_rec, source_promotion_refs=[str(auth_ref)])
                self.assertEqual("blocked_out_of_scope", r_plan["source_promotion"]["status"])
                self.assertEqual("base\n", (demo / "01-Product/app.ets").read_text(encoding="utf-8"))
                self.assertTrue((features / "ISSUE-206/story.md").is_file())

                r_contam = run_multi_case.promote_case_workspace(suite, contam_rec, source_promotion_refs=[str(auth_ref)])
                self.assertEqual("blocked_contaminated", r_contam["source_promotion"]["status"])
                self.assertEqual("base\n", (demo / "01-Product/app.ets").read_text(encoding="utf-8"))

                # 无授权 coding 案被拒；有授权干净 coding 案推广成功且重入幂等
                r_noauth = run_multi_case.promote_case_workspace(suite, code_rec)
                self.assertEqual("blocked_no_authorization", r_noauth["source_promotion"]["status"])
                r_ok = run_multi_case.promote_case_workspace(suite, code_rec, source_promotion_refs=[str(auth_ref)])
                self.assertEqual("authorized", r_ok["source_promotion"]["status"])
                self.assertEqual("changed-by-good-code\n", (demo / "01-Product/app.ets").read_text(encoding="utf-8"))
                r_again = run_multi_case.promote_case_workspace(suite, code_rec, source_promotion_refs=[str(auth_ref)])
                self.assertEqual("already_promoted", r_again["status"])

                # demo 被人工修改后出现三方冲突：不覆盖人工修改，记 source_destination_conflict
                (demo / "01-Product/app.ets").write_text("manual-edit\n", encoding="utf-8")
                r_conflict = run_multi_case.promote_case_workspace(suite, code_rec, source_promotion_refs=[str(auth_ref)])
                self.assertEqual("partial_promotion_conflict", r_conflict["status"])
                self.assertEqual("manual-edit\n", (demo / "01-Product/app.ets").read_text(encoding="utf-8"))
                self.assertTrue(any(c.get("reason") == "source_destination_conflict" for c in r_conflict["conflicts"]))




class _V4ZstdMixin:
    """共享 v4 zstd 会话写盘辅助（不含 test_*，供 S21/S24/S27 各自独立继承）。"""

    @staticmethod
    def _write_v4_zstd(dest: Path, rows: list[dict]) -> None:
        S18ReworkCheckpointConcludeSubagentAndPromptTests._write_v4_zstd(dest, rows)








class S30ReworkFullChainTests(unittest.TestCase):
    """S30（S27 第五轮返修）R1–R4：三组原件独立锚定、消费重探待核、固定包保留 DSH 采集失败、多段相对顺序校验。"""

    def test_s30_r1_anchor_dependencies_and_review_and_forbid_promote_out_dir_fallback(self) -> None:
        import run_case as rc
        import run_multi_case as rmc
        with tempfile.TemporaryDirectory(prefix="s30-r1-") as td:
            root = Path(td)
            suite_dir = root / "suite"
            run_dir = suite_dir / "cases" / "car" / "run-01"
            cp_dir = run_dir / "checkpoints"
            tree_dir = cp_dir / "initial"
            dep_dir = cp_dir / "initial.dependencies"
            rev_dir = cp_dir / "initial.review"
            tree_dir.mkdir(parents=True)
            dep_dir.mkdir(parents=True)
            rev_dir.mkdir(parents=True)
            (tree_dir / "story.md").write_text("# 车钥匙故事\n", encoding="utf-8")
            tree_digest = rc._tree_digest(tree_dir)

            dep_file = dep_dir / "dep.txt"
            dep_file.write_text("dep-body\n", encoding="utf-8")
            dep_sha = hashlib.sha256(dep_file.read_bytes()).hexdigest()
            dep_manifest = {
                "status": "complete",
                "tree_digest": tree_digest,
                "dependencies": [{"path": "dep.txt", "copy": "dep.txt", "status": "ok", "actual_sha256": dep_sha}],
            }
            dep_m_bytes = (json.dumps(dep_manifest, sort_keys=True) + "\n").encode("utf-8")
            (dep_dir / "manifest.json").write_bytes(dep_m_bytes)
            dep_m_sha = hashlib.sha256(dep_m_bytes).hexdigest()

            (rev_dir / "events.jsonl").write_text('{"seq":1,"type":"text","content":"hi"}\n', encoding="utf-8")
            rev_files = {"events.jsonl": hashlib.sha256((rev_dir / "events.jsonl").read_bytes()).hexdigest()}
            rev_manifest = {
                "case": "car", "point": "initial", "run_id": "run-01",
                "tree_digest": tree_digest, "dependencies_manifest_sha256": dep_m_sha,
                "files": rev_files, "missing_items": [],
            }
            rev_m_bytes = (json.dumps(rev_manifest, sort_keys=True) + "\n").encode("utf-8")
            (rev_dir / "manifest.json").write_bytes(rev_m_bytes)
            rev_m_sha = hashlib.sha256(rev_m_bytes).hexdigest()

            record = {
                "case": "car", "run_id": "run-01", "feature": "ISSUE-206",
                "checkpoints": {
                    "initial": {
                        "path": str(tree_dir), "digest": tree_digest,
                        "dependencies": {"path": str(dep_dir), "manifest_sha256": dep_m_sha},
                        "review": {"path": str(rev_dir), "manifest_sha256": rev_m_sha},
                    }
                },
            }
            (suite_dir / "suite.json").write_text(
                json.dumps({"suite_id": "s30-r1", "bundle_root": str(suite_dir), "case_states": {"car": record}}),
                encoding="utf-8",
            )
            ok_chk = rc.verify_checkpoint_bundle(cp_dir, "initial", suite_record=record, require_suite_registration=True)
            self.assertTrue(ok_chk["ok"] and ok_chk["formal_scoring_allowed"], ok_chk)

            # 1) 复制 dependencies 到 suite 外同字节副本，仅把 dependencies.path 改到副本 → 必须拒绝
            ext_dep = root / "outside-deps"
            shutil.copytree(dep_dir, ext_dep)
            bad_dep_rec = json.loads(json.dumps(record))
            bad_dep_rec["checkpoints"]["initial"]["dependencies"]["path"] = str(ext_dep)
            bad_dep = rc.verify_checkpoint_bundle(cp_dir, "initial", suite_record=bad_dep_rec, require_suite_registration=True)
            self.assertFalse(bad_dep["ok"], bad_dep)
            self.assertFalse(bad_dep["formal_scoring_allowed"], bad_dep)
            self.assertTrue(any("依赖包路径" in e for e in bad_dep["errors"]), bad_dep["errors"])

            # 2) 复制 review 到 suite 外同字节副本，仅把 review.path 改到副本 → 必须拒绝
            ext_rev = root / "outside-rev"
            shutil.copytree(rev_dir, ext_rev)
            bad_rev_rec = json.loads(json.dumps(record))
            bad_rev_rec["checkpoints"]["initial"]["review"]["path"] = str(ext_rev)
            bad_rev = rc.verify_checkpoint_bundle(cp_dir, "initial", suite_record=bad_rev_rec, require_suite_registration=True)
            self.assertFalse(bad_rev["ok"], bad_rev)
            self.assertFalse(bad_rev["formal_scoring_allowed"], bad_rev)
            self.assertTrue(any("评审包路径" in e for e in bad_rev["errors"]), bad_rev["errors"])

            # 3) command_promote_checkpoint 在预期 suite/cases/car/run-01 不存在时不得回退到登记 out_dir
            ext_run = root / "outside-run"
            shutil.copytree(run_dir, ext_run)
            shutil.rmtree(run_dir)
            bad_promo_rec = json.loads(json.dumps(record))
            bad_promo_rec["out_dir"] = str(ext_run)
            bad_promo_rec["checkpoints"]["initial"]["path"] = str(ext_run / "checkpoints" / "initial")
            suite_obj = {"suite_id": "s30-r1", "bundle_root": str(suite_dir), "case_states": {"car": bad_promo_rec}}
            with mock.patch.object(rmc, "load_suite", return_value=(suite_dir, suite_obj)), \
                 mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r):
                with self.assertRaises(SystemExit) as cm:
                    rmc.command_promote_checkpoint("s30-r1", "car", "initial")
                self.assertIn("拒绝回退", str(cm.exception))

    def test_s30_r2_consume_time_reprobe_error_sets_pending_host_check_across_all_exits_and_status(self) -> None:
        import run_case as rc
        import run_multi_case as rmc
        with tempfile.TemporaryDirectory(prefix="s30-r2-") as td:
            root = Path(td)
            out_dir = root / "run"
            out_dir.mkdir(parents=True)
            auth = root / "early-auth.md"
            auth.write_text("# 提前收工授权\n", encoding="utf-8")
            auth_sha = hashlib.sha256(auth.read_bytes()).hexdigest()

            # 1) 模拟真实入队：入队时重探成功 → 请求载荷中不含 pending_host_check
            req_payload = {
                "reason": "用户提前收工",
                "run_id": "run-r2",
                "turn": 2,
                "segment": "initial",
                "target_closed_at_request": False,
                "target_missing_at_request": ["plan_missing"],
                "early_end_ref": {"path": str(auth), "sha256": auth_sha},
            }
            self.assertNotIn("pending_host_check", req_payload)

            # 2) 消费时注入现场读取失败 → 同一组 pop_conclude_request / _apply_concluded / refresh_record / run_view 必须设置 pending_host_check=True（去重三模式重复循环）
            (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps(req_payload, ensure_ascii=False), encoding="utf-8")
            st = {"case": "car", "run_id": "run-r2", "status": "awaiting_reply", "awaiting_turn": 2, "checkpoint_stage": "initial"}
            def _fail_closure():
                raise OSError("consume io fail")
            popped = rc.pop_conclude_request(out_dir, state=st, closure_fn=_fail_closure, current_segment="initial", current_turn=2)
            self.assertIsInstance(popped, dict)
            self.assertTrue(popped.get("pending_host_check"), popped)
            self.assertIn("consume io fail", str(popped.get("reprobe_error_at_consume") or ""))
            result: dict = {}
            rc._apply_concluded(result, st, popped)
            self.assertTrue(result.get("pending_host_check"), result)
            self.assertTrue(st.get("pending_host_check"), st)
            self.assertEqual(auth_sha, (st.get("early_end_ref") or {}).get("sha256"))
            (out_dir / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
            rec = {"case": "car", "run_id": "run-r2", "out_dir": str(out_dir), "status": "concluded_by_host"}
            with mock.patch.object(rmc, "run_pointer_state", return_value=st):
                refreshed = rmc.refresh_record(dict(rec))
                view = rmc.run_view(refreshed)
            self.assertTrue(refreshed.get("pending_host_check"), refreshed)
            self.assertTrue(view.get("pending_host_check"), view)
            self.assertIn("consume io fail", str(view.get("reprobe_error_at_consume") or ""))

            # 3) 对照：消费时重探正常 → pending_host_check 保持空
            (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps(req_payload, ensure_ascii=False), encoding="utf-8")
            st_ok = {"case": "car", "run_id": "run-r2", "status": "awaiting_reply", "awaiting_turn": 2, "checkpoint_stage": "initial"}
            popped_ok = rc.pop_conclude_request(
                out_dir, state=st_ok,
                closure_fn=lambda: {"target_closed": False, "target_missing": ["plan_missing"]},
                current_segment="initial", current_turn=2,
            )
            self.assertFalse(bool((popped_ok or {}).get("pending_host_check")), popped_ok)

    def test_s30_r3_dsh_capture_error_and_missing_manifest_persist_into_frozen_review_bundle(self) -> None:
        import measure_run
        import run_case as rc
        with tempfile.TemporaryDirectory(prefix="s30-r3-") as td:
            root = Path(td)
            run_dir = root / "run-dsh"
            rt_dir = run_dir / "cli-runtime" / "cr-1"
            rt_dir.mkdir(parents=True)
            (rt_dir / "events.jsonl").write_text('{"seq":1,"type":"text","content":"hello"}\n', encoding="utf-8")
            (rt_dir / "run.json").write_text(json.dumps({"cli": "dsh", "session_id": "sess-dsh-1"}), encoding="utf-8")
            (run_dir / "events.jsonl").write_text('{"seq":1,"type":"text","cli":"dsh","session_id":"sess-dsh-1","content":"hello"}\n', encoding="utf-8")
            (run_dir / "live.jsonl").write_text("", encoding="utf-8")
            (run_dir / "runlog.md").write_text("# log\n", encoding="utf-8")
            st = {"case": "car", "run_id": "run-dsh", "cli": "dsh", "cli_run_id": "cr-1", "cli_session_id": "sess-dsh-1"}
            (run_dir / "state.json").write_text(json.dumps(st), encoding="utf-8")
            # 模拟已复制父会话但清单写入失败落盘 native-capture-error.json
            ns_dir = run_dir / "native-sessions" / "sess-dsh-1"
            ns_dir.mkdir(parents=True)
            (ns_dir / "session.v4.jsonl.zstd").write_bytes(b"fake-zstd")
            (run_dir / "native-capture-error.json").write_text(
                json.dumps({"status": "incomplete", "manifest_error": "disk_full_on_manifest", "session_ids": ["sess-dsh-1"]}),
                encoding="utf-8",
            )
            fake_sessions = {"present": True, "read": [(ns_dir / "session.v4.jsonl.zstd", {"events": []})],
                             "root": str(run_dir / "native-sessions"), "manifest": None, "problems": []}
            # 1) 现场运行根测量：formal_scoring_allowed=False
            with mock.patch.object(measure_run, "_native_sessions", return_value=fake_sessions):
                live_m = measure_run.measure(run_dir / "events.jsonl", run_dir=run_dir)
            self.assertFalse(live_m["formal_scoring_allowed"], live_m)
            self.assertTrue(any(p.get("kind") == "native_capture_manifest_error" for p in live_m["isolation_boundary"]["pending_host_check"]), live_m)

            # 2) 固化到 .review 检查点包：同样必须阻断 formal_scoring_allowed，绝不翻绿
            frozen = rc._freeze_review_bundle(run_dir, st, "car", "initial", feature="ISSUE-206",
                                               tree_digest="0" * 16, dependencies_manifest_sha256="1" * 64)
            rev_dir = Path(frozen["path"])
            self.assertTrue((rev_dir / "native-capture-error.json").is_file())
            self.assertTrue((rev_dir / "cli-runtime" / "cr-1" / "run.json").is_file())
            self.assertTrue(any(m.get("kind") == "native_capture_manifest_error" for m in frozen["missing_items"]), frozen["missing_items"])
            fake_rev_sessions = {**fake_sessions, "root": str(rev_dir / "native-sessions"),
                                 "read": [(rev_dir / "native-sessions" / "sess-dsh-1" / "session.v4.jsonl.zstd", {"events": []})]}
            with mock.patch.object(measure_run, "_native_sessions", return_value=fake_rev_sessions):
                rev_m = measure_run.measure(rev_dir / "events.jsonl", run_dir=rev_dir)
            self.assertFalse(rev_m["formal_scoring_allowed"], rev_m)
            self.assertTrue(any(p.get("kind") == "native_capture_manifest_error" for p in rev_m["isolation_boundary"]["pending_host_check"]), rev_m)

            # 3) 仅缺 manifest.json（无错标文件）但有 DSH cli-runtime 与父件副本 → 同样阻断
            (run_dir / "native-capture-error.json").unlink()
            shutil.rmtree(rev_dir)
            frozen2 = rc._freeze_review_bundle(run_dir, st, "car", "initial", feature="ISSUE-206",
                                                tree_digest="0" * 16, dependencies_manifest_sha256="1" * 64)
            self.assertTrue(any(m.get("kind") == "native_capture_manifest_missing" for m in frozen2["missing_items"]), frozen2["missing_items"])
            rev_dir2 = Path(frozen2["path"])
            fake_rev_sessions2 = {**fake_sessions, "root": str(rev_dir2 / "native-sessions"),
                                  "read": [(rev_dir2 / "native-sessions" / "sess-dsh-1" / "session.v4.jsonl.zstd", {"events": []})]}
            with mock.patch.object(measure_run, "_native_sessions", return_value=fake_rev_sessions2):
                rev_m2 = measure_run.measure(rev_dir2 / "events.jsonl", run_dir=rev_dir2)
            self.assertFalse(rev_m2["formal_scoring_allowed"], rev_m2)
            self.assertTrue(any(p.get("kind") == "native_capture_manifest_missing" for p in rev_m2["isolation_boundary"]["pending_host_check"]), rev_m2)

    def test_s30_r4_collect_turn_prompt_rejects_reordered_segments_in_poll_and_answer(self) -> None:
        import contextlib
        import io
        import run_case as rc
        with tempfile.TemporaryDirectory(prefix="s30-r4-") as td:
            out_dir = Path(td)
            rt_dir = out_dir / "cli-runtime" / "cr-order"
            rt_dir.mkdir(parents=True)
            # 交换「先核权限」与「再执行业务」两段顺序并补齐文本 → 必须拒绝恢复
            (rt_dir / "events.jsonl").write_text(
                json.dumps({"seq": 1, "type": "text", "message_id": "m-2", "content": "再执行业务：完整后文"}) + "\n"
                + json.dumps({"seq": 2, "type": "text", "message_id": "m-1", "content": "先核权限：完整前文"}) + "\n",
                encoding="utf-8",
            )
            preserved = [
                {"seq": 1, "type": "text", "message_id": "m-1", "content": "先核权限", "source_truncated": True},
                {"seq": 2, "type": "text", "message_id": "m-2", "content": "再执行业务", "source_truncated": True},
            ]
            bad = rc.collect_turn_prompt(preserved, cli_run_id="cr-order", session_id=None, out_dir=out_dir, turn=1)
            self.assertFalse(bad["complete"], bad)
            self.assertIn("相对顺序冲突", str(bad.get("incomplete_reason") or ""))
            self.assertLess(bad["text"].index("先核权限"), bad["text"].index("再执行业务"))

            # 公开 poll 与 reply 门禁均拒绝乱序未完整正文
            (out_dir / "state.json").write_text(json.dumps({
                "case": "car", "run_id": "run-ord", "status": "awaiting_reply", "awaiting_turn": 1,
                "awaiting_prompt_complete": False, "awaiting_prompt_source": bad["source"],
                "awaiting_prompt_text": bad["text"], "lease_expires_epoch": 9999999999,
            }), encoding="utf-8")
            with mock.patch.object(rc, "_load_case", return_value=({"feature": "ISSUE-206"}, out_dir, "ISSUE-206")):
                bp = io.StringIO()
                with contextlib.redirect_stdout(bp):
                    rc.cmd_poll("car", 0, 0, 0, 0)
                self.assertFalse(json.loads(bp.getvalue()).get("awaiting_prompt_complete"))
                br = io.StringIO()
                with contextlib.redirect_stdout(br):
                    self.assertEqual(1, rc.cmd_reply("car", "确认", run_id="run-ord", turn="1"))
                self.assertFalse((out_dir / rc.REPLY_FILE).exists())

            # 同序合法补齐 → 恢复成功且顺序保持
            (rt_dir / "events.jsonl").write_text(
                json.dumps({"seq": 1, "type": "text", "message_id": "m-1", "content": "先核权限：完整前文"}) + "\n"
                + json.dumps({"seq": 2, "type": "text", "message_id": "m-2", "content": "再执行业务：完整后文"}) + "\n",
                encoding="utf-8",
            )
            ok = rc.collect_turn_prompt(preserved, cli_run_id="cr-order", session_id=None, out_dir=out_dir, turn=1)
            self.assertTrue(ok["complete"], ok)
            self.assertEqual("cli_runtime_events_recovered", ok["source"])
            self.assertLess(ok["text"].index("先核权限：完整前文"), ok["text"].index("再执行业务：完整后文"))


class S33ReworkFullChainTests(unittest.TestCase):
    """S33（04 批第六次独立评审 R1 物理归属定向返修）：
    校验检查点三组目录（正文/依赖/评审）的物理归属（拒绝 Windows mklink /J 目录联接或符号链接重定向到 suite 外同字节副本），
    并分别在 measure_run.measure、run_multi_case.command_promote_checkpoint、run_case.cmd_resume_update 三处真实消费者
    对比正常目录与单点目录联接反例。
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
    """2.0.9 S07/S16：observation_end_at、同段实问实答与真实初始请求（退掉 prompts/*.txt 停泊提问）、缺源标未知、
    production observe_target 透传与分段污染隔离（仅 update 污染保干净 initial）。"""

    def test_observation_end_at_segment_reply_isolation_and_stage_cap_wording(self) -> None:
        import io  # noqa: PLC0415
        import end_target  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415
        with tempfile.TemporaryDirectory(prefix="s07-obs-") as td:
            bundle = Path(td) / "suite-s07"
            run_dir = bundle / "cases/c1/run-1"
            prompts_dir = run_dir / "prompts"
            prompts_dir.mkdir(parents=True)
            # 停泊提问绝对不得充当 initial_requests
            (prompts_dir / "turn-1.txt").write_text("停泊提问：材料盘点已完成，先停在材料关卡", encoding="utf-8")
            (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
            (run_dir / "cli-runtime/cr-1/request.json").write_text(
                json.dumps({"cli": "dsh", "prompt": "/story init AR-1", "session_id": None}), encoding="utf-8")
            (run_dir / "cli-runtime/cr-1/run.json").write_text(
                json.dumps({"created_at": "2026-12-05T10:00:00+00:00"}), encoding="utf-8")
            (run_dir / "cli-runtime/cr-2").mkdir(parents=True)
            (run_dir / "cli-runtime/cr-2/request.json").write_text(
                json.dumps({"cli": "dsh", "prompt": "第二轮回复", "session_id": "sess-1"}), encoding="utf-8")
            (run_dir / "cli-runtime/cr-2/run.json").write_text(
                json.dumps({"created_at": "2026-12-05T10:05:00+00:00"}), encoding="utf-8")

            record = {
                "case": "c1", "feature": "AR-1", "run_id": "run-1",
                "status": run_multi_case.WAITING_STATUS, "end_at": "phase:plan", "effective_end_at": "phase:plan",
                "after_initial": "update", "last_reply_text": "不得读取旧字段",
                "last_awaiting": {"turn": 2, "kind": "initial_checkpoint", "prompt": "请选择交付方式：实现方案还是仅送审？"},
            }
            suite = {"suite_id": "suite-s07", "bundle_root": str(bundle), "case_states": {"c1": record}, "events": []}

            ctrl = run_multi_case.control_payload(suite, read_only=True)
            case_view = ctrl["cases"][0]
            self.assertEqual("phase:plan", case_view["observation_end_at"])
            self.assertNotIn("authorized_end_at", case_view)

            ok_cap, why_cap = run_multi_case._end_at_allows_source_promotion(record)
            self.assertFalse(ok_cap)
            self.assertIn("phase:plan", why_cap)
            self.assertTrue(bool(why_cap.strip()))

            def fake_invoke(_cid, _cmd, *_args, suite=None):
                return 0, {"ok": True, "delivered": []}, "", ""

            with mock.patch.object(run_multi_case, "load_suite", return_value=(bundle, suite)), \
                    mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(run_multi_case, "invoke_case", side_effect=fake_invoke), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(0, run_multi_case.command_reply("suite-s07", "c1", "只送审，不生成 Plan", run_id="run-1", turn="2"))
                record["resumed_update"] = True
                record["checkpoint_stage"] = "update"
                record["last_awaiting"] = {"turn": 5, "kind": "question", "prompt": "更新段要不要改双正文？"}
                self.assertEqual(0, run_multi_case.command_reply("suite-s07", "c1", "生成 Spec 与 Plan 双正文", run_id="run-1", turn="5"))

            init_ev = run_multi_case.segment_user_choice_evidence(suite, "c1", run_id="run-1", segment="initial")
            upd_ev = run_multi_case.segment_user_choice_evidence(suite, "c1", run_id="run-1", segment="update")
            self.assertEqual([2], [r["turn"] if isinstance(r["turn"], int) else int(r["turn"]) for r in init_ev["replies"]])
            self.assertEqual("只送审，不生成 Plan", init_ev["replies"][0]["text"])
            self.assertEqual(1, len(init_ev["initial_requests"]))
            self.assertEqual("/story init AR-1", init_ev["initial_requests"][0]["text"])
            self.assertEqual("ok", init_ev["evidence_status"])
            self.assertEqual([5], [int(r["turn"]) for r in upd_ev["replies"]])
            self.assertEqual("生成 Spec 与 Plan 双正文", upd_ev["replies"][0]["text"])
            self.assertEqual([], upd_ev["initial_requests"])
            self.assertEqual("source_unavailable", upd_ev["initial_request_status"])
            self.assertEqual("unknown", upd_ev["evidence_status"])

            # 历史缺 segment 的 accepted 回复：有唯一 story_gate 时可关联，无法唯一关联时置未知
            obs_path = bundle / "cases/c1/observations.jsonl"
            with obs_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"kind": "story_gate", "run_id": "run-1", "turn": 3, "segment": "initial"}, ensure_ascii=False) + "\n")
                fh.write(json.dumps({"kind": "interaction_reply", "result": "accepted", "run_id": "run-1", "turn": 3,
                                     "prompt": "p3", "text": "可关联旧答", "deliver": []}, ensure_ascii=False) + "\n")
                fh.write(json.dumps({"kind": "interaction_reply", "result": "accepted", "run_id": "run-1", "turn": 4,
                                     "prompt": "p4", "text": "无段无门禁旧答", "deliver": []}, ensure_ascii=False) + "\n")
            init_ev2 = run_multi_case.segment_user_choice_evidence(suite, "c1", run_id="run-1", segment="initial")
            self.assertEqual([2, 3], [int(r["turn"]) for r in init_ev2["replies"]])
            self.assertEqual("unknown", init_ev2["replies_status"])
            self.assertEqual([4], [int(r["turn"]) for r in init_ev2["unknown_replies"]])

            # 生产 run_case.closure_facts 实际向 observe_target 传入当段证据；独立单 run 缺源时显式标未知
            seen_calls: list[dict | None] = []
            def fake_observe(feature, end_at, case, start_phase="story", *, user_choice_evidence=None):
                seen_calls.append(user_choice_evidence)
                return {"end_at": end_at, "reached": False, "missing": [], "units": [],
                        "user_choice_evidence": user_choice_evidence}

            standalone_dir = Path(td) / "standalone/run-x"
            standalone_dir.mkdir(parents=True)
            with mock.patch.object(rc, "observe_target", side_effect=fake_observe), \
                    mock.patch.object(rc, "reading_facts", return_value={"state": "not_applicable"}), \
                    mock.patch.object(rc, "story_registered", return_value=False):
                facts_suite = rc.closure_facts(
                    "AR-1", "story", {"kind": "story", "delivery": "local"}, None,
                    out_dir=run_dir, state={"case": "c1", "run_id": "run-1", "checkpoint_stage": "initial"}, case_id="c1",
                )
                facts_solo = rc.closure_facts(
                    "AR-1", "story", {"kind": "story", "delivery": "local"}, None,
                    out_dir=standalone_dir, state={"case": "solo", "run_id": "run-x", "checkpoint_stage": "initial"}, case_id="solo",
                )
            self.assertEqual(2, len(seen_calls))
            self.assertEqual("/story init AR-1", seen_calls[0]["initial_requests"][0]["text"])
            self.assertEqual("source_unavailable", seen_calls[1]["replies_status"])
            self.assertEqual("source_unavailable", seen_calls[1]["initial_request_status"])
            self.assertEqual("unknown", seen_calls[1]["evidence_status"])
            self.assertFalse(facts_suite["target_closed"])
            self.assertFalse(facts_solo["target_closed"])

            with mock.patch.object(end_target, "story_delivery", return_value=(True, [])):
                seen = rc.observe_target("AR-1", {"kind": "story", "delivery": "local"}, None, user_choice_evidence=init_ev)
            self.assertEqual(init_ev, seen["user_choice_evidence"])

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
        """S22：真实主持入口 `command_reply` / CLI 生产与校验 `delivery_decision`、纳入重入校验键、
        仅 accepted 时写 `observations.jsonl`、普通后续回复不覆盖先前裁定，且 `closure_facts` / `poll` / `summary`
        分开报告 `target_closed` / `authorized_outcome` / `available_next`。"""
        import io  # noqa: PLC0415
        import end_target  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415

        gate_prompt = "交付门通过，请选择后续目标：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进"
        with tempfile.TemporaryDirectory(prefix="s22-cli-") as td:
            bundle = Path(td) / "suite-s22"
            run_dir = bundle / "cases/c1/run-1"
            (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
            (run_dir / "cli-runtime/cr-1/request.json").write_text(
                json.dumps({"cli": "dsh", "prompt": "/story init AR-1", "session_id": None}), encoding="utf-8",
            )
            (run_dir / "cli-runtime/cr-1/run.json").write_text(
                json.dumps({"created_at": "2026-12-06T10:00:00+00:00"}), encoding="utf-8",
            )
            record = {
                "case": "c1", "feature": "AR-1", "run_id": "run-1",
                "status": run_multi_case.WAITING_STATUS, "end_at": "phase:plan", "effective_end_at": "phase:plan",
                "last_awaiting": {"turn": 3, "kind": "story_gate", "prompt": gate_prompt},
            }
            suite = {"suite_id": "suite-s22", "bundle_root": str(bundle), "jobs": 1, "scheduler": {},
                     "case_states": {"c1": record}, "events": []}

            def invoke_ok(_cid, _cmd, *_args, suite=None):
                return 0, {"ok": True, "delivered": []}, "", ""

            def invoke_refuse(_cid, _cmd, *_args, suite=None):
                return 1, {"ok": False, "error": "refused_by_case"}, "", ""

            with mock.patch.object(run_multi_case, "load_suite", return_value=(bundle, suite)), \
                    mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(run_multi_case, "invoke_case", side_effect=invoke_ok), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out_buf:
                # 1) 非法参数校验：undetermined 缺 reason、未知 option_id、阶段/产物不匹配
                self.assertEqual(1, run_multi_case.command_reply(
                    "suite-s22", "c1", "还没决定", run_id="run-1", turn="3", delivery_status="undetermined",
                ))
                self.assertEqual(1, run_multi_case.command_reply(
                    "suite-s22", "c1", "只要 Spec", run_id="run-1", turn="3",
                    delivery_status="determined", delivery_option="not_in_contract",
                ))
                self.assertEqual(1, run_multi_case.command_reply(
                    "suite-s22", "c1", "只要 Spec", run_id="run-1", turn="3",
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["spec"], delivery_results=["plan.md"],
                ))
                self.assertEqual(1, run_multi_case.command_reply(
                    "suite-s22", "c1", "只要 Spec", run_id="run-1", turn="3",
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["coding"],
                ))

                # 2) 通过 main() CLI 真实参数解析下发「我只要 Spec 正文」spec_only 裁定
                with mock.patch.object(sys, "argv", [
                    "run_multi_case.py", "reply", "--suite-id", "suite-s22", "--case", "c1",
                    "--run-id", "run-1", "--turn", "3", "--text", "我只要 Spec 正文",
                    "--delivery-status", "determined", "--delivery-option", "spec_plan",
                    "--delivery-phases", "spec", "--delivery-results", "spec.md",
                ]):
                    self.assertEqual(0, run_multi_case.main())

                # 3) 同内容同裁定重入 → already_sent=True；不同裁定（改为双正文或去掉裁定）→ 拒绝不覆盖
                out_buf.truncate(0); out_buf.seek(0)
                self.assertEqual(0, run_multi_case.command_reply(
                    "suite-s22", "c1", "我只要 Spec 正文", run_id="run-1", turn="3",
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["spec"], delivery_results=["spec.md"],
                ))
                self.assertTrue(json.loads(out_buf.getvalue())["already_sent"])
                self.assertEqual(1, run_multi_case.command_reply(
                    "suite-s22", "c1", "我只要 Spec 正文", run_id="run-1", turn="3",
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["spec", "plan"], delivery_results=["spec.md", "plan.md"],
                ))
                self.assertEqual(1, run_multi_case.command_reply(
                    "suite-s22", "c1", "我只要 Spec 正文", run_id="run-1", turn="3",
                ))

                # 4) 普通后续回复（不带 --delivery-*）不得覆盖此前已确立的交付门裁定
                record["last_awaiting"] = {"turn": 4, "kind": "question", "prompt": "是否直接修改共享组件代码？"}
                self.assertEqual(0, run_multi_case.command_reply(
                    "suite-s22", "c1", "需要改共享代码时只写方案", run_id="run-1", turn="4",
                ))

                # 5) refused 回复不得写入 delivery_decision 到 observations.jsonl
                record["last_awaiting"] = {"turn": 5, "kind": "story_gate", "prompt": gate_prompt}
                with mock.patch.object(run_multi_case, "invoke_case", side_effect=invoke_refuse):
                    self.assertEqual(1, run_multi_case.command_reply(
                        "suite-s22", "c1", "暂不推进", run_id="run-1", turn="5",
                        delivery_status="determined", delivery_option="pause",
                    ))

            obs_lines = [json.loads(l) for l in (bundle / "cases/c1/observations.jsonl").read_text(encoding="utf-8").splitlines()]
            refused_rows = [x for x in obs_lines if x.get("turn") == "5"]
            self.assertEqual(1, len(refused_rows))
            self.assertEqual("refused", refused_rows[0]["result"])
            self.assertNotIn("delivery_decision", refused_rows[0])

            ev = run_multi_case.segment_user_choice_evidence(suite, "c1", run_id="run-1", segment="initial")
            hdd = ev.get("host_delivery_decision")
            self.assertIsInstance(hdd, dict, ev)
            self.assertEqual("determined", hdd["status"])
            self.assertEqual("spec_plan", hdd["option_id"])
            self.assertEqual(["spec"], hdd["phases"])
            self.assertEqual(["spec.md"], hdd["expected_results"])
            self.assertEqual("3", str(hdd["turn"]))
            self.assertEqual("我只要 Spec 正文", hdd["text"])

            # 6) typed-only 与 undetermined CLI 生产验证
            suite["case_states"]["c2"] = {
                "case": "c2", "feature": "AR-1", "run_id": "run-2",
                "status": run_multi_case.WAITING_STATUS,
                "last_awaiting": {"turn": 2, "kind": "story_gate", "prompt": gate_prompt},
            }
            (bundle / "cases/c2/run-2/cli-runtime/cr-1").mkdir(parents=True)
            (bundle / "cases/c2/run-2/cli-runtime/cr-1/request.json").write_text(
                json.dumps({"cli": "dsh", "prompt": "/story init AR-1", "session_id": None}), encoding="utf-8")
            (bundle / "cases/c2/run-2/cli-runtime/cr-1/run.json").write_text(
                json.dumps({"created_at": "2026-12-06T10:00:00+00:00"}), encoding="utf-8")
            suite["case_states"]["c3"] = {
                "case": "c3", "feature": "AR-1", "run_id": "run-3",
                "status": run_multi_case.WAITING_STATUS,
                "last_awaiting": {"turn": 2, "kind": "story_gate", "prompt": gate_prompt},
            }
            (bundle / "cases/c3/run-3/cli-runtime/cr-1").mkdir(parents=True)
            (bundle / "cases/c3/run-3/cli-runtime/cr-1/request.json").write_text(
                json.dumps({"cli": "dsh", "prompt": "/story init AR-1", "session_id": None}), encoding="utf-8")
            (bundle / "cases/c3/run-3/cli-runtime/cr-1/run.json").write_text(
                json.dumps({"created_at": "2026-12-06T10:00:00+00:00"}), encoding="utf-8")
            with mock.patch.object(run_multi_case, "load_suite", return_value=(bundle, suite)), \
                    mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(run_multi_case, "invoke_case", side_effect=invoke_ok), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                with mock.patch.object(sys, "argv", [
                    "run_multi_case.py", "reply", "--suite-id", "suite-s22", "--case", "c2",
                    "--run-id", "run-2", "--turn", "2", "--text", "只要 Spec 机器范围不写正文",
                    "--delivery-status", "determined", "--delivery-option", "spec_plan",
                    "--delivery-phases", "spec", "--delivery-results", "",
                ]):
                    self.assertEqual(0, run_multi_case.main())
                with mock.patch.object(sys, "argv", [
                    "run_multi_case.py", "reply", "--suite-id", "suite-s22", "--case", "c3",
                    "--run-id", "run-3", "--turn", "2", "--text", "还没决定",
                    "--delivery-status", "undetermined", "--delivery-reason", "需求方尚未拍板是否要 Plan",
                ]):
                    self.assertEqual(0, run_multi_case.main())
            ev_typed = run_multi_case.segment_user_choice_evidence(suite, "c2", run_id="run-2", segment="initial")
            self.assertEqual([], ev_typed["host_delivery_decision"]["expected_results"])
            self.assertEqual(["spec"], ev_typed["host_delivery_decision"]["phases"])
            ev_unk = run_multi_case.segment_user_choice_evidence(suite, "c3", run_id="run-3", segment="initial")
            self.assertEqual("undetermined", ev_unk["host_delivery_decision"]["status"])
            self.assertEqual("需求方尚未拍板是否要 Plan", ev_unk["host_delivery_decision"]["reason"])

            # 7) closure_facts / control_payload (poll) / summary 分开报告三组字段
            fake_seen = {
                "end_at": {"kind": "phase", "phase": "plan"}, "reached": False,
                "missing": ["仅完成交付选择「送审」，尚未推进到观察终点 phase:plan"],
                "blueprint_id": "BP-1", "blueprint": {"status": "ok", "admitted": True}, "units": [],
                "delivery": {"ok": True, "kind": "submitted", "missing": []},
                "delivery_selection": {"status": "determined", "option_id": "submit", "label": "送审",
                                       "phases": [], "expected_results": [], "source": "host_delivery_decision"},
                "authorized_outcome": {"status": "met", "option_id": "submit", "label": "送审",
                                       "phases": [], "expected_results": [], "missing": []},
                "available_next": [{"action": "conclude_by_host", "label": "已兑现送审，可收工"}],
                "user_choice_evidence": ev,
            }
            with mock.patch.object(rc, "observe_target", return_value=fake_seen), \
                    mock.patch.object(rc, "reading_facts", return_value={"state": "not_applicable"}), \
                    mock.patch.object(rc, "story_registered", return_value=True):
                closure = rc.closure_facts(
                    "AR-1", "story", {"kind": "phase", "phase": "plan"}, None,
                    out_dir=run_dir, state={"case": "c1", "run_id": "run-1", "checkpoint_stage": "initial"}, case_id="c1",
                )
            record["closure"] = closure
            self.assertFalse(closure["target_closed"])
            self.assertEqual("met", closure["authorized_outcome"]["status"])
            self.assertTrue(closure["available_next"])
            ctrl = run_multi_case.control_payload(suite, read_only=True)
            c1_ctrl = next(c for c in ctrl["cases"] if c["case"] == "c1")
            self.assertFalse(c1_ctrl["closure"]["target_closed"])
            self.assertEqual("met", c1_ctrl["closure"]["authorized_outcome"]["status"])
            self.assertTrue(c1_ctrl["closure"]["available_next"])
            self.assertEqual("spec_plan", c1_ctrl["closure"]["user_choice_evidence"]["host_delivery_decision"]["option_id"])
            sum_view = run_multi_case.summary(suite)
            c1_sum = next(c for c in sum_view["cases"] if c["case"] == "c1")
            self.assertFalse(c1_sum["target_closed"])
            self.assertEqual("met", c1_sum["authorized_outcome"]["status"])
            self.assertTrue(c1_sum["available_next"])

    def test_s26_delivery_scope_keyword_followup_and_legal_machine_results_validation(self) -> None:
        import io  # noqa: PLC0415

        gate_prompt = "交付门通过，请选择后续目标：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进"
        with tempfile.TemporaryDirectory(prefix="s26-reply-") as td:
            bundle = Path(td) / "suite-s26"
            run_dir = bundle / "cases/c1/run-1"
            (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
            (run_dir / "cli-runtime/cr-1/request.json").write_text(
                json.dumps({"cli": "dsh", "prompt": "/story init AR-1", "session_id": None}), encoding="utf-8",
            )
            (run_dir / "cli-runtime/cr-1/run.json").write_text(
                json.dumps({"created_at": "2026-12-06T10:00:00+00:00"}), encoding="utf-8",
            )
            record = {
                "case": "c1", "feature": "AR-1", "run_id": "run-1",
                "status": run_multi_case.WAITING_STATUS,
                "last_awaiting": {"turn": 3, "kind": "story_gate", "prompt": gate_prompt},
            }
            suite = {"suite_id": "suite-s26", "bundle_root": str(bundle), "jobs": 1, "scheduler": {},
                     "case_states": {"c1": record}, "events": []}
            with mock.patch.object(run_multi_case, "load_suite", return_value=(bundle, suite)), \
                    mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(run_multi_case, "invoke_case", return_value=(0, {"ok": True, "delivered": []}, "", "")), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                # 1) 主持裁定 spec_only，随后回答包含"交付范围"的普通业务问题（不带 --delivery-*）→ 裁定保持 spec_only 不变
                self.assertEqual(0, run_multi_case.command_reply(
                    "suite-s26", "c1", "只要 Spec 正文", run_id="run-1", turn="3",
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["spec"], delivery_results=["spec.md"],
                ))
                record["last_awaiting"] = {
                    "turn": 4, "kind": "question",
                    "prompt": "这个接口请求 body 的交付范围字段怎么命名？",
                }
                self.assertEqual(0, run_multi_case.command_reply(
                    "suite-s26", "c1", "字段名为 deliveryScope。", run_id="run-1", turn="4",
                ))
                ev = run_multi_case.segment_user_choice_evidence(suite, "c1", run_id="run-1", segment="initial")
                hdd = ev.get("host_delivery_decision")
                self.assertIsInstance(hdd, dict, ev)
                self.assertEqual("spec_plan", hdd["option_id"])
                self.assertEqual(["spec"], hdd["phases"])
                self.assertEqual(["spec.md"], hdd["expected_results"])
                self.assertEqual("3", str(hdd["turn"]))

                # 2) 合法原生机器产物名校验：contracts.yaml（不含 plan.md）通过；阶段不匹配或非法名称拒绝
                record["last_awaiting"] = {"turn": 5, "kind": "story_gate", "prompt": gate_prompt}
                self.assertEqual(1, run_multi_case.command_reply(
                    "suite-s26", "c1", "只要 contracts.yaml 但错写 spec", run_id="run-1", turn="5",
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["spec"], delivery_results=["contracts.yaml"],
                ))
                self.assertEqual(1, run_multi_case.command_reply(
                    "suite-s26", "c1", "非法产物名", run_id="run-1", turn="5",
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["plan"], delivery_results=["bogus.yaml"],
                ))
                with mock.patch.object(sys, "argv", [
                    "run_multi_case.py", "reply", "--suite-id", "suite-s26", "--case", "c1",
                    "--run-id", "run-1", "--turn", "5", "--text", "只要 contracts.yaml",
                    "--delivery-status", "determined", "--delivery-option", "spec_plan",
                    "--delivery-phases", "plan", "--delivery-results", "contracts.yaml",
                ]):
                    self.assertEqual(0, run_multi_case.main())
                ev_after = run_multi_case.segment_user_choice_evidence(suite, "c1", run_id="run-1", segment="initial")
                self.assertEqual(["contracts.yaml"], ev_after["host_delivery_decision"]["expected_results"])
                self.assertEqual(["plan"], ev_after["host_delivery_decision"]["phases"])

                # 验证全部合法 spec/plan 机器产物名均可匹配其归属阶段；use-cases.yaml 归属 plan（spec 拒绝、plan 通过）
                _, err_uc_spec = run_multi_case._validate_and_build_delivery_decision(
                    record,
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["spec"], delivery_results=["use-cases.yaml"],
                )
                self.assertIn("要求阶段 plan", err_uc_spec or "")
                dec_uc_plan, err_uc_plan = run_multi_case._validate_and_build_delivery_decision(
                    record,
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["plan"], delivery_results=["use-cases.yaml"],
                )
                self.assertIsNone(err_uc_plan)
                self.assertEqual(["use-cases.yaml"], dec_uc_plan["expected_results"])
                dec_spec, err_spec = run_multi_case._validate_and_build_delivery_decision(
                    record,
                    delivery_status="determined", delivery_option="spec_plan",
                    delivery_phases=["spec", "plan"],
                    delivery_results=["acceptance.yaml", "use-cases.yaml", "ui-spec.yaml",
                                      "ref-elements.yaml", "asset-manifest.yaml", "visual-parity.yaml"],
                )
                self.assertIsNone(err_spec)
                self.assertEqual(6, len(dec_spec["expected_results"]))

    def test_s26_conclude_by_host_wiring_and_story_endpoint_separation(self) -> None:
        import io  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import end_target  # noqa: PLC0415
        import run_case as rc  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="s26-conclude-") as td:
            root = Path(td)
            ws = root / "ws"
            ch_dst = ws / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json"
            ch_dst.parent.mkdir(parents=True)
            shutil.copy2(run_multi_case.DEMO_ROOT / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json", ch_dst)
            feat_dir = ws / "doc/features/AR-S26"
            (feat_dir / "AR/story-src").mkdir(parents=True)
            (feat_dir / "AR/story.md").write_text("# AR-S26\n", encoding="utf-8")

            bundle = root / "bundle"
            case_dir = bundle / "cases/c1"
            run_dir = case_dir / "run-1"
            (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
            (run_dir / "cli-runtime/cr-1/request.json").write_text(
                json.dumps({"cli": "dsh", "prompt": "/story init AR-S26", "session_id": None}), encoding="utf-8",
            )
            (run_dir / "cli-runtime/cr-1/run.json").write_text(
                json.dumps({"created_at": "2026-12-06T10:00:00+00:00"}), encoding="utf-8",
            )
            state = {
                "case": "c1", "run_id": "run-1", "status": "awaiting_reply",
                "checkpoint_stage": "initial", "awaiting_turn": 3, "awaiting_kind": "story_gate",
                "requested_start_phase": "story", "requested_end_at": {"kind": "phase", "phase": "plan"},
            }
            (run_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            record = {
                "case": "c1", "feature": "AR-S26", "run_id": "run-1",
                "status": run_multi_case.WAITING_STATUS,
                "last_awaiting": {"turn": 3, "kind": "story_gate", "prompt": "请选择交付目标"},
                "checkpoints": {},
            }
            suite = {"suite_id": "suite-s26-conclude", "bundle_root": str(bundle),
                     "case_states": {"c1": record}, "events": []}
            with mock.patch.object(run_multi_case, "load_suite", return_value=(bundle, suite)), \
                    mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(run_multi_case, "invoke_case", return_value=(0, {"ok": True, "delivered": []}, "", "")), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(0, run_multi_case.command_reply(
                    "suite-s26-conclude", "c1", "只送审", run_id="run-1", turn="3",
                    delivery_status="determined", delivery_option="submit",
                ))
            ev_submit = rc.collect_segment_user_choice_evidence(
                "c1", run_id="run-1", segment="initial", case_dir=case_dir, run_dir=run_dir,
            )

            # 1) end_at=phase:plan + host submit + Story 已交付并送审（无蓝图）→ target_closed=False, authorized_outcome=met, derive_case_action=conclude_normal, cmd_conclude 成功
            with mock.patch.object(end_target, "story_delivery", return_value=(True, [])), \
                    mock.patch.object(end_target, "story_submitted", return_value=[]):
                seen = end_target.observe(ws, "doc/features", "AR-S26", {"kind": "phase", "phase": "plan"},
                                          case=None, story_build="sb", start_phase="story",
                                          user_choice_evidence=ev_submit)
            self.assertFalse(seen["reached"])
            self.assertEqual("submit", seen["delivery_selection"]["option_id"])
            self.assertEqual("met", seen["authorized_outcome"]["status"])
            self.assertTrue(any(a.get("action") == "conclude_by_host" for a in seen["available_next"]), seen["available_next"])

            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "FEATURES_DIR", "doc/features"), \
                    mock.patch.object(rc, "reading_facts", return_value={"state": "not_applicable"}), \
                    mock.patch.object(rc, "story_registered", return_value=True), \
                    mock.patch.object(end_target, "story_delivery", return_value=(True, [])), \
                    mock.patch.object(end_target, "story_submitted", return_value=[]):
                closure = rc.closure_facts(
                    "AR-S26", "story", {"kind": "phase", "phase": "plan"}, None,
                    out_dir=run_dir, state=state, case_id="c1",
                )
            self.assertFalse(closure["target_closed"])
            self.assertEqual("met", closure["authorized_outcome"]["status"])
            self.assertTrue(rc.authorized_conclude_allowed(closure))

            record["closure"] = closure
            self.assertEqual("conclude_normal", run_multi_case.derive_case_action(record))
            record_cp = {**record, "last_awaiting": {"turn": 3, "kind": "initial_checkpoint", "prompt": ""},
                         "checkpoints": {"initial": {"path": "cp"}}}
            self.assertEqual("conclude_normal", run_multi_case.derive_case_action(record_cp))

            with mock.patch.object(rc, "_load_case", return_value=({}, run_dir, "AR-S26")), \
                    mock.patch.object(rc, "reconcile_worker_state", return_value=state), \
                    mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "FEATURES_DIR", "doc/features"), \
                    mock.patch.object(rc, "closure_facts", return_value=closure), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(0, rc.cmd_conclude("c1", "送审已兑现", run_id="run-1"))
            conclude_doc = json.loads((run_dir / rc.CONCLUDE_FILE).read_text(encoding="utf-8"))
            self.assertFalse(conclude_doc["target_closed_at_request"])
            self.assertEqual("met", conclude_doc["authorized_outcome_at_request"]["status"])
            popped = rc.pop_conclude_request(run_dir, state=dict(state), closure_fn=lambda: closure,
                                             current_segment="initial", current_turn=3)
            self.assertIsInstance(popped, dict)

            # 2) 反例：缺送审(pending)、undetermined、已授权未续 update(authorize_update=True) → 正常 conclude 均拒绝；
            #    而未授权 update(authorize_update=False) 的 after_initial=update → derive_case_action=conclude_normal 且正常 conclude 放行
            pending_closure = {
                **closure, "authorized_outcome": {**closure["authorized_outcome"], "status": "pending", "missing": ["未送审"]},
                "available_next": [{"action": "complete_submit", "label": "补齐送审"}],
            }
            undetermined_closure = {
                **closure,
                "authorized_outcome": {"status": "undetermined", "option_id": None, "label": None,
                                       "phases": [], "expected_results": [], "missing": ["范围未定"]},
                "available_next": [
                    {"action": "clarify_delivery_decision", "label": "clarify"},
                    {"action": "conclude_by_host", "label": "host"},
                ],
            }
            self.assertFalse(rc.authorized_conclude_allowed(pending_closure))
            self.assertFalse(rc.authorized_conclude_allowed(undetermined_closure))
            self.assertEqual("answer_question", run_multi_case.derive_case_action({**record, "closure": pending_closure}))
            self.assertEqual("answer_question", run_multi_case.derive_case_action({**record, "closure": undetermined_closure}))
            self.assertEqual("conclude_normal", run_multi_case.derive_case_action({**record_cp, "after_initial": "update"}))
            self.assertEqual("await_initial_review", run_multi_case.derive_case_action({**record_cp, "after_initial": "update", "authorize_update": True}))

            for label_neg, bad_st, bad_cl in (
                ("pending", state, pending_closure),
                ("undetermined", state, undetermined_closure),
                ("authorized_unresumed_update_cp", {**state, "awaiting_kind": "initial_checkpoint", "awaiting_next_segment": True, "authorize_update": True}, closure),
            ):
                with mock.patch.object(rc, "_load_case", return_value=({}, run_dir, "AR-S26")), \
                        mock.patch.object(rc, "reconcile_worker_state", return_value=bad_st), \
                        mock.patch.object(rc, "REPO_ROOT", ws), \
                        mock.patch.object(rc, "FEATURES_DIR", "doc/features"), \
                        mock.patch.object(rc, "closure_facts", return_value=bad_cl), \
                        mock.patch("sys.stdout", new_callable=io.StringIO):
                    self.assertEqual(1, rc.cmd_conclude("c1", "应拒绝", run_id="run-1"), label_neg)

            # 3) end_at=story:submitted：普通非覆盖问答仍保持 authorized_outcome=met；显式 host undetermined 覆盖时保持 reached=True 且 authorized_outcome=undetermined
            normal_ev = {
                "case": "c1", "run_id": "run-1", "segment": "initial",
                "replies_status": "ok", "initial_request_status": "ok", "evidence_status": "ok",
                "initial_requests": [{"source": "run.json", "text": "/story init AR-S26"}],
                "replies": [{"run_id": "run-1", "turn": 2, "segment": "initial",
                             "prompt": "这个接口请求 body 的交付范围字段怎么命名？", "text": "deliveryScope", "deliver": []}],
            }
            override_unk_ev = {
                **normal_ev,
                "host_delivery_decision": {
                    "status": "undetermined", "option_id": None, "label": None, "phases": [], "expected_results": [],
                    "reason": "主持挂起待复核", "source": "host_delivery_decision",
                    "run_id": "run-1", "segment": "initial", "turn": 3, "prompt": "交付门", "text": "待定",
                },
            }
            with mock.patch.object(end_target, "story_delivery", return_value=(True, [])), \
                    mock.patch.object(end_target, "story_submitted", return_value=[]):
                sub_norm = end_target.observe(ws, "doc/features", "AR-S26", {"kind": "story", "delivery": "submitted"},
                                              case=None, story_build="sb", start_phase="story",
                                              user_choice_evidence=normal_ev)
                sub_over = end_target.observe(ws, "doc/features", "AR-S26", {"kind": "story", "delivery": "submitted"},
                                              case=None, story_build="sb", start_phase="story",
                                              user_choice_evidence=override_unk_ev)
            self.assertTrue(sub_norm["reached"])
            self.assertEqual("met", sub_norm["authorized_outcome"]["status"])
            self.assertEqual([], sub_norm["available_next"])
            self.assertTrue(sub_over["reached"])
            self.assertEqual("undetermined", sub_over["authorized_outcome"]["status"])
            self.assertFalse(any(a.get("action") == "conclude_by_host" for a in sub_over["available_next"]), sub_over["available_next"])

            # 4) S30：end_at=story:local (target_closed=True) + 本段明确选送审但尚未读回 → 阻断提前正常收工与 ready_for_update，补齐送审后放行；无待办授权的普通 target_closed=True 仍正常收工
            with mock.patch.object(end_target, "story_delivery", return_value=(True, [])), \
                    mock.patch.object(end_target, "story_submitted", return_value=["尚未读回"]):
                local_pending = end_target.observe(
                    ws, "doc/features", "AR-S26", {"kind": "story", "delivery": "local"},
                    case=None, story_build="sb", start_phase="story", user_choice_evidence=ev_submit,
                )
            local_pending_cl = {
                "end_at": "story:local", "target_closed": True, "target_missing": [],
                "reading": {"state": "not_applicable"},
                "delivery_selection": local_pending["delivery_selection"],
                "authorized_outcome": local_pending["authorized_outcome"],
                "available_next": local_pending["available_next"],
            }
            self.assertTrue(rc.pending_explicit_authorization(local_pending_cl))
            self.assertFalse(rc.authorized_conclude_allowed(local_pending_cl))
            self.assertFalse(any(a.get("action") == "conclude_by_host" for a in local_pending["available_next"]))
            self.assertEqual("answer_question", run_multi_case.derive_case_action({**record, "closure": local_pending_cl}))
            self.assertEqual("answer_question", run_multi_case.derive_case_action({**record_cp, "closure": local_pending_cl, "after_initial": "update"}))
            self.assertEqual("await_initial_review", run_multi_case.derive_case_action({**record_cp, "closure": local_pending_cl, "after_initial": "update", "authorize_update": True}))
            with mock.patch.object(rc, "_load_case", return_value=({}, run_dir, "AR-S26")), \
                    mock.patch.object(rc, "reconcile_worker_state", return_value=state), \
                    mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "FEATURES_DIR", "doc/features"), \
                    mock.patch.object(rc, "closure_facts", return_value=local_pending_cl), \
                    mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(1, rc.cmd_conclude("c1", "送审未完应拒", run_id="run-1"))

            ordinary_closed_cl = {
                "end_at": "story:local", "target_closed": True, "target_missing": [],
                "reading": {"state": "not_applicable"},
                "authorized_outcome": {"status": "met", "option_id": None, "label": "story:local", "phases": [], "expected_results": [], "missing": []},
                "available_next": [],
            }
            self.assertFalse(rc.pending_explicit_authorization(ordinary_closed_cl))
            self.assertTrue(rc.authorized_conclude_allowed(ordinary_closed_cl))

            # 5) undetermined 时 NEXT 与 conclude 对齐：available_next 不给 conclude_by_host
            with mock.patch.object(end_target, "story_delivery", return_value=(False, ["缺成文"])):
                undet_obs = end_target.observe(
                    ws, "doc/features", "AR-S26", {"kind": "phase", "phase": "plan"},
                    case=None, story_build="sb", start_phase="story", user_choice_evidence=override_unk_ev,
                )
            self.assertEqual([{"action": "clarify_delivery_decision", "label": "经 reply 明确交付范围裁定"}],
                             undet_obs["available_next"])







