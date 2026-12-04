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



class MultiCasePlanTest(unittest.TestCase):
    def test_selected_suite_uses_exact_dynamic_case_set(self) -> None:
        selected = sorted(path.name for path in run_multi_case.CASES_ROOT.iterdir()
                          if path.is_dir() and (path / "case.yaml").is_file())
        plans = run_multi_case.select_cases(selected, all_cases=False)
        self.assertEqual(selected, [plan.case_id for plan in plans])
        self.assertEqual(len(plans), len({plan.feature for plan in plans}))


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
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({
            "phase": phase, "feature": feature or self.feature,
            "updated_at": "2026-08-22T03:43:28Z",
        }), encoding="utf-8")

    def register(self) -> None:
        flow = self.root / f"doc/features/{self.feature}/AR/story-src/story-flow.json"
        flow.parent.mkdir(parents=True)
        flow.write_text(json.dumps({"status": "story_written"}), encoding="utf-8")

    def test_native_observation_moves_the_phase(self) -> None:
        """需求登记成文、终点观测列出施工单位之后，阶段是所有施工单位里最早还没闭环的那个。"""
        self.register()
        record = {**self.record(), "closure": AT_PLAN}
        changes = run_multi_case.reconcile_record_phase(record)
        self.assertEqual("plan", record["current_phase"])
        self.assertEqual("plan", record["highest_phase_reached"])
        self.assertEqual("flow_and_native_observation", record["phase_source"])
        self.assertIn("current_phase", changes)
        self.assertTrue(record["story_done_at"])

    def test_waiting_for_units_is_design_handoff(self) -> None:
        self.register()
        record = {**self.record(), "closure": {"end_at": "phase:plan", "units": []}}
        run_multi_case.reconcile_record_phase(record)
        self.assertEqual("design_handoff", record["current_phase"])
        record["closure"] = {"end_at": "story", "units": []}
        run_multi_case.reconcile_record_phase(record)
        self.assertEqual("story", record["current_phase"], "终点是 story 时不往施工推")

    def test_a_phase_directory_or_the_global_slot_alone_does_not_advance(self) -> None:
        """目录出现、全局阶段槽写着 spec，都不是阶段证据。"""
        artifact = self.root / f"doc/features/{self.feature}/spec/spec.md"
        artifact.parent.mkdir(parents=True)
        artifact.write_text("# spec", encoding="utf-8")
        self.write_current_phase("spec")
        record = self.record()
        run_multi_case.reconcile_record_phase(record)
        self.assertEqual("story", record["current_phase"])
        self.assertFalse(record.get("story_done_at"))

    def test_model_prose_does_not_change_phase(self) -> None:
        record = self.record()
        record["last_model_text"] = "已经进入 /spec 并读取 Spec Skill"
        run_multi_case.reconcile_record_phase(record)
        self.assertEqual("story", record["current_phase"])

    def test_highest_phase_never_regresses(self) -> None:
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

    def test_invalid_or_foreign_framework_state_is_ignored(self) -> None:
        record = self.record()
        self.write_current_phase("spec", feature="OTHER")
        run_multi_case.reconcile_record_phase(record)
        self.assertEqual("story", record["current_phase"])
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

    def test_only_archive_means_nothing_to_archive(self) -> None:
        doc = self.maintenance_doc()
        (doc / "features/archive/Story-Features-20260101-000000/AR0").mkdir(parents=True)

        result = run_multi_case.migrate_existing_features(doc.parent / "suite-1")

        self.assertEqual("no_existing_features", result["status"])
        self.assertIsNone(result["destination_root"])
        self.assertEqual(["Story-Features-20260101-000000"],
                         [p.name for p in (doc / "features/archive").iterdir()], "不该建空批次")


    def test_archive_in_other_case_is_the_same_reserved_directory(self) -> None:
        """Archive 与 archive 在 Windows 上是同一个目录：跳过它，新批次也放进它。"""
        doc = self.maintenance_doc()
        features = doc / "features"
        (features / "Archive/Story-Features-20260101-000000").mkdir(parents=True)
        (features / "AR1").mkdir()

        result = run_multi_case.migrate_existing_features(doc.parent / "suite-1")

        self.assertEqual("completed", result["status"])
        self.assertEqual("Archive", Path(result["destination_root"]).parent.name)
        self.assertEqual(["Archive"], [p.name for p in features.iterdir()])

    def test_unexpected_files_stay_and_are_reported(self) -> None:
        doc = self.maintenance_doc()
        features = doc / "features"
        (features / "AR1").mkdir(parents=True)
        (features / "notes.txt").write_text("不是需求", encoding="utf-8")

        result = run_multi_case.migrate_existing_features(doc.parent / "suite-1")

        self.assertEqual(["notes.txt"], result["kept_unexpected"])
        self.assertEqual("不是需求", (features / "notes.txt").read_text(encoding="utf-8"))
        self.assertFalse((Path(result["destination_root"]) / "notes.txt").exists())

    def test_a_root_other_than_doc_features_is_refused(self) -> None:
        """回流根指错到 doc 本身时，spec/plan/release 会被当成产物搬走——拒绝，一个文件都不动。"""
        doc = self.maintenance_doc()
        run_multi_case.FEATURES_ROOT = doc
        with self.assertRaises(SystemExit) as caught:
            run_multi_case.migrate_existing_features(doc.parent / "suite-1")
        self.assertIn("spec、plan、release", str(caught.exception))
        self.assertTrue((doc / "spec/1.9.8/00.md").is_file())
        self.assertFalse((doc / "archive").exists())

    def test_a_case_whose_feature_is_the_reserved_name_is_refused_before_start(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "c1").mkdir()
        (root / "c1/case.yaml").write_text("id: c1\nar: Archive\n", encoding="utf-8")
        self.addCleanup(setattr, run_multi_case, "CASES_ROOT", run_multi_case.CASES_ROOT)
        run_multi_case.CASES_ROOT = root
        with self.assertRaises(SystemExit) as caught:
            run_multi_case.load_case_plan("c1")
        self.assertIn("doc/features/archive", str(caught.exception))


class MultiCasePlanContinuationTest(unittest.TestCase):

    PLAN = run_multi_case.CasePlan("c1", "AR-1", "story", {"kind": "story", "delivery": "local"}, False, ())

    def test_an_override_is_recorded_beside_the_case_value(self) -> None:
        """命令行覆盖记在 requested_end_at，实际终点记 effective_end_at，end_at 仍回显 Case 配置原值。"""
        plain = run_multi_case.new_case_record(self.PLAN)
        self.assertEqual((None, "story:local", "story:local", []),
                         (plain["requested_end_at"], plain["effective_end_at"], plain["end_at"], plain["effective_phase_scope"]))
        moved = run_multi_case.new_case_record(self.PLAN, "phase:plan")
        self.assertEqual(("phase:plan", "phase:plan", "story:local", ["spec", "plan"]),
                         (moved["requested_end_at"], moved["effective_end_at"], moved["end_at"], moved["effective_phase_scope"]))

    def test_the_continued_case_gets_its_own_end(self) -> None:
        other = run_multi_case.CasePlan("c2", "AR-2", "story", {"kind": "story", "delivery": "local"}, False, ())
        self.assertEqual("phase:plan", run_multi_case.requested_end_at(self.PLAN, "blueprint", "c1", "phase:plan"))
        self.assertEqual("blueprint", run_multi_case.requested_end_at(other, "blueprint", "c1", "phase:plan"))
        self.assertIsNone(run_multi_case.requested_end_at(other, None, "c1", "phase:plan"))

    def test_bad_overrides_are_refused_before_anything_starts(self) -> None:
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

    def test_same_feature_waiting_case_is_blocked(self) -> None:
        pending = self.record("case-alpha-fixture", "AR-ALPHA", "pending")
        waiting = self.record("same-feature-fixture", "AR-ALPHA", "awaiting_reply")
        self.assertEqual(
            "same_feature:same-feature-fixture",
            run_multi_case.start_block_reason(pending, self.suite(pending, waiting)),
        )

    def test_different_feature_waiting_case_can_overlap(self) -> None:
        pending = self.record("case-beta-fixture", "ISSUE-BETA", "pending")
        waiting = self.record("same-feature-fixture", "AR-ALPHA", "awaiting_reply")
        self.assertIsNone(
            run_multi_case.start_block_reason(pending, self.suite(pending, waiting))
        )

    def test_cases_never_share_a_phase_slot(self) -> None:
        """**2026-09-02 改判**：阶段槽串行是非隔离模式的产物，那个模式已经退场。

        每个 Case 有自己的临时工作区，框架阶段互不相干，没有槽位可抢。
        原用例断言的 `shared_current_phase_slot` 阻塞随非隔离分支一起删掉了。
        """
        pending = self.record("case-delta-fixture", "AR-DELTA", "pending")
        running = self.record("case-beta-fixture", "ISSUE-BETA", "running")
        suite = self.suite(pending, running)
        suite["jobs"] = 4
        self.assertIsNone(run_multi_case.start_block_reason(pending, suite))


    def test_start_retries_three_times_before_failing(self) -> None:
        record = self.record("case-gamma-fixture", "AR-GAMMA", "pending")
        record.update({"start_phase": "story", "requested_start_phase": "story",
                       "requested_end_at": None, "start_history": []})
        record["workspace"] = tempfile.mkdtemp()   # 工作区已备好，本例只测重试计数
        suite = self.suite(record)
        suite.update({"bundle_root": tempfile.mkdtemp()})
        failed = (1, None, "", "lock busy")
        try:
            with mock.patch.object(run_multi_case, "invoke_case", return_value=failed), \
                    mock.patch.object(run_multi_case, "ensure_case_git", return_value={"status": "ready"}), \
                    mock.patch.object(run_multi_case, "dsh_host_problem", return_value=None), \
                    mock.patch.object(run_multi_case, "run_pointer_state", return_value=None):
                run_multi_case.start_one(record, suite)
            self.assertEqual("coordinator_start_failed", record["status"])
            self.assertEqual(3, record["start_attempts"])
            self.assertEqual(3, len(record["start_history"]))
        finally:
            shutil.rmtree(suite["bundle_root"], ignore_errors=True)

    def test_lost_start_response_adopts_matching_active_run(self) -> None:
        record = self.record("case-gamma-fixture", "AR-GAMMA", "pending")
        record.update({"start_phase": "story", "requested_start_phase": "story",
                       "requested_end_at": None, "start_history": []})
        record["workspace"] = tempfile.mkdtemp()   # 同上：本例测的是丢响应后的认领
        suite = self.suite(record)
        suite.update({"bundle_root": tempfile.mkdtemp()})
        try:
            with mock.patch.object(run_multi_case, "invoke_case",
                                   return_value=(1, None, "", "response lost")), \
                    mock.patch.object(run_multi_case, "ensure_case_git", return_value={"status": "ready"}), \
                    mock.patch.object(run_multi_case, "dsh_host_problem", return_value=None), \
                    mock.patch.object(run_multi_case, "run_pointer_state", return_value={
                        "status": "running", "run_id": "run-1", "pid": 123}):
                run_multi_case.start_one(record, suite)
            self.assertEqual("running", record["status"])
            self.assertEqual("run-1", record["run_id"])
            self.assertEqual("adopted_active_run", record["start_history"][0]["result"])
        finally:
            shutil.rmtree(suite["bundle_root"], ignore_errors=True)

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

    def test_every_gate_goes_to_the_host(self) -> None:
        """每一关都交给宿主——规划不再自己发话。

        宿主替代的是**人**：人不会两次说出一模一样的句子，也不会对着一段没有问题的
        独白照本宣科。规划留在那儿供宿主判断这一关该表达什么立场。
        """
        record = self.record("case-alpha-fixture", "AR-ALPHA", "awaiting_reply")
        record.update({"interaction_script": [], "interaction_index": 0,
                       "last_awaiting": {"turn": 4, "kind": "story_gate",
                                         "prompt": "unexpected question"}})
        suite = self.suite(record)
        suite["bundle_root"] = tempfile.mkdtemp()
        try:
            with mock.patch.object(run_multi_case, "invoke_case") as invoke:
                run_multi_case.request_host_reply(record, suite)
            invoke.assert_not_called()
            self.assertEqual("adaptive_reply_required", record["interaction_state"])
            self.assertEqual("no_plan_for_this_case",
                             record["last_adaptive_request"]["reason"])
        finally:
            shutil.rmtree(suite["bundle_root"], ignore_errors=True)

    def test_the_request_carries_what_this_gate_should_convey(self) -> None:
        """回落信息要带上「这一关按规划本该表达什么」。

        上一版只给「模型说了什么」，宿主要自己去翻脚本；翻漏了就临场发挥，
        观测到的于是掺进了宿主自己的话——实测发生过一次。
        """
        record = self.record("case-alpha-fixture", "AR-ALPHA", "awaiting_reply")
        record.update({
            "interaction_script": [
                {"id": "scope", "text": "这次不拆单，一起做完。", "expected_turn": 1,
                 "expected_phase": "story", "deliver": []},
            ],
            "interaction_index": 0,
            "current_phase": "story",
            "last_awaiting": {"turn": 7, "kind": "story_gate", "prompt": "范围怎么定？"},
        })
        suite = self.suite(record)
        suite["bundle_root"] = tempfile.mkdtemp()
        try:
            with mock.patch.object(run_multi_case, "invoke_case") as invoke:
                run_multi_case.request_host_reply(record, suite)
            invoke.assert_not_called()
            request = record["last_adaptive_request"]
            self.assertEqual("scope", request["planned_step_id"])
            self.assertEqual("这次不拆单，一起做完。", request["planned_intent"])
            self.assertEqual("范围怎么定？", request["question"])
            # 关卡编号对不上不再决定任何事——它只是参考
            self.assertEqual(7, request["turn"])
            self.assertEqual(1, request["planned_turn"])
            self.assertEqual("0/1", request["script_cursor"])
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

    def test_gate_phase_ready_reads_reached_phase_not_prose(self) -> None:
        record = {"highest_phase_reached": None}
        self.assertTrue(run_multi_case.gate_phase_ready(record, "story"))
        self.assertFalse(run_multi_case.gate_phase_ready(record, "spec"))
        record["highest_phase_reached"] = "spec"
        self.assertFalse(run_multi_case.gate_phase_ready(record, "story"))
        self.assertTrue(run_multi_case.gate_phase_ready(record, "spec"))
        record["highest_phase_reached"] = "plan"
        self.assertTrue(run_multi_case.gate_phase_ready(record, "spec"))
        # 空字符串 = 未声明前提，一律放行
        self.assertTrue(run_multi_case.gate_phase_ready(record, ""))

    def test_poll_uses_story_and_spec_cadences(self) -> None:
        record = self.record("case-gamma-fixture", "AR-GAMMA", "running")
        record.update({"cursor": 0, "model_cursor": 0, "last_phase": "story"})
        suite = self.suite(record)
        payload = {"run": {"status": "running", "last_phase": "story"}}
        with mock.patch.object(run_multi_case, "invoke_case",
                               return_value=(0, payload, "", "")) as invoke:
            result = run_multi_case.poll_one(record, 120, 1000, suite)
        self.assertEqual(15, result["observation_cadence_sec"])
        self.assertIn("15", invoke.call_args.args)
        record["last_phase"] = "plan"
        record["story_done_at"] = "2026-08-22T00:00:00+08:00"
        record["closure"] = AT_PLAN
        suite["automation_stability"] = {
            "required_confirmations": 2, "consecutive_confirmations": 2,
            "ready_at": "2026-08-22T00:00:30+08:00",
        }
        payload["run"]["last_phase"] = "plan"
        with mock.patch.object(run_multi_case, "invoke_case",
                               return_value=(0, payload, "", "")):
            result = run_multi_case.poll_one(record, 15, 1000, suite)
        self.assertEqual(120, result["observation_cadence_sec"])

    def test_mixed_story_and_spec_suite_stays_on_fifteen_seconds(self) -> None:
        story = self.record("case-alpha-fixture", "AR-ALPHA", "running")
        story["last_phase"] = "story"
        spec = self.record("case-beta-fixture", "ISSUE-BETA", "running")
        spec["last_phase"] = "plan"
        spec["story_done_at"] = "2026-08-22T00:00:00+08:00"
        suite = self.suite(story, spec)
        suite["automation_stability"] = {"ready_at": None}
        self.assertFalse(run_multi_case.suite_automation_ready(suite))
        story["last_phase"] = "plan"
        story["story_done_at"] = "2026-08-22T00:00:00+08:00"
        self.assertFalse(run_multi_case.suite_automation_ready(suite))

    def test_two_complete_spec_rounds_are_required_and_regression_resets(self) -> None:
        first = self.record("case-alpha-fixture", "AR-ALPHA", "running")
        second = self.record("case-beta-fixture", "ISSUE-BETA", "running")
        for record in (first, second):
            record.update({"last_phase": "plan", "story_done_at": "entered"})
        suite = self.suite(first, second)
        suite["automation_stability"] = {
            "required_confirmations": 2, "consecutive_confirmations": 0,
            "last_confirmation_at": None, "ready_at": None, "cases": {},
        }
        results = [
            {"case": first["case"], "returncode": 0, "status": "running"},
            {"case": second["case"], "returncode": 0, "status": "running"},
        ]
        with mock.patch.object(run_multi_case.time, "time", return_value=100.0):
            run_multi_case.update_automation_stability(suite, results)
        self.assertEqual(1, suite["automation_stability"]["consecutive_confirmations"])
        self.assertFalse(run_multi_case.suite_automation_ready(suite))
        with mock.patch.object(run_multi_case.time, "time", return_value=116.0):
            run_multi_case.update_automation_stability(suite, results)
        self.assertTrue(run_multi_case.suite_automation_ready(suite))
        second["status"] = "awaiting_reply"
        run_multi_case.update_automation_stability(suite, results)
        self.assertEqual(0, suite["automation_stability"]["consecutive_confirmations"])
        self.assertFalse(run_multi_case.suite_automation_ready(suite))

    def test_control_payload_is_dynamic_and_has_only_protocol_actions(self) -> None:
        records = [self.record(f"case-{index}", f"feature-{index}", "running")
                   for index in range(1, 4)]
        suite = self.suite(*records)
        suite.update({"suite_id": "dynamic", "status": "running",
                      "automation_stability": {"required_confirmations": 2,
                                               "consecutive_confirmations": 0}})
        payload = run_multi_case.control_payload(suite)
        self.assertEqual(len(records), payload["selected_case_count"])
        self.assertEqual([record["case"] for record in records],
                         [case["case"] for case in payload["cases"]])
        self.assertIn(payload["next_action"], {
            "poll_after_interval", "reply_then_poll", "finalize",
        })
        self.assertEqual(15, payload["next_interval_sec"])
        self.assertFalse(payload["progress_changed"])
        self.assertEqual([], payload["changes"])

    def test_adaptive_request_requires_reply_then_poll(self) -> None:
        record = self.record("case-x", "feature-x", "awaiting_reply")
        record.update({"interaction_state": "adaptive_reply_required",
                       "last_adaptive_request": {"turn": 2, "kind": "question",
                                                 "prompt": "choose scope"}})
        suite = self.suite(record)
        suite.update({"suite_id": "adaptive", "status": "running"})
        payload = run_multi_case.control_payload(suite)
        self.assertEqual("reply_then_poll", payload["next_action"])
        self.assertEqual("choose scope",
                         payload["adaptive_reply_requests"][0]["prompt"])
        self.assertEqual(15, payload["next_interval_sec"])

    def test_ready_suite_switches_same_heartbeat_to_120_seconds(self) -> None:
        record = self.record("case-x", "feature-x", "running")
        record.update({"last_phase": "plan", "story_done_at": "entered"})
        suite = self.suite(record)
        suite.update({"suite_id": "ready", "status": "running",
                      "automation_stability": {
                          "required_confirmations": 2,
                          "consecutive_confirmations": 2,
                          "ready_at": "ready",
                      }})
        payload = run_multi_case.control_payload(suite)
        self.assertEqual("poll_after_interval", payload["next_action"])
        self.assertEqual(120, payload["next_interval_sec"])

    def test_terminal_suite_requests_finalize_and_no_next_interval(self) -> None:
        record = self.record("case-x", "feature-x", "finished")
        suite = self.suite(record)
        suite.update({"suite_id": "done", "status": "finished"})
        payload = run_multi_case.control_payload(suite)
        self.assertTrue(payload["suite_terminal"])
        self.assertEqual("finalize", payload["next_action"])
        self.assertIsNone(payload["next_interval_sec"])

    def test_progress_changes_cover_dynamic_case_fields_and_interactions(self) -> None:
        record = self.record("arbitrary-case", "feature-x", "running")
        record.update({"last_phase": "story", "interaction_state": "waiting",
                       "last_reply_status": None, "last_error": None})
        suite = self.suite(record)
        before = run_multi_case.progress_snapshot(suite)
        record.update({"last_phase": "plan", "story_done_at": "entered",
                       "interaction_state": "complete",
                       "last_reply_status": "accepted"})
        changes = run_multi_case.progress_changes(before, suite, [{
            "name": "adaptive_reply_required", "case": "arbitrary-case"}])
        self.assertEqual("case_progress", changes[0]["kind"])
        self.assertIn("last_phase", changes[0]["fields"])
        self.assertEqual("interaction", changes[1]["kind"])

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

    def test_zero_wait_poll_does_not_add_cli_sleep(self) -> None:
        record = self.record("case-x", "feature-x", "running")
        record.update({"cursor": 0, "model_cursor": 0, "last_phase": "story"})
        suite = self.suite(record)
        payload = {"run": {"status": "running", "last_phase": "story"}}
        with mock.patch.object(run_multi_case, "invoke_case",
                               return_value=(0, payload, "", "")) as invoke:
            run_multi_case.poll_one(record, 0, 1000, suite)
        args = invoke.call_args.args
        self.assertEqual("0", args[args.index("--wait-sec") + 1])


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

    def test_a_long_question_is_given_whole(self) -> None:
        self.record["last_awaiting"]["prompt"] = "长" * 3000
        got = self.request()
        self.assertEqual(3000, len(got["model_prompt"]))
        self.assertEqual((1200, True), (len(got["question"]), got["question_truncated"]))
        self.assertEqual(("run-1", 4), (got["run_id"], got["turn"]))

    def test_same_phase_steps_are_only_candidates(self) -> None:
        flow_dir = Path(self._tmp.name) / "doc" / "features" / "AR-1" / "AR"
        flow_dir.mkdir(parents=True)
        (flow_dir / "story-flow.json").write_text(json.dumps({"archived": False}), encoding="utf-8")
        self.record["workspace"] = self._tmp.name
        self.record["interaction_script"].append(
            {"id": "review", "text": "评审意见", "expected_turn": 4, "expected_kind": "story_gate",
             "expected_phase": "archived", "deliver": []})
        got = self.request()
        self.assertEqual([("scope", True), ("priority", True)], [(c["id"], c["phase_ready"]) for c in got["candidate_steps"]])
        self.assertEqual({"id", "text", "deliver", "expected_kind", "expected_phase", "phase_ready", "segment"},
                         set(got["candidate_steps"][0]))
        self.assertEqual(("scope", "候选，需按完整问题核立场"), (got["planned_step_id"], got["plan_note"]))
        self.assertEqual("adaptive_reply_required", self.record["interaction_state"])
        self.assertEqual(0, self.record["interaction_index"])

        # 当前阶段未知且前提（已归档）不成立时：只列 phase_ready=False 候选、不代发、指针不动
        self.record.update({"current_phase": None, "highest_phase_reached": "spec",
                            "interaction_script": [self.record["interaction_script"][-1]]})
        with mock.patch.object(run_multi_case, "invoke_case",
                               side_effect=AssertionError("装置替宿主发了回复")):
            unready = self.request()
        self.assertEqual([("review", False)], [(c["id"], c["phase_ready"]) for c in unready["candidate_steps"]])
        self.assertEqual("候选，需按完整问题核立场", unready["plan_note"])
        self.assertEqual(0, self.record["interaction_index"])

    def test_one_reply_covers_two_steps_and_keeps_the_unasked_one(self) -> None:
        code, _ = self.reply()
        self.assertEqual(0, code)
        self.assertEqual((["scope", "priority"], 2), (self.record["answered_steps"], self.record["interaction_index"]))
        args = self.sent[0]
        self.assertEqual(("run-1", "4"), (args[args.index("--run-id") + 1], args[args.index("--turn") + 1]))
        seen = self.observations()[-1]
        self.assertEqual(("run-1", "4", ["priority", "scope"], "accepted"),
                         (seen["run_id"], seen["turn"], seen["covered_steps"], seen["result"]))
        self.record["last_awaiting"] = {"turn": 5, "kind": "story_gate", "prompt": "再确认一次范围？"}
        self.assertEqual(0, self.reply("还是不拆单。", ("scope",), turn="5")[0])
        self.assertEqual(["scope", "priority"], self.record["answered_steps"], "再次确认同一立场重复计入了")

    def test_bad_input_and_stale_targets_fail_before_sending(self) -> None:
        cases = {"重复 step": dict(steps=("scope", "scope")), "未知 step": dict(steps=("nope",)),
                 "planned 不带 step": dict(steps=()), "answered 带 step": dict(kind="answered"),
                 "阶段不成立": dict(steps=("later",)), "旧 turn": dict(turn="3"), "别的 run": dict(run="run-0")}
        for label, kw in cases.items():
            with self.subTest(case=label):
                code, out = self.reply(**kw)
                self.assertEqual((1, False), (code, out["ok"]))
        self.assertEqual([], self.sent, "预检失败仍发了")
        self.assertEqual([], self.record["answered_steps"])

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

    def test_an_old_reply_never_lands_on_the_next_question(self) -> None:
        self.record["last_awaiting"] = {"turn": 5, "kind": "story_gate", "prompt": "下一问"}
        code, out = self.reply(turn="4")
        self.assertEqual(1, code)
        self.assertIn("不是当前在等的那一问", out["error"])
        self.assertEqual([], self.sent)

    def test_a_failed_or_unknown_send_consumes_nothing(self) -> None:
        self.answer = (1, {"ok": False, "error": "目标已换"}, "", "")
        self.assertEqual(1, self.reply()[0])
        self.answer = (1, None, "", "崩了")
        code, out = self.reply()
        self.assertEqual(("unknown", 1), (out["result"], code))
        self.assertIn("不自动重发", out["note"])
        self.assertEqual([], self.record["answered_steps"])
        self.assertEqual(["refused", "unknown"], [o["result"] for o in self.observations()])

    def test_a_neutral_reply_without_a_plan_goes_through(self) -> None:
        self.record["interaction_script"] = []
        self.assertEqual(0, self.reply("继续。", (), "neutral")[0])
        self.assertEqual(([], 0), (self.record["answered_steps"], self.record["interaction_index"]))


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

    def test_orphan_is_deleted_only_after_process_inventory_is_clear(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-orphan-"))
        original_out = run_multi_case.OUT_ROOT
        original_gettempdir = tempfile.gettempdir
        try:
            output_root = root / "output/story"
            new_output = output_root / "story-suite-new"
            orphan = root / "temp/sw-story/story-suite-orphan"
            new_output.mkdir(parents=True)
            orphan.mkdir(parents=True)
            run_multi_case.OUT_ROOT = output_root
            tempfile.gettempdir = lambda: str(root / "temp")
            with mock.patch.object(run_multi_case, "_process_inventory",
                                   return_value=(True, [], None)):
                run_multi_case.cleanup_previous_test_runs(new_output, "story-suite-new")
            self.assertFalse(orphan.exists())
        finally:
            run_multi_case.OUT_ROOT = original_out
            tempfile.gettempdir = original_gettempdir
            shutil.rmtree(root, ignore_errors=True)

    def test_cleanup_failure_is_warning_and_does_not_block_start(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-cleanup-warning-"))
        original_out = run_multi_case.OUT_ROOT
        original_gettempdir = tempfile.gettempdir
        try:
            output_root = root / "output/story"
            old_output = output_root / "story-suite-old"
            new_output = output_root / "story-suite-new"
            old_workspace = root / "temp/sw-story/story-suite-old"
            old_output.mkdir(parents=True)
            new_output.mkdir(parents=True)
            old_workspace.mkdir(parents=True)
            run_multi_case.write_json(old_output / "suite.json", {
                "suite_id": "story-suite-old", "status": "finished",
                "case_states": {},
            })
            run_multi_case.OUT_ROOT = output_root
            tempfile.gettempdir = lambda: str(root / "temp")
            with mock.patch.object(run_multi_case, "_process_inventory",
                                   return_value=(True, [], None)), \
                    mock.patch.object(
                        run_multi_case, "_remove_tree_with_recovery",
                        return_value={"removed": False, "error": "OSError: residual snapshot",
                                      "remaining": ["a/b"],
                                      "attempts": [{"attempt": 1, "status": "retry",
                                                    "error": "OSError: residual snapshot"}]}):
                report = run_multi_case.cleanup_previous_test_runs(
                    new_output, "story-suite-new")
            self.assertEqual("completed_with_warnings", report["status"])
            self.assertEqual(1, len(report["warnings"]))
            kept = report["targets"][0]["deletion_attempts"][0]
            self.assertEqual((False, ["a/b"], 1), (kept["removed"], kept["remaining"], len(kept["attempts"])),
                             "失败时的尝试记录没进清理报告")
            self.assertTrue(old_workspace.exists())
            self.assertTrue(new_output.exists())
        finally:
            run_multi_case.OUT_ROOT = original_out
            tempfile.gettempdir = original_gettempdir
            shutil.rmtree(root, ignore_errors=True)

    def test_status_lists_each_turn_with_its_runtime_record(self) -> None:
        """status 的运行视图从已有记录派生：回合来自 cli_run_started，会话与状态来自 run.json；缺的如实标。"""
        root = Path(tempfile.mkdtemp(prefix="story-run-view-"))
        self.addCleanup(shutil.rmtree, root, True)
        run_dir = root / "run-1"
        (run_dir / "cli-runtime" / "r1").mkdir(parents=True)
        (run_dir / "live.jsonl").write_text(
            '{"seq": 1, "type": "cli_run_started", "cli_run_id": "r1", "turn": 1}\n'
            '{"seq": 2, "type": "text"}\n'
            '{"seq": 3, "type": "cli_run_started", "cli_run_id": "r2", "turn": 2}\n', encoding="utf-8")
        run_multi_case.write_json(run_dir / "cli-runtime" / "r1" / "run.json",
                                  {"session_id": "s-1", "status": "succeeded"})
        with mock.patch.object(run_multi_case, "run_pointer_state",
                               return_value={"run_dir": str(run_dir), "cli_run_id": "r2"}):
            view = run_multi_case.run_view({"case": "c", "run_id": "run-1"})
        self.assertEqual([(1, "r1", "succeeded", "s-1"), (2, "r2", "runtime_record_missing", None)],
                         [(r["turn"], r["runtime_id"], r["status"], r.get("session_id")) for r in view["cli_runs"]])
        self.assertEqual((str(run_dir), "r2"), (view["run_dir"], view["cli_run_id"]))

    def test_the_default_suite_name_is_dated_and_suffixed_on_collision(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-suite-name-"))
        self.addCleanup(shutil.rmtree, root, True)
        at = datetime(2026, 10, 20, 9, 17, 31)
        with mock.patch.object(run_multi_case, "SUITES_ROOT", root):
            first = run_multi_case.default_suite_id(at)
            (root / first).mkdir()
            (root / first / "suite.json").write_bytes(b'{"keep":1}')
            second = run_multi_case.default_suite_id(at)
            (root / second).mkdir()
            third = run_multi_case.default_suite_id(at)
        self.assertEqual(("story-suite-20261020-091731", "story-suite-20261020-091731-01",
                          "story-suite-20261020-091731-02"), (first, second, third))
        self.assertEqual(b'{"keep":1}', (root / first / "suite.json").read_bytes())

    def test_a_failed_delete_returns_every_attempt_instead_of_raising(self) -> None:
        """删不掉时不抛异常带走记录：每次尝试与剩余路径都回给调用方，removed 以目录确实不在为准。"""
        root = Path(tempfile.mkdtemp(prefix="story-rm-"))
        self.addCleanup(shutil.rmtree, root, True)
        (root / "tree" / "sub").mkdir(parents=True)
        (root / "tree" / "sub" / "f.txt").write_text("x", encoding="utf-8")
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

    def test_a_long_tree_is_really_deleted(self) -> None:
        """355 字符级的深树：普通路径删到叶子报「目录不是空的」，走长路径前缀后确实删掉。"""
        root = Path(tempfile.mkdtemp(prefix="story-rm-long-"))
        self.addCleanup(shutil.rmtree, run_multi_case._long(root), True)
        tree, _ = self._deep_tree(root)
        with mock.patch.object(run_multi_case, "_process_inventory", return_value=(True, [], None)):
            out = run_multi_case._remove_tree_with_recovery(tree)
        self.assertEqual((True, None), (out["removed"], out["error"]), out)
        self.assertFalse(run_multi_case._long(tree).exists())

    def test_read_only_and_busy_files_and_retry_after_release(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-rm-busy-"))
        self.addCleanup(shutil.rmtree, run_multi_case._long(root), True)
        tree, leaf = self._deep_tree(root)
        locked = run_multi_case._long(leaf) / "f.txt"
        os.chmod(locked, 0o400)
        if os.name == "nt":
            handle = open(locked, "rb")  # noqa: SIM115 —— Windows 上打开着的文件删不掉，模拟被占用
            with mock.patch.object(run_multi_case, "_process_inventory", return_value=(True, [], None)), \
                    mock.patch.object(run_multi_case.time, "sleep"):
                busy = run_multi_case._remove_tree_with_recovery(tree, attempts=2)
            self.assertFalse(busy["removed"])
            self.assertEqual(["retry", "retry"], [a["status"] for a in busy["attempts"]])
            self.assertTrue(busy["remaining"], "残留路径没留下")
            handle.close()
        with mock.patch.object(run_multi_case, "_process_inventory", return_value=(True, [], None)):
            done = run_multi_case._remove_tree_with_recovery(tree)
        self.assertEqual((True, None), (done["removed"], done["error"]), "只读件或半删后的重试没删干净")

    def test_a_link_inside_the_tree_does_not_reach_its_target(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-rm-link-"))
        self.addCleanup(shutil.rmtree, root, True)
        outside = root / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep", encoding="utf-8")
        tree = root / "tree"
        tree.mkdir()
        if os.name == "nt":
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(tree / "link"), str(outside)],
                                  capture_output=True, text=True)
            if made.returncode:
                self.skipTest(f"建不了目录联接：{made.stderr}")
        else:
            (tree / "link").symlink_to(outside, target_is_directory=True)
        with mock.patch.object(run_multi_case, "_process_inventory", return_value=(True, [], None)):
            out = run_multi_case._remove_tree_with_recovery(tree)
        self.assertTrue(out["removed"], out)
        self.assertEqual("keep", (outside / "keep.txt").read_text(encoding="utf-8"), "删树时穿过链接删了外部目录")

    def test_an_unreadable_process_list_blocks_the_delete(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-rm-inv-"))
        self.addCleanup(shutil.rmtree, root, True)
        (root / "tree").mkdir()
        with mock.patch.object(run_multi_case, "_process_inventory", return_value=(False, [], "枚举失败")):
            out = run_multi_case._remove_tree_with_recovery(root / "tree")
        self.assertEqual((False, "blocked_process_recheck"), (out["removed"], out["attempts"][0]["status"]))
        self.assertTrue((root / "tree").exists())

    def test_one_failed_target_does_not_stop_the_others(self) -> None:
        """一处删除失败留证、记 warning，其它可删的旧现场照删，新 suite 的起跑不被拦。"""
        root = Path(tempfile.mkdtemp(prefix="story-cleanup-mixed-"))
        self.addCleanup(shutil.rmtree, root, True)
        output_root, sw = root / "output/story", root / "temp/sw-story"
        (output_root / "story-suite-new").mkdir(parents=True)
        for name in ("story-suite-old1", "story-suite-old2"):
            (sw / name).mkdir(parents=True)
        real = run_multi_case._remove_tree_with_recovery

        def remove(path: Path, **kw):
            if "old1" in str(path):
                return {"removed": False, "error": "OSError: 注入的删除失败", "remaining": ["x"],
                        "attempts": [{"attempt": 1, "status": "retry", "error": "OSError: 注入的删除失败"}]}
            return real(path, **kw)
        with mock.patch.object(run_multi_case, "OUT_ROOT", output_root), \
                mock.patch.object(tempfile, "gettempdir", return_value=str(root / "temp")), \
                mock.patch.object(run_multi_case, "_process_inventory", return_value=(True, [], None)), \
                mock.patch.object(run_multi_case, "_remove_tree_with_recovery", side_effect=remove):
            report = run_multi_case.cleanup_previous_test_runs(output_root / "story-suite-new", "story-suite-new")
        self.assertEqual("completed_with_warnings", report["status"])
        self.assertTrue((sw / "story-suite-old1").exists(), "删除失败的现场被当成清掉了")
        self.assertFalse((sw / "story-suite-old2").exists(), "一处失败拦住了其它可删的旧现场")
        self.assertEqual(1, len(report["warnings"]))
        self.assertIn("old1", report["warnings"][0])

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

    def test_the_known_cli_is_seeded_as_the_active_adapter(self) -> None:
        """已选 CLI 映射或同名命中已物化 adapter：走 Framework 的 --select-adapter，只对这个隔离工程，结果进起跑记录。"""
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

    def test_an_unmatched_cli_is_a_gap_not_a_guess(self) -> None:
        suite, case, _ = self._seed_workspace(["generic", "cursor"])
        with mock.patch.object(run_multi_case.subprocess, "run") as run:
            seed = run_multi_case.seed_agent_adapter(suite, case, "agent")
        run.assert_not_called()
        self.assertEqual(("unmapped", None), (seed["status"], seed["adapter"]))

    def test_a_refused_selection_is_recorded_as_failed(self) -> None:
        suite, case, _ = self._seed_workspace(["deepseek-harness"])
        refused = subprocess.CompletedProcess([], 1, stdout='{"ok": false, "code": "needs_adapter_choice"}', stderr="坏了")
        with mock.patch.object(run_multi_case.subprocess, "run", return_value=refused):
            seed = run_multi_case.seed_agent_adapter(suite, case, "dsh")
        self.assertEqual(("failed", "needs_adapter_choice"), (seed["status"], seed["code"]))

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

    def test_native_sessions_are_copied_by_their_recorded_id(self) -> None:
        suite, record, run_dir, home = self._native_fixture()
        out = self._capture(suite, record, run_dir, home)
        self.assertEqual("captured", out["status"], out)
        session = out["sessions"][0]
        self.assertEqual((True, 2, None), (session["header_matches"], session["lines"], session["error"]))
        self.assertEqual([("c1", True)], [(c["child_id"], c["parent_matches"]) for c in session["children"]])
        copy = run_dir / "native-sessions" / "session-p1" / "session.v4.jsonl.zstd"
        self.assertEqual((home / "sessions" / "--ws--" / "session-p1" / "session.v4.jsonl.zstd").read_bytes(), copy.read_bytes())
        self.assertTrue((run_dir / "native-sessions" / "manifest.json").is_file())

    def test_missing_ambiguous_or_foreign_sessions_are_reported_not_guessed(self) -> None:
        suite, record, run_dir, home = self._native_fixture()
        shutil.copytree(home / "sessions" / "--ws--" / "c1", home / "sessions" / "--other--" / "c1")
        out = self._capture(suite, record, run_dir, home)
        self.assertEqual("incomplete", out["status"])
        self.assertEqual([("c1", "候选 2 个")], [(x["session_id"], x["reason"]) for x in out["not_captured"]])
        out = self._capture(suite, dict(record, workspace=str(home)), run_dir, home)
        self.assertFalse(out["sessions"][0]["header_matches"], "别的工程的会话被当成本 run 的")
        shutil.rmtree(home / "sessions" / "--ws--" / "session-p1")
        out = self._capture(suite, record, run_dir, home)
        self.assertEqual([("session-p1", "候选 0 个")], [(x["session_id"], x["reason"]) for x in out["not_captured"]])

    def test_a_child_copied_past_the_old_path_limit_is_still_taken(self) -> None:
        """子会话落在 native-sessions/<父>/children/<子>/ 下，正式 suite 目录里这条路径常过 260 字符：照样取得。"""
        suite, record, run_dir, home = self._native_fixture()
        # 运行目录本身约 205 字符（与正式 suite 同量级），只有子会话那一级越过 260
        deep = run_dir.parent / ("x" * max(1, 205 - len(str(run_dir.parent)) - 1))
        shutil.copytree(run_dir, deep)
        self.addCleanup(shutil.rmtree, run_multi_case._long(deep), True)
        out = self._capture(suite, record, deep, home)
        copied = out["sessions"][0]["children"][0]
        self.assertGreater(len(copied["copy"]), 260, "夹具没有越过老上限")
        self.assertEqual(("captured", []), (out["status"], out["not_captured"]), out)
        self.assertEqual((home / "sessions" / "--ws--" / "c1" / "session.v4.jsonl.zstd").read_bytes(),
                         run_multi_case._long(Path(copied["copy"])).read_bytes())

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

    def test_a_foreign_parent_brings_no_children_and_a_failed_copy_keeps_the_rest(self) -> None:
        suite, record, run_dir, home = self._native_fixture()
        out = self._capture(suite, dict(record, workspace=str(home)), run_dir, home)
        session = out["sessions"][0]
        self.assertEqual(("incomplete", []), (out["status"], session["children"]), "别的工程的 catalog 被当成本 run 的子级来源")
        self.assertTrue((run_dir / "native-sessions" / "session-p1" / "session.v4.jsonl.zstd").is_file())

        suite, record, run_dir, home = self._native_fixture()
        real = run_multi_case._copy_session

        def copy(source: Path, destination: Path) -> dict:
            if source.parent.name == "c1":
                raise PermissionError("被占用（注入）")
            return real(source, destination)

        with mock.patch.object(run_multi_case, "_copy_session", copy):
            out = self._capture(suite, record, run_dir, home)
        self.assertEqual("incomplete", out["status"])
        self.assertEqual(["c1"], [x["session_id"] for x in out["not_captured"]])
        self.assertIn("复制失败", out["not_captured"][0]["reason"])
        self.assertEqual(([], True), (out["sessions"][0]["problems"], out["sessions"][0]["header_matches"]),
                         "子会话复制失败连累了已取得的父会话")

    def test_active_historical_suite_blocks_cleanup_before_delete(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-active-"))
        original_out = run_multi_case.OUT_ROOT
        original_gettempdir = tempfile.gettempdir
        try:
            output_root = root / "output/story"
            old_output = output_root / "story-suite-active"
            new_output = output_root / "story-suite-new"
            active_workspace = root / "temp/sw-story/story-suite-active"
            old_output.mkdir(parents=True)
            new_output.mkdir(parents=True)
            active_workspace.mkdir(parents=True)
            run_multi_case.write_json(old_output / "suite.json", {
                "suite_id": "story-suite-active", "status": "running",
                "case_states": {},
            })
            run_multi_case.OUT_ROOT = output_root
            tempfile.gettempdir = lambda: str(root / "temp")
            with mock.patch.object(run_multi_case, "_process_inventory",
                                   return_value=(True, [], None)):
                with self.assertRaises(SystemExit):
                    run_multi_case.cleanup_previous_test_runs(
                        new_output, "story-suite-new")
            self.assertTrue(active_workspace.exists())
        finally:
            run_multi_case.OUT_ROOT = original_out
            tempfile.gettempdir = original_gettempdir
            shutil.rmtree(root, ignore_errors=True)

    def test_terminal_case_pid_reuse_does_not_block_cleanup(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-terminal-reuse-"))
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
                "case_states": {
                    "case-a": {"worker_pid": 999999, "status": "finished",
                               "started_at": time.time() - 86400},
                },
            })
            run_multi_case.OUT_ROOT = output_root
            tempfile.gettempdir = lambda: str(temp_root)
            with mock.patch.object(run_multi_case, "_pid_alive",
                                   return_value=True), \
                    mock.patch.object(run_multi_case, "_process_inventory",
                                      return_value=(True, [], None)):
                report = run_multi_case.cleanup_previous_test_runs(
                    new_output, "story-suite-new")
            self.assertEqual("completed", report["status"])
            self.assertFalse(old_workspace.exists())
            self.assertTrue(new_output.exists())
        finally:
            run_multi_case.OUT_ROOT = original_out
            tempfile.gettempdir = original_gettempdir
            shutil.rmtree(root, ignore_errors=True)

    def test_non_terminal_case_alive_pid_still_blocks_cleanup(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-nonterminal-live-"))
        original_out = run_multi_case.OUT_ROOT
        original_gettempdir = tempfile.gettempdir
        try:
            output_root = root / "output/story"
            old_output = output_root / "story-suite-old"
            new_output = output_root / "story-suite-new"
            live_workspace = root / "temp/sw-story/story-suite-old"
            old_output.mkdir(parents=True)
            new_output.mkdir(parents=True)
            live_workspace.mkdir(parents=True)
            run_multi_case.write_json(old_output / "suite.json", {
                "suite_id": "story-suite-old", "status": "finished",
                "case_states": {
                    "case-a": {"worker_pid": 999999, "status": "running",
                               "started_at": time.time() - 60},
                },
            })
            run_multi_case.OUT_ROOT = output_root
            tempfile.gettempdir = lambda: str(root / "temp")
            with mock.patch.object(run_multi_case, "_pid_alive",
                                   return_value=True), \
                    mock.patch.object(run_multi_case, "_process_inventory",
                                      return_value=(True, [], None)):
                with self.assertRaises(SystemExit):
                    run_multi_case.cleanup_previous_test_runs(
                        new_output, "story-suite-new")
            self.assertTrue(live_workspace.exists())
        finally:
            run_multi_case.OUT_ROOT = original_out
            tempfile.gettempdir = original_gettempdir
            shutil.rmtree(root, ignore_errors=True)

    def test_unexpired_orphan_lease_blocks_cleanup(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-lease-"))
        original_out = run_multi_case.OUT_ROOT
        original_gettempdir = tempfile.gettempdir
        try:
            output_root = root / "output/story"
            orphan_output = output_root / "story-suite-orphan"
            new_output = output_root / "story-suite-new"
            state_path = orphan_output / "cases/case/run/state.json"
            orphan_workspace = root / "temp/sw-story/story-suite-orphan"
            state_path.parent.mkdir(parents=True)
            new_output.mkdir(parents=True)
            orphan_workspace.mkdir(parents=True)
            run_multi_case.write_json(state_path, {
                "status": "running", "pid": 999999,
                "lease_expires_epoch": time.time() + 600,
            })
            run_multi_case.OUT_ROOT = output_root
            tempfile.gettempdir = lambda: str(root / "temp")
            with mock.patch.object(run_multi_case, "_pid_alive", return_value=False), \
                    mock.patch.object(run_multi_case, "_process_inventory",
                                      return_value=(True, [], None)):
                with self.assertRaises(SystemExit):
                    run_multi_case.cleanup_previous_test_runs(
                        new_output, "story-suite-new")
            self.assertTrue(orphan_workspace.exists())
        finally:
            run_multi_case.OUT_ROOT = original_out
            tempfile.gettempdir = original_gettempdir
            shutil.rmtree(root, ignore_errors=True)

    def test_finalize_cleanup_is_disabled(self) -> None:
        with self.assertRaises(SystemExit) as caught:
                run_multi_case.command_finalize("unused", False, True)
        self.assertIn("下一轮 suite 起跑时清理", str(caught.exception))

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

    def test_a_maintenance_directory_in_demo_stops_the_assembly(self) -> None:
        for name in sorted(run_multi_case.MAINTENANCE_TOP_LEVEL):
            with self.subTest(name):
                root = Path(tempfile.mkdtemp(prefix="story-multi-drift-"))
                self.addCleanup(shutil.rmtree, root, True)
                demo = self.fake_demo(root)
                (demo / name).mkdir()
                suite_id = f"drift-test-{os.getpid()}-{name.strip('.')}"
                with self.assertRaises(SystemExit) as caught:
                    self.build_template(demo, suite_id)
                self.assertIn("维护目录", str(caught.exception))
                self.assertFalse((Path(tempfile.gettempdir()) / "sw-story" / suite_id).exists(),
                                 "结构漂移时还是建了 template")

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

    def test_features_left_in_demo_stop_the_assembly(self) -> None:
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

    def test_a_template_whose_install_fails_is_not_used(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-multi-install-"))
        self.addCleanup(shutil.rmtree, root, True)
        demo = self.fake_demo(root)
        # 制造 demo 侧旧布局残留并提交：install_dev_source 必须直接拒绝并中止装配
        (demo / "doc" / "extensions" / "base").mkdir(parents=True, exist_ok=True)
        (demo / "doc" / "extensions" / "base" / "legacy.txt").write_text("old", encoding="utf-8")
        for cmd in (["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "legacy drift"]):
            subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
        with self.assertRaises(SystemExit) as caught:
            self.build_template(demo, f"install-fail-{os.getpid()}")
        self.assertIn("拒绝旧布局", str(caught.exception))

    def test_failed_terminal_case_promotes_document_and_source_with_labels(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="story-promotion-"))
        original_repo = run_multi_case.DEMO_ROOT
        original_features = run_multi_case.FEATURES_ROOT
        try:
            host = root / "host"
            workspace = root / "workspace"
            bundle = root / "bundle"
            host.mkdir()
            (workspace / "doc/features/AR-X").mkdir(parents=True)
            (workspace / "01-Product").mkdir(parents=True)
            (workspace / "doc/features/AR-X/story.md").write_text(
                "failed evidence", encoding="utf-8")
            baseline = run_multi_case.snapshot_workspace_sources(workspace)
            (workspace / "01-Product/new.txt").write_text("source", encoding="utf-8")
            baseline_path = bundle / "cases/case-x/workspace-baseline.json"
            baseline_path.parent.mkdir(parents=True)
            run_multi_case.write_json(baseline_path, baseline)
            run_multi_case.DEMO_ROOT = host
            run_multi_case.FEATURES_ROOT = root / "maintenance/doc/features"
            suite = {
                "bundle_root": str(bundle),
                "main_source_baseline": run_multi_case.snapshot_workspace_sources(host),
            }
            record = {
                "case": "case-x", "feature": "AR-X", "workspace": str(workspace),
                "workspace_baseline": str(baseline_path), "status": "cli_failed",
                "execution_status": "failed",
            }
            result = run_multi_case.promote_case_workspace(suite, record)
            self.assertEqual("promoted", result["status"])
            self.assertEqual("cli_failed", result["case_status"])
            self.assertTrue((root / "maintenance/doc/features/AR-X/story.md").is_file())
            self.assertFalse((host / "doc/features").exists(), "需求产物回流进了 demo")
            # S10 源码回灌保护：失败/非 coding/无授权原件的运行禁止触碰 demo 源码，但保留 source-diff 与阻断说明
            self.assertFalse((host / "01-Product/new.txt").is_file(), "失败运行不得回灌源码到 demo")
            self.assertTrue((bundle / "cases/case-x/source-diff/files/01-Product/new.txt").is_file())
            self.assertTrue(str((result.get("source_promotion") or {}).get("status") or "").startswith("blocked_"))
        finally:
            run_multi_case.DEMO_ROOT = original_repo
            run_multi_case.FEATURES_ROOT = original_features
            shutil.rmtree(root, ignore_errors=True)

    def test_the_terminal_document_comes_from_the_fixed_artifact_with_its_dependencies(self) -> None:
        """终态回流取本 run 固定的 artifact 与同一窗口的依赖清单，不取后来的工作区；没有固定终态才退回工作区并标 incomplete。"""
        root = Path(tempfile.mkdtemp(prefix="story-promotion-fixed-"))
        self.addCleanup(shutil.rmtree, root, True)
        for name in ("DEMO_ROOT", "FEATURES_ROOT"):
            self.addCleanup(setattr, run_multi_case, name, getattr(run_multi_case, name))
        workspace, run_dir = root / "workspace", root / "run"
        (workspace / "doc/features/AR-X").mkdir(parents=True)
        (workspace / "doc/features/AR-X/story.md").write_text("后来工作区里的稿", encoding="utf-8")
        (run_dir / "artifact").mkdir(parents=True)
        (run_dir / "artifact/story.md").write_text("终态固定的稿", encoding="utf-8")
        (run_dir / "artifact.dependencies").mkdir()
        (run_dir / "artifact.dependencies/manifest.json").write_text('{"status": "complete"}\n', encoding="utf-8")
        run_multi_case.DEMO_ROOT = root / "host"
        run_multi_case.DEMO_ROOT.mkdir()
        run_multi_case.FEATURES_ROOT = root / "maintenance/doc/features"
        suite = {"bundle_root": str(root / "bundle"), "main_source_baseline": run_multi_case.snapshot_workspace_sources(run_multi_case.DEMO_ROOT)}
        record = {"case": "case-x", "feature": "AR-X", "workspace": str(workspace), "status": "finished", "run_id": "r1"}
        with mock.patch.object(run_multi_case, "run_pointer_state", return_value={"run_dir": str(run_dir)}):
            result = run_multi_case.promote_case_workspace(suite, record)
        self.assertEqual("终态固定的稿", (root / "maintenance/doc/features/AR-X/story.md").read_text(encoding="utf-8"))
        item = next(p for p in result["promoted"] if p["kind"] == "feature")
        self.assertEqual("complete", item["terminal"]["status"])
        self.assertEqual(hashlib.sha256((run_dir / "artifact.dependencies/manifest.json").read_bytes()).hexdigest(),
                         item["terminal"]["manifest_sha256"])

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

    def test_the_global_usage_is_kept_per_run(self) -> None:
        """全局 usage 不随需求回流：按运行留一份原字节快照；重复幂等，内容变了不覆盖已固定的，缺失如实记。"""
        suite = {"bundle_root": str(self.root / "bundle")}
        workspace = self.workspace_with("ws-usage", "终态")
        record = {"case": "case-u", "run_id": "run-1", "workspace": str(workspace)}
        usage = workspace / "doc" / "usage.json"
        with mock.patch.object(run_multi_case, "run_pointer_state", return_value=None):
            missing = run_multi_case.snapshot_usage(suite, record, "final")
            usage.write_bytes(b'{"schema": 1, "requirements": {}}\n')
            first = run_multi_case.snapshot_usage(suite, record, "initial")
            again = run_multi_case.snapshot_usage(suite, record, "initial")
            usage.write_bytes(b'{"schema": 1, "requirements": {"AR-9": {}}}\n')
            changed = run_multi_case.snapshot_usage(suite, record, "initial")
        target = self.root / "bundle/cases/case-u/run-1/usage/initial/usage.json"
        self.assertEqual("missing", missing["status"])
        self.assertFalse((self.root / "bundle/cases/case-u/run-1/usage/final").exists(), "缺失时造了空记录")
        self.assertEqual(("captured", "already_captured", "conflict"), (first["status"], again["status"], changed["status"]))
        self.assertEqual(b'{"schema": 1, "requirements": {}}\n', target.read_bytes(), "已固定的快照被覆盖")
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), first["sha256"])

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

    def test_the_reserved_archive_name_is_never_written_back(self) -> None:
        """回流根下的 archive 是历史归档：检查点与终态回流都不许写进它。"""
        history = self.features / "archive/Story-Features-20260101-000000/AR0"
        history.mkdir(parents=True)
        (history / "story.md").write_text("历史", encoding="utf-8")

        workspace = self.root / "ws-archive"
        (workspace / "doc/features/archive").mkdir(parents=True)
        (workspace / "doc/features/archive/story.md").write_text("覆盖", encoding="utf-8")
        baseline = self.root / "bundle/cases/case-a/workspace-baseline.json"
        run_multi_case.write_json(baseline, run_multi_case.snapshot_workspace_sources(workspace))
        suite = {"bundle_root": str(self.root / "bundle"),
                 "main_source_baseline": run_multi_case.snapshot_workspace_sources(self.demo)}
        record = {"case": "case-a", "feature": "archive", "workspace": str(workspace),
                  "workspace_baseline": str(baseline), "status": "finished", "execution_status": "finished"}
        result = run_multi_case.promote_case_workspace(suite, record)
        self.assertIn("reserved_archive_name", json.dumps(result, ensure_ascii=False))
        self.assertFalse((self.features / "archive/story.md").exists(), "终态回流写进了归档目录")

        snapshot = self.root / "snapshot/Archive"
        snapshot.mkdir(parents=True)
        suite_id = "suite-reserved"
        bundle = self.root / "suites" / suite_id
        run_multi_case.write_json(bundle / "suite.json", {
            "bundle_root": str(bundle), "events": [],
            "case_states": {"case-a": {"case": "case-a", "feature": "Archive", "status": "awaiting_reply",
                                       "checkpoints": {"initial": {"path": str(snapshot)}}}}})
        with mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                self.assertRaises(SystemExit):
            run_multi_case.command_promote_checkpoint(suite_id, "case-a", "initial")
        self.assertEqual(["Story-Features-20260101-000000"], [p.name for p in (self.features / "archive").iterdir()])


class PidReuseDoesNotBlockCleanup(unittest.TestCase):
    """判进程存活要比身份——只比 pid 号会被系统的号码复用骗到。

    实测（首跑起跑前）：三个几天前的 worker 早已退出，pid 被发给了别的进程
    （37520→conhost、23876→cmd、10456→VSCode 安装程序），于是历史现场清理预检报
    「active state, pid or lease」，新 suite 起不来。那三份 state 的 status 都是终态、
    lease 过期二十万秒以上，只有 pid 那一项把它们判成活的。
    """

    def test_a_live_pid_with_an_ancient_started_at_is_not_the_same_process(self) -> None:
        """同一个活着的 pid，配一条三天前的启动记录 → 那是号码被复用了。"""
        ancient = datetime.fromtimestamp(time.time() - 3 * 86400).strftime("%Y-%m-%d %H:%M:%S")
        self.assertFalse(run_multi_case._pid_alive(os.getpid(), ancient),
                         "创建时间比记录晚三天，仍被当成同一个进程")

    def test_the_same_pid_with_a_fresh_record_is_alive(self) -> None:
        """反面：记录就是刚才写的，那就是它本人，不能误判成死；Windows 探活不走 os.kill。"""
        fresh = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if sys.platform == "win32":
            with mock.patch.object(run_multi_case.os, "kill", side_effect=AssertionError("Windows 探活调了 os.kill")) as kill:
                self.assertTrue(run_multi_case._pid_alive(os.getpid(), fresh))
            kill.assert_not_called()
        else:
            self.assertTrue(run_multi_case._pid_alive(os.getpid(), fresh))

    def test_without_a_record_it_falls_back_to_the_pid(self) -> None:
        """拿不到启动记录时退回只比 pid：**宁可判成活的**。

        误判成活只是拦住清理（有人来看），误判成死会删掉正在跑的现场。
        """
        self.assertTrue(run_multi_case._pid_alive(os.getpid(), None))
        self.assertTrue(run_multi_case._pid_alive(os.getpid(), ""))

    @unittest.skipUnless(sys.platform == "win32", "打不开的进程这一路只在 Windows 上出现")
    def test_a_pid_taken_over_by_a_process_we_cannot_open_is_not_ours(self) -> None:
        """号码被系统进程接手：打不开它，创建时间也读不出来——那就不是我们的 worker。

        实测（本轮起跑前）：两个历史 run 的 pid 被 dwm.exe 之类接手，`OpenProcess` 返回
        ERROR_ACCESS_DENIED，创建时间读不到，于是按「读不出就算活着」退让，
        两处历史现场被永久判成活动的，新 suite 起不来。
        """
        ancient = datetime.fromtimestamp(time.time() - 7 * 86400).strftime("%Y-%m-%d %H:%M:%S")
        self.assertIsNone(run_multi_case._process_create_epoch(4), "系统进程的创建时间本来就读不到")
        self.assertFalse(run_multi_case._pid_alive(4, ancient), "打不开的进程被当成了我们的 worker")
        self.assertFalse(run_multi_case._pid_alive(4, None), "连启动记录都没有时也不该判成我们的")

    def test_state_evidence_stops_calling_a_reused_pid_active(self) -> None:
        """整条预检：一个终态 + lease 过期 + pid 被复用的历史 run，不该判 active。"""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "cases" / "auto-topup" / "20260831-215912-21320-718c965a"
            run_dir.mkdir(parents=True)
            (run_dir / "state.json").write_text(json.dumps({
                "case": "auto-topup",
                "pid": os.getpid(),                       # 活着，但不是当初那个
                "status": "stopped",
                "started_at": datetime.fromtimestamp(
                    time.time() - 3 * 86400).strftime("%Y-%m-%d %H:%M:%S"),
                "lease_expires_epoch": time.time() - 200000,
            }, ensure_ascii=False), encoding="utf-8")
            evidence = run_multi_case._state_evidence(Path(tmp))
            self.assertEqual(1, len(evidence))
            self.assertFalse(evidence[0]["active"],
                             f"pid 复用仍被判成活的：{evidence[0]}")

    def test_a_genuinely_running_worker_is_still_protected(self) -> None:
        """真的在跑的现场不能被删——这是上一条的反面，两条一起才是判据。"""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "cases" / "auto-topup" / "run-live"
            run_dir.mkdir(parents=True)
            (run_dir / "state.json").write_text(json.dumps({
                "case": "auto-topup",
                "pid": os.getpid(),
                "status": "running",
                "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "lease_expires_epoch": time.time() + 600,
            }, ensure_ascii=False), encoding="utf-8")
            evidence = run_multi_case._state_evidence(Path(tmp))
            self.assertTrue(evidence[0]["active"], "正在跑的现场被判成可删")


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

    def test_without_git_the_case_does_not_start(self) -> None:
        with mock.patch.object(run_multi_case.subprocess, "run", side_effect=FileNotFoundError("git")):
            result = run_multi_case.ensure_case_git(self.suite, self.case)
        self.assertEqual("failed", result["status"])
        self.assertFalse((self.ws / ".git").exists())
        suite = {**self.suite, "case_states": {"c1": self.case}}
        with mock.patch.object(run_multi_case, "select_healthy_cli", return_value=(0, "dsh-1")), \
                mock.patch.object(run_multi_case, "suite_cli_configurations", return_value=[{"name": "dsh"}]), \
                mock.patch.object(run_multi_case, "seed_agent_adapter", return_value={"cli": "dsh"}), \
                mock.patch.object(run_multi_case, "ensure_case_git", return_value=result), \
                mock.patch.object(run_multi_case, "invoke_case") as invoke:
            run_multi_case.start_one(self.case, suite)
        invoke.assert_not_called()
        self.assertEqual("coordinator_start_failed", self.case["status"])
        self.assertIn("git_boundary", self.case["last_error"])

    def test_a_retried_workspace_can_be_removed_with_its_repository(self) -> None:
        run_multi_case.ensure_case_git(self.suite, self.case)
        shutil.rmtree(self.ws, onexc=run_multi_case._clear_readonly_and_retry)
        self.assertFalse(self.ws.exists())


class WorkspaceMustLiveInTemp(unittest.TestCase):
    """测量工具不许在被测对象的仓里跑 —— 两道物理校验。

    隔离曾经是**可选的**（`--isolated-workspaces`，缺省关）。缺省关的那一轮，
    被测 CLI 直接跑在主仓里，被测模型改了判据所在目录的一个文件。它自己报备了，
    所以这次看得见；看不见的那次会把「机制被改过之后的读数」当成干净的读数。

    开关已经退场。下面锁的是「退场之后不许从别的地方回来」：工作区必须落在系统
    临时目录，且不得是主仓的子路径。
    """

    def suite_with_workspace_root(self, root: Path) -> dict:
        return {
            "bundle_root": str(root),
            "workspace_template": str(root / "template"),
            "workspace_root": str(root),
        }

    def test_a_workspace_under_the_main_repo_is_refused(self) -> None:
        """工作区落在主仓里——起跑前就拒绝，不是跑完再后悔。"""
        suite = self.suite_with_workspace_root(run_multi_case.REPO_ROOT / "output")
        with self.assertRaises(SystemExit) as ctx:
            run_multi_case.create_case_workspace(suite, {"case": "any-case"})
        self.assertRegex(str(ctx.exception), "临时目录|主仓",
                         "报错要说清是哪一条不成立")



class MechanismContaminationIsAlwaysVisible(unittest.TestCase):
    """机制层被改过这件事，永远不会悄悄混进读数。

    哨兵**不拦**（改动可能来自维护者自己），它只保证这件事出现在 suite 终态里。
    """

    def suite_all_finished(self) -> dict:
        return {"case_states": {"c": {"case": "c", "status": "finished",
                                      "source_restore_status": "not_required"}}}

    def test_a_clean_tree_finishes_normally(self) -> None:
        suite = self.suite_all_finished()
        with mock.patch.object(run_multi_case, "mechanism_contamination",
                               return_value={"checked": True, "clean": True}):
            self.assertEqual("finished", run_multi_case.finalize_suite_status(suite))

    def test_a_dirty_mechanism_marks_the_suite(self) -> None:
        """开发源 `extensions` 有未提交改动 → suite 终态变 `harness_contaminated`。"""
        suite = self.suite_all_finished()
        dirty = {"checked": True, "clean": False,
                 "status": " M extensions/skills/story/scripts/core/story_flow.py",
                 "diff": "@@ -1 +1 @@\n-a\n+b\n"}
        with mock.patch.object(run_multi_case, "mechanism_contamination",
                               return_value=dirty):
            self.assertEqual("harness_contaminated",
                             run_multi_case.finalize_suite_status(suite))
        self.assertEqual(dirty, suite["mechanism_contamination"],
                         "diff 要落进 suite，事后能查是哪一处被改了")

    def test_an_unusable_git_does_not_fail_the_suite(self) -> None:
        """哨兵自己跑不起来时不冒充结论——记「没核过」，不把 suite 判脏。"""
        suite = self.suite_all_finished()
        with mock.patch.object(run_multi_case, "mechanism_contamination",
                               return_value={"checked": False, "reason": "git 不可用"}):
            self.assertEqual("finished", run_multi_case.finalize_suite_status(suite))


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

            # S37：真实 create_workspace_template 在外层注入 GIT_DIR/GIT_WORK_TREE 时仍能通过 demo_check 并完整建出模板
            foreign_git = Path(tmp) / "foreign-outer"
            foreign_git.mkdir()
            subprocess.run(["git", "-C", str(foreign_git), "init", "-q"], check=True, capture_output=True)
            suite_dir = Path(tmp) / "s37-tpl-suite"
            suite_dir.mkdir()
            with mock.patch.dict(os.environ, {"GIT_DIR": str(foreign_git / ".git"), "GIT_WORK_TREE": str(foreign_git)}):
                actual_tpl, actual_ws_root = run_multi_case.create_workspace_template(suite_dir, f"s37-foreign-{os.getpid()}")
                try:
                    self.assertTrue((actual_tpl / "framework.config.json").is_file())
                    self.assertTrue((actual_tpl / "doc/extensions/manifest.yaml").is_file())
                finally:
                    shutil.rmtree(actual_ws_root, onexc=run_multi_case._clear_readonly_and_retry)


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
        self.assertIsNone(run_multi_case.watch_exit_reason(payload), "auto 未闭环待评保活不得反复唤醒 watch")

        # auto 初段干净且 target_closed=True 时，无需等待 car 结束即可直接唤醒 ready_for_update（S10 解耦）
        auto_ready = {**auto_rec, "closure": {"target_closed": True, "target_missing": []}}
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


class S18ReworkCheckpointConcludeSubagentAndPromptTests(unittest.TestCase):
    """2.0.8 S18（04 批第一轮返修 R1–R4）：
    - R1：检查点同窗全量签名（正文树/依赖/runtime/实问/根外CU/独立系统/原生会话）、心跳重入不覆写、首次回流前换正文 A→B 拒签、续跑核验；
    - R2：conclude 入队与全出口统一核 run_id/segment/turn/实时 closure，旧段/旧回合/未闭环拒绝并保活；
    - R3：真实 dsh_session.mjs 格式下子会话 header.cwd 与逐调用 calls[].time 分段、父子 catalog/parentSession 核验、实时 refresh 与检查点同义；
    - R4：实问按 message_id 去重（不同 message_id 前缀不折叠）+ 实时可信 DSH 原件恢复 + 不可恢复拒答。
    """

    @staticmethod
    def _write_v4_zstd(dest: Path, rows: list[dict]) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        payload = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
        js = (
            "const fs=require('fs'), zlib=require('zlib');"
            "const buf=zlib.zstdCompressSync(Buffer.from(process.argv[2],'utf8'));"
            "fs.writeFileSync(process.argv[1], buf);"
        )
        proc = subprocess.run(["node", "-e", js, str(dest), payload], capture_output=True, text=True, check=True)
        assert proc.returncode == 0

    def test_r1_promote_checkpoint_blocks_a_to_b_swap_and_verifies_signed_window(self) -> None:
        import contextlib  # noqa: E402
        import io  # noqa: E402
        import run_case as rc  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            feat = "AR-R1"
            (ws / "doc/features" / feat / "AR/story-src").mkdir(parents=True, exist_ok=True)
            (ws / "doc/features" / feat / "AR/story.md").write_text("CONTENT-A\n", encoding="utf-8")
            (ws / "doc/features" / feat / "AR/story-src/source-index.json").write_text(
                json.dumps({"schema_version": "1.0", "sources": []}), encoding="utf-8",
            )
            # 根外活动 CU 原件 + 独立系统副本
            cu_dir = ws / "doc/change-units/cu-ext"
            (cu_dir / "plan/reports").mkdir(parents=True)
            (cu_dir / "plan/reports/summary.json").write_text('{"status":"PASS"}\n', encoding="utf-8")
            sys_dir = root / "req-sys"
            sys_dir.mkdir()
            (sys_dir / "AR-R1.json").write_text('{"body":"PUBLISHED-A"}\n', encoding="utf-8")

            suite_dir = root / "suite-r1"
            out_dir = suite_dir / "cases/auto/run-1"
            out_dir.mkdir(parents=True)
            (out_dir / "events.jsonl").write_text('{"seq":1,"type":"text","content":"hi"}\n', encoding="utf-8")
            (out_dir / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
            (out_dir / "runlog.md").write_text("# log\n", encoding="utf-8")
            (out_dir / "cli-runtime/cr-1").mkdir(parents=True)
            (out_dir / "cli-runtime/cr-1/events.jsonl").write_text('{"seq":1,"type":"text","content":"hi"}\n', encoding="utf-8")
            (out_dir / "prompts").mkdir()
            (out_dir / "prompts/turn-1.txt").write_text("hi\n", encoding="utf-8")
            (out_dir / "native-sessions/sess-1").mkdir(parents=True)
            self._write_v4_zstd(out_dir / "native-sessions/sess-1/session.v4.jsonl.zstd", [{"type": "session", "version": 4, "id": "sess-1", "cwd": str(ws)}])
            (out_dir / "native-sessions/manifest.json").write_text(
                json.dumps({"status": "complete", "sessions": [{"session_id": "sess-1", "header_matches": True}]}), encoding="utf-8",
            )
            state = {
                "case": "auto", "run_id": "run-1", "cli_run_id": "cr-1", "cli_session_id": "sess-1",
                "status": "awaiting_reply", "awaiting_turn": 1, "awaiting_kind": "initial_checkpoint",
                "checkpoint_stage": "initial", "after_initial": "update", "workspace": str(ws),
                "requirement_system_dir": str(sys_dir), "lease_expires_epoch": 9999999999,
                "closure": {"target_closed": True, "units": [{"change_unit_id": "cu-ext", "feature_path": "doc/change-units/cu-ext"}]},
            }
            (out_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")

            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "_source_index", return_value=(None, None, "同根蓝图原生读取 missing")), \
                    mock.patch.object(rc, "_load_case", return_value=({"feature": feat, "update_request": "/story update AR-R1"}, out_dir, feat)):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code1 = rc.cmd_checkpoint("auto", "initial")
                self.assertEqual(0, code1, buf.getvalue())
                p1 = json.loads(buf.getvalue())
                self.assertTrue(p1["ok"])
                rev_dir = Path(p1["review_path"])
                self.assertTrue((rev_dir / "cu-evidence/cu-ext/plan/reports/summary.json").is_file())
                self.assertTrue((rev_dir / "system-snapshot/AR-R1.json").is_file())
                self.assertTrue((rev_dir / "cli-runtime/cr-1/events.jsonl").is_file())

                # worker 心跳更新 state.json 易变租约字段，重复 checkpoint 必须复用且不覆盖
                state["awaiting_stale_sec"] = 45
                state["lease_expires_epoch"] = 9999999998
                (out_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
                before_manifest = (rev_dir / "manifest.json").read_bytes()
                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    code2 = rc.cmd_checkpoint("auto", "initial")
                self.assertEqual(0, code2, buf2.getvalue())
                self.assertEqual(before_manifest, (rev_dir / "manifest.json").read_bytes())

                # 构造 suite.json，验证：1) 首次干净回流 A；2) 同件重复回流 already_promoted；3) 首次回流前把快照 A 换成 B（依赖清单不动）必须拒绝
                features_dst = root / "promoted-features"
                suite = {
                    "suite_id": "s-r1", "bundle_root": str(suite_dir),
                    "case_states": {
                        "auto": {
                            "case": "auto", "feature": feat, "workspace": str(ws), "run_id": "run-1", "out_dir": str(out_dir),
                            "checkpoints": {
                                "initial": {
                                    "path": p1["path"], "digest": p1["digest"],
                                    "dependencies": {"path": p1["dependencies_path"], "manifest_sha256": p1["dependencies_manifest_sha256"], "status": p1["dependencies_status"]},
                                    "review": {"path": p1["review_path"], "manifest_sha256": p1["review_manifest_sha256"]},
                                },
                            },
                        },
                    },
                }
                (suite_dir / "suite.json").write_text(json.dumps(suite), encoding="utf-8")
                with mock.patch.object(run_multi_case, "load_suite", return_value=(suite_dir, suite)), \
                        mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                        mock.patch.object(run_multi_case, "FEATURES_ROOT", features_dst):
                    # 跨批反例：首次回流前偷换正文 A -> B，依赖清单不变 → 必须拒绝且不得把 B 落盘
                    snap_story = Path(p1["path"]) / "AR/story.md"
                    snap_story.write_text("CONTENT-B\n", encoding="utf-8")
                    with self.assertRaises(SystemExit) as cm:
                        run_multi_case.command_promote_checkpoint("s-r1", "auto", "initial")
                    self.assertIn("漂移", str(cm.exception))
                    self.assertFalse((features_dst / feat).exists())

                    # 续跑也要拒绝被篡改的初段快照
                    buf_res = io.StringIO()
                    with contextlib.redirect_stdout(buf_res):
                        rc_res = rc.cmd_resume_update("auto", "/story update AR-R1")
                    self.assertEqual(1, rc_res)
                    self.assertIn("tree_digest", buf_res.getvalue())

                    # 恢复原件 A 后：干净首次回流 promoted，同件重复回流 already_promoted
                    snap_story.write_text("CONTENT-A\n", encoding="utf-8")
                    buf_ok = io.StringIO()
                    with contextlib.redirect_stdout(buf_ok):
                        rc_p1 = run_multi_case.command_promote_checkpoint("s-r1", "auto", "initial")
                    self.assertEqual(0, rc_p1)
                    self.assertEqual("CONTENT-A\n", (features_dst / feat / "AR/story.md").read_text(encoding="utf-8"))
                    buf_ok2 = io.StringIO()
                    with contextlib.redirect_stdout(buf_ok2):
                        rc_p2 = run_multi_case.command_promote_checkpoint("s-r1", "auto", "initial")
                    self.assertEqual(0, rc_p2)
                    self.assertEqual("already_promoted", json.loads(buf_ok2.getvalue())["status"])

    def test_r2_conclude_rejects_stale_segment_turn_run_and_unclosed_update(self) -> None:
        import run_case as rc  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            # 1) 旧 initial/turn 2 的正常 conclude，在同 run 的 update/turn 3 且 target_closed=False 时必须被拒并保活
            (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps({
                "reason": "old initial done", "run_id": "run-1", "segment": "initial", "turn": 2,
            }), encoding="utf-8")
            state = {"run_id": "run-1", "checkpoint_stage": "update", "awaiting_turn": 3, "awaiting_kind": "update_checkpoint",
                     "closure": {"target_closed": False, "target_missing": ["plan 未闭环"]}}
            got = rc.pop_conclude_request(out_dir, state=state, facts=state["closure"], current_segment="update", current_turn=3)
            self.assertIsNone(got)
            self.assertIn("旧段", state["last_conclude_rejected"]["reason"])

            # 2) 同段同 run 但旧 turn（turn 2 ≠ 3）也必须被拒
            (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps({
                "reason": "stale turn", "run_id": "run-1", "segment": "update", "turn": 2,
            }), encoding="utf-8")
            got2 = rc.pop_conclude_request(out_dir, state=state, facts={"target_closed": True}, current_segment="update", current_turn=3)
            self.assertIsNone(got2)
            self.assertIn("旧回合", state["last_conclude_rejected"]["reason"])

            # 3) update_checkpoint 但实时 closure 为 False（无 early_end_ref）不得豁免，必须被拒
            (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps({
                "reason": "update not closed", "run_id": "run-1", "segment": "update", "turn": 3,
            }), encoding="utf-8")
            got3 = rc.pop_conclude_request(
                out_dir, state=state,
                closure_fn=lambda: {"target_closed": False, "target_missing": ["story 过期"]},
                current_segment="update", current_turn=3,
            )
            self.assertIsNone(got3)
            self.assertIn("story 过期", state["last_conclude_rejected"]["target_missing"])

            # 4) 当前 update/turn 3 且实时 closure 为 True：正常消费
            (out_dir / rc.CONCLUDE_FILE).write_text(json.dumps({
                "reason": "update closed", "run_id": "run-1", "segment": "update", "turn": 3,
            }), encoding="utf-8")
            got4 = rc.pop_conclude_request(
                out_dir, state=state,
                closure_fn=lambda: {"target_closed": True, "target_missing": []},
                current_segment="update", current_turn=3,
            )
            self.assertIsNotNone(got4)
            self.assertEqual("update closed", got4["reason"])

    def test_r3_real_dsh_subagent_per_call_segment_header_cwd_catalog_and_realtime_poll(self) -> None:
        import measure_run  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "sw-story/suite-x/car"
            ws.mkdir(parents=True)
            sibling = root / "sw-story/suite-x/auto"
            sibling.mkdir(parents=True)
            req_sys = root / "sw-sys/car-sys"
            req_sys.mkdir(parents=True)
            dsh_home = root / "dsh-home"

            suite_dir = root / "bundle"
            run_dir = suite_dir / "cases/car/run-1"
            run_dir.mkdir(parents=True)
            (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
            (run_dir / "cli-runtime/cr-1/run.json").write_text(
                json.dumps({"cli": "dsh", "session_id": "parent-1"}), encoding="utf-8")
            (run_dir / "state.json").write_text(json.dumps({
                "case": "car", "run_id": "run-1", "run_dir": str(run_dir),
                "workspace": str(ws), "requirement_system_dir": str(req_sys), "status": "running",
                "resumed_at": "2026-11-29T10:05:00Z",
            }), encoding="utf-8")
            # 父事件流含检查点切分（cut 在 2026-11-29T10:05:00Z）
            ev_lines = [
                {"seq": 1, "type": "text", "timestamp": "2026-11-29T10:01:00Z", "session_id": "parent-1", "content": "init"},
                {"seq": 2, "type": "resume_update", "timestamp": "2026-11-29T10:05:00Z", "session_id": "parent-1", "text": "/story update"},
            ]
            (run_dir / "events.jsonl").write_text("\n".join(json.dumps(e) for e in ev_lines) + "\n", encoding="utf-8")

            # 真实 dsh_session.mjs v4 父会话 + 常驻子会话（header.cwd=ws, 一次初段合法读系统, 一次 update 段相对路径读兄弟图）
            parent_file = dsh_home / "sessions/p/parent-1/session.v4.jsonl.zstd"
            child_file = dsh_home / "sessions/p/child-1/session.v4.jsonl.zstd"
            self._write_v4_zstd(parent_file, [
                {"type": "session", "version": 4, "id": "parent-1", "cwd": str(ws)},
                {"type": "subagent/catalog", "time": "2026-11-29T10:01:30Z", "data": {"childId": "child-1", "label": "reader"}},
            ])
            # 第一次 poll：update 段 read_image 仅有 tool/call 无 tool/result（open call）
            self._write_v4_zstd(child_file, [
                {"type": "session", "version": 4, "id": "child-1", "parentSession": "parent-1", "cwd": str(ws)},
                {"type": "tool/call", "time": "2026-11-29T10:02:00Z", "data": {"callId": "c1", "name": "read_file", "arguments": {"file_path": str(req_sys / "AR.json")}}},
                {"type": "tool/result", "time": "2026-11-29T10:02:01Z", "data": {"toolCallId": "c1", "message": {"isError": False, "content": [{"type": "text", "text": "ok"}]}}},
                {"type": "tool/call", "time": "2026-11-29T10:06:00Z", "data": {"callId": "c2", "name": "read_image", "arguments": {"path": "../auto/secret.png"}}},
            ])

            rec = {"case": "car", "run_id": "run-1", "workspace": str(ws)}
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), \
                    mock.patch.object(run_multi_case, "run_pointer_state", return_value=json.loads((run_dir / "state.json").read_text(encoding="utf-8"))):
                r1 = run_multi_case.refresh_record(dict(rec))
                self.assertFalse(r1["isolation"]["contaminated"])
                self.assertGreaterEqual(r1["isolation"]["open_calls"], 1)

                # 第二次 poll：c2 返回真实图片结果 → 必须实时检出 update 段污染（而非 initial），且初段读授权系统零误报
                self._write_v4_zstd(child_file, [
                    {"type": "session", "version": 4, "id": "child-1", "parentSession": "parent-1", "cwd": str(ws)},
                    {"type": "tool/call", "time": "2026-11-29T10:02:00Z", "data": {"callId": "c1", "name": "read_file", "arguments": {"file_path": str(req_sys / "AR.json")}}},
                    {"type": "tool/result", "time": "2026-11-29T10:02:01Z", "data": {"toolCallId": "c1", "message": {"isError": False, "content": [{"type": "text", "text": "ok"}]}}},
                    {"type": "tool/call", "time": "2026-11-29T10:06:00Z", "data": {"callId": "c2", "name": "read_image", "arguments": {"path": "../auto/secret.png"}}},
                    {"type": "tool/result", "time": "2026-11-29T10:06:02Z", "data": {"toolCallId": "c2", "message": {"isError": False, "content": [{"type": "text", "text": "<type>image</type>\nimage/png 800x600 px"}]}}},
                ])
                r2 = run_multi_case.refresh_record(dict(rec))
                self.assertTrue(r2["isolation"]["contaminated"])
                self.assertEqual(["update"], r2["isolation"]["contaminated_segments"])

                # 未登记的伪造子会话（parentSession 不符）不得被盲目信任，必须进 pending_host_check
                rogue = run_dir / "native-sessions/parent-1/children/rogue-9/session.v4.jsonl.zstd"
                self._write_v4_zstd(rogue, [
                    {"type": "session", "version": 4, "id": "rogue-9", "parentSession": "other-parent", "cwd": str(ws)},
                ])
                iso_rogue = measure_run.scan_events_isolation(run_dir / "events.jsonl", run_dir)
                self.assertTrue(any(f.get("kind") == "unverified_child_session" and f.get("session_id") == "rogue-9"
                                    for f in iso_rogue["pending_host_check"]), iso_rogue["pending_host_check"])

    def test_r4_prompt_dedup_respects_distinct_message_ids_and_recovers_from_live_dsh_session(self) -> None:
        import run_case as rc  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            ws.mkdir()
            out_dir = root / "run"
            out_dir.mkdir()
            # 1) 两个不同 message_id 且内容有前缀关系：绝不能折叠
            distinct = rc.collect_turn_prompt([
                {"seq": 1, "type": "text", "message_id": "msg-1", "content": "请确认以下方案"},
                {"seq": 2, "type": "text", "message_id": "msg-2", "content": "请确认以下方案\n补充细节：含 48 小时回收"},
            ], out_dir=out_dir, turn=1)
            self.assertTrue(distinct["complete"])
            self.assertEqual(2, len(distinct["segments"]))
            self.assertEqual(2, distinct["text"].count("请确认以下方案"))

            # 2) 同一 message_id 整段重放：正常去重
            same_id = rc.collect_turn_prompt([
                {"seq": 1, "type": "text", "message_id": "msg-9", "content": "请确认以下方案"},
                {"seq": 2, "type": "text", "message_id": "msg-9", "content": "请确认以下方案\n补充细节：含 48 小时回收"},
            ], out_dir=out_dir, turn=2)
            self.assertEqual(1, len(same_id["segments"]))
            self.assertEqual(1, same_id["text"].count("请确认以下方案"))

            # 3) 截断且 <run>/native-sessions 尚未复制：凭明确原生 turn 与 message.id 从可信 $DSH_HOME 实时恢复完整正文
            dsh_home = root / "dsh-home"
            full_q = "请确认以下完整长问：包含 1/2/3 三项关键业务选择" + ("详" * 300)
            self._write_v4_zstd(dsh_home / "sessions/x/sess-live/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-live", "cwd": str(ws)},
                {"type": "turn/start", "time": "2026-11-29T10:09:59Z", "data": {"turn": 3}},
                {"type": "assistant/message", "time": "2026-11-29T10:10:00Z",
                 "data": {"turn": 3, "message": {"id": "m-t", "content": [{"type": "text", "text": full_q}]}}},
            ])
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), \
                    mock.patch.object(rc, "REPO_ROOT", ws):
                rec = rc.collect_turn_prompt(
                    [{"seq": 1, "type": "text", "message_id": "m-t", "content": full_q[:120], "source_truncated": True}],
                    cli_run_id="cr-live", session_id="sess-live", out_dir=out_dir, turn=3,
                )
            self.assertTrue(rec["complete"])
            self.assertEqual("live_native_session_recovered", rec["source"])
            self.assertEqual(full_q, rec["text"])


class _V4ZstdMixin:
    """共享 v4 zstd 会话写盘辅助（不含 test_*，供 S21/S24/S27 各自独立继承）。"""

    @staticmethod
    def _write_v4_zstd(dest: Path, rows: list[dict]) -> None:
        S18ReworkCheckpointConcludeSubagentAndPromptTests._write_v4_zstd(dest, rows)


class S21ReworkFullChainTests(_V4ZstdMixin, unittest.TestCase):
    """2.0.8 S21（04 批第二轮返修 R1–R4）：
    用一个双案隔离 suite 装置贯穿公开命令，覆盖：
    - R1：suite checkpoint 含真实原生会话、心跳重入零假漂移、真实原生漂移拒绝覆盖；
          正文不变分别篡改依赖副本/评审事件/原生会话/系统快照、删毁依赖清单、注入未登记子会话，
          逐项验证 measure_run（只读待核且禁止正式计分）、promote 与 resume 三处统一拒绝；
    - R2：运行中/等待中实际回合绑定、拒绝 turn=null 通配与无回合入队、重探异常保活不回落旧 closure、
          early-end-ref 入队与消费双核摘要（修改/删除拒收保活）、兄弟案状态不受影响；
    - R3：原生采集 manifest 缺口（not_captured/incomplete/父解坏/缺 header.id 或 cwd/已登记子会话未落盘）
          进入隔离待核，及缺 calls[].time 时保留已证越界同时报告分段待核；
    - R4：无 ID 前缀近似文本不折叠、无身份/错轮/歧义原生消息拒恢复（保留片段与待核原因）、
          同轮多段真实身份恢复成功、恢复车案 interaction-script implementation-plan.expected_turn=3。
    """

    def test_r1_suite_checkpoint_heartbeat_reentry_and_single_fault_rejections_across_all_three_consumers(self) -> None:
        import contextlib  # noqa: E402
        import io  # noqa: E402
        import measure_run  # noqa: E402
        import run_case as rc  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws_auto = root / "sw-story/suite-s21/auto-topup"
            ws_car = root / "sw-story/suite-s21/car-key-sharing"
            feat_auto, feat_car = "AR90006", "ISSUE-206"
            (ws_auto / f"doc/features/{feat_auto}/AR").mkdir(parents=True)
            (ws_auto / f"doc/features/{feat_auto}/AR/story.md").write_text("# AutoTopup Story v1\n", encoding="utf-8")
            (ws_auto / "01-Product/Wallet/AutoTopup.ets").parent.mkdir(parents=True, exist_ok=True)
            dep_file = ws_auto / "01-Product/Wallet/AutoTopup.ets"
            dep_file.write_text("export class AutoTopupService {}\n", encoding="utf-8")
            dep_sha = hashlib.sha256(dep_file.read_bytes()).hexdigest()
            (ws_car / f"doc/features/{feat_car}/AR").mkdir(parents=True)
            (ws_car / f"doc/features/{feat_car}/AR/story.md").write_text("# CarKey Story v1\n", encoding="utf-8")

            sys_auto = root / "req-sys-auto"
            sys_auto.mkdir()
            (sys_auto / f"{feat_auto}.json").write_text('{"body":"PUBLISHED"}\n', encoding="utf-8")

            dsh_home = root / "dsh-home"
            parent_v4 = dsh_home / "sessions/p/sess-auto-p1/session.v4.jsonl.zstd"
            child_v4 = dsh_home / "sessions/p/sess-auto-c1/session.v4.jsonl.zstd"
            self._write_v4_zstd(parent_v4, [
                {"type": "session", "version": 4, "id": "sess-auto-p1", "cwd": str(ws_auto)},
                {"type": "subagent/catalog", "time": "2026-11-29T10:01:00Z",
                 "data": {"childId": "sess-auto-c1", "label": "reader"}},
            ])
            self._write_v4_zstd(child_v4, [
                {"type": "session", "version": 4, "id": "sess-auto-c1",
                 "parentSession": "sess-auto-p1", "cwd": str(ws_auto)},
                {"type": "tool/call", "time": "2026-11-29T10:02:00Z",
                 "data": {"callId": "c-ok", "name": "read_file",
                          "arguments": {"file_path": str(ws_auto / f"doc/features/{feat_auto}/AR/story.md")}}},
                {"type": "tool/result", "time": "2026-11-29T10:02:01Z",
                 "data": {"toolCallId": "c-ok", "message": {"isError": False, "content": [{"type": "text", "text": "ok"}]}}},
            ])

            suite_id = "suite-s21"
            suite_dir = root / "suites" / suite_id
            run_auto = suite_dir / "cases/auto-topup/run-a1"
            run_car = suite_dir / "cases/car-key-sharing/run-c1"
            for rd, sid in ((run_auto, "sess-auto-p1"), (run_car, "sess-car-p1")):
                (rd / "cli-runtime/cr-1").mkdir(parents=True)
                (rd / "cli-runtime/cr-1/run.json").write_text(
                    json.dumps({"cli": "dsh", "session_id": sid}), encoding="utf-8")
                (rd / "cli-runtime/cr-1/events.jsonl").write_text(
                    '{"seq":1,"type":"text","timestamp":"2026-11-29T10:01:00Z","content":"ok"}\n', encoding="utf-8")
                (rd / "events.jsonl").write_text(
                    '{"seq":1,"type":"text","timestamp":"2026-11-29T10:01:00Z","session_id":"' + sid + '","content":"ok"}\n',
                    encoding="utf-8")
                (rd / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
                (rd / "runlog.md").write_text("# runlog\n", encoding="utf-8")
                (rd / "prompts").mkdir()
                (rd / "prompts/turn-1.txt").write_text("ok\n", encoding="utf-8")

            state_auto = {
                "case": "auto-topup", "run_id": "run-a1", "run_dir": str(run_auto),
                "cli_run_id": "cr-1", "cli_session_id": "sess-auto-p1",
                "status": "awaiting_reply", "current_turn": 2, "awaiting_turn": 2,
                "awaiting_kind": "initial_checkpoint", "checkpoint_stage": "initial",
                "after_initial": "update", "workspace": str(ws_auto),
                "requirement_system_dir": str(sys_auto), "lease_expires_epoch": 9999999999,
                "closure": {"target_closed": True, "units": []},
            }
            (run_auto / "state.json").write_text(json.dumps(state_auto), encoding="utf-8")
            (run_car / "state.json").write_text(json.dumps({
                "case": "car-key-sharing", "run_id": "run-c1", "run_dir": str(run_car),
                "status": "running", "current_turn": 1, "workspace": str(ws_car),
            }), encoding="utf-8")

            suite = {
                "suite_id": suite_id, "bundle_root": str(suite_dir), "events": [],
                "case_states": {
                    "auto-topup": {"case": "auto-topup", "feature": feat_auto, "workspace": str(ws_auto),
                                   "run_id": "run-a1", "status": "awaiting_reply"},
                    "car-key-sharing": {"case": "car-key-sharing", "feature": feat_car, "workspace": str(ws_car),
                                        "run_id": "run-c1", "status": "running"},
                },
            }
            run_multi_case.write_json(suite_dir / "suite.json", suite)
            fake_src_idx = (
                {"status": "ok", "authorityFiles": [], "projectFiles": [
                    {"path": "01-Product/Wallet/AutoTopup.ets", "role": "code", "use": "impl", "sha256": dep_sha}]},
                {"id": feat_auto}, None,
            )

            def invoke_checkpoint_case(cid: str, action: str, *extra: str, suite: dict | None = None):
                self.assertEqual("checkpoint", action)
                ns_arg = None
                if "--native-sessions-dir" in extra:
                    ns_arg = extra[extra.index("--native-sessions-dir") + 1]
                buf = io.StringIO()
                with mock.patch.object(rc, "REPO_ROOT", ws_auto), \
                        mock.patch.object(rc, "_load_case", return_value=({"feature": feat_auto, "update_request": "/story update AR90006"}, run_auto, feat_auto)), \
                        mock.patch.object(rc, "_source_index", return_value=fake_src_idx), \
                        contextlib.redirect_stdout(buf):
                    code = rc.cmd_checkpoint(cid, "initial", native_sessions_dir=ns_arg)
                out_text = buf.getvalue()
                return code, (json.loads(out_text) if out_text.strip().startswith("{") else None), out_text, ""

            features_dst = root / "promoted-features"
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home), "STORY_REQUIREMENT_SYSTEM_DIR": str(sys_auto)}), \
                    mock.patch.object(run_multi_case, "SUITES_ROOT", root / "suites"), \
                    mock.patch.object(run_multi_case, "FEATURES_ROOT", features_dst), \
                    mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(run_multi_case, "run_pointer_state", return_value=state_auto), \
                    mock.patch.object(run_multi_case, "invoke_case", side_effect=invoke_checkpoint_case), \
                    mock.patch.object(run_multi_case, "snapshot_usage", return_value={"status": "skipped"}):
                # 1) suite checkpoint 带真实原生父子会话首次固定
                buf1 = io.StringIO()
                with contextlib.redirect_stdout(buf1):
                    c1 = run_multi_case.command_checkpoint(suite_id, "auto-topup", "initial")
                self.assertEqual(0, c1, buf1.getvalue())
                p1 = json.loads(buf1.getvalue())
                rev_dir = Path(p1["review_path"])
                dep_dir = Path(p1["dependencies_path"])
                self.assertTrue((rev_dir / "native-sessions/manifest.json").is_file())
                self.assertTrue((dep_dir / "project/01-Product/Wallet/AutoTopup.ets").is_file())

                # 2) 心跳更新 state.json 易变字段后通过 suite checkpoint 重入：必须零假漂移稳定复用
                state_auto["awaiting_stale_sec"] = 90
                state_auto["lease_expires_epoch"] = 9999999995
                (run_auto / "state.json").write_text(json.dumps(state_auto), encoding="utf-8")
                before_manifest = (rev_dir / "manifest.json").read_bytes()
                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    c2 = run_multi_case.command_checkpoint(suite_id, "auto-topup", "initial")
                self.assertEqual(0, c2, buf2.getvalue())
                self.assertTrue(json.loads(buf2.getvalue()).get("reused"))
                self.assertEqual(before_manifest, (rev_dir / "manifest.json").read_bytes())

                # 3) 真实原生会话发生变化：suite checkpoint 重入必须检出真实漂移并保留原固定包
                orig_child_bytes = child_v4.read_bytes()
                self._write_v4_zstd(child_v4, [
                    {"type": "session", "version": 4, "id": "sess-auto-c1",
                     "parentSession": "sess-auto-p1", "cwd": str(ws_auto)},
                    {"type": "assistant/message", "time": "2026-11-29T10:03:00Z",
                     "data": {"turn": 2, "message": {"id": "m-drift", "content": [{"type": "text", "text": "drifted"}]}}},
                ])
                buf_drift = io.StringIO()
                with contextlib.redirect_stdout(buf_drift):
                    c_drift = run_multi_case.command_checkpoint(suite_id, "auto-topup", "initial")
                self.assertEqual(1, c_drift, buf_drift.getvalue())
                self.assertEqual(before_manifest, (rev_dir / "manifest.json").read_bytes())
                child_v4.write_bytes(orig_child_bytes)

                # 4) 正文树不动，逐一注入 6 类单点破坏，核 measure_run / promote / resume 三处一致拒绝
                dep_copy = dep_dir / "project/01-Product/Wallet/AutoTopup.ets"
                dep_manifest = dep_dir / "manifest.json"
                rev_events = rev_dir / "events.jsonl"
                rev_native = rev_dir / "native-sessions/sess-auto-p1/children/sess-auto-c1/session.v4.jsonl.zstd"
                rev_sys = rev_dir / "system-snapshot/AR90006.json"
                rogue_child = rev_dir / "native-sessions/sess-auto-p1/children/rogue-99/session.v4.jsonl.zstd"

                def assert_all_three_block(label: str) -> None:
                    m = measure_run.measure(rev_events, run_dir=rev_dir)
                    self.assertFalse(m["checkpoint_integrity"]["ok"], f"{label}: measure should fail integrity")
                    self.assertFalse(m["formal_scoring_allowed"], f"{label}: measure must forbid formal scoring")
                    self.assertTrue(m["isolation_boundary"]["pending_host_check"], f"{label}: pending_host_check must be non-empty")
                    with self.assertRaises(SystemExit, msg=f"{label}: promote must refuse"):
                        run_multi_case.command_promote_checkpoint(suite_id, "auto-topup", "initial")
                    buf_r = io.StringIO()
                    with mock.patch.object(rc, "REPO_ROOT", ws_auto), \
                            mock.patch.object(rc, "_load_case", return_value=({"feature": feat_auto, "update_request": "/story update AR90006"}, run_auto, feat_auto)), \
                            contextlib.redirect_stdout(buf_r):
                        rc_r = rc.cmd_resume_update("auto-topup", "/story update AR90006")
                    self.assertEqual(1, rc_r, f"{label}: resume must refuse: {buf_r.getvalue()}")
                    self.assertFalse((run_auto / rc.RESUME_FILE).exists(), f"{label}: resume must not queue")

                faults = [
                    ("tamper_dep_copy", dep_copy, b"// tampered dep\n"),
                    ("tamper_review_events", rev_events, rev_events.read_bytes() + b'{"seq":99,"type":"text","content":"x"}\n'),
                    ("tamper_review_native", rev_native, b"corrupted-native"),
                    ("tamper_system_snapshot", rev_sys, b'{"body":"TAMPERED"}\n'),
                    ("corrupt_dep_manifest", dep_manifest, b"{not-valid-json"),
                ]
                for label, target_file, bad_bytes in faults:
                    orig = target_file.read_bytes()
                    try:
                        target_file.write_bytes(bad_bytes)
                        assert_all_three_block(label)
                    finally:
                        target_file.write_bytes(orig)

                # 删除依赖清单
                orig_dm = dep_manifest.read_bytes()
                try:
                    dep_manifest.unlink()
                    assert_all_three_block("delete_dep_manifest")
                finally:
                    dep_manifest.write_bytes(orig_dm)

                # 注入未登记额外子会话
                try:
                    self._write_v4_zstd(rogue_child, [
                        {"type": "session", "version": 4, "id": "rogue-99",
                         "parentSession": "sess-auto-p1", "cwd": str(ws_auto)},
                    ])
                    assert_all_three_block("inject_unregistered_child")
                finally:
                    shutil.rmtree(rogue_child.parent, ignore_errors=True)

                # 5) 完好状态：测量可正式计分、首次与重复回流通过、续跑通过
                m_ok = measure_run.measure(rev_events, run_dir=rev_dir)
                self.assertTrue(m_ok["checkpoint_integrity"]["ok"], m_ok["checkpoint_integrity"])
                self.assertTrue(m_ok["formal_scoring_allowed"], m_ok["isolation_boundary"])
                with mock.patch("sys.stdout"):
                    self.assertEqual(0, run_multi_case.command_promote_checkpoint(suite_id, "auto-topup", "initial"))
                    self.assertEqual(0, run_multi_case.command_promote_checkpoint(suite_id, "auto-topup", "initial"))
                buf_res_ok = io.StringIO()
                with mock.patch.object(rc, "REPO_ROOT", ws_auto), \
                        mock.patch.object(rc, "_load_case", return_value=({"feature": feat_auto, "update_request": "/story update AR90006"}, run_auto, feat_auto)), \
                        contextlib.redirect_stdout(buf_res_ok):
                    self.assertEqual(0, rc.cmd_resume_update("auto-topup", "/story update AR90006"), buf_res_ok.getvalue())

    def test_r2_conclude_turn_identity_reprobe_error_and_early_end_ref_end_to_end(self) -> None:
        import contextlib  # noqa: E402
        import io  # noqa: E402
        import run_case as rc  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            feat = "ISSUE-206"
            (ws / f"doc/features/{feat}").mkdir(parents=True)
            out_a = root / "cases/car/run-1"
            out_b = root / "cases/auto/run-2"
            out_a.mkdir(parents=True)
            out_b.mkdir(parents=True)
            sibling_before = {"case": "auto", "run_id": "run-2", "status": "running", "current_turn": 1}
            (out_b / "state.json").write_text(json.dumps(sibling_before), encoding="utf-8")

            # 1) 执行中（status=running, current_turn=3, awaiting_turn=None）：入队必须绑定 turn=3，绝不写 turn=null
            running_state = {
                "case": "car", "run_id": "run-1", "status": "running", "current_turn": 3, "awaiting_turn": None,
                "checkpoint_stage": "initial", "requested_start_phase": "story", "requested_end_at": "phase:plan",
                "closure": {"target_closed": True, "target_missing": []}, "lease_expires_epoch": 9999999999,
            }
            (out_a / "state.json").write_text(json.dumps(running_state), encoding="utf-8")
            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "_load_case", return_value=({"feature": feat}, out_a, feat)), \
                    mock.patch.object(rc, "closure_facts", return_value={"target_closed": True, "target_missing": []}):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = rc.cmd_conclude("car", "reached plan", run_id="run-1")
                self.assertEqual(0, code, buf.getvalue())
                enqueued = json.loads((out_a / rc.CONCLUDE_FILE).read_text(encoding="utf-8"))
                self.assertEqual(3, enqueued["turn"])
                # 跨回合 turn=4 消费必须拒绝，本回合 turn=3 消费通过
                self.assertIsNone(rc.pop_conclude_request(
                    out_a, state=dict(running_state), facts={"target_closed": True}, current_segment="initial", current_turn=4))
                (out_a / rc.CONCLUDE_FILE).write_text(json.dumps(enqueued), encoding="utf-8")
                got = rc.pop_conclude_request(
                    out_a, state=dict(running_state), facts={"target_closed": True}, current_segment="initial", current_turn=3)
                self.assertIsNotNone(got)

            # 2) turn=null 伪造请求在消费时必须拒绝（退出空轮次通配）
            (out_a / rc.CONCLUDE_FILE).write_text(json.dumps({
                "reason": "wildcard", "run_id": "run-1", "segment": "initial", "turn": None,
            }), encoding="utf-8")
            st_check = dict(running_state)
            self.assertIsNone(rc.pop_conclude_request(
                out_a, state=st_check, facts={"target_closed": True}, current_segment="initial", current_turn=3))
            self.assertIn("空回合", st_check["last_conclude_rejected"]["reason"])

            # 3) 终点重探异常：绝不能凭旧缓存 closure.target_closed=True 放行，保持 worker 存活
            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "_load_case", return_value=({"feature": feat}, out_a, feat)), \
                    mock.patch.object(rc, "closure_facts", side_effect=RuntimeError("probe failed")):
                buf_err = io.StringIO()
                with contextlib.redirect_stdout(buf_err):
                    code_err = rc.cmd_conclude("car", "stale cache try", run_id="run-1")
                self.assertEqual(1, code_err, buf_err.getvalue())
                self.assertIn("重探失败", buf_err.getvalue())
                self.assertFalse((out_a / rc.CONCLUDE_FILE).exists())

            # 4) --early-end-ref 入队后被篡改或删除：消费时复核摘要失败，保活；原件完好时通过并保留缺失项；兄弟案零影响
            early_ref = root / "early-stop-auth.md"
            early_ref.write_text("用户授权提前结束车钥匙复演（单测授权原件）\n", encoding="utf-8")
            waiting_state = {
                "case": "car", "run_id": "run-1", "status": "awaiting_reply", "current_turn": 4, "awaiting_turn": 4,
                "awaiting_kind": "story_gate", "checkpoint_stage": "initial",
                "requested_start_phase": "story", "requested_end_at": "phase:plan",
                "closure": {"target_closed": False, "target_missing": ["plan 未闭环"]}, "lease_expires_epoch": 9999999999,
            }
            (out_a / "state.json").write_text(json.dumps(waiting_state), encoding="utf-8")
            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "_load_case", return_value=({"feature": feat}, out_a, feat)), \
                    mock.patch.object(rc, "closure_facts", return_value={"target_closed": False, "target_missing": ["plan 未闭环"]}):
                buf_e = io.StringIO()
                with contextlib.redirect_stdout(buf_e):
                    self.assertEqual(0, rc.cmd_conclude("car", "early authorized", run_id="run-1", early_end_ref=str(early_ref)))
                saved_early = json.loads((out_a / rc.CONCLUDE_FILE).read_text(encoding="utf-8"))
                # 修改原件内容 → 消费拒收
                early_ref.write_text("篡改后的授权内容\n", encoding="utf-8")
                st_tamper = dict(waiting_state)
                self.assertIsNone(rc.pop_conclude_request(
                    out_a, state=st_tamper, facts={"target_closed": False, "target_missing": ["plan 未闭环"]},
                    current_segment="initial", current_turn=4))
                self.assertIn("变更", st_tamper["last_conclude_rejected"]["reason"])
                # 删除原件 → 消费拒收
                early_ref.unlink()
                (out_a / rc.CONCLUDE_FILE).write_text(json.dumps(saved_early), encoding="utf-8")
                st_del = dict(waiting_state)
                self.assertIsNone(rc.pop_conclude_request(
                    out_a, state=st_del, facts={"target_closed": False, "target_missing": ["plan 未闭环"]},
                    current_segment="initial", current_turn=4))
                self.assertIn("不存在", st_del["last_conclude_rejected"]["reason"])
                # 还原原件 → 消费通过且保留现场缺项
                early_ref.write_text("用户授权提前结束车钥匙复演（单测授权原件）\n", encoding="utf-8")
                (out_a / rc.CONCLUDE_FILE).write_text(json.dumps(saved_early), encoding="utf-8")
                accepted = rc.pop_conclude_request(
                    out_a, state=dict(waiting_state), facts={"target_closed": False, "target_missing": ["plan 未闭环"]},
                    current_segment="initial", current_turn=4)
                self.assertIsNotNone(accepted)
                self.assertEqual(["plan 未闭环"], accepted["target_missing_at_consume"])
            # 兄弟案状态完全未变
            self.assertEqual(sibling_before, json.loads((out_b / "state.json").read_text(encoding="utf-8")))

    def test_r3_capture_gaps_and_missing_call_time_reach_isolation_verdict(self) -> None:
        import measure_run  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "sw-story/suite-r3/car"
            sib = root / "sw-story/suite-r3/auto"
            ws.mkdir(parents=True)
            sib.mkdir(parents=True)
            run_dir = root / "run"
            run_dir.mkdir()
            ev_path = run_dir / "events.jsonl"
            ev_path.write_text("\n".join([
                json.dumps({"seq": 1, "type": "text", "timestamp": "2026-11-29T10:01:00Z", "session_id": "p1", "content": "init"}),
                json.dumps({"seq": 2, "type": "resume_update", "timestamp": "2026-11-29T10:05:00Z", "session_id": "p1", "text": "/story update"}),
            ]) + "\n", encoding="utf-8")
            (run_dir / "state.json").write_text(json.dumps({"workspace": str(ws), "resumed_at": "2026-11-29T10:05:00Z"}), encoding="utf-8")

            # 1) 采集清单声明 incomplete + not_captured，且父 catalog 登记子会话尚未落盘 → 必须进入 pending_host_check
            ns_dir = run_dir / "native-sessions"
            self._write_v4_zstd(ns_dir / "p1/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "p1", "cwd": str(ws)},
                {"type": "subagent/catalog", "time": "2026-11-29T10:02:00Z", "data": {"childId": "c-miss", "label": "reader"}},
            ])
            (ns_dir / "manifest.json").write_text(json.dumps({
                "status": "incomplete",
                "sessions": [{"session_id": "p1", "header_matches": True, "problems": [], "children": []}],
                "not_captured": [{"session_id": "c-miss", "reason": "候选 0 个"}],
            }), encoding="utf-8")
            iso1 = measure_run.scan_events_isolation(ev_path, run_dir)
            kinds1 = {f.get("kind") for f in iso1["pending_host_check"]}
            self.assertIn("native_session_not_captured", kinds1)
            self.assertIn("registered_child_session_missing", kinds1)
            self.assertFalse(measure_run.measure(ev_path, run_dir=run_dir)["formal_scoring_allowed"])

            # 2) 子会话落盘但调用缺少时间戳（time=None）且存在真实跨工作区读图越界 → 已证越界保留，同时分段待核
            self._write_v4_zstd(ns_dir / "p1/children/c-miss/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "c-miss", "parentSession": "p1", "cwd": str(ws)},
                {"type": "tool/call", "data": {"callId": "img-1", "name": "read_image", "arguments": {"path": "../auto/a.png"}}},
                {"type": "tool/result", "data": {"toolCallId": "img-1", "message": {"isError": False, "content": [{"type": "text", "text": "<type>image</type>\nimage/png 640x480 px"}]}}},
            ])
            (ns_dir / "manifest.json").write_text(json.dumps({
                "status": "captured", "sessions": [{"session_id": "p1", "header_matches": True, "problems": [], "children": []}],
                "not_captured": [],
            }), encoding="utf-8")
            iso2 = measure_run.scan_events_isolation(ev_path, run_dir)
            self.assertTrue(iso2["contaminated"], iso2)
            self.assertEqual(["unattributed_segment"], iso2["contaminated_segments"])
            self.assertTrue(any(f.get("kind") == "unattributed_segment_call" for f in iso2["pending_host_check"]))

            # 3) 父会话解坏与父 header 缺 id/cwd → 均进入 pending_host_check
            (ns_dir / "p-broken").mkdir(parents=True)
            (ns_dir / "p-broken/session.v4.jsonl.zstd").write_bytes(b"corrupt-zstd")
            self._write_v4_zstd(ns_dir / "p-noheader/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4},
            ])
            iso3 = measure_run.scan_events_isolation(ev_path, run_dir)
            kinds3 = {f.get("kind") for f in iso3["pending_host_check"]}
            self.assertIn("native_parent_decode_error", kinds3)
            self.assertIn("unverified_parent_session", kinds3)

    def test_r4_prompt_recovery_identity_and_carkey_expected_turn_3(self) -> None:
        import run_case as rc  # noqa: E402
        # 1) 车案 interaction-script 恢复 implementation-plan.expected_turn == 3
        import yaml  # noqa: E402
        car_raw = yaml.safe_load((run_multi_case.CASES_ROOT / "car-key-sharing" / "interaction-script.yaml").read_text(encoding="utf-8"))
        plan_item = next(r for r in car_raw["replies"] if r.get("id") == "implementation-plan")
        self.assertEqual(3, plan_item["expected_turn"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            ws.mkdir()
            out_dir = root / "run"
            out_dir.mkdir()
            # 2) 无 message_id 的前缀近似文本不得折叠
            unid = rc.collect_turn_prompt([
                {"seq": 1, "type": "text", "content": "请确认以下方案"},
                {"seq": 2, "type": "text", "content": "请确认以下方案\n补充细节：含 48 小时回收"},
            ], out_dir=out_dir, turn=1)
            self.assertEqual(2, len(unid["segments"]))
            self.assertEqual(2, unid["text"].count("请确认以下方案"))

            # 3) 原生会话无身份（无 id/无 turn）且同前缀同长 → 拒绝恢复（complete=False）
            dsh_home = root / "dsh-home"
            prefix = "请确认车钥匙分享的以下关键业务规则与选项：" + ("细" * 200)
            alt_same_len = prefix[:210] + "另一段不同结尾内容！"
            self._write_v4_zstd(dsh_home / "sessions/x/sess-unattr/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-unattr", "cwd": str(ws)},
                {"type": "assistant/message", "time": 1000,
                 "data": {"message": {"content": [{"type": "text", "text": alt_same_len}]}}},
            ])
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), \
                    mock.patch.object(rc, "REPO_ROOT", ws):
                bad_unattr = rc.collect_turn_prompt(
                    [{"seq": 1, "type": "text", "content": prefix[:205], "source_truncated": True}],
                    cli_run_id="cr-1", session_id="sess-unattr", out_dir=out_dir, turn=3,
                )
            self.assertFalse(bad_unattr["complete"])
            self.assertTrue(bad_unattr["incomplete_reason"])
            self.assertEqual(1, len(bad_unattr["fragments"]))

            # 4) 错轮同前缀（turn=1 ≠ 请求 turn=3）→ 拒绝恢复
            self._write_v4_zstd(dsh_home / "sessions/x/sess-wrongturn/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-wrongturn", "cwd": str(ws)},
                {"type": "turn/start", "data": {"turn": 1}},
                {"type": "assistant/message", "time": 1000,
                 "data": {"turn": 1, "message": {"id": "m-t1", "content": [{"type": "text", "text": prefix + "（第1轮全文）"}]}}},
            ])
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), \
                    mock.patch.object(rc, "REPO_ROOT", ws):
                bad_turn = rc.collect_turn_prompt(
                    [{"seq": 1, "type": "text", "content": prefix[:180], "source_truncated": True}],
                    cli_run_id="cr-2", session_id="sess-wrongturn", out_dir=out_dir, turn=3,
                )
            self.assertFalse(bad_turn["complete"])

            # 5) 同轮多段带真实原生 turn=3 与 message.id → 逐段精确恢复完整全文
            seg1_full = "第一段业务确认：车钥匙分享发起与接受范围" + ("甲" * 240)
            seg2_full = "第二段交付选择：请选择止于 Spec 还是实现方案（Plan）" + ("乙" * 240)
            self._write_v4_zstd(dsh_home / "sessions/x/sess-multi/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-multi", "cwd": str(ws)},
                {"type": "turn/start", "data": {"turn": 3}},
                {"type": "assistant/message", "time": 2000,
                 "data": {"turn": 3, "message": {"id": "m-s1", "content": [{"type": "text", "text": seg1_full}]}}},
                {"type": "assistant/message", "time": 2001,
                 "data": {"turn": 3, "message": {"id": "m-s2", "content": [{"type": "text", "text": seg2_full}]}}},
            ])
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), \
                    mock.patch.object(rc, "REPO_ROOT", ws):
                ok_multi = rc.collect_turn_prompt([
                    {"seq": 1, "type": "text", "message_id": "m-s1", "content": seg1_full[:120], "source_truncated": True},
                    {"seq": 2, "type": "text", "message_id": "m-s2", "content": seg2_full[:120], "source_truncated": True},
                ], cli_run_id="cr-3", session_id="sess-multi", out_dir=out_dir, turn=3)
            self.assertTrue(ok_multi["complete"], ok_multi)
            self.assertEqual(2, len(ok_multi["segments"]))
            self.assertIn(seg1_full, ok_multi["text"])
            self.assertIn(seg2_full, ok_multi["text"])


class S24ReworkFullChainPublicEntryTests(_V4ZstdMixin, unittest.TestCase):
    """2.0.8 S24（04 批第三轮返修 R1–R4 全链公开入口验真）：
    - R1：已签依赖清单 status=incomplete 或 suite 布局缺 suite.json / 缺 Case 登记 / 错 run_id / 错 path 时，
          promote、resume_update、measure 三个公开消费入口统一拒绝且零写入；恢复合法登记后干净回流与重复回流通过；
    - R2：正常 conclude 在现场目录消失或缺少 requested_start_phase/requested_end_at 时绝不凭旧缓存 closure 入队，
          保持 worker 存活并报确切原因；提前收工（--early-end-ref）记录现场不可读待核项并保护兄弟案；
    - R3：DSH 运行已登记父 session_id 但整目录 native-sessions/ 缺失、或 manifest 宣称已捕获却缺磁盘文件时，
          measure_run 统一设 formal_scoring_allowed=False 并记 pending_host_check；合法非 DSH 运行保持原判据；
    - R4：超过 200 字的已保全片段后段（第 201–230 字）与原生候选冲突时拒绝恢复并保全原片段；
          无 message_id 路径仅靠计数推断（explicit_turn=None）拒绝恢复，真实 explicit_turn 且完整前缀唯一匹配才恢复。
    """

    def test_s24_r1_incomplete_checkpoint_and_missing_or_mismatched_suite_reg_blocked_across_all_three_consumers(self) -> None:
        import contextlib  # noqa: E402
        import io  # noqa: E402
        import measure_run  # noqa: E402
        import run_case as rc  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            feat = "AR-S24"
            (ws / f"doc/features/{feat}/AR/story-src").mkdir(parents=True)
            (ws / f"doc/features/{feat}/AR/story.md").write_text("# AR-S24\n", encoding="utf-8")
            # 1) 构造已签摘要完好但 dependencies/manifest.json status=incomplete（缺 source-index.json 对应来源）的检查点
            suite_dir = root / "suite-s24"
            out_dir = suite_dir / "cases/auto/run-s24"
            out_dir.mkdir(parents=True)
            (out_dir / "events.jsonl").write_text('{"seq":1,"type":"text","content":"ok"}\n', encoding="utf-8")
            (out_dir / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
            (out_dir / "runlog.md").write_text("# log\n", encoding="utf-8")
            (out_dir / "native-sessions/sess-s24").mkdir(parents=True)
            self._write_v4_zstd(out_dir / "native-sessions/sess-s24/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-s24", "cwd": str(ws)},
            ])
            (out_dir / "native-sessions/manifest.json").write_text(
                json.dumps({"status": "complete", "sessions": [{"session_id": "sess-s24", "header_matches": True}]}), encoding="utf-8",
            )
            sys_dir = root / "req-sys"
            sys_dir.mkdir()
            (sys_dir / "AR-S24.json").write_text(json.dumps({"id": "AR-S24", "version": 1}), encoding="utf-8")
            state = {
                "case": "auto", "run_id": "run-s24", "cli": "dsh", "session_id": "sess-s24",
                "status": "awaiting_reply", "awaiting_turn": 1, "awaiting_kind": "initial_checkpoint",
                "checkpoint_stage": "initial", "after_initial": "update", "workspace": str(ws),
                "requirement_system_dir": str(sys_dir),
                "lease_expires_epoch": 9999999999, "closure": {"target_closed": True},
            }
            (out_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")

            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "_load_case", return_value=({"feature": feat, "update_request": "/story update AR-S24"}, out_dir, feat)):
                buf = io.StringIO()
                with mock.patch.object(rc, "_source_index", return_value=({"status": "error", "problems": ["missing source"]}, None, None)), \
                        contextlib.redirect_stdout(buf):
                    self.assertEqual(0, rc.cmd_checkpoint("auto", "initial"))
                p1 = json.loads(buf.getvalue())
                # 故意无有效 source-index，依赖清单为 status=incomplete（但已签摘要完好）
                self.assertEqual("incomplete", p1["dependencies_status"])
                suite_doc = {
                    "suite_id": "suite-s24", "bundle_root": str(suite_dir),
                    "case_states": {
                        "auto": {
                            "case": "auto", "feature": feat, "workspace": str(ws), "run_id": "run-s24", "out_dir": str(out_dir),
                            "checkpoints": {
                                "initial": {
                                    "path": p1["path"], "digest": p1["digest"],
                                    "dependencies": {"path": p1["dependencies_path"], "manifest_sha256": p1["dependencies_manifest_sha256"], "status": p1["dependencies_status"]},
                                    "review": {"path": p1["review_path"], "manifest_sha256": p1["review_manifest_sha256"]},
                                },
                            },
                        },
                    },
                }
                (suite_dir / "suite.json").write_text(json.dumps(suite_doc), encoding="utf-8")
                features_dst = root / "promoted"

                # 三个公开消费入口均必须拒绝 incomplete 检查点且零写入
                with mock.patch.object(run_multi_case, "load_suite", return_value=(suite_dir, suite_doc)), \
                        mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                        mock.patch.object(run_multi_case, "FEATURES_ROOT", features_dst):
                    with self.assertRaises(SystemExit) as cm:
                        run_multi_case.command_promote_checkpoint("suite-s24", "auto", "initial")
                    self.assertIn("incomplete", str(cm.exception))
                    self.assertFalse((features_dst / feat).exists())

                buf_res = io.StringIO()
                with contextlib.redirect_stdout(buf_res):
                    self.assertEqual(1, rc.cmd_resume_update("auto", "/story update AR-S24"))
                self.assertFalse((out_dir / rc.RESUME_FILE).exists())

                m_inc = measure_run.measure(Path(p1["review_path"]) / "events.jsonl", run_dir=Path(p1["review_path"]))
                self.assertFalse(m_inc["formal_scoring_allowed"], m_inc["checkpoint_integrity"])

                # 2) 补齐 source-index.json 重新固定完整检查点（status=complete），再验缺 suite.json / 错 run_id / 恢复通过
                shutil.rmtree(out_dir / "checkpoints")
                (ws / f"doc/features/{feat}/AR/story-src/source-index.json").write_text(
                    json.dumps({"schema_version": "1.0", "sources": []}), encoding="utf-8",
                )
                buf2 = io.StringIO()
                with mock.patch.object(rc, "_source_index", return_value=(None, None, "同根蓝图原生读取 missing")), \
                        contextlib.redirect_stdout(buf2):
                    self.assertEqual(0, rc.cmd_checkpoint("auto", "initial"))
                p2 = json.loads(buf2.getvalue())
                self.assertEqual("complete", p2["dependencies_status"])
                suite_doc["case_states"]["auto"]["checkpoints"]["initial"] = {
                    "path": p2["path"], "digest": p2["digest"],
                    "dependencies": {"path": p2["dependencies_path"], "manifest_sha256": p2["dependencies_manifest_sha256"], "status": p2["dependencies_status"]},
                    "review": {"path": p2["review_path"], "manifest_sha256": p2["review_manifest_sha256"]},
                }

                # (a) 删掉 suite.json → measure 与 resume_update 必须均拒绝（formal_scoring_allowed=False）
                (suite_dir / "suite.json").unlink()
                m_nosuite = measure_run.measure(Path(p2["review_path"]) / "events.jsonl", run_dir=Path(p2["review_path"]))
                self.assertFalse(m_nosuite["formal_scoring_allowed"])
                self.assertTrue(any("suite.json" in str(x) for x in m_nosuite["checkpoint_integrity"]["errors"]))
                buf_nosuite = io.StringIO()
                with contextlib.redirect_stdout(buf_nosuite):
                    self.assertEqual(1, rc.cmd_resume_update("auto", "/story update AR-S24"))
                self.assertFalse((out_dir / rc.RESUME_FILE).exists())

                # (b) suite.json 中 run_id/out_dir 指向另一个 run → 同样拒绝
                wrong_suite = json.loads(json.dumps(suite_doc))
                wrong_suite["case_states"]["auto"]["run_id"] = "run-other"
                wrong_suite["case_states"]["auto"]["out_dir"] = str(suite_dir / "cases/auto/run-other")
                (suite_dir / "suite.json").write_text(json.dumps(wrong_suite), encoding="utf-8")
                m_wrong = measure_run.measure(Path(p2["review_path"]) / "events.jsonl", run_dir=Path(p2["review_path"]))
                self.assertFalse(m_wrong["formal_scoring_allowed"])

                # (c) 恢复正确 suite.json → measure 允许正式分、首次 promote=promoted、重复 promote=already_promoted、resume_update=0
                (suite_dir / "suite.json").write_text(json.dumps(suite_doc), encoding="utf-8")
                m_ok = measure_run.measure(Path(p2["review_path"]) / "events.jsonl", run_dir=Path(p2["review_path"]))
                self.assertTrue(m_ok["formal_scoring_allowed"], m_ok)
                with mock.patch.object(run_multi_case, "load_suite", return_value=(suite_dir, suite_doc)), \
                        mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                        mock.patch.object(run_multi_case, "FEATURES_ROOT", features_dst):
                    b_p1 = io.StringIO()
                    with contextlib.redirect_stdout(b_p1):
                        self.assertEqual(0, run_multi_case.command_promote_checkpoint("suite-s24", "auto", "initial"))
                    self.assertEqual("promoted", json.loads(b_p1.getvalue())["status"])
                    b_p2 = io.StringIO()
                    with contextlib.redirect_stdout(b_p2):
                        self.assertEqual(0, run_multi_case.command_promote_checkpoint("suite-s24", "auto", "initial"))
                    self.assertEqual("already_promoted", json.loads(b_p2.getvalue())["status"])
                buf_rok = io.StringIO()
                with mock.patch.object(rc, "deliver_update_inputs", return_value=[]), \
                        contextlib.redirect_stdout(buf_rok):
                    self.assertEqual(0, rc.cmd_resume_update("auto", "/story update AR-S24"))
                self.assertTrue((out_dir / rc.RESUME_FILE).is_file())

    def test_s24_r2_normal_conclude_forbids_cached_closure_when_feature_dir_or_fields_missing(self) -> None:
        import contextlib  # noqa: E402
        import io  # noqa: E402
        import run_case as rc  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            feat = "ISSUE-206"
            out_a = root / "cases/car/run-1"
            out_b = root / "cases/auto/run-2"
            out_a.mkdir(parents=True)
            out_b.mkdir(parents=True)
            sibling = {"case": "auto", "run_id": "run-2", "status": "running", "current_turn": 2}
            (out_b / "state.json").write_text(json.dumps(sibling), encoding="utf-8")

            base_state = {
                "case": "car", "run_id": "run-1", "status": "running", "current_turn": 3,
                "checkpoint_stage": "initial", "requested_start_phase": "story", "requested_end_at": "phase:plan",
                "closure": {"target_closed": True, "target_missing": []}, "lease_expires_epoch": 9999999999,
            }
            (out_a / "state.json").write_text(json.dumps(base_state), encoding="utf-8")

            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "_load_case", return_value=({"feature": feat}, out_a, feat)):
                # 1) 现场需求目录不存在 → 绝不凭旧缓存 closure.target_closed=True 放行，不写 conclude.json
                buf1 = io.StringIO()
                with contextlib.redirect_stdout(buf1):
                    self.assertEqual(1, rc.cmd_conclude("car", "missing dir", run_id="run-1"))
                self.assertFalse((out_a / rc.CONCLUDE_FILE).exists())
                self.assertIn("不存在", buf1.getvalue())

                # 2) 目录存在但缺少 requested_end_at → 同样拒绝正常收工，不写 conclude.json
                (ws / f"doc/features/{feat}").mkdir(parents=True)
                no_end = dict(base_state)
                no_end.pop("requested_end_at")
                (out_a / "state.json").write_text(json.dumps(no_end), encoding="utf-8")
                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    self.assertEqual(1, rc.cmd_conclude("car", "missing end_at", run_id="run-1"))
                self.assertFalse((out_a / rc.CONCLUDE_FILE).exists())
                self.assertIn("requested_end_at", buf2.getvalue())

                # 3) 带合法 --early-end-ref 在现场目录消失时可早停，且写入 reprobe_error 与 pending_host_check，并保护兄弟案
                shutil.rmtree(ws / f"doc/features/{feat}")
                (out_a / "state.json").write_text(json.dumps(base_state), encoding="utf-8")
                auth = root / "early-auth.md"
                auth.write_text("# 提前收工授权\n\n确认外部阻断。\n", encoding="utf-8")
                buf3 = io.StringIO()
                with contextlib.redirect_stdout(buf3):
                    self.assertEqual(0, rc.cmd_conclude("car", "early stop", run_id="run-1", early_end_ref=str(auth)))
                req = json.loads((out_a / rc.CONCLUDE_FILE).read_text(encoding="utf-8"))
                self.assertTrue(req.get("pending_host_check"), req)
                self.assertTrue(req.get("reprobe_error_at_request"), req)
                # 授权原件篡改后 worker 消费拒绝
                auth.write_text("# 篡改后的授权\n", encoding="utf-8")
                self.assertIsNone(rc.pop_conclude_request(
                    out_a, state=dict(base_state), facts={"target_closed": False}, current_segment="initial", current_turn=3))
                self.assertEqual(sibling, json.loads((out_b / "state.json").read_text(encoding="utf-8")))

    def test_s24_r3_reconciles_expected_dsh_parent_missing_dir_and_manifest_claim_vs_non_dsh(self) -> None:
        import measure_run  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            ws.mkdir()

            # 1) DSH run 有父 session_id 但整个 native-sessions/ 目录缺失 → formal_scoring_allowed=False + expected_native_parent_missing
            run1 = root / "run-dsh-nodir"
            run1.mkdir()
            (run1 / "state.json").write_text(json.dumps({"cli": "dsh", "session_id": "sess-dsh-1", "workspace": str(ws)}), encoding="utf-8")
            (run1 / "events.jsonl").write_text(json.dumps({"seq": 1, "type": "text", "session_id": "sess-dsh-1", "content": "ok"}) + "\n", encoding="utf-8")
            m1 = measure_run.measure(run1 / "events.jsonl", run_dir=run1)
            self.assertFalse(m1["formal_scoring_allowed"], m1["isolation_boundary"])
            self.assertTrue(any(x["kind"] == "expected_native_parent_missing" for x in m1["isolation_boundary"]["pending_host_check"]))

            # 2) manifest.json 宣称已捕获 sess-dsh-1 但文件不在磁盘 → formal_scoring_allowed=False + manifest_claimed_parent_missing
            (run1 / "native-sessions").mkdir()
            (run1 / "native-sessions/manifest.json").write_text(
                json.dumps({"status": "complete", "sessions": [{"session_id": "sess-dsh-1", "header_matches": True}]}), encoding="utf-8",
            )
            m2 = measure_run.measure(run1 / "events.jsonl", run_dir=run1)
            self.assertFalse(m2["formal_scoring_allowed"], m2["isolation_boundary"])
            self.assertTrue(any(x["kind"] == "manifest_claimed_parent_missing" for x in m2["isolation_boundary"]["pending_host_check"]))

            # 3) 真实落盘合法父会话 .zstd → formal_scoring_allowed=True
            self._write_v4_zstd(run1 / "native-sessions/sess-dsh-1/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-dsh-1", "cwd": str(ws)},
            ])
            m3 = measure_run.measure(run1 / "events.jsonl", run_dir=run1)
            self.assertTrue(m3["formal_scoring_allowed"], m3["isolation_boundary"])

            # 4) 合法非 DSH 运行（opencode，无 native-sessions/）→ 不报 DSH 父会话缺失，formal_scoring_allowed=True
            run_oc = root / "run-opencode"
            run_oc.mkdir()
            (run_oc / "state.json").write_text(json.dumps({"cli": "opencode", "session_id": "oc-sess-1", "workspace": str(ws)}), encoding="utf-8")
            (run_oc / "events.jsonl").write_text(json.dumps({"seq": 1, "type": "text", "session_id": "oc-sess-1", "content": "ok"}) + "\n", encoding="utf-8")
            m_oc = measure_run.measure(run_oc / "events.jsonl", run_dir=run_oc)
            self.assertTrue(m_oc["formal_scoring_allowed"], m_oc["isolation_boundary"])

    def test_s24_r4_native_recovery_rejects_post_200_conflict_and_inferred_turn_via_poll_and_answer(self) -> None:
        import contextlib  # noqa: E402
        import io  # noqa: E402
        import run_case as rc  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            ws.mkdir()
            out_dir = root / "run-r4"
            out_dir.mkdir()
            dsh_home = root / "dsh-home"

            # 1) 同 message_id、同 turn，前 200 字相同但第 201–230 字完全冲突 → 必须拒绝恢复并保留已保全片段
            common_200 = "请确认本次数字车钥匙分享需求中的关键业务决策范围：" + ("甲" * 175)
            self.assertEqual(200, len(common_200))
            preserved_230 = common_200 + ("乙" * 30)
            conflicting_cand = common_200 + ("丙" * 30) + "后续完整选项1与2"
            self._write_v4_zstd(dsh_home / "sessions/x/sess-230/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-230", "cwd": str(ws)},
                {"type": "turn/start", "data": {"turn": 2}},
                {"type": "assistant/message", "time": 1000,
                 "data": {"turn": 2, "message": {"id": "m-230", "content": [{"type": "text", "text": conflicting_cand}]}}},
            ])
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), \
                    mock.patch.object(rc, "REPO_ROOT", ws):
                bad_230 = rc.collect_turn_prompt(
                    [{"seq": 1, "type": "text", "message_id": "m-230", "content": preserved_230, "source_truncated": True}],
                    cli_run_id="cr-230", session_id="sess-230", out_dir=out_dir, turn=2,
                )
            self.assertFalse(bad_230["complete"], bad_230)
            self.assertEqual(preserved_230, bad_230["text"])
            self.assertIn("230", bad_230["incomplete_reason"])

            # 通过公开 poll + reply 入口核验：不完整的待答必须拒绝提交答复
            (out_dir / "state.json").write_text(json.dumps({
                "case": "car", "run_id": "run-r4", "status": "awaiting_reply", "awaiting_turn": 2,
                "awaiting_prompt_complete": False, "awaiting_prompt_source": "events_truncated",
                "awaiting_prompt_incomplete_reason": bad_230["incomplete_reason"],
                "awaiting_prompt_text": bad_230["text"], "lease_expires_epoch": 9999999999,
            }), encoding="utf-8")
            with mock.patch.object(rc, "_load_case", return_value=({"feature": "ISSUE-206"}, out_dir, "ISSUE-206")):
                b_poll = io.StringIO()
                with contextlib.redirect_stdout(b_poll):
                    rc.cmd_poll("car", 0, 0, 0, 0)
                poll_out = json.loads(b_poll.getvalue())
                self.assertFalse(poll_out.get("awaiting_prompt_complete"), poll_out)
                b_ans = io.StringIO()
                with contextlib.redirect_stdout(b_ans):
                    self.assertEqual(1, rc.cmd_reply("car", "选方案1", run_id="run-r4", turn="2"))
                self.assertIn("截断或不完整", b_ans.getvalue())
                self.assertFalse((out_dir / rc.REPLY_FILE).exists())

            # 2) 无 message_id 且原生消息仅有计数推断（无 explicit_turn）→ 必须拒绝恢复
            inferred_full = preserved_230 + "——完整末尾选项"
            self._write_v4_zstd(dsh_home / "sessions/x/sess-inferred/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-inferred", "cwd": str(ws)},
                {"type": "user/message", "data": {"content": "turn1"}},
                {"type": "user/message", "data": {"content": "turn2"}},
                {"type": "assistant/message", "time": 2000,
                 "data": {"message": {"content": [{"type": "text", "text": inferred_full}]}}},
            ])
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), \
                    mock.patch.object(rc, "REPO_ROOT", ws):
                bad_inf = rc.collect_turn_prompt(
                    [{"seq": 1, "type": "text", "content": preserved_230, "source_truncated": True}],
                    cli_run_id="cr-inf", session_id="sess-inferred", out_dir=out_dir, turn=2,
                )
            self.assertFalse(bad_inf["complete"], bad_inf)
            self.assertIn("explicit_turn", bad_inf["incomplete_reason"])

            # 3) 无 message_id 但具备真实 explicit_turn=2 且完整 230 字前缀唯一匹配 → 恢复成功
            self._write_v4_zstd(dsh_home / "sessions/x/sess-explicit/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-explicit", "cwd": str(ws)},
                {"type": "turn/start", "data": {"turn": 2}},
                {"type": "assistant/message", "time": 3000,
                 "data": {"turn": 2, "message": {"content": [{"type": "text", "text": inferred_full}]}}},
            ])
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), \
                    mock.patch.object(rc, "REPO_ROOT", ws):
                ok_exp = rc.collect_turn_prompt(
                    [{"seq": 1, "type": "text", "content": preserved_230, "source_truncated": True}],
                    cli_run_id="cr-exp", session_id="sess-explicit", out_dir=out_dir, turn=2,
                )
            self.assertTrue(ok_exp["complete"], ok_exp)
            self.assertEqual(inferred_full, ok_exp["text"])


class S27ReworkFullChainTests(_V4ZstdMixin, unittest.TestCase):
    """S27 第四轮返修全链路验证：R1 单字段逐项破坏与越界回流、R2 三类等待出口早停载荷贯通终态与 suite 读回、R3 DSH 正常采集布局对账与清单写错落盘、R4 运行日志冲突/多段遗漏拒收。"""

    def test_s27_r1_single_field_mutation_removal_and_out_of_layout_promote(self) -> None:
        import contextlib  # noqa: E402
        import io  # noqa: E402
        import measure_run  # noqa: E402
        import run_case as rc  # noqa: E402
        import run_multi_case  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            feat_dir = ws / "doc/features/AR-S27"
            (feat_dir / "AR").mkdir(parents=True)
            (feat_dir / "AR/story.md").write_text("# Story S27\n", encoding="utf-8")
            suite_dir = root / "suite-s27"
            out_dir = suite_dir / "cases/auto/run-1"
            out_dir.mkdir(parents=True)
            sys_dir = root / "req-sys"
            sys_dir.mkdir()
            features_dst = root / "repo-features"
            features_dst.mkdir()

            (out_dir / "events.jsonl").write_text(
                json.dumps({"seq": 1, "type": "text", "content": "ok"}) + "\n", encoding="utf-8",
            )
            (out_dir / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
            (out_dir / "runlog.md").write_text("# runlog\n", encoding="utf-8")
            ns_src = root / "ns-src"
            self._write_v4_zstd(ns_src / "sess-s27/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "sess-s27", "cwd": str(ws)},
            ])
            (ns_src / "manifest.json").write_text(json.dumps({
                "status": "captured",
                "sessions": [{"session_id": "sess-s27", "header_matches": True, "problems": [], "children": []}],
                "not_captured": [],
            }), encoding="utf-8")
            (out_dir / "state.json").write_text(json.dumps({
                "case": "auto", "run_id": "run-1", "status": "awaiting_reply", "cli": "opencode",
                "workspace": str(ws), "checkpoint_stage": "initial", "after_initial": "update",
                "lease_expires_epoch": 9999999999,
            }), encoding="utf-8")

            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "_load_case", return_value=({"feature": "AR-S27", "after_initial": "update"}, out_dir, "AR-S27")), \
                    mock.patch.object(rc, "_source_index", return_value=({"status": "ok", "authorityFiles": [], "projectFiles": []}, {"id": "AR-S27"}, None)), \
                    mock.patch.dict(os.environ, {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    self.assertEqual(0, rc.cmd_checkpoint("auto", "initial", native_sessions_dir=str(ns_src)))
                p = json.loads(buf.getvalue())
                suite_base = {
                    "suite_id": "suite-s27", "bundle_root": str(suite_dir),
                    "case_states": {
                        "auto": {
                            "case": "auto", "feature": "AR-S27", "run_id": "run-1", "out_dir": str(out_dir),
                            "checkpoints": {
                                "initial": {
                                    "path": p["path"], "digest": p["digest"],
                                    "dependencies": {"path": p["dependencies_path"], "manifest_sha256": p["dependencies_manifest_sha256"], "status": p["dependencies_status"]},
                                    "review": {"path": p["review_path"], "manifest_sha256": p["review_manifest_sha256"]},
                                },
                            },
                        },
                    },
                }

                # 构造越出 cases/ 布局的伪造外部检查点副本
                outside_tree = root / "outside/initial"
                shutil.copytree(Path(p["path"]), outside_tree)
                shutil.copytree(Path(p["dependencies_path"]), root / "outside/initial.dependencies")
                shutil.copytree(Path(p["review_path"]), root / "outside/initial.review")

                # 逐项单字段破坏或移除：只改 run_id、只删 run_id、只改 out_dir、置空 out_dir、双缺、缺 case、越界 fixed.path
                mutations = [
                    ("wrong_run_id_only", lambda d: d["case_states"]["auto"].__setitem__("run_id", "run-wrong")),
                    ("missing_run_id_only", lambda d: d["case_states"]["auto"].pop("run_id")),
                    ("wrong_out_dir_only", lambda d: d["case_states"]["auto"].__setitem__("out_dir", str(suite_dir / "cases/auto/run-other"))),
                    ("empty_out_dir_only", lambda d: d["case_states"]["auto"].__setitem__("out_dir", "")),
                    ("missing_both_run_id_and_out_dir", lambda d: (d["case_states"]["auto"].pop("run_id"), d["case_states"]["auto"].pop("out_dir"))),
                    ("missing_case_only", lambda d: d["case_states"]["auto"].pop("case")),
                    ("out_of_layout_fixed_path", lambda d: d["case_states"]["auto"]["checkpoints"]["initial"].__setitem__("path", str(outside_tree))),
                ]
                for label, mutate in mutations:
                    bad_suite = json.loads(json.dumps(suite_base))
                    mutate(bad_suite)
                    (suite_dir / "suite.json").write_text(json.dumps(bad_suite), encoding="utf-8")

                    m_bad = measure_run.measure(Path(p["review_path"]) / "events.jsonl", run_dir=Path(p["review_path"]))
                    self.assertFalse(m_bad["formal_scoring_allowed"], f"{label}: measure 必须拒绝")

                    b_res = io.StringIO()
                    with contextlib.redirect_stdout(b_res):
                        self.assertEqual(1, rc.cmd_resume_update("auto", "/story update AR-S27"), f"{label}: resume_update 必须拒绝")
                    self.assertFalse((out_dir / rc.RESUME_FILE).exists(), f"{label}: 拒绝时不得写 resume 队列")

                    with mock.patch.object(run_multi_case, "load_suite", return_value=(suite_dir, bad_suite)), \
                            mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                            mock.patch.object(run_multi_case, "FEATURES_ROOT", features_dst):
                        with self.assertRaises(SystemExit, msg=f"{label}: promote_checkpoint 必须拒绝"):
                            run_multi_case.command_promote_checkpoint("suite-s27", "auto", "initial")
                    self.assertFalse((features_dst / "AR-S27").exists(), f"{label}: 拒绝回流不得写入目标特征目录")

                # 恢复合法 suite.json → 测量、首次/重复回流与续跑全部恢复通过
                (suite_dir / "suite.json").write_text(json.dumps(suite_base), encoding="utf-8")
                m_ok = measure_run.measure(Path(p["review_path"]) / "events.jsonl", run_dir=Path(p["review_path"]))
                self.assertTrue(m_ok["formal_scoring_allowed"], m_ok)
                with mock.patch.object(run_multi_case, "load_suite", return_value=(suite_dir, suite_base)), \
                        mock.patch.object(run_multi_case, "refresh_record", side_effect=lambda r: r), \
                        mock.patch.object(run_multi_case, "FEATURES_ROOT", features_dst):
                    b1 = io.StringIO()
                    with contextlib.redirect_stdout(b1):
                        self.assertEqual(0, run_multi_case.command_promote_checkpoint("suite-s27", "auto", "initial"))
                    self.assertEqual("promoted", json.loads(b1.getvalue())["status"])
                    b2 = io.StringIO()
                    with contextlib.redirect_stdout(b2):
                        self.assertEqual(0, run_multi_case.command_promote_checkpoint("suite-s27", "auto", "initial"))
                    self.assertEqual("already_promoted", json.loads(b2.getvalue())["status"])

    def test_s27_r2_all_three_wait_exits_propagate_early_end_ref_to_terminal_and_suite_view(self) -> None:
        import contextlib  # noqa: E402
        import io  # noqa: E402
        import run_case as rc  # noqa: E402
        import run_multi_case  # noqa: E402

        class _NullLog:
            def event(self, *_a, **_k): pass

        class _NullFeed:
            def emit(self, *_a, **_k): pass

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            ws.mkdir()
            auth = root / "early-auth-s27.md"
            auth.write_text("# S27 R2 授权早停\n\n原因：外部阻断。\n", encoding="utf-8")
            auth_sha = hashlib.sha256(auth.read_bytes()).hexdigest()

            sib_dir = root / "cases/auto/run-sib"
            sib_dir.mkdir(parents=True)
            sib_state = {"case": "auto", "run_id": "run-sib", "status": "awaiting_reply", "current_turn": 1}
            (sib_dir / "state.json").write_text(json.dumps(sib_state), encoding="utf-8")

            for idx, (wait_kind, seg) in enumerate([
                ("human_reply", "initial"),
                ("initial_checkpoint", "initial"),
                ("update_checkpoint", "update"),
            ], start=1):
                out_dir = root / f"cases/car/run-w{idx}"
                out_dir.mkdir(parents=True)
                (out_dir / "live.jsonl").write_text("", encoding="utf-8")
                state = {
                    "case": "car", "run_id": f"run-w{idx}", "status": "awaiting_reply",
                    "current_turn": idx, "awaiting_turn": idx, "checkpoint_stage": seg,
                    "requested_start_phase": "story", "requested_end_at": "phase:plan",
                    "closure": {"target_closed": False, "target_missing": ["plan"]},
                    "lease_expires_epoch": 9999999999,
                }
                (out_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
                with mock.patch.object(rc, "REPO_ROOT", ws), \
                        mock.patch.object(rc, "_load_case", return_value=({"feature": "ISSUE-206"}, out_dir, "ISSUE-206")):
                    b = io.StringIO()
                    with contextlib.redirect_stdout(b):
                        self.assertEqual(0, rc.cmd_conclude(
                            "car", f"early-{wait_kind}", run_id=f"run-w{idx}", early_end_ref=str(auth),
                        ))
                result: dict = {"stop_reason": "host_concluded"}
                closure_fn = lambda: {"target_closed": False, "target_missing": ["carkey-share-flow:plan"]}
                if wait_kind == "human_reply":
                    ret = rc.wait_for_human_reply(out_dir, _NullFeed(), _NullLog(), state, turn=idx, prompt="q?", closure_fn=closure_fn)
                    self.assertIsNone(ret)
                    rc._apply_concluded(result, state)
                elif wait_kind == "initial_checkpoint":
                    ret = rc.wait_for_resume(out_dir, _NullFeed(), _NullLog(), state, turn=idx, pending="done?", closure_fn=closure_fn)
                    self.assertIsNone(ret)
                    rc._apply_concluded(result, state)
                else:
                    upd_c = rc.wait_at_update_checkpoint(out_dir, _NullFeed(), _NullLog(), state, turn=idx, why="upd", closure_fn=closure_fn)
                    self.assertIsInstance(upd_c, dict)
                    rc._apply_concluded(result, state, upd_c)

                rc.write_state(out_dir, state)
                # 核 worker result、落盘终态 state.json 与 suite run_view 均完整保留授权摘要与待核原因
                for carrier in (result, json.loads((out_dir / "state.json").read_text(encoding="utf-8"))):
                    self.assertEqual(f"early-{wait_kind}", carrier.get("conclude_reason"), wait_kind)
                    self.assertEqual(auth_sha, (carrier.get("early_end_ref") or {}).get("sha256"), wait_kind)
                    self.assertEqual(idx, carrier.get("concluded_turn"), wait_kind)
                    self.assertEqual(seg, carrier.get("concluded_segment"), wait_kind)
                    self.assertTrue(carrier.get("pending_host_check"), wait_kind)
                    self.assertTrue(carrier.get("reprobe_error_at_request"), wait_kind)
                    self.assertEqual(["carkey-share-flow:plan"], carrier.get("target_missing_at_consume"), wait_kind)

                with mock.patch.object(run_multi_case, "run_pointer_state", return_value={**state, "run_dir": str(out_dir)}):
                    rv = run_multi_case.run_view({"case": "car", "run_id": f"run-w{idx}"})
                self.assertEqual(auth_sha, (rv.get("early_end_ref") or {}).get("sha256"), wait_kind)
                self.assertTrue(rv.get("pending_host_check"), wait_kind)
                self.assertEqual(idx, rv.get("concluded_turn"), wait_kind)

            # 兄弟案 state.json 逐字节未受波及
            self.assertEqual(sib_state, json.loads((sib_dir / "state.json").read_text(encoding="utf-8")))

    def test_s27_r3_collector_dsh_layout_reconciliation_and_manifest_error_persistence(self) -> None:
        import measure_run  # noqa: E402
        import run_multi_case  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            ws.mkdir()
            dsh_home = root / "dsh-home"
            self._write_v4_zstd(dsh_home / "sessions/p/parent-one/session.v4.jsonl.zstd", [
                {"type": "session", "version": 4, "id": "parent-one", "cwd": str(ws)},
            ])

            run_dir = root / "run-real-dsh"
            (run_dir / "cli-runtime/turn-1").mkdir(parents=True)
            (run_dir / "cli-runtime/turn-1/run.json").write_text(
                json.dumps({"cli": "dsh", "session_id": "parent-one"}), encoding="utf-8",
            )
            (run_dir / "state.json").write_text(
                json.dumps({"cli_session_id": "parent-one", "workspace": str(ws)}), encoding="utf-8",
            )
            (run_dir / "events.jsonl").write_text(
                json.dumps({"seq": 1, "type": "text", "content": "no session id on event"}) + "\n", encoding="utf-8",
            )

            # 1) 全缺（无 native-sessions/）→ 必须报 expected_native_parent_missing 且禁正式分
            m_miss = measure_run.measure(run_dir / "events.jsonl", run_dir=run_dir)
            self.assertFalse(m_miss["formal_scoring_allowed"], m_miss["isolation_boundary"])
            kinds1 = {x["kind"] for x in m_miss["isolation_boundary"]["pending_host_check"]}
            self.assertIn("expected_native_parent_missing", kinds1)

            # 2) 模拟采集器写 manifest.json 失败 → 落盘 native-capture-error.json，单读磁盘下游可观测并禁正式分
            orig_write = run_multi_case.write_json
            def _fail_manifest(p: Path, payload: dict) -> None:
                if Path(p).name == "manifest.json":
                    raise OSError("disk full on manifest.json")
                orig_write(p, payload)

            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), \
                    mock.patch.object(run_multi_case, "write_json", side_effect=_fail_manifest):
                cap_err = run_multi_case._capture_native_sessions_into(run_dir, ws, run_dir / "native-sessions")
            self.assertEqual("incomplete", cap_err["status"])
            self.assertTrue((run_dir / "native-capture-error.json").is_file())
            m_err = measure_run.measure(run_dir / "events.jsonl", run_dir=run_dir)
            self.assertFalse(m_err["formal_scoring_allowed"], m_err["isolation_boundary"])
            self.assertTrue(any(x["kind"] == "native_capture_manifest_error" for x in m_err["isolation_boundary"]["pending_host_check"]))

            # 3) 仅缺 manifest.json（删除错误标但仍无 manifest.json）→ 同样拒收（native_capture_manifest_missing）
            (run_dir / "native-capture-error.json").unlink()
            m_noman = measure_run.measure(run_dir / "events.jsonl", run_dir=run_dir)
            self.assertFalse(m_noman["formal_scoring_allowed"], m_noman["isolation_boundary"])
            self.assertTrue(any(x["kind"] == "native_capture_manifest_missing" for x in m_noman["isolation_boundary"]["pending_host_check"]))

            # 4) 真实采集器正常落盘 manifest.json + 原件 → 清错标、允许正式分
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}):
                cap_ok = run_multi_case._capture_native_sessions_into(run_dir, ws, run_dir / "native-sessions")
            self.assertEqual("captured", cap_ok["status"], cap_ok)
            self.assertFalse((run_dir / "native-capture-error.json").exists())
            m_ok = measure_run.measure(run_dir / "events.jsonl", run_dir=run_dir)
            self.assertTrue(m_ok["formal_scoring_allowed"], m_ok["isolation_boundary"])

            # 5) 合法非 DSH 运行（cli-runtime 记录 opencode，无 native-sessions/）→ 允许正式分
            run_oc = root / "run-oc-runtime"
            (run_oc / "cli-runtime/turn-1").mkdir(parents=True)
            (run_oc / "cli-runtime/turn-1/run.json").write_text(
                json.dumps({"cli": "opencode", "session_id": "oc-1"}), encoding="utf-8",
            )
            (run_oc / "events.jsonl").write_text(json.dumps({"seq": 1, "type": "text", "content": "ok"}) + "\n", encoding="utf-8")
            m_oc = measure_run.measure(run_oc / "events.jsonl", run_dir=run_oc)
            self.assertTrue(m_oc["formal_scoring_allowed"], m_oc["isolation_boundary"])

    def test_s27_r4_cli_runtime_events_rejects_post_200_conflict_and_multi_segment_omission(self) -> None:
        import contextlib  # noqa: E402
        import io  # noqa: E402
        import run_case as rc  # noqa: E402

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "run-rt"
            rt_dir = out_dir / "cli-runtime/cr-1"
            rt_dir.mkdir(parents=True)

            # 1) 同次运行日志前 200 字一致、第 201–230 字冲突（X vs Y）→ 拒绝覆盖，保全原文，poll/reply 拒答
            prefix_200 = "A" * 200
            preserved = prefix_200 + ("X" * 30)
            conflicting = prefix_200 + ("Y" * 30) + "后续选项1与2"
            (rt_dir / "events.jsonl").write_text(
                json.dumps({"seq": 1, "type": "text", "message_id": "m-1", "content": conflicting}) + "\n",
                encoding="utf-8",
            )
            bad = rc.collect_turn_prompt(
                [{"seq": 1, "type": "text", "message_id": "m-1", "content": preserved, "source_truncated": True}],
                cli_run_id="cr-1", session_id=None, out_dir=out_dir, turn=1,
            )
            self.assertFalse(bad["complete"], bad)
            self.assertEqual(preserved, bad["text"])
            self.assertIn("拒绝覆盖", bad["incomplete_reason"])

            (out_dir / "state.json").write_text(json.dumps({
                "case": "car", "run_id": "run-rt", "status": "awaiting_reply", "awaiting_turn": 1,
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
                    self.assertEqual(1, rc.cmd_reply("car", "选1", run_id="run-rt", turn="1"))
                self.assertFalse((out_dir / rc.REPLY_FILE).exists())

            # 2) 多段遗漏（保全 2 段，运行日志缺第 2 段）→ 必须拒绝恢复并保全双段
            (rt_dir / "events.jsonl").write_text(
                json.dumps({"seq": 1, "type": "text", "message_id": "m-1", "content": preserved + "完整第一段"}) + "\n",
                encoding="utf-8",
            )
            omit = rc.collect_turn_prompt(
                [
                    {"seq": 1, "type": "text", "message_id": "m-1", "content": preserved, "source_truncated": True},
                    {"seq": 2, "type": "text", "message_id": "m-2", "content": "第二段问题前文", "source_truncated": True},
                ],
                cli_run_id="cr-1", session_id=None, out_dir=out_dir, turn=1,
            )
            self.assertFalse(omit["complete"], omit)
            self.assertIn("第二段问题前文", omit["text"])

            # 3) 多段合法全文完整前缀匹配 + 重复回放幂等一致 → 恢复成功
            (rt_dir / "events.jsonl").write_text(
                json.dumps({"seq": 1, "type": "text", "message_id": "m-1", "content": preserved + "完整第一段"}) + "\n"
                + json.dumps({"seq": 2, "type": "text", "message_id": "m-2", "content": "第二段问题前文：请选1或2"}) + "\n",
                encoding="utf-8",
            )
            ok1 = rc.collect_turn_prompt(
                [
                    {"seq": 1, "type": "text", "message_id": "m-1", "content": preserved, "source_truncated": True},
                    {"seq": 2, "type": "text", "message_id": "m-2", "content": "第二段问题前文", "source_truncated": True},
                ],
                cli_run_id="cr-1", session_id=None, out_dir=out_dir, turn=1,
            )
            ok2 = rc.collect_turn_prompt(
                [
                    {"seq": 1, "type": "text", "message_id": "m-1", "content": preserved, "source_truncated": True},
                    {"seq": 2, "type": "text", "message_id": "m-2", "content": "第二段问题前文", "source_truncated": True},
                ],
                cli_run_id="cr-1", session_id=None, out_dir=out_dir, turn=1,
            )
            self.assertTrue(ok1["complete"], ok1)
            self.assertEqual("cli_runtime_events_recovered", ok1["source"])
            self.assertEqual(ok1["text"], ok2["text"])
            self.assertIn("完整第一段", ok1["text"])
            self.assertIn("请选1或2", ok1["text"])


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
                        rc_res = rc.cmd_resume_update(ctx["case_id"], "/story update ISSUE-206")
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
                    res_ok = rc.cmd_resume_update(ctx["case_id"], "/story update ISSUE-206")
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
                        res_rc = rc.cmd_resume_update(ctx["case_id"], "/story update ISSUE-206")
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
                    res_rc = rc.cmd_resume_update(ctx["case_id"], "/story update ISSUE-206")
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



